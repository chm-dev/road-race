#!/usr/bin/env python3
"""Stage 4 / gate G4: Atari dashboard renderer from a RAM dump (extraction, not a redraw).

Renders the 4 ANTIC mode-2 dashboard lines (DL `$0A00`: LMS `$751A`, beam 185-216, wide playfield, CHBASE `$70`,
CHACTL from `$02F3`) plus the dashboard PMG exactly as the DLI tail `$8EA3-$8F2D` sets it up:
  COLPF2 = COLBK = 0, COLPF1 = `$0A`, PRIOR = `$08` (PF0/1 > players > PF2/3 > BK)
  SIZEP2 = SIZEP3 = quad, SIZEP0 = SIZEP1 = normal, SIZEM = `$F1` (M3/M2 quad, M1 normal, M0 double)
  COLPM0 `$4C` (rpm needle P0 + radar light M0), COLPM1 `$1C` (mph needle P1 + fuel bar M1), COLPM2/3 `$80` (boxes)
  HPOS: P2 `$6C`, P3 `$40` (SMC `$8F10`), M0 (SMC `$8F15`), M1 = fuel/2 + `$34`, M2 `$AB`, M3 `$A3`,
        P0 (SMC `$8F24`), P1 (SMC `$8F29`); PMBASE `$08` single line (byte index = beam line)
GTIA hi-res rule: a set mode-2 pixel shows COLPF1's luminance with the hue of what is under it (PF2, or a
player/missile, which has priority over PF2 with PRIOR `$08`).

The SMC operands are read from the dump (code is in RAM), so the render reproduces the captured frame; it is
checked pixel-exact against the Altirra screenshot taken with the dump (`check`).  Layers (`layers`) split the
static art from the moving parts so the NES side can build CHR from them.

Usage:
  python -I tools/dash_atari.py check build/coverage_scratch/cov_radar          (dump + png stem)
  python -I tools/dash_atari.py check --all                                      (every *_ram.bin with a png)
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

BEAM0 = 185            # first dashboard beam line
ROWS = 32              # 4 mode-2 lines x 8
CLOCK0 = 0x2C          # screenshot x = 2*(clock - $2C); beam line L at y = L - 16
VIS_CLOCKS = 168       # $2C..$D3
LMS = 0x751A
CHSET = 0x7000

PRIOR_COLPF1 = 0x0A
COL = {"pf2": 0x00, "bk": 0x00, "pm0": 0x4C, "pm1": 0x1C, "pm2": 0x80, "pm3": 0x80}


def atari_rgb() -> np.ndarray:
    doc = json.loads(PALETTE_JSON.read_text(encoding="utf-8"))
    return np.array([[int(s[i:i + 2], 16) for i in (0, 2, 4)] for s in doc["atari_palette"]["rgb"]], dtype=np.uint8)


def smc(ram: bytes, addr: int) -> int:
    """Immediate operand of the LDA #imm at addr (SMC in the DLI tail)."""
    assert ram[addr] == 0xA9, hex(addr)
    return ram[addr + 1]


def dash_state(ram: bytes) -> dict:
    return {
        "hposp0": smc(ram, 0x8F23), "hposp1": smc(ram, 0x8F28), "hposp2": 0x6C, "hposp3": smc(ram, 0x8F0F),
        "hposm0": smc(ram, 0x8F14), "hposm1": ((ram[0x23] >> 1) + 0x34) & 0xFF, "hposm2": 0xAB, "hposm3": 0xA3,
        "chactl": ram[0x2F3], "fuel": ram[0x23],
    }


def player_mask(byte: int, hpos: int, width: int) -> np.ndarray:
    """Colour clocks 0..255 covered by a player byte at hpos, width 1/2/4 clocks per bit."""
    m = np.zeros(256, dtype=bool)
    for b in range(8):
        if byte & (0x80 >> b):
            x0 = hpos + b * width
            m[max(0, x0):min(256, x0 + width)] = True
    return m


def missile_mask(bits2: int, hpos: int, width: int) -> np.ndarray:
    m = np.zeros(256, dtype=bool)
    for b in range(2):
        if bits2 & (2 >> b):
            x0 = hpos + b * width
            m[max(0, x0):min(256, x0 + width)] = True
    return m


