#!/usr/bin/env python3
"""Host differential check of the GB/GBC road logic (src/gb/game/road.c).

    python -I tools/gb_host_road.py

Compiles the C with zig cc, builds vectors from the validated Python model tools/road_model.py
(real road traces + seeded random states) and compares the whole Atari zero page and the horizon
LMS bytes after each C function with the model's result.  Exit 1 on mismatch.
"""
from __future__ import annotations

import gzip
import json
import random
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import road_model as rm  # noqa: E402
from road_validate import base_memory, bitmap_at, load  # noqa: E402

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "road_vectors.bin"
EXE = BUILD / "host_road.exe"
TRACES = ["day", "night", "snow", "fog", "city", "steering"]
OPS = {"curve_step": 0, "geometry": 1, "accumulate": 2, "markings": 3}
FUNCS = {
    "curve_step": rm.curve_step,
    "geometry": rm.geometry,
    "accumulate": rm.accumulate,
    "markings": rm.markings,
}


def state(m: bytearray) -> tuple[bytes, int, int]:
    return bytes(m[0:0x100]), m[0x0A0F], m[0x0A10]


def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [
        ROOT / "tests" / "host_gb" / "host_road.c",
        ROOT / "src" / "gb" / "game" / "road.c",
        ROOT / "src" / "gb" / "game" / "state.c",
        ROOT / "src" / "gb" / "game" / "tables_road.c",
    ]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def add_record(recs: list, init: tuple[bytes, int, int], op: int, exp: tuple[bytes, int, int]) -> None:
    zp, lo, hi = init
    ezp, elo, ehi = exp
    recs.append(zp + bytes([lo, hi, op]) + ezp + bytes([elo, ehi]))


def main() -> int:
    compile_c()
    recs: list[bytes] = []

    # ---- real traces: one record per frame per function --------------------------------
    n_frames = 0
    for name in TRACES:
        p = ROOT / "tests" / "data" / f"road_trace_{name}.json.gz"
        if not p.exists():
            print(f"skip missing trace {p.name}")
            continue
        doc = load(p)
        base = base_memory(doc)
        for f in doc["frames"]:
            zg = bytes.fromhex(f["zg"])
            dl = bytes.fromhex(f["dl"])
            m0 = bytearray(base)
            m0[0:0x100] = zg
            m0[0x0A00:0x0A00 + len(dl)] = dl
            m0[0x2000:0x4000] = bitmap_at(doc, f)
            m0[0x0A0F] = dl[0x0F]
            m0[0x0A10] = dl[0x10]
            init = state(m0)
            for opname, op in OPS.items():
                m = bytearray(m0)
                FUNCS[opname](m)
                add_record(recs, init, op, state(m))
            n_frames += 1

    # ---- seeded random states (structured so the active branches are hit) --------------
    rng = random.Random(0x0D5EED)
    for opname, op in OPS.items():
        for i in range(2500):
            m = bytearray(rm.load_image())
            zp = bytearray(rng.randrange(256) for _ in range(0x100))
            if opname == "curve_step":
                zp[0x2F] = 0x80 if (i % 4) else 0x00
            zp[0x0A] = 0x14                                    # band_tab page: always $14 in the game
            zp[0x5D] = 0 if (i % 8) else rng.randrange(256)   # markings: mostly active
            m[0:0x100] = zp
            m[0x0A0F] = rng.randrange(256)
            m[0x0A10] = rng.randrange(256)
            init = state(m)
            FUNCS[opname](m)
            add_record(recs, init, op, state(m))

    with open(VECTORS, "wb") as fh:
        fh.write(b"GBR1" + struct.pack("<I", len(recs)))
        fh.write(b"".join(recs))
    print(f"vectors: {len(recs)} records ({n_frames} trace frames x {len(OPS)}, + random)")

    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("ROAD HOST CHECK FAILED")
        return 1
    print("ROAD HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
