#!/usr/bin/env python3
"""Stage 5 step 3: validated model of the Atari PMG (sprite) writers and the per-line PMG state (docs/STAGE5_SPRITES_RE.md).

Layers (hand transcription, each checked against the ORIGINAL code run in the 6502 interpreter of
tools/atari_traffic_model.py and against live Altirra captures tests/data/re_sprites_*.json.gz,
tools/atari_sprite_capture.py):

  shape_copy(m)       $B55B-$B5EE (+ sub_9227): odd frames, P2/P3 memory lines 86-184 from $4C-$52 (page),
                      $53-$59 (offset), ($09) band ends, $00 (night pages -6), $32 (hazard pages); $9B5A/B sizes
  roadside_place(m)   $B30F-$B3C8 (+ sub_7A8F): even frames, the 17-row missile copy, row clear, $2D/$2E;
                      new_object_clear(m) = $B29E-$B2A6 ($0B9C-$0BB8 = 0) on a new roadside object
  player_rows(m, y)   $B508-$B553: P0 lines 172 and 180-182 (wheel animation); static rows sub_83B7 at leg start
  pmg_objects(m)      per beam line 70-184 what the NES must draw: every PMG object with Atari colour-clock x,
                      width, per-line bitmap bytes, colours, GTIA priority (DLI registers from road_model.decode)
  render(m, pal)      the whole picture (playfield of road_model + PMG with GTIA priority) for the screenshot check

Checks (per byte, no tolerance):
    python -I tools/atari_sprite_model.py check [captures...]       # layers vs interpreter vs live, DLI PM regs
    python -I tools/atari_sprite_model.py render [--shotdir DIR]    # model render vs Altirra screenshots
    python -I tools/atari_sprite_model.py stats [captures...] [--json out]   # decision evidence (NES sprites/line,
                                                                    # colours, heights) -> tests/data/re_sprites_stats.json
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import road_model as rm  # noqa: E402
from atari_traffic_model import Cpu  # noqa: E402

ROOT = rm.ROOT
DATA = ROOT / "tests" / "data"
PM = 0x0800                    # PMBASE $08, single line: missiles $0B00, P0 $0C00, P1 $0D00, P2 $0E00, P3 $0F00
M0, P0, P1, P2, P3 = 0x0B00, 0x0C00, 0x0D00, 0x0E00, 0x0F00
REG_CODES = ("HSCROL", "COLBK", "COLPF0", "COLPF1", "COLPF2", "COLPF3", "COLPM0", "COLPM1", "COLPM2", "COLPM3",
             "HPOSP0", "HPOSP1", "HPOSP2", "HPOSP3", "HPOSM0", "HPOSM1", "HPOSM2", "HPOSM3", "SIZEP0", "SIZEP1",
             "SIZEP2", "SIZEP3", "SIZEM", "PRIOR")
WHEEL_TAB = 0x9626             # lo bytes of the 3-row wheel patterns in page $94 ($947B/$947F/$9483)
CAR_P1, CAR_P0 = 0x8CCC, 0x8CD9   # player car, 13 rows each -> P1/P0 lines 170-182 (sub_83B7)
CLOUD = 0x10E6                 # horizon object, 9 rows -> P0 lines 70-78 and P1 lines 71-79 (sub_83B7)


# --------------------------------------------------------------------------- captures

def load(path: Path) -> dict:
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def records(doc: dict):
    """Expand "=" blobs; yields dicts with bytes fields zi (odd only), zo, zd, po, pd, s9b, s9f, g0, wr (list)."""
    prev: dict = {}
    for r in doc["records"]:
        out = {"i": r["i"], "in": r["in"], "shot": r.get("shot")}
        for k in ("zi", "zo", "zd", "po", "s9b", "s9f", "g0"):
            if k in r:
                v = r[k]
                if v != "=":
                    prev[k] = bytes.fromhex(v)
                if k in prev:
                    out[k] = prev[k]
        if "zi" not in r:
            out.pop("zi", None)
        out["pd"] = out["po"] if r["pd"] == "=" else bytes.fromhex(r["pd"])
        w = r.get("wr")
        out["wr"] = None if w is None else [(REG_CODES[int(w[i:i + 2], 16)], int(w[i + 2:i + 4], 16), int(w[i + 4:i + 6], 16),
                      int(w[i + 6:i + 8], 16), int(w[i + 8:i + 12], 16)) for i in range(0, len(w), 12)]
        yield out


def captures(args_list: list[str]) -> list[Path]:
    if args_list:
        return [Path(a) for a in args_list]
    return sorted(DATA.glob("re_sprites_*.json.gz"))


IMAGE = rm.load_image()


def blink_993a(frame_ctr: int) -> int:
    """VBI $BF7A-$BF87: shape byte $993A (attr-$99 shape, band 0 row) = $C3 when frame_ctr bit1 else 0, written
    before the VBI's INC frame_ctr; the logic after that VBI sees frame_ctr already incremented."""
    return 0xC3 if (frame_ctr - 1) & 2 else 0x00


def mem_with(zp: bytes, pmg: bytes | None = None, s9b: bytes | None = None, s9f: bytes | None = None) -> bytearray:
    m = bytearray(IMAGE)
    m[0:0x100] = zp
    m[0x993A] = blink_993a(zp[0x02])
    if pmg is not None:
        m[M0:M0 + 0x500] = pmg
    if s9b is not None:
        m[0x9B5A:0x9B61] = s9b
    if s9f is not None:
        m[0x9F58:0x9F5A] = s9f
    return m


# --------------------------------------------------------------------------- layer s: shape copy $B55B-$B5EE

