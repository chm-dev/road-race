#!/usr/bin/env python3
"""Stage 1: sample Atari state bytes every N frames along an input timeline (NTSC).

Boots in its own AltirraBridgeServer, replays a timeline (tokens of tools/atari_snapshot.py;
`wait:N` is split into steps of --every frames) and peeks the given addresses at every step.
Prints only the steps where a watched byte changed (a transition log), and writes all samples
to --out as JSON.

Usage:
    python tools/atari_state_trace.py --timeline "wait:400,start:5,wait:420" --addrs 3E,5C,BA,077E --every 10
    python tools/atari_state_trace.py --scenario attract_long --addrs 3E,5C,5D,BA,03 --every 30
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, start_server  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

SCENARIOS = {
    "attract_long": "wait:6000",
    "map_drive": "wait:400,start:5,wait:420,fire:5,wait:240,joyfire:centre:30,joy:up:3,joyfire:centre:57,"
                 "joy:up:3,joyfire:centre:57,joy:up:3,joyfire:centre:1500",
    "option": "wait:400,option:5,wait:120,option:5,wait:120,fire:5,wait:300,start:5,wait:420,fire:5,wait:300",
}


# Tokens whose last field is a frame count (poke/shot/hold/key are not).
FRAME_OPS = {"wait", "fire", "joy", "joyfire", "start", "select", "option", "rawkey"}


def expand(timeline: str, every: int) -> list[str]:
    out = []
    for tok in [t.strip() for t in timeline.split(",") if t.strip()]:
        p = tok.split(":")
        if p[0] == "wait":
            n = int(p[1])
            while n > 0:
                out.append(f"wait:{min(every, n)}")
                n -= every
        elif p[0] in ("joyfire", "joy") and int(p[2]) > every:
            n = int(p[2])
            while n > 0:
                out.append(f"{p[0]}:{p[1]}:{min(every, n)}")
                n -= every
        else:
            out.append(tok)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--scenario", choices=sorted(SCENARIOS))
    g.add_argument("--timeline")
    ap.add_argument("--addrs", required=True, help="comma separated hex addresses")
    ap.add_argument("--every", type=int, default=10)
    ap.add_argument("--port", type=int, default=6640)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    addrs = [int(x, 16) for x in args.addrs.split(",")]
    timeline = SCENARIOS[args.scenario] if args.scenario else args.timeline
    scratch = ROOT / "build" / "state_trace_scratch"
    scratch.mkdir(parents=True, exist_ok=True)

    proc, token = start_server(args.port, ROOT / "build" / f"altirra_state_{args.port}")
    samples, frame, last = [], 0, None
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(DEFAULT_XEX))
        print("frame  token              " + " ".join(f"{x:>4X}" for x in addrs))
        for tok in expand(timeline, args.every):
            run_timeline(a, tok, scratch)
            p = tok.split(":")
            frame += int(p[-1]) if p[0] in FRAME_OPS else 0
            vals = [a.peek(x, 1)[0] for x in addrs]
            samples.append({"frame": frame, "tok": tok, "v": vals})
            if vals != last:
                print(f"{frame:5d}  {tok:<18} " + " ".join(f"{v:4X}" for v in vals), flush=True)
                last = vals
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    if args.out:
        args.out.write_text(json.dumps({"timeline": timeline, "addrs": [f"${x:04X}" for x in addrs],
                                        "samples": samples}, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
