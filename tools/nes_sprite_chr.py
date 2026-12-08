#!/usr/bin/env python3
"""Stage 5 step 3 (docs/STAGE5_OAM_DESIGN.md section 6, user decision 2026-12-05: CHR option 1): per-leg sprite sets
for CHR-RAM bank 1 ($1000 = the band's sprite table), uploaded at boot / leg start with the display off.

Art from the validated Atari sprite model (tools/atari_sprite_model.py, read only) and the extracted slices
(assets/atari/extracted/sprites/index.json); tiles at the D15 1.5x rule; 8x16 tiles (one aligned pair each).

  python -I tools/nes_sprite_chr.py gen      # -> src/nes/gen/spr_data.s + spr_m2.s (bank 4), spr_tab.s (_FIXHI),
                                             #    spr_rs.s (bank 5: roadside tables, M2b), *.json
  python -I tools/nes_sprite_chr.py report   # set sizes only

Sets: one per (terrain $30 = $09..$0E) x (class: normal / $9D steering+construction / $9F rain+condemned, from
tab_91C5[$32]).  Normal legs carry the day AND the night pages (a leg can cross dusk / dawn; the lights type keeps
night pages by day).  Roadside types {0, 1, 2, terrain - 6} (types 7/8 only show at night, 0 only by day: the union
is the day set).  Player car (6 frames) and clouds (16 cc and 8 cc) in every set at FIXED slots (same in every set).
Dedupe: identical tiles and H-flips (the car: H only, so its OAM Y never moves); traffic / roadside / clouds also
V and HV (the builder adds the Y offset for a V-flipped strip).
Pixel values (M2b, user 2026-12-08): traffic / car / roadside tiles use 0-2, CLOUD tiles use 0 and 3 (entry 3 of the one
builder-owned sprite palette CLOUD_PAL holds the cloud colour, so the clouds need no entry-1 slot).  Snap (one colour-clock parity for single-width
shapes) is used only if a set does not fit: the generator reports which sets needed it (none, or listed).

Bank 1 $1000 pairs that must stay blank: the tile indices the top-region BG shows on lines 61-62 after the line-60
bank switch (nametable rows T8/T9: read from src/nes/gen/road_init.s) and sprite 0's pair 32/33 (rows 7-15 fetched
from bank 1).  Everything else is free."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sprite_model as sm  # noqa: E402

ROOT = sm.ROOT
GEN = ROOT / "src" / "nes" / "gen"
IMG = bytearray(sm.IMAGE)
IDX = json.loads((ROOT / "assets/atari/extracted/sprites/index.json").read_text())
TERRAINS = range(0x09, 0x0F)
CLASSES = ("normal", "p9D", "p9F")
SPR0_PAIR = 16                      # sprite 0 = tiles 32/33 (road_gen.h RD_SPR_HIT 33)
CAR_Y_BEAM = 170


# ----------------------------------------------------------------------------- pixel rows (D15 1.5x)
def nes_rows(rows_cc, par):
    """rows of per-colour-clock values -> rows of NES px (start colour clock parity par), as tools/atari_sprite_chr.py."""
    out = []
    for cc in rows_cc:
        d = {}
        for k, v in enumerate(cc):
            c = k + par
            for x in range((c * 3) >> 1, ((c + 1) * 3) >> 1):
                d[x - ((par * 3) >> 1)] = v
        out.append([d.get(x, 0) for x in range(max(d) + 1)])
    return out


def bits(b, mult):
    return [v for i in range(8) for v in [b >> (7 - i) & 1] * mult]


def two_layer(a_bytes, b_bytes, mult):
    rows = []
    for a, b in zip(a_bytes, b_bytes):
        A, B = bits(a, mult), bits(b, mult)
        rows.append([1 if x else (2 if y else 0) for x, y in zip(A, B)])
    return rows


def cut(rows_px, trim=True):
    """8x16 tiles of a shape: rows top-aligned (leading blank rows dropped when trim), columns from the first content
    column (trim) or from 0; list of (column offset, tile)."""
    rows = [list(r) for r in rows_px]
    if trim:
        while rows and not any(rows[0]): rows.pop(0)
    while rows and not any(rows[-1]): rows.pop()
    if not rows:
        return []
    w = max(len(r) for r in rows)
    rows = [r + [0] * (w - len(r)) for r in rows]
    cols = [x for x in range(w) if any(r[x] for r in rows)]
    x0 = cols[0] if trim else 0
    out = []
    for s in range(0, len(rows), 16):
        strip = rows[s:s + 16] + [[0] * w] * max(0, 16 - len(rows[s:s + 16]))
        for tx in range(x0, (cols[-1] if trim else w - 1) + 1, 8):
            t = tuple(tuple(r[tx + i] if tx + i < w else 0 for i in range(8)) for r in strip)
            if any(any(r) for r in t):
                out.append((tx - x0, t))
    return out


def hflip(t):
    return tuple(tuple(reversed(r)) for r in t)


def vflip(t):
    return tuple(reversed(t))


def canon(t, allow_v=True):
    """(canonical tile, flip bits as OAM attr bits 6-7: $40 H, $80 V) such that flip(canonical) = t."""
    cands = [(t, 0x00), (hflip(t), 0x40)]
    if allow_v:
        cands += [(vflip(t), 0x80), (vflip(hflip(t)), 0xC0)]
    best = min(cands, key=lambda c: c[0])
    return best


# ----------------------------------------------------------------------------- shapes
def car_frames():
    """6 frames (wheel Y 0..2 x line-172 byte $3C / $BD): rows 13 x 24 px (16 cc double width = 3 px per bit,
    parity invariant), cut at columns 0 / 8 / 16 (not trimmed: sprite x = x_nes($3F) + 8 i)."""
    p0, p1 = list(IMG[0x8CD9:0x8CD9 + 13]), list(IMG[0x8CCC:0x8CCC + 13])
    frames = []
    for y in range(3):
        for r172 in (0x3C, 0xBD):
            q0 = list(p0); q0[2] = r172
            src = 0x9400 | IMG[0x9626 + y]
            q0[10:13] = IMG[src:src + 3]
            rows = nes_rows(two_layer(q0, p1, 2), 0)
            rows = [r + [0] * (24 - len(r)) for r in rows]
            tiles = []
            for i in range(3):
                t = tuple(tuple(rows[ln][8 * i + k] if ln < 13 else 0 for k in range(8)) for ln in range(16))
                tiles.append(t)
            frames.append({"wheel_y": y, "r172": r172, "tiles": tiles})
    return frames


CLOUD_VALUE = 3      # pixel value of the cloud tiles (M2b): palette entry 3
CLOUD_PAL = 1        # the sprite palette whose entry 3 is the cloud colour (shadow +18); cloud OAM attr = flip | $20 | 1


def cloud_rows(mult, par):
    """NES pixel rows of the horizon object ($10E6, 7 rows) in pixel value CLOUD_VALUE."""
    return nes_rows([[CLOUD_VALUE * v for v in bits(b, mult)] for b in IMG[0x10E6:0x10E6 + 7]], par)


def cloud_tiles(snap):
    out = []
    for mult in (2, 1):
        for par in ((0,) if (snap and mult == 1) else (0, 1)):
            out += [t for _, t in cut(cloud_rows(mult, par))]
    return out


SLICES = IDX["traffic_slices_measured"]


def traffic_mult(pg, band):
    return 2 if band < 2 and pg not in (0x97, 0x91) and pg < 0x9C or (band < 2 and pg >= 0x9C) else 1


def traffic_tiles(pages, snap):
    out = []
    blink = [bytearray(IMG), bytearray(IMG)]
    blink[0][0x993A] = 0xC3; blink[1][0x993A] = 0x00
    for name, v in SLICES.items():
        pg = int(name[9:11], 16); band = int(name[-1])
        if pg not in pages:
            continue
        hi, lo = int(v["p2"][3:5], 16), int(v["p2"][-2:], 16)
        mult = traffic_mult(pg, band)
        for mem in (blink if pg == 0x99 else [IMG]):
            a = [mem[pg * 256 + o] for o in range(hi, lo - 1, -1)]
            b = [mem[(pg - 1) * 256 + o] for o in range(hi, lo - 1, -1)]
            for par in ((0,) if (snap and mult == 1) else (0, 1)):
                out += [t for _, t in cut(nes_rows(two_layer(a, b, mult), par))]
    return out


RS_APPS = 7          # approach classes whose tiles the sets carry: 0-5 + app 6 (the far dot, M2b)


def roadside_tiles(types, snap):
    out = []
    for t in sorted(types):
        for a in range(RS_APPS):
            src = IMG[0x86F1 + t] << 8 | IMG[0x87F8 + a]
            sz = IMG[0x10F6 + t] if a < 2 else 0
            mult = 2 if sz else 1
            rows = []
            for b in IMG[src:src + 17]:
                row = []
                for k in (3, 2, 1, 0):
                    for bit in (1, 0):
                        row += [1 if b >> (2 * k + bit) & 1 else 0] * mult
                rows.append(row)
            for par in ((0,) if (snap and mult == 1) else (0, 1)):
                out += [tt for _, tt in cut(nes_rows(rows, par))]
    return out


def page_of_class(cls):
    return {"normal": {0x97, 0x99, 0x9B, 0x91, 0x93, 0x95}, "p9D": {0x9D}, "p9F": {0x9F}}[cls]


# ----------------------------------------------------------------------------- free pairs of bank 1 $1000
def reserved_pairs():
    """Pairs that must stay blank in bank 1 $1000: the BG tile indices of nametable rows T8/T9 (lines 61-62 show
    rows 71/72 with BG $1000 after the line-60 switch) and sprite 0's pair."""
    src = (GEN / "road_init.s").read_text()
    res = {SPR0_PAIR}
    for sym in ("_rd_nt0", "_rd_nt1"):
        m = re.search(rf"^{sym}::\s*\n((?:\s*\.db[^\n]*\n)+)", src, re.M)
        if not m:
            raise SystemExit(f"{sym} not found in road_init.s")
        vals = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", m.group(1))]
        if len(vals) < 1024:
            raise SystemExit(f"{sym}: {len(vals)} bytes")
        for row in (8, 9):
            for v in vals[32 * row:32 * row + 32]:
                res.add(v >> 1)
    return sorted(res)


