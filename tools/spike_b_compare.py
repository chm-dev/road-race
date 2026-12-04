#!/usr/bin/env python3
"""Stage 3 prototype B: NES screenshots vs the validated model's render, resampled to 252 px.

    python -I tools/spike_b_compare.py [--shots tests/data/spike_b_shots.json] [--json tests/data/spike_b_compare.json]

For each screenshot (tests/spike_b/measure.mjs) and the stream frame it shows:
  reference  = road_model render of that trace frame (horizon beam 70-82 + road 83-184), NES columns 2..253 by the
               D15 rule, every Atari colour mapped to its NES colour (tests/data/palette_map.json) and shown with
               Mesen's palette RGB.  Objects (P/M graphics) are not part of the prototype and not in the reference.
  intended   = what prototype B is designed to draw: the road tiles replaced by their codebook tile (k-medoids,
               tools/spike_b_gen.py), line colours by attribute-row group, horizon exact.
Mismatch classes (pixels):
  tile       intended pixel class (ground / line / road) differs from the reference class: tile quantisation
  colour     same class, different colour: band colours on a 16-px attribute grid (3 groups), PF0/PF1 merged
  render     screenshot differs from the intended picture: rows not yet updated (VRAM budget deferral) or a bug
Writes tests/data/spike_b_compare.json and shots/spike_b/cmp_<shot>.png (reference | screenshot | diff).
"""

from __future__ import annotations

import argparse
import json
import pickle
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spike_b_road as sb  # noqa: E402
import spike_b_gen as sg  # noqa: E402

ROOT = sb.ROOT
Y0_NES = 63                 # beam 70 -> NES line 63


