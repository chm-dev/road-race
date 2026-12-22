#!/usr/bin/env python3
"""Host differential check of the GB/GBC sound converter (src/gb/game/sound.c).

    python -I tools/gb_host_sound.py

Compiles the C converter with zig cc and compares its 20-byte channel state with
tools/gb_sound_convert.py gb_convert() over every POKEY frame of the atari_pokey_* and re_snd_*
captures plus seeded random POKEY states (edge-weighted).  Also runs the Python reference's own
selfcheck against the NES converter decisions.  Exit 1 on mismatch.
"""
from __future__ import annotations

import glob
import random
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import gb_sound_convert as gc  # noqa: E402
import nes_sound_render as nsr  # noqa: E402

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "sound_vectors.bin"
EXE = BUILD / "host_sound.exe"


def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_sound.c", ROOT / "src" / "gb" / "game" / "sound.c"]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def add(frames: list[bytes], pk, frame: int) -> None:
    frames.append(bytes(pk) + bytes([frame & 0xFF]) + gc.unpack(gc.gb_convert(tuple(pk), frame)))


def main() -> int:
    compile_c()
    recs: list[bytes] = []

    # tables current?
    cur = (ROOT / "src" / "gb" / "game" / "sound_tables.h").read_text(encoding="utf-8") \
        if (ROOT / "src" / "gb" / "game" / "sound_tables.h").exists() else ""
    if cur != gc.tables_text():
        print("sound_tables.h is stale: run python -I tools/gb_sound_convert.py gen")
        return 1

    # reference selfcheck against the NES converter decisions
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = gc.selfcheck()
    print(buf.getvalue().strip())
    if rc != 0:
        return 1

    names = []
    for p in sorted(glob.glob(str(ROOT / "tests" / "data" / "atari_pokey_*.json"))):
        names.append(Path(p).stem)
    for p in sorted(glob.glob(str(ROOT / "tests" / "data" / "re_snd_*.json"))):
        names.append(Path(p).stem)
    n_caps = 0
    for name in names:
        path = ROOT / "tests" / "data" / f"{name}.json"
        if name.startswith("re_snd_"):
            # re_snd captures: frame["pk"] = 9 bytes AUDF1 AUDC1 .. AUDF4 AUDC4 AUDCTL (hex)
            import json
            doc = json.loads(path.read_text(encoding="utf-8"))
            fr = doc.get("frames", [])
            for i, r in enumerate(fr):
                v = bytes.fromhex(r["pk"])[:8]
                if len(v) == 8:
                    add(recs, v, i)
                    n_caps += 1
            continue
        try:
            frames, _ = nsr.load(name)
        except Exception as e:                        # captures with another shape: skip with a note
            print(f"skip {name}: {e}")
            continue
        n_caps += len(frames)
        for i, v in enumerate(frames):
            add(recs, v, i)
    print(f"capture frames: {n_caps} from {len(names)} files")

    rng = random.Random(0xC0FFEE)
    edges = (0, 1, 2, 3, 4, 5, 6, 7, 8, 0x0A, 0x0B, 0x10, 0x13, 0x1B, 0x1E, 0x1F, 0x20, 0x2F, 0x30, 0x3D, 0x40, 0x52, 0x5E, 0x7F, 0x80, 0xA8, 0xC0, 0xC3, 0xC5, 0xC6, 0xC8, 0xFF)
    for i in range(30000):
        pk = [rng.choice(edges) if rng.random() < 0.7 else rng.randrange(256) for _ in range(8)]
        if rng.random() < 0.2:
            pk = [rng.randrange(256) for _ in range(8)]
        add(recs, pk, rng.randrange(256))

    with open(VECTORS, "wb") as fh:
        fh.write(b"GBS2" + struct.pack("<I", len(recs)) + b"".join(recs))
    print(f"vectors: {len(recs)} records")
    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("SOUND HOST CHECK FAILED")
        return 1
    print("SOUND HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