# ----------------------------------------------------------------------------- sets
def build(snap_all=False):
    car = car_frames()
    car_c = []                                   # fixed: car (H flip only), then clouds
    car_ref = []
    for f in car:
        refs = []
        for t in f["tiles"]:
            c, fl = canon(t, allow_v=False)
            if c not in car_c:
                car_c.append(c)
            refs.append((car_c.index(c), fl))
        car_ref.append(refs)
    sets = []
    for cls in CLASSES:
        for ter in TERRAINS:
            for snap in ((True,) if snap_all else (False, True)):
                fixed = list(car_c)
                for t in cloud_tiles(snap):
                    c, _ = canon(t)
                    if c not in fixed:
                        fixed.append(c)
                rest = []
                for t in traffic_tiles(page_of_class(cls), snap) + roadside_tiles({0, 1, 2, ter - 6}, snap):
                    c, _ = canon(t)
                    if c not in fixed and c not in rest:
                        rest.append(c)
                sets.append({"class": cls, "terrain": ter, "snap": snap, "fixed": fixed, "rest": rest})
    return car, car_ref, car_c, sets


def chr_bytes(t):
    out = bytearray()
    for half in (0, 8):
        p0 = [sum(((t[half + r][x] & 1) << (7 - x)) for x in range(8)) for r in range(8)]
        p1 = [sum(((t[half + r][x] >> 1) << (7 - x)) for x in range(8)) for r in range(8)]
        out += bytes(p0) + bytes(p1)
    return bytes(out)


