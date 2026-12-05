#!/usr/bin/env python3
"""Stage 5 step 1 host check: NES car_x_from_lateral (src/nes/speed.s _rd_car_x = Atari $B177-$B1D8: car x $3F,
steering mask $27) from the BUILT ROM, run in the host 6502 interpreter of tools/atari_traffic_model.py:

  1. live: every consecutive frame pair of tests/data/road_trace_*.json.gz (zg = zero page at $AF85, i.e. before this
     frame's $B177): inputs $29 $5C $5E $5D and the stick (PORTA = stick_bits $CA >> 4, left/right bits) of frame k
     -> $3F and $27 of frame k+1's zg; also $3F vs tools/atari_traffic_model._car_x;
  2. exhaustive differential vs the ORIGINAL Atari bytes $B177-$B1D8 run from the load image (PORTA hooked): every
     $29 x stick nibble x player game x $5E bits 6-7 (32,768 cases); $3F $27 $A8 $AB $C4 compared.

    python -I tools/host_car_x.py [--rom roms/road_race.nes]
Exit 1 on any mismatch.
"""

from __future__ import annotations

import argparse
import glob
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_traffic_model as tm                     # noqa: E402
import road_validate as rv                           # noqa: E402
import host_speed as hs                              # noqa: E402
from atari_speed_model import IMAGE                  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class CarX:
    def __init__(self, rom: Path):
        self.nes = hs.Nes(rom)
        self.s = self.nes.sym

    def run(self, x29, p5C, s5E, s5D, porta, x3F=0x73, x27=0xFF) -> dict:
        m, s = self.nes.mem, self.s
        m[s["g_29"]] = x29; m[s["g_5C"]] = p5C; m[s["g_5E"]] = s5E; m[s["g_5D"]] = s5D
        m[s["_rd_porta"]] = 0xF0 | porta; m[s["g_3F"]] = x3F; m[s["g_27"]] = x27
        self.nes.call("_rd_car_x")
        return {"3F": m[s["g_3F"]], "27": m[s["g_27"]], "A8": m[0xA8], "AB": m[0xAB], "C4": m[0xC4]}


def atari(img: bytearray, x29, p5C, s5E, porta) -> dict:
    m = bytearray(img)
    m[0x29] = x29; m[0x5C] = p5C; m[0x5E] = s5E
    cpu = tm.Cpu(m, porta=0xF0 | porta)
    cpu.c = 0
    cpu.run(0xB177, {0xB1D9})
    return {"3F": m[0x3F], "27": m[0x27], "A8": m[0xA8], "AB": m[0xAB], "C4": m[0xC4]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default=str(ROOT / "roms" / "road_race.nes"))
    a = ap.parse_args()
    cx = CarX(Path(a.rom))
    bad_total = 0
    # 1. live traces
    tot = Counter()
    for path in sorted(glob.glob(str(ROOT / "tests" / "data" / "road_trace_*.json.gz"))):
        d = rv.load(Path(path))
        fr = d["frames"]
        bad = Counter()
        n = 0
        cov = Counter()
        # one record per logic frame, except across a 'fast' phase (not recorded: frames skipped); a 'poke' phase
        # skips no frame.  The pair that resumes after a 'fast' phase is not two consecutive logic frames.
        starts, k, fast = set(), 0, False
        for ph in d.get("phases", []):
            if ph[1] == "fast":
                fast = True
            elif ph[1] != "poke":
                if fast:
                    starts.add(k)
                fast = False
                k += ph[0]
        for p, r in zip(fr, fr[1:]):
            if r["i"] != p["i"] + 1 or r["i"] in starts:
                continue
            zp, zr = bytes.fromhex(p["zg"]), bytes.fromhex(r["zg"])
            o = cx.run(zp[0x29], zp[0x5C], zp[0x5E], zp[0x5D], zp[0xCA] >> 4, zp[0x3F], zp[0x27])
            n += 1
            for k in ("3F", "27"):
                if o[k] != zr[0x3F if k == "3F" else 0x27]:
                    bad[k] += 1
            mm = bytearray(256); mm[0x29] = zp[0x29]; mm[0x2F] = 0; tm._car_x(mm)
            if not zp[0x5D] and mm[0x3F] != o["3F"]:
                bad["3F_vs_model"] += 1
            cov["clamp_l" if o["3F"] == 0x38 else "clamp_r" if o["3F"] == 0xB8 else "free"] += 1
            cov[f"27={o['27']:02X}"] += 1
            cov["odd" if zp[0x2F] & 0x80 else "even"] += 1
        bad_total += sum(bad.values())
        tot.update(cov)
        print(f"{Path(path).name}: {n} frame pairs, mismatches $3F {bad['3F']}, $27 {bad['27']}, $3F vs _car_x model "
              f"{bad['3F_vs_model']}; {dict(cov)}")
    # 2. exhaustive vs the original bytes
    img = bytearray(tm.rm.load_image()) if hasattr(tm.rm, "load_image") else None
    if img is None or len(img) < 0xC000:
        img = bytearray(0x10000)
        raw = IMAGE.read_bytes()
        img[:len(raw)] = raw
    if len(img) < 0x10000:
        img = img + bytearray(0x10000 - len(img))
    badx = Counter()
    n = 0
    for x29 in range(256):
        for porta in range(16):
            for p5C in (0xFF, 0x00):
                for s5E in (0x00, 0x40, 0x80, 0xC0):
                    o = cx.run(x29, p5C, s5E, 0, porta)
                    w = atari(img, x29, p5C, s5E, porta)
                    n += 1
                    for k in w:
                        if o[k] != w[k]:
                            badx[k] += 1
    bad_total += sum(badx.values())
    print(f"exhaustive vs Atari $B177-$B1D8 bytes: {n} cases, mismatches {dict(badx) or 0}")
    print(f"live coverage (all traces): {dict(tot)}")
    print("RESULT: PASS" if bad_total == 0 else f"RESULT: FAIL ({bad_total} mismatches)")
    return 0 if bad_total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
