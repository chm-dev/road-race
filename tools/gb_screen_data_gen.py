#!/usr/bin/env python3
"""Game Boy / Game Boy Color non-gameplay screen data generator (Road Race).

    python -I -B tools/gb_screen_data_gen.py          # write src/gb/gen/screen_data.c/h + build/gb_screens_impl/test_records.h
    python -I -B tools/gb_screen_data_gen.py --check  # verify the generated files are current
    python -I -B tools/gb_screen_data_gen.py --stats  # print the tile/key budget

Implements the design in docs/GB_SCREENS_DESIGN.md (squeezed AltirraOS 8x8 font, 4x8 px at 40 columns x
18 rows) for the map, final standings, name entry and route view screens.  Outputs only new screen_* gen
files (the renderer's gb_render_* files are never touched):

  src/gb/gen/screen_data.h/.c
      * squeezed glyph table (4x8, columns 1,3,5,7 of the AltirraOS XL $2000 font) for the 46 flow
        glyph codes plus ',' and '\'' (48 glyphs; documented character set),
      * static text pair-key tables for every static standings/name-entry/route-view row of all four
        routes, and the sorted per-route/mode key list the runtime turns into tiles (ids 23..),
      * the 128x80 map picture (from shots/map_flash/pic_first_map.bin + the NES 2x1 map colours, the
        same sampling as tools/gb_screens_mockups.py), 108 unique tiles, palette indices 0..3,
      * the accepted day dashboard (assets/gb/dash_frame_day_gbc_tiles.bin/_palid.bin, 68 unique
        (pattern, palette) tiles); the DMG patterns are derived at upload from the GBC patterns with
        per-palette shade maps (checked here against assets/gb/dash_frame_day_dmg_tiles.bin),
      * dynamic map markers: Atari PMG tables tab_9328 (arrow), tab_91B0 (ring), tab_9516 (city
        page) and tab_94AD (city HPOS) mapped to GB OAM/sprite tiles, and the NES mapscreen
        marker colour words (arrow/ring lit+dim, the 128-entry map_cross_tab cycle converted
        from tests/data/palette_map.json NES RGB to RGB555 and nearest DMG shade),
      * GBC RGB555 palette words for the design colours and accepted dashboard palettes.

A static text row is stored as 20 pair keys (uint16): bits 0-5 left glyph, 6-11 right glyph,
bits 12-13 DMG shade (0 on GBC), bit 14 the header rule line.  Key 0 is a blank pair.  The runtime
(and the Python reference) composes the 16-byte tile pattern from two glyph rows: GBC index 1 = fg,
0 = bg; DMG index = foreground shade on background shade 3 (BGP identity).  Tile ids for the
standings screens: 0 blank, 1..3 field ET pairs, 4..19 live player row pairs, 20..22 date field
pairs, 23.. static key list of the shown route/mode.

Data sources: AltirraOS XL font F:\\Emu\\Atari800\\roms\\altirraos-xl.rom ($2000), the Atari load
image via tools/nes_flow_model.py (place template / rank suffixes / default record bytes), the NES
strings of tools/nes_standings_gen.py, shots/map_flash/pic_first_map.bin, shots/map_scale2/B_2x1.png,
assets/gb/dash_frame_day_*.bin and assets/gb/palettes.json; marker positions/patterns via
tools/nes_map_screen.py (Atari tables tab_9328/tab_91B0/tab_9516/tab_94AD), marker colours via
src/nes/gen/map_screen_data.s (map_cross_tab) and tests/data/palette_map.json (NES palette RGB).
Not read: g_stand_records (the only
mutable record row is the live player's, which the runtime composes from g_stand_name/current
values; soft reset reloads the defaults).
"""
from __future__ import annotations

import json
import re
import struct
import sys
from collections import Counter
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import nes_flow_model as fm  # noqa: E402
import nes_map_screen as ns  # noqa: E402
import nes_standings_gen as sg  # noqa: E402
import gb_render_gen as RG  # noqa: E402

_DASH_RENDER_CACHE = None


def dash_render():
    """(assets, build_dashboard, build_dynamic) from the renderer's own generator."""
    global _DASH_RENDER_CACHE
    if _DASH_RENDER_CACHE is None:
        assets = RG.Assets()
        _DASH_RENDER_CACHE = (assets, RG.build_dashboard(assets), RG.build_dynamic(assets))
    return _DASH_RENDER_CACHE

GEN = ROOT / "src" / "gb" / "gen"
FONT_ROM = Path(r"F:\Emu\Atari800\roms\altirraos-xl.rom")
FONT = FONT_ROM.read_bytes()[0x2000:0x2400]

# Design colours (docs/GB_SCREENS_DESIGN.md "Colour"); RGB555 words are emitted for the GBC palettes.
DESIGN = {
    "BG": (0x00, 0x10, 0x60),
    "TEXT": (0x90, 0xA0, 0xF8),
    "DIM": (0xA8, 0xA0, 0xA8),
    "YELLOW": (0xC8, 0xD0, 0x50),
    "RED": (0xF8, 0xA8, 0xB8),
    "GREEN": (0x00, 0x80, 0x60),
    "SKY": (0x48, 0x60, 0xD8),
    "WHITE": (0xC8, 0xC0, 0xD0),
    "MAP_SEA": (0x00, 0x28, 0x88),
    "MAP_LAND": (0x38, 0x88, 0x00),
    "MAP_LINE": (0x00, 0x18, 0x60),
    "MAP_X": (0xF8, 0xF8, 0xF8),
    "MAP_X2": (0xF8, 0xC0, 0xE8),
    "MAP_ROAD": (0x50, 0x50, 0x50),
}
COL_TEXT, COL_WHITE, COL_DIM, COL_YELLOW, COL_SKY, COL_RED, COL_GREEN = range(7)
COL_NAME = {"text": COL_TEXT, "white": COL_WHITE, "dim": COL_DIM, "yellow": COL_YELLOW,
            "sky": COL_SKY, "red": COL_RED, "green": COL_GREEN}
# DMG shade of each design colour (docs/GB_SCREENS_DESIGN.md "Colour").
SHADE = {COL_TEXT: 0, COL_WHITE: 0, COL_DIM: 1, COL_YELLOW: 0, COL_SKY: 1, COL_RED: 0, COL_GREEN: 2,
         255: 3}
SHADES_RGB = [(155, 188, 15), (139, 172, 15), (48, 98, 48), (15, 56, 15)]

# --------------------------------------------------------------------------- map marker sources
# Atari map-screen PMG tables (tools/nes_map_screen.py reads the disassembly/ROM): destination
# arrow pattern tab_9328, start-ring pattern tab_91B0, city HPOS tab_94AD and player page tab_9516.
# The two NES marker colours are mapscreen.s _sys_time phases; the visited-cross cycle is the NES
# map_cross_tab (src/nes/gen/map_screen_data.s, generated from the Atari _rd_a2n hue table).
MARKER_ARROW, MARKER_LO = ns.marker_tables()
MARKER_HP = ns.hpos_table()
MARKER_RING = bytes((0x1C, 0x22, 0x41, 0x41, 0x41, 0x22, 0x1C))     # tab_91B0
assert bytes(MARKER_ARROW) == bytes((0x0F, 0x07, 0x07, 0x0D, 0x18)) and len(MARKER_HP) == 27 \
    and len(MARKER_LO) == 27


def _load_nes_cross_table():
    lines = (ROOT / "src" / "nes" / "gen" / "map_screen_data.s").read_text(encoding="ascii").splitlines()
    i = next(k for k, line in enumerate(lines) if line.startswith("map_cross_tab::"))
    vals = []
    for line in lines[i + 1:]:
        m = re.match(r"\s*\.db\s+(.*)", line)
        if m:
            vals.extend(int(tok.strip(), 16) for tok in m.group(1).split(",") if tok.strip())
        elif line.strip() and not line.strip().startswith(";"):
            break
    assert len(vals) == 128, len(vals)
    return vals


NES_CROSS_TABLE = _load_nes_cross_table()
_nes_doc = json.loads((ROOT / "tests" / "data" / "palette_map.json").read_text())
NES_PALETTE_RGB = [tuple(int(s[j:j + 2], 16) for j in (0, 2, 4)) for s in _nes_doc["nes_palette"]["rgb"]]
assert len(NES_PALETTE_RGB) == 64


