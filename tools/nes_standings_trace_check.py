#!/usr/bin/env python3
"""Pixel check of the Mesen screenshots of tools/nes_standings_trace.mjs against the approved mockup code.

Each pixel of rows 2-29 is classed by the mockup colour expected there; one Mesen RGB value per class, the same in
every shot, so the check does not depend on the emulator's NES palette.  Row 1 (the cycling title) must show the title
glyphs in one colour (or none, while that colour equals the background).

Usage: python -I -B tools/nes_standings_trace_check.py
"""
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import host_standings as H                           # noqa: E402

M = H.M
OUT = ROOT / "shots" / "standings"


def main():
    H.load_recmph()
    cases = json.loads((OUT / "cases.json").read_text())
    rgb_of, bad_total = {}, 0
    for c in cases:
        case = dict(c, recmph=H.RECMPH[c["route"] - 1] if c["route"] != 4 else [])
        want = H.expected(case)
        if c["frame"] & 16:                          # prompt phase: the letters of rows 22-23 are inverse
            for y in range(176, 192):
                for x0 in range(0, 256, 8):
                    lit = any(want[(y & ~7) + j][x0 + i] != M.BG for i in range(8) for j in range(8))
                    if lit:
                        for i in range(8):
                            want[y][x0 + i] = M.BG if want[y][x0 + i] == M.WHITE else M.WHITE
        im = Image.open(OUT / c["file"]).convert("RGB")
        if im.size != (256, 240):
            print("FAIL %s: size %s" % (c["file"], im.size))
            return 1
        px = im.load()
        bad, first = 0, None
        title = set()
        for y in range(240):
            for x in range(256):
                got, w = px[x, y], want[y][x]
                if y >> 3 == 1:
                    if w == M.TITLE:
                        title.add(got)
                        continue
                if rgb_of.setdefault(w, got) != got:
                    bad += 1
                    first = first or (x >> 3, y >> 3, got, w)
        if len(title) > 1:
            bad += 1
            first = first or ("title colours", title)
        bad_total += bool(bad)
        print("%s %-36s %s" % ("PASS" if not bad else "FAIL", c["file"], "" if not bad else "%d px, first %s" % (bad, first)))
    if len(set(rgb_of.values())) != len(rgb_of):
        print("FAIL: two classes share one screen colour", rgb_of)
        bad_total += 1
    print("nes_standings_trace_check: %d screens, %d bad; colours %s" % (len(cases), bad_total, rgb_of))
    return 1 if bad_total else 0


if __name__ == "__main__":
    raise SystemExit(main())
