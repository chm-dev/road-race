#!/usr/bin/env python3
"""Stage 5 step 2 host check (no emulator): the NES road-object asm of the BUILT ROM (src/nes/traffic.s, road_live.s
rd_curve / _rd_road_step / _rd_even_geo, atari_road.s with the projection hook) run in the host 6502 interpreter of
tools/atari_traffic_model.py, against the ORIGINAL Atari bytes from the load image run in the same interpreter, on the
same inputs and the same injected RANDOM bytes.  Byte-exact, no tolerance:

  1. police_hold      NES _tr_police_hold  vs Atari $AC77-$ACDD
  2. object step      NES _rd_curve -> _rd_curve_step  vs Atari $ACDD-$AEE0 (count $C2, curve_dist_step, band shift,
                      police_alongside, spawn $AD83, hazards, traffic speed $76, radar_trigger, band pointer $AED2)
  3. geometry pass    NES _atari_geometry  vs Atari $AF85-$B177, both parities (odd: projection $B07F-$B170)
  4. D33 even frame   NES odd pass of frame k, then _rd_even_geo with frame k+1's inputs  vs Atari's even pass of
                      frame k+1 (slopes $7D-$96 and $7C)
  5. roadside         NES _tr_roadside  vs Atari $B280-$B30F
  6. frame order      NES _rd_road_step (rd_curve, odd geometry + projection, car x, odd DEC $09, rd_colours)  vs Atari
                      $ACDD-$B1DF: every output above + ($09) + the band ends the NES colours read from ($09)
  7. RANDOM           NES _tr_random vs the Python LFSR (registers / flags kept) and the odds of every site's predicate
                      over the full period (D34; STAGE5_TRAFFIC_RE.md section 5)
  8. D20 $7C          NES odd pass $7C vs the live Atari odd frame (the city rise reads it the next frame)
  9. hazard attributes NES _tr_hazard_attr vs Atari $B55B-$B565 (odd frames: $4C-$52 = tab_91C5[$32])
Inputs: every frame of the 7 road traces (tests/data/road_trace_*.json.gz), the live traffic captures
tests/data/re_traffic_*.json.gz (loader tools/atari_traffic_capture.py, read-only) + seeded random fuzz over every path.

Mapping (Atari -> NES): gen/road_state.s g_xx for the Atari zero page / SMC bytes (tools/nes_road_gen.py STATE), the
work area $78-$E5 and $F5-$FB at their own addresses, ($09) page $14 = _T1400 (g_0A = its page), PORTA = _rd_porta.
RANDOM: the NES's _tr_random is patched in the host copy to LDA $5FFF / RTS, $5FFF = the injected byte (check 7 tests
the real routine).

    python -I tools/host_traffic.py [--fuzz N] [--seed S] [--rom roms/road_race.nes] [--json out.json]
Exit 1 on any mismatch.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_traffic_model as tm                     # noqa: E402
import host_speed as hs                              # noqa: E402
import nes_road_gen as G                             # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SENT = hs.SENT
MAGIC = 0x5FFF                                       # injected RANDOM byte (NES: open bus, never read by the ROM)
SLOPES = tm.SLOPES
PROJ_OUT = tm.PROJ_OUT
STEP_OUT = [0x61, 0x76, 0x16, 0x17, 0x24, 0xC2, 0xFC] + list(range(0x62, 0x69)) + list(range(0x4C, 0x53)) + \
    [0x09, 0x5E, 0x60, 0x15, 0x11, 0x1F, 0x5F, 0xA7, 0xA8, 0xADD3, 0xADD4, 0xBDB6]
GEO_OUT = SLOPES + PROJ_OUT + [0x7C, 0xA0, 0xA1, 0xC4, 0xBB, 0xC0, 0xBD, 0xBE, 0xBF, 0xC1, 0xC3, 0x78, 0x97, 0x98,
                               0x99, 0xA8, 0xA9, 0xAA, 0xAB, 0xAC, 0xB7]
RS_OUT = [0x2C, 0x6B, 0x7B, 0x20, 0x21, 0x22, 0xA4, 0xA8, 0x9F58]
PH_OUT = [0x1F, 0x5F, 0x76, 0x16, 0x15, 0x17, 0x11]
ORDER_OUT = [a for a in STEP_OUT if a != 0xA7] + [0x42, 0x00, 0x0B, 0x77, 0x3F, 0x27, 0xC4, 0x6A, 0x34]
PATHS: Counter = Counter()
VALID_HZ = [(0x48, 0x97), (0x73, 0x95), (0x76, 0x95), (0x79, 0x95), (0x7C, 0x95), (0x81, 0x95), (0x86, 0x95)]


class HostCpu(hs.NesCpu):
    """NES side: plain memory, $5FFF = the next injected RANDOM byte."""

    def __init__(self, mem, rq):
        super().__init__(mem)
        self.rq = rq
        self.nr = 0

    def rd(self, a: int) -> int:
        if a == MAGIC:
            self.nr += 1
            return self.rq.pop(0) if self.rq else 0
        return self.m[a]


class Nes:
    def __init__(self, rom: Path):
        raw = rom.read_bytes()
        nb = raw[4]
        prg = raw[16:16 + nb * 0x4000]
        self.mem0 = bytearray(0x10000)
        self.mem0[0x8000:0xC000] = prg[0:0x4000]
        self.mem0[0xC000:0x10000] = prg[(nb - 1) * 0x4000:nb * 0x4000]
        self.sym = hs.noi(rom.with_suffix(".noi"))
        self.real = bytearray(self.mem0)                 # unpatched copy (check 7)
        r = self.sym["_tr_random"]
        self.mem0[r:r + 4] = bytes([0xAD, MAGIC & 0xFF, MAGIC >> 8, 0x60])    # LDA $5FFF / RTS
        self.map = {}                                    # Atari address -> NES address
        for a in list(range(0x78, 0xE6)) + list(range(0xF5, 0xFC)):
            self.map[a] = a
        for n, a, _ in G.STATE:                          # g_xx win (g_79 is remapped although inside $78-$E5)
            self.map[a] = self.sym[n]
        self.t1400 = self.sym["_T1400"]
        self.mem = bytearray(self.mem0)

    def load(self, am: bytearray) -> None:
        """Atari memory -> NES variables (fresh NES RAM)."""
        self.mem = bytearray(self.mem0)
        m = self.mem
        for a, na in self.map.items():
            m[na] = am[a]
        m[self.sym["g_0A"]] = self.t1400 >> 8
        m[self.sym["_rd_porta"]] = am[0xD300] if am[0xD300] else 0xFF

    def get(self, a: int) -> int:
        if a == 0x0A:
            return 0x14
        return self.mem[self.map[a]]

    def call(self, entry: str, rq: list, stop: str | None = None) -> HostCpu:
        cpu = HostCpu(self.mem, rq)
        cpu.sp = 0xFD
        r = SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        stops = {SENT}
        if stop:
            stops.add(self.sym[stop])
        cpu.run(self.sym[entry], stops, limit=200000)
        return cpu


def atari_run(am: bytearray, pc: int, stops: set, rq: list, porta: int = 0xFF) -> tm.Cpu:
    cpu = tm.Cpu(am, rnd=lambda: rq.pop(0) if rq else 0, porta=porta)
    cpu.sp = 0xFD
    cpu.run(pc, stops, limit=200000)
    return cpu


def diff(nes: Nes, am: bytearray, addrs: list) -> list:
    out = []
    for a in addrs:
        if a == 0x9F58:
            if nes.get(a) != am[0x9F58] or nes.get(a) != am[0x9F59]:
                out.append((a, nes.get(a), am[0x9F58]))
        elif nes.get(a) != am[a]:
            out.append((a, nes.get(a), am[a]))
    return out


def consistent(am: bytearray) -> None:
    """NES has no hour_update: give the Atari a tod whose hour is the state's $79 (keeps tod's gate bits)."""
    am[0x75] = (am[0x75] & 0xC3) | ((am[0x79] & 0x0F) << 2)


class Report:
    def __init__(self):
        self.c = Counter()
        self.ex: dict = {}

    def add(self, check: str, bad: list, info=None):
        self.c[(check, "n")] += 1
        if bad:
            self.c[(check, "bad")] += 1
            self.ex.setdefault(check, []).append({"bad": [(f"${a:02X}", n, w) for a, n, w in bad[:6]], "info": info})

    def total_bad(self):
        return sum(v for (k, t), v in self.c.items() if t == "bad")


# --------------------------------------------------------------------------- inputs
def trace_inputs():
    """(name, base, frames) of the 7 traces, frames as in atari_traffic_model.frames_of."""
    for name in tm.TRACES:
        base, frs = tm.frames_of(name)
        if len(base) < 0x10000:
            base = base + bytearray(0x10000 - len(base))
        yield name, base, frs


def step_mem(base, frs, i):
    """Object-step input of frame i: the previous frame's DLI zero page for the step's state (as atari_traffic_model
    run_all), this frame's early bytes."""
    fr = frs[i]
    ms = tm.mem_for(base, fr)
    pz = frs[i - 1]["zd"]
    for a in tm.STEP_RESTORE + [0x15]:              # $15 from the previous frame too (not the output frame)
        ms[a] = pz[a]
    ms[0x5E], ms[0x6A] = frs[i - 1]["zg"][0x5E], frs[i - 1]["zg"][0x6A]
    return ms


