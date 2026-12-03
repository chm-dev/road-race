#!/usr/bin/env python3
"""Atari (Altirra NTSC) -> NES (Mesen 2C02) colour mapping (Stage 3/4 art pipeline, gate G3 input).

Palette sources (nothing typed in by hand):
  Atari  Altirra itself, NTSC, captured by `--fetch`: an AltirraBridgeServer on --port (6700-6799)
         is configured `video=ntsc`, `boot_bare()` (DMA off, CPU parked), then COLBK is written with
         every even colour byte and one frame is rendered per value; the RGB of the rendered frame
         (`rawscreen`) is the palette entry.  `a.palette()` (the bridge's "GTIA analysis palette")
         is captured too and compared.  The same session measures the screenshot geometry: a player
         at HPOSP0=$30 / $C8 (GRAFP0=$FF) gives the screenshot x of colour clock $30 (normal
         playfield left edge), and a one-scanline player gives the screenshot y of a beam line.
  NES    Mesen (MesenCE-MCP/settings.json, `Nes.UserPalette`, 64 ARGB entries = Mesen's default
         2C02 NTSC palette as shipped in this workspace).  Checked against real Mesen output: every
         RGB in shots/stage0/nes_kernel_*.png and shots/stage2/*.png must be one of the 64 entries.

Mapping: sRGB (D65) -> CIELAB -> CIEDE2000 nearest over the usable NES colours (no $0D, no $xE/$xF
mirrors, $0F canonical black, duplicates by RGB collapsed to the lowest index).  The poor-match
threshold is derived from the NES palette itself (see `threshold` in the JSON).

Usage:
    python -I tools/atari_palette.py --fetch --port 6710     # capture from Altirra (+ map, JSON, swatch)
    python -I tools/atari_palette.py                         # re-map from the stored JSON (offline)
Outputs: tests/data/palette_map.json, shots/palette/atari_vs_nes.png
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT_JSON = ROOT / "tests" / "data" / "palette_map.json"
OUT_PNG = ROOT / "shots" / "palette" / "atari_vs_nes.png"
MESEN_SETTINGS = ROOT / "MesenCE-MCP" / "settings.json"
SCRATCH_CAP = ROOT / "build" / "scratch" / "altirra_palette_capture.json"
RR_PALETTE = Path(r"C:\dev\AI\!ATARI_PORTS\river-raid-port\assets\atari\palette_altirra_ntsc.bin")

# GTIA registers (hwpoke)
HPOSP0, SIZEP0, GRAFP0, COLPM0, COLBK, PRIOR, GRACTL = 0xD000, 0xD008, 0xD00D, 0xD012, 0xD01A, 0xD01B, 0xD01D


# ----------------------------------------------------------------------------- colour science
def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """rgb: (...,3) 0..255 -> CIELAB (D65, 2 deg)."""
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def ciede2000(lab1: np.ndarray, lab2: np.ndarray) -> np.ndarray:
    """CIEDE2000 (Sharma, Wu, Dalal 2005), kL=kC=kH=1; broadcasts."""
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cb = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25.0 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp, dCp = L2 - L1, C2p - C1p
    dh = h2p - h1p
    dh = np.where(C1p * C2p == 0, 0, np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh)))
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh / 2))
    Lbp, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    hs = h1p + h2p
    hbp = np.where(C1p * C2p == 0, hs,
                   np.where(np.abs(h1p - h2p) <= 180, hs / 2, np.where(hs < 360, (hs + 360) / 2, (hs - 360) / 2)))
    T = (1 - 0.17 * np.cos(np.radians(hbp - 30)) + 0.24 * np.cos(np.radians(2 * hbp))
         + 0.32 * np.cos(np.radians(3 * hbp + 6)) - 0.20 * np.cos(np.radians(4 * hbp - 63)))
    dth = 30 * np.exp(-(((hbp - 275) / 25) ** 2))
    Rc = 2 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25.0 ** 7))
    Sl = 1 + 0.015 * (Lbp - 50) ** 2 / np.sqrt(20 + (Lbp - 50) ** 2)
    Sc = 1 + 0.045 * Cbp
    Sh = 1 + 0.015 * Cbp * T
    Rt = -np.sin(np.radians(2 * dth)) * Rc
    return np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def _selftest_ciede2000() -> None:
    # Sharma et al. 2005 test data, pairs 1, 7, 17, 25
    pairs = [((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485), 2.0425),
             ((50.0, 0.0, 0.0), (50.0, -1.0, 2.0), 2.3669),
             ((50.0, 2.5, 0.0), (73.0, 25.0, -18.0), 27.1492),
             ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644)]
    for p1, p2, want in pairs:
        got = float(ciede2000(np.array(p1), np.array(p2)))
        assert abs(got - want) < 1e-4, (p1, p2, got, want)


# ----------------------------------------------------------------------------- palettes
def mesen_palette() -> list[list[int]]:
    s = json.loads(MESEN_SETTINGS.read_text(encoding="utf-8-sig"))
    pal = s["Nes"]["UserPalette"]
    assert len(pal) == 64, len(pal)
    return [[(v >> 16) & 255, (v >> 8) & 255, v & 255] for v in pal]


def check_png_colours(paths: list[Path], pal: list[list[int]]) -> dict:
    """Every RGB in the given PNGs must be a palette entry."""
    keys = {(r << 16) | (g << 8) | b for r, g, b in pal}
    res = {"files": 0, "colours": 0, "missing": []}
    for p in paths:
        im = np.asarray(Image.open(p).convert("RGB")).reshape(-1, 3).astype(np.int64)
        u = set(np.unique(im[:, 0] << 16 | im[:, 1] << 8 | im[:, 2]).tolist())
        res["files"] += 1
        res["colours"] += len(u)
        miss = sorted(u - keys)
        if miss:
            res["missing"].append({"file": str(p.relative_to(ROOT)), "rgb": [f"{m:06X}" for m in miss[:8]]})
    return res


def usable_nes(pal: list[list[int]]) -> list[int]:
    """NES indices allowed as mapping targets: no $0D, no $xE/$xF except $0F; RGB duplicates collapsed."""
    seen: dict[tuple, int] = {}
    out = []
    order = [0x0F] + [i for i in range(64) if i != 0x0F]
    for i in order:
        if i == 0x0D or ((i & 0x0F) in (0x0E, 0x0F) and i != 0x0F):
            continue
        key = tuple(pal[i])
        if key in seen:
            continue
        seen[key] = i
        out.append(i)
    return sorted(out)


# ----------------------------------------------------------------------------- Altirra capture
def fetch_altirra(port: int) -> dict:
    sys.path.insert(0, str(ROOT / "tools"))
    from atari_profile import start_server  # noqa: E402
    from altirra_bridge import AltirraBridge  # noqa: E402

    proc, token = start_server(port, ROOT / "build" / "scratch" / f"altirra_palette_{port}")
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.config("artifact", "none")
        cfg = a.config()
        a.boot_bare()
        a.frame(5); a.ping()
        analysis = a.palette()
        for reg, v in ((GRACTL, 0), (PRIOR, 0), (SIZEP0, 0), (GRAFP0, 0), (HPOSP0, 0)):
            a.hwpoke(reg, v)

        def frame_rgb():
            a.frame(1); a.ping()
            fr = a.rawscreen()
            px = np.frombuffer(fr.pixels_rgba(), dtype=np.uint8).reshape(fr.height, fr.width, 4)[:, :, :3]
            return px

        rendered, nonuniform = [], 0
        for c in range(0, 256, 2):
            a.hwpoke(COLBK, c)
            a.frame(1); a.ping()            # let the register settle for a whole frame
            px = frame_rgb()
            u = np.unique(px.reshape(-1, 3), axis=0)
            if len(u) != 1:
                nonuniform += 1
            mid = px[px.shape[0] // 2, px.shape[1] // 2]
            rendered.append([int(mid[0]), int(mid[1]), int(mid[2])])

        # geometry: a player 8 clocks wide at HPOSP0, COLPM0 white over COLBK black
        geo = {}
        a.hwpoke(COLBK, 0x00); a.hwpoke(COLPM0, 0x0E); a.hwpoke(GRAFP0, 0xFF)
        for hp in (0x30, 0xC8):
            a.hwpoke(HPOSP0, hp)
            a.frame(1); a.ping()
            px = frame_rgb()
            row = px[px.shape[0] // 2].astype(int).sum(axis=1)
            xs = np.nonzero(row > 300)[0]
            geo[f"hpos_{hp:02X}"] = [int(xs.min()), int(xs.max())] if len(xs) else None
        geo["raw_size"] = [int(px.shape[1]), int(px.shape[0])]
        shot = np.asarray(Image.open(__import__("io").BytesIO(a.screenshot())).convert("RGB"))
        geo["png_size"] = [int(shot.shape[1]), int(shot.shape[0])]

        # vertical: player on one scanline only (GRAFP0 written mid-frame while paused)
        a.hwpoke(GRAFP0, 0x00); a.hwpoke(HPOSP0, 0x80)
        a.frame(1); a.ping()
        target = 120
        vert = None
        for _ in range(400):
            st = a.antic()
            if int(st.get("beam_y", -1)) == target:
                a.hwpoke(GRAFP0, 0xFF)
                a.scanlines(1)
                a.hwpoke(GRAFP0, 0x00)
                a.frame(1); a.ping()
                break
            a.scanlines(1)
        # the frame that contains the line is the one just completed; take both images
        rawpx = None
        try:
            fr = a.rawscreen()
            rawpx = np.frombuffer(fr.pixels_rgba(), dtype=np.uint8).reshape(fr.height, fr.width, 4)[:, :, :3]
            shot = np.asarray(Image.open(__import__("io").BytesIO(a.screenshot())).convert("RGB"))
            ys_raw = np.nonzero(rawpx.astype(int).sum(axis=2).max(axis=1) > 300)[0]
            ys_png = np.nonzero(shot.astype(int).sum(axis=2).max(axis=1) > 300)[0]
            vert = {"beam_y_written": target,
                    "raw_rows": ys_raw.tolist()[:4], "png_rows": ys_png.tolist()[:4]}
        except Exception as e:  # noqa: BLE001
            vert = {"error": repr(e)}
        geo["vertical"] = vert
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    return {"config": {k: cfg.get(k) for k in ("video", "machine", "artifact") if isinstance(cfg, dict)},
            "analysis_palette_hex": analysis.hex(), "rendered": rendered,
            "rendered_nonuniform_frames": nonuniform, "geometry": geo}


# ----------------------------------------------------------------------------- mapping
def build(cap: dict) -> dict:
    _selftest_ciede2000()
    atari = cap["rendered"]                       # 128 entries, index = byte >> 1
    ana = bytes.fromhex(cap["analysis_palette_hex"])
    ana_even = [list(ana[c * 3:c * 3 + 3]) for c in range(0, 256, 2)]
    ana_odd_alias = all(ana[c * 3:c * 3 + 3] == ana[(c - 1) * 3:(c - 1) * 3 + 3] for c in range(1, 256, 2))
    ana_diff = sum(1 for a, b in zip(atari, ana_even) if a != b)
    rr = None
    if RR_PALETTE.exists():
        rb = RR_PALETTE.read_bytes()
        rr_list = [list(rb[i * 3:i * 3 + 3]) for i in range(0, 256, 2)] if len(rb) == 768 else \
            [list(rb[i * 3:i * 3 + 3]) for i in range(128)]
        rr = {"file": str(RR_PALETTE), "bytes": len(rb),
              "entries_differing_from_rendered": sum(1 for a, b in zip(atari, rr_list) if a != b)}

    nes = mesen_palette()
    nes_check = check_png_colours(sorted((ROOT / "shots" / "stage0").glob("nes_kernel_*.png"))
                                  + sorted((ROOT / "shots" / "stage2").glob("*.png")), nes)
    atari_shots = sorted(p for p in (ROOT / "shots" / "atari").rglob("*.png") if not p.name.startswith("montage"))
    atari_check = check_png_colours(atari_shots, atari)

    cand = usable_nes(nes)
    lab_n = srgb_to_lab(np.array([nes[i] for i in cand]))
    lab_a = srgb_to_lab(np.array(atari))
    d = ciede2000(lab_a[:, None, :], lab_n[None, :, :])          # (128, n)
    # thresholds from the usable NES palette's own spacing (nearest-neighbour CIEDE2000):
    #   fair  > half the median spacing (a closer NES colour would exist if the palette were evenly filled)
    #   poor  > the median spacing (the error is larger than the usual step between neighbouring NES colours:
    #           the NES palette has a gap there, no nearby alternative)
    dn = ciede2000(lab_n[:, None, :], lab_n[None, :, :])
    np.fill_diagonal(dn, np.inf)
    nn = dn.min(axis=1)
    thr = round(float(np.median(nn)), 2)
    fair = round(thr / 2, 2)
    # Atari colours actually seen in the screenshots (RGB -> byte; rendered entries are unique)
    rgb2idx = {tuple(c): k for k, c in enumerate(atari)}
    used: dict[int, int] = {}
    for p in atari_shots:
        im = np.asarray(Image.open(p).convert("RGB")).reshape(-1, 3)
        for c in np.unique(im, axis=0):
            k = rgb2idx.get(tuple(int(x) for x in c))
            if k is not None:
                used[k] = used.get(k, 0) + 1

    entries = []
    for k in range(128):
        order = np.argsort(d[k])
        best, second = int(order[0]), int(order[1])
        entries.append({
            "atari": f"${2 * k:02X}", "atari_rgb": "%02X%02X%02X" % tuple(atari[k]),
            "nes": f"${cand[best]:02X}", "nes_rgb": "%02X%02X%02X" % tuple(nes[cand[best]]),
            "de2000": round(float(d[k, best]), 2),
            "second": f"${cand[second]:02X}", "second_de2000": round(float(d[k, second]), 2),
            "poor": bool(d[k, best] > thr), "fair": bool(fair < d[k, best] <= thr),
            "seen_in_shots": used.get(k, 0),
        })
    dist = np.array([e["de2000"] for e in entries])
    return {
        "generated_by": "tools/atari_palette.py",
        "atari_palette": {
            "source": "Altirra (AltirraBridgeServer) video=ntsc, artifact=none, boot_bare; COLBK = each even byte, "
                      "RGB of the rendered frame (rawscreen). Index = colour byte >> 1 (GTIA ignores bit 0).",
            "config": cap.get("config"),
            "rgb": ["%02X%02X%02X" % tuple(c) for c in atari],
            "rendered_nonuniform_frames": cap.get("rendered_nonuniform_frames"),
            "bridge_analysis_palette": {"entries_differing_from_rendered": ana_diff, "odd_alias_even": ana_odd_alias},
            "river_raid_palette_bin": rr,
            "screenshot_check": {**atari_check, "note": "every RGB in shots/atari/**/*.png must be a rendered entry"},
        },
        "nes_palette": {
            "source": "Mesen (MesenCE-MCP/settings.json Nes.UserPalette, ARGB) = Mesen default 2C02 NTSC palette",
            "rgb": ["%02X%02X%02X" % tuple(c) for c in nes],
            "usable_targets": [f"${i:02X}" for i in cand],
            "screenshot_check": {**nes_check,
                                 "note": "every RGB in Mesen screenshots shots/stage0/nes_kernel_*.png, shots/stage2/*.png"},
        },
        "metric": "CIEDE2000 (kL=kC=kH=1) on CIELAB D65 from sRGB",
        "threshold": {
            "poor_de2000_above": thr, "fair_de2000_above": fair,
            "rule": "poor = error above the median nearest-neighbour CIEDE2000 between usable NES colours (larger than "
                    "the usual step between two neighbouring NES colours: the NES palette has a gap there); fair = above "
                    "half of it. For scale (Sharma 2005): dE00 ~1-2 visible on close look, >~5 clearly different.",
            "nes_nn_median": round(float(np.median(nn)), 2), "nes_nn_min": round(float(nn.min()), 2),
            "nes_nn_max": round(float(nn.max()), 2),
        },
        "stats": {"median": round(float(np.median(dist)), 2), "p90": round(float(np.percentile(dist, 90)), 2),
                  "max": round(float(dist.max()), 2), "poor_count": int(sum(e["poor"] for e in entries)),
                  "fair_count": int(sum(e["fair"] for e in entries)),
                  "seen_in_shots": len(used), "seen_poor": sorted(f"${2 * k:02X}" for k in used if entries[k]["poor"])},
        "geometry": cap.get("geometry"),
        "map": entries,
        "capture": cap,
    }


def swatch(doc: dict, path: Path) -> None:
    """16 hues x 8 lums; each cell: Atari colour top, NES match bottom, red frame if poor."""
    cw, ch, pad, top = 44, 40, 2, 18
    W, H = 16 * cw + 70, 8 * (ch + pad) + top + 4
    im = Image.new("RGB", (W, H), (32, 32, 32))
    dr = ImageDraw.Draw(im)
    dr.text((4, 2), f"top: Altirra NTSC   bottom: nearest Mesen 2C02 (CIEDE2000)   red = dE > "
                    f"{doc['threshold']['poor_de2000_above']}", fill=(230, 230, 230))
    for e in doc["map"]:
        v = int(e["atari"][1:], 16)
        hue, lum = v >> 4, (v >> 1) & 7
        x, y = 60 + hue * cw, top + lum * (ch + pad)
        ar = tuple(int(e["atari_rgb"][i:i + 2], 16) for i in (0, 2, 4))
        nr = tuple(int(e["nes_rgb"][i:i + 2], 16) for i in (0, 2, 4))
        dr.rectangle([x, y, x + cw - 3, y + ch // 2 - 1], fill=ar)
        dr.rectangle([x, y + ch // 2, x + cw - 3, y + ch - 1], fill=nr)
        if e["poor"]:
            dr.rectangle([x, y, x + cw - 3, y + ch - 1], outline=(255, 0, 0))
        lumv = sum(nr) / 3
        dr.text((x + 2, y + ch // 2 + 1), e["nes"][1:], fill=(0, 0, 0) if lumv > 110 else (255, 255, 255))
        if hue == 0:
            dr.text((4, y + ch // 2 - 6), f"lum {lum * 2:X}", fill=(200, 200, 200))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fetch", action="store_true", help="capture the Atari palette + geometry from Altirra")
    ap.add_argument("--port", type=int, default=6710)
    args = ap.parse_args()
    if args.fetch:
        if not 6700 <= args.port <= 6799:
            raise SystemExit("--port must be in 6700-6799")
        cap = fetch_altirra(args.port)
        SCRATCH_CAP.parent.mkdir(parents=True, exist_ok=True)
        SCRATCH_CAP.write_text(json.dumps(cap) + "\n", encoding="utf-8")
    elif not OUT_JSON.exists() and SCRATCH_CAP.exists():
        cap = json.loads(SCRATCH_CAP.read_text(encoding="utf-8"))
    else:
        if not OUT_JSON.exists():
            raise SystemExit(f"{OUT_JSON} missing: run with --fetch first")
        cap = json.loads(OUT_JSON.read_text(encoding="utf-8"))["capture"]
    doc = build(cap)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    swatch(doc, OUT_PNG)
    ap_ = doc["atari_palette"]
    print(f"atari: screenshot check {ap_['screenshot_check']['files']} files, missing "
          f"{len(ap_['screenshot_check']['missing'])}; analysis palette differs in "
          f"{ap_['bridge_analysis_palette']['entries_differing_from_rendered']} entries; RR bin {ap_['river_raid_palette_bin']}")
    nc = doc["nes_palette"]["screenshot_check"]
    print(f"nes: Mesen screenshot check {nc['files']} files, missing {len(nc['missing'])}")
    print(f"threshold dE00 > {doc['threshold']['poor_de2000_above']}  stats {doc['stats']}")
    print("geometry", json.dumps(doc["geometry"]))
    print("poor:", " ".join(f"{e['atari']}->{e['nes']}({e['de2000']}){'*' if e['seen_in_shots'] else ''}"
                            for e in doc["map"] if e["poor"]))
    print("seen in shots:", " ".join(f"{e['atari']}->{e['nes']}({e['de2000']})" for e in doc["map"] if e["seen_in_shots"]))
    print(f"wrote {OUT_JSON.relative_to(ROOT)} and {OUT_PNG.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
