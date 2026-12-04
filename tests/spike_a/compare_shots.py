#!/usr/bin/env python3
"""Compare prototype A Mesen screenshots (tests/spike_a/measure_a.mjs shots) with the validated model.

Per screenshot shots/spike_a/f<n>.png (stream frame n -> trace frame via tests/spike_a/gen/spk_index.json):
  ideal   model render (road_model decode + traced bitmap), every Atari colour mapped to its nearest NES colour,
          resampled to 252 px with the D15 rule (x = 2 + (3k >> 1)), band lines 63-177 (beam 70-184)
  nespal  same geometry, NES palette rules of the prototype (backdrop = sky, 4 BG palettes, attribute zones)
  emu     host emulation of what the kernel shows (nametable rows, a0 -> scroll X with floor rounding,
          marking variant rows): must equal the screenshot
Classes: screenshot vs emu (kernel/PPU errors, expect 0); emu vs nespal = half-pixel rounding (odd a0 only);
nespal vs ideal = palette/attribute limits (dusk sky ramp, band colours per attribute zone).
Also checks jk[51]/jh read back from RAM against the model.

    python -I tests/spike_a/compare_shots.py [n ...]    (default: every f*.png) -> tests/data/spike_a_shots.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import spike_a_layout as L  # noqa: E402

SHOTS = ROOT / "shots" / "spike_a"


def main() -> int:
    idx = json.loads((L.GEN / "spk_index.json").read_text())
    names = idx["traces"]
    zones = idx["zones"]
    want = [int(a) for a in sys.argv[1:]] or sorted(int(p.stem[1:]) for p in SHOTS.glob("f*.png"))
    lay = L.Layout(names)
    nes_rgb, a2n = L.palette_maps()
    rows = L.build_rows(lay, L.BITMAP_BIN.read_bytes())
    targets = {(idx["frames"][n]["trace"], idx["frames"][n]["i"]): n for n in want}
    res = {}
    for rec in L.frames(names):
        key = (rec["trace"], rec["i"])
        if key not in targets:
            continue
        n = targets[key]
        meta = json.loads((SHOTS / f"f{n}.json").read_text())
        pal = L.frame_palette(rec, a2n, zones)
        ideal, nespal, emu = L.render_frame(lay, rows, rec, pal, zones, a2n)
        shot = np.asarray(Image.open(SHOTS / f"f{n}.png").convert("RGB"))
        band = shot[63:178].astype(np.int16)
        rgb = lambda a: nes_rgb[np.clip(a, 0, 63)].astype(np.int16)  # noqa: E731
        cmp = L.CMP
        neq = lambda a, b: np.any(a != b, axis=2)  # noqa: E731
        d_emu_all = neq(band, rgb(emu))                          # whole 256 px
        d_emu = d_emu_all[:, cmp]
        d_ideal = neq(band[:, cmp], rgb(ideal)[:, cmp])
        d_round = neq(rgb(emu)[:, cmp], rgb(nespal)[:, cmp])
        d_pal = neq(rgb(nespal)[:, cmp], rgb(ideal)[:, cmp])
        odd_lines = [i for i, b in enumerate(L.BAND) if lay.a0(rec, b) & 1]
        round_on_even = int(d_round[[i for i in range(115) if i not in odd_lines]].sum())
        jk_model = idx["frames"][n]["jk"]
        r = {"trace": rec["trace"], "i": rec["i"], "odd_frame": rec["odd"], "phase": idx["frames"][n]["phase"],
             "nframe_ram": meta["nframe"], "free_running": bool(meta.get("free_running")),
             "jk_ok": None if meta["jk"] is None else meta["jk"] == jk_model,
             "jh_ok": None if meta["jh"] is None else meta["jh"] == idx["frames"][n]["jh"],
             "err": meta["err"], "pixels": int(cmp.sum()) * 115,
             "screenshot_vs_emu": int(d_emu.sum()), "screenshot_vs_emu_margins_x0_1_254_255": int(d_emu_all.sum() - d_emu.sum()),
             "screenshot_vs_ideal": int(d_ideal.sum()),
             "class_half_pixel_rounding": int(d_round.sum()), "rounding_on_even_a0_lines": round_on_even,
             "lines_odd_a0": len(odd_lines), "class_palette_attribute": int(d_pal.sum())}
        bad_lines = sorted({L.BAND[i] for i in range(115) if d_pal[i].any()})
        r["palette_class_lines"] = bad_lines[:12] + (["..."] if len(bad_lines) > 12 else [])
        res[n] = r
        # side by side: ideal | screenshot | difference (red = mismatch)
        im = np.zeros((115, 256 * 3 + 8, 3), dtype=np.uint8)
        im[:, :256] = rgb(np.where(ideal < 0, 0x0F, ideal))
        im[:, 260:516] = band
        diff = np.zeros((115, 256, 3), dtype=np.uint8)
        dd = np.zeros((115, 256), dtype=bool); dd[:, cmp] = d_ideal
        diff[dd] = (255, 0, 0)
        diff[~dd] = band[~dd] // 3
        im[:, 520:776] = diff
        Image.fromarray(im).resize((im.shape[1] * 2, 230), Image.NEAREST).save(SHOTS / f"cmp_f{n}.png")
        print(f"f{n} {rec['trace']}:{rec['i']} vs emu {r['screenshot_vs_emu']} (margins {r['screenshot_vs_emu_margins_x0_1_254_255']}),"
              f" vs ideal {r['screenshot_vs_ideal']} = rounding {r['class_half_pixel_rounding']} + palette {r['class_palette_attribute']}"
              f" (odd-a0 lines {len(odd_lines)}), jk {r['jk_ok']} jh {r['jh_ok']} err {r['err']}")
    out = ROOT / "tests" / "data" / "spike_a_shots.json"
    out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
