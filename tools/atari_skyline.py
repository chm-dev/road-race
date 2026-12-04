#!/usr/bin/env python3
"""Per-city skylines and per-terrain mesa strips of the horizon bitmap (static RE + check against the traces).

Static facts (docs/atari_disasm_*.txt):
  sub_80FC ($80FC, called at warm_start $A132 and at the leg start $BA0F) runs 10 block copies Y = 9..0 into the
  road bitmap: source ($A7/$A8) = tab_9443/tab_9543[Y], destination = tab_9243/tab_9343[Y], row width - 1 =
  tab_9143[Y], byte count = tab_9043[Y]; the source is read from its LAST byte down, rows are filled right to left,
  top to bottom (dest += $30), so the source block is stored bottom row first.
    Y 0..7: mesa strip, 8 copies of one 6-byte x 13-row block (24 px) at $2266 + 6Y.
    Y 8, 9: skyline halves, 14 bytes x 18 rows each, at $27B2 (cols 2-15) and $27C0 (cols 16-29) = rows 41-58,
            px 8-119.
  map_start_drive ($B9E4-$BA0D) patches the sources before the call:
    skyline left  = tab_6F81[city_to]:tab_6F9A[city_to], right = tab_6FB3[city_to]:tab_6FCC[city_to]
    mesa          = tab_6FE4[Y]:tab_6FEA[Y], Y = $A8 >> 4 (terrain = Y + 8 -> $30)
  then $24D6-$24E6 = tab_973A[terrain] (ground strip, $BA12-$BA1D).
  VBI $BE83-$BECB (when $33 != 8): COLPF0 ($13) = tab_4592[city_to], COLPF1 = tab_45AB, COLPF2 = tab_45C4; night
  (ground colour 0 or 6): tab_45DD / tab_45F6 / tab_460F; fog (terrain $0E): all 4.

Check: rebuilding the bitmap of every recorded trace from ONE base bitmap + these copies must give that trace's
bitmap byte for byte (the traces were recorded live in Altirra, tests/data/road_trace_*.json.gz).

    python -I tools/atari_skyline.py            # extract + check + option-A budget -> assets, tests/data, shots
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import road_model as rm  # noqa: E402
from road_bitmap import clear_markings  # noqa: E402
from road_validate import load  # noqa: E402
import city_skyline as CS  # noqa: E402   (layout model of docs/CITY_SKYLINE.md, imported, not edited)

ROOT = rm.ROOT
OUT = ROOT / "assets" / "atari" / "extracted"
DATA = ROOT / "tests" / "data"
SHOTS = ROOT / "shots" / "city" / "per_city"
IMG = rm.load_image()
LEGS = json.loads((DATA / "atari_legs.json").read_text(encoding="utf-8"))
CITIES = LEGS["cities"][:25]
BASE = OUT / "road_bitmap_2000_3fff.bin"          # cleared bitmap of the `day` trace

SKY_ROW0, SKY_ROWS, SKY_COL0, SKY_BYTES = 41, 18, 2, 28   # skyline block: rows 41-58, bytes 2-29 (px 8-119)
S0_SKY = 83                                               # docs/CITY_SKYLINE.md option A skyline alignment
ROW_BUDGET = 12                                           # A's horizon area: 12 pixel rows (11 circles + blank)


def blit(mem: bytearray, src: int, dst: int, width_m1: int, count: int) -> None:
    """sub_80FC inner loops $811F-$813E, carry-exact (count = tab_9043 value, X pre-decremented)."""
    x = count
    while True:
        y = width_m1
        while True:
            x = (x - 1) & 0xFF
            if x == 0xFF:
                return
            mem[(dst + y) & 0xFFFF] = IMG[(src + x) & 0xFFFF]
            y -= 1
            if y < 0:
                break
        dst += 0x30


def tab(a: int, i: int) -> int:
    return IMG[a + i]


def sky_src(city: int) -> tuple[int, int]:
    return (tab(0x6F81, city) << 8 | tab(0x6F9A, city), tab(0x6FB3, city) << 8 | tab(0x6FCC, city))


def mesa_src(y: int) -> int:
    return tab(0x6FE4, y) << 8 | tab(0x6FEA, y)


def build(base: bytes, terrain_y: int | None, city: int | None) -> bytearray:
    """bitmap $2000-$3FFF after map_start_drive's sub_80FC + ground strip, from a base bitmap."""
    mem = bytearray(0x10000)
    mem[0x2000:0x4000] = base
    for y in range(9, -1, -1):
        if y >= 8:
            if city is None:
                continue
            src = sky_src(city)[y - 8]
        else:
            if terrain_y is None:
                continue
            src = mesa_src(terrain_y)
        dst = tab(0x9343, y) << 8 | tab(0x9243, y)
        blit(mem, src, dst, tab(0x9143, y), tab(0x9043, y))
    if terrain_y is not None:
        v = IMG[0x973A + terrain_y + 8]
        for i in range(17):
            mem[0x24D6 + i] = v
    return mem[0x2000:0x4000]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def unpack(block: bytes, width_bytes: int) -> np.ndarray:
    a = np.frombuffer(block, np.uint8).reshape(-1, width_bytes)
    out = np.zeros((a.shape[0], width_bytes * 4), np.uint8)
    for k in range(4):
        out[:, k::4] = (a >> (6 - 2 * k)) & 3
    return out


