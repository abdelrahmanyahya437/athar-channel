"""Daily «منحة اليوم» post for the Athar Telegram channel.

Commands:
  due                 print the id of the approved post that is due now (or nothing)
  render POST_ID DIR  render the three cards (ar, en, ru) as 1080x1350 PNGs and
                      write the rich-message preview (blocks.json) into DIR
  dm POST_ID DIR      send the post only to the channel owner's private chat
  publish POST_ID DIR wait until the post's time, upload the cards, send one rich
                      message, verify it, and record it in sent.json

The bot token comes only from the TELEGRAM_BOT_TOKEN environment variable
(a GitHub Actions secret). It is never printed or written anywhere.
"""

import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent
POSTS_FILE = ROOT / "posts.yaml"
SENT_FILE = ROOT / "sent.json"
TEMPLATE = ROOT / "card_template.html"
LOGO_FILE = ROOT / "logo.svg"
TZ = ZoneInfo("Europe/Moscow")

EARLY = timedelta(minutes=25)   # a run this early renders the cards, then waits
LATE = timedelta(hours=2)       # past this, the post is not sent automatically
LANGS = ("ar", "en", "ru")


def card_langs(post):
    """Card languages of a post: the three by default, or only those it has."""
    cards = post.get("cards") or {}
    return tuple(l for l in LANGS if l in cards) if post.get("card_langs") else (LANGS if cards else ())
SENDS = {"sendPhoto", "sendMessage", "sendRichMessage"}
HASHTAG = "#منحة_اليوم"
DUA = "ربنا يكتب لكم الخير والتوفيق والسداد ♥️🤝"
SEPARATOR = "⸻"

CARD_DEFAULTS = {
    "ar": {"dir": "rtl", "font": "'IBM Plex Sans Arabic'", "wordmark": "أثر",
           "elig_label": "من يمكنه المشاركة",
           "footer_label": "التفاصيل الكاملة والمصادر الرسمية على"},
    "en": {"dir": "ltr", "font": "'Inter'", "wordmark": "Athar",
           "elig_label": "Who can take part",
           "footer_label": "Full details and official sources at"},
    "ru": {"dir": "ltr", "font": "'Inter'", "wordmark": "Athar",
           "elig_label": "Кто может участвовать",
           "footer_label": "Подробности и официальные источники на"},
}


# ---------- files ----------

def load_config():
    return yaml.safe_load(POSTS_FILE.read_text(encoding="utf-8")) or {}


def load_sent():
    if SENT_FILE.exists():
        return json.loads(SENT_FILE.read_text(encoding="utf-8"))
    return {}


