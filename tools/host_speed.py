#!/usr/bin/env python3
"""Stage 5 step 1 host check: the NES speed asm (src/nes/speed.s _rd_speed + dash.s _ds_every, run from the BUILT
ROM in the host 6502 interpreter of tools/atari_traffic_model.py) against the validated Python model
tools/atari_speed_model.py frame(), byte for byte on the 13 output bytes ($5F $1E $1F $12 $19 $25 $2A $AC $1B $1C $CA
$BB22 $8F10):

  1. one-step over the re_speed traces (tests/data/re_speed_*.json.gz; same samples, exclusions and pokes as
     `atari_speed_model.py check`): state of sample k-1 + inputs of sample k -> asm vs model (and model vs live);
  2. free run over the same traces: asm and model each carry their own state from frame to frame (resynced from the
     trace after an excluded frame), inputs from the trace;
  3. random differential fuzz (seeded): random states + inputs, biased to the rule edges (caps, floors, lock,
     over-rev 127/128, push $10, off-road distance $28/$29, police / pump / attract / skid / tune / out of gas);
  4. coverage: every rule tag the model emits must have been compared at least once (traces + fuzz).

NES mapping (as _rd_frame sets it up): PORTA = _rd_porta ($F0 | stick nibble), TRIG0 pressed = _rd_pad bit 7,
stick_bits ZP $CA = PORTA << 4 (built before _rd_speed), $AC = _ds_ac, $8F10 = _ds_hposp3, $BB22 = g_BB22.

    python -I tools/host_speed.py [--fuzz N] [--seed S] [--rom roms/road_race.nes]
Exit 1 on any mismatch or uncovered rule.
"""

from __future__ import annotations

import argparse
import copy
import glob
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_speed_model as sm                       # noqa: E402
import atari_collision_model as am                   # noqa: E402  (skid_tick, $A5AD)
from atari_traffic_model import Cpu                  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SENT = 0x07F0                                        # return sentinel (test mailbox page: never code)

OUT_SYM = {"5F": "g_5F", "1E": "g_1E", "1F": "g_1F", "12": "g_12", "19": "g_19", "25": "g_25", "2A": "g_2A",
           "AC": "_ds_ac", "1B": "g_1B", "1C": "g_1C", "CA": None, "BB22": "g_BB22", "8F10": "_ds_hposp3"}
STATE_SYM = {k: f"g_{k}" for k in sm.STATE}
IN_SYM = {"f02": "g_02", "x3F": "g_3F", "x26": "g_26", "s69": "g_69", "p5C": "g_5C", "s15": "g_15", "s20": "g_20",
          "s23": "g_23", "s5D": "g_5D"}
# every tag atari_speed_model.frame() can emit
ALL_TAGS = (["offroad", "dead_moving", "dead_dec", "dead_stopped", "skid_skip", "attract", "police", "pump",
             "dead_coast", "push", "push_decay", "push_tap", "lock", "lock_up", "lock_up_fire", "up_diag_noshift",
             "up_fire_rev", "shift_in3", "clamp0", "overrev_inc", "engine_blown", "overrev_gear3_immune",
             "overrev_reset", "gear_down", "off_fire_floor", "off_fire_above", "off_fire_below", "down_fire_ignored",
             "abs_cap", "coast", "coast_dead", "off_gate_skip", "off_dec2_fire", "off_dec2", "off_slow_fire",
             "brake_at0", "brake"]
            + [f"lugrpm{g}" for g in (1, 2, 3)] + [f"shift_to{g}" for g in (1, 2, 3)] + [f"lug{g}" for g in (1, 2, 3)]
            + [f"accel{g}" for g in range(4)] + [f"accel{g}_wait" for g in range(4)] + [f"cap{g}" for g in range(3)])
# cap3 ($7F) is unreachable: the absolute cap #$78 comes first (RE doc section 2, difference 6)


class NesCpu(Cpu):
    """No Atari hardware hooks: every address is plain memory (the NES ROM has code/data at $D20A / $D300)."""

    def rd(self, a: int) -> int:
        return self.m[a]


def noi(path: Path) -> dict[str, int]:
    out = {}
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) == 3 and p[0] == "DEF":
            out[p[1]] = int(p[2], 16)
    return out


