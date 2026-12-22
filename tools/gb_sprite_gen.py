#!/usr/bin/env python3
"""GB/GBC driving-screen sprite data generator (1:1 Atari pixels).

    python -I tools/gb_sprite_gen.py gen     # write spr_tiles.h, spr_data.h, spr_pool.c (bank 13),
                                             #   spr_gfx.c (bank 11), spr_coll.c (bank 9); delete the old
                                             #   spr_tiles.c / spr_data.c
    python -I tools/gb_sprite_gen.py --check # verify the generated files are current (+ budgets, no old files)
    python -I tools/gb_sprite_gen.py stats   # counts / tile-slot budget table / output data sizes (JSON)

Everything is derived from the entry load image and the extracted PMG art
(assets/atari/extracted/sprites/index.json, shape pages $90-$9F, player_car.bin, wheels.bin, cloud.bin,
roadside_t*.bin).  No art is redrawn.  The GB screen is 1:1 with the Atari wide-playfield window:
    GB screen y = beam - 73      (rows 0..9 horizon = beam 73..82, 10..111 road = beam 83..184;
                                  beam 70..72 cropped; dashboard rows 112..143)
    GB screen x = colour clock - $30  (visible clocks $30..$CF)
8x16 sprites (tile pairs): each sprite tile = 32 bytes (top 8x8 tile + bottom 8x8 tile, 2bpp row pairs).
Pixel values: 0 transparent, 1 = first Atari colour (P2 / P0), 2 = second (P3 / P1), 3 = single-colour
object (roadside / clouds; CGB palette entry 3, DMG OBP entry 3).

Tile sets.  A set is the list of 8x16 tiles the renderer uploads for one leg state.  Two families:
  * time-of-day sets (TOD): terrain 9..14 x {normal day, normal night, hazard $9D, hazard $9F}
    - selected by gb_spr_set_for_state(); max 69 pairs = 138 8x8 tiles: fits even when the BG
      uses 243 of the 256 BG tile slots (384 - 243 = 141 >= 138).  Normal day<->night needs a
      mid-leg upload of the traffic tile slots.
  * combined leg sets (LEG): terrain 9..14 x {normal (day+night pages), hazard $9D, hazard $9F}
    - like the NES per-leg set: no mid-leg upload, but needs 384 - 2*N BG tile slots
      (max 91 pairs = 182 tiles -> BG <= 202 tiles).
Both families are emitted; the selection functions return the set index.

Shape-id space (256 entries, used by gb_spr_set_map[set][256] -> local 8x16 tile id; 0 = absent):
   0..111  traffic: G*14 + slot*2 + col; G 0..7 (see GROUP_PAGE), slot 0..6 = band; col 0 (and 1
           for double-width shapes)
 112..113  blink-on variant of G1 (page $99, attr-$99) band 0, col 0/1 (the normal G1 band 0 slots
           are the blink-off variant)
 114..119  player car: frame = 2*wheelY + line172 variant (0..5), one tile per frame: the right
           column is the H-flipped left column
 120..125  clouds: obj*3 + (double ? col : 2), obj 0 = P0 (cloud rows 3..8), 1 = P1 (rows 2..8);
           double width = col 0/1, single (fog) = one tile at +2
 126..251  roadside: (type*7 + approach)*2 + col, type 0..8, approach 0..6 (6 = far-dot shape $E4)

Output files (constants at the top of this file; bank numbers are the GB bank plan):
  spr_tiles.h           macros + declarations for the pool arrays (read by gb_spr_upload.c)
  spr_pool.c  bank 13   gb_spr_pool[POOL][32]; gb_spr_set_n[NSETS]; gb_spr_set_tiles[NSETS][MAX]
  spr_data.h            declarations for the arrays below (set map/selectors + colours + collision);
                        gb_spr_hg is declared twice (gb_spr_hg_gfx for sprites.c, gb_spr_hg_coll for
                        collide.c) because the two callers live in different banks
  spr_gfx.c   bank 11   data read by sprites.c: gb_spr_set_map[NSETS][256]; gb_spr_tod_sel[6][4];
                        gb_spr_leg_sel[6][3]; gb_spr_atari555[128]; gb_spr_shade[2][128];
                        gb_spr_obp[2][2]; gb_spr_traffic_first[64]; gb_spr_rs_first[63];
                        gb_spr_rs_double[63]; gb_spr_c3_day[8]; gb_spr_c3_night[8]; gb_spr_c2[5][7];
                        gb_spr_hg_gfx[8]
  spr_coll.c  bank 9    data read by collide.c: gb_spr_coll_p2[16][11]; gb_spr_coll_p3[16][11];
                        gb_spr_coll_h[16]; gb_spr_rs_rows[63][17]; gb_spr_car_p0[13];
                        gb_spr_car_p1[13]; gb_spr_wheels[3][3]; gb_spr_rs_sizem[9];
                        gb_spr_spacing[4]; gb_spr_sizem_tab[8]; gb_spr_hg_coll[8]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import atari_sprite_model as sm   # noqa: E402  (loads the image)
import gb_mockups as GM           # noqa: E402  (DAY_SHADE / NIGHT_SHADE from the accepted mockups)

IMG = sm.IMAGE
GEN = ROOT / "src" / "gb" / "gen"
REPORT = ROOT / "build" / "gb_logic" / "spr_gen_report.json"

# Output file names / ROM banks: change these here if the integration bank plan moves (then regen and
# update the host compile lists).  The bank pragmas are emitted into the .c files.
SPR_TILES_H = "spr_tiles.h"
SPR_DATA_H = "spr_data.h"
SPR_POOL_C = "spr_pool.c"
SPR_POOL_BANK = 13
SPR_GFX_C = "spr_gfx.c"
SPR_GFX_BANK = 11
SPR_COLL_C = "spr_coll.c"
SPR_COLL_BANK = 9
SPR_OBSOLETE = ("spr_tiles.c", "spr_data.c")   # old single-file outputs, deleted by `gen`

TILE_BYTES = 32
N_SHAPES = 256
TRAFFIC_BASE = 0
BLINK_BASE = 112                 # G1 (page $99) band 0 blink-on column 0/1
CAR_BASE = 114                   # 6 frames (the right column is the H-flipped left column)
CLOUD_BASE = 120                 # 6: obj*3 + (double ? col : 2)
RS_BASE = 126                    # 9 types x 7 approaches x 2 columns
TRAFFIC_PAIR0 = 112              # shape ids 0..111: G*14 + slot*2 + col (G 0..7, slot 0..6)
N_CAR, N_CLOUD, N_RS = 6, 6, 126

GROUP_PAGE = [0x97, 0x99, 0x9B, 0x91, 0x93, 0x95, 0x9D, 0x9F]
GROUP_NAME = ["day $97", "day $99", "day $9B", "night $91", "night $93", "night $95", "hazard $9D", "hazard $9F"]
# measured traffic slices (top source offset, bottom source offset), keyed by P2 page
_SL = {
    0x97: {0: (0x42, 0x38), 1: (0x71, 0x6A), 2: (0xA0, 0x9B), 3: (0xAC, 0xA8), 4: (0xD1, 0xCE), 5: (0xD9, 0xD8), 6: (0xDD, 0xDD)},
    0x99: {0: (0x42, 0x38), 1: (0x71, 0x6A), 2: (0xA0, 0x9B), 3: (0xAC, 0xA8), 4: (0xD1, 0xCE), 5: (0xD9, 0xD8), 6: (0xDD, 0xDD)},
    0x9B: {0: (0x42, 0x38), 1: (0x71, 0x6A), 2: (0xA0, 0x9B), 3: (0xAC, 0xA8), 4: (0xD1, 0xCE), 5: (0xD9, 0xD8), 6: (0xDD, 0xDD)},
    0x91: {0: (0x42, 0x38), 1: (0x71, 0x6A), 2: (0xA0, 0x9B), 3: (0xAC, 0xA8), 4: (0xD1, 0xCE), 5: (0xD9, 0xD8), 6: (0xDD, 0xDD)},
    0x93: {0: (0x42, 0x38), 1: (0x71, 0x6B), 2: (0xA0, 0x9B), 3: (0xAC, 0xA8), 4: (0xD1, 0xCE), 5: (0xD9, 0xD8), 6: (0xDD, 0xDD)},
    0x95: {0: (0x42, 0x38), 1: (0x71, 0x6A), 2: (0xA0, 0x9B), 3: (0xAC, 0xA8), 4: (0xD1, 0xCE), 5: (0xD9, 0xD8), 6: (0xDD, 0xDD)},
    0x9D: {0: (0x42, 0x38), 1: (0x71, 0x6A), 2: (0xA0, 0x9B), 3: (0xAB, 0xA8), 4: (0xD1, 0xCF), 5: (0xD9, 0xD8), 6: (0xDD, 0xDD)},
    0x9F: {0: (0x42, 0x3A), 1: (0x71, 0x6C), 2: (0xA0, 0x9C), 3: (0xAC, 0xAA), 4: (0xD1, 0xD0), 5: (0xD9, 0xD9)},
}
ROADSIDE_TYPES = 9
ROADSIDE_APPS = 7               # approaches 0..6 (6 = the far dot shape tab_87F8[6] = $E4)
# DMG reference colours (derived from the accepted mockup shade maps; see the report)
TRAFFIC_SHADE = (0, 0)        # (day, night) shades for the traffic P2 primary colour
ROADSIDE_SHADE = (1, 2)       # day shade of $0A, night shade of $04
CLOUD_COLOUR = (0x0D, 0x09)   # day / night (fog adds $02)
COLPM3_REF = (0x00, 0x02)     # $32 = 0: tab_105B[0] day, tab_1056[0] night
CAR_COLOURS = (0x00, 0x02)    # P0 day / night
CAR_P1_COLOUR = 0x86


# --------------------------------------------------------------------------- helpers
def bits8(b: int):
    return [(b >> (7 - i)) & 1 for i in range(8)]


def expand(row_bits, mult):
    out = []
    for v in row_bits:
        out += [v] * mult
    return out


def tile_bytes(rows):
    """rows: 16 lists of 8 values 0..3 -> 32-byte GB 8x16 tile (top 8x8 then bottom 8x8, row-interleaved)."""
    out = bytearray()
    for tile in range(2):
        for y in range(8):
            r = rows[tile * 8 + y]
            lo = hi = 0
            for x in range(8):
                v = r[x]
                if v & 1:
                    lo |= 0x80 >> x
                if v & 2:
                    hi |= 0x80 >> x
            out += bytes((lo, hi))
    return bytes(out)


def split_columns(pix_rows):
    """pix_rows: list of rows of width 8 or 16 -> list of 16x8 column tile bytes."""
    w = len(pix_rows[0])
    assert w in (8, 16)
    out = []
    for c in range(w // 8):
        rows = [[r[c * 8 + x] for x in range(8)] for r in pix_rows]
        assert len(rows) <= 16, "shape taller than one 8x16 sprite"
        while len(rows) < 16:
            rows.append([0] * 8)
        out.append(tile_bytes(rows[:16]))
    return out


def traffic_shape(G, band, blink_on=False):
    """Pixel rows of traffic shape (G, band); double width for bands 0-1 except G 0/3 ($97/$91)."""
    page = GROUP_PAGE[G]
    hi, lo = _SL[page][band]
    double = band < 2 and G not in (0, 3)
    mult = 2 if double else 1
    rows = []
    for off in range(hi, lo - 1, -1):
        p2 = IMG[page * 256 + off]
        p3 = IMG[(page - 1) * 256 + off]
        if G == 1 and band == 0 and off == 0x3A:
            p2 = 0xC3 if blink_on else 0x00
        a = expand(bits8(p2), mult)
        b = expand(bits8(p3), mult)
        rows.append([1 if x else (2 if y else 0) for x, y in zip(a, b)])
    return rows


def car_shape(wy, r172):
    p0 = list(IMG[0x8CD9:0x8CD9 + 13])
    p1 = list(IMG[0x8CCC:0x8CCC + 13])
    p0[2] = 0xBD if r172 else 0x3C
    for k in range(3):
        p0[10 + k] = IMG[0x947B + 4 * wy + k]
    rows = []
    for i in range(13):
        a = expand(bits8(p0[i]), 2)
        b = expand(bits8(p1[i]), 2)
        rows.append([1 if x else (2 if y else 0) for x, y in zip(a, b)])
    return rows


CLOUD = bytes(IMG[0x10E6:0x10E6 + 9])


def cloud_shape(obj, double):
    """Visible rows: P0 (obj 0) GB rows 0..5 = cloud rows 3..8; P1 (obj 1) GB rows 0..6 = rows 2..8."""
    src = CLOUD[3:9] if obj == 0 else CLOUD[2:9]
    mult = 2 if double else 1
    return [expand([3 if v else 0 for v in bits8(b)], mult) for b in src]


def roadside_raw(t, a):
    src = IMG[0x86F1 + t] << 8 | IMG[0x87F8 + a]
    return bytes(IMG[src:src + 17])


def roadside_double(t, a):
    return a < 2 and IMG[0x10F6 + t] != 0


def roadside_pix(t, a):
    """All 17 pixel rows (width 8 or 16) of the roadside shape; values 0/3."""
    mult = 2 if roadside_double(t, a) else 1
    rows = []
    for b in roadside_raw(t, a):
        row = []
        for k in (3, 2, 1, 0):
            for bit in (1, 0):
                row += [3 if (b >> (2 * k + bit)) & 1 else 0] * mult
        rows.append(row)
    return rows


def roadside_trim(t, a):
    rows = roadside_pix(t, a)
    nz = [i for i, r in enumerate(rows) if any(r)]
    if not nz:
        return [], 0
    return rows[nz[0]:nz[-1] + 1], nz[0]


def bitrev8(b):
    return int(f"{b:08b}"[::-1], 2)


def hflip_tile(tb):
    """Horizontal flip of a 32-byte 8x16 tile (rows are 2bpp: lo byte leftmost bit = pixel 0)."""
    return bytes(bitrev8(b) for b in tb)


def rgb555(c):
    return ((c[0] >> 3) & 31) | (((c[1] >> 3) & 31) << 5) | (((c[2] >> 3) & 31) << 10)


def shade_table(smap, pal_rgb):
    out = []
    for c in pal_rgb:
        s = smap.get(tuple(c))
        if s is None:
            lum = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
            s = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
        out.append(s)
    return out


# --------------------------------------------------------------------------- shape id helpers
def traffic_shape_id(G, slot, col):
    if slot == 7:
        return BLINK_BASE + col            # only G1
    return TRAFFIC_BASE + G * 14 + slot * 2 + col


def car_shape_id(frame, col):
    return CAR_BASE + frame                # both columns use the same tile (col 1 = H flip)


def cloud_shape_id(obj, kind, col):
    # kind 0 = double width (2 columns), 1 = single width (column 0 only)
    return CLOUD_BASE + obj * 3 + (col if kind == 0 else 2)


def rs_shape_id(t, a, col):
    return RS_BASE + (t * ROADSIDE_APPS + a) * 2 + col


def traffic_slot_valid(G, slot):
    if slot == 7:
        return G == 1
    if slot > 6:
        return False
    return slot in _SL[GROUP_PAGE[G]]


def traffic_first_row(G, slot):
    """Rows between the band's first line (source tab_911F[band] - 5, from the projection offset) and
    the first line that actually shows the slice (its measured top source offset, _SL hi).  Only the
    $9D band 3 slice starts one line lower (tab-5 = $AC, slice top $AB), the RE's 'first visible row
    one lower in band 3' case; the OAM builder shifts the sprite down by this many rows."""
    band = 0 if slot == 7 else slot
    tab = IMG[0x911F + band]
    hi, lo = _SL[GROUP_PAGE[G]][band]
    first = (tab - 5 - hi) & 0xFF
    assert 0 <= first <= 1, (G, slot, first)
    return first


