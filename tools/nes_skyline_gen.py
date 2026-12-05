#!/usr/bin/env python3
"""City approach / skyline for the MAIN ROM (D20 option A, layout L1): generated data + host checks.

Ground truth (nothing redrawn):
  * the horizon bitmap = assets/atari/extracted/road_bitmap_2000_3fff.bin (day trace, live) + the Atari's own leg-start
    copies horizon_blit $80FC (tools/atari_skyline.py build(): per-terrain mesa strip + ground strip, per-city skyline
    halves from the entry image), checked there byte for byte against the 7 live trace bitmaps;
  * the circle-row layout of docs/CITY_SKYLINE.md (tools/city_skyline.py, D20 option A): one NES nametable pixel row
    (512 px, vertical mirroring) = linear Atari pixels [s_k, s_k + 342) of the horizon bitmap, s_k = S0 + 192 k,
    NES x -> Atari a = (2x + 1) // 3 (the D15 1.5x rule of prototype A: scroll X = (3d >> 1) - 2 with d = w0 - s_k);
  * skyline colours: VBI $BE70-$BECB static tables tab_4592/45AB/45C4 (day), tab_45DD/45F6/460F (night) of the entry
    image; fog (terrain $0E) = $04 x 3 (code constant $BE7C).  A live capture can override them later:
    tests/data/re_skyline_colours.json (if present) {"cities": {"<id>": {"day": [pf0, pf1, pf2], "night": [...]}}}.

Layout (docs/NES_SCREEN_LAYOUT.md section 6, as built):
  * mesa set (per leg terrain $09-$0E): circles kmin_t.. (<= 16 slots) in rows Y 96-111 (T12-T13), S0 = 2447
    (= prototype A's horizon alignment: 4*($0A0F-$63) - fine + KH with KH = 9 is d of circle 0);
  * skyline set (per destination city): circles 39-58 (20 slots, the union of all 22 images) in Y 96-111 + 224-227
    (T28), S0 = 83 (tools/atari_skyline.py S0_SKY);
  * blank row Y 88 (T11, sky tile everywhere, never rewritten): every circle outside a set, and every horizon line
    while a set is being uploaded;
  * CHR: non-blank tiles of a set in the $0000 pool slots 32-121 (<= 90), blank cells use the road set's sky tile.
  * per line the kernel reads Y = YT[hx + j] and the coarse-Y bits YC[hx + j] (_SKYTAB, page-aligned); hx and jh = d
    come from src/nes/city.s (k0 / d by a q -> (q div 3, q mod 3) table, q = w0 >> 6).

Outputs (generated, do not edit):
  src/nes/gen/sky_data.s   per-set records in PRG banks 1-3 (_CODE_1.._CODE_3): tiles, NT0 T12-T13, NT1 T12-T13
                           [, NT0 T28, NT1 T28]
  src/nes/gen/sky_tab.s    bank 0 (_ROADINIT): set table, colour tables, q div/mod 3; _SKYTAB: YT / YC; constants
  src/nes/gen/sky_gen.json metadata for the tests

    python -I tools/nes_skyline_gen.py gen
    python -I tools/nes_skyline_gen.py check    # host check: NES rows vs live trace bitmaps, YT model, colours
    python -I tools/nes_skyline_gen.py gap [--json tests/data/nes_skyline_gap.json]   # D20-terms gap exposure
    python -I tools/nes_skyline_gen.py model STATE.json   # (tests) expected jh/hx/ly/lc for NES RAM states
    python -I tools/nes_skyline_gen.py shots CAPS.json    # (tests) mesa horizon screenshots vs the Atari model
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_skyline as AS  # noqa: E402   (read only)
import city_skyline as CS  # noqa: E402    (read only)
import spike_a_gen as S  # noqa: E402      (read only)
from road_bitmap import clear_markings  # noqa: E402
from road_validate import load  # noqa: E402

ROOT = CS.ROOT
GEN = ROOT / "src" / "nes" / "gen"
DATA = ROOT / "tests" / "data"
OVERRIDE = DATA / "re_skyline_colours.json"

S0_M = CS.W0_NORMAL_MIN - 2          # 2447: prototype A's horizon alignment (KH = 9)
S0_S = AS.S0_SKY                     # 83
KMIN_S, KMAX_S = 39, 58              # skyline circles (union of all 22 images)
B = 19                               # blank prefix of a YT region (19 lines: 13 horizon + 6 extension)
M_SLOTS, S_SLOTS = 16, KMAX_S - KMIN_S + 1
M_BASE, S_BASE = 0, B + M_SLOTS + B  # YT regions: mesa [0, 54), skyline [54, 113)
M_XMAX, S_XMAX = M_SLOTS + B, S_SLOTS + B
Y_M = list(range(96, 112))
Y_S = list(range(96, 112)) + list(range(224, 224 + S_SLOTS - 16))
Y_BLANK = 88                         # T11 row 0: sky tile in every cell (never rewritten)
POOL0, POOL_N = 32, 90
BANKS = (1, 2, 3)
BANK_BYTES = 0x4000
TERRAINS = list(range(0x09, 0x0F))   # leg terrains $09-$0E (terrain_y 1-6)
NCITY = 25
SET_MESA0, SET_SKY0 = 0, len(TERRAINS)   # set ids: 0-5 mesa per terrain, 6-30 skyline per city
JOBS = {"tiles": 0x0200, "nt0_12": 0x2180, "nt1_12": 0x2580, "nt0_28": 0x2380, "nt1_28": 0x2780}
EXT_LINES = 6                        # road lines 83-88 (kernel lines 13-18) in skyline mode
KS_S, DS_S = divmod(S0_S, 192)
KS_M, DS_M = divmod(S0_M, 192)


# ----------------------------------------------------------------------------- bitmaps and circle rows
def base_bitmap() -> bytes:
    return AS.BASE.read_bytes()


def bv_of(bm: bytes) -> np.ndarray:
    return CS.L.unpack_bitmap(bm)


def circle_row(bv: np.ndarray, s0: int, k: int) -> np.ndarray:
    s = s0 + 192 * k
    idx = s + (2 * np.arange(512) + 1) // 3
    out = np.zeros(512, np.uint8)
    ok = (idx >= 0) & (idx < len(bv))
    out[ok] = bv[idx[ok]]
    return out


def mesa_bv(terrain: int) -> np.ndarray:
    return bv_of(bytes(AS.build(base_bitmap(), terrain - 8, None)))


def sky_bv(city: int) -> np.ndarray:
    return bv_of(bytes(AS.build(base_bitmap(), None, city)))


def mesa_k(bv: np.ndarray) -> tuple[int, int]:
    ext = CS.content_extent(bv, 0, 192 * 40)
    c = CS.Circles(S0_M, ext)
    return c.kmin, c.kmax


def set_rows(bv: np.ndarray, kind: str, kmin: int) -> dict[int, np.ndarray]:
    """NES pixel rows Y -> 512 values of one set."""
    if kind == "mesa":
        return {y: circle_row(bv, S0_M, kmin + r) for r, y in enumerate(Y_M)}
    return {y: circle_row(bv, S0_S, KMIN_S + r) for r, y in enumerate(Y_S)}


def tile_rows(kind: str) -> list[int]:
    return [12, 13] if kind == "mesa" else [12, 13, 28]


def build_set(rows: dict[int, np.ndarray], kind: str, sky_tile: int) -> tuple[list[bytes], dict]:
    """tiles (pool order) + nametable cells {(ty, col64): index}."""
    img = np.zeros((240, 512), np.uint8)
    for y, r in rows.items():
        img[y] = r
    tiles: dict[bytes, int] = {}
    order: list[bytes] = []
    nt = {}
    blank = bytes(16)
    for ty in tile_rows(kind):
        for tx in range(64):
            key = S.tile_bytes(img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8])
            if key == blank:
                nt[(ty, tx)] = sky_tile
                continue
            if key not in tiles:
                tiles[key] = POOL0 + len(order)
                order.append(key)
            nt[(ty, tx)] = tiles[key]
    if len(order) > POOL_N:
        raise SystemExit(f"{kind} set: {len(order)} tiles > {POOL_N} pool slots (32-121)")
    return order, nt


def record_bytes(order: list[bytes], nt: dict, kind: str) -> bytes:
    out = bytearray(b"".join(order))
    for ty0 in (12,):
        for half in (0, 1):
            for ty in (ty0, ty0 + 1):
                out += bytes(nt[(ty, half * 32 + c)] for c in range(32))
    if kind == "sky":
        for half in (0, 1):
            out += bytes(nt[(28, half * 32 + c)] for c in range(32))
    return bytes(out)


def colours() -> dict:
    img = AS.IMG
    day = [[img[t + c] for t in (0x4592, 0x45AB, 0x45C4)] for c in range(NCITY)]
    night = [[img[t + c] for t in (0x45DD, 0x45F6, 0x460F)] for c in range(NCITY)]
    src = {"day": ["static"] * NCITY, "night": ["static"] * NCITY}
    # live Altirra captures (tools/atari_skyline_capture.py art, read only): COLPF0-2 written by the VBI in the
    # skyline phase; night = ground colour $42 of 0 or 6 ($BE85), fog terrain $0E skipped (code constant $04)
    for p in sorted(DATA.glob("re_skyline_art_*.json")):
        for e in json.loads(p.read_text(encoding="utf-8")).get("cities", []):
            cols = e.get("colours_skyline_phase") or []
            st = e.get("state", {})
            if len(cols) != 1 or int(e.get("terrain", "$00")[1:], 16) == 0x0E or "$42" not in st:
                continue
            g42 = int(st["$42"][1:], 16)
            which = "night" if g42 in (0, 6) else "day"
            v = [int(x[1:], 16) for x in cols[0].split()]
            c = int(e["to"])
            tab = day if which == "day" else night
            if src[which][c] == "static" and tab[c] != v:
                src[which][c] = "live (differs from static)"
            elif src[which][c] == "static":
                src[which][c] = "live = static"
            tab[c] = v
    if OVERRIDE.exists():
        ov = json.loads(OVERRIDE.read_text(encoding="utf-8")).get("cities", {})
        for k, v in ov.items():
            c = int(k)
            for which, tab in (("day", day), ("night", night)):
                if which in v:
                    tab[c] = [int(x, 0) if isinstance(x, str) else int(x) for x in v[which]]
                    src[which][c] = "live"
    return {"day": day, "night": night, "fog": [0x04, 0x04, 0x04], "source": src}


# ----------------------------------------------------------------------------- YT tables + the runtime model
def yt_tables() -> tuple[list[int], list[int]]:
    yt = [Y_BLANK] * 128
    for r, y in enumerate(Y_M):
        yt[M_BASE + B + r] = y
    for r, y in enumerate(Y_S):
        yt[S_BASE + B + r] = y
    yc = [((y >> 3) & 7) << 5 for y in yt]
    return yt, yc


def dm3_table() -> list[int]:
    return [((q // 3) << 2) | (q % 3) for q in range(130)]


def sky_state(lo: int, hi: int, fine: int, kind: str, mesa_c: int, s33: int, pending: bool) -> dict:
    """what src/nes/city.s _rd_sky computes (jh, hx, ext rows); kind = set in VRAM ('mesa'/'sky'/None)."""
    L = ((hi & 7) << 8) | lo
    w0 = (4 * L + 12 - (fine & 7)) & 0xFFFF
    q = (w0 >> 6) & 0xFF
    t = dm3_table()[q]
    kw, m = t >> 2, t & 3
    dw = (w0 & 63) + 64 * m
    is_sky = kind == "sky"
    ds = DS_S if is_sky else DS_M
    c = (KS_S + KMIN_S - B) if is_sky else mesa_c
    d = dw - ds
    if d < 0:
        d += 192
        kw -= 1
    xr = kw - c
    xmax = S_XMAX if is_sky else M_XMAX
    xr = max(0, min(xmax, xr))
    x = xr + (S_BASE if is_sky else M_BASE)
    if pending or kind is None or (is_sky and hi < 0x24) or (not is_sky and hi >= 0x24):
        x = 0
    yt, yc = yt_tables()
    npairs = (8 - s33) >> 1 if s33 < 8 else 0
    ly, lc = [], []
    for i in range(EXT_LINES):
        if (i >> 1) < npairs:
            ly.append(yt[x + 13 + i]); lc.append(yc[x + 13 + i])
        else:
            ly.append(112 + i); lc.append(0xC0)
    return {"jh": d & 0xFF, "hx": x, "ly": ly, "lc": lc, "npairs": npairs, "w0": w0}


# ----------------------------------------------------------------------------- gen
def road_sky_tile() -> int:
    meta = json.loads((GEN / "road_gen.json").read_text(encoding="utf-8"))
    return int(meta["l1"]["sky_tile"])


def build_all(sky_tile: int) -> dict:
    sets = []
    recs: dict[bytes, int] = {}
    blocks: list[bytes] = []
    mesa_c = []
    for t in TERRAINS:
        bv = mesa_bv(t)
        kmin, kmax = mesa_k(bv)
        if kmax - kmin + 1 > M_SLOTS:
            raise SystemExit(f"mesa terrain ${t:02X}: circles {kmin}-{kmax} > {M_SLOTS} slots")
        rows = set_rows(bv, "mesa", kmin)
        order, nt = build_set(rows, "mesa", sky_tile)
        rb = record_bytes(order, nt, "mesa")
        if rb not in recs:
            recs[rb] = len(blocks); blocks.append(rb)
        c = KS_M + kmin - B
        mesa_c.append(c & 0xFF)
        sets.append({"id": len(sets), "kind": "mesa", "terrain": t, "kmin": kmin, "kmax": kmax, "tiles": len(order),
                     "block": recs[rb], "jobs": 3, "c": c})
    for city in range(NCITY):
        bv = sky_bv(city)
        ext = CS.content_extent(bv, 192 * 27, 192 * 64)
        circ = CS.Circles(S0_S, ext)
        if circ.kmin < KMIN_S or circ.kmax > KMAX_S:
            raise SystemExit(f"city {city}: circles {circ.kmin}-{circ.kmax} outside {KMIN_S}-{KMAX_S}")
        # circles 59-62 (beyond the set, shown blank) must be blank in the bitmap too: rows 59-64.  Circle 63+ would
        # reach the road art of row 65: only with a steering pan of > 4 rows past the highest rise LMS ($275E).
        if CS.content_extent(bv, 192 * 59, 192 * 65)[0] is not None:
            raise SystemExit(f"city {city}: bitmap rows 59-64 not blank (circles 59-62 would show content)")
        rows = set_rows(bv, "sky", KMIN_S)
        order, nt = build_set(rows, "sky", sky_tile)
        rb = record_bytes(order, nt, "sky")
        if rb not in recs:
            recs[rb] = len(blocks); blocks.append(rb)
        sets.append({"id": len(sets), "kind": "sky", "city": city, "name": AS.CITIES[city], "kmin": circ.kmin,
                     "kmax": circ.kmax, "tiles": len(order), "block": recs[rb], "jobs": 5})
    # pack blocks into banks 1-3 (a record never crosses a bank)
    place = {}
    used = {b: 0 for b in BANKS}
    for i in sorted(range(len(blocks)), key=lambda i: -len(blocks[i])):
        for b in BANKS:
            if used[b] + len(blocks[i]) <= BANK_BYTES:
                place[i] = (b, used[b])
                used[b] += len(blocks[i])
                break
        else:
            raise SystemExit(f"sky data: block {i} ({len(blocks[i])} B) fits no bank {BANKS}")
    for s in sets:
        s["bank"], s["offset"] = place[s["block"]]
        s["addr"] = 0x8000 + s["offset"]
        s["bytes"] = len(blocks[s["block"]])
    return {"sets": sets, "blocks": blocks, "place": place, "used": used, "mesa_c": mesa_c}


def leg_terrains() -> list[int]:
    """PLACEHOLDER helper table (SELECT+A): per destination the terrain ($09-$0E) of a real leg that ends there
    (tests/data/atari_legs.json); chosen so the 25-city cycle reaches every terrain; $FF = keep (Seattle: no leg)."""
    legs = json.loads((DATA / "atari_legs.json").read_text(encoding="utf-8"))["legs"]
    opts = {c: sorted({lg["terrain"] + 8 for lg in legs if lg["to"] == c}) for c in range(NCITY)}
    out = [0xFF] * NCITY
    need = set(TERRAINS)
    for c in sorted(range(NCITY), key=lambda c: len(opts[c])):      # rare options first
        if not opts[c]:
            continue
        pick = next((t for t in opts[c] if t in need), opts[c][0])
        out[c] = pick
        need.discard(pick)
    if need:
        raise SystemExit(f"leg terrains: {sorted(need)} not reachable by the SELECT+A cycle")
    return out


def gen() -> int:
    sky_tile = road_sky_tile()
    A = build_all(sky_tile)
    sets, blocks, place = A["sets"], A["blocks"], A["place"]
    col = colours()
    # ---- sky_data.s (banks 1-3)
    o = [";", "; sky_data.s - GENERATED by tools/nes_skyline_gen.py (do not edit).",
         "; Per-set records (mesa per terrain, skyline per city): tiles (pool $0000 slots 32..), NT0 T12-T13,",
         "; NT1 T12-T13 [, NT0 T28, NT1 T28].  Read only by the NMI copier (src/nes/sky_up.s) with the bank mapped.",
         ";", "        .module sky_data"]
    for b in BANKS:
        ids = sorted((i for i, (bb, _) in place.items() if bb == b), key=lambda i: place[i][1])
        if not ids:
            continue
        o.append(f"        .area   _CODE_{b}")
        for i in ids:
            who = [s for s in sets if s["block"] == i]
            o.append(f"sky_blk{i}:          ; bank {b} +${place[i][1]:04X}: " +
                     ", ".join(f"mesa ${s['terrain']:02X}" if s["kind"] == "mesa" else s["name"] for s in who) +
                     f" ({who[0]['tiles']} tiles, {len(blocks[i])} B)")
            o.append(S.db(blocks[i]))
    (GEN / "sky_data.s").write_text("\n".join(o) + "\n", encoding="utf-8")
    # ---- sky_tab.s
    yt, yc = yt_tables()
    t = [";", "; sky_tab.s - GENERATED by tools/nes_skyline_gen.py (do not edit).", ";",
         "        .module sky_tab",
         "        .globl  _sky_set_bank, _sky_set_lo, _sky_set_hi, _sky_set_n, _sky_set_jobs, _sky_mesa_c, _sky_dm3",
         "        .globl  _sky_col, _sky_YT, _sky_YC, _sky_leg_terr",
         f"SKY_NSETS     == {len(sets)}",
         f"SKY_SET_SKY0  == {SET_SKY0}           ; set id of city 0 (0-5: mesa terrain $09-$0E)",
         f"SKY_DS_M      == {DS_M}           ; S0 mesa {S0_M} = 192 * {KS_M} + {DS_M}",
         f"SKY_DS_S      == {DS_S}            ; S0 skyline {S0_S} = 192 * {KS_S} + {DS_S}",
         f"SKY_C_S       == {KS_S + KMIN_S - B}            ; x_rel = kw - C: skyline C = kS + kmin {KMIN_S} - {B}",
         f"SKY_M_BASE    == {M_BASE}", f"SKY_M_XMAX    == {M_XMAX}", f"SKY_S_BASE    == {S_BASE}", f"SKY_S_XMAX    == {S_XMAX}",
         "        .area   _ROADINIT",
         "_sky_set_bank::      ; PRG bank of each set's record", S.db([s["bank"] for s in sets]),
         "_sky_set_lo::", S.db([s["addr"] & 255 for s in sets]),
         "_sky_set_hi::", S.db([s["addr"] >> 8 for s in sets]),
         "_sky_set_n::         ; tiles (pool slots 32..)", S.db([s["tiles"] for s in sets]),
         "_sky_set_jobs::      ; 3 = tiles + NT T12-T13 (mesa), 5 = + NT T28 (skyline)", S.db([s["jobs"] for s in sets]),
         "_sky_mesa_c::        ; per terrain $09-$0E: C = kS + kmin - 19 (signed)", S.db(A["mesa_c"]),
         "_sky_dm3::           ; q -> (q div 3) << 2 | q mod 3, q = w0 >> 6", S.db(dm3_table()),
         "_sky_leg_terr::      ; PLACEHOLDER (SELECT+A): terrain of a real leg ending at each city ($FF = keep)",
         S.db(leg_terrains()),
         "_sky_col::           ; Atari COLPF0/1/2 per city: day 0-24 x3 (PF0, PF1, PF2 tables), night x3 "
         f"(static {'+ live override' if OVERRIDE.exists() else 'only'}: VBI $BE83)",
         S.db([col["day"][c][i] for i in range(3) for c in range(NCITY)] +
              [col["night"][c][i] for i in range(3) for c in range(NCITY)]),
         "        .area   _SKYTAB",
         "_sky_YT::            ; YTAB index -> NES row Y (mesa region 0-53, skyline 54-112, blank = 88)", S.db(yt),
         "_sky_YC::            ; coarse-Y bits for the second $2006 write", S.db(yc), ""]
    (GEN / "sky_tab.s").write_text("\n".join(t) + "\n", encoding="utf-8")
    meta = {"S0_mesa": S0_M, "S0_sky": S0_S, "k_sky": [KMIN_S, KMAX_S], "B": B, "regions": {
        "mesa": {"base": M_BASE, "slots": M_SLOTS, "xmax": M_XMAX, "Y": Y_M},
        "sky": {"base": S_BASE, "slots": S_SLOTS, "xmax": S_XMAX, "Y": Y_S}}, "y_blank": Y_BLANK,
        "set_sky0": SET_SKY0, "sky_tile": sky_tile, "leg_terrain": leg_terrains(), "jobs_vram": JOBS, "pool": [POOL0, POOL0 + POOL_N - 1],
        "sets": [{k: v for k, v in s.items()} for s in sets], "bank_bytes_used": A["used"],
        "bank_bytes_free": {b: BANK_BYTES - u for b, u in A["used"].items()}, "colours": col,
        "yt": yt, "yc": yc}
    (GEN / "sky_gen.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    worst = max(sets, key=lambda s: s["bytes"])
    print(f"sky gen: {len(sets)} sets, {len(blocks)} records, banks used {A['used']}, worst set "
          f"{worst.get('name', worst.get('terrain'))} {worst['tiles']} tiles / {worst['bytes']} B; "
          f"max mesa tiles {max(s['tiles'] for s in sets if s['kind'] == 'mesa')}, "
          f"colours: live-confirmed day {sum(1 for s in col['source']['day'] if s != 'static')}/25, night "
          f"{sum(1 for s in col['source']['night'] if s != 'static')}/25 (rest static), live != static: "
          f"{sum(1 for w in ('day', 'night') for s in col['source'][w] if 'differs' in s)}")
    return 0


# ----------------------------------------------------------------------------- decode (host view of what the NMI uploads)
def decode_set(meta: dict, s: dict) -> dict[int, np.ndarray]:
    """VRAM rows Y -> 512 values reconstructed from the generated record bytes (sky_data.s)."""
    blk = read_block(s)
    n = s["tiles"]
    tiles = {POOL0 + i: blk[16 * i:16 * i + 16] for i in range(n)}
    tiles[meta["sky_tile"]] = bytes(16)
    p = 16 * n
    nt = {}
    for half in (0, 1):
        for ty in (12, 13):
            for c in range(32):
                nt[(ty, half * 32 + c)] = blk[p]; p += 1
    if s["kind"] == "sky":
        for half in (0, 1):
            for c in range(32):
                nt[(28, half * 32 + c)] = blk[p]; p += 1
    rows = {}
    ys = Y_M if s["kind"] == "mesa" else Y_S
    for y in ys:
        r = np.zeros(512, np.uint8)
        for tx in range(64):
            tb = tiles[nt[(y // 8, tx)]]
            p0, p1 = tb[y % 8], tb[8 + y % 8]
            for x in range(8):
                r[tx * 8 + x] = ((p0 >> (7 - x)) & 1) | (((p1 >> (7 - x)) & 1) << 1)
        rows[y] = r
    return rows


_BLOCKS: dict | None = None


def read_block(s: dict) -> bytes:
    global _BLOCKS
    if _BLOCKS is None:
        txt = (GEN / "sky_data.s").read_text(encoding="utf-8")
        _BLOCKS = {}
        cur = None
        for line in txt.splitlines():
            if line.startswith("sky_blk"):
                cur = int(line.split(":")[0][7:]); _BLOCKS[cur] = bytearray()
            elif line.strip().startswith(".db") and cur is not None:
                _BLOCKS[cur] += bytes(int(v, 0) for v in line.strip()[3:].split(","))
    return bytes(_BLOCKS[s["block"]])


# ----------------------------------------------------------------------------- check
def live_bitmaps() -> list[dict]:
    out = []
    for p in sorted(DATA.glob("road_trace_*.json.gz")):
        doc = load(p)
        bm = bytes(clear_markings(bytearray(bytes.fromhex(doc["base_bitmap"]))))
        zg = bytes.fromhex(doc["frames"][0]["zg"])
        out.append({"trace": p.name.replace("road_trace_", "").replace(".json.gz", ""), "terrain": zg[0x30],
                    "city": zg[0x3D], "bv": bv_of(bm)})
    return out


def check() -> int:
    meta = json.loads((GEN / "sky_gen.json").read_text(encoding="utf-8"))
    fails = []
    res = {"live": [], "static_sets": 0}
    sets = meta["sets"]
    by_city = {s["city"]: s for s in sets if s["kind"] == "sky"}
    by_terr = {s["terrain"]: s for s in sets if s["kind"] == "mesa"}
    dec = {}
    # (1) live trace bitmaps (Altirra): skyline rows 41-58 (circles 39-58) and the mesa circles, all 512 px per row
    seen_c = set()
    for lb in live_bitmaps():
        for kind, s in (("sky", by_city[lb["city"]]), ("mesa", by_terr[lb["terrain"]])):
            if s["id"] not in dec:
                dec[s["id"]] = decode_set(meta, s)
            rows = dec[s["id"]]
            want = set_rows(lb["bv"], kind, KMIN_S if kind == "sky" else s["kmin"])
            bad = sum(int(np.count_nonzero(rows[y] != want[y])) for y in want)
            # Atari rows 41-58 themselves: every art pixel of the live bitmap appears in some circle row
            res["live"].append({"trace": lb["trace"], "kind": kind, "what": AS.CITIES[lb["city"]] if kind == "sky"
                                else f"terrain ${lb['terrain']:02X}", "px_differ": bad})
            if bad:
                fails.append(f"{lb['trace']}: {kind} rows differ from the live bitmap in {bad} px")
            if kind == "sky":
                seen_c.add(lb["city"])
                # direct D15 check of the Atari rows 41-58: NES x of linear a in its circle = row content
                for row in range(41, 59):
                    for k in (row - 1, row):         # the circles that hold linear row 'row' start
                        pass
                bvr = lb["bv"]
                miss = 0
                for row in range(41, 59):
                    for p in range(8, 120):
                        a = 192 * row + p
                        k = (a - S0_S) // 192         # circle whose start precedes a (a - s_k in 0..191)
                        x0 = (3 * (a - (S0_S + 192 * k)) + 1) // 2   # first NES x showing a
                        if not (KMIN_S <= k <= KMAX_S):
                            continue
                        y = Y_S[k - KMIN_S]
                        if rows[y][x0] != bvr[a]:
                            miss += 1
                res["live"][-1]["rows41_58_px_mismatch"] = miss
                if miss:
                    fails.append(f"{lb['trace']}: {miss} Atari px of rows 41-58 not shown by their circle")
    res["live_cities"] = sorted(AS.CITIES[c] for c in seen_c)
    # (2) every set vs the static rebuild (data path consistency)
    for s in sets:
        if s["id"] not in dec:
            dec[s["id"]] = decode_set(meta, s)
        bv = sky_bv(s["city"]) if s["kind"] == "sky" else mesa_bv(s["terrain"])
        want = set_rows(bv, s["kind"], KMIN_S if s["kind"] == "sky" else s["kmin"])
        bad = sum(int(np.count_nonzero(dec[s["id"]][y] != want[y])) for y in want)
        if bad:
            fails.append(f"set {s['id']}: {bad} px differ from the static rebuild")
        if s["tiles"] > POOL_N:
            fails.append(f"set {s['id']}: {s['tiles']} tiles")
        res["static_sets"] += 1
    # (3) normal play unchanged: mesa $0A circles 0-12 = prototype A's horizon rows on their 316-px span
    lay = CS.L.Layout(["day", "night"])
    old = CS.L.build_rows(lay, CS.L.BITMAP_BIN.read_bytes())
    m0a = by_terr[0x0A]
    bv = mesa_bv(0x0A)
    diffs = 0
    for j in range(13):
        k = j
        new = circle_row(bv, S0_M, k)
        o = old[96 + j][:lay.width_hz]
        diffs += int(np.count_nonzero(new[:lay.width_hz] != o))
    res["normal_play_rows_vs_prototype_A_px"] = diffs
    if diffs:
        fails.append(f"mesa $0A circles 0-12 differ from prototype A's horizon rows in {diffs} px")
    # (4) the runtime model (YT, q div 3) = the circle model of docs/CITY_SKYLINE.md on every reachable window start
    yt = meta["yt"]
    nerr = 0
    for kind, s0, kmin, kmax, his in (("mesa", S0_M, m0a["kmin"], m0a["kmax"], range(0x20, 0x24)),
                                      ("sky", S0_S, KMIN_S, KMAX_S, range(0x24, 0x28))):
        c = (KS_M + kmin - B) if kind == "mesa" else (KS_S + KMIN_S - B)
        ys = Y_M if kind == "mesa" else Y_S
        for hi in his:
            for lo in range(256):
                for fine in range(8):
                    st = sky_state(lo, hi, fine, kind, c, 2, False)
                    w0 = st["w0"]
                    k0, d = divmod(w0 - s0, 192)
                    if st["jh"] != d:
                        nerr += 1
                        continue
                    for j in range(19):
                        k = k0 + j
                        want = ys[k - kmin] if kmin <= k <= kmin + len(ys) - 1 else Y_BLANK
                        got = yt[st["hx"] + j] if j < 13 else st["ly"][j - 13]
                        if got != want:
                            nerr += 1
    res["yt_model_errors"] = nerr
    if nerr:
        fails.append(f"YT / q-div-3 model differs from the circle model on {nerr} line positions")
    # (5) colours = entry image tables (static) unless overridden
    col = colours()
    if meta["colours"]["day"] != col["day"] or meta["colours"]["night"] != col["night"]:
        fails.append("colour tables differ from the entry image / override: regenerate")
    res["colour_source"] = {w: dict(Counter(col["source"][w])) for w in ("day", "night")}
    res["fails"] = fails
    print(json.dumps(res, indent=1))
    print("RESULT:", "PASS" if not fails else f"FAIL ({len(fails)})")
    return 1 if fails else 0


# ----------------------------------------------------------------------------- D20 gap exposure
def line_err(bv, s0, kmin, nslots, w0, j, x_forced0=False) -> int:
    """NES pixels of horizon/extension line j that differ from an unlimited-width row (same 1.5x rounding)."""
    w = w0 + 192 * j
    k0, d = divmod(w0 - s0, 192)
    k = k0 + j
    xs = np.arange(256)
    X = ((3 * d) >> 1) - CS.MARGIN
    if kmin <= k < kmin + nslots:
        s = s0 + 192 * k
        nes = bv[np.clip(s + (2 * ((X + xs) & 511) + 1) // 3, 0, len(bv) - 1)]
    else:
        nes = np.zeros(256, np.uint8)
    sx = w0 + 192 * j - d
    exact = bv[np.clip(sx + (2 * (X + xs) + 1) // 3, 0, len(bv) - 1)]
    m = CS.L.CMP
    return int(np.count_nonzero(nes[m] != exact[m]))


def gap(out_json=None) -> int:
    res = {"D20": "accepted: in the gap columns d 174-191 the right <= 27 NES px wrap; about 0.15 s, 1-2 times per city "
                  "approach (mesa drift); skyline only if steering pans into the gap",
           "skyline": {}, "mesa_drift": {}}
    # skyline: start position of the rise = $AA9B: lo = $4E - ($7C >> 2), hi $25, fine $07; no motion without steering
    starts = Counter()
    for c7 in range(256):
        lo = (0x4E - (c7 >> 2)) & 0xFF
        for f in range(8):
            w0 = 4 * (0x500 + lo) - f + 12
            starts["gap" if (w0 - S0_S) % 192 > 173 else "exact"] += 1
    gap_c7 = sorted({c7 for c7 in range(256) for f in range(8)
                     if (4 * (0x500 + ((0x4E - (c7 >> 2)) & 0xFF)) - f + 12 - S0_S) % 192 > 173})
    c7_seen = Counter()
    for rec in CS.L.frames(["day", "night", "snow", "fog", "city", "steering", "city_skyline"]):
        if (rec["zd"][0x5E] & 0xF8) == 0:
            c7_seen[rec["zd"][0x7C]] += 1
    res["skyline_start"] = {"positions_in_gap": starts["gap"], "positions": sum(starts.values()),
                            "$7C_values_with_a_gap_start": [gap_c7[0], gap_c7[-1]] if gap_c7 else None,
                            "$7C_gap_list": gap_c7,
                            "$7C_seen_on_straight_road_in_7_traces": [min(c7_seen), max(c7_seen)],
                            "note": "the rise needs $5E & $F8 = 0 (straight road); without steering d stays fixed for "
                                    "the whole rise (LMS += $30 = one row per mile): a start in the gap would wrap "
                                    "for the whole rise, a start in the traced $7C range needs a steering pan of "
                                    ">= the distance to d 174 to reach it"}
    d_min = min((4 * (0x500 + ((0x4E - (c >> 2)) & 0xFF)) - f + 12 - S0_S) % 192
                for c in range(min(c7_seen), max(c7_seen) + 1) for f in range(8))
    d_max = max((4 * (0x500 + ((0x4E - (c >> 2)) & 0xFF)) - f + 12 - S0_S) % 192
                for c in range(min(c7_seen), max(c7_seen) + 1) for f in range(8))
    res["skyline_start"]["d_range_for_traced_$7C"] = [d_min, d_max]
    res["skyline_start"]["pan_to_gap_atari_px"] = 174 - d_max
    worst = None
    for city in range(NCITY):
        bv = sky_bv(city)
        per_d = Counter()
        lines_max = 0
        frame_max = 0
        for step in range(0, 16):                    # LMS lo +$30 per mile from a start: every row offset
            for d in range(174, 192):
                w0 = S0_S + 192 * (27 + step) + d
                e_lines = [line_err(bv, S0_S, KMIN_S, S_SLOTS, w0, j) for j in range(19)]
                tot = sum(e_lines)
                per_d[d] = max(per_d[d], tot)
                frame_max = max(frame_max, tot)
                lines_max = max(lines_max, sum(1 for e in e_lines if e))
        ex = 0
        for step in range(0, 16):                     # outside the gap: must be exact
            for d in range(0, 174, 7):
                w0 = S0_S + 192 * (27 + step) + d
                ex += sum(line_err(bv, S0_S, KMIN_S, S_SLOTS, w0, j) for j in range(19))
        r = {"max_px_per_frame_in_gap": frame_max, "max_lines_affected": lines_max, "px_outside_gap": ex,
             "strip_width_nes_px_max": 27}
        res["skyline"][AS.CITIES[city]] = r
        if worst is None or frame_max > worst[1]:
            worst = (AS.CITIES[city], frame_max)
    res["skyline_worst"] = worst
    # mesa drift per terrain: w0 from the normal maximum down to the switch (LMS $2015), every px; runs of error frames
    for t in TERRAINS:
        bv = mesa_bv(t)
        kmin, kmax = mesa_k(bv)
        runs = []
        cur = None
        for w0 in range(4 * 0x26B + 12, 4 * 0x015 - 7 + 12 - 1, -1):
            e = sum(line_err(bv, S0_M, kmin, M_SLOTS, w0, j) for j in range(13))
            if e:
                if cur is None:
                    cur = [w0, w0, e]
                cur[1] = w0
                cur[2] = max(cur[2], e)
            elif cur is not None:
                runs.append(cur); cur = None
        if cur:
            runs.append(cur)
        res["mesa_drift"][f"${t:02X}"] = {"gap_crossings_with_visible_error": len(runs),
                                          "max_px_per_frame": max((r[2] for r in runs), default=0),
                                          "run_lengths_atari_px": [r[0] - r[1] + 1 for r in runs],
                                          "frames_per_crossing_at_1.5_to_2.25_px_per_frame":
                                              [round(18 / 2.25, 1), round(18 / 1.5, 1)]}
    print(json.dumps(res, indent=1))
    if out_json:
        Path(out_json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return 0


# ----------------------------------------------------------------------------- model for NES states (tests)
def model(states_path: Path) -> int:
    meta = json.loads((GEN / "sky_gen.json").read_text(encoding="utf-8"))
    states = json.loads(states_path.read_text())
    out = []
    for st in states:
        kind = st["kind"]
        c = meta["sets"][st["mesa_set"]]["c"] if kind == "mesa" else 0
        out.append(sky_state(st["lo"], st["hi"], st["fine"], kind, c, st["s33"], st["pending"]))
    print(json.dumps(out))
    return 0


def shots(path: Path) -> int:
    """Mesen screenshots of the horizon (NES lines 63-75, mesa phase) vs the Atari model: the terrain's mesa bitmap
    (horizon_blit $80FC) at the NES state's window (exact 1.5x rounding) in the colours the validated DLI/VBI model
    (tools/road_model.py decode + vbi_state: VBI $BE13-$BED2, night = $42 0 -> tables by hour, snow night $BEB7,
    fog $BE15) gives each line, through tests/data/palette_map.json.  Input: [{shot, g: {state}}]."""
    import road_model as rm
    import spike_a_layout as SL
    import nes_road_gen as G
    from PIL import Image
    from road_validate import base_memory
    nes_rgb, a2n = SL.palette_maps()
    a2n = SL.sky_a2n(a2n)            # lines 70-82 are sky + horizon only: the ROM's grey ladder (_rd_a2n_sky)
    mem0 = base_memory(load(DATA / "road_trace_day.json.gz"))
    rec0 = next(iter(SL.frames(["day"])))
    out = []
    for c in json.loads(path.read_text()):
        g = {k: int(v) for k, v in c["g"].items()}
        m = bytearray(rec0["mem"]); m[0:0x100] = rec0["zd"]
        for n, a, _ in G.STATE:
            if n in g:
                m[a] = g[n]
        nl, _ = rm.decode(m, g["g_07"], rm.vbi_state(m))
        bv = mesa_bv(g["g_30"])
        w0 = 4 * (((g["g_hzhi"] & 7) << 8) | g["g_hzlo"]) + 12 - (g["g_07"] & 7)
        k0, d = divmod(w0 - S0_M, 192)
        kmin, _ = mesa_k(bv)
        shot = np.asarray(Image.open(c["shot"]).convert("RGB")).astype(int)
        emph = SL.night_emphasis(m, g["g_30"], g["g_79"])       # D30: lines 63-75 under the night emphasis
        rgb = SL.emphasis_rgb(nes_rgb, emph)
        bad = gap_px = 0
        for j in range(13):
            e = nl[70 + j]
            cols = np.array([e["COLBK"], e["COLPF0"], e["COLPF1"], e["COLPF2"]])
            k = k0 + j
            s = S0_M + 192 * k if kmin <= k < kmin + M_SLOTS else None
            _, exact, nes = CS.line_render(bv, w0 + 192 * j, s, d)
            # colours / data: the NES circle row (D20: in the gap d 174-191 its right edge wraps, counted apart)
            bad += int(np.any(shot[63 + j] != rgb[a2n[cols[nes] >> 1]], axis=1).sum())
            gap_px += int(np.count_nonzero(exact[CS.L.CMP] != nes[CS.L.CMP]))
        e = nl[76]
        out.append({"terrain": f"${g['g_30']:02X}", "hour": g["g_79"], "g42": f"${g['g_42']:02X}", "emphasis": f"${emph:02X}",
                    "atari_bk_pf012": [f"${x:02X}" for x in (e["COLBK"], e["COLPF0"], e["COLPF1"], e["COLPF2"])],
                    "d": d, "px_differ": bad, "gap_wrap_px_vs_atari": gap_px})
    nbad = sum(1 for o in out if o["px_differ"])
    print(json.dumps({"captures": len(out), "bad": nbad, "results": out}, indent=1))
    return 1 if nbad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("gen", "check", "gap", "model", "shots"))
    ap.add_argument("arg", nargs="?", type=Path)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    if a.cmd == "gen":
        return gen()
    if a.cmd == "check":
        return check()
    if a.cmd == "gap":
        return gap(a.json)
    if a.cmd == "shots":
        return shots(a.arg)
    return model(a.arg)


if __name__ == "__main__":
    raise SystemExit(main())
