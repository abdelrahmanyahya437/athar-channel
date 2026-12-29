"""Instagram copy of the daily «منحة اليوم» post (Instagram API with Instagram Login).

Commands:
  check               show which Instagram account the token belongs to and its
                      publishing limit; publishes nothing
  caption POST_ID     print the Instagram caption made from the post's text
  publish POST_ID DIR publish the rendered cards in DIR as one carousel with the
                      caption, only if the post has `instagram: approved`
  publish-copies TG_ID OUTDIR  publish approved Instagram-only copies of a Telegram post
  reel-check POST_ID  upload a post's Reel video to a test container and wait for
                      Instagram to process it, without publishing anything
  pending             list approved posts whose time has passed but that are not
                      on Instagram yet
  refresh             renew the long-lived token and save it back as the
                      INSTAGRAM_ACCESS_TOKEN secret (weekly workflow)

Secrets (GitHub Actions, added by the owner; never printed or written anywhere):
  INSTAGRAM_ACCESS_TOKEN  long-lived Instagram user token for the Athar account
  IG_HELPER_TOKEN         fine-grained GitHub token: Contents read/write on the
                          public media repo, Secrets read/write on this repo
Public media repo: `instagram_media_repo` in posts.yaml (an IG_MEDIA_REPO
Actions variable overrides it).

Instagram only takes JPEG images at a public URL, so the cards are converted to
JPEG and pushed to the public media repo just before publishing.
"""

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

import publish as tg  # posts.yaml helpers shared with the Telegram post

ROOT = Path(__file__).resolve().parent
IG_SENT_FILE = ROOT / "ig_sent.json"
GRAPH_IG = "https://graph.instagram.com"     # Instagram Login tokens
GRAPH_FB = "https://graph.facebook.com"      # Facebook Login: Page token of the Page linked to the account
GITHUB = "https://api.github.com"
CAPTION_LIMIT = 2200
HASHTAG_LIMIT = 30

# Telegram wording that doesn't fit Instagram: buttons and links can't be tapped
# in a caption, and comments sit under the post.
REPLACEMENTS = [
    ("على صفحة أثر عبر الأزرار أدناه", "على موقع أثر athar.ac، والرابط في البايو"),
    ("على صفحة أثر من الأزرار أدناه", "على موقع أثر athar.ac، والرابط في البايو"),
    ("عبر الأزرار أدناه", "على athar.ac، والرابط في البايو"),
    ("من الأزرار أدناه", "على athar.ac، والرابط في البايو"),
    ("تحت المنشور", "في التعليقات"),
    ("تحت البوست", "في التعليقات"),
]


class IGError(Exception):
    pass


# ---------- files ----------

def load_ig_sent():
    if IG_SENT_FILE.exists():
        return json.loads(IG_SENT_FILE.read_text(encoding="utf-8"))
    return {}


