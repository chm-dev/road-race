#!/usr/bin/env python3
"""Host differential check of the GB/GBC traffic logic (src/gb/game/traffic.c, road.c odd geometry).

    python -I tools/gb_host_traffic.py

Compiles tests/host_gb/host_traffic.c + traffic.c + road.c + speed.c + state.c + tables_road.c with
zig cc, builds vectors from the validated Python models (tools/atari_traffic_model.py,
tools/road_model.py) on the 7 road traces (inputs reconstructed as atari_traffic_model.run_all does)
and seeded random states, and compares byte-exact:
  - object_step single (all ZP except $60: the $60 -= $A7 subtraction belongs to gb_road_curve_step)
    and combined gb_traffic_object_step() + gb_road_curve_step() (whole ZP; the NES _rd_curve order)
  - odd geometry gb_road_geometry_odd() (odd_pass with the model's _car_x disabled: $AF85-$B176) and
    gb_road_geometry_odd() + gb_car_x() + odd DEC $09 (full odd_pass $AF85-$B1DF, $27 excluded)
  - roadside_step (whole ZP + $9F58/$9F59; the model's display-only PMG clear $0B9C-$0BB8 is not ported)
  - hazard_attr $B55B and the leg-start state (_tr_leg)
  - RANDOM: full 65,535-byte LFSR period vs tools/host_traffic.lfsr_bytes, and the injection hook
Also checks that the trace p09 band-table bytes equal the load image (constant gb_T1400 suffices).
Exit 1 on any mismatch.  Report: build/gb_logic/traffic_vectors.bin.
"""
from __future__ import annotations

import random
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import atari_traffic_model as tm       # noqa: E402
import road_model as rm                # noqa: E402
import host_traffic as ht              # noqa: E402  (validated lfsr_bytes reference)

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "traffic_vectors.bin"
EXE = BUILD / "host_traffic.exe"
VALID_HZ = [(0x48, 0x97), (0x73, 0x95), (0x76, 0x95), (0x79, 0x95), (0x7C, 0x95), (0x81, 0x95), (0x86, 0x95)]
TAB_RANGES = [
    (0x1066, 0x08), (0x106B, 0x08), (0x10B9, 0x40), (0x1400, 0x100), (0x1423, 0x40), (0x1463, 0x80),
    (0x9072, 0x20), (0x9377, 0x100), (0x93EA, 0x10), (0x9273, 0x10), (0x9283, 0x08), (0x9320, 0x10),
    (0x9173, 0x18), (0x8C26, 0x32), (0x8C58, 0x0A), (0x8C62, 0x0A), (0x90E1, 0x2D), (0x91E1, 0x48),
    (0x9116, 0x15), (0x10F6, 0x09), (0x93B7, 0x12), (0x9548, 0x54), (0x9748, 0x14), (0x9643, 0x19),
    (0x9673, 0x18), (0x91C5, 0x06),
]
STEP_FUZZ = 12000
RS_FUZZ = 12000
GEO_FUZZ = 8000

COV: Counter = Counter()


def u16(n: int) -> bytes:
    return struct.pack("<H", n)


def rec(kind: int, *parts: bytes) -> bytes:
    return bytes([kind]) + b"".join(parts)


def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [
        ROOT / "tests" / "host_gb" / "host_traffic.c",
        ROOT / "src" / "gb" / "game" / "traffic.c",
        ROOT / "src" / "gb" / "game" / "road.c",
        ROOT / "src" / "gb" / "game" / "speed.c",
        ROOT / "src" / "gb" / "game" / "state.c",
        ROOT / "src" / "gb" / "game" / "tables_road.c",
    ]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def curve_step_after(m: bytearray, cc: int) -> None:
    """road_model.curve_step() after its '$60 -= 2*$5F; if borrow: return' head (the model's
    object_step does that subtraction and returns its carry as info['curve_c'])."""
    if cc:
        return
    t = m[0x5E] & 7
    if t:
        if t >> 1:
            m[0x5E] = (m[0x5E] - 1) & 0xFF
        else:
            v = m[0x5E] & 0x30
            m[0x5E] = (v << 2 | v) & 0xFF
        return
    if m[0x34] & 0x80:
        a = m[0x5E] & 0xC0
        if m[0x0A10] >= 0x24:
            m[0x34] = (m[0x34] >> 1) | 0x80
            m[0x5E] = a | 0x07
        else:
            m[0x5E] = a | 0x17
        return
    if m[0x6A]:
        m[0x6A] = (m[0x6A] - 1) & 0xFF
        return
    a8 = m[0x5A] & 0x30
    if a8 == 0x20:
        a8 = 0
    m[0x6A] = m[0x5B]
    if (a8 ^ m[0x5E]) & 0x30:
        a8 |= 7
    m[0x5E] = ((m[0x5E] << 2) | a8) & 0xFF


