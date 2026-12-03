#!/usr/bin/env python3
"""Stage 0: how many bytes of each Atari display region change per frame while driving.

Same boot / input replay as tools/atari_profile.py.  At every logic start ($A272)
the display regions are read and compared with the previous frame.  This says
which Atari screen data the game logic rewrites each frame, i.e. what a NES port
would have to stream through VRAM (bitmaps) or rebuild in OAM (PMG).

Usage: python tools/atari_screen_writes.py --frames 300 --out tests/data/atari_screen_writes.json
"""
import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import atari_profile as ap  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

REGIONS = {                      # name: (start, length) - from the driving display list at $0A00
    "road_bitmap": (0x2C00, 0x1400),     # road LMS targets $2C1A..$3F4E (+48)
    "horizon": (0x2267, 13 * 48),        # 13 mode-E lines, one LMS
    "pmg_players_missiles": (0x0B00, 0x500),  # PMBASE $08, single-line: missiles $0B00, players $0C00-$0FFF
    "display_list": (0x0A00, 0x100),
    "dashboard_text": (0x751A, 4 * 48),
    "message_line": (0x978B, 48),
}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--frames", type=int, default=300)
    p.add_argument("--port", type=int, default=6522)
    p.add_argument("--weave", type=int, default=0)
    p.add_argument("--out", required=True)
    args = p.parse_args()
    logdir = Path(tempfile.gettempdir()) / f"altirra-writes-{os.getpid()}"
    proc, token = ap.start_server(args.port, logdir)
    try:
        a = AltirraBridge.from_token_file(token)
        ap.boot(a, ap.DEFAULT_XEX)
        ap.to_drive(a)
        bp = a.bp_set(ap.PC_LOGIC_START)
        prev = None
        per = {k: [] for k in REGIONS}
        speeds = []
        for t in range(args.frames + 1):
            d, f = ap.drive_input(t, args)
            a.joy(0, d, fire=f)
            a.cycles(4 * ap.FRAME_CYCLES)
            c = a.clock()
            if c.get("step_completed"):
                raise RuntimeError("lost the main loop")
            cur = {k: a.peek(s, n) for k, (s, n) in REGIONS.items()}
            speeds.append(a.peek(ap.ZP_SPEED, 1)[0])
            if prev is not None:
                for k in REGIONS:
                    per[k].append(sum(1 for x, y in zip(prev[k], cur[k]) if x != y))
            prev = cur
            a.bp_clear(bp); a.cycles(1); a.clock(); bp = a.bp_set(ap.PC_LOGIC_START)
        out = {}
        for k, v in per.items():
            vs = sorted(v)
            out[k] = {"p50": vs[len(vs) // 2], "p95": vs[int(len(vs) * 0.95)], "max": vs[-1],
                      "mean": round(statistics.fmean(vs), 1), "frames_changed": sum(1 for x in v if x)}
            print(f"{k:>22}: {out[k]}")
        Path(args.out).write_text(json.dumps({"frames": args.frames, "weave": args.weave, "regions": {
            k: [f"${s:04X}", n] for k, (s, n) in REGIONS.items()}, "summary": out, "per_frame": per,
            "speed": speeds[1:]}, separators=(",", ":")))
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
