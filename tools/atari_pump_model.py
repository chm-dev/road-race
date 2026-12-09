#!/usr/bin/env python3
"""Stage 5 step 5 part 2 (faithful pump): Python model of the Atari gas-station pump states.

Model of the listing routines (docs/atari_disasm_*.txt), one logic frame in the listing order:
  1. VBI beep count-down (listing $BDCD-$BDD6, the part that is not sound): DEC $03 while $03 & $7F != 0.
  2. car_dead_check (listing $A580-$A5AB): player game, tune off; $19 bit7 or fuel 0 -> stopped: gear 0,
     $1B = ($1B & $BF) | $80; moving: $1B |= $40 (the speed count-down is not modelled: speed is an input).
  3. pump_fill (listing $A98E-$A9C1): only with $20 bit6; every 8 frames ($02 & 7 == 0):
     $19 bit7 -> $19 = $19 >> 1 (ROR with C clear) and $03 = $FF; then $03 & $7F == 0 -> $03 = 1, fuel +1,
     fuel >= $29 -> $20 = ($20 & $BF) | $20 (bit6 off, bit5 on), $19 = 0.
  4. pump_entry (listing $B3CA-$B40E) in the roadside placement (listing $B30F-$B3C8), which runs on the
     placement frames (the $2F odd/even flag, not $02; tune frames skip it): skid 0, $20 bit5 clear, $21 = 2,
     $2E = 0, speed < $15, $25 bit7, sub_8463 side test with $7B bit7 and A < $49 -> gear = speed = $1B = $1A = 0,
     $20 |= $40, $17 &= 1.

Inputs the model does not compute (speed, $2E, $21, $25, $3F, $26, $7B, $69, $5C, $5D) come from the trace.
Fuel burn (listing $A92D, every 32 frames) is not modelled: an interval where it could fire is excluded.
City events that change $20 bit7 or $1A (gas_due_check $AA56, roadside spawn $B2AE) are not modelled: an interval
with such a change and no model entry is excluded and counted.

Check against the Altirra state traces (build/state_trace_scratch/*.json, made by tools/atari_state_trace.py):

    python -I tools/atari_pump_model.py check build/state_trace_scratch/pump_right2.json ...

For each sample interval (k-1 -> k) the state of sample k-1 is the model's start, the inputs are sample k (held),
and the model runs the frames between them. Two phases are searched: the $02 phase (8 values, no trace carries
$02) and the placement parity (2 values). Compared: $20 bits 6-5, $23, $1B, $19, $1A, $03 (those traced).
Intervals before frame 450 are skipped: the game starts there and $5C is not traced. Exit 1 on any mismatch.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

FUEL_END = 0x29          # pump_fill: CMP #$29 (the Atari stops at $29, not $2A)
ENTRY_SPEED = 0x15       # pump_entry: CMP #$15 on speed
ENTRY_RANGE = 0x49       # pump_entry: CMP #$49 on the sub_8463 difference
GAME_START = 450         # intervals before this frame are attract / start (not checked)


def beep_vbi(st: dict) -> None:
    if st["03"] & 0x7F:
        st["03"] = (st["03"] - 1) & 0xFF


def car_dead_check(st: dict, inp: dict) -> None:
    if inp["5D"] != 0 or not (inp["5C"] & 0x80):
        return
    if not ((st["19"] & 0x80) or st["23"] == 0):
        return
    if inp["spd"] != 0 and not (st["1B"] & 0x80):
        st["1B"] = (st["1B"] | 0x40) & 0xFF                      # moving: dead coast
        return
    st["1F"] = 0                                                  # stopped (or pushing): gear 0, push state
    st["1B"] = ((st["1B"] & 0xBF) | 0x80) & 0xFF


def pump_fill(st: dict, frame_ctr: int) -> None:
    if not (st["20"] & 0x40):                                     # A98E BIT $20 / A990 BVC
        return
    if frame_ctr & 0x07:                                          # A992 every 8 frames
        return
    if st["19"] & 0x80:                                           # A998 BIT overrev / A99A BPL
        st["19"] = (st["19"] >> 1) & 0xFF                         # A99C CLC / A99D ROR (C = 0)
        st["03"] = 0xFF                                           # A99F/A9A1 beep $FF (repair)
    if st["03"] & 0x7F:                                           # A9A3-A9A7
        return
    st["03"] = 0x01                                               # A9A9/A9AB
    st["23"] = (st["23"] + 1) & 0xFF                              # A9AD INC fuel
    if st["23"] < FUEL_END:                                       # A9B1 CMP #$29 / A9B3 BCC
        return
    st["20"] = ((st["20"] & 0xBF) | 0x20) & 0xFF                  # A9B5-A9BB AND #$BF / ORA #$20
    st["19"] = 0                                                  # A9BD-A9BF


def pump_entry(st: dict, inp: dict) -> bool:
    if inp["69"] != 0:
        return False
    if st["20"] & 0x20:
        return False
    if inp["21"] != 0x02:
        return False
    if inp["2E"] != 0:
        return False
    if inp["spd"] >= ENTRY_SPEED:
        return False
    if not (inp["25"] & 0x80):
        return False
    diff = (inp["3F"] - inp["26"]) & 0xFF
    carry = inp["3F"] >= inp["26"]                                # SBC: C = no borrow
    a = diff if carry else (diff ^ 0xFF)                          # sub_8463: EOR #$FF when borrowed
    side = bool(inp["7B"] & 0x80)                                 # B3EB BIT $7B
    if side:
        if not carry:                                             # B3F3 BCC L_B40F
            return False
    else:
        if carry:                                                 # B3EF BCS L_B40F
            return False
    if a >= ENTRY_RANGE:                                          # B3F5 CMP #$49 / B3F7 BCS
        return False
    entry_effect(st, inp)
    return True


def entry_effect(st: dict, inp: dict) -> None:
    st["1F"] = 0                                                  # B3FB gear
    inp["spd"] = 0                                                # B3FD speed
    st["1B"] = 0                                                  # B3FF car_state
    st["1A"] = 0                                                  # B401 gas_sign_tbd
    st["20"] = (st["20"] | 0x40) & 0xFF                           # B403-B407
    st["17"] = st.get("17", 0) & 0x01                             # B409-B40D radar &= 1


def overrev_reset_stopped(st: dict, inp: dict) -> None:
    """overrev_check $A8CA-$A8F6, the reset part only: with $19 bit7 clear, X = 0 is stored (overrev = 0) when the rpm
    $AC is not below $1B (stopped: speed 0 gives $AC = $52, speed.s). The increment part (rpm high, trigger up, gear
    < 3) is not modelled: such an interval is out of the pump window (see check)."""
    if not (st["19"] & 0x80) and inp["spd"] == 0:
        st["19"] = 0


def frame(st: dict, inp: dict, frame_ctr: int, place: bool) -> bool:
    """One logic frame in the listing order. Returns True when pump_entry fired."""
    beep_vbi(st)
    car_dead_check(st, inp)
    overrev_reset_stopped(st, inp)
    pump_fill(st, frame_ctr)
    if place and inp["5D"] == 0:                                  # B282 skips the placement and the entry on tunes
        return pump_entry(st, inp)
    return False


def burn_possible(st: dict, frame_ctr: int) -> bool:
    """fuel_burn $A92D runs on frame_ctr & $1F == 0 unless at the pump ($20 bit6) (or pushing, $1B bit7: not used
    here, so the exclusion is conservative). Fuel is not modelled there: such an interval is excluded."""
    if frame_ctr & 0x1F:
        return False
    if st["20"] & 0x40:
        return False
    return st["23"] != 0


def run_interval(start: dict, nxt: dict, f0: int, f1: int, phase: int, pp: int,
                 scripted: bool = False, first_entry: bool = False) -> tuple[dict, bool, bool]:
    """Model the frames f0 .. f1-1 (sample k-1 -> sample k). Returns (state, burn_possible, entry_fired).
    scripted (trace without $26 $7B $69): pump_entry is not evaluated. first_entry: the entry first shows in this
    interval, applied on its last placement frame; then the entry effect repeats on every placement frame while
    $20 bit6 is set (the conditions hold at the pump: $21 = 2, $2E = 0, $25 bit7 are traced)."""
    if scripted:
        st = dict(start)
        st.setdefault("17", 0)
        inp = {"spd": nxt["5F"], "2E": nxt["2E"], "25": nxt["25"], "3F": nxt["3F"], "26": 0, "7B": 0, "69": 0,
               "21": nxt["21"], "5D": nxt.get("5D", 0), "5C": nxt.get("5C", 0x80)}
        burn = False
        last_place = max((n for n in range(f0, f1) if ((n + pp) & 1) == 0), default=None)
        for n in range(f0, f1):
            fc = n + phase
            if burn_possible(st, fc):
                burn = True
            beep_vbi(st)
            car_dead_check(st, inp)
            overrev_reset_stopped(st, inp)
            pump_fill(st, fc)
            if inp["5D"] == 0 and ((n + pp) & 1) == 0:
                if (first_entry and n == last_place) or (st["20"] & 0x40):
                    entry_effect(st, inp)
        return st, burn, first_entry
    st = dict(start)
    st.setdefault("17", 0)
    inp = {"spd": nxt["5F"], "2E": nxt["2E"], "25": nxt["25"], "3F": nxt["3F"], "26": nxt["26"],
           "7B": nxt["7B"], "69": nxt["69"], "21": nxt["21"], "5D": nxt.get("5D", 0), "5C": nxt.get("5C", 0x80)}
    burn = False
    fired = False
    for n in range(f0, f1):
        fc = n + phase
        if burn_possible(st, fc):
            burn = True
        fired = frame(st, inp, fc, ((n + pp) & 1) == 0) or fired
    return st, burn, fired


def load_trace(path: Path) -> tuple[list[str], list[dict]]:
    d = json.loads(path.read_text(encoding="utf-8"))
    names = []
    for a in d["addrs"]:
        h = a.replace("$", "").upper().lstrip("0") or "0"
        names.append(h.zfill(2))
    samples = [{"frame": s["frame"], "tok": s["tok"], "v": s["v"]} for s in d["samples"]]
    return names, samples


def check(path: Path, combos: list[tuple[int, int]]) -> dict:
    names, samples = load_trace(path)
    need = {"20", "23", "1B", "19", "21", "5F", "2E", "25", "3F", "26", "7B", "69"}
    missing = sorted(need - set(names))
    # scripted entry: the trace lacks the entry inputs ($26 $7B $69). The entry is then NOT modelled: where the trace
    # shows $20 bit6 appear, the entry's effect is applied at the interval start (speed, gear, $1B, $1A, $20 bit6, $17).
    scripted = bool(missing) and set(missing) <= {"26", "7B", "69"}
    if missing and not scripted:
        return {"path": str(path), "error": f"trace lacks {missing}"}
    cmp_names = [c for c in ("20", "23", "1B", "19", "1A", "03") if c in names]
    per = {}
    for (ph, pp) in combos:
        mism = []
        stats = {"intervals": 0, "burn_excluded": 0, "city_excluded": 0, "pre_game": 0, "clean": 0,
                 "entry_model": 0}
        for k in range(1, len(samples)):
            s0, s1 = samples[k - 1], samples[k]
            f0, f1 = s0["frame"], s1["frame"]
            if f1 <= f0:
                continue
            if f1 < GAME_START:
                stats["pre_game"] += 1
                continue
            full = {n: s0["v"][i] for i, n in enumerate(names)}
            nxt = {n: s1["v"][i] for i, n in enumerate(names)}
            start = {n: full[n] for n in cmp_names}
            if "03" not in names:
                start["03"] = 0
            start["1F"] = full.get("1F", 0)
            first = scripted and bool(nxt["20"] & 0x40) and not (full["20"] & 0x40)   # entry first shows here
            st, burn, fired = run_interval(start, nxt, f0, f1, ph, pp, scripted=scripted, first_entry=first)
            stats["intervals"] += 1
            stats["entry_model"] += 1 if fired else 0
            # scope: the pump is involved. Other routines also write $19 (overrev), $1B (dead coast) and $23 (burn)
            scoped = any(s["20"] & 0x40 for s in (full, nxt)) or ((full["20"] ^ nxt["20"]) & 0x40) or fired
            if not scoped:
                stats["out_of_scope"] = stats.get("out_of_scope", 0) + 1
                continue
            if burn:
                stats["burn_excluded"] += 1
                continue
            city = ((full["20"] ^ nxt["20"]) & 0x80) or ("1A" in names and full["1A"] != nxt["1A"] and not fired)
            if city:
                stats["city_excluded"] += 1
                continue
            bad = []
            for c in cmp_names:
                mask = 0x60 if c == "20" else 0xFF
                if (st[c] & mask) != (nxt[c] & mask):
                    bad.append((c, st[c], nxt[c]))
            if bad:
                mism.append({"frame0": f0, "frame1": f1, "bad": [(c, f"{a:02X}", f"{b:02X}") for c, a, b in bad]})
            else:
                stats["clean"] += 1
        per[(ph, pp)] = dict(stats, mismatches=len(mism), first=mism[:10])
    best = min(per, key=lambda c: (per[c]["mismatches"], -per[c]["clean"]))
    return {"path": str(path), "compared": cmp_names, "best": best, "per": per}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("traces", nargs="+")
    c.add_argument("--phase", type=int, default=-1, help="force one $02 phase (default: search 0-7)")
    c.add_argument("--pp", type=int, default=-1, help="force the placement parity (default: search 0-1)")
    c.add_argument("--json", default="")
    c.add_argument("-v", action="store_true")
    args = ap.parse_args(argv)
    phs = [args.phase] if args.phase >= 0 else list(range(8))
    pps = [args.pp] if args.pp >= 0 else [0, 1]
    combos = [(p, q) for p in phs for q in pps]
    total_bad = 0
    out = []
    for t in args.traces:
        r = check(Path(t), combos)
        if "error" in r:
            print(f"{Path(t).name}: {r['error']}")
            total_bad += 1
            out.append(r)
            continue
        b = r["per"][r["best"]]
        print(f"{Path(t).name}: compared {','.join(r['compared'])} | best $02 phase {r['best'][0]} placement parity "
              f"{r['best'][1]}: intervals {b['intervals']} clean {b['clean']} mismatches {b['mismatches']} "
              f"(burn-excluded {b['burn_excluded']}, city-excluded {b['city_excluded']}, pre-game {b['pre_game']}, "
              f"entry fired in model {b['entry_model']})")
        if args.v:
            for cmb, s in sorted(r["per"].items()):
                print(f"    phase {cmb[0]} pp {cmb[1]}: clean {s['clean']} mismatches {s['mismatches']} "
                      f"entry {s['entry_model']}")
        for m in b["first"]:
            print(f"    MISMATCH f{m['frame0']}->f{m['frame1']}: {m['bad']}")
        total_bad += b["mismatches"]
        out.append({"path": r["path"], "compared": r["compared"], "best": list(r["best"]),
                    "per": {f"{k[0]}/{k[1]}": {kk: vv for kk, vv in v.items() if kk != "first"}
                            for k, v in r["per"].items()}})
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("PUMP MODEL CHECK", "OK" if total_bad == 0 else f"FAILED ({total_bad})")
    return 0 if total_bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
