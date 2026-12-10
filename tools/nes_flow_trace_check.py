#!/usr/bin/env python3
"""Stage 6 step 2a: compare the Mesen flow trace (tools/nes_flow_trace.mjs) with the model (tools/nes_flow_model.py).

    python -I tools/nes_flow_trace_check.py build/flow_scratch/mesen_flow.json

Replays the model on every frame transition of the built ROM's trace. Categories (strict, exit 1 on any mismatch):
  freeze      pending frame, no pick: timer, miles, carry, speed, fuel and the frame counter of the drive path do not move
  pick        pending frame where the pick changed $3D/$A8/$F3/$F4/$37/$38: $F3:$F4 = tab_86E1/tab_87C8[X] and the timer
              = allowance[X] + carry ($A2:$A3), X = $A8 & $0F (model leg_miles_for / leg_timer_load)
  countdown   driving frame, no event: the timer moves as model timer_tick on frame & $1F == 0 (else unchanged)
  tune        driving frame while $5D = 1 (tune / timeout stand-in): the timer does not move
  leg_end     SELECT+A while driving (pending starts): carry $A2:$A3 = $37:$38; $6E-$70 += $F3:$F4 (BCD, model chain);
              $5D = 0; city_from = city_to when $5C = 1.  Read 8 frames after the press (place / MPH take frames)
  default     the same leg ends, the Atari $A6CD (model map_select_dest, A = $07): $5C = 1: picked, $3D, $A8, $3A,
              $F3:$F4, timer = allowance + carry, status, rank 1-11; $5C = 0: no pick, $3D / timer unchanged, status 5
  start       a plain A press on the map with a pick starts the leg ($3D unchanged)
  no_start    A held through the leg end, and A after a timeout: the map stays
Every category must have cases (0 cases = FAIL).
  timer_out   $5C 1 -> 0 on a driving frame: model timer_out ($5C = 0, $5D = 1, $38 = 1), $37 unchanged, status 5
  timeout_in  the timer_out frame started from 0:00 (the trigger)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nes_flow_model as model  # noqa: E402


class Tally:
    def __init__(self, name: str):
        self.name = name
        self.cases = 0
        self.mismatches = 0
        self.notes: list[str] = []

    def add(self, ok: bool, note: str = "") -> None:
        self.cases += 1
        if not ok:
            self.mismatches += 1
            if len(self.notes) < 10:
                self.notes.append(note)


def machine_from(fr: dict, rom: bytes) -> model.Machine:
    m = model.Machine(bytearray(0x10000), rom)
    m.ram[model.TIMER_LO] = fr["t37"]
    m.ram[model.TIMER_HI] = fr["t38"]
    m.ram[model.MILES_TOTAL] = fr["m6E"]
    m.ram[model.MILES_TOTAL + 1] = fr["m6F"]
    m.ram[model.MILES_TOTAL + 2] = fr["m70"]
    m.ram[model.LEG_MILES_HI] = fr["f3"]
    m.ram[model.LEG_MILES_LO] = fr["f4"]
    m.ram[model.CARRY_MIN] = fr["a2"]
    m.ram[model.CARRY_HOURS] = fr["a3"]
    m.ram[model.PLAYER_GAME] = fr["c5C"]
    m.ram[model.TUNE_STEP] = fr["c5D"]
    m.ram[model.CITY_FROM] = fr["c3C"]
    m.ram[model.CITY_TO] = fr["c3D"]
    return m


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    j = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    frames = j["frames"]
    rom = model.load_image()
    cats = {k: Tally(k) for k in ("freeze", "pick", "countdown", "tune", "leg_end", "default", "start", "no_start",
                                  "timer_out", "timeout_in")}
    # the events: leg ends (state before the press -> 8 frames after it), starts, presses that must do nothing
    for i, fr in enumerate(frames):
        ev = fr.get("ev") or ""
        if ev.startswith("leg_end") and not ev.endswith("_after"):
            p, c = frames[i - 1], frames[i + 8]
            f = c["f"]
            m = machine_from(p, rom)
            cy = 0
            m.ram[0x70], cy = model.dec_adc(p["f4"], p["m70"], 0)
            m.ram[0x6F], cy = model.dec_adc(p["f3"], p["m6F"], cy)
            m.ram[0x6E], cy = model.dec_adc(p["m6E"], 0x00, cy)
            want = (m.ram[0x6E], m.ram[0x6F], m.ram[0x70])
            got = (c["m6E"], c["m6F"], c["m70"])
            cat = cats["leg_end"]
            cat.add(not p["pend"] and c["pend"] == 1, f"f{f}: pending {p['pend']} -> {c['pend']}")
            cat.add((c["a2"], c["a3"]) == (p["t37"], p["t38"]), f"f{f}: carry {c['a2']:02X}{c['a3']:02X}")
            cat.add(got == want, f"f{f}: total {got} model {want}")
            cat.add(c["c5D"] == 0, f"f{f}: 5D {c['c5D']}")
            city_want = p["c3D"] if p["c5C"] else p["c3C"]
            cat.add(c["c3C"] == city_want, f"f{f}: city_from {c['c3C']} want {city_want} (5C {p['c5C']})")
            d = model.Machine(bytearray(0x10000), rom)
            d.ram[model.CITY_FROM] = city_want
            d.ram[model.CITY_TO] = p["c3D"]
            d.ram[model.ROUTE_MODE] = 4
            d.ram[model.PLAYER_GAME] = p["c5C"]
            d.ram[model.CARRY_MIN], d.ram[model.CARRY_HOURS] = p["t37"], p["t38"]
            picked = model.map_select_dest(d, 0x07)
            cat = cats["default"]
            cat.add(c["pick"] == (1 if picked else 0), f"f{f}: pick {c['pick']} model {picked}")
            if picked:
                for key, addr in (("c3D", model.CITY_TO), ("a8", 0xA8), ("s3A", 0x3A), ("f3", 0xF3), ("f4", 0xF4),
                                  ("t37", model.TIMER_LO), ("t38", model.TIMER_HI)):
                    cat.add(c[key] == d.ram[addr], f"f{f}: {key} {c[key]:02X} model {d.ram[addr]:02X}")
                cat.add(c["stat"] == model.status_index(d), f"f{f}: status {c['stat']} model {model.status_index(d)}")
                cat.add(1 <= c["place"] <= 11, f"f{f}: rank {c['place']}")
                print(f"leg end f{f}: city_from {city_want}, default $3D {c['c3D']} (model {d.ram[model.CITY_TO]}), "
                      f"timer {c['t38']:02X}:{c['t37']:02X}, carry {c['a3']:02X}:{c['a2']:02X}, rank {c['place']}")
            else:
                cat.add((c["c3D"], c["t37"], c["t38"]) == (p["c3D"], p["t37"], p["t38"]),
                        f"f{f}: no pick but $3D / timer moved")
                cat.add(c["stat"] == 5, f"f{f}: status {c['stat']} want 5")
                print(f"leg end f{f}: $5C = 0, no pick, $3D {c['c3D']}, status {c['stat']}, rank row {c['place']}")
        elif ev.startswith("start") and not ev.endswith("_after"):
            p, c = frames[i - 1], frames[i + 8]
            cats["start"].add(p["pend"] == 1 and p["pick"] == 1 and c["pend"] == 0 and c["c3D"] == p["c3D"],
                              f"f{fr['f']} {ev}: pend {p['pend']} pick {p['pick']} -> pend {c['pend']}")
        elif ev == "a_held":
            for k in range(8, 40):            # from 8 frames on: the leg end itself takes a few frames
                cats["no_start"].add(frames[i + k]["pend"] == 1, f"f{frames[i + k]['f']}: A held started the leg")
        elif ev == "a_after_timeout":
            for k in range(30):
                cats["no_start"].add(frames[i + k]["pend"] == 1, f"f{frames[i + k]['f']}: A after timeout started")
    ticks = 0
    pend_frames = 0
    drive_frames = 0
    for i in range(1, len(frames)):
        p, c = frames[i - 1], frames[i]
        ev = c.get("ev")
        if c["pend"]:
            pend_frames += 1

        if not p["pend"] and c["pend"]:
            continue                      # the leg end itself (checked above)

        if p["pend"] and c["pend"]:
            changed = any(c[k] != p[k] for k in ("c3D", "a8", "f3", "f4", "t37", "t38"))
            if changed:
                x = c["a8"] & 0x0F
                want_miles = model.leg_miles_for(rom, x)
                want_timer = model.leg_timer_load(rom, x, c["a2"], c["a3"])
                cat = cats["pick"]
                cat.add((c["f3"], c["f4"]) == want_miles, f"f{c['f']}: miles {c['f3']:02X}{c['f4']:02X} want {want_miles}")
                cat.add((c["t37"], c["t38"]) == want_timer,
                        f"f{c['f']}: timer {c['t38']:02X}{c['t37']:02X} want {want_timer} X {x}")
            else:
                cat = cats["freeze"]
                for k in ("t37", "t38", "m6E", "m6F", "m70", "a2", "a3", "s5F", "s23", "c5D", "c3C", "c3D", "a8"):
                    cat.add(c[k] == p[k], f"f{c['f']}: frozen {k} {p[k]} -> {c[k]}")
            continue

        if p["pend"] or c["pend"]:
            continue                      # (pending -> driving is only the SELECT+A start; not a flow transition here)

        # driving frames
        drive_frames += 1
        if p["c5C"] and not c["c5C"]:
            m = machine_from(p, rom)
            model.timer_out(m)
            cat = cats["timer_out"]
            cat.add(c["c5C"] == 0 and c["c5D"] == 1 and c["t38"] == m.ram[model.TIMER_HI],
                    f"f{c['f']}: 5C {c['c5C']} 5D {c['c5D']} 38 {c['t38']:02X} want 38 {m.ram[model.TIMER_HI]:02X}")
            cat.add(c["t37"] == p["t37"], f"f{c['f']}: timer lo moved {p['t37']:02X} -> {c['t37']:02X}")
            cat.add(c["st"] == 5, f"f{c['f']}: status {c['st']} want 5")
            cats["timeout_in"].add(p["t37"] == 0 and p["t38"] == 0, f"f{c['f']}: timer before timer_out {p['t38']:02X}{p['t37']:02X}")
            continue
        if ev is not None and ev.startswith("poke"):
            continue                      # a poke frame: the poke is not a flow step
        if p["c5D"] or c["c5D"]:
            cats["tune"].add(c["t37"] == p["t37"] and c["t38"] == p["t38"],
                             f"f{c['f']}: timer moved during tune {p['t38']:02X}{p['t37']:02X} -> {c['t38']:02X}{c['t37']:02X}")
            continue
        if p["c5C"] and c["c5C"]:
            want_t = (p["t37"], p["t38"])
            if (c["f02"] & 0x1F) == 0 and c["f02"] != p["f02"] and want_t != (0, 0):
                m = machine_from(p, rom)
                model.timer_tick(m)
                want_t = (m.ram[model.TIMER_LO], m.ram[model.TIMER_HI])
                ticks += 1
            cats["countdown"].add((c["t37"], c["t38"]) == want_t,
                                  f"f{c['f']}: timer {c['t38']:02X}{c['t37']:02X} want {want_t[1]:02X}{want_t[0]:02X}")

    print(f"frames {len(frames)}: pending {pend_frames}, driving {drive_frames}, countdown ticks checked {ticks}")
    print(f"{'category':<12} {'cases':>6} {'mism':>5}")
    total = 0
    for name, t in cats.items():
        print(f"{name:<12} {t.cases:>6} {t.mismatches:>5}")
        total += t.mismatches
        for n in t.notes:
            print(f"      - {n}")
    print("strict mismatches:", total)
    empty = [name for name, t in cats.items() if not t.cases]
    if empty or not drive_frames or not ticks:
        print(f"FAIL: no cases in {empty}; driving frames {drive_frames}, countdown ticks {ticks}")
        return 1
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
