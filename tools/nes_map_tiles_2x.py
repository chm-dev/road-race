#!/usr/bin/env python3
"""Stage 6 step 3c (map scale O7): map picture -> NES tiles at 2 x 4/3 (256 x 119 px). Docs: docs/STAGE6_MAP_SCALE.md,
docs/STAGE6_MAP_SCALE_BUILD.md.  The 1.5x generator (tools/nes_map_tiles.py, D15) stays for the record; this one replaces
it for the map picture (user decision 2026-12-09: "bigger, still TV-correct").

Geometry (the same Atari dumps as tools/nes_map_tiles.py, build/state_trace_scratch/*_map_ram.bin):
  * Atari picture: 128 colour clocks x 89 lines, 2 bpp, stride 32 (see nes_map_tiles.py).
  * Horizontal: each clock -> 2 NES px (x 0..255, full width).
  * Vertical: 4/3, nearest source line: NES picture line q (0..118) shows source line SRC[q] = floor((q+0.5) * 89/119).
    Every source line 0..88 is shown at least once (checked).
  * Picture NES lines Y0..Y0+118 with Y0 = 81 (the only offset where the picture, the 2x text and the split fit the
    CHR tables; see docs/STAGE6_MAP_SCALE_BUILD.md).  Canvas: 15 tile rows (NES 80-199), canvas line 0 blank.
  * Split at tile row SPLIT_ROW = 8 (NES line 144): rows 0-7 -> pattern table $0000 (T), rows 8-14 -> $1000 (B).
  * $1000 physical slots for B (the road owns $1000 32-43 and 122-254; the map owns 2-7): PHYS = [0, 1, 8..31, 44..121].
    B tile n (n >= 1) goes to PHYS_SEQ[n-1]; file map_1000_phys.chr is the 104 physical slots in PHYS order.

Outputs (binary, under assets/nes/map2x/):
  map_0000.chr      T table, tiles 0..T-1 (tile 0 = blank)
  map_1000_phys.chr 104 tiles: $1000 slots 0, 1, 8..31, 44..121 in that order (slot 0 blank, slot 121 spare)
  map_nt2x.bin      per dump state: 15 x 32 cells (NT rows 10-24): T index (rows 0-7) or $1000 slot (rows 8-14)
  layout2x.json     counts, split, phys map, hit cell candidates, colours

Usage:
  python -I -B tools/nes_map_tiles_2x.py           gen + check (exit 1 on any failure)
  python -I -B tools/nes_map_tiles_2x.py check     check the written files against the dumps
  python -I -B tools/nes_map_tiles_2x.py counts    counts for the split and the capacities (no files)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles as M1  # noqa: E402  (dumps, picture_index, encode/decode, colours, dl checks; 1.5x code unused here)

OUT = ROOT / "assets" / "nes" / "map2x"
Y0 = 81
YO = Y0 % 8                      # canvas line of picture line 0 (1)
CANVAS_ROWS = 15                 # NES 80-199
TILE_ROW0 = Y0 // 8              # 10 (NES line 80)
COLS = 32                        # 256 px
PIC_LINES = 119
SRC_LINES = 89
SPLIT_ROW = 8                    # T = rows 0-7 ($0000), B = rows 8-14 ($1000); NES line 144
PHYS = [0, 1] + list(range(8, 32)) + list(range(44, 122))   # $1000 slots written by the map (104 entries)
PHYS_SEQ = [1] + list(range(8, 32)) + list(range(44, 122))  # slots for B tiles 1..103 (103 entries)
T_BUDGET = 256
B_BUDGET = 104                   # slots usable for B: PHYS_SEQ + blank (2-7 hit and marker, 32-43 road, 122+ dashboard)
HIT_ROW = 7                      # canvas row of the sprite-0 hit line (NES 136-143, line 143)


def fail(msg: str):
    print("FAIL:", msg)
    sys.exit(1)


SRC_OF_Q = [int(np.floor((q + 0.5) * SRC_LINES / PIC_LINES)) for q in range(PIC_LINES)]


def pic_o7(ram: bytes) -> np.ndarray:
    """(119, 256) colour indices: 2 px per clock, nearest source line for the 4/3 vertical."""
    idx = M1.picture_index(ram)                 # (89, 128)
    wide = np.repeat(idx, 2, axis=1)            # (89, 256)
    return wide[SRC_OF_Q]


def canvas_of(pic: np.ndarray) -> np.ndarray:
    c = np.zeros((CANVAS_ROWS * 8, 256), dtype=np.uint8)
    c[YO:YO + PIC_LINES] = pic
    return c


def keys(canvas: np.ndarray):
    return [[canvas[8 * r:8 * r + 8, 8 * c:8 * c + 8].tobytes() for c in range(COLS)] for r in range(CANVAS_ROWS)]


RUNTIME_STATES = ["cl_map"]      # the NES uploads the cl_map nametable only (src/nes/gen/map_screen_data.s, state 0);
                                 # the 8 other dumps (weather, marks) are not shown, so their tiles are not budgeted.


def build(split_row: int = SPLIT_ROW, names=None, strict: bool = True):
    states = [(n, r) for n, r in M1.load_states() if n in (names or RUNTIME_STATES)]
    if not states:
        fail("no runtime map state")
    per = []
    for name, ram in states:
        per.append((name, keys(canvas_of(pic_o7(ram)))))
    blank = bytes(64)
    t_tab, t_idx = [blank], {blank: 0}
    b_tab, b_idx = [blank], {blank: 0}
    for _, ks in per:
        for r in range(CANVAS_ROWS):
            tab, idx = (t_tab, t_idx) if r < split_row else (b_tab, b_idx)
            for k in ks[r]:
                if k not in idx:
                    idx[k] = len(tab)
                    tab.append(k)
    if strict and len(t_tab) > T_BUDGET:
        fail(f"T table {len(t_tab)} > {T_BUDGET}")
    if strict and len(b_tab) - 1 > len(PHYS_SEQ):
        fail(f"B table {len(b_tab)} tiles: more than {len(PHYS_SEQ)} non-blank slots (budget {B_BUDGET} incl. blank)")
    if not strict:
        return {"split_row": split_row, "t_tab": t_tab, "b_tab": b_tab, "per": per, "nt": [], "phys_img": [],
                "states": [n for n, _ in per]}
    # physical $1000 image (104 slots in PHYS order); B tile n -> slot PHYS_SEQ[n-1]
    phys_img = [blank] * len(PHYS)
    slot_pos = {s: i for i, s in enumerate(PHYS)}
    for n in range(1, len(b_tab)):
        phys_img[slot_pos[PHYS_SEQ[n - 1]]] = b_tab[n]
    nt = []
    for _, ks in per:
        cells = bytearray()
        for r in range(CANVAS_ROWS):
            for c in range(COLS):
                k = ks[r][c]
                if r < split_row:
                    cells.append(t_idx[k])
                else:
                    n = b_idx[k]
                    cells.append(PHYS_SEQ[n - 1] if n else 0)
        nt.append(bytes(cells))
    return {"states": [n for n, _ in per], "per": per, "t_tab": t_tab, "t_idx": t_idx, "b_tab": b_tab, "b_idx": b_idx,
            "phys_img": phys_img, "nt": nt, "split_row": split_row}


def hit_candidates(b: dict):
    """Canvas row HIT_ROW cells that are blank (tile 0) in every state: the sprite-0 hit cell must be one of these."""
    cands = []
    for c in range(COLS):
        if all(b["nt"][i][HIT_ROW * COLS + c] == 0 for i in range(len(b["nt"]))):
            cands.append(c)
    return cands


def counts_line(b: dict) -> str:
    return ("split row %d (NES %d): T %d (rows 0-%d, $0000 incl. blank), B %d (rows %d-14, incl. blank; slots %d)"
            % (b["split_row"], TILE_ROW0 * 8 + 8 * b["split_row"], len(b["t_tab"]), b["split_row"] - 1,
               len(b["b_tab"]), b["split_row"], len(PHYS_SEQ)))


def write(b: dict):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "map_0000.chr").write_bytes(b"".join(M1.encode_tile(t) for t in b["t_tab"]))
    (OUT / "map_1000_phys.chr").write_bytes(b"".join(M1.encode_tile(t) for t in b["phys_img"]))
    (OUT / "map_nt2x.bin").write_bytes(b"".join(b["nt"]))
    lay = {
        "y0": Y0, "yo": YO, "canvas_rows": CANVAS_ROWS, "tile_row0": TILE_ROW0, "cols": COLS, "split_row": SPLIT_ROW,
        "split_nes_line": 8 * TILE_ROW0 + 8 * SPLIT_ROW, "t_tiles": len(b["t_tab"]), "b_tiles": len(b["b_tab"]),
        "phys": PHYS, "phys_seq": PHYS_SEQ, "states": b["states"], "hit_row": HIT_ROW,
        "hit_cells_blank_all_states": hit_candidates(b), "src_of_q": SRC_OF_Q,
    }
    (OUT / "layout2x.json").write_text(json.dumps(lay, indent=1), encoding="utf-8")


def check(b: dict):
    """Reconstruct every state from the WRITTEN files and compare with the model (byte exact)."""
    t_raw = (OUT / "map_0000.chr").read_bytes()
    p_raw = (OUT / "map_1000_phys.chr").read_bytes()
    nt_raw = (OUT / "map_nt2x.bin").read_bytes()
    t = [M1.decode_tile(t_raw[i:i + 16]) for i in range(0, len(t_raw), 16)]
    p = [M1.decode_tile(p_raw[i:i + 16]) for i in range(0, len(p_raw), 16)]
    if len(t) > T_BUDGET or len(p) != len(PHYS):
        fail("table size")
    n = CANVAS_ROWS * COLS
    bad = 0
    for i, (name, ks) in enumerate(b["per"]):
        cells = nt_raw[i * n:(i + 1) * n]
        for r in range(CANVAS_ROWS):
            for c in range(COLS):
                v = cells[r * COLS + c]
                if r < SPLIT_ROW:
                    if v >= len(t) or t[v] != ks[r][c]:
                        bad += 1
                else:
                    if v not in PHYS or p[PHYS.index(v)] != ks[r][c]:
                        bad += 1
        print(f"  {name}: cells checked {n}, mismatches so far {bad}")
    if bad:
        fail(f"{bad} tile mismatches")
    print("PASS: reconstruction byte-exact (all states, %d cells each)" % n)


def main(argv):
    mode = argv[1] if len(argv) > 1 else "gen"
    b = build()
    print(counts_line(b))
    if mode == "counts":
        for s in range(1, 16):
            x = build(s, strict=False)
            print("    split row %2d (NES %3d): T %3d  B %3d  (caps 134.. / 104: %s)" % (
                s, TILE_ROW0 * 8 + 8 * s, len(x["t_tab"]), len(x["b_tab"]),
                "fits" if len(x["t_tab"]) <= T_BUDGET else "T over"))
        return 0
    cands = hit_candidates(b)
    print("hit-line cells (NES line 143, canvas row %d) blank in all states: %s" % (HIT_ROW, cands or "NONE"))
    if mode == "gen":
        write(b)
        print("wrote", OUT.relative_to(ROOT))
    check(b)
    print("OK 2x picture")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
