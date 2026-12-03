#!/usr/bin/env python3
"""Stage 1: closed-loop autopilot for a natural (no poke) leg in Altirra (NTSC).

START, fire on the map (default leg), then every --step frames: steer toward the road reference
($3F car x vs $26 road x), shift up when the gear's speed band is reached (fire released + stick up),
and coast (fire released: speed is held, no drag) above --vmax to stay under the radar speed limit $76.
Stops at the first of: fuel $23 = 0 (natural empty tank), the --legs-th arrival tune ($5D != 0 with $5C=$FF),
game over ($5C = 0), or --frames. Prints a sample every --log frames and writes them to --out.

    python -I tools/atari_autodrive.py --port 6546 --frames 20000 --out build/state_trace_scratch/autodrive.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, run_frames, start_server  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

WATCH = {"speed": 0x5F, "gear": 0x1F, "car_x": 0x3F, "road_x": 0x26, "offroad": 0x25, "fuel": 0x23,
         "car_state": 0x1B, "dist_hi": 0x3A, "dist_lo": 0x39, "radar": 0x17, "police": 0x15, "tune": 0x5D,
         "player": 0x5C, "timer_hi": 0x38, "timer_lo": 0x37, "pump": 0x20, "obj": 0x21, "crash": 0x69, "tod": 0x75}
SHIFT_AT = {0: 0x0E, 1: 0x1E, 2: 0x3E}          # just under the gear caps tab_109C ($0F/$1F/$3F)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=6546)
    ap.add_argument("--frames", type=int, default=20000)
    ap.add_argument("--step", type=int, default=2)
    ap.add_argument("--vmax", type=lambda s: int(s, 0), default=0x40)
    ap.add_argument("--dead", type=int, default=3, help="steering dead band in car-x units")
    ap.add_argument("--legs", type=int, default=1, help="legs to drive: after an arrival wait for the map and press fire")
    ap.add_argument("--log", type=int, default=300)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    proc, token = start_server(args.port, ROOT / "build" / f"altirra_autodrive_{args.port}")
    samples, reason = [], "frames"
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(DEFAULT_XEX))
        run_frames(a, 400)
        a.consol(start=True); run_frames(a, 5); a.consol(start=False); run_frames(a, 420)
        a.joy(0, "centre", fire=True); run_frames(a, 5); a.joy(0, "centre", fire=False); run_frames(a, 240)
        frame, shift = 0, 0
        while frame < args.frames:
            m = a.peek(0, 0x100)
            v = {k: m[x] for k, x in WATCH.items()}
            if frame % args.log == 0:
                samples.append({"frame": frame, **v})
                print(frame, " ".join(f"{k}={val:02X}" for k, val in v.items()), flush=True)
            if v["fuel"] == 0:
                a.joy(0, "centre", fire=True); run_frames(a, 240); frame += 240    # let OUT OF GAS show
                reason = "fuel"; break
            if v["player"] == 0:
                reason = "game_over"; break
            if v["tune"] and v["player"] == 0xFF:
                args.legs -= 1
                if args.legs <= 0:
                    reason = "arrival"; break
                print(frame, "arrival: next leg", flush=True)
                a.joy(0, "centre", fire=False); run_frames(a, 900); frame += 900
                a.joy(0, "centre", fire=True); run_frames(a, 5); a.joy(0, "centre", fire=False); run_frames(a, 240)
                frame += 245
                continue
            if shift:                       # stick up with fire released = shift up
                a.joy(0, "up", fire=False); shift -= 1
            elif v["gear"] < 3 and v["speed"] >= SHIFT_AT[v["gear"]]:
                a.joy(0, "up", fire=False); shift = 2
            else:
                dx = v["car_x"] - v["road_x"]
                d = "centre" if abs(dx) <= args.dead else ("left" if dx > 0 else "right")
                a.joy(0, d, fire=v["speed"] < args.vmax or v["car_state"] != 0)
            run_frames(a, args.step); frame += args.step
        m = a.peek(0, 0x100)
        samples.append({"frame": frame, "end": reason, **{k: m[x] for k, x in WATCH.items()}})
        a.screenshot(path=str(ROOT / "build" / "state_trace_scratch" / f"autodrive_{reason}.png"))
        print("end", reason, "frame", frame)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    if args.out:
        args.out.write_text(json.dumps(samples, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
