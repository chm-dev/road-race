#!/usr/bin/env python3
"""Check the NES pump in Mesen (tools/nes_pump_trace.mjs log) against the Python model tools/atari_pump_model.py.

Each logged frame k (state S[k], after the logic frame k) is one step from S[k-1]: the model runs one logic frame
with S[k-1] (speed, $2E, $21, $25, $3F, $26, $7B, $69, $5D, $5C) and the frame's $02 and placement parity from S[k]
($2F bit7 = the odd/even logic flag, toggled at the start of the frame). Compared after the step: $20 bits 6-5, $23,
$1B, $19, $1A, $03 (beep), $1F, $5F. The frame counter phase (offset) and the placement parity sign are searched (the
log cannot tell them apart from the model); the best one must be clean. Also reports the $02 step per sample (must be
1: one logic frame per sample) and the fuel step / fill steps (the fill-timing claim: +1 every 8 frames to $29).

    python -I tools/nes_pump_trace_check.py [build/pump_scratch/mesen_pump.json]
Exit 1 on any mismatch or if a scenario did not reach its expected end state.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_pump_model as pm                        # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "build" / "pump_scratch" / "mesen_pump.json"
COMPARE = ("20", "23", "1B", "19", "1A", "03", "1F", "5F")


def step(prev: dict, cur: dict, off: int, q: int) -> tuple[dict, list[str]]:
    st = {"20": prev["20"], "23": prev["23"], "1B": prev["1B"], "19": prev["19"], "1A": prev["1A"],
          "03": prev["03"], "1F": prev["1F"], "17": prev["17"]}
    inp = {"spd": prev["5F"], "2E": prev["2E"], "25": prev["25"], "3F": prev["3F"], "26": prev["26"],
           "7B": prev["7B"], "69": prev["69"], "21": prev["21"], "5D": prev["5D"], "5C": prev["5C"]}
    place = (((cur["2F"] >> 7) & 1) ^ q) == 0
    # Stage 7: the $03 count is the VBI part of snd.s, at the END of the NES frame (after the fill, as on the Atari)
    pm.car_dead_check(st, inp)
    pm.overrev_reset_stopped(st, inp)
    pm.pump_fill(st, (cur["02"] + off) & 0xFF)
    if place and inp["5D"] == 0:
        pm.pump_entry(st, inp)
    pm.beep_vbi(st)
    st["5F"] = inp["spd"]
    bad = []
    for c in COMPARE:
        if c == "5F":
            got = cur["5F"]
            exp = st["5F"]
        else:
            got = cur[c]
            exp = st[c]
        mask = 0x60 if c == "20" else 0xFF
        if (got & mask) != (exp & mask):
            bad.append(f"{c}: model {exp:02X} nes {got:02X}")
    return st, bad


def run_scenario(name: str, samples: list[dict]) -> dict:
    best = None
    for off in range(8):
        for q in (0, 1):
            mism = []
            clean = 0
            for k in range(1, len(samples)):
                prev, cur = samples[k - 1], samples[k]
                if (cur["02"] - prev["02"]) & 0xFF != 1:
                    continue
                _st, bad = step(prev, cur, off, q)
                if bad:
                    mism.append((cur["f"], bad))
                else:
                    clean += 1
            cand = {"off": off, "q": q, "clean": clean, "mismatches": mism}
            if best is None or (len(mism), -clean) < (len(best["mismatches"]), -best["clean"]):
                best = cand
    steps02 = {}
    for k in range(1, len(samples)):
        d = (samples[k]["02"] - samples[k - 1]["02"]) & 0xFF
        steps02[d] = steps02.get(d, 0) + 1
    return {"scenario": name, "best": best, "02_steps": steps02}


def _u16(b: list[int], i: int) -> int:
    return b[i] + 256 * b[i + 1]


def calls_of(data: dict, name: str) -> dict | None:
    """Trampoline calls per scenario from the exec-hook counters ($07E0 mode 0 lo/hi, $07E2 mode 1 lo/hi)."""
    if "callsBeforeA" not in data or "callsAfterA" not in data or "calls" not in data:
        return None
    b0, a0, e0 = data["callsBeforeA"], data["callsAfterA"], data["calls"]
    if name == "A":
        return {"m0": _u16(a0, 0) - _u16(b0, 0), "m1": _u16(a0, 2) - _u16(b0, 2)}
    if name == "B":
        return {"m0": _u16(e0, 0) - _u16(a0, 0), "m1": _u16(e0, 2) - _u16(a0, 2)}
    return None


def main(argv: list[str]) -> int:
    path = Path(argv[0]) if argv else DEFAULT
    data = json.loads(path.read_text(encoding="utf-8"))
    total = 0
    ok_end = True
    for name, samples in data["scenarios"].items():
        for s in samples:
            s["f"] = s.get("f", 0)
        r = run_scenario(name, samples)
        b = r["best"]
        print(f"scenario {name}: {len(samples)} frames | $02 steps {r['02_steps']} | best offset {b['off']} "
              f"placement q {b['q']}: clean {b['clean']} mismatches {len(b['mismatches'])}")
        for f, bad in b["mismatches"][:8]:
            print(f"    MISMATCH frame {f}: {bad}")
        total += len(b["mismatches"])
        # fill timing and end state (the claim: $23 +1 about every 8 frames to $29, then $20 $41 -> $21)
        fuel = [(s["f"], s["23"]) for s in samples]
        steps = [f for k, (f, v) in enumerate(fuel[1:], 1) if v != fuel[k - 1][1]]
        if steps:
            gaps = [b_ - a_ for a_, b_ in zip(steps, steps[1:])]
            print(f"    fuel steps at frames {steps[:6]}{'...' if len(steps) > 6 else ''}; gap min/max "
                  f"{min(gaps) if gaps else '-'}/{max(gaps) if gaps else '-'} frames; last fuel {samples[-1]['23']:02X}")
        # call-site evidence (counts, not per sample: Mesen samples are mid-frame, _rd_nbegin != _rd_nend in most
        # samples). The exec hook in tools/nes_pump_trace.mjs counts the trampoline calls by mode (A). Mode 1 (entry)
        # runs on every placement frame ($2F bit7 clear, $5D = 0): the count must equal that frame count exactly.
        # Mode 0 runs on every frame with $20 bit6.
        place_n = sum(1 for s_ in samples if ((s_["2F"] >> 7) & 1) == 0 and s_["5D"] == 0)
        bit6_n = sum(1 for k_ in range(len(samples)) if (samples[k_]["20"] & 0x40) or (k_ > 0 and samples[k_ - 1]["20"] & 0x40))
        calls = calls_of(data, name)
        if calls:
            print(f"    calls ({name}): mode 0 = {calls['m0']} (frames with bit6 in sample or previous: {bit6_n}, "
                  f"beep-only frames after fill end: {calls['m0'] - bit6_n}); mode 1 = {calls['m1']} "
                  f"(placement frames in the log: {place_n})")
            if calls["m1"] != place_n:
                print(f"    MISMATCH: entry call count {calls['m1']} != placement frames {place_n}")
                total += 1
        end20 = samples[-1]["20"]
        print(f"    end: $20 {samples[-1]['20']:02X} $19 {samples[-1]['19']:02X} $23 {samples[-1]['23']:02X} "
              f"$03 {samples[-1]['03']:02X} (frames {len(samples)})")
        if name == "A":
            ok_end &= samples[-1]["23"] == 0x29 and (end20 & 0x60) == 0x20 and (end20 & 0x40) == 0
        if name == "B":
            ok_end &= samples[-1]["23"] == 0x29 and samples[-1]["19"] == 0 and (end20 & 0x40) == 0
    print(f"end states as expected: {ok_end}")
    print("NES PUMP TRACE CHECK", "OK" if total == 0 and ok_end else "FAILED")
    return 0 if total == 0 and ok_end else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
