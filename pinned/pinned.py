"""Daily upkeep of the pinned opportunities post (message 888) on the Athar channel.

Commands:
  build OUT           build the post from pinned/entries.yaml, check every link,
                      compare with the athar.ac listing, write OUT/post.html,
                      OUT/message.json and OUT/report.md (no Telegram calls)
  check               confirm the bot is @myathar_bot and may edit channel posts
  dm OUT [STYLE]      send the built post only to the owner's private chat
  edit OUT            wait until update_time, then editMessageText on the pinned post

The bot token comes only from TELEGRAM_BOT_TOKEN (a GitHub Actions secret).
It is never printed or written anywhere.
"""

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, date
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent
TZ = ZoneInfo("Europe/Moscow")
LIMIT = 4096
UA = "Mozilla/5.0 (compatible; athar-telegram pinned-post check)"
MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو",
          "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
LEVELS = [("bachelor", "🎓", "بكالوريوس"), ("master", "🎓", "ماجستير"), ("phd", "🎓", "دكتوراه")]
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


STYLES = ("names", "links")


def write_entries(data):
    order = {"bachelor": 0, "master": 1, "phd": 2}
    data["entries"].sort(key=lambda e: (order[e["level"]], str(e["closes"])))
    head = (ROOT / "entries.yaml").read_text(encoding="utf-8").split("entries:")[0]
    body = yaml.safe_dump({k: v for k, v in data.items()}, allow_unicode=True, sort_keys=False, width=200)
    (ROOT / "entries.yaml").write_text(head + body, encoding="utf-8")


def load(name):
    data = yaml.safe_load((ROOT / name).read_text(encoding="utf-8")) or {}
    if name == "config.yaml" and os.environ.get("OWNER_ID"):
        data["owner_id"] = int(os.environ["OWNER_ID"])   # kept as a secret in a public repo
    return data


def today():
    return datetime.now(TZ).date()


def ar_date(d, with_year=False):
    s = f"{d.day} {MONTHS[d.month - 1]}"
    return f"{s} {d.year}" if with_year else s


def days_left_phrase(n):
    if n <= 0:
        return "آخر يوم النهارده"
    if n == 1:
        return "باقي يوم"
    if n == 2:
        return "باقي يومين"
    return f"باقي {n} أيام" if n <= 10 else f"باقي {n} يوم"


