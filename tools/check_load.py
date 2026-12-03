#!/usr/bin/env python3
"""Check tools/dump_xex.py's images against the running original (AltirraBridge, NTSC).

Boots the XEX, breaks at INIT $2450 and diffs live RAM against road_race_mem_0000_bfff.bin
(covered bytes only), then breaks at the game entry $A010 and diffs against
road_race_entry_0000_bfff.bin. Prints mismatching ranges and writes a JSON report.

Usage:
    python tools/check_load.py [--port 6601]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, start_server  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

EXTRACTED = ROOT / "assets" / "atari" / "extracted"


def run_to(a: AltirraBridge, pc: int, max_cycles: int = 200_000_000) -> int:
    """Run until the CPU stops at a breakpoint on pc; return cycles spent."""
    bid = a.bp_set(pc)
    spent = 0
    while spent < max_cycles:
        a.cycles(1_000_000)
        a.clock()
        spent += 1_000_000
        if int(a.regs()["PC"].lstrip("$"), 16) == pc:
            a.bp_clear(bid)
            return spent
    a.bp_clear(bid)
    raise SystemExit(f"never reached ${pc:04X}")


def diff(live: bytes, img: bytes, mask: bytes) -> list[dict]:
    out, i = [], 0
    while i < len(img):
        if mask[i] and live[i] != img[i]:
            j = i
            while j + 1 < len(img) and mask[j + 1] and live[j + 1] != img[j + 1]:
                j += 1
            out.append({"range": f"${i:04X}-${j:04X}", "bytes": j - i + 1,
                        "live_head": live[i:min(j + 1, i + 8)].hex(), "image_head": img[i:min(j + 1, i + 8)].hex()})
            i = j + 1
        else:
            i += 1
    return out


def check(a: AltirraBridge, stem: str, lo: int = 0, hi: int = 0xC000) -> dict:
    img = (EXTRACTED / f"road_race_{stem}_0000_bfff.bin").read_bytes()
    mask = bytearray((EXTRACTED / f"road_race_{stem}_0000_bfff.mask").read_bytes())
    for k in range(0, lo):
        mask[k] = 0
    live = bytes(a.memdump(0, 0xC000))
    d = diff(live, img, mask)
    return {"image": stem, "covered_bytes": sum(mask), "mismatch_bytes": sum(x["bytes"] for x in d), "mismatches": d,
            "live_0400_044F": live[0x400:0x450].hex()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=6601)
    ap.add_argument("--out", type=Path, default=ROOT / "tests" / "data" / "atari_load_check.json")
    args = ap.parse_args()

    proc, token = start_server(args.port, ROOT / "build" / "altirra_check_load")
    report: dict = {}
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(DEFAULT_XEX))
        report["init_2450_cycles_upper_bound_1M"] = run_to(a, 0x2450)
        report["at_init_2450"] = check(a, "mem")
        report["init_2450_regs"] = a.regs()
        report["entry_cycles_after_init_upper_bound_1M"] = run_to(a, 0xA010)
        report["at_entry_a010"] = check(a, "entry")
        report["entry_regs"] = a.regs()
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()

    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for key in ("at_init_2450", "at_entry_a010"):
        r = report[key]
        print(f"{key}: {r['mismatch_bytes']} of {r['covered_bytes']} covered bytes differ")
        for m in r["mismatches"][:20]:
            print(f"   {m['range']} ({m['bytes']}) live={m['live_head']} image={m['image_head']}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
