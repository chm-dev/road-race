#!/usr/bin/env python3
"""Game Boy / Game Boy Color driving-screen asset pipeline (planning data, tools only).

Turns the extracted Atari ground truth into a 256-source-row GB driving picture:

    * 256 x 256 px source map = 32 x 32 BG tiles; every display line L (0..143) shows ONE source
      pixel row r(L) of that map with its own SCX and SCY (STAT/HBlank kernel), written below:
          display 0..9     horizon rows  = Atari beam lines 73..82 (top 3 horizon lines cropped)
          display 10..111  road rows     = Atari beam lines 83..184, 1:1 mode-E pixels
          display 112..143 dashboard     = Atari hi-res dashboard squeezed 2:1 (h=0 sample per clock)
      The GB x window is Atari wide-playfield pixels p = 16..175 (clocks $30..$CF); screenshot
      x = 8 + 2p in the Altirra frames.
    * Source-row allocation (exactly 256 rows, no slack):
          rows   0.. 31  dashboard rows (4 tile rows, 32 rows, 20 tiles wide)
          rows  32..119  road base rows, lines 97..184 (88 rows, 11 tile rows)
          rows 120..207  road marking-on variants, lines 97..184 (88 rows, 11 tile rows)
          rows 208..235  road second-window rows, lines 83..96 (14 lines x 2 rows = 28 rows)
          rows 236..255  horizon pool (20 rows: 19 set rows + 1 shared blank row; mesa sets use
                         slots 4..18 and keep the mixed tile row 29 pure road, skyline uses 0..18)
    * Per line the row content holds linear bitmap pixels [base, base+256); the runtime computes the
      line window start w (Atari GPS geometry) and sets SCX = w - base (0..96).  Road lines 83..96
      have two rows because their window-start range spans 98..124 px (> 96 = 256 - 160).
    * Horizon content is a set swap: one mesa set per leg terrain $09-$0E (11..15 rows, S0 2451) or
      one skyline set per destination city (10..19 rows, S0 5304); rows are 1:1 linear bitmap
      circles [S0+192k, +256), selected by k = k0 + (beam-70), d = (w0-S0) mod 192.  A single set
      leaves the 96-px gap (d > 96) that the NES 512-px rows had at 1.5x; the measured exposure is
      in the report.
    * GBC: 2bpp tiles, 8 BG palettes x 4 RGB555 colours from the accepted mockup report; palette
      per 8x8 source-map cell.  DMG: 4 green shades, explicit day/night colour shade maps; the
      tile bytes carry the shade index directly (one BG palette maps 0..3 to the four shades).
    * Dashboard: the accepted 32x160 squeezed art rendered from Atari mode-2 chars + PMG
      (dash_atari.py) for all dash_g4 states; static cells, per-cell tile variants and palette /
      shade tile banks.  Messages: 16-char OS-font lines as 8x8 2bpp glyph tiles.

Subcommands:
    gen       write assets/gb/ (tiles, maps, tables, manifest.json, report.json)
    check     reconstruct the accepted day/night GBC+DMG mockup frames from the generated data
              (+ message overlay) and compare against shots/gb_mockups/gb_*.png -> check_report.json
    tiles     print the tile / row budget table
    emit-c    write C tables to assets/gb/c/ (never src/); --out DIR overrides
    python -I tools/gb_assets.py gen|check|tiles|emit-c
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import road_model as rm  # noqa: E402
import road_validate as rv  # noqa: E402
import road_bitmap as rb  # noqa: E402
import atari_skyline as AS  # noqa: E402
import city_skyline as CS  # noqa: E402
import dash_atari as DA  # noqa: E402
import dash_msg as DM  # noqa: E402
import dash_g4 as G  # noqa: E402
import atari_sprite_model as SM  # noqa: E402

OUT = ROOT / "assets" / "gb"
DATA = ROOT / "tests" / "data"
SHOTS = ROOT / "shots" / "gb_mockups"
ATARI = ROOT / "assets" / "atari" / "extracted"

W, H = 160, 144
VIS0, VIS1 = 16, 175               # Atari wide-playfield pixels of the GB x window (inclusive)
VIS = W
EXACT_MAX = 256 - VIS               # 96: max window-start offset in a 256-px source row
DAY_PNG = ROOT / "shots" / "atari" / "survey" / "drive_cruise_600.png"
DAY_RAM = ROOT / "shots" / "atari" / "survey" / "drive_cruise_600_ram.bin"
NIGHT_PNG = ROOT / "shots" / "spike_a_flicker" / "atari_night" / "night_00000.png"
NIGHT_RAM = ROOT / "shots" / "spike_a_flicker" / "atari_night" / "night_00000_ram.bin"
NIGHT_GTIA = ROOT / "shots" / "spike_a_flicker" / "atari_night" / "night_00000_gtia.json"
NIGHT_TRACE = DATA / "road_trace_night.json.gz"
DAY_TRACE = DATA / "road_trace_day.json.gz"
MOCKUP_REPORT = SHOTS / "mockup_report.json"

# ---- source-map row allocation (exact, 256 rows) -------------------------------------------
DASH_Y0, DASH_N = 0, 32
ROAD_BASE_Y0, ROAD_BASE_N = 32, 88      # lines 97..184
ROAD_VAR_Y0, ROAD_VAR_N = 120, 88       # lines 97..184 marking-on
ROAD_SPLIT_Y0, ROAD_SPLIT_N = 208, 28   # lines 83..96 x {A, B}
HZ_Y0, HZ_SLOTS = 236, 20
assert DASH_Y0 + DASH_N == ROAD_BASE_Y0 and ROAD_BASE_Y0 + ROAD_BASE_N == ROAD_VAR_Y0
assert ROAD_VAR_Y0 + ROAD_VAR_N == ROAD_SPLIT_Y0 and ROAD_SPLIT_Y0 + ROAD_SPLIT_N == HZ_Y0
assert HZ_Y0 + HZ_SLOTS == 256

# horizon circle alignment at 1:1 (window 160, row 256, row stride 192)
S0_MESA = 2451       # normal w0 range 2453..2492 -> d 2..41 (as the NES alignment at 1.5x)
S0_SKY = 192 * 27 + 120   # mod 192 = 120: skyline max 19 content rows; traced skyline d 53..55
TERRAINS = list(range(0x09, 0x0F))
NCITY = 25
CITY_NAMES = json.loads((DATA / "atari_legs.json").read_text(encoding="utf-8"))["cities"][:NCITY]
TRACES = ["day", "night", "snow", "fog", "city", "city_skyline", "steering"]

# DMG / GBC constants taken from the accepted mockup tool (kept identical for the check)
DMG_SHADES = [(155, 188, 15), (139, 172, 15), (48, 98, 48), (15, 56, 15)]
DAY_SHADE = {tuple(map(int, k)): v for k, v in {
    (76, 98, 218): 1, (205, 198, 210): 0, (103, 0, 0): 2, (54, 0, 0): 3, (173, 82, 22): 2,
    (54, 79, 0): 2, (0, 2, 0): 3, (131, 41, 0): 1, (90, 0, 0): 1, (40, 0, 0): 1, (0, 0, 0): 3,
    (0, 130, 103): 0, (170, 164, 173): 1, (0, 20, 99): 2, (148, 161, 255): 0, (203, 213, 85): 0,
    (167, 179, 39): 0, (255, 170, 191): 0, (254, 135, 155): 0}.items()}
NIGHT_SHADE = {tuple(map(int, k)): v for k, v in {
    (22, 21, 23): 2, (0, 0, 0): 3, (62, 60, 63): 2, (103, 100, 106): 1, (131, 126, 133): 1,
    (170, 164, 173): 1, (76, 98, 218): 1, (0, 20, 99): 2, (148, 161, 255): 0, (203, 213, 85): 0,
    (167, 179, 39): 0, (255, 170, 191): 0, (254, 135, 155): 0, (183, 66, 142): 1}.items()}


# --------------------------------------------------------------------------- small helpers
def jload(path: Path):
    raw = path.read_bytes()
    if path.suffix == ".gz":
        import gzip
        raw = gzip.decompress(raw)
    return json.loads(raw)


def sha1(b: bytes) -> str:
    return hashlib.sha1(b).hexdigest()


def gb_rgb(c):
    return tuple(int(v) & 0xF8 for v in c)


def dist2(a, b):
    return sum((int(a[i]) - int(b[i])) ** 2 for i in range(3))


def atari_palette() -> list[tuple[int, int, int]]:
    pal = json.loads((DATA / "palette_map.json").read_text(encoding="utf-8"))["atari_palette"]["rgb"]
    return [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in pal]


def color_rgb(pal: list, byte: int) -> tuple[int, int, int]:
    return pal[(byte & 0xFE) >> 1]


def unpack_bitmap(bm: bytes) -> np.ndarray:
    b = np.frombuffer(bytes(bm), dtype=np.uint8)
    out = np.empty(len(b) * 4, dtype=np.uint8)
    for k in range(4):
        out[k::4] = (b >> (6 - 2 * k)) & 3
    return out


def pack_row(vals: np.ndarray) -> bytes:
    """256 2-bit values -> 64 bytes, MSB first, 4 px/byte."""
    assert len(vals) == 256
    v = np.asarray(vals, dtype=np.uint8)
    return bytes((v[0::4] << 6) | (v[1::4] << 4) | (v[2::4] << 2) | v[3::4])


def unpack_row(data: bytes) -> np.ndarray:
    b = np.frombuffer(bytes(data), dtype=np.uint8)
    out = np.empty(len(b) * 4, dtype=np.uint8)
    for k in range(4):
        out[k::4] = (b >> (6 - 2 * k)) & 3
    return out


def row_slice(bv: np.ndarray, base: int, n: int = 256, fill: int = 0) -> np.ndarray:
    out = np.full(n, fill, dtype=np.uint8)
    lo, hi = max(0, base), min(len(bv), base + n)
    if lo < hi:
        out[lo - base:hi - base] = bv[lo:hi]
    return out


def tile2bpp(idx: np.ndarray) -> bytes:
    """8x8 index array (0..3) -> GB 2bpp tile (8 bytes plane0 + 8 bytes plane1)."""
    a = np.asarray(idx, dtype=np.uint8)
    assert a.shape == (8, 8)
    p0 = bytearray(8)
    p1 = bytearray(8)
    for y in range(8):
        lo = hi = 0
        for x in range(8):
            v = int(a[y, x]) & 3
            lo = (lo << 1) | (v & 1)
            hi = (hi << 1) | ((v >> 1) & 1)
        p0[y] = lo
        p1[y] = hi
    return bytes(p0) + bytes(p1)


def decode_tile2bpp(t: bytes) -> np.ndarray:
    out = np.zeros((8, 8), dtype=np.uint8)
    for y in range(8):
        lo, hi = t[y], t[8 + y]
        for x in range(8):
            out[y, x] = ((lo >> (7 - x)) & 1) | (((hi >> (7 - x)) & 1) << 1)
    return out


def floor_div(a: int, b: int) -> int:
    return a // b


def trace_names(names):
    return [n for n in names if (DATA / f"road_trace_{n}.json.gz").exists()]


def decode_frame(doc: dict, base: bytearray, f: dict):
    zg = bytes.fromhex(f["zg"])
    zd = bytearray(zg)
    dd = bytes.fromhex(f["zd_diff"])
    for k in range(0, len(dd), 2):
        zd[dd[k]] = dd[k + 1]
    m = bytearray(base)
    m[0:0x100] = zd
    m[0x0A00:0x0AF0] = bytes.fromhex(f["dl"])
    m[0x74A6:0x750F] = bytes.fromhex(f["hs"])
    bm = rv.bitmap_at(doc, f)
    m[0x2000:0x4000] = bm
    per, _ = rm.decode(m, zd[0x07], rm.vbi_state(m))
    nl = {e["line"]: e for e in rm.nes_lines(per, m)}
    return zg, zd, bm, nl, m


# --------------------------------------------------------------------------- road rows
def road_canonical() -> dict[int, int]:
    c = {int(k): int(v) for k, v in json.loads((DATA / "road_stats.json").read_text())["canonical_row_by_line"].items()}
    c[101], c[102] = 85, 86
    return c


def pick_base(lo: int, hi: int, align: int = 8) -> int:
    """base b in [hi-EXACT_MAX, lo]; prefer a multiple of align (tile-column alignment)."""
    bmin, bmax = hi - EXACT_MAX, lo
    if bmin > bmax:
        raise ValueError(f"window span {hi - lo} does not fit a 256-px row: {lo}..{hi}")
    cand = [b for b in range(bmin, bmax + 1) if b % align == 0]
    return min(cand) if cand else lo


def marking_pixels() -> dict[int, int]:
    """line 97..184 -> linear bitmap pixel index of its centre-line dash (MARK_PIX step)."""
    out = {}
    for s, a, b in rm.marking_steps():
        bit = (s + 1) % 4
        for addr, ln in ((a, 97 + 2 * s), (b, 98 + 2 * s)):
            if ln <= 184:
                out[ln] = (addr - 0x2000) * 4 + bit
    return out


def collect_facts(names):
    """Decode every traced frame once: road window starts, horizon windows + trace bitmap windows."""
    road_s = {L: [] for L in range(83, 185)}
    hz = []          # dict per horizon/extension line-frame with content (and all samples)
    counts = {}
    for name in names:
        doc = rv.load(DATA / f"road_trace_{name}.json.gz")
        base = rv.base_memory(doc)
        n = 0
        for f in doc["frames"]:
            zg, zd, bm, nl, m = decode_frame(doc, base, f)
            n += 1
            dl = bytes.fromhex(f["dl"])
            lms = dl[0x0F] | dl[0x10] << 8
            avail = (bm[i // 4] >> (6 - 2 * (i % 4))) & 3 if False else None
            w0 = nl[70]["pix0"] + VIS0
            # horizon lines / skyline extension lines
            for L in range(73, 89):
                if nl[L]["pix0"] != nl[70]["pix0"] + 192 * (L - 70):
                    continue
                hz.append({"trace": name, "i": f["i"], "L": L, "w": nl[L]["pix0"] + VIS0, "w0": w0,
                           "zg30": zg[0x30], "zg33": zg[0x33], "zg34": zg[0x34], "lms": lms,
                           "city": zg[0x3D]})
            if m[0x34] & 0x80 and lms >= 0x2400:
                # skyline set active: lines 83..88 are extension rows (already skipped above)
                pass
            for L in range(83, 185):
                if L <= 88 and nl[L]["pix0"] == nl[70]["pix0"] + 192 * (L - 70):
                    continue                      # skyline extension line, not a road row
                # lines 101/102 (pair 9): the Atari jump-back reads bitmap rows 64/65, whose content equals
                # the natural rows 85/86; the NES layout uses the natural rows (CANON 85/86), same here.
                extra = 192 * 20 if L in (101, 102) else 0
                road_s[L].append(nl[L]["pix0"] + VIS0 + extra)
        counts[name] = n
    return road_s, hz, counts


# --------------------------------------------------------------------------- horizon sets
def krange(content, s0):
    lo, hi = content
    if lo is None:
        return (1, 0)
    kmin = (lo - VIS - 192 - s0) // 192 + 1
    while s0 + 192 * kmin + 191 + VIS <= lo:
        kmin += 1
    kmax = (hi - s0) // 192
    return kmin, kmax


def horizon_sets():
    """Build every mesa / skyline bitmap and its 1:1 source rows."""
    base = AS.BASE.read_bytes()
    sets = {}
    for kind, keys in (("mesa", TERRAINS), ("sky", range(NCITY))):
        for key in keys:
            if kind == "mesa":
                bm = bytes(AS.build(base, key - 8, None))
                bv = unpack_bitmap(bm)
                ext = CS.content_extent(bv, 0, 192 * 40)
                s0 = S0_MESA
                slot0 = 4
            else:
                bm = bytes(AS.build(base, None, key))
                bv = unpack_bitmap(bm)
                ext = CS.content_extent(bv, 192 * 40, 192 * 64)
                s0 = S0_SKY
                slot0 = 0
            kmin, kmax = krange(ext, s0)
            rows = {}
            slots = []
            slot = slot0
            for k in range(kmin, kmax + 1):
                vals = row_slice(bv, s0 + 192 * k, 256, 0)
                if vals.any():
                    rows[k] = vals
                    slots.append(slot)
                    slot += 1
                else:
                    slots.append(None)
            max_slot = 19 if kind == "sky" else 19
            if slot - 1 > max_slot:
                raise SystemExit(f"{kind} {key}: {slot - slot0} rows > pool slots ({kmin}..{kmax})")
            sets[(kind, key)] = {
                "kind": kind, "key": key, "bitmap": bm, "bv": bv, "extent": list(ext),
                "kmin": kmin, "kmax": kmax, "s0": s0, "slot0": slot0,
                "slots": slots, "rows": rows, "blank_slot": 0 if kind == "mesa" else 19,
                "nonblank_rows": len(rows), "krange_rows": kmax - kmin + 1,
                "slots_used": slot - slot0,
            }
            assert slot - slot0 <= (16 if kind == "mesa" else 19)
            if kind == "sky" and slot - slot0 > 19:
                raise SystemExit(f"skyline {key}: {slot - slot0} rows > 19")
    return sets


def horizon_select(sets, terrain: int, city: int, phase: str, w0: int, L: int):
    """(slot, d, k, setkey) for Atari beam line L (73..88) with horizon line-70 window start w0."""
    if phase == "mesa":
        s = sets[("mesa", terrain)]
    else:
        s = sets[("sky", city)]
    k0 = (w0 - s["s0"]) // 192
    d = (w0 - s["s0"]) - 192 * k0
    k = k0 + (L - 70)
    if s["kmin"] <= k <= s["kmax"] and s["slots"][k - s["kmin"]] is not None:
        return s["slots"][k - s["kmin"]], d, k, s
    return s["blank_slot"], d, k, s


def horizon_phase(zg30: int, zg33: int, zg34: int, lms: int) -> str:
    if not zg34 & 0x80:
        return "mesa"
    if lms < 0x2400:
        return "mesa"
    return "sky"


# --------------------------------------------------------------------------- gen: road + horizon
def build_road(road_s):
    """Per-line bases/rows and the raw row data (2-bit bitmap values)."""
    bm_clean = bytes(rb.clear_markings(bytearray((ATARI / "road_bitmap_2000_3fff.bin").read_bytes())))
    bv = unpack_bitmap(bm_clean)
    canon = road_canonical()
    marks = marking_pixels()
    rows = {}        # map_row -> np.uint8[256]
    lines = {}
    for L in range(83, 185):
        s = road_s[L]
        if not s:
            raise SystemExit(f"no road samples for line {L}")
        lo, hi = min(s), max(s)
        if L <= 96:
            if hi - lo > EXACT_MAX:
                bA = pick_base(lo, lo + EXACT_MAX)
                t = bA + EXACT_MAX
                loB = min(v for v in s if v > t)
                bB = pick_base(loB, hi)
                specs = [(bA, lo, t, f"s <= {t}"), (bB, t + 1, hi, f"s > {t}")]
            else:
                specs = [(pick_base(lo, hi), lo, hi, "always")]
        else:
            specs = [(pick_base(lo, hi), lo, hi, "always")]
        entries = []
        for j, (b, clo, chi, use) in enumerate(specs):
            vals = row_slice(bv, b, 256, 0)       # outside the 32768-px bitmap: ground/sky (0)
            if L <= 96:
                mr = ROAD_SPLIT_Y0 + 2 * (L - 83) + j
            else:
                mr = ROAD_BASE_Y0 + (L - 97)
            rows[mr] = vals
            sel = [v for v in s if clo <= v <= chi]
            entries.append({"map_row": mr, "base": b, "use": use,
                            "s_min": int(min(sel)), "s_max": int(max(sel))})
            if not all(0 <= (v - b) <= EXACT_MAX for v in sel):
                raise SystemExit(f"line {L} row {j}: windows outside base {b}")
        # variant row (marked lines 97..184)
        var = None
        if L >= 97:
            mr = ROAD_VAR_Y0 + (L - 97)
            vals = rows[ROAD_BASE_Y0 + (L - 97)].copy()
            ml = marks[L] - (canon[L] * 192)         # mark column in the canonical bitmap row
            b = entries[0]["base"]
            off = marks[L] - b                       # mark column in this 256-px source row
            if 0 <= off < 256:
                vals[off] = 1
            else:
                raise SystemExit(f"line {L}: mark column {off} outside its source row")
            rows[mr] = vals
            var = {"map_row": mr, "mark_col": int(off), "mark_bitmap_col": int(ml),
                   "bitmap_pixel": int(marks[L]), "always_on": L == 97}
        lines[L] = {"beam": L, "display_row": L - 73, "canonical_row": canon[L],
                    "s_min": int(lo), "s_max": int(hi), "span": int(hi - lo),
                    "rows": entries, "two_rows": len(entries) == 2, "variant": var,
                    "base_rel": [int(entries[0]["base"] - 192 * canon[L]), int(hi - 192 * canon[L])]}
    return rows, lines, bv


def gen():
    OUT.mkdir(parents=True, exist_ok=True)
    names = trace_names(TRACES)
    print("decoding traces:", names, flush=True)
    road_s, hz, trace_counts = collect_facts(names)

    # ---- road
    road_rows, road_lines, road_bv = build_road(road_s)
    road_bin = b"".join(pack_row(road_rows[r]) for r in range(ROAD_BASE_Y0, ROAD_SPLIT_Y0 + ROAD_SPLIT_N))
    (OUT / "road_rows.bin").write_bytes(road_bin)
    two = [L for L, e in road_lines.items() if e["two_rows"]]
    print("road rows", len(road_rows), "two-row lines", two, flush=True)

    # ---- horizon sets
    sets = horizon_sets()
    # validate horizon against every traced horizon/extension line-frame
    pal = atari_palette()
    stat = defaultdict(Counter)
    hz_traces = defaultdict(lambda: {"line_frames": 0, "content_frames": 0, "gap_frames": 0,
                                     "gap_pixels": 0, "uncovered": 0})
    # trace bitmaps are needed for content/pixel check: re-decode a second time (only horizon lines)
    trace_bv = {}
    for name in names:
        doc = rv.load(DATA / f"road_trace_{name}.json.gz")
        base = rv.base_memory(doc)
        for f in doc["frames"]:
            zg, zd, bm, nl, m = decode_frame(doc, base, f)
            bv = unpack_bitmap(bm)
            w0 = nl[70]["pix0"] + VIS0
            lms = nl[70]["addr"] if False else (m[0x0A0F] | m[0x0A10] << 8)
            for L in range(73, 89):
                if nl[L]["pix0"] != nl[70]["pix0"] + 192 * (L - 70):
                    continue
                w = nl[L]["pix0"] + VIS0
                phase = horizon_phase(zg[0x30], zg[0x33], zg[0x34], lms)
                slot, d, k, s = horizon_select(sets, zg[0x30], zg[0x3D], phase, w0, L)
                ts = hz_traces[name]
                ts["line_frames"] += 1
                want = bv[w:w + VIS]
                content = bool(want.any())
                if content:
                    ts["content_frames"] += 1
                row = s["rows"].get(k)
                if row is None:
                    if content:
                        ts["uncovered"] += 1
                        stat[name]["uncovered"] += 1
                    continue
                # row we store in the map for slot (256 px) sampled with scroll d
                xs = (np.arange(VIS) + d) % 256
                got = row[xs]
                diff = int((got != want).sum())
                if diff:
                    stat[name]["diff_px"] += diff
                    if d > EXACT_MAX:
                        ts["gap_frames"] += 1
                        ts["gap_pixels"] += diff
                        stat[name]["gap_lines"] += 1
                        stat[name]["gap_px"] += diff
                stat[name]["checked"] += 1
    # write horizon row binary files
    def set_rows_bin(kind, keys):
        out = bytearray()
        meta = {}
        for key in keys:
            s = sets[(kind, key)]
            for slot in range(HZ_SLOTS):
                vals = np.zeros(256, dtype=np.uint8)
                if slot >= s["slot0"]:
                    # find k mapped to this slot
                    idx = slot - s["slot0"]
                    if 0 <= idx < len(s["slots"]):
                        k = s["kmin"] + idx
                        if s["slots"][idx] is not None and k in s["rows"]:
                            vals = s["rows"][k]
                out += pack_row(vals)
            meta[str(key)] = {kk: s[kk] for kk in ("kmin", "kmax", "s0", "slot0", "blank_slot", "nonblank_rows",
                                                     "krange_rows", "extent")}
            meta[str(key)]["slots"] = s["slots"]
            meta[str(key)]["nonblank_ks"] = [s["kmin"] + i for i, v in enumerate(s["slots"]) if v is not None]
        return bytes(out), meta

    mesa_bin, mesa_meta = set_rows_bin("mesa", TERRAINS)
    sky_bin, sky_meta = set_rows_bin("sky", range(NCITY))
    (OUT / "horizon_mesa.bin").write_bytes(mesa_bin)
    (OUT / "horizon_skyline.bin").write_bytes(sky_bin)
    # sanity: rebuild expected trace coverage with the written rows (checked above using in-memory rows)

    # ---- manifest step 1
    layout = {
        "screen": [W, H], "atari_window_p": [VIS0, VIS1], "source_map": [256, 256],
        "row_allocation": {
            "dashboard": [DASH_Y0, DASH_N], "road_base_lines_97_184": [ROAD_BASE_Y0, ROAD_BASE_N],
            "road_marking_on_lines_97_184": [ROAD_VAR_Y0, ROAD_VAR_N],
            "road_second_window_lines_83_96": [ROAD_SPLIT_Y0, ROAD_SPLIT_N],
            "horizon_pool": [HZ_Y0, HZ_SLOTS], "total": 256,
        },
        "horizon": {"S0_MESA": S0_MESA, "S0_SKY": S0_SKY, "stride": 192, "window": VIS,
                    "max_window_offset": EXACT_MAX, "mesa_slot0": 4, "sky_slot0": 0,
                    "mesa_blank_slot": 0, "sky_blank_slot": 19},
        "display": {"horizon_rows": [0, 9], "horizon_atari_lines": [73, 82],
                    "road_rows": [10, 111], "road_atari_lines": [83, 184],
                    "dashboard_rows": [112, 143], "top_3_horizon_lines_cropped": [70, 72]},
    }
    (OUT / "layout.json").write_text(json.dumps(layout, indent=1) + "\n", encoding="utf-8")
    road_doc = {
        "source": "road_bitmap_2000_3fff.bin (markings cleared) + road_model.marking_steps",
        "canonical_row_note": "CANON rows from tests/data/road_stats.json; lines 101/102 jump-back rows = 85/86",
        "row_format": "road_rows.bin: rows 32..235 in map-row order, 64 bytes/row (256 px, 2 bits/px MSB first); "
                      "value 0 COLBK ground, 1 COLPF0, 2 COLPF1, 3 COLPF2 road. Outside the 32768-px bitmap: value 0.",
        "lines": {str(k): v for k, v in road_lines.items()},
        "two_row_lines": two,
        "row_b_rows": {str(L): road_lines[L]["rows"][1] for L in two},
        "row_a_bases": {str(L): road_lines[L]["rows"][0]["base"] for L in range(83, 97)},
        "row_b_bases": {str(L): road_lines[L]["rows"][1]["base"] for L in range(83, 97)},
        "row_b_threshold": {str(L): road_lines[L]["rows"][0]["base"] + EXACT_MAX for L in range(83, 97)},
        "tile_rows": {"road_base": [4, 14], "road_variant": [15, 25], "road_split": [26, 29], "horizon": [29, 31]},
    }
    (OUT / "road.json").write_text(json.dumps(road_doc, indent=1) + "\n", encoding="utf-8")
    colours = json.loads((DATA / "city_skylines_per_city.json").read_text(encoding="utf-8"))
    hz_doc = {
        "source": "assets/atari/extracted/road_bitmap_2000_3fff.bin + static copies of sub_80FC "
                  "(tools/atari_skyline.py AS.build); 1:1 linear circle rows [S0+192k, +256), fill 0 outside bitmap",
        "row_format": "horizon_mesa.bin: 6 terrains x 20 slots x 64 bytes; horizon_skyline.bin: 25 cities x 20 slots "
                      "x 64 bytes (slot = map row 236+slot); value 0..3 = sky/COLPF0/COLPF1/COLPF2.",
        "mesa": mesa_meta, "skyline": sky_meta,
        "terrain_names": {str(t): f"${t:02X}" for t in TERRAINS},
        "city_names": {str(c): CITY_NAMES[c] if c < len(CITY_NAMES) else str(c) for c in range(NCITY)},
        "city_colours": {str(e["city"]): {"name": e["name"], "day": e["day_COLPF0_1_2"], "night": e["night_COLPF0_1_2"],
                                           "fog": e["fog"]} for e in colours["colours"]},
        "trace_validation": {k: {kk: int(vv) for kk, vv in v.items()} for k, v in stat.items()},
        "trace_stats": {k: dict(v) for k, v in hz_traces.items()},
        "selection_rule": "phase mesa if ($34 bit7=0 or LMS<$2400) else sky ($33!=8 gives 6 extension lines 83-88); "
                          "k0 = floor((w0-S0)/192), d = w0-S0-192*k0; line L uses k=k0+(L-70); if kmin<=k<=kmax "
                          "slot=slots[k-kmin] else blank_slot; SCX=d (single set: d>96 is the gap, right edge wraps).",
        "row_counts": {
            "mesa_per_terrain": {str(t): sets[("mesa", t)]["nonblank_rows"] for t in TERRAINS},
            "skyline_per_city": {str(c): sets[("sky", c)]["nonblank_rows"] for c in range(NCITY)},
            "mesa_worst": max(sets[("mesa", t)]["nonblank_rows"] for t in TERRAINS),
            "skyline_worst": max(sets[("sky", c)]["nonblank_rows"] for c in range(NCITY)),
        },
    }
    (OUT / "horizon.json").write_text(json.dumps(hz_doc, indent=1) + "\n", encoding="utf-8")

    # ---- remaining sections (dashboard, messages, palettes, check data)
    from gb_assets_core import gen_core  # noqa: E402  (separate file keeps this file readable)
    core = gen_core(sys.modules[__name__], OUT)
    manifest = {
        "generated_by": "tools/gb_assets.py gen",
        "git_branch": "gb-port",
        "sources": {
            "road_bitmap": "assets/atari/extracted/road_bitmap_2000_3fff.bin",
            "day_snapshot": "shots/atari/survey/drive_cruise_600.png/_ram.bin",
            "night_snapshot": "shots/spike_a_flicker/atari_night/night_00000.png/_ram.bin",
            "mockup_palettes": "shots/gb_mockups/mockup_report.json",
            "traces": names, "trace_frames": trace_counts,
            "palette": "tests/data/palette_map.json atari_palette.rgb",
            "skyline_colours": "tests/data/city_skylines_per_city.json",
        },
        "hashes": {p.name: sha1(p.read_bytes()) for p in sorted(OUT.glob("*.bin"))},
        "layout": layout, "road": {"two_row_lines": two,
                                    "rows": {str(L): road_lines[L]["rows"] for L in range(83, 185)}},
        "horizon": hz_doc["row_counts"], "horizon_trace_validation": hz_doc["trace_validation"],
        "core": core,
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    print("wrote", OUT, "road rows", len(road_rows), "mesa", mesa_bin.__len__(), "sky", sky_bin.__len__(),
          "two-row lines", two, flush=True)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("gen", "check", "tiles", "emit-c"))
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    if args.cmd == "gen":
        return gen()
    if args.cmd == "check":
        import gb_assets_core as core
        return core.check(sys.modules[__name__], OUT)
    if args.cmd == "tiles":
        import gb_assets_core as core
        return core.tiles(sys.modules[__name__], OUT)
    if args.cmd == "emit-c":
        import gb_assets_core as core
        out = args.out or (OUT / "c")
        return core.emit_c(sys.modules[__name__], OUT, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
