from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


SIZE = 1024
SCALE = 3
BACKGROUND = (53, 36, 63)
CREAM = (255, 246, 232)
BLUSH = (239, 157, 157)
BLUSH_EDGE = (251, 190, 179)
GOLD = (246, 207, 135)
PLUM = (82, 57, 91)


def scaled(value: int) -> int:
    return value * SCALE


def generate_icon() -> Image.Image:
    canvas = Image.new("RGB", (scaled(SIZE), scaled(SIZE)), BACKGROUND)
    draw = ImageDraw.Draw(canvas)

    draw.line(
        (scaled(398), scaled(565), scaled(195), scaled(770)),
        fill=CREAM,
        width=scaled(62),
    )
    draw.ellipse(
        (
            scaled(162),
            scaled(737),
            scaled(228),
            scaled(803),
        ),
        fill=CREAM,
    )

    draw.rounded_rectangle(
        (scaled(492), scaled(374), scaled(833), scaled(850)),
        radius=scaled(96),
        fill=BLUSH,
        outline=BLUSH_EDGE,
        width=scaled(7),
    )
    draw.polygon(
        [
            (scaled(508), scaled(442)),
            (scaled(516), scaled(360)),
            (scaled(575), scaled(302)),
            (scaled(744), scaled(302)),
            (scaled(808), scaled(367)),
            (scaled(819), scaled(443)),
        ],
        fill=BLUSH,
    )
    draw.rounded_rectangle(
        (scaled(590), scaled(232), scaled(732), scaled(377)),
        radius=scaled(22),
        fill=BLUSH,
    )
    draw.rounded_rectangle(
        (scaled(558), scaled(146), scaled(764), scaled(276)),
        radius=scaled(28),
        fill=GOLD,
    )
    draw.line(
        (scaled(577), scaled(181), scaled(745), scaled(181)),
        fill=(255, 230, 179),
        width=scaled(8),
    )

    draw.rounded_rectangle(
        (scaled(550), scaled(495), scaled(775), scaled(699)),
        radius=scaled(22),
        fill=CREAM,
    )
    draw.line(
        (scaled(595), scaled(552), scaled(729), scaled(552)),
        fill=PLUM,
        width=scaled(12),
    )
    draw.line(
        (scaled(595), scaled(596), scaled(704), scaled(596)),
        fill=(137, 111, 143),
        width=scaled(8),
    )
    draw.ellipse(
        (scaled(594), scaled(627), scaled(624), scaled(657)),
        fill=BLUSH,
    )
    draw.line(
        (scaled(643), scaled(642), scaled(718), scaled(642)),
        fill=(137, 111, 143),
        width=scaled(8),
    )

    lens_box = (scaled(153), scaled(188), scaled(613), scaled(648))
    tint = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(tint).ellipse(lens_box, fill=(202, 180, 214, 48))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), tint).convert("RGB")
    draw = ImageDraw.Draw(canvas)
    draw.ellipse(lens_box, outline=CREAM, width=scaled(42))
    draw.ellipse(
        (scaled(181), scaled(216), scaled(585), scaled(620)),
        outline=(255, 230, 197),
        width=scaled(5),
    )

    return canvas.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    icon = generate_icon()
    outputs = {
        root / "CosmeticImageSearch" / "Assets.xcassets" / "AppIcon.appiconset" / "AppIcon-1024.png": icon,
        root / "CosmeticImageSearch" / "Assets.xcassets" / "BeautyLensMark.imageset" / "BeautyLensMark.png": icon,
        root / "CosmeticImageSearch" / "Assets.xcassets" / "BeautyLensLaunch.imageset" / "BeautyLensLaunch.png": icon,
    }
    for path, image in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, format="PNG", optimize=True)
        with Image.open(path) as saved:
            if saved.size != (SIZE, SIZE) or saved.mode != "RGB":
                raise RuntimeError(f"Generated image has invalid size or transparency: {path}")
        print(f"Wrote {path.relative_to(root)}")


if __name__ == "__main__":
    main()
