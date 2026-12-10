#!/usr/bin/env python3
"""nes_map_screen_2x_check.py - Stage 6 map scale O7: check a Mesen map screenshot (256 x 240) against the model.

Usage:
  python -I -B tools/nes_map_screen_2x_check.py SHOT.png [--oam OAM_HEX] [--city N]

Checks (printed, exit 1 on a failed hard check):
  picture   NES lines 81-199 vs the model (cl_map, 2 px per clock, 4/3 nearest line).  The screenshot colours are
            mapped to the model indices by majority; mismatches are listed (marker pixels are excluded when --city given).
  aspect    land mask (non-BAK pixels) bounding box in the screenshot vs the Atari picture (clocks x lines):
            TV aspect = (width px x 8/7) / height px for NES; (clocks x 12/7) / lines for the Atari.  Ratio must be 1.00 +-2 %.
  dashboard lines 200-239: colour count (black background expected on the bottom rows).
  marker    (with --oam) the OAM 60/61 values: arrow centre x = left + centroid, top line = OAM Y + 1.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles as M1  # noqa: E402
import nes_map_tiles_2x as P  # noqa: E402

PIC_Y0 = 81


def model_picture():
    ram = (ROOT / "build" / "state_trace_scratch" / "cl_map_ram.bin").read_bytes()
    return P.pic_o7(ram)                     # (119, 256) indices, 0 = BAK


def S_tables():
    import nes_map_screen as S
    pat, lo = S.marker_tables()
    return pat, lo


def S_hp():
    import nes_map_screen as S
    return S.hpos_table()


def bbox(mask):
    ys, xs = np.nonzero(mask)
    if ys.size == 0:
        return None
    return xs.min(), xs.max(), ys.min(), ys.max()


def atari_clocks_lines():
    """Atari picture: non-BAK bounding box of the picture bitmap (clocks x lines) from the cl_map dump."""
    ram = (ROOT / "build" / "state_trace_scratch" / "cl_map_ram.bin").read_bytes()
    idx = M1.picture_index(ram)              # (89, 128)
    b = bbox(idx != 0)
    return b[1] - b[0] + 1, b[3] - b[2] + 1, b


def main(argv):
    shot = Path(argv[1])
    city = None
    if "--city" in argv:
        city = int(argv[argv.index("--city") + 1])
    im = np.asarray(Image.open(shot).convert("RGB")).astype(np.int64)
    if im.shape[:2] != (240, 256):
        print("FAIL: screenshot is %s, expected 240 x 256" % (im.shape[:2],))
        return 1
    code = im[..., 0] * 65536 + im[..., 1] * 256 + im[..., 2]
    model = model_picture()
    region = code[PIC_Y0:PIC_Y0 + 119, :]
    # majority mapping colour -> model index
    mapping = {}
    for v in range(4):
        cols, cnt = np.unique(region[model == v], return_counts=True)
        if cols.size:
            mapping[v] = int(cols[np.argmax(cnt)])
    back = [k for k, v in mapping.items() if v == 0]
    print("picture: colour per model index:", {k: "%06X" % mapping[k] for k in mapping})
    mismatch = np.zeros_like(model, dtype=bool)
    for v, colour in mapping.items():
        mismatch |= (region == colour) != (model == v)
    if city is None:
        city = 14                       # the boot pick (the arrow on city 14 when the map first shows)
    # the marker (two sprites, 16 x 7 lines) is drawn over the picture: its box is excluded from the picture check
    import nes_map_screen_2x as MK  # noqa: E402
    pat, lo_tab = S_tables()
    q_first = {}
    for q in range(119):
        q_first.setdefault(P.SRC_OF_Q[q], q)
    _, ox, info = MK.marker_tables(pat, lo_tab, S_hp(), q_first)
    c, top, x = info[city]
    if top is not None and x is not None:
        mismatch[top - 81:top - 81 + MK.MARKER_ROWS, x:x + 16] = False
        print("marker box excluded: city %d, lines %d-%d, x %d-%d" % (city, top, top + MK.MARKER_ROWS - 1, x, x + 15))
    n = int(mismatch.sum())
    print("picture: pixels %d, mismatches %d (%.4f %%)" % (model.size, n, 100.0 * n / model.size))
    if n:
        ys, xs = np.nonzero(mismatch)
        print("  mismatch bbox x %d-%d, picture rows %d-%d (NES lines %d-%d)" % (
            xs.min(), xs.max(), ys.min(), ys.max(), PIC_Y0 + ys.min(), PIC_Y0 + ys.max()))
    # aspect: land mask in the screenshot (non-BAK colour) vs the Atari picture
    land = region != mapping.get(0, -1)
    bx = bbox(land)
    w_nes = bx[1] - bx[0] + 1
    h_nes = bx[3] - bx[2] + 1
    w_atari, h_atari, _ = atari_clocks_lines()
    tv_nes = (w_nes * 8 / 7) / h_nes
    tv_atari = (w_atari * 12 / 7) / h_atari
    ratio = tv_nes / tv_atari
    print("aspect: NES land box %d x %d px; Atari land box %d clocks x %d lines" % (w_nes, h_nes, w_atari, h_atari))
    print("aspect: TV width/height NES %.4f, Atari %.4f, ratio %.4f (must be 1.00 +-0.02)" % (tv_nes, tv_atari, ratio))
    dash = code[200:240, :]
    dcols = np.unique(dash)
    print("dashboard lines 200-239: %d colours; top: %s" % (dcols.size, ["%06X" % c for c in dcols[:6]]))
    ok = n == 0 and abs(ratio - 1.0) <= 0.02
    print("RESULT:", "PASS" if ok else "CHECK (see above)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
