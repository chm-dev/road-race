#!/usr/bin/env python3
"""nes_map_screen_2x1_check.py - Stage 6 map 2 x 1: the default Mesen map trace against the source picture and data.

Input: build/map_scratch/mesen_map.json + shots/map_screen/ (node tools/nes_map_screen_trace.mjs).
  upload   on the map, $0000 and $1000 slots 0-31 / 44-121 and NT0 rows 10-29 equal the generated data
  picture  lines 82-170 of the screenshots equal the first-map source picture at 2 x 1 (sprite pixels excluded; the
           value-2 pixels must show one colour, that of the cross cycle at that frame); lines 80-81 and 171-175 sea
  below    lines 176-207 = the road's NT1 rows 14-17 rendered from the dumped $1000 / NT1 (one screen colour per
           palette entry, entry 0 black); lines 208-239 black.  The mockup comparison is a report only.
  flash    every pending frame's PPU palette $3F02 / $3F19 / $3F1A follows sys_time (one constant lag), periods 8 / 16 / 256
Replaces tools/nes_map_screen_2x_check.py (O7).  Exit 1 on a failure.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_screen_2x1 as G  # noqa: E402
import nes_map_tiles_2x1 as P  # noqa: E402

SEA, WHITE, LAND = (0, 42, 136), (255, 254, 255), (56, 135, 0)
SHOTS = ROOT / "shots" / "map_screen"
MOCKUP = ROOT / "shots" / "map_scale2" / "B_2x1.png"
SPRITE_SLOTS = range(0x2F0, 0x300)


def rgb(name):
    return np.asarray(Image.open(SHOTS / name).convert("RGB")).astype(int)


def sprite_mask(oam):
    """Pixels of the 8x16 sprites OAM 60-63 (opaque pixels from the generated tiles)."""
    _, info = G.build_all()
    m = np.zeros((240, 256), bool)
    for i in range(4):
        y, tile, _, x = oam[4 * i:4 * i + 4]
        if y >= 0xEF:
            continue
        t = info["hi78"][tile - 1 - 44]
        for r in range(8):
            for c in range(8):
                if (t[r] | t[8 + r]) >> (7 - c) & 1:
                    m[y + 1 + r, x + c] = True
    return m


def main():
    data = json.loads((ROOT / "build" / "map_scratch" / "mesen_map.json").read_text(encoding="utf-8"))
    D = data["dumps"]
    _, info = G.build_all()
    ok = True

    # ---- upload
    c0, c1, nt = bytes(D["pending_a"]["chr0"]), bytes(D["pending_a"]["chr1"]), bytes(D["pending_a"]["nt"])
    bad0 = sum(c0[16 * n:16 * n + 16] != info["t0"][n] for n in range(256))
    bad1 = sum(c1[16 * s:16 * s + 16] != info["lo32"][s] for s in range(32))
    bad1 += sum(c1[16 * s:16 * s + 16] != info["hi78"][s - 44] for s in range(44, 122))
    badnt = sum(a != b for a, b in zip(nt[320:], info["img"][320:]))
    print("upload: $0000 tiles differing %d, $1000 slots differing %d, NT0 rows 10-31 bytes differing %d" % (
        bad0, bad1, badnt))
    ok &= bad0 == 0 and bad1 == 0 and badnt == 0

    # ---- picture on the screenshots
    pic = P.picture_nes()
    for shot, oam_key in (("pending_a.png", "pending_a_oam"), ("pending_pick.png", "pick_oam"),
                          ("pending_b.png", "pending_b_oam")):
        im = rgb(shot)
        region = im[P.Y0:P.Y0 + 89]
        spr = sprite_mask(D[oam_key])[P.Y0:P.Y0 + 89]
        bad = np.zeros(pic.shape, bool)
        for v, col in ((0, SEA), (1, WHITE), (3, LAND)):
            bad |= (pic == v) & ~(region == np.array(col)).all(2)
        two = np.unique(region[(pic == 2) & ~spr].reshape(-1, 3), axis=0)
        bad &= ~spr
        edge = np.concatenate([im[80:P.Y0], im[P.Y0 + 89:176]])
        edge_bad = int((edge != np.array(SEA)).any(2).sum())
        print("%s: picture px differing %d of %d (sprite px excluded %d); value-2 px: %d colour(s) %s; edge lines %d" % (
            shot, int(bad.sum()), pic.size, int(spr.sum()), len(two), [tuple(int(v) for v in c) for c in two], edge_bad))
        ok &= bad.sum() == 0 and len(two) == 1 and edge_bad == 0

    # ---- below the picture
    im = rgb("pending_a.png")
    low = int((im[208:240] != 0).any(2).sum())
    print("lines 208-239: %d non-black px" % low)
    ok &= low == 0
    nt1, chr1 = D["pending_a"]["nt1"], D["pending_a"]["chr1"]
    colours = {}
    for y in range(32):
        row = 14 + y // 8
        for x in range(256):
            t = nt1[32 * row + x // 8]
            lo, hi = chr1[16 * t + y % 8], chr1[16 * t + 8 + y % 8]
            v = (lo >> (7 - x % 8) & 1) | (hi >> (7 - x % 8) & 1) << 1
            attr = nt1[960 + 8 * (row // 4) + x // 32]
            pal = attr >> (((row % 4) // 2) * 4 + ((x // 16) % 2) * 2) & 3
            colours.setdefault((pal, v) if v else (0, 0), []).append((y, x))
    wrong = []
    for key, pts in colours.items():
        got = [tuple(int(a) for a in im[176 + y, x]) for y, x in pts]
        main_col = max(set(got), key=got.count)
        if key == (0, 0):
            main_col = (0, 0, 0)
        wrong += [(x, 176 + y) for (y, x), g in zip(pts, got) if g != main_col]
    print("dashboard lines 176-207 vs NT1 rows 14-17 from VRAM: %d px differ %s" % (len(wrong), wrong[:8]))
    ok &= not wrong
    if MOCKUP.exists():
        mk = np.asarray(Image.open(MOCKUP).convert("RGB")).astype(int)
        diff = (im[176:208] != mk[176:208]).any(2)
        ys, xs = np.nonzero(diff)
        box = "" if not len(ys) else " box x %d-%d lines %d-%d" % (xs.min(), xs.max(), ys.min() + 176, ys.max() + 176)
        print("  (report only) dashboard lines 176-207 vs the mockup: %d px differ%s" % (int(diff.sum()), box))
        for a, b, what in ((0, 80, "text lines 0-79"), (80, 176, "map lines 80-175")):
            d = (im[a:b] != mk[a:b]).any(2)
            ys, xs = np.nonzero(d)
            box = "" if not len(ys) else " box x %d-%d lines %d-%d" % (xs.min(), xs.max(), ys.min() + a, ys.max() + a)
            print("  (report only) %s vs the mockup: %d px differ%s" % (what, int(d.sum()), box))

    # ---- flash
    frames = data["frames"]
    run, usable = 0, []
    for f in frames:
        run = run + 1 if f["pend"] == 1 and f["mapreq"] == 0 else 0
        if run > 12:                                  # after the upload (display off) has finished
            usable.append(f)

    def expect(t):
        return [info["cross"][(t & 255) >> 1], 0x08 if t & 4 else 0x28, 0x07 if t & 8 else 0x35]
    lags = {k: sum(f["pal"] != expect(f["st"] - k) for f in usable) for k in range(0, 4)}
    best = min(lags, key=lags.get)
    print("flash: %d pending frames, PPU palette $02/$19/$1A vs sys_time - %d: %d mismatches (other lags: %s)" % (
        len(usable), best, lags[best], {k: v for k, v in lags.items() if k != best}))
    ok &= lags[best] == 0 and len(usable) >= 256
    print("flash: cross colours seen %d, arrow %s, ring %s" % (
        len({f["pal"][0] for f in usable}), sorted({"$%02X" % f["pal"][1] for f in usable}),
        sorted({"$%02X" % f["pal"][2] for f in usable})))
    oam = D["pending_a_oam_all"]
    shown = [i for i in range(64) if oam[4 * i] < 0xEF]
    per_line = max(sum(1 for i in shown if oam[4 * i] + 1 <= line < oam[4 * i] + 17) for line in range(240))
    print("OAM on the boot map: visible entries %s, max sprites on a line %d" % (shown, per_line))
    ok &= shown == [0, 60, 61, 62, 63] and per_line <= 8
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