def shape_column_tiles():
    """shape id -> 32-byte column tile (one entry per shape id; columns are separate shape ids)."""
    out = {}
    for G in range(8):
        for slot in range(8):
            if not traffic_slot_valid(G, slot):
                continue
            band = 0 if slot == 7 else slot
            rows = traffic_shape(G, band, blink_on=(slot == 7))
            # the measured slice already starts at its first displayed row (traffic_first_row() tells
            # the OAM builder how many band lines above it are skipped)
            cols = split_columns(rows)
            for col, tb in enumerate(cols):
                assert not any(v == 3 for r in rows for v in r)
                out[traffic_shape_id(G, slot, col)] = tb
    for frame in range(6):
        wy, r172 = divmod(frame, 2)
        cols = split_columns(car_shape(wy, r172))
        assert len(cols) == 2
        # the player car art is palindromic in every row: the right column is the H-flipped left
        # column, so one tile serves both (OAM X-flip on the right column).
        assert cols[1] == hflip_tile(cols[0]), f"car frame {frame} is not H-symmetric"
        out[car_shape_id(frame, 0)] = cols[0]
    for obj in range(2):
        for kind in range(2):
            double = kind == 0
            cols = split_columns(cloud_shape(obj, double))
            for col, tb in enumerate(cols):
                out[cloud_shape_id(obj, kind, col)] = tb
    for t in range(ROADSIDE_TYPES):
        for a in range(ROADSIDE_APPS):
            body, _ = roadside_trim(t, a)
            if not body:
                continue
            cols = split_columns(body)
            for col, tb in enumerate(cols):
                out[rs_shape_id(t, a, col)] = tb
    return out


