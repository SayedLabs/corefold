"""Makes Rakiza Core's icon and installer pictures from the Rakiza Labs logo («ركيزة» in Ruqaa script, gold dots,
on the dark ink tile): the logo's own picture for each size, so the small ones (16 to 32 pixels) are the version
drawn for them, not the big one made smaller.

Makes assets/icon.png, assets/icon.ico, assets/icon-small/icon-<size>.png (the window and the tray at small
sizes), docs/icon.png, docs/favicon-32.png, docs/apple-touch-icon.png, docs/assets/img/rakiza-tile-*.png and the installer's wizard*.bmp.

Run: python scripts/make_icon.py <the logo's png folder>
(the folder with tile/rakiza-tile-dark-<size>.png and wordmark/rakiza-core-dark-480.png, from the logo files)
"""
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
INK = (15, 26, 23)          # #0F1A17, the logo's ink
CREAM = (243, 239, 230)     # #F3EFE6
WHITE = (255, 255, 255)
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
SMALL = (16, 20, 24, 32, 40, 48, 64)


def tile(src: Path, size: int) -> Image.Image:
    """The logo's tile at this size: its own picture when there is one, else the nearest bigger one made smaller."""
    exact = src / "tile" / f"rakiza-tile-dark-{size}.png"
    if exact.is_file():
        return Image.open(exact).convert("RGBA")
    have = sorted(int(p.stem.rsplit("-", 1)[1]) for p in (src / "tile").glob("rakiza-tile-dark-*.png"))
    bigger = next((n for n in have if n >= size), have[-1])
    return Image.open(src / "tile" / f"rakiza-tile-dark-{bigger}.png").convert("RGBA").resize((size, size),
                                                                                              Image.LANCZOS)


def flat(img: Image.Image, bg) -> Image.Image:
    out = Image.new("RGB", img.size, bg)
    out.paste(img, (0, 0), img)
    return out


def wizard(src: Path, scale: int) -> Image.Image:
    """The installer's tall picture: the ink of the logo, with «ركيزة كور» in cream and gold a little above the
    middle."""
    w, h = 164 * scale, 314 * scale
    img = Image.new("RGB", (w, h), INK)
    word = Image.open(src / "wordmark" / "rakiza-core-dark-480.png").convert("RGBA")
    width = round(w * 0.78)
    word = word.resize((width, round(word.height * width / word.width)), Image.LANCZOS)
    img.paste(word, ((w - word.width) // 2, round(h * 0.42) - word.height // 2), word)
    return img


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    tile(src, 512).save(ASSETS / "icon.png")
    tile(src, 512).save(ROOT / "docs" / "icon.png")
    tile(src, 32).save(ROOT / "docs" / "favicon-32.png")
    for n in (64, 128):  # (the website's header and footer)
        tile(src, n).save(ROOT / "docs" / "assets" / "img" / f"rakiza-tile-{n}.png")
    flat(tile(src, 180), INK).save(ROOT / "docs" / "apple-touch-icon.png")  # (iOS rounds its own corners)
    small = ASSETS / "icon-small"
    small.mkdir(exist_ok=True)
    for n in SMALL:
        tile(src, n).save(small / f"icon-{n}.png")
    frames = [tile(src, n) for n in ICO_SIZES]
    frames[-1].save(ASSETS / "icon.ico", sizes=[(n, n) for n in ICO_SIZES], append_images=frames[:-1])
    for scale, name in ((1, "wizard.bmp"), (2, "wizard@2x.bmp")):
        wizard(src, scale).save(ASSETS / name)
    for scale, name in ((1, "wizard-small.bmp"), (2, "wizard-small@2x.bmp")):
        side = 55 * scale
        flat(tile(src, side), WHITE).save(ASSETS / name)


if __name__ == "__main__":
    main()
