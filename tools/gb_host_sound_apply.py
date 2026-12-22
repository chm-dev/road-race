#!/usr/bin/env python3
"""Host check of the pure GB APU apply machine (src/gb/game/sound.c gb_sound_apply / _boot) against
tools/gb_sound_apply.py.

    python -I tools/gb_host_sound_apply.py

Compiles tests/host_gb/host_sound_apply.c + src/gb/game/sound.c with zig cc, writes
build/gb_logic/sound_apply_vectors.bin and compares the register write list of every step:
directed boot/off/on/retrigger/duty/frequency/volume-0/noise/wave sequences, converter-driven
sequences from the POKEY captures (atari_pokey_* and re_snd_* frames through
tools/gb_sound_convert.py), and seeded random channel-state transitions.  Exit 1 on mismatch.
"""
from __future__ import annotations

import glob
import json
import random
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import gb_sound_apply as ga  # noqa: E402
import gb_sound_convert as gc  # noqa: E402
import nes_sound_render as nsr  # noqa: E402

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "sound_apply_vectors.bin"
EXE = BUILD / "host_sound_apply.exe"


def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_sound_apply.c", ROOT / "src" / "gb" / "game" / "sound.c"]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


ZERO19 = bytes(19)


def main() -> int:
    compile_c()
    if ga.selfcheck() != 0:
        return 1
    recs: list[bytes] = []
    model = ga.Apply()
    stats = Counter()
    reg_writes = Counter()

    def emit(op: int, in19: bytes, writes: list[tuple[int, int]], tag: str) -> None:
        assert len(writes) <= 255
        recs.append(bytes([op]) + in19 + bytes([len(writes)]) + b"".join(bytes([r, v]) for r, v in writes))
        stats[tag] += 1
        stats["steps"] += 1
        stats["writes"] += len(writes)
        if not writes:
            stats["zero-write steps"] += 1
        if len(writes) > stats["max writes/step"]:
            stats["max writes/step"] = len(writes)
        if op == 1 and len(writes) > stats["max frame writes/step"]:
            stats["max frame writes/step"] = len(writes)
        limit = 40 if op == 0 else 20
        if len(writes) > limit:
            raise AssertionError(f"write list {len(writes)} > {limit}: {tag}")
        for r, v in writes:
            reg_writes[r] += 1
            if r in (0x14, 0x19, 0x1E, 0x23) and (v & 0x80):
                stats["trigger writes"] += 1
            if r in (0x14, 0x19, 0x1E, 0x23) and (v & 0x40):
                raise AssertionError("length enable bit set")

    def boot(tag: str) -> None:
        w = model.boot()
        emit(0, ZERO19, w, tag)

    def reset(tag: str) -> None:
        model.reset()
        emit(2, ZERO19, [], tag)

    def step(o, tag: str) -> None:
        o = ga.out_tuple(o)
        w = model.step(o)
        emit(1, ga.pack19(o), w, tag)

    # ---------------------------------------------------------------- directed scenarios
    boot("directed")
    off = (0,) * 16
    step(off, "directed")
    # pulse 1: on, steady, low / high frequency, duty retrigger, volume, volume 0, re-on, off
    p1 = [1, 0x5F3, 15, 2] + list(off[4:])
    step(p1, "directed")
    step(p1, "directed")
    for x, duty, vol, on in ((0x5E3, 2, 15, 1), (0x6E3, 2, 15, 1), (0x6E3, 1, 15, 1), (0x6E3, 1, 7, 1),
                             (0x6E3, 1, 0, 1), (0x6E3, 1, 7, 1), (0x6E3, 1, 7, 0)):
        step([on, x, vol, duty] + list(off[4:]), "directed")
    # pulse 2 with all duty values
    for duty in (0, 1, 2, 3):
        step(list(off[:4]) + [1, 0x3A0 + duty, 9, duty] + list(off[8:]), "directed")
    step(off, "directed")
    # wave: on, low, high, off, on with x near edges, off
    for x, vol, on in ((0x7D0, 1, 1), (0x7D1, 1, 1), (0x0D1, 1, 1), (0x0D1, 1, 0), (0x7FF, 1, 1), (0x000, 1, 1)):
        step(list(off[:8]) + [on, x, vol] + list(off[11:]), "directed")
    step(off, "directed")
    # noise: on, rate, short toggle, volume, volume 0, re-on, off
    for nvol, short, r, s, on in ((9, 1, 3, 4, 1), (9, 1, 2, 4, 1), (9, 0, 2, 4, 1), (3, 0, 2, 4, 1),
                                  (0, 0, 2, 4, 1), (5, 1, 7, 15, 1), (5, 1, 7, 15, 0)):
        step(list(off[:11]) + [on, nvol, short, r, s], "directed")
    step(off, "directed")
    # all four channels together, then all off, then boot again
    allon = [1, 0x5F3, 15, 0, 1, 0x2AA, 12, 1, 1, 0x700, 1, 1, 15, 1, 5, 12]
    step(allon, "directed")
    step(off, "directed")
    boot("directed")                                   # boot resets the machine even mid-sequence
    step(off, "directed")
    reset("directed")
    step(allon, "directed")

    # ---------------------------------------------------------------- converter-driven captures
    pk_seqs: list[tuple[str, list]] = []
    for p in sorted((ROOT / "tests" / "data").glob("re_snd_*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        if "frames" not in doc:
            continue
        seq = [bytes.fromhex(f["pk"])[:8] for f in doc["frames"] if "pk" in f and len(bytes.fromhex(f["pk"])) >= 8]
        if seq:
            pk_seqs.append((p.stem, [tuple(v) for v in seq]))
    for name in ("atari_pokey_drive", "atari_pokey_tunes"):
        frames, _ = nsr.load(name)
        pk_seqs.append((name, frames))
    conv_frames = 0
    for name, seq in pk_seqs:
        reset("converter capture")
        for i, v in enumerate(seq):
            o = gc.gb_convert(v, i)
            step(o, "converter capture")
            conv_frames += 1

    # ---------------------------------------------------------------- seeded random transitions
    rng = random.Random(0xA9911E)
    reset("random")
    last = [0] * 16
    for i in range(20000):
        if rng.random() < 0.45:
            o = list(last)                             # mutate one or two fields of the previous state
            for _ in range(rng.choice((1, 1, 1, 2))):
                k = rng.randrange(16)
                if k in (0, 4, 8, 11):                 # on flags
                    o[k] = rng.randrange(2)
                elif k in (1, 5, 9):
                    o[k] = rng.choice((0, 1, 2, 0x7FF, rng.randrange(0x800)))
                elif k in (2, 6, 10):
                    o[k] = rng.choice((0, 1, 2, 3, 7, 8, 15, rng.randrange(16)))
                elif k in (3, 7):
                    o[k] = rng.choice((0, 1, 2, 3))
                elif k == 12:
                    o[k] = rng.choice((0, 1, 15, rng.randrange(16)))
                elif k == 13:
                    o[k] = rng.randrange(2)
                elif k == 14:
                    o[k] = rng.randrange(8)
                else:
                    o[k] = rng.randrange(16)
            o = tuple(o)
        else:
            o = (rng.randrange(2), rng.choice((0, 1, 2, 0x7FF, rng.randrange(0x800))),
                 rng.choice((0, 1, 7, 15, rng.randrange(16))), rng.randrange(4),
                 rng.randrange(2), rng.choice((0, 1, 2, 0x7FF, rng.randrange(0x800))),
                 rng.choice((0, 1, 7, 15, rng.randrange(16))), rng.randrange(4),
                 rng.randrange(2), rng.choice((0, 1, 2, 0x7FF, rng.randrange(0x800))), rng.choice((0, 1, 2, 3)),
                 rng.randrange(2), rng.choice((0, 1, 7, 15, rng.randrange(16))), rng.randrange(2),
                 rng.randrange(8), rng.randrange(16))
        step(o, "random")
        last = list(o)
        if i % 2500 == 2499:
            reset("random")
            last = [0] * 16

    with open(VECTORS, "wb") as fh:
        fh.write(b"GBSA" + struct.pack("<I", len(recs)) + b"".join(recs))
    print(f"apply vectors: {len(recs)} records ({conv_frames} converter-driven capture frames, "
          f"{stats['steps']} steps, {stats['writes']} expected writes, max {stats['max writes/step']}/step "
          f"(boot; max frame step {stats['max frame writes/step']}), "
          f"{stats['zero-write steps']} zero-write steps, {stats['trigger writes']} triggers)")
    print("records: " + ", ".join(f"{k}={v}" for k, v in sorted(stats.items())
                                  if k not in ("steps", "writes", "max writes/step", "max frame writes/step",
                                               "zero-write steps", "trigger writes")))
    print("writes by register: " + ", ".join(f"{r:02X}:{reg_writes[r]}" for r in sorted(reg_writes)))
    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("APPLY HOST CHECK FAILED")
        return 1
    print("APPLY HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
