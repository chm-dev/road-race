#!/usr/bin/env python3
"""nes_map_screen.py - Stage 6 step 4 / 4b: bank-5 data and copy code for the map screen (src/nes/mapscreen.s).

Reads (read only):
  assets/nes/map/map_1000.chr        picture rows 6-11 + dashboard ($1000 table; tiles 0-78 used)
  assets/nes/map/map_nt_states.bin   9 x 288 B nametable states (12 rows x 24 cells); state 0 = cl_map
  assets/nes/map/map_pal.bin         4 B: universal, BG0 colours 1-3
  assets/nes/map_text/map_0000_text.chr  $0000 table: picture rows 0-5 (tiles 0-96) + text tiles (97-140)
  assets/nes/map_text/map_text_nt.bin    text rows ET/MPH (4), FROM (6), TO (7) of cl_map: labels are copied
  assets/nes/map_text/layout.json        text palettes (BG1 = ET/MPH, BG2 = FROM/TO)
  src/nes/gen/road_init.s            rd_nt0 (1024 B, the road's NT0 as built; restored on leg start)
  src/nes/gen/map_text_tab.s         _map_text_idx[256]: char byte -> $0000 tile index
  assets/atari/extracted/road_race_entry_0000_bfff.bin  the Atari ROM $0000-$BFFF (city names at $88xx, table $95AD)

Writes src/nes/gen/map_screen_data.s (area _CODE_5, bank 5):
  map_nt       NT0 image (1024 B): picture cells at screen rows 10-21 cols 4-27, the text labels (ET/FROM/TO rows,
               static cells only), the palette bytes of the text rows, the sprite-0 hit cell (palette 3)
  map_chr0     $0000 tiles 0-140 (picture rows 0-5 + the 44 text tiles)
  map_chr1     $1000 tiles 0-78 (tile 0 -> index 0, tiles 1-78 -> indices 44-121)
  map_pal, map_txpal (BG1/BG2 colours 1-2 of the text), map_rd_nt0
  map_tx_tmpl  72 B: the text rows' static cells (labels), the base of the text buffer
  map_dig      10 B: tile of each digit (char $10+n)
  map_nm_off, map_nm_a, map_nm_b: the city names as 13 tile indices per city (the Atari copy at $B97E, cut at 13 cells),
               split in two tables (14 cities | 13 cities) so an 8-bit index reaches every name
  copy routines: straight-line 256-byte page loops (absolute,X; no zero-page pointer: the zero page is full)

Placement decisions (docs/STAGE6_MAP_SCREEN.md):
  $0000 (bank 0): map tiles 0-140; the road never shows bank 0 $0000 (the band is bank 1 $0000).
  $1000 (bank 0): map picture rows 6-11 use tiles 0 (blank) and 44-121 (tile n -> n + 43).  Indices 32-43 hold the
    sprite-0 hit tile and the fuel marker, 122-254 the dashboard and messages; both stay untouched.
  NT rows 6-11 are remapped the same way (cell n -> n + 43 for n > 0).

Usage:
  python -I -B tools/nes_map_screen.py          gen + check (exit 1 on any mismatch)
  python -I -B tools/nes_map_screen.py check    check the written .s against the sources only
"""
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "assets" / "nes" / "map"
TXT = ROOT / "assets" / "nes" / "map_text"
OUT = ROOT / "src" / "nes" / "gen" / "map_screen_data.s"
ROAD_INIT = ROOT / "src" / "nes" / "gen" / "road_init.s"
TEXT_TAB = ROOT / "src" / "nes" / "gen" / "map_text_tab.s"
ROM = ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin"

