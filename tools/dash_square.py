#!/usr/bin/env python3
"""Dashboard mockups with square (integer) pixels instead of the D15 1.5x scale (user request 2026-12-04).

MOCKUPS ONLY: nothing here feeds src/.  The road above keeps D15; only the dashboard (NES lines 179-210) changes.

Source: the Atari render of `tools/dash_atari.py` (0 px vs 52 screenshots) for the dashboard values of a real NES
frame (`tests/data/nes_stage4_dash.json`, frame 170 = shots/stage4/s0170.png), built with `dash_g4.RT`.

Options (x only; every option keeps 1 Atari beam line = 1 NES line, 32 lines, 4 tile rows):
  B_keep34  current (D24): colour clock -> 1.5 NES px (D15), glyph 8 hi-res cols -> 6 (keep34)
  M1        hi-res 1:1: 1 hi-res px = 1 NES px, 1 colour clock (PMG) = 2 NES px; the 336-px Atari window cropped
            to 256 (crop start on a multiple of 8, so every Atari char is one NES tile)
  M1a       M1 with the 5 elements (fuel, rpm oval, timer/miles, mph oval, radar) moved together: per-row profiles,
            >= 1 blank px between elements on every row, art unchanged, order and rows kept; then cropped to 256
  M1t       M1a with element shifts kept on multiples of 8 px (chars stay tile-aligned)
  M2        colour clock 1:1: 1 clock = 1 NES px (168 px, x 44-211, the D15 road centre), a glyph's 2 hi-res px
            of one clock ORed into 1 NES px (4-px glyphs)

Counts per option over the 538-state set of dash_g4 (needles, digits, odometer roll, blink, low-fuel chars; fuel bar
and radar light as sprites as built): unique CHR (static + dedicated dynamic cells), tile rows, L1 cells, palettes,
16x16 areas over 3 colours, CHR-RAM bytes per update, and for tile-aligned options digits as nametable swaps.

Outputs: shots/dashboard/square/*.png, shots/dashboard/square/dash_square.json.

Usage:  python -I tools/dash_square.py            (~1-2 min)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dash_atari as DA  # noqa: E402
import dash_g4 as G  # noqa: E402

OUT = ROOT / "shots" / "dashboard" / "square"
REF = ROOT / "shots" / "atari" / "survey" / "drive_cruise_600"
NES_STATES = ROOT / "tests" / "data" / "nes_stage4_dash.json"
FRAME_SHOT = "s0170.png"
DASH_LINE0 = 179
ROWS = DA.ROWS
BD = 0x0F
M2_X0 = 44                    # clock $2C -> x 44: clock $80 (screen centre) -> 128, as on the D15 road
# elements as wide-playfield char columns (the visible window is cols 3..44; x336 = 8 * (col - 3)); measured: no
# set pixel of any state in the columns between them at char granularity, so no element shares a char
ELEMENTS = [("fuel", 3, 10), ("rpm oval", 11, 21), ("timer/miles/odometer", 22, 26), ("mph oval", 27, 37),
            ("radar", 38, 44)]
OPTIONS = ["B_keep34", "M1", "M1a", "M1t", "M2"]
PIC_OPTIONS = ["B_keep34", "M1", "M1a", "M2"]   # M1t: same picture as M1 (no element can move by 8 px), counts only
DIGIT_GROUPS = {"rpm", "timer", "mph"}
L1_CELLS = 128                # NT1 T14-T17, 32 x 4: every cell solid ground in the band (nes_layout_check.py)
L1_DASH_SLOTS = 101 + 9       # $0000 ground copies used by the dashboard today + the 9 free $0000 slots


# ----------------------------------------------------------------------------------------- Atari side
def atari_states(rt: G.RT):
    """dash_g4 states with the fuel bar (M1) and radar light (M0) off: they are NES sprites as built."""
    for g, lab, r in rt.at.states():
        if g in ("fuel_bar", "radar"):
            continue
        r = bytearray(r)
        for b in range(DA.BEAM0, DA.BEAM0 + ROWS):
            r[0x0B00 + b] &= ~0x0C
        r[0x8F14 + 1] = 0
        yield g, lab, bytes(r)


def union_mask(rt: G.RT) -> np.ndarray:
    """(32, 336) any non-black pixel over every state incl. the fuel bar sweep and the radar light."""
    m = np.zeros((ROWS, 336), dtype=bool)
    for _, _, r in rt.at.states():
        cols, _ = DA.render(r)
        m |= cols != 0
    return m


# ----------------------------------------------------------------------------------------- geometry
def element_profiles(union: np.ndarray):
    prof = []
    for name, c0, c1 in ELEMENTS:
        x0, x1 = 8 * (c0 - 3), 8 * (c1 - 2)
        sub = union[:, x0:x1]
        rows = {}
        for y in range(ROWS):
            nz = np.nonzero(sub[y])[0]
            if len(nz):
                rows[y] = (int(nz[0]), int(nz[-1]))
        prof.append({"name": name, "x0": x0, "x1": x1, "rows": rows})
    return prof


def pack(prof, align: int = 1) -> list[int]:
    """New x of each element's range start: leftmost possible with >= 1 blank px to every earlier element on every
    row; align = 8 keeps the shift (new - old) a multiple of 8."""
    pos = []
    for k, e in enumerate(prof):
        need = -10**9
        for j in range(k):
            for y, (l, _) in e["rows"].items():
                if y in prof[j]["rows"]:
                    need = max(need, pos[j] + prof[j]["rows"][y][1] + 2 - l)
        if k == 0:
            need = 0
        if align > 1:
            sh = need - e["x0"]
            need = e["x0"] + -((-sh) // align) * align
        pos.append(need)
    return pos


def content_span(img_mask: np.ndarray) -> tuple[int, int]:
    nz = np.nonzero(img_mask.any(axis=0))[0]
    return int(nz[0]), int(nz[-1]) + 1


class Geo:
    def __init__(self, union: np.ndarray):
        self.prof = element_profiles(union)
        self.pos = {"M1a": pack(self.prof, 1), "M1t": pack(self.prof, 8)}
        self.wide = {}
        self.crop = {}
        self.span = {}
        um = self.wide_of("M1", union.astype(np.uint8))
        self.span["M1"] = content_span(um > 0)
        for o in ("M1a", "M1t"):
            self.span[o] = content_span(self.wide_of(o, union.astype(np.uint8)) > 0)
        for o in ("M1", "M1a", "M1t"):
            lo, hi = self.span[o]
            st = (lo + hi) // 2 - 128
            if o in ("M1", "M1t"):
                st = int(round(st / 8)) * 8          # chars on the NES tile grid (fine X is free at line 178)
            self.crop[o] = st

    def wide_of(self, opt: str, cols: np.ndarray) -> np.ndarray:
        """(32,336) Atari colour bytes -> unclipped row image in that option's x (before the 256 crop)."""
        if opt == "M1":
            return cols
        pos = self.pos[opt]
        W = max(p + (e["x1"] - e["x0"]) for p, e in zip(pos, self.prof)) + 8
        out = np.zeros((ROWS, W), dtype=cols.dtype)
        for p, e in zip(pos, self.prof):
            seg = cols[:, e["x0"]:e["x1"]]
            dst = out[:, p:p + seg.shape[1]]
            np.copyto(dst, seg, where=seg != 0)
        return out

    def nes(self, opt: str, cols, setm, under, codes, dparts) -> np.ndarray:
        """-> (32, 256) Atari colour bytes at NES resolution."""
        if opt == "B_keep34":
            return G.nes_from(under, setm, codes, "B_keep34", dparts)
        if opt == "M2":
            s2 = setm[:, 0::2] | setm[:, 1::2]
            img = np.where(s2, (under & 0xF0) | (DA.PRIOR_COLPF1 & 0x0E), under).astype(np.uint8)
            out = np.zeros((ROWS, 256), dtype=np.uint8)
            out[:, M2_X0:M2_X0 + DA.VIS_CLOCKS] = img
            return out
        w = self.wide_of(opt, cols)
        st = self.crop[opt]
        out = np.zeros((ROWS, 256), dtype=np.uint8)
        a0, a1 = max(st, 0), min(st + 256, w.shape[1])
        out[:, a0 - st:a1 - st] = w[:, a0:a1]
        return out