def fuzz_state(base, rng):
    m = bytearray(base)
    for z in range(0x100):
        m[z] = rng.randrange(256)
    m[0x2F] = rng.choice([0x00, 0x80])
    m[0x5D] = 0 if rng.random() < 0.97 else 1
    m[0x32] = rng.choice([0, 0, 0, 0, 1, 2, 3, 4, 5])
    m[0x15] = rng.choice([0, 0, 0, 0x80, 0xC0, 0x40])
    m[0x17] = rng.choice([0, 0, 1, 0x80, 0x81, 0xC1, 0x40, 0xC0])
    m[0x16] = rng.choice([0, 0, 1, 0xFE, 0xFF, rng.randrange(256)])
    m[0x1B] = rng.choice([0, 0, 0, 0x40, 0x80])
    m[0x34] = rng.choice([0, 0, 0x80, 0xC0])
    m[0x3D] = rng.randrange(25)
    m[0x30] = rng.choice([0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E])
    m[0x5C] = rng.choice([0xFF, 0xFF, 0x00])
    m[0x24] = rng.randrange(0x14)
    m[0x79] = rng.randrange(16)
    m[0x00] = rng.choice([0, 2, 4, 6, 8, rng.randrange(256)])
    m[0x0B] = m[0x00] ^ 3
    m[0x23] = rng.choice([0, 4, 5, 0x29, rng.randrange(0x2B)])
    m[0x5F] = rng.choice([0, 0x22, 0x23, 0x45, 0x77, 0x78, rng.randrange(0x79)])
    m[0x76] = rng.choice([0, 0x1B, 0x3A, 0x45, rng.randrange(0x4B)])
    m[0x09], m[0x0A] = 0x5C + 8 * rng.randrange(16), 0x14
    lo, hi = rng.choice(VALID_HZ)
    m[0xADD3], m[0xADD4] = lo, hi
    m[0xBDB6] = rng.choice([0xC2, 0xB8])
    empty = rng.random() < 0.25
    nobj = 0 if empty else rng.randrange(8)
    occ = rng.sample(range(7), nobj)
    for k in range(7):
        r = rng.randrange(256)
        m[0x62 + k] = (((r & 0xE1) | 0x16) & (0xFF if rng.random() < 0.8 else 0xEF)) if k in occ else 0
        m[0x4C + k] = rng.choice([0x9B, 0x97, 0x9B, 0x99])
    if rng.random() < 0.1:
        m[0x62] = rng.choice([0x1E, 0x1F, 0x56, 0x57])
    if rng.random() < 0.1:
        m[0x63] = rng.choice([0, 0x1E, 0x57])
    m[0x5E] = rng.choice([0x00, 0x40, 0xC0]) | rng.choice([0x00, 0x10, 0x30]) | rng.randrange(8)
    m[0xD300] = 0xF0 | rng.randrange(16)
    consistent(m)
    return m


