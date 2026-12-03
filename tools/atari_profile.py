#!/usr/bin/env python3
"""Stage 0: per-frame Atari CPU budget of Road Race in real play (NTSC).

Starts its own AltirraBridgeServer, boots the XEX, replays a deterministic input
timeline into the wanted scenario, then for every frame (aligned on the main-loop
release at $A272) records:

  * beam lines of: logic start ($A272), logic end (first $A26E poll after it),
    DLI kernel entry ($8D34) and release ($8EB3, `sty APPMHI`);
  * a callgraph profile of the frame: DLI context, VBI context, main context,
    and the cycles spent in the $A26E/$A270 wait loop;
  * gear ($1F), speed ($5F), road offsets from the display list at $0A00.

All cycle figures are Altirra machine cycles (114 per scanline, 29,868 per NTSC
frame) and include ANTIC DMA halts, so "busy" is an upper bound on 6502 work.

Usage (from the repo root):
  python tools/atari_profile.py drive --frames 900 --out tests/data/atari_profile_drive.json
  python tools/atari_profile.py map --frames 300 --out tests/data/atari_profile_map.json
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, r"F:\Emu\Atari800\Altirra\AlitrraBridge\sdk\python")
from altirra_bridge import AltirraBridge  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_XEX = ROOT / "xex" / "Great American Cross Country Road Race, The (1985).xex"
SERVER = Path(r"F:\Emu\Atari800\Altirra\AlitrraBridge\AltirraBridgeServer.exe")

FRAME_CYCLES = 29868          # 262 lines x 114 machine cycles (NTSC)
PC_LOGIC_START = 0xA272       # `dec APPMHI` right after the frame-sync poll
PC_WAIT = 0xA26E              # `lda APPMHI / bne $A26E`
PC_DLI = 0x8D34               # VDSLST, per-scanline road kernel
PC_DLI_RELEASE = 0x8EB3       # `sty APPMHI` inside the DLI: releases the main loop
PC_VBI = 0xBD24               # VVBLKI
ZP_GEAR = 0x1F
ZP_SPEED = 0x5F
DLIST = 0x0A00
ROAD_BASE = 0x2C00
ROAD_STRIDE = 0x60


# --------------------------------------------------------------------------- server

def start_server(port: int, logdir: Path) -> tuple[subprocess.Popen, str]:
    logdir.mkdir(parents=True, exist_ok=True)
    err = open(logdir / "bridge.err", "w")
    out = open(logdir / "bridge.out", "w")
    p = subprocess.Popen([str(SERVER), f"--bridge=tcp:127.0.0.1:{port}"], stdout=out, stderr=err)
    for _ in range(100):
        time.sleep(0.1)
        text = (logdir / "bridge.err").read_text(errors="replace")
        for line in text.splitlines():
            if "token-file:" in line:
                return p, line.split("token-file:", 1)[1].strip()
    p.kill()
    raise SystemExit(f"AltirraBridgeServer did not start; see {logdir / 'bridge.err'}")


# --------------------------------------------------------------------------- helpers

def run_frames(a: AltirraBridge, n: int) -> None:
    if n > 0:
        a.frame(n)
        a.ping()


def road_offsets(a: AltirraBridge) -> list[int]:
    """Horizontal byte offset of each road line pair, from the LMS operands."""
    dl = a.peek(DLIST, 400)
    offs, i = [], 0
    while i < len(dl):
        b = dl[i]
        mode = b & 0x0F
        if mode == 1:            # jump / JVB
            break
        if mode == 0:            # blank lines
            i += 1
            continue
        if b & 0x40:
            lms = dl[i + 1] | dl[i + 2] << 8
            if mode == 0x0E and lms >= ROAD_BASE:
                offs.append((lms - ROAD_BASE) % ROAD_STRIDE)
            i += 3
        else:
            i += 1
    return offs


def classify_contexts(tree: list[dict]) -> dict:
    """Sum inclusive cycles of each root context, labelled by what it contains."""
    # Root contexts have parent 0 and addr $0000 (ctx 0 = main, others = interrupts).
    by_ctx = {n["ctx"]: n for n in tree}

    def root_of(n: dict) -> int:
        for _ in range(256):
            if n["ctx"] == 0 or (n["parent"] == 0 and n["addr"] == "$0000"):
                return n["ctx"]
            n = by_ctx[n["parent"]]
        raise RuntimeError("callgraph cycle")

    roots: dict[int, list[int]] = {}
    for n in tree:
        roots.setdefault(root_of(n), []).append(int(n["addr"][1:], 16))
    out = {"dli": 0, "vbi": 0, "main": 0, "other_int": 0}
    for n in tree:
        if n["ctx"] != 0 and n["parent"] == 0 and n["addr"] == "$0000":
            addrs = roots.get(n["ctx"], [])
            if PC_DLI in addrs:
                out["dli"] += n["incl_cycles"]
            elif PC_VBI in addrs:
                out["vbi"] += n["incl_cycles"]
            else:
                out["other_int"] += n["incl_cycles"]
    root = by_ctx.get(0)
    out["main"] = root["incl_cycles"] if root else 0
    return out


def history_split(h: list[dict]) -> dict | None:
    """Unhalted (DMA-free) CPU cycles of the frame's logic run, from CPU history.

    `h` ends just before the first $A26E poll after logic start. `ucycle` is the
    CPU's own cycle counter (ANTIC halts and WSYNC excluded). Interrupt segments
    start at an entry flagged `nmi`/`irq` and end at the next RTI ($40).
    """
    start = next((i for i in range(len(h) - 1, -1, -1) if h[i]["pc"].lower() == f"${PC_LOGIC_START:04x}"), None)
    if start is None:
        return None
    main_u = int_u = 0
    in_int = False
    for i in range(start, len(h)):
        e = h[i]
        if e["nmi"] or e["irq"]:
            in_int = True
        nxt = h[i + 1]["ucycle"] if i + 1 < len(h) else e["ucycle"] + 3   # last op: jmp/branch, ~3
        d = nxt - e["ucycle"]
        if in_int:
            int_u += d
        else:
            main_u += d
        if in_int and e["op"].lower() == "$40":
            in_int = False
    # DLI tail: from the release ($8EB3) to the RTI that ends the DLI
    tail = None
    rel = next((i for i in range(start - 1, -1, -1) if h[i]["pc"].lower() == f"${PC_DLI_RELEASE:04x}"), None)
    if rel is not None:
        rti = next((i for i in range(rel, start) if h[i]["op"].lower() == "$40"), None)
        if rti is not None:
            tail = h[rti + 1]["ucycle"] - h[rel]["ucycle"]
    return {"logic_u": main_u, "int_u": int_u, "dli_tail_u": tail,
            "logic_m": h[-1]["cycle"] - h[start]["cycle"] + 3, "logic_insns": len(h) - start}


# --------------------------------------------------------------------------- scenarios

def boot(a: AltirraBridge, xex: Path) -> None:
    a.config("video", "ntsc")
    a.config("history", "true")
    a.boot(str(xex))
    run_frames(a, 400)                      # attract running


def to_map(a: AltirraBridge) -> None:
    a.consol(start=True); run_frames(a, 5)
    a.consol(start=False); run_frames(a, 420)


def to_drive(a: AltirraBridge) -> None:
    to_map(a)
    a.joy(0, "centre", fire=True); run_frames(a, 5)
    a.joy(0, "centre", fire=False); run_frames(a, 240)


def drive_input(t: int, args) -> tuple[str, bool]:
    """Input for frame t of the profiled driving run (t from 0).

    Fire is the throttle; a shift up is the stick up with fire released
    ($A7DE: PORTA&$0F=$0E and TRIG0 released -> inc $1F, max 3, 42-frame lock).
    Optional weave steers left/right to move across the road and meet traffic.
    """
    for s in (30, 90, 150):                 # three shifts: gear 0 -> 3
        if s <= t < s + 3:
            return "up", False
    if args.weave and t >= 200:
        phase = (t // args.weave) % 4
        return ("left", True) if phase == 1 else ("right", True) if phase == 3 else ("centre", True)
    return "centre", True


# --------------------------------------------------------------------------- per-frame loop

class Logger:
    def __init__(self, a: AltirraBridge):
        self.a = a
        self.bps: dict[int, int] = {}

    def arm(self, pc: int) -> None:
        if pc not in self.bps:
            self.bps[pc] = self.a.bp_set(pc)

    def disarm(self, pc: int) -> None:
        if pc in self.bps:
            self.a.bp_clear(self.bps.pop(pc))

    def run_to_event(self, budget: int = 4 * FRAME_CYCLES) -> tuple[int, int, int]:
        """Run until a breakpoint; return (pc, tick, beam_y). Steps off the bp."""
        self.a.cycles(budget)
        c = self.a.clock()
        if c.get("step_completed"):
            raise RuntimeError("no event within budget: lost the main loop?")
        pc = int(self.a.regs()["PC"][1:], 16)
        y = self.a.antic()["beam_y"]
        tick = c["tick"]
        # step off the breakpoint without retriggering it
        bp = self.bps.pop(pc, None)
        if bp is not None:
            self.a.bp_clear(bp)
        self.a.cycles(1); self.a.clock()
        if bp is not None and pc != PC_WAIT:
            self.bps[pc] = self.a.bp_set(pc)
        return pc, tick, y


def profile_frames(a: AltirraBridge, n: int, input_fn, args) -> list[dict]:
    log = Logger(a)
    for pc in (PC_LOGIC_START, PC_DLI, PC_DLI_RELEASE):
        log.arm(pc)
    # align on a logic start
    while True:
        pc, tick, y = log.run_to_event()
        if pc == PC_LOGIC_START:
            break
    frames = []
    for t in range(-1, n):                  # t = -1: warm-up frame, profile discarded
        d, f = input_fn(max(t, 0), args)
        a.joy(0, d, fire=f)
        rec = {"t": t, "input": f"{d}{'+fire' if f else ''}", "tick0": tick, "y_start": y,
               "gear": None, "speed": None, "events": []}
        z = a.peek(0, 256)
        rec["gear"], rec["speed"] = z[ZP_GEAR], z[ZP_SPEED]
        rec["road_off"] = road_offsets(a)
        a.profile_start(mode="callgraph")
        log.arm(PC_WAIT)
        while True:
            pc, t2, y2 = log.run_to_event()
            if pc == PC_LOGIC_START:
                break
            rec["events"].append({"pc": f"${pc:04X}", "dt": t2 - tick, "y": y2})
            if pc == PC_WAIT:
                rec["y_end"] = y2
                rec["logic_window"] = t2 - tick
                hs = history_split(a.history(4096))
                rec["hist_ok"] = hs is not None
                if hs:
                    rec.update(hs)
        a.profile_stop()
        hot = a.profile_dump(top=5000)
        tree = a.profile_dump_tree()
        ctx = classify_contexts(tree)
        wait = sum(h["cycles"] for h in hot["hot"] if int(h["addr"][1:], 16) in (PC_WAIT, PC_WAIT + 2))
        rec.update({
            "frame_cycles": t2 - tick,
            "prof_total": hot["total_cycles"],
            "dli": ctx["dli"], "vbi": ctx["vbi"], "other_int": ctx["other_int"],
            "main": ctx["main"], "wait": wait, "busy": ctx["main"] - wait,
            "insns": hot["total_insns"],
        })
        # did the DLI interrupt the logic (logic still running at line ~69)?
        rec["dli_in_logic"] = any(e["pc"] == f"${PC_DLI:04X}" and e["dt"] < rec.get("logic_window", 1 << 30)
                                  for e in rec["events"])
        if t >= 0:
            frames.append(rec)
        tick, y = t2, y2
        if t < 0:
            continue
        if args.shots and t % args.shots == 0:
            a.screenshot(path=str(Path(args.shotdir).resolve() / f"{args.scenario}_{t:05d}.png"))
        if t % 100 == 0:
            print(f"  t={t} gear={rec['gear']} spd={rec['speed']} busy={rec['busy']} "
                  f"logic_u={rec.get('logic_u')} dli={rec['dli']} y_end={rec.get('y_end')}", flush=True)
    a.bp_clear_all()
    return frames


# --------------------------------------------------------------------------- summary

def pct(v: int) -> str:
    return f"{100.0 * v / FRAME_CYCLES:5.1f}%"


def summarise(frames: list[dict]) -> dict:
    def stats(key):
        vals = [f[key] for f in frames if f.get(key) is not None]
        if not vals:
            return None
        vs = sorted(vals)
        return {"min": vs[0], "p50": vs[len(vs) // 2], "p95": vs[int(len(vs) * 0.95) - 1 if len(vs) > 1 else 0],
                "max": vs[-1], "mean": round(statistics.fmean(vs), 1)}
    s = {k: stats(k) for k in ("logic_u", "int_u", "dli_tail_u", "logic_m", "logic_insns",
                               "busy", "dli", "vbi", "other_int", "wait", "frame_cycles", "y_end", "insns")}
    s["frames"] = len(frames)
    s["hist_missing_frames"] = sum(1 for f in frames if not f.get("hist_ok"))
    s["overrun_frames"] = sum(1 for f in frames if f["frame_cycles"] > FRAME_CYCLES + 200)
    s["dli_in_logic_frames"] = sum(1 for f in frames if f["dli_in_logic"])
    s["no_wait_frames"] = sum(1 for f in frames if f["wait"] == 0)
    return s


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", choices=["drive", "map", "attract"])
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--weave", type=int, default=0, help="steer left/right every N frames after t=200 (0 = off)")
    ap.add_argument("--xex", default=str(DEFAULT_XEX))
    ap.add_argument("--port", type=int, default=6518)
    ap.add_argument("--out", required=True)
    ap.add_argument("--shots", type=int, default=0, help="screenshot every N profiled frames (0 = off)")
    ap.add_argument("--shotdir", default=str(ROOT / "shots" / "stage0"))
    args = ap.parse_args()
    if args.shots:
        Path(args.shotdir).mkdir(parents=True, exist_ok=True)

    logdir = Path(tempfile.gettempdir()) / f"altirra-profile-{os.getpid()}"
    proc, token = start_server(args.port, logdir)
    try:
        a = AltirraBridge.from_token_file(token)
        boot(a, Path(args.xex))
        if args.scenario == "drive":
            to_drive(a)
            fn = drive_input
        elif args.scenario == "map":
            to_map(a)
            run_frames(a, 30)
            fn = lambda t, _args: ("centre", False)  # noqa: E731
        else:
            fn = lambda t, _args: ("centre", False)  # noqa: E731
        frames = profile_frames(a, args.frames, fn, args)
        summary = summarise(frames)
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps({
            "scenario": args.scenario, "weave": args.weave, "xex": Path(args.xex).name,
            "video": "ntsc", "frame_cycles": FRAME_CYCLES, "summary": summary, "frames": frames,
        }, separators=(",", ":")))
        print(json.dumps(summary, indent=1))
        for k in ("logic_u", "int_u", "busy", "dli", "vbi"):
            if summary[k]:
                print(f"{k:>5}: p50 {pct(summary[k]['p50'])}  max {pct(summary[k]['max'])}")
        try:
            a.quit()
        except Exception:
            pass
    finally:
        time.sleep(0.5)
        if proc.poll() is None:
            proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
