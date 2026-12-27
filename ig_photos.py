"""Free-licensed photos from Wikimedia Commons for the Instagram carousels.

Commands:
  sheet OUTDIR           read ig_photos.yaml (categories and files to look at),
                         list freely licensed photos with author and license,
                         and save a numbered contact sheet + photos.json
  fetch POST_ID OUTDIR   download the photos a post's instagram slides use
                         (1600 px wide) and write credits.json

Only photos under CC0, public domain, CC BY or CC BY-SA are kept, and each
one's author and license travel with it so the post can credit them.
"""

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "athar-instagram-renderer/1.0 (https://athar.ac; GitHub Actions) python-urllib"}
FREE = re.compile(r"^(cc0|public domain|pd|cc by(-sa)? [0-9.]+)", re.I)


def get(params):
    params = dict(params, format="json", formatversion="2")
    url = API + "?" + urllib.parse.urlencode(params)
    for attempt in range(7):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.load(r)
        except Exception as err:  # noqa: BLE001
            if attempt == 6:
                raise
            wait = 10 * (attempt + 1)
            if isinstance(err, urllib.error.HTTPError) and err.headers.get("Retry-After"):
                wait = max(wait, int(err.headers.get("Retry-After")))
            print(f"Commons API problem ({err}), trying again in {wait}s")
            time.sleep(wait)


def download(url, timeout=120):
    """Download a file from Commons, waiting and trying again when it says
    too many requests (HTTP 429)."""
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as err:
            if err.code != 429 or attempt == 5:
                raise
            wait = int(err.headers.get("Retry-After") or 0) or 5 * (attempt + 1)
            print(f"Commons asked to slow down, waiting {wait}s")
            time.sleep(wait)


def strip_html(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def clean_author(a):
    m = re.search(r"taken by ([^.,;]+)", a or "", re.I)
    if m:
        a = m.group(1)
    return (a or "Unknown").strip()[:60]


def info(titles, width=600):
    out = []
    for i in range(0, len(titles), 20):
        if i:
            time.sleep(2)
        data = get({"action": "query", "titles": "|".join(titles[i:i + 20]), "prop": "imageinfo",
                    "iiprop": "url|extmetadata|size|mime", "iiurlwidth": str(width)})
        for page in data.get("query", {}).get("pages", []):
            ii = (page.get("imageinfo") or [{}])[0]
            meta = ii.get("extmetadata") or {}
            lic = strip_html((meta.get("LicenseShortName") or {}).get("value"))
            if ii.get("mime") not in ("image/jpeg", "image/png") or not FREE.match(lic or ""):
                continue
            out.append({
                "title": page["title"],
                "thumb": ii.get("thumburl"),
                "width": ii.get("width"), "height": ii.get("height"),
                "license": lic,
                "license_url": strip_html((meta.get("LicenseUrl") or {}).get("value")),
                "author": clean_author(strip_html((meta.get("Artist") or {}).get("value"))),
                "description": strip_html((meta.get("ImageDescription") or {}).get("value"))[:200],
                "page": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(page["title"].replace(" ", "_")),
            })
    return out


def category_files(cat, limit, depth=1):
    titles, queue, seen = [], [(cat, 0)], set()
    while queue and len(titles) < limit:
        c, d = queue.pop(0)
        if c in seen:
            continue
        seen.add(c)
        data = get({"action": "query", "list": "categorymembers", "cmtitle": c, "cmlimit": "200",
                    "cmtype": "file|subcat"})
        for m in data.get("query", {}).get("categorymembers", []):
            if m["title"].startswith("File:"):
                titles.append(m["title"])
            elif d < depth and m["title"].startswith("Category:"):
                queue.append((m["title"], d + 1))
    return titles[:limit]


def sheet(outdir):
    from PIL import Image, ImageDraw, ImageFont
    cfg = yaml.safe_load((ROOT / "ig_photos.yaml").read_text(encoding="utf-8")) or {}
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    titles = list(cfg.get("files") or [])
    for cat in cfg.get("categories") or []:
        titles += category_files(cat, int(cfg.get("per_category", 40)))
    for query in cfg.get("searches") or []:
        data = get({"action": "query", "list": "search", "srsearch": query, "srnamespace": "6",
                    "srlimit": str(int(cfg.get("per_search", 12)))})
        titles += [m["title"] for m in data.get("query", {}).get("search", [])]
        time.sleep(1)
    titles = list(dict.fromkeys(titles))
    photos = [p for p in info(titles) if (p["width"] or 0) >= 1200 and p["thumb"]]
    photos = photos[: int(cfg.get("max", 60))]
    tw, th, cols = 300, 210, 6
    rows = (len(photos) + cols - 1) // cols or 1
    sheet_img = Image.new("RGB", (cols * tw, rows * (th + 26)), "#071426")
    draw = ImageDraw.Draw(sheet_img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    for n, p in enumerate(photos, 1):
        p["n"] = n
        try:
            tmp = out / f"t{n}.jpg"
            tmp.write_bytes(download(p["thumb"], 60))
            im = Image.open(tmp).convert("RGB")
            im.thumbnail((tw - 6, th - 6))
            x, y = ((n - 1) % cols) * tw, ((n - 1) // cols) * (th + 26)
            sheet_img.paste(im, (x + 3, y + 3))
            draw.text((x + 6, y + th), f"#{n} {p['width']}x{p['height']} {p['license']}"[:40], fill="#C8A96B", font=font)
            tmp.unlink()
        except Exception as err:  # noqa: BLE001
            print(f"thumb {n} failed: {err}")
        time.sleep(1.0)
    sheet_img.save(out / "sheet.jpg", quality=85)
    (out / "photos.json").write_text(json.dumps(photos, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(photos)} free photos in the sheet")


def fetch(post_id, outdir):
    import publish as tg
    config = tg.load_config()
    post = tg.find_post(config, post_id)
    slides = (post.get("instagram_slides") or {}).get("slides") or []
    titles = [s["photo"] for s in slides if s.get("photo")]
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    photos = {p["title"].replace(" ", "_"): p for p in info(list(dict.fromkeys(titles)), width=1600)}
    credits = []
    for t in dict.fromkeys(titles):
        p = photos.get(t.replace(" ", "_"))
        if not p:
            sys.exit(f"{t} is not a freely licensed JPEG/PNG on Commons")
        name = re.sub(r"[^A-Za-z0-9]+", "_", t)[:60] + ".jpg"
        (out / name).write_bytes(download(p["thumb"]))
        credits.append({"title": t, "file": name, "author": p["author"], "license": p["license"],
                        "page": p["page"]})
        time.sleep(0.3)
    (out / "credits.json").write_text(json.dumps(credits, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Fetched {len(credits)} photos for {post_id}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "sheet" and len(sys.argv) == 3:
        sheet(sys.argv[2])
    elif cmd == "fetch" and len(sys.argv) == 4:
        fetch(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)
