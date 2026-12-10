#!/usr/bin/env python3
"""nes_map_screen_2x.py - Stage 6 map scale O7: bank-6 data and copy code for the map screen (src/nes/mapscreen.s).

Replaces tools/nes_map_screen.py for the map (the 1.5x layout is kept in git history).  Docs: docs/STAGE6_MAP_SCALE.md,
docs/STAGE6_MAP_SCALE_BUILD.md.  Picture: tools/nes_map_tiles_2x.py (assets/nes/map2x/).  Text: 1x tiles of
assets/nes/map_text/ split into 2x halves here (every 8x8 glyph -> left half = glyph columns 0-3 doubled, right half =
columns 4-7 doubled).  Status / place glyphs: 1:1 tiles of the Atari font (the glyph set, only the codes in use).

$0000 table (256 tiles, written whole by map_upload):
  0 .. T-1           picture rows 0-7 of the canvas (NES lines 80-143), T = 134 (tile 0 blank)
  T .. T+N2-1        text, 2x halves (N2 = unique halves, blank = 0)
  S0 .. S0+U-1       status / place glyph tiles of the codes in use (U codes, tst table maps code -> tile)
  255                sprite-0 hit BG tile (row 7 opaque, colour 1), on NT row 17 col 29 (line 143)
$1000 table (written at slots 0-31 and 44-121; 32-43 road, 122-254 dashboard, untouched):
  0 blank, 1 and 8-31 and 44-117 = picture rows 8-14 (NES lines 144-199), B = 100 tiles incl. blank (slots 118-121 spare);
  2-3 sprite-0 hit pair (row 7 opaque), 118-119 marker pair (left: OAM 60, tile byte 119), 120-121 (right: OAM 61).
Picture NT (NT0 rows 10-24) is written by mapscreen.s.  The dashboard is the road's NT1 rows 14-17 (v = NT1 row 14
from line 199; not copied).

Writes src/nes/gen/map_screen_data.s (area _CODE_6, plus the bank-5 tables kept from the old generator).

Usage:
  python -I -B tools/nes_map_screen_2x.py          gen + check
  python -I -B tools/nes_map_screen_2x.py check    check the written .s against the sources only
"""
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles as M1          # noqa: E402  (encode/decode, dumps)
import nes_map_tiles_2x as P        # noqa: E402  (picture: O7 canvas, split, $1000 slots)
import nes_map_screen as S          # noqa: E402  (read-only helpers: names, status strings, marker tables, labels)

TXT = ROOT / "assets" / "nes" / "map_text"
MAP = ROOT / "assets" / "nes" / "map"
OUT = ROOT / "src" / "nes" / "gen" / "map_screen_data.s"
ROM = ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin"

T_BUDGET = 256
HIT_TILE = 255
HIT_ROW, HIT_COL = P.HIT_ROW, 29            # canvas row 7 = NT row 17 (lines 136-143), col 29 = x 232 (sprite 0 X)
HIT_LINE = 143
PIC_NT0 = 10                                 # NT row of canvas row 0 (NES line 80)
DASH_NT0 = 25                                # NT rows 25-28 (lines 200-231): the dashboard (road NT1 rows 14-17)
MK_CHR_TILES = (4, 5, 6, 7)                  # marker pairs in $1000: left 4/5 (OAM 60), right 6/7 (OAM 61)
DASH_PAL = bytes([0x01, 0x10, 0x22, 0x35, 0x10, 0x26, 0x10, 0x28, 0x28])
HIT_BG = bytes([0] * 7 + [0xFF] + [0] * 8)
HIT_SPR = bytes([0] * 7 + [0xFF] + [0] * 8) + bytes(16)
PAL_ATTR_HIT = 0x03                          # palette 3 (colour 1 = universal) for the hit quadrant
MARKER_ROWS = 7                              # marker lines on the NES (5 P2 rows at 4/3)
MARKER_SRC = [int(math.floor((t + 0.5) * 5 / 7)) for t in range(MARKER_ROWS)]   # NES marker line -> P2 row (fixed)
CITY_N = 27