# ----------------------------------------------------------------------------------------- counts
def nt_swap_digits(an: dict) -> dict:
    """Digit-only dynamic cells as nametable swaps: precomposed tiles (deduplicated over all such cells)."""
    tiles, cells = set(), []
    P, base = an["placed"], an["placed_base"]
    for (ty, tx), info in an["cells"].items():
        if not set(info["groups"]) <= DIGIT_GROUPS:
            continue
        cells.append((ty, tx))
        sl = [BD] + an["orders"][an["area_pal"][(ty // 2, tx // 2)]]
        tiles.add(G.encode(G.tile(base, ty, tx), sl))
        for k, a in P.items():
            if k[0] in info["groups"]:
                tiles.add(G.encode(G.tile(a, ty, tx), sl))
    return {"cells": len(cells), "precomposed_tiles": len(tiles)}


def counts(imgs: dict, base_key) -> dict:
    an = G.analyse(imgs, base_key, BD, 0)
    an["bd"] = BD
    P = an["placed"]
    blank = bytes(16)
    static = set(an["static_tiles"])
    static_nb = len(static - {blank})
    dyn = len(an["cells"])
    groups: dict[str, list] = {}
    for c, info in an["cells"].items():
        for g in info["groups"]:
            groups.setdefault(g, []).append(c)
    # cells: non-blank in any state
    used = np.zeros((4, 32), dtype=bool)
    for a in P.values():
        used |= (a[:32] != BD).reshape(4, 8, 32, 8).any(axis=(1, 3))
    trans = {}
    for g, n in (("needle_rpm", 0x25), ("needle_mph", 0x2C)):
        for step in (1, 2):
            tr = []
            for p in range(n):
                q = p + step if g == "needle_rpm" else (p + step) % n
                if q < n:
                    tr.append(((g, json.dumps(p)), (g, json.dumps(q))))
            trans[f"{g}_step{step}"] = G.vram_per_update(an, P, g, tr)
    for f, nd in (("rpm", 2), ("timer", 4), ("mph", 3)):
        tr = [((f, json.dumps([i, d])), (f, json.dumps([i, (d + 1) % 10]))) for i in range(nd) for d in range(10)]
        trans[f"digit_{f}_one_digit"] = G.vram_per_update(an, P, f, tr)
    tr = [(("odometer", json.dumps([k, d, ro])), ("odometer", json.dumps([k, d, (ro + 1) % 8])))
          for k in range(4) for d in range(10) for ro in range(8)]
    trans["odometer_one_char_roll"] = G.vram_per_update(an, P, "odometer", tr)
    swap = nt_swap_digits(an)
    digit_cells = swap["cells"]
    total = static_nb + dyn
    return {
        "tile_rows": len(an["trows"]),
        "static_unique_tiles_nonblank": static_nb,
        "dynamic_cells": dyn,
        "chr_total_chr_ram_rewrite": total,
        "dynamic_cells_per_group": {g: len(v) for g, v in sorted(groups.items())},
        "digits_as_nt_swap": {"digit_cells": digit_cells, "precomposed_tiles": swap["precomposed_tiles"],
                              "chr_total": total - digit_cells + swap["precomposed_tiles"],
                              "vram": "1 nametable byte per changed digit cell"},
        "l1_cells_used": int(used.sum()), "l1_cells_available": L1_CELLS,
        "l1_ground_copies_needed": total, "l1_ground_copy_budget": L1_DASH_SLOTS,
        "palettes_needed": len(an["pals"]),
        "palettes": [sorted(f"${c:02X}" for c in p) for p in an["pals"]],
        "areas_over_3": {f"{k[0]},{k[1]}": [f"${c:02X}" for c in v] for k, v in an["area_over"].items()},
        "vram": trans,
    }


# ----------------------------------------------------------------------------------------- pictures
def label(img: Image.Image, text: str, h: int = 14) -> Image.Image:
    out = Image.new("RGB", (img.width, img.height + h), (40, 40, 40))
    out.paste(img, (0, h))
    ImageDraw.Draw(out).text((4, 1), text, fill=(255, 255, 255))
    return out


def stack(imgs: list[Image.Image], gap: int = 4) -> Image.Image:
    w = max(i.width for i in imgs)
    out = Image.new("RGB", (w, sum(i.height + gap for i in imgs)), (20, 20, 20))
    y = 0
    for i in imgs:
        out.paste(i, (0, y))
        y += i.height + gap
    return out


def zoom(a: np.ndarray, sx: int, sy: int) -> Image.Image:
    return Image.fromarray(a.astype(np.uint8)).resize((a.shape[1] * sx, a.shape[0] * sy), Image.NEAREST)


def needles_sheet(rt: G.RT) -> Image.Image:
    shapes = rt.at.needles
    col = (232, 216, 64)

    def draw(rows: list[int], mode: str) -> np.ndarray:
        if mode == "atari":           # one clock = 2 hi-res px (Atari pixel grid, hi-res units)
            w, xs = 16, [(2 * b, 2 * b + 2) for b in range(8)]
        elif mode == "D15":
            xn = [((3 * c) >> 1) for c in range(9)]
            w, xs = 12, [(xn[b], xn[b + 1]) for b in range(8)]
        elif mode == "M1":
            w, xs = 16, [(2 * b, 2 * b + 2) for b in range(8)]
        else:
            w, xs = 8, [(b, b + 1) for b in range(8)]
        a = np.zeros((len(rows), w, 3), dtype=np.uint8)
        for y, v in enumerate(rows):
            for b in range(8):
                if v & (0x80 >> b):
                    a[y, xs[b][0]:xs[b][1]] = col
        return a

    out = []
    for mode, txt in (("D15", "current D15: 1 clock = 1.5 NES px (stored 12 px wide)"),
                      ("M1", "M1/M1a: 1 clock = 2 NES px (16 px)"), ("M2", "M2: 1 clock = 1 NES px (8 px)")):
        cells = []
        for s in shapes:
            rows = [int(v, 16) for v in s["rows"]]
            a = draw(rows, mode)
            cell = np.full((23, 18, 3), 30, dtype=np.uint8)
            cell[1:1 + a.shape[0], 1:1 + a.shape[1]] = a
            cells.append(cell)
        grid = np.concatenate([np.concatenate(cells[i:i + 22], axis=1) for i in (0, 22)], axis=0)
        out.append(label(zoom(grid, 3, 3), f"44 needle shapes (index 0..21 / 22..43), {txt}, x3"))
    return stack(out)


def tv_aspect(rgb: np.ndarray, hires: bool) -> Image.Image:
    """Physical width on an NTSC TV: Atari hi-res px = 6/7, NES px = 8/7 of a line height; units of 1/7, x7 tall."""
    sx = 6 if hires else 8
    return zoom(rgb, sx, 7)


# ----------------------------------------------------------------------------------------- main
def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rt = G.RT(REF)
    pal = rt.pal
    states_nes = json.loads(NES_STATES.read_text(encoding="utf-8"))
    st0 = next(s for s in states_nes if s["shot"].endswith(FRAME_SHOT))
    v = st0["dash"]
    shot = np.asarray(Image.open(ROOT / "shots" / "stage4" / FRAME_SHOT).convert("RGB"))

    union = union_mask(rt)
    geo = Geo(union)
    rep = {"generated_by": "tools/dash_square.py", "frame": f"shots/stage4/{FRAME_SHOT}", "dash_values": v,
           "atari_union_span_hires": content_span(union), "elements": [], "options": {}}
    for e, p_a, p_t in zip(geo.prof, geo.pos["M1a"], geo.pos["M1t"]):
        ys = sorted(e["rows"])
        lo = min(l for l, _ in e["rows"].values())
        hi = max(r for _, r in e["rows"].values())
        rep["elements"].append({"name": e["name"], "atari_hires_x": [e["x0"] + lo, e["x0"] + hi],
                                "width": hi - lo + 1, "rows": [ys[0], ys[-1]],
                                "M1a_shift": p_a - e["x0"], "M1t_shift": p_t - e["x0"]})

    # frame picture (the NES frame's dashboard values, fuel bar and radar as on the Atari)
    r_frame = rt.ram(v, sprites=True)
    cols, setm, under = DA.render_parts(bytes(r_frame))
    codes = G.screen_codes(r_frame)
    atari_rgb = DA.to_rgb(cols)
    pics = {}
    for o in OPTIONS:
        pics[o] = pal.rgb(pal.nes_idx(geo.nes(o, cols, setm, under, codes, rt.dparts)))

    # full screens: road from the real NES frame (lines 0-178), dashboard on 179-210, black below
    blk = np.array(pal.nes_rgb[BD], dtype=np.uint8)
    fulls = {}
    for o in PIC_OPTIONS:
        f = shot.copy()
        f[DASH_LINE0:] = blk
        f[DASH_LINE0:DASH_LINE0 + ROWS] = pics[o]
        fulls[o] = f
        Image.fromarray(f).save(OUT / f"full_{o}.png")
    d_real = int(np.any(fulls["B_keep34"] != shot, axis=2).sum())
    rep["B_keep34_vs_real_frame_px"] = d_real
    Image.fromarray(shot).save(OUT / "full_current_rom.png")

    # 3x sheet of the dashboards (same values), Atari at its hi-res grid
    strips = [label(zoom(atari_rgb, 3, 3), "Atari (336 hi-res px, x3) - same dashboard values as the NES frame")]
    names = {"B_keep34": "current B_keep34 (D15 1.5x, 6-px chars)",
             "M1": "M1 hi-res 1:1 (8-px chars, clock = 2 px), cropped to 256",
             "M1a": "M1a = M1 elements packed (>=1 px apart per row), cropped to 256",
             "M1t": "M1t = M1a with tile-aligned shifts (multiples of 8), cropped to 256",
             "M2": "M2 colour clock 1:1 (4-px chars, OR rule), x 44-211"}
    for o in PIC_OPTIONS:
        strips.append(label(zoom(pics[o], 3, 3), f"NES {names[o]} (256 px, x3)"))
    stack(strips).save(OUT / "sheet_dash_3x.png")

    # uncropped M1 / M1a with the 256-px window marked
    wide = []
    for o in ("M1", "M1a"):
        w = geo.wide_of(o, cols)
        rgb = pal.rgb(pal.nes_idx(w)).astype(np.uint8)
        st = geo.crop[o]
        rgb = np.concatenate([rgb, np.zeros((3, rgb.shape[1], 3), np.uint8)], axis=0)
        x0, x1 = max(st, 0), min(st + 256, rgb.shape[1])
        rgb[ROWS:, x0:x1] = (255, 64, 64)
        lo, hi = geo.span[o]
        wide.append(label(zoom(rgb, 3, 3), f"{o} uncropped: content {hi - lo} px (x {lo}-{hi - 1}); red = the 256-px "
                                            f"screen ({st}-{st + 255}): cut {max(0, st - lo)} left, {max(0, hi - st - 256)} right"))
    stack(wide).save(OUT / "sheet_uncropped_3x.png")

    # full-screen comparison 2x: Atari screenshot (other frame) + current ROM + options
    at_full = np.asarray(Image.open(REF.parent / (REF.name + ".png")).convert("RGB"))
    tiles = [label(zoom(at_full, 2, 2), "Atari original (drive_cruise_600, 336 px, x2; other frame)"),
             label(zoom(shot, 2, 2), "NES ROM now (s0170, B_keep34)")]
    for o in ("M1", "M1a", "M2"):
        tiles.append(label(zoom(fulls[o], 2, 2), f"mockup {o}"))
    row1 = Image.new("RGB", (tiles[0].width + tiles[1].width + 8, max(t.height for t in tiles[:2])), (20, 20, 20))
    row1.paste(tiles[0], (0, 0)); row1.paste(tiles[1], (tiles[0].width + 8, 0))
    row2 = Image.new("RGB", (sum(t.width for t in tiles[2:]) + 16, max(t.height for t in tiles[2:])), (20, 20, 20))
    x = 0
    for t in tiles[2:]:
        row2.paste(t, (x, 0)); x += t.width + 8
    stack([row1, row2], 8).save(OUT / "sheet_fullscreens_2x.png")

    # physical (TV) aspect: same height, widths as a 4:3 NTSC TV shows them
    tv = [label(tv_aspect(atari_rgb, True), "Atari on a TV: hi-res px 6/7 wide (= D15 reference width)")]
    for o in PIC_OPTIONS:
        tv.append(label(tv_aspect(pics[o], False), f"NES {o} on a TV: NES px 8/7 wide"))
    stack(tv).save(OUT / "sheet_tv_aspect.png")
    needles_sheet(rt).save(OUT / "needles_3x.png")

    # counts over all states
    sts = list(atari_states(rt))
    rendered = []
    for g, lab, r in sts:
        c, s, u = DA.render_parts(r)
        rendered.append(((g, json.dumps(lab)), c, s, u, G.screen_codes(r)))
    base_key = ("static", json.dumps("static"))
    print(f"{len(rendered)} states")
    for o in OPTIONS:
        imgs = {k: pal.nes_idx(geo.nes(o, c, s, u, cd, rt.dparts)) for k, c, s, u, cd in rendered}
        cnt = counts(imgs, base_key)
        if o == "M2":
            span = (M2_X0 + content_span(union[:, 0::2] | union[:, 1::2])[0],
                    M2_X0 + content_span(union[:, 0::2] | union[:, 1::2])[1])
            cut = (0, 0)
        elif o == "B_keep34":
            m = np.zeros(256, bool)
            m[G.SRC_CLOCK >= 0] = (union[:, 0::2] | union[:, 1::2]).any(axis=0)[G.SRC_CLOCK[G.SRC_CLOCK >= 0]]
            nz = np.nonzero(m)[0]
            span, cut = (int(nz[0]), int(nz[-1]) + 1), (0, 0)
        else:
            lo, hi = geo.span[o]
            st = geo.crop[o]
            span = (max(lo, st) - st, min(hi, st + 256) - st)
            cut = (max(0, st - lo), max(0, hi - st - 256))
        cnt.update({"content_width_uncropped": (geo.span[o][1] - geo.span[o][0]) if o in geo.span else span[1] - span[0],
                    "screen_x": [span[0], span[1] - 1], "cut_left_right": list(cut),
                    "crop_start": geo.crop.get(o)})
        rep["options"][o] = cnt
        print(f"{o}: width {cnt['content_width_uncropped']} cut {cut}, CHR {cnt['static_unique_tiles_nonblank']}+"
              f"{cnt['dynamic_cells']}={cnt['chr_total_chr_ram_rewrite']} (digits NT swap: "
              f"{cnt['digits_as_nt_swap']['chr_total']}), cells {cnt['l1_cells_used']}, pals {cnt['palettes_needed']}, "
              f"areas>3 {len(cnt['areas_over_3'])}")
    (OUT / "dash_square.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(f"B_keep34 mockup vs the real frame: {d_real} px differ; wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
