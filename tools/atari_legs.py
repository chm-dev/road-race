#!/usr/bin/env python3
"""Stage 1: decode the map leg table from the runtime-at-entry image (static game data, spec section 5d).

Per city (25 + the route-4 name entries 25 "U.S.", 26 "TOUR"): the 8 stick directions (map_stick_dirs $910E) ->
city_to, hazard $32 (bits 5-7 of the $8600 row), terrain (bits 4-7 of the $8700 row; $30 = terrain + 8),
leg miles (tab_86E1:tab_87C8, BCD x10) and time allowance (tab_87D8:tab_87E8, BCD h:mm), and the map status line.

    python -I tools/atari_legs.py [--out tests/data/atari_legs.json]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGE = ROOT / "assets/atari/extracted/road_race_entry_0000_bfff.bin"
HAZARD = {0: None, 1: "ROAD CONDEMNED", 2: "RAIN", 3: "STEERING TEST", 4: "ROAD CONSTRUCTION"}
TERRAIN = {5: "SNOW", 6: "FOG"}


def scr(c: int) -> str:
    c &= 0x7F
    return chr(c + 0x20) if c < 0x40 else chr(c - 0x40) if c < 0x60 else chr(c)


def city_name(d: bytes, x: int) -> str:
    p = 0x8800 | d[0x95AD + x]
    s = scr(d[p] & 0x3F)
    i = p + 1
    while len(s) < 20:
        s += scr(d[i])
        if d[i] & 0x80:
            break
        i += 1
    return s.strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "tests/data/atari_legs.json")
    args = ap.parse_args()
    d = IMAGE.read_bytes()
    names = [city_name(d, x) for x in range(27)]
    dirs = d[0x910E:0x9116]
    legs, pairs = [], set()
    for x in range(25):
        row = d[0x86C8 + x]
        for y in range(8):
            a, b = d[0x8600 + row + y], d[0x8700 + row + y]
            to, haz, terr, di = a & 0x1F, a >> 5, b >> 4, b & 0x0F
            if to == x or a == 0:
                continue                 # direction blocked
            line = haz + 9 if haz else (terr + 3 if terr >= 5 else 0)
            legs.append({"from": x, "from_name": names[x], "dir": y, "stick": f"${dirs[y]:X}", "to": to,
                         "to_name": names[to], "hazard": haz, "hazard_name": HAZARD.get(haz), "terrain": terr,
                         "terrain_name": TERRAIN.get(terr), "miles": f"{d[0x86E1 + di]:X}{d[0x87C8 + di]:02X}"[:-1],
                         "allowance": f"{d[0x87D8 + di]:X}:{d[0x87E8 + di]:02X}", "status_line": line})
            pairs.add(tuple(sorted((x, to))))
    doc = {"cities": names, "pairs": len(pairs), "legs": legs}
    args.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    for leg in legs:
        if leg["hazard"] or leg["terrain_name"]:
            print(f"{leg['from_name']:>14} -> {leg['to_name']:<14} {leg['hazard_name'] or leg['terrain_name']}")
    print(f"{len(legs)} legs, {len(pairs)} city pairs -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
