#!/usr/bin/env python3
"""Host differential check of the GB/GBC pump logic (src/gb/game/pump.c) against
tools/atari_pump_model.py: pump_fill (all $02 phases x frame counters x state edges), pump_entry
(random states) and beep_vbi (all 256 values).  Exit 1 on mismatch.

    python -I tools/gb_host_pump.py
"""
from __future__ import annotations

import random
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import atari_pump_model as pm  # noqa: E402

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "pump_vectors.bin"
EXE = BUILD / "host_pump.exe"


def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_pump.c", ROOT / "src" / "gb" / "game" / "pump.c",
            ROOT / "src" / "gb" / "game" / "state.c"]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def main() -> int:
    compile_c()
    rng = random.Random(0xF00D)
    recs: list[bytes] = []

    # fill: edge states x frame counters
    for f19 in (0, 0x80, 0x40, 0x81, 0xFF):
        for f20 in (0, 0x40, 0x20, 0x60, 0xFF):
            for f23 in (0, 1, 0x27, 0x28, 0x29, 0x2A, 0xFF):
                for f03 in (0, 1, 7, 0x7F, 0x80, 0xFF):
                    for fc in (0, 1, 7, 8, 0x10):
                        st = {"19": f19, "20": f20, "23": f23, "03": f03}
                        pm.pump_fill(st, fc)
                        recs.append(b"\x00" + bytes([f19, f20, f23, f03, fc, st["19"], st["20"], st["23"], st["03"]]))

    # entry: random states + structured edges
    edges = (0, 1, 2, 3, 0x14, 0x15, 0x21, 0x2E, 0x3F, 0x49, 0x7F, 0x80, 0xFF)
    for i in range(30000):
        if i % 3 == 0:
            z = {a: rng.choice(edges) for a in (0x20, 0x69, 0x21, 0x2E, 0x5F, 0x25, 0x3F, 0x26, 0x7B, 0x1F, 0x1B, 0x1A, 0x17)}
        else:
            z = {a: rng.randrange(256) for a in (0x20, 0x69, 0x21, 0x2E, 0x5F, 0x25, 0x3F, 0x26, 0x7B, 0x1F, 0x1B, 0x1A, 0x17)}
        # bias the entry conditions so the effect path is exercised
        if rng.random() < 0.6:
            z[0x69] = 0
        if rng.random() < 0.5:
            z[0x20] &= ~0x20
        if rng.random() < 0.6:
            z[0x21] = 2
        if rng.random() < 0.6:
            z[0x2E] = 0
        if rng.random() < 0.6:
            z[0x5F] = rng.randrange(0x15)
        if rng.random() < 0.6:
            z[0x25] |= 0x80
        if rng.random() < 0.5:
            z[0x3F] = (z[0x26] + rng.randrange(-0x50, 0x50)) & 0xFF
        st = {"1F": z[0x1F], "1B": z[0x1B], "1A": z[0x1A], "20": z[0x20], "17": z[0x17]}
        inp = {"69": z[0x69], "21": z[0x21], "2E": z[0x2E], "spd": z[0x5F], "25": z[0x25], "3F": z[0x3F],
               "26": z[0x26], "7B": z[0x7B]}
        fired = pm.pump_entry(st, inp)
        inb = bytes(z[a] for a in (0x20, 0x69, 0x21, 0x2E, 0x5F, 0x25, 0x3F, 0x26, 0x7B, 0x1F, 0x1B, 0x1A, 0x17))
        outb = bytes([1 if fired else 0, st["1F"], st["1B"], st["1A"], st["20"], st["17"], inp["spd"] & 0xFF])
        recs.append(b"\x01" + inb + outb)

    for v in range(256):
        st = {"03": v}
        pm.beep_vbi(st)
        recs.append(b"\x02" + bytes([v, st["03"]]))

    with open(VECTORS, "wb") as fh:
        fh.write(b"GBP1" + struct.pack("<I", len(recs)) + b"".join(recs))
    print(f"vectors: {len(recs)} records (fill {len(recs) - 30000}, entry 30000, beep 256)")
    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("PUMP HOST CHECK FAILED")
        return 1
    print("PUMP HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
