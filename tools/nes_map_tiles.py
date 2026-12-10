#!/usr/bin/env python3
"""Stage 6 step 3: map picture -> NES tiles at 1.5x (G5 option A, D15), split by tile row. Docs: docs/STAGE6_MAP_TILES.md.

Geometry (measured on the dumps, not assumed):
  * Active DL at $0700 (19 B copied by warm_start, then 113 entries, JVB $0700): mode 6 text lines at $0900, mode 2 line
    at $09A3, **mode E: 89 lines, LMS $14E0, 1 scanline each, first mode-E line = DL line 81 (screenshot y 73)**, then 4 mode-2
    dashboard lines at $751A (checked by `dl_walk`).
  * Mode-E line stride **32 B = 128 px** (narrow playfield), not 40 B: the screenshot colour purity is 99.2 % at stride
    32 and 64 % at stride 40 (`check`).  Colour clocks $40-$BF; screenshot x = 2 * (clock - $2C), screenshot y = DL line.
  * Colours (screenshot cl_map.png): index 0 = BAK $80, 1 = PF0 $0E, 2 = PF1 $02, 3 = PF2 $D6 (constant over the picture).

1.5x (D15, the rule of tools/resample15.py, reused unchanged): visible window = clocks $2C-$D3 (168 px). The 128-px map
row is padded with 20 clocks of index 0 (BAK) on each side, then `resample15.resample_rows(margin=2)`.  The picture lands at
NES x 32..223 = tile columns 4..27 (192 px = 24 tiles, tile aligned).  Vertical 1:1: picture line p at NES line Y0 + p.

Canvas: 12 tile rows (96 lines) x 24 tile columns, the picture at canvas line yo = Y0 % 8 (0-7).  Tile rows 0-5 use
pattern table $0000, rows 6-11 use $1000 (split at NES line 8 * (Y0 // 8 + 6)).  $1000 also holds the dashboard tiles.

Outputs (binary, like assets/nes/dashboard/): assets/nes/map/map_0000.chr, map_1000.chr (NES planar 2bpp, 16 B/tile),
map_nt_states.bin (288 B per dump state, tile index per canvas cell), map_pal.bin (4 B: BG palette 0), layout.json.

Usage:
  python -I -B tools/nes_map_tiles.py            # gen: write assets/nes/map/, print counts and budgets (exit 1 on overflow)
  python -I -B tools/nes_map_tiles.py check      # host reconstruction from the WRITTEN files vs the 1.5x model (exit 1 on mismatch)
  python -I -B tools/nes_map_tiles.py phases     # budgets for all 8 vertical phases (no files written)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import resample15 as R15  # noqa: E402  (D15 rule, reused unchanged)

SCRATCH = ROOT / "build" / "state_trace_scratch"
SHOT = SCRATCH / "cl_map.png"
DL_DUMP = SCRATCH / "cl_map_ram.bin"
DRIVE_DUMP = SCRATCH / "cl_a_ram.bin"
PALETTE_JSON = ROOT / "tests" / "data" / "palette_map.json"
DASH_CHR = ROOT / "assets" / "nes" / "dashboard" / "M1_user" / "dash.chr"
OUT = ROOT / "assets" / "nes" / "map"

DL0 = 0x0700
BITMAP = 0x14E0
MAP_LINES = 89
STRIDE = 32                 # narrow playfield: 128 px per line
PX = 128
WIN_CLOCK0, VIS_CLOCK0, VIS_W = 0x40, 0x2C, 168
PAD = WIN_CLOCK0 - VIS_CLOCK0          # 20 clocks each side (D15 visible window)
MARGIN = 2                              # NES margin of the visible window (resample15 'visible')
PIC_X0 = R15.x_nes(PAD, MARGIN)         # 32
PIC_W = R15.x_nes(PAD + PX, MARGIN) - PIC_X0   # 192
TILE_COLS = PIC_W // 8                  # 24
CANVAS_ROWS = 12                        # 96 lines: 89 + yo <= 96
Y0 = 82                                 # NES line of picture line 0 (NES = beam - 7, beam = shot y + 16, shot y = 73)
SPLIT = 6                               # canvas tile rows 0-5 -> $0000, 6-11 -> $1000
BUDGET = 256
DASH_BASE = 121                         # $1000 index of dash.chr tile 0 (= IDX_DASH in tools/nes_road_gen.py)
ORIGIN_TILE_ROW = Y0 // 8               # 10: NES line 80, canvas tile row 0
MAP_ATARI = {0: 0x80, 1: 0x0E, 2: 0x02, 3: 0xD6}   # BAK, PF0, PF1, PF2 (checked against the screenshot by `check`)
SHOT_X0, SHOT_Y0 = 2 * (WIN_CLOCK0 - 0x2C), 73      # screenshot position of the first picture pixel / line
MODE_LINES = {0x2: 8, 0x3: 10, 0x4: 8, 0x5: 16, 0x6: 8, 0x7: 16, 0x8: 8, 0x9: 4, 0xA: 4, 0xB: 2, 0xC: 1,
              0xD: 2, 0xE: 1, 0xF: 1}
MAP_DL_STATES = ["cl_map", "cond_constr_map", "cond_condemned_map", "cond_fog_map", "cond_rain_map",
                 "cond_snow_map", "cond_steer_map", "tourfin_map", "tourfin_map0"]


class Fail(SystemExit):
    pass


def fail(msg: str):
    print("FAIL:", msg)
    raise Fail(1)


# ----------------------------------------------------------------------------- display list
def dl_walk(ram: bytes):
    """Walk the map DL from $0700 (ANTIC rules; only the modes this DL uses).  Returns entries and the mode E run."""
    pc, scan, entries = DL0, 0, []
    for _ in range(400):
        ins = ram[pc]
        pc += 1
        op = ins & 0x0F
        if op == 0x0:
            n = ((ins >> 4) & 7) + 1
            entries.append(("blank", n, None, scan))
            scan += n
            continue
        if op == 0x1:
            addr = ram[pc] | (ram[pc + 1] << 8)
            entries.append(("jvb" if ins & 0x40 else "jmp", 0, addr, scan))
            break
        addr = None
        if ins & 0x40:
            addr = ram[pc] | (ram[pc + 1] << 8)
            pc += 2
        if op not in MODE_LINES:
            fail(f"DL mode {op:X} not handled")
        entries.append((f"mode{op:X}", MODE_LINES[op], addr, scan))
        scan += MODE_LINES[op]
    return entries


def dl_signature(ram: bytes):
    """Structure of the map DL: (kind, lines, DL line, LMS) with LMS kept only for the picture and dashboard."""
    keep = (BITMAP, 0x751A)
    return [(k, n, s, a if a in keep else None) for k, n, a, s in dl_walk(ram)]


def check_dl(ram: bytes, name: str):
    e = dl_walk(ram)
    idx = next((i for i, x in enumerate(e) if x[0] == "modeE"), None)
    if idx is None or e[idx][2] != BITMAP or e[idx][1] != 1:
        fail(f"{name}: first mode E entry is not LMS $14E0: {e[idx] if idx is not None else None}")
    run = 0
    for x in e[idx:]:
        if x[0] != "modeE":
            break
        if run and x[2] is not None:
            fail(f"{name}: LMS inside the mode E run at DL line {x[3]}")
        run += 1
    if run != MAP_LINES:
        fail(f"{name}: mode E run {run} != {MAP_LINES}")
    first_e = e[idx][3]
    if first_e != SHOT_Y0 + 8:          # screenshot y = DL line - 8 (resample15 geometry)
        fail(f"{name}: first mode-E DL line {first_e} != {SHOT_Y0 + 8}")
    mode_e = e[idx:idx + run]
    dash = [x for x in e if x[2] == 0x751A]
    if not dash or dash[0][0] != "mode2":
        fail(f"{name}: dashboard LMS $751A not found")
    return {"first_mode_e_scanline": first_e, "mode_e_lines": run, "dash_lms": "$751A"}


# ----------------------------------------------------------------------------- picture
def picture_index(ram: bytes) -> np.ndarray:
    """Atari map bitmap -> (89, 128) colour indices (2 bpp, MSB first, stride 32)."""
    bm = np.frombuffer(ram[BITMAP:BITMAP + MAP_LINES * STRIDE], dtype=np.uint8).reshape(MAP_LINES, STRIDE)
    idx = np.zeros((MAP_LINES, PX), dtype=np.uint8)
    for x in range(PX):
        idx[:, x] = (bm[:, x >> 2] >> (6 - 2 * (x & 3))) & 3
    return idx


def model_picture(ram: bytes) -> np.ndarray:
    """1.5x model: (89, 192) NES indices at the picture's NES columns (resample15 visible window, margin 2)."""
    idx = picture_index(ram)
    row168 = np.zeros((MAP_LINES, VIS_W), dtype=np.uint8)
    row168[:, PAD:PAD + PX] = idx
    out = R15.resample_rows(row168, MARGIN, 0)
    assert not out[:, :PIC_X0].any() and not out[:, PIC_X0 + PIC_W:].any(), "margin not index 0"
    return out[:, PIC_X0:PIC_X0 + PIC_W].copy()