# --------------------------------------------------------------------------- checks
def ck_police(nes, am, rep, tag):
    a = bytearray(am)
    nes.load(a)
    nes.call("_tr_police_hold", [])
    atari_run(a, 0xAC77, {0xACDD}, [])
    rep.add("1 police_hold", diff(nes, a, PH_OUT), tag)


def ck_step(nes, am, rep, tag, rq):
    a = bytearray(am)
    consistent(a)
    nes.load(a)
    q1, q2 = list(rq), list(rq)
    cn = nes.call("_rd_curve", q1, stop="_rd_curve_step")
    ca = atari_run(a, 0xACDD, {0xAEE0, 0xB7CD}, q2)
    bad = diff(nes, a, STEP_OUT)
    if len(q1) != len(q2):
        bad.append((0x1000, len(rq) - len(q1), len(rq) - len(q2)))     # RANDOM reads differ
    rep.add("2 object step", bad, tag)
    # path label from the hand model (same input, same RANDOM bytes): which branch this case exercised
    mh = bytearray(am); consistent(mh)
    q3 = list(rq)
    info = tm.object_step(mh, lambda: q3.pop(0) if q3 else 0)
    sp = (info.get("spawn") or ("-",))[0]
    path = f"{info.get('event')}/{sp}" + ("/alongside" if info.get("alongside") else "") + \
        ("/radar" if info.get("radar") else "") + (f"/hazard{am[0x32]}" if am[0x32] else "")
    PATHS[path] += 1
    return len(rq) - len(q2), ca.cycles, cn.cycles


