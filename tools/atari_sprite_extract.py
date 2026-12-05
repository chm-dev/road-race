#!/usr/bin/env python3
"""Stage 5 step 3: extract the Atari PMG art and colour tables -> assets/atari/extracted/sprites/ (docs/STAGE5_SPRITES_RE.md).

Straight from the entry load image (assets/atari/extracted/road_race_entry_0000_bfff.bin); nothing redrawn.
With captures (tests/data/re_sprites_*.json.gz) it also records, per shape page and band, the source rows the
shape copy $B55B actually showed for an occupied band (so the per-band shape slices are measured, not guessed).

    python -I tools/atari_sprite_extract.py [captures...]
Outputs: shape_page_XX.bin/.png (16 pages $90-$9F, 256 rows, row 0 at the bottom of the PNG = memory order
reversed, because the copy walks the page downward as the beam goes down), traffic_<attr>_band<k>.png (the
measured slices, P2 over P3 in two grey levels, top row = first displayed line), player_car.bin/.png,
wheels.bin, cloud.bin/.png, roadside_<type>_a<approach>.bin/.png, colour_tables.json, index.json.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sprite_model as sm  # noqa: E402

OUT = sm.ROOT / "assets" / "atari" / "extracted" / "sprites"
IMG = sm.IMAGE


def png(path: Path, rows: list[list[int]], scale: int = 4) -> None:
    """rows of palette indices 0..3 -> greyscale PNG (0 transparent-black, 1 dark, 2 mid, 3 white)."""
    from PIL import Image
    h, w = len(rows), max((len(r) for r in rows), default=1)
    im = Image.new("RGB", (w * scale, max(h, 1) * scale))
    lv = [(0, 0, 0), (90, 90, 90), (170, 170, 170), (255, 255, 255)]
    px = im.load()
    for y, r in enumerate(rows):
        for x, v in enumerate(r):
            for dy in range(scale):
                for dx in range(scale):
                    px[x * scale + dx, y * scale + dy] = lv[v]
    im.save(path)


def bits(b: int) -> list[int]:
    return [(b >> (7 - i)) & 1 for i in range(8)]


def measured_slices(paths: list[Path]) -> dict:
    """(P2 page, band) -> sorted P2 source offsets shown in an occupied, on-screen band (non-zero rows only)."""
    sl = defaultdict(set)
    for p in paths:
        prev = None
        for r in sm.records(sm.load(p)):
            if "zi" in r and prev is not None:
                z = r["zi"]
                m = sm.mem_with(z, prev["pd"], prev["s9b"], prev["s9f"])
                info = sm.shape_copy(m)
                for beam, band, s2, s3 in info.get("rows", []):
                    if band > 6 or not z[0x62 + band] or not r["zo"][0x43 + band]:
                        continue
                    if m[s2] or m[s3]:
                        sl[(s2 >> 8, band)].add(s2 & 0xFF)
            prev = r
    return {k: sorted(v) for k, v in sl.items()}


def main() -> int:
    paths = [Path(a) for a in sys.argv[1:]] or sorted(sm.DATA.glob("re_sprites_*.json.gz"))
    OUT.mkdir(parents=True, exist_ok=True)
    index = {"source": "assets/atari/extracted/road_race_entry_0000_bfff.bin (entry load image)", "files": {}}
    # ---- shape pages $90-$9F
    roles = {}
    for attr in (0x9B, 0x97, 0x99):
        roles.setdefault(attr, []).append(f"day P2 attr ${attr:02X}")
        roles.setdefault(attr - 1, []).append(f"day P3 attr ${attr:02X}")
        roles.setdefault(attr - 6, []).append(f"night/fog P2 attr ${attr:02X}")
        roles.setdefault(attr - 7, []).append(f"night/fog P3 attr ${attr:02X}")
    for attr, legs in ((0x9F, "hazard $32=1/2 (condemned, rain)"), (0x9D, "hazard $32=3/4 (steering, construction)"),
                       (0x9C, "hazard $32=0 unused (tab_91C5[0], never read)")):
        roles.setdefault(attr, []).append(f"P2 {legs}")
        roles.setdefault(attr - 1, []).append(f"P3 {legs}")
    for pg in range(0x90, 0xA0):
        data = IMG[pg * 256:pg * 256 + 256]
        (OUT / f"shape_page_{pg:02X}.bin").write_bytes(data)
        png(OUT / f"shape_page_{pg:02X}.png", [bits(data[o]) for o in range(255, -1, -1)], 3)
        index["files"][f"shape_page_{pg:02X}"] = {"addr": f"${pg:02X}00", "roles": roles.get(pg, ["not a shape page"])}
    # ---- measured traffic slices per attribute and band
    sl = measured_slices(paths) if paths else {}
    slices = {}
    for (pg, band), offs in sorted(sl.items()):
        lo, hi = offs[0], offs[-1]
        rows = []
        for o in range(hi, lo - 1, -1):                    # top displayed line = highest offset
            a, b = bits(IMG[pg * 256 + o]), bits(IMG[(pg - 1) * 256 + o])
            rows.append([3 if x else (1 if y else 0) for x, y in zip(a, b)])
        name = f"traffic_p{pg:02X}_band{band}"
        png(OUT / f"{name}.png", rows, 6)
        slices[name] = {"p2": f"${pg:02X}{hi:02X}..${pg:02X}{lo:02X}", "p3": f"${pg - 1:02X}{hi:02X}..${pg - 1:02X}{lo:02X}",
                        "rows": hi - lo + 1, "tab_911F": f"${IMG[0x911F + band]:02X}", "offsets_seen": len(offs)}
    index["traffic_slices_measured"] = slices
    # ---- player car, wheels, cloud
    p1 = IMG[sm.CAR_P1:sm.CAR_P1 + 13]; p0 = IMG[sm.CAR_P0:sm.CAR_P0 + 13]
    (OUT / "player_car.bin").write_bytes(p0 + p1)
    png(OUT / "player_car.png", [[2 if x else (1 if y else 0) for x, y in zip(bits(a), bits(b))] for a, b in zip(p0, p1)], 8)
    index["files"]["player_car"] = {"P0": "$8CD9 x13 -> lines 170-182 (COLPM0: 0 day / 2 night)",
                                    "P1": "$8CCC x13 -> lines 170-182 (COLPM1 $86)", "bin": "P0 13 bytes then P1 13 bytes",
                                    "size": "double (SIZEP0/1 $11): 16 colour clocks", "png": "P0 mid grey over P1 dark"}
    (OUT / "wheels.bin").write_bytes(IMG[0x947B:0x9487])
    index["files"]["wheels"] = {"addr": "$947B (3 x 4 bytes, 3 used)", "use": "P0 lines 180-182 = $94xx[tab_9626[Y]], Y 0..2; "
                                "line 172 = $BD (Y=1) / $3C on a step"}
    cl = IMG[sm.CLOUD:sm.CLOUD + 9]
    (OUT / "cloud.bin").write_bytes(cl)
    png(OUT / "cloud.png", [bits(b) for b in cl], 8)
    index["files"]["cloud"] = {"addr": "$10E6 x9", "use": "P0 lines 70-78 and P1 lines 71-79 (sub_83B7), x $31 / $31+$70"}
    # ---- roadside missile shapes: type t, approach a: 17 bytes at tab_86F1[t]:tab_87F8[a], top row first
    rs = {}
    for t in range(9):
        for a in range(6):
            src = IMG[0x86F1 + t] << 8 | IMG[0x87F8 + a]
            data = IMG[src:src + 17]
            name = f"roadside_t{t}_a{a}"
            (OUT / f"{name}.bin").write_bytes(data)
            w = 2 if IMG[0x10F6 + t] and a < 2 else 1      # SIZEM: tab_9F58[a] (= tab_10F6[t] for a 0-1, else 0)
            rows = []
            for b in data:
                row = []
                for k in (3, 2, 1, 0):                     # missile 3 is the leftmost ($2D), then M2, M1, M0
                    for bit in (1, 0):
                        row += [3 if b >> (2 * k + bit) & 1 else 0] * w
                rows.append(row)
            png(OUT / f"{name}.png", rows, 6)
            rs[name] = {"addr": f"${src:04X}", "sizem": f"${(IMG[0x10F6 + t] if a < 2 else 0):02X}"}
    index["roadside"] = rs
    index["roadside_note"] = ("type t = $21 (0 rare day object, 1 R < $10, 2 gas station due every 10 miles, 3-8 terrain scenery = $30-6), "
                              "approach a = $2E (0 near .. 5 far); 17 rows written at missile line $B4 - row; "
                              "M3 at $2D, M2/M1/M0 at +k*tab_9F54[SIZEM&3]; colour COLPF3 = $22 (tab_9116[t], t=3 random)")
    # ---- colour / size tables
    def tab(a, n):
        return " ".join(f"{b:02X}" for b in IMG[a:a + n])
    colours = {
        "band_colpm2_ptr_hi tab_1046[$32]": tab(0x1046, 5), "band_colpm2_ptr_lo tab_104B[$32]": tab(0x104B, 5),
        "band_colpm2 $32=0": "= obj type $62-$68 (pointer $0062)", "band_colpm2 $32=1,2 tab_10C6": tab(0x10C6, 7),
        "band_colpm2 $32=3,4 tab_91B7": tab(0x91B7, 7),
        "colpm3 night tab_1056[$32]": tab(0x1056, 5), "colpm3 day tab_105B[$32]": tab(0x105B, 5),
        "colpm3 fog / snow-night": "04", "colpm0 car": "00 day / 02 night", "colpm1 car": "86",
        "horizon objects COLPM0/1 (VBI)": "02 fog / 0D day / 09 night",
        "roadside colour tab_9116[type]": tab(0x9116, 9) + " (type 3: RANDOM & F0 | 08; night 04)",
        "roadside sizem tab_10F6[type]": tab(0x10F6, 9), "sizem_tab $9F58[approach]": tab(0x9F58, 8),
        "missile spacing $9F54[SIZEM&3]": tab(0x9F54, 4), "band_size_tab $9B5A (init)": tab(0x9B5A, 7),
        "shape attr sub_83EF tab_9127[R&3]": tab(0x9127, 4), "hazard attr tab_91C5[$32]": tab(0x91C5, 5),
        "shape base tab_911F[band]": tab(0x911F, 8), "roadside clear top tab_10AA[approach]": tab(0x10AA, 6),
        "roadside shape page tab_86F1[type]": tab(0x86F1, 9), "roadside shape lo tab_87F8[approach]": tab(0x87F8, 6),
        "blink $993A (VBI $BF7A)": "C3 when frame_ctr bit1 else 00",
    }
    (OUT / "colour_tables.json").write_text(json.dumps(colours, indent=1))
    (OUT / "index.json").write_text(json.dumps(index, indent=1))
    print(f"{len(list(OUT.iterdir()))} files -> {OUT}; measured slices: {len(slices)}")
    for k, v in slices.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