def atari_rgb() -> list[tuple[int, int, int]]:
    pal = json.loads((DATA / "palette_map.json").read_text(encoding="utf-8"))["atari_palette"]["rgb"]
    return [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in pal]


# ----------------------------------------------------------------------------- check against the live traces
def check_traces() -> list[dict]:
    base = BASE.read_bytes()
    res = []
    for p in sorted(DATA.glob("road_trace_*.json.gz")):
        doc = load(p)
        bm = bytes(clear_markings(bytearray(bytes.fromhex(doc["base_bitmap"]))))
        zg = bytes.fromhex(doc["frames"][0]["zg"])
        terr, city = zg[0x30], zg[0x3D]
        rebuilt = build(base, terr - 8, city)
        diff = [0x2000 + i for i in range(0x2000) if rebuilt[i] != bm[i]]
        res.append({"trace": p.name, "terrain": f"${terr:02X}", "city_to": city, "city_to_name": CITIES[city],
                    "city_from": zg[0x3C], "city_from_name": CITIES[zg[0x3C]] if zg[0x3C] < 25 else None,
                    "skyline_src": [f"${a:04X}" for a in sky_src(city)], "mesa_src": f"${mesa_src(terr - 8):04X}",
                    "bytes_differ_after_rebuild": len(diff),
                    "differ_ranges": [f"${diff[0]:04X}-${diff[-1]:04X}"] if diff else []})
        print(f"{p.name:<34} terrain ${terr:02X} -> {CITIES[city]:<13} rebuilt vs live: {len(diff)} bytes differ")
    return res


# ----------------------------------------------------------------------------- option-A budget (CITY_SKYLINE.md)
def bv_of(bm: bytes) -> np.ndarray:
    return CS.L.unpack_bitmap(bm)


def tileset(rows: list[np.ndarray]) -> set:
    n = len(rows)
    tr = (n + 7) // 8
    img = np.zeros((tr * 8, 512), np.uint8)
    for i, r in enumerate(rows):
        img[i] = r
    return {img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes() for ty in range(tr) for tx in range(64)}