def render(ram: bytes, layers: set[str] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """-> (colour byte per hi-res pixel (32, 336), set-pixel mask (32, 336)).

    layers: None = everything; else a subset of {chars, p0, p1, p2, p3, m0, m1, m2, m3} to draw."""
    cols, setpx, _ = render_parts(ram, layers)
    return cols, setpx


def render_parts(ram: bytes, layers: set[str] | None = None):
    """-> (colours (32, 336), set mask (32, 336), colour under each visible colour clock (32, 168))."""
    st = dash_state(ram)
    use = layers if layers is not None else {"chars", "p0", "p1", "p2", "p3", "m0", "m1", "m2", "m3"}
    out = np.zeros((ROWS, 2 * VIS_CLOCKS), dtype=np.uint8)
    under_cl = np.zeros((ROWS, VIS_CLOCKS), dtype=np.uint8)
    setpx = np.zeros((ROWS, 2 * VIS_CLOCKS), dtype=bool)
    inv_on = bool(st["chactl"] & 2)
    blank = bool(st["chactl"] & 1)
    for y in range(ROWS):
        beam = BEAM0 + y
        line, crow = divmod(y, 8)
        # hue/colour under each clock: PF2 by default (wide playfield covers $20..$DF)
        under = np.full(256, COL["pf2"], dtype=np.uint8)
        # players/missiles: priority P0 > P1 > P2 > P3 (missiles share their player's colour and rank)
        objs = []
        if "p0" in use: objs.append((player_mask(ram[0x0C00 + beam], st["hposp0"], 1), "pm0"))
        if "m0" in use: objs.append((missile_mask(ram[0x0B00 + beam] & 3, st["hposm0"], 2), "pm0"))
        if "p1" in use: objs.append((player_mask(ram[0x0D00 + beam], st["hposp1"], 1), "pm1"))
        if "m1" in use: objs.append((missile_mask((ram[0x0B00 + beam] >> 2) & 3, st["hposm1"], 1), "pm1"))
        if "p2" in use: objs.append((player_mask(ram[0x0E00 + beam], st["hposp2"], 4), "pm2"))
        if "m2" in use: objs.append((missile_mask((ram[0x0B00 + beam] >> 4) & 3, st["hposm2"], 4), "pm2"))
        if "p3" in use: objs.append((player_mask(ram[0x0F00 + beam], st["hposp3"], 4), "pm3"))
        if "m3" in use: objs.append((missile_mask((ram[0x0B00 + beam] >> 6) & 3, st["hposm3"], 4), "pm3"))
        for mask, col in reversed(objs):          # lowest priority first, overwritten by higher
            under[mask] = COL[col]
        under_cl[y] = under[CLOCK0:CLOCK0 + VIS_CLOCKS]
        for c in range(VIS_CLOCKS):
            clock = CLOCK0 + c
            p = clock - 0x20                       # wide playfield pixel (clock) index
            ch_i = p // 4
            code = ram[LMS + 48 * line + ch_i]
            glyph = ram[CHSET + (code & 0x7F) * 8 + crow] if "chars" in use else 0
            if code & 0x80:
                if inv_on:
                    glyph ^= 0xFF
                if blank:
                    glyph = 0
            for h in range(2):
                bit = (p % 4) * 2 + h
                on = bool(glyph & (0x80 >> bit))
                x = 2 * c + h
                base = under[clock]
                setpx[y, x] = on
                out[y, x] = (base & 0xF0) | (PRIOR_COLPF1 & 0x0E) if on else base
    return out, setpx, under_cl


def to_rgb(cols: np.ndarray) -> np.ndarray:
    return atari_rgb()[cols >> 1]


def screenshot_rows(png: Path) -> np.ndarray:
    im = np.asarray(Image.open(png).convert("RGB"))
    return im[BEAM0 - 16:BEAM0 - 16 + ROWS, :]


def check(stem: Path) -> dict:
    ram = (stem.parent / (stem.name + "_ram.bin")).read_bytes()
    png = stem.parent / (stem.name + ".png")
    cols, _ = render(ram)
    want = screenshot_rows(png)
    got = to_rgb(cols)
    diff = np.any(got != want, axis=2)
    res = {"stem": str(stem.relative_to(ROOT)).replace("\\", "/"), "diff_px": int(diff.sum()),
           "rows_with_diff": sorted(set(int(v) for v in np.nonzero(diff)[0] + BEAM0)), "state": dash_state(ram)}
    if diff.any():
        # The radar light (M0) and the over-rev box blink (P3) are SMC values the logic rewrites every 2 frames;
        # the dump is read a moment after the screenshot, so the blink phase can differ.  Explained if the render
        # with that object toggled (off, or on at its "shown" position) matches.
        alt = {"m0 blink (radar light)": ("m0", 0x8F14, 0xC2), "p3 blink (over-rev)": ("p3", 0x8F0F, 0x40)}
        for name, (_, addr, on_val) in alt.items():
            r2 = bytearray(ram)
            r2[addr + 1] = on_val if ram[addr + 1] == 0 else 0
            c2, _ = render(bytes(r2))
            if not np.any(to_rgb(c2) != want):
                res["explained_by"] = name
                res["diff_px_after"] = 0
    return res


def is_drive_dump(ram: bytes) -> bool:
    return ram[0x0A00 + 0] == 0x70 and not (ram[0x3E] & 0x80) and ram[0x77E] & 0x80 == 0 and \
        ram[0x8F23] == 0xA9


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("stem", nargs="?", type=Path)
    c.add_argument("--all", action="store_true")
    c.add_argument("--json", type=Path, default=ROOT / "tests" / "data" / "dash_render_check.json")
    args = ap.parse_args()
    if args.cmd == "check":
        stems = []
        if args.all:
            for d in (ROOT / "shots" / "atari", ROOT / "build" / "coverage_scratch"):
                for f in sorted(d.rglob("*_ram.bin")):
                    stem = f.parent / f.name[:-8]
                    if (stem.parent / (stem.name + ".png")).exists():
                        stems.append(stem)
        else:
            stems = [args.stem if args.stem.is_absolute() else ROOT / args.stem]
        res = []
        for s in stems:
            ram = (s.parent / (s.name + "_ram.bin")).read_bytes()
            if not is_drive_dump(ram):
                continue
            r = check(s)
            res.append(r)
            print(f"{r['stem']}: {r['diff_px']} px differ" + (f" ({r['explained_by']}: 0 after toggling)" if "explained_by" in r else ""))
        tot = sum(r["diff_px"] for r in res)
        unexpl = sum(r["diff_px"] for r in res if "explained_by" not in r)
        print(f"{len(res)} driving dumps, {tot} px differ in total, {unexpl} not explained by the blink phase")
        args.json.write_text(json.dumps({"generated_by": "tools/dash_atari.py check", "beam_lines": [BEAM0, BEAM0 + ROWS - 1],
                                         "dumps": len(res), "total_diff_px": tot, "unexplained_px": unexpl,
                                         "results": res}, indent=1), encoding="utf-8")
        return 1 if unexpl else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
