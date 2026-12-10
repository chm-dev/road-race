#!/usr/bin/env python3
"""Stage 6 step 3, open items 1-2 of docs/STAGE6_MAP_TILES.md section 6. Docs: docs/STAGE6_MAP_TEXT.md.

Task 1 (dash): the map has the same 4-line mode-2 dashboard at $751A (4 x 48 B, CHBASE $70).
  Static check: a map code is "in the static set" when the driving dumps use it AND the glyph bytes at $7000 are the same.
  Codes outside that set are then classified by the runtime units of assets/nes/dashboard/M1_user/runtime.json:
  timer/rpm/mph digit cells (digit_codes) and the odometer units (odo0-3, tiles 103-106, value-driven tables).
  The render of each map dump is compared with its screenshot (tools/dash_atari.py, pixel check).

Task 2 (text): the mode-6 text (ET, MPH, FROM, TO and labels) is counted in 8x8 NES tiles over every string the fields can
  hold, at 1.5x (D15, the x_nes rule of tools/dash_msg.py: a char = 8 colour clocks = 12 NES px).
  Row geometry from the map DL (tab_95EA, wide playfield): mode-6 lines at $0900 / $0918 / $0930 / $0948 (24 B each),
  cell clock = $20 + 8 x (addr - line base). $0918 is blank in all dumps (checked).
  The mode-2 status line is NOT counted: its LMS pointer ($070D/$070E) moves per state (a scroller, open item).
  Text rows sit on the NES 8-line grid (one tile row per text line).
  The 1.0x alternative (one tile per char) is printed for comparison; it also needs the scroll split for the status line.

Sources: build/state_trace_scratch/*_ram.bin, *.png; ROM font F:\\Emu\\Atari800\\roms\\altirraos-xl.rom at file offset
$2000 (the font of tools/dash_msg.py); assets/nes/dashboard/M1_user/runtime.json; assets/nes/map/map_0000.chr.

Usage:
  python -I -B tools/nes_map_text.py            # tasks 1 and 2 (exit 1 on FAIL)
  python -I -B tools/nes_map_text.py dash       # task 1 only (report, exit 0)
  python -I -B tools/nes_map_text.py text       # task 2 only (exit 1 when the 1.5x text does not fit $0000)
"""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dash_atari as DA  # noqa: E402  (render of the dashboard, unchanged)

SCRATCH = ROOT / "build" / "state_trace_scratch"
MAP_STATES = ["cl_map", "cond_constr_map", "cond_condemned_map", "cond_fog_map", "cond_rain_map",
              "cond_snow_map", "cond_steer_map", "tourfin_map", "tourfin_map0"]
DRIVE_DIRS = [ROOT / "shots" / "atari", ROOT / "build" / "coverage_scratch", SCRATCH]
RUNTIME = ROOT / "assets" / "nes" / "dashboard" / "M1_user" / "runtime.json"
FONT_ROM = Path(r"F:\Emu\Atari800\roms\altirraos-xl.rom")
MAP_0000 = ROOT / "assets" / "nes" / "map" / "map_0000.chr"
BUDGET = 256
DASH_LMS = 0x751A
ROW_BASES = [0x0900, 0x0918, 0x0930, 0x0948]     # mode-6 lines of the map DL (stride 24)
ROW_BLANK = 0x0918
CITY_LO = 0x95AD            # city_name_lo table (27 entries: 0..26), pointers $88xx
CITY_N = 27
CITY_HI = 0x88
STAT_LO, STAT_HI, STAT_N = 0x92AD, 0x92BB, 14
STAT_BAD = {7}              # tab_92AD[7]/tab_92BB[7] = $1000: not a string
STATUS_PLACE = 4            # status 4: "YOU ARE NOW IN ..TH PLACE"
PLACE_MAX = 10              # 10 rows in the standings table
LINE_PTR = 0x070D           # mode-2 status line LMS (DL template $0998; moves per state)
SPLIT_FREE_1000 = 42 + 26   # $1000 free: pad 79-120 and 121+109 .. 256 (dashboard at 121-229)


class Fail(SystemExit):
    pass


def fail(msg: str):
    print("FAIL:", msg)
    raise Fail(1)


def load(path: Path) -> bytes:
    if not path.exists():
        fail(f"missing {path.relative_to(ROOT)}")
    return path.read_bytes()


