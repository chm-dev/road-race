#!/usr/bin/env python3
"""Stage 1 leftover: decode the default standings (opposing field) of the 4 routes from the entry image.

Format (static, sub_846D / sub_81BD / final_standings_check, spec section 5i): one 256-byte page per route at
$7B00 + route*$100 (route 1 $7C00 ... route 4 U.S. Tour $7F00); 10 records of 25 bytes at offsets
tab_96B6 = 0, $19, ... $E1 (bytes $FA-$FF unused). Record: name 17 bytes (Atari internal screen code, bit7 set,
$80 = blank), date 2 bytes BCD (month, day), total miles 3 bytes BCD ($6E-$70 copy), ET 3 bytes BCD
(hours hi, hours lo, minutes; $71-$73 copy). Rows are sorted by ET ascending (the rank compare uses ET only,
on every route).

    python -I tools/atari_standings.py [--image assets/atari/extracted/road_race_entry_0000_bfff.bin]
        [--ram some_ram_dump.bin] -> tests/data/atari_standings.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROUTES = {1: "Los Angeles -> New York", 2: "Seattle -> Miami", 3: "San Francisco -> Washington", 4: "U.S. Tour"}
REC, ROWS = 25, 10


def internal_to_text(b: int) -> str:
    c = b & 0x7F
    if c < 0x40:
        return chr(c + 0x20)
    if c < 0x60:
        return chr(c - 0x40) if c - 0x40 >= 0x20 else "?"
    return chr(c)


def bcd(bs: bytes) -> str:
    return "".join(f"{x:02X}" for x in bs)


def decode(mem: bytes, base: int = 0) -> dict:
    out = {}
    for r in (1, 2, 3, 4):
        page = 0x7B00 + r * 0x100 - base
        rows = []
        for i in range(ROWS):
            rec = mem[page + i * REC: page + (i + 1) * REC]
            miles, et = bcd(rec[19:22]), bcd(rec[22:25])
            rows.append({
                "name": "".join(internal_to_text(x) for x in rec[:17]).rstrip(),
                "date": f"{rec[17]:02X}/{rec[18]:02X}",
                "miles": int(miles.lstrip("0") or "0"),
                "et": f"{et[1:4]}:{et[4:]}",
                "et_minutes": int(et[:4]) * 60 + int(et[4:]),
                "raw": rec.hex(),
            })
        sorted_ok = all(rows[i]["et_minutes"] <= rows[i + 1]["et_minutes"] for i in range(ROWS - 1))
        out[str(r)] = {"route": ROUTES[r], "page": f"${0x7B00 + r * 0x100:04X}", "sorted_by_et": sorted_ok,
                       "tail_FA_FF": mem[page + 0xFA: page + 0x100].hex(), "rows": rows}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", type=Path, default=ROOT / "assets/atari/extracted/road_race_entry_0000_bfff.bin")
    ap.add_argument("--ram", type=Path, help="decode a $0000-$BFFF RAM dump instead (e.g. atari_snapshot *_ram.bin)")
    ap.add_argument("--out", type=Path, default=ROOT / "tests/data/atari_standings.json")
    args = ap.parse_args()
    mem = (args.ram or args.image).read_bytes()
    res = {"source": str((args.ram or args.image).relative_to(ROOT)).replace("\\", "/"),
           "record_bytes": REC, "rows_per_route": ROWS, "routes": decode(mem)}
    args.out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    for r, v in res["routes"].items():
        print(f"route {r} {v['route']} {v['page']} sorted_by_et={v['sorted_by_et']}")
        for row in v["rows"]:
            print(f"   {row['name']:<17} {row['date']}  {row['miles']:>6} mi  ET {row['et']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