def save_sent(sent):
    SENT_FILE.write_text(json.dumps(sent, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def post_time(config, post):
    default = config.get("default_reminder_time", "15:00") if post.get("kind") == "reminder" \
        else config.get("default_time", "19:00")
    value = str(post.get("time") or f"{post['date']} {default}")
    return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=TZ)


# ---------- days-left counter ----------

AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def days_left(config, post):
    """Days from the post's own date to the closing date, or None without closes."""
    if not post.get("closes"):
        return None
    closes = datetime.strptime(str(post["closes"]).strip(), "%Y-%m-%d").date()
    return (closes - post_time(config, post).date()).days


def days_phrase(lang, n):
    if lang == "ar":
        if n <= 0:
            return "اليوم الأخير"
        if n == 1:
            return "تبقّى يوم واحد"
        if n == 2:
            return "تبقّى يومان"
        word = "أيام" if n <= 10 else "يومًا"
        return f"تبقّى {str(n).translate(AR_DIGITS)} {word}"
    if lang == "en":
        if n <= 0:
            return "Last day"
        return "1 day left" if n == 1 else f"{n} days left"
    if n <= 0:
        return "Последний день"
    if n % 10 == 1 and n % 100 != 11:
        word = "день"
    elif n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        word = "дня"
    else:
        word = "дней"
    return f"Осталось {n} {word}"


def fill_days(value, lang, n):
    if n is None or not isinstance(value, str):
        return value
    return value.replace("[[days]]", days_phrase(lang, n))


def find_post(config, post_id):
    for post in config.get("posts") or []:
        if str(post.get("id")) == post_id:
            return post
    sys.exit(f"No post with id {post_id} in posts.yaml")


def check_post(post):
    problems = []
    for key in ("id", "text"):
        if not post.get(key):
            problems.append(f"missing {key}")
    if post.get("kind") == "instagram":
        # Instagram-only post: never sent to Telegram, its pictures are the carousel.
        if not (post.get("instagram_slides") or {}).get("slides") and not (post.get("instagram_reel") or {}).get("video"):
            problems.append("missing instagram_slides or instagram_reel")
        if problems:
            sys.exit(f"Post {post.get('id')} is not ready: " + "; ".join(problems))
        return
    if not post.get("buttons") and not post.get("images") and not post.get("text_only"):
        problems.append("missing buttons")
    for path in post.get("images") or []:
        if not (ROOT / path).is_file():
            problems.append(f"image {path} not found")
    # An announcement can be text only (text_only: true), with no cards or pictures.
    text_only = post.get("kind") == "announcement" and (post.get("text_only") or post.get("layout") == "letters")
    if post.get("layout") == "envelope":
        if len(post.get("images") or []) != 2:
            problems.append("envelope needs 2 images (closed, open)")
        if not post.get("summary"):
            problems.append("missing summary")
        if not post.get("letters"):
            problems.append("missing letters")
    if post.get("layout") == "letters":
        if not post.get("letters"):
            problems.append("missing letters")
        for i, letter in enumerate(post.get("letters") or [], 1):
            for key in ("title", "quote", "by"):
                if not letter.get(key):
                    problems.append(f"letters.{i}.{key} missing")
        if not (post.get("envelope") or {}).get("to"):
            problems.append("missing envelope.to")
    if not post.get("cards") and not post.get("images") and post.get("kind") != "reminder" and not text_only:
        problems.append("missing cards")
    for lang in card_langs(post):
        card = (post.get("cards") or {}).get(lang) or {}
        for key in ("kicker", "title", "sub", "pill", "elig", "facts"):
            if not card.get(key):
                problems.append(f"cards.{lang}.{key} missing")
    # An announcement he approved with his own closing line can drop the dua (dua: false).
    skip_dua = post.get("kind") == "announcement" and post.get("dua") is False
    if not skip_dua and DUA not in (post.get("text") or ""):
        problems.append("the closing dua is missing or changed")
    if post.get("kind") not in ("reminder", "announcement") and HASHTAG not in (post.get("text") or ""):
        problems.append(f"the hashtag {HASHTAG} is missing")
    if "[[days]]" in yaml.safe_dump(post, allow_unicode=True) and not post.get("closes"):
        problems.append("[[days]] is used but closes is missing")
    if problems:
        sys.exit(f"Post {post.get('id')} is not ready: " + "; ".join(problems))


# ---------- text -> rich blocks ----------

BOLD = re.compile(r"\*([^*\n]+)\*|`([^`\n]+)`")  # *bold* or `code` (a tap copies code)


def rich_text(line):
    """Plain string when there is no bold; otherwise a list of spans."""
    parts, pos = [], 0
    for m in BOLD.finditer(line):
        if m.start() > pos:
            parts.append(line[pos:m.start()])
        if m.group(1) is not None:
            parts.append({"type": "bold", "text": m.group(1)})
        else:
            parts.append({"type": "code", "text": m.group(2)})
        pos = m.end()
    if not parts:
        return line
    if pos < len(line):
        parts.append(line[pos:])
    return parts


def bold_paragraph(line):
    return {"type": "paragraph", "text": [{"type": "bold", "text": line.replace("*", "")}]}


def is_separator(line):
    """⸻, or a rule of three or more ━."""
    return line == SEPARATOR or (len(line) >= 3 and set(line) == {"━"})


def is_section_title(line, previous):
    return previous is not None and is_separator(previous) and len(line) <= 40 and not line[:1].isalnum() and "*" not in line


def text_to_blocks(text, pullquote=True):
    """A line that starts with "> " becomes a pullquote (or a plain paragraph
    when pullquote is False)."""
    lines = [ln.rstrip() for ln in text.strip().splitlines()]
    blocks, para, items = [], [], []
    title_done, previous = False, None

    def flush():
        if para:
            blocks.append({"type": "paragraph", "text": rich_text("\n".join(para))})
            para.clear()
        if items:
            blocks.append({"type": "list", "items": [
                {"blocks": [{"type": "paragraph", "text": rich_text(i)}]} for i in items]})
            items.clear()

    for raw in lines:
        line = raw.strip()
        if not line:
            flush()
            continue
        if not title_done:
            blocks.append(bold_paragraph(line))
            title_done, previous = True, line
            continue
        if line.startswith(">> "):
            # a quote box (blockquote), e.g. for text to copy
            flush()
            blocks.append({"type": "blockquote", "blocks": [
                {"type": "paragraph", "text": rich_text(line[3:].strip())}]})
            continue
        if line.startswith("> "):
            flush()
            quote = line[2:].strip()
            blocks.append({"type": "pullquote", "text": rich_text(quote)} if pullquote
                          else {"type": "paragraph", "text": rich_text(quote)})
        elif is_separator(line):
            flush()
            blocks.append({"type": "paragraph", "text": line})
        elif line.startswith("•"):
            if para:
                flush()
            items.append(line.lstrip("• ").strip())
        elif line == DUA or is_section_title(line, previous):
            flush()
            blocks.append(bold_paragraph(line))
        else:
            if items:
                flush()
            para.append(line)
        previous = line
    flush()
    return blocks


def build_message(post, file_ids, n=None, pullquote=True):
    blocks = []
    if file_ids:
        blocks.append({"type": "slideshow", "blocks": [
            {"type": "photo", "photo": {"type": "photo", "media": fid}} for fid in file_ids]})
    blocks += text_to_blocks(fill_days(post["text"], "ar", n), pullquote)
    if post.get("buttons"):
        btns = [{"text": b["text"], "copy_text": {"text": b["copy"]}} if b.get("copy")
                else {"text": b["text"], "url": b["url"]} for b in post["buttons"]]
        # buttons_stacked: one button per row (his ask for the follow-us post, 30 Dec)
        rows = [[b] for b in btns] if post.get("buttons_stacked") else [btns]
        for row in rows:
            blocks.append({"type": "buttons", "align": "center", "buttons": row})
    return {"is_rtl": True, "blocks": blocks}


# ---------- cards ----------

def card_html(lang, card, n=None):
    d = CARD_DEFAULTS[lang]
    card = {k: fill_days(v, lang, n) for k, v in card.items()}
    esc = lambda s: html.escape(str(s))
    counter = card.get("counter") or (days_phrase(lang, n) if n is not None else "")
    title = re.sub(r"\{([^}]+)\}", r'<span class="gold">\1</span>', esc(card["title"]))
    facts = "".join(f'<div class="fact">{esc(f)}</div>' for f in card["facts"])
    logo = ""
    if LOGO_FILE.exists():
        logo = re.sub(r"<\?xml[^>]*\?>", "", LOGO_FILE.read_text(encoding="utf-8")).strip()
    values = {
        "lang": lang, "dir": d["dir"], "font": d["font"], "logo": logo,
        "wordmark": esc(d["wordmark"]), "kicker": esc(card["kicker"]), "title": title,
        "sub": esc(card["sub"]), "pill": esc(card["pill"]),
        "elig_label": esc(card.get("elig_label") or d["elig_label"]), "elig": esc(card["elig"]),
        "facts": facts, "footer_label": esc(card.get("footer_label") or d["footer_label"]),
        "counter": f'<span class="counter">⏳ {esc(counter)}</span>' if counter else "",
    }
    out = TEMPLATE.read_text(encoding="utf-8")
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", value)
    return out


def chrome_binary():
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        path = subprocess.run(["which", name], capture_output=True, text=True).stdout.strip()
        if path:
            return path
    sys.exit("No Chrome found to render the cards")


# ---------- letters layout (envelope front, folding letters, envelope back) ----------

ENVELOPE_TEMPLATE = ROOT / "envelope_template.html"

SEAL_BLOB = (
    '<svg class="blob" viewBox="0 0 200 200"><defs>'
    '<radialGradient id="w" cx="40%" cy="35%" r="70%"><stop offset="0" stop-color="#c8333a"/>'
    '<stop offset=".55" stop-color="#9c1c24"/><stop offset="1" stop-color="#6c0f16"/></radialGradient>'
    '<radialGradient id="r" cx="50%" cy="50%" r="50%"><stop offset=".62" stop-color="rgba(0,0,0,0)"/>'
    '<stop offset=".8" stop-color="rgba(60,0,6,.35)"/><stop offset="1" stop-color="rgba(255,255,255,.08)"/></radialGradient></defs>'
    '<path fill="url(#w)" d="M100 6c14 0 20 9 33 12s25-2 33 9 2 22 8 34 17 18 15 32-14 17-16 30 6 25-4 35-21 4-33 10'
    '-17 18-32 18-20-12-33-15-26 4-34-7 0-22-6-34S6 112 8 98s13-18 15-31-5-24 5-34 21-4 33-9S86 6 100 6z"/>'
    '<circle cx="100" cy="100" r="70" fill="url(#r)"/>'
    '<circle cx="100" cy="100" r="66" fill="none" stroke="rgba(255,210,200,.22)" stroke-width="3"/></svg>')


def envelope_html(side, post):
    env = post.get("envelope") or {}
    esc = lambda x: html.escape(str(x))
    logo = ""
    if LOGO_FILE.exists():
        logo = re.sub(r"<\?xml[^>]*\?>", "", LOGO_FILE.read_text(encoding="utf-8")).strip()
    if side == "front":
        body = (f'<div class="env"><div class="stamp"><div class="in">{logo}<b>أثر</b></div></div>'
                f'<div class="postmark">رسالة<br>من أثر</div>'
                f'<div class="to"><div class="label">إلى:</div><div class="name">{esc(env.get("to", ""))}</div>'
                f'<div class="lines"></div></div></div>'
                f'<div class="caption"><div class="big">{esc(env.get("front_big", ""))}</div>'
                f'<div class="small">{esc(env.get("front_small", ""))}</div></div>')
    else:
        body = ('<div class="env"><div class="flap l"></div><div class="flap r"></div><div class="flap b"></div>'
                '<div class="flap top"></div></div>'
                f'<div class="seal">{SEAL_BLOB}<div class="mark">{logo}</div></div>'
                f'<div class="caption"><div class="big">{esc(env.get("back_big", ""))}</div>'
                f'<div class="small">{esc(env.get("back_small", ""))}</div></div>')
    page = ENVELOPE_TEMPLATE.read_text(encoding="utf-8")
    return page.replace("{{logo}}", logo).replace("{{body}}", body)


def letters_message(post, file_ids, photo_style="block", details_key="summary"):
    """Envelope front, the opening lines, one folding block per letter, the closing
    lines, the envelope back and the buttons. photo_style and details_key are tried
    in turn, since the rich message format may name them differently."""
    def photo(fid):
        block = {"type": "photo", "photo": {"type": "photo", "media": fid}}
        return block if photo_style == "block" else {"type": "slideshow", "blocks": [block]}

    blocks = []
    if file_ids:
        blocks.append(photo(file_ids[0]))
    blocks += text_to_blocks(post["text"])
    for letter in post["letters"]:
        inner = [{"type": "paragraph", "text": rich_text(letter["quote"])},
                 {"type": "paragraph", "text": [{"type": "bold", "text": letter["by"]}]}]
        if details_key == "quote":
            blocks.append(bold_paragraph(letter["title"]))
            blocks.append({"type": "pullquote", "text": rich_text(letter["quote"] + "\n— " + letter["by"])})
        else:
            blocks.append({"type": "details", details_key: rich_text(letter["title"]), "blocks": inner})
    if post.get("outro"):
        blocks += text_to_blocks(post["outro"])
    if len(file_ids) > 1:
        blocks.append(photo(file_ids[1]))
    blocks.append({"type": "buttons", "align": "center", "buttons": [
        {"text": b["text"], "url": b["url"]} for b in post["buttons"]]})
    return {"is_rtl": True, "blocks": blocks}


def envelope_message(post, file_ids, photo_style="block", details_key="summary", photo_inside=True,
                     quotes="pullquote"):
    """Envelope post. With split: true the two pictures are the top and bottom halves of one
    envelope, and the folding block «دوس وافتح الظرف» sits between them and holds the letter.
    Otherwise the second picture (the opened envelope) goes inside the folding block.
    details_key None sends the closest version without a folding block."""
    def photo(fid):
        block = {"type": "photo", "photo": {"type": "photo", "media": fid}}
        return block if photo_style == "block" else {"type": "slideshow", "blocks": [block]}

    letter = []
    if post.get("greeting"):
        letter.append(bold_paragraph(post["greeting"]))
    if post.get("text"):
        letter += [{"type": "paragraph", "text": rich_text(t)} for t in post["text"].strip().split("\n\n")]
    for item in post["letters"]:
        letter.append(bold_paragraph(item["title"]))
        if quotes == "pullquote":
            letter.append({"type": "pullquote", "text": rich_text(item["quote"]), "credit": rich_text(item["by"])})
        else:
            letter.append({"type": "paragraph", "text": rich_text(item["quote"])})
            letter.append({"type": "paragraph", "text": [{"type": "bold", "text": "— " + item["by"]}]})
    if post.get("outro"):
        letter += text_to_blocks(post["outro"])
    blocks = [photo(file_ids[0])]
    second = [photo(file_ids[1])] if len(file_ids) > 1 else []
    if details_key is None:
        blocks += second + letter if not post.get("split") else letter + second
    elif photo_inside and not post.get("split"):
        blocks.append({"type": "details", details_key: rich_text(post["summary"]), "blocks": second + letter})
    else:
        blocks.append({"type": "details", details_key: rich_text(post["summary"]), "blocks": letter})
        blocks += second
    buttons = []
    for b in post["buttons"]:
        button = {"text": b["text"], "url": b["url"]}
        if b.get("style") and quotes != "plain-nostyle":
            button["style"] = b["style"]
        buttons.append(button)
    blocks.append({"type": "buttons", "align": "center", "buttons": buttons})
    return {"is_rtl": True, "blocks": blocks}


def envelope_variants(post):
    """Forms to try in turn; a refused form sends nothing."""
    inside = [False] if post.get("split") else [True, False]
    forms = [(s, k, i, q) for q in ("pullquote", "plain", "plain-nostyle") for i in inside
             for s in ("block", "slideshow") for k in ("summary",)]
    return forms + [("block", None, True, "plain-nostyle")]


LETTER_VARIANTS = [("block", "summary"), ("block", "title"), ("block", "header"),
                   ("slideshow", "summary"), ("slideshow", "title"), ("slideshow", "header"),
                   ("block", "quote"), ("slideshow", "quote")]


def render(post_id, outdir):
    config = load_config()
    post = find_post(config, post_id)
    check_post(post)
    n = days_left(config, post)
    out = Path(outdir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    langs = card_langs(post)
    if post.get("images"):
        # Ready-made images (for example a carousel) are sent as they are, in order.
        langs = ()
        for i, path in enumerate(post["images"], 1):
            shutil.copyfile(ROOT / path, out / f"card-{i}.png")
            print(f"Copied {path} as card-{i}.png")
    if post.get("layout") == "envelope":
        preview = envelope_message(post, ["<card-1>", "<card-2>"])
        (out / "blocks.json").write_text(json.dumps(preview, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Post {post_id}: {len(preview['blocks'])} blocks (envelope)")
        return
    if post.get("layout") == "letters":
        langs = ()
        chrome = chrome_binary()
        for i, side in enumerate(("front", "back"), 1):
            page = out / f"envelope-{side}.html"
            page.write_text(envelope_html(side, post), encoding="utf-8")
            png = out / f"card-{i}.png"
            subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                            "--window-size=1080,1350", "--force-device-scale-factor=1",
                            "--virtual-time-budget=9000", f"--screenshot={png}", page.as_uri()],
                           check=True, capture_output=True)
            if not png.exists():
                sys.exit(f"Envelope {side} was not rendered")
            print(f"Rendered {png.name} ({side})")
        preview = letters_message(post, ["<card-1>", "<card-2>"])
        (out / "blocks.json").write_text(json.dumps(preview, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Post {post_id}: {len(preview['blocks'])} blocks (letters)")
        return
    chrome = chrome_binary() if langs else None
    for lang in langs:
        page = out / f"card-{lang}.html"
        page.write_text(card_html(lang, post["cards"][lang], n), encoding="utf-8")
        png = out / f"card-{lang}.png"
        subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                        "--window-size=1080,1350", "--force-device-scale-factor=1",
                        "--virtual-time-budget=9000", f"--screenshot={png}", page.as_uri()],
                       check=True, capture_output=True)
        if not png.exists():
            sys.exit(f"Card {lang} was not rendered")
        print(f"Rendered {png.name}")
    names = [f"<card-{i}>" for i in range(1, len(post.get("images") or []) + 1)] or [f"<card-{lang}>" for lang in langs]
    preview = build_message(post, names, n)
    (out / "blocks.json").write_text(json.dumps(preview, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Post {post_id}: {len(preview['blocks'])} blocks, due {post_time(config, post):%Y-%m-%d %H:%M} Moscow")


# ---------- telegram ----------

class TelegramError(Exception):
    pass


def api(token, method, payload=None, files=None, retry_send=False):
    url = f"https://api.telegram.org/bot{token}/{method}"
    if files:
        boundary = uuid.uuid4().hex
        body = b""
        for key, value in (payload or {}).items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n"
                     f"{value}\r\n").encode()
        for key, path in files.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"; "
                     f"filename=\"{Path(path).name}\"\r\nContent-Type: image/png\r\n\r\n").encode()
            body += Path(path).read_bytes() + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    else:
        body = json.dumps(payload or {}, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json"}
    # The runner's connection to Telegram sometimes resets. Calls that send
    # nothing to a chat are retried; a send is tried once, after a retried
    # check that the connection works, so a reset can't post something twice.
    if method in SENDS and not retry_send:
        api(token, "getMe")
        attempts = 1
    else:
        attempts = 5
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
            break
        except urllib.error.HTTPError as err:
            data = json.loads(err.read().decode() or "{}")
            break
        except (urllib.error.URLError, ConnectionError, TimeoutError) as err:
            if attempt + 1 == attempts:
                raise
            print(f"{method}: connection problem ({err}), trying again")
            time.sleep(4 * (attempt + 1))
    if not data.get("ok"):
        raise TelegramError(f"{method}: {data.get('description', 'unknown error')}")
    return data["result"]


def find_slideshow(node):
    if isinstance(node, dict):
        if any(isinstance(v, str) and "slideshow" in v.lower() for v in node.values()):
            return node
        if any("slideshow" in str(k).lower() for k in node):
            return node
        children = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = find_slideshow(child)
        if found is not None:
            return found
    return None


def count_photos(node):
    """Count photos: a list of sizes, or a dict holding file_id, counts as one."""
    if isinstance(node, list):
        if node and all(isinstance(x, dict) and "file_id" in x for x in node):
            return 1
        return sum(count_photos(x) for x in node)
    if isinstance(node, dict):
        if "file_id" in node:
            return 1
        return sum(count_photos(v) for v in node.values())
    return 0


def channel_owner_id(token, channel_id):
    admins = api(token, "getChatAdministrators", {"chat_id": channel_id})
    for admin in admins:
        if admin.get("status") == "creator":
            return admin["user"]["id"]
    sys.exit("Could not find the channel owner")


def publish(post_id, outdir, private_preview=False):
    """private_preview sends the post only to the channel owner's private chat
    with the bot. Nothing goes to the channel and nothing is recorded as sent."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")
    config = load_config()
    post = find_post(config, post_id)
    check_post(post)
    out = Path(outdir).resolve()

    me = api(token, "getMe")
    if me.get("username") != config.get("bot_username"):
        sys.exit(f"Wrong bot: expected @{config.get('bot_username')}")

    if private_preview:
        chat_id = channel_owner_id(token, config["chat_id"])
        due = datetime.now(TZ)
    else:
        if not post.get("approved"):
            sys.exit(f"Post {post_id} is not approved")
        if post.get("kind") == "instagram":
            sys.exit(f"Post {post_id} is for Instagram only")
        sent = load_sent()
        if post_id in sent:
            print(f"Post {post_id} was already sent")
            return
        chat_id = config["chat_id"]
        due = post_time(config, post)
        wait = (due - datetime.now(TZ)).total_seconds()
        if wait > 0:
            print(f"Waiting {int(wait)} seconds until {due:%H:%M} Moscow")
            time.sleep(wait)
        # A long wait can leave the network cold. Check the connection with a
        # harmless call (retried) before anything is sent to the channel.
        for attempt in range(5):
            try:
                api(token, "getMe")
                break
            except (urllib.error.URLError, ConnectionError, TimeoutError) as err:
                print(f"Connection check {attempt + 1} failed: {err}")
                time.sleep(5 * (attempt + 1))
        else:
            raise TelegramError("Telegram could not be reached after the wait")

    created = []  # (chat, message id) of every message this run made, removed if anything fails
    try:
        # The cards are uploaded to the owner's private chat with the bot, never
        # to the channel, so an upload can be retried after a dropped connection
        # without leaving a stray photo in the channel. The file ids work in the
        # channel too.
        upload_chat = chat_id if private_preview else channel_owner_id(token, config["chat_id"])
        file_ids = []
        if post.get("layout") == "letters":
            card_files = [out / "card-1.png", out / "card-2.png"]
        elif post.get("images"):
            card_files = [out / f"card-{i}.png" for i in range(1, len(post["images"]) + 1)]
        else:
            card_files = [out / f"card-{lang}.png" for lang in card_langs(post)]
        for card_file in card_files:
            msg = api(token, "sendPhoto", {"chat_id": upload_chat, "disable_notification": "true"},
                      files={"photo": card_file}, retry_send=True)
            created.append((upload_chat, msg["message_id"]))
            biggest = max(msg["photo"], key=lambda p: p.get("width", 0) * p.get("height", 0))
            file_ids.append(biggest["file_id"])
        for item in list(created):
            api(token, "deleteMessage", {"chat_id": item[0], "message_id": item[1]})
            created.remove(item)

        n = days_left(config, post)
        if post.get("layout") == "envelope":
            result = None
            for photo_style, details_key, inside, quotes in envelope_variants(post):
                try:
                    result = api(token, "sendRichMessage", {"chat_id": chat_id, "rich_message":
                                 envelope_message(post, file_ids, photo_style, details_key, inside, quotes)})
                    print(f"Envelope sent with photo_style={photo_style}, folding={details_key}, quotes={quotes}")
                    break
                except TelegramError as err:
                    print(f"Refused (photo_style={photo_style}, folding={details_key}, quotes={quotes}): {err}")
            if result is None:
                raise TelegramError("no form of the envelope message was accepted")
            created.append((chat_id, result["message_id"]))
            photos = count_photos(result)
            if photos < len(file_ids):
                print("Reply structure:", json.dumps(_shape(result), ensure_ascii=False)[:3000])
                raise TelegramError(f"the sent message shows {photos} of {len(file_ids)} pictures")
            file_ids = []
        elif post.get("layout") == "letters":
            result = None
            for photo_style, details_key in LETTER_VARIANTS:
                try:
                    result = api(token, "sendRichMessage", {"chat_id": chat_id, "rich_message":
                                 letters_message(post, file_ids, photo_style, details_key)})
                    print(f"Letters sent with photo_style={photo_style}, letters as {details_key}")
                    break
                except TelegramError as err:
                    # A refused message sends nothing, so the next form can be tried.
                    print(f"Refused (photo_style={photo_style}, letters as {details_key}): {err}")
            if result is None:
                raise TelegramError("no form of the letters message was accepted")
            created.append((chat_id, result["message_id"]))
            photos = count_photos(result)
            if photos < len(file_ids):
                print("Reply structure:", json.dumps(_shape(result), ensure_ascii=False)[:3000])
                raise TelegramError(f"the sent message shows {photos} of {len(file_ids)} pictures")
            file_ids = []
        else:
            try:
                result = api(token, "sendRichMessage",
                             {"chat_id": chat_id, "rich_message": build_message(post, file_ids, n)})
            except TelegramError as first:
                if "\n> " not in "\n" + post["text"]:
                    raise
                # Nothing was sent. Try once more with the quotes as plain paragraphs.
                print(f"Pullquote was refused ({first}); sending with plain paragraphs")
                result = api(token, "sendRichMessage",
                             {"chat_id": chat_id, "rich_message": build_message(post, file_ids, n, pullquote=False)})
            created.append((chat_id, result["message_id"]))
            slideshow = find_slideshow(result)
            photos = count_photos(slideshow) if slideshow is not None else 0
            if file_ids and photos < len(file_ids):
                print("Reply structure:", json.dumps(_shape(result), ensure_ascii=False)[:3000])
                raise TelegramError(f"the sent message shows {photos} of {len(file_ids)} cards in the slideshow")
    except Exception as err:
        for chat, message_id in created:
            try:
                api(token, "deleteMessage", {"chat_id": chat, "message_id": message_id})
            except Exception:
                print(f"Could not delete message {message_id}")
        sys.exit(f"Post {post_id} was not published: {err}")

    if private_preview:
        print(f"Private preview of {post_id} sent to the channel owner (message {result['message_id']})")
        return
    sent[post_id] = {"message_id": result["message_id"], "due": f"{due:%Y-%m-%d %H:%M}",
                     "sent_at": f"{datetime.now(TZ):%Y-%m-%d %H:%M}"}
    save_sent(sent)
    print(f"Published {post_id}: message {result['message_id']}")


PRIVATE_KEYS = {"chat", "from", "sender_chat", "author_signature", "id", "user"}


def _shape(node, depth=0):
    """The reply's structure with long values cut, for debugging. Chat and user
    ids are left out, since the run logs are public."""
    if depth > 8:
        return "…"
    if isinstance(node, dict):
        return {k: ("…" if k in PRIVATE_KEYS else _shape(v, depth + 1)) for k, v in node.items()}
    if isinstance(node, list):
        return [_shape(v, depth + 1) for v in node[:4]]
    if isinstance(node, str) and len(node) > 40:
        return node[:40] + "…"
    return node


# ---------- due ----------

def due():
    config = load_config()
    sent = load_sent()
    now = datetime.now(TZ)
    for post in config.get("posts") or []:
        pid = str(post.get("id") or "")
        if not pid or pid in sent or not post.get("approved") or post.get("kind") == "instagram":
            continue
        when = post_time(config, post)
        if when - EARLY <= now <= when + LATE:
            print(pid)
            return
        if now > when + LATE and when.date() >= (now - timedelta(days=2)).date():
            print(f"Missed: {pid} was due {when:%Y-%m-%d %H:%M}", file=sys.stderr)



def edit(post_id, outdir):
    """Edit an envelope post already in the channel in place (no new message, no
    notification): the pictures are uploaded again to the owner's private chat for
    their file ids, then the message is rebuilt from posts.yaml."""
    config = load_config()
    post = find_post(config, post_id)
    check_post(post)
    sent = load_sent()
    if post_id not in sent:
        sys.exit(f"{post_id} was never sent, nothing to edit")
    if post.get("text_only"):
        message_id = sent[post_id]["message_id"]
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            sys.exit("TELEGRAM_BOT_TOKEN secret is empty")
        api(token, "editMessageText", {"chat_id": config["chat_id"], "message_id": message_id,
            "rich_message": build_message(post, [])})
        print(f"Edited {post_id} (message {message_id})")
        return
    if post.get("layout") != "envelope":
        sys.exit("edit supports envelope and text-only posts only")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN secret is empty")
    out = Path(outdir).resolve()
    owner = channel_owner_id(token, config["chat_id"])
    file_ids = []
    for i in range(1, len(post["images"]) + 1):
        msg = api(token, "sendPhoto", {"chat_id": owner, "disable_notification": "true"},
                  files={"photo": out / f"card-{i}.png"}, retry_send=True)
        biggest = max(msg["photo"], key=lambda p: p.get("width", 0) * p.get("height", 0))
        file_ids.append(biggest["file_id"])
        api(token, "deleteMessage", {"chat_id": owner, "message_id": msg["message_id"]})
    message_id = sent[post_id]["message_id"]
    for photo_style, details_key, inside, quotes in envelope_variants(post):
        try:
            api(token, "editMessageText", {"chat_id": config["chat_id"], "message_id": message_id,
                "rich_message": envelope_message(post, file_ids, photo_style, details_key, inside, quotes)})
            print(f"Edited {post_id} (message {message_id}) with quotes={quotes}")
            return
        except TelegramError as err:
            print(f"Edit refused (quotes={quotes}): {err}")
    sys.exit("no form of the edit was accepted")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "due":
        due()
    elif cmd == "render" and len(sys.argv) == 4:
        render(sys.argv[2], sys.argv[3])
    elif cmd == "publish" and len(sys.argv) == 4:
        publish(sys.argv[2], sys.argv[3])
    elif cmd == "dm" and len(sys.argv) == 4:
        publish(sys.argv[2], sys.argv[3], private_preview=True)
    elif cmd == "edit" and len(sys.argv) == 4:
        edit(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)