# --------------------------------------------------------------------------- model
def build_model():
    col_tiles = shape_column_tiles()
    # global pool, deterministic order: blank, car, cloud, traffic, roadside (shape-id order in a group)
    pool = [bytes(TILE_BYTES)]
    pool_index = {pool[0]: 0}
    for base, n in ((CAR_BASE, N_CAR), (CLOUD_BASE, N_CLOUD), (TRAFFIC_BASE, TRAFFIC_PAIR0),
                    (BLINK_BASE, 2), (RS_BASE, N_RS)):
        for sid in range(base, base + n):
            if sid in col_tiles and col_tiles[sid] not in pool_index:
                pool_index[col_tiles[sid]] = len(pool)
                pool.append(col_tiles[sid])

    sets = []              # {"tiles": [pool ids], "map": [256 local ids], "_key": tuple(tiles)}

    def shape_ids_for(traffic_groups, terrain):
        # order: car, clouds, roadside, traffic LAST: the day<->night swap then changes only the traffic
        # slots at the end of the set (roadside / car / cloud slots keep their local ids).
        sids = list(range(CAR_BASE, CAR_BASE + N_CAR))
        sids += [s for s in range(CLOUD_BASE, CLOUD_BASE + N_CLOUD) if s in col_tiles]
        for t in (0, 1, 2, 3 + terrain):
            for a in range(ROADSIDE_APPS):
                for col in range(2):
                    sid = rs_shape_id(t, a, col)
                    if sid in col_tiles:
                        sids.append(sid)
        for G in traffic_groups:
            for slot in range(8):
                if not traffic_slot_valid(G, slot):
                    continue
                for col in range(2):
                    sid = traffic_shape_id(G, slot, col)
                    if sid in col_tiles:
                        sids.append(sid)
        return sids

    def make_set(traffic_groups, terrain):
        tiles = [0]
        seen = {pool[0]: 0}
        mp = [0] * N_SHAPES
        for sid in shape_ids_for(traffic_groups, terrain):
            tb = col_tiles[sid]
            if tb not in seen:
                seen[tb] = len(tiles)
                tiles.append(pool_index[tb])
            mp[sid] = seen[tb]
        return {"tiles": tiles, "map": mp}

    def add_set(m):
        key = tuple(m["tiles"])
        for i, ex in enumerate(sets):
            if ex["_key"] != key:
                continue
            ok = True
            for sid in range(N_SHAPES):
                a, b = ex["map"][sid], m["map"][sid]
                if a and b and a != b:
                    ok = False
                    break
            if ok:
                for sid in range(N_SHAPES):
                    if m["map"][sid] and not ex["map"][sid]:
                        ex["map"][sid] = m["map"][sid]
                return i
        sets.append({"tiles": m["tiles"], "map": m["map"], "_key": key})
        return len(sets) - 1

    tod_grp = [(0, 1, 2), (3, 4, 5), (6,), (7,)]
    tod_sel = [[0] * 4 for _ in range(6)]
    for t in range(6):
        for c in range(4):
            tod_sel[t][c] = add_set(make_set(tod_grp[c], t))
    tod_count = len(sets)
    leg_grp = [(0, 1, 2, 3, 4, 5), (6,), (7,)]
    leg_sel = [[0] * 3 for _ in range(6)]
    for t in range(6):
        for c in range(3):
            leg_sel[t][c] = add_set(make_set(leg_grp[c], t))
    leg_count = len(sets) - tod_count
    for s in sets:
        del s["_key"]

    # collision data: raw P2/P3 bytes for bands 0/1, shape index G*2+band
    coll_p2 = [[0] * 11 for _ in range(16)]
    coll_p3 = [[0] * 11 for _ in range(16)]
    coll_h = [0] * 16
    for G in range(8):
        for band in (0, 1):
            page = GROUP_PAGE[G]
            hi, lo = _SL[page][band]
            h = hi - lo + 1
            k = G * 2 + band
            coll_h[k] = h
            for i in range(h):
                off = hi - i
                p2 = IMG[page * 256 + off]
                if G == 1 and band == 0 and off == 0x3A:
                    p2 = 0x00                     # runtime blink replaces this with $C3
                coll_p2[k][i] = p2
                coll_p3[k][i] = IMG[(page - 1) * 256 + off]

    rs_rows = [[0] * 17 for _ in range(63)]
    rs_first = [0] * 63
    rs_double = [0] * 63
    for t in range(9):
        for a in range(ROADSIDE_APPS):
            idx = t * ROADSIDE_APPS + a
            rs_rows[idx] = list(roadside_raw(t, a))
            body, first = roadside_trim(t, a)
            rs_first[idx] = first
            rs_double[idx] = 1 if roadside_double(t, a) else 0

    # palettes
    pal_doc = json.loads((ROOT / "assets" / "gb" / "palettes.json").read_text(encoding="utf-8"))
    pal_rgb = [tuple(int(v) for v in c) for c in pal_doc["atari_palette_rgb"]]
    assert len(pal_rgb) == 128
    atari555 = [rgb555(c) for c in pal_rgb]
    shade_day = shade_table(GM.DAY_SHADE, pal_rgb)
    shade_night = shade_table(GM.NIGHT_SHADE, pal_rgb)

    def obp(c3, c2, c1):                 # nibbles colour3,col2,col1,col0
        return (c3 << 6) | (c2 << 4) | (c1 << 2)

    def sh(theme, colour):               # theme 1 = day, 0 = night
        return (shade_day if theme == 1 else shade_night)[colour >> 1]

    obp_tab = [[0, 0], [0, 0]]           # [theme 0=night,1=day][OBP0,OBP1]
    for th in (0, 1):
        di = 1 - th
        traffic = TRAFFIC_SHADE[di]
        c3 = sh(th, COLPM3_REF[di])
        cloud = sh(th, CLOUD_COLOUR[di])
        car0 = sh(th, CAR_COLOURS[di])
        car1 = sh(th, CAR_P1_COLOUR)
        rs = ROADSIDE_SHADE[di]
        obp_tab[th][0] = obp(cloud, c3, traffic)     # OBP0: traffic (idx 1,2) + cloud (idx 3)
        obp_tab[th][1] = obp(rs, car1, car0)         # OBP1: car (idx 1,2) + roadside (idx 3)

    c3_day = list(IMG[0x105B:0x105B + 5]) + [0] * 3
    c3_night = list(IMG[0x1056:0x1056 + 5]) + [0] * 3
    c2 = [[0] * 7 for _ in range(5)]
    c2[1] = list(IMG[0x10C6:0x10C6 + 7])
    c2[2] = list(IMG[0x10C6:0x10C6 + 7])
    c2[3] = list(IMG[0x91B7:0x91B7 + 7])
    c2[4] = list(IMG[0x91B7:0x91B7 + 7])
    # hazard page group by $32 (tab_91C5 pages $9F -> group 7, $9D -> group 6; 0xFF = normal leg)
    hg = [0xFF, 7, 7, 6, 6, 0xFF, 0xFF, 0xFF]
    rs_sizem = list(IMG[0x10F6:0x10F6 + 9])
    spacing = list(IMG[0x9F54:0x9F54 + 4])
    sizem_tab = list(IMG[0x9F58:0x9F58 + 8])

    traffic_first = [0] * 64
    for G in range(8):
        for slot in range(8):
            if traffic_slot_valid(G, slot):
                traffic_first[G * 8 + slot] = traffic_first_row(G, slot)

    return {
        "pool": pool, "sets": sets, "tod_sel": tod_sel, "leg_sel": leg_sel,
        "tod_count": tod_count, "leg_count": leg_count, "col_tiles": col_tiles,
        "traffic_first": traffic_first,
        "coll_p2": coll_p2, "coll_p3": coll_p3, "coll_h": coll_h,
        "rs_rows": rs_rows, "rs_first": rs_first, "rs_double": rs_double,
        "atari555": atari555, "shade": [shade_day, shade_night], "obp": obp_tab,
        "c3_day": c3_day, "c3_night": c3_night, "c2": c2, "hg": hg,
        "rs_sizem": rs_sizem, "spacing": spacing, "sizem_tab": sizem_tab,
        "car_p0": list(IMG[0x8CD9:0x8CD9 + 13]), "car_p1": list(IMG[0x8CCC:0x8CCC + 13]),
        "wheels": [list(IMG[0x947B + 4 * wy:0x947B + 4 * wy + 3]) for wy in range(3)],
    }


