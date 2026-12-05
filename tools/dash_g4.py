#!/usr/bin/env python3
"""Stage 4 / gate G4: dashboard candidates at 1.5x (D15) from the Atari data, with CHR / palette / VRAM counts.

Source (extraction, not a redraw): `tools/dash_atari.py` renders the dashboard from a RAM dump (charset `$7000`,
screen `$751A`, odometer strip `$7400`, PMG `$0800`, DLI tail SMC) and is checked pixel-exact against 52 Altirra
screenshots.  Needle shapes: `tests/data/atari_dial_needles.json` (spec 5j).

Geometry.  The dashboard is ANTIC mode 2 (hi-res: 2 pixels per colour clock).  D15 maps colour clock c ($2C..$D3)
to NES x = (((c - $2C) * 3) >> 1) + 2, so every char cell (4 clocks = 8 hi-res px) becomes exactly 6 NES px and
char n of the wide playfield starts at NES x = 2 + 6 (n - 3): the char grid lines up with D15, only the 8 hi-res
columns of each char must become 6.  PMG (boxes, needles, fuel bar, radar light) are colour-clock objects and use
the D15 rule unchanged.  A set hi-res pixel takes the hue under it + COLPF1 luminance (GTIA), so its NES colour is
decided after the resample from the colour under the NES column.

Rules (hi-res columns 0-7 of a char -> 6 NES columns; a group = OR of its source columns):
  A_left    [0][2][2][4][6][6]        mode-E rule as is (left half of each clock; `resample15.py --hires-ok`)
  B_keep34  [0][1][2][4][5][6]        drop hi-res column 3 of every 4 (`resample15.py --hires keep34`)
  C_or34    [0][1][2,3][4][5][6,7]    keep34, the dropped column ORed into its left neighbour (same clock)
  D_fit     per glyph: the partition of the 8 columns into 6 contiguous groups (21 candidates) that merges the
            fewest mixed set/unset pairs over the glyph's rows; ties -> closest to C.  The 10 dashboard digits
            share one partition, the 4 odometer chars another (from the `$7400` strip), others per char code.

Outputs: shots/dashboard/*.png, assets/nes/dashboard/<rule>/ (CHR, nametable, attributes, palettes, layout.json),
tests/data/dash_g4.json.

Runtime data for the main ROM (D24 rule B keep34, layout L1; `--runtime`): assets/nes/dashboard/B_keep34/runtime.json
= per dynamic cell and bitplane an update "unit" (TAB: one variable, deduplicated 8-byte rows per value: needles,
rpm-box blink, low-fuel glyphs; XOR: base row ^ per-char tables, digits and the rolling odometer strip), the fuel bar
and radar light as sprites, and the static CHR with those two removed.  Every unit is checked against the Atari
renderer (dash_atari.py) on every single-variable state and on random combinations of all variables at once.
`--check-shots STATES.json` compares Mesen screenshots of the NES dashboard (lines 179-210) with the Atari render
of the dashboard values the NES state holds (tests/nes_smoke.mjs).

Usage:  python -I tools/dash_g4.py [--ref shots/atari/survey/drive_cruise_600]
        python -I tools/dash_g4.py --runtime
        python -I tools/dash_g4.py --check-shots tests/data/nes_stage4_dash.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dash_atari as DA  # noqa: E402
from nes_chr import load_palettes, pack_palettes  # noqa: E402

REF = ROOT / "shots" / "atari" / "survey" / "drive_cruise_600"
NEEDLES = ROOT / "tests" / "data" / "atari_dial_needles.json"
OUT_ASSETS = ROOT / "assets" / "nes" / "dashboard"
OUT_SHOTS = ROOT / "shots" / "dashboard"
OUT_JSON = ROOT / "tests" / "data" / "dash_g4.json"

ROWS = DA.ROWS
NCH = 42                    # visible chars (wide chars 3..44)
CH0 = 3
MARGIN = 2
DIGIT_CODES = None          # filled from RAM $1036 (digit_chars)
ODO_CODES = (0x67, 0x68, 0x69, 0x6A)
FIELDS = {                  # screen offsets ($751A + 48*row + col) -> (row, col) of the dynamic chars, spec 5j
    "rpm": [(1, 12), (1, 13)],
    "timer": [(1, 22), (1, 23), (1, 25), (1, 26)],
    "mph": [(1, 33), (1, 34), (1, 35)],
    "odometer": [(3, 23), (3, 24), (3, 25), (3, 26)],
    "fuel_chars": [(2, 4), (2, 5)],
}

RULES_FIXED = {
    "A_left": [[0], [2], [2], [4], [6], [6]],
    "B_keep34": [[0], [1], [2], [4], [5], [6]],
    "C_or34": [[0], [1], [2, 3], [4], [5], [6, 7]],
}
RULE_NAMES = ["A_left", "B_keep34", "C_or34", "D_fit"]


def x_nes(c: int) -> int:
    return MARGIN + ((3 * c) >> 1)


SRC_CLOCK = np.full(256, -1, dtype=np.int32)
for _c in range(DA.VIS_CLOCKS):
    SRC_CLOCK[x_nes(_c):x_nes(_c + 1)] = _c


# ----------------------------------------------------------------------------------------- partitions (rule D)
def partitions() -> list[list[list[int]]]:
    out = []
    for sizes in itertools.product((1, 2, 3), repeat=6):
        if sum(sizes) != 8:
            continue
        g, i = [], 0
        for s in sizes:
            g.append(list(range(i, i + s)))
            i += s
        out.append(g)
    return out


PARTS = partitions()          # 21


def mixed_cost(rows: list[int], part) -> int:
    n = 0
    for r in rows:
        for g in part:
            bits = [(r >> (7 - k)) & 1 for k in g]
            if 0 < sum(bits) < len(bits):
                n += 1
    return n


def best_partition(rows: list[int]):
    ref = RULES_FIXED["C_or34"]
    return min(PARTS, key=lambda p: (mixed_cost(rows, p), sum(a != b for a, b in zip(p, ref)), p))


# ----------------------------------------------------------------------------------------- Atari states
class Atari:
    def __init__(self, ram: bytes):
        self.base = bytearray(ram)
        global DIGIT_CODES
        DIGIT_CODES = list(ram[0x1036:0x1036 + 10])
        self.strip = ram[0x7400:0x7400 + 88]
        self.needles = json.loads(NEEDLES.read_text(encoding="utf-8"))["shapes"]

    def static_ram(self) -> bytearray:
        """No needles, no fuel bar, no radar light, no low-fuel chars; boxes and P3 (rpm box) shown."""
        r = bytearray(self.base)
        for b in range(256):
            r[0x0C00 + b] = 0
            r[0x0D00 + b] = 0
        r[0x8F0F + 1] = 0x40
        r[0x8F14 + 1] = 0x00
        for (row, col) in FIELDS["fuel_chars"]:
            r[DA.LMS + 48 * row + col] = 0
        return r

    def set_needle(self, r: bytearray, which: str, pos: int):
        if which == "rpm":
            shape, base, smc, hp = pos + 4, 0x0CBE, 0x8F23, (0x6C if pos < 0x12 else 0x65)
        else:
            shape, base, smc, hp = pos, 0x0DBE, 0x8F28, (0x98 if pos < 0x16 else 0x91)
        rows = [int(v, 16) for v in self.needles[shape]["rows"]]
        for i, v in enumerate(rows):
            r[base + i] = v
        r[smc + 1] = hp

    def set_odo(self, r: bytearray, k: int, digit: int, roll: int):
        """Odometer char k (0 hundreds .. 3 tenths) shows strip rows digit*8 + roll .. +7 (spec 5j)."""
        for y in range(8):
            r[DA.CHSET + ODO_CODES[k] * 8 + y] = self.strip[digit * 8 + roll + y]

    def states(self):
        """(group, label, ram) for every dynamic element value; the static frame first."""
        st = self.static_ram()
        yield "static", "static", bytes(st)
        for p in range(0x25):
            r = bytearray(st); self.set_needle(r, "rpm", p); yield "needle_rpm", p, bytes(r)
        for p in range(0x2C):
            r = bytearray(st); self.set_needle(r, "mph", p); yield "needle_mph", p, bytes(r)
        for f in range(0, 0x2B):
            r = bytearray(st); r[0x23] = f
            yield "fuel_bar", f, bytes(r)
        r = bytearray(st); r[0x8F14 + 1] = 0xC2; yield "radar", 1, bytes(r)
        r = bytearray(st); r[0x8F0F + 1] = 0x00; yield "rpm_box_blink", 0, bytes(r)
        r = bytearray(st)
        r[DA.LMS + 48 * 2 + 4], r[DA.LMS + 48 * 2 + 5] = 0x3A, 0x3B
        yield "fuel_chars", 1, bytes(r)
        for field in ("rpm", "timer", "mph"):
            for i, (row, col) in enumerate(FIELDS[field]):
                for d in range(10):
                    r = bytearray(st); r[DA.LMS + 48 * row + col] = DIGIT_CODES[d]
                    yield field, (i, d), bytes(r)
        for k in range(4):
            for d in range(10):
                for roll in range(8):
                    r = bytearray(st); self.set_odo(r, k, d, roll)
                    yield "odometer", (k, d, roll), bytes(r)


# ----------------------------------------------------------------------------------------- NES images
def glyph_rows(ram: bytes, code: int) -> list[int]:
    return list(ram[DA.CHSET + (code & 0x7F) * 8: DA.CHSET + (code & 0x7F) * 8 + 8])


def d_partitions(ram: bytes, strip: bytes) -> dict:
    """Rule D: partition per char code (digits share one, odometer chars share one)."""
    parts = {}
    dig_rows = sum((glyph_rows(ram, c) for c in DIGIT_CODES), [])
    pd = best_partition(dig_rows)
    for c in DIGIT_CODES:
        parts[c] = pd
    po = best_partition(list(strip[:88]))
    for c in ODO_CODES:
        parts[c] = po
    for c in range(128):
        if c not in parts:
            parts[c] = best_partition(glyph_rows(ram, c))
    return parts


def nes_from(cols_under: np.ndarray, setmask: np.ndarray, codes: np.ndarray, rule: str, dparts: dict) -> np.ndarray:
    """(32,168) under colours + (32,336) set mask -> (32,256) Atari colour bytes at NES resolution."""
    nm = np.zeros((ROWS, 256), dtype=bool)
    for line in range(4):
        rs = slice(8 * line, 8 * line + 8)
        for n in range(NCH):
            code = int(codes[line, CH0 + n]) & 0x7F
            groups = dparts[code] if rule == "D_fit" else RULES_FIXED[rule]
            src = setmask[rs, 8 * n: 8 * n + 8]
            for k, g in enumerate(groups):
                nm[rs, MARGIN + 6 * n + k] = src[:, g].any(axis=1)
    under = np.zeros((ROWS, 256), dtype=np.uint8)
    cols = SRC_CLOCK >= 0
    under[:, cols] = cols_under[:, SRC_CLOCK[cols]]
    out = np.where(nm, (under & 0xF0) | (DA.PRIOR_COLPF1 & 0x0E), under).astype(np.uint8)
    out[:, ~cols] = 0
    return out


def screen_codes(ram: bytes) -> np.ndarray:
    return np.array([[ram[DA.LMS + 48 * r + c] for c in range(48)] for r in range(4)], dtype=np.uint8)


# ----------------------------------------------------------------------------------------- NES analysis
class Pal:
    def __init__(self):
        self.nes_rgb, _, self.atari_rgb, self.a2n = load_palettes()

    def nes_idx(self, a: np.ndarray) -> np.ndarray:
        lut = np.array([self.a2n[k] for k in range(128)], dtype=np.int16)
        return lut[a >> 1]

    def rgb(self, nidx: np.ndarray) -> np.ndarray:
        return np.array(self.nes_rgb, dtype=np.uint8)[nidx]


def place(a: np.ndarray, phase: int, fill: int) -> np.ndarray:
    H = ((phase + a.shape[0] + 15) // 16) * 16
    out = np.full((H, 256), fill, dtype=a.dtype)
    out[phase:phase + a.shape[0]] = a
    return out


def tile(a: np.ndarray, ty: int, tx: int) -> np.ndarray:
    return a[8 * ty:8 * ty + 8, 8 * tx:8 * tx + 8]


POP = np.array([0, 1, 1, 2], dtype=np.uint8)


def pix_of(blk: np.ndarray, slots: list[int], ref: np.ndarray | None = None) -> np.ndarray:
    """8x8 NES colour indices -> slot indices.  A colour held by two slots (e.g. a needle colour in slots 2 and 3)
    takes, per pixel, the slot closest in bits to ref (the static tile), so an overlay changes one plane only."""
    pix = np.zeros((8, 8), dtype=np.uint8)
    for v in np.unique(blk).tolist():
        cands = [i for i, s in enumerate(slots) if s == v]
        if not cands:
            continue
        m = blk == v
        if len(cands) == 1 or ref is None:
            pix[m] = cands[0]
        else:
            cost = np.stack([POP[np.bitwise_xor(ref, c)] for c in cands])
            pix[m] = np.array(cands, dtype=np.uint8)[np.argmin(cost, axis=0)][m]
    return pix


def encode(blk: np.ndarray, slots: list[int], ref_blk: np.ndarray | None = None) -> bytes:
    """8x8 NES colour indices -> 16 B NES planar tile (plane 0 then plane 1); colours not in slots -> 0."""
    ref = pix_of(ref_blk, slots) if ref_blk is not None else None
    pix = pix_of(blk, slots, ref)
    return np.packbits(pix & 1, axis=1).tobytes() + np.packbits(pix >> 1, axis=1).tobytes()


def best_orders(placed: dict, base: np.ndarray, pals: list, area_pal: dict, dyn: dict, bd: int) -> list[list[int]]:
    """Slot order per palette that minimises the CHR planes the dynamic cells change (e.g. needle = plane 1 only)."""
    orders = []
    for pi, p in enumerate(pals):
        cells = [c for c in dyn if area_pal[(c[0] // 2, c[1] // 2)] == pi]
        fills = [-1] + sorted(p)
        cand = set()
        for extra in itertools.product(fills, repeat=3 - len(p)):
            cand |= set(itertools.permutations(sorted(p) + list(extra)))
        best = None
        for perm in sorted(cand):
            sl = [bd] + list(perm)
            cost = 0
            for c in cells:
                tb = tile(base, *c)
                b0 = encode(tb, sl)
                for k, a in placed.items():
                    if k[0] in dyn[c]:
                        b = encode(tile(a, *c), sl, tb)
                        cost += (b[:8] != b0[:8]) + (b[8:] != b0[8:])
            if best is None or cost < best[0]:
                best = (cost, list(perm))
        orders.append(best[1])
    return orders


def analyse(imgs: dict, base_key, bd: int, phase: int, black_is_backdrop: bool = True) -> dict:
    """imgs: key -> NES index image (32,256).  Palettes from the union of colours per 16x16 area over all states."""
    placed = {k: place(v, phase, bd) for k, v in imgs.items()}
    H = next(iter(placed.values())).shape[0]
    TH, AH = H // 8, H // 16
    used_trows = sorted({(phase + y) // 8 for y in range(ROWS)})
    area_sets = {}
    for ay in range(AH):
        for ax in range(16):
            s = set()
            for a in placed.values():
                s |= set(np.unique(a[16 * ay:16 * ay + 16, 16 * ax:16 * ax + 16]).tolist())
            if black_is_backdrop:
                s.discard(bd)
            area_sets[(ay, ax)] = frozenset(s)
    over = {k: sorted(v) for k, v in area_sets.items() if len(v) > 3}
    pals = pack_palettes([v if len(v) <= 3 else frozenset(sorted(v)[:3]) for v in area_sets.values()])
    area_pal = {k: next((i for i, p in enumerate(pals) if (v if len(v) <= 3 else frozenset(sorted(v)[:3])) <= p), 0)
                for k, v in area_sets.items()}
    # dynamic cells: tiles whose pixels differ between any state and the base
    base = placed[base_key]
    dyn: dict[tuple, set] = {}
    for k, a in placed.items():
        if k == base_key:
            continue
        d = np.nonzero(np.any((a != base).reshape(TH, 8, 32, 8), axis=(1, 3)))
        for ty, tx in zip(*d):
            dyn.setdefault((int(ty), int(tx)), set()).add(k[0])
    # CHR: static tiles (cells never dynamic) dedup + one dedicated slot per dynamic cell
    orders = best_orders(placed, base, pals, area_pal, dyn, bd)

    def slots_for(ty, tx):
        return [bd] + orders[area_pal[(ty // 2, tx // 2)]]
    static_tiles = {}
    for ty in used_trows:
        for tx in range(32):
            if (ty, tx) in dyn:
                continue
            static_tiles.setdefault(encode(tile(base, ty, tx), slots_for(ty, tx)), (ty, tx))
    # per dynamic cell: planes that ever change, unique contents (for an NT-swap approach)
    cell_info = {}
    for (ty, tx), groups in dyn.items():
        sl = slots_for(ty, tx)
        b0 = encode(tile(base, ty, tx), sl)
        planes, uniq = set(), {b0}
        for k, a in placed.items():
            if k[0] not in groups:
                continue
            b = encode(tile(a, ty, tx), sl, tile(base, ty, tx))
            uniq.add(b)
            if b[:8] != b0[:8]:
                planes.add(0)
            if b[8:] != b0[8:]:
                planes.add(1)
        cell_info[(ty, tx)] = {"groups": sorted(groups), "planes": sorted(planes), "unique": len(uniq)}
    return {"placed": placed, "placed_base": base, "pals": pals, "orders": orders, "area_pal": area_pal, "area_over": over, "dyn": dyn,
            "cells": cell_info, "static_tiles": static_tiles, "trows": used_trows, "TH": TH}


def vram_per_update(an: dict, placed_states: dict, group: str, transitions) -> dict:
    """Bytes a CHR-RAM rewrite needs for each transition (state a -> state b): changed tiles x changed planes."""
    res = []
    for ka, kb in transitions:
        a, b = placed_states[ka], placed_states[kb]
        tiles = 0
        byts = 0
        for (ty, tx), info in an["cells"].items():
            if group not in info["groups"]:
                continue
            ta, tb = tile(a, ty, tx), tile(b, ty, tx)
            if np.array_equal(ta, tb):
                continue
            sl = [an["bd"]] + an["orders"][an["area_pal"][(ty // 2, tx // 2)]]
            ref = tile(an["placed_base"], ty, tx)
            ea, eb = encode(ta, sl, ref), encode(tb, sl, ref)
            tiles += 1
            byts += 8 * ((ea[:8] != eb[:8]) + (ea[8:] != eb[8:]))
        res.append((tiles, byts))
    t = [r[0] for r in res]
    b = [r[1] for r in res]
    return {"transitions": len(res), "tiles_max": max(t), "tiles_mean": round(float(np.mean(t)), 2),
            "bytes_max": max(b), "bytes_mean": round(float(np.mean(b)), 1)}


# ----------------------------------------------------------------------------------------- pictures
def label(img: Image.Image, text: str) -> Image.Image:
    h = 14
    out = Image.new("RGB", (img.width, img.height + h), (40, 40, 40))
    out.paste(img, (0, h))
    ImageDraw.Draw(out).text((4, 1), text, fill=(255, 255, 255))
    return out


def stack(imgs: list[Image.Image]) -> Image.Image:
    w = max(i.width for i in imgs)
    out = Image.new("RGB", (w, sum(i.height + 4 for i in imgs)), (20, 20, 20))
    y = 0
    for i in imgs:
        out.paste(i, (0, y))
        y += i.height + 4
    return out


def atari_strip(rgb336: np.ndarray, sx: int, sy: int) -> Image.Image:
    return Image.fromarray(rgb336).resize((rgb336.shape[1] * sx, rgb336.shape[0] * sy), Image.NEAREST)


# ----------------------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", type=Path, default=REF)
    ap.add_argument("--runtime", action="store_true", help="emit + verify the main-ROM runtime data (rule B)")
    ap.add_argument("--check-shots", type=Path, help="NES dashboard screenshots vs the Atari render (smoke test)")
    args = ap.parse_args()
    stem = args.ref if args.ref.is_absolute() else ROOT / args.ref
    if args.runtime:
        return runtime_emit(stem)
    if args.check_shots:
        return check_shots(stem, args.check_shots)
    ram = (stem.parent / (stem.name + "_ram.bin")).read_bytes()
    shot = np.asarray(Image.open(stem.parent / (stem.name + ".png")).convert("RGB"))
    at = Atari(ram)
    pal = Pal()
    OUT_SHOTS.mkdir(parents=True, exist_ok=True)

    # render every state once (Atari side)
    states = []
    for grp, lab, r in at.states():
        cols, setm, under = DA.render_parts(r)
        states.append((grp, lab, r, cols, setm, under))
    print(f"{len(states)} Atari states rendered")
    dparts = d_partitions(ram, at.strip)
    report = {"generated_by": "tools/dash_g4.py", "ref": str(stem.relative_to(ROOT)).replace("\\", "/"),
              "states": Counter(s[0] for s in states), "rules": {}}
    report["d_fit_partitions"] = {
        "digits": dparts[DIGIT_CODES[0]], "odometer": dparts[ODO_CODES[0]],
        "codes_differing_from_C": sum(1 for c in range(128) if dparts[c] != RULES_FIXED["C_or34"])}

    # the full captured frame (needles etc. as captured) for the side-by-side pictures
    full_cols, full_set, full_under = DA.render_parts(ram)
    assert np.array_equal(DA.to_rgb(full_cols), DA.screenshot_rows(stem.parent / (stem.name + ".png"))), \
        "reference render does not match its screenshot"
    codes_ref = screen_codes(ram)
    pics = {"atari": DA.to_rgb(full_cols)}
    for rule in RULE_NAMES:
        pics[rule] = pal.rgb(pal.nes_idx(nes_from(full_under, full_set, codes_ref, rule, dparts)))

    sx_a, sx_n, sy = 3, 4, 4
    strips = [label(atari_strip(pics["atari"], sx_a, sy), "Atari (Altirra screenshot rows, 336 hi-res px x3)")]
    for rule in RULE_NAMES:
        strips.append(label(atari_strip(pics[rule], sx_n, sy), f"NES {rule} (256 px x4, NES colours)"))
    stack(strips).save(OUT_SHOTS / "g4_candidates.png")
    # zoom: centre (rpm box .. mph box), Atari hi-res x 120..250 <-> NES x 2+0.75*(120)..
    za0, za1 = 96, 296
    zn0, zn1 = MARGIN + (za0 * 3) // 4, MARGIN + (za1 * 3) // 4
    zs = [label(atari_strip(pics["atari"][:, za0:za1], 6, 8), f"Atari hi-res x {za0}-{za1} (x6)")]
    for rule in RULE_NAMES:
        zs.append(label(atari_strip(pics[rule][:, zn0:zn1], 8, 8), f"NES {rule} x {zn0}-{zn1} (x8)"))
    stack(zs).save(OUT_SHOTS / "g4_zoom_centre.png")
    zl0, zl1 = 0, 120
    zs = [label(atari_strip(pics["atari"][:, zl0:zl1], 6, 8), f"Atari hi-res x {zl0}-{zl1} (x6)")]
    for rule in RULE_NAMES:
        zs.append(label(atari_strip(pics[rule][:, MARGIN:MARGIN + 90], 8, 8), f"NES {rule} x 2-92 (x8)"))
    stack(zs).save(OUT_SHOTS / "g4_zoom_left.png")
    # glyph sheet: the 10 digits, the odometer strip digits and the label glyphs per rule, Atari 8 px vs NES 6 px
    # digits (charset $7000, rpm/timer/mph) + odometer strip digits ($7400) at the same physical scale:
    # Atari char cell 8 hi-res px x6 = 48, NES 6 px x8 = 48 (cells padded to 10 / 8 px)
    def glyph_sheet(glyphs: list[list[int]], parts: list) -> list[Image.Image]:
        out = []
        for rule in ["atari"] + RULE_NAMES:
            cw = 10 if rule == "atari" else 8
            line = np.zeros((10, len(glyphs) * cw), dtype=bool)
            for i, g in enumerate(glyphs):
                src = np.array([[(v >> (7 - b)) & 1 for b in range(8)] for v in g], dtype=bool)
                if rule == "atari":
                    line[1:9, cw * i + 1:cw * i + 9] = src
                else:
                    groups = parts[i] if rule == "D_fit" else RULES_FIXED[rule]
                    for k, gg in enumerate(groups):
                        line[1:9, cw * i + 1 + k] = src[:, gg].any(axis=1)
            sx = 6 if rule == "atari" else 8
            im = Image.fromarray(np.where(line, 200, 0).astype(np.uint8)).convert("RGB")
            out.append(label(im.resize((im.width * sx, im.height * 6), Image.NEAREST),
                             f"{rule}" + (" (8 hi-res px x6)" if rule == "atari" else " (6 NES px x8)")))
        return out
    dig = [glyph_rows(ram, c) for c in DIGIT_CODES]
    odo = [list(at.strip[8 * d:8 * d + 8]) for d in range(10)]
    rows_img = glyph_sheet(dig, [dparts[c] for c in DIGIT_CODES])
    rows_img += glyph_sheet(odo, [dparts[ODO_CODES[0]]] * 10)
    stack(rows_img).save(OUT_SHOTS / "g4_glyphs.png")

    # NES analysis per rule over all dynamic states
    for rule in RULE_NAMES:
        imgs = {}
        for grp, lab, r, cols, setm, under in states:
            imgs[(grp, json.dumps(lab))] = pal.nes_idx(nes_from(under, setm, screen_codes(r), rule, dparts))
        base_key = ("static", json.dumps("static"))
        bd = 0x0F
        rr = {}
        for phase in (0, 2):
            an = analyse(imgs, base_key, bd, phase)
            an["bd"] = bd
            P = an["placed"]
            groups = {}
            for (ty, tx), info in an["cells"].items():
                for g in info["groups"]:
                    groups.setdefault(g, []).append((ty, tx))
            dyn_cells = len(an["cells"])
            chr_total = len(an["static_tiles"]) + dyn_cells
            # needle transitions at 15 Hz (D21): +-1 and +-2 steps
            trans = {}
            for g, n in (("needle_rpm", 0x25), ("needle_mph", 0x2C)):
                for step in (1, 2):
                    tr = []
                    for p in range(n):
                        q = p + step if g == "needle_rpm" else (p + step) % n
                        if q < n:
                            tr.append(((g, json.dumps(p)), (g, json.dumps(q))))
                    trans[f"{g}_step{step}"] = vram_per_update(an, P, g, tr)
            for f, nd in (("rpm", 2), ("timer", 4), ("mph", 3)):
                tr = [((f, json.dumps([i, d])), (f, json.dumps([i, (d + 1) % 10]))) for i in range(nd) for d in range(10)]
                trans[f"digit_{f}_one_digit"] = vram_per_update(an, P, f, tr)
            tr = [(("odometer", json.dumps([k, d, ro])), ("odometer", json.dumps([k, d, (ro + 1) % 8])))
                  for k in range(4) for d in range(10) for ro in range(8)]
            trans["odometer_one_char_roll"] = vram_per_update(an, P, "odometer", tr)
            field_cells = {g: len(v) for g, v in groups.items()}
            field_planes = {g: sorted({p for c in v for p in an["cells"][c]["planes"]}) for g, v in groups.items()}
            field_unique = {g: sum(an["cells"][c]["unique"] for c in v) for g, v in groups.items()}
            an_nobd = analyse(imgs, base_key, bd, phase, black_is_backdrop=False)
            rr[f"phase{phase}"] = {
                "tile_rows": len(an["trows"]),
                "static_unique_tiles": len(an["static_tiles"]),
                "dynamic_cells": dyn_cells,
                "chr_tiles_total_chr_ram_rewrite": chr_total,
                "dynamic_cells_per_group": field_cells,
                "planes_changed_per_group": field_planes,
                "precomposed_tiles_per_group_nt_swap": field_unique,
                "palettes": [sorted(f"${c:02X}" for c in p) for p in an["pals"]],
                "palettes_needed": len(an["pals"]),
                "areas_over_3": {f"{k[0]},{k[1]}": [f"${c:02X}" for c in v] for k, v in an["area_over"].items()},
                "black_not_backdrop": {"palettes_needed": len(an_nobd["pals"]),
                                       "areas_over_3": len(an_nobd["area_over"])},
                "vram": trans,
            }
            if phase == 0:
                write_assets(rule, an, imgs, base_key, pal, states)
        report["rules"][rule] = rr
        p0 = rr["phase0"]
        print(f"{rule}: static {p0['static_unique_tiles']} + dynamic {p0['dynamic_cells']} = "
              f"{p0['chr_tiles_total_chr_ram_rewrite']} CHR, palettes {p0['palettes_needed']} {p0['palettes']}, "
              f"areas>3 {len(p0['areas_over_3'])}; phase2 {rr['phase2']['chr_tiles_total_chr_ram_rewrite']} CHR "
              f"{rr['phase2']['tile_rows']} rows")

    # pixel fidelity vs the Atari: set hi-res px lost / added, per rule (static frame)
    st = states[0]
    fid = {}
    tot = int(st[4].sum())
    for rule in RULE_NAMES:
        codes = screen_codes(st[2])
        lost = 0
        merged = 0
        for line in range(4):
            for n in range(NCH):
                code = int(codes[line, CH0 + n]) & 0x7F
                groups = dparts[code] if rule == "D_fit" else RULES_FIXED[rule]
                src = st[4][8 * line:8 * line + 8, 8 * n:8 * n + 8]
                kept = set(c for g in groups for c in g)
                lost += int(src[:, [c for c in range(8) if c not in kept]].sum())
                for g in set(tuple(g) for g in groups):
                    if len(g) > 1:
                        s = src[:, list(g)].sum(axis=1)
                        merged += int(((s > 0) & (s < len(g))).sum())
        fid[rule] = {"set_px_atari": tot, "set_px_dropped": lost, "mixed_groups_merged": merged}
    report["fidelity_static"] = fid
    for k, v in fid.items():
        print(f"  {k}: dropped {v['set_px_dropped']} of {v['set_px_atari']} set px, mixed merges {v['mixed_groups_merged']}")

    report["states"] = dict(report["states"])
    OUT_JSON.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(f"wrote {OUT_JSON.relative_to(ROOT)}, shots/dashboard/g4_*.png, assets/nes/dashboard/*/")
    return 0


def write_assets(rule: str, an: dict, imgs: dict, base_key, pal: Pal, states):
    """CHR (NES planar), nametable, attributes, palettes for the static frame (phase 0) + layout.json for the
    dynamic cells; decode self-check against the NES-legal image."""
    d = OUT_ASSETS / rule
    d.mkdir(parents=True, exist_ok=True)
    base = an["placed"][base_key]
    bd = an["bd"]
    TH = len(an["trows"])
    order, index = [], {}
    nt = np.zeros((TH, 32), dtype=np.uint8)
    dyn_slots = {}
    for ty in an["trows"]:
        for tx in range(32):
            sl = [bd] + an["orders"][an["area_pal"][(ty // 2, tx // 2)]]
            b = encode(tile(base, ty, tx), sl)
            if (ty, tx) in an["cells"]:
                index_new = len(order)
                order.append(b)
                dyn_slots[f"{ty},{tx}"] = {"tile": index_new, **an["cells"][(ty, tx)]}
                nt[ty, tx] = index_new
            else:
                if b not in index:
                    index[b] = len(order)
                    order.append(b)
                nt[ty, tx] = index[b]
    if len(order) > 256:
        raise SystemExit(f"{rule}: {len(order)} tiles")
    attr = []
    for by in range((TH + 3) // 4):
        for bx in range(8):
            v = 0
            for q, (dy, dx) in enumerate(((0, 0), (0, 1), (1, 0), (1, 1))):
                v |= min(an["area_pal"].get((2 * by + dy, 2 * bx + dx), 0), 3) << (2 * q)
            attr.append(v)
    pal_bytes = []
    for i in range(4):
        cols = [bd if c < 0 else c for c in an["orders"][i]] if i < len(an["pals"]) else []
        pal_bytes += [bd] + (cols + [bd] * 3)[:3]
    (d / "dash.chr").write_bytes(b"".join(order))
    (d / "dash_nt.bin").write_bytes(nt.tobytes())
    (d / "dash_attr.bin").write_bytes(bytes(attr))
    (d / "dash_pal.bin").write_bytes(bytes(pal_bytes))
    # self-check: decode as the PPU would and compare with the NES-legal picture (palette slots applied)
    dec = np.zeros((TH * 8, 256), dtype=np.int16)
    for ty in range(TH):
        for tx in range(32):
            b = order[nt[ty, tx]]
            a = attr[(ty // 4) * 8 + tx // 4]
            pi = (a >> (((ty >> 1) & 1) * 4 + ((tx >> 1) & 1) * 2)) & 3
            for y in range(8):
                for x in range(8):
                    v = ((b[y] >> (7 - x)) & 1) | (((b[8 + y] >> (7 - x)) & 1) << 1)
                    dec[8 * ty + y, 8 * tx + x] = pal_bytes[0] if v == 0 else pal_bytes[4 * pi + v]
    legal = base[:TH * 8].copy()
    ok = bool(np.array_equal(dec, legal))
    Image.fromarray(pal.rgb(dec.astype(np.int64)).astype(np.uint8)).resize((1024, TH * 32), Image.NEAREST).save(
        OUT_SHOTS / f"nes_{rule}_decoded.png")
    layout = {"generated_by": "tools/dash_g4.py", "rule": rule, "y_phase": 0, "tile_rows": TH,
              "tiles": len(order), "backdrop": f"${bd:02X}",
              "palettes": [f"${v:02X}" for v in pal_bytes], "palettes_needed": len(an["pals"]),
              "decode_matches_nes_image": ok, "decode_px_differ": int((dec != legal).sum()),
              "note": "static frame: no needles, fuel bar, radar light or low-fuel chars; rpm box shown; "
                      "digits as in the reference dump. dynamic cells have their own CHR slot (CHR-RAM rewrite).",
              "dynamic_cells": dyn_slots}
    (d / "layout.json").write_text(json.dumps(layout, indent=1), encoding="utf-8")
    if not ok:
        print(f"  WARNING {rule}: decoded CHR/NT/attr differs from the NES image "
              f"({int((dec != legal).sum())} px; areas over 3 colours?)")


# ----------------------------------------------------------------------------------------- main-ROM runtime (rule B)
RT_RULE = "B_keep34"
RT_JSON = OUT_ASSETS / RT_RULE / "runtime.json"
DASH_LINE0 = 179            # NES line of dashboard row 0 (D25: the Atari's beam 185 -> NES 178, moved down one line)
BD = 0x0F
DIGIT_FIELDS = [("rpm", 2), ("timer", 4), ("mph", 3)]
TAB_VARS = {"rpm": 0x25, "mph": 0x2C, "blink": 2, "lowfuel": 2}   # needle positions (rpm drawn clamped to $24)
# unit priority = runtime order (needles first: a needle is always drawn whole in one queue build)
GROUP_ORDER = ["rpm", "mph", "blink", "rpm_d", "mph_d", "odo", "timer_d", "lowfuel"]


def x_hpos(h: int) -> int:
    """D15: NES x of colour clock h (= X_ATARI_TO_NES in src/config.h)."""
    return (((h - 0x2C) * 3) >> 1) + 2


class RT:
    """Atari RAM for a set of NES dashboard values, rendered and encoded as the rule-B NES dashboard."""

    def __init__(self, stem: Path):
        ram = (stem.parent / (stem.name + "_ram.bin")).read_bytes()
        self.at = Atari(ram)
        self.pal = Pal()
        self.dparts = d_partitions(ram, self.at.strip)
        self.static = self.at.static_ram()

    def ram(self, v: dict, sprites: bool = False) -> bytearray:
        """v: rpm/mph needle position, rpm0-1/timer0-3/mph0-2 digits, odo0-3 strip offsets (or odo_rows<k>: 8 glyph
        rows), blink (rpm box shown), lowfuel, fuel, radar.  Missing keys keep the static frame."""
        at, r = self.at, bytearray(self.static)
        if v.get("rpm") is not None:
            at.set_needle(r, "rpm", v["rpm"])
        if v.get("mph") is not None:
            at.set_needle(r, "mph", v["mph"])
        for field, n in DIGIT_FIELDS:
            for i in range(n):
                k = f"{field}{i}"
                if k in v:
                    row, col = FIELDS[field][i]
                    r[DA.LMS + 48 * row + col] = DIGIT_CODES[v[k]]
        for k in range(4):
            rows = v.get(f"odo_rows{k}")
            if rows is None and f"odo{k}" in v:
                rows = at.strip[v[f"odo{k}"]:v[f"odo{k}"] + 8]
            if rows is not None:
                for y in range(8):
                    r[DA.CHSET + ODO_CODES[k] * 8 + y] = rows[y]
        if "blink" in v:
            r[0x8F0F + 1] = 0x40 if v["blink"] else 0x00
        if v.get("lowfuel"):
            r[DA.LMS + 48 * 2 + 4], r[DA.LMS + 48 * 2 + 5] = 0x3A, 0x3B
        if sprites:
            r[0x23] = v.get("fuel", r[0x23])
            r[0x8F14 + 1] = 0xC2 if v.get("radar") else 0x00
        else:
            for b in range(DA.BEAM0, DA.BEAM0 + ROWS):
                r[0x0B00 + b] &= ~0x0C                 # fuel bar (M1) off: it is a sprite on the NES
            r[0x8F14 + 1] = 0x00                       # radar light (M0) off: sprite
        return r

    def img(self, r) -> np.ndarray:
        cols, setm, under = DA.render_parts(bytes(r))
        return self.pal.nes_idx(nes_from(under, setm, screen_codes(r), RT_RULE, self.dparts))


def runtime_emit(stem: Path) -> int:
    rt = RT(stem)
    at = rt.at
    # the same analysis as the G4 assets (palettes, slot orders, dynamic cells)
    imgs = {(g, json.dumps(lab)): rt.img(r) for g, lab, r in at.states()}
    base_key = ("static", json.dumps("static"))
    an = analyse(imgs, base_key, BD, 0)
    base = an["placed"][base_key]
    asset = OUT_ASSETS / RT_RULE
    dchr = (asset / "dash.chr").read_bytes()
    dnt = (asset / "dash_nt.bin").read_bytes()
    lay = json.loads((asset / "layout.json").read_text(encoding="utf-8"))

    def slots(ty, tx):
        return [BD] + an["orders"][an["area_pal"][(ty // 2, tx // 2)]]

    def enc(img, ty, tx) -> bytes:
        return encode(tile(img, ty, tx), slots(ty, tx), tile(base, ty, tx))

    # assets consistent with this analysis (static frame, phase 0)
    for ty in range(4):
        for tx in range(32):
            k = dnt[ty * 32 + tx]
            if dchr[16 * k:16 * k + 16] != encode(tile(base, ty, tx), slots(ty, tx)):
                raise SystemExit(f"assets/nes/dashboard/{RT_RULE} differ from the analysis at cell {ty},{tx}: rerun dash_g4.py")
    cells = {(ty, tx): info for (ty, tx), info in an["cells"].items()}
    tile_of = {(ty, tx): dnt[ty * 32 + tx] for ty in range(4) for tx in range(32)}

    # sprite-free static frame (fuel bar M1 and radar light M0 become sprites)
    img_ns = rt.img(rt.ram({}))
    chr_rt = bytearray(dchr)
    sprite_cells = []
    for (ty, tx) in cells:
        e = enc(img_ns, ty, tx)
        if e != encode(tile(base, ty, tx), slots(ty, tx)):
            if not set(cells[(ty, tx)]["groups"]) <= {"fuel_bar", "radar"}:
                raise SystemExit(f"cell {ty},{tx}: sprite removal changes a non-sprite cell")
        if set(cells[(ty, tx)]["groups"]) <= {"fuel_bar", "radar"}:
            sprite_cells.append((ty, tx))
            k = tile_of[(ty, tx)]
            chr_rt[16 * k:16 * k + 16] = e
        elif {"fuel_bar", "radar"} & set(cells[(ty, tx)]["groups"]):
            raise SystemExit(f"cell {ty},{tx} mixes a sprite element with BG elements")

    # renders per variable value (sprites off)
    var_img: dict[str, dict[int, np.ndarray]] = {}
    for var, n in TAB_VARS.items():
        var_img[var] = {x: rt.img(rt.ram({var: x})) for x in range(n)}
    digit_vars = [f"{f}{i}" for f, n in DIGIT_FIELDS for i in range(n)]
    for var in digit_vars:
        var_img[var] = {d: rt.img(rt.ram({var: d})) for d in range(10)}
    strip = list(at.strip)
    svals = sorted(set(strip))
    odo_zero = rt.img(rt.ram({f"odo_rows{k}": [0] * 8 for k in range(4)}))
    odo_g = {k: {v: rt.img(rt.ram({f"odo_rows{k}": [v] * 8})) for v in svals} for k in range(4)}
    odo_z1 = {k: rt.img(rt.ram({f"odo_rows{k}": [0] * 8})) for k in range(4)}
    print(f"runtime: rendered {sum(len(v) for v in var_img.values()) + 1 + 4 * (len(svals) + 1)} states")

    units = []
    plane = lambda b, p: list(b[8 * p:8 * p + 8])                      # noqa: E731
    xorb = lambda a, b: [x ^ y for x, y in zip(a, b)]                   # noqa: E731
    for (ty, tx) in sorted(cells):
        if (ty, tx) in sprite_cells:
            continue
        b0 = enc(img_ns, ty, tx)
        for p in (0, 1):
            aff = []
            for var, d in var_img.items():
                if any(plane(enc(im, ty, tx), p) != plane(b0, p) for im in d.values()):
                    aff.append(var)
            odo_f = {}
            for k in range(4):
                z = plane(enc(odo_z1[k], ty, tx), p)
                f = {}
                for v in svals:
                    fy = xorb(plane(enc(odo_g[k][v], ty, tx), p), z)
                    if len(set(fy)) != 1:
                        raise SystemExit(f"odometer char {k} in cell {ty},{tx} plane {p}: row-dependent mapping")
                    f[v] = fy[0]
                if any(f.values()):
                    odo_f[k] = f
                    aff.append(f"odo{k}")
            if not aff:
                continue
            u = {"cell": [ty, tx], "tile": tile_of[(ty, tx)], "plane": p}
            tabs = [a for a in aff if a in TAB_VARS]
            if tabs:
                if len(aff) != 1:
                    raise SystemExit(f"cell {ty},{tx} plane {p}: {aff} (a TAB variable must be alone)")
                var = tabs[0]
                rows, ids = [], []
                for x in range(TAB_VARS[var]):
                    rr = plane(enc(var_img[var][x], ty, tx), p)
                    if rr not in rows:
                        rows.append(rr)
                    ids.append(rows.index(rr))
                u.update(kind="tab", var=var, group=var, rows=rows, ids=ids)
            elif all(a.startswith("odo") for a in aff):
                if len(aff) > 2:
                    raise SystemExit(f"cell {ty},{tx}: more than 2 odometer chars")
                u.update(kind="xor", group="odo", vars=aff, base=plane(enc(odo_zero, ty, tx), p),
                         tables=[[odo_f[int(a[3:])][strip[i]] for i in range(len(strip))] for a in aff])
            elif all(a in digit_vars for a in aff):
                if len(aff) > 2:
                    raise SystemExit(f"cell {ty},{tx}: more than 2 digit chars")
                tabs_ = []
                for a in aff:
                    t = []
                    for d in range(10):
                        t += xorb(plane(enc(var_img[a][d], ty, tx), p), plane(b0, p))
                    tabs_.append(t)
                grp = {"rpm": "rpm_d", "tim": "timer_d", "mph": "mph_d"}[aff[0][:3]]
                u.update(kind="xor", group=grp, vars=aff, base=plane(b0, p), tables=tabs_)
            else:
                raise SystemExit(f"cell {ty},{tx} plane {p}: mixed variables {aff}")
            units.append(u)
    units.sort(key=lambda u: (GROUP_ORDER.index(u["group"]), u["cell"], u["plane"]))

    def unit_out(u, v) -> list[int]:
        if u["kind"] == "tab":
            return u["rows"][u["ids"][v[u["var"]]]]
        out = list(u["base"])
        for a, t in zip(u["vars"], u["tables"]):
            off = v[a] if a.startswith("odo") else 8 * v[a]
            out = xorb(out, t[off:off + 8])
        return out

    # ---- verification: random combinations of every variable at once (sprites off), every dynamic cell + plane
    rng = np.random.default_rng(1985)
    bad, ncmp = [], 0
    combos = []
    for n in range(40):
        v = {"rpm": int(rng.integers(0x25)), "mph": int(rng.integers(0x2C)), "blink": int(rng.integers(2)),
             "lowfuel": int(rng.integers(2))}
        for a in digit_vars:
            v[a] = int(rng.integers(10))
        for k in range(4):
            v[f"odo{k}"] = int(rng.integers(80))
        combos.append(v)
    combos.append({"rpm": 0, "mph": 0, "blink": 1, "lowfuel": 0, **{a: 0 for a in digit_vars}, **{f"odo{k}": 0 for k in range(4)}})
    for v in combos:
        im = rt.img(rt.ram(v))
        for (ty, tx) in cells:
            if (ty, tx) in sprite_cells:
                continue
            e = enc(im, ty, tx)
            got = {p: plane(enc(img_ns, ty, tx), p) for p in (0, 1)}
            for u in units:
                if tuple(u["cell"]) == (ty, tx):
                    got[u["plane"]] = unit_out(u, v)
            for p in (0, 1):
                ncmp += 1
                if got[p] != plane(e, p):
                    bad.append({"cell": [ty, tx], "plane": p, "v": v})
    if bad:
        print(json.dumps(bad[:5]))
        raise SystemExit(f"runtime units differ from the Atari render: {len(bad)} of {ncmp} cell planes")

    # ---- sprites: fuel bar (M1) and radar light (M0), from the render difference against the sprite-free frame
    def sprite_of(diffs: list[tuple[np.ndarray, int]], colmap: dict, ref: np.ndarray) -> dict:
        """diffs: (NES image with the object, x0 of the object) vs ref without it; one tile shape, colours via colmap."""
        shape = None
        for im, x0 in diffs:
            d = im != ref
            ys, xs = np.nonzero(d)
            cs = {int(c) for c in im[d]}
            if not cs <= set(colmap):
                raise SystemExit(f"sprite colours {sorted(cs)} not in {colmap}")
            pix = {(int(y), int(x) - x0): colmap[int(im[y, x])] for y, x in zip(ys, xs)}
            if min(x for _, x in pix) < 0 or max(x for _, x in pix) > 7:
                raise SystemExit("sprite wider than 8 px")
            if shape is None:
                shape = pix
            for (y, x), c in pix.items():
                if shape.get((y, x), c) != c:
                    raise SystemExit("sprite colour differs between positions")
            shape.update(pix)
        # every shape pixel shows its colour at every position (static pixels already of that colour)
        inv = {c: n for n, c in colmap.items()}
        for im, x0 in diffs:
            for (y, x), c in shape.items():
                if int(im[y, x0 + x]) != inv[c]:
                    raise SystemExit("sprite shape pixel not shown by the Atari at one position")
        y0 = min(y for y, _ in shape)
        if max(y for y, _ in shape) - y0 > 15:
            raise SystemExit("sprite taller than 16 lines")
        t = np.zeros((16, 8), dtype=np.uint8)
        for (y, x), c in shape.items():
            t[y - y0, x] = c
        tb = b""
        for half in (0, 1):
            blk = t[8 * half:8 * half + 8]
            tb += np.packbits(blk & 1, axis=1).tobytes() + np.packbits(blk >> 1, axis=1).tobytes()
        return {"row0": y0, "line0": DASH_LINE0 + y0, "tiles": list(tb), "pixels": len(shape)}

    spal = [0x28, 0x35, 0x26]
    fuel = []
    for f in range(0x2B):
        im = rt.img(rt.ram({"fuel": f}, sprites=True))
        fuel.append((im, x_hpos((f >> 1) + 0x34)))
    fs = sprite_of(fuel, {0x28: 1}, img_ns)
    imr0 = rt.img(rt.ram({"fuel": 0x2A}, sprites=True))
    imr = rt.img(rt.ram({"fuel": 0x2A, "radar": 1}, sprites=True))
    xr = x_hpos(0xC2)
    rs = sprite_of([(imr, xr)], {0x28: 1, 0x35: 2, 0x26: 3}, imr0)
    sprites = {"palette": [f"${c:02X}" for c in spal],
               "fuel": {**fs, "x": "X_ATARI_TO_NES(fuel/2 + $34)", "fuel_max": 0x2A},
               "radar": {**rs, "x": xr, "hpos": "$C2"}}

    nunits = len(units)
    rep = {"generated_by": "tools/dash_g4.py --runtime", "rule": RT_RULE, "dash_line0": DASH_LINE0,
           "static_chr": chr_rt.hex(), "nt": list(dnt), "attr": list((asset / "dash_attr.bin").read_bytes()),
           "palettes": lay["palettes"], "sprite_cells": [list(c) for c in sprite_cells],
           "digit_codes": DIGIT_CODES, "units": units, "sprites": sprites,
           "check": {"combos": len(combos), "cell_planes_compared": ncmp, "differ": 0,
                     "fuel_positions": len(fuel), "radar": 1},
           "counts": {"units": nunits, "tab": sum(u["kind"] == "tab" for u in units),
                      "xor": sum(u["kind"] == "xor" for u in units),
                      "tab_rows": sum(len(u["rows"]) for u in units if u["kind"] == "tab"),
                      "xor_table_bytes": sum(len(t) for u in units if u["kind"] == "xor" for t in u["tables"])}}
    RT_JSON.write_text(json.dumps(rep, indent=0) + "\n", encoding="utf-8")
    print(f"runtime: {nunits} units {rep['counts']}, sprite cells {sprite_cells}; {len(combos)} combos x every "
          f"dynamic cell plane ({ncmp}) = Atari render; fuel bar sprite rows {fs['row0']}+ ({fs['pixels']} px), "
          f"radar sprite x {xr} rows {rs['row0']}+ -> {RT_JSON.relative_to(ROOT)}")
    return 0


def expected_rgb(rt: RT, v: dict) -> np.ndarray:
    """What the NES dashboard must show for display values v: the rule-B encoding of the Atari render without the
    fuel bar / radar light, as the PPU decodes it with the static palettes, plus the two objects' pixels in their
    Atari colours (independent of the runtime tables)."""
    asset = OUT_ASSETS / RT_RULE
    pal_bytes = [int(s[1:], 16) for s in json.loads((asset / "layout.json").read_text(encoding="utf-8"))["palettes"]]
    attr = (asset / "dash_attr.bin").read_bytes()
    off = rt.img(rt.ram(v))
    on = rt.img(rt.ram(v, sprites=True))
    out = np.zeros((ROWS, 256), dtype=np.int64)
    for ty in range(4):
        for tx in range(32):
            a = attr[(ty // 4) * 8 + tx // 4]
            pi = (a >> (((ty >> 1) & 1) * 4 + ((tx >> 1) & 1) * 2)) & 3
            sl = pal_bytes[4 * pi:4 * pi + 4]
            sl[0] = BD
            blk = tile(off, ty, tx)
            dec = np.full((8, 8), BD, dtype=np.int64)
            for c in sl[1:]:
                dec[blk == c] = c
            out[8 * ty:8 * ty + 8, 8 * tx:8 * tx + 8] = dec
    d = on != off
    out[d] = on[d]
    return rt.pal.rgb(out)


MSG_LINE0, MSG_X0 = 30, 32        # message line on NES lines 30-37, x 32-223 (dash_msg.py, layout L1)


def check_shots(stem: Path, states_path: Path, expected=None) -> int:
    """tests/nes_smoke.mjs captures: dashboard rows vs the Atari render of the NES values; the message line vs the
    message tiles of the line shown (text = any non-sky pixel); lines 0-62 outside the message = sky except the
    sprite-0 hit pixel (line 59).  expected(rt, v) -> (32, 256, 3) RGB replaces the rule-B dashboard reference
    (D26: tools/dash_relayout.py --check-shots)."""
    import spike_a_layout as SL                 # emphasis_rgb (D30 night emphasis, measured Mesen table)
    rt = RT(stem)
    expected_rgb_ = expected or expected_rgb
    states = json.loads(states_path.read_text(encoding="utf-8"))
    mchr = (OUT_ASSETS / "msg" / "msg.chr").read_bytes()
    mnt = (OUT_ASSETS / "msg" / "msg_nt.bin").read_bytes()
    res, msg_bad, sky_bad, msg_n = [], [], [], 0
    for st in states:
        v = st["dash"]
        exp = expected_rgb_(rt, v)
        im = np.asarray(Image.open(st["shot"]).convert("RGB")).astype(np.int16)
        shot = im[DASH_LINE0:DASH_LINE0 + ROWS]
        d = np.any(shot != exp.astype(np.int16), axis=2)
        res.append({"shot": st["shot"], "px": int(d.sum()),
                    "rows": sorted({int(y) for y in np.nonzero(d)[0]})[:8]})
        # lines 0-62 at night: PPUMASK emphasis $E0 (D30; "emph" = the model's bits, checked by nes_smoke.mjs)
        sky = np.array(SL.emphasis_rgb(rt.pal.nes_rgb, st.get("emph", 0))[st["sky"]], dtype=np.int16)
        nonsky = np.any(im[0:63] != sky, axis=2)
        hit = st["hit"]
        want = np.zeros((63, 256), dtype=bool)
        want[hit["line"], hit["screen_x"]] = nonsky[hit["line"], hit["screen_x"]]   # hit pixel: ground colour (may equal the sky)
        m = st["msg"]
        if m["next"] >= 48 and m["cur"] == m["want"] and st["msgcol"] != st["sky"]:
            msg_n += 1
            for y in range(8):
                for s in range(24):
                    b = mchr[16 * mnt[24 * m["cur"] + s] + y]
                    for x in range(8):
                        want[MSG_LINE0 + y, MSG_X0 + 8 * s + x] = bool((b >> (7 - x)) & 1)
            dm = nonsky[MSG_LINE0:MSG_LINE0 + 8] != want[MSG_LINE0:MSG_LINE0 + 8]
            if dm.any():
                msg_bad.append({"shot": st["shot"], "line": m["cur"], "px": int(dm.sum())})
        else:
            want[MSG_LINE0:MSG_LINE0 + 8] = nonsky[MSG_LINE0:MSG_LINE0 + 8]   # being rewritten: not judged
        rest = nonsky != want
        rest[MSG_LINE0:MSG_LINE0 + 8] = False
        if rest.any():
            ys = sorted({int(y) for y in np.nonzero(rest)[0]})
            sky_bad.append({"shot": st["shot"], "lines": ys[:8], "px": int(rest.sum())})
    bad = [r for r in res if r["px"]]
    print(json.dumps({"states": len(res), "bad": len(bad), "results": bad[:6], "msg_checked": msg_n,
                      "msg_bad": len(msg_bad), "msg_examples": msg_bad[:4], "sky_bad": len(sky_bad),
                      "sky_examples": sky_bad[:4]}, indent=1))
    return 1 if bad or msg_bad or sky_bad else 0


if __name__ == "__main__":
    sys.exit(main())