class Nes:
    def __init__(self, rom_path: Path):
        rom = rom_path.read_bytes()
        nb = rom[4]
        prg = rom[16:16 + nb * 0x4000]
        self.mem0 = bytearray(0x10000)
        self.mem0[0x8000:0xC000] = prg[0:0x4000]                      # bank 0 (main thread: always mapped)
        self.mem0[0xC000:0x10000] = prg[(nb - 1) * 0x4000:nb * 0x4000]  # fixed bank
        self.sym = noi(rom_path.with_suffix(".noi"))
        self.a = {k: self.sym[v] for k, v in {**STATE_SYM, **IN_SYM}.items()}
        self.o = {k: (0xCA if v is None else self.sym[v]) for k, v in OUT_SYM.items()}
        for s in ("_rd_speed", "_ds_every", "_rd_pad", "_rd_porta", "_ds_ac", "g_BB22", "_ds_hposp3"):
            if s not in self.sym:
                raise SystemExit(f"{s} missing from the .noi (build first)")
        # Stage 5 step 4: speed.s calls the collision routine through _coll_call (bank 5 via the trampoline, which this
        # harness cannot map): stub it with RTS.  The speed model has no collisions (tests/host_collision.ps1 covers them).
        if "_coll_call" in self.sym:
            self.mem0[self.sym["_coll_call"]] = 0x60
        self.mem = bytearray(self.mem0)
        self.cycles = Counter()
        self.max_cyc = {"speed": 0, "every": 0}

    def call(self, entry: str) -> int:
        cpu = NesCpu(self.mem)
        cpu.sp = 0xFD
        r = SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        cpu.run(self.sym[entry], {SENT}, limit=20000)
        return cpu.cycles

    def frame(self, st: dict, inp: dict) -> dict:
        m = self.mem
        for k in sm.STATE:
            m[self.a[k]] = st[k]
        for k in IN_SYM:
            # Stage 5 step 4: the NES tick $A5AD (speed.s L_A5AD) runs inside the call: it gets the skid before the tick
            m[self.a[k]] = inp["pre69"] if k == "s69" and "pre69" in inp else inp[k]
        m[self.sym["_rd_porta"]] = 0xF0 | inp["porta"]
        m[self.sym["_rd_pad"]] = 0x80 if inp["fire"] else 0x00
        m[0xCA] = (inp["porta"] << 4) & 0xFF                          # _rd_frame: stick_bits = PORTA << 4
        c1 = self.call("_rd_speed")
        c2 = self.call("_ds_every")                                   # A8CA overrev_check, $BB22, ...
        self.max_cyc["speed"] = max(self.max_cyc["speed"], c1)
        self.max_cyc["every"] = max(self.max_cyc["every"], c2)
        return {k: m[a] for k, a in self.o.items()}


def model(st: dict, inp: dict) -> tuple[dict, list]:
    tags: list = []
    # s69 = the skid as the speed code sees it (after the $A5AD tick); the NES run gets 'pre69' and ticks itself
    out = sm.frame(dict(st), inp, tags)
    return out, tags


def trace_inputs(path: str):
    """Yield (prev_record, record, state_from_prev, inp, why_excluded) like atari_speed_model.check()."""
    d = sm.load(path)
    ix = {w[1:].upper().lstrip("0") or "0": i for i, w in enumerate(d["watch"])}

    def g(r, a):
        return r["v"][ix[a.lstrip("0") or "0"]]

    fr = d["frames"]
    pokes = sm.script_pokes(d.get("script", ""))
    for p, r in zip(fr, fr[1:]):
        why = None
        if g(r, "3E") & 0x80:
            why = "map"
        elif g(r, "5D"):
            why = "tune"
        elif g(r, "0F") or g(r, "10") & 1:
            why = "contact"
        elif g(r, "15") & 0x80 or g(p, "15") & 0x80:
            why = "police"
        elif g(r, "20") & 0x40 or g(p, "20") & 0x40:
            why = "pump"
        st = {k: g(p, k) for k in sm.STATE}
        for addr, val in pokes.get(r["f"], []):
            if f"{addr:02X}" in st:
                st[f"{addr:02X}"] = val
        porta, fire = sm.parse_input(r["in"])
        # the record's $69 is the value after this frame's $A5AD tick (it drops in the record of an aligned $02); the
        # value before the tick is the previous record's (no writes between the two in these speed-only traces)
        inp = {"porta": porta, "fire": fire, "f02": g(r, "02"), "x3F": g(r, "3F"), "x26": g(r, "26"),
               "s69": g(r, "69"), "pre69": g(p, "69"), "p5C": g(r, "5C"), "s15": g(r, "15"), "s20": g(r, "20"),
               "s23": g(r, "23"), "s5D": g(r, "5D")}
        live = {k: g(r, k) for k in sm.OUT if k in ix}
        yield st, inp, live, why


