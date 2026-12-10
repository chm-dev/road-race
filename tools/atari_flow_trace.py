#!/usr/bin/env python3
"""Stage 6 S6-2b live captures (NTSC, own AltirraBridgeServer): tune counter $14/$5D, map scroll byte $070D, race end,
rank (with an ET tie) and a played U.S. Tour with a revisit.

Pokes used (all "reached by poke"): arrival = dist $3A/$39 = 0 while driving; goal = city_to $3D before an arrival;
ET $71-$73 before an arrival; timeout = timer $38:$37 = 0:01; Tour = route $7519 = 4 before START. Everything else is
stick, fire and START.

    python tools/atari_flow_trace.py [--port 6660] [--only route,timeout,tour]

Writes tests/data/atari_flow_s62b.json (checked by tools/nes_flow_model.py check) and RAM dumps to
build/state_trace_scratch/s62b_*_ram.bin.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, run_frames, start_server  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

DUMPS = ROOT / "build" / "state_trace_scratch"
OUT = ROOT / "tests" / "data" / "atari_flow_s62b.json"

# per-frame record: name -> (address, length)
FIELDS = {"f": (0x02, 1), "t14": (0x14, 1), "tune": (0x5D, 1), "player": (0x5C, 1), "mode": (0x3E, 1),
          "from": (0x3C, 1), "to": (0x3D, 1), "goal": (0x36, 1), "rmode": (0x35, 1), "msg": (0x070D, 1),
          "flag": (0x077E, 1), "row": (0xAE, 1), "et": (0x71, 3), "marker": (0xC6, 1), "from_txt": (0x0938, 13),
          "to_txt": (0x0950, 13), "status": (0x0980, 32)}


# the fields in as few reads as possible (each bridge command costs an emulator round trip)
BLOCKS = ((0x00, 0xD0), (0x070D, 0x72), (0x0938, 0x68))


def rec(a: AltirraBridge, extra: str = "") -> dict:
    mem = {}
    for base, size in BLOCKS:
        for i, v in enumerate(bytes(a.peek(base, size))):
            mem[base + i] = v
    out = {}
    for k, (addr, n) in FIELDS.items():
        v = bytes(mem[addr + i] for i in range(n))
        out[k] = v[0] if n == 1 else v.hex()
    if extra:
        out["ev"] = extra
    return out


def boot(a: AltirraBridge, route: int | None = None) -> None:
    a.config("video", "ntsc")
    a.boot(str(DEFAULT_XEX))
    run_frames(a, 400)
    if route is not None:
        a.poke(0x7519, route)
    a.consol(start=True)
    run_frames(a, 5)
    a.consol(start=False)
    run_frames(a, 420)


def fire(a: AltirraBridge) -> None:
    """Fire on the map (press, release): wait until driving."""
    a.joy(0, "centre", fire=True)
    run_frames(a, 10)
    a.joy(0, "centre", fire=False)
    for _ in range(60):
        run_frames(a, 5)
        if not a.peek(0x3E, 1)[0] & 0x80:
            return
    raise SystemExit(f"leg did not start: {rec(a)}")


def per_frame(a: AltirraBridge, n: int, log: list, stop=None) -> int:
    for i in range(n):
        run_frames(a, 1)
        r = rec(a)
        log.append(r)
        if stop is not None and stop(r):
            return i + 1
    return n


def arrive(a: AltirraBridge, log: list, fast: bool = False) -> int:
    """Poke the distance to 0 while driving and run until the map is back (fast: only the last state is recorded)."""
    a.poke(0x3A, 0)
    a.poke(0x39, 0)
    log.append(rec(a, "poke_arrival"))
    if fast:
        for i in range(60):
            run_frames(a, 10)
            if a.peek(0x3E, 1)[0] & 0x80:
                run_frames(a, 4)
                log.append(rec(a))
                return 10 * (i + 1)
        raise SystemExit("no arrival")
    return per_frame(a, 500, log, lambda r: r["mode"] & 0x80 and r["tune"] == 0)


def settle(a: AltirraBridge) -> int:
    """After a leg end the game is busy in avg_mph (repeated BCD subtraction: 336 frames for 834 miles in 0:01) before
    the default pick; wait for the first map frame ($C9 leaves 0). Returns the frames waited."""
    run_frames(a, 3)                              # sub_8000 ($C9 = 0) runs right after the mode switch
    for i in range(2000):
        if a.peek(0xC9, 1)[0]:
            run_frames(a, 2)
            return i + 3
        run_frames(a, 1)
    raise SystemExit("map frame never ran")


def dump(a: AltirraBridge, name: str) -> None:
    DUMPS.mkdir(parents=True, exist_ok=True)
    (DUMPS / f"s62b_{name}_ram.bin").write_bytes(bytes(a.memdump(0, 0xC000)))
    a.screenshot(path=str(DUMPS / f"s62b_{name}.png"))


def et_bytes(a: AltirraBridge, route: int, row: int) -> list[int]:
    return list(bytes(a.peek(0x7C00 + 0x100 * (route - 1) + 25 * row + 22, 3)))


def run_route(a: AltirraBridge, tie_row: int | None) -> dict:
    """Route 1: two plain arrivals (tune phase of the first and of the second tune), then an arrival at the goal."""
    boot(a)
    res: dict = {"newgame": rec(a), "map0": [], "tune1": [], "tune2": [], "tune3": [], "after": []}
    per_frame(a, 200, res["map0"])
    fire(a)
    run_frames(a, 40)
    res["tune1_frames"] = arrive(a, res["tune1"])
    res["stall1"] = settle(a)
    run_frames(a, 20)
    fire(a)
    run_frames(a, 40)
    res["tune2_frames"] = arrive(a, res["tune2"])
    res["stall2"] = settle(a)
    run_frames(a, 20)
    fire(a)
    run_frames(a, 40)
    # the goal: city_to = New York ($0B) and the ET, poked while driving
    a.poke(0x3D, 0x0B)
    if tie_row is not None:
        et = et_bytes(a, 1, tie_row)
    else:
        et = [0x09, 0x00, 0x00]
    for i, v in enumerate(et):
        a.poke(0x71 + i, v)
    res["et_poked"] = et
    res["records_et"] = [et_bytes(a, 1, r) for r in range(10)]
    res["tune3_frames"] = arrive(a, res["tune3"])
    res["after_frames"] = per_frame(a, 1500, res["after"], lambda r: r["flag"] & 0x80)
    run_frames(a, 5)
    res["standings"] = rec(a)
    dump(a, "goal_standings" if tie_row is None else "tie_standings")
    return res


def run_timeout(a: AltirraBridge) -> dict:
    boot(a)
    fire(a)
    run_frames(a, 40)
    res: dict = {"tune": [], "after": []}
    a.poke(0x37, 0x01)
    a.poke(0x38, 0x00)
    per_frame(a, 700, res["tune"], lambda r: r["mode"] & 0x80 and r["tune"] == 0)
    per_frame(a, 1500, res["after"], lambda r: r["flag"] & 0x80)
    run_frames(a, 5)
    res["standings"] = rec(a)
    return res


STICK = {1: "up", 2: "down", 4: "left", 8: "right", 5: "upleft", 9: "upright", 6: "downleft", 10: "downright"}


def legs_from(a: AltirraBridge) -> dict:
    """city -> list of (stick name, destination) from city_leg_row, the $8600 rows and map_stick_dirs."""
    dirs = bytes(a.peek(0x910E, 8))
    row = bytes(a.peek(0x86C8, 25))
    out = {}
    for c in range(25):
        out[c] = []
        for y in range(8):
            pressed = (~dirs[y]) & 0x0F
            d = a.peek(0x8600 + row[c] + y, 1)[0] & 0x1F
            if pressed in STICK and d < 25:
                out[c].append((STICK[pressed], d))
    return out


def path_to_unvisited(graph: dict, start: int, visited: set) -> list:
    q = deque([(start, [])])
    seen = {start}
    while q:
        c, p = q.popleft()
        for s, d in graph[c]:
            if d in seen:
                continue
            seen.add(d)
            np_ = p + [(s, d)]
            if d not in visited:
                return np_
            q.append((d, np_))
    raise SystemExit(f"no path from {start}")


def pick(a: AltirraBridge, stick: str, dest: int) -> None:
    a.joy(0, stick)
    for _ in range(12):
        run_frames(a, 4)
        if a.peek(0x3D, 1)[0] == dest:
            break
    a.joy(0, "centre")
    run_frames(a, 10)
    got = a.peek(0x3D, 1)[0]
    if got != dest:
        raise SystemExit(f"pick {stick}: city_to {got} wanted {dest}")


def run_tour(a: AltirraBridge) -> dict:
    boot(a, route=4)
    res: dict = {"newgame": rec(a), "legs": [], "after": []}
    graph = legs_from(a)
    res["graph"] = {str(c): [d for _, d in v] for c, v in graph.items()}
    visited = {a.peek(0x3C, 1)[0]}
    prev = None
    n = 0
    plan: list = []
    while a.peek(0x5C, 1)[0] and n < 80:
        here = a.peek(0x3C, 1)[0]
        back = [(s, d) for s, d in graph[here] if d == prev]
        if n == 2 and back:                       # a deliberate revisit: drive back where we came from
            step = back[0]
        else:
            plan = path_to_unvisited(graph, here, visited)
            step = plan[0]
        pick(a, step[0], step[1])
        before = rec(a)
        fire(a)
        run_frames(a, 30)
        log: list = []
        arrive(a, log, fast=True)
        if a.peek(0x5C, 1)[0]:
            settle(a)
        else:                                     # game over: wait for race_end_check (after avg_mph)
            for _ in range(2000):
                if a.peek(0x0980, 1)[0] == 0x32:
                    break
                run_frames(a, 1)
        end = rec(a)
        revisit = step[1] in visited
        visited.add(step[1])
        res["legs"].append({"from": here, "to": step[1], "revisit": revisit, "goal_before": before["goal"], "end": end,
                            "t14_at_arrival": log[0]["t14"]})
        print(f"tour leg {n + 1:2d}: {here:2d} -> {step[1]:2d} {'revisit' if revisit else '       '} "
              f"goal $36 {end['goal']} player {end['player']}", flush=True)
        prev = here
        n += 1
    res["visited_count"] = len(visited)
    dump(a, "tour_end_map")
    per_frame(a, 1500, res["after"], lambda r: r["flag"] & 0x80)
    run_frames(a, 5)
    res["standings"] = rec(a)
    dump(a, "tour_standings")
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=6660)
    ap.add_argument("--only", default="route,over,timeout,tour")
    args = ap.parse_args()
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    runs = {"route": lambda a: run_route(a, 1), "over": lambda a: run_route(a, None), "timeout": run_timeout,
            "tour": run_tour}
    for name in args.only.split(","):
        proc, token = start_server(args.port, ROOT / "build" / f"altirra_flow_{args.port}")
        try:
            a = AltirraBridge.from_token_file(token)
            data[name] = runs[name](a)
            a.quit()
        finally:
            if proc.poll() is None:
                proc.kill()
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
        print(f"{name}: done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
