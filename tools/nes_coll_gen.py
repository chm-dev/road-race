#!/usr/bin/env python3
"""Stage 5 step 4: generator of the NES collision tables (docs/STAGE5_COLLISION_FORMAT.md section 3) from the Atari
image.  Everything is derived from the ROM bytes of the shapes the Atari's GTIA collides; nothing is hand typed.

    python -I tools/nes_coll_gen.py                     # -> tests/data/coll_tab.s (reference copy used by the checks)
    python -I tools/nes_coll_gen.py --out src/nes/gen   # (asm agent) -> src/nes/gen/coll_tab.s, area _CODE_5
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sprite_model as sm  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "tests" / "data"
I = sm.IMAGE

# traffic group G (as the OAM build, gen/spr_m2.s): 0-2 day pages $97 $99 $9B, 3-5 night pages $91 $93 $95,
# 6 = $9D (steering / construction), 7 = $9F (rain / condemned)
G_PAGE = (0x97, 0x99, 0x9B, 0x91, 0x93, 0x95, 0x9D, 0x9F)
G_SINGLE = (0, 3)                       # attribute $97: single width ($9B5A/$9B5B = 0)
BAND_TOP = (0x42, 0x71)                 # source row shown on the first line of band 0 / 1
BAND_BOT = (0x38, 0x6A)                 # lowest source row of the slice
CAR_TOP, CAR_ROWS_P1 = 170, 11          # P1 lines 170-180 are not blank
CAR_ROWS_P0 = 13                        # P0 lines 170-182
RS_ROWS, RS_TYPES, RS_APPS = 17, 9, 2
RS_COLS = (0, 1, 6, 7)                  # missile-byte pixel positions (0 = bit 7) of M3 (left) and M0 (right)
NEVER = 0xFF


def band_len(k: int) -> int:
    return BAND_TOP[k] - BAND_BOT[k] + 1


def tr_len(k: int) -> int:
    """Entries of one (G, band) record: every vertical position with at least one row on P1's lines."""
    return band_len(k) + CAR_ROWS_P1 - 1


def tr_base(k: int) -> int:
    """index = ($53 + k - tr_base) & $FF.  Source row S of band k is on beam line $B9 - S + $53+k, so the band's top
    row is on line ofs + $B9 - BAND_TOP; index 0 = that top line at CAR_TOP - (rows - 1)."""
    return (CAR_TOP - (band_len(k) - 1) - (0xB9 - BAND_TOP[k])) & 0xFF


def mask(byte: int, mult: int, bits: int = 8) -> int:
    """Bit n = colour clock n (from the object's left edge) is set."""
    v = 0
    for b in range(bits):
        if byte >> (bits - 1 - b) & 1:
            v |= ((1 << mult) - 1) << (b * mult)
    return v


def traffic_entry(g: int, k: int, i: int, blink: int) -> tuple[int, int]:
    """(lo, w) of record (G, band k), index i.  A hit = ((dx - lo) & $FF) <= (w & $7F), dx = $43+k - $3F; w bit 7: not
    at dx == 0; w == $FF: never."""
    page = G_PAGE[g]
    mult = 1 if g in G_SINGLE else 2
    n = band_len(k)
    dy = i - (n - 1)                    # line of the shape's top row - CAR_TOP
    car = [mask(I[0x8CCC + r], 2) for r in range(CAR_ROWS_P1)]
    hits = set()
    for j in range(n):
        r = dy + j
        if not 0 <= r < CAR_ROWS_P1:
            continue
        s = BAND_TOP[k] - j
        p2 = I[page << 8 | s]
        if page == 0x99 and s == 0x3A:
            p2 = blink                  # VBI $993A
        o = mask(p2 | I[(page - 1) << 8 | s], mult)
        for dx in range(-32, 33):
            v = o << dx if dx >= 0 else o >> -dx
            if v & car[r]:
                hits.add(dx)
    if not hits:
        return 0, NEVER
    lo, hi = min(hits), max(hits)
    holes = set(range(lo, hi + 1)) - hits
    assert holes in (set(), {0}), (g, k, i, sorted(holes))
    assert hi - lo < 0x7F
    return lo & 0xFF, (hi - lo) | (0x80 if holes else 0)


def traffic_tables() -> dict:
    out = {}
    for k in range(2):
        lo, w = [], []
        for g in range(8):
            for i in range(tr_len(k)):
                e = traffic_entry(g, k, i, 0xC3)
                assert e == traffic_entry(g, k, i, 0x00), "the blink byte would change a collision"
                lo.append(e[0])
                w.append(e[1])
        out[f"_coll_tr{k}_lo"] = lo
        out[f"_coll_tr{k}_w"] = w
        out[f"_coll_tr{k}_g"] = [g * tr_len(k) for g in range(8)]
    # $32 -> hazard group (0xFF = normal leg), from tab_91C5
    out["_coll_hg"] = [0xFF] + [{0x9D: 6, 0x9F: 7}[I[0x91C5 + h]] for h in range(1, 5)] + [0xFF] * 3
    return out