def rgb555_word(c):
    r, g, b = c
    return (r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10)


def nes_marker_rgb(idx):
    return rgb555_word(NES_PALETTE_RGB[idx & 0x3F])


def nes_marker_shade(idx):
    c = NES_PALETTE_RGB[idx & 0x3F]
    return min(range(4), key=lambda i: sum((c[k] - SHADES_RGB[i][k]) ** 2 for k in range(3)))


def marker_dest_row(py):
    """GB picture row showing Atari source row py (nearest-row squeeze, exact inverse if sampled)."""
    for dy in range(80):
        if min(88, (dy * 89) // 80) == py:
            return dy
    return min(79, (py * 80 + 44) // 89)


def marker_tables():
    """OAM X/Y (already +8/+16) for arrow/ring/cross, 27 cities; 0/0 = hidden/invalid."""
    tabs = {name: [] for name in ("arrow_x", "arrow_y", "ring_x", "ring_y", "cross_x", "cross_y")}
    for c in range(27):
        px = MARKER_HP[c] - 56
        py = MARKER_LO[c] - 90
        if 0 <= px < 128 and 0 <= py < 89:
            dy = marker_dest_row(py)
            # screen left = 16 + picture px + Atari relative player offset; OAM X/Y = screen + 8/16
            vals = (MARKER_HP[c] - 40, 49 + dy,      # arrow: left px-8, top dy+1 (Atari py+1)
                    MARKER_HP[c] - 36, 45 + dy,      # ring:  left px-4, top dy-3 (Atari py-3)
                    MARKER_HP[c] - 33, 47 + dy)      # cross: left px-1, top dy-1 (Atari py-1)
        else:
            vals = (0, 0, 0, 0, 0, 0)
        for name, v in zip(tabs, vals):
            tabs[name].append(v & 0xFF)
    return tabs


def marker_tile_data():
    """Three 8x16 GB sprite tiles in the fixed 222..227 slots: arrow (1), ring (2), cross (3)."""
    rows = {
        1: list(MARKER_ARROW) + [0, 0, 0],
        2: list(MARKER_RING) + [0],
        3: [0x40, 0xE0, 0x40, 0, 0, 0, 0, 0],
    }
    out = []
    for colour in (1, 2, 3):
        for y in range(8):
            r = rows[colour][y] if y < len(rows[colour]) else 0
            out += [r if (colour & 1) else 0, r if (colour & 2) else 0]
        out += [0] * 16            # bottom 8x8 tile of the 8x16 object
    assert len(out) == 96, len(out)
    return out

CHARS = sg.CHARS + ",'"                     # 46 flow glyphs + comma and apostrophe (48)
GLYPH = {ch: i for i, ch in enumerate(CHARS)}
assert len(CHARS) == 48
SCREEN_BANK = 2                              # ROM bank of screen_data.c (base tables, #pragma bank literal)
SCREEN_PAT_BANK = 7                          # ROM bank of screen_pat.c (precomposed static text tile patterns)
SCREEN_DASH_BANK = 8                         # ROM bank of screen_dash_data.c + src/gb/screen_dash.c (16-bank dual ROM)

# Name-entry glyph codes used for the date placeholders are m (44) / d (45) in the flow; the GB design
# previews show the date row as "DATE  MM/DD", so the screen displays them as upper-case M / D.
DATE_PLACEHOLDER_DISPLAY = {44: GLYPH["M"], 45: GLYPH["D"]}

# --------------------------------------------------------------------------- fonts
def squeezed_glyph(ch: str) -> list[int]:
    i = CHARS.find(ch)
    if i < 0:
        i = CHARS.find("?")
    o = ord(CHARS[i])
    c = o - 0x20 if o < 0x60 else o
    rows = FONT[c * 8:c * 8 + 8]
    out = []
    for r in rows:
        v = 0
        for k, col in enumerate((1, 3, 5, 7)):      # nearest columns, leftmost = bit 7
            if r & (0x80 >> col):
                v |= 0x80 >> k
        out.append(v)
    return out


GLYPHS = [squeezed_glyph(ch) for ch in CHARS]


def ascii_to_glyph_table() -> list[int]:
    t = [0] * 128
    for c in range(0x20, 0x7F):
        ch = chr(c)
        t[c] = GLYPH.get(ch, 0)
    return t


def internal_to_glyph_table() -> list[int]:
    """Atari internal codes used by the flow (names, status texts): b < $40 -> b + $20, else b."""
    t = [0] * 128
    a2g = ascii_to_glyph_table()
    for b in range(128):
        c = b + 0x20 if b < 0x40 else b
        t[b] = a2g[c] if c < 128 else 0
    return t


# --------------------------------------------------------------------------- pair keys / tiles
def pair_key(a: str, b: str, colour: int = COL_TEXT, rule: bool = False, cgb: bool = True) -> int:
    """(glyph pair, shade, rule) key; 0 = blank pair (both spaces, no rule)."""
    if a == " " and b == " " and not rule:
        return 0
    k = (GLYPH[a] << 6) | GLYPH[b]
    if not cgb:
        k |= SHADE[colour] << 12
    if rule:
        k |= 1 << 14
    return k


def key_cells(k: int):
    return ((k >> 6) & 0x3F, k & 0x3F)


def key_tile(k: int, cgb: bool) -> bytes:
    """16-byte row-interleaved GB 2bpp tile for a static pair key."""
    if k == 0:
        if cgb:
            return bytes(16)
        return bytes([0xFF, 0xFF] * 8)
    ga, gb = key_cells(k)
    rule = bool(k & (1 << 14))
    sh = 0 if cgb else ((k >> 12) & 3)
    out = bytearray()
    for y in range(8):
        ra, rb = GLYPHS[ga][y], GLYPHS[gb][y]
        lo = hi = 0
        if cgb:
            lo = (ra & 0xF0) | ((rb & 0xF0) >> 4)
            hi = 0
            if rule and y == 7:
                lo = 0xFF
                hi = 0x00
        else:
            def enc(r):
                l = h = 0
                for x in range(4):
                    v = sh if (r >> (7 - x)) & 1 else 3
                    l |= (v & 1) << (7 - x)
                    h |= ((v >> 1) & 1) << (7 - x)
                return l, h
            lo, hi = enc(ra)
            l2, h2 = enc(rb)
            lo |= l2 >> 4
            hi |= h2 >> 4
            if rule and y == 7:
                # the header rule line is DIM (shade 1)
                lo = 0xFF
                hi = 0x00
        out += bytes((lo, hi))
    return bytes(out)


def cells_of(text: str, col: int | None = None) -> list[str]:
    if col is None:
        col = max(0, (40 - len(text)) // 2)
    c = [" "] * 40
    for i, ch in enumerate(text):
        c[col + i] = ch
    return c


# --------------------------------------------------------------------------- static rows
ROUTES = list(sg.ROUTE_NAMES)
T = sg.TEXTS
TITLE = T["title"]
FIELD_LABEL = T["field"]
FIELDQ = T["fieldq"]
DATE_LABEL = T["date"]
REC_STR = []                                   # [route][row] 32-char strings
image = fm.load_image()


def bcd2(v: int) -> int:
    return (v >> 4) * 10 + (v & 0x0F)


def default_record_strings():
    recs = sg.records(image)
    out = []
    for r in range(4):
        rows = []
        for rec in recs[r]:
            name = "".join(CHARS[c] for c in rec[:17])
            figb, etb = rec[17:20], rec[20:23]
            fig = str(bcd2(figb[1]) * 100 + bcd2(figb[2]))
            et = f"{bcd2(etb[0]) * 100 + bcd2(etb[1]):03d}:{bcd2(etb[2]):02d}"
            line = f"{0:2d} {name:<17s} {fig:>4s} {et:>6s}"
            assert len(line) == 32
            rows.append(line)
        out.append(rows)
    return out


REC_STR = default_record_strings()

PROMPTS = [("hint1", T["hint1"], COL_TEXT), ("hint2", T["hint2"], COL_TEXT),
           ("con1", T["con1"], COL_SKY), ("con2", T["con2"], COL_TEXT),
           ("any", T["any"], COL_DIM), ("race1", T["race1"], COL_YELLOW),
           ("race2", T["race2"], COL_TEXT)]

HEADER = {1: " " * 3 + T["name"] + " " * 13 + T["mph"].rjust(4) + " " + T["time"].rjust(6),
          4: " " * 3 + T["name"] + " " * 13 + T["miles"].rjust(4) + " " + T["time"].rjust(6)}


def header_for(route: int) -> str:
    return HEADER[1] if route != 4 else HEADER[4]


def field_label_cells() -> list[str]:
    # The 29-char field line is "FIELD 0    YOUR TIME - " + ET(6); its centre is column 5, so the
    # label sits at columns 5..27 and ET at 28..33 (fixed pairs 14..16).
    c = [" "] * 40
    for i, ch in enumerate(FIELD_LABEL):
        c[5 + i] = ch
    return c


def fieldq_cells() -> list[str]:
    return cells_of(FIELDQ)


def date_label_cells() -> list[str]:
    c = [" "] * 40
    for i, ch in enumerate(DATE_LABEL):
        c[14 + i] = ch
    return c


# shared slots: key rows (mode independent keys; GBC/DMG modes build separate key sets)
SHARED = ["TITLE", "FIELD_LABEL", "FIELDQ", "DATE_LABEL", "HINT1", "HINT2", "CON1", "CON2", "ANY",
          "RACE1", "RACE2", "RANKS"]
RANK_PAIR_CHARS = " 1 2 3 4 5 6 7 8 910"      # pair p holds the rank p+1 pair (" 1".." 9", "10")
# per-mode shared row contents: (cells, colour, rule, allowed pairs or None)
SHARED_CONTENT = {
    "TITLE": (cells_of(TITLE), COL_WHITE, False, None),
    "FIELD_LABEL": (field_label_cells(), COL_TEXT, False, range(2, 14)),
    "FIELDQ": (fieldq_cells(), COL_TEXT, False, None),
    "DATE_LABEL": (date_label_cells(), COL_DIM, False, (7, 8)),
    "HINT1": (cells_of(T["hint1"]), COL_TEXT, False, None),
    "HINT2": (cells_of(T["hint2"]), COL_TEXT, False, None),
    "CON1": (cells_of(T["con1"]), COL_SKY, False, None),
    "CON2": (cells_of(T["con2"]), COL_TEXT, False, None),
    "ANY": (cells_of(T["any"]), COL_DIM, False, None),
    "RACE1": (cells_of(T["race1"]), COL_YELLOW, False, None),
    "RACE2": (cells_of(T["race2"]), COL_TEXT, False, None),
    # dynamic record-row rank pair: pair p = the two rank characters of rank p+1 (1..9, 10)
    "RANKS": (list(RANK_PAIR_CHARS) + [" "] * 20, COL_TEXT, False, range(10)),
}
SHARED_PAL = {"TITLE": 1, "FIELD_LABEL": 0, "FIELDQ": 0, "DATE_LABEL": 2, "HINT1": 0, "HINT2": 0,
              "CON1": 4, "CON2": 0, "ANY": 2, "RACE1": 3, "RACE2": 0, "RANKS": 0}
# route slots: ROUTE, HEADER, REC0..REC9
ROUTE_SLOTS = ["ROUTE", "HEADER"] + ["REC%d" % i for i in range(10)]
ROUTE_PAL = {"ROUTE": 4, "HEADER": 2}


def static_row_keys(route: int, mode: int) -> dict[str, list[int]]:
    """Key rows for every static slot of one route and mode (0 = GBC, 1 = DMG)."""
    cgb = mode == 0
    out = {}
    for name in SHARED:
        cells, colour, rule, allowed = SHARED_CONTENT[name]
        row = []
        for p in range(20):
            if allowed is not None and p not in allowed:
                row.append(0)
            else:
                row.append(pair_key(cells[2 * p], cells[2 * p + 1], colour, rule, cgb))
        out[name] = row
    # route name
    cells = cells_of(ROUTES[route - 1])
    out["ROUTE"] = [pair_key(cells[2 * p], cells[2 * p + 1], COL_SKY, False, cgb) for p in range(20)]
    # header with the full-width rule line: every pair carries the rule bit
    cells = cells_of(header_for(route), 0)
    out["HEADER"] = [pair_key(cells[2 * p], cells[2 * p + 1], COL_DIM, True, cgb) for p in range(20)]
    # default record rows (all ten)
    for i in range(10):
        cells = list(REC_STR[route - 1][i].ljust(40))
        row = [pair_key(cells[2 * p], cells[2 * p + 1], COL_TEXT, False, cgb) for p in range(20)]
        row[0] = 0                              # rank pair 0 is dynamic (the displayed row's rank)
        out["REC%d" % i] = row
    return out


def build():
    """Compute every data table.  Returns a dict used by main() and by tools/gb_host_screens.py."""
    data: dict = {}
    data["glyphs"] = GLYPHS
    data["ascii_to_glyph"] = ascii_to_glyph_table()
    data["internal_to_glyph"] = internal_to_glyph_table()
    data["shared_keys"] = {}       # [mode][slot][pair]
    data["route_keys"] = {}        # [route][mode][slot][pair]
    data["stat_keys"] = {}         # [route][mode] -> sorted unique keys
    data["stat_count"] = {}
    for mode in (0, 1):
        rowsk = {}
        for route in range(1, 5):
            rows = static_row_keys(route, mode)
            if mode == 0:
                data["route_keys"].setdefault(route, {})[mode] = rows
            else:
                data["route_keys"].setdefault(route, {})[mode] = rows
            keys = set()
            for slot, row in rows.items():
                if slot in SHARED:
                    if mode == 0:
                        data["shared_keys"].setdefault(mode, {})[slot] = row
                    keys |= {k for k in row if k}
                elif slot in ROUTE_SLOTS:
                    keys |= {k for k in row if k}
                else:
                    raise SystemExit("unknown slot " + slot)
            data["stat_keys"].setdefault(route, {})[mode] = sorted(keys)
            data["stat_count"].setdefault(route, {})[mode] = len(keys)
    # copy shared keys for both modes (route_keys rows include them too)
    for mode in (0, 1):
        first = data["route_keys"][1][mode]
        data["shared_keys"][mode] = [first[name] for name in SHARED]
    # sanity: every slot's keys are in the route's key list
    for route in range(1, 5):
        for mode in (0, 1):
            kmap = set(data["stat_keys"][route][mode])
            for slot, row in data["route_keys"][route][mode].items():
                for k in row:
                    if k and k not in kmap:
                        raise SystemExit(f"key {k:#x} missing from route {route} mode {mode}")
    data["max_static"] = max(data["stat_count"][r][m] for r in range(1, 5) for m in (0, 1))
    assert data["max_static"] + 23 <= 256, data["max_static"]
    # ---- row maps (1-based local static tile index, 0 = blank) instead of runtime key lookup ----
    data["shared_rows"] = {}
    data["route_rows"] = {}
    for route in range(1, 5):
        for mode in (0, 1):
            keys = data["stat_keys"][route][mode]
            kidx = {k: i + 1 for i, k in enumerate(keys)}
            sr = {}
            for si, name in enumerate(SHARED):
                sr[name] = [kidx.get(k, 0) if k else 0 for k in data["shared_keys"][mode][si]]
            rr = {}
            for name in ROUTE_SLOTS:
                rr[name] = [kidx.get(k, 0) if k else 0 for k in data["route_keys"][route][mode][name]]
            data["shared_rows"].setdefault(route, {})[mode] = sr
            data["route_rows"].setdefault(route, {})[mode] = rr
    # ---- precomposed static tile patterns: per-mode deduplicated union + per-route load table ----
    data["stat_load"] = {}
    for mode, cgb in ((0, True), (1, False)):
        union = {}
        pats = []
        load = {}
        for route in range(1, 5):
            arr = []
            for k in data["stat_keys"][route][mode]:
                b = key_tile(k, cgb)
                if b not in union:
                    union[b] = len(pats)
                    pats.append(b)
                arr.append(union[b])
            load[route] = arr
        data["stat_load"][mode] = load
        mname = "gbc" if cgb else "dmg"
        data["stat_pat_" + mname] = [b for pat in pats for b in pat]
        data["pat_" + mname + "_n"] = len(pats)
    # ---- palette attrs / GBC palette words ----
    data["shared_pal"] = [SHARED_PAL[n] for n in SHARED]
    data["route_pal"] = [ROUTE_PAL.get(n, 0) for n in ROUTE_SLOTS]

    def rgb555(c):
        r, g, b = c
        return (r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10)
    bg = rgb555(DESIGN["BG"])
    stand = [[bg, rgb555(DESIGN[n]), 0, 0] for n in ("TEXT", "WHITE", "DIM", "YELLOW", "SKY")]
    stand.append([bg, rgb555(DESIGN["DIM"]), rgb555(DESIGN["YELLOW"]), 0])
    data["pal_stand"] = stand
    pal_doc = json.loads((ROOT / "assets" / "gb" / "palettes.json").read_text())
    day_pals = {p["name"]: [tuple(int(v) for v in c) for c in p["rgb555"]] for p in pal_doc["gbc"]["day"]}
    dash_names = ["dash/text", "dash/yellow", "dash/red", "road"]
    data["pal_map"] = [
        [bg, rgb555(DESIGN["TEXT"]), 0, 0],
        [bg, rgb555(DESIGN["YELLOW"]), 0, 0],
        [rgb555(DESIGN["MAP_SEA"]), rgb555(DESIGN["MAP_LAND"]), rgb555(DESIGN["MAP_X"]),
         rgb555(DESIGN["MAP_ROAD"])],
    ] + [[rgb555(c) for c in day_pals[n]] for n in dash_names]
    data["dash_names"] = dash_names

    # ---- map picture (same sampling as tools/gb_screens_mockups.py) ----
    pic = (ROOT / "shots" / "map_flash" / "pic_first_map.bin").read_bytes()
    nes = Image.open(ROOT / "shots" / "map_scale2" / "B_2x1.png").convert("RGB")
    npx = nes.load()
    colmap = {(0, 42, 136): "SEA", (56, 135, 0): "LAND", (255, 254, 255): "X",
              (254, 196, 234): "X2", (79, 79, 79): "ROAD"}
    NES_RGB = {v: k for k, v in colmap.items()}
    PIDX = {"SEA": 0, "LAND": 1, "X": 2, "ROAD": 3, "X2": 2}   # 4-colour map palette index
    pixels = []                                   # 80 rows x 128 palette indices
    for py in range(80):
        sy = min(88, (py * 89) // 80)
        row = []
        for px in range(128):
            i = sy * 128 + px
            idx = (pic[i // 4] >> (6 - 2 * (i & 3))) & 3
            c = npx[2 * px, 82 + sy]
            if idx == 0:
                name = "SEA"
            elif idx == 3:
                name = "LAND"
            else:
                if c not in colmap:
                    name = min(colmap, key=lambda k: sum((k[j] - c[j]) ** 2 for j in range(3)))
                    name = colmap[name]
                else:
                    name = colmap[c]
                if name not in ("X", "ROAD"):
                    name = "X" if name == "X2" else name
                    assert False, (px, py, c, name)
            row.append(PIDX[name])
        pixels.append(row)
    data["map_pixels"] = pixels
    # The NES 2x1 picture used for the colours has the cl_map visited crosses (LA and Albuquerque)
    # baked in ROAD grey.  Mask them to the ordinary white cross; the runtime draws visited-city
    # crosses as dynamic sprites (any route/leg then shows the correct visited/from/to markers).
    # Tools keep the unmasked cells so the accepted static mockup can still be previewed exactly.
    mask_cells = []
    for c in range(25):
        px = MARKER_HP[c] - 56
        py = MARKER_LO[c] - 90
        if not (0 <= px < 128 and 0 <= py < 89):
            continue
        for sx, sy in ((px, py - 1), (px - 1, py), (px, py), (px + 1, py), (px, py + 1)):
            if not (0 <= sx < 128 and 0 <= sy < 89):
                continue
            for dy in range(80):
                if min(88, (dy * 89) // 80) == sy:
                    old = pixels[dy][sx]
                    assert old in (2, 3), (c, sx, sy, dy, old)
                    if old == 3:
                        pixels[dy][sx] = 2
                        mask_cells.append([sx, dy, old, 2])
    data["map_mask_cells"] = mask_cells
    # dedupe 8x8 tiles, row-major
    tile_ids = {}
    tiles = []
    ids = []
    for ty in range(10):
        for tx in range(16):
            pat = tuple(tuple(pixels[ty * 8 + y][tx * 8 + x] for x in range(8)) for y in range(8))
            if pat not in tile_ids:
                tile_ids[pat] = len(tiles)
                tiles.append(pat)
            ids.append(tile_ids[pat])
    assert len(tiles) == 108, len(tiles)
    data["map_tiles_idx"] = tiles
    data["map_ids"] = ids
    data["map_shade"] = [2, 1, 0, 3]              # sea, land, X, road -> DMG shades

    # ---- dynamic map markers (Atari PMG positions/patterns, NES marker colours) ----
    # GB OAM slots: visited-city crosses 0..24, destination arrow 25, start ring 26 (the GB has 40
    # entries; the NES 33..57/60/62 slots are not available).  The marker
    # tiles occupy the otherwise unused GB tile slots 222..227 as three 8x16 objects (top tile
    # 222/224/226).  GBC uses VRAM bank 0 (attr bit 3 = 0); both machines use OAM attr 0
    # (GBC OBJ palette 0, DMG OBP0).  A hidden entry is all zero (OAM Y=0, above the screen).
    data["marker_tables"] = marker_tables()
    data["marker_tiles"] = marker_tile_data()
    data["marker_arrow_lit_rgb"] = nes_marker_rgb(0x28)      # NES mapscreen.s MAP_ARROW_LIT
    data["marker_arrow_dim_rgb"] = nes_marker_rgb(0x08)      # MAP_ARROW_DIM
    data["marker_ring_lit_rgb"] = nes_marker_rgb(0x35)       # MAP_RING_LIT
    data["marker_ring_dim_rgb"] = nes_marker_rgb(0x07)       # MAP_RING_DIM
    data["marker_arrow_lit_dmg"] = nes_marker_shade(0x28)
    data["marker_arrow_dim_dmg"] = nes_marker_shade(0x08)
    data["marker_ring_lit_dmg"] = nes_marker_shade(0x35)
    data["marker_ring_dim_dmg"] = nes_marker_shade(0x07)
    data["marker_cross_rgb"] = [nes_marker_rgb(v) for v in NES_CROSS_TABLE]
    data["marker_cross_dmg"] = [nes_marker_shade(v) for v in NES_CROSS_TABLE]

    # ---- live map dashboard (same data model/composition as the renderer dashboard queue) ----
    # The renderer's own generator supplies the accepted day/night base cells, the 39 variable
    # records, the 1,355 value->pattern entries and the 3 multi-variable mask sets.  The screen
    # generator deduplicates the GBC tile+palette keys into one banked table (base + variants),
    # stores value->slot lookups instead of raw pattern ids, and derives DMG tiles at runtime from
    # the GBC tile and per-palette shade maps (validated here against the renderer's DMG patterns).
    dash_assets, rdash, rdyn = dash_render()
    dash_shade = [[3, 1, 2, 0], [3, 1, 0, 0], [3, 1, 0, 0]]

    def dmg_from_gbc(tile, pal):
        sm = dash_shade[pal]
        out = bytearray()
        for y in range(8):
            lo = tile[y * 2]
            hi = tile[y * 2 + 1]
            olo = ohi = 0
            for x in range(8):
                v = ((lo >> (7 - x)) & 1) | (((hi >> (7 - x)) & 1) << 1)
                sh = sm[v]
                olo = (olo << 1) | (sh & 1)
                ohi = (ohi << 1) | ((sh >> 1) & 1)
            out += bytes((olo, ohi))
        return bytes(out)

    for ti in (0, 1):
        for cell in range(80):
            t = rdash["base_tiles"]["gbc"][ti][cell * 16:(cell + 1) * 16]
            p = rdash["base_pal"][ti][cell]
            assert dmg_from_gbc(t, p) == rdash["base_tiles"]["dmg"][ti][cell * 16:(cell + 1) * 16], \
                ("dashboard base DMG derivation", ti, cell)
    for pid in range(len(rdyn["gbc_pal"])):
        t = rdyn["gbc_tiles"][pid * 16:(pid + 1) * 16]
        assert dmg_from_gbc(t, rdyn["gbc_pal"][pid]) == rdyn["dmg_tiles"][pid * 16:(pid + 1) * 16], \
            ("dashboard variant DMG derivation", pid)

    slot_keys = []
    key_to_slot = {}

    def dash_slot(tile, pal):
        key = (tile, pal)
        slot = key_to_slot.get(key)
        if slot is None:
            slot = len(slot_keys)
            key_to_slot[key] = slot
            slot_keys.append(key)
        return slot

    base_slot = [[0] * 80, [0] * 80]
    for ti in (0, 1):
        for cell in range(80):
            t = rdash["base_tiles"]["gbc"][ti][cell * 16:(cell + 1) * 16]
            base_slot[ti][cell] = dash_slot(t, rdash["base_pal"][ti][cell])
    used_pids = sorted(set(rdyn["pats"]))
    pid_slot = {}
    for pid in used_pids:
        t = rdyn["gbc_tiles"][pid * 16:(pid + 1) * 16]
        pid_slot[pid] = dash_slot(t, rdyn["gbc_pal"][pid])
    assert len(slot_keys) == 554, len(slot_keys)
    data["dash_slot_count"] = len(slot_keys)
    data["dash_tile_bytes"] = [b for (tile, _pal) in slot_keys for b in tile]
    data["dash_slot_pal"] = [pal for (_tile, pal) in slot_keys]
    data["dash_base_slot"] = base_slot[0] + base_slot[1]
    data["dash_shade"] = [v for row in dash_shade for v in row]

    recs = rdyn["recs"]
    assert len(recs) == 39 and len(rdyn["pats"]) == 1355
    rec_start = []
    ri = 0
    for cell in range(80):
        rec_start.append(ri)
        while ri < len(recs) and recs[ri]["cell"] == cell:
            ri += 1
    rec_start.append(ri)
    assert ri == len(recs)
    data["dash_rec_start"] = rec_start
    rec_cell, rec_var, rec_count, rec_pats_off, rec_mask_off = [], [], [], [], []
    my_pats = []
    for r in recs:
        rec_cell.append(r["cell"])
        rec_var.append(r["var"])
        rec_count.append(r["count"])
        rec_pats_off.append(len(my_pats))
        rec_mask_off.append(r["mask_off"])
        pids = rdyn["pats"][r["pats_off"]:r["pats_off"] + r["count"]]
        my_pats.extend(pid_slot[p] for p in pids)
    assert len(my_pats) == 1355
    data["dash_rec_cell"] = rec_cell
    data["dash_rec_var"] = rec_var
    data["dash_rec_count"] = rec_count
    data["dash_rec_pats_off"] = rec_pats_off
    data["dash_rec_mask_off"] = rec_mask_off
    data["dash_pats"] = my_pats
    data["dash_masks"] = list(rdyn["masks"])
    multi_ok = [0] * 80
    for cell in range(80):
        if rec_start[cell + 1] - rec_start[cell] > 1:
            flags = 0
            for ti in (0, 1):
                if rdash["base_pid"][ti][cell] != 0xFFFF:
                    flags |= 1 << ti
            multi_ok[cell] = flags
    data["dash_multi_ok"] = multi_ok

    # ---- DMG map picture tile patterns (precomputed, copied on target) ----
    map_dmg = []
    for pat in data["map_tiles_idx"]:
        out = bytearray()
        for y in range(8):
            lo = hi = 0
            for x in range(8):
                sh = data["map_shade"][pat[y][x]]
                lo = (lo << 1) | (sh & 1)
                hi = (hi << 1) | ((sh >> 1) & 1)
            out += bytes((lo, hi))
        map_dmg.extend(out)
    data["map_tiles_dmg"] = map_dmg

    # ---- small text tables ----
    data["place_a"] = [GLYPH[c] for c in "YOU ARE NOW IN "]
    data["place_b"] = [GLYPH[c] for c in " PLACE"]
    suf_a = image[0x9E23:0x9E23 + 13]
    suf_b = image[0x9F23:0x9F23 + 13]
    suffix = []
    for r in range(12):
        chars = []
        for b in (suf_a[r], suf_b[r]) if r < len(suf_a) else (0, 0):
            if b == 0:
                chars.append(" ")
            else:
                c = b + 0x20 if b < 0x40 else b
                chars.append(chr(c))
        suffix.append([GLYPH.get(ch, 0) for ch in chars])
    data["rank_suffix"] = suffix
    data["et_prefix"] = [GLYPH[c] for c in "ET "]
    data["mph_infix"] = [GLYPH[c] for c in "  MPH "]
    data["from_prefix"] = [GLYPH[c] for c in "FROM: "]
    data["to_prefix"] = [GLYPH[c] for c in "TO:   "]
    # fast DMG pair composition: 4-pixel glyph nibble -> lo/hi byte (bits 7..4) for each shade
    slo, shi = [], []
    for s in range(3):
        rl, rh = [], []
        for n in range(16):
            lo = hi = 0
            for x in range(4):
                v = s if ((n >> (3 - x)) & 1) else 3
                lo |= (v & 1) << (7 - x)
                hi |= ((v >> 1) & 1) << (7 - x)
            rl.append(lo)
            rh.append(hi)
        slo.append(rl)
        shi.append(rh)
    data["shade_lo"] = [v for row in slo for v in row]
    data["shade_hi"] = [v for row in shi for v in row]
    data["tile_layout"] = {"pic0": 1, "pic_n": len(data["map_tiles_idx"]), "dash0": 1 + len(data["map_tiles_idx"]),
                           "dash_n": 80, "text0": 1 + len(data["map_tiles_idx"]) + 80, "text_n": 45,
                           "marker0": 234, "dash_pal0": 3}
    return data


# --------------------------------------------------------------------------- C emission
def emit_u8(name, vals, per=16):
    lines = [f"const uint8_t {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), per):
        lines.append("    " + ", ".join("0x%02X" % (int(v) & 0xFF) for v in vals[i:i + per]) + ",")
    lines.append("};")
    return lines


def emit_u16(name, vals, per=12):
    lines = [f"const uint16_t {name}[{len(vals)}] = {{"]
    for i in range(0, len(vals), per):
        lines.append("    " + ", ".join("0x%04X" % (int(v) & 0xFFFF) for v in vals[i:i + per]) + ",")
    lines.append("};")
    return lines


def write_header(d, path):
    L = []
    A = L.append
    A("/* generated by tools/gb_screen_data_gen.py -- do not edit */")
    A("#ifndef GB_SCREEN_DATA_H")
    A("#define GB_SCREEN_DATA_H")
    A("#include <stdint.h>")
    A("")
    A("#ifndef GB_SCREEN_BANK")
    A("#define GB_SCREEN_BANK %d" % SCREEN_BANK)
    A("#endif")
    A("#ifndef GB_SCREEN_PAT_BANK")
    A("#define GB_SCREEN_PAT_BANK %d" % SCREEN_PAT_BANK)
    A("#endif")
    A("")
    A("#define GB_SCR_NGLYPHS 48")
    A("/* glyph set: the 46 flow name-entry/record glyphs (space, A-Z, 0-9, . - : / ! ? = m d) plus , and ' */")
    A('#define GB_SCR_CHARS " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:/!?=md,\'"')
    A("")
    A("/* design colours (docs/GB_SCREENS_DESIGN.md) */")
    for i, n in enumerate(("TEXT", "WHITE", "DIM", "YELLOW", "SKY", "RED", "GREEN")):
        A(f"#define GB_SCR_COL_{n} {i}u")
    A("/* GBC BG palette slots: standings/name entry/route view */")
    for i, n in enumerate(("TEXT", "WHITE", "DIM", "YELLOW", "SKY", "CURSOR_DIM")):
        A(f"#define GB_SCR_PAL_{n} {i}u")
    A("/* GBC BG palette slots: map screen */")
    for i, n in enumerate(("TEXT", "YELLOW", "PICTURE", "DASH_TEXT", "DASH_YELLOW", "DASH_RED", "DASH_ROAD")):
        A(f"#define GB_SCR_MAP_PAL_{n} {i}u")
    A("")
    A("/* tile ids: map screen */")
    A("#define GB_SCR_T_BLANK 0u")
    A(f"#define GB_SCR_MAP_PIC_N {len(d['map_tiles_idx'])}u")
    A("#define GB_SCR_MAP_T_PIC0 1u")
    A("#define GB_SCR_MAP_DASH_N 80u")
    A("#define GB_SCR_MAP_T_DASH0 (GB_SCR_MAP_T_PIC0 + GB_SCR_MAP_PIC_N)")
    A("#define GB_SCR_MAP_TEXT_N 45u")
    A("#define GB_SCR_MAP_T_TEXT0 (GB_SCR_MAP_T_DASH0 + GB_SCR_MAP_DASH_N)")
    A("/* dynamic map markers: 8x16 sprite tiles in the unused GB tile slots 234..239 */")
    A("#define GB_SCR_MARKER_CITY_N 27u")
    A("#define GB_SCR_MARKER_CITIES 25u")
    A("#define GB_SCR_MARKER_TILE_ARROW 234u")
    A("#define GB_SCR_MARKER_TILE_RING 236u")
    A("#define GB_SCR_MARKER_TILE_CROSS 238u")
    A("#define GB_SCR_MARKER_TILES 6u")
    A("#define GB_SCR_OAM_CROSS0 0u")
    A("#define GB_SCR_OAM_ARROW 25u")
    A("#define GB_SCR_OAM_RING 26u")
    A("#define GB_SCR_MARKER_ARROW_LIT_RGB 0x%04Xu" % d["marker_arrow_lit_rgb"])
    A("#define GB_SCR_MARKER_ARROW_DIM_RGB 0x%04Xu" % d["marker_arrow_dim_rgb"])
    A("#define GB_SCR_MARKER_RING_LIT_RGB 0x%04Xu" % d["marker_ring_lit_rgb"])
    A("#define GB_SCR_MARKER_RING_DIM_RGB 0x%04Xu" % d["marker_ring_dim_rgb"])
    A("#define GB_SCR_MARKER_ARROW_LIT_DMG %du" % d["marker_arrow_lit_dmg"])
    A("#define GB_SCR_MARKER_ARROW_DIM_DMG %du" % d["marker_arrow_dim_dmg"])
    A("#define GB_SCR_MARKER_RING_LIT_DMG %du" % d["marker_ring_lit_dmg"])
    A("#define GB_SCR_MARKER_RING_DIM_DMG %du" % d["marker_ring_dim_dmg"])
    A("/* tile ids: standings/name entry/route view */")
    A("#define GB_SCR_T_ET0 1u")
    A("#define GB_SCR_T_PLAYER0 4u")
    A("#define GB_SCR_T_DATE0 20u")
    A("#define GB_SCR_STAT_ID0 23u")
    A(f"#define GB_SCR_STAT_MAX {d['max_static']}u")
    A("")
    A("/* fixed dynamic slots (tile id = slot + 1): 0..2 field ET, 3..18 player row, 19..21 date field */")
    A("#define GB_SCR_FIX_ET0 0u")
    A("#define GB_SCR_FIX_PLAYER0 3u")
    A("#define GB_SCR_FIX_DATE0 19u")
    A("#define GB_SCR_FIX_N 22u")
    A("/* static shared row slots */")
    for i, n in enumerate(SHARED):
        A(f"#define GB_SCR_SC_{n} {i}u")
    A(f"#define GB_SCR_SC_N {len(SHARED)}u")
    A("/* static route row slots */")
    for i, n in enumerate(ROUTE_SLOTS):
        A(f"#define GB_SCR_RC_{n} {i}u")
    A(f"#define GB_SCR_RC_N {len(ROUTE_SLOTS)}u")
    A("/* prompt row variants */")
    A("#define GB_SCR_PROMPT_NONE 0u")
    for i, n in enumerate(("HINT1", "HINT2", "CON1", "CON2", "ANY", "RACE1", "RACE2")):
        A(f"#define GB_SCR_PROMPT_{n} {i + 1}u")
    A("")
    A("extern const uint8_t gb_scr_glyphs[GB_SCR_NGLYPHS * 8];")
    A("extern const uint8_t gb_scr_ascii_to_glyph[128];")
    A("extern const uint8_t gb_scr_internal_to_glyph[128];")
    A("/* fast DMG pair composition: glyph nibble -> lo/hi byte of the left 4 pixels per shade */")
    A("extern const uint8_t gb_scr_shade_lo[48];")
    A("extern const uint8_t gb_scr_shade_hi[48];")
    A("/* static row maps: [route-1][mode 0=GBC 1=DMG][slot][pair], value 1..count = local static")
    A(" * tile index (tile id GB_SCR_STAT_ID0 + value - 1), 0 = blank */")
    A("extern const uint8_t gb_scr_shared_rows[4][2][GB_SCR_SC_N][20];")
    A("extern const uint8_t gb_scr_route_rows[4][2][GB_SCR_RC_N][20];")
    A("extern const uint8_t gb_scr_stat_count[4][2];")
    A("/* precomposed static tile patterns (bank GB_SCREEN_PAT_BANK) and local->pattern load table */")
    A(f"#define GB_SCR_STAT_PAT_GBC_N {d['pat_gbc_n']}u")
    A(f"#define GB_SCR_STAT_PAT_DMG_N {d['pat_dmg_n']}u")
    A(f"extern const uint8_t gb_scr_stat_pat_gbc[{d['pat_gbc_n']} * 16];")
    A(f"extern const uint8_t gb_scr_stat_pat_dmg[{d['pat_dmg_n']} * 16];")
    A("extern const uint8_t gb_scr_stat_load[4][2][GB_SCR_STAT_MAX];")
    A("extern const uint8_t gb_scr_shared_pal[GB_SCR_SC_N];")
    A("extern const uint8_t gb_scr_route_pal[GB_SCR_RC_N];")
    A("extern const uint8_t gb_scr_place_a[15];")
    A("extern const uint8_t gb_scr_place_b[6];")
    A("extern const uint8_t gb_scr_rank_suffix[12][2];")
    A("extern const uint8_t gb_scr_et_prefix[3];")
    A("extern const uint8_t gb_scr_mph_infix[6];")
    A("extern const uint8_t gb_scr_from_prefix[6];")
    A("extern const uint8_t gb_scr_to_prefix[6];")
    A("extern const uint8_t gb_scr_map_pic_ids[160];")
    A(f"extern const uint8_t gb_scr_map_tiles_gbc[{len(d['map_tiles_idx'])} * 16];")
    A(f"extern const uint8_t gb_scr_map_tiles_dmg[{len(d['map_tiles_idx'])} * 16];")
    A("extern const uint16_t gb_scr_pal_map[7][4];")
    A("extern const uint16_t gb_scr_pal_stand[6][4];")
    A("/* dynamic map marker sprite tiles (uploaded by screen_plat.c; marker positions/colour tables")
    A(" * live with the marker builder in screen_dash_data.c, bank GB_SCREEN_DASH_BANK) */")
    A("extern const uint8_t gb_scr_marker_tiles[GB_SCR_MARKER_TILES * 16];")
    A("#endif")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def write_source(d, path):
    L = []
    A = L.append
    A("/* generated by tools/gb_screen_data_gen.py -- do not edit */")
    A("#include \"screen_data.h\"")
    A("")
    # SDCC's #pragma bank takes a literal number (a macro is not expanded); keep it in sync with
    # GB_SCREEN_BANK in screen_data.h (generated below).
    A("#pragma bank %d" % SCREEN_BANK)
    A("")
    A("const uint8_t gb_scr_glyphs[GB_SCR_NGLYPHS * 8] = {")
    flat = [v for g in d["glyphs"] for v in g]
    for i in range(0, len(flat), 16):
        A("    " + ", ".join("0x%02X" % v for v in flat[i:i + 16]) + ",")
    A("};")
    A("")
    A("const uint8_t gb_scr_ascii_to_glyph[128] = {")
    for i in range(0, 128, 16):
        A("    " + ", ".join("0x%02X" % v for v in d["ascii_to_glyph"][i:i + 16]) + ",")
    A("};")
    A("")
    A("const uint8_t gb_scr_internal_to_glyph[128] = {")
    for i in range(0, 128, 16):
        A("    " + ", ".join("0x%02X" % v for v in d["internal_to_glyph"][i:i + 16]) + ",")
    A("};")
    A("const uint8_t gb_scr_shade_lo[48] = {")
    for i in range(0, 48, 16):
        A("    " + ", ".join("0x%02X" % v for v in d["shade_lo"][i:i + 16]) + ",")
    A("};")
    A("const uint8_t gb_scr_shade_hi[48] = {")
    for i in range(0, 48, 16):
        A("    " + ", ".join("0x%02X" % v for v in d["shade_hi"][i:i + 16]) + ",")
    A("};")
    A("")

    A("const uint8_t gb_scr_shared_rows[4][2][GB_SCR_SC_N][20] = {")
    for route in range(1, 5):
        A("    {")
        for mode in (0, 1):
            A("        {")
            rows = d["shared_rows"][route][mode]
            for name in SHARED:
                A("            { " + ", ".join(str(v) for v in rows[name]) + " },")
            A("        },")
        A("    },")
    A("};")
    A("")
    A("const uint8_t gb_scr_route_rows[4][2][GB_SCR_RC_N][20] = {")
    for route in range(1, 5):
        A("    {")
        for mode in (0, 1):
            A("        {")
            rows = d["route_rows"][route][mode]
            for name in ROUTE_SLOTS:
                A("            { " + ", ".join(str(v) for v in rows[name]) + " },")
            A("        },")
        A("    },")
    A("};")
    A("")
    counts = [d["stat_count"][r][m] for r in range(1, 5) for m in (0, 1)]
    A("const uint8_t gb_scr_stat_count[4][2] = {")
    for route in range(1, 5):
        A("    { %d, %d }," % (d["stat_count"][route][0], d["stat_count"][route][1]))
    A("};")
    A("")
    A("const uint8_t gb_scr_shared_pal[GB_SCR_SC_N] = { " +
      ", ".join(str(v) for v in d["shared_pal"]) + " };")
    A("const uint8_t gb_scr_route_pal[GB_SCR_RC_N] = { " +
      ", ".join(str(v) for v in d["route_pal"]) + " };")
    A("const uint8_t gb_scr_place_a[15] = { " + ", ".join(str(v) for v in d["place_a"]) + " };")
    A("const uint8_t gb_scr_place_b[6] = { " + ", ".join(str(v) for v in d["place_b"]) + " };")
    A("const uint8_t gb_scr_rank_suffix[12][2] = {")
    for s in d["rank_suffix"]:
        A("    { %d, %d }," % (s[0], s[1]))
    A("};")
    A("const uint8_t gb_scr_et_prefix[3] = { " + ", ".join(str(v) for v in d["et_prefix"]) + " };")
    A("const uint8_t gb_scr_mph_infix[6] = { " + ", ".join(str(v) for v in d["mph_infix"]) + " };")
    A("const uint8_t gb_scr_from_prefix[6] = { " + ", ".join(str(v) for v in d["from_prefix"]) + " };")
    A("const uint8_t gb_scr_to_prefix[6] = { " + ", ".join(str(v) for v in d["to_prefix"]) + " };")
    A("")
    A("const uint8_t gb_scr_map_pic_ids[160] = {")
    for i in range(0, 160, 16):
        A("    " + ", ".join(str(v) for v in d["map_ids"][i:i + 16]) + ",")
    A("};")
    A(f"const uint8_t gb_scr_map_tiles_gbc[{len(d['map_tiles_idx'])} * 16] = {{")
    flat_tiles = []
    for pat in d["map_tiles_idx"]:
        # encode index pattern (0..3) as GB row-interleaved tile
        out = bytearray()
        for y in range(8):
            lo = hi = 0
            for x in range(8):
                v = pat[y][x]
                lo = (lo << 1) | (v & 1)
                hi = (hi << 1) | ((v >> 1) & 1)
            out += bytes((lo, hi))
        flat_tiles.extend(out)
    for i in range(0, len(flat_tiles), 16):
        A("    " + ", ".join("0x%02X" % b for b in flat_tiles[i:i + 16]) + ",")
    A("};")
    A(f"const uint8_t gb_scr_map_tiles_dmg[{len(d['map_tiles_idx'])} * 16] = {{")
    for i in range(0, len(d["map_tiles_dmg"]), 16):
        A("    " + ", ".join("0x%02X" % b for b in d["map_tiles_dmg"][i:i + 16]) + ",")
    A("};")
    for name, key in (("gb_scr_pal_map", "pal_map"), ("gb_scr_pal_stand", "pal_stand")):
        vals = d[key]
        A(f"const uint16_t {name}[{len(vals)}][4] = {{")
        for row in vals:
            A("    { " + ", ".join("0x%04X" % v for v in row) + " },")
        A("};")
    A("")
    L.extend(emit_u8("gb_scr_marker_tiles", d["marker_tiles"], 16))
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def write_pat_source(d, path):
    """Precomposed static text tile patterns + per-route/mode local->pattern load table (own bank)."""
    L = []
    A = L.append
    A("/* generated by tools/gb_screen_data_gen.py -- do not edit */")
    A("#include \"screen_data.h\"")
    A("")
    # SDCC's #pragma bank takes a literal number (a macro is not expanded); keep it in sync with
    # GB_SCREEN_PAT_BANK in screen_data.h.
    A("#pragma bank %d" % SCREEN_PAT_BANK)
    A("")
    A(f"const uint8_t gb_scr_stat_pat_gbc[{d['pat_gbc_n']} * 16] = {{")
    flat = d["stat_pat_gbc"]
    for i in range(0, len(flat), 16):
        A("    " + ", ".join("0x%02X" % b for b in flat[i:i + 16]) + ",")
    A("};")
    A(f"const uint8_t gb_scr_stat_pat_dmg[{d['pat_dmg_n']} * 16] = {{")
    flat = d["stat_pat_dmg"]
    for i in range(0, len(flat), 16):
        A("    " + ", ".join("0x%02X" % b for b in flat[i:i + 16]) + ",")
    A("};")
    A("const uint8_t gb_scr_stat_load[4][2][GB_SCR_STAT_MAX] = {")
    for route in range(1, 5):
        A("    {")
        for mode in (0, 1):
            arr = d["stat_load"][mode][route]
            assert len(arr) <= d["max_static"]
            A("        {")
            for i in range(0, len(arr), 16):
                A("            " + ", ".join(str(v) for v in arr[i:i + 16]) + ",")
            A("        },")
        A("    },")
    A("};")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def write_dash_header(d, path):
    L = []
    A = L.append
    A("/* generated by tools/gb_screen_data_gen.py -- do not edit */")
    A("#ifndef GB_SCREEN_DASH_DATA_H")
    A("#define GB_SCREEN_DASH_DATA_H")
    A("#include <stdint.h>")
    A("")
    A("#ifndef GB_SCREEN_DASH_BANK")
    A("#define GB_SCREEN_DASH_BANK %d" % SCREEN_DASH_BANK)
    A("#endif")
    A("")
    A(f"#define GB_SCR_DASH_SLOTS {d['dash_slot_count']}u")
    A("#define GB_SCR_DASH_CELLS 80u")
    A("#define GB_SCR_DASH_THEMES 2u")
    A(f"#define GB_SCR_DASH_RECORDS {len(d['dash_rec_cell'])}u")
    A(f"#define GB_SCR_DASH_PATS {len(d['dash_pats'])}u")
    A(f"#define GB_SCR_DASH_MASKS {len(d['dash_masks'])}u")
    A("/* runtime dashboard model: renderer base/variant GBC tiles + 3 GB palette shade maps; the")
    A(" * screen target derives DMG patterns from the GBC tile + slot palette at map enter. */")
    A("extern const uint8_t gb_scr_dash_tiles[GB_SCR_DASH_SLOTS * 16];")
    A("extern const uint8_t gb_scr_dash_pal[GB_SCR_DASH_SLOTS];")
    A("extern const uint16_t gb_scr_dash_base_slot[GB_SCR_DASH_THEMES * GB_SCR_DASH_CELLS];")
    A("extern const uint8_t gb_scr_dash_rec_start[GB_SCR_DASH_CELLS + 1u];")
    A("extern const uint8_t gb_scr_dash_rec_cell[GB_SCR_DASH_RECORDS];")
    A("extern const uint8_t gb_scr_dash_rec_var[GB_SCR_DASH_RECORDS];")
    A("extern const uint8_t gb_scr_dash_rec_count[GB_SCR_DASH_RECORDS];")
    A("extern const uint16_t gb_scr_dash_rec_pats_off[GB_SCR_DASH_RECORDS];")
    A("extern const uint16_t gb_scr_dash_rec_mask_off[GB_SCR_DASH_RECORDS];")
    A("extern const uint16_t gb_scr_dash_pats[GB_SCR_DASH_PATS];")
    A("extern const uint8_t gb_scr_dash_masks[GB_SCR_DASH_MASKS];")
    A("extern const uint8_t gb_scr_dash_multi_ok[GB_SCR_DASH_CELLS];")
    A("extern const uint8_t gb_scr_dash_shade[12];")
    A("/* dynamic map marker model (Atari positions + NES marker colour cycle), co-located with the")
    A(" * banked gb_scr_markers_build() so the builder does not need the base screen data bank. */")
    A("extern const uint8_t gb_scr_marker_arrow_x[27];")
    A("extern const uint8_t gb_scr_marker_arrow_y[27];")
    A("extern const uint8_t gb_scr_marker_ring_x[27];")
    A("extern const uint8_t gb_scr_marker_ring_y[27];")
    A("extern const uint8_t gb_scr_marker_cross_x[27];")
    A("extern const uint8_t gb_scr_marker_cross_y[27];")
    A("extern const uint16_t gb_scr_marker_cross_rgb[128];")
    A("extern const uint8_t gb_scr_marker_cross_dmg[128];")
    A("#endif")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def write_dash_source(d, path):
    L = []
    A = L.append
    A("/* generated by tools/gb_screen_data_gen.py -- do not edit */")
    A("#include \"screen_dash_data.h\"")
    A("")
    # SDCC #pragma bank takes a literal; keep in sync with GB_SCREEN_DASH_BANK.
    A("#pragma bank %d" % SCREEN_DASH_BANK)
    A("")
    L.extend(emit_u8("gb_scr_dash_tiles", d["dash_tile_bytes"], 16))
    L.extend(emit_u8("gb_scr_dash_pal", d["dash_slot_pal"], 16))
    L.extend(emit_u16("gb_scr_dash_base_slot", d["dash_base_slot"], 12))
    L.extend(emit_u8("gb_scr_dash_rec_start", d["dash_rec_start"], 16))
    L.extend(emit_u8("gb_scr_dash_rec_cell", d["dash_rec_cell"], 16))
    L.extend(emit_u8("gb_scr_dash_rec_var", d["dash_rec_var"], 16))
    L.extend(emit_u8("gb_scr_dash_rec_count", d["dash_rec_count"], 16))
    L.extend(emit_u16("gb_scr_dash_rec_pats_off", d["dash_rec_pats_off"], 12))
    L.extend(emit_u16("gb_scr_dash_rec_mask_off", d["dash_rec_mask_off"], 12))
    L.extend(emit_u16("gb_scr_dash_pats", d["dash_pats"], 12))
    L.extend(emit_u8("gb_scr_dash_masks", d["dash_masks"], 16))
    L.extend(emit_u8("gb_scr_dash_multi_ok", d["dash_multi_ok"], 16))
    L.extend(emit_u8("gb_scr_dash_shade", d["dash_shade"], 16))
    for name in ("arrow_x", "arrow_y", "ring_x", "ring_y", "cross_x", "cross_y"):
        L.extend(emit_u8("gb_scr_marker_" + name, d["marker_tables"][name], 16))
    L.extend(emit_u16("gb_scr_marker_cross_rgb", d["marker_cross_rgb"], 12))
    L.extend(emit_u8("gb_scr_marker_cross_dmg", d["marker_cross_dmg"], 16))
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def write_test_records(path):
    """Default standings records for the standalone Gearboy test ROM's state stubs (flow data twin)."""
    recs = image[0x7B00:0x7F00]      # 4 pages x 0x100: the default standings ($7C00-$7FFF) hold route 1-4 pages?
    # Use the same pages as tools/gb_flow_tables_gen.py: gb_flow_stand_default[4][250] from $7B00-$7FFF.
    # Read the already generated C table instead of re-deriving the page layout.
    txt = (ROOT / "src" / "gb" / "game" / "tables_flow.c").read_text()
    import re
    m = re.search(r"const uint8_t gb_flow_stand_default\[4\]\[250\] = \{(.*?)\n\};", txt, re.S)
    if not m:
        raise SystemExit("gb_flow_stand_default not found in tables_flow.c")
    vals = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", m.group(1))]
    assert len(vals) == 1000, len(vals)
    L = ["/* generated by tools/gb_screen_data_gen.py for the standalone screen test ROM stubs */",
         "static const uint8_t test_default_records[4][250] = {"]
    for r in range(4):
        L.append("    {")
        for i in range(0, 250, 25):
            L.append("        " + ", ".join("0x%02X" % v for v in vals[r * 250 + i:r * 250 + i + 25]) + ",")
        L.append("    },")
    L.append("};")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def stats(d):
    print("screen data budget")
    print("  glyphs", len(d["glyphs"]), "x 8 B =", len(d["glyphs"]) * 8)
    print("  map picture unique tiles", len(d["map_tiles_idx"]), "  ids:", len(d["map_ids"]))
    print("  live dashboard slots", d["dash_slot_count"], "tiles", d["dash_slot_count"] * 16,
          "B, palette bytes", len(d["dash_slot_pal"]), "records", len(d["dash_rec_cell"]),
          "value entries", len(d["dash_pats"]))
    for route in range(1, 5):
        print("  static keys route %d: GBC %d  DMG %d" %
              (route, d["stat_count"][route][0], d["stat_count"][route][1]))
    print("  max static keys", d["max_static"], "-> ids 23..%d (fixed 1..22, blank 0)" % (23 + d["max_static"] - 1))
    print("  map screen ids: blank 0, pic 1..%d, dash %d..%d, text %d..%d (max %d), markers 234..239" %
          (len(d["map_tiles_idx"]), 1 + len(d["map_tiles_idx"]),
           1 + len(d["map_tiles_idx"]) + 79,
           1 + len(d["map_tiles_idx"]) + 80,
           1 + len(d["map_tiles_idx"]) + 80 + 44,
           1 + len(d["map_tiles_idx"]) + 80 + 44))
    print("  record rows:", REC_STR[0][0], "|", REC_STR[3][0])


def main() -> int:
    args = sys.argv[1:]
    d = build()
    hsrc = GEN / "screen_data.h"
    csrc = GEN / "screen_data.c"
    if "--stats" in args:
        stats(d)
        return 0
    psrc = GEN / "screen_pat.c"
    dhsrc = GEN / "screen_dash_data.h"
    dcsrc = GEN / "screen_dash_data.c"
    write_header(d, hsrc)
    write_source(d, csrc)
    write_pat_source(d, psrc)
    write_dash_header(d, dhsrc)
    write_dash_source(d, dcsrc)
    write_test_records(ROOT / "build" / "gb_screens_impl" / "test_records.h")
    if "--check" in args:
        print("screen data check: files rewritten; use git diff / host check to compare")
    print(f"wrote {hsrc.relative_to(ROOT)} ({hsrc.stat().st_size} B), {csrc.relative_to(ROOT)} ({csrc.stat().st_size} B), "
          f"{psrc.relative_to(ROOT)} ({psrc.stat().st_size} B), "
          f"{dhsrc.relative_to(ROOT)} ({dhsrc.stat().st_size} B), "
          f"{dcsrc.relative_to(ROOT)} ({dcsrc.stat().st_size} B)")
    stats(d)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
