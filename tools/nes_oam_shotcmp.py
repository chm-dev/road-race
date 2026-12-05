#!/usr/bin/env python3
"""Stage 5 step 3 M1 (tests/nes_oam_m1.mjs): compare a Mesen screenshot with the expected sprite pixels.

  python -I tools/nes_oam_shotcmp.py shot.png want.json
want.json: {"want": [["x,y", v], ...], "cols": [nes colour of value 1, value 2], "emph": 0 | 1}
Expected RGB = Mesen's NES palette (MesenCE-MCP settings, tools/atari_palette.py) or, with emph, the measured
night-emphasis table tests/data/mesen_emphasis_rgb.json "E0".  Prints {"checked", "bad", "car", "examples"}."""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_palette as ap  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main():
    shot, wantp = sys.argv[1], sys.argv[2]
    w = json.loads(Path(wantp).read_text())
    if w.get("emph"):
        e = json.loads((ROOT / "tests" / "data" / "mesen_emphasis_rgb.json").read_text())["E0"]
        pal = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in e]
    else:
        pal = [tuple(c) for c in ap.mesen_palette()]
    img = Image.open(shot).convert("RGB")
    bad, ex = 0, []
    for key, v in w["want"]:
        x, y = map(int, key.split(","))
        got = img.getpixel((x, y))
        want = pal[w["cols"][v - 1] & 0x3F]
        if got != want:
            bad += 1
            if len(ex) < 8:
                ex.append([x, y, v, "%02X%02X%02X" % got, "%02X%02X%02X" % want])
    print(json.dumps({"checked": len(w["want"]), "bad": bad, "car": len(w["want"]), "examples": ex}))


if __name__ == "__main__":
    main()
