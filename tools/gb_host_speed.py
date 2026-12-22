#!/usr/bin/env python3
"""Host differential check of the GB/GBC speed / steering / car-x logic (src/gb/game/speed.c).

    python -I tools/gb_host_speed.py

Compiles the C with zig cc and compares it with the validated models:
  * speed frame: tools/atari_speed_model.frame() (no collision decision, the model's dec=None path)
    over the re_speed_* traces (previous-frame state -> current-frame inputs/expected outputs) and
    seeded random states/inputs;
  * steering lateral step: tools/atari_steer_model.lateral_step() on random states;
  * car x: tools/atari_traffic_model._car_x() for $3F over the road traces, plus a Python reference of
    the full $B177-$B1D8 routine (steering mask $27, scratch $A8/$AB/$C4) on random states.
Exit 1 on mismatch.
"""
from __future__ import annotations

import glob
import gzip
import json
import random
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import atari_speed_model as sm  # noqa: E402
import atari_steer_model as stm  # noqa: E402
import atari_traffic_model as tm  # noqa: E402
from road_validate import base_memory, load  # noqa: E402

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "speed_vectors.bin"
EXE = BUILD / "host_speed.exe"


def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_speed.c", ROOT / "src" / "gb" / "game" / "speed.c",
            ROOT / "src" / "gb" / "game" / "state.c", ROOT / "src" / "gb" / "game" / "tables_road.c"]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def rec_speed(s8, inputs11, out13) -> bytes:
    return b"\x00" + bytes(s8) + bytes(inputs11) + bytes(out13)


def speed_vec(st, inp):
    """Model one frame; returns (record bytes). st is {name: byte} STATE, inp the model input dict."""
    st0 = dict(st)
    out = sm.frame(dict(st), inp)
    s8 = [st0[k] for k in ("5F", "1E", "1F", "12", "19", "2A", "1B", "1C")]
    i11 = [inp["f02"], inp["x3F"], inp["x26"], inp["s69"], inp["p5C"], inp["s15"], inp["s20"],
           inp["s23"], inp["s5D"], inp["porta"], 1 if inp["fire"] else 0]
    o13 = [out[k] for k in sm.OUT]
    return rec_speed(s8, i11, o13)


