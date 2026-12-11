#!/usr/bin/env python3
"""Stage 5 step 5 part 2 host check: the NES pump asm (src/nes/pump.s, PRG bank 5 of the BUILT ROM, run in the host
6502 interpreter of tools/atari_traffic_model.py) against the Python model tools/atari_pump_model.py, byte for byte.

  mode 0  _pump_run with _pump_mode = 0 (pump_tick): pump_fill, against pump_fill.  (The VBI beep count moved to
          snd.s in Stage 7: checked by tools/host_sound.py.)
  mode 1  _pump_run with _pump_mode = 1 (pump_entry): against pump_entry (the station test and the entry effect).

Compared after each call: $20 $23 $1B $19 $1A $03 ($_pump_beep) $1F $17 $5F (the entry zeroes speed). Random
differential (seeded), biased to the rule edges: fuel $28/$29/$2A, beep $00/$01/$7F/$80/$81/$FF, overrev $80/$00/$40,
speed $14/$15/$16, side bit7, sub_8463 borderline (|diff| $48/$49/$4A, borrow), skid, station $21 = 2, approach 0.
Coverage: every branch of both routines must have been taken at least once (exit 1 otherwise).

Bank 5 is mapped by the host (the trampoline _pump_call is not run: its bank switch cannot be modelled here; the
Mesen trace checks it). Symbols: roms/road_race.noi (bank 5 addresses are bank * $10000 + CPU address).

    python -I tools/host_pump.py [--fuzz N] [--seed S] [--rom roms/road_race.nes]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_pump_model as pm                        # noqa: E402
from atari_traffic_model import Cpu                  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SENT = 0x07F0                                        # return sentinel (test mailbox page: never code)
PUMP_BANK = 5

# asm variable -> model key
STATE = {"20": "g_20", "23": "g_23", "1B": "g_1B", "19": "g_19", "1A": "g_1A", "1F": "g_1F", "17": "g_17",
         "5F": "g_5F"}
INPUT = {"69": "g_69", "21": "g_21", "2E": "g_2E", "25": "g_25", "3F": "g_3F", "26": "g_26", "7B": None,
         "02": "g_02"}
BEEP = "_pump_beep"
MODE = "_pump_mode"


def noi(path: Path) -> dict[str, int]:
    out = {}
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) == 3 and p[0] == "DEF":
            out[p[1]] = int(p[2], 16)
    return out


def cpu_addr(sym_val: int) -> int:
    """Linker address -> CPU address for the host map (bank 5 sits at $8000 while the pump runs)."""
    if sym_val >= 0x10000:
        bank, a = divmod(sym_val, 0x10000)
        if bank != PUMP_BANK or not (0x8000 <= a < 0xC000):
            raise SystemExit(f"symbol ${sym_val:05X} is not in bank {PUMP_BANK}")
        return a
    return sym_val


class Pump:
    def __init__(self, rom_path: Path):
        rom = rom_path.read_bytes()
        nb = rom[4]
        prg = rom[16:16 + nb * 0x4000]
        base = bytearray(0x10000)
        base[0xC000:0x10000] = prg[(nb - 1) * 0x4000:nb * 0x4000]     # fixed bank (trampolines, RAM vars)
        base[0x8000:0xC000] = prg[0:0x4000]
        self.bank5 = bytes(prg[PUMP_BANK * 0x4000:(PUMP_BANK + 1) * 0x4000])
        self.base = base
        self.sym = noi(rom_path.with_suffix(".noi"))
        for s in ("_pump_run", "_pump_mode", BEEP, "g_20", "g_23", "g_1B", "g_19", "g_1A", "g_1F", "g_17", "g_5F",
                  "g_69", "g_21", "g_2E", "g_25", "g_3F", "g_26", "g_02"):
            if s not in self.sym:
                raise SystemExit(f"{s} missing from the .noi (build first)")
        self.entry = self.sym["_pump_call"]                             # the trampoline (A = mode), as the ROM calls it
        self.mem = bytearray(self.base)
        self.mem[0x8000:0xC000] = self.bank5                            # the pump runs with bank 5 mapped at $8000

    def run(self, st: dict, inp: dict, mode: int) -> tuple[dict, int]:
        m = self.mem
        m[self.sym[MODE]] = mode
        for k, s in STATE.items():
            m[self.sym[s]] = st[k]
        m[self.sym[BEEP]] = st["03"]
        for k, s in INPUT.items():
            if s is not None and k != "02":
                m[self.sym[s]] = inp[k]
        m[self.sym["g_02"]] = inp["02"]
        m[0x7B] = inp["7B"]                                             # obj_side_tbd (*0x7B in the asm)
        cpu = Cpu(m)
        cpu.sp = 0xFD
        cpu.a = mode                                                    # the trampoline stores A into _pump_mode
        r = SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        cpu.run(self.entry, {SENT}, limit=20000)
        out = {k: m[self.sym[s]] for k, s in STATE.items()}
        out["03"] = m[self.sym[BEEP]]
        out["5F_in"] = m[self.sym["g_5F"]]
        return out, cpu.cycles


def rnd_state(rng: random.Random) -> tuple[dict, dict]:
    def pick(choices, default):
        return rng.choice(choices) if rng.random() < 0.6 else default
    st = {
        "20": rng.choice([0x00, 0x01, 0x20, 0x21, 0x40, 0x41, 0x60, 0x61, 0x80, 0xA1, 0xC1, 0xFF, rng.randrange(256)]),
        "23": pick([0x00, 0x01, 0x27, 0x28, 0x29, 0x2A, 0xFF], rng.randrange(256)),
        "1B": pick([0x00, 0x40, 0x80, 0xC0], rng.randrange(256)),
        "19": pick([0x00, 0x40, 0x80, 0x85, 0xFF], rng.randrange(256)),
        "1A": rng.randrange(256),
        "03": pick([0x00, 0x01, 0x7F, 0x80, 0x81, 0xFF], rng.randrange(256)),
        "1F": rng.randrange(4),
        "17": rng.randrange(256),
        "5F": pick([0x00, 0x14, 0x15, 0x16, 0x20], rng.randrange(256)),
    }
    spread = pick([0x48, 0x49, 0x4A, 0x00, 0x7F], rng.randrange(256))
    f3 = rng.randrange(256)
    f26 = (f3 - spread) & 0xFF if rng.random() < 0.7 else rng.randrange(256)
    inp = {
        "69": pick([0x00], rng.randrange(256)),
        "21": pick([0x02], rng.randrange(256)),
        "2E": pick([0x00], rng.randrange(256)),
        "25": pick([0x80, 0xFF], rng.randrange(256)),
        "3F": f3,
        "26": f26,
        "7B": pick([0x80, 0x00], rng.randrange(256)),
        "02": rng.randrange(256),
    }
    return st, inp


def model_step(st: dict, inp: dict, mode: int) -> tuple[dict, dict, str]:
    """Model of the asm call. Returns (state after, input after (the entry zeroes speed), tag)."""
    s = dict(st)
    i = {"spd": inp["5F_in"] if "5F_in" in inp else inp.get("5F", 0), "69": inp["69"], "21": inp["21"],
         "2E": inp["2E"], "25": inp["25"], "3F": inp["3F"], "26": inp["26"], "7B": inp["7B"]}
    s["17"] = st["17"]
    s["1F"] = st["1F"]
    s["5F"] = st["5F"]
    tag = ""
    if mode == 0:
        before = s["23"]
        pm.pump_fill(s, inp["02"])
        blocked = bool(st["20"] & 0x40) and not inp["02"] & 7 and bool(s["03"] & 0x7F)
        tag = "fill_tick" if (s["23"] != before) else ("beep_running" if blocked else "fill_idle")
        if s["23"] != before and s["23"] >= pm.FUEL_END:
            tag = "fill_end"
        if (st["19"] & 0x80) and (inp["02"] & 7) == 0 and (st["20"] & 0x40):
            tag = "repair"
    else:
        ok = pm.pump_entry(s, i)
        s["5F"] = i["spd"]
        tag = "entry" if ok else "entry_no"
        if not ok:
            if i["69"] != 0:
                tag = "entry_no_skid"
            elif s["20"] & 0x20:
                tag = "entry_no_bit5"
            elif inp["21"] != 2:
                tag = "entry_no_21"
            elif inp["2E"] != 0:
                tag = "entry_no_2E"
            elif i["spd"] >= pm.ENTRY_SPEED:
                tag = "entry_no_speed"
            elif not (inp["25"] & 0x80):
                tag = "entry_no_25"
            else:
                tag = "entry_no_side_or_range"
    return s, i, tag


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuzz", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--rom", default=str(ROOT / "roms" / "road_race.nes"))
    args = ap.parse_args(argv)
    p = Pump(Path(args.rom))
    rng = random.Random(args.seed)
    mism = []
    tags = Counter()
    worst = {0: 0, 1: 0}
    worst_tag: dict = {}
    for n in range(args.fuzz):
        st, inp = rnd_state(rng)
        mode = rng.randrange(2)
        inp_asm = dict(inp)
        inp_asm["5F_in"] = st["5F"]
        ms, mi, tag = model_step(st, dict(inp, **{"5F": st["5F"]}, **{"5F_in": st["5F"]}), mode)
        got, cyc = p.run(st, dict(inp, **{"5F": st["5F"]}), mode)
        worst[mode] = max(worst[mode], cyc)
        worst_tag[(mode, tag)] = max(worst_tag.get((mode, tag), 0), cyc)
        tags[(mode, tag)] += 1
        exp = {"20": ms["20"], "23": ms["23"], "1B": ms["1B"], "19": ms["19"], "1A": ms["1A"], "03": ms["03"],
               "1F": ms["1F"], "17": ms["17"], "5F": ms["5F"]}
        got5 = {k: got[k] for k in exp if k != "5F"}
        got5["5F"] = got["5F_in"]
        if {k: got5[k] for k in exp} != exp:
            if len(mism) < 10:
                mism.append({"n": n, "mode": mode, "tag": tag, "in": {k: st[k] for k in STATE} | {"03": st["03"]},
                             "inp": {k: inp[k] for k in inp}, "exp": exp, "got": {k: got5[k] for k in exp}})
    need = [(0, "fill_tick"), (0, "fill_end"), (0, "repair"), (0, "beep_running"), (0, "fill_idle"),
            (1, "entry"), (1, "entry_no_skid"), (1, "entry_no_bit5"), (1, "entry_no_21"), (1, "entry_no_2E"),
            (1, "entry_no_speed"), (1, "entry_no_25"), (1, "entry_no_side_or_range")]
    uncovered = [f"mode {m} {t}" for m, t in need if tags[(m, t)] == 0]
    print(f"HOST PUMP  rom {Path(args.rom).name}  bank 5 at $8000  fuzz {args.fuzz} seed {args.seed}")
    print(f"  asm vs model mismatches: {len(mism)} (of {args.fuzz} calls)")
    for m in mism[:5]:
        print("   MISMATCH", json.dumps(m))
    print("  coverage (mode, tag): " + ", ".join(f"{m}:{t}={c}" for (m, t), c in sorted(tags.items())))
    print(f"  worst cycles, _pump_call = trampoline + routine (host count): mode 0 = {worst[0]}, mode 1 = {worst[1]}")
    print("  worst per tag: " + ", ".join(f"{m}:{t}={c}" for (m, t), c in sorted(worst_tag.items())))
    print(f"  uncovered: {uncovered if uncovered else 'none'}")
    ok = not mism and not uncovered
    print("HOST PUMP", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