def save_ig_sent(sent):
    IG_SENT_FILE.write_text(json.dumps(sent, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def media_repo_name(config):
    return (env("IG_MEDIA_REPO") or str(config.get("instagram_media_repo") or "").strip()
            or env("GITHUB_REPOSITORY") or None)


def helper_token():
    """IG_HELPER_TOKEN if set; otherwise the workflow's own GITHUB_TOKEN, which can
    write the pictures into this (public) repo's media branch."""
    return env("IG_HELPER_TOKEN") or env("GITHUB_TOKEN")


def login(config):
    """facebook (default): INSTAGRAM_ACCESS_TOKEN is a long-lived Page access token
    of the Facebook Page linked to the Instagram account; it does not expire.
    instagram: an Instagram Login user token (60 days, renewed weekly)."""
    return str(config.get("instagram_login") or "facebook").strip().lower()


def graph_host(config):
    return GRAPH_IG if login(config) == "instagram" else GRAPH_FB


def version(config):
    return str(config.get("instagram_api_version") or "v27.0")


# ---------- caption ----------

def credits_line(credits):
    if not credits:
        return ""
    parts = list(dict.fromkeys(f"{c['author']} ({c['license']})" for c in credits))
    return "📷 الصور من Wikimedia Commons: " + "، ".join(parts)


def caption(config, post, credits=None):
    n = tg.days_left(config, post)
    source = post
    if post.get("caption_from"):
        # An Instagram-only copy of a Telegram post takes that post's current text,
        # so a later edit of the Telegram text reaches Instagram too.
        source = tg.find_post(config, post["caption_from"])
    text = source.get("instagram_caption") or source["text"]
    text = tg.fill_days(text, "ar", n)
    lines = []
    for raw in text.strip().splitlines():
        line = raw.rstrip()
        if line.startswith("> "):
            line = line[2:]
        line = line.replace("*", "")
        for old, new in REPLACEMENTS:
            line = line.replace(old, new)
        lines.append(line)
    out = "\n".join(lines).strip()
    if credits:
        out += "\n\n" + credits_line(credits)
    if len(out) > CAPTION_LIMIT:
        raise IGError(f"caption is {len(out)} characters, Instagram allows {CAPTION_LIMIT}")
    tags = sum(1 for word in out.split() if word.startswith("#"))
    if tags > HASHTAG_LIMIT:
        raise IGError(f"caption has {tags} hashtags, Instagram allows {HASHTAG_LIMIT}")
    return out


# ---------- http ----------

def http(method, url, data=None, headers=None, attempts=1):
    body = None
    if data is not None:
        if isinstance(data, (bytes, bytearray)):
            body = bytes(data)
        elif headers and headers.get("Content-Type") == "application/json":
            body = json.dumps(data).encode()
        else:
            body = urllib.parse.urlencode(data).encode()
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                raw = resp.read().decode() or "{}"
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as err:
            raw = err.read().decode() or "{}"
            try:
                return err.code, json.loads(raw)
            except ValueError:
                return err.code, {"raw": raw[:300]}
        except (urllib.error.URLError, ConnectionError, TimeoutError) as err:
            if attempt + 1 == attempts:
                raise
            print(f"Connection problem ({err}), trying again")
            time.sleep(4 * (attempt + 1))


def graph(config, token, method, path, params=None, attempts=1):
    params = dict(params or {})
    url = f"{graph_host(config)}/{version(config)}/{path}"
    headers = {"Authorization": f"Bearer {token}"}
    if method == "GET":
        if params:
            url += "?" + urllib.parse.urlencode(params)
        status, data = http("GET", url, headers=headers, attempts=attempts or 5)
    else:
        status, data = http("POST", url, data=params, headers=headers, attempts=attempts)
    if status >= 400 or "error" in data:
        err = data.get("error") or data
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise IGError(f"{method} {path.split('?')[0]}: {msg}")
    return data


def github(token, method, path, payload=None):
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"}
    status, data = http(method, f"{GITHUB}{path}", data=payload, headers=headers,
                        attempts=1 if method != "GET" else 4)
    return status, data


def env(name, required=True):
    value = os.environ.get(name, "").strip()
    if required and not value:
        return None
    return value


# ---------- account ----------

def account(config, token):
    """Returns user_id (the Instagram account id used for publishing), username,
    account_type and media_count."""
    if login(config) == "instagram":
        me = graph(config, token, "GET", "me", {"fields": "user_id,username,account_type,media_count"}, attempts=4)
        if not me.get("user_id"):
            raise IGError("the token did not return an Instagram account id")
        return me
    page = graph(config, token, "GET", "me",
                 {"fields": "id,name,instagram_business_account{id,username,media_count}"}, attempts=4)
    ig = page.get("instagram_business_account") or {}
    if not ig.get("id"):
        raise IGError(f"the Facebook Page '{page.get('name')}' has no linked Instagram professional account "
                      "(or the token is not a Page token)")
    return {"user_id": ig["id"], "username": ig.get("username"), "media_count": ig.get("media_count"),
            "account_type": f"professional, linked to Page '{page.get('name')}'"}


def check():
    config = tg.load_config()
    token = env("INSTAGRAM_ACCESS_TOKEN")
    if not token:
        sys.exit("INSTAGRAM_ACCESS_TOKEN secret is empty")
    me = account(config, token)
    print(f"Account: @{me.get('username')} | type: {me.get('account_type')} | posts: {me.get('media_count')}")
    limit = graph(config, token, "GET", f"{me['user_id']}/content_publishing_limit",
                  {"fields": "quota_usage,config"}, attempts=4)
    print("Publishing limit:", json.dumps(limit.get("data", limit), ensure_ascii=False))
    media_repo = media_repo_name(config)
    helper = helper_token()
    if not media_repo or not helper:
        print("The media repo or IG_HELPER_TOKEN is not set yet, so publishing can't host the cards")
        return
    status, repo = github(helper, "GET", f"/repos/{media_repo}")
    if status != 200:
        sys.exit(f"Media repo {media_repo} can't be read with IG_HELPER_TOKEN (HTTP {status})")
    if repo.get("private"):
        sys.exit(f"Media repo {media_repo} is private; Instagram can only fetch public images")
    print(f"Media repo: {media_repo} (public, default branch {repo.get('default_branch')})")


# ---------- hosting ----------

def to_jpeg(png, jpg):
    from PIL import Image
    with Image.open(png) as im:
        im.convert("RGB").save(jpg, "JPEG", quality=92, optimize=True, progressive=False)


def ensure_branch(helper, media_repo, branch, base):
    """Make the media branch from the default branch the first time it is needed."""
    status, _ = github(helper, "GET", f"/repos/{media_repo}/git/ref/heads/{branch}")
    if status == 200:
        return
    status, ref = github(helper, "GET", f"/repos/{media_repo}/git/ref/heads/{base}")
    if status != 200:
        raise IGError(f"branch {base} of {media_repo} can't be read (HTTP {status})")
    status, data = github(helper, "POST", f"/repos/{media_repo}/git/refs",
                          {"ref": f"refs/heads/{branch}", "sha": ref["object"]["sha"]})
    if status not in (200, 201):
        raise IGError(f"could not make branch {branch} in {media_repo} (HTTP {status}: {data.get('message')})")


def host(helper, media_repo, post_id, jpgs):
    status, repo = github(helper, "GET", f"/repos/{media_repo}")
    if status != 200:
        raise IGError(f"media repo {media_repo} can't be read (HTTP {status})")
    if repo.get("private"):
        raise IGError(f"media repo {media_repo} is private")
    branch = str(tg.load_config().get("instagram_media_branch") or "").strip() or repo.get("default_branch") or "main"
    if branch != repo.get("default_branch"):
        ensure_branch(helper, media_repo, branch, repo.get("default_branch") or "main")
    stamp = datetime.now(tg.TZ).strftime("%Y%m%d-%H%M%S")
    urls = []
    for jpg in jpgs:
        path = f"{stamp[:4]}/{post_id}/{stamp}-{jpg.name}"
        payload = {"message": f"Card for {post_id}", "branch": branch,
                   "content": base64.b64encode(jpg.read_bytes()).decode()}
        status, data = github(helper, "PUT", f"/repos/{media_repo}/contents/{path}", payload)
        if status not in (200, 201):
            raise IGError(f"could not upload {jpg.name} to {media_repo} (HTTP {status}: {data.get('message')})")
        urls.append(f"https://raw.githubusercontent.com/{media_repo}/{branch}/{path}")
    for url in urls:  # wait until each image is really served
        for _ in range(20):
            try:
                req = urllib.request.Request(url, method="HEAD")
                with urllib.request.urlopen(req, timeout=30) as resp:
                    if resp.status == 200:
                        break
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                pass
            time.sleep(3)
        else:
            raise IGError(f"{url} is not reachable yet")
    return urls


# ---------- publish ----------

def wait_finished(config, token, container_id):
    for _ in range(30):
        data = graph(config, token, "GET", container_id, {"fields": "status_code,status"}, attempts=4)
        code = data.get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise IGError(f"container {container_id} is {code}: {data.get('status', '')}")
        time.sleep(10)
    raise IGError(f"container {container_id} did not finish")


def publish(post_id, outdir):
    config = tg.load_config()
    post = tg.find_post(config, post_id)
    if str(post.get("instagram") or "").strip().lower() != "approved":
        print(f"Post {post_id} is not approved for Instagram; nothing published there")
        return
    token = env("INSTAGRAM_ACCESS_TOKEN")
    helper = helper_token()
    media_repo = media_repo_name(config)
    if not (token and helper and media_repo):
        print("Instagram is not set up yet (secrets or media repo missing); nothing published there")
        return
    sent = load_ig_sent()
    if post_id in sent:
        print(f"Post {post_id} is already on Instagram: {sent[post_id].get('permalink')}")
        return
    if not post.get("cards") and not post.get("images") and not post.get("instagram_slides") and not post.get("instagram_reel"):
        print(f"Post {post_id} has no pictures; Instagram needs one, nothing published there")
        return
    due = tg.post_time(config, post)
    wait = (due - datetime.now(tg.TZ)).total_seconds()
    if wait > 0:
        print(f"Waiting {int(wait)} seconds until {due:%H:%M} Moscow")
        time.sleep(wait)

    if post.get("instagram_reel"):
        publish_reel(config, post_id, post, token, helper, media_repo, sent, due, Path(outdir).resolve())
        return

    out = Path(outdir).resolve()
    credits = None
    if post.get("instagram_slides"):
        import ig_carousel
        import ig_photos
        ig_photos.fetch(post_id, out / "ig-photos")
        credits = json.loads((out / "ig-photos" / "credits.json").read_text(encoding="utf-8"))
        ig_carousel.fonts()
        paths = __import__("ig_site").deck_for(post_id, out / "ig-photos", out).render()
        names = [p.stem for p in paths]
    elif post.get("images"):
        names = [f"card-{i}" for i in range(1, len(post["images"]) + 1)]
    else:
        names = [f"card-{lang}" for lang in tg.LANGS]
    text = caption(config, post, credits)
    me = account(config, token)
    ig_id = me["user_id"]
    if len(names) > 20:
        raise IGError(f"{len(names)} pictures; an Instagram carousel takes up to 20")
    jpgs = []
    for name in names:
        png = out / f"{name}.png"
        if not png.exists():
            raise IGError(f"{png.name} was not rendered")
        jpg = out / f"ig-{post_id}-{name}.jpg"
        to_jpeg(png, jpg)
        jpgs.append(jpg)
    urls = host(helper, media_repo, post_id, jpgs)

    if len(urls) == 1:
        container = graph(config, token, "POST", f"{ig_id}/media", {"image_url": urls[0], "caption": text})
    else:
        children = []
        for url in urls:
            item = graph(config, token, "POST", f"{ig_id}/media",
                         {"image_url": url, "is_carousel_item": "true"})
            children.append(item["id"])
        for child in children:
            wait_finished(config, token, child)
        container = graph(config, token, "POST", f"{ig_id}/media",
                          {"media_type": "CAROUSEL", "children": ",".join(children), "caption": text})
    wait_finished(config, token, container["id"])
    # The publish call is made once: a retry after a lost reply could post twice.
    result = graph(config, token, "POST", f"{ig_id}/media_publish", {"creation_id": container["id"]})
    media_id = result.get("id")
    permalink = ""
    try:
        permalink = graph(config, token, "GET", media_id, {"fields": "permalink"}, attempts=4).get("permalink", "")
    except IGError as err:
        print(f"Published, but the link could not be read: {err}")
    sent[post_id] = {"media_id": media_id, "permalink": permalink, "account": me.get("username"),
                     "due": f"{due:%Y-%m-%d %H:%M}", "sent_at": f"{datetime.now(tg.TZ):%Y-%m-%d %H:%M}"}
    save_ig_sent(sent)
    print(f"Published {post_id} on Instagram @{me.get('username')}: {permalink or media_id}")


def upload_video(config, token, uri, video):
    """Send the video file itself to Instagram (resumable upload), so it needs no public address."""
    data = video.read_bytes()
    headers = {"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(data)),
               "Content-Type": "application/octet-stream"}
    status, reply = http("POST", uri, data=data, headers=headers, attempts=1)
    if status >= 400 or not reply.get("success", True) or "error" in reply:
        err = reply.get("error") or reply
        raise IGError(f"video upload failed (HTTP {status}): {err.get('message') if isinstance(err, dict) else err}")


def wait_video(config, token, container_id):
    for _ in range(60):  # videos take longer than pictures: up to 10 minutes
        data = graph(config, token, "GET", container_id, {"fields": "status_code,status"}, attempts=4)
        code = data.get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise IGError(f"reel {container_id} is {code}: {data.get('status', '')}")
        time.sleep(10)
    raise IGError(f"reel {container_id} did not finish")


def reel_check(post_id):
    """Try the Reel route without posting: make a container with the video (no cover,
    no caption), upload it and wait until Instagram has processed it. Nothing is
    published; an unpublished container expires by itself after 24 hours."""
    config = tg.load_config()
    post = tg.find_post(config, post_id)
    reel = post.get("instagram_reel") or {}
    video = ROOT / reel.get("video", "")
    if not video.is_file():
        raise IGError(f"video {reel.get('video')} not found")
    token = env("INSTAGRAM_ACCESS_TOKEN")
    me = account(config, token)
    container = graph(config, token, "POST", f"{me['user_id']}/media",
                      {"media_type": "REELS", "upload_type": "resumable", "share_to_feed": "true"})
    uri = container.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{version(config)}/{container['id']}"
    upload_video(config, token, uri, video)
    print(f"Uploaded {video.name} ({video.stat().st_size // 1024} KB) to a test container")
    wait_video(config, token, container["id"])
    print("Reel check: Instagram processed the video (FINISHED). Nothing was published.")


def publish_reel(config, post_id, post, token, helper, media_repo, sent, due, out):
    """A Reel: the video goes up by resumable upload, the cover JPEG is hosted in the media repo."""
    reel = post["instagram_reel"]
    video = ROOT / reel["video"]
    if not video.is_file():
        raise IGError(f"video {reel['video']} not found")
    text = caption(config, post)
    me = account(config, token)
    ig_id = me["user_id"]
    params = {"media_type": "REELS", "upload_type": "resumable", "caption": text,
              "share_to_feed": "true" if reel.get("share_to_feed", True) else "false"}
    if reel.get("cover"):
        out.mkdir(parents=True, exist_ok=True)
        cover = out / f"ig-{post_id}-cover.jpg"
        to_jpeg(ROOT / reel["cover"], cover)
        params["cover_url"] = host(helper, media_repo, post_id, [cover])[0]
    elif reel.get("thumb_offset_ms") is not None:
        params["thumb_offset"] = str(int(reel["thumb_offset_ms"]))
    container = graph(config, token, "POST", f"{ig_id}/media", params)
    uri = container.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{version(config)}/{container['id']}"
    upload_video(config, token, uri, video)
    print(f"Uploaded {video.name} ({video.stat().st_size // 1024} KB)")
    wait_video(config, token, container["id"])
    # The publish call is made once: a retry after a lost reply could post twice.
    result = graph(config, token, "POST", f"{ig_id}/media_publish", {"creation_id": container["id"]})
    media_id = result.get("id")
    permalink = ""
    try:
        permalink = graph(config, token, "GET", media_id, {"fields": "permalink"}, attempts=4).get("permalink", "")
    except IGError as err:
        print(f"Published, but the link could not be read: {err}")
    sent[post_id] = {"media_id": media_id, "permalink": permalink, "account": me.get("username"),
                     "type": "reel", "due": f"{due:%Y-%m-%d %H:%M}",
                     "sent_at": f"{datetime.now(tg.TZ):%Y-%m-%d %H:%M}"}
    save_ig_sent(sent)
    print(f"Published reel {post_id} on Instagram @{me.get('username')}: {permalink or media_id}")


def publish_copies(tg_id, outdir):
    """Publish the approved Instagram-only copies of a Telegram post (caption_from),
    right after that Telegram post goes out."""
    config = tg.load_config()
    for post in config.get("posts") or []:
        pid = str(post.get("id") or "")
        if post.get("caption_from") == tg_id and str(post.get("instagram") or "").strip().lower() == "approved":
            publish(pid, str(Path(outdir) / pid))


def pending():
    """Posts approved for Instagram, not on Instagram yet, whose time came in the
    last 7 days (for example approved after their Telegram post went out)."""
    config = tg.load_config()
    sent = load_ig_sent()
    now = datetime.now(tg.TZ)
    for post in config.get("posts") or []:
        pid = str(post.get("id") or "")
        if not pid or pid in sent or str(post.get("instagram") or "").strip().lower() != "approved":
            continue
        when = tg.post_time(config, post)
        if when <= now and (now - when).days <= 7:
            print(pid)


# ---------- token refresh ----------

def refresh():
    from nacl import encoding, public
    config = tg.load_config()
    token = env("INSTAGRAM_ACCESS_TOKEN")
    helper = helper_token()
    repo = env("GITHUB_REPOSITORY")
    if not (token and helper and repo):
        print("Instagram is not set up yet; nothing to refresh")
        return
    if login(config) != "instagram":
        print("Page access token: it does not expire, nothing to refresh")
        return
    url = f"{GRAPH_IG}/refresh_access_token?" + urllib.parse.urlencode(
        {"grant_type": "ig_refresh_token", "access_token": token})
    status, data = http("GET", url, attempts=4)
    new = data.get("access_token")
    days = int(data.get("expires_in") or 0) // 86400
    if status >= 400 or not new:
        err = data.get("error") or {}
        sys.exit(f"Token refresh failed: {err.get('message') if isinstance(err, dict) else err}")
    print(f"::add-mask::{new}")
    status, key = github(helper, "GET", f"/repos/{repo}/actions/secrets/public-key")
    if status != 200:
        sys.exit(f"Could not read the repo's secret key with IG_HELPER_TOKEN (HTTP {status})")
    box = public.SealedBox(public.PublicKey(key["key"].encode(), encoding.Base64Encoder()))
    sealed = base64.b64encode(box.encrypt(new.encode())).decode()
    status, data = github(helper, "PUT", f"/repos/{repo}/actions/secrets/INSTAGRAM_ACCESS_TOKEN",
                          {"encrypted_value": sealed, "key_id": key["key_id"]})
    if status not in (201, 204):
        sys.exit(f"Could not save the new token (HTTP {status})")
    print("Token renewed and saved" + (f" ({days} days)" if days else ""))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if cmd == "check":
            check()
        elif cmd == "caption" and len(sys.argv) in (3, 4):
            cfg = tg.load_config()
            cr = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8")) if len(sys.argv) == 4 else None
            print(caption(cfg, tg.find_post(cfg, sys.argv[2]), cr))
        elif cmd == "publish" and len(sys.argv) == 4:
            publish(sys.argv[2], sys.argv[3])
        elif cmd == "pending":
            pending()
        elif cmd == "publish-copies" and len(sys.argv) == 4:
            publish_copies(sys.argv[2], sys.argv[3])
        elif cmd == "reel-check" and len(sys.argv) == 3:
            reel_check(sys.argv[2])
        elif cmd == "refresh":
            refresh()
        else:
            sys.exit(__doc__)
    except IGError as err:
        sys.exit(f"Instagram: {err}")
