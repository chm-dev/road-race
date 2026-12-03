#!/usr/bin/env python3
"""Stage 1 step 5 (G1 input): which Atari RAM bytes the game actually changes, measured live.

Boots in its own AltirraBridgeServer (NTSC), replays timelines (tokens of tools/atari_snapshot.py) and dumps
$0000-$BFFF every --every frames. A byte counts as "live" when it ever differs from its value in the first dump
after boot of that run or from the runtime-at-entry image. Output: per region the number of live bytes, the
live zero-page addresses and the live ranges ($0000-$BFFF), JSON to --out.

    python -I tools/atari_ram_use.py --port 6550 --out tests/data/atari_ram_use.json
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

ENTRY_IMAGE = ROOT / "assets/atari/extracted/road_race_entry_0000_bfff.bin"
SHIFTS = "joyfire:centre:30,joy:up:3,joyfire:centre:57,joy:up:3,joyfire:centre:57,joy:up:3"
RUNS = {
    "drive": f"wait:2000,start:5,wait:420,fire:5,wait:240,{SHIFTS},joyfire:centre:3000,joyfire:left:120,"
             "joyfire:right:240,joy:down:60,wait:600",
    "standings": "wait:400,select:5,wait:120,rawkey:N:5,wait:120,rawkey:N:5,wait:90,rawkey:Y:5,wait:120,"
                 "option:5,wait:120,option:5,wait:120,start:5,wait:420",
    "finish": f"wait:400,start:5,wait:420,fire:5,wait:240,{SHIFTS},joyfire:centre:200,poke:3D:B,poke:3A:0,poke:39:3,"
              "joyfire:centre:200,wait:400,wait:300",
}
REGIONS = [("zero page", 0x0000, 0x0100), ("stack", 0x0100, 0x0200), ("OS pages 2-6", 0x0200, 0x0700),
           ("$0700-$1FFF (game RAM: screen, DL, PMG)", 0x0700, 0x2000), ("$2000-$3FFF", 0x2000, 0x4000),
           ("$4000-$7FFF", 0x4000, 0x8000), ("$8000-$BFFF", 0x8000, 0xC000)]


def ranges(mask: bytearray, lo: int, hi: int) -> list[str]:
    out, start = [], None
    for a in range(lo, hi + 1):
        on = a < hi and mask[a]
        if on and start is None:
            start = a
        elif not on and start is not None:
            out.append(f"${start:04X}" + (f"-${a - 1:04X}" if a - 1 > start else ""))
            start = None
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=6550)
    ap.add_argument("--every", type=int, default=30)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    image = ENTRY_IMAGE.read_bytes()
    mask = bytearray(0xC000)
    scratch = ROOT / "build" / "ram_use_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    for i, (name, tl) in enumerate(RUNS.items()):
        proc, token = start_server(args.port + i, ROOT / "build" / f"altirra_ramuse_{args.port + i}")
        try:
            a = AltirraBridge.from_token_file(token)
            a.config("video", "ntsc")
            a.boot(str(DEFAULT_XEX))
            run_timeline(a, "wait:300", scratch)
            first = bytes(a.memdump(0, 0xC000))
            toks = []
            for tok in [t for t in tl.split(",") if t]:
                p = tok.split(":")
                if p[0] in ("wait", "joyfire", "joy") and int(p[-1]) > args.every:
                    n = int(p[-1])
                    while n > 0:
                        toks.append(":".join(p[:-1] + [str(min(n, args.every))])); n -= args.every
                else:
                    toks.append(tok)
            for tok in toks:
                run_timeline(a, tok, scratch)
                cur = bytes(a.memdump(0, 0xC000))
                for x in range(0xC000):
                    if cur[x] != first[x] or cur[x] != image[x]:
                        mask[x] = 1
            print(f"run {name}: {sum(mask)} live bytes so far", flush=True)
            a.quit()
        finally:
            if proc.poll() is None:
                proc.kill()
    doc = {"runs": RUNS, "regions": {n: sum(mask[lo:hi]) for n, lo, hi in REGIONS},
           "zp_live": [f"${x:02X}" for x in range(0x100) if mask[x]],
           "ranges": ranges(mask, 0, 0xC000)}
    for n, v in doc["regions"].items():
        print(f"{n:<42} {v:6d}")
    if args.out:
        args.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