def fail(msg):
    print("FAIL: " + msg)
    sys.exit(1)


def halves(t16: bytes):
    """2x halves of one 1x text tile: left = glyph columns 0-3 doubled, right = columns 4-7 doubled."""
    g = M1.decode_tile(t16)              # 8x8 colour indices (bytes)
    left = bytearray(64)
    right = bytearray(64)
    for y in range(8):
        for x in range(8):
            left[y * 8 + x] = g[y * 8 + x // 2]              # glyph column x//2 (0..3)
            right[y * 8 + x] = g[y * 8 + 4 + x // 2]         # glyph column 4 + x//2 (4..7)
    return M1.encode_tile(bytes(left)), M1.encode_tile(bytes(right))


def stat_glyph_tile(font: bytes, code: int) -> bytes:
    rows = font[code * 8:code * 8 + 8]
    return bytes(rows) + bytes(rows)         # colour 3 (both planes), as the 1x status set (step 4g)


def read_font():
    if not S.FONT_ROM.exists():
        fail("font ROM not found: %s" % S.FONT_ROM)
    return S.FONT_ROM.read_bytes()[S.FONT_OFF:S.FONT_OFF + 512]


def marker_pattern(pat):
    """The 2 x 8-px marker tiles (left, right) for the fixed 7-line arrow: lit clocks 3-7 at 2 px per clock.
    Returns (tiles 4-7 as 64 bytes, lit pixel list over the 16-px width of the arrow, for the centroid)."""
    rows = []
    lit_j = []
    for t in range(MARKER_ROWS):
        i = MARKER_SRC[t]
        row = [0] * 16
        for j in range(16):
            clock = 3 + j // 2
            if clock <= 7 and (pat[i] >> (7 - clock)) & 1:
                row[j] = 1
                lit_j.append(j)
        rows.append(row)
    left = bytearray(16)
    right = bytearray(16)
    for t in range(MARKER_ROWS):
        for j in range(8):
            if rows[t][j]:
                left[t] |= 0x80 >> j
            if rows[t][8 + j]:
                right[t] |= 0x80 >> j
    return bytes(left) + bytes(16) + bytes(right) + bytes(16), lit_j


def marker_tables(pat, lo_tab, hp_tab, q_first):
    """OAM Y and left X per city (the left sprite; the right one is X + 8).  Hidden: Y = $F0.
    Atari: P2 top scanline = lo + 1, the top raw row = lo - 16, the picture line p = raw row - 73 (picture top raw 73).
    NES top line = 81 + first picture row q with SRC[q] = p (the picture's own 4/3 map), so the arrow follows the picture.
    x: the Atari dot (raw) = 2 x HPOSP2 - 71.5; NES x = raw - 40 (2 px per clock both, picture clock $40 = NES x 0)."""
    _, lit = marker_pattern(pat)
    centroid = sum(lit) / len(lit)
    oy, ox, info = [], [], []
    for c in range(CITY_N):
        lo, hp = lo_tab[c], hp_tab[c]
        p = lo - 89
        if lo < 17 or not (0 <= p <= P.SRC_LINES - 1) or p not in q_first:
            oy.append(0xF0)
            ox.append(0)
            info.append((c, None, None))
            continue
        top = 81 + q_first[p]                # NES line of the arrow's first row (OAM Y = top - 1)
        dot = 2 * hp - 111.5                 # NES x of the city dot (pixel index convention)
        x = int(math.floor(dot - centroid + 0.5))
        if not (0 <= x and x + 15 <= 255) or top + MARKER_ROWS > 239:
            oy.append(0xF0)
            ox.append(0)
            info.append((c, top, x))
            continue
        oy.append((top - 1) & 0xFF)
        ox.append(x)
        info.append((c, top, x))
    return bytes(oy), bytes(ox), info


def build_all():
    font = read_font()
    chr0_txt = S.remap_text_colours((TXT / "map_0000_text.chr").read_bytes())   # 1x text tiles 97-140 (colour-remapped)
    text_idx = S.read_text_tab()                                                # char byte -> 1x tile (97-140)
    tmpl = (TXT / "map_text_nt.bin").read_bytes()[:72]                          # 3 rows x 24 cells, tile indices
    rom = ROM.read_bytes()
    if len(rom) != 49152:
        fail("ROM image size %d" % len(rom))

    # ---- picture (runtime state cl_map only)
    pic = P.build()
    T = len(pic["t_tab"])
    B = len(pic["b_tab"])
    if T > T_BUDGET or B > P.B_BUDGET:
        fail("picture T %d / B %d over budget" % (T, B))
    q_first = {}
    for q in range(119):
        q_first.setdefault(P.SRC_OF_Q[q], q)
    nt_pic = pic["nt"][0]                                                       # 15 x 32 cells (cl_map)

    # ---- labels (tile indices in the 1x set; the template holds them)
    def lab(row, cell):
        v = tmpl[row * 24 + cell]
        if not v:
            fail("template row %d cell %d blank" % (row, cell))
        return v
    E, Tt, Mm, Pp, Hh, colon_et = lab(0, 2), lab(0, 3), lab(0, 15), lab(0, 16), lab(0, 17), lab(0, 8)
    F_, R_, O_, M_, colon_f = lab(1, 3), lab(1, 4), lab(1, 5), lab(1, 6), lab(1, 7)
    T2, O2, colon_t = lab(2, 4), lab(2, 5), lab(2, 7)
    dig = [S.tile_of(text_idx, 0x10 + n) for n in range(10)]
    names = S.name_tiles(rom, text_idx)               # 27 x 13 keys (1x tile indices)
    off, na, nb = S.name_split(names)
    if max(max(n) for n in names) > 140:
        fail("name key above 140")

    # ---- 2x text halves: every key used by the text rows
    keys_used = set([E, Tt, Mm, Pp, Hh, colon_et, F_, R_, O_, M_, colon_f, T2, O2, colon_t] + dig)
    for n in names:
        keys_used.update(n)
    keys_used.discard(0)
    tx2 = {0: (0, 0)}
    text_tiles = []                                  # 2x half tiles after the picture, in first-use order
    seen = {bytes(16): 0}                            # blank half -> 0 (the picture's blank tile)

    def half_index(t16: bytes) -> int:
        if t16 in seen:
            return seen[t16]
        idx = T + len(text_tiles)
        seen[t16] = idx
        text_tiles.append(t16)
        return idx
    for k in sorted(keys_used):
        l16, r16 = halves(chr0_txt[16 * k:16 * k + 16])
        tx2[k] = (half_index(l16), half_index(r16))
    N2 = len(text_tiles)

    # ---- status / place glyph codes (1:1 set): the codes used by the status strings, the place template, BEHIND,
    # the rank digits (16-25), the dot (14), the suffixes and the route 1 record names
    stat_a, stat_b = S.stat_tables(rom)
    place_tmpl = rom[0x8AC5:0x8AC5 + 27]
    place_beh = rom[0x8AE0:0x8AE0 + 7]
    suf_a = rom[0x9E23:0x9E23 + 13]
    suf_b = rom[0x9F23:0x9F23 + 13]
    recs = S.name_records(rom)
    codes = set(stat_a) | set(stat_b) | set(place_tmpl) | set(place_beh) | set(suf_a) | set(suf_b) | set(recs)
    codes |= set(range(0x10, 0x1A)) | {0x0E}
    codes.discard(0)
    if max(codes) > 0x3F:
        fail("1:1 code above $3F")
    codes = sorted(codes)
    S0 = T + N2
    if S0 + len(codes) > HIT_TILE:
        fail("$0000: picture %d + text %d + status %d = %d > %d" % (T, N2, len(codes), S0 + len(codes), HIT_TILE))
    tst = bytearray(64)
    font_tiles = []
    for j, c in enumerate(codes):
        tst[c] = S0 + j
        font_tiles.append(stat_glyph_tile(font, c))

    # ---- $0000 table: 256 tiles
    t0 = [M1.encode_tile(t) for t in pic["t_tab"]] + text_tiles + font_tiles      # all planar (16 B) from here
    t0 += [bytes(16)] * (HIT_TILE - len(t0))
    t0.append(HIT_BG)
    assert len(t0) == 256

    # ---- $1000 table: slots 0-31 and 44-121 (the rest untouched).  The picture's B slots must stay below the marker (118)
    used = list(P.PHYS_SEQ[:len(pic["b_tab"]) - 1])
    if used and max(used) >= 118:
        fail("picture B uses slot %d: the marker slots 118-121 would be overwritten" % max(used))
    slot = {}
    for pos, sl in enumerate(P.PHYS):
        slot[sl] = pic["phys_img"][pos]
    lo32 = [slot.get(s, bytes(64)) for s in range(32)]        # colour keys (encoded when written)
    hi78 = [slot[s] for s in range(44, 122)]
    # NT0 image (1024 B): picture rows 10-24 (cl_map), the hit cell, the hit attribute (rows 16-17, cols 28-29)
    img = bytearray(1024)
    for r in range(15):
        for c in range(32):
            img[(PIC_NT0 + r) * 32 + c] = nt_pic[r * 32 + c]
    if nt_pic[HIT_ROW * 32 + HIT_COL] != 0:
        fail("hit cell (canvas row %d, col %d) is not blank" % (HIT_ROW, HIT_COL))
    for rr in (HIT_ROW - 1, HIT_ROW):
        for cc in (HIT_COL - 1, HIT_COL):
            if nt_pic[rr * 32 + cc] != 0:
                fail("hit quadrant cell (canvas %d, %d) not blank: palette 3 would change it" % (rr, cc))
    img[(PIC_NT0 + HIT_ROW) * 32 + HIT_COL] = HIT_TILE
    img[960 + 4 * 8 + 7] = PAL_ATTR_HIT          # attribute block row 4 (rows 16-19), col 7 (cols 28-31): TL = rows 16-17, cols 28-29

    # ---- markers
    mk_pat, mk_city = S.marker_tables()
    mk_hp = S.hpos_table()
    mk_tiles, _ = marker_pattern(mk_pat)
    mk_oy, mk_ox, mk_info = marker_tables(mk_pat, mk_city, mk_hp, q_first)

    # ---- text rows (keys: 16 cells per row, expanded to 32 tiles by tx_write)
    tx_tmpl = bytearray(80)
    def put(row, cell, key):
        tx_tmpl[row * 16 + cell] = key
    put(0, 0, E)
    put(0, 1, Tt)
    put(0, 6, colon_et)
    put(0, 10, Mm)
    put(0, 11, Pp)
    put(0, 12, Hh)
    for i, k in enumerate((F_, R_, O_, M_, colon_f)):
        put(1, i, k)
    for i, k in enumerate((T2, O2, colon_t)):
        put(3, i, k)
    # digits of the ET row (cells 3-5, 7-8, 13-15) are written by tx_build; the MPH digits too
    dig_out = bytes(dig)
    lines = [
        ";",
        "; map_screen_data.s - GENERATED by tools/nes_map_screen_2x.py (do not edit).  Map O7 (docs/STAGE6_MAP_SCALE.md).",
        "; map_t0: $0000 table (256 tiles, whole).  map_t1: $1000 slots 0-31 (512 B) and 44-121 (1248 B), see mapscreen.s.",
        ";",
        "        .module map_screen_data",
        "        .globl  map_nt, map_t0, map_t1a, map_t1b, map_pal, map_rd_nt0, map_dashpal, map_tx_tmpl, map_dig, map_hit",
        "        .globl  map_nm_off, map_nm_a, map_nm_b, map_mk_pat, map_mk_city, map_mk_oy, map_mk_ox, map_mk_tile",
        "        .globl  map_tx2l, map_tx2r, map_tst",
        "        .globl  cp_nt_0, cp_t0_0, cp_c1a_0, cp_c1b_0, cp_rdnt_0, cp_hitspr_0, cp_mk_0",
        "        .globl  map_stat_a, map_stat_b, map_place_tmpl, map_place_beh, map_suf_a, map_suf_b",
        "        .globl  map_nme, map_nme_off",
        "        .area   _CODE_6",
    ]
    lines += db_lines("map_mk_pat", mk_pat, 5)
    lines += db_lines("map_mk_city", bytes(mk_city), 27)
    lines += db_lines("map_mk_oy", mk_oy, 27)
    lines += db_lines("map_mk_ox", mk_ox, 27)
    lines += db_lines("map_mk_tile", mk_tiles, 16)
    lines += db_lines("map_nt", bytes(img))
    lines += db_lines("map_t0", b"".join(t0), 16)
    lines += db_lines("map_t1a", b"".join(M1.encode_tile(t) for t in lo32), 16)
    lines += db_lines("map_t1b", b"".join(M1.encode_tile(t) for t in hi78), 16)
    lines += db_lines("map_pal", (MAP / "map_pal.bin").read_bytes(), 4)
    lines += db_lines("map_dashpal", DASH_PAL, 9)
    lines += db_lines("map_hit", HIT_SPR, 16)
    lines += db_lines("map_rd_nt0", S.read_rd_nt0(), 16)
    lines += db_lines("map_tx_tmpl", bytes(tx_tmpl), 16)
    lines += db_lines("map_dig", dig_out, 10)
    lines += db_lines("map_tx2l", bytes(tx2[k][0] if k in tx2 else 0 for k in range(256)), 16)
    lines += db_lines("map_tx2r", bytes(tx2[k][1] if k in tx2 else 0 for k in range(256)), 16)
    lines += db_lines("map_tst", bytes(tst), 16)
    lines += db_lines("map_nm_off", bytes(off), 27)
    lines += db_lines("map_nm_a", bytes(na), 13)
    lines += db_lines("map_nm_b", bytes(nb), 13)
    lines += ["; ---- copy routines (page loops; the PPU address is set by mapscreen.s first)"]
    lines += S.copy_routines("cp_nt", "map_nt", 0, 1024)
    lines += S.copy_routines("cp_t0", "map_t0", 0, 4096)
    lines += S.copy_routines("cp_c1a", "map_t1a", 0, 512)
    lines += S.copy_routines("cp_c1b", "map_t1b", 0, 1248)
    lines += S.copy_routines("cp_hitspr", "map_hit", 0, 32)
    lines += S.copy_routines("cp_mk", "map_mk_tile", 0, 64)
    lines += S.copy_routines("cp_rdnt", "map_rd_nt0", 0, 1024)
    lines += ["; ---- status line (1:1 codes; tst maps code -> tile): strings 0-7 (table a; 7 unreachable = blank), 8-13 (b)",
              "        .area   _CODE_6"]
    sa, sb = S.stat_tables(rom)
    lines += db_lines("map_stat_a", sa, 32)
    lines += db_lines("map_stat_b", sb, 32)
    lines += db_lines("map_place_tmpl", place_tmpl, 27)
    lines += db_lines("map_place_beh", place_beh, 7)
    lines += db_lines("map_suf_a", suf_a, 13)
    lines += db_lines("map_suf_b", suf_b, 13)
    lines += db_lines("map_nme", bytes(S.name_records(rom)), 17)
    lines += db_lines("map_nme_off", bytes(S.NAME_LEN * k for k in range(10)), 10)
    lines += ["; ---- bank 5: tab_40A6 (Atari $40A6, index = BCD minute; flow.s avg_mph)",
              "        .globl  _map_tab40",
              "        .area   _CODE_5",
              "_map_tab40::"]
    lines += db_lines("_map_tab40", rom[0x40A6:0x40A6 + 256], 16)[1:]
    lines += ["; ---- bank 5: field_place_tbd tables (step 4g, flow.s flow_place)",
              "        .globl  map_rec, map_chk, map_thr_hi, map_thr_lo, map_tab8c21, map_bcd, map_rbase, map_cbase"]
    rec = bytearray()
    for r in range(1, 5):
        base = (0x7B + r) << 8
        for k in range(10):
            rec += rom[base + 25 * k + 19: base + 25 * k + 25]
    chk = bytearray()
    for r in range(1, 4):
        ptr = (rom[0x8D17 + r] << 8) | rom[0x8D1A + r]
        chk += rom[ptr:ptr + 52]
    lines += db_lines("map_rec", bytes(rec), 24)
    lines += db_lines("map_chk", bytes(chk), 26)
    lines += db_lines("map_thr_hi", rom[0x7458:0x7458 + 32], 16)
    lines += db_lines("map_thr_lo", rom[0x7480:0x7480 + 32], 16)
    lines += db_lines("map_tab8c21", rom[0x8C21:0x8C25], 4)
    lines += db_lines("map_bcd", rom[0x8C26:0x8C26 + 26], 26)
    lines += db_lines("map_rbase", bytes([0, 60, 120, 180]), 4)
    lines += db_lines("map_cbase", bytes([0, 52, 104]), 3)
    info = {"T": T, "B": B, "N2": N2, "S0": S0, "status_codes": len(codes), "text_halves": N2, "hit": HIT_TILE,
            "t0_used": S0 + len(codes) + 1, "marker": mk_info, "codes": codes, "keys_used": len(keys_used),
            "mk_oy": mk_oy, "mk_ox": mk_ox, "tx_tmpl": bytes(tx_tmpl), "dig": dig, "tx2": tx2, "tst": bytes(tst),
            "img": bytes(img), "lo32": lo32, "hi78": hi78, "t0": t0}
    return "\n".join(lines) + "\n", info


def db_lines(name, data, per=16):
    out = [name + "::"]
    data = bytes(data)
    for i in range(0, len(data), per):
        out.append("        .db " + ",".join("0x%02X" % b for b in data[i:i + per]))
    return out


def check(text, info):
    if not OUT.exists() or OUT.read_text(encoding="ascii") != text:
        fail("%s differs from the generator (run gen)" % OUT.name)
    print("PASS: %s matches the generator" % OUT.name)


def main(argv):
    mode = argv[1] if len(argv) > 1 else "gen"
    text, info = build_all()
    print("picture: T %d (blank incl.), B %d (blank incl.), $1000 slots 0-31 + 44-121" % (info["T"], info["B"]))
    print("text: 2x halves %d (keys %d), $0000 text %d..%d" % (info["N2"], info["keys_used"], info["T"],
                                                             info["T"] + info["N2"] - 1))
    print("status/place 1:1 codes %d -> $0000 %d..%d, hit tile %d, $0000 used %d of 256" % (
        len(info["codes"]), info["S0"], info["S0"] + len(info["codes"]) - 1, HIT_TILE, info["t0_used"]))
    for c, top, x in info["marker"]:
        if c in (6, 14, 0, 9, 26):
            print("  marker city %2d: arrow top NES %s, x left %s" % (c, top, x))
    # RETIRED (2026-12-10, user chose 2 x 1): src/nes/gen/map_screen_data.s now comes from tools/nes_map_screen_2x1.py
    fail("retired O7 generator: run tools/nes_map_screen_2x1.py (mode %s ignored)" % mode)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