def tg_len(text):
    """Telegram counts message length in UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2


# ---------- link checks ----------

def fetch(url, method="GET", timeout=30):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, (r.read() if method == "GET" else b"")


def link_status(url, cache={}, tries=3, timeout=30):
    if url in cache:
        return cache[url]
    status, last = 0, ""
    for attempt in range(tries):
        try:
            status, _ = fetch(url, "HEAD", timeout)
            if status == 200:
                break
        except urllib.error.HTTPError as e:
            status, last = e.code, str(e.code)
            if e.code in (403, 405):   # some sites refuse HEAD: try GET
                try:
                    status, _ = fetch(url, "GET", timeout)
                    if status == 200:
                        break
                except urllib.error.HTTPError as e2:
                    status = e2.code
                except Exception as e2:
                    last = type(e2).__name__
        except Exception as e:
            status, last = 0, type(e).__name__
        if attempt < tries - 1:
            time.sleep(3)
    cache[url] = (status, last)
    return cache[url]


# ---------- athar.ac listing ----------

class Cards(HTMLParser):
    """Collects the text of every link to an opportunity page, with the h2 above it."""

    def __init__(self):
        super().__init__()
        self.cards, self.section = [], ""
        self._href, self._buf, self._in_h2, self._h2 = None, [], False, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "h2":
            self._in_h2, self._h2 = True, []
        if tag == "a" and re.match(r"^(https://athar\.ac)?/opportunities/[^?#]+/$", a.get("href") or ""):
            self._href, self._buf = a["href"], []

    def handle_endtag(self, tag):
        if tag == "h2" and self._in_h2:
            self._in_h2, self.section = False, " ".join("".join(self._h2).split())
        if tag == "a" and self._href:
            text = " ".join("".join(self._buf).split())
            path = re.sub(r"^https://athar\.ac", "", self._href)
            self.cards.append({"path": path, "section": self.section, "text": text})
            self._href = None

    def handle_data(self, data):
        if self._in_h2:
            self._h2.append(data)
        if self._href:
            self._buf.append(data)


def parse_ar_date(s):
    s = s.translate(AR_DIGITS)
    m = re.search(r"(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})", s)
    if not m:
        return None
    return date(int(m.group(3)), MONTHS.index(m.group(2)) + 1, int(m.group(1)))


def card_closes(text):
    for pat in (r"تُغلق في\s*([^*·]+?\d{4})", r"حتى إغلاق التقديم\s*([^*·]+?\d{4})"):
        m = re.search(pat, text.translate(AR_DIGITS))
        if m:
            return parse_ar_date(m.group(1))
    return None


CLOSED = ("أُغلق التسجيل", "انتهى التسجيل", "انتهى تسجيل", "انتهى موسم", "عدّت")


class Detail(HTMLParser):
    """An athar.ac opportunity page: its h1 title, its visible text and its links."""

    def __init__(self):
        super().__init__()
        self.h1s, self.title, self.text, self.links = [], "", [], []
        self._in_h1, self._in_title, self._href, self._buf, self._skip = False, False, None, [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "h1":
            self._in_h1 = True
            self.h1s.append("")
        if tag == "title":
            self._in_title = True
        if tag == "a":
            self._href, self._buf = dict(attrs).get("href") or "", []

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag == "h1":
            self._in_h1 = False
        if tag == "title":
            self._in_title = False
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._buf).split())))
            self._href = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip:
            return
        if self._in_h1:
            self.h1s[-1] += data
        if self._href is not None:
            self._buf.append(data)
        self.text.append(data)


LEVEL_WORDS = {"بكالوريوس": "bachelor", "ماجستير": "master", "دكتوراه": "phd"}


def read_detail(url):
    """What the opportunity's own athar.ac page says, plus whether its official page answers 200."""
    status, body = fetch(url)
    d = Detail()
    d.feed(body.decode("utf-8", "replace"))
    text = " ".join("".join(d.text).split())
    title = next((" ".join(h.split()) for h in d.h1s if h.strip()), "")
    if not title:
        title = re.split(r"\s[—|]\s", " ".join(d.title.split()))[0]
    after = text[text.find(title) + len(title):][:1500] if title and title in text else text[:3000]
    closes = card_closes(after)
    closed = any(k in after[:400] for k in CLOSED) and not (closes and "مفتوحة" in after[:400])
    level = None
    m = re.search(r"·\s*(بكالوريوس|ماجستير|دكتوراه)", after[:1500])
    if m:
        level = LEVEL_WORDS[m.group(1)]
    official = None
    for href, label in d.links:
        if ("المصدر الرسمي" in label or "الموقع الرسمي" in label) and href.startswith("http") \
                and "athar.ac" not in href.split("/")[2]:
            official = href
            break
    # official sites are often slow or closed to servers abroad: one quick try
    off_status = link_status(official, tries=1, timeout=12)[0] if official else 0
    confirmed = "موعد مؤكَّد من المصدر الرسمي" in after[:1500]
    i = text.find("لمن هذه الفرصة")
    who = text[i + 15:i + 315] if i >= 0 else ""
    if not level and who:
        if "دكتوراه" in who or "أسبيرانتورا" in who:
            level = "phd"
        elif "ماجستير" in who or "طلاب البكالوريوس" in who or "طلبة البكالوريوس" in who:
            level = "master"
        elif any(w in who for w in ("الصفوف", "الصف ", "المدارس", "المدرسة", "مدرسي")):
            level = "bachelor"
    return {"title": title, "who": who, "closes": closes, "closed": closed, "level": level, "confirmed": confirmed,
            "official": official, "official_status": off_status}


def read_listing(url):
    status, body = fetch(url)
    p = Cards()
    p.feed(body.decode("utf-8", "replace"))
    return p.cards


# ---------- building ----------

def live_entries(entries, day):
    keep, gone = [], []
    for e in entries:
        closes = date.fromisoformat(str(e["closes"]))
        (keep if closes >= day else gone).append(e)
    return keep, gone


def entry_line(e, day, style):
    closes = date.fromisoformat(str(e["closes"]))
    n = (closes - day).days
    name = html.escape(e["name"])
    url = html.escape(e["url"], quote=True)
    if style == "names":
        name = f'<a href="{url}">{name}</a>'
    when = f"حتى {ar_date(closes, closes.year != day.year)}"
    if n <= 7:
        when = f"<b>{when} · {days_left_phrase(n)}</b> 🔥"
    note = f" · {html.escape(e['note'])}" if e.get("note") else ""
    line = f"🔹 <b>{name}</b>\n      ⏳ {when}{note}"
    if style == "links":
        line += f'\n      🔗 <a href="{url}">صفحة الفرصة والتقديم</a>'
    return line


