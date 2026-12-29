"""Instagram carousel in athar.ac's own look (Dec 29, his «خلي الكاروسيلات الجديدة بخطوط الموقع»):
warm beige page, white cards, midnight navy text, soft gold accents, IBM Plex Sans Arabic, the panda.

A post opts in with `instagram_slides: {style: site, slides: [...]}`. The slide types and their
fields are the same as in ig_carousel.py (cover, photo_top, panel, timeline, steps, cta).
Photos (free-licensed, from Wikimedia Commons) sit in rounded cards, credited on the slide.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import ig_carousel as base
from ig_carousel import AR_DIGITS, FONTS, H, W, cover_crop, latin, rtl, width, wrap
import publish as tg

M = 84
BG = (250, 247, 240)
BEIGE2 = (239, 230, 214)
WHITE = (255, 255, 255)
INK = (7, 20, 38)
SOFT = (58, 68, 86)
G = (200, 169, 107)
G_TXT = (176, 138, 66)
G_DEEP = (150, 118, 58)
LINE = (226, 214, 190)
FOOT = 1222
PANDA = Path(__file__).resolve().parent / "images" / "brand" / "panda.png"

WEIGHTS = {"Black": "Bold", "ExtraBold": "Bold", "Bold": "Bold", "SemiBold": "SemiBold",
           "Medium": "Medium", "Regular": "Regular"}


def plex(size, weight="Bold"):
    name = WEIGHTS.get(weight, weight)
    for w in (name, "Bold"):
        p = FONTS / f"IBMPlexSansArabic-{w}.ttf"
        if p.exists():
            return ImageFont.truetype(str(p), size, layout_engine=ImageFont.Layout.RAQM)
    raise SystemExit(f"Font IBMPlexSansArabic-{name}.ttf not found in {FONTS}")


def rounded_mask(size, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=r, fill=255)
    return m


def shadow(canvas, box, r, blur=28, alpha=60, dy=16):
    layer = Image.new("RGBA", canvas.size, INK + (0,))
    ImageDraw.Draw(layer).rounded_rectangle((box[0], box[1] + dy, box[2], box[3] + dy), radius=r,
                                            fill=INK + (alpha,))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(blur)))


def page():
    c = Image.new("RGBA", (W, H), BG + (255,))
    ga = Image.new("L", (W, H), 0)
    ImageDraw.Draw(ga).ellipse((W - 620, -420, W + 320, 420), fill=255)
    glow = Image.new("RGBA", (W, H), BEIGE2 + (0,))
    glow.putalpha(ga.filter(ImageFilter.GaussianBlur(140)))
    c.alpha_composite(glow)
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(grid)
    for x in range(0, W, 90):
        d.line((x, 0, x, H), fill=G + (30,))
    for y in range(0, H, 90):
        d.line((0, y, W, y), fill=G + (30,))
    c.alpha_composite(grid)
    frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(frame).rounded_rectangle((34, 34, W - 34, H - 34), radius=36, outline=G + (150,), width=2)
    c.alpha_composite(frame)
    return c


class SiteDeck(base.Deck):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.panda = Image.open(PANDA).convert("RGBA") if PANDA.exists() else None

    # ---------- pieces ----------
    def photo_card(self, c, title, box, focus=0.5, r=34):
        ph, credit = self.photo(title)
        x0, y0, x1, y1 = box
        im = cover_crop(ph, x1 - x0, y1 - y0, focus).convert("RGBA")
        shadow(c, box, r)
        c.paste(im, (x0, y0), rounded_mask(im.size, r))
        ImageDraw.Draw(c).rounded_rectangle(box, radius=r, outline=G + (220,), width=3)
        return credit

    def put_panda(self, c, x, y, size):
        if self.panda is None:
            return
        p = self.panda.copy()
        p.thumbnail((size, size), Image.LANCZOS)
        c.alpha_composite(p, (x, y))

    def chrome(self, im, i, credit=None, dark=False):
        im = im.convert("RGBA")
        d = ImageDraw.Draw(im)
        x = W - M
        if self.logo is not None:
            lg = self.logo.copy()
            lg.thumbnail((84, 84))
            im.alpha_composite(lg, (x - lg.width, 66))
            x -= lg.width + 18
        rtl(d, (x, 108), "أثر", plex(46, "Bold"), INK, anchor="rm")
        counter = f"{str(i + 1).translate(AR_DIGITS)} / {str(self.n).translate(AR_DIGITS)}"
        d.rounded_rectangle((M, 80, M + 132, 136), radius=28, fill=WHITE, outline=G, width=2)
        rtl(d, (M + 66, 108), counter, plex(28, "SemiBold"), INK, anchor="mm")
        d.line((M, FOOT + 14, W - M, FOOT + 14), fill=G, width=2)
        d.text((M, FOOT + 60), "athar.ac", font=plex(34, "Bold"), fill=INK, anchor="lm")
        if i < self.n - 1:
            rtl(d, (W - M, FOOT + 60), "اسحب للمزيد  ‹", plex(29, "SemiBold"), G_DEEP, anchor="rm")
        if credit:
            text = f"Photo: {latin(credit['author'])[:48]} · {credit['license']} · Wikimedia Commons"
            d.text((M, FOOT - 6), text, font=plex(18, "Regular"), fill=SOFT, anchor="ls")
        return im.convert("RGB")

    def label(self, d, y, text):
        f = plex(29, "SemiBold")
        w = width(d, text, f)
        d.rounded_rectangle((W - M - w - 48, y, W - M, y + 58), radius=29, fill=WHITE, outline=G, width=2)
        rtl(d, (W - M - 24, y + 29), text, f, INK, anchor="rm")
        return y + 58

    def title(self, d, y, lines, size=88):
        f = plex(size, "Bold")
        for line in lines:
            gold = line.startswith("{") and line.endswith("}")
            for part in wrap(d, line.strip("{}"), f, W - 2 * M):
                rtl(d, (W - M, y), part, f, G_TXT if gold else INK, anchor="ra")
                y += int(size * 1.42)
        return y

    def para(self, d, y, text, size=36, fill=SOFT, maxw=None, weight="Medium"):
        f = plex(size, weight)
        for line in wrap(d, text, f, maxw or W - 2 * M):
            rtl(d, (W - M, y), line, f, fill, anchor="ra")
            y += int(size * 1.55)
        return y

    def items(self, c, d, y, items, size=36):
        f = plex(size, "Medium")
        for item in items:
            lines = wrap(d, item, f, W - 2 * M - 110)
            h = 44 + len(lines) * int(size * 1.5)
            shadow(c, (M, y, W - M, y + h), 22, blur=18, alpha=28, dy=8)
            d.rounded_rectangle((M, y, W - M, y + h), radius=22, fill=WHITE, outline=LINE, width=2)
            d.ellipse((W - M - 56, y + 32, W - M - 34, y + 54), fill=G)
            yy = y + 24
            for line in lines:
                rtl(d, (W - M - 78, yy), line, f, INK)
                yy += int(size * 1.5)
            y += h + 20
        return y

    # ---------- slide types ----------
    def s_cover(self, s, i):
        c = page()
        d = ImageDraw.Draw(c)
        y = self.label(d, 186, s["kicker"]) + 30
        y = self.title(d, y, s["title"], size=s.get("size", 92))
        y = self.para(d, y + 10, s["sub"], 34) + 22
        f = plex(36, "Bold")
        w = width(d, s["pill"], f)
        d.rounded_rectangle((W - M - w - 64, y, W - M, y + 76), radius=18, fill=G)
        rtl(d, (W - M - 32, y + 38), s["pill"], f, INK, anchor="rm")
        top = y + 110
        credit = self.photo_card(c, s["photo"], (M, top, W - M, FOOT - 30), s.get("focus", 0.45))
        self.put_panda(c, M - 10, FOOT - 330, 300)
        return self.chrome(c, i, credit)

    def s_photo_top(self, s, i):
        c = page()
        credit = self.photo_card(c, s["photo"], (M, 170, W - M, 640), s.get("focus", 0.5))
        d = ImageDraw.Draw(c)
        y = self.label(d, 690, s["label"]) + 28
        y = self.title(d, y, [s["heading"]], size=s.get("size", 64)) + 6
        for line in s.get("body") or []:
            y = self.para(d, y + 4, line, 35)
        return self.chrome(c, i, credit)

    def s_photo_full(self, s, i):
        return self.s_photo_top(s, i)

    def s_panel(self, s, i):
        c = page()
        d = ImageDraw.Draw(c)
        y = self.label(d, 186, s["label"]) + 32
        y = self.title(d, y, [s["heading"]], size=s.get("size", 74)) + 14
        y = self.items(c, d, y, s.get("items") or [])
        if s.get("note"):
            rtl(d, (W - M, y + 8), s["note"], plex(29, "Medium"), G_DEEP)
        if s.get("panda"):
            self.put_panda(c, M - 6, FOOT - 300, 280)
        return self.chrome(c, i)

    def s_timeline(self, s, i):
        c = page()
        d = ImageDraw.Draw(c)
        y = self.label(d, 186, s["label"]) + 32
        y = self.title(d, y, [s["heading"]], size=74) + 30
        events = s.get("events") or []
        x_line = W - M - 22
        y0 = y + 20
        step = 180
        d.line((x_line, y0, x_line, y0 + step * (len(events) - 1)), fill=G, width=4)
        for k, ev in enumerate(events):
            cy = y0 + k * step
            d.ellipse((x_line - 22, cy - 22, x_line + 22, cy + 22), fill=G if k == 0 else WHITE, outline=G, width=4)
            rtl(d, (x_line - 60, cy - 10), ev["date"], plex(50, "Bold"), G_TXT if k == 0 else INK, anchor="rm")
            rtl(d, (x_line - 60, cy + 50), ev["text"], plex(34, "Medium"), SOFT, anchor="rm")
        if s.get("panda", True):
            self.put_panda(c, M - 6, FOOT - 300, 270)
        return self.chrome(c, i)

    def s_steps(self, s, i):
        c = page()
        d = ImageDraw.Draw(c)
        y = self.label(d, 186, s["label"]) + 32
        y = self.title(d, y, [s["heading"]], size=74) + 26
        fb = plex(37, "Medium")
        for k, st in enumerate(s.get("steps") or [], 1):
            lines = wrap(d, st, fb, W - 2 * M - 150)
            h = max(124, 48 + len(lines) * 56)
            shadow(c, (M, y, W - M, y + h), 24, blur=18, alpha=28, dy=8)
            d.rounded_rectangle((M, y, W - M, y + h), radius=24, fill=WHITE, outline=LINE, width=2)
            cx, cy = W - M - 68, y + h // 2
            d.ellipse((cx - 38, cy - 38, cx + 38, cy + 38), fill=G)
            rtl(d, (cx, cy + 2), str(k).translate(AR_DIGITS), plex(40, "Bold"), INK, anchor="mm")
            yy = y + (h - len(lines) * 56) // 2 + 2
            for line in lines:
                rtl(d, (W - M - 136, yy), line, fb, INK)
                yy += 56
            y += h + 22
        return self.chrome(c, i)

    def s_cta(self, s, i):
        c = page()
        d = ImageDraw.Draw(c)
        y = self.title(d, 200, s["heading"], size=78) + 14
        y = self.para(d, y, s["sub"], 36, G_DEEP, weight="SemiBold") + 34
        fc = plex(34, "SemiBold")
        for chip in s.get("chips") or []:
            w = width(d, chip, fc)
            d.rounded_rectangle((W - M - w - 70, y, W - M, y + 76), radius=38, fill=WHITE, outline=G, width=2)
            d.ellipse((W - M - 40, y + 30, W - M - 24, y + 46), fill=G)
            rtl(d, (W - M - 52, y + 38), chip, fc, INK, anchor="rm")
            y += 94
        rtl(d, (W - M, y + 40), tg.DUA.replace("♥️🤝", "").strip(), plex(36, "Bold"), G_TXT, anchor="ra")
        self.put_panda(c, M - 10, FOOT - 400, 380)
        return self.chrome(c, i)


def deck_for(post_id, photos_dir, outdir):
    config = tg.load_config()
    post = tg.find_post(config, post_id)
    style = (post.get("instagram_slides") or {}).get("style")
    return (SiteDeck if style == "site" else base.Deck)(post_id, photos_dir, outdir)
