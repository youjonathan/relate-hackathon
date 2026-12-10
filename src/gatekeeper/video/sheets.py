"""Contact sheets for the helpers (docs/video.md, "The helpers"): for every 10 seconds of the video one JPEG of its
frames, 5 across and 2 down, one frame a second, 384 wide, each with its time written under it.

`ffmpeg` here may have no `drawtext`, so the times are drawn by this file: a small digit font written as a gray
picture, laid over the sheet with the `blend` filter. Standard library and `ffmpeg` only.
"""

import os
import shutil
from pathlib import Path

from . import codechecks, media

SPAN = 10                    # seconds on one sheet
COLUMNS, ROWS = 5, 2
CELL_W, CELL_H = 384, 216    # a frame
STRIP = 28                   # the band under a frame that holds its time
SCALE = 3                    # the digit font is drawn this many pixels to a dot
SHEET_TIMEOUT = 120

_FONT = {                    # 5 x 7 dots for each character the time uses
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
}


def sheet_name(a: int, b: int) -> str:
    return f"sheet-{a:04d}-{b:04d}.jpg"


def windows(seconds: float) -> list[tuple[int, int]]:
    """`[(start, end)]` every `SPAN` seconds up to the video's length."""
    out, a = [], 0
    while a < seconds:
        b = min(a + SPAN, int(seconds) + (0 if seconds == int(seconds) else 1))
        if b > a:
            out.append((a, b))
        a += SPAN
    return out


def label_picture(start: int, count: int = COLUMNS * ROWS) -> bytes:
    """A binary PGM, the size of a sheet, black except for the time of each of its `count` cells in white under the cell."""
    width, height = COLUMNS * CELL_W, ROWS * (CELL_H + STRIP)
    pixels = bytearray(width * height)
    for i in range(min(count, COLUMNS * ROWS)):
        text = codechecks.mmss(start + i)
        x0 = (i % COLUMNS) * CELL_W + 8
        y0 = (i // COLUMNS) * (CELL_H + STRIP) + CELL_H + 3
        for n, ch in enumerate(text):
            for row, dots in enumerate(_FONT[ch]):
                for col, dot in enumerate(dots):
                    if dot == "1":
                        for dy in range(SCALE):
                            at = (y0 + row * SCALE + dy) * width + x0 + (n * 6 + col) * SCALE
                            pixels[at:at + SCALE] = b"\xff" * SCALE
    return f"P5\n{width} {height}\n255\n".encode() + bytes(pixels)


def make_sheet(path, folder: Path, a: int, b: int) -> Path | None:
    """One sheet, `sheet-AAAA-BBBB.jpg`, of the seconds `a` up to `b`; `None` when ffmpeg finds no picture there (the
    last stretch of a video can be shorter than a frame step; `fps=1` rounds up so a short tail still gives its frame)."""
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / sheet_name(a, b)
    label = folder / f".label-{a:04d}.pgm"
    label.write_bytes(label_picture(a, b - a))
    try:
        graph = (f"[0:v]fps=1:round=up,scale={CELL_W}:{CELL_H}:force_original_aspect_ratio=decrease,"
                 f"pad={CELL_W}:{CELL_H + STRIP}:(ow-iw)/2:0:black,tile={COLUMNS}x{ROWS}:padding=0,format=rgb24[s];"
                 f"[1:v]format=rgb24[l];[s][l]blend=all_mode=lighten,format=yuvj420p")
        r = media._ffmpeg(["-y", "-ss", str(a), "-t", str(b - a), "-i", str(path), "-i", str(label), "-filter_complex",
                           graph, "-frames:v", "1", "-q:v", "3", str(out)], SHEET_TIMEOUT)
    finally:
        label.unlink(missing_ok=True)
    if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        return None
    return out


def make_sheets(path, folder, seconds: float) -> list[str]:
    """Every sheet of the video in `folder`; the file names, in order. A stretch that gives no picture is skipped."""
    made = (make_sheet(path, Path(folder), a, b) for a, b in windows(seconds))
    return [m.name for m in made if m is not None]


def link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)
