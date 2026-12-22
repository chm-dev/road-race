#!/usr/bin/env python3
"""Host differential check of the GB/GBC non-gameplay screens (src/gb/screens.c).

    python -I -B tools/gb_host_screens.py [--no-build] [--no-mockups]

* Python reference composer (this file, independent of the C code) from the generated data of
  tools/gb_screen_data_gen.py + flow state fixtures; writes vectors for tests/host_gb/host_screens.c
  and compares the C composer's full tile bytes (256 tiles), BG map and GBC attributes for the map,
  final standings, name entry and route view cases (static, ET/MPH, FROM/TO, status/rank, cursor,
  dates, prompts, disqualified, Tour, all routes, both machines).
* Pixel reference: renders the mockup states from the reference snapshots and compares them with
  shots/gb_screens/*.png (GBC/DMG); reports the exact differing pixels (mockup preview states that
  are not reachable runtime phases use the documented preview prompt override).
* Writes build/gb_screens_impl/test_cases.json (state pokes + expected PNG paths) for the Gearboy
  test ROM check (tests/gb_screens/screens_check.mjs).

Compiles with zig cc into build/gb_screens_impl/.  Exit 1 on mismatch.
"""
from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import gb_screen_data_gen as G  # noqa: E402
import nes_map_screen as NS  # noqa: E402

BUILD = ROOT / "build" / "gb_screens_impl"
EXE = BUILD / "host_screens.exe"
VECTORS = BUILD / "screens_vectors.bin"
REFS = BUILD / "refs"

STATE_LAYOUT = 128
# state layout (must match tests/host_gb/host_screens.c and tests/gb_screens/screens_check.mjs)
F_KIND, F_CGB, F_SCREEN, F_ROUTE, F_AE, F_PHASE, F_CUR, F_CH, F_VIEW, F_FINAL, F_STATUS_IDX, F_PLACE, \
    F_ZP02 = range(13)
F_ZP6E = 14        # 14..16 zp6e..70, 17..19 zp71..73, 20..22 mph, 23..35 from, 36..48 to, 49..80 status,
                   # 81..101 name, 102 FROM city, 103 TO city, 104..107 visited mask,
                   # 108 g_render_theme, 109..127 the 19 g_dash_vals bytes (GB_DASH_* order)
F_DFROM, F_DTO, F_VISITED = 102, 103, 104
F_THEME, F_DASH = 108, 109

# g_dash_vals order in src/gb/render.h (fuel..rpm1); dashboard model records use the same order.
DASH_IDX = {"fuel": 0, "blink": 1, "mph": 2, "rpm": 3, "timer0": 4, "timer1": 5, "timer2": 6,
            "timer3": 7, "mph0": 8, "mph1": 9, "mph2": 10, "radar": 11, "lowfuel": 12,
            "odo0": 13, "odo1": 14, "odo2": 15, "odo3": 16, "rpm0": 17, "rpm1": 18}
# Value indices that make the live renderer composition reproduce the accepted day/night static
# dashboard base cells (derived from the renderer dashboard records; see
# docs/GB_SCREENS_BUILD.md).  fuel 38 and 39 are visually identical; fuel 38 is used here.
DASH_DAY_MOCKUP = [38, 1, 40, 1, 0, 7, 4, 5, 1, 1, 8, 0, 0, 64, 0, 41, 18, 0, 0]
DASH_NIGHT_MOCKUP = [40, 1, 26, 1, 0, 8, 1, 3, 0, 0, 0, 0, 0, 64, 0, 0, 0, 0, 0]


def state_bytes(st: dict) -> bytes:
    b = bytearray(STATE_LAYOUT)
    b[F_KIND] = st["kind"]
    b[F_CGB] = st["cgb"]
    b[F_SCREEN] = st["screen"]
    b[F_ROUTE] = st["route"]
    b[F_AE] = st["ae"]
    b[F_PHASE] = st["phase"]
    b[F_CUR] = st["cur"]
    b[F_CH] = st["ch"]
    b[F_VIEW] = st["view"]
    b[F_FINAL] = st["final_action"]
    b[F_STATUS_IDX] = st["status_idx"]
    b[F_PLACE] = st["place"]
    b[F_ZP02] = st["zp02"]
    b[14:17] = st["zp6e"]
    b[17:20] = st["zp71"]
    b[20:23] = st["mph"]
    b[23:36] = st["from"]
    b[36:49] = st["to"]
    b[49:81] = st["status"]
    b[81:102] = st["name"]
    b[F_DFROM] = st["dfrom"]
    b[F_DTO] = st["dto"]
    b[F_VISITED:F_VISITED + 4] = st["visited"]
    b[F_THEME] = st["theme"] & 1
    b[F_DASH:F_DASH + 19] = bytes(st["dash_vals"])
    return bytes(b)


# --------------------------------------------------------------------------- independent marker model
# Ground truth for the dynamic map markers is the Atari PMG table/pattern set (the same tables
# tools/nes_map_screen.py reads for the NES mapscreen) plus the NES mapscreen.s marker colours and
# map_cross_tab.  This model derives the GB OAM entries/palette/OAM tile bytes independently of
# src/gb/screens.c and the generated marker arrays; the host checker compares them with the C
# snapshot (which uses the generated data).
MARKER_ARROW, MARKER_LO = NS.marker_tables()
MARKER_HP = NS.hpos_table()
MARKER_RING = bytes((0x1C, 0x22, 0x41, 0x41, 0x41, 0x22, 0x1C))
DMG_SHADES_RGB = [(155, 188, 15), (139, 172, 15), (48, 98, 48), (15, 56, 15)]
_nes_doc = json.loads((ROOT / "tests" / "data" / "palette_map.json").read_text())
NES_RGB = [tuple(int(s[j:j + 2], 16) for j in (0, 2, 4)) for s in _nes_doc["nes_palette"]["rgb"]]


def _load_cross_table():
    lines = (ROOT / "src" / "nes" / "gen" / "map_screen_data.s").read_text(encoding="ascii").splitlines()
    i = next(k for k, line in enumerate(lines) if line.startswith("map_cross_tab::"))
    vals = []
    for line in lines[i + 1:]:
        m = re.match(r"\s*\.db\s+(.*)", line)
        if m:
            vals.extend(int(tok.strip(), 16) for tok in m.group(1).split(",") if tok.strip())
        elif line.strip() and not line.strip().startswith(";"):
            break
    assert len(vals) == 128
    return vals


NES_CROSS = _load_cross_table()


def _m_rgb555(c):
    r, g, b = c
    return (r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10)


def _m_word(nes_idx):
    return _m_rgb555(NES_RGB[nes_idx & 0x3F])


def _m_shade(nes_idx):
    c = NES_RGB[nes_idx & 0x3F]
    return min(range(4), key=lambda i: sum((c[k] - DMG_SHADES_RGB[i][k]) ** 2 for k in range(3)))