def ck_geo(nes, am, rep, tag):
    a = bytearray(am)
    nes.load(a)
    cn = nes.call("_atari_geometry", [])
    ca = atari_run(a, 0xAF85, {0xB177}, [])
    odd = bool(a[0x2F] & 0x80)
    rep.add("3 geometry pass " + ("odd (+projection)" if odd else "even"), diff(nes, a, GEO_OUT), tag)
    return cn.cycles, ca.cycles, a


def ck_even(nes, am_odd, am_even, rep, tag):
    """NES: odd pass on frame k (guard set as _rd_road_step does), then frame k+1's state (except the work area),
    _rd_even_geo.  Atari: the even pass of frame k+1."""
    a = bytearray(am_odd)
    nes.load(a)
    nes.call("_atari_geometry", [])
    m, s = nes.mem, nes.sym
    m[s["_rd_geo_ok"]] = 1
    m[s["_rd_geo_5E"]] = m[s["g_5E"]]
    m[s["_rd_geo_60"]] = m[s["g_60"]]
    e = bytearray(am_even)
    for at, na in nes.map.items():
        if not (0x78 <= at <= 0xE5 or 0xF5 <= at <= 0xFB):
            m[na] = e[at]
    reuse = (m[s["g_5E"]] == m[s["_rd_geo_5E"]] and m[s["g_60"]] == m[s["_rd_geo_60"]])
    nes.call("_rd_even_geo", [])
    atari_run(e, 0xAF85, {0xB177}, [])
    rep.add("4 D33 even frame (" + ("reuse $7C only" if reuse else "full pass") + ")", diff(nes, e, SLOPES + [0x7C]), tag)
    return reuse


def ck_roadside(nes, am, rep, tag, rq):
    a = bytearray(am)
    nes.load(a)
    q1, q2 = list(rq), list(rq)
    nes.call("_tr_roadside", q1)
    atari_run(a, 0xB280, {0xB30F, 0xB412}, q2)
    bad = diff(nes, a, RS_OUT)
    if len(q1) != len(q2):
        bad.append((0x1000, len(rq) - len(q1), len(rq) - len(q2)))
    rep.add("5 roadside", bad, tag)
    return len(rq) - len(q2)


