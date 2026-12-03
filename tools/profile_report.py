#!/usr/bin/env python3
"""Summarise one or more tools/atari_profile.py JSON files for docs/FEASIBILITY.md.

Usage: python tools/profile_report.py tests/data/atari_profile_*.json
Buckets frames by speed and road curvature (bottom minus top road offset, bytes),
prints peaks of the DMA-free logic cost, and the top-N worst frames.
"""
import json
import sys

FRAME = 29868


def curv(f):
    """Curvature proxy: spread of the coarse LMS offsets (bytes). 12 = straight road in
    screenshots, 24 = sharp bend; the fine curve shape is Stage 3 RE."""
    o = f.get("road_off") or []
    return (max(o) - min(o)) if o else -1


def row(name, fs):
    if not fs:
        return f"| {name} | 0 | | | | |"
    lu = sorted(f["logic_u"] for f in fs if f.get("logic_u") is not None)
    tot = sorted((f["logic_u"] + f["int_u"] + (f.get("dli_tail_u") or 0)) for f in fs if f.get("logic_u") is not None)
    ye = max(f["y_end"] for f in fs)
    return (f"| {name} | {len(fs)} | {lu[len(lu) // 2]} | {lu[-1]} | {tot[-1]} | {ye} |")


def main():
    for path in sys.argv[1:]:
        d = json.load(open(path))
        fs = d["frames"]
        print(f"\n## {path}  scenario={d['scenario']} weave={d.get('weave')}")
        print(f"summary: overrun={d['summary']['overrun_frames']} dli_in_logic={d['summary']['dli_in_logic_frames']} "
              f"hist_missing={d['summary']['hist_missing_frames']}")
        print("| bucket | frames | logic_u p50 | logic_u max | logic+VBI+DLI-tail max | latest logic end (beam line) |")
        print("|---|---|---|---|---|---|")
        print(row("all", fs))
        for lo, hi in ((0, 1), (1, 20), (20, 40), (40, 256)):
            print(row(f"speed $5F {lo}-{hi - 1}", [f for f in fs if lo <= (f["speed"] or 0) < hi]))
        for lo, hi in ((-1, 0), (0, 13), (13, 21), (21, 99)):
            print(row(f"road spread {lo}..{hi - 1}", [f for f in fs if lo <= curv(f) < hi]))
        worst = sorted(fs, key=lambda f: -(f.get("logic_u") or 0))[:5]
        print("worst:", [(f["t"], f["logic_u"], f["speed"], f["gear"], curv(f), f["y_end"]) for f in worst])
        sp = [f["speed"] for f in fs]
        cv = [curv(f) for f in fs]
        print(f"speed range {min(sp)}..{max(sp)}  curvature range {min(cv)}..{max(cv)}")


if __name__ == "__main__":
    main()