def choose():
    car, car_ref, car_c, sets = build()
    reserved = reserved_pairs()
    free = [p for p in range(128) if p not in reserved]
    chosen = {}
    for s in sets:
        key = (s["class"], s["terrain"])
        n = len(s["fixed"]) + len(s["rest"])
        if key not in chosen and (not s["snap"] or n <= len(free)):
            if n <= len(free) or s["snap"]:
                chosen[key] = s
    for key, s in chosen.items():
        n = len(s["fixed"]) + len(s["rest"])
        if n > len(free):
            raise SystemExit(f"set {key}: {n} tiles > {len(free)} free pairs even with snap")
    # fixed block must be identical in every chosen set (the car / cloud slots are set-independent)
    fixed0 = None
    for s in chosen.values():
        if fixed0 is None or len(s["fixed"]) > len(fixed0):
            fixed0 = s["fixed"]
    for s in chosen.values():
        extra = [t for t in s["fixed"] if t not in fixed0]
        s["rest"] = extra + [t for t in s["rest"] if t not in fixed0]
        s["fixed"] = fixed0
    # AFTER the unification: a snap set grows by the other sets' fixed tiles, so the size test above is not enough
    for key, s in chosen.items():
        tiles = s["fixed"] + s["rest"]
        if len(tiles) > len(free):
            raise SystemExit(f"set {key}: {len(tiles)} tiles > {len(free)} free pairs after the fixed block was unified")
        if len(set(tiles)) != len(tiles):
            raise SystemExit(f"set {key}: duplicate tiles")
    check_pixel_values(car_c, chosen)
    return car, car_ref, car_c, chosen, free, reserved


def values_of(t):
    return {v for r in t for v in r} - {0}


def check_pixel_values(car_c, chosen):
    """Entry 3 of the builder palettes belongs to the clouds: no car / traffic / roadside tile may use pixel value 3, and
    every cloud tile uses only value 3."""
    cloud = {canon(t)[0] for snap in (False, True) for t in cloud_tiles(snap)}
    assert all(values_of(t) == {CLOUD_VALUE} for t in cloud)
    assert all(values_of(t) <= {1, 2} for t in car_c)
    for cls in CLASSES:
        for ter in TERRAINS:
            for snap in (False, True):
                for t in traffic_tiles(page_of_class(cls), snap) + roadside_tiles({0, 1, 2, ter - 6}, snap):
                    assert values_of(t) <= {1, 2}, "value 3 in a traffic / roadside tile"
    for key, s in chosen.items():
        for t in s["fixed"] + s["rest"]:
            assert (t in cloud) == (CLOUD_VALUE in values_of(t)), f"{key}: pixel value 3 outside the cloud tiles"


def report():
    car, car_ref, car_c, chosen, free, reserved = choose()
    print(f"free pairs in bank 1 $1000: {len(free)} (reserved {reserved})")
    print(f"car tiles {len(car_c)}; fixed block {len(next(iter(chosen.values()))['fixed'])}")
    pool = set()
    for (cls, ter), s in sorted(chosen.items()):
        n = len(s["fixed"]) + len(s["rest"])
        pool |= set(s["fixed"]) | set(s["rest"])
        print(f"  {cls:6s} terrain ${ter:02X}: {n} tiles{' (SNAP)' if s['snap'] else ''}")
    print(f"pool {len(pool)} distinct tiles = {32 * len(pool)} B")
    return chosen


