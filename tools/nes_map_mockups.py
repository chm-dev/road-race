#!/usr/bin/env python3
"""Host mockups of the NES map screen at integer scales only (docs/STAGE6_MAP_SCALE2.md).

State: build/state_trace_scratch/cl_map_ram.bin (FROM Albuquerque, TO St. Louis), compared with cl_map.png.
Each screen is built the NES way: an index canvas is cut into 8x8 tiles per pattern table (budgets asserted), decoded
back, then 8x16 sprites are laid over it (sprites per line asserted).  The dashboard band is copied from the real Mesen
screenshot shots/map_screen/pending_a.png (lines 200-231), so it shows the boot values, not those of cl_map.

Only pure functions of the existing generators are used; nothing is written outside shots/map_scale2/.

Usage: python -I -B tools/nes_map_mockups.py
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles as M1          # noqa: E402
import nes_map_tiles_2x as P2       # noqa: E402
import nes_map_screen as S          # noqa: E402
import nes_map_screen_2x as S2      # noqa: E402

OUT = ROOT / "shots" / "map_scale2"
SCRATCH = ROOT / "build" / "state_trace_scratch"
RAM = (SCRATCH / "cl_map_ram.bin").read_bytes()
ATARI = np.array(Image.open(SCRATCH / "cl_map.png").convert("RGB"))
NESSHOT = np.array(Image.open(ROOT / "shots" / "map_screen" / "pending_a.png").convert("RGB"))
FONT = S2.read_font()

# Mesen RGB of the port's colours (sampled from pending_a.png)
BLUE, WHITE, GREY, GREEN, BLACK = (0, 42, 136), (255, 254, 255), (79, 79, 79), (56, 135, 0), (0, 0, 0)
YELLOW = (188, 190, 0)                         # NES $28: palette_map.json entry for Atari $1C
RING_RGB = (254, 196, 234)                     # NES $35: palette_map.json 'map' entry for Atari $4C (COLPM3)
PAL = np.array([BLUE, WHITE, GREY, GREEN], dtype=np.uint8)   # universal $01, $20, $2D, $19

IDX = M1.picture_index(RAM)                       # 89 x 128
CITY_FROM, CITY_TO = RAM[0x3C], RAM[0x3D]
LO = S.marker_tables()[1]
HP = S.hpos_table()
P2PAT = bytes(RAM[0x0E00 + LO[CITY_TO]:0x0E00 + LO[CITY_TO] + 5])
P3PAT = bytes(RAM[0x0F00 + LO[CITY_FROM] - 4:0x0F00 + LO[CITY_FROM] + 3])
HPOS2, HPOS3 = RAM[0xC6], RAM[0x8F81]


def must(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)


must(P2PAT == bytes([0x0F, 0x07, 0x07, 0x0D, 0x18]), "P2 pattern %s" % P2PAT.hex())
must(P3PAT == bytes([0x1C, 0x22, 0x41, 0x41, 0x41, 0x22, 0x1C]), "P3 pattern %s" % P3PAT.hex())
must(HPOS2 == HP[CITY_TO] and HPOS3 == HP[CITY_FROM] + 4, "HPOS differs from tab_94AD")


def player_pixels(pat, hpos, top_line):
    """Lit (picture clock, picture line) of a player: bit 7 = leftmost clock; picture clock 0 = colour clock $40."""
    return [(hpos + c - 64, top_line + r) for r, b in enumerate(pat) for c in range(8) if b >> (7 - c) & 1]


# Atari positions: page row n shows on picture line n - 89
ARROW_ATARI = player_pixels(P2PAT, HPOS2, LO[CITY_TO] - 89)
RING = player_pixels(P3PAT, HPOS3, LO[CITY_FROM] - 4 - 89)
# City dot: clock HPOS2 + 8 (centre), line lo - 90 (centre); checked on the bitmap below
DOT = (HPOS2 + 8 - 64, LO[CITY_TO] - 90)
must(all(IDX[DOT[1] + dy, DOT[0] + dx] == 1 for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1))), "no cross at DOT")
# User rule (2026-12-09): arrow centred under the dot.  Lit clocks are 3..7, centre bit 5, so the shift is a whole
# 3 clocks (no half pixels).  One line lower than the Atari top so the white arrow does not merge with the cross.
ARROW = player_pixels(P2PAT, DOT[0] - 5 + 64, DOT[1] + 2)


# ------------------------------------------------------------------ text
def code_of(ch):
    return ord(ch) - 32


def row_bytes(addr, n):
    return list(RAM[addr:addr + n])


def mode6_cells(addr):
    """24 cells -> (glyph, colour index): label registers (bits 6-7 set) white, digits and names green."""
    return [(b & 0x3F, 1 if b >> 6 else 3) for b in row_bytes(addr, 24)]


ET, FROM, TO = mode6_cells(0x0900), mode6_cells(0x0930), mode6_cells(0x0948)


def split_label(cells):
    colon = next(i for i, (g, _) in enumerate(cells) if g == code_of(":"))
    label = [cells[i] for i in range(colon + 1) if cells[i][0] and cells[i][1] == 1]
    name = cells[colon + 1:]
    while name and not name[0][0]:
        name = name[1:]
    while name and not name[-1][0]:
        name = name[:-1]
    return label, name


def et16():
    """The 16-cell ET/MPH row of the built 2x layout (ET ddd:dd MPH ddd without the space before the digits)."""
    glyphs = [c for c in ET if c[0]]
    must(len(glyphs) == 14, "ET row has %d glyphs" % len(glyphs))
    out = [(0, 3)] * 16
    for pos, cell in zip((0, 1, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 15), glyphs):
        out[pos] = cell
    return out


def status_cells():
    lms = next(a for k, _, a, s in M1.dl_walk(RAM) if k == "mode2" and a is not None and a != 0x751A)
    return [(b & 0x3F, 3) for b in row_bytes(lms, 32)]


def string_cells(s):
    return [(code_of(c), 3) for c in s]


def draw_text(canvas, cells, x, y, wide=1):
    must(y % 8 == 0 and x % 8 == 0, "text off the tile grid")
    for k, (g, colour) in enumerate(cells):
        if not g:
            continue
        bits = np.unpackbits(np.frombuffer(FONT[g * 8:g * 8 + 8], np.uint8)).reshape(8, 8)
        big = np.repeat(bits, wide, axis=1)
        px = x + k * 8 * wide
        must(px + 8 * wide <= 256, "text past the right edge")
        canvas[y:y + 8, px:px + 8 * wide][big == 1] = colour


# ------------------------------------------------------------------ tiles and budgets
INFO = S2.build_all()[1]
N_TEXT2X, N_STAT = INFO["N2"], len(INFO["codes"])
N_TEXT1X = 44                                    # assets/nes/map_text (docs/STAGE6_MAP_TEXT_1X.md)
B_SLOTS_DASH = len(P2.PHYS_SEQ) - 8              # $1000 slots 1, 8-31, 44-117, less 4 more for the ring sprites


def picture(sx, sy):
    return np.repeat(np.repeat(IDX, sy, axis=0), sx, axis=1)


def tiles_of(canvas, y0, h, rows):
    """Unique non-blank tiles of the picture-only canvas in the given tile rows."""
    c = np.zeros((240, 256), np.uint8)
    c[y0:y0 + h] = canvas[y0:y0 + h]
    s = {c[8 * r:8 * r + 8, 8 * k:8 * k + 8].tobytes() for r in rows for k in range(32)}
    s.discard(bytes(64))
    return s


def budget(sx, sy, x0, y0, text_tiles, sprite_tiles, dash):
    pc = np.zeros((240, 256), np.uint8)
    pic = picture(sx, sy)
    pc[y0:y0 + pic.shape[0], x0:x0 + pic.shape[1]] = pic
    first, last = y0 // 8, (y0 + pic.shape[0] - 1) // 8
    rows = range(first, last + 1)
    allt = tiles_of(pc, y0, pic.shape[0], rows)
    fixed = 1 + text_tiles + N_STAT + 1          # blank, text, status glyphs, sprite-0 hit tile
    if fixed + len(allt) <= 256:
        return {"single": True, "pic": len(allt), "t": fixed + len(allt), "b": 0, "split": None, "sprites": sprite_tiles}
    fits = []
    for split in range(first + 1, last + 1):
        t = len(tiles_of(pc, y0, pic.shape[0], range(first, split)))
        b = len(tiles_of(pc, y0, pic.shape[0], range(split, last + 1)))
        t0 = fixed + t
        # without the dashboard $1000 is free except blank and the hit pair
        cap = B_SLOTS_DASH if dash else 256 - 4 - sprite_tiles
        if t0 <= 256 and b <= cap:
            fits.append((max(t0 - 256, b - cap), split, t0, b, t))
    must(fits, "no split fits for %dx%d" % (sx, sy))
    _, split, t0, b, t = min(fits)
    return {"single": False, "pic": t + b, "t": t0, "b": b, "split": split * 8, "sprites": sprite_tiles}


# ------------------------------------------------------------------ screen render
def tile_roundtrip(canvas):
    """Encode to NES 2bpp tiles and nametable, decode again: proves the canvas is tile data only."""
    tab, idx, nt = [], {}, []
    for r in range(30):
        for c in range(32):
            k = canvas[8 * r:8 * r + 8, 8 * c:8 * c + 8].tobytes()
            if k not in idx:
                idx[k] = len(tab)
                tab.append(M1.encode_tile(k))
            nt.append(idx[k])
    out = np.zeros_like(canvas)
    for i, n in enumerate(nt):
        r, c = divmod(i, 32)
        out[8 * r:8 * r + 8, 8 * c:8 * c + 8] = np.frombuffer(M1.decode_tile(tab[n]), np.uint8).reshape(8, 8)
    return out


def sprite_set(pixels, sx, sy, x0, y0):
    """NES pixels of a player and the 8x16 sprites (x, top) that cover them."""
    pts = [(x0 + sx * c + i, y0 + sy * l + j) for c, l in pixels for i in range(sx) for j in range(sy)]
    left, top = min(p[0] for p in pts), min(p[1] for p in pts)
    must(max(p[1] for p in pts) - top < 16, "player taller than 16 lines")
    n = (max(p[0] for p in pts) - left) // 8 + 1
    return pts, [(left + 8 * k, top) for k in range(n)]


def screen(sx, sy, x0, y0, texts, dash_y, arrow=None, ring=True, arrow_rgb=WHITE):
    canvas = np.zeros((240, 256), np.uint8)
    pic = picture(sx, sy)
    canvas[y0:y0 + pic.shape[0], x0:x0 + pic.shape[1]] = pic
    for cells, x, y, wide in texts:
        must(y + 8 <= y0 or y >= y0 + pic.shape[0], "text row at %d overlaps the picture" % y)
        draw_text(canvas, cells, x, y, wide)
    rgb = PAL[tile_roundtrip(canvas)].copy()
    if dash_y is not None:
        must(y0 + pic.shape[0] <= dash_y, "dashboard overlaps the picture")
        rgb[dash_y:] = BLACK
        rgb[dash_y:dash_y + 32] = NESSHOT[200:232]
    sprites = []
    if ring:
        pts, spr = sprite_set(RING, sx, sy, x0, y0)
        sprites += spr
        for px, py in pts:
            rgb[py, px] = RING_RGB
    pts, spr = sprite_set(ARROW if arrow is None else arrow, sx, sy, x0, y0)
    sprites += spr
    for px, py in pts:
        rgb[py, px] = arrow_rgb
    per_line = max(sum(1 for _, t in sprites if t <= line < t + 16) for line in range(240))
    must(per_line <= 8, "more than 8 sprites on a line")
    return rgb, len(sprites), per_line


def save(name, rgb):
    Image.fromarray(rgb).save(OUT / (name + ".png"))
    Image.fromarray(rgb).resize((768, 720), Image.NEAREST).save(OUT / (name + "_3x.png"))


def layouts():
    flab, fname = split_label(FROM)
    tlab, tname = split_label(TO)
    stat = status_cells()

    def text1x_atari(y_et, y_from, y_to, y_stat):
        return [(ET, 32, y_et, 1), (FROM, 32, y_from, 1), (TO, 32, y_to, 1), (stat, 0, y_stat, 1)]

    def text2x(ys, y_stat):
        t = [(et16(), 0, ys[0], 2), (flab, 0, ys[1], 2), (fname, 0, ys[2], 2), (tlab, 0, ys[3], 2),
             (tname, 0, ys[4], 2)]
        if y_stat is not None:
            t.append((stat, 0, y_stat, 1))
        return t

    place = [(string_cells("YOU ARE NOW IN 11TH PLACE"), 24, 0, 1),
             (string_cells("BEHIND KEEP AHEAD KEVIN"), 32, 8, 1)]
    # name -> (sx, sy, x0, y0, texts, dash_y)
    return {
        "A_1x1": (1, 1, 64, 82, text1x_atari(32, 48, 56, 72), 176),
        "B_2x1": (2, 1, 0, 82, text2x((24, 32, 40, 48, 56), 72), 176),
        "C_2x2": (2, 2, 0, 56, text2x((8, 16, 24, 32, 40), 48), None),
        "C_2x2_legend_worst": (2, 2, 0, 56, place + text2x((16, 24, 32, 40, 48), None), None),
        "C_2x2_smalltext_legend": (2, 2, 0, 56, [(string_cells("YOU ARE NOW IN 11TH PLACE"), 24, 8, 1),
                                                  (string_cells("BEHIND KEEP AHEAD KEVIN"), 32, 16, 1),
                                                  (ET, 32, 24, 1), (FROM, 32, 32, 1), (TO, 32, 40, 1),
                                                  (string_cells("  NORMAL ROAD CONDITIONS AHEAD"), 0, 48, 1)], None),
    }


def aspect(sx, sy):
    sq = (128 * sx) / (89 * sy) / ((128 * 12 / 7) / 89)
    return sq * 8 / 7, sq


# ------------------------------------------------------------------ checks and comparison images
def check_atari():
    """At 2x1 the model (picture + players) is the Altirra geometry: compare it with cl_map.png."""
    area = ATARI[73:162, 40:296]
    pic = np.repeat(IDX, 2, axis=1)
    mask = np.zeros(pic.shape, bool)
    for c, l in RING + ARROW_ATARI:
        mask[l, 2 * c:2 * c + 2] = True
    ref = {v: max(set(map(tuple, area[(pic == v) & ~mask].tolist())),
                  key=lambda col, v=v: int(((area == col).all(2) & (pic == v)).sum())) for v in range(4)}
    bad = np.zeros(pic.shape, bool)
    for v in range(4):
        bad |= (pic == v) & ~mask & ~(area == ref[v]).all(2)
    plain = {tuple(ref[v]) for v in range(4)}
    ring_ok = sum(tuple(area[l, 2 * c]) not in plain for c, l in RING)
    arrow_ok = sum(tuple(area[l, 2 * c]) not in plain for c, l in ARROW_ATARI)
    print("vs cl_map.png: picture px differing %d of %d (the two flag players, not modelled); ring px on sprite colour %d/%d,"
          " arrow %d/%d" % (bad.sum(), bad.size, ring_ok, len(RING), arrow_ok, len(ARROW_ATARI)))


def diagnosis():
    shot = NESSHOT[81:200]
    model = PAL[P2.pic_o7(RAM)]
    diff = (shot != model).any(2)
    ys, xs = np.nonzero(diff)
    odd = (shot[:, 0::2] != shot[:, 1::2]).any(2)
    oy, ox = np.nonzero(odd)
    print("O7 Mesen shot vs np.repeat(2)[SRC]: %d px differ, box x %d-%d y %d-%d" %
          (diff.sum(), xs.min(), xs.max(), ys.min() + 81, ys.max() + 81))
    print("O7 column pairs that are not equal: %d, box x %d-%d y %d-%d" %
          (odd.sum(), 2 * ox.min(), 2 * ox.max() + 1, oy.min() + 81, oy.max() + 81))
    counts = np.bincount(P2.SRC_OF_Q, minlength=89)
    doubled = [int(i) for i in np.nonzero(counts == 2)[0]]
    print("source lines drawn twice (%d): %s" % (len(doubled), doubled))
    mk = S2.build_all()[1]["mk_ox"]
    print("O7 arrow X odd (half a clock off the picture grid) for %d of %d visible cities" %
          (sum(1 for c in range(27) if mk[c] & 1), sum(1 for c in range(27) if mk[c])))
    crosses = {}
    for c in range(27):
        p = LO[c] - 90
        if LO[c] >= 90 and p + 1 < 89:
            crosses[c] = (int(counts[p - 1]), int(counts[p]), int(counts[p + 1]))
    uneven = sum(1 for v in crosses.values() if len(set(v)) > 1)
    print("O7 city crosses with unequal arm/centre heights: %d of %d" % (uneven, len(crosses)))
    # crop: the same source window (clocks 8-56, lines 34-74) in O7 (real shot) and at 2x2 / 2x1 / 1x1
    c0, c1, l0, l1 = 8, 56, 34, 74
    q0 = next(q for q, s in enumerate(P2.SRC_OF_Q) if s >= l0)
    q1 = next(q for q, s in enumerate(P2.SRC_OF_Q) if s >= l1)
    parts = [("current O7 (2 x 4/3), Mesen shot", NESSHOT[81 + q0:81 + q1, 2 * c0:2 * c1])]
    for name, sx, sy in (("2 x 2", 2, 2), ("2 x 1", 2, 1), ("1 x 1", 1, 1)):
        parts.append((name, PAL[picture(sx, sy)[l0 * sy:l1 * sy, c0 * sx:c1 * sx]]))
    sheet([(n, Image.fromarray(a).resize((a.shape[1] * 5, a.shape[0] * 5), Image.NEAREST)) for n, a in parts],
          OUT / "diag_o7_vs_integer.png", columns=4)


def sheet(items, path, columns=3, pad=12):
    cw = max(im.width for _, im in items) + pad
    ch = max(im.height for _, im in items) + pad + 16
    rows = (len(items) + columns - 1) // columns
    out = Image.new("RGB", (cw * columns + pad, ch * rows + pad), (40, 40, 40))
    d = ImageDraw.Draw(out)
    for i, (name, im) in enumerate(items):
        x, y = pad + (i % columns) * cw, pad + (i // columns) * ch
        d.text((x, y), name, fill=(255, 255, 0))
        out.paste(im, (x, y + 16))
    out.save(path)


def arrow_compare():
    """Arrow placement (user rule / Atari) and colour (port white / NES $28 for Atari $1C) around the destination."""
    items = []
    for sx, sy in ((1, 1), (2, 1), (2, 2)):
        for name, arr, colour in (("centred, white", ARROW, WHITE), ("Atari place, white", ARROW_ATARI, WHITE),
                                  ("centred, yellow", ARROW, YELLOW), ("Atari place, yellow", ARROW_ATARI, YELLOW)):
            x0, y0 = (64, 82) if sx == 1 else (0, 60)
            rgb = screen(sx, sy, x0, y0, [], None, arrow=arr, ring=False, arrow_rgb=colour)[0]
            cx, cy = x0 + sx * DOT[0], y0 + sy * (DOT[1] + 2)
            crop = rgb[cy - 8 * sy:cy + 8 * sy, cx - 10 * sx:cx + 10 * sx]
            items.append(("%dx%d %s" % (sx, sy, name),
                          Image.fromarray(crop).resize((crop.shape[1] * 8, crop.shape[0] * 8), Image.NEAREST)))
    sheet(items, OUT / "arrow_variants.png", columns=4)

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    check_atari()
    diagnosis()
    print("tiles: text 1x %d, text 2x %d, status codes %d" % (N_TEXT1X, N_TEXT2X, N_STAT))
    shots = {}
    for name, (sx, sy, x0, y0, texts, dash_y) in layouts().items():
        rgb, nspr, per_line = screen(sx, sy, x0, y0, texts, dash_y)
        save(name, rgb)
        shots[name] = rgb
        text_n = N_TEXT1X if (name.startswith("A") or "smalltext" in name) else N_TEXT2X
        b = budget(sx, sy, x0, y0, text_n, 4 if sx == 1 else 8, dash_y is not None)
        up = 16 * (b["t"] + b["b"] + b["sprites"]) + 1024
        tv, sq = aspect(sx, sy)
        print("%-24s lines %d-%d  $0000 %d/256  $1000 picture %d  split %s  sprite tiles %d  sprites %d (max/line %d)"
              "  upload about %d B  aspect TV %.3f square %.3f" %
              (name, y0, y0 + 89 * sy - 1, b["t"], b["b"], b["split"], b["sprites"], nspr, per_line, up, tv, sq))

    def x2(a):
        return Image.fromarray(a).resize((a.shape[1] * 2, a.shape[0] * 2), Image.NEAREST)

    items = [("Atari (Altirra cl_map, 336x224)", x2(ATARI)), ("current NES O7 (boot state)", x2(NESSHOT)),
             ("A  1x1 + dashboard", x2(shots["A_1x1"])), ("B  2x1 + dashboard", x2(shots["B_2x1"])),
             ("C  2x2, no dashboard", x2(shots["C_2x2"])),
             ("C  small text, worst leg end", x2(shots["C_2x2_smalltext_legend"]))]
    sheet(items, OUT / "contact_sheet.png", columns=2)

    # preview of TV pixel shapes (smooth horizontal stretch): NES 8/7; Altirra shot 2 px per 12/7 clock = 6/7
    def tv(a, f):
        return Image.fromarray(a).resize((a.shape[1] * 4, a.shape[0] * 4), Image.NEAREST).resize(
            (round(a.shape[1] * 2 * f), a.shape[0] * 2), Image.LANCZOS)

    items = [("Atari, TV pixel shape", tv(ATARI, 6 / 7)), ("current O7, TV", tv(NESSHOT, 8 / 7)),
             ("A  1x1, TV", tv(shots["A_1x1"], 8 / 7)), ("B  2x1, TV", tv(shots["B_2x1"], 8 / 7)),
             ("C  2x2, TV", tv(shots["C_2x2"], 8 / 7))]
    sheet(items, OUT / "contact_sheet_tv.png", columns=2)
    arrow_compare()


if __name__ == "__main__":
    main()
