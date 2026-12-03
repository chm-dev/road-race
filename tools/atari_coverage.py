#!/usr/bin/env python3
"""Stage 1 step 3: which Atari code runs on which screen (code coverage per phase).

Boots the XEX in its own AltirraBridgeServer (NTSC), replays input timelines and runs
the instruction profiler (`insns` mode) separately for each named phase. For every
phase it records the executed instruction addresses below $C000 (game RAM; the OS ROM
is dropped) with their instruction and cycle counts.

It also checks for self-modifying code: after each phase the live bytes of every
executed instruction are compared with the runtime-at-entry image
(assets/atari/extracted/road_race_entry_0000_bfff.bin). A mismatch means the code is
patched at run time, so a static listing of it would be wrong there.

Output: tests/data/atari_coverage.json, read by tools/disasm_trace.py as extra code roots.

Timelines use the tokens of tools/atari_snapshot.py plus `phase:NAME`, which closes the
current phase and opens a new one (text before the first phase token is not recorded).

Usage:
    python tools/atari_coverage.py                 # all runs below
    python tools/atari_coverage.py --runs drive    # one run
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, start_server  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from disasm6502 import OPS, SIZE  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

ENTRY_IMAGE = ROOT / "assets/atari/extracted/road_race_entry_0000_bfff.bin"
TOP = 20000

SHIFTS = "joyfire:centre:30,joy:up:3,joyfire:centre:57,joy:up:3,joyfire:centre:57,joy:up:3"

# Each run boots fresh. Phase names are the screens/states they cover.
RUNS = {
    "drive": ",".join([
        "phase:boot", "wait:400",
        "phase:attract", "wait:1600",
        "start:5", "phase:map", "wait:420",
        "fire:5", "phase:drive_start", "wait:240",
        "phase:drive", SHIFTS, "joyfire:centre:300", "shot:cov_drive",
        "phase:steer", "joyfire:left:90", "joyfire:right:180", "shot:cov_steer",
        "phase:brake", "joy:down:60", "shot:cov_brake",     # stick down while moving (speed > 0)
        # Phases are named after their input, not the outcome: check the shots (build/coverage_scratch/cov_*.png).
        "phase:throttle_g3", SHIFTS, "joyfire:centre:1100", "shot:cov_throttle_g3",   # braking to 0 resets the gear
        "phase:idle", "wait:600", "shot:cov_idle",
        # Out of gas / PUSH TO PUMP and gas stations: run "pump" below.
    ]),
    # Full throttle in gear 3 from the leg start: RADAR WARNING (~156 mph, $17=$81), then the police stop
    # "OK, WISE GUY!!" ($17=$C1, $15=$C0) at ~240 mph, frame ~2390 (same input as atari_state_trace map_drive).
    "police": ",".join([
        "wait:400,start:5,wait:420,fire:5,wait:240",
        "phase:to_radar", SHIFTS, "joyfire:centre:800", "shot:cov_to_radar",
        "phase:radar", "joyfire:centre:300", "shot:cov_radar",
        "phase:police_stop", "joyfire:centre:300", "shot:cov_police_stop",
    ]),
    "blown": ",".join([
        "wait:400,start:5,wait:420,fire:5,wait:240",
        "phase:rev", "joyfire:centre:300",
        "phase:blown", "wait:300,fire:5,wait:1200",
    ]),
    # Empty tank BY POKE ($23=1, $1D=0 at cruise), coast (OUT OF GAS), push with trigger taps, steer right onto the
    # gas station that spawns after the GAS ON sign (frame ~3364), refuel at the pump (FILL'ER UP?), drive off.
    # Same tokens as the spec section 5a live run; deterministic, so the station window lands at the same frames.
    "pump": ",".join([
        "wait:400,start:5,wait:420,fire:5,wait:240", SHIFTS, "joyfire:centre:300",
        "poke:23:1,poke:1D:0",
        "phase:out_of_gas", "joyfire:centre:760",
        "phase:push", ",".join(["fire:4,wait:4"] * 101),
        "phase:push_to_pump", ",".join(["joyfire:right:4,joy:right:4"] * 34), ",".join(["fire:4,wait:4"] * 20),
        "shot:cov_pump",
        "phase:refuel", "wait:600", "shot:cov_refuelled",
        "phase:leave_pump", "fire:5,joyfire:centre:120",
    ]),
    "consol": ",".join([
        "wait:400",
        "phase:standings", "select:5,wait:120",
        "phase:standings_keys", "rawkey:N:5,wait:120,rawkey:N:5,wait:90,rawkey:N:5,wait:90,rawkey:Y:5,wait:120",
        "phase:option", "option:5,wait:120,option:5,wait:120",
        "phase:option_start", "start:5,wait:420",
    ]),
}


def split_phases(timeline: str) -> list[tuple[str | None, str]]:
    out: list[tuple[str | None, str]] = [(None, "")]
    for tok in [t.strip() for t in timeline.split(",") if t.strip()]:
        if tok.startswith("phase:"):
            out.append((tok.split(":", 1)[1], ""))
        else:
            name, tl = out[-1]
            out[-1] = (name, f"{tl},{tok}" if tl else tok)
    return [p for p in out if p[1] or p[0]]


def check_smc(a: AltirraBridge, pcs: list[int], image: bytes) -> list[dict]:
    live = bytes(a.memdump(0, 0xC000))
    bad = []
    for pc in pcs:
        op = image[pc]
        n = SIZE[OPS[op][1]] if op in OPS else 1
        if live[pc:pc + n] != image[pc:pc + n]:
            bad.append({"pc": f"${pc:04X}", "image": image[pc:pc + n].hex(), "live": live[pc:pc + n].hex()})
    return bad


def run_one(a: AltirraBridge, name: str, timeline: str, image: bytes, scratch: Path) -> dict:
    a.config("video", "ntsc")
    a.boot(str(DEFAULT_XEX))
    phases = {}
    for pname, tl in split_phases(timeline):
        if pname is None:
            run_timeline(a, tl, scratch)
            continue
        a.profile_start(mode="insns")
        if tl:
            run_timeline(a, tl, scratch)
        a.profile_stop()
        d = a.profile_dump(top=TOP)
        if d["count"] >= TOP:
            raise SystemExit(f"profile dump truncated at {TOP}: raise TOP")
        hot = {}
        for h in d["hot"]:
            pc = int(h["addr"][1:], 16)
            if pc < 0xC000:
                hot[pc] = (h["insns"], h["cycles"])
        pcs = sorted(hot)
        smc = check_smc(a, pcs, image)
        z = a.peek(0, 256)
        phases[pname] = {
            "timeline": tl, "count": len(pcs), "smc": smc,
            "zp_end": bytes(z).hex(),
            "pcs": {f"{pc:04X}": list(hot[pc]) for pc in pcs},
        }
        print(f"  {name}/{pname:<16} {len(pcs):5d} PCs < $C000, smc mismatches {len(smc)}", flush=True)
    return phases


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", nargs="*", default=list(RUNS), choices=list(RUNS))
    ap.add_argument("--port", type=int, default=6620)
    ap.add_argument("--out", type=Path, default=ROOT / "tests/data/atari_coverage.json")
    args = ap.parse_args()

    image = ENTRY_IMAGE.read_bytes()
    scratch = ROOT / "build" / "coverage_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    doc = json.loads(args.out.read_text()) if args.out.exists() else {"runs": {}}
    for i, name in enumerate(args.runs):
        proc, token = start_server(args.port + i, ROOT / "build" / f"altirra_coverage_{args.port + i}")
        try:
            a = AltirraBridge.from_token_file(token)
            print(f"run {name}", flush=True)
            doc["runs"][name] = {"timeline": RUNS[name], "phases": run_one(a, name, RUNS[name], image, scratch)}
            a.quit()
        finally:
            if proc.poll() is None:
                proc.kill()
    allpcs = sorted({pc for r in doc["runs"].values() for p in r["phases"].values() for pc in p["pcs"]})
    doc["all_pcs"] = allpcs
    args.out.write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(allpcs)} distinct PCs < $C000 -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