# --------------------------------------------------------------------------- emit
def fmt_u8(name, vals, per=16):
    out = []
    for i in range(0, len(vals), per):
        out.append("    " + ", ".join(f"0x{v:02X}" for v in vals[i:i + per]) + ",")
    return f"const uint8_t {name}[{len(vals)}] = {{\n" + "\n".join(out) + "\n};\n"


def emit_files(model):
    pool, sets = model["pool"], model["sets"]
    nsets = len(sets)
    smax = max(len(s["tiles"]) for s in sets)
    h = [
        "/* Generated by tools/gb_sprite_gen.py - do not edit.  Sprite tiles / set tables (GB/GBC 1:1). */",
        "#ifndef GB_SPR_TILES_H", "#define GB_SPR_TILES_H", "#include <stdint.h>", "",
        f"#define GB_SPR_TILE_BYTES {TILE_BYTES}u",
        f"#define GB_SPR_POOL_COUNT {len(pool)}u",
        f"#define GB_SPR_SET_COUNT {nsets}u",
        f"#define GB_SPR_SET_MAX {smax}u",
        "#define GB_SPR_TOD_FIRST 0u",
        f"#define GB_SPR_TOD_COUNT {model['tod_count']}u",
        f"#define GB_SPR_LEG_FIRST {model['tod_count']}u",
        f"#define GB_SPR_LEG_COUNT {model['leg_count']}u",
        "#define GB_SPR_TOD_DAY 0u", "#define GB_SPR_TOD_NIGHT 1u",
        "#define GB_SPR_TOD_HAZ9D 2u", "#define GB_SPR_TOD_HAZ9F 3u",
        "#define GB_SPR_LEG_NORMAL 0u", "#define GB_SPR_LEG_HAZ9D 1u", "#define GB_SPR_LEG_HAZ9F 2u", "",
        "/* shape-id layout (see the generator header) */",
        f"#define GB_SPR_SHAPE_BLINK {BLINK_BASE}u",
        f"#define GB_SPR_SHAPE_CAR {CAR_BASE}u",
        f"#define GB_SPR_SHAPE_CLOUD {CLOUD_BASE}u",
        f"#define GB_SPR_SHAPE_RS {RS_BASE}u", "",
        "/* traffic shape id: G*14 + slot*2 + col (slot 0..6); blink-on G1 band 0: GB_SPR_SHAPE_BLINK + col */",
        "/* car: GB_SPR_SHAPE_CAR + frame (both columns same tile, col 1 H-flipped) */",
        "/* cloud: GB_SPR_SHAPE_CLOUD + obj*3 + (double ? col : 2) */",
        "/* roadside: GB_SPR_SHAPE_RS + (type*7 + approach)*2 + col */", "",
        f"/* pool/set data definition file: {SPR_POOL_C} (ROM bank {SPR_POOL_BANK}) */",
        f"#define GB_SPR_POOL_BANK {SPR_POOL_BANK}u", "",
        "/* 8x16 tiles: 32 bytes each, tile pair (top 8x8 tile, bottom 8x8 tile) */",
        f"extern const uint8_t gb_spr_pool[{len(pool)}][{TILE_BYTES}];",
        "/* tiles of each set (local slot 0 = blank dummy tile), pool ids */",
        f"extern const uint8_t gb_spr_set_n[{nsets}];",
        f"extern const uint8_t gb_spr_set_tiles[{nsets}][{smax}];",
        "#endif /* GB_SPR_TILES_H */", "",
    ]
    pc = [
        f"/* Generated by tools/gb_sprite_gen.py - do not edit.  Sprite tile pool + set tables",
        f" * for the uploader (gb_spr_upload.c); ROM bank {SPR_POOL_BANK}. */",
        '#include "spr_tiles.h"', "",
        f"#pragma bank {SPR_POOL_BANK}", "",
        f"const uint8_t gb_spr_pool[{len(pool)}][{TILE_BYTES}] = {{",
    ]
    for tb in pool:
        pc.append("    { " + ", ".join(f"0x{b:02X}" for b in tb) + " },")
    pc += ["};", "",
           f"const uint8_t gb_spr_set_n[{nsets}] = {{ " + ", ".join(str(len(s["tiles"])) for s in sets) + " };", "",
           f"const uint8_t gb_spr_set_tiles[{nsets}][{smax}] = {{"]
    for s in sets:
        vals = list(s["tiles"]) + [0] * (smax - len(s["tiles"]))
        pc.append("    { " + ", ".join(str(v) for v in vals) + " },")
    pc += ["};", ""]

    dh = [
        "/* Generated by tools/gb_sprite_gen.py - do not edit.  Sprite colours / shapes / collision rows. */",
        f"/* Definitions: {SPR_GFX_C} (ROM bank {SPR_GFX_BANK}) for sprites.c; {SPR_COLL_C} (ROM bank {SPR_COLL_BANK}) for collide.c. */",
        "#ifndef GB_SPR_DATA_H", "#define GB_SPR_DATA_H", "#include <stdint.h>", "",
        f"#define GB_SPR_GFX_BANK {SPR_GFX_BANK}u",
        f"#define GB_SPR_COLL_BANK {SPR_COLL_BANK}u", "",
        f"/* ---- {SPR_GFX_C} (ROM bank {SPR_GFX_BANK}): read by src/gb/game/sprites.c ---- */",
        "/* shape id (0..255) -> local 8x16 tile slot in the set; 0 = shape not in this set (blank) */",
        f"extern const uint8_t gb_spr_set_map[{nsets}][{N_SHAPES}];",
        "/* terrain index (terrain $30 - 9, clamped 0..5) and class -> set index */",
        "extern const uint8_t gb_spr_tod_sel[6][4];",
        "extern const uint8_t gb_spr_leg_sel[6][3];",
        "/* Atari colour byte (even) -> RGB555 */",
        "extern const uint16_t gb_spr_atari555[128];",
        "/* DMG shade by Atari palette index: [0] = day, [1] = night (accepted mockup maps) */",
        "extern const uint8_t gb_spr_shade[2][128];",
        "/* DMG OBP0/OBP1 bytes: [theme][0=OBP0,1=OBP1]; theme 0 = night ($42 == 0), 1 = day */",
        "extern const uint8_t gb_spr_obp[2][2];",
        "/* first non-blank row of each traffic shape (G*8 + slot; slot 7 = blink-on G1 band 0) */",
        "extern const uint8_t gb_spr_traffic_first[64];",
        "/* Atari COLPM3 tables by $32 (day tab_105B / night tab_1056; 8 entries) */",
        "extern const uint8_t gb_spr_c3_day[8];",
        "extern const uint8_t gb_spr_c3_night[8];",
        "/* COLPM2 on hazard legs by $32 (0..4) and band 0..6 */",
        "extern const uint8_t gb_spr_c2[5][7];",
        "/* first non-zero row and double-width flag of each roadside shape (type*7+approach) */",
        "extern const uint8_t gb_spr_rs_first[63];",
        "extern const uint8_t gb_spr_rs_double[63];",
        "/* hazard page group tab_91C5[$32] (0xFF = normal leg); one copy per bank */",
        "extern const uint8_t gb_spr_hg_gfx[8];   /* spr_gfx.c bank 11, sprites.c */",
        "",
        f"/* ---- {SPR_COLL_C} (ROM bank {SPR_COLL_BANK}): read by src/gb/game/collide.c ---- */",
        "/* collision rows for bands 0/1: shape index G*2+band, up to 11 rows top->bottom */",
        "extern const uint8_t gb_spr_coll_p2[16][11];",
        "extern const uint8_t gb_spr_coll_p3[16][11];",
        "extern const uint8_t gb_spr_coll_h[16];",
        "/* roadside raw 17 rows (type*7+approach) */",
        "extern const uint8_t gb_spr_rs_rows[63][17];",
        "/* player car rows ($8CD9 P0, $8CCC P1) and wheel rows (3 phases x 3 rows) */",
        "extern const uint8_t gb_spr_car_p0[13];",
        "extern const uint8_t gb_spr_car_p1[13];",
        "extern const uint8_t gb_spr_wheels[3][3];",
        "/* roadside SIZEM by type tab_10F6[type]; missile spacing tab_9F54[SIZEM&3] */",
        "extern const uint8_t gb_spr_rs_sizem[9];",
        "extern const uint8_t gb_spr_spacing[4];",
        "extern const uint8_t gb_spr_sizem_tab[8];",
        "extern const uint8_t gb_spr_hg_coll[8];  /* spr_coll.c bank 9, collide.c */",
        "#endif /* GB_SPR_DATA_H */", "",
    ]
    gc = [
        f"/* Generated by tools/gb_sprite_gen.py - do not edit.  Data read by src/gb/game/sprites.c;",
        f" * ROM bank {SPR_GFX_BANK} (same bank as sprites.c in the GB bank plan). */",
        '#include "spr_data.h"', "",
        f"#pragma bank {SPR_GFX_BANK}", "",
        "const uint16_t gb_spr_atari555[128] = {",
    ]
    for i in range(0, 128, 8):
        gc.append("    " + ", ".join(f"0x{v:04X}" for v in model["atari555"][i:i + 8]) + ",")
    gc += ["};", "const uint8_t gb_spr_shade[2][128] = {"]
    for th in range(2):
        gc.append("    { " + ", ".join(str(v) for v in model["shade"][th]) + " },")
    gc += ["};",
           f"const uint8_t gb_spr_obp[2][2] = {{ {{ 0x{model['obp'][0][0]:02X}, 0x{model['obp'][0][1]:02X} }}, "
           f"{{ 0x{model['obp'][1][0]:02X}, 0x{model['obp'][1][1]:02X} }} }};", "",
           f"const uint8_t gb_spr_set_map[{nsets}][{N_SHAPES}] = {{"]
    for s in sets:
        gc.append("    {")
        for i in range(0, N_SHAPES, 32):
            gc.append("        " + ", ".join(str(v) for v in s["map"][i:i + 32]) + ("," if i < 224 else ""))
        gc.append("    },")
    gc += ["};", "", "const uint8_t gb_spr_tod_sel[6][4] = {"]
    for row in model["tod_sel"]:
        gc.append("    { " + ", ".join(str(v) for v in row) + " },")
    gc += ["};", "const uint8_t gb_spr_leg_sel[6][3] = {"]
    for row in model["leg_sel"]:
        gc.append("    { " + ", ".join(str(v) for v in row) + " },")
    gc += ["};", ""]
    gc.append("const uint8_t gb_spr_traffic_first[64] = { " + ", ".join(str(v) for v in model["traffic_first"]) + " };")
    gc.append("const uint8_t gb_spr_rs_first[63] = { " + ", ".join(str(v) for v in model["rs_first"]) + " };")
    gc.append("const uint8_t gb_spr_rs_double[63] = { " + ", ".join(str(v) for v in model["rs_double"]) + " };")
    gc += [fmt_u8("gb_spr_c3_day", model["c3_day"]), fmt_u8("gb_spr_c3_night", model["c3_night"])]
    gc.append("const uint8_t gb_spr_c2[5][7] = {")
    for row in model["c2"]:
        gc.append("    { " + ", ".join(f"0x{v:02X}" for v in row) + " },")
    gc.append("};")
    gc.append("const uint8_t gb_spr_hg_gfx[8] = { " + ", ".join(f"0x{v:02X}" for v in model["hg"]) + " };")
    gc.append("")

    cc = [
        f"/* Generated by tools/gb_sprite_gen.py - do not edit.  Data read by src/gb/game/collide.c;",
        f" * ROM bank {SPR_COLL_BANK} (same bank as collide.c in the GB bank plan). */",
        '#include "spr_data.h"', "",
        f"#pragma bank {SPR_COLL_BANK}", "",
    ]
    for name, rows in (("gb_spr_coll_p2", model["coll_p2"]), ("gb_spr_coll_p3", model["coll_p3"])):
        cc.append(f"const uint8_t {name}[16][11] = {{")
        for row in rows:
            cc.append("    { " + ", ".join(f"0x{v:02X}" for v in row) + " },")
        cc.append("};")
    cc.append("const uint8_t gb_spr_coll_h[16] = { " + ", ".join(str(v) for v in model["coll_h"]) + " };")
    cc.append("const uint8_t gb_spr_rs_rows[63][17] = {")
    for row in model["rs_rows"]:
        cc.append("    { " + ", ".join(f"0x{v:02X}" for v in row) + " },")
    cc.append("};")
    cc += [fmt_u8("gb_spr_car_p0", model["car_p0"]), fmt_u8("gb_spr_car_p1", model["car_p1"])]
    cc.append("const uint8_t gb_spr_wheels[3][3] = {")
    for row in model["wheels"]:
        cc.append("    { " + ", ".join(f"0x{v:02X}" for v in row) + " },")
    cc.append("};")
    cc.append("const uint8_t gb_spr_rs_sizem[9] = { " + ", ".join(str(v) for v in model["rs_sizem"]) + " };")
    cc.append("const uint8_t gb_spr_spacing[4] = { " + ", ".join(str(v) for v in model["spacing"]) + " };")
    cc.append("const uint8_t gb_spr_sizem_tab[8] = { " + ", ".join(str(v) for v in model["sizem_tab"]) + " };")
    cc.append("const uint8_t gb_spr_hg_coll[8] = { " + ", ".join(f"0x{v:02X}" for v in model["hg"]) + " };")
    cc.append("")
    return {
        SPR_TILES_H: "\n".join(h) + "\n", SPR_DATA_H: "\n".join(dh) + "\n",
        SPR_POOL_C: "\n".join(pc) + "\n", SPR_GFX_C: "\n".join(gc) + "\n",
        SPR_COLL_C: "\n".join(cc) + "\n",
    }


