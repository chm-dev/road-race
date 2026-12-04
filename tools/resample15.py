#!/usr/bin/env python3
"""Deterministic 1.5x horizontal resample, Atari mode-E pixels -> NES pixels (PORTING_PLAN D3, section 4).

Rule (the only one): Atari pixel x (colour clock relative to the window start) covers NES pixels
    [x_nes(x), x_nes(x + 1))   with   x_nes(x) = margin + ((3 * x) >> 1)
so even Atari pixels give 1 NES pixel and odd ones 2 ("every second Atari pixel doubled"); 160 -> 240.
No filtering, no averaging: every NES pixel is a copy of exactly one Atari pixel; margins are --fill.

Inputs
  --png FILE        Altirra screenshot (336x224, NTSC).  Geometry measured by tools/atari_palette.py --fetch
                    (tests/data/palette_map.json "geometry"): colour clock c is at screenshot x = 2*(c - $2C),
                    beam line L at y = L - 16 (display-list line D at y = D - 8).  Atari pixels are sampled at
                    even screenshot x (the left half of each colour clock).
  --mode-e FILE     raw mode-E bitmap bytes (2 bpp, 4 px per byte, MSB first), --stride bytes per line,
                    --offset, --lines; rendered with --colors (4 Atari colour bytes: BAK,PF0,PF1,PF2).
Window
  --window normal   colour clocks $30-$CF (160 px, the normal playfield) -> NES x 8..247, margin 8 (default)
  --window visible  colour clocks $2C-$D3 (all 168 px the screenshot shows; the game uses a wide playfield,
                    DMACTL=$3F) -> 252 NES px, margin 2
Hi-res rows (ANTIC mode 2, dashboard): a colour clock holds two different hi-res pixels there; the mode-E
rule keeps only the left one.  The tool counts those clocks per row and, unless --hires-ok, refuses rows
that have them.  --hires keep34 applies an explicit alternative to the given rows: 320 hi-res px -> 240 by
keeping hi-res pixels 0,1,2 of every 4 (drops 1 in 4); this is an option for gate G4, not a decision.

Usage:
  python -I tools/resample15.py --png shots/atari/survey/map.png --out shots/resample/map.png
  python -I tools/resample15.py --png X.png --rows 62:177 --out road.png      (display-list lines, end exclusive)
  python -I tools/resample15.py --mode-e bmp.bin --stride 48 --lines 102 --colors 00,36,0A,00 --out r.png
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PALETTE_JSON = ROOT / "tests" / "data" / "palette_map.json"

CLOCK0 = 0x2C           # colour clock at screenshot x = 0 (measured: HPOSP0=$30 -> x 8)
DL_Y_OFFSET = -8        # display-list line D -> screenshot y = D - 8 (measured: beam line 120 -> y 104)
WINDOWS = {"normal": (0x30, 160, 8), "visible": (0x2C, 168, 2)}   # first clock, width, NES margin
NES_W = 256


def x_nes(x: int, margin: int = 8) -> int:
    return margin + ((3 * x) >> 1)


def source_index(width: int, margin: int) -> np.ndarray:
    """For each of the 256 NES columns: the Atari pixel it copies, or -1 for margin."""
    src = np.full(NES_W, -1, dtype=np.int32)
    for x in range(width):
        src[x_nes(x, margin):x_nes(x + 1, margin)] = x
    return src


def resample_rows(atari: np.ndarray, margin: int, fill) -> np.ndarray:
    """atari: (h, w[, c]) -> (h, 256[, c]); margin columns = fill."""
    h, w = atari.shape[:2]
    assert x_nes(w, margin) <= NES_W, (w, margin)
    src = source_index(w, margin)
    out = np.empty((h, NES_W) + atari.shape[2:], dtype=atari.dtype)
    out[...] = fill
    cols = src >= 0
    out[:, cols] = atari[:, src[cols]]
    return out


def atari_from_png(path: Path, window: str, rows: tuple[int, int] | None):
    """Screenshot -> (atari pixels (h, w, 3), hi-res clock count per row, first DL line)."""
    im = np.asarray(Image.open(path).convert("RGB"))
    if im.shape[:2] != (224, 336):
        raise SystemExit(f"{path}: expected a 336x224 Altirra NTSC screenshot, got {im.shape[1]}x{im.shape[0]}")
    c0, w, _ = WINDOWS[window]
    x0 = 2 * (c0 - CLOCK0)
    d0, d1 = rows if rows else (0 - DL_Y_OFFSET, 224 - DL_Y_OFFSET)
    y0, y1 = d0 + DL_Y_OFFSET, d1 + DL_Y_OFFSET
    if y0 < 0 or y1 > 224:
        raise SystemExit(f"rows {d0}:{d1} outside the screenshot (DL lines 8..232)")
    crop = im[y0:y1, x0:x0 + 2 * w]
    left, right = crop[:, 0::2], crop[:, 1::2]
    hires = np.any(left != right, axis=2).sum(axis=1)
    return left.copy(), crop, hires, d0


def keep34(crop_row: np.ndarray, margin: int) -> np.ndarray:
    """Hi-res row (2*w screenshot px) -> NES row: keep hi-res px 0,1,2 of every 4."""
    keep = np.array([i for i in range(crop_row.shape[0]) if i % 4 != 3])
    out = np.zeros((NES_W, 3), dtype=crop_row.dtype)
    out[margin:margin + len(keep)] = crop_row[keep]
    return out


def atari_from_mode_e(path: Path, stride: int, offset: int, lines: int, width_px: int, colors: list[int]):
    pal = json.loads(PALETTE_JSON.read_text(encoding="utf-8"))["atari_palette"]["rgb"]
    rgb = np.array([[int(pal[c >> 1][i:i + 2], 16) for i in (0, 2, 4)] for c in colors], dtype=np.uint8)
    data = Path(path).read_bytes()
    idx = np.zeros((lines, width_px), dtype=np.uint8)
    for y in range(lines):
        row = data[offset + y * stride: offset + y * stride + (width_px + 3) // 4]
        for x in range(width_px):
            idx[y, x] = (row[x >> 2] >> (6 - 2 * (x & 3))) & 3
    return idx, rgb


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--png", type=Path)
    src.add_argument("--mode-e", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--window", choices=sorted(WINDOWS), default="visible")  # D15: 168 px -> 252
    ap.add_argument("--rows", help="display-list lines START:END (end exclusive), PNG input only")
    ap.add_argument("--fill", default="000000", help="margin RGB hex (PNG input), default black")
    ap.add_argument("--hires-ok", action="store_true", help="accept rows with hi-res content (left half kept)")
    ap.add_argument("--hires", action="append", default=[], help="keep34:START:END - DL lines for the 3-of-4 hi-res rule (repeatable)")
    ap.add_argument("--stride", type=int, default=40)
    ap.add_argument("--offset", type=lambda s: int(s, 0), default=0)
    ap.add_argument("--lines", type=int, default=1)
    ap.add_argument("--width-px", type=int, default=160)
    ap.add_argument("--colors", default="00,04,08,0C", help="mode-E: 4 Atari colour bytes (hex) BAK,PF0,PF1,PF2")
    args = ap.parse_args()

    _, w, margin = WINDOWS[args.window]
    if args.png:
        rows = tuple(int(v) for v in args.rows.split(":")) if args.rows else None
        atari, crop, hires, d0 = atari_from_png(args.png, args.window, rows)
        fill = np.array([int(args.fill[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.uint8)
        out = resample_rows(atari, margin, fill)
        hks = []
        for spec in args.hires:
            rule, a, b = spec.split(":")
            if rule != "keep34":
                raise SystemExit(f"unknown hi-res rule {rule!r}")
            hk = (int(a), int(b))
            hks.append(hk)
            for d in range(max(hk[0], d0), min(hk[1], d0 + out.shape[0])):
                out[d - d0] = keep34(crop[d - d0], margin)
                out[d - d0, :margin] = fill
                out[d - d0, margin + (2 * w * 3) // 4:] = fill
        bad = [(d0 + i, int(n)) for i, n in enumerate(hires) if n and not any(a <= d0 + i < b for a, b in hks)]
        if bad and not args.hires_ok:
            raise SystemExit(f"hi-res content in {len(bad)} rows (DL line, clocks): {bad[:6]} ... "
                             f"use --hires-ok (keep left half) or --hires keep34:START:END")
        if bad:
            print(f"note: {len(bad)} rows with hi-res content, {sum(n for _, n in bad)} clocks lost (left half kept)")
        Image.fromarray(out).save(args.out)
    else:
        colors = [int(c, 16) for c in args.colors.split(",")]
        assert len(colors) == 4
        idx, rgb = atari_from_mode_e(args.mode_e, args.stride, args.offset, args.lines, args.width_px, colors)
        out = resample_rows(idx, margin, 0)
        im = Image.fromarray(out, mode="P")
        im.putpalette(rgb.reshape(-1).tolist())
        im.save(args.out)
    print(f"wrote {args.out} ({out.shape[1]}x{out.shape[0]}, window {args.window}, margin {margin})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
