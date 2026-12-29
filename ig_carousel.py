"""Instagram carousel for a post: 1080x1350 slides with real photos, in the
Athar navy / gold / beige identity (Cairo titles, Tajawal body).

  fonts                              download Cairo and Tajawal into FONTS_DIR
  render POST_ID PHOTOS_DIR OUTDIR   draw the post's `instagram_slides` into
                                     OUTDIR/ig-1.png ... ig-N.png

PHOTOS_DIR holds the photos and credits.json from `ig_photos.py fetch`.
Fonts come from FONTS_DIR (default ./fonts): Cairo-VF.ttf and Tajawal-*.ttf.
An optional logo.png in PHOTOS_DIR is drawn next to the wordmark.
"""

import json
import os
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import publish as tg

W, H = 1080, 1350
NAVY = (7, 20, 38)
NAVY2 = (14, 37, 62)
GOLD = (200, 169, 107)
GOLD_L = (229, 205, 152)
BEIGE = (250, 247, 240)
MUTED = (213, 220, 230)
M = 96  # side margin

FONTS = Path(os.environ.get("FONTS_DIR", Path(__file__).resolve().parent / "fonts"))
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def cairo(size, weight="ExtraBold"):
    f = ImageFont.truetype(str(FONTS / "Cairo-VF.ttf"), size, layout_engine=ImageFont.Layout.RAQM)
    try:
        f.set_variation_by_name(weight)
    except Exception:  # noqa: BLE001
        pass
    return f


def tajawal(size, weight="Medium"):
    return ImageFont.truetype(str(FONTS / f"Tajawal-{weight}.ttf"), size, layout_engine=ImageFont.Layout.RAQM)


def rtl(draw, xy, text, font, fill, anchor="ra"):
    draw.text(xy, text, font=font, fill=fill, anchor=anchor, direction="rtl", language="ar")


def width(draw, text, font):
    return draw.textlength(text, font=font, direction="rtl", language="ar")


CYR = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
               ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r",
                "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"]))


def latin(text):
    """Cyrillic in Latin letters, because Tajawal (the credit font) has no Cyrillic."""
    out = []
    for ch in text or "":
        low = ch.lower()
        if low in CYR:
            t = CYR[low]
            out.append(t.capitalize() if ch != low else t)
        else:
            out.append(ch)
    return "".join(out)


def wrap(draw, text, font, maxw):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if width(draw, test, font) <= maxw or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def line_box(draw, x_right, y, text, font, fill):
    """Draw one right-aligned line with its top at y; return the y below it."""
    rtl(draw, (x_right, y), text, font, fill, anchor="ra")
    return y + int(font.size * 1.5)


def paragraph(draw, x_right, y, text, font, fill, maxw, leading=1.5):
    for line in wrap(draw, text, font, maxw):
        rtl(draw, (x_right, y), line, font, fill, anchor="ra")
        y += int(font.size * leading)
    return y


# ---------- photos ----------

def cover_crop(im, w, h, focus=0.5):
    r = max(w / im.width, h / im.height)
    im = im.resize((int(im.width * r + 0.5), int(im.height * r + 0.5)), Image.LANCZOS)
    left = int((im.width - w) * 0.5)
    top = int((im.height - h) * focus)
    return im.crop((left, top, left + w, top + h))


def gradient(w, h, stops):
    """stops: list of (pos 0..1, alpha 0..255) top to bottom, navy color."""
    g = Image.new("L", (1, h))
    for y in range(h):
        p = y / max(h - 1, 1)
        for (p0, a0), (p1, a1) in zip(stops, stops[1:]):
            if p0 <= p <= p1:
                a = a0 + (a1 - a0) * ((p - p0) / max(p1 - p0, 1e-6))
                g.putpixel((0, y), int(a))
                break
    alpha = g.resize((w, h))
    layer = Image.new("RGBA", (w, h), NAVY + (0,))
    layer.putalpha(alpha)
    return layer


