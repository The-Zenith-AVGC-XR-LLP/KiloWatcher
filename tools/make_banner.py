"""Draws the README banner (assets/banner.png) from the app logo.

Run:  .venv\\Scripts\\python tools\\make_banner.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1600, 520
FONTS = Path("C:/Windows/Fonts")


def font(names, size):
    for n in names:
        p = FONTS / n
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def main():
    img = Image.new("RGB", (W, H), (11, 11, 16))
    # soft colour glows (accent purple, blue, energy orange)
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((-200, -260, 700, 560), fill=(106, 76, 226))
    g.ellipse((900, -300, 1900, 420), fill=(37, 125, 224))
    g.ellipse((1050, 300, 1750, 900), fill=(244, 114, 48))
    glow = glow.filter(ImageFilter.GaussianBlur(170))
    img = Image.blend(img, glow, 0.55)

    # faint grid, like a chart background
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for x in range(0, W, 64):
        gd.line([(x, 0), (x, H)], fill=(255, 255, 255, 14))
    for y in range(0, H, 64):
        gd.line([(0, y), (W, y)], fill=(255, 255, 255, 14))
    # a stylised power trace across the bottom
    pts = [(0, 488), (160, 478), (300, 486), (420, 462), (540, 470), (660, 448),
           (780, 458), (900, 436), (1020, 446), (1140, 424), (1270, 436), (1400, 412),
           (1600, 420)]
    gd.line(pts, fill=(244, 114, 48, 150), width=5, joint="curve")
    gd.polygon(pts + [(W, H), (0, H)], fill=(244, 114, 48, 28))
    img = Image.alpha_composite(img.convert("RGBA"), grid)

    logo = Image.open(ROOT / "assets" / "kilowatcher-logo.png").convert("RGBA").resize((250, 250), Image.LANCZOS)
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((128, 150, 128 + 250, 150 + 250), 56, fill=(0, 0, 0, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(24))
    img = Image.alpha_composite(img, shadow)
    img.alpha_composite(logo, (120, 135))

    d = ImageDraw.Draw(img)
    title = font(["seguisb.ttf", "segoeuib.ttf", "arialbd.ttf"], 132)
    sub = font(["segoeui.ttf", "arial.ttf"], 44)
    small = font(["segoeuisl.ttf", "segoeui.ttf", "arial.ttf"], 30)
    x = 430
    d.text((x, 118), "Kilowatcher", font=title, fill=(255, 255, 255))
    d.text((x + 6, 282), "See what your PC costs to run, app by app.", font=sub, fill=(232, 232, 240))
    d.text((x + 6, 350), "Live watts  ·  kWh & bills in your currency  ·  all your PCs in one place",
           font=small, fill=(190, 190, 205))

    out = ROOT / "assets" / "banner.png"
    img.convert("RGB").save(out, optimize=True)
    print("wrote", out)


if __name__ == "__main__":
    main()