def rs_shape_cols() -> list[int]:
    """[type][approach][column 0-3] -> 3 bytes (little endian), bit i = row i of the 17-row missile shape."""
    out = []
    for typ in range(RS_TYPES):
        for app in range(RS_APPS):
            src = I[0x86F1 + typ] << 8 | I[0x87F8 + app]
            for col in RS_COLS:
                v = 0
                for i in range(RS_ROWS):
                    if I[src + i] >> (7 - col) & 1:
                        v |= 1 << i
                out += [v & 0xFF, v >> 8 & 0xFF, v >> 16 & 0xFF]
    return out


def rs_shift_table() -> list[int]:
    """_coll_rs_sh (asm speed of hit_roadside, docs/STAGE5_COLLISION_FORMAT.md section 4.2 with a precomputed shift):
    for dyo = 0..24 (dy = dyo - 15, i.e. _rs_dst = 155 + dyo) and every comb = (type * 2 + approach) * 4 + column, the
    17-row shape shifted by dy (<< dy, or >> -dy) and cut to rows 0-12 (the car has no pixel on the other rows), 2 bytes
    little endian.  Block of dyo = 144 bytes; byte offset of (dyo, comb) = dyo * 144 + comb * 2.  Same test as the
    shape: (shape_shifted & rows) != 0 with rows = the car rows of the column (13 bits)."""
    shapes = []
    for typ in range(RS_TYPES):
        for app in range(RS_APPS):
            src = I[0x86F1 + typ] << 8 | I[0x87F8 + app]
            for col in RS_COLS:
                v = 0
                for i in range(RS_ROWS):
                    if I[src + i] >> (7 - col) & 1:
                        v |= 1 << i
                shapes.append(v)
    out = []
    for dyo in range(25):
        dy = dyo - 15
        for v in shapes:
            w = ((v << dy) if dy >= 0 else (v >> -dy)) & 0x1FFF
            out += [w & 0xFF, w >> 8]
    return out


def car_p0(wy: int, r172: int) -> list[int]:
    """P0 lines 170-182 for wheel pattern wy and line-172 byte (0 = $3C, 1 = $BD)."""
    rows = list(I[0x8CD9:0x8CD9 + CAR_ROWS_P0])
    rows[2] = 0xBD if r172 else 0x3C
    a = 0x9400 | I[0x9626 + wy]
    rows[10:13] = I[a:a + 3]
    return rows


def car_cols() -> list[int]:
    """[variant = wy * 2 + r172][car pixel 0-7 (each 2 colour clocks)] -> 13-bit row mask (bit r = line 170 + r)."""
    out = []
    for wy in range(3):
        for r172 in range(2):
            rows = car_p0(wy, r172)
            for px in range(8):
                v = sum(1 << r for r in range(CAR_ROWS_P0) if rows[r] >> (7 - px) & 1)
                out += [v & 0xFF, v >> 8]
    return out


def tables() -> dict:
    for t in range(RS_TYPES):
        assert I[0x10F6 + t] in (0, 0x55), "SIZEM of a roadside type is not single / double"
    assert I[0x9F54] == 2 and I[0x9F55] == 4
    out = traffic_tables()
    out["_coll_rs_shape"] = rs_shape_cols()
    out["_coll_car_col"] = car_cols()
    out["_coll_rs_sh"] = rs_shift_table()          # the asm's roadside test (25 x 144 B, bank 5)
    return out


def emit(t: dict) -> str:
    size = sum(len(v) for v in t.values())
    lines = [";", "; coll_tab.s - GENERATED by tools/nes_coll_gen.py (do not edit).  NES collision tables, "
             "docs/STAGE5_COLLISION_FORMAT.md.", f"; {size} bytes.", ";",
             f"; band 0: base ${tr_base(0):02X}, {tr_len(0)} entries per group;  band 1: base ${tr_base(1):02X}, "
             f"{tr_len(1)} entries per group.", ";", "        .module coll_tab",
             "        .globl  " + ", ".join(t), "        .area   _CODE_5", ""]
    for name, v in t.items():
        lines.append(f"{name}::                          ; {len(v)} B")
        for i in range(0, len(v), 16):
            lines.append("        .db     " + ", ".join(f"0x{x:02X}" for x in v[i:i + 16]))
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args()
    t = tables()
    path = a.out / "coll_tab.s"
    path.write_text(emit(t), encoding="ascii", newline="\n")
    print(f"{path}: " + ", ".join(f"{k} {len(v)}" for k, v in t.items()) + f" -> {sum(len(v) for v in t.values())} B")
    print(f"band 0 base ${tr_base(0):02X} len {tr_len(0)}; band 1 base ${tr_base(1):02X} len {tr_len(1)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
