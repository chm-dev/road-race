#!/usr/bin/env python3
"""tests/nes_oam_dash.mjs helper: compare dashboard sprite boxes between screenshots.
  python -I tools/nes_oam_dashcmp.py bank1.png bank0.png bank1junk.png '[oam bytes 4-15 of bank1]' '[... bank0]'
Box = 8x16 of each OAM entry 1-3 that is on screen (Y < $EF), union over both ROMs."""
import json
import sys

from PIL import Image


def boxes(oam):
    out = []
    for e in range(3):
        y, t, a, x = oam[4 * e:4 * e + 4]
        if y < 0xEF:
            out.append((x, y + 1))
    return out


def main():
    a, b, c = (Image.open(p).convert("RGB") for p in sys.argv[1:4])
    oa, ob = json.loads(sys.argv[4]), json.loads(sys.argv[5])
    bx = sorted(set(boxes(oa)) | set(boxes(ob)))
    px = set()
    for x0, y0 in bx:
        for y in range(y0, min(240, y0 + 16)):
            for x in range(x0, min(256, x0 + 8)):
                px.add((x, y))
    box_bad = sum(1 for p in px if a.getpixel(p) != b.getpixel(p))
    junk_bad = sum(1 for p in px if a.getpixel(p) != c.getpixel(p))
    l178 = sum(1 for x in range(256) if a.getpixel((x, 178)) != b.getpixel((x, 178)))
    rest = sum(1 for y in range(179, 240) for x in range(256) if (x, y) not in px and a.getpixel((x, y)) != b.getpixel((x, y)))
    print(json.dumps({"boxes": bx, "box_px": len(px), "box_bad": box_bad, "junk_bad": junk_bad, "l178": l178, "rest_bad": rest}))


if __name__ == "__main__":
    main()
