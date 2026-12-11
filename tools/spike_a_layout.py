#!/usr/bin/env python3
"""Stage 3 prototype A (per-scanline X+Y hblank kernel road): layout, CHR budget, host NES emulation,
pixel compare against the validated model, and the generated data for tests/spike_a (ROM).

Ground truth: tools/road_model.py (validated byte-exact on the Altirra traces, spec 7d) on
tests/data/road_trace_*.json.gz.  Nothing here is drawn by hand: the nametable rows are the extracted road
bitmap (assets/atari/extracted/road_bitmap_2000_3fff.bin) resampled 1.5x with the D15 rule, colours via
tests/data/palette_map.json (tools/atari_palette.py).

Layout (derived, printed by `stats`):
  * one NES nametable pixel row per Atari beam line (115 rows: horizon 70-82, road 83-184), plus one
    "marking on" variant row for each road line that can show a centre-line pixel (88 rows, Y + 128, so
    the second $2006 byte - coarse Y bits 0-2 - is the same for both variants);
  * each row holds the line's linear source span (window starts seen in the traces + 2 px each side),
    row-aligned (same NES x for the same bitmap x on every road row) so tiles repeat;
  * width 512 px = two nametables side by side = VERTICAL mirroring (measured need: 445 px road, 316 px
    horizon); per line the kernel writes the nametable bit with the first $2006 write.
Per line the kernel needs a0 = window start in the row's aligned coordinates:
  road pair k: a0 = D_k - p_k (p_k = the pair position byte from road_accumulate $B1E6, zp $E5-2k),
  horizon:     a0 = 4*($0A0F - $63) - ($07 & 7) + KH.
scroll X = (3*a0 >> 1) - 2 (floor for odd a0: the half-pixel rounding rule), 9 bits.

    python -I tools/spike_a_layout.py stats   [--traces day,night]      # layout, CHR count, colour use
    python -I tools/spike_a_layout.py compare [--traces day,night] [--json out]   # host NES emulation vs model
    python -I tools/spike_a_layout.py gen     [--traces day,night]      # tests/spike_a/gen/*
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import road_model as rm  # noqa: E402
from road_validate import base_memory, bitmap_at, load  # noqa: E402

ROOT = rm.ROOT
GEN = ROOT / "tests" / "spike_a" / "gen"
PALJ = ROOT / "tests" / "data" / "palette_map.json"
BITMAP_BIN = ROOT / "assets" / "atari" / "extracted" / "road_bitmap_2000_3fff.bin"

HZ = list(range(70, 83))
ROAD = list(range(83, 185))
BAND = HZ + ROAD                      # 115 beam lines
NES_DY = 7                            # NES line = beam - 7 (Stage 0/2: road beam 83 -> NES 76)
VIS0, VIS1 = 12, 180                  # visible wide-playfield pixels p (D15)
MARGIN = 2                            # NES x of p = 12
PAD = 2                               # source pixels kept beyond the seen window on each side
VAR_OFF = 128                         # marking-on row = off row + 128
CANON = {int(k): v for k, v in json.loads((ROOT / "tests/data/road_stats.json").read_text())["canonical_row_by_line"].items()}
CANON[101], CANON[102] = 85, 86       # pair 9 jump-back rows 65/66 show exactly rows 85/86 (spec 7a): natural rows
MARKED = list(range(97, 185))         # road lines whose row holds a centre-line pixel (row 81..168, x = 37 + step)

# NES nametable rows (Y 0..239)
def y_of_line(L: int) -> int:
    if 97 <= L <= 184:
        return L - 97                 # 0..87  (on variant 128..215)
    if 70 <= L <= 82:
        return 96 + L - 70            # 96..108 (own attribute area 96-111)
    return 112 + L - 83               # 83..96 -> 112..125 (own attribute area 112-127)

LABEL_Y0 = 224                        # rows 224..239: label text (left NT: top label, right NT: bottom label)
TOP_SCROLL_Y = 177                    # NMI scroll: line 62 shows row 239 (sprite-0 hit tile)
BOTTOM_Y = 216                        # restore: line 178 shows row 216
HIT_COL = 2                           # sprite 0 at x 16..23 on line 62
FONT_BASE = 0xC0                      # label font / sprites / hit tile in the $1000 table at $C0-$FF


def step_of_line(L: int) -> int:
    """centre-line marking step s whose pixel line L shows (row 81 + 2s and 82 + 2s); line 97 = forced on."""
    return (L - 97) // 2


def mark_x(L: int) -> int:
    return 37 + step_of_line(L)


# ----------------------------------------------------------------------------- frames from the traces
def frames(names: list[str]):
    for name in names:
        doc = load(ROOT / "tests" / "data" / f"road_trace_{name}.json.gz")
        base = base_memory(doc)
        for f in doc["frames"]:
            zg = bytes.fromhex(f["zg"]); zd = bytearray(zg)
            dd = bytes.fromhex(f["zd_diff"])
            for k in range(0, len(dd), 2):
                zd[dd[k]] = dd[k + 1]
            m = bytearray(base); m[0:0x100] = zd
            dl = bytes.fromhex(f["dl"]); hs = bytes.fromhex(f["hs"])
            m[0x0A00:0x0AF0] = dl; m[0x74A6:0x750F] = hs
            bm = bitmap_at(doc, f); m[0x2000:0x4000] = bm
            out, _ = rm.decode(m, zd[0x07], rm.vbi_state(m))
            nl = {e["line"]: e for e in rm.nes_lines(out, m)}
            p = [m[0x750D - 2 * k] ^ 0xF0 for k in range(51)]
            rec = {"trace": name, "i": f["i"], "odd": bool(zg[0x2F] & 0x80), "zg": zg, "zd": bytes(zd),
                   "p09": bytes.fromhex(f["p09"]), "bm": bm, "p": p, "nl": nl,
                   "hz_lo": dl[0x0F], "hz_hi": dl[0x10], "hz_fine": zd[0x07] & 15, "mem": m}
            yield rec


def unpack_bitmap(bm: bytes) -> np.ndarray:
    b = np.frombuffer(bytes(bm), dtype=np.uint8)
    out = np.empty(len(b) * 4, dtype=np.uint8)
    for k in range(4):
        out[k::4] = (b >> (6 - 2 * k)) & 3
    return out


def pix0_natural(rec: dict, L: int) -> int:
    p0 = rec["nl"][L]["pix0"]
    if L in (101, 102):
        p0 += 192 * 20
    return p0


# ----------------------------------------------------------------------------- layout constants
class Layout:
    def __init__(self, names: list[str]):
        self.names = names
        rel = defaultdict(list)
        C = defaultdict(set)
        hzk = set()
        self.n_frames = 0
        for rec in frames(names):
            self.n_frames += 1
            for L in BAND:
                p0 = pix0_natural(rec, L)
                rel[L].append(p0 + VIS0 - 192 * CANON[L])
                if L >= 83:
                    C[L].add(p0 + rec["p"][(L - 83) // 2])
            if rec["hz_hi"] != 0x22:
                raise SystemExit(f"horizon LMS hi {rec['hz_hi']:02X} (city drift) not supported by the prototype")
            p0 = pix0_natural(rec, 70)
            hzk.add((rec["hz_lo"], rec["hz_fine"], p0 + VIS0 - 192 * CANON[70] - (4 * (rec["hz_lo"] - 0x63) - rec["hz_fine"])))
        for L in ROAD:
            if len(C[L]) != 1:
                raise SystemExit(f"line {L}: pix0 + p_k not constant: {sorted(C[L])[:5]}")
        hk = {v for _, _, v in hzk}
        if len(hk) != 1:
            raise SystemExit(f"horizon window start not 4*(lo-$63)-fine+K: {sorted(hk)}")
        self.rel = {L: (min(v), max(v)) for L, v in rel.items()}
        self.C = {L: next(iter(C[L])) for L in ROAD}
        self.KH0 = next(iter(hk))                       # horizon rel = 4*(lo-$63) - fine + KH0
        self.rmin_road = min(self.rel[L][0] for L in ROAD) - PAD
        self.rmax_road = max(self.rel[L][1] for L in ROAD) + (VIS1 - VIS0) + PAD
        self.rmin_hz = min(self.rel[L][0] for L in HZ) - PAD
        self.rmax_hz = max(self.rel[L][1] for L in HZ) + (VIS1 - VIS0) + PAD
        # a0 = window start in aligned row coordinates
        self.D = [self.C[83 + 2 * k] + VIS0 - 192 * CANON[83 + 2 * k] - self.rmin_road for k in range(51)]
        for k in range(51):
            assert self.C[84 + 2 * k] + VIS0 - 192 * CANON[84 + 2 * k] - self.rmin_road == self.D[k], k
        self.KH = self.KH0 - self.rmin_hz
        self.width_road = (3 * (self.rmax_road - self.rmin_road)) >> 1
        self.width_hz = (3 * (self.rmax_hz - self.rmin_hz)) >> 1

    def rmin(self, L):
        return self.rmin_hz if L < 83 else self.rmin_road

    def a0(self, rec, L) -> int:
        return pix0_natural(rec, L) + VIS0 - 192 * CANON[L] - self.rmin(L)

    def a0_live(self, rec, L) -> int:
        """what the ROM computes: D_k - p_k (road), 4*(lo-$63) - fine + KH (horizon)"""
        if L < 83:
            return 4 * (rec["hz_lo"] - 0x63) - rec["hz_fine"] + self.KH
        return max(self.D[(L - 83) // 2] - rec["p"][(L - 83) // 2], -64) & 0xFF


def scroll_x(a0: int, rounding: str = "floor") -> int:
    s = ((3 * a0) >> 1) - MARGIN
    if rounding == "ceil" and a0 & 1:
        s += 1
    return s & 511


# Centre-line stripes (2026-12-04, docs/FEASIBILITY.md "Stage 3: prototype A centre-line stripes").
# The marking pixel sits at aligned row index am = mark_x(L) - rmin_road (fixed per line, +1 every 2 lines);
# on screen it is Atari pixel k = am - a0 (constant on a straight road: k = 82 in the home position).
# The old rows drew it with the natural 1.5x width of am, i.e. 1,1,2,2,1,1,... NES px: a straight 1-px
# Atari stripe showed a 1-px width bump every 2 lines.  Fix (data only, the default):
#   * MARK_W = 1: the marking-on rows draw the dash 1 NES px wide whatever am's parity (0 = old natural width).
#     Straight road with k even (home position): a perfectly straight 1-px stripe, as the ideal render.
#     k odd: the floor scroll rounding (a0 odd on every other line pair) still moves it by 1 px every 2 lines;
#     no row data can make both parities straight (doc), that residual is the hardware's whole-pixel scroll.
#   * ROUNDING "mark" (analysis only, REJECTED, not built): ceil scroll rounding on lines with even am (the
#     kernel would read the scroll tables at a0+1 and those rows be stored 1 px to the right: no cycles, no
#     tables).  The dash's left edge then equals the ideal for both parities of k, but the road edges on curves
#     get 50 % more line-to-line step errors (148k -> 222k on day+night): a visible regression.
MARK_W = 1
ROUNDING = "floor"


def ceil_line(lay, L: int) -> bool:
    return L in MARKED and (mark_x(L) - lay.rmin_road) % 2 == 0


# ----------------------------------------------------------------------------- nametable rows
ROAD_VAL = np.array([1, 2, 2, 3], dtype=np.uint8)      # ground, band (PF0 = PF1 on road lines), band, road
HZ_VAL = np.array([0, 1, 2, 3], dtype=np.uint8)        # sky = backdrop, horizon PF0/PF1/PF2


def resample_index(width_src: int) -> np.ndarray:
    """NES x (0..511) -> aligned source index a, -1 beyond the span: x in [(3a)>>1, (3(a+1))>>1)."""
    idx = np.full(512, -1, dtype=np.int32)
    for a in range(width_src):
        idx[(3 * a) >> 1:(3 * (a + 1)) >> 1] = a
    return idx


def build_rows(lay: Layout, bitmap: bytes, mark_w: int | None = None, shift: bool | None = None) -> np.ndarray:
    """240 x 512 NES 2-bit values (before tiling).  Marking pixels cleared in `bitmap` (assets file).
    mark_w / shift default to MARK_W / (ROUNDING == "mark")."""
    mark_w = MARK_W if mark_w is None else mark_w
    shift = (ROUNDING == "mark") if shift is None else shift
    bv = unpack_bitmap(bitmap)
    rows = np.zeros((240, 512), dtype=np.uint8)
    for L in BAND:
        rmin = lay.rmin(L)
        w = (lay.rmax_hz if L < 83 else lay.rmax_road) - rmin
        idx = resample_index(w)
        lin = 192 * CANON[L] + rmin + idx
        src = np.where(idx >= 0, bv[np.clip(lin, 0, len(bv) - 1)], 0)
        vmap = HZ_VAL if L < 83 else ROAD_VAL
        row = vmap[src]
        if L >= 83:
            row = np.where(idx >= 0, row, 1)           # outside the span: ground
        else:
            row = np.where(idx >= 0, row, 0)
        y = y_of_line(L)
        rows[y] = row
        if L in MARKED:
            on = row.copy()
            a = 192 * CANON[L] + mark_x(L) - (192 * CANON[L] + rmin)
            x1 = ((3 * a) >> 1) + mark_w if mark_w else (3 * (a + 1)) >> 1
            on[(3 * a) >> 1:x1] = ROAD_VAL[1]
            rows[y + VAR_OFF] = on
        if shift and ceil_line(lay, L):
            # kernel reads the scroll tables at a0+1 on this line: scroll is 1 px larger than ceil, so the
            # row is stored 1 px to the right (column 511, outside the span, wraps to 0)
            rows[y] = np.roll(rows[y], 1)
            if L in MARKED:
                rows[y + VAR_OFF] = np.roll(rows[y + VAR_OFF], 1)
    return rows


def scroll_for(lay, L: int, a0: int, rounding: str = ROUNDING) -> int:
    """scroll X the kernel writes on line L for window start a0 ("mark" ceil lines: table index a0+1,
    rows built with shift=True)."""
    if rounding == "mark":
        return scroll_x((a0 + 1) & 0xFF) if ceil_line(lay, L) else scroll_x(a0)
    return scroll_x(a0, rounding)


def table_offset(lay, L: int, rounding: str = ROUNDING) -> int:
    """0 or 1: the kernel's scroll-table index offset on line L."""
    return 1 if rounding == "mark" and ceil_line(lay, L) else 0


