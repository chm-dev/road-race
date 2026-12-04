#!/usr/bin/env python3
"""Stage 3: extract the driving road bitmap $2000-$3FFF and the centre-line marking variants.

The bitmap is built at run time (warm_start $A13A-$A1B9, sub_81A3; horizon strip $24D6 per terrain at
$BA19), so it is taken from a live trace (tools/atari_road_trace.py stores the first traced frame's
bitmap). The only bytes the game changes while driving are the 94 marking bytes + 3 fix-ups written by
$B412-$B505 (tools/road_model.markings); they are reset to the no-dash state ($FF) here.

Outputs (assets/atari/extracted/, new files):
    road_bitmap_2000_3fff.bin        8192 bytes, markings cleared (no dash)
    road_bitmap_2000_3fff.png        192 x 171 px, 2-bit colour index as grey (0 black .. 3 white), x2 scale
    road_markings.json               marking steps (address, row, column, pixel) and the 16 phase variants

    python -I tools/road_bitmap.py tests/data/road_trace_day.json.gz [more traces: compared after clearing]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import road_model as rm  # noqa: E402
from road_validate import load  # noqa: E402

OUT = rm.ROOT / "assets" / "atari" / "extracted"


def clear_markings(bm: bytearray) -> bytearray:
    m = bytearray(0x10000)
    m[0x2000:0x4000] = bm
    for s, a, b in rm.marking_steps():
        for ad in (a, b):
            if 0x2000 <= ad < 0x4000:
                m[ad] = 0xFF
    m[0x2F39] = 0xDF                  # constant fix-up ($B4FA)
    m[0x2C39] = m[0x2C69] = m[0x2FF9]
    return m[0x2000:0x4000]


def load_terrain(p: Path) -> int:
    return bytes.fromhex(load(p)["frames"][0]["zg"])[0x30]


def phase_variants(image: bytes) -> list[dict]:
    out = []
    for ph in range(16):
        table = 0x94EA if ph < 8 else 0x92F4
        mask = image[0x93EA + ph]
        on = [s for s in range(47) if image[table + s] & mask]
        out.append({"phase": ph, "table": f"${table:04X}", "mask": f"${mask:02X}", "dash_steps": on})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("traces", nargs="+", type=Path)
    args = ap.parse_args()
    clean = {}
    for p in args.traces:
        doc = load(p)
        bm = clear_markings(bytearray(bytes.fromhex(doc["base_bitmap"])))
        clean[doc["scenario"]] = bm
        print(f"{doc['scenario']:<6} cleared bitmap sha1 {hashlib.sha1(bm).hexdigest()[:12]}")
    names = list(clean)
    ref = clean[names[0]]
    diffs = {}
    for n in names[1:]:
        d = [0x2000 + i for i in range(0x2000) if clean[n][i] != ref[i]]
        diffs[n] = d
        rng = f"${d[0]:04X}-${d[-1]:04X}" if d else "-"
        print(f"{n:<6} vs {names[0]}: {len(d)} bytes differ {rng}")
    OUT.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    rows = (0x2000 + 47) // 48
    written = {}
    for n, bmn in clean.items():
        h = hashlib.sha1(bmn).hexdigest()
        if h in written:
            continue
        terr = load_terrain(args.traces[names.index(n)])
        stem = "road_bitmap_2000_3fff" if not written else f"road_bitmap_2000_3fff_terrain{terr:02X}"
        written[h] = stem
        (OUT / f"{stem}.bin").write_bytes(bmn)
        img = Image.new("L", (192, rows))
        px = img.load()
        for i in range(0x2000):
            for k in range(4):
                v = (bmn[i] >> (6 - 2 * k)) & 3
                px[(i % 48) * 4 + k, i // 48] = v * 85
        img.resize((384, rows * 2), Image.NEAREST).save(OUT / f"{stem}.png")
        print(f"wrote {stem}.bin/.png ({n}, terrain ${terr:02X})")
    image = rm.IMAGE.read_bytes()
    steps = []
    for s, a, b in rm.marking_steps():
        steps.append({"step": s, "addr": f"${a:04X}", "addr2": f"${b:04X}", "row": (a - 0x2000) // 48,
                      "col": (a - 0x2000) % 48, "pixel": (s + 1) % 4, "value": f"${rm.MARK_PIX[s % 4]:02X}",
                      "outside_bitmap": a >= 0x4000 or b >= 0x4000})
    var = phase_variants(image)
    uniq = {tuple(v["dash_steps"]) for v in var}
    doc = {"source": [str(p) for p in args.traces], "bitmap_from": names[0],
           "note": "Rows are 48 bytes (192 px, 2 bits per pixel, colour 0 COLBK, 1 COLPF0, 2 COLPF1, 3 COLPF2). "
                   "Marking step s writes value MARK_PIX[s%4] (pixel (s+1)%4 of the byte = colour 1, COLPF0) at addr "
                   "and addr2 (= addr+48, the next row) when the phase's table bit is set, else $FF. Phase = $2B>>4 after "
                   "$2B -= min(2*speed, $74) on every odd frame; then $2F39=$DF, $2C39=$2C69=($2FF9).",
           "scenario_bitmap_diffs": {n: [f"${a:04X}" for a in d] for n, d in diffs.items()},
           "steps": steps, "phases": var, "distinct_variants": len(uniq)}
    (OUT / "road_markings.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(f"wrote road_markings.json ({len(uniq)} distinct marking variants)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
