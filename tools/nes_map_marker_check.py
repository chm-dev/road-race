#!/usr/bin/env python3
"""nes_map_marker_check.py - Stage 6 map scale O7: destination marker vs the city dot, from the Mesen marker sweep.

Input: build/map_scratch/mesen_marker.json (node tools/nes_map_screen_trace.mjs marker: OAM 60-61 and a screenshot per
city).  For each city the check measures in the screenshot:
  arrow   the white sprite pixels (colour $20 = FFFEFF) in the arrow's rows, centroid x and y;
  dot     the grey cross block (colour 4F4F4F, the dot the picture draws for the city) above the arrow, centroid x and y.
Expected: dot x = 2 x HPOSP2 - 111.5 (NES), dot y = the picture line of the Atari dot (raw row lo - 17 = p_top - 1)
mapped by the picture's 4/3 rule; arrow centre x = dot x (the user's rule: the arrow sits directly under the dot).
Reports the differences (NES pixels) and exits 1 if any visible city differs by more than 1 px in x.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_screen as S  # noqa: E402
import nes_map_tiles_2x as P  # noqa: E402

WHITE, GREY = 0xFFFEFF, 0x4F4F4F
MODEL_COL = {0: 0x002A88, 1: 0xFFFEFF, 2: 0x4F4F4F, 3: 0x388700}   # the screen colours of the picture indices (pending_a)
MODEL = P.pic_o7((ROOT / "build" / "state_trace_scratch" / "cl_map_ram.bin").read_bytes())


def main(argv):
    src = ROOT / "build" / "map_scratch" / "mesen_marker.json"
    data = json.loads(src.read_text(encoding="utf-8"))
    pat, lo_tab = S.marker_tables()
    hp_tab = S.hpos_table()
    q_first = {}
    for q in range(119):
        q_first.setdefault(P.SRC_OF_Q[q], q)
    lit = []
    from nes_map_screen_2x import marker_pattern, MARKER_SRC  # noqa: E402  (same pattern as the ROM data)
    _, lit = marker_pattern(pat)
    centroid = sum(lit) / len(lit)
    worst = 0.0
    bad = []
    print("city  top  x0  arrow_cx  dot_x  d_x   arrow_top  grey_bottom  d_y  OAM61X-OAM60X  note")
    for rec in data["cities"]:
        c = rec["c"]
        oam = rec["oam"]
        y60, t60, a60, x60 = oam[0], oam[1], oam[2], oam[3]
        y61, t61, a61, x61 = oam[4], oam[5], oam[6], oam[7]
        if y60 == 0xF0:
            print("%3d  hidden" % c)
            continue
        top = (y60 + 1) & 0xFF
        dot_x = 2 * hp_tab[c] - 111.5
        p_top = lo_tab[c] - 89
        exp_top = 81 + q_first.get(p_top, -99)
        im = np.asarray(Image.open(ROOT / rec["shot"]).convert("RGB")).astype(int)
        code = im[..., 0] * 65536 + im[..., 1] * 256 + im[..., 2]
        # arrow: white pixels in the marker rows, window x0-4 .. x0+20
        wy0, wy1 = top, top + 7
        wx0, wx1 = x60, x60 + 16                  # the two sprites (OAM 60 + 61) only
        # the arrow = the pixels that differ from the model picture (the picture itself has white pixels: index 1)
        lines = np.arange(wy0, wy1) - 81
        win = code[wy0:wy1, wx0:wx1]
        model_col = np.zeros(win.shape, dtype=np.int64)
        for r, q in enumerate(lines):
            if 0 <= q < 119:
                for cc in range(wx1 - wx0):
                    model_col[r, cc] = MODEL_COL[int(MODEL[q, wx0 + cc])]
        mask = (win != model_col) & (win == WHITE)
        ys, xs = np.nonzero(mask)
        if ys.size == 0:
            print("%3d  no arrow pixels" % c)
            bad.append(c)
            continue
        arrow_cx = (xs.mean() + wx0)
        arrow_top = ys.min() + wy0
        # dot: grey pixels in a window above the arrow (the dot is 1-3 lines above its arm)
        gy0, gy1 = top - 8, top
        gx0, gx1 = int(dot_x) - 8, int(dot_x) + 9
        gwin = code[gy0:gy1, gx0:gx1]
        gys, gxs = np.nonzero(gwin == GREY)
        if gys.size == 0:
            dot_cx, grey_bottom = float('nan'), float('nan')
        else:
            dot_cx = gxs.mean() + gx0
            grey_bottom = gys.max() + gy0
        d_x = arrow_cx - dot_x
        d_y = arrow_top - grey_bottom if gys.size else float('nan')
        note = "" if abs(d_x) <= 1.0 else "X>1px"
        worst = max(worst, abs(d_x))
        if abs(d_x) > 1.0:
            bad.append(c)
        print("%3d  %3d  %3d  %8.2f  %6.1f  %+5.2f  %8d  %10.0f  %+4.0f  %+5d  %s" % (
            c, top, x60, arrow_cx, dot_x, d_x, arrow_top, grey_bottom, d_y, x61 - x60, note))
        if top != exp_top + 0 and abs(top - exp_top) > 0:
            print("     note: OAM top %d != picture mapping top %d" % (top, exp_top))
        if x61 != x60 + 8:
            print("     note: OAM 61 X %d != OAM 60 X + 8" % x61)
    print("worst |arrow centre - dot| x = %.2f px over %d cities; cities over 1 px: %s" % (
        worst, len(data["cities"]), bad or "none"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