TILE = 16
NT_ROWS = 12          # map canvas rows (screen tile rows 10-21)
NT_COLS = 24          # tile columns 4-27
NT_IMG = 1024
MAP_TOP_ROWS = 6      # canvas rows 0-5 -> $0000
REMAP_BASE = 43       # $1000 tile n (1..78) -> n + 43 (44..121)
MAP_1000_TILES = 79   # blank + 78 picture tiles
MAP_0000_TILES = 141  # picture 0-96 + text 97-140
HIT_CELL = 15 * 32 + 29        # NT0 row 15, col 29: sprite-0 hit cell on line 127
HIT_TILE = 141                 # solid ground copy in $0000 (bank 0, 122-254); the map writes only 0-140
HIT_ATTR = 960 + 31            # $23DF: attribute of rows 12-15 / cols 28-31
HIT_PAL = 0x00                 # palette 0 (the BG hit row is covered by the universal sprite in front; step 4d)
TEXT_ROWS = (4, 6, 7)          # ET/MPH, FROM, TO (NT rows; tile row = NT row)
TEXT_ROW_CELLS = 24
ET_LABEL_CELLS = (2, 3, 8, 15, 16, 17)     # 'ET', the colon, 'MPH' (static labels in the template)
FROM_LABEL_CELLS = (3, 4, 5, 6, 7)         # 'FROM:'
TO_LABEL_CELLS = (4, 5, 7)                 # 'TO:'
CITY_N = 27
NAME_CELLS = 13                # the Atari copy buffer tab_0950 (Y 0..12)
NAME_SPLIT = 14                # cities 0-13 in table a, 14-26 in table b (13 bytes each: 182 / 169)
# Stage 6 step 4d (palette clash): the text uses BG palette 0 = the picture's own colours (no palette entry is free:
# the dashboard uses palettes 1-3 entirely, the picture palette 0).  Text colour 1 (digits/names) -> colour 3 ($19 green),
# colour 2 (labels) -> colour 1 ($20 white).  The dashboard palettes are the kernel's line-177 writes (road_kernel.s):
# BG1 = $01 $10 $22, BG2 = $35 $10 $26, BG3 = $10 $28 $28 (shadow 4-12).
TEXT_TILE_FIRST, TEXT_TILE_LAST = 97, 140
TEXT_REMAP = {0: 0, 1: 3, 2: 1, 3: 3}
DASH_PAL = bytes([0x01, 0x10, 0x22, 0x35, 0x10, 0x26, 0x10, 0x28, 0x28])
# the sprite-0 hit (step 4d): BG tile HIT_TILE row 7 = colour 1 (the only opaque row); sprite tile 2 (8x16 pair 2/3 of
# $1000) row 7 = colour 1 in sprite palette 3 (= universal, invisible, in front of the BG); index 3 empty.
HIT_BG = bytes([0] * 7 + [0xFF] + [0] * 8)
HIT_SPR = bytes([0] * 7 + [0xFF] + [0] * 8) + bytes(16)
MARKER_PAT_ADDR, MARKER_TAB_ADDR = 0x9328, 0x9516
CITY_LO, CITY_HI = 0x95AD, 0x88


def fail(msg):
    print("FAIL: " + msg)
    sys.exit(1)


def read_text_tab():
    lines = TEXT_TAB.read_text(encoding="ascii").splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith("_map_text_idx::"))
    out = bytearray()
    for l in lines[start + 1:]:
        m = re.match(r"\s*\.db\s+(.*)", l)
        if m:
            out += bytes(int(x, 16) for x in m.group(1).split(",") if x.strip())
        elif l.strip():
            break
    if len(out) != 256:
        fail("_map_text_idx parsed %d bytes" % len(out))
    return bytes(out)


def read_city(rom, i):
    """The Atari copy (B97E-B99D): first byte top bits = slot; chars & 3F (first), & 7F (rest), stop after bit 7."""
    a = (CITY_HI << 8) | rom[CITY_LO + i]
    first = rom[a]
    slot = first >> 6
    cells = [0] * NAME_CELLS
    cells[slot] = first & 0x3F
    p, j = a + 1, slot + 1
    while True:
        b = rom[p]
        if j < NAME_CELLS:
            cells[j] = b & 0x7F
        if b & 0x80:
            break
        p += 1
        j += 1
        if p - a > 40:
            fail("city %d: no terminator" % i)
    return cells                # char codes (not tiles), 13 cells