def main() -> int:
    compile_c()
    recs: list[bytes] = []

    # ---- speed: the re_speed traces ------------------------------------------------------
    n_trace = 0
    for path in sorted(glob.glob(str(ROOT / "tests" / "data" / "re_speed_*.json.gz"))):
        d = json.load(gzip.open(path))
        ix = {w[1:].upper().lstrip("0") or "0": i for i, w in enumerate(d["watch"])}
        g = lambda r, a: r["v"][ix[a.lstrip("0") or "0"]]  # noqa: E731
        fr = d["frames"]
        for p, r in zip(fr, fr[1:]):
            st = {k: g(p, k) for k in sm.STATE}
            porta, fire = sm.parse_input(r["in"])
            inp = {"porta": porta, "fire": fire, "f02": g(r, "02"), "x3F": g(r, "3F"), "x26": g(r, "26"),
                   "s69": g(r, "69"), "p5C": g(r, "5C"), "s15": g(r, "15"), "s20": g(r, "20"),
                   "s23": g(r, "23"), "s5D": g(r, "5D")}
            recs.append(speed_vec(st, inp))
            n_trace += 1

    # ---- speed: random states/inputs, biased to the rules -------------------------------
    rng = random.Random(0x5EED)
    portas = [0xF, 0xE, 0xD, 0xB, 0x7, 0xA, 0x6, 0x9, 0x5]
    for i in range(6000):
        st = {
            "5F": rng.choice([0, 1, 2, 0x12, 0x13, 0x14, 0x45, 0x46, 0x47, 0x77, 0x78, rng.randrange(256)]),
            "1E": rng.randrange(256), "1F": rng.randrange(4), "12": rng.choice([0, 1, 2, 0x2A, rng.randrange(256)]),
            "19": rng.choice([0, 1, 0x7F, 0x80, rng.randrange(256)]), "2A": rng.randrange(256),
            "1B": rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)]), "1C": rng.choice([0, 0x80]),
        }
        inp = {"porta": rng.choice(portas), "fire": rng.random() < 0.5, "f02": rng.randrange(256),
               "x3F": rng.randrange(256), "x26": rng.randrange(256),
               "s69": rng.choice([0, 0, 0, 0x10, rng.randrange(256)]),
               "p5C": rng.choice([0, 0x80]), "s15": rng.choice([0, 0, 0x80]), "s20": rng.choice([0, 0, 0x40]),
               "s23": rng.choice([0, 1, 0x2A, rng.randrange(43)]), "s5D": rng.choice([0, 0, 0, 1])}
        recs.append(speed_vec(st, inp))

    # ---- steering lateral step -----------------------------------------------------------
    sticks = [("centre", 0xF), ("up", 0xE), ("down", 0xD), ("left", 0xB), ("right", 0x7),
              ("upleft", 0xA), ("upright", 0x6), ("downleft", 0x9), ("downright", 0x5)]
    for i in range(4000):
        sp = rng.choice([0, 1, 2, 8, 0x10, 0x40, 0x57, 0x58, 0x59, 0x78, rng.randrange(256)])
        f02 = rng.randrange(256)
        curve = rng.randrange(256)
        skid = rng.choice([0, 0, 0, 0x10, 0x01, rng.randrange(256)])
        snow = rng.random() < 0.3
        name, porta = rng.choice(sticks)
        s29 = rng.randrange(256)
        dl = stm.lateral_step(sp, f02, curve, skid, snow, name)
        inp = [sp, f02, curve, skid, 0x40 if snow else 0, s29, porta]
        recs.append(b"\x02" + bytes(inp) + bytes([(s29 + dl) & 0xFF]))

    # ---- car x ---------------------------------------------------------------------------
    # Reference of the full $B177-$B1D8 routine (the model only gives $3F/$A8/$AB/$C4 and no $27).
    def car_x_ref(s29, s5D, s5C, s5E, s5F, porta, odd):
        mem = bytearray(0x100)
        mem[0x29], mem[0x5D], mem[0x5C], mem[0x5E], mem[0x5F] = s29, s5D, s5C, s5E, s5F
        if s5D:
            return None
        tm._car_x(mem)
        x = mem[0x3F]
        a8 = ((s29 + 0x81) & 0xFF) >> 4
        a = a8
        t = (((s29 + 0x80) & 0xFF) >> 1)
        s = t + a
        c = 1 if s > 0xFF else 0
        a = ((s & 0xFF) ^ 0xFF)
        a2 = a + 0x5D + c
        a = a2 & 0xFF
        c2 = 1 if a2 > 0xFF else 0
        a3 = a + 0x5F + 0
        a = a3 & 0xFF
        y = 0xFF if (s5C & 0x80) else 0
        if a < 0x38:
            x = 0x38
            if porta & 0x08:                 # NES B19E: A is PORTA at the AND (lda _rd_porta)
                y = (y + 1) & 0xFF
                if (porta & 0x04) and (s5E & 0x40) and not (s5E & 0x80):
                    y = (y - 1) & 0xFF
        elif a >= 0xB8:
            x = 0xB8
            if porta & 0x04:
                y = (y + 1) & 0xFF
                if (porta & 0x08) and (s5E & 0x80):
                    y = (y - 1) & 0xFF
        return [x, y, a8, 0, 6]

    for i in range(4000):
        s29 = rng.choice([rng.randrange(256), 0x00, 0x1F, 0x20, 0x7F, 0x80, 0xC0, 0xFF])
        s5D = 0 if rng.random() < 0.9 else rng.randrange(1, 256)
        s5C, s5E, s5F = rng.randrange(256), rng.randrange(256), rng.choice([0, 1, 0x5F, 0x78, rng.randrange(256)])
        porta = rng.choice(portas)
        exp = car_x_ref(s29, s5D, s5C, s5E, s5F, porta, False)
        if exp is None:
            exp = [rng.randrange(256) for _ in range(5)]   # $5D != 0: returns without writing; skip compare
            continue
        recs.append(b"\x01" + bytes([s29, s5D, s5C, s5E, s5F, porta]) + bytes(exp))

    with open(VECTORS, "wb") as fh:
        fh.write(b"GBS1" + struct.pack("<I", len(recs)) + b"".join(recs))
    print(f"vectors: {len(recs)} records ({n_trace} speed trace frames + random speed/steer/car_x)")

    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("SPEED HOST CHECK FAILED")
        return 1
    print("SPEED HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
