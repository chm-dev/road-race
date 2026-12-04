#!/usr/bin/env python3
"""Stage 3: NES-relevant road numbers from the road traces + the validated model (spec 7f).

Per displayed line (beam 70-184) and frame, from road_model.decode on the traced DLI state:
  - bitmap rows used (row of the first/last visible pixel), canonical row per line, wrap into the
    next row (and whether a cylindrical wrap inside the same row would show the same pixels)
  - X offset = first displayed pixel - 192 * canonical row; range, distinct values, odd values
    (half NES pixels at 1.5x), HSCROL values
  - jump-back line pair (beam 101-102): copy rows vs the rows it replaces
  - from the --shots RAM dumps: player/missile objects and NES sprites (8 px, 1.5x) per scanline
  - marking variants (assets/atari/extracted/road_markings.json)

    python -I tools/road_stats.py tests/data/road_trace_*.json.gz --shots build/scratch/road_shots --out tests/data/road_stats.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import road_model as rm  # noqa: E402
from road_validate import base_memory, bitmap_at, load  # noqa: E402

VIS0, VIS1 = 12, 180          # wide-playfield pixels visible in Altirra's 336-px frame (x = 2p - 24)


def pix(bm: bytes, d: int) -> int:
    if not 0 <= d < 0x8000:
        return -1
    return (bm[d // 4] >> (6 - 2 * (d % 4))) & 3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("traces", nargs="+", type=Path)
    ap.add_argument("--shots", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    rows_by_line: dict[int, Counter] = defaultdict(Counter)
    pix0_by_line: dict[int, list] = defaultdict(list)
    hs_vals = Counter()
    wrap_lines = 0
    wrap_differs = 0
    wrap_diff_lines = Counter()
    wrap_diff_max = Counter()
    hz_total = hz_periodic = 0
    jump_same = jump_total = 0
    n_frames = 0
    dl_changes = Counter()
    per_scn = {}
    for p in args.traces:
        doc = load(p)
        base = base_memory(doc)
        prev_dl = None
        for f in doc["frames"]:
            n_frames += 1
            zg = bytes.fromhex(f["zg"])
            zd = bytearray(zg)
            dd = bytes.fromhex(f["zd_diff"])
            for k in range(0, len(dd), 2):
                zd[dd[k]] = dd[k + 1]
            dl = bytes.fromhex(f["dl"])
            if prev_dl is not None:
                dl_changes["even" if not zg[0x2F] & 0x80 else "odd"] += sum(1 for a, b in zip(dl, prev_dl) if a != b)
            prev_dl = dl
            m = bytearray(base); m[0:0x100] = zd
            m[0x0A00:0x0AF0] = dl; m[0x74A6:0x750F] = bytes.fromhex(f["hs"])
            bm = bitmap_at(doc, f)
            m[0x2000:0x4000] = bm
            g = rm.vbi_state(m)
            out, _ = rm.decode(m, zd[0x07], g)
            for ln in range(70, 185):
                rec = out[ln]
                s = rm.source(rec)
                p0 = s["pix0"]
                pix0_by_line[ln].append(p0)
                hs_vals[rec["HSCROL"] & 15] += 1
                rc = (p0 + (VIS0 + VIS1) // 2) // 192          # row under the centre of the visible window
                rows_by_line[ln][rc] += 1
                if (p0 + VIS0) // 192 != rc or (p0 + VIS1 - 1) // 192 != rc:
                    wrap_lines += 1
                    # cylindrical alternative: wrap inside row rc
                    diff = 0
                    for q in range(VIS0, VIS1):
                        d = p0 + q
                        if d // 192 != rc:
                            if pix(bm, d) != pix(bm, rc * 192 + d % 192):
                                diff += 1
                    if diff:
                        wrap_differs += 1
                        wrap_diff_lines[ln] += 1
                        wrap_diff_max[ln] = max(wrap_diff_max[ln], diff)
                if ln < 83:
                    hz_total += 1
                    hz_periodic += all(pix(bm, p0 + q) == pix(bm, p0 + q + 24) for q in range(VIS0, VIS1 - 24))
                if ln in (101, 102):
                    # jump-back pair: compare with the natural rows (previous pair + 2 rows)
                    jump_total += 1
                    # natural window: previous pair + 2 rows, shifted by the position difference p8 - p9
                    p_cur = m[0x750D - (ln - 83)] ^ 0xF0
                    p_prev = m[0x750D - (ln - 2 - 83)] ^ 0xF0
                    nat0 = rm.source(out[ln - 2])["pix0"] + 384 + p_prev - p_cur
                    same = all(pix(bm, p0 + q) == pix(bm, nat0 + q) for q in range(VIS0, VIS1))
                    jump_same += same
        per_scn[doc["scenario"]] = len(doc["frames"])
    canon = {ln: rows_by_line[ln].most_common(1)[0][0] for ln in rows_by_line}
    rows_used = sorted({r for ln in rows_by_line for r in rows_by_line[ln]})
    offs = {ln: [p0 - 192 * canon[ln] for p0 in pix0_by_line[ln]] for ln in pix0_by_line}
    road_offs = [o for ln in range(83, 185) for o in offs[ln]]
    hor_offs = [o for ln in range(70, 83) for o in offs[ln]]
    per_line_range = {ln: [min(offs[ln]), max(offs[ln])] for ln in offs}
    med = {ln: sorted(v)[len(v) // 2] for ln, v in pix0_by_line.items()}
    shifts = [p0 - med[ln] for ln in range(83, 185) for p0 in pix0_by_line[ln]]
    hshifts = [p0 - med[ln] for ln in range(70, 83) for p0 in pix0_by_line[ln]]
    res = {
        "frames": n_frames, "scenarios": per_scn,
        "bitmap_rows_used": [rows_used[0], rows_used[-1], len(rows_used)],
        "rows_per_line_max": max(len(c) for c in rows_by_line.values()),
        "canonical_row_by_line": {str(ln): canon[ln] for ln in sorted(canon)},
        "road_offset_range": [min(road_offs), max(road_offs)], "road_offset_distinct": len(set(road_offs)),
        "road_offset_odd_fraction": round(sum(o & 1 for o in road_offs) / len(road_offs), 4),
        "horizon_offset_range": [min(hor_offs), max(hor_offs)], "horizon_offset_distinct": len(set(hor_offs)),
        "horizon_offset_odd_fraction": round(sum(o & 1 for o in hor_offs) / len(hor_offs), 4),
        "road_shift_vs_line_median_range": [min(shifts), max(shifts)],
        "road_shift_distinct": len(set(shifts)),
        "horizon_shift_vs_line_median_range": [min(hshifts), max(hshifts)],
        "pix0_odd_fraction_road": round(sum(pix0_by_line[ln][k] & 1 for ln in range(83, 185) for k in range(len(pix0_by_line[ln]))) / max(1, len(shifts)), 4),
        "per_line_offset_range": {str(k): v for k, v in sorted(per_line_range.items())},
        "hscrol_histogram": dict(sorted(hs_vals.items())),
        "visible_window_wraps_into_next_row": wrap_lines,
        "wraps_where_cylindrical_differs": wrap_differs,
        "wrap_differs_by_line": dict(sorted(wrap_diff_lines.items())),
        "wrap_differs_max_pixels_by_line": dict(sorted(wrap_diff_max.items())),
        "horizon_lines_24px_periodic": [hz_periodic, hz_total],
        "road_source_span_px_by_line_max": max(max(v) - min(v) + (VIS1 - VIS0) for ln, v in pix0_by_line.items() if ln >= 83),
        "jump_back_pair_same_as_natural_rows": [jump_same, jump_total],
        "dl_bytes_changed_per_frame_total": dict(dl_changes),
    }
    if args.shots:
        res["objects"] = objects_per_line(args.shots)
    mk = rm.ROOT / "assets" / "atari" / "extracted" / "road_markings.json"
    if mk.exists():
        res["marking_variants"] = json.loads(mk.read_text())["distinct_variants"]
    for k, v in res.items():
        if k not in ("canonical_row_by_line", "per_line_offset_range"):
            print(f"{k}: {v}")
    if args.out:
        args.out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return 0


def objects_per_line(shotdir: Path) -> dict:
    """Objects and NES sprites per scanline in the --shots frames (RAM dump at the end of the road band)."""
    mult = {0: 1, 1: 2, 2: 1, 3: 4}
    worst = Counter()
    worst_obj = Counter()
    worst_ex = [0, None, None, None]
    nshots = 0
    for gpath in sorted(shotdir.glob("*_gtia.json")):
        tag = gpath.name[:-len("_gtia.json")]
        ram = (shotdir / f"{tag}_ram.bin").read_bytes()
        gj = json.loads(gpath.read_text())
        g0 = {k: int(str(v).lstrip("$"), 16) for k, v in gj["g0"].items()}
        m = bytearray(ram) + bytearray(0x4000)
        seed = dict(g0); seed.update(rm.vbi_state(m))
        out, writes = rm.decode(m, ram[0x07], seed)
        nshots += 1
        state = dict(seed)
        wi = 0
        writes = sorted(writes, key=lambda t: t[1])
        for ln in range(70, 185):
            while wi < len(writes) and writes[wi][1] <= ln:
                state[writes[wi][0]] = writes[wi][2]; wi += 1
            spans = []        # (name, x0, x1) in Atari colour clocks
            for k, (gr, hp, sz) in enumerate(((ram[0x0C00 + ln], state["HPOSP0"], state["SIZEP0"]),
                                              (ram[0x0D00 + ln], state.get("HPOSP1", 0), state["SIZEP1"]),
                                              (ram[0x0E00 + ln], state["HPOSP2"], state["SIZEP2"]),
                                              (ram[0x0F00 + ln], state["HPOSP3"], state["SIZEP3"]))):
                if gr:
                    w = mult[sz & 3]
                    bits = [b for b in range(8) if gr >> (7 - b) & 1]
                    spans.append((("car_or_horizon_obj" if k < 2 else "traffic"), hp + bits[0] * w, hp + (bits[-1] + 1) * w, hp))
            mg = ram[0x0B00 + ln]
            for mi in range(4):
                if (mg >> (2 * mi)) & 3:
                    w = mult[(state["SIZEM"] >> (2 * mi)) & 3]
                    hp = state[f"HPOSM{mi}"]
                    spans.append(("roadside", hp, hp + 2 * w, -1))
            spans = [(n, max(x0, 0x20), min(x1, 0xE0), hp) for n, x0, x1, hp in spans if x1 > 0x20 and x0 < 0xE0]
            # P0+P1 (player car) and P2+P3 (traffic car) are overlaid pairs at one HPOS: one object each
            # (2 Atari colours fit one 3-colour NES sprite palette); M0-M3 = one roadside object
            grp: dict = {}
            for name, x0, x1, hp in spans:
                key = name if name == "roadside" else (name, hp)
                if key in grp:
                    grp[key][1] = min(grp[key][1], x0); grp[key][2] = max(grp[key][2], x1)
                else:
                    grp[key] = [name, x0, x1]
            groups = list(grp.values())
            sprites = sum(math.ceil((x1 - x0) * 1.5 / 8) for _, x0, x1 in groups)
            if sprites > worst_ex[0]:
                worst_ex[:] = [sprites, tag, ln, [[k, x0, x1, math.ceil((x1 - x0) * 1.5 / 8)] for k, x0, x1 in groups]]
            worst[ln] = max(worst[ln], sprites)
            worst_obj[ln] = max(worst_obj[ln], len(groups))
    return {"shots": nshots, "max_nes_sprites_per_line": max(worst.values()) if worst else 0,
            "max_objects_per_line": max(worst_obj.values()) if worst_obj else 0,
            "worst_lines": dict(worst.most_common(6)),
            "worst_example [sprites, shot, line, [kind, hpos0, hpos1, nes_sprites]]": worst_ex}


if __name__ == "__main__":
    raise SystemExit(main())