def gen(out_dir=None):
    car, car_ref, car_c, chosen, free, reserved = choose()
    out_dir = Path(out_dir) if out_dir else GEN
    out_dir.mkdir(parents=True, exist_ok=True)
    pool = []
    for key in sorted(chosen):
        s = chosen[key]
        for t in s["fixed"] + s["rest"]:
            if t not in pool:
                pool.append(t)
    size = 32 * len(pool) + sum(2 * (len(s["fixed"]) + len(s["rest"])) + 3 for s in chosen.values()) + 128
    if size > 0x4000:
        raise SystemExit(f"bank 4 overflow: pool {len(pool)} tiles")
    nfix = len(next(iter(chosen.values()))["fixed"])
    o = [";", "; spr_data.s - GENERATED by tools/nes_sprite_chr.py (do not edit).",
         "; Bank 4: sprite tile pool (8x16 tiles, 32 B: top tile planes 0/1, bottom tile planes 0/1) and per-leg sets",
         "; (list of pool tile addresses, uploaded to CHR-RAM bank 1 $1000 pairs _spr_pairs[k] by src/nes/sprites.s).", ";",
         "        .module spr_data", "        .globl  _spr_set_lo, _spr_set_hi, _spr_set_n, _spr_pairs",
         "        .area   _CODE_4"]
    o.append("_spr_pairs::        ; slot k -> pair number in bank 1 $1000 (OAM tile = 2 * pair + 1)")
    for i in range(0, len(free), 16):
        o.append("        .db " + ",".join(f"0x{p:02X}" for p in free[i:i + 16]))
    keys = [(cls, ter) for cls in CLASSES for ter in TERRAINS]
    for (cls, ter) in keys:
        s = chosen[(cls, ter)]
        o.append(f"spr_set_{cls}_{ter:02X}:   ; {len(s['fixed']) + len(s['rest'])} tiles{' (snap)' if s['snap'] else ''}")
        ids = [pool.index(t) for t in s["fixed"] + s["rest"]]
        for i in range(0, len(ids), 8):
            o.append("        .dw " + ",".join(f"spr_t{j}" for j in ids[i:i + 8]))
    for j, t in enumerate(pool):
        b = chr_bytes(t)
        o.append(f"spr_t{j}:")
        o.append("        .db " + ",".join(f"0x{x:02X}" for x in b[:16]))
        o.append("        .db " + ",".join(f"0x{x:02X}" for x in b[16:]))
    o.append("; set table: index = class * 6 + terrain - 9 (class 0 normal, 1 $9D, 2 $9F)")
    o.append("_spr_set_lo::\n        .db " + ",".join(f"<spr_set_{c}_{t:02X}" for c, t in keys))
    o.append("_spr_set_hi::\n        .db " + ",".join(f">spr_set_{c}_{t:02X}" for c, t in keys))
    o.append("_spr_set_n::\n        .db " + ",".join(str(len(chosen[k]["fixed"]) + len(chosen[k]["rest"])) for k in keys))
    (out_dir / "spr_data.s").write_text("\n".join(o) + "\n")
    # fixed-bank tables: car frames (tile, attr flips) and the class map of $32
    slot_pair = free
    t = [";", "; spr_tab.s - GENERATED by tools/nes_sprite_chr.py (do not edit).", ";",
         "        .module spr_tab", "        .globl  _spr_car_t, _spr_car_a, _spr_class", "        .area   _FIXHI",
         "_spr_car_t::        ; frame f = 2 * wheel Y + (line-172 byte = $BD), 3 sprites (left, middle, right): OAM tile"]
    ct, ca = [], []
    for refs in car_ref:
        for slot, fl in refs:
            ct.append(2 * slot_pair[slot] + 1)
            ca.append(fl)
    t.append("        .db " + ",".join(f"0x{v:02X}" for v in ct))
    t.append("_spr_car_a::        ; OAM attribute flip bits of the same sprites (palette bits added by the builder)")
    t.append("        .db " + ",".join(f"0x{v:02X}" for v in ca))
    t.append("_spr_class::        ; $32 -> class * 6 (0 normal, 6 $9D, 12 $9F) from tab_91C5[$32] (only $32 1-4 are hazard legs)")
    cm = []
    for k in range(8):
        pg = IMG[0x91C5 + k] if k else 0
        cm.append(6 if pg == 0x9D else 12 if pg == 0x9F else 0)
    t.append("        .db " + ",".join(str(v) for v in cm))
    (out_dir / "spr_tab.s").write_text("\n".join(t) + "\n")
    data_bytes = len(free) + 2 * sum(len(chosen[k]["fixed"]) + len(chosen[k]["rest"]) for k in keys) + 32 * len(pool) + 3 * len(keys)
    meta = {"spr_data_bytes": data_bytes, "free_pairs": free, "reserved_pairs": reserved, "pool_tiles": len(pool), "fixed_slots": nfix,
            "car_tiles": len(car_c),
            "car_frames": [{"wheel_y": f["wheel_y"], "r172": f["r172"], "oam_tile": ct[3 * i:3 * i + 3],
                            "attr": ca[3 * i:3 * i + 3]} for i, f in enumerate(car)],
            "car_y_beam": CAR_Y_BEAM,
            "sets": {f"{c}_{t:02X}": {"tiles": len(chosen[(c, t)]["fixed"]) + len(chosen[(c, t)]["rest"]),
                                      "snap": chosen[(c, t)]["snap"]} for c, t in keys},
            "class_of_32": cm}
    (out_dir / "spr_gen.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"spr_data.s: pool {len(pool)} tiles ({32 * len(pool)} B), {len(keys)} sets, {data_bytes} bytes in bank 4; spr_tab.s; free pairs {len(free)}")
    for k in keys:
        s = chosen[k]
        print(f"  {k[0]:6s} ${k[1]:02X}: {len(s['fixed']) + len(s['rest'])}{' snap' if s['snap'] else ''}")
    emit_rs(rs_tables(chosen, free), out_dir, "spr_rs")
    check_rs_colours()


# ============================================================================= Milestone 2: traffic + cloud tables
# docs/STAGE5_M2_FORMAT.md.  Everything below only READS the sets (choose()).
M2_PAGE = {0: 0x97, 1: 0x99, 2: 0x9B, 3: 0x91, 4: 0x93, 5: 0x95, 6: 0x9D, 7: 0x9F}   # shape group G -> actual P2 page
M2_CLASS = ["normal"] * 6 + ["p9D", "p9F"]
M2_SLOT = {"traffic": 15, "roadside": 31, "clouds": 37}      # first OAM slot of each region
M2_NSLOT = {"traffic": 16, "roadside": 6, "clouds": 6}
CLOUD_Y0 = 62                                                # P0 horizon object: beam 70 = NES line 63 = OAM Y 62
DESC = 12                                                    # descriptor bytes: n, ycal, xmask, 3 x (dx, tile, flip)


def cut2(rows_px):
    """As cut(trim=True) for one strip, but also returns the dropped leading blank rows t0 and the first content column
    x0: (t0, x0, [(tx, tile)]) with tx the absolute column of each 8-px tile in the shape's pixel rows."""
    rows = [list(r) for r in rows_px]
    t0 = 0
    while rows and not any(rows[0]):
        rows.pop(0)
        t0 += 1
    while rows and not any(rows[-1]):
        rows.pop()
    if not rows:
        return t0, 0, []
    assert len(rows) <= 16, "more than one 8x16 strip"
    w = max(len(r) for r in rows)
    rows = [r + [0] * (w - len(r)) for r in rows]
    cols = [x for x in range(w) if any(r[x] for r in rows)]
    x0 = cols[0]
    strip = rows + [[0] * w] * (16 - len(rows))
    out = []
    for tx in range(x0, cols[-1] + 1, 8):
        t = tuple(tuple(r[tx + i] if tx + i < w else 0 for i in range(8)) for r in strip)
        if any(any(r) for r in t):
            out.append((tx, t))
    return t0, x0, out


def apply_flip(c, fl):
    t = c
    if fl & 0x40:
        t = hflip(t)
    if fl & 0x80:
        t = vflip(t)
    return t


GREY_LADDER = (0x0F, 0x2D, 0x00, 0x10, 0x3D, 0x20)


def day_car_table(a2n):
    """D42 (user, 2026-12-07, shots/road_car_scenarios.png panel D): by day cars are one NES step darker than a2n and
    their detail is black. Chromatic: row - 1 (row 0 stays). Greys: one ladder step down. Never $2D (= the day road)."""
    def dk(c):
        if c in GREY_LADDER:
            r = GREY_LADDER[max(GREY_LADDER.index(c) - 1, 0)]
            return 0x0F if r == 0x2D else r
        assert 1 <= (c & 15) <= 12, hex(c)
        return c - 0x10 if c >= 0x10 else c
    t = [dk(int(v)) for v in a2n]
    assert len(t) == 128 and 0x2D not in t and 0x0D not in t and t[0] == 0x0F
    return t


def hg_table():
    """$32 -> shape group of a hazard leg (6 = $9D, 7 = $9F), $FF = normal leg (_spr_hg; bank-5 copy _rs_hg)."""
    hg = []
    for k in range(8):
        pg = IMG[0x91C5 + k] if k else 0
        hg.append(6 if pg == 0x9D else 7 if pg == 0x9F else 0xFF)
    return hg


def x_table():
    """D15 x of colour clock h, signed (_spr_xn_lo/hi; bank-5 copy _rs_xn_lo/hi)."""
    return [(((h - 0x2C) * 3) >> 1) + 2 for h in range(256)]


# every Atari colour byte the roadside object can have in $22: tab_9116[type 0-2, 4-8], type 3 = (RANDOM & $F0) | 8,
# night spawn ($00 < 4) = $04 ($B2EC-$B304)
def rs_colour_bytes():
    return sorted({IMG[0x9116 + t] for t in (0, 1, 2, 4, 5, 6, 7, 8)} | {h << 4 | 8 for h in range(16)} | {4})


def rs_day_colour(a2n_dk, a):
    """NES colour of roadside colour byte `a` by day (not the snow night): D42 table _spr_a2n_dk; where that says black
    ($0F) the roadside keeps the darkest non-black step: greys -> $00, $10 / $C0 -> $09 (= the first non-black entry of
    the table going up in luminance within the hue; asserted by check_rs_colours)."""
    v = a2n_dk[a >> 1]
    if v == 0x0F:
        v = 0x00 if a < 0x10 else 0x09
    return v


def check_rs_colours():
    """No reachable $22 value is black by day, and the two-constant form equals the luminance-step rule."""
    import spike_a_layout as L
    dk = day_car_table(L.palette_maps()[1])
    for a in rs_colour_bytes():
        j = a >> 1
        while dk[j] == 0x0F:
            assert (j & 7) < 7
            j += 1
        assert rs_day_colour(dk, a) == dk[j] and dk[j] != 0x0F, f"roadside colour ${a:02X}"


def m2_tables(chosen, free):
    """Build every M2 table.  Returns a dict of byte arrays / lists + descriptor stats (see emit_m2)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import spike_a_layout as L
    nes_rgb, a2n = L.palette_maps()
    sky = [int(v) for v in L.sky_a2n(a2n)]
    blink = {True: bytearray(IMG), False: bytearray(IMG)}
    blink[True][0x993A] = 0xC3
    blink[False][0x993A] = 0x00

    def slot_of(cls, c):
        slots = set()
        for ter in TERRAINS:
            s = chosen[(cls, ter)]
            lst = s["fixed"] + s["rest"]
            if c in lst:
                slots.add(lst.index(c))
            else:
                raise SystemExit(f"M2: tile missing from set {cls} ${ter:02X}")
        if len(slots) != 1:
            raise SystemExit(f"M2: traffic/cloud tile sits in different slots across terrains of {cls}: {slots}")
        return slots.pop()

    def make_desc(cls, rows_px, cap):
        t0, x0, tiles = cut2(rows_px)
        ents = []
        for tx, t in tiles:
            c, fl = canon(t)
            assert apply_flip(c, fl) == t
            ents.append((tx, 2 * free[slot_of(cls, c)] + 1, fl))
        assert len(ents) <= cap, f"more than {cap} sprites in a shape"
        return t0, ents

    def pack(n, ycal, xmask, ents):
        b = [n, ycal & 255, xmask]
        for tx, tile, fl in ents:
            assert 0 <= tx < 256
            b += [tx, tile, fl]
        b += [0] * (DESC - len(b))
        return bytes(b)

    descs = {}                     # bytes -> label index
    order = []
    ptr = {}                       # table index -> desc bytes
    info = []
    empty = bytes(DESC)

    def reg(b):
        if b not in descs:
            descs[b] = len(order)
            order.append(b)
        return descs[b]

    reg(empty)
    for G in range(8):
        pg, cls = M2_PAGE[G], M2_CLASS[G]
        snap = G < 6
        for band in range(7):
            name = f"traffic_p{pg:02X}_band{band}"
            v = SLICES.get(name)
            variants = [(band, False)]
            if pg == 0x99 and band == 0:
                variants = [(0, False), (7, True)]            # band index 7 = the $993A blink-on variant
            for bidx, bl in variants:
                for par in (0, 1):
                    idx = G * 16 + par * 8 + bidx
                    if v is None:
                        ptr[idx] = reg(empty)
                        continue
                    hi, lo = int(v["p2"][3:5], 16), int(v["p2"][-2:], 16)
                    mult = traffic_mult(pg, band)
                    mem = blink[bl] if pg == 0x99 else IMG
                    a = [mem[pg * 256 + o] for o in range(hi, lo - 1, -1)]
                    b = [mem[(pg - 1) * 256 + o] for o in range(hi, lo - 1, -1)]
                    snapped = snap and mult == 1
                    pe = 0 if snapped else par
                    t0, ents = make_desc(cls, nes_rows(two_layer(a, b, mult), pe), 3 if band < 2 else 2)
                    d = pack(len(ents), 177 - hi + t0, 0xFE if snapped else 0xFF, ents)
                    ptr[idx] = reg(d)
                    info.append({"G": G, "page": pg, "band": band, "blink": bl, "par": par, "mult": mult,
                                 "snap": snapped, "hi": hi, "t0": t0, "n": len(ents)})
    for G in range(8):                                        # unused band-7 entries -> empty
        for par in (0, 1):
            for bidx in range(8):
                ptr.setdefault(G * 16 + par * 8 + bidx, reg(empty))
    # clouds: 7 rows x 2 objects; 16 cc (day / night) or 8 cc (fog); exact in every set (fixed block holds both parities)
    cloud = {}
    for kind, (mult, par) in enumerate(((2, 0), (1, 0), (1, 1))):
        t0, ents = make_desc("normal", cloud_rows(mult, par), 3)
        cloud[kind] = reg(pack(len(ents), CLOUD_Y0 + t0, 0xFF, ents))
        if mult == 2:                                        # parity invariant (checked)
            t1, e1 = make_desc("normal", cloud_rows(mult, 1), 3)
            assert (t1, e1) == (t0, ents), "16 cc cloud differs by parity"
    # classes of $32 (set index of the fixed _spr_class table is the same)
    hg = hg_table()
    c3_night = list(IMG[0x1056:0x1056 + 5]) + [0] * 3
    c3_day = list(IMG[0x105B:0x105B + 5]) + [0] * 3
    c2 = []
    for k in range(8):
        if k >= 5 or k == 0:
            c2 += [0] * 8
            continue
        p = IMG[0x104B + k] | IMG[0x1046 + k] << 8
        c2 += list(IMG[p:p + 7]) + [0]
    cloud_col = [sky[6], sky[4], sky[1]]                     # day $0C, night $08, fog $02 through the D27 sky ladder
    def hd(a, b):                                           # hue steps (circular, 12 hues; 0 / 13-15 = none) * 4
        ha, hb = (a if 1 <= a <= 12 else None), (b if 1 <= b <= 12 else None)
        if ha is None and hb is None:
            return 0
        if ha is None or hb is None:
            return 24
        d = abs(ha - hb)
        return min(d, 12 - d) * 4
    fb = [hd(a, b) for a in range(16) for b in range(16)]
    xn = x_table()
    return {"descs": order, "desc_index": descs, "ptr": ptr, "cloud": cloud, "hg": hg, "c3_night": c3_night,
            "c3_day": c3_day, "c2": c2, "cloud_col": cloud_col, "fb": fb, "xn": xn, "info": info, "a2n": [int(v) for v in a2n],
            "sky": sky, "a2n_dk": day_car_table(a2n)}


def emit_m2(tab, out_dir):
    o = [";", "; spr_m2.s - GENERATED by tools/nes_sprite_chr.py (do not edit).  Stage 5 step 3 milestone 2: traffic + cloud",
         "; OAM builder tables (docs/STAGE5_M2_FORMAT.md).  All data of the bank-4 builder; no code.", ";",
         "        .module spr_m2",
         "        .globl  _spr_shp_lo, _spr_shp_hi, _spr_cloud_dl, _spr_hg, _spr_c3_day, _spr_c3_night, _spr_c2, _spr_cloud_col,"
         " _spr_xn_lo, _spr_xn_hi, _spr_fb, _spr_a2n_dk",
         "        .area   _CODE_4"]

    def db(vals, per=16):
        return ["        .db " + ",".join(f"0x{int(v) & 255:02X}" for v in vals[i:i + per]) for i in range(0, len(vals), per)]

    o.append("; shape pointer: index = G * 16 + parity * 8 + band (band 7 = G 1 band 0 with $993A = $C3), 128 entries")
    o.append("_spr_shp_lo::")
    o += ["        .db " + ",".join(f"<spr_d{tab['ptr'][i + k]}" for k in range(8)) for i in range(0, 128, 8)]
    o.append("_spr_shp_hi::")
    o += ["        .db " + ",".join(f">spr_d{tab['ptr'][i + k]}" for k in range(8)) for i in range(0, 128, 8)]
    o.append("; cloud descriptor pointers: 0 = 16 cc (day / night), 1 = 8 cc (fog) even clock, 2 = 8 cc odd clock: lo[3], hi[3]")
    o.append("_spr_cloud_dl::")
    o.append("        .db " + ",".join(f"<spr_d{tab['cloud'][k]}" for k in range(3)) + "," + ",".join(f">spr_d{tab['cloud'][k]}" for k in range(3)))
    o.append("_spr_hg::           ; $32 -> shape group of a hazard leg (6 = $9D, 7 = $9F), $FF = normal leg")
    o += db(tab["hg"])
    o.append("_spr_c3_day::       ; Atari COLPM3 by $32, ground colour $42 != 0 (tab_105B)")
    o += db(tab["c3_day"])
    o.append("_spr_c3_night::     ; Atari COLPM3 by $32, $42 = 0 (tab_1056)")
    o += db(tab["c3_night"])
    o.append("_spr_c2::           ; Atari COLPM2 by $32 * 8 + band on hazard legs (tab_10C6 / tab_91B7); row 0 unused (type byte)")
    o += db(tab["c2"], 8)
    o.append("_spr_cloud_col::    ; NES colour of the horizon objects: day $0C, night $08, fog $02 (D27 sky ladder)")
    o += db(tab["cloud_col"])
    o.append("_spr_fb::           ; palette fallback: hue distance * 4, index = (hue of loaded colour) * 16 + hue of wanted; hues 1-12 on a circle, others = grey / black (both grey 0, grey vs hue 24)")
    o += db(tab["fb"])
    o.append("_spr_a2n_dk::       ; D42: day car colours (traffic body, COLPM3), index = Atari colour >> 1")
    o += db(tab["a2n_dk"])
    o.append("_spr_xn_lo::        ; D15 x of colour clock h: (((h - $2C) * 3) >> 1) + 2, 16 bit signed (lo)")
    o += db([v & 255 for v in tab["xn"]])
    o.append("_spr_xn_hi::        ; (hi)")
    o += db([(v >> 8) & 255 for v in tab["xn"]])
    o.append("; descriptors (12 B): n, ycal (OAM Y = ofs + ycal), xmask (clock & xmask), 3 x (dx, OAM tile, flip bits $40/$80)")
    for i, d in enumerate(tab["descs"]):
        o.append(f"spr_d{i}:")
        o += db(d, 12)
    (Path(out_dir) / "spr_m2.s").write_text("\n".join(o) + "\n")
    size = {"descriptors": len(tab["descs"]) * DESC, "shp_ptr": 256, "cloud_ptr": 6, "hg": 8, "c3": 16, "c2": 64,
            "cloud_col": 3, "fb": 256, "xn": 512}
    meta = {"bytes": size, "bytes_total": sum(size.values()), "n_descriptors": len(tab["descs"]),
            "slots": {"traffic": [M2_SLOT["traffic"], M2_NSLOT["traffic"]], "roadside": [M2_SLOT["roadside"], M2_NSLOT["roadside"]],
                      "clouds": [M2_SLOT["clouds"], M2_NSLOT["clouds"]], "cloud_y0": CLOUD_Y0},
            "traffic_slot_of_band": [[0, 3], [3, 3], [6, 2], [8, 2], [10, 2], [12, 2], [14, 2]],
            "groups": {str(g): {"page": f"${M2_PAGE[g]:02X}", "class": M2_CLASS[g]} for g in range(8)},
            "hg": tab["hg"], "cloud_col": tab["cloud_col"], "descs_info": tab["info"]}
    (Path(out_dir) / "spr_m2.json").write_text(json.dumps(meta, indent=1) + "\n")
    return meta


def gen_m2(out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    car, car_ref, car_c, chosen, free, reserved = choose()
    tab = m2_tables(chosen, free)
    meta = emit_m2(tab, out_dir)
    print(f"spr_m2.s: {meta['n_descriptors']} descriptors, {meta['bytes_total']} bytes {meta['bytes']}")
    return tab, meta


# ============================================================================= Milestone 2b: roadside tables
# docs/STAGE5_M2B_FORMAT.md.  The roadside object (Atari missiles M0-M3 = one 8-bit-wide bitmap, 17 rows from
# tab_86F1[type]:tab_87F8[approach], approach 0-6 on screen) as NES sprites OAM 31-33.  Tables + the lookups duplicated
# from bank 4 go to PRG bank 5 (spr_rs.s, _CODE_5) next to the roadside code.
RS_NTYPE, RS_NAPP = 9, 7
RS_CLASS = {"normal": 0, "p9D": 1, "p9F": 2}


def rs_rows(t, a):
    """(rows of the shape in colour clocks, mult): 8 bits, `mult` clocks each (SIZEM $55 = 2 for approach 0-1 of the types
    whose tab_10F6 is $55; the missile pair order is M3 (bits 7,6) .. M0 (bits 1,0), left to right)."""
    src = IMG[0x86F1 + t] << 8 | IMG[0x87F8 + a]
    mult = 2 if (a < 2 and IMG[0x10F6 + t]) else 1
    rows = []
    for b in IMG[src:src + 17]:
        row = []
        for k in (3, 2, 1, 0):
            for bit in (1, 0):
                row += [1 if b >> (2 * k + bit) & 1 else 0] * mult
        rows.append(row)
    return rows, mult


def rs_shape(chosen, free, cls, t, a, par, snap_all=False):
    """One (class, type, approach, parity) shape as the set of that class holds it: (snapped, t0, x0, [(oam tile, flip)]).
    Types 0-2 exist in every terrain set, type t >= 3 only in terrain t + 6; the tile numbers are checked to be the same in
    every set that holds the shape (the tables are indexed by class, not by terrain)."""
    got = None
    rows, mult = rs_rows(t, a)
    for ter in TERRAINS:
        if t >= 3 and ter != t + 6:
            continue
        s = chosen[(cls, ter)]
        lst = s["fixed"] + s["rest"]
        snapped = mult == 1 and (s["snap"] or snap_all)
        t0, x0, tiles = cut2(nes_rows(rows, 0 if snapped else par))
        ents = []
        for i, (tx, tl) in enumerate(tiles):
            assert tx == x0 + 8 * i, "roadside shape with an empty tile column inside"
            c, fl = canon(tl)
            assert apply_flip(c, fl) == tl
            ents.append((2 * free[lst.index(c)] + 1, fl))
        r = (snapped, t0, x0, tuple(ents))
        assert got in (None, r), f"roadside tile numbers differ between terrains: {cls} type {t} app {a} par {par}"
        got = r
    return got


def rs_tables(chosen, free, snap_all=False):
    """Per class index tables + the shared record arrays (bytes).  Record 0 = empty (n = 0)."""
    recs, ridx = [(0, 0, 0, ())], {(0, 0, 0, ()): 0}
    idx = {c: [] for c in range(3)}
    shapes = {}
    for cname, c in RS_CLASS.items():
        for t in range(RS_NTYPE):
            for a in range(RS_NAPP):
                for par in (0, 1):
                    sn, t0, x0, ents = rs_shape(chosen, free, cname, t, a, par, snap_all)
                    shapes[(c, t, a, par)] = (sn, t0, x0, ents)
                    key = (sn, t0, x0, ents) if ents else (0, 0, 0, ())
                    if key not in ridx:
                        ridx[key] = len(recs)
                        recs.append(key)
                    idx[c].append(ridx[key])
    assert len(recs) <= 255
    A, F, T0, T1, T2 = [], [], [], [], []
    for sn, t0, x0, ents in recs:
        assert t0 < 16 and x0 < 8 and len(ents) <= 3
        A.append(t0 | x0 << 4 | (0x80 if sn else 0))
        f = len(ents) << 6
        for i, (tile, fl) in enumerate(ents):
            f |= (fl >> 6) << (2 * i)
        F.append(f)
        tl = [e[0] for e in ents] + [0] * (3 - len(ents))
        T0.append(tl[0]); T1.append(tl[1]); T2.append(tl[2])
    return {"recs": recs, "idx": idx, "a": A, "f": F, "t0": T0, "t1": T1, "t2": T2, "shapes": shapes}


def rs_sizes(tab):
    n = len(tab["recs"])
    idx = 3 * RS_NTYPE * RS_NAPP * 2
    return {"idx": idx, "records": n, "record_bytes": 5 * n, "hg": 8, "xn": 512, "total": idx + 5 * n + 8 + 512}


def emit_rs(tab, out_dir, name="spr_rs", note=""):
    labels = ["_rs_idx0", "_rs_idx1", "_rs_idx2", "_rs_a", "_rs_f", "_rs_t0", "_rs_t1", "_rs_t2", "_rs_hg", "_rs_xn_lo", "_rs_xn_hi"]
    o = [";", f"; {name}.s - GENERATED by tools/nes_sprite_chr.py (do not edit).  Stage 5 step 3 M2b: roadside sprite tables",
         "; and the lookups duplicated from bank 4 (docs/STAGE5_M2B_FORMAT.md).  Data only, PRG bank 5 (_CODE_5)." + note, ";",
         "        .module spr_rs",
         "        .globl  " + ", ".join(labels),
         "        .area   _CODE_5"]

    def db(vals, per=14):
        return ["        .db " + ",".join(f"0x{int(v) & 255:02X}" for v in vals[i:i + per]) for i in range(0, len(vals), per)]

    for c, nm in enumerate(("normal", "p9D", "p9F")):
        o.append(f"_rs_idx{c}::     ; class {nm}: record number, index (type * 7 + approach) * 2 + parity ($2D & 1), 126 B")
        o += db(tab["idx"][c])
    o.append("_rs_a::        ; per record: bits 0-3 t0 (leading blank rows), bits 4-6 x0 (leading blank px columns), bit 7 = snapped (clock & $FE)")
    o += db(tab["a"])
    o.append("_rs_f::        ; bits 0-1 / 2-3 / 4-5 = flip of sprite 0 / 1 / 2 (attr bits 6-7 >> 6), bits 6-7 = n (0-3)")
    o += db(tab["f"])
    for i in range(3):
        o.append(f"_rs_t{i}::       ; OAM tile number of sprite {i} (2 * pair + 1; 0 = none)")
        o += db(tab[f"t{i}"])
    o.append("_rs_hg::       ; bank-5 copy of _spr_hg: $32 -> 6 ($9D class), 7 ($9F class), $FF normal")
    o += db(hg_table(), 8)
    o.append("_rs_xn_lo::    ; bank-5 copy of _spr_xn_lo: D15 x of colour clock h, 16 bit signed (lo)")
    o += db([v & 255 for v in x_table()], 16)
    o.append("_rs_xn_hi::    ; bank-5 copy of _spr_xn_hi (hi)")
    o += db([(v >> 8) & 255 for v in x_table()], 16)
    (Path(out_dir) / f"{name}.s").write_text("\n".join(o) + "\n")
    sz = rs_sizes(tab)
    meta = {"bytes": sz, "format": "docs/STAGE5_M2B_FORMAT.md",
            "shapes": {f"c{c}_t{t}_a{a}_p{p}": {"snapped": bool(sn), "t0": t0, "x0": x0, "tiles": [[e[0], e[1]] for e in ents]}
                       for (c, t, a, p), (sn, t0, x0, ents) in tab["shapes"].items()}}
    (Path(out_dir) / f"{name}.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"{name}.s: {sz['records']} records, {sz['total']} bytes in bank 5 ({sz['idx']} index + {sz['record_bytes']} records + 520 duplicated lookups)")
    return sz


def gen_rs(out_dir):
    """The tracked copy of the roadside tables (tests/data/nes_roadside_tables.s/json); `gen` writes the ROM's spr_rs.s."""
    car, car_ref, car_c, chosen, free, reserved = choose()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    return emit_rs(rs_tables(chosen, free), out_dir, "nes_roadside_tables")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="report", choices=("gen", "report", "m2", "rs"))
    ap.add_argument("--out", help="output directory (gen: default src/nes/gen; m2: build/scratch/m2; "
                    "rs: nes_roadside_tables.s/json, default tests/data)")
    a = ap.parse_args()
    if a.cmd == "gen":
        gen(a.out)
        gen_m2(a.out or GEN)                  # M2 tables too (src/nes/gen/spr_m2.s, spr_m2.json)
    elif a.cmd == "m2":
        gen_m2(a.out or ROOT / "build" / "scratch" / "m2")
    elif a.cmd == "rs":
        gen_rs(Path(a.out) if a.out else ROOT / "tests" / "data")
    else:
        report()