def canvas_of(pic: np.ndarray, yo: int) -> np.ndarray:
    c = np.zeros((CANVAS_ROWS * 8, PIC_W), dtype=np.uint8)
    c[yo:yo + MAP_LINES] = pic
    return c


def tile_keys(canvas: np.ndarray):
    """(12, 24) list of 8x8 tile keys (bytes) in canvas order."""
    keys = []
    for r in range(CANVAS_ROWS):
        row = []
        for c in range(TILE_COLS):
            row.append(canvas[8 * r:8 * r + 8, 8 * c:8 * c + 8].tobytes())
        keys.append(row)
    return keys


def encode_tile(t: bytes) -> bytes:
    a = np.frombuffer(t, dtype=np.uint8).reshape(8, 8)
    lo = np.zeros(8, dtype=np.uint8)
    hi = np.zeros(8, dtype=np.uint8)
    for y in range(8):
        for x in range(8):
            v = int(a[y, x])
            lo[y] |= (v & 1) << (7 - x)
            hi[y] |= ((v >> 1) & 1) << (7 - x)
    return bytes(lo.tolist() + hi.tolist())


def decode_tile(b: bytes) -> bytes:
    out = np.zeros((8, 8), dtype=np.uint8)
    for y in range(8):
        for x in range(8):
            out[y, x] = ((b[y] >> (7 - x)) & 1) | (((b[8 + y] >> (7 - x)) & 1) << 1)
    return out.tobytes()


