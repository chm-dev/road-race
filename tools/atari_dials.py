#!/usr/bin/env python3
"""Stage 1 leftover: dashboard dials (rpm and mph needles) - data extraction and a checked model.

Static RE (dash_digits $BA5A, odd frames only = 30 Hz; spec section 5j):
  * 44 needle shapes, 21 rows x 8 px (one player byte per row), pointers hi tab_43E2 / lo tab_440E, index 0 = up,
    11 = right, 22 = down, 33 = left (clockwise, ~8.2 degrees per step). Pivot: row 10; shapes 0-21 have it in
    the left column (bit7), 22-43 in the right column (bit0), so the player moves 7 colour clocks between halves.
  * mph needle = player 1 (bytes -> $0DBE-$0DD2), HPOSP1 $98 (pos < $16) or $91; pos 0..$2B in SMC $BBAB.
    target = (speed>>2) + $1A mod $2C (speed 0 -> $1A = down-left; 240 mph -> $0C).
  * rpm needle = player 0 (bytes -> $0CBE-$0CD2), HPOSP0 $6C (pos < $12) or $65; pos 0..$24 in SMC $BB4F, shape
    pos+4. target = (SMC $BB22 >> 1) with $BB22 = $54 - rpm byte $AC (written at $A906; 0 while pushing,
    $1B bit7), drawn clamped to $24.
  * each update moves a needle one step toward its target (mph: the shorter way through the $2B/0 wrap, split at
    $16; rpm: no wrap).

    python -I tools/atari_dials.py                     # needle shapes -> tests/data/atari_dial_needles.json
    python -I tools/atari_dials.py --check tests/data/re_dials_drive.json   # model vs live trace
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGE = ROOT / "assets/atari/extracted/road_race_entry_0000_bfff.bin"


def shapes(mem: bytes) -> list[dict]:
    out = []
    for i in range(44):
        p = mem[0x43E2 + i] << 8 | mem[0x440E + i]
        rows = list(mem[p:p + 21])
        out.append({"index": i, "addr": f"${p:04X}", "rows": [f"{b:02X}" for b in rows],
                    "art": [format(b, "08b").replace("0", ".").replace("1", "#") for b in rows]})
    return out


def mph_target(speed: int) -> int:
    t = (speed >> 2) + 0x1A
    return t - 0x2C if t >= 0x2C else t


def mph_step(cur: int, target: int) -> int:
    """$BB69-$BB9C."""
    if target == cur:
        return cur
    if target > cur:
        inc = not (target >= 0x16 and cur < 0x16)
    else:
        inc = target < 0x16 and cur >= 0x16
    if inc:
        n = cur + 1
        return n - 0x2C if n >= 0x2C else n
    n = cur - 1
    return 0x2B if n < 0 else n


def rpm_step(cur: int, raw_bb22: int, car_state: int) -> int:
    """$BB21-$BB37: target = $BB22 >> 1 (0 while pushing), +-1 per update (the SMC byte itself)."""
    t = raw_bb22 >> 1
    if car_state & 0x80:
        t = 0
    if t == cur:
        return cur
    return cur + 1 if t > cur else cur - 1


def check(path: Path, lag: bool = True) -> int:
    d = json.loads(path.read_text())
    ix = {int(w[1:], 16): i for i, w in enumerate(d["watch"])}
    fr = d["frames"]
    g = lambda rec, a: rec["v"][ix[a]]  # noqa: E731
    moves = [r["f"] & 1 for p, r in zip(fr, fr[1:]) if g(r, 0xBBAB) != g(p, 0xBBAB) or g(r, 0xBB4F) != g(p, 0xBB4F)]
    parity = max((0, 1), key=moves.count)
    off = sum(1 for m in moves if m != parity)
    print(f"needle moves on loop-frame parity {parity} only: {off == 0} ({len(moves)} moves, {off} on the other)")
    n = bad_m = bad_r = moved = 0
    for p, r in zip(fr, fr[1:]):
        if r["f"] & 1 != parity:
            continue  # dash_digits runs every other frame (drive_tail, $2F)
        m0, m1, r0, r1 = g(p, 0xBBAB), g(r, 0xBBAB), g(p, 0xBB4F), g(r, 0xBB4F)
        src = p if lag else r  # inputs sampled after the previous frame (logic straddles the frame gate)
        pm, pr = mph_step(m0, mph_target(g(src, 0x5F))), rpm_step(r0, g(src, 0xBB22), g(src, 0x1B))
        n += 1
        moved += (m1 != m0) or (r1 != r0)
        if m1 != pm:
            bad_m += 1
            if bad_m <= 10:
                print(f"mph mismatch f{r['f']}: {m0:02X}->{m1:02X} model {pm:02X} speed {g(r, 0x5F):02X}")
        if r1 != pr:
            bad_r += 1
            if bad_r <= 10:
                print(f"rpm mismatch f{r['f']}: {r0:02X}->{r1:02X} model {pr:02X} bb22 {g(r, 0xBB22):02X}")
        hp1 = 0x98 if m1 < 0x16 else 0x91
        hp0 = 0x6C if min(r1, 0x24) < 0x12 else 0x65
        if g(r, 0x8F29) != hp1 or g(r, 0x8F24) != hp0:
            print(f"hpos mismatch f{r['f']}: P0 {g(r, 0x8F24):02X}/{hp0:02X} P1 {g(r, 0x8F29):02X}/{hp1:02X}")
    print(f"{path.name}: {len(fr)} frames, {n} checked update frames ({moved} with a move), "
          f"mph mismatches {bad_m}, rpm mismatches {bad_r}")
    return 1 if bad_m or bad_r or off else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "tests/data/atari_dial_needles.json")
    args = ap.parse_args()
    if args.check:
        return check(args.check)
    mem = IMAGE.read_bytes()
    doc = {"note": "44 needle shapes, 21 rows (player bytes, bit7 = left pixel); index 0 up, 11 right, 22 down, 33 left. "
                   "mph: player 1, HPOSP1 $98 (index<$16) / $91; rpm: player 0, shape = pos+4, HPOSP0 $6C (pos<$12) / $65. "
                   "Rows go to PMG $0CBE/$0DBE (single-line PMG, beam 190-210). See spec section 5j.",
           "mph_target": "(speed>>2)+$1A mod $2C", "rpm_target": "($54-$AC)>>1, 0 while pushing, drawn clamped to $24",
           "shapes": shapes(mem)}
    args.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    for s in doc["shapes"][::11]:
        print(s["index"], s["addr"]); print("\n".join("   " + a for a in s["art"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