def ck_order(nes, am, rep, tag, rq):
    a = bytearray(am)
    consistent(a)
    porta = a[0xD300] if a[0xD300] else 0xFF
    nes.load(a)
    q1, q2 = list(rq), list(rq)
    cn = nes.call("_rd_road_step", q1)
    ca = atari_run(a, 0xACDD, {0xB1DF, 0xB7CD}, q2, porta=porta)
    odd = bool(a[0x2F] & 0x80)
    outs = ORDER_OUT + ((PROJ_OUT + SLOPES + [0x7C, 0xA0, 0xA1]) if odd else [])
    bad = diff(nes, a, outs)
    ptr = a[0x09] | a[0x0A] << 8
    for k in range(7):                                   # band ends: NES rd_colours copy vs the Atari's ($09),Y
        if nes.mem[0xF5 + k] != a[ptr + k]:
            bad.append((0xF5 + k, nes.mem[0xF5 + k], a[ptr + k]))
    if len(q1) != len(q2):
        bad.append((0x1000, len(rq) - len(q1), len(rq) - len(q2)))
    rep.add("6 frame order " + ("odd" if odd else "even"), bad, tag)
    return cn.cycles


def ck_hazard_attr(nes, am, rep, tag):
    """$B55B-$B562 (odd frames after the projection): hazard legs set $4C-$52 = tab_91C5[$32]."""
    a = bytearray(am)
    nes.load(a)
    nes.call("_tr_hazard_attr", [])
    atari_run(a, 0xB55B, {0xB565, 0xB568}, [])
    rep.add("9 hazard attributes $B55B", diff(nes, a, list(range(0x4C, 0x53))), tag)


def capture_inputs():
    """Live Altirra captures tests/data/re_traffic_*.json.gz (far spawns, police, construction, 5-7 objects), read-only
    through tools/atari_traffic_capture.py: (name, base, [(prev, cur, step input)]) with the step input = the previous
    sample advanced through $AF85-$B1DF (+ $B55B) as that checker builds it."""
    import glob
    try:
        import atari_traffic_capture as tc
    except Exception as e:                               # the capture worker's tool: optional input
        print("capture loader unavailable:", e)
        return
    for path in sorted(glob.glob(str(ROOT / "tests" / "data" / "re_traffic_*.json.gz"))):
        frs = tc.load(Path(path))
        base = bytearray(tm.rm.load_image())
        if len(base) < 0x10000:
            base += bytearray(0x10000 - len(base))
        pairs = []
        for prev, cur in zip(frs, frs[1:]):
            if cur["f"] != prev["f"] + 1:
                continue
            pz = tc.after_pass(base, prev)
            pairs.append((prev, cur, tc.step_input(base, prev, cur, pz), tc.mem_of(base, cur)))
        yield Path(path).name, base, pairs


# --------------------------------------------------------------------------- RANDOM (check 7)
def lfsr_bytes(seed: int, n: int):
    s = seed
    out = []
    for _ in range(n):
        for _ in range(8):
            c = s >> 15
            s = (s << 1) & 0xFFFF
            if c:
                s ^= 0x0039
        out.append(s & 0xFF)
    return out, s


