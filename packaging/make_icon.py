"""Draws the app icon: assets/icon/app.ico (every Windows size), app.icns (the Mac's) and app.png.

Run from the repo root: python packaging/make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024  # drawn large, then scaled down for smooth edges
OUT = Path(__file__).resolve().parent.parent / "assets" / "icon"


def gradient(size: int, top: tuple, bottom: tuple) -> Image.Image:
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * size - 2)
            px[x, y] = tuple(int(a + (b - a) * t) for a, b in zip(top, bottom))
    return img


def draw() -> Image.Image:
    small = gradient(64, (59, 130, 246), (67, 56, 202)).resize((S, S), Image.BICUBIC)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((40, 40, S - 40, S - 40), radius=220, fill=255)
    icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    icon.paste(small, (0, 0), mask)

    # the page, with a soft shadow and a folded corner
    page = (300, 210, 724, 814)
    fold = 120
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((page[0] + 10, page[1] + 26, page[2] + 10, page[3] + 26), 44,
                                             fill=(15, 23, 80, 110))
    icon.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(26)))
    d = ImageDraw.Draw(icon)
    x0, y0, x1, y1 = page
    d.rounded_rectangle(page, 44, fill="white")
    # cut the corner back to the gradient, then draw the fold
    corner = Image.new("L", (S, S), 0)
    ImageDraw.Draw(corner).polygon([(x1 - fold, y0 - 2), (x1 + 2, y0 - 2), (x1 + 2, y0 + fold)], fill=255)
    icon.paste(small, (0, 0), Image.composite(corner, Image.new("L", (S, S), 0), mask))
    d.polygon([(x1 - fold, y0), (x1 - fold, y0 + fold - 24), (x1, y0 + fold)], fill=(199, 210, 254))
    d.rounded_rectangle((x1 - fold, y0 + fold - 48, x1 - fold + 48, y0 + fold), 24, fill=(199, 210, 254))

    # text lines: a heading, then body lines
    blue, light = (37, 99, 235), (191, 207, 250)
    d.rounded_rectangle((x0 + 60, y0 + 150, x0 + 250, y0 + 190), 20, fill=blue)
    for i, w in enumerate((300, 270, 300, 190)):
        y = y0 + 260 + i * 78
        d.rounded_rectangle((x0 + 60, y, x0 + 60 + w, y + 34), 17, fill=light)

    # a spark: the summary
    cx, cy, r = 742, 742, 150
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(250, 204, 21))
    star = [(cx, cy - 92), (cx + 24, cy - 24), (cx + 92, cy), (cx + 24, cy + 24),
            (cx, cy + 92), (cx - 24, cy + 24), (cx - 92, cy), (cx - 24, cy - 24)]
    d.polygon(star, fill="white")
    return icon


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    img = draw()
    img.resize((256, 256), Image.LANCZOS).save(OUT / "app.png")
    img.resize((256, 256), Image.LANCZOS).save(OUT / "app.ico", sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40),
                                                                        (48, 48), (64, 64), (128, 128), (256, 256)])
    img.save(OUT / "app.icns")  # Pillow writes every Mac size from the 1024px drawing
    print("Wrote", OUT / "app.ico", "and", OUT / "app.icns")
