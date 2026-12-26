#!/usr/bin/env python3
"""Turn the art (art/, on the Mac, not in git) into the pictures the shell draws (shell/icons/).

    python3 make-icons.py        needs Pillow

Each picture is NAME-WIDTH.bgra: only pixels, top row first, 4 bytes each, so the shell can map it
into memory as it is. Icons get every size the screens use. A sticker's squares are some 5 2/3
pixels wide, so it is taken back to its squares, and each drawn 4 or 5 pixels wide: all even.
"""
import pathlib
from PIL import Image

here = pathlib.Path(__file__).resolve().parent
out = here / "shell" / "icons"
out.mkdir(exist_ok=True)
for old in out.glob("*.bgra"):
    old.unlink()


def save(picture, name):
    (out / f"{name}-{picture.width}.bgra").write_bytes(picture.convert("RGBA").tobytes("raw", "BGRA"))


def squares(sticker):
    """The sticker with one pixel for each of its squares, without its empty edges."""
    pixels, wide = sticker.load(), sticker.width
    side = 5.66

    def start(changed):
        """Where the squares begin along one side: where the colours change the most."""
        return max((i / 10 for i in range(57)),
                   key=lambda o: sum(changed[min(wide - 1, round(o + k * side))] for k in range(23)))
    left = start([sum(pixels[x, i] != pixels[x - 1, i] for i in range(wide)) if x else 0 for x in range(wide)])
    top = start([sum(pixels[i, y] != pixels[i, y - 1] for i in range(wide)) if y else 0 for y in range(wide)])
    middle = lambda o, k: round(o + (k + 0.5) * side - 0.5)
    small = Image.new("RGBA", (24, 24))
    for y in range(-1, 23):
        for x in range(-1, 23):
            at = middle(left, x), middle(top, y)
            if 0 <= min(at) and max(at) < wide:
                small.putpixel((x + 1, y + 1), pixels[at])
    return small.crop(small.getbbox())


for path in sorted((here / "art" / "icons").glob("*.png")):
    icon = Image.open(path).convert("RGBA")
    for size in (128, 96, 64, 40):
        save(icon if icon.width == size else icon.resize((size, size), Image.Resampling.LANCZOS), path.stem)
for path in sorted((here / "art" / "stickers").glob("*.png")):
    cells = squares(Image.open(path).convert("RGBA"))
    for size, wide in ((128, 5), (96, 4)):
        drawn = Image.new("RGBA", (size, size))
        big = cells.resize((cells.width * wide, cells.height * wide), Image.Resampling.NEAREST)
        drawn.paste(big, ((size - big.width) // 2, (size - big.height) // 2))
        save(drawn, path.stem)
for path in sorted((here / "art" / "walls").glob("*.*")):
    save(Image.open(path).resize((1024, 768)), path.stem)
print(len(list(out.iterdir())), "pictures,", sum(f.stat().st_size for f in out.iterdir()) >> 10, "KB")
