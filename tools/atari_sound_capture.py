#!/usr/bin/env python3
"""Stage 7: per-frame sound captures in real play (Altirra NTSC), with the game state the sound code reads.

Every frame is stopped at the sound code itself (breakpoints), so state and registers belong together:
    main  $A603  driving frame: state (and the X register) that tune_play / drive_frame start from
    map   $B7DA  map_frame: state
    vbi   $BDA7  VBI before its ch4 write: state + POKEY after the main loop's writes
    end   $BF75  VBI after the sound and message code: POKEY (final for the frame), message LMS
                 ($BDF8 instead on the standings screen, where the VBI exits there)

    python -I tools/atari_sound_capture.py SCENARIO [SCENARIO ...] [--port 6761]
Writes tests/data/re_snd_<scenario>.json. "By poke" values are listed per frame under "pokes".
Run one at a time (one Altirra).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, FRAME_CYCLES, ROOT, start_server  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

ZP = [0x02, 0x03, 0x04, 0x0F, 0x10, 0x11, 0x12, 0x14, 0x15, 0x16, 0x17, 0x19, 0x1A, 0x1B, 0x1C, 0x1F, 0x20,
      0x23, 0x25, 0x26, 0x2A, 0x2F, 0x30, 0x32, 0x34, 0x37, 0x38, 0x39, 0x3A, 0x3E, 0x3F, 0x4B, 0x5C, 0x5D,
      0x5F, 0x60, 0x62, 0x63, 0x69, 0x76, 0x77, 0x78, 0xAC, 0xCA, 0xC2]
EXT = [0x077E, 0xBDB6, 0xBEE4]
PCS = {0xA603: "main", 0xB7DA: "map", 0xBDA7: "vbi", 0xBDF8: "vend", 0xBF75: "end", 0x7A5B: "sil", 0xA015: "reset"}
SHIFT_AT = {0: 0x0E, 1: 0x1E, 2: 0x3E}
SETUP_DRIVE = "wait:400,start:5,wait:420,fire:5,wait:240"
TABLES = {"13C3": (0x13C3, 0x60), "88DC": (0x88DC, 0x60), "899C": (0x899C, 0x60), "893C": (0x893C, 0x60),
          "990E": (0x990E, 0x22)}


def h(v) -> int:
    return int(str(v).lstrip("$"), 16)


class Cap:
    def __init__(self, a: AltirraBridge, scratch: Path):
        self.a, self.scratch = a, scratch
        self.frames: list[dict] = []
        self.bps: dict[int, int] = {}
        self.pending_pokes: list = []
        self.mark = ""
        self.shift = 0
        self.tables: dict[str, str] = {}

    # ---- low level
    # Each bridge command costs one ~16 ms server tick when sent alone, so everything needed at a stop is
    # pipelined into one write. Altirra steps off its own breakpoint, so they stay set.
    def arm(self) -> None:
        for pc in PCS:
            cond = "db($077e)>$7f" if PCS[pc] == "vend" else None     # only needed on the standings screen
            self.bps[pc] = self.a.bp_set(pc, condition=cond)

    def disarm(self) -> None:
        for i in self.bps.values():
            self.a.bp_clear(i)
        self.bps = {}

    def pipe(self, cmds: list[str]) -> list[dict]:
        self.a._sock.sendall("".join(c + "\n" for c in cmds).encode("utf-8"))
        out = [json.loads(self.a._recv_line()) for _ in cmds]
        for c, r in zip(cmds, out):
            if not r.get("ok"):
                raise RuntimeError(f"{c}: {r.get('error')}")
        return out

    def next_hit(self) -> dict:
        """Run to the next breakpoint and read registers, RAM and POKEY there."""
        cmds = [f"CYCLES {4 * FRAME_CYCLES}", "CLOCK", "REGS", "PEEK $0 256", "PEEK $100 256", "POKEY",
                "PEEK $a05 2"] + [f"PEEK ${x:x} 1" for x in EXT]
        for _ in range(16):
            r = self.pipe(cmds)
            if not r[1].get("step_completed"):
                break
        else:
            raise RuntimeError("no breakpoint hit in 64 frames")
        pc = h(r[2]["PC"])
        if pc not in PCS:
            raise RuntimeError(f"stopped at ${pc:04X}")
        z = bytes.fromhex(r[3]["data"])
        ext = bytes(bytes.fromhex(x["data"])[0] for x in r[7:])
        pk = bytes(h(r[5][k]) for k in ("AUDF1", "AUDC1", "AUDF2", "AUDC2", "AUDF3", "AUDC3",
                                        "AUDF4", "AUDC4", "AUDCTL")).hex()
        return {"pc": pc, "x": h(r[2]["X"]), "s": h(r[2]["S"]), "z": z, "stack": bytes.fromhex(r[4]["data"]),
                "state": (bytes(z[a] for a in ZP) + ext).hex(), "pk": pk, "lms": r[6]["data"], "ext": ext}
    def zp(self):
        return self.a.peek(0, 0x100)

    # ---- one frame
    def frame(self, d: str = "centre", fire: bool = False) -> dict:
        """Run to the end of the next VBI's sound code. The input is what the frame's logic reads."""
        a = self.a
        a.joy(0, d, fire=fire)
        r: dict = {"in": [d, int(fire)]}
        if self.mark:
            r["mark"] = self.mark
        if self.pending_pokes:
            r["pokes"], self.pending_pokes = self.pending_pokes, []
        while True:
            hit = self.next_hit()
            kind = PCS[hit["pc"]]
            self.last = hit
            if kind in ("main", "map"):
                r[kind] = hit["state"]
                if kind == "main":
                    r["x"] = hit["x"]
            elif kind == "vbi":
                r["vbi"], r["pk_vbi"] = hit["state"], hit["pk"]
            elif kind in ("sil", "reset"):
                sp = hit["s"]
                caller = ((hit["stack"][sp + 1] | hit["stack"][(sp + 2) & 0xFF] << 8) - 2) & 0xFFFF if kind == "sil" else 0
                r.setdefault("ev", []).append([kind, f"{caller:04X}", int("vbi" in r)])
            elif kind == "vend":                     # standings: the VBI exits here
                r["pk"], r["end"] = hit["pk"], hit["state"]
                break
            else:
                r["pk"], r["end"], r["lms"] = hit["pk"], hit["state"], hit["lms"]
                break
        self.frames.append(r)
        return r

    def hold(self, n: int, d: str = "centre", fire: bool = False) -> None:
        for _ in range(n):
            self.frame(d, fire)

    def poke(self, addr: int, val: int) -> None:
        self.a.poke(addr, val)
        self.pending_pokes.append([addr, val])

    def key(self, name: str, n: int = 4, gap: int = 6) -> None:
        self.a.key_raw(name, down=True)
        self.hold(n)
        self.a.key_raw(name, down=False)
        self.hold(gap)

    def consol(self, n: int = 5, gap: int = 0, **kw) -> None:
        self.a.consol(**kw)
        self.hold(n)
        self.a.consol(start=False, select=False, option=False)
        self.hold(gap)

    # ---- driving
    def auto_input(self, vmax: int = 0x40, offset: int = 0, avoid: int = 0):
        z = self.zp()
        speed, gear = z[0x5F], z[0x1F]
        if self.shift:
            self.shift -= 1
            return "up", False
        if gear < 3 and speed >= SHIFT_AT[gear] and z[0x1B] == 0 and not z[0x25] & 0x80:
            self.shift = 2
            return "up", False
        target = z[0x26] + offset
        if avoid:
            for k in range(3):
                ox = z[0x43 + k]
                if z[0x62 + k] and ox and abs(ox - target) < avoid:
                    target = ox + avoid if target >= ox else ox - avoid
        dx = z[0x3F] - target
        d = "centre" if abs(dx) <= 3 else ("left" if dx > 0 else "right")
        return d, speed < vmax or z[0x1B] != 0

    def auto(self, n: int, vmax: int = 0x40, offset: int = 0, avoid: int = 0, until=None, keep=None) -> bool:
        for _ in range(n):
            d, f = self.auto_input(vmax, offset, avoid)
            if keep:
                keep(self)
            self.frame(d, f)
            if until and until(self.zp()):
                return True
        return False

    def steer(self) -> str:
        z = self.zp()
        dx = z[0x3F] - z[0x26]
        return "centre" if abs(dx) <= 3 else ("left" if dx > 0 else "right")

    def run_straight(self, n: int, fire: bool) -> None:
        for _ in range(n):
            self.frame(self.steer(), fire)

    def dump_tables(self, name: str) -> None:
        for k, (addr, ln) in TABLES.items():
            self.tables[f"{k}@{name}"] = bytes(self.a.peek(addr, ln)).hex()

    def shot(self, name: str) -> None:
        self.a.screenshot(path=str(self.scratch / f"snd_{name}.png"))


# ============================================================================ scenarios
def sc_drive(c: Cap) -> None:
    """Gears, shift lock, $13 shift, top speed cap, coast, brake at speed, lug."""
    c.mark = "accel"; c.auto(900, vmax=0x44)
    c.mark = "coast"; c.run_straight(60, False)
    c.mark = "brake"
    for _ in range(30):
        c.frame("down", False)
    c.mark = "coast2"; c.run_straight(40, False)
    c.mark = "lug"
    c.poke(0x1F, 3); c.run_straight(40, True)
    c.mark = "brake_to_0"
    for _ in range(80):
        c.frame("down", False)
    c.mark = "stopped"; c.run_straight(40, False)
    c.mark = "shift_with_fire"
    c.run_straight(30, True)
    for _ in range(20):
        c.frame("up", True)
    c.run_straight(20, True)
    c.mark = "top"; c.poke(0x1F, 3); c.poke(0x5F, 0x76); c.run_straight(60, True)


def sc_offroad(c: Cap) -> None:
    c.mark = "accel"; c.auto(700, vmax=0x30)
    for tag, d in (("off_fire", "left"), ("off_fire2", "right")):
        c.mark = tag
        c.poke(0x23, 0x2A)
        for _ in range(240):
            z = c.zp()
            c.frame("centre" if z[0x25] & 0x80 else d, True)
        c.mark = "recover"; c.auto(300, vmax=0x30)
    c.mark = "off_nofire"
    for _ in range(120):
        z = c.zp()
        if z[0x25] & 0x80:
            break
        c.frame("left", True)
    for _ in range(200):
        c.frame("centre", False)
    c.mark = "off_stopped_fire"
    c.hold(120, "centre", True)


def sc_snow(c: Cap) -> None:
    """Snow by poke ($30 = $0D)."""
    def snow(cc):
        cc.a.poke(0x30, 0x0D)
    c.poke(0x30, 0x0D)
    c.mark = "snow_accel"; c.auto(500, vmax=0x38, keep=snow)
    c.mark = "snow_coast"; c.run_straight(40, False)
    c.mark = "snow_brake"
    for _ in range(30):
        c.frame("down", False)
    c.mark = "snow_accel2"; c.auto(120, vmax=0x38, keep=snow)
    c.mark = "snow_off"
    for _ in range(300):
        z = c.zp()
        c.frame("centre" if z[0x25] & 0x80 else "left", True)
    c.mark = "snow_off_nofire"; c.hold(100)


def sc_crash(c: Cap) -> None:
    """Skid values by poke ($69), then natural traffic hits (no avoidance, weaving) and hazard hits."""
    c.mark = "accel"; c.auto(600, vmax=0x30)
    for name, val in (("roadside_L", 0x8F), ("roadside_R", 0x9F), ("traffic", 0x84), ("hazard50", 0x50),
                      ("rain92", 0x92)):
        c.mark = "recover"; c.auto(200, vmax=0x30)
        c.mark = "skid_" + name
        c.poke(0x69, val)
        c.run_straight(150, True)
    c.mark = "natural"
    for i in range(1500):
        d, f = c.auto_input(0x44, offset=(24 if (i // 90) % 2 else -24))
        c.poke(0x23, 0x2A) if i % 400 == 0 else None
        c.frame(d, f)
    c.mark = "roadside"
    for _ in range(500):
        c.frame("right", True)


def sc_hazard(c: Cap) -> None:
    """Rain hazard by poke ($32 = 2): contacts while weaving, then stopped on / off the road, then snow."""
    def rain(cc):
        cc.a.poke(0x32, 2)
    c.poke(0x32, 2)
    c.mark = "rain_drive"
    for i in range(1200):
        d, f = c.auto_input(0x30, offset=(20 if (i // 70) % 2 else -20))
        c.poke(0x32, 2) if i % 100 == 0 else None
        c.frame(d, f)
    c.mark = "rain_settle"; c.auto(200, vmax=0x20, avoid=20, keep=rain)
    c.mark = "rain_stop_on"
    for _ in range(80):
        c.frame("down", False)
    c.hold(40)
    c.mark = "rain_stop_off"
    c.auto(200, vmax=0x20, keep=rain)
    for _ in range(120):
        z = c.zp()
        if z[0x25] & 0x80:
            break
        c.frame("left", True)
    for _ in range(200):
        c.frame("centre", False)


def sc_lasthour(c: Cap) -> None:
    """Last hour (timer by poke 0:40), then the timeout -> SORRY tune -> map -> standings."""
    c.mark = "accel"; c.auto(300, vmax=0x30)
    c.mark = "last_hour"; c.poke(0x38, 0x00); c.poke(0x37, 0x08)
    c.auto(200, vmax=0x30)
    c.mark = "sorry"
    for i in range(700):
        r = c.frame(c.steer(), True)
        if i == 60:
            c.dump_tables("sorry"); c.shot("sorry")
        if "map" in r:
            break
    c.mark = "go_map"
    c.hold(60)
    c.mark = "go_standings"
    for _ in range(900):
        r = c.frame()
        if c.a.peek(0x077E, 1)[0] & 0x80:
            break
    c.mark = "standings"; c.hold(40)
    c.mark = "press_any_key"; c.key("SPACE", 6, 40)
    c.mark = "attract_after"; c.hold(400)


def sc_flow(c: Cap) -> None:
    """From attract: START beep, map, destination picks, fire, drive, arrival -> WELCOME tune -> map."""
    c.mark = "attract"; c.hold(40)
    c.mark = "start"; c.consol(5, start=True)
    c.mark = "map"; c.hold(200)
    c.mark = "map_pick"
    for d in ("up", "right", "down", "left", "upright", "downright", "right"):
        c.hold(12, d); c.hold(8)
    c.mark = "map_fire"
    c.hold(8, "right")
    c.hold(6, "centre", True)
    c.mark = "legstart"; c.hold(60)
    c.mark = "accel"; c.auto(500, vmax=0x30)
    c.mark = "arrive"
    c.poke(0x39, 0x01); c.poke(0x3A, 0x00)
    for i in range(900):
        r = c.frame(c.steer(), True)
        if i == 120:
            c.dump_tables("welcome"); c.shot("welcome")
        if "map" in r:
            break
    c.mark = "map2"; c.hold(120)
    c.mark = "map2_fire"; c.hold(6, "centre", True); c.hold(40)
    c.mark = "leg2"; c.auto(300, vmax=0x30)
    c.mark = "arrive2"
    c.poke(0x39, 0x01); c.poke(0x3A, 0x00)
    for _ in range(900):
        if "map" in c.frame(c.steer(), True):
            break
    c.mark = "map3"; c.hold(20)


def to_radar(c: Cap) -> None:
    c.mark = "to_radar"
    c.auto(6000, vmax=0x60, avoid=24, until=lambda z: z[0x17] & 0x80, keep=lambda cc: cc.a.poke(0x23, 0x2A))


def held_and_release(c: Cap) -> None:
    c.mark = "caught"; c.auto(150, vmax=0x30, until=lambda z: z[0x15] & 0x80 and z[0x63])
    c.mark = "held"; c.hold(150); c.shot("held")
    c.mark = "release"; c.poke(0x16, 0xF8); c.hold(60)
    c.mark = "after"; c.auto(150, vmax=0x30)


def sc_police(c: Cap) -> None:
    """Natural chase at $60, police car alongside (WHERE'S THE FIRE), held ($16 shortened by poke), released."""
    to_radar(c)
    c.mark = "chase"
    c.auto(900, vmax=0x60, avoid=24, until=lambda z: z[0x15] & 0x80 or z[0x17] == 1)
    held_and_release(c)


def sc_police_contact(c: Cap) -> None:
    """The contact stop (OK, WISE GUY!!) entered by poke: what $A353-$A365 sets ($15=$C0, speed $10, siren JMP
    patch) plus a police car in slot 2 ($63=$1E); radar $17=$C1. Hold timer $16 shortened by poke, release."""
    c.mark = "accel"; c.auto(250, vmax=0x30)
    c.mark = "contact"
    for a_, v in ((0x17, 0xC1), (0x16, 0x00), (0x15, 0xC0), (0x63, 0x1E), (0x5F, 0x10), (0xBDB6, 0xB8)):
        c.poke(a_, v)
    c.hold(200)
    c.mark = "release"; c.poke(0x16, 0xFA); c.hold(60)
    c.mark = "after"; c.auto(100, vmax=0x30)

def sc_blown(c: Cap) -> None:
    """Engine blown naturally (low gear, full throttle), coasting, pushing, pump (entry by poke)."""
    c.mark = "rev"; c.run_straight(400, True)
    c.mark = "dead_coast"; c.run_straight(120, True)
    c.mark = "dead_brake"
    for _ in range(6):
        c.frame("down", False)
    c.mark = "dead_nofire"; c.run_straight(40, False)
    c.mark = "dead_to_stop"; c.poke(0x5F, 3); c.run_straight(80, False)
    c.mark = "push"
    for i in range(400):
        c.frame(c.steer(), (i % 12) < 4)
    c.mark = "push_held"; c.run_straight(120, True)
    c.mark = "pump_by_poke"
    for a_, v in ((0x5F, 0), (0x1F, 0), (0x1B, 0), (0x1A, 0), (0x23, 0x06), (0x20, 0x41)):
        c.poke(a_, v)
    c.hold(450)
    c.mark = "leave_pump"; c.run_straight(120, True)


def sc_empty(c: Cap) -> None:
    """Out of gas (fuel by poke), low fuel message, push."""
    c.mark = "accel"; c.auto(500, vmax=0x30)
    nosign = lambda cc: (cc.a.poke(0x3A, 0x55), cc.a.poke(0x1A, 0))
    c.mark = "low"; c.poke(0x23, 0x08); c.auto(100, vmax=0x30, keep=nosign)
    c.mark = "empty"; c.poke(0x23, 0x00); c.poke(0x5F, 0x0A)
    for _ in range(200):
        nosign(c); c.run_straight(1, True)
    c.mark = "push"
    for i in range(200):
        c.frame(c.steer(), (i % 10) < 4)
    c.mark = "gas_sign"; c.poke(0x1A, 2); c.run_straight(30, False)
    c.mark = "gas_sign_r"; c.poke(0x20, 0x81); c.run_straight(30, False)
    c.mark = "city_limits"; c.poke(0x1A, 0); c.poke(0x1B, 0); c.poke(0x23, 0x20); c.poke(0x3A, 0x13); c.run_straight(30, False)


def sc_finish(c: Cap) -> None:
    """Race completed (destination New York by poke) -> WELCOME -> map -> standings, name entry typing."""
    c.mark = "accel"; c.auto(300, vmax=0x30)
    c.mark = "arrive"
    c.poke(0x3D, 0x0B); c.poke(0x39, 0x01); c.poke(0x3A, 0x00)
    for _ in range(900):
        if "map" in c.frame(c.steer(), True):
            break
    c.mark = "go_map"
    for _ in range(900):
        c.frame()
        if c.a.peek(0x077E, 1)[0] & 0x80:
            break
    c.mark = "standings"; c.hold(60); c.shot("standings")
    c.mark = "name"
    for k in ("A", "B", "C", "BACKSPACE", "D"):
        c.key(k, 6, 12)
    for k in "EFGHIJKLMNOPQR":
        c.key(k, 5, 6)
    for k in "1231":
        c.key(k, 5, 8)
    c.mark = "save_prompt"; c.hold(60); c.shot("save")
    c.mark = "answer_n"; c.key("N", 6, 40)
    c.mark = "any_key"; c.key("SPACE", 6, 60)
    c.mark = "attract_after"; c.hold(200); c.shot("attract_after")


def sc_consol(c: Cap) -> None:
    """Attract, SELECT standings screen (Y), OPTION, START; pause by keyboard while driving."""
    c.mark = "attract"; c.hold(60)
    c.mark = "option"; c.consol(5, gap=40, option=True)
    c.mark = "option_held"; c.consol(110, gap=20, option=True)
    c.mark = "start"; c.consol(5, gap=60, start=True)
    c.mark = "fire"; c.hold(6, "centre", True); c.hold(40)
    c.mark = "accel"; c.auto(200, vmax=0x30)
    c.mark = "pause"; c.key("SPACE", 6, 40)
    c.mark = "unpause"; c.key("SPACE", 6, 40)
    c.mark = "after"; c.auto(40, vmax=0x30)


SCENARIOS = {  # name: (setup timeline, function)
    "drive": (SETUP_DRIVE, sc_drive),
    "offroad": (SETUP_DRIVE, sc_offroad),
    "snow": (SETUP_DRIVE, sc_snow),
    "crash": (SETUP_DRIVE, sc_crash),
    "hazard": (SETUP_DRIVE, sc_hazard),
    "lasthour": (SETUP_DRIVE, sc_lasthour),
    "flow": ("wait:400", sc_flow),
    "police": (SETUP_DRIVE, sc_police),
    "police_contact": (SETUP_DRIVE, sc_police_contact),
    "blown": (SETUP_DRIVE, sc_blown),
    "empty": (SETUP_DRIVE, sc_empty),
    "finish": (SETUP_DRIVE, sc_finish),
    "consol": ("wait:400", sc_consol),
}


def run(name: str, port: int) -> None:
    setup, fn = SCENARIOS[name]
    scratch = ROOT / "build" / "snd_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    proc, token = start_server(port, scratch / f"altirra_{port}")
    c = None
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(DEFAULT_XEX))
        run_timeline(a, setup, scratch)
        c = Cap(a, scratch)
        c.arm()
        c.frame()                       # align to a frame boundary
        c.frames.clear()
        try:
            fn(c)
        finally:
            doc = {"scenario": name, "doc": fn.__doc__, "setup": setup,
                   "zp": [f"{x:02X}" for x in ZP], "ext": [f"{x:04X}" for x in EXT],
                   "pk_order": "AUDF1 AUDC1 AUDF2 AUDC2 AUDF3 AUDC3 AUDF4 AUDC4 AUDCTL",
                   "tables": c.tables, "frames": c.frames}
            out = ROOT / "tests" / "data" / f"re_snd_{name}.json"
            out.write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
            print(f"{name}: {len(c.frames)} frames -> {out.name}", flush=True)
        c.disarm()
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="+", choices=sorted(SCENARIOS) + ["all"])
    ap.add_argument("--port", type=int, default=6761)
    args = ap.parse_args()
    names = list(SCENARIOS) if "all" in args.scenarios else args.scenarios
    failed = 0
    for n in names:
        try:
            run(n, args.port)
        except Exception as e:  # noqa: BLE001 - report and go on with the next scenario
            failed += 1
            print(f"{n}: FAILED {type(e).__name__}: {e}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
