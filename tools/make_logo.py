"""Builds the Kilowatcher icon from the Zenith eagle mark.

Inputs (white artwork on transparent background):
  assets/zenith-mark.png   the eagle-in-diamond mark
  assets/zenith-logo.png   the full "THE ZENITH" logo
Outputs:
  kilowatcher/static/logo.png, logo.ico   app / tray / window icon
  kilowatcher/static/zenith-logo.png      wordmark used in the sidebar
  assets/kilowatcher-logo.png             1024 px icon for the README

Style follows the Zenith BPT dashboard logo tile: purple -> blue diagonal gradient.

Run:  .venv\\Scripts\\python tools\\make_logo.py
"""
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "kilowatcher" / "static"
ACCENT, ACCENT2 = (106, 76, 226), (37, 125, 224)      # dashboard --accent / --accent-2
AMBER, AMBER2 = (255, 196, 46), (244, 114, 48)        # bolt badge (dashboard --s4 / --s2)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def diag_gradient(c1, c2, size=S) -> Image.Image:
    g = Image.new("RGB", (size, size))
    px = g.load()
    for y in range(size):
        for x in range(size):
            px[x, y] = lerp(c1, c2, (x + y) / (2 * size - 2))
    return g


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    tile = Image.new("L", (S, S), 0)
    ImageDraw.Draw(tile).rounded_rectangle([0, 0, S - 1, S - 1], radius=240, fill=255)
    img.paste(diag_gradient(ACCENT, ACCENT2), (0, 0), tile)

    # Zenith eagle mark, white, centred (slightly left/up to leave room for the badge)
    mark = Image.open(ROOT / "assets" / "zenith-mark.png").convert("RGBA")
    mh = 700
    mw = round(mark.width * mh / mark.height)
    mark = mark.resize((mw, mh), Image.LANCZOS)
    mx, my = (S - mw) // 2 - 20, (S - mh) // 2 - 10
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shadow.paste((20, 10, 60, 110), (mx + 10, my + 18), mark.getchannel("A"))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(22)))
    img.alpha_composite(mark, (mx, my))

    # amber lightning badge, bottom-right
    cx, cy, r = 780, 790, 170
    badge = Image.new("L", (S, S), 0)
    ImageDraw.Draw(badge).ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    ring = Image.new("L", (S, S), 0)
    ImageDraw.Draw(ring).ellipse([cx - r - 22, cy - r - 22, cx + r + 22, cy + r + 22], fill=255)
    img.paste(lerp(ACCENT, ACCENT2, .85), (0, 0), ring)          # cut-out ring in tile colour
    grad = Image.new("RGB", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(cy - r, cy + r + 1):
        gd.line([(cx - r, y), (cx + r, y)], fill=lerp(AMBER, AMBER2, (y - cy + r) / (2 * r)))
    img.paste(grad, (0, 0), badge)
    bolt = [(cx + 18, cy - 118), (cx - 72, cy + 16), (cx - 6, cy + 16), (cx - 30, cy + 122),
            (cx + 74, cy - 22), (cx + 8, cy - 22), (cx + 44, cy - 118)]
    ImageDraw.Draw(img).polygon(bolt, fill=(255, 255, 255, 255))

    # keep inside the rounded tile
    alpha = Image.composite(img.getchannel("A"), Image.new("L", (S, S), 0), tile)
    img.putalpha(alpha)
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    big = draw()
    big.resize((512, 512), Image.LANCZOS).save(OUT / "logo.png")
    big.save(OUT / "logo.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                                      (128, 128), (256, 256)])
    big.save(ROOT / "assets" / "kilowatcher-logo.png")
    shutil.copy(ROOT / "assets" / "zenith-logo.png", OUT / "zenith-logo.png")
    print("written to", OUT)