def ck_random(nes: Nes, rep: Report, rng) -> dict:
    sym = nes.sym
    seed = None
    # the seed _tr_seed writes
    m = bytearray(nes.real)
    cpu = hs.NesCpu(m); cpu.sp = 0xFD; cpu.push((SENT - 1) >> 8); cpu.push((SENT - 1) & 0xFF)
    cpu.run(sym["_tr_seed"], {SENT})
    seed = m[sym["_tr_lfsr"]] | m[sym["_tr_lfsr"] + 1] << 8
    want, _ = lfsr_bytes(seed, 3000)
    bad = 0
    for k in range(3000):
        x, y, c, v = rng.randrange(256), rng.randrange(256), rng.randrange(2), rng.randrange(2)
        cpu = hs.NesCpu(m); cpu.sp = 0xFD; cpu.push((SENT - 1) >> 8); cpu.push((SENT - 1) & 0xFF)
        cpu.x, cpu.y, cpu.c, cpu.v = x, y, c, v
        cpu.run(sym["_tr_random"], {SENT})
        ok = (cpu.a == want[k] and cpu.x == x and cpu.y == y and cpu.c == c and cpu.v == v and
              cpu.n == want[k] >> 7 and cpu.z == int(want[k] == 0) and cpu.sp == 0xFD)
        bad += not ok
    rep.add("7 RANDOM routine (3,000 reads: byte, X Y C V kept, N Z)", [(0x1000, bad, 0)] if bad else [])
    cyc = cpu.cycles
    # full period: odds of each site's predicate, and of consecutive pairs (one spawn reads 2 bytes)
    seq, end = lfsr_bytes(seed, 65535)
    period_ok = end == seed and len(set(zip(seq, seq[1:] + seq[:1]))) == 65535
    n = len(seq)
    f = lambda p: sum(1 for r in seq if p(r)) / n       # noqa: E731
    odds = {
        "$AD83 R bit0 (side) = 1": (f(lambda r: r & 1), 1 / 2),
        "$AD83 R bit7 (far: clear bit4 path) = 1": (f(lambda r: r >> 7), 1 / 2),
        "$AD83 R bits 5-7 = each value (max dev)": (max(abs(f(lambda r, v=v: (r >> 5) == v) - 1 / 8) for v in range(8)), 0),
        "$AD83 R >= $FC (hazard table switch)": (f(lambda r: r >= 0xFC), 4 / 256),
        "sub_83EF R&3 -> $9B": (f(lambda r: (r & 3) in (0, 2)), 1 / 2),
        "sub_83EF R&3 -> $97": (f(lambda r: (r & 3) == 1), 1 / 4),
        "sub_83EF R&3 -> $99": (f(lambda r: (r & 3) == 3), 1 / 4),
        "$B2D5 R >= $F8 (type 0, city_to < 6)": (f(lambda r: r >= 0xF8), 8 / 256),
        "$B2D5 R >= $FC (type 0, 6..11)": (f(lambda r: r >= 0xFC), 4 / 256),
        "$B2D5 R >= $FE (type 0, >= 12)": (f(lambda r: r >= 0xFE), 2 / 256),
        "$B2D5 R < $10 (type 1)": (f(lambda r: r < 0x10), 16 / 256),
        "$B2F7 R&$F0 = each hue (max dev)": (max(abs(f(lambda r, v=v: (r & 0xF0) == v) - 1 / 16) for v in range(0, 256, 16)), 0),
    }
    # consecutive reads (near spawn: R then sub_83EF; roadside type 3: R then the hue): joint uniformity
    pair = Counter(((a & 0xE1), (b & 3)) for a, b in zip(seq, seq[1:]))
    pdev = max(abs(v / (n - 1) - 1 / (16 * 4)) for v in pair.values())
    pair2 = Counter(((a < 0x10), (b & 0xF0)) for a, b in zip(seq, seq[1:]))
    exp2 = {(True, h): 16 / 256 / 16 for h in range(0, 256, 16)}
    exp2.update({(False, h): 240 / 256 / 16 for h in range(0, 256, 16)})
    pdev2 = max(abs(pair2[k] / (n - 1) - v) for k, v in exp2.items())
    worst = max(abs(g - w) for k, (g, w) in odds.items())
    rep.add("7 RANDOM odds over the full period (|got - want| < 0.0005, pairs < 0.0005, period 65,535)",
            [] if (period_ok and worst < 0.0005 and pdev < 0.0005 and pdev2 < 0.0005) else [(0x1000, 1, 0)])
    return {"seed": f"${seed:04X}", "period_65535": period_ok, "cycles_per_read": cyc,
            "odds": {k: [round(g, 6), round(w, 6)] for k, (g, w) in odds.items()},
            "pair_R_E1_x_next_R_3_max_dev": round(pdev, 6), "pair_R_lt10_x_next_hue_max_dev": round(pdev2, 6)}