def dump(name: str) -> bytes:
    return load(SCRATCH / f"{name}_ram.bin")


def os_font() -> bytes:
    if not FONT_ROM.exists():
        fail(f"font ROM not found: {FONT_ROM}")
    f = FONT_ROM.read_bytes()[0x2000:0x2400]
    if len(f) != 1024:
        fail("font ROM too short")
    return f


def glyph_row(font: bytes, code: int, row: int, mode6: bool) -> int:
    idx = (code & 0x3F) if mode6 else (code & 0x7F)
    g = font[idx * 8 + row]
    return g ^ 0xFF if code & 0x80 else g


def enc(s: str) -> list[int]:
    """Screen (internal) codes: code = ord - $20 (space 0, '.' $0E, ':' $1A, '0' $10, 'A' $21)."""
    return [ord(ch) - 0x20 for ch in s]


# ----------------------------------------------------------------------------- task 1: dashboard
def runtime_units():
    rt = json.loads(load(RUNTIME).decode("utf-8"))
    digits = set(rt["digit_codes"])
    odo = [(u["cell"], u["tile"]) for u in rt["units"] if u["group"] == "odo"]
    timer = [(u["cell"], u["tile"]) for u in rt["units"] if u["group"] == "timer_d"]
    return digits, odo, timer