def curve_helper_selfcheck(m0: bytearray) -> None:
    """curve_step_after (fed object_step's curve_c) must equal road_model.curve_step."""
    m1 = bytearray(m0)
    rm.curve_step(m1)
    m2 = bytearray(m0)
    if m2[0x2F] & 0x80:
        m2[0x60], cc = rm.sbc(m2[0x60], (m2[0x5F] << 1) & 0xFF, 1)
        curve_step_after(m2, cc)
    if m1[:0x100] != m2[:0x100]:
        raise SystemExit("curve_step_after disagrees with road_model.curve_step")


def add_step_records(recs: list, ms: bytearray, inj: list[int]) -> None:
    """Single object_step (model output with $60 restored) + combined object_step + curve_step."""
    q1 = list(inj)
    m1 = bytearray(ms)
    inf = tm.object_step(m1, lambda: q1.pop(0) if q1 else 0)
    COV[f"step_event_{inf['event']}"] += 1
    COV["step_spawn_" + (inf["spawn"] or ("-",))[0]] += 1
    COV[f"step_rng_reads_{len(inf['rnd'])}"] += 1
    if inf.get("radar"):
        COV["step_radar"] += 1
    if inf.get("alongside"):
        COV["step_alongside"] += 1
    if ms[0x32] == 3:
        COV["step_hazard_steering"] += 1
    elif ms[0x32] >= 4:
        COV["step_hazard_construction"] += 1
    if ms[0x5D]:
        COV["step_tune"] += 1
    e1 = bytearray(m1)
    e1[0x60] = ms[0x60]
    recs.append(rec(2, bytes(ms[:0x100]), bytes(inj), bytes([ms[0xADD3], ms[0xADD4], ms[0xBDB6]]),
                    bytes(e1[:0x100]), bytes([m1[0xADD3], m1[0xADD4], m1[0xBDB6]]),
                    bytes([len(inj) - len(inf["rnd"])])))
    curve_helper_selfcheck(ms)
    m2 = bytearray(m1)
    cc = inf.get("curve_c", 1)
    if not ms[0x5D]:
        curve_step_after(m2, cc)
    recs.append(rec(3, bytes(ms[:0x100]), bytes(inj),
                    bytes([ms[0xADD3], ms[0xADD4], ms[0xBDB6], ms[0x0A10]]),
                    bytes(m2[:0x100]), bytes([m2[0xADD3], m2[0xADD4], m2[0xBDB6], m2[0x0A10]]),
                    bytes([len(inj) - len(inf["rnd"])])))