def read_sources():
    chr0 = (TXT / "map_0000_text.chr").read_bytes()
    chr1 = (MAP / "map_1000.chr").read_bytes()
    nts = (MAP / "map_nt_states.bin").read_bytes()
    pal = (MAP / "map_pal.bin").read_bytes()
    tmpl = (TXT / "map_text_nt.bin").read_bytes()[:72]     # 9 states x 72 B; state 0 = cl_map
    if len(chr0) != MAP_0000_TILES * TILE:
        fail("map_0000_text.chr size %d" % len(chr0))
    if chr0[:97 * TILE] != (MAP / "map_0000.chr").read_bytes():
        fail("map_0000_text.chr does not start with the picture table")
    if len(chr1) < MAP_1000_TILES * TILE:
        fail("map_1000.chr too small")
    if len(nts) < NT_ROWS * NT_COLS or len(pal) != 4 or len(tmpl) != 72:
        fail("map nt / pal / text template size")
    if any(chr1[:TILE]) or any(chr0[:TILE]):
        fail("map tile 0 is not blank")
    chr0 = remap_text_colours(chr0)
    cells = bytearray(nts[: NT_ROWS * NT_COLS])          # state 0 = cl_map
    for r in range(NT_ROWS):
        for c in range(NT_COLS):
            v = cells[r * NT_COLS + c]
            if r < MAP_TOP_ROWS:
                if v >= 97:
                    fail("NT row %d cell %d index %d outside $0000 picture" % (r, c, v))
            else:
                if v >= MAP_1000_TILES:
                    fail("NT row %d cell %d index %d outside map $1000" % (r, c, v))
                if v:
                    cells[r * NT_COLS + c] = v + REMAP_BASE
    rom = ROM.read_bytes()
    if len(rom) != 49152:
        fail("ROM image size %d" % len(rom))
    return chr0, chr1[: MAP_1000_TILES * TILE], bytes(cells), pal, tmpl, rom


def text_rows_template(tmpl):
    """The static label cells of the text rows (24 cells each): from map_text_nt.bin, only the label cells."""
    out = []
    for k, (row, labels) in enumerate(((0, ET_LABEL_CELLS), (1, FROM_LABEL_CELLS), (2, TO_LABEL_CELLS))):
        line = [0] * TEXT_ROW_CELLS
        for c in labels:
            v = tmpl[row * TEXT_ROW_CELLS + c]
            if not v:
                fail("text template row %d cell %d is blank (a label expected)" % (row, c))
            line[c] = v
        out.append(line)
    return out


def remap_text_colours(chr0):
    """Text tiles only (97-140): 2bpp colour index through TEXT_REMAP (1 -> 2, 2 -> 3); other tiles unchanged."""
    out = bytearray(chr0)
    for t in range(TEXT_TILE_FIRST, TEXT_TILE_LAST + 1):
        base = t * TILE
        for r in range(8):
            p0, p1 = out[base + r], out[base + 8 + r]
            n0 = n1 = 0
            for x in range(8):
                bit = 7 - x
                v = ((p1 >> bit) & 1) << 1 | ((p0 >> bit) & 1)
                w = TEXT_REMAP[v]
                n0 |= (w & 1) << bit
                n1 |= ((w >> 1) & 1) << bit
            out[base + r], out[base + 8 + r] = n0, n1
    return bytes(out)


def marker_tables():
    """Destination marker data (race_end_check $B99F): tab_9328 (5 B, written at ($CB),0-4) and tab_9516 (city -> the
    low byte of the pointer; the high byte $CC = $0E, set at $8077).  From docs/atari_disasm_8000_9fff.txt."""
    lines = (ROOT / "docs" / "atari_disasm_8000_9fff.txt").read_text(encoding="utf-8").splitlines()

    def table(name, n):
        i = next(k for k, l in enumerate(lines) if l.startswith(name + ":"))
        vals = []
        for l in lines[i + 1:]:
            if ".byte" in l:
                vals += [int(x.strip().lstrip("$"), 16) for x in l.split(".byte", 1)[1].split(",") if x.strip()]
            if len(vals) >= n:
                break
        if len(vals) < n:
            fail("%s: %d bytes" % (name, len(vals)))
        return bytes(vals[:n])
    return table("tab_9328", 5), table("tab_9516", CITY_N)


def hpos_table():
    """HPOSP2 per city (tab_94AD, docs/atari_disasm_8000_9fff.txt): the marker's horizontal position (step 4e)."""
    lines = (ROOT / "docs" / "atari_disasm_8000_9fff.txt").read_text(encoding="utf-8").splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith("tab_94AD:"))
    vals = []
    for l in lines[i + 1:]:
        if ".byte" in l:
            vals += [int(x.strip().lstrip("$"), 16) for x in l.split(".byte", 1)[1].split(",") if x.strip()]
        if len(vals) >= CITY_N:
            break
    return vals[:CITY_N]


