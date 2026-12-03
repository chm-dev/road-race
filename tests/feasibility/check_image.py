#!/usr/bin/env python3
"""Pixel check of a Stage 0 kernel screenshot against the expected picture.

Expected picture: the test nametable (kernel_test.c) seen through the per-line
scroll of the tables (gen_tables.py): line 76+i shows source row kt_y[i] (X+Y
kernel) or row 76+i (X kernel), shifted left by kt_x[i] (+ k_phase for the X
kernel, searched 0..255).  Single-screen mirroring: X wraps at 256.

Usage: python -I tests/feasibility/check_image.py <screenshot.png> <mode>
Prints mismatching pixels per line; exit 1 if any line outside the sprite-0 cell differs.
"""
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import gen_tables as g  # noqa: E402

TOP, N = g.BAND_TOP, g.LINES


def tables():
    xs = [int(48 * (i / (N - 1)) ** 2) & 0xFF for i in range(N)]
    ys = [TOP + i - 16 * (i // 25) for i in range(N)]
    return xs, ys


def bg(x, y):
    c, r = x >> 3, y >> 3
    if ((c + (r >> 1)) & 3) == 0:
        return 1
    return 1 if (x & 7) < 4 else 0


def expected(mode, phase):
    xs, ys = tables()
    img = [[0] * 256 for _ in range(240)]
    for L in range(240):
        if TOP <= L < TOP + N:
            i = L - TOP
            sy = ys[i] if mode & 1 else L
            dx = xs[i] if mode & 1 else (xs[i] + phase) & 0xFF
        else:
            sy, dx = L, 0
        for x in range(256):
            img[L][x] = bg((x + dx) & 0xFF, sy)
    return img


def main():
    shot, mode = sys.argv[1], int(sys.argv[2])
    im = Image.open(shot).convert("L")
    w, h = im.size
    px = im.load()
    got = [[1 if px[x * w // 256, y * h // 240] > 128 else 0 for x in range(256)] for y in range(240)]
    phases = [0] if mode & 1 else range(256)
    best = None
    for ph in phases:
        exp = expected(mode, ph)
        bad = {}
        for y in range(240):
            for x in range(256):
                if 72 <= y <= 77 and 14 <= x <= 25:   # sprite 0 cell
                    continue
                if exp[y][x] != got[y][x]:
                    bad[y] = bad.get(y, 0) + 1
        score = sum(bad.values())
        if best is None or score < best[0]:
            best = (score, ph, bad)
    score, ph, bad = best
    print(f"size {w}x{h}  mode {mode}  phase {ph}  mismatching pixels {score}  lines {sorted(bad)[:20]}")
    return 1 if score else 0


if __name__ == "__main__":
    sys.exit(main())