# ----------------------------------------------------------------------------- colours
def nes_colours():
    """BG palette 0 (index 0-3 = BAK, PF0, PF1, PF2): nearest NES colour from tests/data/palette_map.json ('map' table),
    except greys: the nearest there is $0F (black) and black is night-only (G3 rule, D27/D42), so the grey takes the
    map's second choice ($2D, the D27 grey ladder)."""
    d = json.loads(PALETTE_JSON.read_text(encoding="utf-8"))
    m = {int(e["atari"][1:], 16): e for e in d["map"]}
    out, notes = [], []
    for i in range(4):
        a = MAP_ATARI[i]
        e = m[a]
        nes = int(e["nes"][1:], 16)
        rgb = [int(e["atari_rgb"][i:i + 2], 16) for i in (0, 2, 4)]
        grey = max(rgb) - min(rgb) <= 8          # near-neutral (e.g. $02 = #161517)
        if grey and nes == 0x0F:
            nes = int(e["second"][1:], 16)
            notes.append(f"${a:02X} grey: $0F -> ${nes:02X}")
        out.append(nes)
    return out, notes


# ----------------------------------------------------------------------------- dashboard
def dash_tiles():
    raw = DASH_CHR.read_bytes()
    if len(raw) % 16:
        fail("dash.chr size not a multiple of 16")
    return [decode_tile(raw[i:i + 16]) for i in range(0, len(raw), 16)], raw


# ----------------------------------------------------------------------------- build
def load_states():
    states = []
    for name in MAP_DL_STATES:
        p = SCRATCH / f"{name}_ram.bin"
        if not p.exists():
            print(f"note: {p.name} missing, state skipped")
            continue
        states.append((name, p.read_bytes()))
    if not states:
        fail("no map dumps")
    return states