def build_text(cfg, entries, day, style):
    parts = ["📌 <b>المنح والأولمبيادات المفتوحة دلوقتي</b>",
             "كل الفرص اللي التقديم فيها لسه مفتوح على أثر، مرتبة من الأقرب للأبعد."]
    parts.append("👇 دوس على القسم يفتح" + ("، ودوس على اسم الفرصة توصل لصفحتها." if style == "names"
                                         else "، وتحت كل فرصة لينك لصفحتها."))
    counts = {}
    for key, icon, title in LEVELS:
        group = sorted((e for e in entries if e["level"] == key), key=lambda e: str(e["closes"]))
        counts[key] = len(group)
        if not group:
            continue
        lines = [f"<b>{icon} {title} · {len(group)} فرصة</b>"] + [entry_line(e, day, style) for e in group]
        parts.append("<blockquote expandable>" + "\n".join(lines) + "</blockquote>")
    if cfg.get("quota_note"):
        parts.append("⚠️ " + html.escape(cfg["quota_note"]))
    parts.append(f"🗓 آخر مراجعة: {ar_date(day, True)}")
    return "\n\n".join(parts), counts


def build_buttons(cfg, entries, style):
    rows = []
    if style == "buttons":
        for key, _, title in LEVELS:
            group = sorted((e for e in entries if e["level"] == key), key=lambda e: str(e["closes"]))
            row = []
            for e in group:
                row.append({"text": f"{title} · {e['button']}", "url": e["url"]})
                if len(row) == 2:
                    rows.append(row)
                    row = []
            if row:
                rows.append(row)
    rows.append([{"text": "🌐 القايمة الكاملة على أثر", "url": cfg["listing_url"]}])
    return rows


def plain(html_text):
    return html.unescape(re.sub(r"<[^>]+>", "", html_text))


def fit(cfg, entries, day, style):
    """Build the text; if it is over Telegram's limit, drop notes first. Never drop entries."""
    text, counts = build_text(cfg, entries, day, style)
    steps = []
    if tg_len(plain(text)) > LIMIT:
        steps.append("notes dropped to fit")
        text, counts = build_text(cfg, [{**e, "note": None} for e in entries], day, style)
    if tg_len(plain(text)) > LIMIT:
        steps.append("names shortened to fit")
        text, counts = build_text(cfg, [{**e, "note": None, "name": e["button"]} for e in entries], day, style)
    return text, counts, steps