def shape_copy(m) -> dict:
    """Hand transcription of $B55B-$B5EE (odd frames). Returns per band the source used (for the report)."""
    info = {"bands": []}
    x32 = m[0x32]
    if x32:                                               # $B55F: hazard leg: all 7 attributes = tab_91C5[$32]
        a = m[0x91C5 + x32]
        for y in range(6, -1, -1):                         # sub_9227
            m[0x4C + y] = a
        c = 1
    else:
        c = 1 if m[0x00] >= 4 else 0                      # CPY #$04: day sky -> C=1
    m[0xA7] = (c << 7) | (m[0xA7] >> 1)                    # ROR $A7: bit7 = day pages (no -6)
    m[0xFC] = m[0xFE] = 0x20
    a = x = 0x55
    if m[0x4C] == 0x97:
        a = 0
    m[0x9B5A] = a                                          # band 0 size: double unless attr $97
    if m[0x4D] == 0x97:
        x = 0
    m[0x9B5B] = x                                          # band 1 size
    X, Y = 0, 0x66
    state = "next"                                         # L_B5C4
    while True:
        if state == "next":
            Y = (Y - 1) & 0xFF
            m[0xBD] = Y
            yb = m[0xC4]
            X = (X + 1) & 0xFF
            m[0xBC] = m[(m[0x09] | m[0x0A] << 8) + yb & 0xFFFF]
            m[0xFC] = m[0xFE] = m[0x53 + yb]
            page = m[0x4C + yb]
            if not m[0xA7] & 0x80:
                page = (page - 6) & 0xFF
            m[0xFF] = page
            m[0xFD] = (page - 1) & 0xFF
            info["bands"].append({"band": yb, "end": m[0xBC], "ofs": m[0x53 + yb], "p2_page": page,
                                  "p3_page": (page - 1) & 0xFF, "first_x": (X + 3) & 0xFF})
            X = (X + 2) & 0xFF
            m[0xC4] = (m[0xC4] - 1) & 0xFF
            Y = (m[0xBD] - 2) & 0xFF
            if Y & 0x80:
                break
            state = "line"
        X = (X + 1) & 0xFF                                 # L_B593
        p3 = (m[0xFC] | m[0xFD] << 8) + Y & 0xFFFF
        p2 = (m[0xFE] | m[0xFF] << 8) + Y & 0xFFFF
        m[0x0F52 + X] = m[p3]
        m[0x0E52 + X] = m[p2]
        info.setdefault("rows", []).append((0x52 + X, m[0xC4] + 1 & 0xFF, p2, p3))   # (beam, band, src P2, src P3)
        if Y == m[0xBC]:                                   # band end: 4 blank rows (the DLI's register lines)
            Y = (Y - 1) & 0xFF
            X = (X + 1) & 0xFF
            for k in range(4):
                m[0x0F52 + X + k] = 0
                m[0x0E52 + X + k] = 0
            Y = (Y - 1) & 0xFF
            state = "next"
            continue
        Y = (Y - 1) & 0xFF
        if Y == 0:
            break
    return info


# --------------------------------------------------------------------------- layer r: roadside $B30F-$B3C8

def new_object_clear(m) -> None:
    """$B29E-$B2A6: a new roadside object clears missile lines $9C-$B8 (156-184)."""
    for x in range(0x1C, -1, -1):
        m[0x0B9C + x] = 0


def _sub_7a8f(m) -> None:
    for a in (0x0BBA, 0x0BBB, 0x0BBC, 0x0BBD):
        m[a] = 0
    m[0x0BBE] = m[0x0BBF] = 0x0C
    m[0x0BC0] = m[0x0BC1] = 0xFC
    for a in range(0x0BC2, 0x0BC8):
        m[a] = 0xFF


def roadside_place(m) -> dict:
    """Hand transcription of $B30F-$B3C9 (every even frame that is not a tune frame). Returns the placement."""
    m[0xA4] = (m[0x2C] >> 1) & 0x78
    y = (m[0x6B] & 7) | m[0xA4]
    a = m[0x145C + y]                                      # band table byte = the object's line counter
    info = {"row": a}
    if m[0x30] == 0x0E and a >= 0x54:                      # fog: far objects hidden
        m[0x2D] = 0
        m[0x2E] = 6
        info["hidden"] = "fog"
        return info
    yv = a
    x = (0x60 - a) & 0xFF                                  # LDA #$60 / SEC / SBC $0C / TAX
    m[0x0C] = (x + 0x54) & 0xFF                            # CLC / ADC #$54: write pointer lo = line $B4 - a
    if yv == 0:                                            # row 0: nothing placed (JMP $B3CA)
        info["hidden"] = "row0"
        return info
    push = yv >> 2                                         # PHA
    m[0x2E] = push >> 2                                    # approach index (size class) 0..5
    ty = yv & 0xFE                                         # Y: road pair byte $7B+Y (odd zp = pair position)
    if m[0x21] == 0:                                       # type 0: own x formula, $B379 (the PHA is not pulled)
        s = ((ty >> 1) ^ 0x3F) + 0x19                      # CLC / ADC #$19
        v = (s & 0xFF) + m[0x7B + ty] + (s >> 8)
    elif m[0x7B] & 0x80:                                   # obj_side bit7: $B366
        s = x + 0x30                                       # carry clear (CLC $B354)
        m[0x0D] = push ^ 0x1F
        v = (s & 0xFF) + m[0x0D]                           # CLC at $B370
        v = (v & 0xFF) + m[0x7B + ty] + (v >> 8)
    else:                                                  # other side: PLA / ADC #4 / CLC / ADC $7B,Y / BNE
        v = ((push + 4) & 0xFF) + m[0x7B + ty]
        if v & 0xFF == 0:                                  # BNE not taken: falls into $B366 with a pulled stack
            raise NotImplementedError("roadside $B364 fall-through (result 0): interpreter only")
    m[0x2D] = v & 0xFF
    m[0x0D] = 0x0B
    obj = m[0x21]
    app = m[0x2E]
    src = m[0x86F1 + obj] << 8 | m[0x87F8 + app]
    dst = 0x0B00 + m[0x0C]
    for k in range(0x10, -1, -1):                          # $B397: 17 rows, the shape is stored top row first
        m[(dst + k) & 0xFFFF] = m[(src + k) & 0xFFFF]
    info.update({"src": src, "dst_line": m[0x0C], "obj": obj, "approach": app})
    if app < 6:                                            # always (the band table's rows are < $60)
        top = m[0x10AA + app]
        yy = (m[0x0C] - top) & 0xFF
        m[0x0C] = top
        while True:                                        # $B3B4: clear from line tab_10AA[app] down to the
            m[(0x0B00 + top + yy) & 0xFFFF] = 0            # object's first row (inclusive)
            yy = (yy - 1) & 0xFF
            if yy & 0x80:
                break
        _sub_7a8f(m)                                       # restores the dashboard missile rows 186-199
        if m[0x9F58 + app]:                                # double-size missiles: x - 4
            m[0x2D] = (m[0x2D] - 4) & 0xFF
    info["x"] = m[0x2D]
    return info


