#!/usr/bin/env python3
"""Host differential check of the GB/GBC collision decision (src/gb/game/collision.c).

    python -I tools/gb_host_collision.py

Compiles the C with zig cc and compares it with tools/atari_collision_model.py decision() over
seeded random states (the same distribution as its fuzz()) and skid_tick() over all 65536
(frame_ctr, skid) pairs.  The overlap latches ($0F/$10) are inputs here; the GB geometry module
produces them.  Exit 1 on mismatch.
"""
from __future__ import annotations

import random
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import atari_collision_model as cm  # noqa: E402

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "coll_vectors.bin"
EXE = BUILD / "host_coll.exe"


def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_coll.c", ROOT / "src" / "gb" / "game" / "collision.c",
            ROOT / "src" / "gb" / "game" / "state.c", ROOT / "src" / "gb" / "game" / "tables_road.c"]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def main() -> int:
    compile_c()
    rng = random.Random(4)
    recs: list[bytes] = []
    edges = (0, 1, 2, 3, 4, 7, 8, 0x0F, 0x10, 0x11, 0x13, 0x14, 0x40, 0x78, 0x7F, 0x80, 0xC0, 0xC1, 0xFF)
    n = 60000
    for _ in range(n):
        s = {k: (rng.choice(edges) if rng.random() < 0.6 else rng.randrange(256)) for k in cm.DEC_IN}
        for k, p0 in ((0x11, 0.6), (0x69, 0.5), (0x32, 0.5), (0x21, 0.3), (0x3E, 0.95)):
            if rng.random() < p0:
                s[k] = 0
        s[0x32] = s[0x32] % 5
        s[0x5F] = rng.randrange(0x80)
        s[0xA9] = s[0xAA] = s[0x5F]
        s["bdb6"] = rng.choice([0xC2, 0xB8])
        o = cm.decision(s)
        inb = bytes(s[k] for k in cm.DEC_IN) + bytes([s["bdb6"]])
        outb = bytes(o[k] for k in cm.DEC_OUT[:-1]) + bytes([o["bdb6"]])
        recs.append(b"\x00" + inb + outb)
    for fc in range(256):
        for sk in range(256):
            recs.append(b"\x01" + bytes([fc, sk, cm.skid_tick(sk, fc)]))
    with open(VECTORS, "wb") as fh:
        fh.write(b"GBC1" + struct.pack("<I", len(recs)) + b"".join(recs))
    print(f"vectors: {len(recs)} records ({n} decision fuzz + 65536 skid tick)")
    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("COLLISION HOST CHECK FAILED")
        return 1
    print("COLLISION HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