def cmp(a: dict, b: dict, keys=sm.OUT) -> list[str]:
    return [k for k in keys if a[k] != b[k]]


def rand_case(rnd: random.Random) -> tuple[dict, dict]:
    def pick(*opts):
        return rnd.choice(opts)()

    sp = pick(lambda: rnd.randrange(0x80), lambda: rnd.choice([0, 1, 2, 3]),
              lambda: rnd.randrange(0x09, 0x16), lambda: rnd.randrange(0x1B, 0x22), lambda: rnd.randrange(0x3C, 0x43),
              lambda: rnd.randrange(0x44, 0x48), lambda: rnd.randrange(0x74, 0x80))
    st = {"5F": sp, "1F": rnd.randrange(4), "1E": rnd.randrange(256),
          "12": pick(lambda: 0, lambda: 0, lambda: 1, lambda: rnd.randrange(0x2B)),
          "19": pick(lambda: 0, lambda: 0, lambda: rnd.choice([0x7E, 0x7F, 0x80, 0x81]), lambda: rnd.randrange(256)),
          "2A": pick(lambda: rnd.randrange(256), lambda: rnd.randrange(0x30)),
          "1B": pick(lambda: 0, lambda: 0, lambda: 0x40, lambda: 0x80, lambda: 0xC0, lambda: rnd.randrange(256)),
          "1C": rnd.choice([0, 0x80])}
    x26 = rnd.randrange(256)
    d = pick(lambda: rnd.randrange(256), lambda: rnd.choice([0x27, 0x28, 0x29, 0x2A]), lambda: rnd.randrange(0x10))
    x3F = (x26 + d if rnd.random() < 0.5 else x26 - d - 1) & 0xFF
    inp = {"porta": rnd.randrange(16), "fire": rnd.random() < 0.5, "f02": rnd.randrange(256), "x3F": x3F, "x26": x26,
           "s69": 0 if rnd.random() < 0.85 else rnd.randrange(1, 256),
           "p5C": 0xFF if rnd.random() < 0.85 else rnd.choice([0, 0x7F]),
           "s15": 0 if rnd.random() < 0.9 else rnd.randrange(0x80, 0x100),
           "s20": 0 if rnd.random() < 0.9 else rnd.choice([0x40, 0xFF]),
           "s23": rnd.randrange(1, 0x2B) if rnd.random() < 0.85 else 0,
           "s5D": 0 if rnd.random() < 0.92 else rnd.randrange(1, 256)}
    if rnd.random() < 0.25:                           # the D-pad inputs the NES can produce (incl. up / down / diag)
        inp["porta"] = rnd.choice(list(sm.PORTA.values()))
    return st, inp


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default=str(ROOT / "roms" / "road_race.nes"))
    ap.add_argument("--fuzz", type=int, default=50000)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--json", default=str(ROOT / "build" / "speed_scratch" / "host_speed.json"))
    a = ap.parse_args()
    nes = Nes(Path(a.rom))
    traces = sorted(glob.glob(str(ROOT / "tests" / "data" / "re_speed_*.json.gz")))
    if len(traces) != 5:
        raise SystemExit(f"expected 5 re_speed traces, found {len(traces)}")
    cov = Counter()
    report = {"traces": {}, "fuzz": {}}
    bad_total = 0
    shown = 0

    def show(tag, st, inp, mo, ao, mism, tags):
        nonlocal shown
        if shown < 12:
            shown += 1
            print(f"  {tag}: st={st} inp={inp} tags={tags}: " +
                  ", ".join(f"${k} model {mo[k]:02X} asm {ao[k]:02X}" for k in mism))

    for path in traces:
        name = Path(path).name
        bad1, badlive, bad2 = Counter(), Counter(), Counter()
        n1 = n2 = 0
        excl = Counter()
        fm = fa = None                                   # free-run states (model / asm)
        for st, inp, live, why in trace_inputs(path):
            if why:
                excl[why] += 1
                fm = fa = None
                continue
            # 1. one step
            mo, tags = model(st, inp)
            ao = nes.frame(st, inp)
            n1 += 1
            for t in tags:
                cov[t] += 1
            for k in cmp(mo, ao):
                bad1[k] += 1
            if cmp(mo, ao):
                show(f"{name} one-step", st, inp, mo, ao, cmp(mo, ao), tags)
            for k in sm.OUT:
                if k in live and mo[k] != live[k]:
                    badlive[k] += 1
            # 2. free run (resync at the first frame and after exclusions)
            if fm is None:
                fm, fa = dict(st), dict(st)
            mo2, tags2 = model(fm, inp)
            ao2 = nes.frame(fa, inp)
            n2 += 1
            for k in cmp(mo2, ao2):
                bad2[k] += 1
            fm = {k: mo2[k] for k in sm.STATE}
            fa = {k: ao2[k] for k in sm.STATE}
        b = sum(bad1.values()) + sum(bad2.values()) + sum(badlive.values())
        bad_total += b
        report["traces"][name] = {"one_step": n1, "free_run": n2, "excluded": dict(excl),
                                  "asm_vs_model": {k: bad1[k] for k in sm.OUT},
                                  "free_run_asm_vs_model": {k: bad2[k] for k in sm.OUT},
                                  "model_vs_live": {k: badlive[k] for k in sm.OUT}}
        print(f"{name}: one-step {n1} frames, asm vs model mismatches {sum(bad1.values())} "
              f"({', '.join(f'${k}={bad1[k]}' for k in sm.OUT)}); model vs live {sum(badlive.values())}; "
              f"free run {n2} frames, {sum(bad2.values())} mismatches; excluded {dict(excl)}")

    rnd = random.Random(a.seed)
    badf = Counter()
    fcov = Counter()
    for i in range(a.fuzz):
        st, inp = rand_case(rnd)
        # the fuzz skid is the value before the $A5AD tick: the model gets it after the tick
        inp = dict(inp, pre69=inp["s69"], s69=am.skid_tick(inp["s69"], inp["f02"]))
        mo, tags = model(st, inp)
        ao = nes.frame(st, inp)
        for t in tags:
            fcov[t] += 1
            cov[t] += 1
        m = cmp(mo, ao)
        for k in m:
            badf[k] += 1
        if m:
            show(f"fuzz {i}", st, inp, mo, ao, m, tags)
    bad_total += sum(badf.values())
    report["fuzz"] = {"frames": a.fuzz, "seed": a.seed, "asm_vs_model": {k: badf[k] for k in sm.OUT},
                      "coverage": dict(sorted(fcov.items()))}
    print(f"fuzz: {a.fuzz} random frames (seed {a.seed}), asm vs model mismatches {sum(badf.values())} "
          f"({', '.join(f'${k}={badf[k]}' for k in sm.OUT)})")
    missing = [t for t in ALL_TAGS if not cov[t]]
    report["coverage"] = dict(sorted(cov.items()))
    report["missing_rules"] = missing
    report["cycles_max"] = nes.max_cyc
    print("coverage (frames compared per rule, traces + fuzz): " + ", ".join(f"{t} {cov[t]}" for t in ALL_TAGS))
    print(f"max cycles (host, no DMA): _rd_speed {nes.max_cyc['speed']}, _ds_every {nes.max_cyc['every']}")
    Path(a.json).parent.mkdir(parents=True, exist_ok=True)
    Path(a.json).write_text(json.dumps(report, indent=1))
    ok = bad_total == 0 and not missing
    print(("RESULT: PASS" if ok else "RESULT: FAIL") +
          f" ({bad_total} mismatches, {len(missing)} rules not covered{': ' + ', '.join(missing) if missing else ''})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