def marker_geometry(lo_tab, hp_tab, pat):
    """Marker sprite per city (step 4e; verified on cities 14 and 6 in docs/STAGE6_MARKER_RE.md).
    Atari (raw 336x224 frame): top raw row = lo - 16, left raw px = 2*HPOSP2 - 82, P2 top scanline = lo + 1.
    NES: NES y = raw y + 8 (fitted 2026-12-09 on the Atari map frame vs the NES map frame, land-mask agreement 0.92;
    docs/STAGE6_MAP_SCREEN.md section 7).  The old "+ 26" put every marker about 18 lines low (in the sea below the
    coast).  Sprite top = lo - 8, OAM Y = lo - 9 (the NES draws OAM Y + 1 first).
    NES x = 1.75 + 0.75 * raw x (same fit; picture 128 clocks = raw 40..296 = NES 32..223), so the left edge
    = 1.5 * HPOSP2 - 59.5, rounded up.  City 26 (lo 0) and cities without a visible position are hidden (0xF0).
    Tile: the five P2 bytes (one per line), 1 colour clock = 1.5 NES px: NES column c shows clock floor(2c/3)."""
    # 2026-12-09 (user): the arrow must sit directly under the city dot, with the Atari shape (not flipped).
    # Shape: the Atari P2 bytes are MSB = leftmost colour clock (GRAFP bit 7; rows 0F 07 07 0D 18 give the Atari runs
    # exactly: clock c at raw x = 116 + 2c).  The NES tile shows clocks 3-7 (the lit ones): NES pixel j = clock 3 + floor(2j/3),
    # lit when bit (7 - clock) of the row is set.
    # Dot: the white cross of the city on the Atari frame, centre raw x = 2 * HPOSP2 - 71.5 (cities 6 and 14), NES x = 1.75 + 0.75 raw.
    # Sprite left x = round(dot - centroid), centroid = mean lit pixel index of the tile (4.25 px for these five rows).
    tile = bytearray(32)
    lit = []
    for i in range(5):
        row = 0
        for j in range(8):
            clock = 3 + (2 * j) // 3
            if (pat[i] >> (7 - clock)) & 1:
                row |= 0x80 >> j
                lit.append(j)
        tile[i] = row
    centroid = sum(lit) / len(lit)                # pixel indices of the lit pixels over the 5 rows
    oy, ox = [], []
    for c in range(CITY_N):
        lo, hp = lo_tab[c], hp_tab[c]
        dot = 1.75 + 0.75 * (2 * hp - 71.5)       # the city dot, NES x (index convention)
        x = int(math.floor(dot - centroid + 0.5))
        y = lo - 9                      # OAM Y: sprite top line = lo - 8 (NES y = raw y + 8, fit 2026-12-09)
        if lo < 17 or not (0 <= x <= 247):
            oy.append(0xF0)
            ox.append(0)
        else:
            oy.append(y & 0xFF)
            ox.append(x)
    return bytes(oy), bytes(ox), bytes(tile)


def nt_image(cells, tmpl):
    img = bytearray(NT_IMG)
    for r in range(NT_ROWS):
        for c in range(NT_COLS):
            img[(10 + r) * 32 + 4 + c] = cells[r * NT_COLS + c]
    labels = text_rows_template(tmpl)
    for k, row in enumerate(TEXT_ROWS):
        for c in range(TEXT_ROW_CELLS):
            img[row * 32 + 4 + c] = labels[k][c]
    # attributes: tile rows 4-7 (blocks 1-6) stay palette 0 (the text uses the picture's palette; step 4d)
    img[HIT_CELL] = HIT_TILE
    img[HIT_ATTR] = HIT_PAL
    return bytes(img)


def tile_of(text_idx, ch):
    t = text_idx[ch]
    if not t:
        fail("char $%02X has no text tile" % ch)
    return t


def name_tiles(rom, text_idx):
    """27 cities x 13 tile indices (0 = blank), from the Atari copy rule."""
    out = []
    for i in range(CITY_N):
        chars = read_city(rom, i)
        out.append([tile_of(text_idx, ch) if ch else 0 for ch in chars])
    return out


def read_rd_nt0():
    lines = ROAD_INIT.read_text(encoding="ascii").splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith("_rd_nt0::"))
    end = next(i for i, l in enumerate(lines) if l.startswith("_rd_nt1::"))
    out = bytearray()
    for l in lines[start + 1:end]:
        m = re.match(r"\s*\.db\s+(.*)", l)
        if m:
            out += bytes(int(x, 16) for x in m.group(1).split(",") if x.strip())
    if len(out) != 1024:
        fail("rd_nt0 parsed %d bytes, expected 1024" % len(out))
    return bytes(out)