def build(yo: int, verbose: bool = True):
    states = load_states()
    info = []
    per_state = []
    ref_sig = dl_signature(states[0][1])
    for name, ram in states:
        # The DL structure must match the reference.  The LMS of the mode-2 text line ($09A3 in the reference) changes
        # with the text on screen (a pointer, not picture), so only the picture and dashboard pointers are compared.
        if dl_signature(ram) != ref_sig:
            fail(f"{name}: map display list structure differs from {states[0][0]}")
        dl = check_dl(ram, name)
        pic = model_picture(ram)
        keys = tile_keys(canvas_of(pic, yo))
        per_state.append((name, keys))
        info.append((name, dl))
    # table 0: canvas rows 0-5 of every state; table 1: rows 6-11 of every state, then the dashboard tiles
    t0, t0_index = [], {}
    t1, t1_index = [], {}
    blank = bytes(64)
    for tab, index, rows in ((t0, t0_index, range(0, SPLIT)), (t1, t1_index, range(SPLIT, CANVAS_ROWS))):
        index[blank] = 0
        tab.append(blank)
        for _, keys in per_state:
            for r in rows:
                for k in keys[r]:
                    if k not in index:
                        index[k] = len(tab)
                        tab.append(k)
    # Dashboard: dash.chr appended as one unmodified block at DASH_BASE (= IDX_DASH of tools/nes_road_gen.py, so the
    # dashboard runtime units keep their driving-screen slots). No deduplication against map tiles.
    dash, dash_raw = dash_tiles()
    if dash[0] != blank:
        fail("dash.chr tile 0 is not blank (runtime units assume index DASH_BASE = blank)")
    if len(t1) > DASH_BASE:
        fail(f"map rows 6-11 use {len(t1)} tiles, more than DASH_BASE {DASH_BASE}")
    t1_map_used = len(t1)                       # map tiles incl. blank (before padding)
    t1 = t1 + [blank] * (DASH_BASE - len(t1)) + list(dash)
    dash_added = len(dash)
    # single-table count (all rows, all states, no dashboard) for the record
    allk = set()
    for _, keys in per_state:
        for r in range(CANVAS_ROWS):
            allk.update(keys[r])
    nt = []
    for _, keys in per_state:
        cells = []
        for r in range(CANVAS_ROWS):
            for c in range(TILE_COLS):
                k = keys[r][c]
                cells.append((t0_index if r < SPLIT else t1_index)[k])
        nt.append(bytes(cells))
    rep = {
        "yo": yo, "y0": 80 + yo, "split_nes_line": 8 * (Y0 // 8 + SPLIT), "tile_grid": [TILE_COLS, CANVAS_ROWS],
        "t0_tiles": len(t0), "t1_map_tiles": t1_map_used, "t1_dash_added": dash_added,
        "t1_tiles": len(t1), "t1_content": t1_map_used + dash_added, "dash_base": DASH_BASE, "budget": BUDGET,
        "single_table_map_tiles_all_rows": len(allk), "dash_tiles_in_file": len(dash),
        "single_table_map_and_dash": len(allk | {t for t in dash}),
        "states": info,
    }
    return rep, t0, t1, nt, dash_raw, states


def write_files(rep, t0, t1, nt, dash_raw, states):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "map_0000.chr").write_bytes(b"".join(encode_tile(t) for t in t0))
    (OUT / "map_1000.chr").write_bytes(b"".join(encode_tile(t) for t in t1))
    (OUT / "map_nt_states.bin").write_bytes(b"".join(nt))
    nes, _ = nes_colours()
    (OUT / "map_pal.bin").write_bytes(bytes(nes))
    lay = dict(rep)
    lay["states"] = [{"dump": n, **d} for n, d in rep["states"]]
    lay["nt_order"] = [n for n, _ in states]
    lay["nt_bytes_per_state"] = TILE_COLS * CANVAS_ROWS
    lay["colours"] = {"atari": {str(k): f"${v:02X}" for k, v in MAP_ATARI.items()},
                      "nes_pal0": [f"${v:02X}" for v in nes_colours()[0]], "notes": nes_colours()[1]}
    lay["geometry"] = {"pic_x0": PIC_X0, "pic_w": PIC_W, "y0": Y0, "stride": STRIDE, "window": "visible D15, margin 2",
                       "origin_tile_row": ORIGIN_TILE_ROW, "origin_nes_line": 8 * ORIGIN_TILE_ROW}
    lay["row_table"] = [0] * SPLIT + [1] * (CANVAS_ROWS - SPLIT)          # canvas tile row -> pattern table
    lay["row_nes_lines"] = [[8 * (ORIGIN_TILE_ROW + r), 8 * (ORIGIN_TILE_ROW + r) + 7] for r in range(CANVAS_ROWS)]
    lay["dash_base"] = DASH_BASE
    lay["dash_source"] = str(DASH_CHR.relative_to(ROOT)).replace("\\", "/")
    (OUT / "layout.json").write_text(json.dumps(lay, indent=1), encoding="utf-8")