def build(out, day=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cfg, data = load("config.yaml"), load("entries.yaml")
    day = day or today()
    entries, gone = live_entries(data["entries"], day)
    problems, notes = [], []

    # 1) every link that appears in the post must answer 200
    urls = sorted({e["url"] for e in entries} | {cfg["listing_url"]})
    link_report = {}
    for u in urls:
        status, why = link_status(u)
        link_report[u] = status
        if status != 200:
            problems.append(f"link {u} answered {status or why}")

    # 2) the athar.ac listing, then each opportunity's own athar.ac page and its official page
    try:
        cards = read_listing(cfg["listing_url"])
    except Exception as e:
        cards = []
        problems.append(f"could not read the athar.ac listing: {type(e).__name__}")
    by_path = {}
    for c in cards:
        by_path.setdefault(c["path"], []).append(c)
    changes = {"added": [], "removed": [], "dates": []}
    kept = []
    for e in entries:
        path = re.sub(r"^https://athar\.ac", "", e["url"])
        try:
            d = read_detail(e["url"])
        except Exception as ex:
            notes.append(f"{e['name']}: could not read its athar.ac page ({type(ex).__name__})")
            kept.append(e)
            continue
        if d["closed"]:
            changes["removed"].append(f"{e['name']}: its athar.ac page says registration is closed")
            continue
        if d["closes"] and d["closes"] >= day and d["closes"].isoformat() != str(e["closes"]):
            changes["dates"].append(f"{e['name']}: {e['closes']} → {d['closes'].isoformat()}")
            e["closes"] = d["closes"].isoformat()
        if d["official_status"] in (404, 410) or d["official_status"] >= 500 or not d["official"]:
            notes.append(f"{e['name']}: official page {d['official'] or 'not linked'} answered {d['official_status']}")
        if cards and path not in by_path:
            notes.append(f"{e['name']}: no longer on the athar.ac listing")
        kept.append(e)
    entries = kept

    tracked = {re.sub(r"^https://athar\.ac", "", e["url"]) for e in data["entries"]}
    skip = set(data.get("skip") or [])
    include = data.get("include") or {}   # paths the owner asked to add even without an official-page check
    candidates = []
    for path, cs in by_path.items():
        if path in tracked or path in skip:
            continue
        c = next((c for c in cs if (card_closes(c["text"]) or day) >= day and "مفتوحة" in c["text"]
                  and card_closes(c["text"])), None)
        if not c:
            continue
        url = "https://athar.ac" + path
        try:
            d = read_detail(url)
        except Exception as ex:
            candidates.append({"path": path, "why": f"page not readable ({type(ex).__name__})"})
            continue
        level = (include.get(path) if include.get(path) not in (None, "auto") else None) or d["level"] or next((v for k, v in LEVEL_WORDS.items() if k in c["section"]), None) \
            or next((v for k, v in LEVEL_WORDS.items() if k in d["title"]), None)
        why = None
        if d["closed"] or not d["closes"] or d["closes"] < day:
            why = "its own page shows no open closing date"
        elif d["official_status"] != 200 and not d["confirmed"] and path not in include:
            why = (f"official page {d['official'] or 'not linked'} answered {d['official_status']}, "
                   "and athar.ac doesn't mark the date as confirmed from the official source")
        elif not level or not d["title"]:
            why = "could not tell its level or name"
        elif link_status(url)[0] != 200:
            why = "its athar.ac page did not answer 200"
        if why:
            candidates.append({"path": path, "why": why, "title": d["title"], "level": level, "who": d["who"][:200],
                               "section": c["section"], "official_status": d["official_status"],
                               "confirmed": d["confirmed"]})
            continue
        new = {"level": level, "closes": d["closes"].isoformat(), "button": d["title"][:28],
               "name": d["title"], "url": url, "added": day.isoformat()}
        entries.append(new)
        data["entries"].append(new)
        changes["added"].append(f"{d['title']} ({level}, until {new['closes']})")

    # keep entries.yaml in step: closed ones out, new ones in, dates updated
    live_urls = {e["url"] for e in entries}
    data["entries"] = [e for e in data["entries"] if e["url"] in live_urls]
    write_entries(data)

    results = {}
    for style in [cfg.get("style", "names")]:   # only the style the post uses
        text, counts, steps = fit(cfg, entries, day, style)
        length = tg_len(plain(text))
        if length > LIMIT:
            problems.append(f"{style}: {length} characters, over the {LIMIT} limit even after shortening")
        msg = {"chat_id": cfg["chat_id"], "message_id": cfg["message_id"], "text": text,
               "parse_mode": "HTML", "link_preview_options": {"is_disabled": True},
               "reply_markup": {"inline_keyboard": build_buttons(cfg, entries, style)}}
        (out / f"message-{style}.json").write_text(json.dumps(msg, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / f"post-{style}.html").write_text(text, encoding="utf-8")
        results[style] = {"length": length, "counts": counts, "steps": steps,
                          "buttons": sum(len(r) for r in msg["reply_markup"]["inline_keyboard"])}

    report = {"day": day.isoformat(), "entries": len(entries), "results": results,
              "removed_closed": [f"{e['name']} ({e['level']}, closed {e['closes']})" for e in gone],
              "problems": problems, "notes": notes, "candidates": candidates, "changes": changes, "links": link_report,
              "listing_cards": len(cards)}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("day", "entries", "results", "problems")}, ensure_ascii=False))
    return report


# ---------- Telegram ----------

def api(method, payload):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN secret is empty")
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",
                                 data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            return json.load(e)
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(10)


def owner_id(cfg):
    """The OWNER_ID secret if set, else the channel's creator as Telegram reports it."""
    if cfg.get("owner_id"):
        return cfg["owner_id"]
    admins = api("getChatAdministrators", {"chat_id": cfg["chat_id"]}).get("result", [])
    creator = [a["user"]["id"] for a in admins if a.get("status") == "creator"]
    cfg["owner_id"] = creator[0] if creator else 0
    return cfg["owner_id"]