def step_fuzz_state(base: bytearray, rng: random.Random) -> bytearray:
    m = bytearray(base)
    for z in range(0x100):
        m[z] = rng.randrange(256)
    m[0x2F] = rng.choice([0x80, 0x00])                 # both parities
    m[0x5D] = 0 if rng.random() < 0.88 else rng.choice([1, 0x80, 0xFF])   # tune frames too
    m[0x32] = rng.choice([0, 0, 0, 0, 0, 1, 2, 3, 4, 5])
    m[0x15] = rng.choice([0, 0, 0, 0x80, 0xC0, 0x40])
    m[0x17] = rng.choice([0, 0, 1, 0x80, 0x81, 0xC1, 0x40, 0xC0])
    m[0x16] = rng.choice([0, 0, 1, 0xFE, 0xFF, rng.randrange(256)])
    m[0x1B] = rng.choice([0, 0, 0, 0x40, 0x80, 0xC0])
    m[0x34] = rng.choice([0, 0, 0x80, 0xC0])
    m[0x3D] = rng.randrange(25)
    m[0x30] = rng.choice([0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E])
    m[0x5C] = rng.choice([0xFF, 0xFF, 0x00])
    m[0x24] = rng.randrange(0x14)
    m[0x75] = rng.choice([0x00, 0x24, 0x3C, 0x50, 0x7F, 0x80, 0x83, 0xB0, 0xFE, rng.randrange(256)])
    m[0x00] = rng.choice([0, 2, 4, 6, 8, rng.randrange(256)])
    m[0x0B] = m[0x00] ^ 3
    m[0x23] = rng.choice([0, 4, 5, 0x29, rng.randrange(0x2B)])
    m[0x5F] = rng.choice([0, 0x22, 0x23, 0x45, 0x77, 0x78, rng.randrange(0x79)])
    m[0x76] = rng.choice([0, 0x1B, 0x3A, 0x45, rng.randrange(0x4B)])
    m[0x61] = rng.choice([0, 1, 2, 0x7F, 0x80, 0xFF, rng.randrange(256)])
    m[0x60] = rng.choice([0, 1, 2, 0x7F, 0x80, 0xFF, rng.randrange(256)])
    m[0x5E] = rng.choice([0x00, 0x40, 0xC0]) | rng.choice([0x00, 0x10, 0x30]) | rng.randrange(8)
    m[0x6A] = rng.choice([0, 1, 2, rng.randrange(256)])
    m[0x5A] = rng.choice([0, 0x10, 0x20, 0x30, rng.randrange(256)])
    m[0x5B] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
    m[0x0A10] = rng.choice([0x00, 0x23, 0x24, 0x25, 0x40, 0xFF, rng.randrange(256)])
    m[0x09], m[0x0A] = 0x5C + 8 * rng.randrange(16), 0x14
    m[0xADD3], m[0xADD4] = rng.choice(VALID_HZ)
    m[0xBDB6] = rng.choice([0xC2, 0xB8])
    empty = rng.random() < 0.25
    nobj = 0 if empty else rng.randrange(8)
    occ = rng.sample(range(7), nobj)
    for k in range(7):
        r = rng.randrange(256)
        m[0x62 + k] = (((r & 0xE1) | 0x16) & (0xFF if rng.random() < 0.8 else 0xEF)) if k in occ else 0
        m[0x4C + k] = rng.choice([0x9B, 0x97, 0x9B, 0x99])
        m[0x43 + k] = rng.randrange(256)
        m[0x53 + k] = rng.randrange(256)
    if rng.random() < 0.1:
        m[0x62] = rng.choice([0x1E, 0x1F, 0x56, 0x57])
    if rng.random() < 0.1:
        m[0x63] = rng.choice([0, 0x1E, 0x57])
    return m


def rs_fuzz_state(base: bytearray, rng: random.Random) -> bytearray:
    m = bytearray(base)
    for z in range(0x100):
        m[z] = rng.randrange(256)
    m[0x5D] = 0 if rng.random() < 0.9 else rng.choice([1, 0xFF])
    m[0x3D] = rng.randrange(25)
    m[0x30] = rng.choice([0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E])
    m[0x00] = rng.choice([0, 0, 0, 4, 5, 7, 8, 0xFF, rng.randrange(256)])
    m[0x5F] = rng.choice([0, 1, 2, 3, 0x16, 0x45, 0x78, 0x5F, rng.randrange(0x79)])
    a4 = (m[0x5F] << 1) & 0xFF
    m[0x2C] = rng.choice([0, 1, 2, 3, a4, (a4 - 1) & 0xFF, (a4 + 1) & 0xFF, 0x80, 0xFF,
                          rng.randrange(256)])
    m[0x6B] = rng.choice([0, 1, 7, 8, 0x0F, 0x10, 0x17, 0x18, 0x1F, 0x80, 0xFF, rng.randrange(256)])
    m[0x20] = rng.choice([0, 0x80, 0x81, 0x01, 0x83, 0xFF, rng.randrange(256)])
    return m