# --------------------------------------------------------------------------- layer c: player car rows $B508-$B553

def wheel_y(m, fire: bool, down: bool, stepped: bool) -> int:
    """Y used at $B541 (wheel pattern): 0 when stick down without fire (brake), speed 0 or skid; else $7A."""
    if not fire and down and m[0x5C] == 0:
        return 0
    if m[0x5F] == 0 or m[0x69]:
        return 0
    return m[0x7A]


def player_rows(m, y: int, stepped: bool) -> None:
    if stepped:
        m[0x0CAC] = 0xBD if m[0x7A] == 1 else 0x3C
    src = 0x9400 | m[WHEEL_TAB + y]
    for k in range(3):
        m[0x0CB4 + k] = m[src + k]


# --------------------------------------------------------------------------- per-line PMG objects (NES input)

SIZE_MULT = {0: 1, 1: 2, 2: 1, 3: 4}


def dli_lines(m) -> dict[int, dict]:
    """Register state per beam line 70..184 from the validated DLI model (needs the zero page at DLI entry,
    $9B5A-$9B60 and $9F58/59 in m). Horizon lines take the VBI registers (road_model.vbi_state)."""
    mm = bytearray(m)
    g = rm.vbi_state(mm)
    # P2/P3 keep the dashboard values of the previous frame's dli_release ($8EDA-$8F11) until the first band
    seed = {"HPOSP2": 0x6C, "HPOSP3": m[0x8F10], "SIZEP2": 0xFF, "SIZEP3": 0xFF, "COLPM2": 0x80, "COLPM3": 0x80,
            "COLPF3": 0, "HPOSM0": 0, "HPOSM1": 0, "HPOSM2": 0, "HPOSM3": 0, "SIZEM": 0, "COLPF0": 0}
    seed.update(g)
    per_line, writes = rm.decode(mm, mm[0x07], seed)
    st = dict(seed)
    out: dict[int, dict] = {}
    # missiles: HPOSM/SIZEM/COLPF3 are written once on lines 70-71 and hold for the frame
    regs_m = {}
    for r, ln, v, pc in writes:
        if r in ("HPOSM0", "HPOSM1", "HPOSM2", "HPOSM3", "SIZEM", "COLPF3"):
            regs_m[r] = v
    for ln in range(70, 185):
        rec = dict(per_line[ln])
        rec.update(regs_m)
        if ln < 79:                                        # horizon objects: VBI positions / sizes
            rec["HPOSP1"] = g["HPOSP1"]
            rec["SIZEP0"], rec["SIZEP1"] = g["SIZEP0"], g["SIZEP1"]
        else:                                              # player car: P1 = P0 position, size $11 from line 80
            rec["HPOSP1"] = rec["HPOSP0"]
            rec["SIZEP0"] = rec["SIZEP1"] = 0x11 if ln >= 80 else g["SIZEP0"]
        out[ln] = rec
    return out


def pmg_objects(m, lines: dict[int, dict] | None = None) -> list[dict]:
    """Every PMG object visible on beam lines 70..184 (what the NES OAM build must reproduce).

    Object = {kind, band, x (colour clock HPOS of the left edge), w (cc), rows {beam: [bytes]}, colours,
    layers}. kind: 'car' (player P0 over P1, lines >= 79), 'cloud0'/'cloud1' (P0/P1 horizon objects, lines < 79),
    'traffic' (P2 over P3 per band, one HPOS per band), 'roadside' (M0-M3 as one fifth-player object, COLPF3).
    A 'traffic' object is split where HPOS/size/colour change (band starts). Rows with all-zero bytes are left out."""
    if lines is None:
        lines = dli_lines(m)
    objs: list[dict] = []
    cur: dict[str, dict] = {}

    def add(key, kind, ln, x, w, size, data, colours, extra=None):
        o = cur.get(key)
        sig = (x, w, size, colours)
        # one object per band: blank rows inside a shape (< 4) do not split it; the band gap is 4 blank rows.
        # The roadside object is one per frame (its 17 rows may hold blank rows anywhere).
        gap = ln - o["last"] - 1 if o is not None else 0
        if o is None or o["sig"] != sig or (kind != "roadside" and gap >= 4):
            o = {"kind": kind, "x": x, "w": w, "size": size, "rows": {}, "colours": colours, "sig": sig, "last": ln}
            if extra:
                o.update(extra)
            objs.append(o)
            cur[key] = o
        o["rows"][ln] = data
        o["last"] = ln

    for ln in range(70, 185):
        r = lines[ln]
        b0, b1, b2, b3, bm = (m[P0 + ln], m[P1 + ln], m[P2 + ln], m[P3 + ln], m[M0 + ln])
        if ln < 79:
            if b0:
                add("c0", "cloud0", ln, r["HPOSP0"], 8 * SIZE_MULT[r["SIZEP0"] & 3], r["SIZEP0"] & 3, [b0],
                    (r["COLPM0"],))
            if b1:
                add("c1", "cloud1", ln, r["HPOSP1"], 8 * SIZE_MULT[r["SIZEP1"] & 3], r["SIZEP1"] & 3, [b1],
                    (r["COLPM1"],))
        elif b0 or b1:
            add("car", "car", ln, r["HPOSP0"], 8 * SIZE_MULT[r["SIZEP0"] & 3], r["SIZEP0"] & 3, [b0, b1],
                (r["COLPM0"], r["COLPM1"]))
        if (b2 or b3) and r["HPOSP2"] == r["HPOSP3"] and r["SIZEP2"] == r["SIZEP3"]:
            add("tr", "traffic", ln, r["HPOSP2"], 8 * SIZE_MULT[r["SIZEP2"] & 3], r["SIZEP2"] & 3, [b2, b3],
                (r["COLPM2"], r["COLPM3"]))
        elif b2 or b3:
            raise ValueError(f"line {ln}: P2/P3 differ in HPOS/size")
        if bm:
            sz = r["SIZEM"]
            hp = [r[f"HPOSM{k}"] for k in range(4)]
            # missile k: bits 2k+1 (left) and 2k; width per bit = SIZE_MULT[(SIZEM >> 2k) & 3]
            x0 = min(hp)
            x1 = max(hp[k] + 2 * SIZE_MULT[(sz >> 2 * k) & 3] for k in range(4))
            add("rs", "roadside", ln, x0, x1 - x0, sz, [bm], (r["COLPF3"],), {"hpos_m": tuple(hp)})
    for o in objs:
        del o["sig"], o["last"]
    return objs


