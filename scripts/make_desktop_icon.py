"""Draw the desktop app's icon, ``desktop/build/icon.ico``, and its installer's pictures.

The installer had none. Windows then gives the installed app, its shortcut and its taskbar button
Electron's own atom, so the one thing a person looks for on the taskbar was not Saba Center's.

The mark is the one on sabamobela.com and in ``app/web/public/favicon.svg``: four squares, two
red, two ink. Here it sits on a light tile, because an icon is seen on a taskbar that may be
dark, and ink on dark is not seen at all.

Every size is drawn for itself, on whole pixels, rather than one picture shrunk: at 16 pixels a
scaled square has grey edges, and a mark made of squares is nothing but its edges.

The installer's pages had NSIS's own pictures (install review, installer A2): its blue panel
with a laptop beside *Completing Saba Center Setup* and on the uninstaller's first and last
pages, where electron-builder finds no picture of the app's. They are the mark's now:
``installerSidebar.bmp``, the panel beside those pages, on the light tile, and
``installerHeader.bmp``, the corner of the pages between them, on their white. NSIS shows a
Windows bitmap of its own sizes there, with no opacity, so they are written as one
(``as_bmp``), not as the icon's pictures are.

Standard library only, so the files can be made again on any machine that has Python:

    python scripts/make_desktop_icon.py

The results are committed. Run this again only when the mark changes.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

TILE = (0xF5, 0xF5, 0xF3)
RED = (0xC9, 0x23, 0x0A)
INK = (0x20, 0x1E, 0x1D)
#: The ground of the installer's pages, beside the panel and behind its corner picture.
WHITE = (0xFF, 0xFF, 0xFF)
#: The app's own line (``--line`` in the startup window): the panel's edge against that white.
LINE = (0xE4, 0xE2, 0xDF)

#: What Windows asks for, from the taskbar's small button to the large tile.
SIZES = (16, 24, 32, 48, 64, 128, 256)

#: The sizes NSIS's pages are drawn for, in pixels: the panel beside the first and last pages,
#: and the corner picture of the pages between them.
SIDEBAR = (164, 314)
HEADER = (150, 57)

BUILD = Path(__file__).resolve().parent.parent / "desktop" / "build"
OUT = BUILD / "icon.ico"
SIDEBAR_OUT = BUILD / "installerSidebar.bmp"
HEADER_OUT = BUILD / "installerHeader.bmp"


def geometry(size: int) -> tuple[int, int, int]:
    """Padding, the side of a square and the gap between two, in whole pixels that add up."""
    padding = round(size / 8)
    gap = max(2, round(size / 12))
    if (size - 2 * padding - gap) % 2:
        gap += 1
    square = (size - 2 * padding - gap) // 2
    assert 2 * padding + 2 * square + gap == size, size
    return padding, square, gap


def picture(size: int, ground: tuple[int, int, int] = TILE) -> list[list[tuple[int, int, int]]]:
    """The icon at one size, as rows of pixels, top row first: the mark on ``ground``."""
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
                row.append(ground)
        rows.append(row)
    return rows


def _placed(
    size: tuple[int, int],
    ground: tuple[int, int, int],
    mark: list[list[tuple[int, int, int]]],
    left: int,
    top: int,
) -> list[list[tuple[int, int, int]]]:
    """A picture of ``size`` in ``ground``, with ``mark`` drawn at ``left``, ``top``."""
    width, height = size
    rows = [[ground] * width for _ in range(height)]
    for y, row in enumerate(mark):
        rows[top + y][left : left + len(row)] = row
    return rows


def sidebar() -> list[list[tuple[int, int, int]]]:
    """The panel beside the installer's last page and the uninstaller's first and last: the
    mark as the 96-pixel icon draws it, on the icon's tile, centred across and a third of the way
    down, with the app's line along the edge it shares with the page's white."""
    width, height = SIDEBAR
    size = 96
    rows = _placed(SIDEBAR, TILE, picture(size), (width - size) // 2, round(height / 3 - size / 2))
    for row in rows:
        row[-1] = LINE
    return rows


def header() -> list[list[tuple[int, int, int]]]:
    """The corner picture of the pages between: the mark as the 48-pixel icon draws it, on the
    page's white, at the right as electron-builder puts the picture, as far from the edge as
    from the top."""
    width, height = HEADER
    size = 48
    top = (height - size) // 2
    return _placed(HEADER, WHITE, picture(size, ground=WHITE), width - size - top, top)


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


#: Pixels a metre: 96 an inch, the scale at which Windows shows a page's pictures pixel for pixel.
_PER_METRE = 3780


def as_bmp(rows: list[list[tuple[int, int, int]]]) -> bytes:
    """A Windows bitmap file, the kind NSIS shows on its pages: the file's own header, then the
    pixels bottom row first as blue, green and red, with no opacity, each row padded to four
    bytes. The icon's bitmaps above are a part of an icon file and have no file header."""
    height, width = len(rows), len(rows[0])
    stride = (3 * width + 3) // 4 * 4
    pixels = b"".join(
        b"".join(bytes((blue, green, red)) for red, green, blue in row).ljust(stride, b"\x00")
        for row in reversed(rows)
    )
    info = struct.pack(
        "<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(pixels), _PER_METRE, _PER_METRE, 0, 0
    )
    start = 14 + len(info)
    return struct.pack("<2sIHHI", b"BM", start + len(pixels), 0, 0, start) + info + pixels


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
    for out, rows in ((SIDEBAR_OUT, sidebar()), (HEADER_OUT, header())):
        out.write_bytes(as_bmp(rows))
        print(f"{out.relative_to(out.parent.parent.parent)}: {len(rows[0])} x {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