def geo_fuzz_state(base: bytearray, rng: random.Random) -> bytearray:
    m = bytearray(base)
    for z in range(0x100):
        m[z] = rng.randrange(256)
    m[0x2F] = 0x80                                   # odd frame
    m[0x5D] = 0
    m[0x0A] = 0x14
    if rng.random() < 0.5:
        m[0x09] = 0x5C + 8 * rng.randrange(16)
    else:
        m[0x09] = rng.randrange(0xFA)                # any page-$14 byte (also hits the early exit)
    m[0x5E] = rng.choice([0, 1, 7, 0x08, 0x40, 0x41, 0x80, 0xC7, rng.randrange(256)])
    m[0x60] = rng.randrange(256)
    m[0x6D] = rng.randrange(256)
    m[0x00] = rng.choice([0, 2, 4, 6, 8, rng.randrange(256)])
    m[0x0B] = rng.choice([m[0x00] ^ 3, 0, 1, 2, 3, 5, 0xFF])
    m[0x34] = rng.choice([0, 0, 0x80, 0xC0])
    m[0x5F] = rng.choice([0, 1, 0x23, 0x78, rng.randrange(0x79)])
    m[0x29] = rng.randrange(256)
    m[0x5C] = rng.choice([0, 0x80, 0xFF])
    m[0x26] = rng.randrange(256)
    m[0x3F] = rng.randrange(256)
    nobj = rng.randrange(8)
    occ = rng.sample(range(7), nobj)
    for k in range(7):
        m[0x62 + k] = rng.randrange(256) if k in occ else 0
        m[0x43 + k] = rng.randrange(256)
        m[0x53 + k] = rng.randrange(256)
        m[0x4C + k] = rng.choice([0x97, 0x9B, 0x99, 0x9D, rng.randrange(256)])
    return m


