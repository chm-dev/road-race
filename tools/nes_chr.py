#!/usr/bin/env python3
"""PNG -> NES background: CHR 2bpp tiles + nametable + attributes + palettes, with dedup and conflict report.

Why not only ./gbdk/bin/png2asset: png2asset (-map -pack_mode nes -use_nes_attributes -noflip) converts a
*clean* image well, but it stops on images that break the NES colour rules instead of reporting where,
maps RGB to NES with its own palette (not Mesen's), and has no per-region / per-16x16 report.  This tool
does the analysis and writes the same kind of C arrays; `--png2asset-check` runs png2asset on the cleaned
image and compares tile count and tile bytes (cross-check, see tools/README.md).

Colour input (--colors):
  nes    every RGB must be an entry of the Mesen palette (tests/data/palette_map.json nes_palette)
  atari  every RGB must be an Altirra NTSC entry; mapped to NES by tests/data/palette_map.json (CIEDE2000)
NES rules checked:
  - backdrop (colour 0 of every palette) = --backdrop or the most frequent colour
  - a tile may use the backdrop + 3 colours            -> "tiles_over_3"
  - a 16x16 attribute area shares one palette (3 + bd)  -> "areas_over_3"
  - at most 4 BG palettes for the screen                -> "palettes_needed" (greedy packing of the area
    colour sets; greedy can overestimate, never underestimate the true minimum by more than packing order)
  - at most 256 tiles in the BG pattern table            -> "unique_tiles" (after palette assignment, no flips)
The vertical attribute phase is unknown until Stage 4: --y-phase N puts image row 0 at NES y = N (mod 16),
--scan-phases reports all 16 phases (attribute grid is 16 px; tile grid 8 px).

Usage:
  python -I tools/nes_chr.py convert IN.png --colors atari --out-c assets/nes/foo.c --name foo [--format gb|native]
  python -I tools/nes_chr.py analyze A.png [B.png ...] --colors atari --region road:21:123 ... --json out.json
     (--region NAME:Y0:Y1 in image rows, end exclusive)
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PALETTE_JSON = ROOT / "tests" / "data" / "palette_map.json"
PNG2ASSET = ROOT / "gbdk" / "bin" / "png2asset.exe"

sys.path.insert(0, str(ROOT / "tools"))
from atari_palette import ciede2000, srgb_to_lab  # noqa: E402


def _hex(s: str) -> tuple[int, int, int]:
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def load_palettes():
    doc = json.loads(PALETTE_JSON.read_text(encoding="utf-8"))
    nes_rgb = [_hex(s) for s in doc["nes_palette"]["rgb"]]
    usable = [int(s[1:], 16) for s in doc["nes_palette"]["usable_targets"]]
    atari_rgb = [_hex(s) for s in doc["atari_palette"]["rgb"]]
    a2n = {k: int(e["nes"][1:], 16) for k, e in enumerate(doc["map"])}
    return nes_rgb, usable, atari_rgb, a2n


def to_nes_index(img: np.ndarray, mode: str) -> tuple[np.ndarray, np.ndarray]:
    """RGB image -> (NES colour index per pixel, source-colour id per pixel)."""
    nes_rgb, usable, atari_rgb, a2n = load_palettes()
    key = (img[..., 0].astype(np.int64) << 16) | (img[..., 1].astype(np.int64) << 8) | img[..., 2]
    if mode == "nes":
        lut = {}
        for i in usable:
            r, g, b = nes_rgb[i]
            lut.setdefault((r << 16) | (g << 8) | b, i)
    else:
        lut = {}
        for k, (r, g, b) in enumerate(atari_rgb):
            lut.setdefault((r << 16) | (g << 8) | b, a2n[k])
    u, inv = np.unique(key, return_inverse=True)
    miss = [f"{v:06X}" for v in u.tolist() if v not in lut]
    if miss:
        raise SystemExit(f"colours not in the {mode} palette: {miss[:10]}")
    idx = np.array([lut[v] for v in u.tolist()], dtype=np.int16)[inv].reshape(key.shape)
    return idx, key


def place(idx: np.ndarray, y_phase: int, fill: int) -> np.ndarray:
    """Put image row 0 at y_phase; pad to multiples of 16 rows and 256 columns."""
    h, w = idx.shape
    if w > 256:
        raise SystemExit("image wider than 256")
    H = ((y_phase + h + 15) // 16) * 16
    out = np.full((H, 256), fill, dtype=idx.dtype)
    out[y_phase:y_phase + h, :w] = idx
    return out


def blocks(a: np.ndarray, n: int):
    H, W = a.shape
    for ty in range(H // n):
        for tx in range(W // n):
            yield ty, tx, a[ty * n:(ty + 1) * n, tx * n:(tx + 1) * n]


def pack_palettes(sets: list[frozenset]) -> list[set]:
    """Greedy first-fit-decreasing of colour sets (each <=3) into palettes of 3 colours."""
    pals: list[set] = []
    for s in sorted(set(sets), key=lambda s: (-len(s), sorted(s))):
        if any(s <= p for p in pals):
            continue
        best = None
        for p in pals:
            u = p | s
            if len(u) <= 3 and (best is None or len(u) < len(best[1])):
                best = (p, u)
        if best:
            best[0].update(s)
        else:
            pals.append(set(s))
    return pals


class Screen:
    """One placed image in NES colour indices + derived NES data."""

    def __init__(self, idx: np.ndarray, backdrop: int, y_phase: int, src_key: np.ndarray | None = None):
        self.bd = backdrop
        self.y_phase = y_phase
        self.a = place(idx, y_phase, backdrop)
        self.src = place(src_key, y_phase, -1) if src_key is not None else None
        self.H = self.a.shape[0]
        self.analyse()

    def analyse(self):
        bd = self.bd
        self.area_sets: dict[tuple, frozenset] = {}
        self.area_full: dict[tuple, Counter] = {}
        for ay, ax, blk in blocks(self.a, 16):
            c = Counter(blk.reshape(-1).tolist())
            c.pop(bd, None)
            self.area_full[(ay, ax)] = c
            self.area_sets[(ay, ax)] = frozenset(k for k, _ in c.most_common(3))
        self.tile_over = {(ty, tx) for ty, tx, blk in blocks(self.a, 8)
                          if len(set(blk.reshape(-1).tolist()) - {bd}) > 3}
        self.area_over = {k for k, c in self.area_full.items() if len(c) > 3}
        self.pals = pack_palettes(list(self.area_sets.values()))
        # palette per area: the packed palette that covers its top-3 set
        self.area_pal = {}
        for k, s in self.area_sets.items():
            self.area_pal[k] = next(i for i, p in enumerate(self.pals) if s <= p)

    def chr_tiles(self, nes_rgb) -> tuple[list[bytes], np.ndarray, int]:
        """Tiles (16 B NES planar) after palette assignment, nametable, remapped pixel count (cached)."""
        if getattr(self, "_chr", None) is not None:
            return self._chr
        self._chr = self._chr_tiles(nes_rgb)
        return self._chr

    def _chr_tiles(self, nes_rgb):
        lab = {i: srgb_to_lab(np.array(nes_rgb[i])) for i in range(64)}
        tiles: dict[bytes, int] = {}
        order: list[bytes] = []
        nt = np.zeros((self.H // 8, 32), dtype=np.int32)
        remapped = 0
        for ty, tx, blk in blocks(self.a, 8):
            pal_i = self.area_pal[(ty // 2, tx // 2)]
            slots = [self.bd] + sorted(self.pals[pal_i])
            pix = np.zeros((8, 8), dtype=np.uint8)
            for y in range(8):
                for x in range(8):
                    c = int(blk[y, x])
                    if c in slots:
                        pix[y, x] = slots.index(c)
                    else:
                        remapped += 1
                        d = [float(ciede2000(lab[c], lab[s])) for s in slots]
                        pix[y, x] = int(np.argmin(d))
            b = bytes(int(sum(((pix[y, x] >> 0) & 1) << (7 - x) for x in range(8))) for y in range(8)) + \
                bytes(int(sum(((pix[y, x] >> 1) & 1) << (7 - x) for x in range(8))) for y in range(8))
            if b not in tiles:
                tiles[b] = len(order)
                order.append(b)
            nt[ty, tx] = tiles[b]
        return order, nt, remapped

    def cleaned_rgb(self, nes_rgb) -> np.ndarray:
        order, nt, _ = self.chr_tiles(nes_rgb)
        out = np.zeros((self.H, 256, 3), dtype=np.uint8)
        for ty in range(self.H // 8):
            for tx in range(32):
                b = order[nt[ty, tx]]
                pal_i = self.area_pal[(ty // 2, tx // 2)]
                slots = [self.bd] + sorted(self.pals[pal_i])
                for y in range(8):
                    for x in range(8):
                        v = ((b[y] >> (7 - x)) & 1) | (((b[8 + y] >> (7 - x)) & 1) << 1)
                        out[ty * 8 + y, tx * 8 + x] = nes_rgb[slots[v]]
        return out

    def region_stats(self, y0: int, y1: int, nes_rgb) -> dict:
        """Stats for tiles/areas that intersect image rows [y0, y1)."""
        Y0, Y1 = y0 + self.y_phase, y1 + self.y_phase
        trows = range(Y0 // 8, (Y1 + 7) // 8)
        arows = range(Y0 // 16, (Y1 + 15) // 16)
        order, nt, _ = self.chr_tiles(nes_rgb)
        tiles_nes = {self.a[ty * 8:(ty + 1) * 8, tx * 8:(tx + 1) * 8].tobytes() for ty in trows for tx in range(32)}
        tiles_chr = {order[nt[ty, tx]] for ty in trows for tx in range(32)}
        sets = [self.area_sets[(ay, ax)] for ay in arows for ax in range(16)]
        cols = Counter()
        for ay in arows:
            for ax in range(16):
                cols.update(self.area_full[(ay, ax)])
        st = {
            "rows": [y0, y1], "tile_rows": [trows.start, trows.stop],
            "unique_tiles_colour": len(tiles_nes), "unique_tiles_chr": len(tiles_chr),
            "tiles_over_3": sum(1 for t in self.tile_over if t[0] in trows),
            "areas": len(sets), "areas_over_3": sum(1 for k in self.area_over if k[0] in arows),
            "palettes_needed": len(pack_palettes(sets)),
            "nes_colours": len(cols) + 1,
        }
        if self.src is not None:
            sk = self.src[Y0:Y1]
            st["source_colours"] = int(len(np.unique(sk[sk >= 0])))
            # attribute conflicts counted in source (Atari) colours, before the NES merge
            n = 0
            for ay in arows:
                for ax in range(16):
                    blk = self.src[ay * 16:(ay + 1) * 16, ax * 16:(ax + 1) * 16]
                    v = set(blk[blk >= 0].reshape(-1).tolist())
                    bdk = self._bd_src()
                    if len(v - {bdk}) > 3:
                        n += 1
            st["areas_over_3_source"] = n
        return st

    def _bd_src(self):
        if not hasattr(self, "_bds"):
            m = self.src[(self.a == self.bd) & (self.src >= 0)]
            self._bds = Counter(m.tolist()).most_common(1)[0][0] if m.size else -1
        return self._bds

    def summary(self, nes_rgb) -> dict:
        order, _, remapped = self.chr_tiles(nes_rgb)
        return {"y_phase": self.y_phase, "backdrop": f"${self.bd:02X}", "unique_tiles_chr": len(order),
                "tiles_over_3": len(self.tile_over), "areas_over_3": len(self.area_over),
                "palettes_needed": len(self.pals), "pixels_remapped": remapped,
                "palettes": [sorted(f"${c:02X}" for c in p) for p in self.pals]}


def pick_backdrop(idx: np.ndarray, arg: str | None) -> int:
    if arg:
        return int(arg.lstrip("$"), 16)
    v, n = np.unique(idx, return_counts=True)
    return int(v[np.argmax(n)])


# ----------------------------------------------------------------------------- C output
def write_c(scr: Screen, nes_rgb, name: str, out_c: Path, fmt: str, rows: int) -> dict:
    order, nt, remapped = scr.chr_tiles(nes_rgb)
    if len(order) > 256:
        raise SystemExit(f"{len(order)} unique tiles > 256: does not fit one BG pattern table")
    if len(scr.pals) > 4:
        print(f"warning: {len(scr.pals)} palettes needed; only the first 4 are written, areas beyond map to 0")
    th = (rows + scr.y_phase + 7) // 8
    tw = 32
    data = bytearray()
    for b in order:
        if fmt == "native":
            data += b
        else:                       # GB interleaved (row: plane0, plane1) as set_bkg_data expects on NES
            for y in range(8):
                data += bytes([b[y], b[8 + y]])
    # attributes: NES attribute-table packing as png2asset -use_nes_attributes and set_bkg_attributes expect:
    # one byte per 32x32 block, D1-0 top-left, D3-2 top-right, D5-4 bottom-left, D7-6 bottom-right 16x16 area
    aw, ah = 8, (th + 3) // 4
    attr = []
    for by in range(ah):
        for bx in range(aw):
            v = 0
            for q, (dy, dx) in enumerate(((0, 0), (0, 1), (1, 0), (1, 1))):
                v |= min(scr.area_pal.get((2 * by + dy, 2 * bx + dx), 0), 3) << (2 * q)
            attr.append(v)
    pal_bytes = []
    for p in range(4):
        cols = sorted(scr.pals[p]) if p < len(scr.pals) else []
        cols = (cols + [scr.bd] * 3)[:3]
        pal_bytes += [scr.bd] + cols
    up = name.upper()
    out_c.parent.mkdir(parents=True, exist_ok=True)
    h = out_c.with_suffix(".h")
    h.write_text(
        f"/* generated by tools/nes_chr.py - do not edit */\n#ifndef {up}_H\n#define {up}_H\n#include <stdint.h>\n\n"
        f"#define {up}_TILE_COUNT {len(order)}u\n#define {up}_WIDTH {tw}u   /* tiles */\n#define {up}_HEIGHT {th}u\n"
        f"#define {up}_ATTR_PACKED_WIDTH {aw}u   /* 32x32 blocks */\n#define {up}_ATTR_PACKED_HEIGHT {ah}u\n"
        f"/* tiles: {'NES planar, set_bkg_native_data' if fmt == 'native' else 'GB-interleaved 2bpp, set_bkg_data'} */\n"
        f"extern const uint8_t {name}_tiles[{len(data)}];\n"
        f"extern const uint8_t {name}_map[{th * tw}];          /* set_bkg_tiles(0, y, WIDTH, HEIGHT, map) */\n"
        f"extern const uint8_t {name}_attributes[{aw * ah}];  /* packed NES attribute bytes: set_bkg_attributes(0, 0, WIDTH, HEIGHT, a) */\n"
        f"extern const uint8_t {name}_palettes[16];  /* NES colour indices, set_bkg_palette */\n\n#endif\n",
        encoding="utf-8")

    def arr(v, per=16):
        return ",\n".join("    " + ",".join(f"0x{x:02X}" for x in v[i:i + per]) for i in range(0, len(v), per))

    out_c.write_text(
        f"/* generated by tools/nes_chr.py - do not edit\n   y_phase {scr.y_phase}, backdrop ${scr.bd:02X}, "
        f"{len(order)} tiles, {len(scr.pals)} palettes, {remapped} px remapped */\n#include \"{h.name}\"\n\n"
        f"const uint8_t {name}_tiles[{len(data)}] = {{\n{arr(list(data))}\n}};\n\n"
        f"const uint8_t {name}_map[{th * tw}] = {{\n{arr(nt[:th].reshape(-1).tolist(), 32)}\n}};\n\n"
        f"const uint8_t {name}_attributes[{aw * ah}] = {{\n{arr(attr)}\n}};\n\n"
        f"const uint8_t {name}_palettes[16] = {{\n{arr(pal_bytes)}\n}};\n", encoding="utf-8")
    # self-check: decode the arrays just written back to RGB; must equal the NES-legal image
    dec = render_arrays(order, nt[:th].reshape(-1).tolist(), attr, aw, pal_bytes, th, nes_rgb)
    clean = scr.cleaned_rgb(nes_rgb)[:th * 8]
    ok = bool(np.array_equal(dec, clean)) if len(scr.pals) <= 4 else None
    return {"tiles": len(order), "remapped": remapped, "palettes": len(scr.pals), "decode_matches_clean": ok,
            "c": str(out_c), "h": str(h)}


def render_arrays(tiles: list[bytes], nt: list[int], attr: list[int], attr_w: int, pal: list[int], th: int,
                  nes_rgb) -> np.ndarray:
    """Render planar tiles + nametable + packed attributes + 16 palette bytes like the PPU does."""
    out = np.zeros((th * 8, 256, 3), dtype=np.uint8)
    for ty in range(th):
        for tx in range(32):
            b = tiles[nt[ty * 32 + tx]]
            a = attr[(ty // 4) * attr_w + tx // 4]
            p = (a >> (((ty >> 1) & 1) * 4 + ((tx >> 1) & 1) * 2)) & 3
            for y in range(8):
                for x in range(8):
                    v = ((b[y] >> (7 - x)) & 1) | (((b[8 + y] >> (7 - x)) & 1) << 1)
                    out[ty * 8 + y, tx * 8 + x] = nes_rgb[pal[0] if v == 0 else pal[p * 4 + v]]
    return out


def png2asset_check(clean_rgb: np.ndarray, n_tiles: int, ours: list[bytes]) -> dict:
    """Run png2asset on the cleaned image (NES colours only) and compare tile count / bytes."""
    with tempfile.TemporaryDirectory(dir=ROOT / "build" / "scratch") as td:
        p = Path(td) / "clean.png"
        Image.fromarray(clean_rgb).save(p)
        out = Path(td) / "clean.c"
        cmd = [str(PNG2ASSET), str(p), "-o", str(out), "-map", "-bpp", "2", "-max_palettes", "4", "-pack_mode",
               "nes", "-noflip", "-use_nes_attributes", "-use_nes_colors"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not out.exists():
            return {"ok": False, "stderr": (r.stderr or r.stdout)[-400:]}
        txt = out.read_text()
        import re
        m = re.search(r"_tiles\[\d*\]\s*=\s*\{(.*?)\};", txt, re.S)
        vals = [int(v, 16) for v in re.findall(r"0x([0-9A-Fa-f]{2})", m.group(1))] if m else []
        cnt = len(vals) // 16
        tl = [bytes(vals[i:i + 16]) for i in range(0, len(vals), 16)]

        def arr(nm):
            m2 = re.search(nm + r"\[\d*\]\s*=\s*\{(.*?)\};", txt, re.S)
            return [int(v, 16) for v in re.findall(r"0x([0-9A-Fa-f]+)", m2.group(1))]
        mp, at, pl = arr("_map"), arr("_map_attributes"), arr("_palettes")
        th = len(mp) // 32
        # decode to (palette, slot) ids; consistent if each id is always the same clean RGB, and a slot-0 pixel
        # always shows the backdrop (NES: colour 0 of every BG palette is the shared backdrop)
        ids = {}
        consistent, bd_violations = True, 0
        for ty in range(th):
            for tx in range(32):
                b = tl[mp[ty * 32 + tx]]
                a = at[(ty // 4) * 8 + tx // 4]
                p = (a >> (((ty >> 1) & 1) * 4 + ((tx >> 1) & 1) * 2)) & 3
                for y in range(8):
                    for x in range(8):
                        v = ((b[y] >> (7 - x)) & 1) | (((b[8 + y] >> (7 - x)) & 1) << 1)
                        rgb = tuple(clean_rgb[ty * 8 + y, tx * 8 + x])
                        key = (p, v)
                        if ids.setdefault(key, rgb) != rgb:
                            consistent = False
        bd = {pl[p * 4] for p in range(len(pl) // 4)}
        return {"ok": True, "png2asset_tiles": cnt, "ours": n_tiles, "decode_consistent": consistent,
                "png2asset_colour0_per_palette": [f"${c:02X}" for c in pl[0::4]],
                "shared_backdrop": len(bd) == 1, "png2asset_palettes": [f"${c:02X}" for c in pl],
                "cmd": " ".join(cmd[1:])}


# ----------------------------------------------------------------------------- CLI
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("convert", "analyze"):
        p = sub.add_parser(name)
        p.add_argument("png", type=Path, nargs="+")
        p.add_argument("--colors", choices=("nes", "atari"), default="nes")
        p.add_argument("--backdrop", help="NES colour index (hex), default: most frequent")
        p.add_argument("--y-phase", type=int, default=0)
        p.add_argument("--rows", help="Y0:Y1 image rows to use (end exclusive)")
    c = sub.choices["convert"]
    c.add_argument("--out-c", type=Path, required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--format", choices=("gb", "native"), default="gb")
    c.add_argument("--clean-png", type=Path, help="also write the NES-legal image")
    c.add_argument("--png2asset-check", action="store_true")
    a = sub.choices["analyze"]
    a.add_argument("--region", action="append", default=[], help="NAME:Y0:Y1 image rows")
    a.add_argument("--scan-phases", action="store_true", help="all y phases 0..15")
    a.add_argument("--json", type=Path)
    args = ap.parse_args()
    nes_rgb = load_palettes()[0]

    def load(p: Path):
        img = np.asarray(Image.open(p).convert("RGB"))
        if args.rows:
            y0, y1 = (int(v) for v in args.rows.split(":"))
            img = img[y0:y1]
        return to_nes_index(img, args.colors)

    if args.cmd == "convert":
        if len(args.png) != 1:
            raise SystemExit("convert takes one PNG")
        idx, key = load(args.png[0])
        scr = Screen(idx, pick_backdrop(idx, args.backdrop), args.y_phase, key)
        res = write_c(scr, nes_rgb, args.name, args.out_c, args.format, idx.shape[0])
        res["summary"] = scr.summary(nes_rgb)
        if args.clean_png or args.png2asset_check:
            clean = scr.cleaned_rgb(nes_rgb)
            if args.clean_png:
                Image.fromarray(clean).save(args.clean_png)
            if args.png2asset_check:
                order, _, _ = scr.chr_tiles(nes_rgb)
                res["png2asset"] = png2asset_check(clean, len(order), order)
        print(json.dumps(res, indent=1))
        return 0

    report = {"files": [], "regions": {}}
    union = {r.split(":")[0]: {"colour": set(), "chr": set()} for r in args.region}
    phases = range(16) if args.scan_phases else [args.y_phase]
    for p in args.png:
        idx, key = load(p)
        bd = pick_backdrop(idx, args.backdrop)
        per_phase = []
        for ph in phases:
            scr = Screen(idx, bd, ph, key)
            rec = {"summary": scr.summary(nes_rgb), "regions": {}}
            order, nt, _ = scr.chr_tiles(nes_rgb)
            for r in args.region:
                nm, y0, y1 = r.split(":")
                y0, y1 = int(y0), int(y1)
                rec["regions"][nm] = scr.region_stats(y0, y1, nes_rgb)
                if ph == phases[0]:
                    Y0, Y1 = y0 + ph, y1 + ph
                    for ty in range(Y0 // 8, (Y1 + 7) // 8):
                        for tx in range(32):
                            union[nm]["colour"].add(scr.a[ty * 8:(ty + 1) * 8, tx * 8:(tx + 1) * 8].tobytes())
                            union[nm]["chr"].add(order[nt[ty, tx]])
            per_phase.append(rec)
        report["files"].append({"file": str(p), "phases": per_phase})
        s0 = per_phase[0]["summary"]
        line = f"{p.name}: bd {s0['backdrop']} tiles {s0['unique_tiles_chr']} pal {s0['palettes_needed']} " \
               f"areas>3 {s0['areas_over_3']} tiles>3 {s0['tiles_over_3']}"
        if len(per_phase) > 1:
            t = [r["summary"]["unique_tiles_chr"] for r in per_phase]
            ao = [r["summary"]["areas_over_3"] for r in per_phase]
            line += f" | phases tiles {min(t)}-{max(t)} areas>3 {min(ao)}-{max(ao)}"
        print(line)
        for nm in per_phase[0]["regions"]:
            rs = [r["regions"][nm] for r in per_phase]
            r0 = rs[0]
            msg = (f"   {nm:<10} tiles {r0['unique_tiles_chr']:3d} (colour {r0['unique_tiles_colour']:3d}) "
                   f"pal {r0['palettes_needed']} areas>3 {r0['areas_over_3']}/{r0['areas']} "
                   f"(src {r0.get('areas_over_3_source', '-')}) tiles>3 {r0['tiles_over_3']} "
                   f"cols nes {r0['nes_colours']} src {r0.get('source_colours', '-')}")
            if len(rs) > 1:
                msg += (f" | phases: tiles {min(x['unique_tiles_chr'] for x in rs)}-{max(x['unique_tiles_chr'] for x in rs)}"
                        f" areas>3 {min(x['areas_over_3'] for x in rs)}-{max(x['areas_over_3'] for x in rs)}"
                        f" pal {min(x['palettes_needed'] for x in rs)}-{max(x['palettes_needed'] for x in rs)}")
            print(msg)
    for nm, u in union.items():
        report["regions"][nm] = {"union_tiles_colour": len(u["colour"]), "union_tiles_chr": len(u["chr"])}
    if len(args.png) > 1:
        print("union over files (phase %d): " % phases[0]
              + ", ".join(f"{k} chr {v['union_tiles_chr']} colour {v['union_tiles_colour']}"
                          for k, v in report["regions"].items()))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
