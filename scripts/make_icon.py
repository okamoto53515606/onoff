"""Generate resources/onoff.png and resources/onoff.ico.

The mark is the same diamond used by TTP, with the letter changed to "o" and
the teal fill replaced by black.

Usage: uv run --with pillow python scripts/make_icon.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
RESOURCES = ROOT / "resources"
CANVAS = 1024
BLACK = (0, 0, 0, 255)
WHITE = (255, 255, 255, 255)

FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
    Path(r"C:\Windows\Fonts\segoeuib.ttf"),
]

ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def load_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if path.exists():
            return ImageFont.truetype(str(path), size)
    raise SystemExit("No bold font found (expected arialbd.ttf or segoeuib.ttf)")


def render(size: int = CANVAS) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    m = size / 100
    draw.polygon(
        [(50 * m, 5 * m), (95 * m, 50 * m), (50 * m, 95 * m), (5 * m, 50 * m)],
        fill=BLACK,
    )

    font = load_font(int(68 * m))
    left, top, right, bottom = draw.textbbox((0, 0), "o", font=font)
    x = size / 2 - (right - left) / 2 - left
    y = size / 2 - (bottom - top) / 2 - top
    draw.text((x, y), "o", font=font, fill=WHITE)
    return img


def main() -> None:
    RESOURCES.mkdir(parents=True, exist_ok=True)
    master = render(CANVAS)

    png_path = RESOURCES / "onoff.png"
    master.save(png_path)

    ico_path = RESOURCES / "onoff.ico"
    master.save(ico_path, sizes=ICO_SIZES)

    print(f"wrote {png_path}")
    print(f"wrote {ico_path}")


if __name__ == "__main__":
    main()
