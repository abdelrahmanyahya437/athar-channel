"""athar.ac -> archive/pages/{ar,en,ru}/<path>.md (+ archive/pdf-text/*.txt), the layout that the
support bot's scripts/build_knowledge.py reads. Only public pages from the site's own sitemap."""
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

import html2text
from bs4 import BeautifulSoup

SITE = "https://athar.ac"
KEEP = ("opportunities", "guides", "universities", "tutors", "app", "majors", "about", "m")
UA = {"User-Agent": "Mozilla/5.0 (compatible; AtharSupportBotSnapshot/1.0)"}
out = sys.argv[1] if len(sys.argv) > 1 else "archive"


def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                print("failed", url, e)
                return None
            time.sleep(3)


def lang_and_rest(path):
    parts = [p for p in path.strip("/").split("/") if p]
    lang = "ar"
    if parts and parts[0] in ("en", "ru"):
        lang, parts = parts[0], parts[1:]
    return lang, parts


sitemap = (get(SITE + "/sitemap.xml") or b"").decode("utf-8", "ignore")
paths = sorted({urllib.parse.urlparse(u).path for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", sitemap)})
print(len(paths), "pages in the sitemap")
pdfs = set()
conv = html2text.HTML2Text()
conv.body_width = 0
conv.ignore_images = True
n = 0
for path in paths:
    lang, parts = lang_and_rest(path)
    if not parts or parts[0] not in KEEP:
        continue
    raw = get(SITE + path)
    if not raw:
        continue
    soup = BeautifulSoup(raw.decode("utf-8", "ignore"), "html.parser")
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form"]):
        t.decompose()
    for a in soup.find_all("a", href=True):
        h = urllib.parse.urljoin(SITE + path, a["href"])
        if h.lower().split("?")[0].endswith(".pdf") and urllib.parse.urlparse(h).netloc.endswith("athar.ac"):
            pdfs.add(h)
    title = (soup.title.get_text(" ", strip=True) if soup.title else "").strip()
    desc = soup.find("meta", attrs={"name": "description"})
    desc = (desc.get("content") or "").strip() if desc else ""
    main = soup.find("main") or soup.body or soup
    body = re.sub(r"\n\s*\n+", "\n\n", conv.handle(str(main))).strip()
    if len(body) < 80:
        continue
    name = "__".join(parts)
    os.makedirs(os.path.join(out, "pages", lang), exist_ok=True)
    with open(os.path.join(out, "pages", lang, name + ".md"), "w", encoding="utf-8") as f:
        f.write(f"---\nurl: {SITE}{path}\ntitle: {title}\nlang: {lang}\ndescription: {desc}\n---\n\n{body}\n")
    n += 1
    time.sleep(0.2)
print(n, "pages saved")
os.makedirs(os.path.join(out, "pdf-text"), exist_ok=True)
for url in sorted(pdfs):
    data = get(url)
    if not data:
        continue
    p = urllib.parse.urlparse(url).path.strip("/").split("/")
    name = "__".join(p[-2:])[:-4] if len(p) >= 2 else p[-1][:-4]
    tmp = "/tmp/x.pdf"
    open(tmp, "wb").write(data)
    txt = os.path.join(out, "pdf-text", re.sub(r"[^A-Za-z0-9_.-]+", "-", name) + ".txt")
    subprocess.run(["pdftotext", "-layout", tmp, txt], check=False)
print(len(pdfs), "pdfs")
