"""Generate assets/icon.ico for the desktop app and installer."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 256
ACCENT = "#4f8cff"
GREEN = "#2ea043"
DARK = "#1b1d21"
WHITE = "#ffffff"


def build_icon() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded accent background
    draw.rounded_rectangle([8, 8, 248, 248], radius=56, fill=ACCENT)

    # Resume document
    draw.rounded_rectangle([60, 44, 196, 198], radius=18, fill=WHITE)
    for y, width in [(86, 94), (116, 94), (146, 62)]:
        draw.rounded_rectangle([82, y, 82 + width, y + 11], radius=5, fill=ACCENT)

    # Success badge
    draw.ellipse([132, 132, 232, 232], fill=GREEN, outline=DARK, width=8)
    draw.line([(158, 184), (180, 206), (212, 162)], fill=WHITE, width=16, joint="curve")
    return img


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    assets = root / "assets"
    assets.mkdir(exist_ok=True)
    icon = build_icon()
    icon.save(
        assets / "icon.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    icon.save(assets / "icon.png")
    print(f"Wrote {assets / 'icon.ico'}")


if __name__ == "__main__":
    main()
