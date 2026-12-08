#!/usr/bin/env python3
"""Reference OAM / palette for ONE game state read from Mesen (tests/nes_oam_m2.mjs): the byte-exact reference
tools/nes_oam_ref.py (Builder.odd_pass, with the roadside palette demand) on the zero page given as JSON.

  python -I tools/nes_oam_refstate.py state.json [TABLES_DIR]
state.json: {"zp": {"67": value, ...}, "rs_dst": n}  (decimal Atari zero-page addresses).
  odd pass:  $00 $02 $22 $30 $31 $32 $42 $43-$49 $4C-$52 $53-$59 $62-$68.  $22 (34) is REQUIRED for a ROM with the roadside
             (missing = 0; "rs_inputs" in the output says whether it was given).
  roadside:  only when "rs_dst" (the RAM byte _rs_dst) is given: also $21 $2D $2E (33, 45, 46); OAM entries 31-36 are added.
Prints {"oam": {"15": [y, tile, attr, x], ...} (entries 15-30 and 37-42, plus 31-36 with rs_dst; hidden entries: only Y is
defined), "pal": {"16": v, ...}, "stats": {...}, "rs_inputs": bool}."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nes_oam_ref as R  # noqa: E402


def main():
    st = json.loads(Path(sys.argv[1]).read_text())
    tables = Path(sys.argv[2]) if len(sys.argv) > 2 else R.ROOT / "src" / "nes" / "gen"
    zp = bytearray(256)
    for k, v in st["zp"].items():
        zp[int(k)] = v
    zp = bytes(zp)
    b = R.Builder(R.Tables(tables))
    res = b.odd_pass(zp)
    ents = list(range(15, 31)) + list(range(37, 43))
    if "rs_dst" in st:
        b.rsT = R.RsTables(tables / "spr_rs.s")
        b.rs_dst = st["rs_dst"]
        b.roadside(zp)
        ents += list(range(31, 37))
    print(json.dumps({"oam": {str(e): list(b.oam[4 * e:4 * e + 4]) for e in ents}, "pal": {str(k): v for k, v in res.pal.items()},
                      "stats": {"fallback": res.stats["fallback"], "objects": res.stats["objects"],
                                "hidden": res.stats["hidden"], "clipped": res.stats["clipped"]},
                      "rs_inputs": "34" in st["zp"]}))


if __name__ == "__main__":
    main()