def tiles_of(rows: np.ndarray, yrange=range(0, 240)) -> tuple[dict, np.ndarray]:
    """dedup 8x8 tiles; returns {tile bytes: index}, nametable (30 x 64) of indices (-1 = unused tile row)."""
    tiles: dict[bytes, int] = {}
    nt = np.zeros((30, 64), dtype=np.int32)
    for ty in range(30):
        for tx in range(64):
            blk = rows[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8]
            key = blk.tobytes()
            if key not in tiles:
                tiles[key] = len(tiles)
            nt[ty, tx] = tiles[key]
    return tiles, nt


def used_tile_columns(lay: Layout, rounding=ROUNDING) -> dict[int, set]:
    """nametable (tile row, tile col) actually displayed by the band over all traced a0 ranges."""
    used = defaultdict(set)
    for L in BAND:
        lo, hi = lay.rel[L]
        ys = [y_of_line(L)] + ([y_of_line(L) + VAR_OFF] if L in MARKED else [])
        for r in range(lo, hi + 1):
            a0 = r - lay.rmin(L)
            s = scroll_for(lay, L, a0, rounding)
            for x in range(256):
                for y in ys:
                    used[y // 8].add(((s + x) & 511) // 8)
    return used


def chr_count(lay: Layout, rows: np.ndarray, rounding=ROUNDING) -> dict:
    used = used_tile_columns(lay, rounding)
    seen: dict[bytes, int] = {}
    per_region = Counter()
    for ty, cols in used.items():
        for tx in cols:
            key = rows[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes()
            if key not in seen:
                seen[key] = ty
                per_region["horizon" if 96 <= ty * 8 < 112 else ("road_on_variant" if ty * 8 >= 128 else "road")] += 1
    all_tiles, _ = tiles_of(rows)
    return {"unique_tiles_displayed": len(seen), "by_first_region": dict(per_region),
            "unique_tiles_whole_nametable": len(all_tiles), "tile_slots_displayed": sum(len(c) for c in used.values())}


# ----------------------------------------------------------------------------- colours
def palette_maps():
    d = json.loads(PALJ.read_text(encoding="utf-8"))
    nes_rgb = np.array([[int(s[i:i + 2], 16) for i in (0, 2, 4)] for s in d["nes_palette"]["rgb"]], dtype=np.uint8)
    a2n = np.array([int(e["nes"][1:], 16) for e in d["map"]], dtype=np.uint8)     # index = atari byte >> 1
    return nes_rgb, a2n


# Sky + horizon grey ladder (user, 2026-12-05, night skyline review): nearest-colour sends Atari $00 and $02 both to
# NES $0F, so black art vanished into the dark-grey night sky. For the sky (backdrop) and the horizon PF0-2 only, the
# Atari greys $00-$08 keep their order: black < night sky < outline < outline. Index = Atari byte >> 1.
# 2026-12-05 (user, 2nd review): $04 -> $10 so the dusk sky (#ADADAD) is clearly lighter than the night sky (#4F4F4F);
# the outlines above it go to white.
SKY_GREYS = {0: 0x0F, 1: 0x2D, 2: 0x10, 3: 0x20, 4: 0x20}     # $00 $02 $04 $06 $08; $0A-$0E as palette_map


def sky_a2n(a2n):
    """a2n with the sky/horizon grey ladder applied (the ROM's _rd_a2n_sky = its first 8 entries)."""
    s = np.array(a2n, dtype=np.uint8).copy()
    for k, v in SKY_GREYS.items():
        s[k] = v
    return s


# D29 (user, 2026-12-05, G3 option 1): in FOG only (terrain $30 = $0E) the road area (ground COLBK, road COLPF2, zone
# band colours) uses the same grey ladder as the sky, so the fog ground/road $02 is grey ($2D), not black (black stays
# for night).  Outside fog the road keeps palette_map (day terrains 9/$0B/$0C and the snow-night road use $02 too).
# The ROM: rd_road_n in src/nes/road_live.s.  Fog is passed in from the terrain, never inferred from colours.
FOG_TERRAIN = 0x0E


def road_a2n(a2n, fog: bool):
    """a2n for the road area: the sky ladder in fog (D29), else a2n unchanged."""
    return sky_a2n(a2n) if fog else a2n


# D31 (user, 2026-12-05, PORTING_PLAN.md D31: day roadsides never black, hues vary as on the Atari, lighter allowed):
# the ground colour (COLBK = $42) goes through a ladder keyed on the FULL Atari byte (day ground_colour_tab values:
# $14 olive, terrain $0A; $E2 green, $0B; $C0 dark green, $0C; $E0 near-black brown, 9 / $0F); every other value through
# road_a2n.  The ROM: rd_ground_n (rd_gnd_a / rd_gnd_n) in src/nes/road_live.s, applied at every hour and terrain
# (night $00, snow night $06 and fog $02 never match the ladder).  Ground only: road COLPF2 and the zone band colours
# keep road_a2n, but the zone contrast rule compares a band with this NES ground (the ROM's _rd_ground_n).
GROUND_LADDER = {0x14: 0x18, 0xE2: 0x19, 0xC0: 0x0A, 0xE0: 0x07}


def ground_n(a2n, colbk: int, fog: bool) -> int:
    """NES ground colour of Atari COLBK as rd_ground_n: the D31 ladder (exact byte), else road_a2n(a2n, fog)."""
    return GROUND_LADDER.get(colbk, int(road_a2n(a2n, fog)[colbk >> 1]))


# D30 (user, 2026-12-05, PORTING_PLAN.md D30): at night the picture above the dashboard gets PPUMASK colour emphasis
# R+G+B ($E0).  Night = the Atari's own test in scene_colours $AF4B: not fog ($30 != $0E; fog skips the hour) and
# ground_colour_tab[$79] = 0 ($90FE = tab_90E1 + $1D; hours 3-8, snow nights included).  The ROM: rd_night_mask in
# road_live.s -> _rd_mask_top (NMI write, line-60 on write; line-59 off write = mask & $E0); line 178 = plain.
NIGHT_EMPHASIS = 0xE0
GROUND_COLOUR_TAB = 0x90FE


def night_emphasis(mem, g30: int, g79: int) -> int:
    """PPUMASK emphasis bits above the dashboard for the Atari state (mem = Atari memory with tab $90FE)."""
    return 0 if g30 == FOG_TERRAIN or mem[GROUND_COLOUR_TAB + g79] else NIGHT_EMPHASIS


EMPH_JSON = ROOT / "tests" / "data" / "mesen_emphasis_rgb.json"


def emphasis_rgb(nes_rgb, mask: int) -> np.ndarray:
    """Mesen's RGB of the 64 NES colours under the PPUMASK emphasis bits of mask (NTSC).  No emphasis: nes_rgb.
    $E0 (the only value the ROM uses, D30): measured in Mesen by tests/nes_emphasis_cal.mjs (palette RAM $3F00 = each
    colour under the night mask, screenshots; the same sweep without emphasis reproduces palette_map.json).  Mesen's
    emphasis colours are no simple scale of its 64-colour palette (greys x0.70), hence the measured table."""
    e = mask & 0xE0
    if not e:
        return np.asarray(nes_rgb, dtype=np.uint8)
    d = json.loads(EMPH_JSON.read_text(encoding="utf-8"))
    key = f"{e:02X}"
    if key not in d:
        raise SystemExit(f"no Mesen emphasis table for ${key} in {EMPH_JSON.name}")
    return np.array([[int(s[i:i + 2], 16) for i in (0, 2, 4)] for s in d[key]], dtype=np.uint8)


ROAD_AREAS = [7, 0, 1, 2, 3, 4, 5]    # attribute areas (Y // 16) of the road rows, top to bottom
AREA_LINES = {7: range(83, 97), 0: range(97, 113), 1: range(113, 129), 2: range(129, 145), 3: range(145, 161),
              4: range(161, 177), 5: range(177, 185)}


def zone_split(a2n, recs_colours) -> tuple:
    """Best contiguous split of the 7 road attribute areas into 3 palettes (min. band-pixel mismatches)."""
    best = None
    for i in range(1, 6):
        for j in range(i + 1, 7):
            zones = [ROAD_AREAS[:i], ROAD_AREAS[i:j], ROAD_AREAS[j:]]
            bad = 0
            for cnts in recs_colours:      # per frame: {line: Counter(nes band colour -> band pixels)}
                for z in zones:
                    c = Counter()
                    for a in z:
                        for L in AREA_LINES[a]:
                            c.update(cnts.get(L, {}))
                    if c:
                        bad += sum(c.values()) - c.most_common(1)[0][1]
            if best is None or bad < best[0]:
                best = (bad, zones)
    return best


def majority_colours(rec, a2n, zones) -> list[int]:
    """Old rule (before 2026-12-03 flicker fix): per frame, the band colour with the most band pixels in the
    zone.  Near a band boundary the vote flips with the markings/geometry and with the Atari's own 15 Hz
    band alternation, so a whole 30-48-line zone blinks between two NES colours.  Kept for comparisons."""
    nl = rec["nl"]
    ground = a2n[nl[184]["colbk"] >> 1]
    bv = unpack_bitmap(rec["bm"])
    zc = []
    for z in zones:
        c = Counter()
        for a in z:
            for L in AREA_LINES[a]:
                p0 = rec["nl"][L]["pix0"]
                v = bv[p0 + VIS0:p0 + VIS1]
                n = int(np.count_nonzero((v == 1) | (v == 2)))
                if n:
                    c[int(a2n[nl[L]["colpf0"] >> 1])] += n
        zc.append(c.most_common(1)[0][0] if c else int(ground))
    return zc


# Zone band colour rule (flicker fix, 2026-12-03, docs/FEASIBILITY.md "Stage 3: prototype A flicker fixes"):
#  * reference line: the zone shows the band colour of ONE fixed beam line (portable: one band lookup in the
#    $F5-$FB band ends per zone, no pixel counts); lines chosen by min. band-pixel colour error over the
#    day+night traces (build/scratch/spike_a_flicker/eval_rules.py best_ref) for zones [7,0],[1,2,3],[4,5];
#  * persistence: a new colour is taken only once it has been wanted for PERSIST consecutive frames
#    (= 3 Atari band updates, the bands move on odd frames only).  The Atari's band boundaries alternate
#    back and forth at 15 Hz at some speeds ($09 = $8C/$CC on night frames 10-35) - a few lines on the
#    Atari, a whole zone on the NES: the filter keeps the slide and drops the alternation;
#  * contrast (G3 choice, on by default): a band colour that maps to the NES ground/road colour while the
#    Atari colours differ (night: band $02/$03 -> $0F on a $0F ground: invisible edges) takes CONTRAST[c].
#  * fog (D29): ground/road are $2D through the ladder, so a band on $2D while the Atari colours differ takes $00
#    (#666666); CONTRAST_FOG.  With the traced fog data (ground = road = $02) it never fires: only $02/$03 map to $2D.
REF_LINES = (102, 137, 172)
PERSIST = 5
CONTRAST = {0x0F: 0x2D}
CONTRAST_FOG = {0x0F: 0x2D, 0x2D: 0x00}


def day_road(v: int, day: bool) -> int:
    """D42 (user, 2026-12-07): by day a road that maps to black is dark grey $2D."""
    return 0x2D if day and v == 0x0F else v


class ZoneColours:
    def __init__(self, a2n, zones, rule: str = "ref", persist: int = PERSIST, contrast: bool = True, fog: bool = False,
                 ground_ladder: bool = False, day: bool = False):
        """fog (D29): a2n becomes road_a2n(a2n, True) and the contrast map CONTRAST_FOG.  ground_ladder (D31, the ROM's
        rule): the contrast test compares a band with the NES ground ground_n() (the ladder), not a2n[COLBK]."""
        self.a2n, self.zones, self.rule, self.persist, self.contrast = road_a2n(a2n, fog), zones, rule, persist, contrast
        self.a2n0, self.fog, self.ground_ladder = a2n, fog, ground_ladder
        self.cmap = CONTRAST_FOG if fog else CONTRAST
        self.day = day                                  # D42: day road never black (not night, not snow night)
        self.reset()

    def reset(self):
        n = len(self.zones)
        self.cur, self.cand, self.age = [None] * n, [None] * n, [0] * n

    def band(self, nl, L) -> int:
        c = nl[L]["colpf0"]
        v = int(self.a2n[c >> 1])
        road = day_road(int(self.a2n[nl[184]["colpf2"] >> 1]), self.day)
        if (c >> 1) == (nl[184]["colpf2"] >> 1):
            v = road
        elif self.day:
            v = 0x20                                    # D43: white road borders and stripes by day
        cmap = CONTRAST_FOG if road == 0x2D else self.cmap
        if self.contrast:
            for reg in ("colbk", "colpf2"):     # the ROM: cmp _rd_ground_n, then cmp _rd_road_n (on the result)
                o = nl[184][reg]
                ref = ground_n(self.a2n0, o, self.fog) if (reg == "colbk" and self.ground_ladder) else (road if reg == "colpf2" else int(self.a2n[o >> 1]))
                if v == ref and (c >> 1) != (o >> 1):
                    v = cmap.get(v, v)
        return v

    def __call__(self, rec) -> list[int]:
        if self.rule == "majority":
            return majority_colours(rec, self.a2n, self.zones)
        nl = rec["nl"]
        for z in range(len(self.zones)):
            w = self.band(nl, REF_LINES[z])
            if self.cur[z] is None or self.persist <= 1:
                self.cur[z] = w
            elif w != self.cur[z]:
                if w == self.cand[z]:
                    self.age[z] += 1
                else:
                    self.cand[z], self.age[z] = w, 1
                if self.age[z] >= self.persist:
                    self.cur[z], self.cand[z], self.age[z] = w, None, 0
            else:
                self.cand[z], self.age[z] = None, 0
        return list(self.cur)


def frame_palette(rec, a2n, zones, zc=None) -> dict:
    """NES colours of one frame: backdrop = sky, P0 = horizon PF0/1/2, P1-3 = (ground, zone band colour, road).
    zc: the zone band colours (ZoneColours, stateful, frames in order); None = the old majority rule."""
    nl = rec["nl"]
    sky = a2n[nl[70]["colbk"] >> 1]
    hz = [a2n[nl[82][r] >> 1] for r in ("colpf0", "colpf1", "colpf2")]
    ground = a2n[nl[184]["colbk"] >> 1]
    road = a2n[nl[184]["colpf2"] >> 1]
    if zc is None:
        zc = majority_colours(rec, a2n, zones)
    return {"bd": int(sky), "p0": [int(x) for x in hz], "zones": [[int(ground), zc[i], int(road)] for i in range(3)],
            "atari": {"sky": nl[70]["colbk"], "hz": [nl[82][r] for r in ("colpf0", "colpf1", "colpf2")],
                      "ground": nl[184]["colbk"], "road": nl[184]["colpf2"]}}


def band_colour_counts(rec, a2n) -> dict:
    bv = unpack_bitmap(rec["bm"])
    out = {}
    for L in ROAD:
        p0 = rec["nl"][L]["pix0"]
        v = bv[p0 + VIS0:p0 + VIS1]
        n = int(np.count_nonzero((v == 1) | (v == 2)))
        if n:
            out[L] = {int(a2n[rec["nl"][L]["colpf0"] >> 1]): n}
    return out


# ----------------------------------------------------------------------------- render: ideal vs NES
SCREEN_SRC = np.full(256, -1, dtype=np.int32)          # screen x -> visible Atari pixel k (p = 12 + k)
for _k in range(VIS1 - VIS0):
    SCREEN_SRC[MARGIN + ((3 * _k) >> 1):MARGIN + ((3 * (_k + 1)) >> 1)] = _k
CMP = SCREEN_SRC >= 0                                  # x 2..253


def area_palette_index(y: int, zones) -> int:
    a = (y % 128) // 16 if y < 224 else 99
    if a == 6 or a == 99:
        return 0
    for i, z in enumerate(zones):
        if a in z:
            return i + 1
    return 0


def render_frame(lay, rows, rec, pal, zones, a2n, rounding=ROUNDING):
    """returns (ideal, nespal, nes) as (115, 256) NES colour index arrays (x outside 2..253 = -1 in ideal)."""
    bv = unpack_bitmap(rec["bm"])
    nl = rec["nl"]
    ideal = np.full((115, 256), -1, dtype=np.int16)
    nespal = np.full((115, 256), -1, dtype=np.int16)
    nes = np.zeros((115, 256), dtype=np.int16)
    phase = (rec["zd"][0x2B] >> 4) & 15
    for i, L in enumerate(BAND):
        e = nl[L]
        k = SCREEN_SRC[CMP]
        v = bv[e["pix0"] + VIS0 + k]
        regs = np.array([e["colbk"], e["colpf0"], e["colpf1"], e["colpf2"]]) >> 1
        ideal[i, CMP] = a2n[regs][v]
        # NES palette rules, exact geometry
        y = y_of_line(L)
        pi = area_palette_index(y, zones)
        slots = [pal["bd"]] + (pal["p0"] if pi == 0 else pal["zones"][pi - 1])
        vm = HZ_VAL if L < 83 else ROAD_VAL
        nespal[i, CMP] = np.array(slots)[vm[v]]
        # NES as the kernel shows it
        s = scroll_for(lay, L, lay.a0_live(rec, L), rounding)
        yy = y
        if L in MARKED and mark_on(L, phase):
            yy += VAR_OFF
        xs = (s + np.arange(256)) & 511
        nes[i] = np.array(slots)[rows[yy, xs]]
    return ideal, nespal, nes


# marking rule ($B412-$B505): step s on if table[s] & mask; then $2F39 = $DF (row 81 = line 97 always on)
_IMG = rm.load_image()


def mark_on(L: int, phase: int) -> bool:
    if L == 97:
        return True
    s = step_of_line(L)
    table = 0x94EA if phase < 8 else 0x92F4
    return bool(_IMG[table + s] & _IMG[0x93EA + phase])


def var_table() -> list[list[int]]:
    """VAR[phase][s] = $80 when step s is on (s = 0..43), else 0 (64-byte stride in ROM)."""
    out = []
    for ph in range(16):
        out.append([0x80 if mark_on(98 + 2 * s, ph) else 0 for s in range(44)])
    return out


def compare(names, rounding=ROUNDING, every=1, out_json=None, frames_out=None, rule="ref", contrast=True, mark_w=None):
    lay = Layout(names)
    nes_rgb, a2n = palette_maps()
    rows = build_rows(lay, BITMAP_BIN.read_bytes(), mark_w, rounding == "mark")
    recs_c = [band_colour_counts(r, a2n) for k, r in enumerate(frames(names)) if k % 8 == 0]
    bad, zones = zone_split(a2n, recs_c)
    zcol = ZoneColours(a2n, zones, rule, contrast=contrast)
    prev_trace = None
    tot = Counter()
    per_line = Counter()
    nfr = 0
    worst = []
    mark_check = Counter()
    for k, rec in enumerate(frames(names)):
        if rec["trace"] != prev_trace:
            zcol.reset(); prev_trace = rec["trace"]
        zc = zcol(rec)                      # stateful: every frame, in order
        if k % every:
            continue
        pal = frame_palette(rec, a2n, zones, zc)
        ideal, nespal, nes = render_frame(lay, rows, rec, pal, zones, a2n, rounding)
        # classes: palette (ideal vs NES-palette exact geometry), rounding (NES-palette exact vs NES), total
        c_pal = int(np.count_nonzero(ideal[:, CMP] != nespal[:, CMP]))
        c_geo = int(np.count_nonzero(nespal[:, CMP] != nes[:, CMP]))
        c_tot = int(np.count_nonzero(ideal[:, CMP] != nes[:, CMP]))
        # rounding class only on lines with odd a0?
        odd_lines = [i for i, L in enumerate(BAND) if lay.a0(rec, L) & 1]
        c_geo_even = int(np.count_nonzero((nespal != nes)[[i for i in range(115) if i not in odd_lines]][:, CMP]))
        # live a0 equals the model's a0
        a0_bad = sum(1 for L in BAND if (lay.a0_live(rec, L) != lay.a0(rec, L)))
        # marking rule vs the traced bitmap
        bv = unpack_bitmap(rec["bm"])
        phase = (rec["zd"][0x2B] >> 4) & 15
        for L in MARKED:
            on = bv[192 * CANON[L] + mark_x(L)] == 1
            mark_check["ok" if on == mark_on(L, phase) else "bad"] += 1
        tot["pal"] += c_pal; tot["geo"] += c_geo; tot["tot"] += c_tot; tot["geo_even_lines"] += c_geo_even
        tot["a0_bad"] += a0_bad
        tot["odd_line_frames"] += len(odd_lines); tot["line_frames"] += 115
        tot["pixels"] += 115 * int(CMP.sum())
        for i in range(115):
            per_line[BAND[i]] += int(np.count_nonzero(ideal[i, CMP] != nes[i, CMP]))
        worst.append((c_tot, rec["trace"], rec["i"], c_pal, c_geo))
        nfr += 1
        if frames_out is not None and (rec["trace"], rec["i"]) in frames_out:
            frames_out[(rec["trace"], rec["i"])] = {"ideal": ideal, "nespal": nespal, "nes": nes, "pal": pal}
    worst.sort(reverse=True)
    res = {"traces": names, "frames": nfr, "rounding": rounding, "zones": zones, "zone_split_band_px_bad_sampled": bad,
           "zone_colour_rule": {"rule": rule, "ref_lines": REF_LINES, "persist": PERSIST, "contrast": contrast},
           "mismatch_per_frame": {k: round(v / nfr, 1) for k, v in tot.items() if k not in ("pixels", "line_frames", "odd_line_frames")},
           "pixels_per_frame": tot["pixels"] // nfr, "odd_a0_line_fraction": round(tot["odd_line_frames"] / tot["line_frames"], 4),
           "a0_live_mismatches": tot["a0_bad"], "marking_rule_vs_trace": dict(mark_check),
           "worst_frames [total, trace, i, palette, rounding]": worst[:5],
           "worst_lines": dict(Counter(per_line).most_common(8))}
    print(json.dumps(res, indent=1))
    if out_json:
        Path(out_json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return res


def edges(img_row: np.ndarray) -> list[int]:
    """screen x (2..253) where the colour changes from the previous pixel."""
    r = img_row[MARGIN:MARGIN + 252]
    return [MARGIN + int(x) for x in np.nonzero(r[1:] != r[:-1])[0] + 1]


def jitter(names, rounding=ROUNDING, out_json=None, mark_w=None):
    """Half-pixel rounding over time: edge positions of the NES picture vs the ideal 1.5x render (same NES
    palette rules, so only geometry differs), and the frame-to-frame edge steps of both."""
    lay = Layout(names)
    nes_rgb, a2n = palette_maps()
    rows = build_rows(lay, BITMAP_BIN.read_bytes(), mark_w, rounding == "mark")
    zones = [[7, 0], [1, 2, 3], [4, 5]]
    off = Counter()
    step_ideal = Counter()
    step_nes = Counter()
    step_pair = Counter()
    prev = None
    nfr = 0
    for rec in frames(names):
        pal = frame_palette(rec, a2n, zones)
        _, nespal, nes = render_frame(lay, rows, rec, pal, zones, a2n, rounding)
        cur = {}
        for i, Lb in enumerate(BAND):
            ei, en = edges(nespal[i]), edges(nes[i])
            if len(ei) == len(en):
                for a, b in zip(ei, en):
                    off[b - a] += 1
                cur[Lb] = (ei, en)
            else:
                off["edge_count_differs"] += 1
        if prev is not None and prev[0] == rec["trace"]:
            for Lb, (ei, en) in cur.items():
                if Lb in prev[1] and len(prev[1][Lb][0]) == len(ei) and len(prev[1][Lb][1]) == len(en):
                    for a0_, a1_, b0_, b1_ in zip(prev[1][Lb][0], ei, prev[1][Lb][1], en):
                        if a1_ != a0_ or b1_ != b0_:
                            step_ideal[a1_ - a0_] += 1
                            step_nes[b1_ - b0_] += 1
                            step_pair[f"{a1_ - a0_}/{b1_ - b0_}"] += 1
        prev = (rec["trace"], cur)
        nfr += 1
    res = {"frames": nfr, "rounding": rounding,
           "edge_offset_nes_minus_ideal": {str(k): v for k, v in sorted(off.items(), key=lambda t: str(t[0]))},
           "edge_step_ideal": {str(k): v for k, v in sorted(step_ideal.items())},
           "edge_step_nes": {str(k): v for k, v in sorted(step_nes.items())},
           "edge_step_ideal/nes_top": dict(step_pair.most_common(10))}
    print(json.dumps(res, indent=1))
    if out_json:
        Path(out_json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return res


def stats(names, rounding=ROUNDING, mark_w=None):
    lay = Layout(names)
    rows = build_rows(lay, BITMAP_BIN.read_bytes(), mark_w, rounding == "mark")
    res = {"frames": lay.n_frames, "traces": names,
           "road_rel_window_start": [min(lay.rel[L][0] for L in ROAD), max(lay.rel[L][1] for L in ROAD)],
           "horizon_rel_window_start": [min(lay.rel[L][0] for L in HZ), max(lay.rel[L][1] for L in HZ)],
           "road_row_span_atari_px": lay.rmax_road - lay.rmin_road, "road_row_width_nes_px": lay.width_road,
           "horizon_row_span_atari_px": lay.rmax_hz - lay.rmin_hz, "horizon_row_width_nes_px": lay.width_hz,
           "max_a0": max(lay.D[k] for k in range(51)), "D": lay.D, "KH": lay.KH,
           "nametable_rows": {"road": 102, "horizon": 13, "marking_on_variants": len(MARKED), "labels": 16,
                              "total_used": 102 + 13 + len(MARKED), "free": 240 - (102 + 13 + len(MARKED) + 16)},
           "rounding": rounding, "mark_w": MARK_W if mark_w is None else mark_w,
           "chr": chr_count(lay, rows, rounding)}
    print(json.dumps(res, indent=1))
    return res


def main() -> int:
    global MARK_W
    ap =argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("stats", "compare", "jitter", "gen"))
    ap.add_argument("--traces", default="day,night")
    ap.add_argument("--rounding", default=ROUNDING, choices=("mark", "floor", "ceil"),
                    help="floor (default, built) / ceil / mark (rejected analysis: ceil on marking lines with even am)")
    ap.add_argument("--mark-w", type=int, default=None,
                    help=f"marking dash width in NES px (default {MARK_W}; 0 = old natural 1.5x width)")
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--rule", default="ref", choices=("ref", "majority"),
                    help="zone band colour rule: ref (flicker fix, default) or majority (old)")
    ap.add_argument("--no-contrast", action="store_true", help="keep night band $02 -> $0F (invisible on $0F ground)")
    args = ap.parse_args()
    names = args.traces.split(",")
    if args.cmd == "stats":
        stats(names, args.rounding, args.mark_w)
    elif args.cmd == "compare":
        compare(names, args.rounding, args.every, args.json, rule=args.rule, contrast=not args.no_contrast, mark_w=args.mark_w)
    elif args.cmd == "jitter":
        jitter(names, args.rounding, args.json, args.mark_w)
    else:
        if args.mark_w is not None:
            MARK_W = args.mark_w                       # build_rows default for the ROM data
        if args.rounding != "floor":
            raise SystemExit("gen: only --rounding floor is built (the kernel reads TX/TC/TN at a0)")
        import spike_a_gen
        spike_a_gen.L.MARK_W = MARK_W                  # spike_a_gen imports this file as a separate module
        spike_a_gen.generate(names, rule=args.rule, contrast=not args.no_contrast)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