def check():
    cfg = load("config.yaml")
    me = api("getMe", {})
    if not me.get("ok") or me["result"]["username"] != cfg["bot_username"]:
        sys.exit("Wrong bot or bad token")
    m = api("getChatMember", {"chat_id": cfg["chat_id"], "user_id": me["result"]["id"]})
    r = m.get("result") or {}
    print("Bot @%s | status %s | can_edit_messages %s" % (me["result"]["username"], r.get("status"),
                                                          r.get("can_edit_messages")))
    if r.get("status") != "administrator" or not r.get("can_edit_messages"):
        sys.exit("The bot can't edit channel posts")
    owner = api("getChatAdministrators", {"chat_id": cfg["chat_id"]})
    creator = [a["user"]["id"] for a in owner.get("result", []) if a.get("status") == "creator"]
    if not creator:
        sys.exit("Could not find the channel's creator")
    if cfg.get("owner_id") and creator[0] != cfg["owner_id"]:
        sys.exit("OWNER_ID is not the channel's creator")
    print("Owner check passed")


def dm(out, styles):
    cfg = load("config.yaml")
    report = json.loads((Path(out) / "report.json").read_text(encoding="utf-8"))
    for style in styles:
        msg = json.loads((Path(out) / f"message-{style}.json").read_text(encoding="utf-8"))
        msg.pop("message_id")
        msg["chat_id"] = owner_id(cfg)
        r = api("sendMessage", msg)
        if not r.get("ok"):
            sys.exit(f"sendMessage to the owner failed ({style}): {r.get('description')}")
        print(f"Private preview {style}: message {r['result']['message_id']}, "
              f"{report['results'][style]['length']} characters")


def alert(text):
    cfg = load("config.yaml")
    api("sendMessage", {"chat_id": owner_id(cfg), "text": text, "link_preview_options": {"is_disabled": True}})


def edit(out):
    cfg = load("config.yaml")
    report = json.loads((Path(out) / "report.json").read_text(encoding="utf-8"))
    state_file = ROOT / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    scheduled = os.environ.get("GITHUB_EVENT_NAME") == "schedule"
    if scheduled and state.get("last_edit_day") == report["day"]:
        print("Already updated today")
        return
    style = cfg.get("style", "names")
    if report["problems"]:
        alert("⚠️ البوست المثبت 888 ما اتحدّثش النهارده، وفضل زي ما هو:\n- " + "\n- ".join(report["problems"]))
        sys.exit("Not edited: " + "; ".join(report["problems"]))
    msg = json.loads((Path(out) / f"message-{style}.json").read_text(encoding="utf-8"))
    r = api("editMessageText", msg)
    if not r.get("ok") and "not modified" not in (r.get("description") or ""):
        alert("⚠️ تعديل البوست المثبت 888 فشل: " + (r.get("description") or "unknown"))
        sys.exit("editMessageText failed: " + (r.get("description") or ""))
    res = r.get("result") or {}
    kinds = {e.get("type") for e in res.get("entities", [])} if res else {"expandable_blockquote"}
    if "expandable_blockquote" not in kinds:
        alert("⚠️ البوست 888 اتعدّل بس الأقسام القابلة للفتح ما ظهرتش. محتاج مراجعة.")
    if scheduled:
        state["last_edit_day"] = report["day"]
    state.update({"last_length": report["results"][style]["length"],
                  "last_entries": report["entries"]})
    ch = report.get("changes", {})
    done = [f"اتضافت: {x}" for x in ch.get("added", [])] + [f"اتشالت: {x}" for x in ch.get("removed", [])] \
        + [f"ميعاد اتغيّر: {x}" for x in ch.get("dates", [])]
    if done:
        alert("✅ البوست المثبت اتحدّث:\n- " + "\n- ".join(done))
    seen = set(state.get("alerted", []))
    look = [n for n in report["notes"] if n not in seen]
    look += [f"not added {c['path']}: {c['why']}" for c in report["candidates"]
             if f"not added {c['path']}: {c['why']}" not in seen]
    if look:
        alert("ℹ️ حاجات محتاجة نظرة منك في البوست المثبت:\n- " + "\n- ".join(look))
        state["alerted"] = sorted(seen | set(look))
    state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n")
    print(f"Edited message {cfg['message_id']}: {report['entries']} entries, "
          f"{report['results'][style]['length']} characters")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "build":
        build(sys.argv[2])
    elif cmd == "check":
        check()
    elif cmd == "dm":
        dm(sys.argv[2], sys.argv[3:] or [load("config.yaml").get("style", "names")])
    elif cmd == "edit":
        edit(sys.argv[2])
    else:
        sys.exit(__doc__)