def sky_budget(bv: np.ndarray, s0: int = S0_SKY) -> dict:
    ext = CS.content_extent(bv, 192 * 40, 192 * 64)
    if ext[0] is None:
        return {"content": None}
    circ = CS.Circles(s0, ext)
    rows = CS.circle_rows(bv, circ)
    t = CS.count_tiles(rows)
    return {"content_linear": list(ext), "content_rows": [ext[0] // 192, ext[1] // 192], "circles_k": [circ.kmin, circ.kmax],
            "pixel_rows": t["pixel_rows"], "tile_rows": t["tile_rows"], "unique_tiles": t["unique_tiles"],
            "nametable_bytes": t["nametable_bytes"], "fits_12_rows": t["pixel_rows"] <= ROW_BUDGET,
            "_tiles": tileset(rows), "_circ": circ}


def mesa_budget(bv: np.ndarray) -> dict:
    ext = CS.content_extent(bv, 0, 192 * 40)
    circ = CS.Circles(CS.W0_NORMAL_MIN - 2, ext)
    rows = CS.circle_rows(bv, circ)
    t = CS.count_tiles(rows)
    return {"content_rows": [ext[0] // 192, ext[1] // 192], "s0": circ.s0, "pixel_rows": t["pixel_rows"],
            "unique_tiles": t["unique_tiles"], "_tiles": tileset(rows)}


def sky_sweep(bv: np.ndarray, circ) -> dict:
    """every window start the skyline phase can reach: LMS lo at the first step = $4E - ($7C >> 2) in $250F-$254E
    ($AA9B-$AAAC), +$30 per step up to >= $2756 ($AAB5-$AACB), fine 0..7, plus any steering pan: all w0 between
    the lowest and highest, with 19 horizon lines (13 + 6 extension lines, superset)."""
    lo = 4 * (0x250F - 0x2000) - 7 + 12
    hi = 4 * (0x2785 - 0x2000) + 12
    return CS.sweep_region(bv, circ, range(lo, hi + 1), 19)


# ----------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-sweep", action="store_true", help="skip the layout-error sweep per skyline")
    ap.add_argument("--no-check", action="store_true", help="skip the rebuild check against the traces")
    a = ap.parse_args()
    from PIL import Image, ImageDraw

    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    base = BASE.read_bytes()
    rgb = atari_rgb()
    checks = [] if a.no_check else check_traces()

    # destinations reachable on the map, and the terrains of the legs that end there
    dest_terr = defaultdict(set)
    for leg in LEGS["legs"]:
        dest_terr[leg["to"]].add(leg["terrain"])

    # source halves
    halves = {}
    for c in range(25):
        for h, s in zip("LR", sky_src(c)):
            halves.setdefault(s, bytes(IMG[s:s + 252]))
    half_hash = {s: hashlib.sha1(b).hexdigest()[:10] for s, b in halves.items()}
    dup_halves = defaultdict(list)
    for s, hsh in half_hash.items():
        dup_halves[hsh].append(f"${s:04X}")

    # distinct skylines
    groups = defaultdict(list)          # (left, right) -> cities
    for c in range(25):
        groups[sky_src(c)].append(c)
    sky = {}
    blocks = {}
    for (sl, sr), cs in groups.items():
        owner = next((c for c in cs if c == 14), cs[0]) if len(cs) > 1 else cs[0]
        bm = build(base, None, owner)
        block = bytes(b for r in range(SKY_ROWS) for b in
                      bm[(SKY_ROW0 + r) * 48 + SKY_COL0:(SKY_ROW0 + r) * 48 + SKY_COL0 + SKY_BYTES])
        key = hashlib.sha1(block).hexdigest()[:10]
        stem = f"skyline_c{owner:02d}_{slug(CITIES[owner])}"
        blocks[stem] = block
        (OUT / f"{stem}.bin").write_bytes(block)
        px = unpack(block, SKY_BYTES)
        Image.fromarray((px * 85).astype(np.uint8), "L").resize((px.shape[1] * 4, px.shape[0] * 2), Image.NEAREST).save(OUT / f"{stem}.png")
        nz = np.nonzero(px.any(axis=1))[0]
        nzc = np.nonzero(px.any(axis=0))[0]
        sky[stem] = {"cities": [CITIES[c] for c in cs], "city_ids": cs, "src_left": f"${sl:04X}", "src_right": f"${sr:04X}",
                     "sha1": key, "art_rows": [SKY_ROW0 + int(nz[0]), SKY_ROW0 + int(nz[-1])] if len(nz) else None,
                     "art_height_rows": int(nz[-1] - nz[0] + 1) if len(nz) else 0,
                     "art_px": [SKY_COL0 * 4 + int(nzc[0]), SKY_COL0 * 4 + int(nzc[-1])] if len(nzc) else None,
                     "colour_values_used": sorted(int(v) for v in np.unique(px)),
                     "nonzero_pixels": int(np.count_nonzero(px)),
                     "destination_on_map": any(c in dest_terr for c in cs), "_bm": bm, "_owner": owner}
    distinct_art = len({v["sha1"] for v in sky.values()})
    print(f"{len(groups)} distinct source pairs, {distinct_art} distinct skyline images")

    # mesa strips per terrain index Y (legs terrain 1..6 -> $30 = Y + 8)
    mesa = {}
    for y in range(1, 7):
        src = mesa_src(y)
        stem = f"skyline_mesa_src{src:04X}"
        strip = bytes(build(base, y, None))
        blk = bytes(IMG[src:src + 78])
        # as drawn: rows top to bottom, 6 bytes = 24 px (the source is stored bottom row first)
        drawn = b"".join(blk[78 - 6 * (r + 1):78 - 6 * r] for r in range(13))
        mesa.setdefault(src, {"stem": stem, "terrain_y": [], "terrain": [], "_bm": strip, "drawn": drawn})
        mesa[src]["terrain_y"].append(y)
        mesa[src]["terrain"].append(f"${y + 8:02X}")
    for src, m in mesa.items():
        (OUT / f"{m['stem']}.bin").write_bytes(m["drawn"])
        px = unpack(m["drawn"], 6)
        Image.fromarray((px * 85).astype(np.uint8), "L").resize((24 * 8, 13 * 4), Image.NEAREST).save(OUT / f"{m['stem']}.png")

    # option-A budget
    mesa_b = {}
    for src, m in mesa.items():
        mb = mesa_budget(bv_of(m["_bm"]))
        mesa_b[src] = mb
        m["optionA"] = {k: v for k, v in mb.items() if not k.startswith("_")}
    terr_mesa = {y: mesa_src(y) for y in range(1, 7)}
    per_city = []
    worst = {"pixel_rows": 0, "unique_tiles": 0, "swap_vram_bytes": 0}
    for stem, s in sky.items():
        bv = bv_of(s["_bm"])
        sb = sky_budget(bv)
        s0_range = [sky_budget(bv, s0)["unique_tiles"] for s0 in range(0, 192, 4)]
        swaps = {}
        for c in s["city_ids"]:
            for ty in sorted(dest_terr.get(c, set())):
                new = len(sb["_tiles"] - mesa_b[terr_mesa[ty]]["_tiles"])
                swaps[f"{CITIES[c]} terrain {ty} (${ty + 8:02X})"] = {"new_tiles": new, "vram_bytes": 16 * new + sb["nametable_bytes"]}
        worst_swap = max((v["vram_bytes"] for v in swaps.values()), default=None)
        s["optionA"] = {k: v for k, v in sb.items() if not k.startswith("_")}
        s["optionA"]["unique_tiles_over_s0_0_188_step4"] = [min(s0_range), max(s0_range)]
        s["optionA"]["swap_by_leg_terrain"] = swaps
        s["optionA"]["swap_vram_bytes_worst"] = worst_swap
        if not a.no_sweep:
            sw = sky_sweep(bv, sb["_circ"])
            s["optionA"]["sweep_all_w0_19_lines"] = sw
            print(f"{stem:<34} rows {sb['pixel_rows']:>2} tiles {sb['unique_tiles']:>3} swap {worst_swap} "
                  f"sweep err {sw['positions_with_layout_error']}/{sw['positions']} max {sw['max_err_px']} px, "
                  f"outside gap {sw['errors_outside_gap']}")
        else:
            print(f"{stem:<34} rows {sb['pixel_rows']:>2} tiles {sb['unique_tiles']:>3} swap {worst_swap}")
        if s["destination_on_map"]:
            worst["pixel_rows"] = max(worst["pixel_rows"], sb["pixel_rows"])
            worst["unique_tiles"] = max(worst["unique_tiles"], sb["unique_tiles"])
            worst["swap_vram_bytes"] = max(worst["swap_vram_bytes"], worst_swap or 0)

    # contact sheet: every city, day and night colours, at the Atari aspect (1 colour clock = 2 px)
    cell_w, cell_h, pad = 112 * 2, 18 * 2, 14
    sheet = Image.new("RGB", (2 * cell_w + 3 * 8 + 150, 25 * (cell_h + pad) + 20), (255, 255, 255))
    dr = ImageDraw.Draw(sheet)
    dr.text((150, 2), "day colours (tab_4592/45AB/45C4)", fill=(0, 0, 0))
    dr.text((150 + cell_w + 8, 2), "night (tab_45DD/45F6/460F)", fill=(0, 0, 0))
    stem_of = {c: st for st, s in sky.items() for c in s["city_ids"]}
    colour_rows = []
    for c in range(25):
        st = stem_of[c]
        px = unpack(blocks[st], SKY_BYTES)[:, 0:112]
        y0 = 20 + c * (cell_h + pad)
        day = [0x00, tab(0x4592, c), tab(0x45AB, c), tab(0x45C4, c)]
        night = [0x00, tab(0x45DD, c), tab(0x45F6, c), tab(0x460F, c)]
        colour_rows.append({"city": c, "name": CITIES[c], "skyline": st,
                            "day_COLPF0_1_2": [f"${v:02X}" for v in day[1:]], "night_COLPF0_1_2": [f"${v:02X}" for v in night[1:]],
                            "fog": "$04 all ($BE78-$BE81, terrain $0E)"})
        dr.text((2, y0 + 8), f"{c:2d} {CITIES[c][:13]}", fill=(0, 0, 0))
        for j, cols in enumerate((day, night)):
            arr = np.array([rgb[v >> 1] for v in cols], np.uint8)[px]
            im = Image.fromarray(arr, "RGB").resize((cell_w, cell_h), Image.NEAREST)
            sheet.paste(im, (150 + j * (cell_w + 8), y0))
    sheet.save(SHOTS / "skylines_all_cities.png")
    print("wrote", SHOTS / "skylines_all_cities.png")

    def clean(d):
        return {k: v for k, v in d.items() if not k.startswith("_")}

    doc = {
        "generated_by": "tools/atari_skyline.py",
        "source": "static: entry image assets/atari/extracted/road_race_entry_0000_bfff.bin (sub_80FC, map_start_drive "
                  "$B9E4-$BA1D, VBI $BE83-$BECB); base bitmap road_bitmap_2000_3fff.bin (day trace, live)",
        "skyline_block": {"rows": [SKY_ROW0, SKY_ROW0 + SKY_ROWS - 1], "bytes": [SKY_COL0, SKY_COL0 + SKY_BYTES - 1],
                          "px": [SKY_COL0 * 4, (SKY_COL0 + SKY_BYTES) * 4 - 1],
                          "bin_layout": "18 rows x 28 bytes, top row first, 2 bits per pixel (MSB = left), "
                                        "value 1 COLPF0, 2 COLPF1, 3 COLPF2, 0 sky"},
        "trace_rebuild_check": checks,
        "distinct_source_pairs": len(groups), "distinct_skyline_images": distinct_art,
        "shared_halves": {h: v for h, v in dup_halves.items() if len(v) > 1},
        "skylines": {k: clean(v) for k, v in sky.items()},
        "mesa_strips": {f"${s:04X}": clean(m) for s, m in mesa.items()},
        "colours": colour_rows,
        "optionA_worst_over_map_destinations": worst | {"row_budget": ROW_BUDGET},
    }
    for v in doc["mesa_strips"].values():
        v.pop("drawn", None)
        v["bin_layout"] = "13 rows x 6 bytes (24 px), top row first; drawn 8 times side by side from $2266"
    (DATA / "city_skylines_per_city.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print("wrote tests/data/city_skylines_per_city.json; worst:", doc["optionA_worst_over_map_destinations"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
