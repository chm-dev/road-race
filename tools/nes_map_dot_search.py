#!/usr/bin/env python3
"""nes_map_dot_search.py - Stage 6 map scale O7: the city dots found in the picture itself (no formula).

The dot is the Atari white cross (raw rows 3: 2 px, 6 px, 2 px at 2 px per clock).  On the NES picture (4/3 vertical)
it is 4 lines: an arm, two 6-px lines and an arm.  For each city the search takes the cross shape over the cl_map
picture (model indices) in a window around the formula position (2 x HPOSP2 - 111.5 horizontally, the picture line
of the arrow top - 2 vertically) and reports the best match (the most cross-colour pixels in the template).

Output per city: the bitmap dot centre, the formula dot x, the arrow centre x (from the marker tables), and the
arrow top vs the dot's bottom line.  Exit 1 if a city's dot is not found (score < 10) or the arrow centre is more than
1 px from the bitmap dot.
"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_screen as S  # noqa: E402
import nes_map_tiles_2x as P  # noqa: E402
import nes_map_screen_2x as G  # noqa: E402

MODEL = P.pic_o7((ROOT / "build" / "state_trace_scratch" / "cl_map_ram.bin").read_bytes())   # (119, 256)
CROSS = 2           # index of the dot colour in the picture (the grey cross of city 14, see docs)


# The cross on the NES: 4 lines (the Atari 3 raw rows 2/6/2 stretched by 4/3): arm, one or two 6-px rows, arm(s).
# Two row patterns (the stretch depends on the phase): arm 2 px, mid 6 px, arm 2 px, arm 2 px / arm, mid, mid, arm.
PATTERNS = [
    [(2, "arm"), (2, "arm"), (6, "mid"), (2, "arm")],     # top arm doubled (city 0)
    [(2, "arm"), (6, "mid"), (6, "mid"), (2, "arm")],     # middle doubled (city 14)
    [(2, "arm"), (6, "mid"), (2, "arm"), (2, "arm")],     # bottom arm doubled (city 6)
]
WIN = 3                  # search window (NES px) around the formula position; a cross further away is reported


def pattern_pixels(b, t, pat):
    """(x, y) pixels of one cross pattern with the 2-px arm starting at x = b (centre b + 0.5)."""
    px = []
    for k, (w, kind) in enumerate(pat):
        y = t + k
        xs = range(b, b + 2) if kind == "arm" else range(b - 2, b + 4)
        px += [(x, y) for x in xs]
    return px


def score_at(b, t, pat):
    """+1 per cross-colour pixel (white 1 or grey 2) in the pattern, -1 per background (0) or land (3) pixel."""
    s = 0
    for x, y in pattern_pixels(b, t, pat):
        q = y - 81
        if not (0 <= q < 119 and 0 <= x < 256):
            s -= 1
            continue
        v = MODEL[q, x]
        s += 1 if v in (1, 2) else -1
    return s


def find_dot(ox, oy):
    best = (-99, None, None, None)
    for b in range(int(ox) - WIN, int(ox) + WIN + 1):
        for t in range(int(oy) - WIN, int(oy) + WIN + 1):
            for pat in PATTERNS:
                s = score_at(b, t, pat)
                if s > best[0]:
                    best = (s, b, t, pat)
    return best


def main(argv):
    global CENTROID
    pat, lo_tab = S.marker_tables()
    hp_tab = S.hpos_table()
    _, lit = G.marker_pattern(pat)
    CENTROID = sum(lit) / len(lit)
    q_first = {}
    for q in range(119):
        q_first.setdefault(P.SRC_OF_Q[q], q)
    _, ox_tab, info = G.marker_tables(pat, lo_tab, hp_tab, q_first)
    fails = []
    print("city  formula_x  dot_x(bitmap)  score  arrow_cx  d_x  arrow_top  dot_bottom  gap")
    for c in range(27):
        cc, top, x0 = info[c]
        if top is None or x0 is None:
            print("%3d  hidden" % c)
            continue
        fx = 2 * hp_tab[c] - 111.5
        oy = top - 2                 # the Atari dot is one raw row above the arrow top: NES about top - 2
        score, b, t, pat = find_dot(fx - 0.5, oy)
        if score < 10:
            fails.append((c, "dot not found", score))
            print("%3d  %9.1f  not found (score %d)" % (c, fx, score))
            continue
        dot_x = b + 0.5
        dot_bottom = t + len(pat) - 1
        arrow_cx = x0 + CENTROID
        d_x = arrow_cx - dot_x
        gap = top - dot_bottom
        flag = "" if abs(d_x) <= 1.0 else "  <-- >1 px"
        if abs(d_x) > 1.0:
            fails.append((c, "arrow vs dot", d_x))
        print("%3d  %9.1f  %12.1f  %5d  %8.2f  %+4.2f  %9d  %10d  %+3d%s" % (
            c, fx, dot_x, score, arrow_cx, d_x, top, dot_bottom, gap, flag))
    print("cities over 1 px or not found:", fails or "none")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