# --------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default=str(ROOT / "roms" / "road_race.nes"))
    ap.add_argument("--fuzz", type=int, default=6000)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    nes = Nes(Path(a.rom))
    rep = Report()
    rng = random.Random(a.seed)
    cov = Counter()
    cyc = {"geo_odd_nes": [], "geo_odd_atari": [], "geo_even_nes": [], "step_nes": [], "order_odd_nes": [],
           "order_even_nes": []}
    d20 = Counter()
    t14 = nes.mem0[nes.t1400:nes.t1400 + 0x100]
    for name, base, frs in trace_inputs():
        if bytes(base[0x1400:0x1500]) != bytes(t14):
            # band tables differ from the NES copy (day trace): use the NES copy on the Atari side too
            cov["t1400_differs_" + name] += 1
            base[0x1400:0x1500] = t14
        for i, fr in enumerate(frs):
            zg = fr["zg"]
            if zg[0x5D]:
                continue
            m = tm.mem_for(base, fr)
            m[0xD300] = 0xF0 | (zg[0xCA] >> 4)
            ck_police(nes, m, rep, (name, fr["i"]))
            cn, ca, ao = ck_geo(nes, m, rep, (name, fr["i"]))
            odd = bool(zg[0x2F] & 0x80)
            cyc["geo_odd_nes" if odd else "geo_even_nes"].append(cn)
            if odd:
                cyc["geo_odd_atari"].append(ca)
                # 8. D20: the odd pass's $7C (NES now) vs live; before: the previous even frame's $7C
                straight = not (zg[0x5E] & 0xF8)
                d20["odd_frames"] += 1
                d20["after_exact"] += nes.get(0x7C) == fr["zd"][0x7C]
                if straight:
                    d20["straight"] += 1
                    d20["after_straight_>>2"] += (nes.get(0x7C) >> 2) == (fr["zd"][0x7C] >> 2)
                if i > 0 and tm.contiguous(frs[i - 1], fr) and not frs[i - 1]["zg"][0x5D] and straight:
                    d20["before_pairs_straight"] += 1
                    d20["before_straight_>>2"] += (frs[i - 1]["zd"][0x7C] >> 2) == (fr["zd"][0x7C] >> 2)
                # 4. odd -> even
                if i + 1 < len(frs) and tm.contiguous(fr, frs[i + 1]) and not frs[i + 1]["zg"][0x5D]:
                    me = tm.mem_for(base, frs[i + 1])
                    cov["even_reuse" if ck_even(nes, m, me, rep, (name, fr["i"])) else "even_full"] += 1
            else:
                rq = [rng.randrange(256) for _ in range(3)]
                nr = ck_roadside(nes, m, rep, (name, fr["i"]), rq)
                cov[f"roadside_reads_{nr}"] += 1
            if i > 0 and tm.contiguous(frs[i - 1], fr) and not frs[i - 1]["zg"][0x5D]:
                ms = step_mem(base, frs, i)
                ms[0xD300] = m[0xD300]
                rq = [rng.randrange(256) for _ in range(3)]
                nr, _, cn = ck_step(nes, ms, rep, (name, fr["i"]), rq)
                cyc["step_nes"].append(cn)
                cov[f"trace_step_reads_{nr}"] += 1
                cyc["order_odd_nes" if odd else "order_even_nes"].append(ck_order(nes, ms, rep, (name, fr["i"]), list(rq)))
    # live captures (tests/data/re_traffic_*): step / order on (previous sample advanced, this sample's early bytes),
    # geometry + projection / police / roadside / hazard attributes on the samples
    for cname, cbase, pairs in capture_inputs():
        for prev, cur, ms, mc in pairs:
            zg = cur["zg"]
            if zg[0x5D]:
                continue
            tag = (cname, cur["f"])
            mc[0xD300] = ms[0xD300] = 0xF0 | (zg[0xCA] >> 4)
            cov["capture_frames_" + cname] += 1
            ck_police(nes, mc, rep, tag)
            ck_geo(nes, mc, rep, tag)
            if zg[0x2F] & 0x80:
                ck_hazard_attr(nes, mc, rep, tag)
            else:
                ck_roadside(nes, mc, rep, tag, [rng.randrange(256) for _ in range(3)])
            rq = [rng.randrange(256) for _ in range(3)]
            ck_step(nes, ms, rep, tag, rq)
            ck_order(nes, ms, rep, tag, list(rq))
    # fuzz: every path
    base, _ = tm.frames_of("day")
    base = bytearray(base) + bytearray(0x10000 - len(base))
    worst = Counter()
    for k in range(a.fuzz):
        m = fuzz_state(base, rng)
        rq = [rng.randrange(256) for _ in range(4)]
        if rng.random() < 0.15:
            rq[0] = rng.randrange(0xFC, 0x100)               # hazard table switch
        ck_police(nes, m, rep, ("fuzz", k))
        nr, _, cs = ck_step(nes, m, rep, ("fuzz", k), rq)
        cov[f"fuzz_step_reads_{nr}"] += 1
        worst["step_nes"] = max(worst["step_nes"], cs)
        cn, _, _ = ck_geo(nes, m, rep, ("fuzz", k))
        if m[0x2F] & 0x80:
            worst["geo_odd_nes"] = max(worst["geo_odd_nes"], cn)
            ck_hazard_attr(nes, m, rep, ("fuzz", k))
            m2 = bytearray(m); m2[0x2F] = 0x00; m2[0x6D] = rng.randrange(256)
            if rng.random() < 0.2:                       # $5E / $60 changed outside the odd path: full pass
                m2[rng.choice([0x5E, 0x60])] ^= 1 << rng.randrange(8)
            cov["fuzz_even_reuse" if ck_even(nes, m, m2, rep, ("fuzz", k)) else "fuzz_even_full"] += 1
        rs = bytearray(m)
        rs[0x2C] = rng.choice([0, 1, rng.randrange(256)]); rs[0x6B] = rng.choice([0, 8, 0x10, rng.randrange(256)])
        rs[0x20] = rng.choice([0, 0x80, 0x81, rng.randrange(256)])
        cov[f"fuzz_roadside_reads_{ck_roadside(nes, rs, rep, ('fuzz', k), rq)}"] += 1
        if not m[0x5D]:
            c = ck_order(nes, m, rep, ("fuzz", k), list(rq))
            key = "order_odd_nes" if m[0x2F] & 0x80 else "order_even_nes"
            worst[key] = max(worst[key], c)
    rnd = ck_random(nes, rep, rng)
    # print
    print("== checks (frames / mismatching frames):")
    for chk in sorted({k for k, _ in rep.c}):
        print(f"  {chk}: {rep.c[(chk, 'n')]} / {rep.c[(chk, 'bad')]}")
        for ex in rep.ex.get(chk, [])[:3]:
            print("     e.g.", ex)
    print("== coverage:", dict(sorted(cov.items())))
    print("== object step paths (event/spawn, traces + fuzz):", dict(sorted(PATHS.items())))
    print("== D20 $7C:", dict(d20))
    print("== RANDOM:", json.dumps(rnd, indent=1))
    cs = {k: (min(v), round(sum(v) / len(v)), max(v)) for k, v in cyc.items() if v}
    print("== NES cycles on the traces (min, mean, max):", cs)
    print("== NES cycles, fuzz max:", dict(worst))
    tb = rep.total_bad()
    if a.json:
        a.json.write_text(json.dumps({"checks": {f"{k} {t}": v for (k, t), v in rep.c.items()}, "examples": rep.ex,
                                      "coverage": cov, "paths": PATHS, "d20": d20, "random": rnd, "cycles": cs,
                                      "fuzz_max": worst}, indent=1, default=str))
    print("RESULT: PASS" if tb == 0 else f"RESULT: FAIL ({tb} mismatching frames)")
    return 0 if tb == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