def file_data_sizes(model):
    """Data bytes of each generated .c file (array sizes; the bank fit check adds the code files)."""
    sets = model["sets"]
    nsets = len(sets)
    smax = max(len(s["tiles"]) for s in sets)
    pool = len(model["pool"]) * TILE_BYTES + nsets + nsets * smax
    gfx = (nsets * N_SHAPES + 6 * 4 + 6 * 3 + 128 * 2 + 2 * 128 + 2 * 2 + 64 + 63 + 63 + 8 + 8 +
           5 * 7 + 8)
    coll = 16 * 11 * 2 + 16 + 63 * 17 + 13 * 2 + 3 * 3 + 9 + 4 + 8 + 8
    return {SPR_POOL_C: pool, SPR_GFX_C: gfx, SPR_COLL_C: coll}


def stats(model):
    sets = model["sets"]
    n = [len(s["tiles"]) for s in sets]
    trans = []
    for t in range(6):
        a = sets[model["tod_sel"][t][0]]["tiles"]
        b = sets[model["tod_sel"][t][1]]["tiles"]
        changed = [i for i in range(max(len(a), len(b)))
                   if (a[i] if i < len(a) else None) != (b[i] if i < len(b) else None)]
        trans.append({"terrain": t, "len_day": len(a), "len_night": len(b), "changed_slots": len(changed),
                      "first_changed": changed[0] if changed else None,
                      "last_changed": changed[-1] if changed else None})
    tod_max = max(len(sets[model["tod_sel"][t][c]]["tiles"]) for t in range(6) for c in range(4))
    leg_max = max(len(sets[model["leg_sel"][t][c]]["tiles"]) for t in range(6) for c in range(3))
    return {
        "pool_tiles_8x16": len(model["pool"]), "pool_bytes": len(model["pool"]) * 32,
        "sets": len(sets), "tod_sets": model["tod_count"], "leg_sets": model["leg_count"],
        "set_tiles_min_max": [min(n), max(n)], "set_n": n,
        "tod_sel": model["tod_sel"], "leg_sel": model["leg_sel"],
        "tod_max_tiles_8x16": tod_max, "tod_max_tiles_8x8": tod_max * 2,
        "tod_total_with_243_bg": tod_max * 2 + 243,
        "leg_max_tiles_8x16": leg_max, "leg_max_tiles_8x8": leg_max * 2,
        "leg_bg_budget": 384 - leg_max * 2,
        "day_night_transition": trans, "obp": model["obp"], "shade_obp_colours": {
            "traffic_primary_shade_day_night": TRAFFIC_SHADE, "roadside_shade_day_night": ROADSIDE_SHADE,
            "cloud_colour_day_night": CLOUD_COLOUR, "colpm3_ref_day_night": COLPM3_REF,
            "car_p0_day_night": CAR_COLOURS, "car_p1": CAR_P1_COLOUR},
        "file_banks": {SPR_POOL_C: SPR_POOL_BANK, SPR_GFX_C: SPR_GFX_BANK, SPR_COLL_C: SPR_COLL_BANK},
        "file_data_bytes": file_data_sizes(model),
    }