def pixels(o: dict, ln: int) -> list[tuple[int, int]]:
    """(colour clock, layer) of every set pixel of object o on line ln; layer 0 = higher priority bitmap."""
    out = []
    data = o["rows"].get(ln)
    if not data:
        return out
    if o["kind"] == "roadside":
        bm = data[0]
        hp = o["hpos_m"]
        for k in range(4):
            mult = SIZE_MULT[(o["size"] >> 2 * k) & 3]
            for bit in range(2):
                if bm >> (2 * k + 1 - bit) & 1:
                    for d in range(mult):
                        out.append((hp[k] + bit * mult + d, 0))
        return out
    mult = SIZE_MULT[o["size"]]
    for layer, byte in enumerate(data):
        for b in range(8):
            if byte >> (7 - b) & 1:
                for d in range(mult):
                    out.append((o["x"] + b * mult + d, layer))
    return out


# --------------------------------------------------------------------------- render (screenshot check)

SCREEN_DY, SCREEN_X0 = 16, 24          # road_validate: row = beam - 16; x = 2p - 24, p = 0 at hpos $20


def render(m, lines: dict[int, dict], objs: list[dict]) -> dict[tuple[int, int], int]:
    """Colour byte per (beam line, colour clock hpos) for lines 70..184, playfield (road_model source) + PMG
    with GTIA priority (PRIOR from the DLI: 4 above line 80 = PF over players; $11 = P0>P1>P2>P3>PF0-2>PF3/M>BAK).
    Players without the multicolour bit: the lower-numbered player wins; P2 over P3 inside a traffic object."""
    pic = {}
    by_line = defaultdict(list)
    for o in objs:
        for ln in o["rows"]:
            by_line[ln].append(o)
    rank = {"cloud0": 0, "car": 0, "cloud1": 1, "traffic": 2}
    for ln in range(70, 185):
        rec = lines[ln]
        src = rm.source(rec)
        regs = [rec["COLBK"], rec["COLPF0"], rec["COLPF1"], rec["COLPF2"]]
        prior = rec["PRIOR"]
        pf = {}
        for p in range(192):
            d = src["pix0"] + p
            byte = m[0x2000 + d // 4]
            pf[p + 0x20] = (byte >> (6 - 2 * (d % 4))) & 3
        pl = {}                                           # hpos -> (rank, colour)
        ms = set()
        for o in by_line[ln]:
            for h, layer in pixels(o, ln):
                if o["kind"] == "roadside":
                    ms.add(h)
                    continue
                rk = 2 * rank[o["kind"]] + layer if o["kind"] != "car" else layer
                if o["kind"] == "traffic":
                    rk = 4 + layer
                col = o["colours"][layer] if len(o["colours"]) > 1 else o["colours"][0]
                if h not in pl or rk < pl[h][0]:
                    pl[h] = (rk, col)
        for h in range(0x20, 0x20 + 192):
            v = pf[h]
            if prior & 1:                                 # players over playfield
                if h in pl:
                    c = pl[h][1]
                elif v in (1, 2, 3):
                    c = regs[v]
                elif h in ms:
                    c = rec["COLPF3"] if prior & 0x10 else 0
                else:
                    c = regs[0]
            else:                                         # PRIOR 4: playfield over players
                if v in (1, 2, 3):
                    c = regs[v]
                elif h in pl:
                    c = pl[h][1]
                else:
                    c = regs[0]
            pic[(ln, h)] = c & 0xFE
        # bits beyond the playfield window (players can extend past p 191): ignore
    return pic


# --------------------------------------------------------------------------- checks

class Tally:
    def __init__(self):
        self.n = Counter(); self.bad = Counter(); self.ex = defaultdict(list)

    def __call__(self, name, ok, ex=None):
        self.n[name] += 1
        if not ok:
            self.bad[name] += 1
            if len(self.ex[name]) < 5:
                self.ex[name].append(ex)


def pm_road(p: bytes) -> bytes:
    """PMG bytes of beam lines 0..184 of the 5 pages (lines >= 185 belong to the dashboard code, which also
    runs after $B5EF)."""
    return b"".join(p[k * 0x100:k * 0x100 + 185] for k in range(5))


def norm(reg: str, v: int) -> int:
    """GTIA as Altirra reports it: colour bit 0 dropped, SIZE registers 2 bits."""
    if reg.startswith("COL"):
        return v & 0xFE
    if reg.startswith("SIZE"):
        return v & 3 if reg != "SIZEM" else v
    return v


def diff(a: bytes, b: bytes, base: int) -> list:
    return [(f"${base + i:04X}", f"{x:02X}", f"{y:02X}") for i, (x, y) in enumerate(zip(a, b)) if x != y][:6]


def check(paths: list[Path], verbose: bool = False) -> dict:
    res = {}
    for path in paths:
        doc = load(path)
        t = Tally()
        prev = None
        last_even = None
        seen = Counter()
        for r in records(doc):
            zo = r["zo"]
            odd = bool(zo[0x2F] & 0x80)
            cont = prev is not None and (prev["zo"][0x02] + 1) & 0xFF == zo[0x02] and \
                bool(prev["zo"][0x2F] & 0x80) != odd
            t("pd_equals_po", pm_road(r["pd"]) == pm_road(r["po"]), r["i"])
            if not cont:
                seen["non_contiguous"] += 1
                prev = r
                last_even = None
                continue
            # ---- shape copy (odd): zi + previous PMG -> zo + PMG, hand and interpreter
            if odd and "zi" in r:
                for name in ("hand", "emu"):
                    m = mem_with(r["zi"], prev["pd"], prev["s9b"], prev["s9f"])
                    if name == "hand":
                        shape_copy(m)
                    else:
                        Cpu(m).run(0xB55B, {0xB5EF})
                    pz = bytes(m[0:0x100]); pp = bytes(m[M0:M0 + 0x500]); s9 = bytes(m[0x9B5A:0x9B61])
                    zmask = [k for k in range(256) if k not in (0x27,)]
                    okz = all(pz[k] == zo[k] for k in zmask)
                    t(f"shape_{name}_zp", okz, (r["i"], diff(pz, zo, 0)))
                    t(f"shape_{name}_p2p3", pp[0x300:0x500] == r["po"][0x300:0x500],
                      (r["i"], diff(pp[0x300:0x500], r["po"][0x300:0x500], P2)))
                    t(f"shape_{name}_9b5a", s9 == r["s9b"], (r["i"], s9.hex(), r["s9b"].hex()))
                seen["odd_frames"] += 1
                if r["zi"][0x32]:
                    seen["hazard_odd"] += 1
                elif r["zi"][0x00] < 4:
                    seen["night_pages_odd"] += 1
            # ---- missiles (even): roadside placement from zo, previous PMG; hand and interpreter
            if not odd and zo[0x5D] == 0 and last_even is not None:
                # $6B moves only on even frames: a new roadside object = two DECs since the previous even frame
                newobj = (last_even[0x6B] - zo[0x6B]) & 0xFF == 2
                seen["roadside_new"] += newobj
                for name in ("hand", "emu"):
                    m = mem_with(zo, prev["pd"], r["s9b"], r["s9f"])
                    if newobj:
                        new_object_clear(m)
                    if name == "hand":
                        try:
                            roadside_place(m)
                        except NotImplementedError:
                            seen["roadside_fallthrough"] += 1
                            Cpu(m).run(0xB30F, {0xB3CA})
                    else:
                        Cpu(m).run(0xB30F, {0xB3CA})
                    pm = bytes(m[M0:M0 + 185])
                    ok = pm == r["po"][0:185] and m[0x2D] == zo[0x2D] and m[0x2E] == zo[0x2E]
                    t(f"roadside_{name}", ok, (r["i"], diff(pm, r["po"][0:185], M0), m[0x2D], zo[0x2D]))
                seen["even_frames"] += 1
            # ---- player car rows (both parities): P0/P1 lines 170-182 and the horizon rows
            fire_dn = prev["in"]
            fire = "+F" in fire_dn
            down = fire_dn.startswith("down")
            stepped = zo[0x7A] != prev["zo"][0x7A]
            m = mem_with(zo, prev["pd"])
            y = wheel_y(m, fire, down, stepped)
            player_rows(m, y, stepped)
            pp = bytes(m[P0:P0 + 0x200])
            t("player_rows", pp[0xAA:0xB7] == r["po"][0x1AA:0x1B7] and pp[0x1AA:0x1B7] == r["po"][0x2AA:0x2B7],
              (r["i"], y, stepped, r["po"][0x1AA:0x1B7].hex(), pp[0xAA:0xB7].hex(), fire_dn))
            # whole frame, hand layers in the original order, lines 0..184 of all 5 pages
            if zo[0x5D] == 0 and (odd and "zi" in r or not odd and last_even is not None):
                m = mem_with(r["zi"] if odd else zo, prev["pd"], r["s9b"], r["s9f"])
                if not odd:
                    if (last_even[0x6B] - zo[0x6B]) & 0xFF == 2:
                        new_object_clear(m)
                    try:
                        roadside_place(m)
                    except NotImplementedError:
                        Cpu(m).run(0xB30F, {0xB3CA})
                m[0x7A] = zo[0x7A]
                player_rows(m, wheel_y(mem_with(zo), fire, down, stepped), stepped)
                if odd:
                    shape_copy(m)
                pa = bytes(m[M0:M0 + 0x500])
                t("frame_all_hand", pm_road(pa) == pm_road(r["po"]), (r["i"], diff(pm_road(pa), pm_road(r["po"]), 0)))
            # P0/P1 never written elsewhere on lines 70..184 while driving
            okc = all(r["po"][0x100 + ln] == prev["pd"][0x100 + ln] and r["po"][0x200 + ln] == prev["pd"][0x200 + ln]
                      for ln in list(range(70, 0xAA)) + [0xB7, 0xB8])
            t("p0p1_static_lines", okc, r["i"])
            # ---- DLI: model register state per line vs live writes (PM registers, lines 70..184)
            if r["wr"] is None:
                if not odd and zo[0x5D] == 0:
                    last_even = zo
                prev = r
                continue
            md = mem_with(r["zd"], r["pd"], r["s9b"], r["s9f"])
            lines = dli_lines(md)
            live = live_lines(r)
            bad = []
            for ln in range(79, 185):
                shown23 = r["pd"][0x300 + ln] or r["pd"][0x400 + ln]   # P2/P3 regs matter only where they draw
                shown01 = r["pd"][0x100 + ln] or r["pd"][0x200 + ln]   # car regs only where P0/P1 draw
                for reg in (("HPOSP0", "COLPM0", "COLPM1") if shown01 else ()) + (("HPOSP2", "HPOSP3", "SIZEP2", "SIZEP3", "COLPM2",
                                                              "COLPM3") if shown23 else ()):
                    if norm(reg, lines[ln][reg]) != norm(reg, live[ln].get(reg, lines[ln][reg])):
                        bad.append((ln, reg, lines[ln][reg], live[ln].get(reg)))
            for reg in ("HPOSM0", "HPOSM1", "HPOSM2", "HPOSM3", "SIZEM", "COLPF3"):
                if norm(reg, lines[100][reg]) != norm(reg, live[100].get(reg, -1)):
                    bad.append((100, reg, lines[100][reg], live[100].get(reg)))
            t("dli_pm_regs", not bad, (r["i"], bad[:4]))
            # band-start lines: P2/P3 must be blank where HPOSP2/SIZEP2/COLPM2 change mid-line
            for reg, ln, x, v, pc in r["wr"]:
                if reg in ("HPOSP2", "SIZEP2", "COLPM2") and 79 < ln < 185:
                    t("blank_at_band_writes", r["pd"][0x300 + ln] == 0 and r["pd"][0x400 + ln] == 0,
                      (r["i"], reg, ln, x))
            if not odd and zo[0x5D] == 0:
                last_even = zo
            prev = r
        res[path.name] = {"checks": {k: [t.n[k] - t.bad[k], t.n[k]] for k in sorted(t.n)},
                          "examples": {k: v for k, v in t.ex.items()}, "seen": dict(seen)}
        line = " ".join(f"{k}={t.n[k] - t.bad[k]}/{t.n[k]}" for k in sorted(t.n))
        print(f"{path.name}: {line}  {dict(seen)}")
        if verbose:
            for k, v in t.ex.items():
                print("   ", k, v[:3])
    return res


def live_lines(r: dict) -> dict[int, dict]:
    """Register value in effect at the end of each beam line 70..184 from the live kernel writes + GTIA g0."""
    g0 = {REG_CODES[i]: b for i, b in enumerate(r["g0"])}
    st = dict(g0)
    ws = sorted((ln * 114 + x, reg, v) for reg, ln, x, v, pc in r["wr"])
    out, k = {}, 0
    for ln in range(70, 185):
        t = ln * 114 + 113
        while k < len(ws) and ws[k][0] <= t:
            st[ws[k][1]] = ws[k][2]
            k += 1
        out[ln] = dict(st)
    return out


def render_check(paths: list[Path], shotdir: Path, verbose: bool = False) -> dict:
    """Model picture (playfield + PMG) vs the Altirra screenshot of the same display, every pixel of beam lines
    70..184 for hpos $2C..$D3 (the 336-px screenshot shows x = 2*(hpos-$2C))."""
    from PIL import Image
    res = {}
    for path in paths:
        for r in records(load(path)):
            tag = r.get("shot")
            if not tag or not (shotdir / f"{tag}.png").exists():
                continue
            ram = bytearray((shotdir / f"{tag}_ram.bin").read_bytes()) + bytearray(0x4000)
            pal = (shotdir / f"{tag}_palette.bin").read_bytes()
            m = bytearray(ram)
            m[0:0x100] = r["zd"]                           # zero page at DLI entry (the DLI changes $01/$0C/$41)
            lines = dli_lines(m)
            objs = pmg_objects(m, lines)
            pic = render(m, lines, objs)
            img = Image.open(shotdir / f"{tag}.png").convert("RGB")
            px = img.load()
            W, H = img.size
            palc = [tuple(pal[3 * i:3 * i + 3]) for i in range(256)]
            pm_px = set()
            for o in objs:
                for ln in o["rows"]:
                    for h, _ in pixels(o, ln):
                        pm_px.add((ln, h))
            n = bad = npm = badpm = 0
            badl = Counter()
            for (ln, h), c in pic.items():
                x, y = 2 * (h - 0x2C), ln - SCREEN_DY
                if not (0 <= x < W - 1 and 0 <= y < H):
                    continue
                want = palc[c]                             # 768-byte palette indexed by the colour byte
                got = (px[x, y], px[x + 1, y])
                isp = (ln, h) in pm_px
                n += 1; npm += isp
                if got[0] != want or got[1] != want:
                    bad += 1; badpm += isp; badl[ln] += 1
            res[tag] = {"pixels": n, "bad": bad, "pmg_pixels": npm, "pmg_bad": badpm,
                        "objects": Counter(o["kind"] for o in objs), "bad_lines": dict(badl.most_common(6))}
            print(f"  {tag}: {n - bad}/{n} pixels match, PMG-covered {npm - badpm}/{npm}"
                  + (f", worst lines {dict(badl.most_common(5))}" if bad else "")
                  + f"  objects {dict(res[tag]['objects'])}")
    return res


# --------------------------------------------------------------------------- decision evidence (NES)

VIS0, VIS1 = 0x2C, 0xD4                 # visible colour clocks (Altirra 336 px; D15 maps $2C..$D3 to NES 2..255)


def x_nes(h: int) -> int:
    return (((h - 0x2C) * 3) >> 1) + 2   # D15


def nes_cols(h: int) -> range:
    return range(max(0, x_nes(h)), min(256, x_nes(h + 1)))


def visible_pixels(o: dict, ln: int, pf_cover=None) -> list[tuple[int, int]]:
    return [(h, l) for h, l in pixels(o, ln) if VIS0 <= h < VIS1]


def cover8(cols: set[int], width: int = 8) -> list[int]:
    """Greedy minimal left edges of `width`-px sprites covering the columns (optimal for intervals)."""
    out = []
    for c in sorted(cols):
        if not out or c >= out[-1] + width:
            out.append(c)
    return out


def min_palettes(sets: list[frozenset], size: int = 3) -> int:
    """Smallest number of palettes (each <= size colours) such that every colour set fits in one palette."""
    sets = sorted({s for s in sets if s}, key=len, reverse=True)
    best = [len(sets)]

    def go(i, groups):
        if len(groups) >= best[0]:
            return
        if i == len(sets):
            best[0] = len(groups)
            return
        for g in range(len(groups)):
            u = groups[g] | sets[i]
            if len(u) <= size:
                old = groups[g]; groups[g] = u
                go(i + 1, groups)
                groups[g] = old
        groups.append(sets[i]); go(i + 1, groups); groups.pop()

    go(0, [])
    return best[0] if sets else 0


def nes_colour_map() -> dict[int, str]:
    pm = json.loads((DATA / "palette_map.json").read_text())
    return {int(e["atari"][1:], 16): e["nes"] for e in pm["map"]}


def frame_evidence(m, lines) -> dict:
    """Per display: NES sprites per NES line by method, colour sets, object heights."""
    objs = [o for o in pmg_objects(m, lines) if any(visible_pixels(o, ln) for ln in o["rows"])]
    per_line = {meth: Counter() for meth in ("t16", "f16", "t8", "atari")}
    who = defaultdict(list)                               # beam line -> kinds (t16)
    colour_sets = []
    heights = []
    for o in objs:
        rows = sorted(ln for ln in o["rows"] if visible_pixels(o, ln))
        top, bot = rows[0], rows[-1]
        heights.append((o["kind"], o.get("size"), o["w"], bot - top + 1, top))
        # colours actually shown by the object (P0 over P1, P2 over P3; missiles one colour)
        shown = set()
        for ln in rows:
            seen_h = {}
            for h, layer in visible_pixels(o, ln):
                if h not in seen_h or layer < seen_h[h]:
                    seen_h[h] = layer
            for h, layer in seen_h.items():
                shown.add(o["colours"][layer if len(o["colours"]) > 1 else 0] & 0xFE)
        colour_sets.append((o["kind"], frozenset(shown)))
        for ln in rows:
            per_line["atari"][ln] += 1
        for meth, hgt, trim in (("t16", 16, True), ("f16", 16, False), ("t8", 8, True)):
            for s in range(top, bot + 1, hgt):
                strip = range(s, min(s + hgt, bot + 1))
                if trim:
                    cols = {c for ln in strip for h, _ in visible_pixels(o, ln) for c in nes_cols(h)}
                    n = len(cover8(cols))
                else:
                    x0 = max(0, x_nes(max(o["x"], VIS0)))
                    x1 = min(256, x_nes(min(o["x"] + o["w"], VIS1)))
                    n = -(-(x1 - x0) // 8)
                if not n:
                    continue
                for ln in range(s, s + hgt):              # an OAM entry is in range on all its lines
                    if ln <= 184:
                        per_line[meth][ln] += n
                        if meth == "t16":
                            who[ln].append(o["kind"] + ("2x" if o["kind"] == "traffic" and o["size"] == 1 else ""))
    for meth in ("t16", "f16", "t8"):                    # sprite 0 (8x16, NES lines 54-69 = beam 61-76)
        for ln in range(70, 77):
            per_line[meth][ln] += 1
    return {"objs": objs, "per_line": per_line, "who": who, "colour_sets": colour_sets, "heights": heights}


def stats(paths: list[Path], out: Path | None) -> dict:
    nesmap = nes_colour_map()
    agg = {"frames": 0, "by_capture": {}}
    hist = {meth: Counter() for meth in ("t16", "f16", "t8", "atari")}
    over = {meth: {"frames": 0, "lines": 0} for meth in ("t16", "f16", "t8")}
    combos = Counter()
    pal_need = Counter(); pal_need_nes = Counter(); ncol = Counter(); ncol_nes = Counter()
    colour_values = defaultdict(Counter)
    heights = defaultdict(Counter)
    kinds_per_frame = Counter()
    traffic_cols = Counter()
    worst = {}
    for path in paths:
        nf = 0
        for r in records(load(path)):
            m = mem_with(r["zd"], r["pd"], r["s9b"], r["s9f"])
            m[0x993A] = IMAGE[0x993A]
            lines = dli_lines(m)
            ev = frame_evidence(m, lines)
            nf += 1
            for meth in hist:
                mx = max(ev["per_line"][meth].values(), default=0)
                hist[meth][mx] += 1
                if meth in over:
                    nl = sum(1 for v in ev["per_line"][meth].values() if v > 8)
                    if nl:
                        over[meth]["frames"] += 1; over[meth]["lines"] += nl
                    if mx > worst.get(meth, (0,))[0]:
                        worst[meth] = (mx, path.name, r["i"])
            for ln, v in ev["per_line"]["t16"].items():
                if v > 8:
                    combos["+".join(sorted(ev["who"][ln]))] += 1
            sets = [s for _, s in ev["colour_sets"]]
            pal_need[min_palettes(sets)] += 1
            nsets = [frozenset(nesmap.get(c, f"?{c:02X}") for c in s) for s in sets]
            pal_need_nes[min_palettes(nsets)] += 1
            allc = set().union(*sets) if sets else set()
            ncol[len(allc)] += 1
            ncol_nes[len({nesmap.get(c) for c in allc})] += 1
            for k, s in ev["colour_sets"]:
                for c in s:
                    colour_values[k][f"${c:02X}"] += 1
                if k == "traffic":
                    traffic_cols[len(s)] += 1
            for kind, size, w, hgt, top in ev["heights"]:
                heights[f"{kind}{'_2x' if kind == 'traffic' and size == 1 else ''}"][hgt] += 1
            kinds_per_frame[tuple(sorted(Counter(o["kind"] for o in ev["objs"]).items()))] += 1
        agg["by_capture"][path.name] = nf
        agg["frames"] += nf
        print(f"{path.name}: {nf} displays", flush=True)
    agg.update({
        "max_sprites_per_line_hist": {k: dict(sorted(v.items())) for k, v in hist.items()},
        "over_8": over, "worst": worst, "combos_over_8_t16": dict(combos.most_common(20)),
        "palettes_needed_atari": dict(sorted(pal_need.items())), "palettes_needed_nes": dict(sorted(pal_need_nes.items())),
        "distinct_colours_per_frame": dict(sorted(ncol.items())), "distinct_nes_colours_per_frame": dict(sorted(ncol_nes.items())),
        "colour_values_by_kind": {k: dict(v.most_common()) for k, v in colour_values.items()},
        "traffic_colours_per_car": dict(traffic_cols),
        "heights": {k: dict(sorted(v.items())) for k, v in heights.items()},
        "objects_per_frame": {str(k): v for k, v in kinds_per_frame.most_common(25)},
    })
    if out:
        out.write_text(json.dumps(agg, indent=1, default=str))
    return agg


# --------------------------------------------------------------------------- shapes per band / type / leg

def obj_class(t: int, x32: int) -> str:
    if x32:
        return f"hazard{x32}"
    if t in (0x1E, 0x1F):
        return "police"
    if (t & 0xEE) == 0x46:
        return "lights"
    return "traffic" if t & 0x10 else "traffic_bit4clear"


def shapes(paths: list[Path], out: Path | None) -> dict:
    """Odd frames: run the shape copy (validated) and describe every on-screen occupied band: P2 page, source
    rows, displayed rows (top/bottom beam), clipping by the band end, relation to the band line counters."""
    res = {"by_page_band": {}, "per_capture": {}, "beam_range": {}, "first_line_rel": Counter(),
           "clipped": Counter(), "distinct_instances": 0}
    pb = defaultdict(lambda: {"count": 0, "classes": Counter(), "heights": Counter(), "src_top": Counter(),
                              "src_bot": Counter(), "size": Counter()})
    inst = set()
    beams = defaultdict(lambda: [999, 0])
    for path in paths:
        cap = Counter()
        prev = None
        for r in records(load(path)):
            if "zi" not in r or prev is None:
                prev = r
                continue
            z, zo = r["zi"], r["zo"]
            m = mem_with(z, prev["pd"], prev["s9b"], prev["s9f"])
            info = shape_copy(m)
            rows = defaultdict(list)
            for beam, band, s2, s3 in info.get("rows", []):
                if band <= 6:
                    rows[band].append((beam, s2, s3))
            ends = {b["band"]: b["end"] for b in info["bands"]}
            for k in range(7):
                if not z[0x62 + k] or not zo[0x43 + k]:
                    continue
                vis = [(bm, s2, s3) for bm, s2, s3 in rows[k] if m[s2] or m[s3]]
                if not vis:
                    continue
                page = vis[0][1] >> 8
                top, bot = vis[0][0], vis[-1][0]
                cls = obj_class(zo[0x62 + k], z[0x32])
                key = f"p{page:02X}_band{k}"
                e = pb[key]
                e["count"] += 1; e["classes"][cls] += 1; e["heights"][bot - top + 1] += 1
                e["src_top"][f"{vis[0][1] & 0xFF:02X}"] += 1; e["src_bot"][f"{vis[-1][1] & 0xFF:02X}"] += 1
                e["size"]["2x" if m[0x9B5A + k] & 3 == 1 and k < 2 else "1x"] += 1
                # the band's last line: band end line counter Y = $BC -> beam $B9 - Y
                band_last = 0xB9 - ends[k] if ends.get(k, 0) < 0x67 else 184
                clipped = m[vis[-1][1] - 1] != 0 or m[vis[-1][2] - 1] != 0 if bot == band_last else False
                res["clipped"][f"{key} {'clipped' if bot == band_last and clipped else 'whole'}"] += 1
                # first displayed line relative to the band end of the band above (k+1) and to its own band end
                above = 0xB9 - ends[k + 1] + 5 if k + 1 in ends else 86
                res["first_line_rel"][f"band{k} top-bandstart={top - above}"] += 1
                inst.add((page, k, bytes(m[s2] for _, s2, _ in vis), bytes(m[s3] for _, _, s3 in vis)))
                cap[key] += 1
                b = beams[cls]; b[0] = min(b[0], top); b[1] = max(b[1], bot)
            # car, roadside: beam ranges from the display
            prev = r
        res["per_capture"][path.name] = dict(sorted(cap.items()))
    for r_ in paths:
        pass
    for path in paths:                                    # roadside / car ranges from every display
        for r in records(load(path)):
            m = mem_with(r["zd"], r["pd"], r["s9b"], r["s9f"])
            for o in pmg_objects(m):
                if o["kind"] in ("roadside", "car", "cloud0", "cloud1") and any(visible_pixels(o, l) for l in o["rows"]):
                    ls = [l for l in o["rows"] if visible_pixels(o, l)]
                    b = beams[o["kind"]]; b[0] = min(b[0], min(ls)); b[1] = max(b[1], max(ls))
    res["by_page_band"] = {k: {kk: (dict(vv) if isinstance(vv, Counter) else vv) for kk, vv in v.items()}
                           for k, v in sorted(pb.items())}
    res["beam_range"] = {k: v for k, v in beams.items()}
    res["distinct_instances"] = len(inst)
    res["distinct_full_slices"] = len({(p, k) for p, k, _, _ in inst})
    res["first_line_rel"] = dict(sorted(res["first_line_rel"].items()))
    res["clipped"] = dict(sorted(res["clipped"].items()))
    if out:
        out.write_text(json.dumps(res, indent=1, default=str))
    return res


# --------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("check", "render", "stats", "shapes"))
    ap.add_argument("files", nargs="*")
    ap.add_argument("-v", action="store_true")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--shotdir", type=Path, default=ROOT / "build" / "scratch" / "sprite_shots")
    args = ap.parse_args()
    if args.cmd == "check":
        res = check(captures(args.files), args.v)
        bad = sum(v[1] - v[0] for f in res.values() for v in f["checks"].values())
        if args.json:
            args.json.write_text(json.dumps(res, indent=1, default=str))
        return 1 if bad else 0
    if args.cmd == "render":
        res = render_check(captures(args.files), args.shotdir, args.v)
        if args.json:
            args.json.write_text(json.dumps(res, indent=1, default=str))
        return 1 if any(v["bad"] for v in res.values()) else 0
    if args.cmd == "shapes":
        res = shapes(captures(args.files), args.json)
        print(json.dumps(res, indent=1, default=str))
    if args.cmd == "stats":
        agg = stats(captures(args.files), args.json)
        print(json.dumps({k: v for k, v in agg.items() if k != "by_capture"}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
