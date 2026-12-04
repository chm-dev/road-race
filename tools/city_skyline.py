#!/usr/bin/env python3
"""City approach / skyline on prototype A (per-line X+Y kernel): trace statistics, layout options, host mock.

Ground truth: tools/road_model.py (validated byte-exact, spec 7d) on tests/data/road_trace_city*.json.gz; the
horizon content is the traced bitmap ($2000-$3FFF) read LINEARLY as the Atari does (spec 7a picture rule:
wide-playfield pixel p of a line shows linear pixel pix0 + p; visible p = 12..179).  Nothing is drawn by hand.

Facts used (spec 7a): all horizon lines read one LMS with a 48-byte stride, so line j's window starts at
w_j = w_0 + 192 j (same column x = w mod 192 on every horizon line); near a city ($34 bit7) the LMS no longer wraps
and drifts through memory (the mesa rows sink), then jumps to the skyline rows; while $33 < 8 the top road lines
continue the horizon (skyline) rows ("extension lines", same stride).

Layout model ("circle rows"): one NES nametable pixel row is a 512-px circle (vertical mirroring, X wraps at 512)
= 342 Atari px at 1.5x.  Circle k holds linear [s_k, s_k + 342) with s_k = S0 + 192 k (k = the row of the line's
window, so per frame k0 and d = w_0 - s_{k0} are shared by all horizon lines: line j uses circle k0 + j, X from d).
A window w is exact on circle s iff 0 <= w - s <= 173 (168 visible + 342 width): 18 of the 192 window columns
(d = 174..191) overflow the circle by up to 18 Atari px and wrap.  Options built here:
  A  "one set"   : circles s_k (the existing 13 horizon rows of prototype A, widened from 316 to 512 px)
                   + a blank row; in the gap the right edge (<= 27 NES px) shows wrapped content
  A-hold         : as A, but in the gap the scroll is clamped to d = 173 (picture stalls <= 18 Atari px)
  B  "two sets"  : circles s_k and s_k + 96: every window exact (twice the rows)
Skyline: the same with its own S0 over the skyline rows (rows swapped in at the switch, the mesa rows are never
needed at the same time: the band is blank in between).

    python -I tools/city_skyline.py stats   [--json tests/data/city_stats.json]
    python -I tools/city_skyline.py sweep   [--json tests/data/city_sweep.json]   # all drift / pan positions
    python -I tools/city_skyline.py tiles   [--json tests/data/city_tiles.json]   # CHR + rows per option
    python -I tools/city_skyline.py mock    [--frames city:300,...]              # PNGs in shots/city/
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spike_a_layout as L  # noqa: E402

ROOT = L.ROOT
SHOTS_IN = ROOT / "build" / "scratch" / "road_shots"     # Altirra screenshots recorded with the traces
SHOTS_OUT = ROOT / "shots" / "city"
TRACES = ("city", "city_skyline")

VIS = 168
WIDTH = 342                     # Atari px per 512-px NES circle row (x' = 0..511 -> a = (2x'+1)//3 = 0..341)
EXACT_MAX = WIDTH - VIS         # 174: d = 0..173 exact... (d + 167 <= 341)
EXACT_MAX -= 1                  # 173
MARGIN = L.MARGIN
HZ_LINES = list(range(70, 83))
W0_NORMAL_MIN = 4 * 0x263 - 7 + L.VIS0                  # lo $63, fine 7: normal horizon window starts 2449..2488 (spec 7a)
EXT_LINES = list(range(83, 95))  # candidates for skyline extension lines


# ----------------------------------------------------------------------------- per-frame facts
def phase_of(rec) -> str:
    z = rec["zg"]
    lms = rec["hz_hi"] << 8 | rec["hz_lo"]
    if not z[0x34] & 0x80:
        return "normal"
    if lms < 0x2400:
        return "drift"
    if z[0x33] == 8:
        return "sky_drift"
    return "sky_rise"


def horizon_lines(rec) -> list[int]:
    """horizon lines + extension lines that continue the horizon LMS (same 192-px stride)."""
    nl = rec["nl"]
    w0 = nl[70]["pix0"]
    out = list(HZ_LINES)
    for Ln in EXT_LINES:
        if nl[Ln]["pix0"] == w0 + 192 * (Ln - 70):
            out.append(Ln)
        else:
            break
    return out


def load_frames(names=TRACES):
    for rec in L.frames(list(names)):
        rec["phase"] = phase_of(rec)
        rec["hl"] = horizon_lines(rec)
        rec["w0"] = rec["nl"][70]["pix0"] + L.VIS0
        rec["bv"] = L.unpack_bitmap(rec["bm"])
        yield rec


def content_extent(bv: np.ndarray, lo: int, hi: int) -> tuple[int, int]:
    nz = np.nonzero(bv[lo:hi])[0]
    return (lo + int(nz[0]), lo + int(nz[-1])) if len(nz) else (None, None)


def stats(out_json=None):
    ph = defaultdict(lambda: {"frames": 0, "w0": [10**9, -10**9], "x0": set(), "lms": set(), "dw": Counter(),
                              "hl_count": Counter(), "line_frames": 0, "line_frames_nonblank": 0,
                              "line_frames_seam_differs": 0, "frames_seam_differs": 0})
    prev = None
    first_bv = None
    for rec in load_frames():
        p = ph[f"{rec['trace']}:{rec['phase']}"]
        allp = ph[f"all:{rec['phase']}"]
        if first_bv is None:
            first_bv = rec["bv"]
        bv = rec["bv"]
        w0 = rec["w0"]
        lms = rec["hz_hi"] << 8 | rec["hz_lo"]
        seam_frame = False
        for q in (p, allp):
            q["frames"] += 1
            q["w0"] = [min(q["w0"][0], w0), max(q["w0"][1], w0)]
            q["x0"].add(w0 % 192)
            q["lms"].add(lms)
            q["hl_count"][len(rec["hl"])] += 1
        if prev is not None and prev["trace"] == rec["trace"] and prev["phase"] == rec["phase"]:
            for q in (p, allp):
                q["dw"][w0 - prev["w0"]] += 1
        for Ln in rec["hl"]:
            w = rec["nl"][Ln]["pix0"] + L.VIS0
            lin = bv[w:w + VIS]
            r, x = divmod(w, 192)
            cyl = bv[192 * r + (x + np.arange(VIS)) % 192]
            nb = bool(lin.any())
            sd = bool((lin != cyl).any())
            seam_frame |= sd
            for q in (p, allp):
                q["line_frames"] += 1
                q["line_frames_nonblank"] += nb
                q["line_frames_seam_differs"] += sd
        for q in (p, allp):
            q["frames_seam_differs"] += seam_frame
        prev = rec
    res = {}
    for k, q in sorted(ph.items()):
        dw = q["dw"]
        n = sum(dw.values())
        res[k] = {"frames": q["frames"], "w0_range": q["w0"], "distinct_x0": len(q["x0"]),
                  "lms_range": [f"${min(q['lms']):04X}", f"${max(q['lms']):04X}"], "distinct_lms": len(q["lms"]),
                  "horizon_lines_per_frame": dict(q["hl_count"]),
                  "dw_per_frame": {str(a): b for a, b in sorted(dw.items())},
                  "dw_mean": round(sum(a * b for a, b in dw.items()) / n, 3) if n else None,
                  "line_frames": q["line_frames"], "nonblank": q["line_frames_nonblank"],
                  "seam_differs_from_cylindrical": q["line_frames_seam_differs"],
                  "frames_with_seam_difference": q["frames_seam_differs"]}
    bv = first_bv
    mesa = content_extent(bv, 0, 192 * 40)
    sky = content_extent(bv, 192 * 40, 192 * 64)
    res["content"] = {"mesa_linear": mesa, "mesa_rows": [mesa[0] // 192, mesa[1] // 192],
                      "skyline_linear": sky, "skyline_rows": [sky[0] // 192, sky[1] // 192],
                      "skyline_cols_per_row": {r: [int(c[0]), int(c[-1])] for r in range(sky[0] // 192, sky[1] // 192 + 1)
                                               if len(c := np.nonzero(bv[192 * r:192 * r + 192])[0])}}
    print(json.dumps(res, indent=1))
    if out_json:
        Path(out_json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return res


# ----------------------------------------------------------------------------- layout options
class Circles:
    """One set (or two, offset 96) of circle rows over a content region, the realistic per-frame ROM rule:
    k0 = (w0 - S0) div 192, d = (w0 - S0) mod 192; line j -> circle k0 + j if within [kmin, kmax], else blank."""

    def __init__(self, s0: int, content: tuple[int, int], sets: int = 1, hold: bool = False):
        self.s0, self.sets, self.hold = s0, sets, hold
        lo, hi = content
        # per set offset: every k whose windows (any d) can touch the content
        self.krange = {}
        for off in (0, 96)[:sets]:
            b = s0 + off
            kmin = (lo - VIS - 192 - b) // 192 + 1
            while b + 192 * kmin + 191 + VIS <= lo:
                kmin += 1
            self.krange[off] = (kmin, (hi - b) // 192)
        self.kmin, self.kmax = self.krange[0]
        self.n_rows = sum(b - a + 1 for a, b in self.krange.values()) + 1     # + blank row

    def pick(self, w0: int, j: int) -> tuple[int | None, int]:
        """(circle start s or None = blank row, d = w - s for line j)."""
        rel = w0 - self.s0
        off = 0
        if self.sets == 2 and rel % 192 > EXACT_MAX:
            off = 96
        k0, d = divmod(rel - off, 192)
        if self.hold and d > EXACT_MAX:
            d = EXACT_MAX
        k = k0 + j
        kmin, kmax = self.krange[off]
        if not (kmin <= k <= kmax):
            return None, d
        return self.s0 + off + 192 * k, d


XS = np.arange(256)


def line_render(bv: np.ndarray, w: int, s: int | None, d: int):
    """(ideal, exact, nes) 2-bit values for screen x 0..255 (ideal valid on L.CMP)."""
    ideal = np.zeros(256, dtype=np.uint8)
    ideal[L.CMP] = bv[w + L.SCREEN_SRC[L.CMP]]
    if s is None:                                          # blank row
        nes = np.zeros(256, dtype=np.uint8)
        X = 0
        sx = w - d
    else:
        sx = s
        X = ((3 * d) >> 1) - MARGIN
        nes = bv[s + (2 * ((X + XS) & 511) + 1) // 3]
    # exact = an unlimited-width row with the same rounding (parity of d); d' = w - sx
    dd = w - sx
    Xe = ((3 * dd) >> 1) - MARGIN
    exact = bv[sx + (2 * (Xe + XS) + 1) // 3]
    return ideal, exact, nes


def region_of(w0: int) -> str:
    return "mesa" if w0 < 192 * 40 else "sky"


def default_options(bv: np.ndarray, normal_w0_min: int, sky_x_static: int) -> dict:
    mesa = content_extent(bv, 0, 192 * 40)
    sky = content_extent(bv, 192 * 40, 192 * 64)
    s0_m = min(normal_w0_min, W0_NORMAL_MIN) - 2         # prototype A alignment: normal windows at d = 2..41
    # skyline: centre the traced (static) skyline column in the exact range
    c = (sky_x_static - EXACT_MAX // 2) % 192
    s0_s = c
    opts = {}
    for name, sets, hold in (("A", 1, False), ("A-hold", 1, True), ("B", 2, False)):
        opts[name] = {"mesa": Circles(s0_m, mesa, sets, hold), "sky": Circles(s0_s, sky, sets, hold)}
    return opts


def frame_render(rec, opt: dict, lines=None):
    """115 x 256 arrays (2-bit values) ideal / exact / nes for the band; the option only on horizon lines."""
    bv = rec["bv"]
    ideal = np.zeros((115, 256), np.uint8)
    exact = np.zeros((115, 256), np.uint8)
    nes = np.zeros((115, 256), np.uint8)
    hl = rec["hl"] if lines is None else lines
    w0 = rec["w0"]
    reg = opt["sky" if rec["hz_hi"] >= 0x24 else "mesa"]
    for i, Ln in enumerate(L.BAND):
        w = rec["nl"][Ln]["pix0"] + L.VIS0
        if Ln in hl:
            s, d = reg.pick(w0, Ln - 70)
            ideal[i], exact[i], nes[i] = line_render(bv, w, s, d)
        else:
            ideal[i, L.CMP] = bv[w + L.SCREEN_SRC[L.CMP]]
            exact[i] = nes[i] = ideal[i]
    return ideal, exact, nes


# ----------------------------------------------------------------------------- sweeps (every drift / pan position)
def sweep_region(bv, circ: Circles, w0s, nlines: int) -> dict:
    err_frames = 0
    max_err = 0
    worst = None
    err_by_d = Counter()
    tot = 0
    for w0 in w0s:
        e = 0
        for j in range(nlines):
            w = w0 + 192 * j
            s, d = circ.pick(w0, j)
            _, exact, nes = line_render(bv, w, s, d)
            e += int(np.count_nonzero(exact[L.CMP] != nes[L.CMP]))
        tot += 1
        if e:
            err_frames += 1
            err_by_d[(w0 - circ.s0) % 192] += 1
            if e > max_err:
                max_err, worst = e, w0
    ds = sorted(err_by_d)
    gap = sum(v for d, v in err_by_d.items() if d > EXACT_MAX)
    return {"positions": tot, "positions_with_layout_error": err_frames, "max_err_px": max_err, "worst_w0": worst,
            "error_d_values": ds, "errors_in_gap_d174_191": gap, "errors_outside_gap": err_frames - gap}


def sweep(out_json=None):
    recs = list(load_frames())
    bv = recs[0]["bv"]
    normal = [r["w0"] for r in recs if r["phase"] == "normal"]
    rise = [r for r in recs if r["phase"] == "sky_rise"]
    xs = Counter(r["w0"] % 192 for r in rise)
    x_static = xs.most_common(1)[0][0]
    opts = default_options(bv, min(normal), x_static)
    res = {"x_static_skyline": x_static, "normal_w0": [min(normal), max(normal)]}
    # mesa drift: every window start from the normal maximum down to where the band is blank (13 lines)
    hi = max(normal)
    lo = min(r["w0"] for r in recs if r["phase"] == "drift")     # the drift ends at LMS < $2016 (switch to skyline)
    # skyline: every LMS state of the rise ($33 < 8, 19 lines) x every pan column (all 192 x offsets)
    rise_bases = sorted({r["w0"] for r in rise})
    for name, o in opts.items():
        m = sweep_region(bv, o["mesa"], range(lo, hi + 1), 13)
        sk = sweep_region(bv, o["sky"], [b + dx for b in rise_bases for dx in range(-96, 96)], 19)
        res[name] = {"mesa_drift": m, "skyline_pan": sk,
                     "rows": {"mesa": o["mesa"].n_rows, "sky": o["sky"].n_rows},
                     "s0": {"mesa": o["mesa"].s0, "sky": o["sky"].s0},
                     "k": {"mesa": [o["mesa"].kmin, o["mesa"].kmax], "sky": [o["sky"].kmin, o["sky"].kmax]}}
    res["skyline_rise_bases_w0"] = rise_bases
    print(json.dumps(res, indent=1))
    if out_json:
        Path(out_json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return res


# ----------------------------------------------------------------------------- CHR / rows
def circle_rows(bv, circ: Circles) -> list[np.ndarray]:
    rows = []
    offs = [0, 96][:circ.sets]
    for off in offs:
        for k in range(circ.krange[off][0], circ.krange[off][1] + 1):
            s = circ.s0 + off + 192 * k
            rows.append(bv[s + (2 * np.arange(512) + 1) // 3].astype(np.uint8))
    rows.append(np.zeros(512, np.uint8))                    # blank
    return rows


def count_tiles(rows: list[np.ndarray]) -> dict:
    n = len(rows)
    tr = (n + 7) // 8
    img = np.zeros((tr * 8, 512), np.uint8)
    for i, r in enumerate(rows):
        img[i] = r
    tiles = set()
    for ty in range(tr):
        for tx in range(64):
            tiles.add(img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes())
    return {"pixel_rows": n, "tile_rows": tr, "unique_tiles": len(tiles), "nametable_bytes": tr * 64}


def baseline_a_horizon_tiles() -> dict:
    """prototype A as built: horizon rows 96..108 (13 rows, 316 px), tile rows 12-13 of the 512-px nametable."""
    lay = L.Layout(["day", "night"])
    rows = L.build_rows(lay, L.BITMAP_BIN.read_bytes())
    tiles = set()
    for ty in (12, 13):
        for tx in range(64):
            tiles.add(rows[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes())
    return {"pixel_rows": 13, "tile_rows": 2, "unique_tiles": len(tiles), "row_width_nes_px": lay.width_hz}


def tiles(out_json=None):
    recs = list(load_frames(["city_skyline"]))
    bv = recs[0]["bv"]
    normal = [r["w0"] for r in recs if r["phase"] == "normal"]
    rise = [r for r in recs if r["phase"] == "sky_rise"]
    x_static = Counter(r["w0"] % 192 for r in rise).most_common(1)[0][0]
    opts = default_options(bv, min(normal), x_static)
    res = {"baseline_A_horizon": baseline_a_horizon_tiles()}
    for name in ("A", "B"):
        o = opts[name]
        res[name] = {"mesa": count_tiles(circle_rows(bv, o["mesa"])), "sky": count_tiles(circle_rows(bv, o["sky"]))}
        # tiles the swap has to upload: skyline tiles not already in the mesa set
        mt = set(); st = set()
        for rows, acc in ((circle_rows(bv, o["mesa"]), mt), (circle_rows(bv, o["sky"]), st)):
            n = len(rows); tr = (n + 7) // 8
            img = np.zeros((tr * 8, 512), np.uint8)
            for i, r in enumerate(rows):
                img[i] = r
            for ty in range(tr):
                for tx in range(64):
                    acc.add(img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes())
        new = len(st - mt)
        res[name]["swap_to_skyline"] = {"new_tiles": new, "chr_bytes": 16 * new,
                                        "nametable_bytes": res[name]["sky"]["nametable_bytes"],
                                        "total_vram_bytes": 16 * new + res[name]["sky"]["nametable_bytes"]}
    print(json.dumps(res, indent=1))
    if out_json:
        Path(out_json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return res


# ----------------------------------------------------------------------------- mock PNGs
def colours(rec, a2n, nes_rgb):
    """per band line: NES RGB of the 4 colour values (bitmap values 0..3 -> COLBK, PF0, PF1, PF2)."""
    out = np.zeros((115, 4, 3), np.uint8)
    for i, Ln in enumerate(L.BAND):
        e = rec["nl"][Ln]
        regs = np.array([e["colbk"], e["colpf0"], e["colpf1"], e["colpf2"]]) >> 1
        out[i] = nes_rgb[a2n[regs]]
    return out


def to_rgb(vals, col):
    return col[np.arange(115)[:, None], vals]


def atari_panel(rec):
    p = SHOTS_IN / f"{rec.get('shot') or ''}.png"
    if not rec.get("shot") or not p.exists():
        return None
    from PIL import Image
    a = np.asarray(Image.open(p).convert("RGB"))
    crop = a[70 - 16:185 - 16, 0:336]                       # rows = beam - 16, x = 2p - 24 (p 12..179)
    out = np.zeros((115, 256, 3), np.uint8)
    xs = np.arange(256)
    m = L.CMP
    out[:, m] = crop[:, 2 * L.SCREEN_SRC[m]]
    return out


def mock(spec: str):
    from PIL import Image, ImageDraw
    SHOTS_OUT.mkdir(parents=True, exist_ok=True)
    want = defaultdict(lambda: defaultdict(list))         # trace -> frame -> [pan dx]; "trace:i+dx" = SYNTHETIC pan
    for t in spec.split(","):
        tr, i = t.split(":")
        i, _, dx = i.partition("+")
        want[tr][int(i)].append(int(dx or 0))
    nes_rgb, a2n = L.palette_maps()
    recs_all = list(load_frames())
    bv0 = recs_all[0]["bv"]
    normal = [r["w0"] for r in recs_all if r["phase"] == "normal"]
    rise = [r for r in recs_all if r["phase"] == "sky_rise"]
    x_static = Counter(r["w0"] % 192 for r in rise).most_common(1)[0][0]
    opts = default_options(bv0, min(normal), x_static)
    shot_of = {}
    for tr in TRACES:
        doc = L.load(ROOT / "tests" / "data" / f"road_trace_{tr}.json.gz")
        for f in doc["frames"]:
            if f.get("shot"):
                shot_of[(tr, f["i"])] = f["shot"]
    summary = []
    jobs = []
    for rec0 in recs_all:
        for dx in want.get(rec0["trace"], {}).get(rec0["i"], []):
            if not dx:
                jobs.append((rec0, 0))
                continue
            rec = dict(rec0)                                    # synthetic horizon pan (steering not traced)
            rec["nl"] = {k: dict(v) for k, v in rec0["nl"].items()}
            for Ln in rec["hl"]:
                rec["nl"][Ln]["pix0"] += dx
            rec["w0"] += dx
            jobs.append((rec, dx))
    for rec, dx in jobs:
        rec["shot"] = None if dx else shot_of.get((rec["trace"], rec["i"]))
        col = colours(rec, a2n, nes_rgb)
        ideal, exact, nes_a = frame_render(rec, opts["A"])
        _, _, nes_h = frame_render(rec, opts["A-hold"])
        _, _, nes_b = frame_render(rec, opts["B"])
        panels = []
        labels = []
        ap = atari_panel(rec)
        if ap is not None:
            panels.append(ap); labels.append("Atari screenshot")
        panels.append(to_rgb(ideal, col)); labels.append("model 1.5x (NES colours)")
        for nm, v in (("A one set", nes_a), ("A-hold", nes_h), ("B two sets", nes_b)):
            img = to_rgb(v, col)
            diff = (v != exact)
            diff[:, ~L.CMP] = False
            img = img.copy()
            img[diff] = (255, 0, 255)
            panels.append(img); labels.append(f"{nm}: {int(diff.sum())} px")
        gap = np.full((115, 4, 3), 255, np.uint8)
        row = np.concatenate(sum([[p, gap] for p in panels], [])[:-1], axis=1)
        big = Image.fromarray(row).resize((row.shape[1] * 2, row.shape[0] * 2), Image.NEAREST)
        canvas = Image.new("RGB", (big.width, big.height + 28), (255, 255, 255))
        canvas.paste(big, (0, 28))
        dr = ImageDraw.Draw(canvas)
        reg = opts["A"]["sky" if rec["hz_hi"] >= 0x24 else "mesa"]
        d = (rec["w0"] - reg.s0) % 192
        syn = f"  SYNTHETIC pan {dx:+d} px" if dx else ""
        dr.text((4, 2), f"{rec['trace']} frame {rec['i']}{syn}  phase {rec['phase']}  LMS ${rec['hz_hi']:02X}{rec['hz_lo']:02X} "
                         f"fine {rec['hz_fine']}  w0 {rec['w0']} (x {rec['w0'] % 192})  d {d}  horizon lines {len(rec['hl'])}"
                         f"  (magenta = layout error vs unlimited row; beam 70-184)", fill=(0, 0, 0))
        x = 0
        for p, lab in zip(panels, labels):
            dr.text((x * 2 + 4, 15), lab, fill=(0, 0, 0))
            x += 256 + 4
        out = SHOTS_OUT / f"city_{rec['trace']}_{rec['i']:05d}{f'_pan{dx:+d}' if dx else ''}.png"
        canvas.save(out)
        summary.append({"png": str(out.relative_to(ROOT)), "phase": rec["phase"], "d": d,
                        "err_A": int(((nes_a != exact)[:, L.CMP]).sum()), "err_A_hold": int(((nes_h != exact)[:, L.CMP]).sum()),
                        "err_B": int(((nes_b != exact)[:, L.CMP]).sum()),
                        "rounding_px_vs_ideal": int(((exact != ideal)[:, L.CMP]).sum())})
        print(json.dumps(summary[-1]))
    (ROOT / "tests" / "data" / "city_mock.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("stats", "sweep", "tiles", "mock"))
    ap.add_argument("--json", type=Path)
    ap.add_argument("--frames", default="city:300,city:314,city:340,city:372,city_skyline:300,city_skyline:500,city_skyline:700,city_skyline:700+95")
    a = ap.parse_args()
    if a.cmd == "stats":
        stats(a.json)
    elif a.cmd == "sweep":
        sweep(a.json)
    elif a.cmd == "tiles":
        tiles(a.json)
    else:
        mock(a.frames)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
