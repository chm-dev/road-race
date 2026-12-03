#!/usr/bin/env python3
"""Stage 1 step 5: POKEY sound capture in real play (AUDF1-4, AUDC1-4 incl. distortion bits, AUDCTL).

Boots in its own AltirraBridgeServer (NTSC), replays a timeline (tokens of tools/atari_snapshot.py plus
`mark:NAME` to label the following frames) one frame at a time and reads `pokey()` after every frame.
Prints the frames where an audio register changed and writes every frame to --out (JSON).

    python -I tools/atari_pokey_capture.py --port 6551 --timeline "wait:400,start:5,mark:map,wait:420" --out x.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, start_server  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

AUD = re.compile(r"^(AUD[FC][1-4]|AUDCTL)$", re.I)


def flat(d, pre=""):
    out = {}
    for k, v in (d.items() if isinstance(d, dict) else []):
        if isinstance(v, dict):
            out.update(flat(v, f"{pre}{k}."))
        else:
            out[f"{pre}{k}"] = v
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=6551)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--keys", action="store_true", help="print the pokey() keys once and stop")
    args = ap.parse_args()
    scratch = ROOT / "build" / "pokey_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    proc, token = start_server(args.port, ROOT / "build" / f"altirra_pokey_{args.port}")
    frames, mark, frame, last = [], "boot", 0, None
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(DEFAULT_XEX))
        if args.keys:
            run_timeline(a, "wait:300", scratch)
            print(json.dumps(a.pokey(), indent=1)[:3000])
            a.quit()
            return 0
        for tok in [t.strip() for t in args.timeline.split(",") if t.strip()]:
            p = tok.split(":")
            if p[0] == "mark":
                mark = p[1]; continue
            n = int(p[-1]) if p[0] in ("wait", "fire", "joy", "joyfire", "start", "select", "option", "rawkey") else 0
            if n == 0:
                run_timeline(a, tok, scratch); continue
            if p[0] in ("wait",):
                steps = [f"wait:1"] * n
            elif p[0] in ("joy", "joyfire"):
                a.joy(0, p[1], fire=(p[0] == "joyfire")); steps = ["wait:1"] * n
            else:
                steps = [tok]
            for s in steps:
                run_timeline(a, s, scratch)
                frame += int(s.split(":")[-1])
                f = flat(a.pokey())
                aud = {k.split(".")[-1].upper(): v for k, v in f.items() if AUD.match(k.split(".")[-1])}
                frames.append({"frame": frame, "mark": mark, **aud})
                if aud != last:
                    print(frame, mark, " ".join(f"{k}={v}" for k, v in sorted(aud.items())), flush=True)
                    last = aud
            if p[0] in ("joy", "joyfire"):
                a.joy(0, "centre", fire=False)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    if args.out:
        args.out.write_text(json.dumps(frames, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