def report(rep):
    print(f"phase yo={rep['yo']} (NES y0 {rep['y0']}, split NES line {rep['split_nes_line']}): tile grid {rep['tile_grid']}")
    print(f"  $0000 table: {rep['t0_tiles']} / {BUDGET} used, {BUDGET - rep['t0_tiles']} free (map rows 0-5, all states)")
    print(f"  $1000 table: extent {rep['t1_tiles']} / {BUDGET} (content {rep['t1_content']}: map rows 6-11 "
          f"{rep['t1_map_tiles']} at 0..{rep['t1_map_tiles'] - 1}, pad blank to {DASH_BASE - 1}, dash.chr "
          f"{rep['t1_dash_added']} at {DASH_BASE}..{rep['t1_tiles'] - 1}); {BUDGET - rep['t1_tiles']} entries free after "
          f"the dashboard, {DASH_BASE - rep['t1_map_tiles']} pad slots before it")
    print(f"  single table (for the record): map tiles {rep['single_table_map_tiles_all_rows']}, "
          f"map + dashboard {rep['single_table_map_and_dash']} (no split)")
    print("  text (38 Atari char codes): NOT counted here; open, see docs/STAGE6_MAP_TILES.md section 4")
    for n, d in rep["states"]:
        print(f"  dump {n}: first mode-E scanline {d['first_mode_e_scanline']}, mode-E lines {d['mode_e_lines']}")


def gen() -> int:
    rep, t0, t1, nt, dash_raw, states = build(2)
    report(rep)
    for yo in range(8):
        if yo == 2:
            continue
        r2, *_ = build(yo)
        print(f"  [phase {yo}] $0000 {r2['t0_tiles']}, $1000 {r2['t1_tiles']}")
    if rep["t0_tiles"] > BUDGET or rep["t1_tiles"] > BUDGET:
        fail(f"table over {BUDGET}: $0000 {rep['t0_tiles']}, $1000 {rep['t1_tiles']}")
    write_files(rep, t0, t1, nt, dash_raw, states)
    print(f"wrote {OUT.relative_to(ROOT)}: map_0000.chr {len(t0)} tiles, map_1000.chr {len(t1)} tiles, "
          f"map_nt_states.bin {len(states)} states, map_pal.bin, layout.json")
    print("OK gen")
    return 0


def phases() -> int:
    worst0 = worst1 = 0
    for yo in range(8):
        r, *_ = build(yo)
        report(r)
        worst0, worst1 = max(worst0, r["t0_tiles"]), max(worst1, r["t1_tiles"])
    print(f"worst phase: $0000 {worst0}, $1000 {worst1} (budget {BUDGET})")
    return 0 if worst0 <= BUDGET and worst1 <= BUDGET else 1


def purity_check(ram_name: str, ram: bytes) -> float:
    """Screenshot colours vs the bitmap index at stride 32 (the stride proof)."""
    im = np.asarray(Image.open(SHOT).convert("RGB")).astype(np.int64)
    idx = picture_index(ram)
    s = im[SHOT_Y0:SHOT_Y0 + MAP_LINES, SHOT_X0:SHOT_X0 + 2 * PX:2]
    code = s[..., 0] * 65536 + s[..., 1] * 256 + s[..., 2]
    tot = 0
    for v in range(4):
        c = code[idx == v]
        if c.size:
            tot += np.unique(c, return_counts=True)[1].max()
    return tot / idx.size


