"""Draw the desktop app's icon: ``desktop/build/icon.ico``.

The installer had none. Windows then gives the installed app, its shortcut and its taskbar button
Electron's own atom, so the one thing a person looks for on the taskbar was not Saba Center's.

The mark is the one on sabamobela.com and in ``app/web/public/favicon.svg``: four squares, two
red, two ink. Here it sits on a light tile, because an icon is seen on a taskbar that may be
dark, and ink on dark is not seen at all.

Every size is drawn for itself, on whole pixels, rather than one picture shrunk: at 16 pixels a
scaled square has grey edges, and a mark made of squares is nothing but its edges.

Standard library only, so the file can be made again on any machine that has Python:

    python scripts/make_desktop_icon.py

The result is committed. Run this again only when the mark changes.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

TILE = (0xF5, 0xF5, 0xF3)
RED = (0xC9, 0x23, 0x0A)
INK = (0x20, 0x1E, 0x1D)

#: What Windows asks for, from the taskbar's small button to the large tile.
SIZES = (16, 24, 32, 48, 64, 128, 256)

OUT = Path(__file__).resolve().parent.parent / "desktop" / "build" / "icon.ico"


def geometry(size: int) -> tuple[int, int, int]:
    """Padding, the side of a square and the gap between two, in whole pixels that add up."""
    padding = round(size / 8)
    gap = max(2, round(size / 12))
    if (size - 2 * padding - gap) % 2:
        gap += 1
    square = (size - 2 * padding - gap) // 2
    assert 2 * padding + 2 * square + gap == size, size
    return padding, square, gap


def picture(size: int) -> list[list[tuple[int, int, int]]]:
    """The icon at one size, as rows of pixels, top row first."""
    padding, square, gap = geometry(size)
    first = range(padding, padding + square)
    second = range(padding + square + gap, padding + 2 * square + gap)
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            left, right = x in first, x in second
            top, bottom = y in first, y in second
            if (left and top) or (right and bottom):
                row.append(RED)
            elif (right and top) or (left and bottom):
                row.append(INK)
            else:
                row.append(TILE)
        rows.append(row)
    return rows


def as_png(rows: list[list[tuple[int, int, int]]]) -> bytes:
    """A PNG, which is what the 256-pixel picture in an icon file is kept as."""
    size = len(rows)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + kind
            + body
            + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"".join(bytes((*pixel, 0xFF)) for pixel in row) for row in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def as_bitmap(rows: list[list[tuple[int, int, int]]]) -> bytes:
    """The older form every reader of an icon file takes: the pixels bottom row first, as blue,
    green, red and opacity, then a mask of one bit a pixel that says nothing is cut away."""
    size = len(rows)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    pixels = b"".join(
        b"".join(bytes((blue, green, red, 0xFF)) for red, green, blue in row)
        for row in reversed(rows)
    )
    mask_row = bytes(((size + 31) // 32) * 4)
    return header + pixels + mask_row * size


def build() -> bytes:
    pictures = []
    for size in SIZES:
        rows = picture(size)
        pictures.append((size, as_png(rows) if size >= 256 else as_bitmap(rows)))

    directory = struct.pack("<HHH", 0, 1, len(pictures))
    offset = len(directory) + 16 * len(pictures)
    entries = b""
    for size, data in pictures:
        # A side of 256 is written as 0: the field is one byte.
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return directory + entries + b"".join(data for _, data in pictures)


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(build())
    print(f"{OUT.relative_to(OUT.parent.parent.parent)}: {OUT.stat().st_size} bytes, sizes {SIZES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
