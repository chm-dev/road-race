#!/usr/bin/env python3
"""Pixel diff of two Mesen screenshots over a line range (tests/nes_oam_m2_dummies.mjs).

  python -I tools/nes_oam_shotdiff.py a.png b.png [y0 y1]     (NES lines y0..y1 inclusive, default 0..239)
Prints {"diff": n, "first": y, "last": y, "rows": {y: n, ...}}."""
import json
import sys

from PIL import Image


def main():
    a = Image.open(sys.argv[1]).convert("RGB")
    b = Image.open(sys.argv[2]).convert("RGB")
    y0 = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    y1 = int(sys.argv[4]) if len(sys.argv) > 4 else 239
    rows = {}
    for y in range(y0, min(y1, a.height - 1) + 1):
        n = sum(1 for x in range(a.width) if a.getpixel((x, y)) != b.getpixel((x, y)))
        if n:
            rows[y] = n
    print(json.dumps({"size": [a.width, a.height], "diff": sum(rows.values()), "first": min(rows, default=-1),
                      "last": max(rows, default=-1), "rows": rows}))


if __name__ == "__main__":
    main()