def check() -> int:
    layout = json.loads((OUT / "layout.json").read_text(encoding="utf-8"))
    t0_raw = (OUT / "map_0000.chr").read_bytes()
    t1_raw = (OUT / "map_1000.chr").read_bytes()
    nt_raw = (OUT / "map_nt_states.bin").read_bytes()
    pal = (OUT / "map_pal.bin").read_bytes()
    if len(t0_raw) % 16 or len(t1_raw) % 16:
        fail("table file size not a multiple of 16")
    t0 = [decode_tile(t0_raw[i:i + 16]) for i in range(0, len(t0_raw), 16)]
    t1 = [decode_tile(t1_raw[i:i + 16]) for i in range(0, len(t1_raw), 16)]
    if len(t0) > BUDGET or len(t1) > BUDGET:
        fail(f"table over {BUDGET} entries")
    dash, dash_raw = dash_tiles()
    if len(t1) != DASH_BASE + len(dash) or t1_raw[16 * DASH_BASE:16 * DASH_BASE + len(dash_raw)] != dash_raw:
        fail(f"dashboard block is not dash.chr byte for byte at $1000 index {DASH_BASE}")
    layout_rows = layout.get("row_table")
    if layout_rows != [0] * SPLIT + [1] * (CANVAS_ROWS - SPLIT):
        fail(f"row_table in layout.json wrong: {layout_rows}")
    if pal != bytes(nes_colours()[0]):
        fail("map palette file differs from the colour rule")
    n = TILE_COLS * CANVAS_ROWS
    mismatches_total = 0
    states = dict(load_states())
    print(f"reconstruction from {OUT.relative_to(ROOT)} (tables {len(t0)} / {len(t1)} tiles, yo {layout['yo']}):")
    for i, name in enumerate(layout["nt_order"]):
        ram = states[name]
        ref = canvas_of(model_picture(ram), layout["yo"])
        nt = nt_raw[i * n:(i + 1) * n]
        rec = np.zeros_like(ref)
        for r in range(CANVAS_ROWS):
            for c in range(TILE_COLS):
                ti = nt[r * TILE_COLS + c]
                tab = t0 if r < SPLIT else t1
                if ti >= len(tab):
                    fail(f"{name}: NT index {ti} outside table")
                rec[8 * r:8 * r + 8, 8 * c:8 * c + 8] = np.frombuffer(tab[ti], dtype=np.uint8).reshape(8, 8)
        mm = int((rec != ref).sum())
        mismatches_total += mm
        print(f"  {name}: picture pixels {MAP_LINES * PIC_W}, mismatches {mm}")
    print(f"total mismatches: {mismatches_total}")
    # stride proof on the start picture
    ram0 = states["cl_map"]
    p32 = purity_check("cl_map", ram0)
    print(f"screenshot colour purity, stride 32 (shipped): {p32:.4f}")
    if p32 < 0.98:
        fail("stride-32 colour purity below 0.98")
    if mismatches_total:
        fail(f"{mismatches_total} pixel mismatches")
    # bitmap bytes $14E0-$1FFF vs the start picture: which lines change over the dumps (mark ranges, road overlap)
    diff_lines = set()
    for name, ram in states.items():
        d = np.nonzero(np.frombuffer(ram[BITMAP:0x2000], dtype=np.uint8) != np.frombuffer(ram0[BITMAP:0x2000], dtype=np.uint8))[0]
        lines = sorted({int(x) // STRIDE for x in d if int(x) < MAP_LINES * STRIDE})
        beyond = sorted({int(x) for x in d if int(x) >= MAP_LINES * STRIDE})
        diff_lines.update(lines)
        if lines or beyond:
            print(f"  bitmap diff vs cl_map, {name}: picture lines {lines[:12]}{'...' if len(lines) > 12 else ''}"
                  f" ({len(d)} bytes); bytes past the picture {len(beyond)}")
    print(f"picture lines that change over the dumps: {sorted(diff_lines)}")
    # dashboard: the same 4 x 48-byte mode-2 lines the wide dashboard uses, and the CHBASE $70 font, vs the driving dump
    if DRIVE_DUMP.exists():
        drive = DRIVE_DUMP.read_bytes()
        mdash, ddash = ram0[0x751A:0x751A + 192], drive[0x751A:0x751A + 192]
        cm, cd = set(mdash), set(ddash)
        font_same = ram0[0x7000:0x7400] == drive[0x7000:0x7400]
        print(f"dashboard codes ($751A, 4 x 48): map {len(cm)} distinct, driving {len(cd)}, "
              f"map-only {sorted(cm - cd)}, driving-only {sorted(cd - cm)}; font $7000-$73FF identical: {font_same}")
    print("OK check")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "gen"
    try:
        if cmd == "gen":
            sys.exit(gen())
        if cmd == "check":
            sys.exit(check())
        if cmd == "phases":
            sys.exit(phases())
        print("usage: nes_map_tiles.py [gen|check|phases]")
        sys.exit(2)
    except Fail as f:
        sys.exit(f.code)

