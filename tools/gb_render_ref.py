#!/usr/bin/env python3
"""Python reference for the Road Race GB/GBC driving-screen renderer (state -> per-line table + colours).

Pure functions of (Atari zero page, horizon LMS, meta) mirroring src/gb/render.c:
    table_from_state(zp, lms, meta)   144 entries (map_row, scx)
    row_regs(zp, lms, meta)           112 x 4 Atari colour bytes (display rows 0..111), horizon rows
                                      included, from the VBI / road colour rule (vbi_state + the
                                      per-line band schedule of the Atari DLI kernel $8E1F/band_tables)
    ext_count / hz_phase             the skyline-extension and mesa/skyline selection rules
    expected_gbc_word_rows(...)       per-row 4 RGB555 words for GBC BG palette 1 (and palette 0)
    expected_bgp_rows(...)            per-row DMG BGP value from the theme's shade table

The constants (row bases, K, horizon slots, marking table, Atari colour tables) come from the JSON
meta file emitted by tools/gb_render_gen.py (src/gb/gen/gb_render_meta.json).  The *validation* of
those constants against the live model (tools/road_model.py decode + the asset row allocation) is in
tools/gb_host_render.py and tools/gb_render_gen.py.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
META_PATH = ROOT / "src" / "gb" / "gen" / "gb_render_meta.json"
ASSETS = ROOT / "assets" / "gb"

# palette ids (GBC BG palettes)
PAL_HZ = 0
PAL_ROAD = 1
PAL_DASH_TEXT = 2
PAL_DASH_YELLOW = 3
PAL_DASH_RED = 4
PAL_MSG = 5


def load_meta(path=None):
    p = Path(path) if path else META_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def hz_phase(zp, lms):
    """True = skyline set active ($34 bit7 set and LMS >= $2400)."""
    return bool(zp[0x34] & 0x80) and lms >= 0x2400


def ext_count(zp, lms):
    """Number of skyline extension lines (display rows 10..10+ext-1)."""
    if hz_phase(zp, lms) and zp[0x33] < 8:
        return 8 - zp[0x33]
    return 0


def road_ext_count(zp, lms):
    return ext_count(zp, lms)


def mark_on(L, phase, meta):
    if L == 97:
        return True
    if L < 97:
        return False
    return bool(meta["mark_on"][phase & 15][(L - 97) // 2])


def hz_set_index(zp, lms):
    """0..5 mesa terrain sets, 6..30 skyline city sets."""
    if hz_phase(zp, lms):
        c = zp[0x3D]
        return 6 + (c if c < 25 else 0)
    t = zp[0x30]
    if t < 9:
        t = 9
    elif t > 14:
        t = 14
    return t - 9


def table_from_state(zp, lms, meta):
    """The 144-entry {map_row, scx} table as src/gb/render.c builds it (bytes 0..255)."""
    road = meta["road"]
    hz = meta["hz"]
    lms11 = lms & 0x7FF
    w0 = (4 * lms11 + 16 - (zp[0x07] & 7)) & 0xFFFF
    sky = hz_phase(zp, lms)
    set_i = hz_set_index(zp, lms)
    ext = ext_count(zp, lms)
    phase = (zp[0x2B] >> 4) & 15
    out = []
    s0 = hz["s0"][set_i]
    kmin = hz["kmin"][set_i]
    kmax = hz["kmax"][set_i]
    slots = hz["slots"][set_i]
    blank = hz["blank"][set_i]
    x = w0 - s0
    k0 = x // 192
    d = x - 192 * k0
    for row in range(144):
        if row >= 112:
            out.append((row - 112, 0))
            continue
        L = 73 + row
        is_hz = row < 10 or (L < 83 + ext)
        if is_hz:
            k = k0 + (L - 70)
            slot = 0xFF
            if kmin <= k <= kmax and (k - kmin) < 20:
                slot = slots[k - kmin]
            if slot == 0xFF:
                slot = blank
            out.append((236 + slot, d & 0xFF))
        else:
            k = (L - 83) // 2
            p = zp[(0xE5 - 2 * k) & 0xFF]
            scx = road["ka"][L - 83] - p
            row_id = road["rowa"][L - 83]
            rb = road["rowb"][L - 83]
            if rb != 0xFF and scx > 96:
                row_id = rb
                scx = road["kb"][L - 83] - p
            scx &= 0xFF
            if L >= 97 and mark_on(L, phase, meta):
                row_id = (row_id + 88) & 0xFF
            out.append((row_id, scx))
    return out


def _t8(tab, i, fill=0):
    return tab[i] if 0 <= i < len(tab) else fill


def hz_cols(zp, meta):
    """(sky, pf0, pf1, pf2) Atari colour bytes of the horizon lines from the VBI rule (vbi_state)."""
    v = meta["vbi"]
    t91 = v["t91e1"]
    city = v["city"]
    t = zp[0x30]
    g42 = zp[0x42]
    g33 = zp[0x33]
    colbk = zp[0x00]
    if g33 != 8:
        c = zp[0x3D]
        if c >= 25:
            c = 0
        if t == 0x0E:
            pf0 = pf1 = pf2 = 4
        elif g42 and g42 != 6:
            pf2 = city[0x45C4 - 0x4592 + c]
            pf1 = city[0x45AB - 0x4592 + c]
            pf0 = city[0x4592 - 0x4592 + c]
        else:
            pf2 = city[0x460F - 0x4592 + c]
            pf1 = city[0x45F6 - 0x4592 + c]
            pf0 = city[0x45DD - 0x4592 + c]
    elif g42 and t == 0x0D and g42 == 6:
        pf2, pf1, pf0 = 8, 6, 4
    else:
        x = t if g42 else zp[0x79]
        if x >= 16:                      # horizon tables are 16-byte blocks ($91E1/$91F1/$9201)
            x = 0
        pf2 = t91[x]
        pf1 = t91[0x20 + x]
        pf0 = t91[0x10 + x]
    return (colbk, pf0, pf1, pf2)


def colour_schedule(zp, lms, meta):
    """Colour state of one frame (source of the per-line events).

    Returns dict:
      hz        (sky, pf0, pf1, pf2) Atari colour bytes
      rf        first road display row (0..18)
      ground, road, bands[7]  (band colour of band xb, xb=6..0 -> Y0+6-xb)
      starts[7] band start display rows (monotonic; starts[6]=17)
      pf0_at_rf, pf1_at_rf   band colour active at rf (or hz pf0/pf1 if none)
      events    list of (display_row, kind) with kind in ("hz","road","band",...)
    """
    v = meta["vbi"]
    t91 = v["t91e1"]
    t90 = v["t90e1"]
    t1400 = v["t1400"]
    t = zp[0x30]
    g42 = zp[0x42]
    hz = hz_cols(zp, meta)
    ground = g42
    if g42 and t == 0x0D and g42 == 6:
        road_col = 2
    else:
        x = t if g42 else zp[0x79]
        if x >= 0x2D:
            x = 0
        road_col = t90[x]
    # band_tables $7B19: band ends from the band table page ($14 + ptr), colours Y0 + 0..6
    p09 = zp[0x09]
    F = [t1400[(p09 + y) & 0xFF] for y in range(8)]      # F[y] = band table byte Y (F5..FB at y=0..6)
    if g42 == 0:
        y0 = 2
    elif t == 0x0D and g42 == 6:
        y0 = 2
    else:
        y0 = t91[0x37 + (t if t < 16 else 0)]
    bands = [0] * 7
    for xb in range(7):
        bands[xb] = (y0 + 6 - xb) & 0xFF            # $C1+xb
    starts = [0] * 7
    starts[6] = 17
    for xb in range(5, -1, -1):
        raw = (113 - F[xb + 1]) & 0xFF          # 8-bit, as the C code computes it
        if raw < starts[xb + 1]:
            raw = starts[xb + 1]
        starts[xb] = raw
    ext = ext_count(zp, lms)
    rf = 10 + ext
    # band colour active at rf (last band with start <= rf), or horizon pf0/pf1 if none
    pf0 = hz[1]
    pf1 = hz[2]
    for xb in range(0, 7):
        if starts[xb] <= rf:
            pf0 = pf1 = bands[xb]
            break
    return {"hz": hz, "rf": rf, "ground": ground, "road": road_col, "bands": bands,
            "starts": starts, "pf0": pf0, "pf1": pf1, "ext": ext}


def row_regs(zp, lms, meta):
    """Per display row 0..111: 4 Atari colour bytes (ground/sky, pf0, pf1, pf2/road)."""
    s = colour_schedule(zp, lms, meta)
    hz = s["hz"]
    rf = s["rf"]
    out = []
    for row in range(112):
        if row < rf:
            out.append((hz[0], hz[1], hz[2], hz[3]))
            continue
        col = None
        for xb in range(0, 7):
            if s["starts"][xb] <= row:
                col = s["bands"][xb]
                break
        if col is None:
            out.append((s["ground"], hz[1], hz[2], s["road"]))
        else:
            out.append((s["ground"], col, col, s["road"]))
    return out


def pack_bgp(shades):
    return (shades[0] & 3) | ((shades[1] & 3) << 2) | ((shades[2] & 3) << 4) | ((shades[3] & 3) << 6)


def expected_gbc_rows(zp, lms, meta):
    """For each display row 0..111: (pal0 words[4], pal1 words[4]) the GBC palette RAM must hold.

    pal0 is only meaningful on horizon rows (rows 240..255 cells); pal1 is the road/horizon-mixed
    palette (row-29 cells and all road cells): horizon colours on horizon rows, road colours below.
    """
    regs = row_regs(zp, lms, meta)
    at = meta["pal555"]
    rf = colour_schedule(zp, lms, meta)["rf"]
    out = []
    hz = regs[0]
    hz_w = [at[c >> 1] for c in hz]
    for row in range(112):
        w = [at[c >> 1] for c in regs[row]]
        out.append((hz_w if row < rf else None, w))
    return out


def expected_bgp_rows(zp, lms, meta, theme=0, msg=0):
    regs = row_regs(zp, lms, meta)
    shade = meta["shade"][theme]
    out = []
    for row in range(112):
        if msg and row < 8:
            out.append(meta["msg_bgp"])
        else:
            out.append(pack_bgp([shade[c >> 1] for c in regs[row]]))
    return out