def dash_task(states: list[str]) -> int:
    rams = {n: dump(n) for n in states}
    drive = []
    for d in DRIVE_DIRS:
        if not d.exists():
            continue
        for f in sorted(d.rglob("*_ram.bin")):
            r = f.read_bytes()
            if len(r) >= 0xC000 and DA.is_drive_dump(r):
                drive.append((f, r))
    if not drive:
        fail("no driving dumps")
    drive_codes = set()
    for _, r in drive:
        drive_codes |= set(r[DASH_LMS:DASH_LMS + 192])
    ref = dump("cl_a") if (SCRATCH / "cl_a_ram.bin").exists() else drive[0][1]
    font_ref = ref[0x7000:0x7400]
    font_diff = set()           # glyph indices ($00-$7F) whose bytes differ from the driving font (cl_a)
    for n, r in rams.items():
        fm = r[0x7000:0x7400]
        for g in range(128):
            if fm[g * 8:g * 8 + 8] != font_ref[g * 8:g * 8 + 8]:
                font_diff.add(g)
    glyph_variants = {}
    for g in (0x67, 0x68, 0x69, 0x6A):
        glyph_variants[g] = len({r[0x7000 + g * 8:0x7000 + g * 8 + 8] for _, r in drive})
    digits, odo, timer = runtime_units()
    hx = lambda xs: [f"${x:02X}" for x in sorted(xs)]  # noqa: E731
    map_codes = set()
    static_gap: dict[int, list] = {}
    runtime_cov: dict[str, list] = {"timer/rpm/mph digit code": [], "odometer unit (tile 103-106)": []}
    for n, r in rams.items():
        d = r[DASH_LMS:DASH_LMS + 192]
        for off, c in enumerate(d):
            map_codes.add(c)
            if c in drive_codes and (c & 0x7F) not in font_diff:
                continue
            pos = (n, off // 48, off % 48)
            if c in digits:
                runtime_cov["timer/rpm/mph digit code"].append((c, pos))
            elif (c & 0x7F) in (0x67, 0x68, 0x69, 0x6A):
                runtime_cov["odometer unit (tile 103-106)"].append((c, pos))
            else:
                static_gap.setdefault(c, []).append(pos)
    print(f"dashboard ($751A, 4 x 48 B): {len(map_codes)} distinct codes on {len(states)} map dumps; "
          f"{len(drive_codes)} on {len(drive)} driving dumps (union); map codes outside the driving union: "
          f"{hx(map_codes - drive_codes) or 'none'}")
    print(f"  glyph bytes at $7000 that differ between the map and cl_a: {hx(font_diff)}; distinct glyph bytes over the "
          f"driving dumps for $67/$68/$69/$6A: {[glyph_variants[g] for g in (0x67, 0x68, 0x69, 0x6A)]} (rolling odometer)")
    print(f"  runtime digit codes (runtime.json digit_codes): {hx(digits)}; odometer units: "
          f"{[tuple(c) + (f'tile {t}',) for c, t in odo]}; timer units: {[tuple(c) for c, _ in timer]}")
    for k, v in runtime_cov.items():
        cells = sorted({(c, p[0], p[1], p[2]) for c, p in v})
        codes = sorted({c for c, _ in v})
        print(f"  covered by runtime units, {k}: {len(v)} cell-occurrences, codes {hx(codes)}, "
              f"dashboard (line, col) {sorted({(p[1], p[2]) for _, p in v})}")
    if static_gap:
        print(f"  NOT covered by any unit: {len(static_gap)} code(s) {hx(static_gap)}")
        for c in sorted(static_gap):
            print(f"    {c:#04x}: {static_gap[c][:3]}")
    else:
        print("  NOT covered by any unit: 0 codes")
    for n in states:
        png = SCRATCH / f"{n}.png"
        if not png.exists():
            print(f"  render check {n}: no screenshot")
            continue
        res = DA.check(SCRATCH / n)
        rows = res["rows_with_diff"]
        extra = (f", rows {min(rows)}-{max(rows)} ({len(rows)} of 32), "
                 f"{100 * res['diff_px'] / (32 * 336):.1f}% of the dashboard area") if res["diff_px"] else ""
        print(f"  render check {n}: {res['diff_px']} px differ from the screenshot"
              + (f" ({res['explained_by']} explains it)" if "explained_by" in res else "") + extra)
    # odometer glyphs: does each map dump's glyph ($67-$6A, its own $7000 font) appear as an 8-byte window of the runtime
    # odometer table of that unit (tile 103 + k <-> glyph $67 + k)?
    rt = json.loads(load(RUNTIME).decode("utf-8"))
    odo_tbl = {0x67 + (u["tile"] - 103): bytes(u["tables"][0]) for u in rt["units"] if u["group"] == "odo"}
    hits, miss = 0, []
    for n, r in rams.items():
        for g, t in sorted(odo_tbl.items()):
            glyph = r[0x7000 + g * 8:0x7000 + g * 8 + 8]
            if any(t[o:o + 8] == glyph for o in range(0, len(t) - 7)):
                hits += 1
            else:
                miss.append((n, f"${g:02X}"))
    print(f"  odometer glyph windows: {hits} of {hits + len(miss)} (map dump x glyph $67-$6A) found in the runtime "
          f"odometer table (offsets 0..80)" + (f"; not found: {miss[:6]}" if miss else ""))
    return len(static_gap)


# ----------------------------------------------------------------------------- task 2: text
def read_city(r: bytes, i: int):
    a = CITY_HI << 8 | r[CITY_LO + i]
    indent = r[a] >> 6                       # bits 6-7 of the FIRST byte are the indent
    codes = [r[a] & 0x3F]
    p = a + 1
    while True:
        b = r[p]
        codes.append(b & 0x3F)
        if b & 0x80:                         # terminator: bit 7 on the last char
            break
        p += 1
        if p - a > 24:
            fail(f"city {i}: no terminator")
    return indent, codes


def city_field(indent: int, codes: list[int]) -> list[int]:
    """12-cell field. A name longer than 12 - indent is cut at 12 cells (SAN FRANCISCO shows as SAN FRANCISC;
    the routine is only read in part: open item)."""
    body = (codes + [0] * 12)[:12 - indent]
    return [0] * indent + body + [0] * (12 - indent - len(body))


def status_string(r: bytes, i: int):
    a = r[STAT_HI + i] << 8 | r[STAT_LO + i]
    if not (0x8000 <= a <= 0xBFE0):
        return None
    return list(r[a:a + 32])


def rank_field(rk: int) -> list[int]:
    """4 cells: 2-digit right-justified rank plus the ordinal suffix (' 1ST', ' 2ND', ' 3RD', ' 4TH' ... '10TH')."""
    suf = "TH" if rk in (11, 12, 13) else {1: "ST", 2: "ND", 3: "RD"}.get(rk % 10, "TH")
    return enc(f"{rk:>2}" + suf)


def place_lines(tpl: list[int]):
    """(a) status-4 ROM template with its 11TH placeholder replaced by the rank field;
    (b) the form on the screen (dump $09A3 of cl_map): '.', blank, 'YOU ARE NOW IN ', rank field, ' PLACE ', dots."""
    ph = [0x11, 0x11, 0x34, 0x28]
    pos = next(i for i in range(len(tpl) - 3) if tpl[i:i + 4] == ph)
    a, b = [], []
    for rk in range(1, PLACE_MAX + 1):
        a.append(tpl[:pos] + rank_field(rk) + tpl[pos + 4:])
        s = [0x0E, 0x00] + enc("YOU ARE NOW IN ") + rank_field(rk) + [0x00] + enc("PLACE") + [0x00]
        b.append((s + [0x0E] * 32)[:32])
    return a, b


def glyph_bits(font: bytes, code: int) -> bytearray:
    t = bytearray(64)
    for rr in range(8):
        g = glyph_row(font, code, rr, mode6=True)
        for xx in range(8):
            t[rr * 8 + xx] = (g >> (7 - xx)) & 1
    return t


def nes6(c: int) -> int:
    return 2 + (((c - 0x2C) * 3) >> 1)           # dash_msg.x_nes (D15)


CLOCK_AT = [None] * 256
for _c in range(0x20, 0xE8):
    for _x in range(max(0, nes6(_c)), min(256, nes6(_c + 1))):
        CLOCK_AT[_x] = _c

DIGITS = [0x10 + d for d in range(10)]


def mode6_line_tiles(cells: list[dict], fields: dict, font: bytes, out: set, per_field: dict):
    """cells: dict(c0, spec, fld); spec: ('c', code) | ('d',) | ('f', fid, idx). Adds the 8x8 0/1 tile keys to out."""
    clock_cell = {}
    for i, cl in enumerate(cells):
        for b in range(8):
            clock_cell[cl["c0"] + b] = i
    for k in range(32):
        clocks = {CLOCK_AT[x] for x in range(8 * k, 8 * k + 8) if CLOCK_AT[x] is not None}
        cover = sorted({clock_cell[c] for c in clocks if c in clock_cell})
        if not cover:
            out.add(bytes(64))
            continue
        groups: dict = {}
        for i in cover:
            sp = cells[i]["spec"]
            groups.setdefault(("f", sp[1]) if sp[0] == "f" else ("c", i), []).append(i)
        opts_list = []
        for key, idxs in groups.items():
            if key[0] == "f":
                opts = [{i: s[cells[i]["spec"][2]] for i in idxs} for s in fields[key[1]]]
            else:
                sp = cells[idxs[0]]["spec"]
                opts = [{idxs[0]: d} for d in DIGITS] if sp[0] == "d" else [{idxs[0]: sp[1]}]
            opts_list.append(opts)
        for combo in itertools.product(*opts_list):
            assign = {}
            for d in combo:
                assign.update(d)
            tile = bytearray(64)
            for rr in range(8):
                for xx in range(8):
                    c = CLOCK_AT[8 * k + xx]
                    if c is None or c not in clock_cell:
                        continue
                    i = clock_cell[c]
                    b = c - cells[i]["c0"]
                    tile[rr * 8 + xx] = (glyph_row(font, assign[i], rr, mode6=True) >> (7 - b)) & 1
            key = bytes(tile)
            out.add(key)
            for i in cover:
                per_field.setdefault(cells[i]["fld"], set()).add(key)


def picture_tile_keys() -> set:
    raw = load(MAP_0000)
    if len(raw) % 16:
        fail("map_0000.chr size not a multiple of 16")
    keys = set()
    for i in range(0, len(raw), 16):
        lo, hi = raw[i:i + 8], raw[i + 8:i + 16]
        t = bytearray(64)
        for y in range(8):
            for x in range(8):
                t[y * 8 + x] = ((lo[y] >> (7 - x)) & 1) | (((hi[y] >> (7 - x)) & 1) << 1)
        keys.add(bytes(t))
    return keys


def screenshot_geometry(font: bytes):
    """Exact glyph match of the rendered mode-6 cells with cl_map.png (2 screenshot px per clock; 1.0 = exact)."""
    png = SCRATCH / "cl_map.png"
    if not png.exists():
        return {"skipped": "no cl_map.png"}
    im = np.asarray(Image.open(png).convert("RGB")).astype(int)
    bright = im.sum(axis=2) > 300

    def mask(codes):
        m = np.zeros((8, 16 * len(codes)), bool)
        for i, c in enumerate(codes):
            for r in range(8):
                g = font[(c & 0x3F) * 8 + r]
                for b in range(8):
                    if g & (0x80 >> b):
                        m[r, i * 16 + b * 2:i * 16 + b * 2 + 2] = True
        return m

    out = {}
    for name, codes, c0, y in [("ET digits (clock 72)", enc("000:21"), 72, 21),
                               ("MPH digits (clock 184)", enc("382"), 184, 21),
                               ("FROM field (clock 96)", enc(" ALBUQUERQUE"), 96, 37),
                               ("TO field (clock 96)", enc("  ST. LOUIS "), 96, 46)]:
        m = mask(codes)
        x = 2 * (c0 - 0x2C)
        out[name] = round(float((bright[y:y + 8, x:x + m.shape[1]] == m).mean()), 3)
    return out


def text_task() -> int:
    font = os_font()
    r0 = dump("cl_map")
    dumps = {n: dump(n) for n in MAP_STATES}
    # ---- validation: blank row $0918 in every dump; city fields and $0980 strings come from the ROM tables
    for n, r in dumps.items():
        if any(r[ROW_BLANK:ROW_BLANK + 24]):
            fail(f"{n}: mode-6 line $0918 is not blank (uncounted text)")
    cities = [read_city(r0, i) for i in range(CITY_N)]
    city_fields = [city_field(ind, codes) for ind, codes in cities]
    cset = {tuple(f) for f in city_fields}
    shown = set()
    for n, r in dumps.items():
        for a in (0x0938, 0x0950):
            fld = tuple(r[a:a + 12])
            shown.add(fld)
            if fld not in cset:
                fail(f"{n}: field at ${a:04X} {list(fld)} is not a city field")
    print(f"city fields: {CITY_N} (ROM table); {len(shown)} distinct FROM/TO values on {len(dumps)} dumps, all are city fields")
    stat = []
    for i in range(STAT_N):
        if i in STAT_BAD:
            continue
        s = status_string(r0, i)
        if s is None:
            fail(f"status {i}: pointer outside ROM")
        stat.append((i, s))
    stat_set = {tuple(s) for _, s in stat}
    for n, r in dumps.items():
        if tuple(r[0x0980:0x09A0]) not in stat_set:
            fail(f"{n}: $0980 is not one of the status strings")
    tpl = next(s for i, s in stat if i == STATUS_PLACE)
    place_a, place_b = place_lines(tpl)
    if list(r0[0x09A3:0x09C3]) != place_b[0]:
        fail("screen place-line form (rank 1) differs from the dump $09A3")
    print(f"status strings: {len(stat)} valid (index 7 excluded); place lines: 10 ranks x 2 forms; "
          f"$0980 of every dump is a status string; screen place form == dump $09A3")
    print("status line pointer ($070D/$070E) per dump: "
          + ", ".join(f"{n} ${r[LINE_PTR + 1]:02X}{r[LINE_PTR]:02X}" for n, r in dumps.items()))
    # ---- mode-6 cells from the DL row geometry
    rowbase = {0: ROW_BASES[0], 2: ROW_BASES[2], 3: ROW_BASES[3]}
    fixed = {0x0902: ("c", 0xA5), 0x0903: ("c", 0xB4), 0x0904: ("c", 0x00), 0x0905: ("d",), 0x0906: ("d",),
             0x0907: ("d",), 0x0908: ("c", 0x1A), 0x0909: ("d",), 0x090A: ("d",), 0x090F: ("c", 0xAD),
             0x0910: ("c", 0xB0), 0x0911: ("c", 0xA8), 0x0912: ("c", 0x00), 0x0913: ("d",), 0x0914: ("d",),
             0x0915: ("d",)}
    row0 = [{"c0": 0x20 + 8 * (a - ROW_BASES[0]), "spec": sp, "fld": ("ET" if a <= 0x090A else "MPH")}
            for a, sp in sorted(fixed.items())]
    row2 = [{"c0": 0x20 + 8 * (0x0933 + j - ROW_BASES[2]), "spec": ("c", code), "fld": "FROM"}
            for j, code in enumerate([0xE6, 0xF2, 0xEF, 0xED, 0xDA])]
    row2 += [{"c0": 0x20 + 8 * (0x0938 + j - ROW_BASES[2]), "spec": ("f", "from", j), "fld": "FROM"}
             for j in range(12)]
    row3 = [{"c0": 0x20 + 8 * (0x094C + j - ROW_BASES[3]), "spec": ("c", code), "fld": "TO"}
            for j, code in enumerate([0xF4, 0xEF, 0x00, 0xDA])]
    row3 += [{"c0": 0x20 + 8 * (0x0950 + j - ROW_BASES[3]), "spec": ("f", "to", j), "fld": "TO"}
             for j in range(12)]
    fields = {"from": city_fields, "to": city_fields}
    lines = {}
    per_field: dict = {}
    union: set = set()
    for name, cl in (("row $0900 ET/MPH", row0), ("row $0930 FROM", row2), ("row $0948 TO", row3)):
        s: set = set()
        mode6_line_tiles(cl, fields, font, s, per_field)
        lines[name] = s
        union |= s
    pic = picture_tile_keys()
    new = union - pic
    print("mode-6 text tiles (1.5x, 8x8, 0/1 patterns, blank included):")
    for name, s in lines.items():
        print(f"  {name:18s} {len(s):4d} distinct tiles")
    print(f"  union of the three mode-6 lines: {len(union)} distinct tiles; in map_0000.chr already: "
          f"{len(union & pic)} (blank); NEW beyond the picture: {len(new)}")
    fld_txt = {f: len(per_field.get(f, ())) for f in ("ET", "MPH", "FROM", "TO")}
    print(f"  per field (tiles touched, boundary tiles count for both): {fld_txt}")
    used = len(pic) + len(new)
    print(f"  $0000 with the picture: {len(pic)} picture + {len(new)} text = {used} / {BUDGET} "
          f"(free for text: {BUDGET - len(pic)})")
    et_new = len(lines["row $0900 ET/MPH"] - pic)
    from_to_new = len((lines["row $0930 FROM"] | lines["row $0948 TO"]) - pic)
    s_m, s_e = set(), set()
    mode6_line_tiles([c for c in row0 if c["fld"] == "MPH"], fields, font, s_m, {})
    mode6_line_tiles([c for c in row0 if c["fld"] == "ET"], fields, font, s_e, {})
    print(f"  MPH cells alone: {len(s_m - pic)} new tiles; ET cells alone: {len(s_e - pic)} new (a text row is one table: "
          f"ET/MPH row cannot be split)")
    print(f"  split test: ET/MPH row alone {et_new} new; FROM+TO rows {from_to_new} new; "
          f"$1000 free for text {SPLIT_FREE_1000}: FROM+TO {'fits' if from_to_new <= SPLIT_FREE_1000 else 'does NOT fit'}; "
          f"ET/MPH in $0000 with the picture: {'fits' if len(pic) + et_new <= BUDGET else 'does NOT fit'}")
    # ---- 1.0x alternative (one tile per char); status codes included, status line scroll not modelled
    occ = set()
    for cl in row0 + row2 + row3:
        if cl["spec"][0] == "c":
            occ.add(cl["spec"][1])
        elif cl["spec"][0] == "d":
            occ.update(DIGITS)
    for f in city_fields:
        occ.update(f)
    for s in [s for _, s in stat] + place_a + place_b:
        occ.update(s)
    keys1 = {bytes(glyph_bits(font, c)) for c in occ}
    new1 = keys1 - pic
    print(f"alternative 1.0x (not built; text 8 px per char, picture unchanged): {len(occ)} char codes -> {len(keys1)} "
          f"tiles, {len(new1)} new; $0000 {len(pic) + len(new1)} / {BUDGET} "
          f"({'fits' if len(pic) + len(new1) <= BUDGET else 'does not fit'}); status line needs its scroll split")
    print(f"geometry check vs cl_map.png (1.0 = exact glyph match): {screenshot_geometry(font)}")
    print("status line (mode 2, scroller): NOT counted (open); its window moves with $070D/$070E, see the doc")
    if used > BUDGET:
        fail(f"1.5x mode-6 text does not fit $0000: {used} tiles, budget {BUDGET} (1.0x alternative above)")
    print("text result: 1.5x fits")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    try:
        if cmd in ("all", "dash"):
            dash_task(MAP_STATES)
        if cmd in ("all", "text"):
            rc = text_task()
            sys.exit(rc)
        if cmd not in ("all", "dash", "text"):
            print("usage: nes_map_text.py [all|dash|text]")
            sys.exit(2)
        sys.exit(0)
    except Fail as f:
        sys.exit(f.code)
