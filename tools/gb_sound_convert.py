#!/usr/bin/env python3
"""GB/GBC sound: reference model of the POKEY -> Game Boy APU converter, plus the C tables.

The game's logic keeps the NES virtual POKEY interface: 8 bytes AUDF1, AUDC1 .. AUDF4, AUDC4
(tools/atari_sound_model.py, docs/STAGE7_SOUND_RE.md).  The NES converter
(tools/nes_sound_render.py convert()) turns them into 2A03 channels; the GB converter keeps the
same channel-allocation decisions (they were chosen to reproduce POKEY) and maps the resulting
channels onto the Game Boy APU's two pulses, wave and noise:

    p1 (pulse 1), p2 (pulse 2): NES pulse timer t -> GB frequency value x = 2048 - 75*(t+1)/64
        (the same x gives the same frequency: GB f = 131072/(2048-x), NES f = 1789772.5/(16(t+1))),
        duty kept (0 12.5 %, 1 25 %, 2 50 %), volume kept (0..15).
    wave: NES triangle (WELCOME bass, last-hour beep, engine octave) -> 32-sample triangle wave,
        100 %; the same x formula gives half the pulse frequency, as the NES triangle.
    noise: NES noise index (period NOISE_P cycles at 1.79 MHz) -> the GB LFSR divisor/shift whose
        frequency is log-nearest; the NES short (93-step) mode -> GB 7-bit LFSR mode; volume kept.

    python -I tools/gb_sound_convert.py stats          # POKEY capture frames + channel overlap
    python -I tools/gb_sound_convert.py gen            # write src/gb/game/sound_tables.h
    python -I tools/gb_sound_convert.py check          # tables current (exit 1 if stale)
    python -I tools/gb_sound_convert.py vectors OUT    # converter reference vectors for a JSON check

`gb_convert(v, frame)` is the REFERENCE of the C converter (src/gb/game/sound.c); the C is
checked against it by tests/host_gb_sound.ps1 / tools/gb_host_sound.py.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_sound_render as nsr  # noqa: E402  (its convert() is the NES reference model)

GB_TABLE_H = ROOT / "src" / "gb" / "game" / "sound_tables.h"
NOISE_P = nsr.NOISE_P                 # NES LFSR periods, 1.79 MHz CPU cycles
CPU_NES = 1789772.5
CPU_GB = 4194304.0


# --------------------------------------------------------------------------- mapping math
def gb_x(t: int) -> int:
    """NES pulse/triangle timer t -> GB 11-bit frequency value x (same pitch).  Clamped 0..2047
    (GB pulse minimum 64 Hz / wave 32 Hz cannot go as low as the NES at t near 2047)."""
    q, r = divmod(75 * (int(t) + 1), 64)
    if 2 * r > 64 or (2 * r == 64 and (q & 1)):
        q += 1
    x = 2048 - q
    return 0 if x < 0 else (2047 if x > 2047 else x)


def _noise_map() -> list[tuple[int, int]]:
    """NES noise index -> (GB divisor code r, shift s), log-nearest frequency.
    GB noise frequency = 524288 / r / 2^(s+1) Hz, r = 0 treated as 0.5."""
    out = []
    for p in NOISE_P:
        f_nes = CPU_NES / p
        best = None
        for r in range(8):
            rv = 0.5 if r == 0 else float(r)
            for s in range(16):
                f_gb = 524288.0 / rv / (2.0 ** (s + 1))
                d = abs(math.log(f_gb / f_nes))
                key = (d, r, s)
                if best is None or key < best[0]:
                    best = (key, r, s)
        out.append((best[1], best[2]))
    return out


NOISE_MAP = _noise_map()


def noise_index(f: int) -> int:
    """NES noise index of a POKEY noise channel (same rule as nes_sound_render.noise_index)."""
    want = math.log(28 * (f + 1))
    return min(range(16), key=lambda i: abs(math.log(NOISE_P[i]) - want))


# Precomputed lookup: noise_index(f) for f = 0..255 (the C table; ties -> smallest index, as min()).
NOISE_IDX = [noise_index(f) for f in range(256)]


def _round_div(n: int, d: int) -> int:
    """round(n/d) with round-half-to-even (matches Python round() on the exact values used)."""
    q, r = divmod(n, d)
    if 2 * r > d or (2 * r == d and (q & 1)):
        q += 1
    return q


def engine_period(f: int, k: int = 5) -> int:
    return min(2047, _round_div(28 * 62 * (f + 1), 16 * k) - 1)


def pure_pulse(f: int) -> int:
    return (7 * f + 5) >> 1


def pure_tri(f: int) -> int:
    return (7 * f + 3) >> 2


def buzz_period(f: int) -> int:
    cyc = 28 * (f + 1) * (15 // math.gcd(28 * (f + 1) % 15 or 15, 15))
    return min(2047, _round_div(cyc, 16) - 1)


# --------------------------------------------------------------------------- converter
PURE = (5, 7)
ENGINE_VOL = {0x0F: 15, 0x08: 8, 0x07: 7}
TRAFFIC_VOL = {3: 3, 6: 6}
TRAFFIC_IDX = 8


def gb_convert(v, frame: int = 0) -> dict:
    """virtual POKEY (F1,C1,F2,C2,F3,C3,F4,C4) -> GB APU channel state:
    {p1,p2: (on, x, vol, duty), w: (on, x, vol_code), n: (on, vol, short, r, s)}.
    Mirrors tools/nes_sound_render.convert(v, DEFAULT, frame) decision for decision."""
    f1, c1, f2, c2, f3, c3, f4, c4 = v
    p1 = p2 = None
    tri = None
    noise = {}                          # priority -> (nes idx, vol, short)
    d1, d2, d4 = c1 >> 5, c2 >> 5, c4 >> 5
    v1, v2, v3, v4 = [0 if c & 0x10 else c & 15 for c in (c1, c2, c3, c4)]
    if d1 in PURE and v1:               # ---- tune (only the tunes use a pure tone on channel 1)
        if v3 or (v4 and d4 in PURE):   # WELCOME
            if f1 >= 2:
                tri = pure_tri(f1)
            if (((2 * f4 + 1) & 0xFF) == f2 or ((2 * f4 + 2) & 0xFF) == f2) and v4:
                p1 = (pure_pulse(f2), 15, 1) if f2 >= 2 else (0, 15, 1)
            elif v4 and f4 >= 2:
                p1 = (pure_pulse(f4), v4, 2)
            src = (f3, v3)
            if src[1] and src[0] >= 2:
                p2 = (pure_pulse(src[0]), src[1], 2)
        elif f1 >= 2:                   # SORRY
            p1 = (pure_pulse(f1), v1, 2)
    else:
        if v1:
            if d1 in (1, 3):            # engine (5-bit poly)
                vol = ENGINE_VOL.get(v1, v1)
                t = min(2047, engine_period(f1, 5))
                p1 = (t, vol, 0)        # 12.5 %
                tri = t                 # same timer = one octave below the pulse
            elif d1 == 6:               # brake / skid buzz
                p1 = (buzz_period(f1), v1, 0)
            else:                       # off road (17-bit), skid fade (5+17)
                noise[2] = (noise_index(f1), v1, False)
        road = None
        if v2:
            if d2 in PURE:              # last-hour beep
                if f2 >= 2:
                    p2 = (pure_pulse(f2), v2, 2)
            elif d2 == 6:               # road / traffic buzz
                road = TRAFFIC_VOL.get(v2, v2)
            else:                       # snow road
                noise[1] = (noise_index(f2), v2, False)
        if road and p2 is None:
            p2 = (buzz_period(f2), road, 0)
        if v4:
            if d4 in PURE:              # siren / click / start beep: wins pulse 2
                if d2 in PURE and v2 and f2 >= 2:
                    tri = pure_tri(f2)  # the last-hour beep moves to the triangle
                if f4 >= 2:
                    p2 = (pure_pulse(f4), v4, 2)
                if road and c4 == 0xA8:  # siren: the road moves to the noise channel
                    noise.setdefault(0, (TRAFFIC_IDX, road, True))
            else:                       # blown / repair: wins the noise channel
                noise[3] = (noise_index(f4), v4, False)
    n = noise[max(noise)] if noise else None

    def pulse(s):
        if s is None or s[1] == 0:
            return (0, 0, 0, 0)
        t, vol, duty = s
        return (1, gb_x(t), vol & 15, duty & 3)

    o_p1, o_p2 = pulse(p1), pulse(p2)
    if tri is None:
        o_w = (0, 0, 0)
    else:
        o_w = (1, gb_x(tri), 1)         # NR32 volume code 1 = 100 %
    if n is None:
        o_n = (0, 0, 0, 0, 0)
    else:
        idx, vol, short = n
        r, s = NOISE_MAP[idx]
        o_n = (1 if vol else 0, vol & 15, 1 if short else 0, r, s)
    return {"p1": o_p1, "p2": o_p2, "w": o_w, "n": o_n}


def unpack(o: dict) -> bytes:
    """Reference vector: fixed 19-byte record of the GB channel state (see src/gb/game/sound.h)."""
    out = []
    for k in ("p1", "p2"):
        on, x, vol, duty = o[k]
        out += [on, x & 0xFF, x >> 8, vol, duty]
    on, x, vol = o["w"]
    out += [on, x & 0xFF, x >> 8, vol]
    on, vol, short, r, s = o["n"]
    out += [on, vol, short, r, s]
    return bytes(out)


# --------------------------------------------------------------------------- tables
def tables_text() -> str:
    lines = [
        "/*",
        " * sound_tables.h - GENERATED by tools/gb_sound_convert.py.  Do not edit.",
        " *",
        " * GB_NOISE_IDX[f]: NES noise index (period table NOISE_P) of a POKEY noise channel at AUDF f",
        " *   (the converter's noise_index(f), f = 0..255).",
        " * GB_NOISE_MAP[i]: the GB noise divisor code r and clock shift s whose frequency is log-nearest",
        " *   to NES noise index i (GB_NOISE_MAP[i][0] = r, [1] = s).",
        " */",
        "#ifndef GB_SOUND_TABLES_H",
        "#define GB_SOUND_TABLES_H",
        "#include <stdint.h>",
        "",
        "static const uint8_t GB_NOISE_IDX[256] = {",
    ]
    for i in range(0, 256, 16):
        lines.append("    " + ", ".join(f"{v}" for v in NOISE_IDX[i:i + 16]) + ",")
    lines += ["};", "", "/* per NES noise index: {r, s} */",
              "static const uint8_t GB_NOISE_MAP[16][2] = {"]
    for r, s in NOISE_MAP:
        lines.append(f"    {{ {r}, {s} }},")
    lines += ["};", "", "#endif /* GB_SOUND_TABLES_H */", ""]
    return "\n".join(lines)


def selfcheck(n: int = 40000, seed: int = 7) -> int:
    """gb_convert()'s channel decisions vs nes_sound_render.convert(DEFAULT): presence, volumes,
    duties, periods (through gb_x), triangle, noise index/short.  No mismatch expected."""
    import random
    rng = random.Random(seed)
    bad = 0
    for i in range(n):
        v = tuple(rng.randrange(256) for _ in range(8))
        frame = rng.randrange(2)
        nes = nsr.convert(v, nsr.DEFAULT, frame)
        gb = gb_convert(v, frame)
        p1n, p2n, trin, nn = nes["p1"], nes["p2"], nes["tri"], nes["noise"]
        ok = True
        p1g = (1, gb_x(p1n[0]), p1n[1] & 15, p1n[2] & 3) if (p1n is not None and p1n[1]) else (0, 0, 0, 0)
        p2g = (1, gb_x(p2n[0]), p2n[1] & 15, p2n[2] & 3) if (p2n is not None and p2n[1]) else (0, 0, 0, 0)
        wg = (1, gb_x(trin), 1) if trin is not None else (0, 0, 0)
        if nn is None:
            ng = (0, 0, 0, 0, 0)
        else:
            idx, vol, short = nn
            r, s = NOISE_MAP[idx]
            ng = (1 if vol else 0, vol & 15, 1 if short else 0, r, s)
        ok &= gb["p1"] == p1g and gb["p2"] == p2g and gb["w"] == wg and gb["n"] == ng
        if not ok:
            bad += 1
            if bad <= 5:
                print("MISMATCH", v, frame, gb, (p1g, p2g, wg, ng))
    print(f"gb_convert vs nes convert: {n} random POKEY states, {bad} differ")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "stats"
    if cmd == "selfcheck":
        return selfcheck()
    if cmd == "gen":
        GB_TABLE_H.write_text(tables_text(), encoding="utf-8", newline="\n")
        print(f"wrote {GB_TABLE_H.relative_to(ROOT)}")
        return 0
    if cmd == "check":
        cur = GB_TABLE_H.read_text(encoding="utf-8") if GB_TABLE_H.exists() else ""
        if cur != tables_text():
            print("sound_tables.h is stale: run python -I tools/gb_sound_convert.py gen")
            return 1
        print("sound_tables.h is current")
        return 0
    if cmd == "vectors":
        out = Path(argv[2])
        frames = []
        for name in ("atari_pokey_drive", "atari_pokey_tunes"):
            fr, _ = nsr.load(name)
            frames += fr[:4000]
        out.write_text(json.dumps([{"v": list(v), "out": list(unpack(gb_convert(v, i)))}
                                   for i, v in enumerate(frames)]), encoding="utf-8")
        print(f"wrote {len(frames)} reference vectors to {out}")
        return 0
    if cmd == "stats":
        print("noise map (NES index -> GB r, s):", NOISE_MAP)
        print("gb_x samples: t=0", gb_x(0), "t=253", gb_x(253), "t=2047", gb_x(2047))
        total = 0
        used = {"p1": 0, "p2": 0, "p3": 0, "w": 0, "n": 0}
        for name in ("atari_pokey_drive", "atari_pokey_tunes"):
            fr, _ = nsr.load(name)
            total += len(fr)
            for i, v in enumerate(fr):
                o = gb_convert(v, i)
                used["p1"] += o["p1"][0]
                used["p2"] += o["p2"][0]
                used["w"] += o["w"][0]
                used["n"] += o["n"][0]
            print(name, len(fr), "frames")
        print(total, "frames; active channels:", used)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
