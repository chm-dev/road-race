#!/usr/bin/env python3
"""Stage 6 step 3b: map text (mode-6 ET / MPH / FROM / TO lines) as NES tiles at 1.0x. Docs: docs/STAGE6_MAP_TEXT_1X.md.

Atari facts used (all from the map dumps and the OS font, measured in tools/nes_map_text.py and nes_map_tiles.py):
  * Mode-6 text lines (DL walk of nes_map_tiles.dl_walk): $0900 at DL line 29, $0918 (blank) 37, $0930 at 45, $0948 at 54.
    Each line is 8 scan lines; cell k of a row (k = 0..23) is at colour clock $20 + 8k (1 char = 8 clocks).
  * Mode 6 char byte: bits 0-5 = glyph (OS font at index code & $3F, no inverse), bits 6-7 = colour register
    (00 PF0, 01 PF1, 10 PF2, 11 PF3). Checked on the screenshot: ET and MPH labels (bit 7) share one colour, FROM and
    TO labels (bits 6-7) share another, digits (bits 0) a third. No code in the dumps has bits 6-7 = 01 (PF1).
  * 1.0x (D15 is NOT used here, the picture keeps 1.5x): one colour clock = one NES px, so x = clock (the rule of
    dash_square.py mode M2: clock $2C -> x 44 is the identity for the 1:1 option). Cell k lands at NES x = 32 + 8k,
    tile column 4 + k, i.e. the picture's columns (picture x 32..223).
  * Vertical: NES y = DL line + 1 (NES = beam - 7, screenshot y = DL - 8, as nes_map_tiles.Y0 = 82 = DL 81 + 1).
    A text row is one 8x8 tile row only when its origin is on the 8-line grid. Each row is snapped to the nearest tile row;
    the offset is recorded per row (the TO row moves 1 line).
  * Palette: register PF0 -> palette index 1, PF2 -> 2, PF3 -> 3 (one BG palette 1 for all text; index 0 is the universal
    background). Tile pixels = glyph bit * index, so a tile is a (glyph, register) pair.

Outputs:
  assets/nes/map_text/text_tiles.chr     text tiles only (16 B each), table indices 97..
  assets/nes/map_text/map_0000_text.chr  $0000 table: picture rows 0-5 (assets/nes/map/map_0000.chr, unchanged) + text
  assets/nes/map_text/map_text_nt.bin    per dump (MT.MAP_DL_STATES order): 3 rows x 24 cell tile indices (72 B)
  assets/nes/map_text/layout.json        char code -> tile index, row origins, offsets, field formats, colours, counts
  src/nes/gen/map_text_tab.s             GENERATED (new file): _map_text_idx[256], char byte -> $0000 tile index (bank 5)

Checks (exit 1 on any failure):
  check  reconstruction: the written tables + nametable re-compose the text layer of each of the 9 dumps; compared with
         the expected 1.0x layer computed directly from the dump bytes (font bits, register, clock). 0 mismatches.
  shot   screenshot: the 1.0x model at the Atari geometry (2 screenshot px per clock, y = DL - 8) vs the 8 map PNGs
         (tourfin_map excluded: its PNG is the Tour standings screen). Glyph match score, per row and per register,
         and colour purity per register.
  neg    negative test in-process: a too-small budget must FAIL and must write nothing.

Usage:
  python -I -B tools/nes_map_text_1x.py           # gen + check + shot (exit 1 on any failure)
  python -I -B tools/nes_map_text_1x.py gen       # write the files (exit 1 on overflow)
  python -I -B tools/nes_map_text_1x.py check     # reconstruction from the written files
  python -I -B tools/nes_map_text_1x.py shot      # screenshot score
  python -I -B tools/nes_map_text_1x.py neg       # negative budget test
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles as MT  # noqa: E402  (DL walk, picture table, state list; read only)

SCRATCH = MT.SCRATCH
FONT_ROM = Path(r"F:\Emu\Atari800\roms\altirraos-xl.rom")
FONT_OFF = 0x2000
PIC_TABLE = ROOT / "assets" / "nes" / "map" / "map_0000.chr"       # G5 picture table, read only
OUT = ROOT / "assets" / "nes" / "map_text"
GEN_S = ROOT / "src" / "nes" / "gen" / "map_text_tab.s"
BUDGET = 256
CITY_LO, CITY_HI, CITY_N = 0x95AD, 0x88, 27
ROW_STRIDE = 24
CELLS = 24
COL0_X = 0x20                 # clock of cell 0 = NES x of cell 0 (1.0x: x = clock)
TILE_COL0 = COL0_X // 8       # 4
REG_OK = {0, 2, 3}            # colour registers in the dumps (PF1 = 1 must not occur)
# Colours are set PER TEXT LINE (screenshot, cl_map / cond_snow_map): the PF0 cells are green on the ET/MPH line and light
# grey on the FROM/TO lines; the label cells (bits 6-7 = 2 or 3) are pink (ET/MPH, PF2) or blue (FROM/TO, PF3).
# So a tile value is a SLOT, not a register: slot 1 = PF0 (digits, city fields), slot 2 = label colour. One palette per
# line: ET/MPH = palette 1, FROM and TO = palette 2 (the FROM/TO share a 16-px attribute row, the ET line does not).
ROW_PAL = {"ET/MPH": 1, "FROM": 2, "TO": 2}
ATARI_TEXT_RGB = {  # (row, slot) -> Atari RGB measured on the screenshot (dominant colour of the glyph pixels)
    ("ET/MPH", 1): (97, 230, 154), ("ET/MPH", 2): (255, 170, 191),
    ("FROM", 1): (205, 198, 210), ("FROM", 2): (185, 194, 255),
    ("TO", 1): (205, 198, 210), ("TO", 2): (185, 194, 255),
}


def slot(c: int) -> int:
    reg = c >> 6
    if reg not in REG_OK:
        fail(f"char ${c:02X} uses colour register PF1")
    return 1 if reg == 0 else 2
STATUS_TOP = 64               # status line (mode 2, DL 69 -> NES 70..77) lives in tile rows 8-9: text must stay above
SHOT_EXCLUDE = {"tourfin_map"}  # PNG is the Tour standings screen, not the map (STAGE6_MAP_TEXT.md section 2)
SHOT_X0_CLOCK = 0x2C          # screenshot x = 2 * (clock - $2C)
SHOT_X1_CLOCK = 0xD3          # visible window $2C-$D3 (168 clocks = 336 px)
ROWS = ["ET/MPH", "FROM", "TO"]
ROW_BASE_MEM = {"ET/MPH": 0x0900, "FROM": 0x0930, "TO": 0x0948}
BLANK_BASE = 0x0918


class Fail(SystemExit):
    pass


def fail(msg: str):
    print("FAIL:", msg)
    raise Fail(1)


# ----------------------------------------------------------------------------- Atari side
def font() -> bytes:
    if not FONT_ROM.exists():
        fail(f"font ROM not found: {FONT_ROM}")
    f = FONT_ROM.read_bytes()[FONT_OFF:FONT_OFF + 1024]
    if len(f) != 1024:
        fail("font ROM too short")
    return f


FONT = None


def glyph_bit(code: int, r: int, b: int) -> int:
    """Mode 6: glyph = code & $3F (no inverse), bit 7 of the glyph row is the left pixel."""
    return (FONT[(code & 0x3F) * 8 + r] >> (7 - b)) & 1


def dl_text_lines(ram: bytes):
    """(mem base, DL line) of the mode-6 lines, from the DL walk; LMS carries over with a 24-byte stride."""
    out, cur = [], None
    for kind, _n, lms, scan in MT.dl_walk(ram):
        if kind != "mode6":
            continue
        if lms is not None:
            cur = lms
        out.append((cur, scan))
        cur += ROW_STRIDE
    return out


def check_geometry(ram: bytes, name: str):
    lines = dict(dl_text_lines(ram))
    want = {0x0900: 29, 0x0918: 37, 0x0930: 45, 0x0948: 54}
    if lines != want:
        fail(f"{name}: mode-6 lines {({hex(k): v for k, v in lines.items()})} != {({hex(k): v for k, v in want.items()})}")
    if MT.SHOT_Y0 + 8 != 81 or MT.Y0 != 81 + 1:
        fail("picture geometry constants changed: text NES y rule (DL + 1) no longer holds")
    return {ROWS[i]: dl for i, dl in enumerate([29, 45, 54])}


def dl_of(row: str) -> int:
    return {"ET/MPH": 29, "FROM": 45, "TO": 54}[row]


def snap(y: int) -> int:
    return 8 * round(y / 8)


def origins():
    """NES origin (exact = DL + 1, snapped = nearest tile row) per text row."""
    out = {}
    for row in ROWS:
        ex = dl_of(row) + 1
        sn = snap(ex)
        out[row] = {"dl_line": dl_of(row), "exact_nes_y": ex, "snapped_nes_y": sn,
                    "offset": sn - ex, "tile_row": sn // 8}
    for row, o in out.items():
        if o["snapped_nes_y"] + 8 > STATUS_TOP:
            fail(f"row {row} at NES {o['snapped_nes_y']} collides with the status line (rows 8-9)")
    return out


# ----------------------------------------------------------------------------- city fields (ROM tables)
def read_city(r: bytes, i: int):
    a = CITY_HI << 8 | r[CITY_LO + i]
    indent = r[a] >> 6
    codes = [r[a] & 0x3F]
    p = a + 1
    while True:
        b = r[p]
        codes.append(b & 0x3F)
        if b & 0x80:
            break
        p += 1
        if p - a > 24:
            fail(f"city {i}: no terminator")
    return indent, codes


def city_fields(r: bytes):
    out = []
    for i in range(CITY_N):
        ind, codes = read_city(r, i)
        body = (codes + [0] * 12)[:12 - ind]          # cut at 12 cells (open item, as nes_map_text.py)
        out.append([0] * ind + body + [0] * (12 - ind - len(body)))
    return out


# ----------------------------------------------------------------------------- model (directly from the dump)
def expected_layer(ram: bytes, ys: dict) -> np.ndarray:
    """1.0x text layer straight from the dump bytes: char byte -> font bits -> palette index at (x = clock, y)."""
    canvas = np.zeros((96, 256), dtype=np.uint8)
    for row in ROWS:
        base = ROW_BASE_MEM[row]
        y0 = ys[row]
        for k in range(CELLS):
            c = ram[base + k]
            for r in range(8):
                for b in range(8):
                    if glyph_bit(c, r, b):
                        canvas[y0 + r, COL0_X + 8 * k + b] = slot(c)
    return canvas


def cell_pattern(c: int) -> bytes:
    s = slot(c)
    t = bytearray(64)
    for r in range(8):
        for b in range(8):
            t[r * 8 + b] = glyph_bit(c, r, b) * s
    return bytes(t)


def nes_text_palettes():
    """Palette 1 (ET/MPH) and 2 (FROM/TO): index 1 and 2 = nearest NES colour (Euclidean, Mesen 2C02 table of
    tests/data/palette_map.json) of the Atari text colour. Index 0 is the universal background (shared, see the doc)."""
    doc = json.loads((ROOT / "tests" / "data" / "palette_map.json").read_text(encoding="utf-8"))
    nes = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in doc["nes_palette"]["rgb"]]
    if len(nes) != 64:
        fail("palette_map.json nes_palette is not the 64-entry table")
    usable = [int(t[1:], 16) for t in doc["nes_palette"]["usable_targets"]]   # list index = NES colour byte

    def near(rgb):
        return min(usable, key=lambda i: sum((a - b) ** 2 for a, b in zip(nes[i], rgb)))

    out = {}
    for row, pal in (("ET/MPH", 1), ("FROM", 2)):
        out[pal] = [near(ATARI_TEXT_RGB[(row, 1)]), near(ATARI_TEXT_RGB[(row, 2)])]
    return out


def encode_tile(t: bytes) -> bytes:
    lo, hi = bytearray(8), bytearray(8)
    for y in range(8):
        for x in range(8):
            v = t[y * 8 + x]
            lo[y] |= (v & 1) << (7 - x)
            hi[y] |= ((v >> 1) & 1) << (7 - x)
    return bytes(lo + hi)


def decode_tile(b: bytes) -> bytes:
    out = bytearray(64)
    for y in range(8):
        for x in range(8):
            out[y * 8 + x] = ((b[y] >> (7 - x)) & 1) | (((b[8 + y] >> (7 - x)) & 1) << 1)
    return bytes(out)


# ----------------------------------------------------------------------------- build
def load_dumps():
    out = {}
    for n in MT.MAP_DL_STATES:
        p = SCRATCH / f"{n}_ram.bin"
        if not p.exists():
            fail(f"missing dump {p.name}")
        out[n] = p.read_bytes()
    return out


def build(budget: int = BUDGET):
    global FONT
    FONT = font()
    dumps = load_dumps()
    ys_exact = {}
    for n, r in dumps.items():
        check_geometry(r, n)
    ori = origins()
    snapped = {row: ori[row]["snapped_nes_y"] for row in ROWS}
    # codes: every text cell of the 9 dumps, the digits 0-9 (ET/MPH superset), the 27 city fields (ROM tables)
    codes = set()
    for n, r in dumps.items():
        for row in ROWS:
            codes |= set(r[ROW_BASE_MEM[row]:ROW_BASE_MEM[row] + CELLS])
    codes |= {0x10 + d for d in range(10)}
    for f in city_fields(dumps["cl_map"]):
        codes |= set(f)
    codes_used = sorted(codes)
    for c in codes_used:
        slot(c)                                   # fails on PF1 codes
    # tile table: distinct patterns in first-code order, blank shared at index 0, appended after the picture table
    pic = PIC_TABLE.read_bytes()
    if len(pic) % 16 or len(pic) // 16 > budget:
        fail("picture table malformed")
    n_pic = len(pic) // 16
    pic_tiles = [decode_tile(pic[i:i + 16]) for i in range(0, len(pic), 16)]
    if pic_tiles[0] != bytes(64):
        fail("picture table tile 0 is not blank")
    index: dict[bytes, int] = {bytes(64): 0}
    text_tiles: list[bytes] = []
    code_tile: dict[int, int] = {}
    for c in codes_used:
        t = cell_pattern(c)
        if t not in index:
            index[t] = n_pic + len(text_tiles)
            text_tiles.append(t)
        code_tile[c] = index[t]
    total = n_pic + len(text_tiles)
    if total > budget:
        fail(f"$0000 table {total} tiles > budget {budget} (picture {n_pic} + text {len(text_tiles)})")
    tab_idx = bytearray(256)
    for c, ti in code_tile.items():
        tab_idx[c] = ti
    nt = []
    for n in MT.MAP_DL_STATES:
        r = dumps[n]
        row_nt = []
        for row in ROWS:
            base = ROW_BASE_MEM[row]
            row_nt.append([index[cell_pattern(r[base + k])] for k in range(CELLS)])
        nt.append(row_nt)
    return {"dumps": dumps, "ori": ori, "snapped": snapped, "codes": codes_used, "code_tile": code_tile,
            "text_tiles": text_tiles, "pic": pic, "n_pic": n_pic, "total": total, "tab_idx": bytes(tab_idx),
            "nt": nt, "city": city_fields(dumps["cl_map"]), "budget": budget}


def write_files(b: dict):
    OUT.mkdir(parents=True, exist_ok=True)
    text_bin = b"".join(encode_tile(t) for t in b["text_tiles"])
    (OUT / "text_tiles.chr").write_bytes(text_bin)
    full = b["pic"] + text_bin
    (OUT / "map_0000_text.chr").write_bytes(full)
    (OUT / "map_text_nt.bin").write_bytes(bytes(v for n in b["nt"] for row in n for v in row))
    pals = nes_text_palettes()
    (OUT / "map_text_pal.bin").write_bytes(bytes([0x01, *pals[1], pals[1][1]]) + bytes([0x01, *pals[2], pals[2][1]]))
    lay = {
        "palettes": {"note": "BG palette 1 = ET/MPH line, BG palette 2 = FROM/TO lines; index 0 = universal (not per palette); "
                             "the 0x01 placeholder is the picture's universal colour, see the doc (text band background open)",
                     "1": {"index1": f"${pals[1][0]:02X} PF0 (digits)", "index2": f"${pals[1][1]:02X} label (PF2)"},
                     "2": {"index1": f"${pals[2][0]:02X} PF0 (fields)", "index2": f"${pals[2][1]:02X} label (PF3)"},
                     "atari_rgb": {f"{r} slot{s}": "#%02X%02X%02X" % v for (r, s), v in ATARI_TEXT_RGB.items()},
                     "row_palette": ROW_PAL},
        "generated_by": "tools/nes_map_text_1x.py",
        "scope": "mode-6 ET/MPH, FROM, TO lines at 1.0x (1 colour clock = 1 NES px). Status line (mode 2 scroller) and the "
                 "place line are NOT counted here (open: docs/STAGE6_MAP_TEXT_1X.md).",
        "table_0000": {"picture_tiles": b["n_pic"], "text_tiles": len(b["text_tiles"]), "total": b["total"],
                       "budget": BUDGET, "free": BUDGET - b["total"], "text_first_index": b["n_pic"]},
        "cell_geometry": {"cell_x": "32 + 8k (k = 0..23), tile column 4 + k", "x_rule": "NES x = Atari colour clock (1.0x)",
                          "char_bits": "0-5 glyph (OS font index); tile value 1 = PF0 (bits 6-7 = 0), 2 = label colour "
                                       "(bits 6-7 = 2 or 3); palette per line (ROW_PAL)"},
        "rows": {row: {**b["ori"][row], "mem": f"${ROW_BASE_MEM[row]:04X}",
                       "dl_line_of_mem": f"${BLANK_BASE:04X} blank row between ET and FROM"} for row in ROWS},
        "nt_order": list(MT.MAP_DL_STATES),
        "nt_layout": "per dump: 3 rows (ET/MPH, FROM, TO) x 24 cells, cell k = tile column 4+k; value = $0000 table index",
        "codes": {f"${c:02X}": {"tile": b["code_tile"][c], "reg": c >> 6, "glyph": c & 0x3F} for c in b["codes"]},
        "text_tile_count_distinct_codes": len(b["codes"]),
        "city_fields": [[f"${c:02X}" for c in f] for f in b["city"]],
        "field_formats": {"FROM/TO field": "12 cells at k=8..19 (x 96..191), indent in the city byte, cut at 12 cells",
                          "ET line": "label k=2,3 ('ET', slot 2); blank k=4; hours k=5..7 (slot 1, 0-9); colon k=8 "
                                      "($9A, slot 2); minutes k=9,10 (slot 1, 0-9); k=11..14 unused (blank)",
                          "MPH on the ET line": "label k=15..17 ('MPH', slot 2); blank k=18; digits k=19..21 (slot 1, 0-9)",
                          "FROM line": "label k=3..7 ('FROM:', slot 2; colon k=7 = $DA); field k=8..19",
                          "TO line": "label k=4,5 ('TO', slot 2); blank k=6; colon k=7 ($DA, slot 2); field k=8..19"},
        "tile_colours_on_screenshot": "PF0 green, PF2 pink, PF3 blue (cl_map); night colours not measured",
    }
    (OUT / "layout.json").write_text(json.dumps(lay, indent=1), encoding="utf-8")
    GEN_S.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        ";",
        ";  map_text_tab.s - GENERATED by tools/nes_map_text_1x.py (do not edit).  Stage 6 step 3b: map text, 1.0x.",
        ";  Char byte (bits 0-5 glyph, bits 6-7 colour register) -> index of its tile in the $0000 table",
        ";  (picture rows 0-5 = 0..96, text tiles from 97; 0 = blank).  Bank 5, with map_tab.s.",
        ";  Source: assets/nes/map_text/layout.json (codes), assets/nes/map_text/map_0000_text.chr (table).",
        ";",
        "        .module map_text_tab",
        "        .globl  _map_text_idx",
        "        .area   _CODE_5",
        "_map_text_idx::            ; 256 bytes",
    ]
    tb = b["tab_idx"]
    for i in range(0, 256, 16):
        lines.append("        .db " + ",".join(f"0x{v:02X}" for v in tb[i:i + 16]))
    GEN_S.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- checks
def recon_check(b: dict) -> int:
    lay = json.loads((OUT / "layout.json").read_text(encoding="utf-8"))
    full = (OUT / "map_0000_text.chr").read_bytes()
    nt_raw = (OUT / "map_text_nt.bin").read_bytes()
    if len(full) % 16 or len(full) // 16 > BUDGET:
        fail("map_0000_text.chr size or budget")
    if full[:len(b["pic"])] != b["pic"]:
        fail("map_0000_text.chr does not start with the picture table (map_0000.chr) byte for byte")
    tab = [decode_tile(full[i:i + 16]) for i in range(0, len(full), 16)]
    idx = bytes(256)
    gen_idx = b["tab_idx"]
    if (OUT / "text_tiles.chr").read_bytes() != full[len(b["pic"]):]:
        fail("text_tiles.chr is not the text part of map_0000_text.chr")
    mism_total = 0
    px_total = 0
    for k, n in enumerate(lay["nt_order"]):
        ram = b["dumps"][n]
        exp = expected_layer(ram, b["snapped"])
        rec = np.zeros_like(exp)
        for ri, row in enumerate(ROWS):
            y0 = b["snapped"][row]
            for c in range(CELLS):
                t = nt_raw[k * 72 + ri * 24 + c]
                if t >= len(tab):
                    fail(f"{n}: NT index {t} outside the table")
                # the index must also be the one the code table gives for that char byte (generator agreement)
                if gen_idx[ram[ROW_BASE_MEM[row] + c]] != t and t != 0:
                    fail(f"{n}: NT index {t} != _map_text_idx for ${ram[ROW_BASE_MEM[row] + c]:02X}")
                tt = np.frombuffer(tab[t], dtype=np.uint8).reshape(8, 8)
                rec[y0:y0 + 8, COL0_X + 8 * c:COL0_X + 8 * c + 8] = tt
        mm = int((rec != exp).sum())
        mism_total += mm
        px_total += int((exp != 0).sum())
        print(f"  {n}: text pixels {int((exp != 0).sum())}, mismatches {mm}")
    print(f"reconstruction: table {len(tab)} tiles (picture {len(b['pic']) // 16} + text {len(b['text_tiles'])}), "
          f"{len(nt_raw) // 72} dumps x 72 cells, text pixels {px_total}, total mismatches {mism_total}")
    if mism_total:
        fail(f"{mism_total} reconstruction mismatches")
    # the code table itself: every code used in the dumps maps to the tile its pattern gives
    for n in lay["nt_order"]:
        for row in ROWS:
            for c in range(CELLS):
                ch = b["dumps"][n][ROW_BASE_MEM[row] + c]
                if tab[gen_idx[ch]] != decode_tile(encode_tile(cell_pattern(ch))):
                    fail(f"_map_text_idx ${ch:02X} -> tile {gen_idx[ch]} has the wrong pattern")
    return mism_total


def shot_check(b: dict) -> float:
    global FONT
    FONT = font()
    ori = b["ori"]
    tot_m = tot_n = 0
    per_row = {r: [0, 0] for r in ROWS}
    per_slot: dict = {}
    colours: dict = {}
    report = {}
    for n in MT.MAP_DL_STATES:
        if n in SHOT_EXCLUDE:
            report[n] = "excluded (standings screen PNG)"
            continue
        png = SCRATCH / f"{n}.png"
        if not png.exists():
            report[n] = "no PNG"
            continue
        im = np.asarray(Image.open(png).convert("RGB")).astype(np.int64)
        ram = b["dumps"][n]
        bg_row = im[37 - 8:45 - 8, :]           # blank $0918 band (DL 37-44)
        vals, cnt = np.unique(bg_row.reshape(-1, 3), axis=0, return_counts=True)
        bg = vals[cnt.argmax()]
        m_n = [0, 0]
        for row in ROWS:
            for c in range(CELLS):
                ch = ram[ROW_BASE_MEM[row] + c]
                sl = slot(ch)
                for r in range(8):
                    ys = dl_of(row) - 8 + r
                    for bit in range(8):
                        clock = COL0_X + 8 * c + bit
                        if clock < SHOT_X0_CLOCK or clock > SHOT_X1_CLOCK:   # outside the 336-px screenshot
                            continue
                        xs = 2 * (clock - SHOT_X0_CLOCK)
                        p0, p1 = im[ys, xs], im[ys, xs + 1]
                        on_s = bool((p0 != bg).any())
                        model = bool(glyph_bit(ch, r, bit))
                        ok = (on_s == model) and bool((p0 == p1).all())
                        tot_n += 1
                        tot_m += ok
                        per_row[row][0] += ok
                        per_row[row][1] += 1
                        ps = per_slot.setdefault((row, sl), [0, 0])
                        ps[0] += ok
                        ps[1] += 1
                        if model:
                            d = colours.setdefault((row, sl), {})
                            key = tuple(int(v) for v in p0)
                            d[key] = d.get(key, 0) + 1
                        m_n[0] += ok
                        m_n[1] += 1
        report[n] = f"{m_n[0]}/{m_n[1]} ({m_n[0] / m_n[1]:.4f}), bg {tuple(int(v) for v in bg)}"
    print("screenshot glyph match (1.0x model at Atari geometry, 2 px per clock, y = DL - 8):")
    for n, s in report.items():
        print(f"  {n}: {s}")
    print(f"  total {tot_m}/{tot_n} = {tot_m / max(tot_n, 1):.4f}")
    for row, (a, t) in per_row.items():
        print(f"  row {row:7s}: {a}/{t} = {a / max(t, 1):.4f}")
    for (row, sl), (a, t) in sorted(per_slot.items()):
        print(f"  slot {sl} ({'PF0 digits/fields' if sl == 1 else 'label'}) on {row}: {a}/{t} = {a / max(t, 1):.4f}")
    for key, d in sorted(colours.items()):
        top_rgb, top_n = max(d.items(), key=lambda kv: kv[1])
        share = top_n / sum(d.values())
        want = ATARI_TEXT_RGB[key]
        print(f"  colour {key[0]} slot {key[1]}: {share:.4f} of glyph pixels = RGB {top_rgb}, Atari table {want}")
        if top_rgb != want or share < 0.98:
            fail(f"colour purity {key}: dominant {top_rgb} share {share:.4f}, table {want}")
    if tot_n == 0:
        fail("no screenshot compared")
    if tot_m != tot_n:
        fail(f"screenshot mismatches {tot_n - tot_m} of {tot_n}")
    return tot_m / tot_n


def neg_test() -> int:
    global BUDGET
    saved = BUDGET
    BUDGET = 110
    before = sorted(OUT.glob("*")) if OUT.exists() else []
    try:
        build(110)
    except Fail as f:
        if f.code != 1:
            fail("negative test: wrong exit code")
        print("negative test: budget 110 -> FAIL as expected (exit 1)")
    else:
        fail("negative test: budget 110 did not fail")
    finally:
        BUDGET = saved
    if sorted(OUT.glob("*")) != before:
        fail("negative test wrote files")
    return 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "all"
    if cmd not in ("all", "gen", "check", "shot", "neg"):
        print("usage: nes_map_text_1x.py [all|gen|check|shot|neg]")
        return 2
    if cmd == "neg":
        return neg_test()
    b = build(BUDGET)
    if cmd in ("all", "gen"):
        write_files(b)
        print(f"wrote {OUT.relative_to(ROOT)} (text_tiles.chr {len(b['text_tiles'])}, map_0000_text.chr {b['total']}, "
              f"map_text_nt.bin, layout.json) and {GEN_S.relative_to(ROOT)}")
        print(f"$0000 table: picture {b['n_pic']} + text {len(b['text_tiles'])} = {b['total']} / {BUDGET} "
              f"(free {BUDGET - b['total']}); distinct char codes {len(b['codes'])}")
        for row in ROWS:
            o = b["ori"][row]
            print(f"  row {row}: DL {o['dl_line']} -> NES exact y {o['exact_nes_y']}, snapped {o['snapped_nes_y']} "
                  f"(tile row {o['tile_row']}, offset {o['offset']:+d})")
    if cmd in ("all", "check"):
        recon_check(b)
    if cmd in ("all", "shot"):
        shot_check(b)
    print("OK")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Fail as f:
        sys.exit(f.code)