def align(sh, f, frames, cache, a2n, rgb) -> int:
    """A motion screenshot can be one frame off the recorded index (the pause lands between frame_wait and the
    end of the frame).  The horizon is drawn exactly and never deferred, so it tags the frame: among f-1, f, f+1
    take the one whose horizon (lines 63-75, line colours as the NES draws them) matches the screenshot; ties keep f."""
    img = np.asarray(Image.open(ROOT / sh["file"]).convert("RGB")).astype(np.int32)[Y0_NES:Y0_NES + 13]
    best = None
    for g in (f, f - 1, f + 1):
        if not 0 <= g < len(frames) or frames[g][0] != frames[f][0]:
            continue
        scn, k = frames[g][0], frames[g][1]
        if scn not in cache:
            cache[scn] = sb.load_scn(scn)
        pix0, cols, meta, bmid, bms = cache[scn]
        vals = sb.render(pix0[k][:13], sb.unpack(bms[bmid[k]]))
        hz = np.array([a2n[c >> 1] for c in cols[k][0]])
        m = int(np.any(img != rgb[hz[vals]], axis=2)[:, sb.VIS].sum())
        if best is None or m < best[0]:
            best = (m, g)
    return best[1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shots", type=Path, default=ROOT / "tests/data/spike_b_shots.json")
    ap.add_argument("--json", type=Path, default=ROOT / "tests/data/spike_b_compare.json")
    args = ap.parse_args()
    st = pickle.loads((sb.SCR / "gen_state.pkl").read_bytes())
    codes = st["codes"]
    grp = st["grp"]
    frames = st["frames"]                          # stream index -> (scn, k, sid, ph, odd)
    a2n, nes_rgb = sg.nes_map()
    rgb = np.array(nes_rgb, np.int32)
    mk = sb.marking_bitmaps()
    base_lin = mk[0]
    cache = {}
    cm = sb.cost_matrix(1)
    attr_of_line = [(74 + i) // 16 - 4 for i in range(102)]
    shots = json.loads(args.shots.read_text())
    out = []
    tot = {"tile": 0, "colour": 0, "render": 0, "total": 0, "pixels": 0}
    for sh in shots:
        f = sh["frame"]
        if sh["kind"] == "motion":
            f = align(sh, f, frames, cache, a2n, rgb)
        scn, k, sid, ph, odd = frames[f]
        if scn not in cache:
            cache[scn] = sb.load_scn(scn)
        pix0, cols, meta, bmid, bms = cache[scn]
        lin = sb.unpack(bms[bmid[k]])
        col = cols[k]                                # (115, 4)
        # ---- reference (Atari values per pixel, 115 lines x 256)
        vals = sb.render(pix0[k], lin)               # lines 70..184
        ref_nes = np.zeros((115, 256), np.int32)
        for i in range(115):
            ref_nes[i] = np.array([a2n[c >> 1] for c in col[i]])[vals[i]]
        ref_cls = sg.MERGE[vals].astype(np.int32)    # 1 ground, 2 line, 3 road (road lines only)
        # ---- intended
        exact = sb.screen_road(pix0[k, 13:], lin)    # (104, 256), rows 0-1 hidden
        tb = sg.merged_tiles(exact)
        q = np.empty_like(tb)
        for r in range(13):
            for c in range(32):
                d = sb.tdist(codes, tb[r, c], cm)    # distance of the exact tile to every code
                q[r, c] = codes[int(np.argmin(d))]
        qi = q.reshape(13, 32, 8, 8).transpose(0, 2, 1, 3).reshape(104, 256)[2:]   # 102 road lines
        int_nes = ref_nes.copy()
        hz = [a2n[c >> 1] for c in col[0]]             # horizon: one backdrop (sky of line 70) + PF0-PF2
        for i in range(13):
            int_nes[i] = np.array(hz)[vals[i]]
        g_line = {}
        for g in range(3):
            ls = [a2n[col[13 + i, 2] >> 1] for i in range(102) if grp[attr_of_line[i]] == g]
            g_line[g] = max(set(ls), key=ls.count)
        ground, road = a2n[col[13, 0] >> 1], a2n[col[13, 3] >> 1]
        for i in range(102):
            lc = g_line[grp[attr_of_line[i]]]
            int_nes[13 + i] = np.array([0, ground, lc, road])[qi[i]]
        int_cls = ref_cls.copy()
        int_cls[13:] = qi
        # ---- screenshot
        img = np.asarray(Image.open(ROOT / sh["file"]).convert("RGB")).astype(np.int32)
        shot = img[Y0_NES:Y0_NES + 115]
        vis = np.zeros((115, 256), bool); vis[:, sb.VIS] = True
        ref_rgb = rgb[ref_nes]; int_rgb = rgb[int_nes]
        neq = lambda a, b: np.any(a != b, axis=2)
        m_total = neq(shot, ref_rgb) & vis
        m_tile = (int_cls != ref_cls) & vis
        m_tile[:13] = False
        m_colour = (~m_tile) & neq(int_rgb, ref_rgb) & vis
        m_render = neq(shot, int_rgb) & vis
        r = {"shot": sh["file"], "kind": sh["kind"], "frame": f, "scn": scn, "trace_frame": int(k),
             "total": int(m_total.sum()), "tile": int(m_tile.sum()), "colour": int(m_colour.sum()),
             "render": int(m_render.sum()), "render_lines": sorted({int(y) + Y0_NES for y in np.nonzero(m_render.any(1))[0]})[:20],
             "pixels": int(vis.sum())}
        out.append(r)
        for kk in tot:
            tot[kk] += r[kk] if kk in r else 0
        print(f"{Path(sh['file']).name:16s} frame {f:5d} ({scn} {k:4d}): total {r['total']:5d}  tile {r['tile']:4d}  "
              f"colour {r['colour']:5d}  render {r['render']:5d}")
        diff = np.zeros((115, 256, 3), np.uint8)
        diff[m_tile] = (255, 0, 0); diff[m_colour] = (255, 255, 0); diff[m_render] = (0, 255, 255)
        both = np.concatenate([ref_rgb.astype(np.uint8), np.full((115, 4, 3), 255, np.uint8), shot.astype(np.uint8),
                               np.full((115, 4, 3), 255, np.uint8), diff], 1)
        Image.fromarray(both).resize((both.shape[1] * 2, both.shape[0] * 2), Image.NEAREST).save(
            ROOT / "shots" / "spike_b" / f"cmp_{Path(sh['file']).stem}.png")
    n = len(out)
    summary = {"shots": n, "per_shot_mean": {k: round(v / n, 1) for k, v in tot.items()},
               "max_total": max(r["total"] for r in out), "max_tile": max(r["tile"] for r in out),
               "max_render": max(r["render"] for r in out), "results": out}
    args.json.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
