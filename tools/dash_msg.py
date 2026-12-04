#!/usr/bin/env python3
"""Stage 4: the driving message line (ANTIC mode 6, beam 37-44) -> NES tiles at 1.5x (D15).

Facts (static, `msg_select $BEEA`, DL `$0A00`): LMS `$0A05/$0A06` from `msg_lo $8CFC` / `msg_hi $8D0A` (14 lines)
or the attract line (SMC at `$BEE3`: `$8A0C` "START" ENGINE, `$8A1B` "SELECT" FIELD); 16 chars, narrow playfield
(VBI `DMACTL=$31`), so char i starts at colour clock `$40 + 8 i`; font = CHBASE `$E0` (the OS ROM font: the VBI
writes `$E0`, the DLI switches to `$70` only at beam 69); all message chars use colour PF0, which the VBI sets to
the frame counter every frame (`$BF75`: the text cycles through all 256 colour values).

Font source: the AltirraOS ROM the captures ran with, cross-checked against the Atari XL OS ROM (both from
F:\\Emu\\Atari800\\roms, read only).  The glyph mask of every driving screenshot with a dump is checked (0 px).
1.5x: a mode-6 pixel is one colour clock, so D15 applies directly: char i -> NES x 32 + 12 i, 2 chars = 3 tiles.

Outputs: assets/nes/dashboard/msg/ (msg.chr 1-bpp-as-plane-0 tiles, msg_nt.bin 16 x 24 tile indices, layout.json),
shots/dashboard/msg_lines.png, tests/data/dash_msg.json.
Usage: python -I tools/dash_msg.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ROMS = {"altirraos-xl": (Path(r"F:\Emu\Atari800\roms\altirraos-xl.rom"), 0x2000),
        "atari-xl": (Path(r"F:\Emu\Atari800\roms\ATARIXL.ROM"), 0x2000)}
REF_RAM = ROOT / "shots" / "atari" / "survey" / "drive_cruise_600_ram.bin"
OUT = ROOT / "assets" / "nes" / "dashboard" / "msg"
X0_CLOCK = 0x40


def x_nes(c: int) -> int:
    return 2 + (((c - 0x2C) * 3) >> 1)


def messages(ram: bytes) -> dict:
    out = {}
    for x in range(14):
        a = ram[0x8CFC + x] | ram[0x8D0A + x] << 8
        out[f"msg{x}"] = (a, ram[a:a + 16])
    for a in (0x8A0C, 0x8A1B):
        out[f"attract_{a:04X}"] = (a, ram[a:a + 16])
    return out


def text(b: bytes) -> str:
    return "".join(chr((c & 0x3F) + 32) for c in b)


def atari_mask(font: bytes, line: bytes) -> np.ndarray:
    """(8, 336) screenshot-resolution mask (2 px per colour clock, x = 2 (clock - $2C))."""
    m = np.zeros((8, 336), dtype=bool)
    for i, c in enumerate(line):
        for r in range(8):
            g = font[(c & 0x3F) * 8 + r]
            for b in range(8):
                if g & (0x80 >> b):
                    x = 2 * (X0_CLOCK + 8 * i + b - 0x2C)
                    m[r, x:x + 2] = True
    return m


def nes_mask(font: bytes, line: bytes) -> np.ndarray:
    m = np.zeros((8, 256), dtype=bool)
    for i, c in enumerate(line):
        for r in range(8):
            g = font[(c & 0x3F) * 8 + r]
            for b in range(8):
                if g & (0x80 >> b):
                    cl = X0_CLOCK + 8 * i + b
                    m[r, x_nes(cl):x_nes(cl + 1)] = True
    return m


def main() -> int:
    fonts = {k: p.read_bytes()[o:o + 1024] for k, (p, o) in ROMS.items()}
    ram = REF_RAM.read_bytes()
    msgs = messages(ram)
    used = sorted({c & 0x3F for _, b in msgs.values() for c in b})
    differ = [c for c in used if fonts["altirraos-xl"][8 * c:8 * c + 8] != fonts["atari-xl"][8 * c:8 * c + 8]]
    font = fonts["altirraos-xl"]
    # screenshot check: every driving dump whose message line is not blank
    checks = []
    for d in (ROOT / "shots" / "atari", ROOT / "build" / "coverage_scratch"):
        for f in sorted(d.rglob("*_ram.bin")):
            png = f.parent / (f.name[:-8] + ".png")
            r = f.read_bytes()
            if not png.exists() or r[0x0A04] != 0x46 or r[0x3E] & 0x80 or r[0x77E] & 0x80:
                continue
            lms = r[0x0A05] | r[0x0A06] << 8
            line = r[lms:lms + 16]
            if not any(c & 0x3F for c in line):
                continue
            im = np.asarray(Image.open(png).convert("RGB"))[37 - 16:45 - 16]
            on = np.any(im != im[0, 0], axis=2)
            n = int((atari_mask(font, line) != on).sum())
            checks.append({"shot": str(png.relative_to(ROOT)).replace("\\", "/"), "text": text(line), "diff_px": n})
    # NES tiles: all lines precomposed (1 colour: plane 0), dedup
    tiles, index = [], {}
    nt = []
    pics = []
    for name, (a, b) in msgs.items():
        m = nes_mask(font, b)
        pics.append((name, text(b), m))
        row = []
        for tx in range(4, 28):
            t = np.packbits(m[:, 8 * tx:8 * tx + 8], axis=1).tobytes() + bytes(8)
            if t not in index:
                index[t] = len(tiles)
                tiles.append(t)
            row.append(index[t])
        nt.append(row)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "msg.chr").write_bytes(b"".join(tiles))
    (OUT / "msg_nt.bin").write_bytes(bytes(v for r in nt for v in r))
    # per-message CHR-RAM approach: 24 tiles x 8 B (plane 0) per message change
    layout = {"generated_by": "tools/dash_msg.py", "nes_x0": x_nes(X0_CLOCK), "tile_cols": [4, 27], "rows": 8,
              "lines": {k: {"lms": f"${a:04X}", "text": text(b)} for k, (a, b) in msgs.items()},
              "tiles": len(tiles), "note": "tile 0..: plane 0 = text, plane 1 = 0; nametable rows in lines order"}
    (OUT / "layout.json").write_text(json.dumps(layout, indent=1), encoding="utf-8")
    # picture: Atari (screenshot scale x3) vs NES (x4), same physical width
    strips = []
    for name, t, m in pics:
        a = atari_mask(font, msgs[name][1])
        ai = Image.fromarray(np.where(a, 230, 40).astype(np.uint8)).resize((336 * 3, 8 * 4), Image.NEAREST)
        ni = Image.fromarray(np.where(m, 230, 40).astype(np.uint8)).resize((256 * 4, 8 * 4), Image.NEAREST)
        im = Image.new("RGB", (1024 + 1008 + 20, 46), (20, 20, 20))
        ImageDraw.Draw(im).text((4, 0), f"{name}: {t!r}  Atari (x3 of 2-px clocks) | NES (x4)", fill=(255, 255, 0))
        im.paste(ai.convert("RGB"), (0, 12))
        im.paste(ni.convert("RGB"), (1028, 12))
        strips.append(im)
    sheet = Image.new("RGB", (strips[0].width, 48 * len(strips)), (0, 0, 0))
    for i, s in enumerate(strips):
        sheet.paste(s, (0, 48 * i))
    (ROOT / "shots" / "dashboard").mkdir(parents=True, exist_ok=True)
    sheet.save(ROOT / "shots" / "dashboard" / "msg_lines.png")
    rep = {"generated_by": "tools/dash_msg.py", "chars_used": len(used), "glyphs_differ_altirraos_vs_atari_xl": differ,
           "screenshot_checks": checks, "total_diff_px": sum(c["diff_px"] for c in checks),
           "lines": len(msgs), "unique_tiles_all_lines_precomposed": len(tiles),
           "tiles_per_line": 24, "chr_ram_rewrite_per_message_change_bytes": 24 * 8,
           "nametable_rows": 1}
    (ROOT / "tests" / "data" / "dash_msg.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(f"{len(msgs)} lines, {len(used)} chars used, glyphs differing AltirraOS vs Atari XL: {differ}; "
          f"{len(checks)} screenshots checked, {rep['total_diff_px']} px differ; {len(tiles)} unique tiles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
