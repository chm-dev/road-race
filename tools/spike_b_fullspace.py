#!/usr/bin/env python3
"""Stage 3 prototype B: numbers over the FULL road state space (not only the traces).

    python -I tools/spike_b_fullspace.py [--step 1] [--json tests/data/spike_b_fullspace.json]

State space (validated model, tools/spike_b_road.py shapes): 367 shapes (rel_k over every $5E x $60), each over its
valid p_0 range (the Atari window is exactly C_L - p_k there), x 16 marking phases.  Screen layout X = 0 (p_0 in the
nametable, as prototype B).  Reports: exact states, unique exact 8x8 tiles (merged NES classes), per-row distinct
keys (ROM of the key lookup), and the pixel error of the trace-trained 128-tile codebook on unseen states.
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spike_b_road as sb  # noqa: E402
import spike_b_gen as sg  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--step", type=int, default=1, help="p_0 step (1 = every value)")
    ap.add_argument("--phases", default="0,5,10", help="marking phases rendered for the tile/error counts")
    ap.add_argument("--json", type=Path, default=sb.ROOT / "tests/data/spike_b_fullspace.json")
    args = ap.parse_args()
    d = np.load(sb.SCR / "shapes.npz")
    rel, valid, C = d["rel"], d["valid"], d["C"]
    mk = sb.marking_bitmaps()
    st = pickle.loads((sb.SCR / "gen_state.pkl").read_bytes())
    codes = st["codes"].astype(np.uint8)
    cm = sb.cost_matrix(1)
    phases = [int(x) for x in args.phases.split(",")]
    widths = [int(b - a + 1) for a, b in valid]
    res = {"shapes": int(len(rel)), "valid_p0_width": {"min": min(widths), "max": max(widths), "sum": sum(widths)},
           "exact_states_no_markings": sum(widths), "exact_states_with_16_phases": 16 * sum(widths)}
    tiles: dict[bytes, int] = {}
    keys = [set() for _ in range(13)]
    keys_m = [set() for _ in range(13)]
    mrow = np.array(st["mrow"])                  # (16 phases, 13 rows) marking key
    err, n_img = [], 0
    vm = sb.vis_mask()
    for s in range(len(rel)):
        a, b = valid[s]
        for p0 in range(a, b + 1, args.step):
            p = p0 + rel[s]
            for t in range(13):
                kp = tuple(int(p[k]) for k in sg.PAIRS[t])
                keys[t].add(kp)
                for m in set(mrow[:, t].tolist()):
                    keys_m[t].add(kp + (m,))
            for ph in phases:
                img = sg.merged_tiles(sb.screen_road(C - np.repeat(p, 2), mk[ph]))
                e = 0
                for r in range(13):
                    for c in range(32):
                        kk = img[r, c].tobytes()
                        if kk not in tiles:
                            dist = sb.tdist(codes, img[r, c], cm)
                            j = int(np.argmin(dist))
                            tiles[kk] = int(((codes[j] != img[r, c]) & vm[r, c]).sum())
                        e += tiles[kk]
                err.append(e)
                n_img += 1
    err = np.array(err)
    res.update({"images_rendered": n_img, "phases_rendered": phases, "p0_step": args.step,
                "unique_exact_tiles": len(tiles),
                "codebook128_err_px_per_frame": {"mean": round(float(err.mean()), 1), "p95": int(np.percentile(err, 95)),
                                                 "max": int(err.max())},
                "row_keys_no_markings": [len(k) for k in keys],
                "row_keys_total_no_markings": sum(len(k) for k in keys),
                "row_keys_with_markings": [len(k) for k in keys_m],
                "row_keys_total_with_markings": sum(len(k) for k in keys_m),
                "lookup_rom_bytes_est": 4 * sum(len(k) for k in keys_m)})   # 4-byte entries, index and patterns not counted
    print(json.dumps(res, indent=1))
    args.json.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
