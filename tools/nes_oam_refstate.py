#!/usr/bin/env python3
"""Reference OAM / palette for ONE game state read from Mesen (tests/nes_oam_m2.mjs): the byte-exact reference
tools/nes_oam_ref.py (Builder.odd_pass, roadside palette demand off) on the zero page given as JSON.

  python -I tools/nes_oam_refstate.py state.json
state.json: {"zp": {"67": value, ...}}  (decimal Atari zero-page addresses).  Prints
{"oam": {"15": [y, tile, attr, x], ...} (entries 15-30 and 37-42), "pal": {"16": v, ...}, "stats": {...}}."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nes_oam_ref as R  # noqa: E402


def main():
    st = json.loads(Path(sys.argv[1]).read_text())
    zp = bytearray(256)
    for k, v in st["zp"].items():
        zp[int(k)] = v
    b = R.Builder(R.Tables(R.ROOT / "src" / "nes" / "gen"))
    res = b.odd_pass(bytes(zp), rs=None)
    ents = list(range(15, 31)) + list(range(37, 43))
    print(json.dumps({"oam": {str(e): list(b.oam[4 * e:4 * e + 4]) for e in ents}, "pal": {str(k): v for k, v in res.pal.items()},
                      "stats": {"fallback": res.stats["fallback"], "objects": res.stats["objects"],
                                "hidden": res.stats["hidden"], "clipped": res.stats["clipped"]}}))


if __name__ == "__main__":
    main()
