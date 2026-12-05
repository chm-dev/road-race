#!/usr/bin/env python3
"""Stage 5 step 3 (docs/STAGE5_OAM_DESIGN.md section 6, user decision 2026-12-05: CHR option 1): per-leg sprite sets
for CHR-RAM bank 1 ($1000 = the band's sprite table), uploaded at boot / leg start with the display off.

Art from the validated Atari sprite model (tools/atari_sprite_model.py, read only) and the extracted slices
(assets/atari/extracted/sprites/index.json); tiles at the D15 1.5x rule; 8x16 tiles (one aligned pair each).

  python -I tools/nes_sprite_chr.py gen      # -> src/nes/gen/spr_data.s (bank 4), spr_tab.s (_FIXHI), spr_gen.json
  python -I tools/nes_sprite_chr.py report   # set sizes only

Sets: one per (terrain $30 = $09..$0E) x (class: normal / $9D steering+construction / $9F rain+condemned, from
tab_91C5[$32]).  Normal legs carry the day AND the night pages (a leg can cross dusk / dawn; the lights type keeps
night pages by day).  Roadside types {0, 1, 2, terrain - 6} (types 7/8 only show at night, 0 only by day: the union
is the day set).  Player car (6 frames) and clouds (16 cc and 8 cc) in every set at FIXED slots (same in every set).
Dedupe: identical tiles and H-flips (the car: H only, so its OAM Y never moves); traffic / roadside / clouds also
V and HV (the builder adds the Y offset for a V-flipped strip).  Snap (one colour-clock parity for single-width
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


def cloud_tiles(snap):
    out = []
    for mult in (2, 1):
        for par in ((0,) if (snap and mult == 1) else (0, 1)):
            out += [t for _, t in cut(nes_rows([bits(b, mult) for b in IMG[0x10E6:0x10E6 + 7]], par))]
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


def roadside_tiles(types, snap):
    out = []
    for t in sorted(types):
        for a in range(6):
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
    return car, car_ref, car_c, chosen, free, reserved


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


def gen():
    car, car_ref, car_c, chosen, free, reserved = choose()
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
    (GEN / "spr_data.s").write_text("\n".join(o) + "\n")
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
    (GEN / "spr_tab.s").write_text("\n".join(t) + "\n")
    meta = {"free_pairs": free, "reserved_pairs": reserved, "pool_tiles": len(pool), "fixed_slots": nfix,
            "car_tiles": len(car_c),
            "car_frames": [{"wheel_y": f["wheel_y"], "r172": f["r172"], "oam_tile": ct[3 * i:3 * i + 3],
                            "attr": ca[3 * i:3 * i + 3]} for i, f in enumerate(car)],
            "car_y_beam": CAR_Y_BEAM,
            "sets": {f"{c}_{t:02X}": {"tiles": len(chosen[(c, t)]["fixed"]) + len(chosen[(c, t)]["rest"]),
                                      "snap": chosen[(c, t)]["snap"]} for c, t in keys},
            "class_of_32": cm}
    (GEN / "spr_gen.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"spr_data.s: pool {len(pool)} tiles ({32 * len(pool)} B), {len(keys)} sets; spr_tab.s; free pairs {len(free)}")
    for k in keys:
        s = chosen[k]
        print(f"  {k[0]:6s} ${k[1]:02X}: {len(s['fixed']) + len(s['rest'])}{' snap' if s['snap'] else ''}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    if cmd == "gen":
        gen()
    else:
        report()