def budget_errors(model):
    errs = []
    sets = model["sets"]
    if len(model["pool"]) > 255:
        errs.append(f"tile pool has {len(model['pool'])} ids (> 255)")
    for t in range(6):
        for c in range(4):
            i = model["tod_sel"][t][c]
            n = len(sets[i]["tiles"])
            if n * 2 > 140:
                errs.append(f"TOD set {i} (terrain {t}, class {c}) needs {n * 2} 8x8 tiles > 140 "
                            f"(DMG limit with a 243-tile BG)")
    for t in range(6):
        for c in range(3):
            i = model["leg_sel"][t][c]
            n = len(sets[i]["tiles"])
            if n * 2 > 256:
                errs.append(f"LEG set {i} (terrain {t}, class {c}) needs {n * 2} 8x8 tiles > 256 sprite tile numbers")
    for i, s in enumerate(sets):
        if len(s["tiles"]) > 128:
            errs.append(f"set {i}: {len(s['tiles'])} pairs > 128 pairs")
    return errs


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "--check"
    model = build_model()
    files = emit_files(model)
    errs = budget_errors(model)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    st = stats(model)
    st["budget_errors"] = errs
    REPORT.write_text(json.dumps(st, indent=1) + "\n", encoding="utf-8")
    summary = (f"sprite data: pool {len(model['pool'])} 8x16 tiles; sets {len(model['sets'])} "
               f"(TOD {model['tod_count']}, LEG {model['leg_count']}); TOD max {st['tod_max_tiles_8x16']} pairs "
               f"= {st['tod_max_tiles_8x8']} 8x8 tiles; LEG max {st['leg_max_tiles_8x8']} 8x8 tiles "
               f"(BG budget {st['leg_bg_budget']}); files "
               + ", ".join(f"{name} bank {bank} {st['file_data_bytes'][name]} B data"
                           for name, bank in st["file_banks"].items()))
    if cmd == "stats":
        print(json.dumps(st, indent=1))
        return 1 if errs else 0
    if errs:
        for e in errs:
            print("BUDGET ERROR:", e)
        return 1
    if cmd in ("--check", "check"):
        stale = []
        for name, text in files.items():
            p = GEN / name
            cur = p.read_text(encoding="utf-8") if p.exists() else None
            if cur != text:
                stale.append(name)
        old = [name for name in SPR_OBSOLETE if (GEN / name).exists()]
        print(summary)
        if stale or old:
            if stale:
                print("STALE generated files:", ", ".join(stale), "- run python -I tools/gb_sprite_gen.py gen")
            if old:
                print("OBSOLETE generated files still present:", ", ".join(old),
                      "- run python -I tools/gb_sprite_gen.py gen")
            return 1
        print("generated sprite files are current")
        return 0
    if cmd == "gen":
        for name, text in files.items():
            (GEN / name).write_text(text, encoding="utf-8")
        removed = []
        for name in SPR_OBSOLETE:
            p = GEN / name
            if p.exists():
                p.unlink()
                removed.append(name)
        print("wrote " + ", ".join(files))
        if removed:
            print("removed obsolete " + ", ".join(removed))
        print(summary)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
