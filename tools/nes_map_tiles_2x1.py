#!/usr/bin/env python3
"""Stage 6: map picture -> NES tiles at 2 x 1 (256 x 89 px), user decision 2026-12-10 (option B of
docs/STAGE6_MAP_SCALE2.md).  Docs: docs/STAGE6_MAP_2X1_BUILD.md.  Replaces tools/nes_map_tiles_2x.py (O7, kept for the
record).

Source (THE one place the map picture comes from; the checks import it):
  the 2848 bytes at $14E0 (89 lines, stride 32, 128 colour clocks, 2 bpp) of build/state_trace_scratch/cond_snow_map_ram.bin.
  Only these bytes are used (the dump's other fields are not boot values).  They are identical to the live first map
  (shots/map_flash/pic_first_map.bin, checked here when present).  cl_map_ram.bin is NOT the first map: Albuquerque is
  already marked visited there.

Geometry:
  * Horizontal: each colour clock -> 2 NES px (x 0..255).  Vertical: 1:1, no resampling.  Picture NES lines 82-170
    (Altirra raw screenshot (x, y) -> NES (x - 40, y + 9)).
  * Canvas: NT rows 10-21 (NES lines 80-175), canvas lines 0-1 and 91-95 blank.
  * Split at canvas row 7 (NES line 136): rows 0-6 -> pattern table $0000 (T), rows 7-11 -> $1000 (B).
  * $1000 slots (bank 0).  The map writes slots 0-31 and 44-121.  NOT usable for the picture:
      2-3     sprite-0 hit pair
      4-9     must stay blank: below the dashboard (lines 208-239) the screen shows NT1 rows 18-21, which use these tiles
      32-43   road sprites and the red fuel marker (never written)
      114-117 start ring sprites      118-121 destination arrow sprites
      122+    road dashboard / message / hit tiles (never written)

Outputs (assets/nes/map2x1/): map_0000.chr (T table), map_1000_phys.chr (104 slots: 0-31, 44-121; picture tiles only,
the screen generator adds the sprite pairs), map_nt2x1.bin (12 x 32 cells), layout2x1.json.

Usage:
  python -I -B tools/nes_map_tiles_2x1.py           gen + check (exit 1 on any failure)
  python -I -B tools/nes_map_tiles_2x1.py check     check the written files against the source
  python -I -B tools/nes_map_tiles_2x1.py counts    tile counts for every split row (no files)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles as M1  # noqa: E402  (picture_index, encode/decode)

OUT = ROOT / "assets" / "nes" / "map2x1"
SOURCE_DUMP = ROOT / "build" / "state_trace_scratch" / "cond_snow_map_ram.bin"
FIRST_MAP_PIC = ROOT / "shots" / "map_flash" / "pic_first_map.bin"
SX, SY = 2, 1
Y0 = 82                          # NES line of picture line 0
TILE_ROW0 = Y0 // 8              # 10 (NES line 80)
YO = Y0 - 8 * TILE_ROW0          # 2
CANVAS_ROWS = 12                 # NES 80-175
COLS = 32
SRC_LINES = M1.MAP_LINES         # 89
PIC_BYTES = SRC_LINES * M1.STRIDE
SPLIT_ROW = 7                    # canvas rows 0-6 -> $0000, 7-11 -> $1000 (NES line 136)
SPLIT_LINE = 8 * (TILE_ROW0 + SPLIT_ROW)
HIT_ROW = SPLIT_ROW - 1          # canvas row of the sprite-0 hit line (NES 128-135, line 135)
PHYS = list(range(0, 32)) + list(range(44, 122))              # $1000 slots written by the map (110)
PHYS_SEQ = [1] + list(range(10, 32)) + list(range(44, 114))   # picture tiles 1.. (93 non-blank slots)
T_BUDGET = 256


def fail(msg: str):
    print("FAIL:", msg)
    sys.exit(1)


def picture_bytes() -> bytes:
    """The first-map picture: 2848 bytes ($14E0 of the source dump)."""
    pic = SOURCE_DUMP.read_bytes()[M1.BITMAP:M1.BITMAP + PIC_BYTES]
    if len(pic) != PIC_BYTES:
        fail("source dump too short")
    if FIRST_MAP_PIC.exists() and FIRST_MAP_PIC.read_bytes() != pic:
        fail("%s differs from the live first map %s" % (SOURCE_DUMP.name, FIRST_MAP_PIC.name))
    return pic


def picture_idx() -> np.ndarray:
    """(89, 128) colour indices of the first map (0 = sea, 1 = white, 2 = visited cross, 3 = land)."""
    ram = bytes(M1.BITMAP) + picture_bytes()
    return M1.picture_index(ram)


def picture_nes() -> np.ndarray:
    """(89, 256) the picture as the NES shows it (lines Y0 .. Y0 + 88)."""
    return np.repeat(picture_idx(), SX, axis=1)


def keys():
    canvas = np.zeros((CANVAS_ROWS * 8, 256), dtype=np.uint8)
    canvas[YO:YO + SRC_LINES] = picture_nes()
    return [[canvas[8 * r:8 * r + 8, 8 * c:8 * c + 8].tobytes() for c in range(COLS)] for r in range(CANVAS_ROWS)]


def build(split_row: int = SPLIT_ROW, strict: bool = True):
    ks = keys()
    blank = bytes(64)
    t_tab, t_idx = [blank], {blank: 0}
    b_tab, b_idx = [blank], {blank: 0}
    for r in range(CANVAS_ROWS):
        tab, idx = (t_tab, t_idx) if r < split_row else (b_tab, b_idx)
        for k in ks[r]:
            if k not in idx:
                idx[k] = len(tab)
                tab.append(k)
    if not strict:
        return {"t_tab": t_tab, "b_tab": b_tab}
    if len(t_tab) > T_BUDGET:
        fail("T table %d > %d" % (len(t_tab), T_BUDGET))
    if len(b_tab) - 1 > len(PHYS_SEQ):
        fail("B table: %d non-blank tiles, %d slots" % (len(b_tab) - 1, len(PHYS_SEQ)))
    slot_pos = {s: i for i, s in enumerate(PHYS)}
    phys_img = [blank] * len(PHYS)
    for n in range(1, len(b_tab)):
        phys_img[slot_pos[PHYS_SEQ[n - 1]]] = b_tab[n]
    nt = bytearray()
    for r in range(CANVAS_ROWS):
        for c in range(COLS):
            k = ks[r][c]
            if r < split_row:
                nt.append(t_idx[k])
            else:
                nt.append(PHYS_SEQ[b_idx[k] - 1] if b_idx[k] else 0)
    return {"keys": ks, "t_tab": t_tab, "b_tab": b_tab, "phys_img": phys_img, "nt": bytes(nt)}


def write(b: dict):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "map_0000.chr").write_bytes(b"".join(M1.encode_tile(t) for t in b["t_tab"]))
    (OUT / "map_1000_phys.chr").write_bytes(b"".join(M1.encode_tile(t) for t in b["phys_img"]))
    (OUT / "map_nt2x1.bin").write_bytes(b["nt"])
    lay = {"y0": Y0, "yo": YO, "tile_row0": TILE_ROW0, "canvas_rows": CANVAS_ROWS, "split_row": SPLIT_ROW,
           "split_nes_line": SPLIT_LINE, "t_tiles": len(b["t_tab"]), "b_tiles": len(b["b_tab"]), "phys": PHYS,
           "phys_seq": PHYS_SEQ, "source": SOURCE_DUMP.name}
    (OUT / "layout2x1.json").write_text(json.dumps(lay, indent=1), encoding="utf-8")


def check(b: dict):
    """Rebuild the 89 x 256 picture from the WRITTEN files and compare with the source pixels."""
    t_raw = (OUT / "map_0000.chr").read_bytes()
    p_raw = (OUT / "map_1000_phys.chr").read_bytes()
    nt = (OUT / "map_nt2x1.bin").read_bytes()
    if len(p_raw) != 16 * len(PHYS) or len(nt) != CANVAS_ROWS * COLS:
        fail("file sizes")
    canvas = np.zeros((CANVAS_ROWS * 8, 256), dtype=np.uint8)
    for r in range(CANVAS_ROWS):
        for c in range(COLS):
            v = nt[r * COLS + c]
            if r < SPLIT_ROW:
                raw = t_raw[16 * v:16 * v + 16]
            else:
                i = PHYS.index(v)
                raw = p_raw[16 * i:16 * i + 16]
            canvas[8 * r:8 * r + 8, 8 * c:8 * c + 8] = np.frombuffer(M1.decode_tile(raw), np.uint8).reshape(8, 8)
    exp = np.zeros_like(canvas)
    exp[YO:YO + SRC_LINES] = picture_nes()
    bad = int((canvas != exp).sum())
    if bad:
        fail("%d canvas pixels differ" % bad)
    print("PASS: reconstruction from the written files, %d pixels, 0 differ" % canvas.size)


def main(argv):
    mode = argv[1] if len(argv) > 1 else "gen"
    if mode == "counts":
        for s in range(1, CANVAS_ROWS):
            x = build(s, strict=False)
            print("  split row %2d (NES %3d): T %3d  B %3d" % (s, 8 * (TILE_ROW0 + s), len(x["t_tab"]), len(x["b_tab"])))
        return 0
    b = build()
    print("split line %d: T %d tiles ($0000, blank incl.), B %d (blank incl.), $1000 picture slots %d..%d" % (
        SPLIT_LINE, len(b["t_tab"]), len(b["b_tab"]), PHYS_SEQ[0], PHYS_SEQ[max(len(b["b_tab"]) - 2, 0)]))
    if mode == "gen":
        write(b)
        print("wrote", OUT.relative_to(ROOT))
    check(b)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