def db_lines(name, data, per=16):
    out = [name + "::"]
    for i in range(0, len(data), per):
        out.append("        .db " + ",".join("0x%02X" % b for b in data[i:i + per]))
    return out


def copy_routines(prefix, label, offset, length):
    """Straight-line page loops: copy length bytes of label+offset to $2007 (the PPU address is set by the caller)."""
    out = []
    for k in range((length + 255) // 256):
        base = offset + 256 * k
        n = min(256, length - 256 * k)
        out.append("%s_%d:" % (prefix, k))
        out.append("        ldx     #0")
        out.append("%s_%dl:" % (prefix, k))
        out.append("        lda     %s+%d,x" % (label, base))
        out.append("        sta     0x2007")
        out.append("        inx")
        if n == 256:
            out.append("        bne     %s_%dl" % (prefix, k))
        else:
            out.append("        cpx     #%d" % n)
            out.append("        bne     %s_%dl" % (prefix, k))
    out.append("        rts")
    return out


def name_split(names):
    """map_nm_off[27]: offset of each city in its table; table a = cities 0-13, b = 14-26 (13 bytes each)."""
    off = []
    a = [b for i in range(NAME_SPLIT) for b in names[i]]
    b = [x for i in range(NAME_SPLIT, CITY_N) for x in names[i]]
    for i in range(CITY_N):
        off.append(13 * i if i < NAME_SPLIT else 13 * (i - NAME_SPLIT))
    if len(a) != 182 or len(b) != 169:
        fail("name tables %d / %d" % (len(a), len(b)))
    return bytes(off), bytes(a), bytes(b)


# ---- Stage 6 step 4g: status line / place line
FONT_ROM = Path(r"F:\Emu\Atari800\roms\altirraos-xl.rom")     # OS font (the same file as nes_map_text_1x.py)
FONT_OFF = 0x2000
STAT_TILES = 64                 # glyph codes 0-63 -> $0000 tiles 142-205 (HIT_TILE 141 is below)
STAT_TILE_FIRST = 142
STAT_STRINGS = 14
STAT_UNREACHABLE = (7,)         # status index 7 is unreachable (docs/STAGE6_MAP_STATUS_MPH.md; hazard/terrain rule)


def stat_tables(rom):
    """Status strings 0-13 from the Atari image (pointer tab_92AD/92BB).  Table a = 0-7 (string 7 blank: unreachable),
    table b = 8-13.  Every code must be below $40 (the glyph is code & $3F, no inverse)."""
    strs = []
    for i in range(STAT_STRINGS):
        p = rom[0x92AD + i] | (rom[0x92BB + i] << 8)
        s = bytes(rom[p:p + 32])
        if len(s) != 32:
            fail("status string %d short" % i)
        if i not in STAT_UNREACHABLE and max(s) > 0x3F:
            fail("status string %d has a code above $3F" % i)
        strs.append(s)
    for i in STAT_UNREACHABLE:
        strs[i] = bytes(32)
    return b"".join(strs[0:8]), b"".join(strs[8:14])


def stat_chr():
    """64 glyph tiles, colour 3 (both planes = the glyph row): the text colour of the ET digits (palette 0, colour 3)."""
    if not FONT_ROM.exists():
        fail("font ROM not found: %s" % FONT_ROM)
    font = FONT_ROM.read_bytes()[FONT_OFF:FONT_OFF + 512]
    out = bytearray()
    for c in range(STAT_TILES):
        rows = font[c * 8:c * 8 + 8]
        out += bytes(rows) + bytes(rows)
    return bytes(out)


def build_all():
    chr0, chr1, cells, pal, tmpl, rom = read_sources()
    text_idx = read_text_tab()
    nt = nt_image(cells, tmpl)
    rd_nt0 = read_rd_nt0()
    names = name_tiles(rom, text_idx)
    off, na, nb = name_split(names)
    dig = bytes(tile_of(text_idx, 0x10 + n) for n in range(10))
    tx_tmpl = bytes(v for row in (4, 6, 7) for v in nt[row * 32 + 4: row * 32 + 4 + 24])
    mk_pat, mk_city = marker_tables()
    mk_hp = hpos_table()
    mk_oy, mk_ox, mk_tile = marker_geometry(mk_city, mk_hp, mk_pat)
    return dict(nt=nt, chr0=chr0, chr1=chr1, pal=pal, rd_nt0=rd_nt0, dig=dig, off=off, na=na, nb=nb,
                tx_tmpl=tx_tmpl, names=names, text_idx=text_idx, rom=rom, tmpl=tmpl, cells=cells,
                mk_pat=mk_pat, mk_city=mk_city, mk_hp=mk_hp, mk_oy=mk_oy, mk_ox=mk_ox, mk_tile=mk_tile)


def build_text():
    d = build_all()
    lines = [
        ";",
        "; map_screen_data.s - GENERATED by tools/nes_map_screen.py (do not edit).  Bank 5 data and copy routines for",
        "; src/nes/mapscreen.s.  map_nt: NT0 image (1024 B).  map_chr0: $0000 tiles 0-140.  map_chr1: $1000 tiles 0-78",
        "; (tile 0 -> index 0, tiles 1-78 -> indices 44-121).  map_txpal, map_tx_tmpl, map_dig, map_nm_*: text.",
        ";",
        "        .module map_screen_data",
        "        .globl  map_nt, map_chr0, map_chr1, map_pal, map_rd_nt0, map_dashpal, map_tx_tmpl, map_dig, map_hit",
        "        .globl  map_nm_off, map_nm_a, map_nm_b, map_mk_pat, map_mk_city, map_mk_oy, map_mk_ox, map_mk_tile",
        "        .globl  cp_mk_0",
        "        .globl  cp_nt_0, cp_chr0_0, cp_c1a_0, cp_c1b_0, cp_rdnt_0, cp_hitbg_0, cp_hitspr_0",
        "        .area   _CODE_6",
    ]
    lines += db_lines("map_mk_pat", d["mk_pat"], 5)
    lines += db_lines("map_mk_city", d["mk_city"], 27)
    lines += db_lines("map_mk_oy", d["mk_oy"], 27)
    lines += db_lines("map_mk_ox", d["mk_ox"], 27)
    lines += db_lines("map_mk_tile", d["mk_tile"], 16)
    lines += db_lines("map_nt", d["nt"])
    lines += db_lines("map_chr0", d["chr0"])
    lines += db_lines("map_chr1", d["chr1"])
    lines += db_lines("map_pal", d["pal"], 4)
    lines += db_lines("map_dashpal", DASH_PAL, 9)
    lines += db_lines("map_hit", HIT_BG + HIT_SPR, 16)
    lines += db_lines("map_rd_nt0", d["rd_nt0"])
    lines += db_lines("map_tx_tmpl", d["tx_tmpl"], 24)
    lines += db_lines("map_dig", d["dig"], 10)
    lines += db_lines("map_nm_off", d["off"], 27)
    lines += db_lines("map_nm_a", d["na"], 13)
    lines += db_lines("map_nm_b", d["nb"], 13)
    lines += ["; ---- copy routines (page loops; the PPU address is set by mapscreen.s first)"]
    lines += copy_routines("cp_nt", "map_nt", 0, NT_IMG)
    lines += copy_routines("cp_chr0", "map_chr0", 0, MAP_0000_TILES * TILE)
    lines += copy_routines("cp_hitbg", "map_hit", 0, 16)                              # BG hit tile -> $0000 index 141
    lines += copy_routines("cp_hitspr", "map_hit", 16, 32)                            # sprite tile 2 + empty 3 -> $1000
    lines += copy_routines("cp_mk", "map_mk_tile", 0, 32)                             # destination marker pair 4/5 -> $1040
    lines += copy_routines("cp_c1a", "map_chr1", 0, TILE)                              # tile 0 (blank) -> index 0
    lines += copy_routines("cp_c1b", "map_chr1", TILE, (MAP_1000_TILES - 1) * TILE)    # tiles 1-78 -> index 44
    lines += copy_routines("cp_rdnt", "map_rd_nt0", 0, 1024)
    lines += copy_routines("cp_stat", "map_stat_chr", 0, STAT_TILES * TILE)           # status glyphs -> $0000 index 142
    # Stage 6 step 4g: status line (row 9) and place line.  Data from the Atari image: the 14 status strings (pointer
    # tab_92AD/92BB), the place template tab_8AC5 (27 B), 'BEHIND ' tab_8AE0 (7 B), the suffix tables tab_9E23/9F23.
    stat_a, stat_b = stat_tables(d["rom"])
    lines += ["; ---- status line (step 4g): strings 0-7 (table a; 7 unreachable = blank) and 8-13 (table b), 32 B each",
              "        .globl  map_stat_a, map_stat_b, map_stat_chr, map_place_tmpl, map_place_beh, map_suf_a, map_suf_b, cp_stat_0",
              "        .area   _CODE_6"]
    lines += db_lines("map_stat_a", stat_a, 32)
    lines += db_lines("map_stat_b", stat_b, 32)
    lines += db_lines("map_stat_chr", stat_chr(), 16)
    lines += db_lines("map_place_tmpl", d["rom"][0x8AC5:0x8AC5 + 27], 27)
    lines += db_lines("map_place_beh", d["rom"][0x8AE0:0x8AE0 + 7], 7)
    lines += db_lines("map_suf_a", d["rom"][0x9E23:0x9E23 + 13], 13)
    lines += db_lines("map_suf_b", d["rom"][0x9F23:0x9F23 + 13], 13)
    # Stage 6 step 4g: tab_40A6 (Atari $40A6-$41A5, 256 B) for avg_mph in bank 5 (flow.s).  Index 0x00-0x59 are the
    # minutes; the place path (routes 1-3) indexes it again with the mapped value, so the whole 256 B are kept.
    lines += ["; ---- bank 5: tab_40A6 (Atari $40A6, index = BCD minute; flow.s avg_mph)",
              "        .globl  _map_tab40",
              "        .area   _CODE_5",
              "_map_tab40::"]
    lines += db_lines("_map_tab40", d["rom"][0x40A6:0x40A6 + 256], 16)[1:]
    # Stage 6 step 4g: field_place_tbd tables (flow.s flow_place), bank 5.  Atari images: the default standings pages
    # $7C-$7F (bytes 19-24 of each record = miles and ET, 10 rows x 6 B per route: map_rec, route r at (r-1) x 60; the
    # Tour reads bytes 22-24), the checkpoint tables (route r at pointer tab_8D17[r]:tab_8D1A[r], 52 B: city and city+25),
    # the speed thresholds tab_7458/7480 (32 each), tab_8C21 (route bases), bcd_double_tab + tab_8C3F (26 B).
    rom = d["rom"]
    rec = bytearray()
    for r in range(1, 5):
        base = (0x7B + r) << 8
        for k in range(10):
            rec += rom[base + 25 * k + 19: base + 25 * k + 25]
    chk = bytearray()
    for r in range(1, 4):
        ptr = (rom[0x8D17 + r] << 8) | rom[0x8D1A + r]
        chk += rom[ptr:ptr + 52]
    lines += ["; ---- bank 5: field_place_tbd tables (step 4g, flow.s flow_place)",
              "        .globl  map_rec, map_chk, map_thr_hi, map_thr_lo, map_tab8c21, map_bcd, map_rbase, map_cbase"]
    lines += db_lines("map_rec", bytes(rec), 24)
    lines += db_lines("map_chk", bytes(chk), 26)
    lines += db_lines("map_thr_hi", rom[0x7458:0x7458 + 32], 16)
    lines += db_lines("map_thr_lo", rom[0x7480:0x7480 + 32], 16)
    lines += db_lines("map_tab8c21", rom[0x8C21:0x8C25], 4)
    lines += db_lines("map_bcd", rom[0x8C26:0x8C26 + 26], 26)
    lines += db_lines("map_rbase", bytes([0, 60, 120, 180]), 4)
    lines += db_lines("map_cbase", bytes([0, 52, 104]), 3)
    # Stage 6 step 4g: the place rows (mapscreen.s txw_place): the record names of route 1 (page $7C, records 0-9, name =
    # bytes 0-16 & $7F, the Atari copy at $85E8), 17 codes each, and the offsets by rank-2.
    lines += ["; ---- bank 6: route 1 record names (step 4g place rows, mapscreen.s tp_cells)",
              "        .globl  map_nme, map_nme_off",
              "        .area   _CODE_6"]
    lines += db_lines("map_nme", name_records(d["rom"]), 17)
    lines += db_lines("map_nme_off", bytes(NAME_LEN * k for k in range(10)), 10)
    return "\n".join(lines) + "\n"


NAME_LEN = 17                       # the record name (Atari bytes 0-16)
PAGE_ROUTE1 = 0x7C00                # standings page of route 1 (LA -> New York), records 25 B apart


def name_records(rom):
    """Route 1 record names, records 0-9 (the rank order of the default standings), codes = byte & $7F."""
    out = bytearray()
    for k in range(10):
        a = PAGE_ROUTE1 + 25 * k
        out += bytes(b & 0x7F for b in rom[a:a + NAME_LEN])
    if max(out) > 0x3F:
        fail("record name code above $3F (the status glyph set is 0-63)")
    return bytes(out)


def parse_out():
    got = {}
    cur = None
    for l in OUT.read_text(encoding="ascii").splitlines():
        if l.endswith("::") and not l.startswith(" "):
            cur = l[:-2]
            got[cur] = bytearray()
        elif cur and l.strip().startswith(".db"):
            got[cur] += bytes(int(x, 16) for x in l.strip()[4:].split(","))
    return got


def check_names_against_dump(d):
    """The name rule against the cl_map RAM dump (TO = city 9 at $0950, FROM = city 14 at $0938): char codes."""
    dump = ROOT / "build" / "state_trace_scratch" / "cl_map_ram.bin"
    if not dump.exists():
        print("SKIP name check (no %s)" % dump.name)
        return 0
    r = dump.read_bytes()
    bad = 0
    for city, base in ((r[0x3D], 0x0950), (r[0x3C], 0x0938)):
        got = [r[base + k] for k in range(NAME_CELLS)]
        want = read_city(d["rom"], city)
        if got != want:
            bad += 1
            print("NAME MISMATCH city %d at $%04X: dump %s rule %s" % (city, base, got, want))
    if not bad:
        print("PASS name rule: cl_map TO (city %d) and FROM (city %d) match the dump bytes" % (r[0x3D], r[0x3C]))
    return bad


def check(expect_text):
    if not OUT.exists():
        fail("%s missing (run gen)" % OUT)
    if OUT.read_text(encoding="ascii") != expect_text:
        fail("%s differs from the sources (regenerate)" % OUT)
    d = build_all()
    if check_names_against_dump(d):
        fail("name rule differs from the dump")
    want = {
        "map_nt": d["nt"],
        "map_chr0": d["chr0"],
        "map_chr1": d["chr1"],
        "map_pal": d["pal"],
        "map_dashpal": DASH_PAL,
        "map_hit": HIT_BG + HIT_SPR,
        "map_rd_nt0": d["rd_nt0"],
        "map_tx_tmpl": d["tx_tmpl"],
        "map_dig": d["dig"],
        "map_nm_off": d["off"],
        "map_nm_a": d["na"],
        "map_nm_b": d["nb"],
        "map_mk_pat": d["mk_pat"],
        "map_mk_city": d["mk_city"],
        "map_mk_oy": d["mk_oy"],
        "map_mk_ox": d["mk_ox"],
        "map_mk_tile": d["mk_tile"],
        "map_nme": name_records(d["rom"]),
        "map_nme_off": bytes(NAME_LEN * k for k in range(10)),
    }
    got = parse_out()
    bad = 0
    for k, v in want.items():
        if bytes(got.get(k, b"")) != v:
            bad += 1
            print("MISMATCH %s: %d vs %d bytes" % (k, len(got.get(k, b"")), len(v)))
    if bad:
        fail("%d tables differ" % bad)
    print("PASS: %s byte-exact (%s)" % (OUT.name, ", ".join("%s %d" % (k, len(v)) for k, v in want.items())))


def main(argv):
    # RETIRED (Stage 6 map scale O7, 2026-12-09): the map data is written by tools/nes_map_screen_2x.py.  This 1.5x
    # generator would overwrite src/nes/gen/map_screen_data.s with the old layout, so it refuses to run.
    print("RETIRED: tools/nes_map_screen.py (1.5x) is replaced by tools/nes_map_screen_2x.py (O7); not run.")
    sys.exit(2)
    mode = argv[1] if len(argv) > 1 else "gen"
    text = build_text()
    if mode == "gen":
        OUT.write_text(text, encoding="ascii", newline="\n")
        print("wrote %s (%d bytes)" % (OUT, len(text)))
    elif mode != "check":
        fail("unknown mode %s" % mode)
    check(text)


if __name__ == "__main__":
    main(sys.argv)

