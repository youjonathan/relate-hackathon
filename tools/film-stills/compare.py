"""Puts the same picture from two runs side by side, and says which pictures changed.

Run from anywhere:
    /opt/miniconda3/bin/python tools/film-stills/compare.py BEFORE_DIR AFTER_DIR OUT_DIR

BEFORE_DIR and AFTER_DIR are two folders made by `tools/film-stills/run.py` (each holds `index.json`). For every picture
path present in both (for example `1440x900@2/stills/graph.png`) it writes the same path under OUT_DIR: before on the
left, after on the right, a thin gap between, each half labelled at its top ("before" or "after" and the commit from that
side's `index.json`), the whole scaled down to at most 2400 px wide. OUT_DIR/changed.txt lists each pair as `changed` or
`same` (a pixel compare) and each picture on one side only (tools/film-stills/README.md).
"""
import json
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

GAP = 24
MAX_WIDTH = 2400
LABEL_H = 40
PAPER = (20, 24, 38)
INK = (240, 240, 240)
FONT_PATHS = ("/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf")


def pictures(folder):
    found = set()
    for root, _, files in os.walk(folder):
        for f in files:
            if f.lower().endswith(".png"):
                found.add(os.path.relpath(os.path.join(root, f), folder))
    return found


def commit_of(folder):
    try:
        with open(os.path.join(folder, "index.json"), encoding="utf-8") as fh:
            c = json.load(fh)
        return (c.get("commit") or "unknown")[:8] + (" (dirty tree)" if c.get("dirty") else "")
    except (OSError, ValueError):
        return "unknown"


def font(size):
    for p in FONT_PATHS:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def same(a, b):
    return a.size == b.size and ImageChops.difference(a, b).getbbox() is None


def side_by_side(a, b, labels):
    h = max(a.height, b.height)
    scale = min(1.0, MAX_WIDTH / (a.width + b.width + GAP))
    sheet = Image.new("RGB", (a.width + GAP + b.width, h + LABEL_H), PAPER)
    sheet.paste(a, (0, LABEL_H))
    sheet.paste(b, (a.width + GAP, LABEL_H))
    d = ImageDraw.Draw(sheet)
    f = font(max(14, LABEL_H - 14))
    d.text((12, 8), labels[0], fill=INK, font=f)
    d.text((a.width + GAP + 12, 8), labels[1], fill=INK, font=f)
    if scale < 1.0:
        sheet = sheet.resize((round(sheet.width * scale), round(sheet.height * scale)), Image.LANCZOS)
    return sheet


def main():
    if len(sys.argv) != 4:
        sys.exit("usage: compare.py BEFORE_DIR AFTER_DIR OUT_DIR")
    before, after, out = (os.path.abspath(p) for p in sys.argv[1:])
    labels = ("before " + commit_of(before), "after " + commit_of(after))
    pb, pa = pictures(before), pictures(after)
    lines = []
    for rel in sorted(pb & pa):
        a = Image.open(os.path.join(before, rel)).convert("RGB")
        b = Image.open(os.path.join(after, rel)).convert("RGB")
        dest = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        side_by_side(a, b, labels).save(dest)
        lines.append("%s %s" % ("same   " if same(a, b) else "changed", rel))
    lines += ["before only  %s" % rel for rel in sorted(pb - pa)]
    lines += ["after only   %s" % rel for rel in sorted(pa - pb)]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "changed.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("%d pairs, %d changed; written to %s" % (len(pb & pa), sum(1 for l in lines if l.startswith("changed")), out))


if __name__ == "__main__":
    main()
