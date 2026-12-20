#!/usr/bin/env python3
"""Gameplay visual mockups for the Game Boy (DMG) and Game Boy Color ports (planning only).

Builds 160x144 driving screens from extracted Altirra NTSC screenshots:
  * 10 horizon rows (cropped from the bottom 10 of the Atari's 13 horizon lines)
  * 102 road rows, native 1:1 Atari mode-E pixels (160 px wide)
  * 32 dashboard rows, the Atari hi-res dashboard squeezed 2:1 horizontally
The 160x144 screen is complete (10 + 102 + 32 = 144).

Outputs (shots/gb_mockups/):
  gb_*_driving_{day,night}.png      raw 160x144 mockups
  gb_*_driving_{day,night}_4x.png   4x nearest viewing copies
  gb_driving_sheet.png              2x2 labeled sheet (GBC/DMG x day/night)
  gb_driving_day_message.png        day GBC with the "GAS ON RIGHT" line overlaid
  mockup_report.json                layout, palettes, palette/tile feasibility numbers
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "shots" / "gb_mockups"
OUT.mkdir(parents=True, exist_ok=True)

DAY_PNG = ROOT / "shots" / "atari" / "survey" / "drive_cruise_600.png"
NIGHT_PNG = ROOT / "shots" / "spike_a_flicker" / "atari_night" / "night_00000.png"

W, H = 160, 144
SRC_X0 = 8                              # native Atari pixel p is screenshot x = 8 + 2p
HORIZON_SRC = range(57, 67)             # 10 rows (Atari horizon rows 3..12)
ROAD_SRC = range(67, 169)               # 102 rows
DASH_SRC = range(169, 201)              # 32 rows

# Classic DMG display shades: 0 lightest ... 3 darkest.
DMG_SHADES = [(155, 188, 15), (139, 172, 15), (48, 98, 48), (15, 56, 15)]

# Source-colour -> DMG shade. Explicit maps keep the road/ground/edge contrast readable.
DAY_SHADE = {
    (76, 98, 218): 1,    # sky / blue car body
    (205, 198, 210): 0,  # cloud / light detail
    (103, 0, 0): 2,      # mountains
    (54, 0, 0): 3,
    (173, 82, 22): 2,
    (54, 79, 0): 2,      # ground
    (0, 2, 0): 3,        # road
    (131, 41, 0): 1,     # lane / road edge
    (90, 0, 0): 1,
    (40, 0, 0): 1,
    (0, 0, 0): 3,        # dashboard background
    (0, 130, 103): 0,    # traffic car
    (170, 164, 173): 1,  # dashboard grey
    (0, 20, 99): 2,      # box / dark blue
    (148, 161, 255): 0,  # digits
    (203, 213, 85): 0,   # fuel / needle
    (167, 179, 39): 0,
    (255, 170, 191): 0,
    (254, 135, 155): 0,
}
NIGHT_SHADE = {
    (22, 21, 23): 2,     # night sky
    (0, 0, 0): 3,        # road / silhouettes
    (62, 60, 63): 2,
    (103, 100, 106): 1,
    (131, 126, 133): 1,
    (170, 164, 173): 1,
    (76, 98, 218): 1,
    (0, 20, 99): 2,
    (148, 161, 255): 0,
    (203, 213, 85): 0,
    (167, 179, 39): 0,
    (255, 170, 191): 0,
    (254, 135, 155): 0,
    (183, 66, 142): 1,
}

# GBC: 8 BG palettes x 4 colours. Colours are quantised to RGB555. Tiles whose colours
# do not all occur in the assigned palette get their odd colours snapped to the nearest one.
DAY_PALETTES = [
    ("sky/horizon", [(76, 98, 218), (205, 198, 210), (103, 0, 0), (173, 82, 22)]),
    ("ground/horizon", [(54, 79, 0), (103, 0, 0), (54, 0, 0), (173, 82, 22)]),
    ("road", [(54, 79, 0), (0, 2, 0), (131, 41, 0), (90, 0, 0)]),
    ("road/edge", [(0, 2, 0), (40, 0, 0), (54, 79, 0), (173, 82, 22)]),
    ("road/traffic", [(0, 2, 0), (54, 79, 0), (0, 130, 103), (76, 98, 218)]),
    ("dash/text", [(0, 0, 0), (170, 164, 173), (0, 20, 99), (148, 161, 255)]),
    ("dash/yellow", [(0, 0, 0), (170, 164, 173), (203, 213, 85), (167, 179, 39)]),
    ("dash/red", [(0, 0, 0), (170, 164, 173), (255, 170, 191), (254, 135, 155)]),
]
NIGHT_PALETTES = [
    ("sky/horizon", [(22, 21, 23), (0, 0, 0), (62, 60, 63), (103, 100, 106)]),
    ("horizon-hi", [(22, 21, 23), (0, 0, 0), (103, 100, 106), (131, 126, 133)]),
    ("road", [(0, 0, 0), (62, 60, 63), (103, 100, 106), (131, 126, 133)]),
    ("road/car", [(0, 0, 0), (76, 98, 218), (0, 20, 99), (170, 164, 173)]),
    ("dash/text", [(0, 0, 0), (170, 164, 173), (0, 20, 99), (148, 161, 255)]),
    ("dash/yellow", [(0, 0, 0), (170, 164, 173), (203, 213, 85), (167, 179, 39)]),
    ("dash/red", [(0, 0, 0), (170, 164, 173), (255, 170, 191), (254, 135, 155)]),
    ("dash/magenta", [(0, 0, 0), (170, 164, 173), (183, 66, 142), (62, 60, 63)]),
]


def gb_rgb(c):
    """Quantise to GBC 15-bit colour (5 bits per channel)."""
    return tuple(v & 0xF8 for v in c)


def dist2(a, b):
    return sum((a[i] - b[i]) ** 2 for i in range(3))


def load_native(path):
    """Return the 160x144 Atari-native colour grid for a driving screenshot."""
    im = Image.open(path).convert("RGB")
    px = im.load()
    rows = []
    src = list(HORIZON_SRC) + list(ROAD_SRC) + list(DASH_SRC)
    assert len(src) == H
    for y in src:
        rows.append([px[SRC_X0 + 2 * x, y] for x in range(W)])
    return rows


def to_dmg(rows, shade_map):
    out = Image.new("RGB", (W, H))
    px = out.load()
    missing = Counter()
    for y in range(H):
        for x in range(W):
            c = rows[y][x]
            sh = shade_map.get(c)
            if sh is None:
                # luminance fallback, should not be hit on the used screenshots
                missing[c] += 1
                lum = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
                sh = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
            px[x, y] = DMG_SHADES[sh]
    return out, dict(missing)


def to_gbc(rows, palettes):
    """Tile-quantise to 8 palettes x 4 colours (RGB555) and return the image plus stats."""
    pals = [(name, [gb_rgb(c) for c in cols]) for name, cols in palettes]
    out = Image.new("RGB", (W, H))
    px = out.load()
    chosen_by_tile = {}
    tile_hist = Counter()
    tiles_remapped = 0
    pixels_remapped = 0
    for ty in range(H // 8):
        for tx in range(W // 8):
            tile = [rows[ty * 8 + dy][tx * 8 + dx] for dy in range(8) for dx in range(8)]
            colors = set(tile)
            best = None
            for name, pal in pals:
                mapping = {c: min(pal, key=lambda p: dist2(c, p)) for c in colors}
                cost = sum(dist2(c, mapping[c]) for c in tile)
                exact = all(mapping[c] == gb_rgb(c) for c in colors)
                key = (cost, 0 if exact else 1)
                if best is None or key < best[0]:
                    best = (key, name, mapping)
            _, name, mapping = best
            chosen_by_tile[(tx, ty)] = name
            tile_hist[name] += 1
            changed = any(mapping[c] != gb_rgb(c) for c in colors)
            if changed:
                tiles_remapped += 1
            for i, c in enumerate(tile):
                if mapping[c] != gb_rgb(c):
                    pixels_remapped += 1
                px[tx * 8 + (i % 8), ty * 8 + (i // 8)] = mapping[c]
    return out, {
        "palettes": {name: [list(c) for c in cols] for name, cols in pals},
        "tiles_by_palette": dict(tile_hist),
        "tiles_remapped": tiles_remapped,
        "pixels_remapped": pixels_remapped,
        "tiles": (W // 8) * (H // 8),
    }


def message_strip(text_row_path, y_src):
    """160x8 message strip cut from the Atari message row (native resolution)."""
    im = Image.open(text_row_path).convert("RGB")
    px = im.load()
    rows = []
    for y in range(y_src, y_src + 8):
        rows.append([px[SRC_X0 + 2 * x, y] for x in range(W)])
    return rows


def dmg_strip(rows, shade_map):
    out = Image.new("RGB", (W, 8))
    px = out.load()
    for y in range(8):
        for x in range(W):
            c = rows[y][x]
            sh = shade_map.get(c)
            if sh is None:
                lum = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
                sh = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
            px[x, y] = DMG_SHADES[sh]
    return out


def overlay_message(img, strip):
    """Draw an 8-row message strip over the top 8 rows of a mockup."""
    out = img.copy()
    out.paste(strip, (0, 0))
    return out


def scale4(im):
    return im.resize((W * 4, H * 4), Image.NEAREST)


def main():
    day_rows = load_native(DAY_PNG)
    night_rows = load_native(NIGHT_PNG)
    report = {
        "source_day": str(DAY_PNG.relative_to(ROOT)).replace("\\", "/"),
        "source_night": str(NIGHT_PNG.relative_to(ROOT)).replace("\\", "/"),
        "layout": {
            "screen": [W, H],
            "horizon_rows": 10,
            "road_rows": 102,
            "dashboard_rows": 32,
            "horizon_source_rows": [57, 66],
            "road_source_rows": [67, 168],
            "dashboard_source_rows": [169, 200],
            "dashboard_scale_x": "2:1 nearest",
            "native_x_rule": "screenshot x = 8 + 2*p, p = 0..159",
        },
        "dmg": {"shades": [list(c) for c in DMG_SHADES]},
        "images": {},
    }

    made = {}
    for label, rows, shade_map, palettes in [
        ("dmg_driving_day", day_rows, DAY_SHADE, None),
        ("dmg_driving_night", night_rows, NIGHT_SHADE, None),
        ("gbc_driving_day", day_rows, None, DAY_PALETTES),
        ("gbc_driving_night", night_rows, None, NIGHT_PALETTES),
    ]:
        if palettes is not None:
            im, stats = to_gbc(rows, palettes)
            report["images"][label] = {"mode": "GBC", **stats}
        else:
            im, missing = to_dmg(rows, shade_map)
            report["images"][label] = {"mode": "DMG", "unmapped_colours": missing}
        im.save(OUT / f"gb_{label}.png")
        scale4(im).save(OUT / f"gb_{label}_4x.png")
        made[label] = im

    # Day message variant: the source message row (screenshot y=21..28) over the top 8 rows.
    strip = message_strip(DAY_PNG, 21)
    strip_img = Image.new("RGB", (W, 8))
    strip_px = strip_img.load()
    for y in range(8):
        for x in range(W):
            strip_px[x, y] = strip[y][x]
    msg_gbc = overlay_message(made["gbc_driving_day"], strip_img)
    msg_gbc.save(OUT / "gb_gbc_driving_day_message.png")
    scale4(msg_gbc).save(OUT / "gb_gbc_driving_day_message_4x.png")
    # DMG version of the same strip: map its colours through the day shade map.
    strip_dmg = dmg_strip(strip, DAY_SHADE)
    msg_dmg = overlay_message(made["dmg_driving_day"], strip_dmg)
    msg_dmg.save(OUT / "gb_dmg_driving_day_message.png")
    scale4(msg_dmg).save(OUT / "gb_dmg_driving_day_message_4x.png")

    # 2x2 viewing sheet: GBC on top, DMG on bottom; day left, night right.
    S = 4
    pad, top, lab = 24, 24, 22
    cw, ch = W * S, H * S
    sheet = Image.new("RGB", (pad * 3 + cw * 2, top + pad * 2 + (ch + lab) * 2 + pad), (32, 32, 32))
    dr = ImageDraw.Draw(sheet)
    dr.text((pad, 6), "Road Race - gameplay mockups (160x144 native, 4x shown)", fill=(235, 235, 235))
    cells = [
        ("GBC - day", made["gbc_driving_day"], 0, 0),
        ("GBC - night", made["gbc_driving_night"], 1, 0),
        ("DMG - day", made["dmg_driving_day"], 0, 1),
        ("DMG - night", made["dmg_driving_night"], 1, 1),
    ]
    for title, im, cx, cy in cells:
        x = pad + cx * (cw + pad)
        y = top + cy * (ch + lab + pad)
        dr.text((x, y), title, fill=(235, 235, 235))
        sheet.paste(scale4(im), (x, y + lab))
    sheet.save(OUT / "gb_driving_sheet.png")

    # Palette report uses RGB555 values (as written to GBC palette RAM).
    report["gc_palettes_note"] = "RGB555 values; tile assignment picks the cheapest of 8 palettes, snapping non-palette colours to the nearest palette entry"
    (OUT / "mockup_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["images"], indent=2))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
