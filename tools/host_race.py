#!/usr/bin/env python3
"""Stage 6 S6-2b host check: the BUILT ROM's bank-5 flow code (src/nes/race.s, map.s, flow.s) run in the host 6502
interpreter of tools/atari_traffic_model.py against tools/nes_flow_model.py and the live Altirra captures
(tests/data/atari_flow_s62b.json).

  tune      race_tune for every $14 x $5D x player/demo                        (model tune_step)
  newgame   new game + default pick for routes 1-4 over random RAM             (model new_game, map_select_dest)
  raceend   race_end over every city_from x goal x route                       (model race_end_check, from_city)
  scroll    race_map_frame: $070D and the standings wait                       (model map_scroll)
  rank      race_map_frame at the threshold: row for tie / below / above every record, random ETs (standings_rank)
  captures  the live Tour (every leg, the revisit, the finish) and the route finish replayed through the built code

    python -I tools/host_race.py [--rom roms/road_race.nes]
Exit 1 on any mismatch.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nes_flow_model as fm                          # noqa: E402
from host_speed import NesCpu, noi                   # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / "tests" / "data" / "atari_flow_s62b.json"
SENT = 0x07F0
LEG_FLAG = 0x07E0                                    # set by the map_leg_end stub

# Atari zero page byte -> NES symbol
ZP = {0x5F: "g_5F", 0x60: "g_60", 0x61: "g_61", 0x69: "g_69", 0x6A: "g_6A", 0x6B: "g_6B", 0x6C: "g_6C", 0x6D: "g_6D",
      0x6E: "g_6E", 0x6F: "g_6F", 0x70: "g_70", 0x71: "g_71", 0x72: "g_72", 0x73: "g_73", 0x1B: "g_1B", 0x1A: "g_1A",
      0x19: "g_19", 0x20: "g_20", 0x34: "g_34", 0xA2: "g_A2", 0xA3: "g_A3", 0x15: "g_15", 0x16: "g_16", 0x17: "g_17",
      0x1F: "g_1F", 0x2C: "g_2C", 0x24: "g_24", 0x29: "g_29", 0x5D: "g_5D", 0xC9: "g_C9", 0x1C: "g_1C", 0x75: "g_75",
      0x5A: "g_5A", 0x76: "g_76", 0x23: "g_23", 0x5C: "g_5C", 0x35: "g_35", 0x36: "g_goal", 0x3C: "g_3C",
      0x3D: "g_3D", 0x37: "g_37", 0x38: "g_38", 0x39: "g_39", 0x3A: "g_3A", 0xF3: "g_F3", 0xF4: "g_F4",
      0xA8: "g_A8", 0x32: "g_32"}
ZP.update({0x62 + i: f"g_{0x62 + i:02X}" for i in range(7)})


class Nes:
    def __init__(self, rom_path: Path):
        rom = rom_path.read_bytes()
        nb = rom[4]
        prg = rom[16:16 + nb * 0x4000]
        self.base = bytearray(0x10000)
        self.base[0x8000:0xC000] = prg[5 * 0x4000:6 * 0x4000]
        self.base[0xC000:] = prg[(nb - 1) * 0x4000:]
        self.sym = {k: v & 0xFFFF for k, v in noi(rom_path.with_suffix(".noi")).items()}
        # _b6_call (bank 6 text build) is not run here; map_leg_end is replaced only for the tune test
        self.base[self.sym["_b6_call"]] = 0x60
        self.mem = bytearray(self.base)

    def reset(self) -> None:
        self.mem = bytearray(self.base)

    def s(self, name: str) -> int:
        return self.mem[self.sym[name]]

    def w(self, name: str, v: int) -> None:
        self.mem[self.sym[name]] = v & 0xFF

    def call(self, entry: str, mode: int | None = None) -> None:
        if mode is not None:
            self.w("_map_mode", mode)
        cpu = NesCpu(self.mem)
        cpu.sp = 0xFD
        r = SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        cpu.run(self.sym[entry], {SENT}, limit=400000)

    def visited(self) -> set:
        a = self.sym["g_visit"]
        return {c for c in range(25) if self.mem[a + c // 8] & (1 << (c & 7))}


class Tally:
    def __init__(self, name: str):
        self.name, self.cases, self.bad, self.notes = name, 0, 0, []

    def add(self, ok: bool, note="") -> None:
        self.cases += 1
        if not ok:
            self.bad += 1
            if len(self.notes) < 8:
                self.notes.append(note() if callable(note) else note)


def check_tune(n: Nes, rom: bytes) -> Tally:
    t = Tally("tune: race_tune == model tune_step ($14 x $5D x player/demo), leg end on the last step")
    n.reset()
    stub = n.sym["map_leg_end"]
    n.mem[stub:stub + 4] = bytes([0xEE, LEG_FLAG & 0xFF, LEG_FLAG >> 8, 0x60])     # inc LEG_FLAG / rts
    m = fm.Machine(bytes(0xC000), rom)
    for player in (0xFF, 0x00):
        for step in range(1, 0x60 if player else 0x22):
            for d in range(256):
                m.ram[0x14], m.ram[0x5D], m.ram[0x5C] = d, step, player
                over = fm.tune_step(m)
                n.w("g_14", d)
                n.w("g_5D", step)
                n.w("g_5C", player)
                n.mem[LEG_FLAG] = 0
                n.call("race_tune")
                got = (n.s("g_14"), n.s("g_5D"), n.mem[LEG_FLAG])
                want = (m.ram[0x14], m.ram[0x5D], int(over))
                t.add(got == want, lambda: f"player {player} $14 {d} step {step}: {got} != {want}")
    return t


def model_new_game(rom: bytes, ram: bytes, route: int) -> fm.Machine:
    m = fm.Machine(ram, rom)
    fm.new_game(m, route)
    fm.map_select_dest(m, 0x07)
    fm.race_end_check(m)
    return m


def check_newgame(n: Nes, rom: bytes) -> list:
    t = Tally("new game + default pick: state bytes == model (routes 1-4, random RAM)")
    tv = Tally("new game: visited mask == the model's marked cities; start city counted on the Tour")
    rnd = random.Random(1)
    for k in range(400):
        route = 1 + k % 4
        hour = rnd.randrange(16)
        image = bytearray(rom)
        for a in range(0x100):
            image[a] = rnd.randrange(256)
        image[0x79] = hour
        m = model_new_game(rom, bytes(image), route)
        n.reset()
        for a in range(0x300, 0x600):
            n.mem[a] = rnd.randrange(256)
        for a, sym in ZP.items():
            n.w(sym, image[a])
        n.w("g_79", hour)
        n.w("g_route", route)
        n.call("_map_entry", 8)
        diff = {f"{a:02X}": (n.s(sym), m.ram[a]) for a, sym in ZP.items()
                if a not in (0x37,) and n.s(sym) != m.ram[a]}
        diff.update({"37": (n.s("g_37"), m.ram[0x37])} if n.s("g_37") != m.ram[0x37] else {})
        extra = {"msg": (n.s("g_msg"), m.ram[0x070D]), "status": (n.s("g_status"), fm.status_index(m)),
                 "from": (n.s("g_dfrom"), fm.from_city(m)), "to": (n.s("g_dto"), m.ram[0x3D]),
                 "screen": (n.s("g_screen"), 0), "pick": (n.s("g_map_pick"), 1)}
        diff.update({k2: v for k2, v in extra.items() if v[0] != v[1]})
        t.add(not diff, lambda: f"route {route}: (nes, model) {diff}")
        tv.add(n.visited() == fm.visited_cities(m) and (route != 4 or m.ram[0x36] == 0x1B),
               lambda: f"route {route}: {n.visited()} != {fm.visited_cities(m)}")
    return [t, tv]


def check_raceend(n: Nes, rom: bytes) -> Tally:
    t = Tally("race_end: $5C / status / FROM / TO == model (every city_from x goal, routes 1-4)")
    for route in (1, 2, 3, 4):
        # $36 tops out at $33 (26 + 25 cities): sub_8000's >= $34 FROM rule is unreachable and not ported
        goals = range(0x1B, 0x34) if route == 4 else range(25)
        for goal in goals:
            for city in range(25):
                m = fm.Machine(rom, rom)
                m.ram[0x35] = 0 if route == 4 else 4
                m.ram[0x36], m.ram[0x3C], m.ram[0x3D] = goal, city, (city + 3) % 25
                m.ram[0x5C], m.ram[0xB2], m.ram[0xCC], m.ram[fm.ROUTE] = 0xFF, 0x88, 0x0E, route
                frm = fm.from_city(m)
                out = fm.race_end_check(m)
                to = out["x"] if out["game_over"] else m.ram[0x3D]
                n.reset()
                for name, v in (("g_35", m.ram[0x35]), ("g_goal", goal), ("g_3C", city), ("g_3D", (city + 3) % 25),
                                ("g_5C", 0xFF), ("g_route", route), ("g_status", 0)):
                    n.w(name, v)
                n.call("race_end")
                got = (n.s("g_5C"), n.s("g_status") == 6, n.s("g_dfrom"), n.s("g_dto"))
                want = (m.ram[0x5C], out["game_over"], frm, to)
                t.add(got == want and fm.city_text(m, to) == out["to_text"],
                      lambda: f"route {route} goal {goal} from {city}: {got} != {want}")
    return t


def check_scroll(n: Nes, rom: bytes) -> Tally:
    t = Tally("scroll: $070D == model over 3,000 map frames; standings due exactly when >= $7A (status 6)")
    n.reset()
    m = fm.Machine(rom, rom)
    m.ram[0x070D] = 0x5D
    for name, v in (("g_msg", 0x5D), ("g_5C", 0), ("g_status", 6), ("g_route", 1), ("g_screen", 0)):
        n.w(name, v)
    due_at = None
    for f in range(3000):
        m.ram[0x02] = f & 0xFF
        fm.map_scroll(m)
        n.w("g_02", f)
        n.call("race_map_frame")
        if due_at is None and m.ram[0x070D] >= fm.MSG_WAIT:
            due_at = f
        t.add(n.s("g_msg") == m.ram[0x070D] and n.s("g_screen") == (due_at is not None),
              lambda: f"frame {f}: msg {n.s('g_msg'):02X}/{m.ram[0x070D]:02X} screen {n.s('g_screen')} due {due_at}")
    n.reset()                                        # a player game never goes to the standings
    n.w("g_5C", 0xFF)
    n.w("g_msg", 0xD0)
    n.w("g_status", 6)
    n.w("g_02", 1)
    n.call("race_map_frame")
    t.add(n.s("g_screen") == 0, "player game got standings")
    return t


def bcd3(v: int) -> tuple:
    return (fm.bcd_byte(v // 10000), fm.bcd_byte(v // 100 % 100), fm.bcd_byte(v % 100))


def check_rank(n: Nes, rom: bytes) -> list:
    t = Tally("rank: row == model standings_rank (default records: tie / -1 / +1 of every row, random ETs)")
    tr = Tally("rank: NES record ET bytes (map_rec) == image record bytes 22-24")
    rnd = random.Random(2)
    for route in (1, 2, 3, 4):
        page = fm.standings_page(route)
        base = n.sym["map_rec"] + 60 * (route - 1)
        ets = []
        for row in range(10):
            rec = tuple(rom[page + 25 * row + 22:page + 25 * row + 25])
            n.reset()
            tr.add(tuple(n.mem[base + 6 * row + 3:base + 6 * row + 6]) == rec, f"route {route} row {row}")
            v = fm.bcd(rec[0]) * 10000 + fm.bcd(rec[1]) * 100 + fm.bcd(rec[2])
            ets += [rec, bcd3(max(v - 1, 0)), bcd3(v + 1)]
        ets += [bcd3(rnd.randrange(100000)) for _ in range(300)] + [(0, 0, 0), (9, 0x99, 0x59)]
        for et in ets:
            m = fm.Machine(rom, rom)
            want = fm.standings_rank(m, route, et)
            for status, row in ((6, want), (5, 10)):
                n.reset()
                for name, v in (("g_msg", 0x7A), ("g_5C", 0), ("g_status", status), ("g_route", route),
                                ("g_screen", 0), ("g_02", 1), ("g_71", et[0]), ("g_72", et[1]), ("g_73", et[2])):
                    n.w(name, v)
                n.call("race_map_frame")
                got = (n.s("g_AE"), n.s("g_screen"))
                t.add(got == (row, 1), lambda: f"route {route} status {status} ET {et}: {got} != {row}")
    return [t, tr]


def check_captures(n: Nes, rom: bytes, data: dict) -> list:
    out = []
    # ---- the played Tour: pick with the stick, leg end, per leg
    t = Tally("captures/Tour: every leg through the built code: city_from, $36, visited, $5C, FROM, TO")
    tour = data["tour"]
    graph = {int(k): v for k, v in tour["graph"].items()}
    dirs = rom[fm.STICK_DIRS:fm.STICK_DIRS + 8]
    n.reset()
    n.w("g_route", 4)
    n.call("_map_entry", 8)
    visited = {0}
    t.add((n.s("g_3C"), n.s("g_goal"), n.s("g_35")) ==
          (tour["newgame"]["from"], tour["newgame"]["goal"], tour["newgame"]["rmode"]), "new game")
    for i, leg in enumerate(tour["legs"]):
        end = leg["end"]
        row = rom[fm.CITY_LEG_ROW + leg["from"]]
        y = next(y for y in range(8) if rom[0x8600 + row + y] & 0x1F == leg["to"] and dirs[y] != 0x0F)
        n.w("g_C9", 0)
        n.w("_rd_porta", 0xF0 | dirs[y])
        n.w("_rd_pad", 0)
        n.w("_tx_dirty", 0)
        n.call("_map_entry", 2)                       # map frame: the stick pick
        picked = n.s("g_3D")
        n.w("g_map_pend", 0)
        n.call("_map_entry", 1)                       # leg end
        visited.add(leg["to"])
        got = (picked, n.s("g_3C"), n.s("g_goal"), n.s("g_5C"), fm.city_text(fm.Machine(rom, rom), n.s("g_dfrom")).hex(),
               fm.city_text(fm.Machine(rom, rom), n.s("g_dto")).hex())
        want = (leg["to"], end["from"], end["goal"], end["player"], end["from_txt"], end["to_txt"])
        t.add(got == want and n.visited() == visited, lambda: f"leg {i + 1} {leg['from']}->{leg['to']}: {got} != {want}")
    t.add(n.s("g_5C") == 0 and n.s("g_status") == 6 and n.s("g_goal") == 0x33 and len(visited) == 25, "finish")
    out.append(t)
    revisits = sum(1 for leg in tour["legs"] if leg["revisit"])
    print(f"    Tour capture: {len(tour['legs'])} legs, {revisits} revisits, {len(visited)} cities")
    # ---- final standings rows seen live
    t = Tally("captures: standings row of the built code vs the live $AE (goal tie, outside, timeout, Tour)")
    for name, route in (("route", 1), ("over", 1), ("timeout", 1), ("tour", 4)):
        run = data[name]
        stand = run["standings"]
        et = bytes.fromhex(stand["et"])
        status = bytes.fromhex(stand["status"])
        n.reset()
        for sym, v in (("g_msg", 0x5D), ("g_5C", 0), ("g_status", 6 if status[0] == 0x32 else 5), ("g_route", route),
                       ("g_screen", 0), ("g_71", et[0]), ("g_72", et[1]), ("g_73", et[2])):
            n.w(sym, v)
        for f in range(1, 400):                       # the wait itself is checked by "scroll"
            n.w("g_02", f)
            n.call("race_map_frame")
            if n.s("g_screen"):
                break
        t.add(n.s("g_screen") == 1 and n.s("g_AE") == stand["row"],
              lambda: f"{name}: row {n.s('g_AE')} live {stand['row']} screen {n.s('g_screen')}")
    out.append(t)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", type=Path, default=ROOT / "roms" / "road_race.nes")
    args = ap.parse_args()
    rom = fm.load_image()
    n = Nes(args.rom)
    results = [check_tune(n, rom)] + check_newgame(n, rom) + [check_raceend(n, rom), check_scroll(n, rom)]
    results += check_rank(n, rom)
    if CAPTURE.exists():
        results += check_captures(n, rom, json.loads(CAPTURE.read_text(encoding="utf-8")))
    else:
        print("NOTE: no capture file, capture checks skipped")
    bad = 0
    for t in results:
        print(f"{'PASS' if not t.bad else 'FAIL'} {t.cases:>7} {t.bad:>5}  {t.name}")
        for note in t.notes:
            print(f"      - {note}")
        bad += t.bad
    print(f"host_race: {'PASS' if not bad else f'FAIL ({bad})'}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