def main() -> int:
    compile_c()
    rng = random.Random(0x0D7AFF1C)
    recs: list[bytes] = []
    img = rm.load_image()

    # ---- RANDOM: full period sequence vs tools/host_traffic.lfsr_bytes ---------------
    seq, end = ht.lfsr_bytes(0xACE1, 65535)
    if end != 0xACE1 or len(set(zip(seq, seq[1:] + seq[:1]))) != 65535:
        raise SystemExit("host_traffic.lfsr_bytes reference is not a 65,535-byte period")
    recs.append(rec(0, u16(65535), b"\x01", bytes(seq)))
    recs.append(rec(0, u16(16), b"\x00", bytes(seq[:16])))
    recs.append(rec(1, bytes([3]), bytes([0xAA, 0x11, 0xFF]), u16(5), bytes([0]),
                    bytes([0xAA, 0x11, 0xFF, seq[0], seq[1]])))
    recs.append(rec(1, bytes([1]), bytes([0x7E]), u16(1), bytes([0]), bytes([0x7E])))
    recs.append(rec(1, bytes([4]), bytes([1, 2, 3, 4]), u16(1), bytes([3]), bytes([1])))

    # ---- real traces (7 road traces; inputs as atari_traffic_model.run_all) ----------
    p09_frames = 0
    p09_diff = 0
    trace_counts = Counter()
    for name in tm.TRACES:
        base, frs = tm.frames_of(name)
        for a, ln in TAB_RANGES:
            if base[a:a + ln] != img[a:a + ln]:
                raise SystemExit(f"trace {name}: base table ${a:04X}+{ln} differs from the image")
        for i, fr in enumerate(frs):
            zg = fr["zg"]
            ptr = zg[9] | zg[10] << 8
            p09_frames += 1
            if zg[10] == 0x14 and fr["p09"] != bytes(img[ptr:ptr + 8]):
                p09_diff += 1
            if zg[0x5D]:
                continue
            odd = bool(zg[0x2F] & 0x80)
            if odd:
                m0 = tm.mem_for(base, fr)
                m1 = bytearray(m0)
                old_car_x = tm._car_x
                tm._car_x = lambda m: None
                try:
                    out = tm.odd_pass(m1)
                finally:
                    tm._car_x = old_car_x
                recs.append(rec(5, bytes(m0[:0x100]), bytes(m1[:0x100])))
                m2 = bytearray(m0)
                tm.odd_pass(m2)
                recs.append(rec(6, bytes(m0[:0x100]), bytes([0xFF]), bytes(m2[:0x100])))
                trace_counts["geo_odd"] += 1
                if out["early"] is not None:
                    COV["geo_early_trace"] += 1
                COV[f"geo_proj_{len(out['proj'])}"] += 1
            else:
                m0 = tm.mem_for(base, fr)
                inj = [rng.randrange(256), rng.randrange(256), 0, 0]
                q = list(inj)
                m1 = bytearray(m0)
                inf = tm.roadside_step(m1, lambda: q.pop(0) if q else 0)
                recs.append(rec(4, bytes(m0[:0x100]), bytes(inj), bytes([m0[0x9F58], m0[0x9F59]]),
                                bytes(m1[:0x100]), bytes([m1[0x9F58], m1[0x9F59]]),
                                bytes([4 - len(inf["rnd"])])))
                trace_counts["roadside"] += 1
                if inf["new"] is not None:
                    COV[f"rs_new_type_{inf['new']}"] += 1
            if i > 0 and tm.contiguous(frs[i - 1], fr) and not frs[i - 1]["zg"][0x5D]:
                ms = tm.mem_for(base, fr)
                pz = frs[i - 1]["zd"]
                for a in tm.STEP_RESTORE:
                    ms[a] = pz[a]
                ms[0x5E], ms[0x6A] = frs[i - 1]["zg"][0x5E], frs[i - 1]["zg"][0x6A]
                inj = [rng.randrange(256) for _ in range(4)]
                if rng.random() < 0.15:
                    inj[0] = rng.randrange(0xFC, 0x100)
                add_step_records(recs, ms, inj)
                trace_counts["step"] += 1
    if p09_diff:
        raise SystemExit(f"p09 differs from the image on {p09_diff} frames: runtime band table needed?")

    # ---- seeded random fuzz ----------------------------------------------------------
    base = img
    for _ in range(STEP_FUZZ):
        m = step_fuzz_state(base, rng)
        inj = [rng.randrange(256) for _ in range(4)]
        if rng.random() < 0.2:
            inj[0] = rng.randrange(0xFC, 0x100)          # hazard table switch
        if rng.random() < 0.1:
            inj[1] = rng.choice([0, 1, 2, 3])            # sub_83EF corners
        add_step_records(recs, m, inj)

    for _ in range(RS_FUZZ):
        m = rs_fuzz_state(base, rng)
        inj = [rng.randrange(256), rng.randrange(256), 0, 0]
        if rng.random() < 0.2:
            inj[0] = rng.choice([0, 0x0F, 0x10, 0xF8, 0xFC, 0xFE, 0xFF])
        if rng.random() < 0.2:
            inj[1] = rng.randrange(0, 256, 16)
        q = list(inj)
        m1 = bytearray(m)
        inf = tm.roadside_step(m1, lambda: q.pop(0) if q else 0)
        recs.append(rec(4, bytes(m[:0x100]), bytes(inj), bytes([m[0x9F58], m[0x9F59]]),
                        bytes(m1[:0x100]), bytes([m1[0x9F58], m1[0x9F59]]),
                        bytes([4 - len(inf["rnd"])])))
        if inf["new"] is not None:
            COV[f"rs_new_type_{inf['new']}"] += 1
        if not m[0x5D] and not inf["rnd"]:
            COV["rs_no_rng"] += 1
        if inf["rnd"]:
            COV["rs_rng_1" if len(inf["rnd"]) == 1 else "rs_rng_2"] += 1

    for _ in range(GEO_FUZZ):
        m = geo_fuzz_state(base, rng)
        m1 = bytearray(m)
        old_car_x = tm._car_x
        tm._car_x = lambda mm: None
        try:
            out = tm.odd_pass(m1)
        finally:
            tm._car_x = old_car_x
        recs.append(rec(5, bytes(m[:0x100]), bytes(m1[:0x100])))
        m2 = bytearray(m)
        tm.odd_pass(m2)
        recs.append(rec(6, bytes(m[:0x100]), bytes([rng.randrange(256)]), bytes(m2[:0x100])))
        if out["early"] is not None:
            COV["geo_early_fuzz"] += 1
        COV[f"geo_proj_{len(out['proj'])}"] += 1

    # ---- hazard_attr ($B55B) and leg start ($_tr_leg) --------------------------------
    for x in range(6):
        m = bytearray(img)
        for z in range(0x100):
            m[z] = rng.randrange(256)
        m[0x32] = x
        e = bytearray(m)
        if x:
            v = img[0x91C5 + x]
            for k in range(7):
                e[0x4C + k] = v
        recs.append(rec(7, bytes(m[:0x100]), bytes(e[:0x100])))
    for _ in range(64):
        m = bytearray(img)
        for z in range(0x100):
            m[z] = rng.randrange(256)
        m[0x32] = rng.randrange(6)
        e = bytearray(m)
        if m[0x32]:
            v = img[0x91C5 + m[0x32]]
            for k in range(7):
                e[0x4C + k] = v
        recs.append(rec(7, bytes(m[:0x100]), bytes(e[:0x100])))

    # ---- dead early exit: $B0FE X >= $19 via a crafted band table ---------------------
    # (unreachable with the 16 real band tables: page $14 has no byte in $64-$6B; the model's
    #  docstring calls it dead).  $5E & 7 == 0 skips the shared curve_entry_tab bytes of page $14.
    for case in range(128):
        m = bytearray(img)
        for z in range(0x100):
            m[z] = rng.randrange(256)
        m[0x2F] = 0x80
        m[0x5D] = 0
        m[0x0A] = 0x14
        m[0x5E] &= 0xF8                               # C3 = 0: curve_entry_tab never read
        m[0x09] = 0x5C
        table = bytearray(img[0x1400:0x1500])
        if case < 64:                                 # first projection at x = $C0 = 25
            table[0x5C] = rng.choice([0x64, 0x65, 0x66, 0x67])
            occ = [0]
        else:                                         # normal x = 23, then next band entry -> 25
            table[0x5C] = 0x5C                        # C0 = 23
            table[0x5D] = rng.choice([0x68, 0x69, 0x6A, 0x6B])   # next C0 = (BB>>2)-1 = 25
            occ = [0, 1]
        for k in range(7):
            m[0x62 + k] = rng.randrange(256) if k in occ else 0
            m[0x43 + k] = rng.randrange(256)
            m[0x53 + k] = rng.randrange(256)
            m[0x4C + k] = rng.choice([0x97, 0x9B, 0x9D, rng.randrange(256)])
        m[0x0B] = rng.choice([0, 0, 2, 5])
        m[0x29] = rng.randrange(256)
        m[0x5F] = rng.randrange(0x79)
        m[0x5C] = rng.choice([0, 0x80])
        mc = bytearray(img)
        mc[0x1400:0x1500] = table
        mc[0:0x100] = m[0:0x100]
        m1 = bytearray(mc)
        old_car_x = tm._car_x
        tm._car_x = lambda mm: None
        try:
            out = tm.odd_pass(m1)
        finally:
            tm._car_x = old_car_x
        if out["early"] != 25:
            raise SystemExit(f"crafted early-exit vector {case}: early={out['early']}")
        COV["geo_early_crafted"] += 1
        recs.append(rec(9, bytes(m[:0x100]), bytes(table), bytes(m1[:0x100])))
        m2 = bytearray(mc)
        tm.odd_pass(m2)
        recs.append(rec(10, bytes(m[:0x100]), bytes(table), bytes([rng.randrange(256)]),
                        bytes(m2[:0x100])))

    for _ in range(64):
        m = bytearray(img)
        for z in range(0x100):
            m[z] = rng.randrange(256)
        g = [rng.randrange(256), rng.randrange(256), rng.randrange(256)]
        e = bytearray(m)
        for a in (0x16, 0x17, 0x6B, 0x2C, 0x24):
            e[a] = 0
        for k in range(7):
            e[0x62 + k] = 0
        e[0x11] = 0x10
        recs.append(rec(8, bytes(m[:0x100]), bytes(g), bytes(e[:0x100]),
                        bytes([img[0x93BE], img[0x93C5], 0xC2])))

    with open(VECTORS, "wb") as fh:
        fh.write(b"GBT1" + struct.pack("<I", len(recs)))
        fh.write(b"".join(recs))
    print(f"vectors: {len(recs)} records "
          f"(traces: step {trace_counts['step']} x2, roadside {trace_counts['roadside']}, "
          f"odd geometry {trace_counts['geo_odd']} x2; fuzz: step {STEP_FUZZ} x2, "
          f"roadside {RS_FUZZ}, geometry {GEO_FUZZ} x2; RANDOM 5; hazard/leg 6+64+64; "
          f"early-exit crafted 128 x2)")
    print(f"trace p09 band tables vs image: {p09_frames - p09_diff}/{p09_frames} frames equal "
          f"(page $14; no runtime band-table state needed)")
    print("coverage:", dict(sorted(COV.items())))

    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("TRAFFIC HOST CHECK FAILED")
        return 1
    print("TRAFFIC HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