def base_navy():
    im = Image.new("RGB", (W, H), NAVY)
    im = im.convert("RGB")
    d = ImageDraw.Draw(im, "RGBA")
    for r in range(0, 900, 6):  # soft glow top right
        a = max(0, 40 - r // 22)
        d.ellipse((W - 200 - r, -300 - r, W + 400 + r, 300 + r), outline=(20, 51, 80, a), width=6)
    for x in range(0, W, 90):
        d.line((x, 0, x, H), fill=GOLD + (14,))
    for y in range(0, H, 90):
        d.line((0, y, W, y), fill=GOLD + (14,))
    return im


class Deck:
    def __init__(self, post_id, photos_dir, outdir):
        config = tg.load_config()
        self.post = tg.find_post(config, post_id)
        spec = self.post.get("instagram_slides") or {}
        self.slides = spec.get("slides") or []
        if not self.slides:
            sys.exit(f"Post {post_id} has no instagram_slides")
        self.photos = Path(photos_dir)
        self.out = Path(outdir)
        self.out.mkdir(parents=True, exist_ok=True)
        credits_file = self.photos / "credits.json"
        self.credits = {c["title"].replace(" ", "_"): c for c in
                        (json.loads(credits_file.read_text(encoding="utf-8")) if credits_file.exists() else [])}
        logo = self.photos / "logo.png"
        svg = Path(__file__).resolve().parent / "logo.svg"
        if not logo.exists() and svg.exists():
            try:
                import cairosvg
                cairosvg.svg2png(url=str(svg), write_to=str(logo), output_height=168)
            except Exception as err:  # noqa: BLE001
                print(f"Logo not converted ({err}); the wordmark is drawn alone")
        self.logo = Image.open(logo).convert("RGBA") if logo.exists() else None
        self.n = len(self.slides)

    def photo(self, title):
        c = self.credits.get(str(title).replace(" ", "_"))
        if not c:
            sys.exit(f"Photo {title} was not fetched")
        return Image.open(self.photos / c["file"]).convert("RGB"), c

    # ---------- shared chrome ----------
    def chrome(self, im, i, credit=None, dark=True):
        im = im.convert("RGB")
        d = ImageDraw.Draw(im, "RGBA")
        x = W - M
        if self.logo is not None:
            lg = self.logo.copy()
            lg.thumbnail((84, 84))
            im.paste(lg, (x - lg.width, 70), lg)
            x -= lg.width + 18
        rtl(d, (x, 112), "أثر", cairo(44, "Black"), BEIGE, anchor="rm")
        counter = f"{str(i + 1).translate(AR_DIGITS)} / {str(self.n).translate(AR_DIGITS)}"
        d.rounded_rectangle((M, 84, M + 132, 140), radius=28, outline=GOLD + (170,), width=2, fill=NAVY + (110,))
        rtl(d, (M + 66, 112), counter, tajawal(28, "Bold"), GOLD_L, anchor="mm")
        d.line((M, H - 118, W - M, H - 118), fill=GOLD + (90,), width=2)
        d.text((M, H - 78), "athar.ac", font=cairo(34, "Black"), fill=BEIGE, anchor="lm")
        if i < self.n - 1:
            rtl(d, (W - M, H - 78), "اسحب للمزيد  ‹", tajawal(28, "Bold"), GOLD_L, anchor="rm")
        if credit:
            text = f"Photo: {latin(credit['author'])[:48]} · {credit['license']} · Wikimedia Commons"
            d.text((M, H - 140), text, font=ImageFont.truetype(str(FONTS / "Tajawal-Regular.ttf"), 19),
                   fill=MUTED + (190,), anchor="ls")
        return im

    def label(self, d, y, text):
        f = tajawal(30, "Bold")
        w = width(d, text, f)
        d.rounded_rectangle((W - M - w - 48, y, W - M, y + 58), radius=29, outline=GOLD, width=2)
        rtl(d, (W - M - 24, y + 29), text, f, GOLD_L, anchor="rm")
        return y + 58

    def title(self, d, y, lines, size=88):
        f = cairo(size, "Black")
        for line in lines:
            gold = line.startswith("{") and line.endswith("}")
            text = line.strip("{}")
            for part in wrap(d, text, f, W - 2 * M):
                rtl(d, (W - M, y), part, f, GOLD if gold else BEIGE, anchor="ra")
                y += int(size * 1.62)
        return y

    # ---------- slide types ----------
    def s_cover(self, s, i):
        ph, c = self.photo(s["photo"])
        im = cover_crop(ph, W, H, s.get("focus", 0.45)).convert("RGBA")
        im.alpha_composite(gradient(W, H, [(0, 150), (0.22, 40), (0.45, 90), (0.62, 225), (1, 250)]))
        im = im.convert("RGB")
        d = ImageDraw.Draw(im, "RGBA")
        y = s.get("top", 560)
        y = self.label(d, y, s["kicker"]) + 34
        y = self.title(d, y, s["title"], size=s.get("size", 96))
        y = paragraph(d, W - M, y + 30, s["sub"], tajawal(38, "Medium"), MUTED, W - 2 * M) + 18
        f = cairo(40, "ExtraBold")
        w = width(d, s["pill"], f)
        d.rounded_rectangle((W - M - w - 64, y, W - M, y + 80), radius=18, fill=GOLD)
        rtl(d, (W - M - 32, y + 40), s["pill"], f, NAVY, anchor="rm")
        return self.chrome(im, i, c)

    def s_photo_top(self, s, i):
        im = base_navy().convert("RGBA")
        ph, c = self.photo(s["photo"])
        top = cover_crop(ph, W, 700, s.get("focus", 0.5)).convert("RGBA")
        top.alpha_composite(gradient(W, 700, [(0, 140), (0.25, 20), (0.6, 40), (1, 255)]))
        im.paste(top, (0, 0))
        im = im.convert("RGB")
        d = ImageDraw.Draw(im, "RGBA")
        y = self.label(d, 640, s["label"]) + 30
        y = self.title(d, y, [s["heading"]], size=s.get("size", 66)) + 8
        for line in s.get("body") or []:
            y = paragraph(d, W - M, y + 4, line, tajawal(38, "Medium"), MUTED, W - 2 * M)
        return self.chrome(im, i, c)

    def background(self, s):
        """Navy grid, or the slide's photo blurred under a deep navy veil."""
        if not s.get("photo"):
            return base_navy().convert("RGBA"), None
        ph, credit = self.photo(s["photo"])
        blur = cover_crop(ph, W, H, s.get("focus", 0.5)).filter(ImageFilter.GaussianBlur(14)).convert("RGBA")
        blur.alpha_composite(Image.new("RGBA", (W, H), NAVY + (200,)))
        blur.alpha_composite(gradient(W, H, [(0, 120), (0.5, 40), (1, 160)]))
        return blur, credit

    def s_panel(self, s, i):
        im, bg_credit = self.background(s)
        im = im.convert("RGB")
        d = ImageDraw.Draw(im, "RGBA")
        y = self.label(d, 250, s["label"]) + 36
        y = self.title(d, y, [s["heading"]], size=78) + 20
        fb = tajawal(40, "Medium")
        for item in s.get("items") or []:
            lines = wrap(d, item, fb, W - 2 * M - 110)
            h = 46 + len(lines) * 58
            d.rounded_rectangle((M, y, W - M, y + h), radius=22, fill=BEIGE + (14,), outline=GOLD + (95,), width=2)
            d.ellipse((W - M - 58, y + 34, W - M - 34, y + 58), fill=GOLD)
            yy = y + 26
            for line in lines:
                rtl(d, (W - M - 80, yy), line, fb, BEIGE)
                yy += 58
            y += h + 22
        if s.get("note"):
            rtl(d, (W - M, y + 8), s["note"], tajawal(30, "Regular"), GOLD_L)
        return self.chrome(im, i, bg_credit)

    def s_timeline(self, s, i):
        im, bg_credit = self.background(s)
        im = im.convert("RGB")
        d = ImageDraw.Draw(im, "RGBA")
        y = self.label(d, 250, s["label"]) + 36
        y = self.title(d, y, [s["heading"]], size=78) + 40
        events = s.get("events") or []
        x_line = W - M - 22
        y0 = y + 20
        step = 190
        d.line((x_line, y0, x_line, y0 + step * (len(events) - 1)), fill=GOLD + (150,), width=4)
        for k, ev in enumerate(events):
            cy = y0 + k * step
            d.ellipse((x_line - 22, cy - 22, x_line + 22, cy + 22), fill=GOLD if k == 0 else NAVY2,
                      outline=GOLD, width=4)
            rtl(d, (x_line - 60, cy - 10), ev["date"], cairo(54, "Black"), GOLD if k == 0 else BEIGE, anchor="rm")
            rtl(d, (x_line - 60, cy + 52), ev["text"], tajawal(36, "Medium"), MUTED, anchor="rm")
        return self.chrome(im, i, bg_credit)

    def s_steps(self, s, i):
        im, bg_credit = self.background(s)
        im = im.convert("RGB")
        d = ImageDraw.Draw(im, "RGBA")
        y = self.label(d, 250, s["label"]) + 36
        y = self.title(d, y, [s["heading"]], size=78) + 34
        fb = tajawal(40, "Medium")
        for k, step in enumerate(s.get("steps") or [], 1):
            lines = wrap(d, step, fb, W - 2 * M - 150)
            h = max(130, 50 + len(lines) * 58)
            d.rounded_rectangle((M, y, W - M, y + h), radius=24, fill=BEIGE + (14,), outline=GOLD + (95,), width=2)
            cx, cy = W - M - 70, y + h // 2
            d.ellipse((cx - 40, cy - 40, cx + 40, cy + 40), fill=GOLD)
            rtl(d, (cx, cy + 2), str(k).translate(AR_DIGITS), cairo(44, "Black"), NAVY, anchor="mm")
            yy = y + (h - len(lines) * 58) // 2 + 4
            for line in lines:
                rtl(d, (W - M - 140, yy), line, fb, BEIGE)
                yy += 58
            y += h + 24
        return self.chrome(im, i, bg_credit)

    def s_photo_full(self, s, i):
        ph, c = self.photo(s["photo"])
        im = cover_crop(ph, W, H, s.get("focus", 0.5)).convert("RGBA")
        im.alpha_composite(gradient(W, H, [(0, 160), (0.3, 30), (0.55, 110), (0.75, 230), (1, 250)]))
        im = im.convert("RGB")
        d = ImageDraw.Draw(im, "RGBA")
        y = self.label(d, 820, s["label"]) + 30
        y = self.title(d, y, [s["heading"]], size=82)
        if s.get("body"):
            paragraph(d, W - M, y + 4, s["body"], tajawal(38, "Medium"), MUTED, W - 2 * M)
        return self.chrome(im, i, c)

    def s_cta(self, s, i):
        credit = None
        if s.get("photo"):
            ph, credit = self.photo(s["photo"])
            im = cover_crop(ph, W, H, s.get("focus", 0.5)).filter(ImageFilter.GaussianBlur(3)).convert("RGBA")
            im.alpha_composite(Image.new("RGBA", (W, H), NAVY + (205,)))
        else:
            im = base_navy().convert("RGBA")
        im = im.convert("RGB")
        d = ImageDraw.Draw(im, "RGBA")
        y = 300
        y = self.title(d, y, s["heading"], size=76) + 24
        y = paragraph(d, W - M, y, s["sub"], tajawal(40, "Bold"), GOLD_L, W - 2 * M) + 40
        fc = tajawal(36, "Bold")
        for chip in s.get("chips") or []:
            w = width(d, chip, fc)
            d.rounded_rectangle((W - M - w - 70, y, W - M, y + 78), radius=39, outline=GOLD, width=2, fill=NAVY + (150,))
            d.ellipse((W - M - 40, y + 31, W - M - 24, y + 47), fill=GOLD)
            rtl(d, (W - M - 52, y + 39), chip, fc, BEIGE, anchor="rm")
            y += 98
        rtl(d, (W // 2, y + 70), tg.DUA.replace("♥️🤝", "").strip(), cairo(42, "Bold"), GOLD, anchor="mm")
        return self.chrome(im, i, credit)

    def render(self):
        paths = []
        for i, s in enumerate(self.slides):
            fn = getattr(self, "s_" + s["type"])
            im = fn(s, i).convert("RGB")
            p = self.out / f"ig-{i + 1}.png"
            im.save(p)
            paths.append(p)
            print(f"Rendered {p.name} ({s['type']})")
        return paths


FONT_FILES = {
    "Cairo-VF.ttf": "ofl/cairo/Cairo%5Bslnt,wght%5D.ttf",
    "Tajawal-Regular.ttf": "ofl/tajawal/Tajawal-Regular.ttf",
    "Tajawal-Medium.ttf": "ofl/tajawal/Tajawal-Medium.ttf",
    "Tajawal-Bold.ttf": "ofl/tajawal/Tajawal-Bold.ttf",
    # athar.ac's own family, for posts with instagram_slides.style: site (ig_site.py)
    "IBMPlexSansArabic-Regular.ttf": "ofl/ibmplexsansarabic/IBMPlexSansArabic-Regular.ttf",
    "IBMPlexSansArabic-Medium.ttf": "ofl/ibmplexsansarabic/IBMPlexSansArabic-Medium.ttf",
    "IBMPlexSansArabic-SemiBold.ttf": "ofl/ibmplexsansarabic/IBMPlexSansArabic-SemiBold.ttf",
    "IBMPlexSansArabic-Bold.ttf": "ofl/ibmplexsansarabic/IBMPlexSansArabic-Bold.ttf",
}


def fonts():
    import urllib.request
    FONTS.mkdir(parents=True, exist_ok=True)
    for name, path in FONT_FILES.items():
        target = FONTS / name
        if target.exists():
            continue
        url = "https://raw.githubusercontent.com/google/fonts/main/" + path
        with urllib.request.urlopen(url, timeout=60) as r:
            target.write_bytes(r.read())
        print(f"Font {name} downloaded")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "fonts":
        fonts()
    elif len(sys.argv) == 5 and sys.argv[1] == "render":
        import ig_site
        ig_site.deck_for(sys.argv[2], sys.argv[3], sys.argv[4]).render()
    else:
        sys.exit(__doc__)
