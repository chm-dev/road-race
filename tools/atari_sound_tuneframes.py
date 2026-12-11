#!/usr/bin/env python3
"""Stage 7: what runs on tune frames. Instruction profile of N frames while a tune plays vs N normal driving
frames (both reached by poke), per routine range; plus the POKEY write trace of the tune frames (which PCs write
and how often). -> tests/data/re_snd_tuneframes.json

    python -I tools/atari_sound_tuneframes.py [--port 6761]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, run_frames, start_server  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

# (name, first, last+1) of the main-loop routines
RANGES = [
    ("drive_input $A280", 0xA280, 0xA2E7), ("speed_update: rng/offroad/collisions $A2E7", 0xA2E7, 0xA39F),
    ("console_keys $A39F", 0xA39F, 0xA3BE), ("clock_update ET $A53E", 0xA53E, 0xA55F),
    ("frame_body/timer check $A55F", 0xA55F, 0xA578), ("car_dead_check $A580", 0xA580, 0xA5AD),
    ("skid decay $A5AD", 0xA5AD, 0xA5BF), ("tod_tick $A5BF", 0xA5BF, 0xA603), ("tune_play $A60A", 0xA60A, 0xA66D),
    ("drive_frame sound ch2 $A6D2", 0xA6D2, 0xA72A), ("engine/throttle $A72A", 0xA72A, 0xA8CA),
    ("overrev_check $A8CA", 0xA8CA, 0xA92D), ("fuel burn / gauge / radar lamp $A92D", 0xA92D, 0xA992),
    ("pump_fill $A992", 0xA992, 0xA9C1), ("timer countdown / distance $A9C1", 0xA9C1, 0xAADC),
    ("steer_input / view scroll $AADC", 0xAADC, 0xAC77), ("police_hold + radar timer $AC77", 0xAC77, 0xACDD),
    ("object count + hour_update $ACDD", 0xACDD, 0xACFF), ("curve / police_alongside / spawn $ACFF", 0xACFF, 0xAED2),
    ("curve_step / geometry / traffic $AED2", 0xAED2, 0xB280), ("roadside / pump entry / markings $B280", 0xB280, 0xB508),
    ("player car rows $B508", 0xB508, 0xB554), ("shape copy / road DL build $B554", 0xB554, 0xB7CD),
    ("drive_tail $B7CD", 0xB7CD, 0xB7DA), ("map_frame $B7DA", 0xB7DA, 0xBA5A), ("dash_digits $BA5A", 0xBA5A, 0xBC05),
]
N = 60


def profile(a: AltirraBridge, n: int) -> dict:
    a.profile_start(mode="insns")
    run_frames(a, n)
    a.profile_stop()
    d = a.profile_dump(top=100000)
    pcs = {}
    for x in d["hot"]:
        pcs[int(x["addr"][1:], 16)] = x["insns"]
    return {name: sum(v for pc, v in pcs.items() if lo <= pc < hi) for name, lo, hi in RANGES}


def writes(a: AltirraBridge, n: int) -> dict:
    a.pokey_trace_start(200000)
    run_frames(a, n)
    a.pokey_trace_stop()
    ev = []
    while True:
        d = a.pokey_trace_read(4096)
        got = d.get("events", [])
        ev += got
        if not got:
            break
    return {"valid": d.get("valid"), "count": len(ev), "sample": ev[:40]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=6761)
    args = ap.parse_args()
    scratch = ROOT / "build" / "snd_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    proc, token = start_server(args.port, scratch / f"altirra_{args.port}")
    out = {}
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        drive = "wait:400,start:5,wait:420,fire:5,wait:240,joyfire:centre:60,joy:up:3,joyfire:centre:60"

        def go(tag: str, extra: str, pokes: list) -> None:
            a.boot(str(DEFAULT_XEX))
            run_timeline(a, drive + (("," + extra) if extra else ""), scratch)
            for addr, val in pokes:
                a.poke(addr, val)
            run_frames(a, 8)
            z = a.peek(0, 0x100)
            st = {f"${x:02X}": z[x] for x in (0x5C, 0x5D, 0x5F, 0x15, 0x16, 0x17, 0x63, 0x69)}
            out[tag] = {"state": st, "insns": profile(a, N), "pokey_writes": writes(a, 10)}
            z = a.peek(0, 0x100)
            out[tag]["state_after"] = {f"${x:02X}": z[x] for x in (0x5C, 0x5D, 0x5F, 0x15, 0x16, 0x17, 0x63, 0x69)}

        go("driving", "", [])
        go("welcome", "", [(0x3A, 0), (0x39, 0)])
        go("sorry", "", [(0x38, 0), (0x37, 0)])
        # timeout while pulled over: police_stop $C0 with a police car in slot 2, radar on
        go("sorry_while_stopped", "", [(0x17, 0xC1), (0x15, 0xC0), (0x63, 0x1E), (0x16, 0x20), (0x38, 0), (0x37, 0)])
        # WELCOME with a skid value and a radar warning active
        go("welcome_radar_skid", "", [(0x17, 0x81), (0x16, 0xF0), (0x69, 0x8F), (0x3A, 0), (0x39, 0)])
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    (ROOT / "tests" / "data" / "re_snd_tuneframes.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    tags = list(out)
    print(f"instructions executed over {N} frames:")
    print(f"{'routine':46s}" + "".join(f"{t[:14]:>16s}" for t in tags))
    for name, _, _ in RANGES:
        print(f"{name:46s}" + "".join(f"{out[t]['insns'][name]:16d}" for t in tags))
    for t in tags:
        print(t, out[t]["state"], "->", out[t]["state_after"], out[t]["pokey_writes"]["count"], "writes/10f",
              out[t]["pokey_writes"]["valid"])
    print(out["welcome"]["pokey_writes"]["sample"][:12])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
