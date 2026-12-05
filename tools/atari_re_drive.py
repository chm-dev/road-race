#!/usr/bin/env python3
"""Stage 1 leftovers: per-frame RE trace in real play (NTSC) with an autopilot or a scripted input.

Boots its own AltirraBridgeServer, runs a --setup timeline (tokens of tools/atari_snapshot.py, incl. poke:),
then drives --frames frames one frame at a time and records after every frame: the input given, the bytes at
--watch (any address, e.g. SMC operands $BB4F), and with --pokey the POKEY audio registers (AUDF1-4, AUDC1-4,
AUDCTL). Prints the frames where an --events byte changed. JSON to --out (tests/data/re_*.json).

Input per frame:
  --policy auto      steer toward the road ($3F car x vs $26 road x, dead band --dead), shift up at the gear caps,
                     throttle below --vmax (coast above). --weave N adds a +-N car-x offset that flips every
                     --weave-period frames (to cross lanes and touch objects).
  --policy script    --script tokens expanded per frame: joy:DIR:N, joyfire:DIR:N, fire:N, wait:N, poke:A:V.

    python -I tools/atari_re_drive.py --port 6702 --setup "wait:400,start:5,wait:420,fire:5,wait:240" \
        --policy auto --frames 3000 --watch 69,0F,5F,3F,29 --events 69 --out tests/data/re_x.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, FRAME_CYCLES, ROOT, run_frames, start_server  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

AUD = re.compile(r"^(AUD[FC][1-4]|AUDCTL)$", re.I)
SHIFT_AT = {0: 0x0E, 1: 0x1E, 2: 0x3E}


def flat(d, pre=""):
    out = {}
    for k, v in (d.items() if isinstance(d, dict) else []):
        if isinstance(v, dict):
            out.update(flat(v, f"{pre}{k}."))
        else:
            out[f"{pre}{k}"] = v
    return out


def pokey_regs(a: AltirraBridge) -> dict:
    f = flat(a.pokey())
    return {k.split(".")[-1].upper(): v for k, v in f.items() if AUD.match(k.split(".")[-1])}


def expand_script(script: str) -> list[tuple]:
    """-> per-frame list of (dir, fire, auto) or ("poke", addr, val). auto = a fire:/wait: token (centre stick;
    with --steer the autopilot steers on these frames only; joy:centre:N / joyfire:centre:N stay literal)."""
    out = []
    for tok in [t.strip() for t in script.split(",") if t.strip()]:
        p = tok.split(":")
        if p[0] == "poke":
            out.append(("poke", int(p[1], 16), int(p[2], 16)))
            continue
        auto = False
        if p[0] == "wait":
            d, fire, n, auto = "centre", False, int(p[1]), True
        elif p[0] == "fire":
            d, fire, n, auto = "centre", True, int(p[1]), True
        elif p[0] in ("joy", "joyfire"):
            d, fire, n = p[1], p[0] == "joyfire", int(p[2])
        else:
            raise SystemExit(f"bad script token {tok}")
        out += [(d, fire, auto)] * n
    return out


class BpStepper:
    """--sample-pc: run to a breakpoint once per logic frame (Tracer pattern of tools/atari_road_trace.py)."""

    def __init__(self, a: AltirraBridge, pc: int):
        self.a, self.pc = a, pc
        self.bp = a.bp_set(pc)
        self.at_pc = False

    def step(self) -> None:
        """Run to the next stop at the PC; memory is read there (before the instruction at the PC runs)."""
        if self.at_pc:                           # step off the PC, re-arm
            self.a.bp_clear(self.bp)
            self.a.cycles(1); self.a.clock()
            self.bp = self.a.bp_set(self.pc)
        for _ in range(8):                       # up to 32 frames (e.g. a tune or the map) without the PC
            self.a.cycles(4 * FRAME_CYCLES)
            if not self.a.clock().get("step_completed"):
                break
        else:
            raise RuntimeError(f"${self.pc:04X} not reached in 32 frames")
        self.at_pc = True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=6702)
    ap.add_argument("--setup", default="wait:400,start:5,wait:420,fire:5,wait:240")
    ap.add_argument("--policy", choices=("auto", "script"), default="auto")
    ap.add_argument("--script", default="")
    ap.add_argument("--frames", type=int, default=2000)
    ap.add_argument("--vmax", type=lambda s: int(s, 0), default=0x40)
    ap.add_argument("--dead", type=int, default=3)
    ap.add_argument("--weave", type=int, default=0)
    ap.add_argument("--weave-period", type=int, default=120)
    ap.add_argument("--avoid", type=int, default=0,
                    help="auto policy: steer at least N colour clocks away from objects in the near bands "
                         "($62+k set, HPOS $43+k); 0 = off (default, old behaviour)")
    ap.add_argument("--avoid-bands", type=int, default=3, help="with --avoid: bands 0..N-1 (default 3)")
    ap.add_argument("--brake-at", type=int, default=0, help="auto policy: from this loop frame on, brake (stick down)")
    ap.add_argument("--watch",default="69,0F,10,5F,3F,29,1F,25")
    ap.add_argument("--events", default="69")
    ap.add_argument("--pokey", action="store_true")
    ap.add_argument("--shots", default="", help="loop frames to screenshot, e.g. 100,500 (build/re_scratch)")
    ap.add_argument("--sample-pc", type=lambda s: int(s, 16), default=None,
                    help="hex PC: sample once per logic frame at this breakpoint instead of after a 1-frame gate "
                         "(e.g. A929 for the speed code); the input given is the one the frame's logic read")
    ap.add_argument("--beam", action="store_true", help="with --sample-pc: also record ANTIC beam_y at the stop")
    ap.add_argument("--steer", action="store_true",
                    help="script policy: autopilot steering (toward $26, --dead) on fire:/wait: frames")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    watch = [int(x, 16) for x in args.watch.split(",") if x]
    events = [int(x, 16) for x in args.events.split(",") if x]
    shots = {int(x) for x in args.shots.split(",") if x}
    scratch = ROOT / "build" / "re_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    script = expand_script(args.script) if args.policy == "script" else []

    proc, token = start_server(args.port, ROOT / "build" / f"altirra_re_{args.port}")
    rec, last = [], None
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(DEFAULT_XEX))
        run_timeline(a, args.setup, scratch)
        stepper = BpStepper(a, args.sample_pc) if args.sample_pc is not None else None
        if stepper:
            stepper.step()                       # first stop: inputs below apply from the next logic frame
        shift, frame, si = 0, 0, 0
        while frame < args.frames:
            zp = a.peek(0, 0x100)
            if args.policy == "script":
                if si >= len(script):
                    break
                step = script[si]; si += 1
                while step[0] == "poke":
                    a.poke(step[1], step[2])
                    if si >= len(script):
                        step = None; break
                    step = script[si]; si += 1
                if step is None:
                    break
                d, fire, auto = step
                if auto and args.steer:
                    dx = zp[0x3F] - zp[0x26]
                    d = "centre" if abs(dx) <= args.dead else ("left" if dx > 0 else "right")
            else:
                speed, gear = zp[0x5F], zp[0x1F]
                if args.brake_at and frame >= args.brake_at:
                    d, fire = "down", False
                elif shift:
                    d, fire = "up", False; shift -= 1
                elif gear < 3 and speed >= SHIFT_AT[gear] and zp[0x1B] == 0:
                    d, fire = "up", False; shift = 2
                else:
                    target = zp[0x26]
                    if args.weave:
                        target += args.weave if (frame // args.weave_period) % 2 == 0 else -args.weave
                    if args.avoid:                   # steer around road objects in the near bands ($43,Y HPOS)
                        for k in range(args.avoid_bands):
                            ox = zp[0x43 + k]
                            if zp[0x62 + k] and ox and abs(ox - target) < args.avoid:
                                target = ox + args.avoid if target >= ox else ox - args.avoid
                    dx = zp[0x3F] - target
                    d = "centre" if abs(dx) <= args.dead else ("left" if dx > 0 else "right")
                    fire = speed < args.vmax or zp[0x1B] != 0
            a.joy(0, d, fire=fire)
            if stepper:
                stepper.step()
            else:
                run_frames(a, 1)
            frame += 1
            z2 = a.peek(0, 0x100)
            vals = [z2[x] if x < 0x100 else a.peek(x, 1)[0] for x in watch]
            r = {"f": frame, "in": f"{d}{'+F' if fire else ''}", "v": vals}
            if stepper and args.beam:
                r["beam"] = a.antic()["beam_y"]
            if args.pokey:
                r["pokey"] = pokey_regs(a)
            rec.append(r)
            ev = [z2[x] if x < 0x100 else a.peek(x, 1)[0] for x in events]
            if ev != last:
                print(f"{frame:6d} {r['in']:<9} " + " ".join(f"{x:02X}" for x in vals)
                      + (" " + " ".join(f"{k}={v}" for k, v in sorted(r.get('pokey', {}).items())) if args.pokey else ""),
                      flush=True)
                last = ev
            if frame in shots:
                a.screenshot(path=str(scratch / f"re_{frame}.png"))
        a.joy(0, "centre", fire=False)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    if args.out:
        doc = {"setup": args.setup, "policy": args.policy, "script": args.script,
               "watch": [f"${x:04X}" for x in watch], "frames": rec}
        if args.policy == "auto":
            doc["auto"] = {"vmax": args.vmax, "weave": args.weave, "weave_period": args.weave_period,
                           "avoid": args.avoid, "avoid_bands": args.avoid_bands}
        if args.sample_pc is not None:
            doc["sample_pc"] = f"${args.sample_pc:04X}"
            doc["steer"] = args.steer
        text = json.dumps(doc, separators=(",", ":")) + "\n"
        if args.out.suffix == ".gz":
            import gzip
            args.out.write_bytes(gzip.compress(text.encode("utf-8")))
        else:
            args.out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
