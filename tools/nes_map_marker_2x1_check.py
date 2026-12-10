#!/usr/bin/env python3
"""nes_map_marker_2x1_check.py - Stage 6 map 2 x 1: destination arrow and start ring on screen, against the Atari.

Input: build/map_scratch/mesen_marker.json (node tools/nes_map_screen_trace.mjs marker).  The check looks only at the
screenshots (pixels in the arrow colour $28 and the ring colour $35), never at the generator's position tables:
  1. Altirra screenshots (shots/map_flash A, B, C and build/state_trace_scratch/cl_map.png): the lit arrow / ring pixels
     of the same (to, from) pair, moved by the screen offset NES = Altirra + (-40, +9), must be the NES pixels exactly.
  2. Every city: the ring is concentric with a city cross of the picture, and the arrow's top right clock lies one
     clock left of and one line below a cross centre (the Atari place: lower left, tip touching the dot).
Replaces tools/nes_map_marker_check.py and tools/nes_map_dot_search.py (O7, centred arrow).  Exit 1 on a failure.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles_2x1 as P  # noqa: E402

NES_ARROW, NES_RING = (188, 190, 0), (254, 196, 234)          # Mesen RGB of NES $28 / $35
ATARI_ARROW, ATARI_RING = (203, 213, 85), (255, 170, 191)     # Altirra NTSC $1C / $4C
DX, DY = -40, 9
SCRATCH = ROOT / "build" / "state_trace_scratch"
FLASH = ROOT / "shots" / "map_flash"
ATARI = [((14, 12), FLASH / "A_first_map_ring4C_arrow1C.png"), ((6, 12), FLASH / "B_after_pick_ring4C_arrow1C.png"),
         ((7, 6), FLASH / "C_after_leg_poke_ring4C_arrow1C.png"), ((9, 14), SCRATCH / "cl_map.png")]


def mask(path, colour):
    im = np.asarray(Image.open(path).convert("RGB")).astype(int)
    return (im == np.array(colour)).all(2)


def nes_mask(path, colour):
    m = mask(path, colour)
    m[:80] = False
    m[176:] = False                                            # the dashboard uses the same colours
    return m


def points(m):
    return {(int(x), int(y)) for y, x in zip(*np.nonzero(m))}


def crosses():
    """Centres (clock, line) of the plus shapes (values 1 or 2) in the source picture."""
    idx = P.picture_idx()
    lit = (idx == 1) | (idx == 2)
    out = set()
    for y in range(1, idx.shape[0] - 1):
        for x in range(1, idx.shape[1] - 1):
            if lit[y, x] and lit[y - 1, x] and lit[y + 1, x] and lit[y, x - 1] and lit[y, x + 1]:
                out.add((x, y))
    return out


def main():
    data = json.loads((ROOT / "build" / "map_scratch" / "mesen_marker.json").read_text(encoding="utf-8"))
    cases = data["cities"]
    ok = True
    pairs = {(r["c"], r["from"]): r for r in cases}
    for (to, frm), shot in ATARI:
        rec = pairs.get((to, frm))
        if rec is None or not shot.exists():
            print("pair to %d from %d: SKIP (no %s)" % (to, frm, shot.name if rec else "NES capture"))
            ok = False
            continue
        for what, ac, nc in (("arrow", ATARI_ARROW, NES_ARROW), ("ring", ATARI_RING, NES_RING)):
            am = mask(shot, ac)
            am[:73] = False
            am[162:] = False                                   # picture lines only
            want = {(x + DX, y + DY) for x, y in points(am)}
            got = points(nes_mask(ROOT / rec["shot"], nc))
            if not want:
                print("pair to %d from %d %s: SKIP, %s has no pixel in that colour" % (to, frm, what, shot.name))
                continue
            same = want == got
            ok &= same
            print("pair to %2d from %2d %-5s: Altirra %2d px, NES %2d px, missing %d, extra %d %s" % (
                to, frm, what, len(want), len(got), len(want - got), len(got - want), "" if same else "<-- FAIL"))

    cs = crosses()
    n_arrow = n_ring = 0
    hidden = []
    for rec in cases[:27]:
        c, frm = rec["c"], rec["from"]
        shot = ROOT / rec["shot"]
        a = points(nes_mask(shot, NES_ARROW))
        r = points(nes_mask(shot, NES_RING))
        if a:
            top = min(y for _, y in a)
            right = max(x for x, y in a if y == top)           # right pixel of the tip's clock
            cross = ((right + 1) // 2, top - P.Y0 - 1)         # one clock right, one line up
            if right % 2 != 1 or cross not in cs:
                print("city %d: arrow tip (%d, %d) does not touch a cross <-- FAIL" % (c, right, top))
                ok = False
            else:
                n_arrow += 1
        else:
            hidden.append(("arrow", c))
        if r:
            x0, x1 = min(x for x, _ in r), max(x for x, _ in r)
            y0, y1 = min(y for _, y in r), max(y for _, y in r)
            cross = ((x0 + x1 + 1) // 4, (y0 + y1) // 2 - P.Y0)
            hidden_by_arrow = bool(a) and any(abs(x - ax) <= 1 and abs(y - ay) <= 1 for x, y in r for ax, ay in a)
            shape_ok = (x1 - x0 + 1, y1 - y0 + 1) == (14, 7) and x0 % 2 == 0
            if (not shape_ok and not hidden_by_arrow) or cross not in cs:
                print("ring city %d: box %d-%d x %d-%d not centred on a cross <-- FAIL" % (frm, x0, x1, y0, y1))
                ok = False
            else:
                n_ring += 1
        else:
            hidden.append(("ring", frm))
    print("arrows touching a cross %d, rings centred on a cross %d, hidden: %s" % (n_arrow, n_ring, hidden))
    ok &= n_arrow == 26 and n_ring == 26 and sorted(hidden) == [("arrow", 26), ("ring", 26)]
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
