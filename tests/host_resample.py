#!/usr/bin/env python3
"""Host test for tools/resample15.py (1.5x rule, PORTING_PLAN D3).  Run: python -I tests/host_resample.py

Synthetic ramp: Atari pixel x has the unique value x+1 (0 = margin).  Checks:
  1. every Atari pixel maps to 1 NES pixel (even x) or 2 (odd x), contiguous, at x_nes(x) = 8 + (3x >> 1)
  2. width 160 -> 240, NES columns 8..247 each copy exactly one Atari pixel, margins 0..7 / 248..255 are fill
  3. nothing invented: the set of output values is the input set + fill; dropping the doubled columns gives
     back the input row byte for byte; the order is monotonic
  4. same for the 168-px 'visible' window (margin 2 -> 252 px) and for a mode-E byte bitmap
  5. a synthetic 336x224 screenshot round-trips through the PNG path (clock $30 at x 8, DL line D at y D-8)
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import resample15 as r  # noqa: E402

fails = 0


def check(cond: bool, msg: str) -> None:
    global fails
    print(("PASS " if cond else "FAIL ") + msg)
    fails += not cond


def ramp_checks(width: int, margin: int) -> None:
    row = np.arange(1, width + 1, dtype=np.int32)[None, :]
    out = r.resample_rows(row, margin, 0)[0]
    ok_span = True
    for x in range(width):
        cols = np.nonzero(out == x + 1)[0]
        want = 1 if x % 2 == 0 else 2
        a = r.x_nes(x, margin)
        if len(cols) != want or cols[0] != a or (len(cols) == 2 and cols[1] != a + 1):
            ok_span = False
            print(f"   x={x}: cols {cols.tolist()} want {want} at {a}")
    check(ok_span, f"[{width}/{margin}] each Atari pixel -> 1 (even) or 2 (odd) NES px at margin+(3x>>1)")
    used = out[margin:margin + (3 * width) // 2]
    check(len(used) == (3 * width) // 2 and np.all(used > 0), f"[{width}/{margin}] {width} -> {(3 * width) // 2} px, no gaps")
    check(np.all(out[:margin] == 0) and np.all(out[margin + (3 * width) // 2:] == 0), f"[{width}/{margin}] margins are fill only")
    check(set(np.unique(out).tolist()) <= set(range(width + 1)), f"[{width}/{margin}] no invented values")
    check(bool(np.all(np.diff(used) >= 0)), f"[{width}/{margin}] order preserved")
    dedup = used[np.r_[True, np.diff(used) != 0]]
    check(np.array_equal(dedup, row[0]), f"[{width}/{margin}] removing doubled columns gives the input back")


ramp_checks(160, 8)
ramp_checks(168, 2)
check(r.x_nes(0) == 8 and r.x_nes(1) == 9 and r.x_nes(2) == 11 and r.x_nes(160) == 248, "x_nes spot values 0->8, 1->9, 2->11, 160->248")

# mode-E bytes: pixel values 0,1,2,3 repeating -> bytes $1B
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "bmp.bin"
    p.write_bytes(bytes([0x1B]) * 40 * 2)
    idx, _ = r.atari_from_mode_e(p, 40, 0, 2, 160, [0, 4, 8, 12])
    check(idx.shape == (2, 160) and np.array_equal(idx[0, :8], [0, 1, 2, 3, 0, 1, 2, 3]), "mode-E decode MSB first")
    out = r.resample_rows(idx, 8, 0)
    check(np.array_equal(out[0, 8:20], [0, 1, 1, 2, 3, 3, 0, 1, 1, 2, 3, 3]), "mode-E resample: odd pixels doubled")

    # synthetic screenshot: clock c (=$2C..$D3) gets a unique colour in both halves, line-dependent
    shot = np.zeros((224, 336, 3), dtype=np.uint8)
    for c in range(168):
        shot[:, 2 * c:2 * c + 2, 0] = c
    for y in range(224):
        shot[y, :, 1] = y
    sp = Path(td) / "shot.png"
    Image.fromarray(shot).save(sp)
    atari, crop, hires, d0 = r.atari_from_png(sp, "normal", (62, 177))
    check(atari.shape == (115, 160, 3) and atari[0, 0, 0] == 4 and atari[0, 0, 1] == 54 and int(hires.sum()) == 0,
          "PNG path: clock $30 is screenshot x 8, DL line 62 is y 54, no hi-res")
    atari2, _, _, _ = r.atari_from_png(sp, "visible", None)
    check(atari2.shape == (224, 168, 3) and atari2[0, 0, 0] == 0 and atari2[0, -1, 0] == 167, "PNG path: visible window 168 px")
    shot[100, 11, :] = 255                 # hi-res detail inside one clock
    Image.fromarray(shot).save(sp)
    _, _, hires, _ = r.atari_from_png(sp, "normal", None)
    check(int(hires.sum()) == 1 and int(hires[100]) == 1, "PNG path: hi-res clock detected")

hr = np.stack([np.arange(320) % 256] * 3, axis=1).astype(np.uint8)
k = r.keep34(hr, 8)
check(k.shape == (256, 3) and list(k[8:14, 0]) == [0, 1, 2, 4, 5, 6] and int(k[247, 0]) == 318 % 256 and not k[248:].any(),
      "keep34: 320 hi-res px -> 240, drops every 4th, margins empty")

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
