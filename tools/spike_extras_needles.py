"""spike_extras_needles.py - dashboard needle shapes as NES tiles (Stage 4 extras budget input).

    python -I tools/spike_extras_needles.py     # -> tests/data/spike_extras_needles.json

The Atari draws both dial needles with players in the dashboard (dash_digits $BB4E-$BBC7, odd frames):
rpm needle = P0 rows $0CBE-$0CD2 from the 21-byte shape at (hi tab_43E6[i], lo tab_4412[i]), i = 0..$24;
mph needle = P1 rows $0DBE-$0DD2 from (hi tab_43E2[j], lo tab_440E[j]), j = 0..$2B.  Static read of the
extracted image.  Each shape is resampled 1.5x with the D15 rule (8 colour clocks -> 12 NES px) into a
2 x 3 grid of 8x8 cells (21 lines padded to 24) and the distinct non-blank cells are counted (also with
H/V flip merged): the CHR cost of drawing the needles as sprites from fixed tiles instead of rewriting
CHR-RAM every time a needle moves.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "assets/atari/extracted/road_race_entry_0000_bfff.bin"
OUT = ROOT / "tests/data/spike_extras_needles.json"


def shapes(b: bytes, hi_t: int, lo_t: int, n: int) -> list[bytes]:
    out = []
    for i in range(n):
        s = b[lo_t + i] | (b[hi_t + i] << 8)
        out.append(bytes(b[s:s + 21]))
    return out


def resample(row: int) -> list[int]:
    px = [0] * 12
    for c in range(8):
        if row & (0x80 >> c):
            for x in range((3 * c) >> 1, (3 * (c + 1)) >> 1):
                px[x] = 1
    return px


def cells(shape: bytes) -> list[tuple]:
    rows = [resample(r) for r in shape] + [[0] * 12] * 3
    return [tuple(tuple(rows[ty * 8 + y][tx * 8 + x] if tx * 8 + x < 12 else 0 for x in range(8)) for y in range(8))
            for ty in range(3) for tx in range(2)]


def canon(t: tuple) -> tuple:
    return min(t, tuple(r[::-1] for r in t), t[::-1], tuple(r[::-1] for r in t[::-1]))


def main() -> None:
    b = BIN.read_bytes()
    rpm = shapes(b, 0x43E6, 0x4412, 0x25)
    mph = shapes(b, 0x43E2, 0x440E, 0x2C)
    blank = tuple(tuple([0] * 8) for _ in range(8))
    res = {"generated_by": "tools/spike_extras_needles.py", "rpm_positions": len(rpm), "mph_positions": len(mph),
           "distinct_shapes": {"rpm": len(set(rpm)), "mph": len(set(mph)), "union": len(set(rpm) | set(mph))}}
    for name, sh in (("rpm", rpm), ("mph", mph), ("both", rpm + mph)):
        allc = [c for s in sh for c in cells(s)]
        u = set(allc) - {blank}
        per = [sum(1 for c in cells(s) if c != blank) for s in sh]
        res[name] = {"unique_8x8_cells": len(u), "unique_with_hv_flip": len({canon(c) for c in u}),
                     "nonblank_cells_per_position_max": max(per),
                     "nonblank_cells_per_position_mean": round(sum(per) / len(per), 2)}
    OUT.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
