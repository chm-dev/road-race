#!/usr/bin/env python3
"""nes_map_screen_2x1.py - Stage 6 map 2 x 1: bank-6 data and copy code for the map screen (src/nes/mapscreen.s).

Replaces tools/nes_map_screen_2x.py (O7; kept for the record, it no longer writes).  Docs: docs/STAGE6_MAP_2X1_BUILD.md.
Picture: tools/nes_map_tiles_2x1.py.  Text (docs/STAGE6_MAP_TEXT_CENTRED.md): 1:1 OS-font glyphs, centred, as the mockup
shots/map_scale2/C_2x2_smalltext_legend.png without its BEHIND row.  NT rows: 2 rank, 3 ET/MPH, 4 FROM, 5 TO (the Atari's
24 cells at columns 4-27), 6 blank (margin, user 2026-12-10), 7 road conditions (32 cells).  Labels = colour 1 (white), everything else = colour 3 (green);
the conditions row uses BG palette 3, whose colour 3 is the dashboard's mph-needle yellow (MAP_COND_COL).

$0000 table (256 tiles, written whole):  0..T-1 picture (NES lines 80-135) | glyphs colour 3 | label glyphs colour 1 |
  zero | 255 sprite-0 hit BG tile, on NT row 16 col 29 (line 135).
$1000 table (written at slots 0-31 and 44-121):  picture (lines 136-175), 2-3 hit sprite pair, 4-9 blank,
  114-117 start ring (2 pairs), 118-121 destination arrow (2 pairs).
Sprites: the Atari player bytes, bit 7 leftmost, 1 colour clock = 2 px, 1 line = 1 line, on the picture grid:
  arrow  player 2 (tab_9328, 5 lines), HPOS = tab_94AD[to],       top = page offset tab_9516[to];     colour 1
  ring   player 3 (tab_91B0, 7 lines), HPOS = tab_94AD[from] + 4, top = page offset tab_9516[from]-4; colour 2
  Player page offset n shows on picture line n - 89, i.e. NES line n - 7 (OAM Y = n - 8).
  Picture clock 0 = colour clock $40, so the sprite pair's left edge = 2 x (HPOS - $40).
map_cross_tab: the cycle of the visited-city crosses (Atari COLPF1 = frame_ctr): rd_a2n with its $0F entries replaced
  by CROSS_DARK (user rule: black only for night).  Edit CROSS_DARK to change them.

Usage:
  python -I -B tools/nes_map_screen_2x1.py          gen + check
  python -I -B tools/nes_map_screen_2x1.py check    check the written .s against the sources only
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles as M1          # noqa: E402
import nes_map_tiles_2x1 as P       # noqa: E402
import nes_map_screen as S          # noqa: E402  (read-only helpers: names, status strings, marker tables, labels)
import nes_map_screen_2x as O7      # noqa: E402  (text helpers only: glyph tiles, font)

DASH_PAL_BIN = ROOT / "assets" / "nes" / "dashboard" / "M1_user" / "dash_pal.bin"   # the road dashboard (D26)
MAP = ROOT / "assets" / "nes" / "map"
GEN = ROOT / "src" / "nes" / "gen"
OUT = GEN / "map_screen_data.s"
ROM = ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin"

HIT_TILE = 255
HIT_ROW, HIT_COL = P.HIT_ROW, 29             # canvas row 6 = NT row 16 (lines 128-135), col 29 = x 232 (sprite 0 X)
HIT_LINE = 8 * (P.TILE_ROW0 + P.HIT_ROW) + 7  # 135
PIC_NT0 = P.TILE_ROW0
DASH_LINE = 8 * (P.TILE_ROW0 + P.CANVAS_ROWS)  # 176: v = NT1 row 14
# BG1-BG3 on the map (shadow +4..+12).  BG3 = grey, mph needle, mph needle: its colour 3 also colours the road-conditions
# row.  MAP_COND_COL is therefore tied to the needle (checked against the dashboard asset below).
MAP_COND_COL = 0x28
DASH_PAL = bytes([0x01, 0x10, 0x22, 0x35, 0x10, 0x26, 0x10, MAP_COND_COL, MAP_COND_COL])
RANK_ROW, ET_ROW, FROM_ROW, TO_ROW, COND_ROW = 2, 3, 4, 5, 7     # NT rows of the text (lines 16-63; row 6 blank)
TEXT_COL0, TEXT_CELLS = 4, 24                # ET / FROM / TO: the Atari's 24 cells, columns 4-27
RANK_COL0 = 2                                # the 27-cell place template (its cell 0 is blank: 'Y' at x 24)
NAME_K = 8                                   # city name field: Atari cells 8-20 of the FROM / TO rows
HIT_BG = bytes([0] * 7 + [0xFF] + [0] * 8)
HIT_SPR_PAIR = (2, 3)
RING_SLOTS = (114, 115, 116, 117)            # left pair 114/115 (OAM tile byte 115), right 116/117 (117)
ARROW_SLOTS = (118, 119, 120, 121)           # left 118/119 (119), right 120/121 (121)
RING_PAT = bytes([0x1C, 0x22, 0x41, 0x41, 0x41, 0x22, 0x1C])   # Atari tab_91B0 (docs/STAGE6_MAP_FLASH_RE.md)
CITY_N = 27
HPOS_PIC0 = 0x40                             # colour clock of picture pixel 0
# NES colours that replace $0F in the cross cycle, per Atari hue (the next step up of the same hue in rd_a2n)
CROSS_DARK = {0x0: 0x2D, 0x1: 0x09, 0x2: 0x07, 0xA: 0x01, 0xB: 0x09, 0xC: 0x09, 0xD: 0x09, 0xE: 0x09, 0xF: 0x07}


def fail(msg):
    print("FAIL: " + msg)
    sys.exit(1)


def db_lines(name, data, per=16):
    out = [name + "::"]
    data = bytes(data)
    for i in range(0, len(data), per):
        out.append("        .db " + ",".join("0x%02X" % b for b in data[i:i + per]))
    return out


def asm_label_bytes(path, label):
    lines = path.read_text(encoding="ascii").splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith(label + "::"))
    out = bytearray()
    for l in lines[i + 1:]:
        m = re.match(r"\s*\.db\s+(.*)", l)
        if m:
            out += bytes(int(x.strip(), 16) for x in m.group(1).split(",") if x.strip())
        elif l.strip() and not l.strip().startswith(";"):
            break
    return bytes(out)


def road_const(name):
    m = re.search(r"#define\s+%s\s+(\d+)u" % name, (GEN / "road_gen.h").read_text(encoding="ascii"))
    if not m:
        fail("road_gen.h: %s not found" % name)
    return int(m.group(1))


def centre_status(table):
    """The Atari strings are padded for its scroller (spaces and dots).  Strip both ends and centre in the 32 columns
    (an odd length sits half a column left of centre, as the mockup's rows)."""
    out = bytearray()
    for i in range(0, len(table), 32):
        s = bytes(table[i:i + 32])
        while s and s[0] in (0x00, 0x0E):            # code 0 = space, $0E = '.'
            s = s[1:]
        while s and s[-1] in (0x00, 0x0E):
            s = s[:-1]
        left = (32 - len(s)) // 2
        out += bytes(left) + s + bytes(32 - left - len(s))
    return bytes(out)


def cross_table():
    a2n = asm_label_bytes(GEN / "road_data.s", "_rd_a2n")
    if len(a2n) != 128:
        fail("_rd_a2n %d bytes" % len(a2n))
    out = bytearray()
    for i, v in enumerate(a2n):
        if v == 0x0F:
            if i >> 3 not in CROSS_DARK:
                fail("cross cycle: no dark replacement for Atari hue %X" % (i >> 3))
            v = CROSS_DARK[i >> 3]
        out.append(v)
    if 0x0F in out or 0x0D in out:
        fail("black left in the cross cycle")
    return bytes(out)


def player_pair(pat, plane):
    """Atari player rows -> two 8x16 sprites (left, right) of 32 bytes each, 2 px per colour clock, bit 7 leftmost."""
    out = [bytearray(32), bytearray(32)]
    for y, b in enumerate(pat):
        wide = 0
        for c in range(8):
            if b >> (7 - c) & 1:
                wide |= 0xC000 >> (2 * c)
        for side, v in enumerate((wide >> 8, wide & 0xFF)):
            out[side][8 * plane + y] = v
    return bytes(out[0]), bytes(out[1])


def player_tables(lo_tab, hp_tab, hp_add, top_add, height):
    """OAM Y and left X per city.  Hidden (cities without a position on the picture): Y = $F0, X = 0."""
    oy, ox = [], []
    for c in range(CITY_N):
        n = lo_tab[c] + top_add                       # player page offset of the first row
        line = n - 89                                 # picture line
        x = 2 * (hp_tab[c] + hp_add - HPOS_PIC0)
        if lo_tab[c] < 90 or line < 0 or line + height > P.SRC_LINES or not (0 <= x <= 255 - 8):
            oy.append(0xF0)
            ox.append(0)
            continue
        oy.append(P.Y0 + line - 1)
        ox.append(x)
    return bytes(oy), bytes(ox)


def build_all():
    font = O7.read_font()
    rom = ROM.read_bytes()
    if len(rom) != 49152:
        fail("ROM image size %d" % len(rom))
    if DASH_PAL_BIN.read_bytes()[8:12] != bytes([0x0F, 0x10, MAP_COND_COL, MAP_COND_COL]):
        fail("MAP_COND_COL $%02X is not the dashboard's mph needle colour (%s)" % (MAP_COND_COL, DASH_PAL_BIN.name))

    pic = P.build()
    T, B = len(pic["t_tab"]), len(pic["b_tab"])
    nt_pic = pic["nt"]

    # ---- text: Atari rows.  A cell = (code, label); code = glyph 0-63, label = colour 1 instead of 3 (mode 6: the
    # label cells have bits 6-7 set).  ET row cells: 'ET' 2-3, hours 5-7, ':' 8, minutes 9-10, 'MPH' 15-17, MPH 19-21.
    def code(ch):
        return ord(ch) - 32

    def atari_row(text, labels):
        if len(text) != TEXT_CELLS:
            fail("row '%s' is not %d cells" % (text, TEXT_CELLS))
        return [(code(c), i in labels) for i, c in enumerate(text)]
    rows = [atari_row("  ET    :      MPH      ", {2, 3, 8, 15, 16, 17}),
            atari_row("   FROM:                ", {3, 4, 5, 6, 7}),
            atari_row("    TO :                ", {4, 5, 7})]
    names = [S.read_city(rom, i) for i in range(CITY_N)]
    if any(c > 0x3F for n in names for c in n):
        fail("city name code above $3F")

    # ---- status / place glyph codes
    stat_a, stat_b = (centre_status(t) for t in S.stat_tables(rom))
    place_tmpl = rom[0x8AC5:0x8AC5 + 27]
    suf_a = rom[0x9E23:0x9E23 + 13]
    suf_b = rom[0x9F23:0x9F23 + 13]
    codes = set(stat_a) | set(stat_b) | set(place_tmpl) | set(suf_a[1:12]) | set(suf_b[1:12])
    codes |= set(range(0x10, 0x1A)) | {c for n in names for c in n}
    codes.discard(0)
    if max(codes) > 0x3F:
        fail("1:1 code above $3F")
    codes = sorted(codes)
    label_codes = sorted({c for r in rows for c, lab in r if lab and c})
    S0 = T
    W0 = S0 + len(codes)
    if W0 + len(label_codes) > HIT_TILE:
        fail("$0000: picture %d + glyphs %d + labels %d > %d" % (T, len(codes), len(label_codes), HIT_TILE))
    tst = bytearray(64)
    font_tiles = []
    for j, c in enumerate(codes):
        tst[c] = S0 + j
        font_tiles.append(O7.stat_glyph_tile(font, c))
    white = {0: 0}
    label_tiles = []
    for j, c in enumerate(label_codes):
        white[c] = W0 + j
        label_tiles.append(bytes(font[8 * c:8 * c + 8]) + bytes(8))      # colour 1
    # BG palette 0 colour 2 is the flashing cross colour: no text tile may use it
    for t in font_tiles + label_tiles:
        if 2 in M1.decode_tile(t):
            fail("a text tile uses colour 2 (the cross cycle colour)")

    # ---- $0000 table
    t0 = [M1.encode_tile(t) for t in pic["t_tab"]] + font_tiles + label_tiles
    t0 += [bytes(16)] * (HIT_TILE - len(t0))
    t0.append(HIT_BG)
    assert len(t0) == 256

    # ---- sprites
    lo_p2, lo_tab = S.marker_tables()
    hp_tab = S.hpos_table()
    if lo_p2 != bytes([0x0F, 0x07, 0x07, 0x0D, 0x18]):
        fail("arrow bytes %s" % lo_p2.hex())
    mk_oy, mk_ox = player_tables(lo_tab, hp_tab, 0, 0, len(lo_p2))
    rg_oy, rg_ox = player_tables(lo_tab, hp_tab, 4, -4, len(RING_PAT))
    arrow = player_pair(lo_p2, 0)                    # colour 1 (shadow +19)
    ring = player_pair(RING_PAT, 1)                  # colour 2 (shadow +20)

    # ---- $1000 image: picture + hit pair + ring + arrow
    slot = {s: M1.encode_tile(pic["phys_img"][i]) for i, s in enumerate(P.PHYS)}
    used_pic = set(P.PHYS_SEQ[:B - 1])

    def put(slots, data, what):
        for k, s in enumerate(slots):
            if s in used_pic or s not in slot or slot[s] != bytes(16):
                fail("$1000 slot %d for the %s is not free" % (s, what))
            slot[s] = data[16 * k:16 * k + 16]
    put(HIT_SPR_PAIR, HIT_BG + bytes(16), "hit pair")
    put(RING_SLOTS, ring[0] + ring[1], "ring")
    put(ARROW_SLOTS, arrow[0] + arrow[1], "arrow")
    # clock dial (sub_83F9): 8 pictures of 8 x 9 pixels (tab_443A/444A, bottom row first), drawn as two 8x16 sprites
    # over the dial baked into the picture.  Sprite palette 3: 1 = sea (covers it), 2 = hand, 3 = marks.
    rom, uniq, dial = ROM.read_bytes(), [], [[], []]
    for h in range(8):
        a = rom[0x443A + h] * 256 + rom[0x444A + h]
        for half in range(2):
            data = bytearray(32)
            for y in range(9):
                v = rom[a + 2 * (8 - y)] << 8 | rom[a + 2 * (8 - y) + 1]
                for k in range(4):
                    c = {0: 1, 1: 2, 3: 3}[(v >> (14 - 2 * (4 * half + k))) & 3]
                    base = 0 if y < 8 else 16
                    data[base + (y & 7)] |= (0xC0 >> 2 * k) if c & 1 else 0
                    data[base + 8 + (y & 7)] |= (0xC0 >> 2 * k) if c & 2 else 0
            if bytes(data) not in uniq:
                uniq.append(bytes(data))
            dial[half].append(92 + 2 * uniq.index(bytes(data)) + 1)
    for i, d in enumerate(uniq):
        put((92 + 2 * i, 93 + 2 * i), d, "dial")
    # visited-city cross (map_mark_leg $8155: a plus, 3 x 3 pixels, at tab_93FA/9415): one sprite over the picture's
    # white plus, colour 3 of sprite palette 2
    plus = bytes([0x30, 0xFC, 0x30, 0, 0, 0, 0, 0])
    put((112, 113), plus + plus + bytes(16), "cross")
    city_x, city_y = [], []
    for c in range(25):
        off = rom[0x93FA + c] * 256 + rom[0x9415 + c] - 0x14E0
        city_x.append(8 * (off % 32) + 2)
        city_y.append(81 + off // 32)
    # restore rule: the map writes only slots that are blank after road_init ($1000: sprites from RD_SPR1_FIRST + the
    # red marker copies 40-43, dashboard etc. from RD_CHR1_FIRST)
    spr0, chr1_first = road_const("RD_SPR1_FIRST"), road_const("RD_CHR1_FIRST")
    for s in P.PHYS:
        if spr0 <= s < 44 or s >= chr1_first:
            fail("map writes $1000 slot %d, which road_init fills" % s)
    # NT1 rows below the map dashboard (lines 208-239) must show blank tiles
    nt1 = asm_label_bytes(GEN / "road_init.s", "_rd_nt1")
    first_row = 14 + 4                               # the dashboard is NT1 rows 14-17
    n_rows = (240 - DASH_LINE - 32 + 7) // 8
    for r in range(first_row, first_row + n_rows):
        for t in set(nt1[32 * r:32 * r + 32]):
            if t >= chr1_first or t not in slot or slot[t] != bytes(16):
                fail("NT1 row %d (below the dashboard) uses tile %d, which is not blank on the map" % (r, t))
    lo32 = [slot[s] for s in range(32)]
    hi78 = [slot[s] for s in range(44, 122)]

    # ---- NT0 image
    img = bytearray(1024)
    for r in range(P.CANVAS_ROWS):
        img[(PIC_NT0 + r) * 32:(PIC_NT0 + r) * 32 + 32] = nt_pic[r * 32:r * 32 + 32]
    for rr in (HIT_ROW, HIT_ROW + 1):                # the palette-3 quadrant = canvas rows 6-7 (NT 16-17), cols 28-29
        for cc in (HIT_COL - 1, HIT_COL):
            if nt_pic[rr * 32 + cc] != 0:
                fail("hit quadrant cell (canvas %d, %d) not blank" % (rr, cc))
    hit_nt_row = PIC_NT0 + HIT_ROW
    if hit_nt_row % 4 != 0:
        fail("hit row is not at the top of an attribute block")
    img[hit_nt_row * 32 + HIT_COL] = HIT_TILE
    img[960 + (hit_nt_row // 4) * 8 + HIT_COL // 4] = 0x03     # top-left quadrant (cols 28-29): palette 3
    if COND_ROW % 4 < 2 or COND_ROW - 4 * (COND_ROW // 4) < 2 or TO_ROW >= 4 * (COND_ROW // 4) + 2:
        fail("the conditions row's attribute half also holds the TO row")
    for i in range(8):                                  # palette 3 for NT rows 6-7 only (row 6 is blank)
        img[960 + (COND_ROW // 4) * 8 + i] = 0xF0

    # ---- text row template (3 x 24 tiles: ET, FROM, TO), digit tiles, name tiles
    tx_tmpl = bytes(white[c] if lab else tst[c] for r in rows for c, lab in r)
    dig = [tst[0x10 + n] for n in range(10)]
    off, na, nb = S.name_split([[tst[c] for c in n] for n in names])

    ground_n = road_const("RD_GROUND_LAST") - road_const("RD_GROUND_FIRST") + 1
    if road_const("RD_GROUND_FIRST") != 122:
        fail("RD_GROUND_FIRST changed: map_chr_restore zeroes tiles 32-121")
    cross = cross_table()

    lines = [
        ";",
        "; map_screen_data.s - GENERATED by tools/nes_map_screen_2x1.py (do not edit).  Map 2 x 1",
        "; (docs/STAGE6_MAP_2X1_BUILD.md).  map_t0: $0000 table (whole).  map_t1a / map_t1b: $1000 slots 0-31 and 44-121.",
        ";",
        "        .module map_screen_data",
        "        .globl  map_nt, map_t0, map_t1a, map_t1b, map_pal, map_rd_nt0, map_dashpal, map_tx_tmpl, map_dig",
        "        .globl  map_nm_off, map_nm_a, map_nm_b, map_mk_oy, map_mk_ox, map_rg_oy, map_rg_ox, map_cross_tab",
        "        .globl  map_tst",
        "        .globl  cp_nt_0, cp_t0_0, cp_c1a_0, cp_c1b_0, cp_rdnt_0",
        "        .globl  map_stat_a, map_stat_b, map_place_tmpl, map_suf_a, map_suf_b",
        "MAPD_GROUND_N == %d      ; solid-ground tiles road_init writes from $0000 tile 122 (road_gen.h)" % ground_n,
        "        .area   _CODE_6",
    ]
    lines += db_lines("map_mk_oy", mk_oy, 27)
    lines += db_lines("map_mk_ox", mk_ox, 27)
    lines += db_lines("map_rg_oy", rg_oy, 27)
    lines += db_lines("map_rg_ox", rg_ox, 27)
    lines += ["; visited-city cross cycle, index = sys_time >> 1 (rd_a2n, $0F replaced: CROSS_DARK in the generator)"]
    lines += db_lines("map_cross_tab", cross, 8)
    lines += db_lines("map_nt", bytes(img))
    lines += db_lines("map_t0", b"".join(t0), 16)
    lines += db_lines("map_t1a", b"".join(lo32), 16)
    lines += db_lines("map_t1b", b"".join(hi78), 16)
    lines += db_lines("map_pal", (MAP / "map_pal.bin").read_bytes(), 4)
    lines += db_lines("map_dashpal", DASH_PAL, 9)
    lines += ["        .globl  map_dial_l, map_dial_r"]
    lines += db_lines("map_dial_l", dial[0], 8)
    lines += db_lines("map_dial_r", dial[1], 8)
    lines += ["        .globl  map_city_x, map_city_y"]
    lines += db_lines("map_city_x", city_x, 8)
    lines += db_lines("map_city_y", city_y, 8)
    lines += db_lines("map_rd_nt0", S.read_rd_nt0(), 16)
    lines += db_lines("map_tx_tmpl", tx_tmpl, 24)
    lines += db_lines("map_dig", bytes(dig), 10)
    lines += db_lines("map_tst", bytes(tst), 16)
    lines += db_lines("map_nm_off", bytes(off), 27)
    lines += db_lines("map_nm_a", bytes(na), 13)
    lines += db_lines("map_nm_b", bytes(nb), 13)
    lines += ["; ---- copy routines (page loops; the PPU address is set by mapscreen.s first)"]
    lines += S.copy_routines("cp_nt", "map_nt", 0, 1024)
    lines += S.copy_routines("cp_t0", "map_t0", 0, 4096)
    lines += S.copy_routines("cp_c1a", "map_t1a", 0, 512)
    lines += S.copy_routines("cp_c1b", "map_t1b", 0, 1248)
    lines += S.copy_routines("cp_rdnt", "map_rd_nt0", 0, 1024)
    lines += ["; ---- status line (1:1 codes; tst maps code -> tile): strings 0-7 (table a; 7 unreachable = blank), 8-13 (b),",
              "; the Atari's scroll padding (spaces, dots) trimmed and the rest centred (centre_status)",
              "        .area   _CODE_6"]
    lines += db_lines("map_stat_a", stat_a, 32)
    lines += db_lines("map_stat_b", stat_b, 32)
    lines += db_lines("map_place_tmpl", place_tmpl, 27)
    lines += db_lines("map_suf_a", suf_a, 13)
    lines += db_lines("map_suf_b", suf_b, 13)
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
    info = {"T": T, "B": B, "codes": codes, "label_codes": label_codes, "t0_used": W0 + len(label_codes) + 1,
            "tx_tmpl": tx_tmpl, "dig": dig, "white": white, "tst": bytes(tst), "stat": stat_a + stat_b, "img": bytes(img), "t0": t0,
            "lo32": lo32, "hi78": hi78, "mk_oy": mk_oy, "mk_ox": mk_ox, "rg_oy": rg_oy, "rg_ox": rg_ox,
            "cross": cross, "ground_n": ground_n}
    return "\n".join(lines) + "\n", info


def main(argv):
    mode = argv[1] if len(argv) > 1 else "gen"
    text, info = build_all()
    print("picture: T %d, B %d (blank incl.)" % (info["T"], info["B"]))
    print("text: 1:1 glyphs %d + white labels %d; $0000 used %d of 256 (hit tile 255)" % (
        len(info["codes"]), len(info["label_codes"]), info["t0_used"]))
    for c in (12, 14, 6, 9, 26):
        print("  city %2d: arrow OAM (x %d, y %d), ring OAM (x %d, y %d)" % (
            c, info["mk_ox"][c], info["mk_oy"][c], info["rg_ox"][c], info["rg_oy"][c]))
    if mode == "gen":
        OUT.write_text(text, encoding="ascii", newline="\n")
        print("wrote %s (%d bytes)" % (OUT, len(text)))
    if not OUT.exists() or OUT.read_text(encoding="ascii") != text:
        fail("%s differs from the generator (run gen)" % OUT.name)
    print("PASS: %s matches the generator" % OUT.name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
