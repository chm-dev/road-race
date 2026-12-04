#!/usr/bin/env python3
"""Main-ROM screen-memory + palette layout plan checker (docs/NES_SCREEN_LAYOUT.md).

Mapper 30, CHR-RAM, vertical mirroring: two 256x240 nametables side by side (NT0 = half L at $2000,
NT1 = half R at $2400), 30 tile rows, one attribute table per half (16x16 quadrants = tile-row pairs).
Prototype A band (lines 63-177) renders through BG table $0000; the top region (lines 0-62) and the bottom
region (178-239) render through $1000, where the road tile indices are blank.

Inputs (read only): the as-built nametables/CHR/attributes in src/nes/gen/road_init.s, the zones in
src/nes/gen/road_gen.json, the row rules of tools/spike_a_layout.py, the dashboard candidate
assets/nes/dashboard/C_or34/ (CHR count, attributes; all 4 rules have the same counts), the per-city skyline
budget tests/data/city_skylines_per_city.json.

    python -I tools/nes_layout_check.py            # check the recommended layout L1 (exit 1 on any failure)
    python -I tools/nes_layout_check.py strict     # pair count of the layouts WITHOUT double-duty cells
    python -I tools/nes_layout_check.py trim [--rows 16]   # per-city bottom trim to fit N skyline rows (~20 s)
    python -I tools/nes_layout_check.py --json tests/data/nes_layout.json

L1 in one line: road rows as built, horizon/mesa T12-T13, skyline rows 17-21 in T28 (labels dropped),
dashboard + message + sprite-0 hit tile as "double-duty" cells over road cells that are solid ground in the
band (their $0000 tile = a solid-ground copy, their $1000 tile = dashboard/message/hit art).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spike_a_layout as L  # noqa: E402

ROOT = L.ROOT
GEN = ROOT / "src" / "nes" / "gen"
DASH = ROOT / "assets" / "nes" / "dashboard" / "C_or34"
SKY_JSON = ROOT / "tests" / "data" / "city_skylines_per_city.json"
LINE = 341 / 3                                   # CPU cycles per scanline (NTSC)
HBLANK = (341 - 257) / 3                         # dots 257-340: 28 cycles

# --------------------------------------------------------------------------- L1 (recommended layout)
HZ_ROWS = list(range(96, 112))                   # T12-T13: mesa (<= 16 rows) / skyline rows 1-16
S3_ROWS = list(range(224, 229))                  # T28: skyline rows 17-21 (5 of 8; 229-231 spare)
S3_PARTNER_T = 29                                # T29: p0-only partner, spare
DB_T = [14, 15, 16, 17]                          # dashboard rows d0-d3, half R (NT1), double duty
DB_HALF = 1
MSG_T, MSG_HALF = 5, 1                           # message line: 24 cells in T5 half R, double duty
MSG_LINE0 = 30                                   # message on NES lines 30-37 (beam 37-44)
HIT_LINE = 59                                    # sprite-0 hit moved 62 -> 59 (top palette restore)
TOP_Y = (8 * MSG_T - MSG_LINE0) % 240            # NMI scroll Y: line 30 shows row 8*MSG_T
BOTTOM_BLANK = 1                                 # line 178 blanked by the dashboard palette write
DB_PAL_MAP = {0: 1, 1: 2, 2: 3}                  # dash_g4 palettes P0-P2 -> BG1-BG3 (ground-compatible)


def db_bytes(txt: str, name: str) -> list[int]:
    m = re.search(name + r"::[^\n]*\n((?:\s*\.db[^\n]*\n)+)", txt)
    out = []
    for line in m.group(1).splitlines():
        out += [int(v, 0) for v in line.split(";")[0].replace(".db", "").split(",") if v.strip()]
    return out


class Built:
    """the as-built main-ROM VRAM image (src/nes/gen/road_init.s)"""

    def __init__(self):
        txt = (GEN / "road_init.s").read_text(encoding="utf-8")
        self.nt = [db_bytes(txt, "_rd_nt0"), db_bytes(txt, "_rd_nt1")]
        self.chr0 = db_bytes(txt, "_rd_chr0")
        self.meta = json.loads((GEN / "road_gen.json").read_text(encoding="utf-8"))

    def tile(self, t: int, col64: int) -> int:
        return self.nt[col64 // 32][t * 32 + col64 % 32]

    def attr(self, half: int, t: int, col64: int) -> int:
        c = col64 % 32
        b = self.nt[half][960 + (t // 4) * 8 + c // 4]
        return (b >> (((t // 2) & 1) * 4 + ((c // 2) & 1) * 2)) & 3

    def chr_row(self, idx: int, r: int) -> tuple[int, int]:
        return self.chr0[idx * 16 + r], self.chr0[idx * 16 + 8 + r]


def band_rows() -> dict[int, tuple[str, int]]:
    """band pixel rows of L1: Y -> (kind, beam line or -1).  Road rows exactly as built."""
    rows: dict[int, tuple[str, int]] = {}

    def own(y, what):
        if y in rows:
            raise AssertionError(f"band row {y} used twice: {rows[y]} and {what}")
        rows[y] = what
    for ln in L.ROAD:
        y = L.y_of_line(ln)
        own(y, ("road_top" if ln < 97 else "road_off", ln))
        if ln in L.MARKED:
            assert y <= 111 and (y | 0x80) == y + L.VAR_OFF, f"line {ln}: variant row rule (Y|$80) broken"
            assert (y >> 3) & 7 == ((y + 128) >> 3) & 7, "second $2006 byte must not change for the variant"
            own(y + L.VAR_OFF, ("road_var", ln))
    for y in HZ_ROWS:
        own(y, ("sky", -1))
    for y in S3_ROWS:
        own(y, ("sky", -1))
    return rows


def solid_ground(b: Built) -> tuple[int, int]:
    return b.chr_row(0, 0)                       # tile 0 = all pixels value 1 (ground)


def run(args) -> int:
    b = Built()
    rows = band_rows()
    fails: list[str] = []
    rep: dict = {"layout": "L1"}
    road_t = sorted({y // 8 for y, (k, _) in rows.items() if k.startswith("road")})
    road_idx = {b.tile(t, c) for t in road_t for c in range(64)}
    pool_idx = {b.tile(t, c) for t in (12, 13) for c in range(64)}
    sg = solid_ground(b)

    # ---- overlays (double duty): (t, col64) -> what
    ov: dict[tuple[int, int], str] = {}
    for d, t in enumerate(DB_T):
        for c in range(32):
            ov[(t, 32 * DB_HALF + c)] = f"dash{d}"
    run_cols = [c for c in range(32 * MSG_HALF, 32 * MSG_HALF + 32) if b.tile(MSG_T, c) == 0]
    best = None
    for c0 in range(32 * MSG_HALF, 32 * MSG_HALF + 32 - 23):
        if all(b.tile(MSG_T, c) == 0 for c in range(c0, c0 + 24)):
            best = c0
            break
    if best is None:
        fails.append(f"message: no 24 solid-ground cells in T{MSG_T} half {MSG_HALF} ({len(run_cols)} ground cells)")
        best = 32 * MSG_HALF
    for c in range(best, best + 24):
        ov[(MSG_T, c)] = "msg"
    x_top = (8 * (best - 4)) % 512                 # message at screen x 32..223
    hit_row = (TOP_Y + HIT_LINE) % 240
    hit_t, hit_r = hit_row // 8, hit_row % 8
    hit_col = None
    for sc in (31, 30, 29, 28, 1, 2, 3):           # prefer the right edge (overscan)
        c = (x_top // 8 + sc) % 64
        if b.tile(hit_t, c) == 0 and (hit_t, c) not in ov:
            hit_col = c
            break
    if hit_col is None:
        fails.append(f"hit: no solid-ground cell in T{hit_t} inside the top window")
    else:
        ov[(hit_t, hit_col)] = "hit"
    rep["message"] = {"tile_row": MSG_T, "cols64": [best, best + 23], "top_scroll_x": x_top, "top_scroll_y": TOP_Y}
    rep["hit"] = {"line": HIT_LINE, "row": hit_row, "tile_row": hit_t, "pixel_row": hit_r, "col64": hit_col,
                  "screen_x": None if hit_col is None else ((hit_col * 8 - x_top) % 512)}

    # ---- C3 double duty: every overlay cell shows solid ground on every band-displayed pixel row
    for (t, c), what in sorted(ov.items()):
        idx = b.tile(t, c)
        for r in range(8):
            y = 8 * t + r
            if y in rows and rows[y][0] != "sky":
                if b.chr_row(idx, r) != sg:
                    fails.append(f"double duty {what} at T{t} col {c}: band row {y} is tile {idx}, not ground")
                    break
            elif y in rows:
                fails.append(f"double duty {what} at T{t}: row {y} is a sky (pool) row")
                break

    # ---- C2 attributes: per quadrant the allowed BG palettes of every occupant must intersect
    dattr = (DASH / "dash_attr.bin").read_bytes()
    nq = 0
    for half in (0, 1):
        for p in range(15):
            for q in range(16):
                allowed = {0, 1, 2, 3}
                who = []
                for t in (2 * p, 2 * p + 1):
                    for c in (32 * half + 2 * q, 32 * half + 2 * q + 1):
                        o = ov.get((t, c))
                        band = {rows[8 * t + r][0] for r in range(8) if 8 * t + r in rows}
                        if o and o.startswith("dash"):
                            d = int(o[4:])
                            v = dattr[q // 2] >> ((d // 2) * 4 + (q & 1) * 2) & 3
                            allowed &= {DB_PAL_MAP[v]}
                            who.append(f"{o}:{DB_PAL_MAP[v]}")
                        elif o == "msg":
                            allowed &= {1, 2, 3}
                            who.append("msg")
                        if "sky" in band:
                            allowed &= {0}
                            who.append("sky:0")
                        elif any(k.startswith("road") for k in band):
                            ground = all(b.chr_row(b.tile(t, c), r) == sg for r in range(8)
                                         if 8 * t + r in rows and rows[8 * t + r][0].startswith("road"))
                            a = b.attr(half, t, c)
                            s = {1, 2, 3} if (ground and a in (1, 2, 3)) else {a}
                            allowed &= s
                            who.append(f"road:{sorted(s)}")
                if not allowed:
                    fails.append(f"attribute conflict half {half} T{2 * p}-{2 * p + 1} quadrant x {16 * q}: {who}")
                nq += 1
    rep["attribute_quadrants_checked"] = nq

    # ---- C4 top region (lines 0-62 via $1000): only message, hit and $1000-blank (road) cells
    def window_cells(y, x):
        t = y // 8
        return [(t, (x // 8 + i) % 64) for i in range(32)]
    for ln in range(0, 63):
        if ln == HIT_LINE + 1:
            continue                               # rendering off (palette restore), shows the backdrop
        y = (TOP_Y + ln) % 240
        for (t, c) in window_cells(y, x_top):
            o = ov.get((t, c))
            if o == "msg":
                if not (MSG_LINE0 <= ln < MSG_LINE0 + 8):
                    fails.append(f"top line {ln}: message cell outside lines 30-37")
            elif o == "hit":
                pass
            elif o:
                fails.append(f"top line {ln}: {o} cell visible (row {y})")
            elif b.tile(t, c) not in road_idx or 8 * t + (y % 8) in S3_ROWS:
                fails.append(f"top line {ln}: row {y} col {c} tile {b.tile(t, c)} is not $1000-blank")
                break
    # ---- C5 bottom region: line 178 blank, 179.. dashboard rows (half R, X = 256), then $1000-blank rows
    y0 = 8 * DB_T[0] + BOTTOM_BLANK
    for ln in range(178 + BOTTOM_BLANK, 240):
        y = (y0 + ln - 178 - BOTTOM_BLANK) % 240
        for (t, c) in window_cells(y, 256 * DB_HALF):
            o = ov.get((t, c))
            if o and o.startswith("dash"):
                continue
            if o or b.tile(t, c) not in road_idx or y in S3_ROWS:
                fails.append(f"bottom line {ln}: row {y} col {c} ({o or b.tile(t, c)}) not dashboard / $1000-blank")
                break
    # ---- C9 dashboard contiguity + alignment
    if DB_T != list(range(DB_T[0], DB_T[0] + 4)) or DB_T[0] % 2:
        fails.append("dashboard: 4 consecutive tile rows starting on an even (attribute-aligned) row required")

    # ---- C6 skyline / mesa rows
    sky = json.loads(SKY_JSON.read_text(encoding="utf-8"))
    worst_rows = sky["optionA_worst_over_map_destinations"]["pixel_rows"]
    worst_tiles = sky["optionA_worst_over_map_destinations"]["unique_tiles"]
    mesa_rows = max(m["optionA"]["pixel_rows"] for m in sky["mesa_strips"].values())
    mesa_tiles = max(m["optionA"]["unique_tiles"] for m in sky["mesa_strips"].values())
    sky_rows = len(HZ_ROWS) + len(S3_ROWS)
    if sky_rows < worst_rows:
        fails.append(f"skyline: {sky_rows} p0 rows < worst city {worst_rows}")
    if len(HZ_ROWS) < mesa_rows:
        fails.append(f"mesa: {len(HZ_ROWS)} rows < {mesa_rows}")
    rep["skyline"] = {"rows_available": sky_rows, "worst_city_rows": worst_rows, "mesa_rows": mesa_rows,
                      "rows": HZ_ROWS + S3_ROWS}

    # ---- C7 CHR budget
    dchr = (DASH / "dash.chr").read_bytes()
    dnt = (DASH / "dash_nt.bin").read_bytes()
    dash_tiles = len(dchr) // 16
    dash_blank_static = 1 if (dnt.count(0) and not any(dchr[:16])) else 0
    db_slots = dash_tiles - dash_blank_static      # the static blank uses road index 0 (ground / blank)
    pool = max(worst_tiles, mesa_tiles)
    t0 = {"road": len(road_idx), "pool (mesa/skyline, per leg)": pool, "dashboard ground copies": db_slots,
          "message ground copies": 24, "hit ground copy": 1}
    t1 = {"road indices blank": len(road_idx), "dashboard": db_slots, "message": 24, "hit": 1}
    u0, u1 = sum(t0.values()), sum(t1.values())
    if u0 > 256 or u1 > 256:
        fails.append(f"CHR overflow: $0000 {u0}, $1000 {u1}")
    rep["chr"] = {"$0000": t0, "$0000_used": u0, "$0000_free": 256 - u0, "$1000": t1, "$1000_used": u1,
                  "$1000_free_incl_pool_indices": 256 - u1, "sprite_slots": (256 - u0) + (256 - u1)}

    # ---- C8 palette writes (cycle estimates, not measured)
    top = {"sta $2001 off": 4, "stx $2006": 4, "sty $2006": 4, "lda zp": 3, "sta $2007": 4}
    bot = {"sta $2001 off": 4, "$2006 x2 -> $3F00": 8, "$3F00 = $0F": 6, "$2006 x2 -> $3F05": 10,
           "11 x lda #/sta $2007 ($3F05-$3F0F)": 66, "scroll $2006/$2005/$2005/$2006": 24, "sta $2001 on": 6}
    avail_1 = HBLANK + 320 / 3
    rep["palette"] = {"top_restore_cycles": sum(top.values()), "hblank_cycles": round(HBLANK, 1),
                      "dash_write_cycles": sum(bot.values()), "one_blank_line_window": round(avail_1, 1),
                      "dash_blank_lines": 1 if sum(bot.values()) <= avail_1 else 2}
    if sum(top.values()) > HBLANK:
        fails.append("top palette restore does not fit one hblank")

    rep["fails"] = fails
    print_report(rep, b, ov)
    if args.json:
        Path(args.json).write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
    print("RESULT:", "PASS" if not fails else f"FAIL ({len(fails)})")
    for f in fails[:20]:
        print("  -", f)
    return 1 if fails else 0


def row_label(b: Built, t: int, half: int, ov) -> str:
    rows = band_rows()
    kinds = {}
    for r in range(8):
        y = 8 * t + r
        if y in rows:
            k, ln = rows[y]
            kinds.setdefault(k, []).append(ln)
    parts = []
    for k, lns in kinds.items():
        if k == "sky":
            parts.append("sky rows (mesa/skyline)" if t != 28 else "skyline rows 17-21")
        else:
            parts.append(f"{k} {min(lns)}-{max(lns)}")
    o = sorted({v for (tt, c), v in ov.items() if tt == t and c // 32 == half})
    if o:
        parts.append("+ " + "/".join(o))
    return "; ".join(parts) or "spare"


def print_report(rep, b, ov):
    print("L1 row map (tile row: half L | half R)")
    for t in range(30):
        print(f"  T{t:2d} Y{8 * t:3d}-{8 * t + 7:3d}: {row_label(b, t, 0, ov):<42} | {row_label(b, t, 1, ov)}")
    print("message", rep["message"], "\nhit", rep["hit"])
    print("skyline", {k: v for k, v in rep["skyline"].items() if k != "rows"})
    print("CHR", json.dumps(rep["chr"]))
    print("palette", rep["palette"], "attribute quadrants", rep["attribute_quadrants_checked"])


# --------------------------------------------------------------------------- strict (no double duty) pair count
def strict() -> int:
    """Pairs of tile rows (attribute quadrant rows) needed when every item owns its own cells.
    Marked road lines 97-184: off rows must be Y <= 111 with the variant at Y+128 (kernel `ora #Y` + VAR $80).
    Zones (palette per quadrant): Z1 97-112, Z2 113-160, Z3 161-184 -> Z3 has an 8-line remainder (177-184) whose
    quadrant partner tile row is palette-3-only, in the off AND the variant region (2 pairs for 16 rows), unless
    the kernel puts the variant of 177-184 in the same pair (M3: VAR value $08 + low-byte OR, 8 lines)."""
    print("pairs available: 15 (30 tile rows); labels dropped")
    print(f"{'variant':<58} {'pairs':>5}  fits")
    base = {"Z1 off+var": 2, "Z2 off+var": 6, "Z3 161-176 off+var": 2, "lines 83-96": 1, "mesa (16 rows)": 1}
    for m3 in (False, True):
        for s3 in (False, True):
            for db in ("contiguous", "split@194"):
                n = sum(base.values()) + (1 if m3 else 2) + (1 if s3 else 0) + (2 if db == "contiguous" else 1)
                name = f"{'M3' if m3 else 'as built'}, skyline {'21' if s3 else '16'} rows, dashboard {db}"
                print(f"{name:<58} {n:>5}  {'yes' if n <= 15 else f'no (+{n - 15})'}")
    print("message: fits in a spare half (dashboard's other half, p0-only skyline partner or p3-only single) in all rows above")
    print("split@194 = a second timed scroll write at line 194: ~15.5 lines busy-wait = ~1.76k cycles/frame")
    return 0


# --------------------------------------------------------------------------- trim (fallback): bottom rows per city
def trim(rows_limit: int) -> int:
    import atari_skyline as AS
    base = AS.BASE.read_bytes()
    groups: dict = {}
    for c in range(25):
        groups.setdefault(AS.sky_src(c), []).append(c)
    print(f"bottom trim to fit {rows_limit} skyline rows (circle rows incl. blank, S0 = {AS.S0_SKY})")
    out = []
    for cs in groups.values():
        owner = 14 if 14 in cs else cs[0]
        bm = AS.build(base, None, owner)
        full = AS.sky_budget(AS.bv_of(bm))
        t = 0
        while True:
            m = bytearray(bm)
            for r in range(58 - t + 1, 59):
                m[r * 48 + 2:r * 48 + 30] = bytes(28)
            sb = AS.sky_budget(AS.bv_of(bytes(m)))
            if sb["pixel_rows"] <= rows_limit:
                break
            t += 1
        names = ", ".join(AS.CITIES[c] for c in cs)
        out.append((names, full["pixel_rows"], t, full["unique_tiles"], sb["unique_tiles"]))
        print(f"  {names:<38} rows {full['pixel_rows']:>2} -> trim {t} art rows (keep 41-{58 - t}), tiles {full['unique_tiles']} -> {sb['unique_tiles']}")
    print(f"cities trimmed: {sum(1 for o in out if o[2])} skyline images of {len(out)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="check", choices=("check", "strict", "trim"))
    ap.add_argument("--rows", type=int, default=16)
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.cmd == "strict":
        return strict()
    if a.cmd == "trim":
        return trim(a.rows)
    return run(a)


if __name__ == "__main__":
    raise SystemExit(main())
