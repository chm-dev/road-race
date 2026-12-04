#!/usr/bin/env python3
"""Dashboard "M1 with re-layout" mockups (user choice 2026-12-04, docs/DASHBOARD_SQUARE.md).

MOCKUPS ONLY: nothing here feeds src/.  Builds on tools/dash_square.py (imported, unchanged).

M1 = 1 Atari hi-res px = 1 NES px, 1 colour clock = 2 NES px.  The rpm oval, the centre block (timer / miles /
odometer) and the mph oval are the M1 art unchanged (Atari hi-res x 64-277, 214 px, chars on the NES tile grid).
User changes: no "fuel" / "radar" labels; the fuel gauge vertical; the radar keeps its ring + light only.

Vertical gauge: the Atari gauge (chars, hi-res x 19-58, rows 5-12) + the M1 marker (missile 1, 2 clocks x rows 5-14,
x = fuel/2 + $34) span 46 hi-res px = 23 colour clocks.  A pixel-exact 90 degree turn at M1 scale is 46 lines: it
does not fit the 32 dashboard lines.  Used here ("R2"): rotate 90 degrees counter-clockwise (full = top) with
1 colour clock -> 1 NES line (the marker moves 1 line per 2 fuel units, as it moves 1 clock on the Atari) and
1 Atari line -> 1 NES px; the 2 hi-res px of a clock ORed (as M2).  23 lines x 10 px (cups 8 px + marker 2 px
overhang).  The low-fuel glyphs ($3A/$3B: pump + "!", 10 x 8 px) stay upright at M1 scale.

Variants (all fine X 0, core chars tile-aligned, nothing in the outer 8 px):
  A  fuel left (gauge + glyph under it), core x 24-237, radar ring in the top-right corner beside the mph oval
  B  core x 8-221, right column: radar ring on top, gauge under it, glyph beside the gauge's empty end
  C  fuel left, mph oval moved +8 px (one tile), radar ring between the centre block and the mph oval (top rows)

Outputs: shots/dashboard/square/relayout/*.png, shots/dashboard/square/relayout/dash_relayout.json.
Usage:  python -I tools/dash_relayout.py      (~1-2 min)

MAIN ROM (D26, user 2026-12-04): the user's own layout, manual_relayout.png / manual_relayout_low_fuel.png in
shots/dashboard/square/relayout/ (an edit of variant A).  Core as A (x 24-239); radar ring alone at x 240-251, lines
190-197 (light inside, as the Atari's M0 in its ring, behind BG); vertical gauge redrawn by the user (two 8-px bars
+ 5 ticks, x 11-18, lines 183-203); the marker 12 px x 3 lines in front of BG, 1 line per 2 fuel units (Atari rule),
top line 203 - fuel/2; yellow, RED (NES $06) for fuel <= 10 (bottom 1/4 of the $2A tank); low-fuel glyph dropped.
  python -I tools/dash_relayout.py --runtime           # assets/nes/dashboard/M1_user/ (CHR, NT, attr, palettes,
                                                       #   runtime.json units + sprites), every dynamic cell checked
  python -I tools/dash_relayout.py --check-target      # composed static vs the user's two images (lines 179-210)
  python -I tools/dash_relayout.py --check-shots tests/data/nes_stage4_dash.json   # Mesen screenshots (smoke test)
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dash_atari as DA  # noqa: E402
import dash_g4 as G  # noqa: E402
import dash_square as S  # noqa: E402

OUT = ROOT / "shots" / "dashboard" / "square" / "relayout"
ROWS = DA.ROWS
CORE_X0, CORE_X1 = 64, 280          # Atari hi-res: rpm oval chars 11-21, centre 22-26, mph 27-37 (8 * (col - 3))
MPH_X0 = 192
# source boxes in the Atari (32, 336) render
GAUGE_ROWS, GAUGE_X = (5, 15), (16, 62)   # gauge chars rows 5-12 + marker rows 5-14; marker x 16 (fuel 0) .. 61 (42)
GLYPH_ROWS, GLYPH_X = (16, 24), (11, 21)  # low-fuel chars $3A/$3B (pump + "!") at row 2 cols 4-5
RING_ROWS, RING_X = (8, 16), (297, 309)   # radar ring chars (row 1 cols 40-41)
LIGHT_REL = (1, 7, 3, 11)                 # M0 (double width, 8 hi-res px x 6 lines) inside the ring box: rows, cols
GL = 23                                   # gauge length in lines (23 clocks)
COL_MARKER, COL_LIGHT = 0x1C, 0x4C
OVERSCAN = 8

VARIANTS = {
    "A": {"core_x0": 24, "mph_shift": 0, "gauge": (8, 0), "glyph": (8, 24), "ring": (236, 0),
          "text": "fuel left, radar ring top-right beside the mph oval"},
    "B": {"core_x0": 8, "mph_shift": 0, "gauge": (224, 9), "glyph": (236, 24), "ring": (224, 0),
          "text": "core left, radar ring over the gauge on the right, glyph beside the gauge's empty end"},
    "C": {"core_x0": 24, "mph_shift": 8, "gauge": (8, 0), "glyph": (8, 24), "ring": (154, 0),
          "text": "fuel left, mph oval +8 px, radar ring between the centre block and the mph oval"},
}


# ----------------------------------------------------------------------------------------- art
def gauge_r2(cols: np.ndarray) -> np.ndarray:
    """(23, 10): gauge rotated CCW, 1 clock -> 1 line (full = top), 1 Atari line -> 1 px, hi-res pairs ORed."""
    src = cols[GAUGE_ROWS[0]:GAUGE_ROWS[1], GAUGE_X[0]:GAUGE_X[1]]
    g = np.maximum(src[:, 0::2], src[:, 1::2])
    return np.rot90(g, 1).copy()


def gauge_r1(cols: np.ndarray) -> np.ndarray:
    """(46, 10): pixel-exact rotation at M1 scale (reference only, does not fit 32 lines)."""
    return np.rot90(cols[GAUGE_ROWS[0]:GAUGE_ROWS[1], GAUGE_X[0]:GAUGE_X[1]], 1).copy()


def marker_lines(fuel: int, scale: int) -> tuple[int, int]:
    """Lines (first, last) of the marker in the rotated gauge (scale 1 = R2, 2 = R1)."""
    k0 = fuel // 2                                  # clock offset from hi-res x 16
    n = GL * scale
    return n - (k0 + 2) * scale, n - 1 - k0 * scale


def paste(dst: np.ndarray, src: np.ndarray, x: int, y: int):
    d = dst[y:y + src.shape[0], x:x + src.shape[1]]
    np.copyto(d, src[:d.shape[0], :d.shape[1]], where=src[:d.shape[0], :d.shape[1]] != 0)


def compose(cols: np.ndarray, v: dict) -> np.ndarray:
    """Atari render (32, 336) without M0/M1 -> (32, 256) Atari colour bytes for variant v (BG only)."""
    out = np.zeros((ROWS, 256), dtype=np.uint8)
    x0 = v["core_x0"]
    paste(out, cols[:, CORE_X0:MPH_X0], x0, 0)
    paste(out, cols[:, MPH_X0:CORE_X1], x0 + MPH_X0 - CORE_X0 + v["mph_shift"], 0)
    paste(out, gauge_r2(cols)[:, :8], *v["gauge"])          # BG = cups/ticks (px 0-7); px 8-9 is marker only
    paste(out, cols[GLYPH_ROWS[0]:GLYPH_ROWS[1], GLYPH_X[0]:GLYPH_X[1]], *v["glyph"])
    paste(out, cols[RING_ROWS[0]:RING_ROWS[1], RING_X[0]:RING_X[1]], *v["ring"])
    return out


def sprites(bg: np.ndarray, v: dict, fuel: int | None, radar: bool, fill: bool = False) -> np.ndarray:
    """Overlay the marker (or fill) and the radar light as sprites behind BG (BG art stays visible)."""
    out = bg.copy()
    spr = np.zeros_like(bg)
    if fuel is not None:
        gx, gy = v["gauge"]
        a, b = marker_lines(fuel, 1)
        if fill:
            b = GL - 1
        spr[gy + a:gy + b + 1, gx:gx + 10] = COL_MARKER
    if radar:
        rx, ry = v["ring"]
        r0, r1, c0, c1 = LIGHT_REL
        spr[ry + r0:ry + r1, rx + c0:rx + c1] = COL_LIGHT
    np.copyto(out, spr, where=(bg == 0) & (spr != 0))
    return out


def sprite_lines(v: dict, fill: bool) -> dict:
    """8x16 sprites: marker 10 px wide = 2 sprites side by side (2 lines tall); fill 2 x 2; light 1."""
    per = np.zeros(ROWS, dtype=int)
    gx, gy = v["gauge"]
    if fill:
        per[gy:gy + GL] += 2
        n_fuel = 4
    else:
        per[gy:gy + GL] += 2                         # the marker can be on any gauge line
        n_fuel = 2
    rx, ry = v["ring"]
    per[ry + LIGHT_REL[0]:ry + LIGHT_REL[1]] += 1
    return {"fuel_sprites": n_fuel, "radar_sprites": 1, "max_per_line": int(per.max()),
            "lines_with_max": int((per == per.max()).sum())}


def overscan_px(bg_union: np.ndarray, v: dict) -> int:
    m = bg_union.copy()
    gx, gy = v["gauge"]
    m[gy:gy + GL, gx:gx + 10] = True
    return int(m[:, :OVERSCAN].sum() + m[:, 256 - OVERSCAN:].sum())


# ----------------------------------------------------------------------------------------- pictures
def rgbify(pal, a: np.ndarray) -> np.ndarray:
    return pal.rgb(pal.nes_idx(a)).astype(np.uint8)


def overscan_marks(rgb: np.ndarray) -> np.ndarray:
    """Add a 2-px ruler under a 256-px strip: grey = safe, red = the outer 8 px."""
    rule = np.full((2, rgb.shape[1], 3), 90, np.uint8)
    rule[:, :OVERSCAN] = (200, 50, 50)
    rule[:, 256 - OVERSCAN:256] = (200, 50, 50)
    return np.concatenate([rgb, rule], axis=0)


def gauge_sheet(rt: G.RT, pal) -> Image.Image:
    """Atari gauge (hi-res), the pixel-exact 90-degree turn (46 lines) and R2 (23 lines) at fuel 0 / 21 / 42."""
    blocks = []
    for f in (0, 21, 42):
        r = rt.ram({"fuel": f, "lowfuel": f < 8}, sprites=True)
        cols, _, _ = DA.render_parts(bytes(r))
        at = cols[0:24, 8:64]
        r0 = rt.ram({"lowfuel": 0})
        c0, _, _ = DA.render_parts(bytes(r0))
        r1 = gauge_r1(c0)
        r1m = r1.copy()
        a, b = marker_lines(f, 2)
        r1m[a:b + 1][r1m[a:b + 1] == 0] = COL_MARKER
        r2 = gauge_r2(c0)
        r2m = r2.copy()
        a, b = marker_lines(f, 1)
        r2m[a:b + 1][r2m[a:b + 1] == 0] = COL_MARKER
        cell = np.full((50, 120, 3), 30, np.uint8)
        cell[0:24, 0:56] = rgbify(pal, at)
        cell[0:46, 62:72] = rgbify(pal, r1m)
        cell[32, 58:76] = (220, 40, 40)                   # 32-line limit
        cell[0:23, 84:94] = rgbify(pal, r2m)
        blocks.append(label(S.zoom(cell, 4, 4), f"fuel {f}: Atari gauge (hi-res) | exact 90deg turn, 46 lines (red = 32-line limit) | R2, 23 lines"))
    return S.stack(blocks)


def label(img: Image.Image, text: str) -> Image.Image:
    return S.label(img, text)


# ----------------------------------------------------------------------------------------- main
def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rt = G.RT(S.REF)
    pal = rt.pal
    states_nes = json.loads(S.NES_STATES.read_text(encoding="utf-8"))
    vals = next(s for s in states_nes if s["shot"].endswith(S.FRAME_SHOT))["dash"]
    shot = np.asarray(Image.open(ROOT / "shots" / "stage4" / S.FRAME_SHOT).convert("RGB"))
    blk = np.array(pal.nes_rgb[S.BD], dtype=np.uint8)
    union = S.union_mask(rt)
    geo = S.Geo(union)

    def atari_cols(extra: dict, spr: bool) -> np.ndarray:
        return DA.render_parts(bytes(rt.ram({**vals, **extra}, sprites=spr)))[0]

    base_cols = atari_cols({"lowfuel": 0}, False)         # BG source: M0/M1 off
    low_cols = atari_cols({"lowfuel": 1}, False)
    m1_full = geo.nes("M1", *DA.render_parts(bytes(rt.ram(vals, sprites=True))),
                      G.screen_codes(rt.ram(vals, sprites=True)), rt.dparts)
    at_frame = DA.to_rgb(atari_cols({}, True))
    at_low = DA.to_rgb(atari_cols({"fuel": 4, "lowfuel": 1, "radar": 1}, True))
    rom_strip = shot[S.DASH_LINE0:S.DASH_LINE0 + ROWS]

    # BG union per variant (overscan check): every state's BG + gauge box
    sts = list(S.atari_states(rt))
    rendered = []
    for g, lab, r in sts:
        rendered.append(((g, json.dumps(lab)), DA.render_parts(r)[0]))
    base_key = ("static", json.dumps("static"))
    print(f"{len(rendered)} states")

    rep = {"generated_by": "tools/dash_relayout.py", "frame": f"shots/stage4/{S.FRAME_SHOT}", "dash_values": vals,
           "gauge": {"atari_hires_x": [16, 61], "atari_rows": [5, 14], "exact_rotation_lines": 2 * GL,
                     "r2_lines": GL, "r2_width_px": 10, "bg_width_px": 8},
           "variants": {}}
    fulls = {}
    for name, v in VARIANTS.items():
        imgs = {k: pal.nes_idx(compose(c, v)) for k, c in rendered}
        cnt = S.counts(imgs, base_key)
        bgu = np.zeros((ROWS, 256), bool)
        for k, c in rendered:
            bgu |= compose(c, v) != 0
        # radar light as BG instead of a sprite: palette check only
        rl = {}
        for k, c in rendered:
            a = compose(c, v)
            rl[k] = pal.nes_idx(a)
        lit = sprites(compose(rendered[0][1], v), v, None, True)      # static state + light
        rl[("radar_bg", json.dumps(1))] = pal.nes_idx(lit)
        an = G.analyse(rl, base_key, S.BD, 0)
        cnt_rbg = {"palettes_needed": len(an["pals"]),
                   "palettes": [sorted(f"${c:02X}" for c in p) for p in an["pals"]],
                   "areas_over_3": {f"{k[0]},{k[1]}": [f"${c:02X}" for c in vv] for k, vv in an["area_over"].items()},
                   "radar_cells": sum(1 for i in an["cells"].values() if "radar_bg" in i["groups"])}
        cnt.update({"layout": {k: v[k] for k in ("core_x0", "mph_shift", "gauge", "glyph", "ring")},
                    "text": v["text"], "fine_x": 0,
                    "overscan_px": overscan_px(bgu, v),
                    "screen_x_span": [int(np.nonzero(bgu.any(0))[0][0]), int(np.nonzero(bgu.any(0))[0][-1])],
                    "sprites": {"marker": sprite_lines(v, False), "fill_alternative": sprite_lines(v, True)},
                    "radar_light_as_bg": cnt_rbg,
                    "l1_fits_ground_copies": cnt["chr_total_chr_ram_rewrite"] <= S.L1_DASH_SLOTS,
                    "l1_fits_with_nt_digits": cnt["digits_as_nt_swap"]["chr_total"] <= S.L1_DASH_SLOTS})
        rep["variants"][name] = cnt
        print(f"{name}: CHR {cnt['static_unique_tiles_nonblank']}+{cnt['dynamic_cells']}="
              f"{cnt['chr_total_chr_ram_rewrite']} (NT digits {cnt['digits_as_nt_swap']['chr_total']}), cells "
              f"{cnt['l1_cells_used']}, pals {cnt['palettes_needed']}, areas>3 {len(cnt['areas_over_3'])}, "
              f"overscan {cnt['overscan_px']}, radar-as-BG pals {cnt_rbg['palettes_needed']} over3 "
              f"{len(cnt_rbg['areas_over_3'])}")

        # pictures
        bg_frame = compose(base_cols, v)
        bg_low = compose(low_cols, v)
        frame = sprites(bg_frame, v, vals["fuel"], bool(vals["radar"]))
        f = shot.copy()
        f[S.DASH_LINE0:] = blk
        f[S.DASH_LINE0:S.DASH_LINE0 + ROWS] = rgbify(pal, frame)
        fulls[name] = f
        Image.fromarray(f).save(OUT / f"full_{name}.png")
        cases = [
            (sprites(bg_frame, v, vals["fuel"], False), f"{name}: frame values (fuel {vals['fuel']}), radar off"),
            (sprites(bg_frame, v, 42, True), f"{name}: full fuel (42), radar light on"),
            (sprites(bg_low, v, 4, True), f"{name}: low fuel (4), warning glyph on (flash phase on), radar on"),
            (sprites(bg_frame, v, 4, False), f"{name}: low fuel (4), warning glyph off (flash phase off), radar off"),
            (sprites(bg_frame, v, 20, False, fill=True), f"{name}: fill-bar alternative (fuel 20; sprites behind BG)"),
        ]
        strips = [label(S.zoom(at_frame, 3, 3), "Atari (336 hi-res px, x3), frame values"),
                  label(S.zoom(at_low, 3, 3), "Atari, low fuel (4) + warning glyph + radar light"),
                  label(S.zoom(overscan_marks(rom_strip), 3, 3), "NES ROM now (B_keep34, s0170), red ruler = outer 8 px"),
                  label(S.zoom(overscan_marks(rgbify(pal, m1_full)), 3, 3), "M1 cropped (dash_square), frame values")]
        for a, t in cases:
            strips.append(label(S.zoom(overscan_marks(rgbify(pal, a)), 3, 3), f"M1 re-layout {t}"))
        S.stack(strips).save(OUT / f"sheet_{name}_3x.png")

    tiles = [label(S.zoom(shot, 2, 2), "NES ROM now (s0170)")] + \
            [label(S.zoom(fulls[n], 2, 2), f"variant {n}: {VARIANTS[n]['text']}") for n in VARIANTS]
    row1 = Image.new("RGB", (tiles[0].width * 2 + 8, tiles[0].height * 2 + 8), (20, 20, 20))
    for i, t in enumerate(tiles):
        row1.paste(t, ((i % 2) * (t.width + 8), (i // 2) * (t.height + 8)))
    row1.save(OUT / "overview_2x.png")
    gauge_sheet(rt, pal).save(OUT / "gauge_rotation_4x.png")
    (OUT / "dash_relayout.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


# ========================================================================== D26: the user's layout in the main ROM
U_ASSET = ROOT / "assets" / "nes" / "dashboard" / "M1_user"
U_RT = U_ASSET / "runtime.json"
U_TARGETS = {"normal": OUT / "manual_relayout.png", "low_fuel": OUT / "manual_relayout_low_fuel.png"}
U_DASH_LINE0 = 179                          # D25
BD = 0x0F
U_CORE_X = 24                               # hi-res x 64-279 -> NES x 24-239: every char one NES tile (as variant A)
U_RING = (240, 11)                          # radar ring box (12 x 8, RING_X/RING_ROWS) at x 240-251, rows 11-18
# the user's gauge (manual_relayout*.png, both images together; drawn by the user, not Atari art): (row, x0, x1)
U_GAUGE_DY = 0                              # 0 = exactly as the user's images (orchestrator reverted an unrequested +1 centring); marker
                                            # travel rows 4-27 = centred in the 32 rows, art rows 5-25 (5 above, 6 below)
U_GAUGE = [(r + U_GAUGE_DY, a, b) for r, a, b in
           [(4, 11, 18), (5, 11, 18),                                       # "full" bar (image: lines 183-184)
            (8, 11, 13), (11, 11, 13), (14, 11, 15), (17, 11, 13), (20, 11, 13),  # ticks, the middle one long
            (23, 11, 18), (24, 11, 18)]]                                    # "empty" bar (image: lines 202-203)
U_MARKER_X, U_MARKER_W, U_MARKER_H = 11, 12, 3
U_MARKER_ROW0 = 24 + U_GAUGE_DY             # marker top row at fuel 0-1; one row up per 2 fuel units (Atari M1 rule)
FUEL_MAX = 0x2A                             # leg start LDA #$2A / STA fuel ($A25E); the pump stops at >= $29 ($A9B1)
U_RED_MAX = 10                              # red while fuel <= 10: fuel * 4 < $2A (bottom quarter of the tank)
NES_RED = 0x06                              # = the user's low-fuel marker colour (108, 6, 0) exactly
# the dashboard values of the frame the user's images were drawn on (shots/stage4/s0170.png; dash_relayout.json)
U_TARGET_VALUES = {"rpm": 23, "mph": 34, "blink": 1, "rpm0": 1, "rpm1": 6, "timer0": 0, "timer1": 8, "timer2": 0,
                   "timer3": 5, "mph0": 0, "mph1": 7, "mph2": 0, "odo0": 64, "odo1": 24, "odo2": 11, "odo3": 39,
                   "radar": 0}
U_TARGET_FUEL = {"normal": 40, "low_fuel": 10}
U_TAB_VARS = {"rpm": 0x25, "mph": 0x2C}
U_DIGITS = [("rpm", 2), ("timer", 4), ("mph", 3)]
U_GROUP_ORDER = ["rpm", "mph", "blink", "rpm_d", "mph_d", "odo", "timer_d"]
U_NT_DIGITS = "--nt-digits" in sys.argv           # timer/mph digits as nametable swaps (count only: 109 tiles, all ground-copy slots)


def marker_row(fuel: int) -> int:
    """first dashboard row of the fuel marker (3 rows): 24 at fuel 0/1 .. 3 at $2A"""
    return U_MARKER_ROW0 - (fuel >> 1)


def marker_red(fuel: int) -> bool:
    return fuel <= U_RED_MAX


class UL:
    """the user layout: Atari render (dash_g4.RT) -> (32, 256) NES colour image"""

    def __init__(self):
        self.rt = G.RT(S.REF)
        self.pal = self.rt.pal
        c0 = DA.render_parts(bytes(self.rt.ram({})))[0]
        ring = c0[RING_ROWS[0]:RING_ROWS[1], RING_X[0]:RING_X[1]]
        g = set(np.unique(ring).tolist()) - {0}
        if len(g) != 1:
            raise SystemExit(f"radar ring colours {g}")
        self.grey = g.pop()                                 # the gauge is drawn in the ring's (and old gauge's) grey
        # radar light (M0): Atari render with / without it, relative to the ring box
        off = DA.render_parts(bytes(self.rt.ram({"fuel": FUEL_MAX, "radar": 0}, sprites=True)))[0]
        on = DA.render_parts(bytes(self.rt.ram({"fuel": FUEL_MAX, "radar": 1}, sprites=True)))[0]
        ys, xs = np.nonzero(on != off)
        if not (RING_ROWS[0] <= ys.min() and ys.max() < RING_ROWS[1] and RING_X[0] <= xs.min() and xs.max() < RING_X[1]):
            raise SystemExit("radar light outside its ring box")
        cols = {int(on[y, x]) for y, x in zip(ys, xs) if off[y, x] == 0}       # over the ring: a mixed colour
        self.light_col = int(self.pal.nes_idx(np.array([COL_LIGHT], dtype=np.uint8))[0])
        if cols != {COL_LIGHT}:
            raise SystemExit(f"radar light colours {cols}")
        self.light = (U_RING[1] + int(ys.min()) - RING_ROWS[0], U_RING[1] + int(ys.max()) - RING_ROWS[0] + 1,
                      U_RING[0] + int(xs.min()) - RING_X[0], U_RING[0] + int(xs.max()) - RING_X[0] + 1)
        light_px = len(ys)
        if light_px != (self.light[1] - self.light[0]) * (self.light[3] - self.light[2]):
            raise SystemExit("radar light is not a rectangle in the ring")
        self.marker_col = int(self.pal.nes_idx(np.array([COL_MARKER], dtype=np.uint8))[0])

    def compose(self, cols: np.ndarray) -> np.ndarray:
        out = np.zeros((ROWS, 256), dtype=np.uint8)
        paste(out, cols[:, CORE_X0:CORE_X1], U_CORE_X, 0)
        paste(out, cols[RING_ROWS[0]:RING_ROWS[1], RING_X[0]:RING_X[1]], *U_RING)
        for r, x0, x1 in U_GAUGE:
            out[r, x0:x1 + 1] = self.grey
        return out

    def img_ram(self, r) -> np.ndarray:
        return self.pal.nes_idx(self.compose(DA.render_parts(bytes(r))[0]))

    def img(self, v: dict) -> np.ndarray:
        """BG only (marker and light are sprites): NES colour indices"""
        return self.img_ram(self.rt.ram(v))

    def sprites_over(self, bg: np.ndarray, v: dict, bg_slot0: np.ndarray | None = None) -> np.ndarray:
        """marker in front of BG, light behind BG (shows where the BG pixel is colour 0)"""
        out = bg.copy()
        if v.get("radar"):
            r0, r1, c0, c1 = self.light
            m = np.zeros_like(bg, dtype=bool)
            m[r0:r1, c0:c1] = True
            m &= (bg == BD) if bg_slot0 is None else bg_slot0
            out[m] = self.light_col
        if v.get("fuel") is not None:
            r = marker_row(v["fuel"])
            out[r:r + U_MARKER_H, U_MARKER_X:U_MARKER_X + U_MARKER_W] = NES_RED if marker_red(v["fuel"]) else self.marker_col
        return out

    def states(self):
        """dash_g4 states (needles, digits, odometer, rpm-box blink) without fuel bar / radar / low-fuel glyph"""
        for g, lab, r in S.atari_states(self.rt):
            if g == "fuel_chars":
                continue
            yield g, lab, r


def u_order_search(an: dict, imgs: dict, base_key, nt_cells: set, chr_cells: set) -> list:
    """slot order per palette: fewest tiles (static + NT blink tiles + dedicated), then fewest CHR planes changed"""
    P = an["placed"]
    base = P[base_key]
    blink_off = P[("rpm_box_blink", json.dumps(0))]
    cands = []
    for pi, p in enumerate(an["pals"]):
        fills = [-1] + sorted(p)
        cs = set()
        for extra in itertools.product(fills, repeat=3 - len(p)):
            cs |= set(itertools.permutations(sorted(p) + list(extra)))
        cands.append(sorted(cs))
    cells_of = {pi: [] for pi in range(len(an["pals"]))}
    for ty in range(4):
        for tx in range(32):
            cells_of[an["area_pal"][(ty // 2, tx // 2)]].append((ty, tx))
    enc_cache = {}

    def enc(pi, order, img_key, c):
        k = (pi, order, img_key, c)
        if k not in enc_cache:
            ref = None if img_key == base_key else G.tile(base, *c)
            enc_cache[k] = G.encode(G.tile(P[img_key], *c), [BD] + list(order), ref)
        return enc_cache[k]
    # per palette and order: the tile set it contributes, the plane cost of its CHR-dynamic cells
    contrib, cost = {}, {}
    for pi, orders in enumerate(cands):
        for o in orders:
            ts = set()
            pc = 0
            for c in cells_of[pi]:
                if c in chr_cells:
                    b0 = enc(pi, o, base_key, c)
                    for k in P:
                        if k[0] in an["cells"][c]["groups"]:
                            b = enc(pi, o, k, c)
                            pc += (b[:8] != b0[:8]) + (b[8:] != b0[8:])
                    continue
                ts.add(enc(pi, o, base_key, c))
                if c in nt_cells:
                    for k in P:
                        if k[0] in an["cells"][c]["groups"]:
                            ts.add(G.encode(G.tile(P[k], *c), [BD] + list(o)))
            contrib[(pi, o)] = ts
            cost[(pi, o)] = pc
    best = None
    for combo in itertools.product(*cands):
        ts = set().union(*(contrib[(pi, o)] for pi, o in enumerate(combo))) - {bytes(16)}
        key = (len(ts), sum(cost[(pi, o)] for pi, o in enumerate(combo)))
        if best is None or key < best[0]:
            best = (key, [list(o) for o in combo])
    return best[1]


def u_runtime() -> int:
    ul = UL()
    rt, pal = ul.rt, ul.pal
    sts = list(ul.states())
    imgs = {(g, json.dumps(lab)): ul.img_ram(r) for g, lab, r in sts}
    base_key = ("static", json.dumps("static"))
    an = G.analyse(imgs, base_key, BD, 0)
    if an["area_over"] or len(an["pals"]) > 3:
        raise SystemExit(f"palettes {an['pals']} / areas over 3 colours {an['area_over']}")
    cells = an["cells"]
    # nametable swaps: rpm-box blink cells without anything else (2 tiles) and the timer / mph digit cells (10 tiles,
    # shared: every digit sits on the same box colour); every other dynamic cell owns a CHR-RAM tile
    # (U_NT_DIGITS = True measured 109 tiles vs 107: the digit tiles cannot share the dedicated rpm/mph cells' tiles,
    #  so the $0000 ground copies would take all 134 slots 122-255; digits stay CHR-RAM rewrites, same stripe count)
    nt_cells = {c for c, i in cells.items() if i["groups"] == ["rpm_box_blink"] or
                (U_NT_DIGITS and set(i["groups"]) <= {"timer", "mph"})}
    chr_cells = set(cells) - nt_cells
    an["orders"] = u_order_search(an, imgs, base_key, nt_cells, chr_cells)
    base = an["placed"][base_key]
    blink_off = ul.img({"blink": 0})
    digit_vars = [f"{f}{i}" for f, n in U_DIGITS for i in range(n)]
    var_img = {var: {x: ul.img({var: x}) for x in range(n)} for var, n in U_TAB_VARS.items()}
    var_img["blink"] = {0: blink_off, 1: ul.img({"blink": 1})}
    for var in digit_vars:
        var_img[var] = {d: ul.img({var: d}) for d in range(10)}

    def slots(ty, tx):
        return [BD] + an["orders"][an["area_pal"][(ty // 2, tx // 2)]]

    def enc(img, ty, tx, ref=True) -> bytes:
        return G.encode(G.tile(img, ty, tx), slots(ty, tx), G.tile(base, ty, tx) if ref else None)

    # ---- CHR + nametable: blank, static (deduplicated), NT-swap tiles, then one tile per CHR-dynamic cell
    tiles, index = [bytes(16)], {bytes(16): 0}

    def add(b: bytes) -> int:
        if b not in index:
            index[b] = len(tiles)
            tiles.append(b)
        return index[b]
    nt = np.zeros((4, 32), dtype=np.int32)
    for ty in range(4):
        for tx in range(32):
            if (ty, tx) not in cells:
                nt[ty, tx] = add(enc(base, ty, tx, False))
    nt_tiles, nt_var = {}, {}
    for c in sorted(nt_cells):
        b0 = enc(base, *c, ref=False)
        vs = [a for a, d in var_img.items() if any(enc(im, *c, ref=False) != b0 for im in d.values())]
        if len(vs) != 1:
            raise SystemExit(f"NT cell {c}: variables {vs}")
        nt_var[c] = vs[0]
        nt_tiles[c] = [add(enc(var_img[vs[0]][x], *c, ref=False)) for x in sorted(var_img[vs[0]])]
        nt[c] = add(b0)
    n_static = len(tiles) - 1
    for c in sorted(chr_cells):
        nt[c] = len(tiles)
        tiles.append(enc(base, *c, ref=False))
    # attributes, palettes (16 bytes: BG0 = the backdrop + dashboard P0..P2, as dash_g4.write_assets)
    attr = []
    for by in range(1):
        for bx in range(8):
            v = 0
            for q, (dy, dx) in enumerate(((0, 0), (0, 1), (1, 0), (1, 1))):
                v |= min(an["area_pal"].get((2 * by + dy, 2 * bx + dx), 0), 3) << (2 * q)
            attr.append(v)
    pal_bytes = []
    for i in range(4):
        cl = [BD if c < 0 else c for c in an["orders"][i]] if i < len(an["pals"]) else []
        pal_bytes += [BD] + (cl + [BD] * 3)[:3]

    def decode(nt_, chr_) -> np.ndarray:
        dec = np.zeros((32, 256), dtype=np.int16)
        for ty in range(4):
            for tx in range(32):
                b = chr_[nt_[ty][tx]] if isinstance(chr_, list) else chr_[(ty, tx)]
                a = attr[tx // 4]
                pi = (a >> (((ty >> 1) & 1) * 4 + ((tx >> 1) & 1) * 2)) & 3
                for y in range(8):
                    for x in range(8):
                        v = ((b[y] >> (7 - x)) & 1) | (((b[8 + y] >> (7 - x)) & 1) << 1)
                        dec[8 * ty + y, 8 * tx + x] = pal_bytes[0] if v == 0 else pal_bytes[4 * pi + v]
        return dec
    dec0 = decode(nt.tolist(), tiles)
    if not np.array_equal(dec0, base[:32]):
        raise SystemExit(f"static frame decode differs: {int((dec0 != base[:32]).sum())} px")

    # ---- update units
    strip = list(rt.at.strip)
    svals = sorted(set(strip))
    odo_zero = ul.img({f"odo_rows{k}": [0] * 8 for k in range(4)})
    odo_g = {k: {v: ul.img({f"odo_rows{k}": [v] * 8}) for v in svals} for k in range(4)}
    odo_z1 = {k: ul.img({f"odo_rows{k}": [0] * 8}) for k in range(4)}
    img_ns = ul.img({})
    plane = lambda b, p: list(b[8 * p:8 * p + 8])                      # noqa: E731
    xorb = lambda a, b: [x ^ y for x, y in zip(a, b)]                   # noqa: E731
    units = []
    for (ty, tx) in sorted(chr_cells):
        b0 = enc(img_ns, ty, tx)
        k_tile = int(nt[ty, tx])
        grp = cells[(ty, tx)]["groups"]
        rpm_blink = "rpm_box_blink" in grp and "rpm" in grp
        for p in (0, 1):
            aff = [var for var, d in var_img.items() if any(plane(enc(im, ty, tx), p) != plane(b0, p) for im in d.values())]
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
            u = {"cell": [ty, tx], "tile": k_tile, "plane": p}
            if rpm_blink:
                dv = [a for a in ("rpm0", "rpm1") if any(enc(im, ty, tx) != b0 for im in var_img[a].values())]
                if set(aff) - {"blink"} - set(dv) or len(dv) != 1:
                    raise SystemExit(f"cell {ty},{tx} plane {p}: {aff} (expected blink + one rpm digit)")
                rows, ids = [], []
                for bl in (0, 1):
                    for d in range(10):
                        rr = plane(enc(ul.img({"blink": bl, dv[0]: d}), ty, tx), p)
                        if rr not in rows:
                            rows.append(rr)
                        ids.append(rows.index(rr))
                u.update(kind="tab2", vars=["blink", dv[0]], group="rpm_d", rows=rows, ids=ids)
            elif [a for a in aff if a in U_TAB_VARS]:
                if len(aff) != 1:
                    raise SystemExit(f"cell {ty},{tx} plane {p}: {aff} (a needle variable must be alone)")
                var = aff[0]
                rows, ids = [], []
                for x in range(U_TAB_VARS[var]):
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
                g = {"rpm": "rpm_d", "tim": "timer_d", "mph": "mph_d"}[aff[0][:3]]
                u.update(kind="xor", group=g, vars=aff, base=plane(b0, p), tables=tabs_)
            else:
                raise SystemExit(f"cell {ty},{tx} plane {p}: mixed variables {aff}")
            units.append(u)
    # nametable units: per tile row, one 8-byte NT stripe over the blink cells (other cells rewritten unchanged)
    grp_of = {"blink": "blink", "rpm": "rpm_d", "tim": "timer_d", "mph": "mph_d"}
    for ty in sorted({c[0] for c in nt_cells}):
        left = sorted(c[1] for c in nt_cells if c[0] == ty)
        while left:
            x0 = min(left[0], 24)
            win = [x for x in left if x < x0 + 8]
            left = [x for x in left if x >= x0 + 8]
            gs = {grp_of[nt_var[(ty, x)][:3] if nt_var[(ty, x)] != "blink" else "blink"] for x in win}
            if len(gs) != 1:
                raise SystemExit(f"NT stripe row {ty} x {x0}: groups {gs}")
            byts, vs = [], []
            for x in range(x0, x0 + 8):
                if (ty, x) in nt_cells:
                    byts.append({"var": nt_var[(ty, x)], "tiles": nt_tiles[(ty, x)]})
                    if nt_var[(ty, x)] not in vs:
                        vs.append(nt_var[(ty, x)])
                else:
                    byts.append({"k": int(nt[ty, x])})
            units.append({"kind": "nt", "group": gs.pop(), "row": ty, "x0": x0, "vars": vs, "bytes": byts})
    units.sort(key=lambda u: (U_GROUP_ORDER.index(u["group"]), u.get("cell", [u.get("row"), u.get("x0")]),
                              u.get("plane", 2)))

    def unit_out(u, v) -> list[int]:
        if u["kind"] == "tab":
            return u["rows"][u["ids"][v[u["var"]]]]
        if u["kind"] == "tab2":
            return u["rows"][u["ids"][10 * v[u["vars"][0]] + v[u["vars"][1]]]]
        out = list(u["base"])
        for a, t in zip(u["vars"], u["tables"]):
            off = v[a] if a.startswith("odo") else 8 * v[a]
            out = xorb(out, t[off:off + 8])
        return out

    def simulate(v) -> dict:
        """what the PPU holds for values v: NT index per cell (NT units) and the tile bytes (CHR units)"""
        ntv = nt.copy()
        for u in units:
            if u["kind"] == "nt":
                for j, b in enumerate(u["bytes"]):
                    ntv[u["row"], u["x0"] + j] = b["tiles"][v[b["var"]]] if "var" in b else b["k"]
        chr_ = {}
        for ty in range(4):
            for tx in range(32):
                chr_[(ty, tx)] = bytearray(tiles[ntv[ty, tx]])
        for u in units:
            if u["kind"] != "nt":
                if int(nt[tuple(u["cell"])]) != u["tile"]:
                    raise SystemExit("unit tile mismatch")
                chr_[tuple(u["cell"])][8 * u["plane"]:8 * u["plane"] + 8] = bytes(unit_out(u, v))
        return chr_

    # ---- verification: every value of every variable (others random) + random combinations, all 128 cells
    rng = np.random.default_rng(1985)

    def rand_v():
        v = {"rpm": int(rng.integers(0x25)), "mph": int(rng.integers(0x2C)), "blink": int(rng.integers(2))}
        for a in digit_vars:
            v[a] = int(rng.integers(10))
        for k in range(4):
            v[f"odo{k}"] = int(rng.integers(80))
        return v
    checks = [rand_v() for _ in range(40)]
    checks.append({"rpm": 0, "mph": 0, "blink": 1, **{a: 0 for a in digit_vars}, **{f"odo{k}": 0 for k in range(4)}})
    sweep_base = rand_v()
    sweeps = [("rpm", range(0x25)), ("mph", range(0x2C)), ("blink", range(2))] + \
             [(a, range(10)) for a in digit_vars] + [(f"odo{k}", range(80)) for k in range(4)]
    for var, rng_ in sweeps:
        for x in rng_:
            checks.append({**sweep_base, var: x})
    for bl in (0, 1):                     # the rpm digit cells: every digit with the box shown and hidden
        for a in ("rpm0", "rpm1"):
            for d in range(10):
                checks.append({**sweep_base, "blink": bl, a: d})
    bad, ncmp, px = [], 0, 0
    for v in checks:
        im = ul.img(v)
        got = simulate(v)
        dec = decode(None, got)
        px += int((dec != im).sum())
        for ty in range(4):
            for tx in range(32):
                ncmp += 1
                if bytes(got[(ty, tx)]) != G.encode(G.tile(im, ty, tx), slots(ty, tx)) and \
                        not np.array_equal(dec[8 * ty:8 * ty + 8, 8 * tx:8 * tx + 8], G.tile(im, ty, tx)):
                    bad.append({"cell": [ty, tx], "v": v})
    if bad or px:
        print(json.dumps(bad[:5]))
        raise SystemExit(f"runtime units differ from the M1 render: {len(bad)} of {ncmp} cells, {px} px")

    # ---- sprites (8x16, $1000): marker = 2 sprites (8 + 4 px) x 3 lines, colour 1; light colour 2
    def spr_tiles(h: int, w: int, colour: int) -> list[int]:
        t = np.zeros((16, 8), dtype=np.uint8)
        t[:h, :w] = colour
        tb = b""
        for half in (0, 1):
            blk = t[8 * half:8 * half + 8]
            tb += np.packbits(blk & 1, axis=1).tobytes() + np.packbits(blk >> 1, axis=1).tobytes()
        return list(tb)
    r0, r1, c0, c1 = ul.light
    if c1 - c0 > 8 or r1 - r0 > 16 or U_MARKER_W > 16:
        raise SystemExit("sprite geometry")
    sprites = {
        "palette0": [f"${ul.marker_col:02X}", f"${ul.light_col:02X}", f"${BD:02X}"],
        "palette1": [f"${NES_RED:02X}", f"${ul.light_col:02X}", f"${BD:02X}"],
        "marker": {"x": [U_MARKER_X, U_MARKER_X + 8], "width": U_MARKER_W, "lines": U_MARKER_H,
                   "row_fuel0": U_MARKER_ROW0, "line_fuel0": U_DASH_LINE0 + U_MARKER_ROW0,
                   "rule": "top row = row_fuel0 - fuel/2 (1 line per 2 fuel units), in front of BG",
                   "red_max_fuel": U_RED_MAX, "fuel_max": FUEL_MAX,
                   "tiles_left": spr_tiles(U_MARKER_H, 8, 1), "tiles_right": spr_tiles(U_MARKER_H, U_MARKER_W - 8, 1)},
        "light": {"x": c0, "row0": r0, "line0": U_DASH_LINE0 + r0, "size": [c1 - c0, r1 - r0],
                  "tiles": spr_tiles(r1 - r0, c1 - c0, 2), "rule": "behind BG, inside the ring (Atari M0)"},
    }
    n_dyn_chr = len(chr_cells)
    counts = {"tiles_nonblank": len(tiles) - 1, "static_incl_nt_tiles": n_static, "chr_ram_cells": n_dyn_chr, "nt_swap_cells": len(nt_cells),
              "units": len(units), "unit_kinds": {k: sum(u["kind"] == k for u in units) for k in ("tab", "tab2", "xor", "nt")},
              "tab_rows": sum(len(u["rows"]) for u in units if u["kind"] in ("tab", "tab2")),
              "xor_table_bytes": sum(len(t) for u in units if u["kind"] == "xor" for t in u["tables"])}
    if U_NT_DIGITS:
        print(f"--nt-digits (count only, nothing written): {len(tiles) - 1} tiles, {len(units)} units {counts['unit_kinds']}")
        return 0
    U_ASSET.mkdir(parents=True, exist_ok=True)
    (U_ASSET / "dash.chr").write_bytes(b"".join(tiles))
    (U_ASSET / "dash_nt.bin").write_bytes(bytes(nt.astype(np.uint8).flatten().tolist()))
    (U_ASSET / "dash_attr.bin").write_bytes(bytes(attr))
    (U_ASSET / "dash_pal.bin").write_bytes(bytes(pal_bytes))
    rep = {"generated_by": "tools/dash_relayout.py --runtime", "layout": "M1 user layout (D26)",
           "dash_line0": U_DASH_LINE0, "static_chr": b"".join(tiles).hex(), "nt": nt.flatten().tolist(),
           "attr": attr, "palettes": [f"${v:02X}" for v in pal_bytes], "sprite_cells": [],
           "palette_sets": [sorted(f"${c:02X}" for c in p) for p in an["pals"]],
           "digit_codes": G.DIGIT_CODES, "units": units, "sprites": sprites, "counts": counts,
           "check": {"states": len(checks), "cells_compared": ncmp, "differ": 0, "decode_px_differ": 0}}
    U_RT.write_text(json.dumps(rep, indent=0) + "\n", encoding="utf-8")
    layout = {"generated_by": "tools/dash_relayout.py --runtime", "rule": "M1_user", "y_phase": 0, "tile_rows": 4,
              "tiles": len(tiles), "backdrop": f"${BD:02X}", "palettes": rep["palettes"],
              "palettes_needed": len(an["pals"]), "decode_matches_nes_image": True,
              "note": "static frame: no needles, marker or radar light; rpm box shown; digits as in the reference dump. "
                      "rpm-box blink cells: nametable swap; other dynamic cells own a CHR-RAM tile.",
              "nt_cells": [list(c) for c in sorted(nt_cells)], "chr_cells": [list(c) for c in sorted(chr_cells)]}
    (U_ASSET / "layout.json").write_text(json.dumps(layout, indent=1), encoding="utf-8")
    print(f"runtime M1_user: {len(tiles) - 1} tiles ({n_static} static incl. {len(set(t for v in nt_tiles.values() for t in v))} "
          f"NT-swap tiles, {n_dyn_chr} CHR-RAM cells), {len(units)} units {counts['unit_kinds']}, palettes "
          f"{rep['palette_sets']}; {len(checks)} states x 128 cells = M1 render ({ncmp} cells, 0 differ); light "
          f"{ul.light}, marker rows {marker_row(FUEL_MAX)}-{marker_row(0) + U_MARKER_H - 1} -> {U_RT.relative_to(ROOT)}")
    return 0


def u_expected(ul: UL, v: dict) -> np.ndarray:
    """(32, 256) NES colour indices the screen must show for values v: the M1 user-layout BG decoded with the static
    palettes / attributes of the assets (independent of the runtime tables), then the marker and the light."""
    pal_bytes = list((U_ASSET / "dash_pal.bin").read_bytes())
    attr = (U_ASSET / "dash_attr.bin").read_bytes()
    off = ul.img(v)
    out = np.full((ROWS, 256), BD, dtype=np.int64)
    slot0 = np.ones((ROWS, 256), dtype=bool)
    for ty in range(4):
        for tx in range(32):
            a = attr[tx // 4]
            pi = (a >> (((ty >> 1) & 1) * 4 + ((tx >> 1) & 1) * 2)) & 3
            sl = pal_bytes[4 * pi + 1:4 * pi + 4]
            blk = G.tile(off, ty, tx)
            o = out[8 * ty:8 * ty + 8, 8 * tx:8 * tx + 8]
            s0 = slot0[8 * ty:8 * ty + 8, 8 * tx:8 * tx + 8]
            for c in sl:
                if c != BD:
                    o[blk == c] = c
                    s0[blk == c] = False
    return ul.sprites_over(out, v, slot0)


def u_check_target() -> int:
    """the composed static (marker at the drawn fuel) vs the user's images, dashboard lines 179-210"""
    ul = UL()
    nes_rgb = np.array(ul.pal.nes_rgb, dtype=np.int64)
    res = {}
    for name, path in U_TARGETS.items():
        if not path.exists():
            print(f"{path.relative_to(ROOT)} missing (shots/ is local)")
            return 1
        full = np.asarray(Image.open(path).convert("RGB")).astype(np.int64)
        im = full[U_DASH_LINE0:U_DASH_LINE0 + ROWS].copy()
        # if U_GAUGE_DY != 0 the gauge sits that many lines below the user's images: compare it shifted
        im[U_GAUGE_DY:, :24] = full[U_DASH_LINE0:U_DASH_LINE0 + ROWS - U_GAUGE_DY, :24]
        v = {**U_TARGET_VALUES, "fuel": U_TARGET_FUEL[name]}
        exp = nes_rgb[ul.sprites_over(ul.img(v), v)]
        raw = np.any(im != exp, axis=2)
        # the image quantised to the nearest NES colour (the editor left a few non-NES shades)
        dist = ((im[:, :, None, :] - nes_rgb[None, None, :, :]) ** 2).sum(axis=3)
        q = nes_rgb[np.argmin(dist, axis=2)]
        qd = np.any(q != exp, axis=2)
        off_pal = ~np.any(np.all(im[:, :, None, :] == nes_rgb[None, None, :, :], axis=3), axis=2)
        res[name] = {"fuel": U_TARGET_FUEL[name], "px_differ": int(raw.sum()),
                     "px_differ_after_nes_quantise": int(qd.sum()), "non_nes_colour_px": int(off_pal.sum()),
                     "differ": [{"line": int(y) + U_DASH_LINE0, "x": int(x), "image": im[y, x].tolist(),
                                 "expected": exp[y, x].tolist()} for y, x in zip(*np.nonzero(raw))]}
    print(json.dumps(res, indent=1))
    # pictures: the off-palette pixels of the user's images (x8 crops: normal | low fuel | variant A, red box =
    # pixel) and the marker at fuel 0 / 10 / 11 / 21 / 42 with the radar light on
    va = np.asarray(Image.open(OUT / "full_A.png").convert("RGB"))
    ims = {n: np.asarray(Image.open(p).convert("RGB")) for n, p in U_TARGETS.items()}
    spots = [(d["line"], d["x"]) for d in res["normal"]["differ"]] + [(d["line"], d["x"]) for d in res["low_fuel"]["differ"]]
    if spots:
        y0, y1 = min(y for y, _ in spots) - 3, max(y for y, _ in spots) + 4
        x0, x1 = min(x for _, x in spots) - 4, max(x for _, x in spots) + 5
        crops = []
        for name, im in (("manual_relayout.png", ims["normal"]), ("manual_relayout_low_fuel.png", ims["low_fuel"]),
                         ("full_A.png (variant A)", va)):
            c = im[y0:y1, x0:x1].copy()
            z = np.repeat(np.repeat(c, 8, axis=0), 8, axis=1)
            for y, x in spots:
                yy, xx = 8 * (y - y0), 8 * (x - x0)
                z[yy, xx:xx + 8] = z[yy + 7, xx:xx + 8] = z[yy:yy + 8, xx] = z[yy:yy + 8, xx + 7] = (255, 0, 0)
            crops.append(label(Image.fromarray(z), f"{name}: lines {y0}-{y1 - 1}, x {x0}-{x1 - 1} (x8)"))
        S.stack(crops).save(OUT / "d26_off_palette_px_8x.png")
    strips = []
    for f in (0, 10, 11, 21, FUEL_MAX):
        v = {**U_TARGET_VALUES, "fuel": f, "radar": 1}
        strips.append(label(S.zoom(ul.pal.rgb(u_expected(ul, v)).astype(np.uint8)[:, :64], 4, 4),
                            f"fuel {f}{' (red)' if marker_red(f) else ''}, radar light on"))
    S.stack(strips).save(OUT / "d26_fuel_marker_4x.png")
    return 0 if all(r["px_differ_after_nes_quantise"] == 0 for r in res.values()) else 1


def u_check_shots(states_path: Path) -> int:
    ul = UL()
    return G.check_shots(S.REF, states_path, expected=lambda rt, v: ul.pal.rgb(u_expected(ul, v)))


def cli() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runtime", action="store_true", help="D26 main-ROM assets + runtime units (checked)")
    ap.add_argument("--check-target", action="store_true", help="composed static vs the user's images")
    ap.add_argument("--check-shots", type=Path, help="Mesen screenshots vs the M1 user-layout render (smoke test)")
    ap.add_argument("--nt-digits", action="store_true", help="with --runtime: count only, timer/mph digits as NT swaps")
    a = ap.parse_args()
    if a.runtime:
        return u_runtime()
    if a.check_target:
        return u_check_target()
    if a.check_shots:
        return u_check_shots(a.check_shots)
    return main()


if __name__ == "__main__":
    sys.exit(cli())