def marker_dest_row(py):
    for dy in range(80):
        if min(88, (dy * 89) // 80) == py:
            return dy
    return min(79, (py * 80 + 44) // 89)


def marker_city_xy(c):
    """(arrow_xy, ring_xy, cross_xy) as OAM X/Y (already +8/+16); None for an invalid city."""
    if not (0 <= c < 27):
        return None
    px, py = MARKER_HP[c] - 56, MARKER_LO[c] - 90
    if not (0 <= px < 128 and 0 <= py < 89):
        return None
    dy = marker_dest_row(py)
    return ((MARKER_HP[c] - 40, 49 + dy), (MARKER_HP[c] - 36, 45 + dy),
            (MARKER_HP[c] - 33, 47 + dy))


def marker_expected_tiles():
    rows = {1: list(MARKER_ARROW) + [0, 0, 0], 2: list(MARKER_RING) + [0],
            3: [0x40, 0xE0, 0x40, 0, 0, 0, 0, 0]}
    out = bytearray()
    for colour in (1, 2, 3):
        for y in range(8):
            r = rows[colour][y] if y < len(rows[colour]) else 0
            out += bytes((r if colour & 1 else 0, r if colour & 2 else 0))
        out += bytes(16)
    return bytes(out)


MARKER_TILES = marker_expected_tiles()


def expected_markers(st, cgb, kind):
    """Expected OAM/palette state for one fixture (the C snapshot is compared to this)."""
    oam = bytearray(160)
    pal = [0, 0, 0, 0]
    obp0 = 0
    if kind == 0:
        phase = st["zp"][0x02]
        arrow_lit = (phase & 4) == 0
        ring_lit = (phase & 8) == 0
        ci = (phase >> 1) & 0x7F
        pal = [0, _m_word(0x28 if arrow_lit else 0x08),
               _m_word(0x35 if ring_lit else 0x07), _m_word(NES_CROSS[ci])]
        obp0 = ((_m_shade(0x28 if arrow_lit else 0x08) << 2) |
                (_m_shade(0x35 if ring_lit else 0x07) << 4) |
                (_m_shade(NES_CROSS[ci]) << 6))

        def put(slot, xy, tile):
            if xy is None:
                return
            off = slot << 2
            oam[off:off + 4] = bytes((xy[1], xy[0], tile, 0))

        if st["status_idx"] != 6:
            xy = marker_city_xy(st["dto"])
            if xy:
                put(25, xy[0], 234)          # OAM 25 = destination arrow
        xy = marker_city_xy(st["dfrom"])
        if xy:
            put(26, xy[1], 236)              # OAM 26 = start ring
        for c in range(25):
            if (st["visited"][c >> 3] >> (c & 7)) & 1:
                xy = marker_city_xy(c)
                if xy:
                    put(c, xy[2], 238)       # OAM 0..24 = visited-city crosses
    return {"oam": bytes(oam), "obj_pal": pal, "obp0": obp0, "marker_tiles": MARKER_TILES}


# --------------------------------------------------------------------------- reference composer
def build_ref(data):
    """Return (pair_tile, key_tile, lookup, build) closures implementing the reference layout."""

    glyphs = data["glyphs"]
    stat_keys = data["stat_keys"]
    stat_count = data["stat_count"]
    shared_keys = data["shared_keys"]
    route_keys = data["route_keys"]
    shared_pal = data["shared_pal"]
    route_pal = data["route_pal"]
    pal_place_a = data["place_a"]
    pal_place_b = data["place_b"]
    rank_suffix = data["rank_suffix"]
    et_prefix = data["et_prefix"]
    mph_infix = data["mph_infix"]
    from_prefix = data["from_prefix"]
    to_prefix = data["to_prefix"]
    i2g = data["internal_to_glyph"]
    SHADE = {0: 0, 1: 0, 2: 1, 3: 0, 4: 1, 5: 0, 6: 2}
    TL = data["tile_layout"]
    PIC0, DASH0, DASH_N, TEXT0, DASH_PAL0 = (TL["pic0"], TL["dash0"], TL["dash_n"],
                                             TL["text0"], TL["dash_pal0"])

    # Live dashboard reference: compose from the renderer's own dashboard model + variable records
    # (the same data the renderer queues while driving), independent of the compact generated screen
    # tables.  Theme base cells, single-variable variants and the three masked multi-variable cells
    # follow the renderer's composition rules (incl. its night cell-70 fallback).
    dash_assets, rdash, rdyn = G.dash_render()
    dash_recs = {}
    for _r in rdyn["recs"]:
        dash_recs.setdefault(_r["cell"], []).append(_r)
    dash_pats = rdyn["pats"]
    dash_masks = rdyn["masks"]

    def dash_cell(theme, vals, cell, cgb):
        theme &= 1
        rs = dash_recs.get(cell, [])
        if not rs:
            if cgb:
                return (rdash["base_tiles"]["gbc"][theme][cell * 16:(cell + 1) * 16],
                        rdash["base_pal"][theme][cell])
            return rdash["base_tiles"]["dmg"][theme][cell * 16:(cell + 1) * 16], 0
        if len(rs) == 1:
            r = rs[0]
            v = vals[r["var"]]
            if v >= r["count"]:
                v = r["count"] - 1
            pid = dash_pats[r["pats_off"] + v]
            if cgb:
                return (rdyn["gbc_tiles"][pid * 16:(pid + 1) * 16], rdyn["gbc_pal"][pid])
            return rdyn["dmg_tiles"][pid * 16:(pid + 1) * 16], 0
        pid0 = rdash["base_pid"][theme][cell]
        if pid0 == 0xFFFF:
            if cgb:
                return (rdash["base_tiles"]["gbc"][theme][cell * 16:(cell + 1) * 16],
                        rdash["base_pal"][theme][cell])
            return rdash["base_tiles"]["dmg"][theme][cell * 16:(cell + 1) * 16], 0
        if cgb:
            tile = bytearray(rdyn["gbc_tiles"][pid0 * 16:(pid0 + 1) * 16])
            pal = rdyn["gbc_pal"][pid0]
            arr = rdyn["gbc_tiles"]
        else:
            tile = bytearray(rdyn["dmg_tiles"][pid0 * 16:(pid0 + 1) * 16])
            pal = 0
            arr = rdyn["dmg_tiles"]
        for r in rs:
            v = vals[r["var"]]
            if v >= r["count"]:
                v = r["count"] - 1
            pid = dash_pats[r["pats_off"] + v]
            if pid == pid0:
                continue
            vt = arr[pid * 16:(pid + 1) * 16]
            mo = r["mask_off"]
            for y in range(8):
                m = dash_masks[mo + y]
                tile[y * 2] = ((tile[y * 2] & ~m) & 0xFF) | (vt[y * 2] & m)
                tile[y * 2 + 1] = ((tile[y * 2 + 1] & ~m) & 0xFF) | (vt[y * 2 + 1] & m)
        return bytes(tile), pal

    def shade_of(col):
        return SHADE.get(col, 3)

    def col_from_shade(s):
        return 2 if s == 1 else (6 if s == 2 else 0)

    def blank(cgb):
        return bytes(16) if cgb else bytes([0xFF, 0xFF] * 8)

    def pair_tile(cgb, left, right, rule=0, inv_fill=0):
        lg, lc, li = left
        rg, rc, ri = right
        lg = lg if lg < 48 else 0
        rg = rg if rg < 48 else 0
        lsh, rsh = shade_of(lc), shade_of(rc)
        out = bytearray()
        for y in range(8):
            la, ra = glyphs[lg][y], glyphs[rg][y]
            lo = hi = 0
            if cgb:
                for x in range(4):
                    on = (la >> (7 - x)) & 1
                    v = (0 if on else inv_fill) if li else (1 if on else 0)
                    lo = (lo << 1) | (v & 1)
                    hi = (hi << 1) | ((v >> 1) & 1)
                for x in range(4):
                    on = (ra >> (7 - x)) & 1
                    v = (0 if on else inv_fill) if ri else (1 if on else 0)
                    lo = (lo << 1) | (v & 1)
                    hi = (hi << 1) | ((v >> 1) & 1)
                if rule and y == 7:
                    lo, hi = 0xFF, 0
            else:
                for x in range(4):
                    on = (la >> (7 - x)) & 1
                    v = (3 if on else 0) if li else (lsh if on else 3)
                    lo = (lo << 1) | (v & 1)
                    hi = (hi << 1) | ((v >> 1) & 1)
                for x in range(4):
                    on = (ra >> (7 - x)) & 1
                    v = (3 if on else 0) if ri else (rsh if on else 3)
                    lo = (lo << 1) | (v & 1)
                    hi = (hi << 1) | ((v >> 1) & 1)
                if rule and y == 7:
                    lo, hi = 0xFF, 0
            out += bytes((lo, hi))
        return bytes(out)

    def key_tile(cgb, key):
        if key == 0:
            return blank(cgb)
        shade = 0 if cgb else ((key >> 12) & 3)
        a = ((key >> 6) & 0x3F, col_from_shade(shade), 0)
        b = (key & 0x3F, col_from_shade(shade), 0)
        return pair_tile(cgb, a, b, (key >> 14) & 1, 0)

    def lookup(cgb, route, key):
        if key == 0 or route < 1 or route > 4:
            return 0
        mode = 0 if cgb else 1
        ks = stat_keys[route][mode]
        lo, hi = 0, stat_count[route][mode]
        while lo < hi:
            mid = (lo + hi) >> 1
            k = ks[mid]
            if k == key:
                return 23 + mid
            if k < key:
                lo = mid + 1
            else:
                hi = mid
        return 0

    def skey(cgb, slot, pair):
        return shared_keys[0 if cgb else 1][slot][pair]

    route_slot_names = ["ROUTE", "HEADER"] + ["REC%d" % i for i in range(10)]

    def rkey(route, cgb, slot, pair):
        return route_keys[route][0 if cgb else 1][route_slot_names[slot]][pair]

    def et_digits(zp):
        d = []
        d.append(27 + (zp[0x71] & 0x0F))
        d.append(27 + ((zp[0x72] >> 4) & 0x0F))
        d.append(27 + (zp[0x72] & 0x0F))
        d.append(39)
        d.append(27 + ((zp[0x73] >> 4) & 0x0F))
        d.append(27 + (zp[0x73] & 0x0F))
        return d

    def route_shown(st):
        r = st["view"] if st["screen"] == 2 else st["route"]
        return r if 1 <= r <= 4 else 1

    def have_player(st):
        if st["screen"] == 2:
            return st["view"] == st["route"] and st["ae"] < 10 and st["final_action"] == 2
        if st["screen"] == 1:
            return st["ae"] < 10
        return False

    def date_row(st):
        return st["screen"] == 1 and st["ae"] < 10

    def disq(st):
        return st["screen"] == 1 and st["ae"] >= 10

    def prompt_variant(st, row, override=None):
        if override is not None:
            v = override(row)
            if v is not None:
                return v
        if st["screen"] == 2:
            return {15: 6, 16: 7}.get(row, 0)
        if st["screen"] != 1:
            return 0
        if st["ae"] >= 10:
            return 5 if row == 17 else 0
        if row == 17:
            return 5 if st["phase"] >= 1 else 0
        if row == 15:
            return 1 if st["phase"] <= 1 else 3
        if row == 16:
            return 2 if st["phase"] <= 1 else 4
        return 0

    def map_row_glyphs(st, row):
        zp = st["zp"]
        buf = [0] * 40
        if row == 0:
            et = et_digits(zp)
            buf[0:3] = et_prefix
            buf[3:9] = et
            buf[9:15] = mph_infix
            for i in range(3):
                buf[15 + i] = 27 + (st["mph"][i] & 0x0F)
        elif row in (1, 2):
            prefix = from_prefix if row == 1 else to_prefix
            src = st["from"] if row == 1 else st["to"]
            buf[0:6] = prefix
            tmp = [i2g[b & 0x7F] for b in src]
            nz = [i for i, g in enumerate(tmp) if g != 0]
            if nz:
                first, last = nz[0], nz[-1]
                n = min(14, last - first + 1)
                for i in range(n):
                    buf[6 + i] = tmp[first + i]
        else:
            rank = st["place"]
            si = st["status_idx"]
            tmp = []
            if 1 <= rank <= 11 and si in (0, 4):
                tmp = list(pal_place_a)
                if rank >= 10:
                    tmp += [27 + 1, 27 + rank - 10]
                else:
                    tmp += [27 + rank]
                tmp += [rank_suffix[rank][0], rank_suffix[rank][1]]
                tmp += list(pal_place_b)
            else:
                raw = [b & 0x7F for b in st["status"]]
                nz = [i for i, c in enumerate(raw) if c not in (0, 0x0E)]
                if nz:
                    for i in range(nz[0], nz[-1] + 1):
                        c = raw[i]
                        tmp.append(0 if c == 0 else i2g[c])
            tmp = tmp[:40]
            start = (40 - len(tmp)) >> 1
            for i, g in enumerate(tmp):
                buf[start + i] = g
        return buf

    def map_pair_cells(st, row, pair):
        buf = map_row_glyphs(st, row)
        col = pair * 2
        colr = 0 if row < 3 else 3
        return (buf[col], colr, 0), (buf[col + 1], colr, 0), (0 if row < 3 else 1), 0

    def map_text_slot(row, col):
        if row == 0 and col < 9:
            return col
        if row == 1 and col < 10:
            return 9 + col
        if row == 2 and col < 10:
            return 19 + col
        if row == 3 and 2 <= col < 18:
            return 29 + (col - 2)
        return None

    def map_slot_pos(slot):
        if slot < 9:
            return 0, slot
        if slot < 19:
            return 1, slot - 9
        if slot < 29:
            return 2, slot - 19
        return 3, slot - 29 + 2

    def date_cell_glyph(st, cell):
        if st["phase"] == 0 and st["cur"] == cell:
            g = st["ch"]
            inv = 1 if (st["zp02"] & 8) == 0 else 0
        else:
            g = st["name"][cell]
            inv = 0
        if g == 44:
            g = 13
        elif g == 45:
            g = 4
        if g >= 48:
            g = 0
        return g, inv

    def player_row_glyphs(st):
        zp = st["zp"]
        g = [0] * 32
        inv = [0] * 32
        rank = st["ae"] + 1
        if rank >= 10:
            g[0], g[1] = 27 + 1, 27 + rank - 10
        else:
            g[0], g[1] = 0, 27 + rank
        for i in range(17):
            cell = 3 + i
            if st["phase"] == 0 and st["cur"] == i:
                g[cell] = st["ch"]
                inv[cell] = 1 if (st["zp02"] & 8) == 0 else 0
            else:
                g[cell] = st["name"][i]
            if g[cell] >= 48:
                g[cell] = 0
        if route_shown(st) == 4:
            v = (zp[0x6E] & 0x0F) * 10000 + ((zp[0x6F] >> 4) & 0xF) * 1000 + \
                (zp[0x6F] & 0xF) * 100 + ((zp[0x70] >> 4) & 0xF) * 10 + (zp[0x70] & 0xF)
        else:
            v = (st["mph"][0] & 0xF) * 100 + (st["mph"][1] & 0xF) * 10 + (st["mph"][2] & 0xF)

        def put_dec(arr, pos, width, value):
            i = 0
            while i < width:
                arr[pos + width - 1 - i] = 27 + (value % 10)
                value //= 10
                i += 1
                if value == 0:
                    break
            while i < width:
                arr[pos + width - 1 - i] = 0
                i += 1
        if v >= 10000:
            put_dec(g, 20, 5, v)
        else:
            put_dec(g, 21, 4, v)
        et = et_digits(zp)
        g[26:32] = et
        return g, inv

    def fixed_pair(st, slot):
        if slot < 3:
            et = et_digits(st["zp"])
            idx = slot * 2
            return (et[idx], 0, 0), (et[idx + 1], 0, 0), 0
        if slot < 19:
            if have_player(st):
                g, inv = player_row_glyphs(st)
                pair = slot - 3
                return (g[pair * 2], 3, inv[pair * 2]), (g[pair * 2 + 1], 3, inv[pair * 2 + 1]), 1
            return (0, 0, 0), (0, 0, 0), 0
        if date_row(st):
            pair = slot - 19
            if pair == 0:
                g0, i0 = date_cell_glyph(st, 17)
                g1, i1 = date_cell_glyph(st, 18)
            elif pair == 1:
                g0, i0 = 40, 0
                g1, i1 = date_cell_glyph(st, 19)
            else:
                g0, i0 = date_cell_glyph(st, 20)
                g1, i1 = 0, 0
            return (g0, 2, i0), (g1, 2, i1), 2
        return (0, 0, 0), (0, 0, 0), 0

    def fixed_tile(st, slot, cgb):
        a, b, fill = fixed_pair(st, slot)
        return pair_tile(cgb, a, b, 0, fill)

    def prompt_row_map(st, cgb, variant, override=None):
        route = route_shown(st)
        mp, pl = [], []
        if 1 <= variant <= 7:
            slot = 4 + variant - 1
            for p in range(20):
                key = skey(cgb, slot, p)
                tid = lookup(cgb, route, key)
                mp.append(tid)
                pl.append(shared_pal[slot] if tid else 0)
        else:
            mp = [0] * 20
            pl = [0] * 20
        return mp, pl

    def build(st, cgb, kind, prompt_override=None, preview_no_shift=False, preview_field_et=None):
        tiles = bytearray(256 * 16)
        tmap = bytearray(1024)
        attr = bytearray(1024)
        route = route_shown(st)

        def put_tile(tid, pat):
            tiles[tid * 16:(tid + 1) * 16] = pat

        def put_cell(addr, tid, a):
            off = addr - 0x9800
            tmap[off] = tid
            attr[off] = a

        put_tile(0, blank(cgb))
        if kind == 0:
            for i in range(len(data["map_tiles_idx"])):
                if cgb:
                    pat = data["map_tiles_gbc_bytes"][i]
                else:
                    # derive DMG pattern from the GBC index tile
                    idx = data["map_tiles_idx"][i]
                    out = bytearray()
                    for y in range(8):
                        lo = hi = 0
                        for x in range(8):
                            v = data["map_shade"][idx[y][x]]
                            lo = (lo << 1) | (v & 1)
                            hi = (hi << 1) | ((v >> 1) & 1)
                        out += bytes((lo, hi))
                    pat = bytes(out)
                put_tile(PIC0 + i, pat)
            dash_pal = []
            for cell in range(DASH_N):
                t, p = dash_cell(st["theme"], st["dash_vals"], cell, cgb)
                put_tile(DASH0 + cell, t)
                dash_pal.append(p)
            for slot in range(45):
                row, pair = map_slot_pos(slot)
                a, b, _, fill = map_pair_cells(st, row, pair)
                put_tile(TEXT0 + slot, pair_tile(cgb, a, b, 0, 0))
            for row in range(32):
                for col in range(32):
                    tid, at = 0, 0
                    if row < 4 and col < 20:
                        slot = map_text_slot(row, col)
                        if slot is not None:
                            tid = TEXT0 + slot
                            at = 0 if row < 3 else 1
                    elif 4 <= row < 14 and 2 <= col < 18:
                        tid = PIC0 + data["map_ids"][(row - 4) * 16 + (col - 2)]
                        at = 2
                    elif 14 <= row < 18 and col < 20:
                        idx = (row - 14) * 20 + col
                        tid = DASH0 + idx
                        at = DASH_PAL0 + dash_pal[idx] if cgb else 0
                    put_cell(0x9800 + row * 32 + col, tid, at)
            return tiles, tmap, attr

        # ---- standings / name entry / route view ----
        mode = 0 if cgb else 1
        count = stat_count[route][mode]
        for i in range(count):
            put_tile(23 + i, key_tile(cgb, stat_keys[route][mode][i]))
        for slot in range(22):
            if slot < 3 and preview_field_et is not None:
                old = bytes(st["zp"][0x71:0x74])
                st["zp"][0x71:0x74] = bytes(preview_field_et)
                put_tile(1 + slot, fixed_tile(st, slot, cgb))
                st["zp"][0x71:0x74] = old
            else:
                put_tile(1 + slot, fixed_tile(st, slot, cgb))
        for row in range(32):
            for col in range(32):
                addr = 0x9800 + row * 32 + col
                if row >= 18 or col >= 20:
                    put_cell(addr, 0, 0)
                    continue
                if row == 0:
                    tid = lookup(cgb, route, skey(cgb, 0, col))
                    put_cell(addr, tid, shared_pal[0] if tid else 0)
                elif row == 1:
                    if disq(st):
                        tid = lookup(cgb, route, skey(cgb, 2, col))
                        put_cell(addr, tid, shared_pal[2] if tid else 0)
                    elif 14 <= col <= 16:
                        put_cell(addr, 1 + col - 14, 0)
                    else:
                        tid = lookup(cgb, route, skey(cgb, 1, col))
                        put_cell(addr, tid, shared_pal[1] if tid else 0)
                elif row == 2:
                    tid = lookup(cgb, route, rkey(route, cgb, 0, col))
                    put_cell(addr, tid, route_pal[0] if tid else 0)
                elif row == 3:
                    tid = lookup(cgb, route, rkey(route, cgb, 1, col))
                    put_cell(addr, tid, route_pal[1] if tid else 0)
                elif row < 14:
                    ridx = row - 4
                    have = have_player(st)
                    ae = st["ae"]
                    if have and ridx == ae:
                        if col < 16:
                            put_cell(addr, 4 + col, 3)
                        else:
                            put_cell(addr, 0, 0)
                    else:
                        rec = ridx - 1 if (have and ridx > ae and not preview_no_shift) else ridx
                        rec = min(rec, 9)
                        if col == 0:
                            key = skey(cgb, 11, ridx)
                            tid = lookup(cgb, route, key)
                            put_cell(addr, tid, shared_pal[11] if tid else 0)
                        elif col < 16:
                            key = rkey(route, cgb, 2 + rec, col)
                            tid = lookup(cgb, route, key)
                            put_cell(addr, tid, route_pal[2] if tid else 0)
                        else:
                            put_cell(addr, 0, 0)
                elif row == 14:
                    if date_row(st):
                        if 7 <= col <= 8:
                            tid = lookup(cgb, route, skey(cgb, 3, col))
                            put_cell(addr, tid, shared_pal[3] if tid else 0)
                        elif 10 <= col <= 12:
                            put_cell(addr, 20 + col - 10, 5)
                        else:
                            put_cell(addr, 0, 0)
                    else:
                        put_cell(addr, 0, 0)
                else:
                    variant = prompt_variant(st, row, prompt_override)
                    if 1 <= variant <= 7:
                        slot = 4 + variant - 1
                        key = skey(cgb, slot, col)
                        tid = lookup(cgb, route, key)
                        put_cell(addr, tid, shared_pal[slot] if tid else 0)
                    else:
                        put_cell(addr, 0, 0)
        return tiles, tmap, attr

    return {"pair_tile": pair_tile, "key_tile": key_tile, "lookup": lookup, "build": build,
            "fixed_tile": fixed_tile, "prompt_variant": prompt_variant,
            "map_text_tile": lambda st, slot, cgb: pair_tile(cgb, *map_pair_cells(
                st, *map_slot_pos(slot))[:2], 0, 0)}


# --------------------------------------------------------------------------- pixel renderer
def rgb555_word(w):
    return ((w & 31) << 3, ((w >> 5) & 31) << 3, ((w >> 10) & 31) << 3)


def render_pixels(data, cgb, tiles, tmap, attr, kind, markers=None, unmask_la=False):
    """Render the reference image.  markers (expected_markers(...)) overlays the 8x16 map marker
    sprites; unmask_la restores the accepted static map mockup's baked visited-city crosses for
    the preview comparison only (runtime data has them masked to white)."""
    from PIL import Image
    im = Image.new("RGB", (160, 144))
    px = im.load()
    if cgb:
        pals = data["pal_map"] if kind == 0 else data["pal_stand"]
        pal_rgb = [[rgb555_word(w) for w in p] for p in pals]
    for ty in range(18):
        for tx in range(20):
            cell = ty * 32 + tx
            tid = tmap[cell]
            base = tid * 16
            if cgb:
                pal = pal_rgb[attr[cell] & 7]
            for y in range(8):
                lo = tiles[base + y * 2]
                hi = tiles[base + y * 2 + 1]
                for x in range(8):
                    v = ((lo >> (7 - x)) & 1) | (((hi >> (7 - x)) & 1) << 1)
                    if cgb:
                        col = pal[v]
                    else:
                        col = G.SHADES_RGB[v]
                    px[tx * 8 + x, ty * 8 + y] = col
    if kind == 0 and unmask_la:
        for x, y, old, _new in data.get("map_mask_cells", []):
            if cgb:
                col = rgb555_word(data["pal_map"][2][old])
            else:
                col = G.SHADES_RGB[data["map_shade"][old]]
            px[16 + x, 32 + y] = col
    if kind == 0 and markers is not None:
        mt = markers["marker_tiles"]
        obj_pal = markers["obj_pal"]
        obp0 = markers["obp0"]
        covered = set()
        for slot in range(40):
            oy, ox, tile, _attr = markers["oam"][slot * 4:slot * 4 + 4]
            if not (0 < oy < 160 and 0 < ox < 168):
                continue
            top = tile & 0xFE
            if not (234 <= top <= 238 and (top - 234) % 2 == 0):
                continue
            for row in range(8):                 # top 8x8 tile of the 8x16 marker object
                base = (top - 234) * 16 + row * 2
                lo, hi = mt[base], mt[base + 1]
                for col in range(8):
                    v = ((lo >> (7 - col)) & 1) | (((hi >> (7 - col)) & 1) << 1)
                    if v == 0:
                        continue
                    xx, yy = ox - 8 + col, oy - 16 + row
                    if not (0 <= xx < 160 and 0 <= yy < 144) or (xx, yy) in covered:
                        continue
                    covered.add((xx, yy))
                    if cgb:
                        px[xx, yy] = rgb555_word(obj_pal[v])
                    else:
                        px[xx, yy] = DMG_SHADES_RGB[(obp0 >> (2 * v)) & 3]
    return im


def img_data(im):
    return list(im.convert("RGB").getdata())


def diff_images(a, b):
    da, db = img_data(a), img_data(b)
    diffs = [(i % 160, i // 160) for i in range(len(da)) if da[i] != db[i]]
    return diffs


# --------------------------------------------------------------------------- fixtures
STATUS_RAW = {
    0: "  NORMAL ROAD CONDITIONS AHEAD  ",
    1: "......  SELECT NEXT CITY  ......",
    2: "   SELECT CROSS COUNTRY ROUTE   ",
    3: "..... SELECT STARTING TIME .....",
    4: " YOU ARE NOW IN 11TH PLACE BEHIN",
    5: " DISQUALIFIED: TIME HAS RUN OUT ",
    6: "RACE COMPLETED: CONGRATULATIONS!",
    7: " " * 32,
    8: "  SNOW WARNING: ICY ROAD AHEAD  ",
    9: "FOG WARNING: LIMITED VISIBILITY ",
    10: ". WARNING: THIS ROAD CONDEMNED! ",
    11: " RAIN ALERT: WET,SLIPPERY ROAD! ",
    12: ". WARNING: STEERING TEST AHEAD .",
    13: ".ROAD CONSTRUCTION: LANES CLOSED",
}


def internal(c):
    o = ord(c)
    return (o - 0x20) if o < 0x60 else o


def field13(text):
    out = [internal(c) for c in text]
    assert len(out) <= 13
    return out + [0] * (13 - len(out))


def status_line(idx):
    s = STATUS_RAW[idx][:32].ljust(32)
    return [internal(c) for c in s]


def name_glyphs(text):
    out = [G.GLYPH.get(c, 0) for c in text]
    return out + [0] * (21 - len(out))


def glyphs_of(text):
    return [G.GLYPH[c] for c in text]


def name_with_date(text):
    out = name_glyphs(text)
    out[17:21] = [44, 44, 45, 45]
    return out


STATE_KEYS = ("screen", "route", "ae", "phase", "cur", "ch", "view", "final_action",
              "status_idx", "place", "zp02", "zp6e", "zp71", "mph", "from", "to", "status", "name",
              "dfrom", "dto", "visited", "theme", "dash_vals")


def with_cgb(st, cgb):
    d = {k: st[k] for k in STATE_KEYS}
    d["cgb"] = cgb
    return norm(**d)


def mk_state(**kw):
    st = dict(kind=0, cgb=1, screen=0, route=1, ae=2, phase=0, cur=21, ch=0, view=1,
              final_action=0, status_idx=0, place=0, zp02=0,
              zp6e=[0, 0, 0], zp71=[0, 0, 0], mph=[0x10, 0x10, 0x10],
              dfrom=12, dto=9, visited=[0, 0, 0, 0], theme=0, dash_vals=list(DASH_DAY_MOCKUP),
              **{"from": [0] * 13, "to": [0] * 13, "status": [0] * 32, "name": [0] * 21})
    st.update(kw)
    zp = bytearray(256)
    st["zp"] = zp
    return st


def finish_state(st):
    """Pack the state arrays into the zp image used by the reference fields."""
    zp = bytearray(256)
    zp[0x02] = st["zp02"]
    zp[0x6E:0x71] = bytes(st["zp6e"])
    zp[0x71:0x74] = bytes(st["zp71"])
    st["zp"] = zp
    return st


# state keys used by reference: screen/route/ae/phase/cur/ch/view/final_action/status_idx/place/
# zp02/zp6e/zp71/mph/from/to/status/name
def norm(**kw):
    st = mk_state(**kw)
    st["zp6e"] = list(kw.get("zp6e", [0, 0, 0]))
    st["zp71"] = list(kw.get("zp71", [0, 0, 0]))
    st["mph"] = list(kw.get("mph", [0x10, 0x10, 0x10]))
    return finish_state(st)


def visit_mask(*cities):
    b = [0, 0, 0, 0]
    for c in cities:
        b[c >> 3] |= 1 << (c & 7)
    return b


def fixtures():
    """(name, cgb, kind, state, preview_override or None)."""
    out = []

    def add(name, cgb, kind, st, override=None):
        out.append((name, cgb, 1 if kind else 0, st, override))

    # ---- map screen ----
    def map_state(**kw):
        d = dict(screen=0, route=1, status_idx=0, place=1,
                 dfrom=12, dto=9, visited=visit_mask(12),
                 zp71=[0x00, 0x00, 0x21], mph=[0x13, 0x10, 0x12],
                 **{"from": field13("LOS ANGELES"), "to": field13("ST. LOUIS")})
        d.update(kw)
        return norm(**d)

    for cgb in (1, 0):
        add("map_mockup_%s" % ("gbc" if cgb else "dmg"), cgb, 0, map_state())
    add("map_digits2", 1, 0, map_state(zp71=[0x01, 0x23, 0x45], mph=[0x10, 0x14, 0x17],
                                      dfrom=3, dto=24, visited=visit_mask(3),
                                      **{"from": field13("CHICAGO"), "to": field13("MIAMI")}))
    add("map_cond_snow", 1, 0, map_state(status_idx=8, place=4, status=status_line(8)))
    add("map_cond_fog_dmg", 0, 0, map_state(status_idx=9, place=4, status=status_line(9)))
    add("map_rank10", 1, 0, map_state(place=10))
    add("map_rank11_dmg", 0, 0, map_state(place=11, status_idx=3, status=status_line(3)))
    add("map_status_time", 1, 0, map_state(place=0, status_idx=3, status=status_line(3)))
    add("map_status_next", 1, 0, map_state(place=0, status_idx=1, status=status_line(1)))
    add("map_status_race", 1, 0, map_state(status_idx=6, status=status_line(6)))
    add("map_status_disq", 1, 0, map_state(place=0, status_idx=5, status=status_line(5)))
    add("map_status_rain", 1, 0, map_state(status_idx=11, status=status_line(11)))
    add("map_long_city", 1, 0, map_state(dfrom=6, dto=17, visited=visit_mask(6, 12),
                                         **{"from": field13("SAN FRANCISCO"),
                                            "to": field13("WASHINGTON")}))
    add("map_short_city_dmg", 0, 0, map_state(dfrom=25, dto=19, visited=visit_mask(19),
                                              **{"from": field13("U.S."),
                                                 "to": field13("EL PASO")}))

    # dynamic marker states (length is the platform frame counter ZP(0x02)): leg 0 with LA marked,
    # all four arrow/ring brightness phases, a multi-leg state with several visited crosses and a
    # new FROM/TO pair, and race-completed (status index 6 -> destination arrow hidden).
    for cgb in (1, 0):
        tag = "gbc" if cgb else "dmg"
        add("map_mark_leg0_" + tag, cgb, 0, map_state(dfrom=12, dto=9, visited=visit_mask(12),
                                                      zp02=0))
        add("map_mark_phase4_" + tag, cgb, 0, map_state(dfrom=12, dto=9, visited=visit_mask(12),
                                                        zp02=4))
        add("map_mark_phase8_" + tag, cgb, 0, map_state(dfrom=12, dto=9, visited=visit_mask(12),
                                                        zp02=8))
        add("map_mark_phase12_" + tag, cgb, 0, map_state(dfrom=12, dto=9, visited=visit_mask(12),
                                                         zp02=12))
        add("map_mark_phase254_" + tag, cgb, 0, map_state(dfrom=12, dto=9, visited=visit_mask(12),
                                                          zp02=254))
        add("map_mark_all_visited_" + tag, cgb, 0, map_state(dfrom=12, dto=9,
                                                             visited=visit_mask(*range(25)), zp02=6))
        add("map_mark_after_" + tag, cgb, 0,
            map_state(dfrom=9, dto=3, visited=visit_mask(12, 6, 7, 8, 14, 9), zp02=2,
                      **{"from": field13("ST. LOUIS"), "to": field13("CHICAGO")}))
        add("map_mark_complete_" + tag, cgb, 0,
            map_state(status_idx=6, place=0, status=status_line(6), dfrom=9, dto=3,
                      visited=visit_mask(12, 6, 7, 8, 14, 9, 3), zp02=4,
                      **{"from": field13("ST. LOUIS"), "to": field13("CHICAGO")}))
    add("map_mark_invalid_dst_gbc", 1, 0, map_state(dfrom=12, dto=26, visited=visit_mask(12)))
    add("map_mark_empty_visited_gbc", 1, 0, map_state(dfrom=12, dto=9, visited=[0, 0, 0, 0]))

    # live map dashboard: value variants and day/night themes.  The default map fixtures use the
    # day mockup values, so their dashboard is the accepted static dashboard; these fixtures move
    # the renderer variable indices (fuel marker/low-fuel blink, radar/flash phase, needles, digits,
    # odometer strip, night base cells).
    def dv(base=DASH_DAY_MOCKUP, **kw):
        v = list(base)
        for k, n in kw.items():
            v[DASH_IDX[k]] = n
        return v

    dash_sets = [
        ("fuel_low", dict(theme=0, dash_vals=dv(fuel=4, lowfuel=1))),
        ("radar_blink", dict(theme=0, dash_vals=dv(radar=1, blink=0))),
        ("needles", dict(theme=0, dash_vals=dv(rpm=20, mph=12))),
        ("digits", dict(theme=0, dash_vals=dv(timer0=9, timer1=3, timer2=7, timer3=2,
                                               mph0=0, mph1=7, mph2=5))),
        ("odo", dict(theme=0, dash_vals=dv(odo0=0, odo1=10, odo2=20, odo3=30))),
        ("night", dict(theme=1, dash_vals=list(DASH_NIGHT_MOCKUP))),
        ("night_odo", dict(theme=1, dash_vals=dv(DASH_NIGHT_MOCKUP, odo0=0, odo1=10, odo2=20, odo3=30))),
    ]
    for cgb in (1, 0):
        tag = "gbc" if cgb else "dmg"
        for label, kw in dash_sets:
            add("map_dash_%s_%s" % (label, tag), cgb, 0, map_state(**kw))

    # ---- final standings / name entry / route view ----
    def stand_state(**kw):
        d = dict(screen=1, route=1, ae=2, phase=3, cur=21, ch=0, view=1, final_action=0,
                 status_idx=0, place=0, zp71=[0x00, 0x20, 0x30], mph=[0x11, 0x13, 0x16],
                 name=name_with_date("MIKE"))
        d.update(kw)
        return norm(**d)

    # preview override: the "list" mockup has CONGRATULATIONS/TYPE IN NAME AND DATE on rows 15/16
    # and no PRESS START row 17 (the runtime phase 3 also shows row 17; see mockup comparison)
    def list_preview(row):
        if row == 15:
            return 3
        if row == 16:
            return 4
        if row == 17:
            return 0
        return None

    for cgb in (1, 0):
        add("list_mockup_%s" % ("gbc" if cgb else "dmg"), cgb, 1,
            stand_state(phase=3), list_preview if cgb else list_preview)
    add("list_runtime_gbc", 1, 1, stand_state(phase=3))
    add("list_runtime_dmg", 0, 1, stand_state(phase=3))
    add("entry_mockup_gbc", 1, 1, stand_state(phase=1, cur=3, ch=G.GLYPH["E"]))
    add("entry_rank1_mockup_gbc", 1, 1, stand_state(phase=1, ae=0, cur=3, ch=G.GLYPH["E"],
                                                     zp71=[0x00, 0x19, 0x18],
                                                     mph=[0x11, 0x14, 0x15]))
    add("entry_cursor_date_gbc", 1, 1, stand_state(phase=0, cur=19, ch=27))
    add("entry_cursor_date_dmg", 0, 1, stand_state(phase=0, cur=19, ch=27))
    add("entry_cursor_date_blink", 1, 1, stand_state(phase=0, cur=20, ch=35, zp02=8))
    add("entry_cursor_name_blink", 1, 1, stand_state(phase=0, cur=16, ch=25, zp02=8))
    add("entry_phase0_gbc", 1, 1, stand_state(phase=0, cur=0, ch=0, name=[0] * 21))
    add("entry_phase0_cursor", 1, 1, stand_state(phase=0, cur=3, ch=G.GLYPH["E"]))
    add("entry_phase2_gbc", 1, 1, stand_state(phase=2, cur=21, ch=0))
    add("entry_phase2_dmg", 0, 1, stand_state(phase=2, cur=21, ch=0, zp02=8))
    add("entry_date_digits_gbc", 1, 1, stand_state(phase=3, cur=21, ch=0))
    add("entry_date_digits_dmg", 0, 1, stand_state(phase=3, cur=21, ch=0))
    st = stand_state(phase=3, cur=21, ch=0)
    st["name"] = list(st["name"])
    st["name"][17:21] = [31, 34, 29, 35]      # 4 7 / 2 8 entered
    for cgb in (1, 0):
        add("date_entered_%s" % ("gbc" if cgb else "dmg"), cgb, 1, st)
    add("route_mockup_gbc", 1, 1, stand_state(screen=2, view=1, final_action=2, phase=3))
    add("route_real_gbc", 1, 1, stand_state(screen=2, view=1, final_action=0, phase=3))
    add("route_real_dmg", 0, 1, stand_state(screen=2, view=1, final_action=0, phase=3))
    for r in (2, 3, 4):
        add("route_view_r%d_gbc" % r, 1, 1, stand_state(screen=2, view=r, final_action=0, phase=3))
    add("route_preview_r2_gbc", 1, 1, stand_state(screen=2, view=2, final_action=2, ae=1, phase=3))
    add("route_preview_r4_dmg", 0, 1, stand_state(screen=2, view=4, final_action=2, ae=7, phase=3))
    add("disq_gbc", 1, 1, stand_state(ae=10, phase=3, final_action=3, status_idx=5))
    add("disq_dmg", 0, 1, stand_state(ae=10, phase=3, final_action=3, status_idx=5))
    add("rank1_gbc", 1, 1, stand_state(ae=0, phase=3, cur=21))
    add("rank10_gbc", 1, 1, stand_state(ae=9, phase=3, cur=21))
    add("rank10_dmg", 0, 1, stand_state(ae=9, phase=3, cur=21))
    add("tour_mockup_gbc", 1, 1, stand_state(route=4, ae=0, phase=3, cur=21,
                                             zp6e=[0x00, 0x27, 0x99],
                                             zp71=[0x00, 0x26, 0x39]), list_preview)
    add("tour_runtime_gbc", 1, 1, stand_state(route=4, ae=0, phase=3, cur=21,
                                              zp6e=[0x00, 0x27, 0x99],
                                              zp71=[0x00, 0x26, 0x39]))
    add("tour_runtime_dmg", 0, 1, stand_state(route=4, ae=0, phase=3, cur=21,
                                              zp6e=[0x00, 0x27, 0x99],
                                              zp71=[0x00, 0x26, 0x39]))
    add("tour_5digit_gbc", 1, 1, stand_state(route=4, ae=3, phase=3, cur=21,
                                             zp6e=[0x01, 0x23, 0x45],
                                             zp71=[0x09, 0x59, 0x59]))
    add("route4_final_r3_gbc", 1, 1, stand_state(route=4, ae=2, phase=3, cur=21,
                                                 zp6e=[0x00, 0x27, 0x99],
                                                 zp71=[0x00, 0x26, 0x39]))
    add("name_punct_gbc", 1, 1, stand_state(phase=0, cur=8, ch=37,
                                            name=name_with_date("J.R. E-1")))
    add("name_full_dmg", 0, 1, stand_state(phase=0, cur=16, ch=38,
                                           name=name_with_date("ABCDEFGHIJKLMNOPQ")))
    # route 2/3 default tables in final standings (all rows static)
    add("route2_list_gbc", 1, 1, stand_state(route=2, ae=4, phase=3, cur=21))
    add("route3_list_dmg", 0, 1, stand_state(route=3, ae=7, phase=3, cur=21))
    return out


# --------------------------------------------------------------------------- host check
def compile_c():
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_screens.c", ROOT / "src" / "gb" / "screens.c",
            ROOT / "src" / "gb" / "gen" / "screen_data.c", ROOT / "src" / "gb" / "gen" / "screen_pat.c",
            ROOT / "src" / "gb" / "screen_dash.c", ROOT / "src" / "gb" / "gen" / "screen_dash_data.c"]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-Wno-unknown-pragmas", "-I" + str(ROOT / "src" / "gb"),
           "-I" + str(ROOT / "src" / "gb" / "game"), *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def write_vectors(data, ref, fx):
    recs = []
    for name, cgb, kind, st, _ov in fx:
        tiles, tmap, attr = ref["build"](st, cgb, kind)
        mk = expected_markers(st, cgb, kind)
        recs.append((st, cgb, kind, bytes(tiles), bytes(tmap), bytes(attr), mk))
    with open(VECTORS, "wb") as fh:
        fh.write(b"GBS1" + struct.pack("<I", len(recs)))
        for st, cgb, kind, tiles, tmap, attr, mk in recs:
            fh.write(state_bytes(st))
            fh.write(bytes([cgb, kind, 0, 0]))
            fh.write(tiles)
            fh.write(tmap)
            fh.write(attr)
            fh.write(mk["oam"])
            fh.write(struct.pack("<4H", *mk["obj_pal"]))
            fh.write(bytes([mk["obp0"]]))
            fh.write(mk["marker_tiles"])
    return len(recs)


def compare_mockups(data, ref):
    from PIL import Image
    shots = ROOT / "shots" / "gb_screens"
    fx = fixtures()
    byname = {name: (cgb, kind, st, ov) for name, cgb, kind, st, ov in fx}
    report = {"cases": {}}

    def check(name, shot, override=None, cgb_override=None, kind_override=None):
        cgb, kind, st, ov = byname[name]
        if cgb_override is not None:
            cgb = cgb_override
        if kind_override is not None:
            kind = kind_override
        if override is not None:
            ov = override
        tiles, tmap, attr = ref["build"](st, cgb, kind, ov)
        # accepted static mockups predate the dynamic sprites and have the NES-cl_map visited
        # crosses baked in: preview with no markers and with the masked baked crosses restored
        im = render_pixels(data, cgb, tiles, tmap, attr, kind, unmask_la=True)
        ref_im = Image.open(shots / shot).convert("RGB")
        diffs = diff_images(im, ref_im)
        report["cases"][name] = {"mockup": shot, "pixels": len(diffs), "diff": diffs[:40],
                                 "diff_pixels_list": diffs}
        return diffs, im

    # map GBC: runtime fixture equals the mockup.  DMG: the mockup's dashboard was mapped with the
    # design to_dmg() default (unknown colours -> shade 2); the runtime uses the accepted DMG
    # dashboard tiles, checked against the accepted DMG driving mockup below.
    check("map_mockup_gbc", "gb_map_gbc.png")
    check_dmg_map = True
    if check_dmg_map:
        cgb, kind, st, ov = byname["map_mockup_dmg"]
        tiles, tmap, attr = ref["build"](st, cgb, kind)
        im = render_pixels(data, cgb, tiles, tmap, attr, kind, unmask_la=True)
        diffs = diff_images(im, Image.open(shots / "gb_map_dmg.png").convert("RGB"))
        rows = sorted({y for _x, y in diffs})
        report["cases"]["map_mockup_dmg_vs_mockup"] = {
            "mockup": "gb_map_dmg.png", "pixels": len(diffs), "diff": diffs[:40],
            "note": "mockup dashboard mapped with to_dmg() default shade 2; runtime uses the accepted "
                    "DMG dashboard; diffs only in rows 112..143" if all(y >= 112 for y in rows) else
                    "unexpected diffs outside the dashboard"}
        acc = Image.open(ROOT / "shots" / "gb_mockups" / "gb_dmg_driving_day.png").convert("RGB")
        dash_ok = 0
        for y in range(112, 144):
            for x in range(160):
                if im.getpixel((x, y)) == acc.getpixel((x, y)):
                    dash_ok += 1
        report["cases"]["map_mockup_dmg_dashboard_vs_accepted_driving"] = {
            "pixels": 32 * 160 - dash_ok,
            "note": "DMG map dashboard rows vs shots/gb_mockups/gb_dmg_driving_day.png"}
    # standings previews: the mockup tool replaced the player row in place (no standings-insert
    # shift), hardcoded the field line to 020:30, and omitted PRESS START TO EXIT on row 17.  The
    # preview override applies those documented mockup simplifications; the runtime (host vectors)
    # follows the flow insert shift and shows the live ET / row 17.
    no_any = lambda row: 3 if row == 15 else (4 if row == 16 else (0 if row == 17 else None))
    fm = dict(prompt_override=no_any, preview_no_shift=True, preview_field_et=[0x00, 0x20, 0x30])

    def check_preview(name, shot, **kw):
        cgb, kind, st, ov = byname[name]
        tiles, tmap, attr = ref["build"](st, cgb, kind, **kw)
        im = render_pixels(data, cgb, tiles, tmap, attr, kind, unmask_la=True)
        diffs = diff_images(im, Image.open(shots / shot).convert("RGB"))
        report["cases"][name] = {"mockup": shot, "pixels": len(diffs), "diff": diffs[:40],
                                 "diff_pixels_list": diffs}
        return diffs

    fm_plain = dict(preview_no_shift=True, preview_field_et=[0x00, 0x20, 0x30])
    check_preview("list_mockup_gbc", "gb_standings_gbc.png", **fm)
    check_preview("list_mockup_dmg", "gb_standings_dmg.png", **fm)
    check_preview("entry_mockup_gbc", "gb_standings_entry_gbc.png", **fm_plain)
    check_preview("entry_rank1_mockup_gbc", "gb_standings_entry_rank1_gbc.png", **fm_plain)
    check_preview("route_mockup_gbc", "gb_route_gbc.png", **fm_plain)
    check_preview("tour_mockup_gbc", "gb_standings_tour_gbc.png", **fm)
    # runtime list (with PRESS START row 17) vs the mockup: exact difference report
    cgb, kind, st, ov = byname["list_runtime_gbc"]
    tiles, tmap, attr = ref["build"](st, cgb, kind)
    im = render_pixels(data, cgb, tiles, tmap, attr, kind, unmask_la=True)
    diffs = diff_images(im, Image.open(shots / "gb_standings_gbc.png").convert("RGB"))
    report["cases"]["list_runtime_gbc_vs_mockup"] = {
        "mockup": "gb_standings_gbc.png", "pixels": len(diffs), "diff": diffs[:40],
        "note": "preview overrides: mockups replace the player row in place (the runtime follows the "
                "flow's standings-insert shift, so rows below the player differ), hardcode the field "
                "line ET to 020:30, and omit PRESS START TO EXIT on row 17; runtime phase 3 adds row 17"}
    return report


# --------------------------------------------------------------------------- test cases for Gearboy
def write_test_cases(data, ref, fx):
    cases = []
    byname = {name: (cgb, kind, st, ov) for name, cgb, kind, st, ov in fx}
    REFS.mkdir(parents=True, exist_ok=True)

    def emit(name, cgb, kind, st, override=None, extra=None):
        tiles, tmap, attr = ref["build"](st, cgb, kind, override)
        im = render_pixels(data, cgb, tiles, tmap, attr, kind,
                           markers=expected_markers(st, cgb, kind))
        png = REFS / (name + ".png")
        im.save(png)
        case = {"name": name, "cgb": cgb, "kind": kind, "state": state_bytes(st).hex(),
                "png": str(png.relative_to(ROOT)).replace("\\", "/")}
        if extra:
            case.update(extra)
        cases.append(case)
        return case

    def ref_png(name, cgb, kind, st, override=None):
        tiles, tmap, attr = ref["build"](st, cgb, kind, override)
        im = render_pixels(data, cgb, tiles, tmap, attr, kind,
                           markers=expected_markers(st, cgb, kind))
        png = REFS / (name + ".png")
        im.save(png)
        return str(png.relative_to(ROOT)).replace("\\", "/")

    # stable runtime states for the Gearboy checks (phase 1/2 are transient prompt handshake phases;
    # the preview-only prompt overrides used for the mockup comparison are not runtime states)
    emit("gbc_map", 1, 0, byname["map_mockup_gbc"][2])
    emit("dmg_map", 0, 0, byname["map_mockup_dmg"][2])
    emit("gbc_list", 1, 1, byname["list_runtime_gbc"][2])
    emit("dmg_list", 0, 1, byname["list_runtime_dmg"][2])
    emit("gbc_entry", 1, 1, byname["entry_phase0_cursor"][2])
    emit("dmg_entry", 0, 1, with_cgb(byname["entry_phase0_cursor"][2], 0))
    emit("gbc_route", 1, 1, byname["route_mockup_gbc"][2])
    emit("dmg_route", 0, 1, with_cgb(byname["route_mockup_gbc"][2], 0))
    emit("gbc_disq", 1, 1, byname["disq_gbc"][2])
    emit("gbc_tour", 1, 1, byname["tour_runtime_gbc"][2])
    emit("dmg_tour", 0, 1, byname["tour_runtime_dmg"][2])
    emit("gbc_cond", 1, 0, byname["map_cond_snow"][2])
    # live dashboard variants (both machines): fuel marker/low fuel, radar/blink, needles,
    # digits, odometer strip, night base cells, night odometer (tests the renderer's night cell-70
    # fallback and the day/night base slots)
    for label in ("fuel_low", "radar_blink", "needles", "digits", "odo", "night", "night_odo"):
        emit("gbc_dash_" + label, 1, 0, byname["map_dash_" + label + "_gbc"][2])
        emit("dmg_dash_" + label, 0, 0, byname["map_dash_" + label + "_dmg"][2])

    # dynamic map markers: GBC + DMG at leg 0 (LA start/destination), after several legs
    # (visited crosses, new FROM/TO), race completed (status 6 -> destination arrow hidden) and
    # the arrow/ring flash phases.  The leg-0 cases also update the flow state without re-entering
    # the screen (full state poke + g_flow_tx_dirty), proving the per-frame marker rebuild and the
    # text refresh.
    for cgb, tag in ((1, "gbc"), (0, "dmg")):
        st_leg0 = byname["map_mark_leg0_" + tag][2]
        st_after = byname["map_mark_after_" + tag][2]
        st_complete = byname["map_mark_complete_" + tag][2]
        png_after = ref_png(tag + "_mark_leg0_update_after", cgb, 0, st_after)
        png_complete = ref_png(tag + "_mark_leg0_complete_after", cgb, 0, st_complete)
        emit(tag + "_mark_leg0", cgb, 0, st_leg0, extra={"stages": [
            {"name": "after_legs", "state": state_bytes(st_after).hex(),
             "writes": {"g_flow_tx_dirty": "01"}, "frames": 90, "png": png_after},
            {"name": "race_complete", "state": state_bytes(st_complete).hex(),
             "writes": {"g_flow_tx_dirty": "01"}, "frames": 90, "png": png_complete},
        ]})
        emit(tag + "_mark_after", cgb, 0, st_after)
        emit(tag + "_mark_complete", cgb, 0, st_complete)
        emit(tag + "_mark_phase4", cgb, 0, byname["map_mark_phase4_" + tag][2])
        emit(tag + "_mark_phase8", cgb, 0, byname["map_mark_phase8_" + tag][2])
    emit("gbc_mark_invalid_dst", 1, 0, byname["map_mark_invalid_dst_gbc"][2])
    emit("gbc_mark_empty_visited", 1, 0, byname["map_mark_empty_visited_gbc"][2])

    # prompt handshake: phase 0 -> the test writes phase 1; the C frame function must step the flow
    # (1 -> 2 -> 3 via gb_stand_prompt_drawn), queue PRESS START + CONGRATULATIONS/TYPE, and end in
    # the phase-3 layout.
    st0 = byname["entry_phase0_cursor"][2]
    st3 = with_cgb(st0, 1)
    st3 = norm(**{**{k: st0[k] for k in STATE_KEYS}, "phase": 3})
    after_png = ref_png("gbc_prompt_progress_after", 1, 1, st3)
    emit("gbc_prompt_progress", 1, 1, st0, extra={"stages": [{
        "name": "prompt_handshake", "writes": {"g_stand_phase": "01"}, "frames": 24,
        "png": after_png}]})

    # map text dirty update: ET/MPH/FROM/TO/status change, g_flow_tx_dirty = 1, no screen re-enter.
    st_old = byname["map_mockup_gbc"][2]
    st_new = byname["map_digits2"][2] if "map_digits2" in byname else None
    if st_new is None:
        st_new = st_old
    after_map = ref_png("gbc_map_update_after", 1, 0, st_new)
    emit("gbc_map_update", 1, 0, st_old, extra={"stages": [{
        "name": "text_dirty", "state": state_bytes(st_new).hex(),
        "writes": {"g_flow_tx_dirty": "01"}, "frames": 30, "png": after_map}]})

    # cursor blink: flip ZP(0x02) bit 3, the inverse cursor cell must be rewritten
    st_blink = norm(**{**{k: st0[k] for k in STATE_KEYS}, "zp02": 8})
    after_blink = ref_png("gbc_cursor_blink_after", 1, 1, st_blink)
    emit("gbc_cursor_blink", 1, 1, st0, extra={"stages": [{
        "name": "blink_off", "state": state_bytes(st_blink).hex(),
        "writes": {}, "frames": 8, "png": after_blink}]})

    (BUILD / "test_cases.json").write_text(json.dumps(cases, indent=1) + "\n")
    return cases


def main() -> int:
    args = sys.argv[1:]
    data = G.build()
    # extra generated bytes the reference pixel renderer needs
    data["map_tiles_gbc_bytes"] = []
    for idx in data["map_tiles_idx"]:
        out = bytearray()
        for y in range(8):
            lo = hi = 0
            for x in range(8):
                v = idx[y][x]
                lo = (lo << 1) | (v & 1)
                hi = (hi << 1) | ((v >> 1) & 1)
            out += bytes((lo, hi))
        data["map_tiles_gbc_bytes"].append(bytes(out))
    ref = build_ref(data)
    fx = fixtures()
    if "--no-build" not in args:
        compile_c()
        n = write_vectors(data, ref, fx)
        print(f"vectors: {n} records ({len(fx)} fixtures x cgb/kind)")
        r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
        sys.stdout.write(r.stdout)
        if r.stderr:
            sys.stderr.write(r.stderr)
        if r.returncode != 0:
            print("SCREENS HOST CHECK FAILED")
            return 1
    if "--no-mockups" not in args:
        rep = compare_mockups(data, ref)
        (BUILD / "mockup_compare.json").write_text(json.dumps(rep, indent=1) + "\n")
        bad = 0
        allowed_nonzero = ("list_runtime_gbc_vs_mockup", "map_mockup_dmg_vs_mockup")
        for name, c in rep["cases"].items():
            shot = c.get("mockup", "-")
            print(f"  {name:42s} {shot:36s} diff {c['pixels']}")
            if name == "map_mockup_dmg_dashboard_vs_accepted_driving":
                if c["pixels"] != 0:
                    bad += 1
            elif name not in allowed_nonzero and c["pixels"] != 0:
                bad += 1
                if c["diff"]:
                    print("    first diff:", c["diff"][:10])
            elif name in allowed_nonzero:
                print("    note:", c.get("note", ""))
        if bad:
            print("MOCKUP COMPARISON FAILED")
            return 1
        print("mockup comparison: all static preview cases pixel-exact with the documented preview "
              "overrides; runtime differences listed in build/gb_screens_impl/mockup_compare.json")
    write_test_cases(data, ref, fx)
    print("SCREENS HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
