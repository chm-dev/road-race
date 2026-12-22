#!/usr/bin/env python3
"""Host differential check of the GB/GBC driving sprites (sprites.c, roadside_place.c, collide.c).

    python -I tools/gb_host_sprites.py [--fuzz N] [--no-pmg] [--sample K]

Compiles tests/host_gb/host_sprites.c + src/gb/game/{sprites,collide,roadside_place,pump,state,tables_road}.c
+ src/gb/gen/{spr_pool,spr_gfx,spr_coll}.c (the banked sprite data split) with zig cc and runs vectors generated from
  * every display of the 9 re_sprites_* captures and the 11 re_coll_* captures (tools/atari_collision_model
    load_records): OAM/palette/OBP reference, collision latches vs the live latch, wheel state, set selection,
    roadside placement on even frames (re_sprites zo states);
  * seeded random states (wheels incl. brake, placement, collision, OAM, set selection).
The Python 1:1 reference (ref_oam / ref_latches / ref_wheel / ref_place) is independent of the C; the OAM
reference is additionally validated against the Atari PMG display (pmg_objects of the same capture state):
its decoded sprite pixels (tile data, 10-per-line limit, dummy clip) must equal the Atari PMG pixels in the
GB window (GB y = beam - 73, x = clock - $30, rows 0..111, clocks $30..$CF), except the allowed whole-column
culls at the left edge (cloud/roadside columns starting at screen x < 0).
Exit 1 on any mismatch.  Report: build/gb_logic/sprites_vectors.bin, build/gb_logic/sprites_check.json.
"""
from __future__ import annotations

import argparse
import json
import random
import struct
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import atari_sprite_model as sm       # noqa: E402
import atari_pump_model as pm         # noqa: E402
import atari_collision_model as am    # noqa: E402
import nes_coll_ref as ncr            # noqa: E402
import gb_sprite_gen as gen           # noqa: E402

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "sprites_vectors.bin"
EXE = BUILD / "host_sprites.exe"
REPORT = BUILD / "sprites_check.json"

IMAGE = sm.IMAGE
TAB1400 = IMAGE[0x1400:0x1500]
TR_SLOT = (12, 14, 16, 17, 18, 19, 20)

COV: Counter = Counter()
EX: list = []


def note(k, n=1):
    COV[k] += n


# --------------------------------------------------------------------------- compile
def compile_c():
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [
        ROOT / "tests" / "host_gb" / "host_sprites.c",
        ROOT / "src" / "gb" / "game" / "sprites.c",
        ROOT / "src" / "gb" / "game" / "collide.c",
        ROOT / "src" / "gb" / "game" / "roadside_place.c",
        ROOT / "src" / "gb" / "game" / "pump.c",
        ROOT / "src" / "gb" / "game" / "state.c",
        ROOT / "src" / "gb" / "game" / "tables_road.c",
        ROOT / "src" / "gb" / "gen" / "spr_pool.c",
        ROOT / "src" / "gb" / "gen" / "spr_gfx.c",
        ROOT / "src" / "gb" / "gen" / "spr_coll.c",
    ]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


# --------------------------------------------------------------------------- reference: 1:1 sprite model
def _rgb(m, c):
    return m["atari555"][(c & 0xFE) >> 1]


def terrain_idx(zp):
    t = (zp[0x30] - 9) & 0xFF
    return 0 if t >= 6 else t


def set_for_state(m, zp):
    t = terrain_idx(zp)
    if zp[0x32] == 0:
        c = 1 if zp[0x00] < 4 else 0
    elif zp[0x32] <= 2:
        c = 3
    else:
        c = 2
    return m["tod_sel"][t][c]


def set_leg(m, zp):
    t = terrain_idx(zp)
    if zp[0x32] == 0:
        c = 0
    elif zp[0x32] <= 2:
        c = 2
    else:
        c = 1
    return m["leg_sel"][t][c]


def ref_wheel(zp, r172, porta, fire):
    """$B508-$B553.  Returns (new ZP(0x7A), new r172, wheel Y)."""
    if not fire and not (porta & 2) and zp[0x5C] == 0:
        return zp[0x7A], r172, 0
    if zp[0x5F] == 0 or zp[0x69] != 0:
        return zp[0x7A], r172, 0
    y = zp[0x7A]
    mask = (0x07, 0x03, 0x01, 0x00)[zp[0x1F] & 3]
    if (mask & zp[0x02]) == 0:
        y += 1
        if y >= 3:
            y = 0
        r172 = 1 if y == 1 else 0
    return y, r172, y


def _pump(zp):
    """Apply the validated pump_entry model to a ZP bytearray (in place)."""
    st = {"1F": zp[0x1F], "1B": zp[0x1B], "1A": zp[0x1A], "20": zp[0x20], "17": zp[0x17]}
    inp = {"69": zp[0x69], "21": zp[0x21], "2E": zp[0x2E], "spd": zp[0x5F], "25": zp[0x25],
           "3F": zp[0x3F], "26": zp[0x26], "7B": zp[0x7B]}
    fired = pm.pump_entry(st, inp)
    if fired:
        zp[0x1F] = st["1F"]
        zp[0x1B] = st["1B"]
        zp[0x1A] = st["1A"]
        zp[0x20] = st["20"]
        zp[0x17] = st["17"]
        zp[0x5F] = inp["spd"] & 0xFF
    return fired


def ref_place(zp, s9f, rs_dst):
    """Atari $B30F-$B3C8 + pump_entry.  Returns (expected ZP bytes, expected rs_dst, info, fired) or None
    for the never-seen $B364 fall-through."""
    if zp[0x5D]:
        return bytes(zp), rs_dst, {"hidden": "tune"}, False
    m = sm.mem_with(tuple(zp), None, None, None)
    m[0x9F58:0x9F5A] = s9f
    try:
        info = sm.roadside_place(m)
    except NotImplementedError:
        return None
    z = bytearray(zp)
    z[0x2D] = m[0x2D]
    z[0x2E] = m[0x2E]
    fired = _pump(z)
    if info.get("hidden") == "row0":
        ers = rs_dst
    elif info.get("hidden") == "fog":
        ers = 0
    else:
        ers = info["dst_line"] & 0xFF
    return bytes(z), ers, info, fired


def _obj_pix(x, shift, byte, clock):
    if clock < x:
        return 0
    dx = clock - x
    if dx >= (8 << shift):
        return 0
    dx >>= shift
    return (byte >> (7 - dx)) & 1


def ref_latches(m, zp, st, blink):
    """1:1 overlap latches from the raw rows (independent of the C bit loops)."""
    p1pl = 0
    m0m3 = 0
    night = 1 if (zp[0x32] == 0 and zp[0x00] < 4) else 0
    hz = 0xFF if zp[0x32] == 0 else m["hg"][zp[0x32] & 7]
    for r in range(13):
        line = 170 + r
        if r == 2:
            p0b = 0xBD if st["r172"] else 0x3C
        elif r >= 10:
            p0b = m["wheels"][st["wy"] % 3][r - 10]
        else:
            p0b = m["car_p0"][r]
        p1b = m["car_p1"][r]
        trs = []
        for k in (0, 1):
            x = zp[0x43 + k]
            if not x:
                continue
            if hz != 0xFF:
                G = hz
            else:
                G = ((((zp[0x4C + k] - 0x97) & 0xFF) >> 1) + (3 if night else 0)) & 7
            k2 = G * 2 + k
            top = (0xBE - TAB1400[(zp[0x09] + 1 + k) & 0xFF]) & 0xFF
            if line < top:
                continue
            row = line - top
            if row >= m["coll_h"][k2]:
                continue
            p2 = m["coll_p2"][k2][row]
            if G == 1 and k == 0 and row == 8 and blink:
                p2 = 0xC3
            trs.append((x, 1 if (k < 2 and G not in (0, 3)) else 0, p2, m["coll_p3"][k2][row]))
        carx = zp[0x3F]
        for t in range(16):
            if not ((p1b >> (7 - (t >> 1))) & 1):
                continue
            clock = (carx + t) & 0xFF
            if (p0b >> (7 - (t >> 1))) & 1:
                p1pl |= 1
            for (x, sh, p2, p3) in trs:
                if _obj_pix(x, sh, p2, clock):
                    p1pl |= 4
                if _obj_pix(x, sh, p3, clock):
                    p1pl |= 8
        dst = st["rs_dst"]
        if not dst or not zp[0x2D] or zp[0x2E] >= 7 or zp[0x21] >= 9:
            continue
        ri = (line - dst) & 0xFF
        if ri > 16:
            continue
        app = zp[0x2E]
        b = m["rs_rows"][zp[0x21] * 7 + app][ri]
        # the C uses g_9F58/g_9F59 seen by the logic, passed in through st
        sizem = (st["s9f"][0] if app == 0 else st["s9f"][1]) if app < 2 else 0
        spacing = m["spacing"][sizem & 3]
        for mi, (shift_bits, base, mult) in enumerate((
                ((b >> 6) & 3, zp[0x2D], (1, 2, 1, 4)[(sizem >> 6) & 3]),
                (b & 3, (zp[0x2D] + 3 * spacing) & 0xFF, (1, 2, 1, 4)[sizem & 3]))):
            mb = shift_bits
            if not mb:
                continue
            for part in (0, 1):
                if not (mb & (2 >> part)):
                    continue
                for d in range(mult):
                    clock = (base + part * mult + d) & 0xFF
                    if carx <= clock <= ((carx + 15) & 0xFF):
                        t = (clock - carx) & 0xFF
                        if (p0b >> (7 - (t >> 1))) & 1:
                            m0m3 |= 1
                        if (p1b >> (7 - (t >> 1))) & 1:
                            m0m3 |= 2
                    for (x, sh, p2, p3) in trs:
                        if _obj_pix(x, sh, p2, clock):
                            m0m3 |= 4
                        if _obj_pix(x, sh, p3, clock):
                            m0m3 |= 8
    if zp[0x3E] & 0x80:
        p1pl = 0
    return p1pl, m0m3


CAR_SHAPE = 114
CLOUD_SHAPE = 120
RS_SHAPE = 126
BLINK_SHAPE = 112


def cov_oam(m, zp, st, oam, set_):
    """Shape / band / type coverage of one OAM vector (visible OAM entries only)."""
    wy = st["wy"] % 3
    r172 = 1 if st["r172"] else 0
    if oam[10 * 4 + 2] or oam[11 * 4 + 2]:
        COV["shape_car_f%d" % (wy * 2 + r172)] += 1
        if oam[10 * 4 + 2]:
            COV["shape_car_col0"] += 1
        if oam[11 * 4 + 2]:
            COV["shape_car_col1"] += 1
    else:
        COV["oam_car_hidden"] += 1
    day = 1 if zp[0x42] else 0
    night = 1 if (zp[0x32] == 0 and zp[0x00] < 4) else 0
    hz = 0xFF if zp[0x32] == 0 else m["hg"][zp[0x32] & 7]
    blink = 1 if ((((zp[0x02] - 1) & 0xFF) & 2) != 0) else 0
    for k in range(7):
        if not zp[0x43 + k]:
            continue
        G = hz if hz != 0xFF else ((((zp[0x4C + k] - 0x97) & 0xFF) >> 1) + (3 if night else 0)) & 7
        slot = 7 if (k == 0 and G == 1 and blink) else k
        got = [c for c in (0, 1) if oam[(TR_SLOT[k] + c) * 4 + 2]]
        if got:
            COV["shape_traffic_G%d_slot%d" % (G, slot)] += 1
            COV["band%d" % k] += 1
            COV["group%d" % G] += 1
            if k == 0 and G == 1:
                COV["blink_on" if slot == 7 else "blink_off"] += 1
            if len(got) == 1 and 0 not in got:
                COV["cull_traffic_col0"] += 1
    ty = zp[0x21]
    if (st["rs_dst"] and zp[0x2D] and zp[0x2E] < 7 and ty < 9 and
            (ty < 3 or ty == ((zp[0x30] - 6) & 0xFF))):
        got = [c for c in (0, 1) if oam[(26 + c) * 4 + 2]]
        if got:
            COV["shape_rs_t%d_a%d" % (ty, zp[0x2E])] += 1
            COV["shape_rs_t%d" % ty] += 1
            COV["shape_rs_a%d" % zp[0x2E]] += 1
            if len(got) == 1 and 0 not in got:
                COV["cull_rs_col0"] += 1
    pmc = 0x02 if zp[0x30] == 0x0E else (0x0D if day else 0x09)
    double = 1 if ((pmc & 3) == 1) else 0
    for k in (0, 1):
        got = [c for c in (0, 1) if oam[(28 + k * 2 + c) * 4 + 2]]
        if got:
            COV["shape_cloud%d_%s" % (k, "double" if double else "single")] += 1
            for c in got:
                COV["shape_cloud_col%d" % c] += 1
    COV["set_%d" % set_] += 1


def cov_wheel(zp, r172, porta, fire, wy, r172_out, wheel):
    if not fire and not (porta & 2) and zp[0x5C] == 0:
        COV["wheel_brake"] += 1
    else:
        if zp[0x5F] == 0:
            COV["wheel_speed0"] += 1
        if zp[0x69] != 0:
            COV["wheel_skid_hold"] += 1
        if zp[0x5F] != 0 and zp[0x69] == 0:
            mask = (0x07, 0x03, 0x01, 0x00)[zp[0x1F] & 3]
            if (mask & zp[0x02]) == 0:
                COV["wheel_step"] += 1
            else:
                COV["wheel_hold"] += 1
    COV["wheel_y%d" % (wheel % 3)] += 1
    COV["r172_%d" % (1 if r172_out else 0)] += 1
    if (1 if r172 else 0) != (1 if r172_out else 0):
        COV["r172_toggle"] += 1


def cov_coll(m, zp, st, blink, e0, e1):
    COV["coll_0f_%02X" % e0] += 1
    COV["coll_10_%02X" % e1] += 1
    for bit in range(8):
        if e0 & (1 << bit):
            COV["coll_0f_bit%d" % bit] += 1
        if e1 & (1 << bit):
            COV["coll_10_bit%d" % bit] += 1
    if zp[0x3E] & 0x80:
        COV["coll_gate3e_high"] += 1


def add_oam_vector(m, zp, st, V):
    oam, palb, obpb, blink_ref, set_ = ref_oam(m, zp, st)
    V.add(3, bytes(zp), bytes((st["rs_dst"], st["r172"], st["wy"], set_, 0x55, 0x55)), oam, palb, obpb,
          bytes((blink_ref, set_for_state(m, zp))))
    cov_oam(m, zp, st, oam, set_)
    return oam


def ref_oam(m, zp, st):
    """Reference OAM builder mirroring sprites.c.  Returns (oam bytes, pal bytes, obp (2), blink, set)."""
    oam = [[0, 0, 0, 0] for _ in range(40)]
    for i in range(10):
        oam[i] = [128, 1, 0, 0]
    set_ = set_for_state(m, zp)
    smap = m["sets"][set_]["map"]
    st_n = m["sets"][set_]["tiles"]
    day = 1 if zp[0x42] else 0
    night = 1 if (zp[0x32] == 0 and zp[0x00] < 4) else 0
    blink = 1 if ((((zp[0x02] - 1) & 0xFF) & 2) != 0) else 0
    obp = m["obp"][day]
    pmc = 0x02 if zp[0x30] == 0x0E else (0x0D if day else 0x09)
    if zp[0x30] == 0x0E or (zp[0x30] == 0x0D and zp[0x42] == 6):
        c3 = 4
    else:
        c3 = m["c3_day"][zp[0x32] & 7] if day else m["c3_night"][zp[0x32] & 7]
    pal = [[0] * 4 for _ in range(8)]
    used = [0] * 8
    used[0] = 1
    pal[0][1] = _rgb(m, 0x00 if day else 0x02)
    pal[0][2] = _rgb(m, 0x86)
    pal[0][3] = _rgb(m, pmc)

    def alloc(c1, c2):
        for j in range(1, 8):
            if used[j] and pal[j][1] == c1 and pal[j][2] == c2:
                return j
        for j in range(1, 8):
            if not used[j]:
                used[j] = 1
                pal[j][1] = c1
                pal[j][2] = c2
                pal[j][3] = 0
                return j
        best, bd = 1, 1 << 30
        for j in range(1, 8):
            d = abs((pal[j][1] & 31) - (c1 & 31)) + abs(((pal[j][1] >> 5) & 31) - ((c1 >> 5) & 31)) + \
                abs(((pal[j][1] >> 10) & 31) - ((c1 >> 10) & 31))
            if d < bd:
                bd, best = d, j
        return best

    def put(slot, y, x, tile, attr):
        oam[slot] = [y & 0xFF, x & 0xFF, tile & 0xFF, attr & 0xFF]

    # player car
    frame = ((st["wy"] % 3) << 1) | (1 if st["r172"] else 0)
    xs = zp[0x3F] - 0x30
    for col in (0, 1):
        cx = xs + 8 * col
        if cx < 0 or cx > 159:
            continue
        tile = smap[114 + frame]
        if not tile:
            continue
        put(10 + col, (170 - 73) + 16, cx + 8, tile << 1, 0x08 | 0x10 | (0x20 if col else 0))
    # traffic
    hz = 0xFF if zp[0x32] == 0 else m["hg"][zp[0x32] & 7]
    for k in range(7):
        x = zp[0x43 + k]
        if not x:
            continue
        if hz != 0xFF:
            G = hz
        else:
            G = ((((zp[0x4C + k] - 0x97) & 0xFF) >> 1) + (3 if night else 0)) & 7
        slot = 7 if (G == 1 and k == 0 and blink) else k
        top = (0xBE - TAB1400[(zp[0x09] + 1 + k) & 0xFF]) & 0xFF
        if top < 73:
            continue
        y = top - 73 + m["traffic_first"][G * 8 + slot]
        if y > 111:
            continue
        c2 = zp[0x62 + k] if zp[0x32] == 0 else m["c2"][1 if zp[0x32] <= 2 else 3][k]
        double = 1 if (k < 2 and G not in (0, 3)) else 0
        ncol = 2 if double else 1
        xs = x - 0x30
        anyc = False
        for col in range(ncol):
            cx = xs + 8 * col
            if cx < 0 or cx > 159:
                continue
            sid = (112 + col) if slot == 7 else (G * 14 + slot * 2 + col)
            if smap[sid]:
                anyc = True
                break
        if not anyc:
            continue
        p = alloc(_rgb(m, c2), _rgb(m, c3))
        for col in range(ncol):
            cx = xs + 8 * col
            if cx < 0 or cx > 159:
                continue
            sid = (112 + col) if slot == 7 else (G * 14 + slot * 2 + col)
            tile = smap[sid]
            if not tile:
                continue
            put(TR_SLOT[k] + col, y + 16, cx + 8, tile << 1, p | 0x08)
    # roadside
    if st["rs_dst"] and zp[0x2D] and zp[0x2E] < 7 and zp[0x21] < 9:
        ty = zp[0x21]
        if ty < 3 or ty == ((zp[0x30] - 6) & 0xFF):
            idx = ty * 7 + zp[0x2E]
            ys = st["rs_dst"] + m["rs_first"][idx] - 73
            if 0 <= ys <= 111:
                double = m["rs_double"][idx]
                ncol = 2 if double else 1
                xs = zp[0x2D] - 0x30
                anyc = any(0 <= xs + 8 * c <= 159 and smap[126 + idx * 2 + c] for c in range(ncol))
                if anyc:
                    rgb = _rgb(m, zp[0x22])
                    rp = 0 if rgb == pal[0][3] else 1
                    if rp:
                        pal[1][3] = rgb
                    for col in range(ncol):
                        cx = xs + 8 * col
                        if cx < 0 or cx > 159:
                            continue
                        tile = smap[126 + idx * 2 + col]
                        if not tile:
                            continue
                        put(26 + col, ys + 16, cx + 8, tile << 1, rp | 0x08 | 0x10 | 0x80)
    # clouds
    double = 1 if ((pmc & 3) == 1) else 0
    ncol = 2 if double else 1
    for k in (0, 1):
        h = (zp[0x31] if k == 0 else zp[0x31] + 0x70) & 0xFF
        xs = h - 0x30
        for col in range(ncol):
            cx = xs + 8 * col
            if cx < 0 or cx > 159:
                continue
            tile = smap[120 + k * 3 + (col if double else 2)]
            if not tile:
                continue
            put(28 + k * 2 + col, 16, cx + 8, tile << 1, 0x08 | 0x80)
    flat = bytes(v for row in oam for v in row)
    palb = b"".join(struct.pack("<H", pal[p][e]) for p in range(8) for e in range(4))
    return flat, palb, bytes(obp), blink, set_


# --------------------------------------------------------------------------- PMG pixel validation
def decode_hline(m, oam, set_):
    """Decode an OAM shadow through the set tiles into 112 line bitmasks (160 px each), with the GB
    10-sprites-per-line rule (lowest OAM index wins)."""
    tiles = m["sets"][set_]["tiles"]
    lines = [0] * 112
    cand = [[] for _ in range(112)]
    for idx in range(40):
        y, x, tile, attr = oam[idx * 4:idx * 4 + 4]
        if y == 0 and x == 0 and tile == 0 and attr == 0:
            continue
        local = tile >> 1
        if local == 0 or local >= len(tiles):
            continue
        top = y - 16
        for row in range(16):
            ln = top + row
            if 0 <= ln < 112 and len(cand[ln]) < 10:
                cand[ln].append((x - 8, tiles[local], row, attr))
    for ln in range(112):
        mask = 0
        for (sx, pid, row, attr) in cand[ln]:
            tb = m["pool"][pid]
            lo = tb[row * 2]
            hi = tb[row * 2 + 1]
            if attr & 0x20:                # H flip
                b = f"{lo:08b}"[::-1]
                lo = int(b, 2)
                b = f"{hi:08b}"[::-1]
                hi = int(b, 2)
            for px in range(8):
                bit = 7 - px
                if ((lo >> bit) & 1) or ((hi >> bit) & 1):
                    xx = sx + px
                    if 0 <= xx < 160:
                        mask |= 1 << xx
        lines[ln] = mask
    return lines


def atari_pmg_lines(r):
    """Atari PMG occupancy (clock bits $30..$CF) per window row 0..111, plus culled-column bits, from the
    captured display.  Returns (lines, culled) or raises."""
    zd = r["zd"]
    pd = r["pd"]
    m = sm.mem_with(zd, pd, r.get("s9b"), r.get("s9f"))
    lines = sm.dli_lines(m)
    objs = sm.pmg_objects(m, lines)
    at = [0] * 112
    cull = [0] * 112
    for o in objs:
        kind = o["kind"]
        ox = o["x"]
        for ln, data in o["rows"].items():
            if ln < 73 or ln > 184:
                continue
            y = ln - 73
            for h, layer in sm.pixels(o, ln):
                if h < 0x30 or h > 0xCF:
                    continue
                # left-edge whole-column cull: GB columns start at screen x = (ox - $30) + 8*c.
                # Only the culled object's own pixels are dropped (a car/traffic pixel at the same
                # screen position is still expected).
                if kind in ("cloud0", "cloud1", "roadside"):
                    rel = h - ox
                    colstart = (ox - 0x30) + 8 * (rel // 8)
                    if colstart < 0:
                        cull[y] |= 1 << (h - 0x30)
                        continue
                at[y] |= 1 << (h - 0x30)
    return at, cull


# --------------------------------------------------------------------------- state machine over captures
class SprState:
    """Per-capture rs_dst / wheel state from the validated State in tools/nes_coll_ref.py."""

    def __init__(self):
        self.S = ncr.State()

    def step(self, r, kind):
        try:
            v = self.S.update(r, kind)
        except (KeyError, TypeError):
            # State.update needs r["in"]; records without inputs: use the stored prev
            rr = dict(r)
            rr.setdefault("in", "")
            v = self.S.update(rr, kind)
        return v


def iter_captures(limit=None):
    files = sorted(sm.DATA.glob("re_sprites_*.json.gz")) + sorted(sm.DATA.glob("re_coll_*.json.gz"))
    for path in files:
        kind, recs = am.load_records(path)
        yield path, kind, recs


# --------------------------------------------------------------------------- vector writer
class Vec:
    def __init__(self):
        self.buf = bytearray(b"GBS1" + struct.pack("<I", 0))
        self.n = 0

    def add(self, kind, *parts):
        self.buf.append(kind)
        for p in parts:
            self.buf += p
        self.n += 1

    def finish(self):
        self.buf[4:8] = struct.pack("<I", self.n)
        return bytes(self.buf)


def rnd_zp(rng, n=256):
    return bytes(rng.randrange(256) for _ in range(n))


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuzz", type=int, default=6000)
    ap.add_argument("--no-pmg", action="store_true")
    ap.add_argument("--pmg-sample", type=int, default=0, help="PMG check every K-th display (0 = all)")
    ap.add_argument("--no-captures", action="store_true")
    ap.add_argument("--only", default="", help="comma list: oam,coll,place,wheel,set")
    args = ap.parse_args(argv[1:])
    only = set(args.only.split(",")) if args.only else {"oam", "coll", "place", "wheel", "set"}
    m = gen.build_model()
    compile_c()
    rng = random.Random(20261220)
    V = Vec()
    caps = list(iter_captures())
    ex = []

    # ================= capture vectors =================
    if not args.no_captures:
        for path, kind, recs in caps:
            st = SprState()
            disp = 0
            for r in recs:
                v = st.step(r, kind)
                zp = r["zd"]
                rs_dst = v["rs_dst"] if v["rs_dst"] is not None else 0
                wy, r172 = v["wy"], v["r172"]
                s9f = r.get("s9f", b"\x55\x55")
                blink = 1 if ((((zp[0x02] - 1) & 0xFF) & 2) != 0) else 0
                stt = {"rs_dst": rs_dst, "r172": r172, "wy": wy, "s9f": s9f}
                # ---- set selection + OAM
                if "set" in only or "oam" in only:
                    V.add(4, bytes(zp), bytes((set_for_state(m, zp), set_leg(m, zp))))
                    COV["sel_tod_%d" % set_for_state(m, zp)] += 1
                    COV["sel_leg_%d" % set_leg(m, zp)] += 1
                    note("set_vectors")
                if "oam" in only:
                    oam, palb, obpb, blink_ref, set_ = ref_oam(m, zp, stt)
                    V.add(3, bytes(zp), bytes((rs_dst, r172, wy, set_, s9f[0], s9f[1])), oam, palb, obpb,
                          bytes((blink_ref, set_for_state(m, zp))))
                    cov_oam(m, zp, stt, oam, set_)
                    note("oam_vectors")
                    if not args.no_pmg and (args.pmg_sample == 0 or disp % args.pmg_sample == 0):
                        if ("s9b" in r and "s9f" in r and disp >= 2 and
                                not (zp[0x32] == 0 and zp[0xBA:0xC1] != zp[0x62:0x69])):
                            try:
                                at, cull = atari_pmg_lines(r)
                            except Exception:      # missing bytes: skip the pixel check
                                note("pmg_skipped")
                            else:
                                gb = decode_hline(m, oam, set_)
                                bad = 0
                                for y in range(112):
                                    d = (gb[y] ^ at[y])
                                    bad += bin(d).count("1")
                                note("pmg_displays")
                                note("pmg_culled_px", sum(bin(c).count("1") for c in cull))
                                if bad:
                                    note("pmg_bad_px", bad)
                                    note("pmg_bad_displays")
                                    if len(ex) < 8:
                                        ex.append({"capture": path.name, "i": r.get("i"), "bad": bad})
                        else:
                            note("pmg_skipped")
                    # coverage from the reference OAM
                    for slot, name in ((10, "car"), (12, "tr0"), (14, "tr1"), (16, "tr2"), (17, "tr3"),
                                       (18, "tr4"), (19, "tr5"), (20, "tr6"), (26, "roadside"),
                                       (28, "cloud0"), (30, "cloud1")):
                        if oam[slot * 4] or oam[slot * 4 + 1]:
                            note("oam_" + name)
                    for k in range(7):
                        if oam[(TR_SLOT[k]) * 4 + 2]:
                            note("oam_traffic_slot%d" % k)
                # ---- collision latch
                if "coll" in only and "l" in r:
                    l = r["l"]
                    s9 = (s9f[0], s9f[1])
                    e0f, e10 = l[0], l[1]
                    # reference latch vs live latch (sanity, counted)
                    rl0, rl1 = ref_latches(m, zp, stt, blink)
                    if (rl0, rl1) != (e0f, e10):
                        note("ref_latch_diff_live")
                    V.add(2, bytes(zp), bytes((rs_dst, r172, wy, blink, s9[0], s9[1], e0f, e10)))
                    cov_coll(m, zp, stt, blink, e0f, e10)
                    note("coll_vectors")
                    if e0f & 4:
                        note("coll_live_p1p2")
                    if e0f & 8:
                        note("coll_live_p1p3")
                    if e10 & 1:
                        note("coll_live_m0p0")
                    if e10 & 2:
                        note("coll_live_m0p1")
                    if e10 & 4:
                        note("coll_live_m0p2")
                    if e10 & 8:
                        note("coll_live_m0p3")
                    note("coll_live_0f_%02X" % e0f)
                    note("coll_live_10_%02X" % e10)
                disp += 1
            # ---- wheels from consecutive display pairs (input in record r drives logic r+1)
            if "wheel" in only and kind == "sprites":
                st2 = SprState()
                prev = None
                prevv = None
                steps = 0
                for r in recs:
                    v = st2.step(r, kind)
                    if prev is not None and ((prev["zd"][0x02] + 1) & 0xFF) == r["zd"][0x02] and not path.name.endswith("legstart"):
                        pin = prev.get("in", "")
                        porta = 0xFD if pin.startswith("down") else 0xFF
                        fire = 1 if "+F" in pin else 0
                        # the wheel routine runs at the end of logic n (the logic that produced display n):
                        # its inputs are display n's state ($5F $69 $1F $02 $5C) and the previous display's
                        # $7A / line-172 state; the input comes from record n-1 ("in" chosen at its B5EF).
                        ezp = bytearray(r["zd"])
                        ezp[0x7A] = prev["zd"][0x7A]
                        ezp = bytes(ezp)
                        y, r172e, wye = ref_wheel(ezp, prevv["r172"], porta, fire)
                        if y != r["zd"][0x7A] or r172e != v["r172"] or wye != v["wy"]:
                            note("wheel_capture_model_diff")
                        V.add(0, bytes(ezp), bytes((porta, fire, prevv["r172"], y, r172e, wye)))
                        cov_wheel(ezp, prevv["r172"], porta, fire, y, r172e, wye)
                        note("wheel_capture_vectors")
                        steps += 1
                    prev = r
                    prevv = v
            # ---- placement from even-frame zo states (re_sprites only)
            if "place" in only and kind == "sprites":
                st3 = SprState()
                prev_even_rs = 0
                for r in recs:
                    v = st3.step(r, kind)
                    zo = r["zo"]
                    if not (zo[0x2F] & 0x80) and "s9f" in r:
                        rs_in = v["rs_dst"] if v["rs_dst"] is not None else 0
                        out = ref_place(zo, r["s9f"], rs_in)
                        if out is not None:
                            exp, ers, info, fired = out
                            V.add(1, bytes(zo), bytes(r["s9f"]), bytes((rs_in,)), exp, bytes((ers,)))
                            note("place_vectors")
                            note("place_fired_pump" if fired else "place_no_pump")
                            if info.get("hidden") == "fog":
                                note("place_fog")
                            elif info.get("hidden") == "row0":
                                note("place_row0")
                            elif info.get("hidden") == "tune":
                                note("place_tune")
                            else:
                                note("place_type%d" % info["obj"])
                                note("place_app%d" % info["approach"])
                                COV["place_t%d_a%d" % (info["obj"], info["approach"])] += 1
                                if fired:
                                    COV["place_pump_t%d_a%d" % (info["obj"], info["approach"])] += 1
                    if r["zo"][0x5D] == 0:
                        prev_even_rs = v["rs_dst"] if v["rs_dst"] is not None else 0

    # ================= random vectors =================
    N = args.fuzz
    if "wheel" in only:
        for _ in range(N):
            zp = bytearray(rnd_zp(rng))
            zp[0x5F] = rng.choice([0, rng.randrange(0x80)])
            zp[0x69] = rng.choice([0, 0, rng.randrange(256)])
            zp[0x1F] = rng.randrange(4)
            zp[0x5C] = rng.choice([0, 0, rng.randrange(256)])
            porta = rng.choice([0xFF, 0xFD, rng.randrange(256)])
            fire = rng.randrange(2)
            r172 = rng.randrange(2)
            ezp = bytes(zp)
            y, r172e, wye = ref_wheel(ezp, r172, porta, fire)
            V.add(0, ezp, bytes((porta, fire, r172, y, r172e, wye)))
            cov_wheel(ezp, r172, porta, fire, y, r172e, wye)
        note("wheel_random", N)
    if "place" in only:
        done = 0
        while done < N:
            zp = bytearray(rnd_zp(rng))
            zp[0x30] = rng.choice([0x0E, rng.randrange(0x09, 0x0F), rng.randrange(256)])
            zp[0x21] = rng.randrange(9)
            zp[0x5D] = rng.choice([0, 0, rng.randrange(256)])
            zp[0x7B] = rng.randrange(256)
            zp[0x2C] = rng.randrange(256)
            # the roadside step guarantees ($6B & 7) != 7 after it (it decrements twice on the new-object
            # boundary), so placement never reads the 8th (flag) byte of a tab_145C row
            zp[0x6B] = (rng.randrange(256) & 0xF8) | rng.randrange(7)
            ty = rng.randrange(0, 0x100) & 0xFE
            zp[(0x7B + ty) & 0xFF] = rng.randrange(256)
            zp[0x2E] = rng.randrange(8)
            zp[0x20] = rng.choice([0, 0x20, rng.randrange(256)])
            zp[0x5F] = rng.choice([0, rng.randrange(0x20), rng.randrange(256)])
            zp[0x69] = rng.choice([0, 0, rng.randrange(256)])
            zp[0x25] = rng.choice([0x80, rng.randrange(256)])
            zp[0x21] = rng.choice([0, 1, 2, 2, 2, rng.randrange(9)])
            s9f = rng.choice([b"\x00\x00", b"\x55\x55", bytes((rng.choice([0, 0x55]), rng.choice([0, 0x55])))])
            rs_in = rng.randrange(256)
            out = ref_place(bytes(zp), s9f, rs_in)
            if out is None:
                note("place_skipped_fallthrough")
                continue
            exp, ers, info, fired = out
            V.add(1, bytes(zp), s9f, bytes((rs_in,)), exp, bytes((ers,)))
            done += 1
            if info.get("hidden") == "fog":
                note("place_fog")
            elif info.get("hidden") == "row0":
                note("place_row0")
            elif info.get("hidden") == "tune":
                note("place_tune")
            else:
                note("place_type%d" % info["obj"])
                note("place_app%d" % info["approach"])
                COV["place_t%d_a%d" % (info["obj"], info["approach"])] += 1
                if fired:
                    COV["place_pump_t%d_a%d" % (info["obj"], info["approach"])] += 1
            if fired:
                note("place_fired_pump")
        # deterministic sweep: every type x approach through a real tab_145C row (approach 6 = row $60)
        for ty in range(9):
            for app in range(7):
                ys = [y for y in range(128) if (y & 7) != 7 and sm.IMAGE[0x145C + y] != 0 and
                      (sm.IMAGE[0x145C + y] >> 4) == app]
                if not ys:
                    continue
                y = ys[0]
                zp = bytearray(rnd_zp(rng))
                zp[0x2C] = ((y & 0x78) << 1) & 0xFF
                zp[0x6B] = (rng.randrange(256) & 0xF8) | (y & 7)
                zp[0x30] = 0x0A                      # terrain 1: no fog hiding
                zp[0x21] = ty
                zp[0x5D] = 0
                zp[0x5F] = rng.randrange(1, 0x20)
                zp[0x69] = 0
                zp[0x25] = 0x80
                zp[0x20] = 0x20
                zp[0x7B] = rng.randrange(256)
                zp[0x2E] = 0
                s9f = rng.choice([b"\x55\x55", b"\x00\x00", b"\x2A\x00"])
                rs_in = rng.randrange(256)
                out = ref_place(bytes(zp), s9f, rs_in)
                if out is None:
                    note("place_skipped_fallthrough")
                    continue
                exp, ers, info, fired = out
                V.add(1, bytes(zp), s9f, bytes((rs_in,)), exp, bytes((ers,)))
                COV["place_t%d_a%d" % (info["obj"], info["approach"])] += 1
                if fired:
                    COV["place_pump_t%d_a%d" % (info["obj"], info["approach"])] += 1
    if "coll" in only:
        for n in range(N):
            zp = bytearray(rnd_zp(rng))
            # bias toward contact geometry
            car = rng.randrange(0x38, 0xB9)
            zp[0x3F] = car
            zp[0x09] = rng.randrange(0x5C, 0xD4)       # band pointer (post-decrement values)
            zp[0x32] = rng.choice([0, 0, 0, 1, 2, 3, 4])
            zp[0x00] = rng.choice([0, 3, 4, 8, rng.randrange(256)])
            zp[0x30] = rng.choice([0x0E, 0x0D, rng.randrange(0x09, 0x0F)])
            zp[0x02] = rng.randrange(256)
            zp[0x21] = rng.randrange(9)
            zp[0x2E] = rng.randrange(7)
            zp[0x2D] = rng.choice([0, (car + rng.randrange(-24, 25)) & 0xFF, rng.randrange(256)])
            for k in (0, 1):
                zp[0x43 + k] = rng.choice([0, (car + rng.randrange(-24, 25)) & 0xFF, rng.randrange(256)])
                zp[0x4C + k] = rng.choice([0x97, 0x99, 0x9B, 0x91, 0x93, 0x95])
                zp[0x53 + k] = rng.randrange(256)
            for k in range(2, 7):
                zp[0x43 + k] = rng.randrange(256)
                zp[0x4C + k] = rng.choice([0x97, 0x99, 0x9B, 0x91, 0x93, 0x95])
                zp[0x53 + k] = rng.randrange(256)
            zp[0x3E] = rng.choice([0, 0, 0x80 if rng.randrange(16) == 0 else 0])
            st = {"rs_dst": rng.choice([0, rng.randrange(0x50, 0xB5), rng.randrange(0x50, 0xB5)]),
                  "r172": rng.randrange(2), "wy": rng.randrange(3), "s9f": bytes((rng.choice([0, 0x55]), rng.choice([0, 0x55])))}
            blink = rng.randrange(2)
            e0, e1 = ref_latches(m, zp, st, blink)
            V.add(2, bytes(zp), bytes((st["rs_dst"], st["r172"], st["wy"], blink, st["s9f"][0], st["s9f"][1], e0, e1)))
            cov_coll(m, zp, st, blink, e0, e1)
        note("coll_random", N)
    if "oam" in only or "set" in only:
        for n in range(N):
            zp = bytearray(rnd_zp(rng))
            zp[0x30] = rng.choice([0x0E, 0x0D, rng.randrange(0x09, 0x0F)])
            zp[0x32] = rng.choice([0, 0, 1, 2, 3, 4])
            zp[0x00] = rng.choice([0, 3, 4, 8, rng.randrange(256)])
            zp[0x42] = rng.choice([0, 0, 6, rng.randrange(256)])
            zp[0x02] = rng.randrange(256)
            zp[0x09] = rng.randrange(0x5C, 0xD4)
            for k in range(7):
                zp[0x43 + k] = rng.choice([0, 0, rng.randrange(256)])
                zp[0x4C + k] = rng.choice([0x97, 0x99, 0x9B, 0x91, 0x93, 0x95, 0x9D, 0x9F])
                zp[0x53 + k] = rng.randrange(256)
                zp[0x62 + k] = rng.choice([0x16, 0x36, 0x56, 0x76, 0x96, 0xB6, 0xD6, 0xF6, 0x1E, rng.randrange(256)])
            zp[0x3F] = rng.choice([rng.randrange(0x38, 0xB9), rng.randrange(256)])
            zp[0x31] = rng.randrange(256)
            zp[0x2D] = rng.choice([0, rng.randrange(256), rng.randrange(0x20, 0xE0)])
            zp[0x2E] = rng.randrange(8)
            zp[0x21] = rng.randrange(10)
            zp[0x22] = rng.choice([rng.randrange(0, 32, 2), rng.randrange(0, 32, 2), rng.randrange(256)])
            st = {"rs_dst": rng.choice([0, rng.randrange(0x50, 0xB5)]), "r172": rng.randrange(2), "wy": rng.randrange(3)}
            if "set" in only:
                V.add(4, bytes(zp), bytes((set_for_state(m, zp), set_leg(m, zp))))
                COV["sel_tod_%d" % set_for_state(m, zp)] += 1
                COV["sel_leg_%d" % set_leg(m, zp)] += 1
            if "oam" in only:
                oam, palb, obpb, blink_ref, set_ = ref_oam(m, zp, st)
                V.add(3, bytes(zp), bytes((st["rs_dst"], st["r172"], st["wy"], set_, 0x55, 0x55)), oam, palb, obpb,
                      bytes((blink_ref, set_for_state(m, zp))))
                cov_oam(m, zp, st, oam, set_)
        if "oam" in only:
            note("oam_random", N)
        if "set" in only:
            note("set_random", N)
    # deterministic shape sweeps: every traffic shape, car frame, cloud kind and roadside type/approach
    if "oam" in only:
        def bench_state(rng):
            zp = bytearray(rnd_zp(rng))
            zp[0x43:0x4A] = b"\x00" * 7           # no traffic
            zp[0x4C:0x53] = b"\x97" * 7
            zp[0x53:0x5A] = b"\x00" * 7
            zp[0x3F] = 0xFF                       # car off screen
            zp[0x31] = 0xFF                       # clouds off screen
            zp[0x2D] = 0                          # no roadside
            zp[0x2E] = 0
            zp[0x21] = 0
            zp[0x5D] = 0
            zp[0x30] = 0x0A
            zp[0x32] = 0
            zp[0x42] = 1
            zp[0x00] = 4
            zp[0x02] = 1                          # blink off
            zp[0x09] = 0x63
            return zp

        for frame in range(6):
            zp = bench_state(rng)
            zp[0x3F] = 0x60
            add_oam_vector(m, zp, {"rs_dst": 0, "r172": frame & 1, "wy": frame >> 1}, V)
        for k, kind in ((0, "double"), (0, "single"), (1, "double"), (1, "single")):
            zp = bench_state(rng)
            zp[0x31] = 0x40
            if kind == "single":
                zp[0x30] = 0x0E                    # fog: single-width clouds, COLPM3 = 2
            add_oam_vector(m, zp, {"rs_dst": 0, "r172": 0, "wy": 0}, V)
        for G in range(8):
            for slot in range(8):
                if not gen.traffic_slot_valid(G, slot):
                    continue
                band = 0 if slot == 7 else slot
                s = next(s for s in range(16) if sm.IMAGE[0x145C + 8 * s + band] >= 0x0A)
                zp = bench_state(rng)
                zp[0x09] = (0x5C + 8 * s - 1) & 0xFF
                zp[0x43 + band] = 0x60
                if G <= 2:
                    zp[0x32] = 0
                    zp[0x00] = 4                   # day
                    zp[0x4C + band] = 0x97 + 2 * G
                    zp[0x42] = 1
                elif G <= 5:
                    zp[0x32] = 0
                    zp[0x00] = 0                   # night
                    # ZP($4C) holds the base page $97/$99/$9B; the night shape copy subtracts 6
                    zp[0x4C + band] = 0x97 + 2 * (G - 3)
                    zp[0x42] = 1
                elif G == 6:
                    zp[0x32] = 3                   # hazard group 6 ($9D)
                    zp[0x4C + band] = 0x9D
                else:
                    zp[0x32] = 1                   # hazard group 7 ($9F)
                    zp[0x4C + band] = 0x9F
                if slot == 7:
                    zp[0x02] = 3                   # blink on
                add_oam_vector(m, zp, {"rs_dst": 0, "r172": 0, "wy": 0}, V)
        for ty in range(9):
            for a in range(7):
                if gen.rs_shape_id(ty, a, 0) not in m["col_tiles"] or (ty == 8 and a == 6):
                    continue
                zp = bench_state(rng)
                zp[0x2D] = 0x60
                zp[0x2E] = a
                zp[0x21] = ty
                zp[0x22] = 0x16
                zp[0x30] = 0x0A if ty < 3 else 6 + ty
                add_oam_vector(m, zp, {"rs_dst": 0x4E, "r172": 0, "wy": 0}, V)
        # every TOD set (6 terrains x day/night/hazard $9D/$9F) and every LEG set (x normal/$9D/$9F)
        for terrain in range(6):
            for cls in range(4):
                zp = bench_state(rng)
                zp[0x30] = 9 + terrain
                if cls == 0:
                    zp[0x32] = 0
                    zp[0x00] = 4               # day
                elif cls == 1:
                    zp[0x32] = 0
                    zp[0x00] = 0               # night
                elif cls == 2:
                    zp[0x32] = 3               # hazard group 6 ($9D)
                else:
                    zp[0x32] = 1               # hazard group 7 ($9F)
                V.add(4, bytes(zp), bytes((set_for_state(m, zp), set_leg(m, zp))))
                COV["sel_tod_%d" % set_for_state(m, zp)] += 1
                COV["sel_leg_%d" % set_leg(m, zp)] += 1

    # ================= coverage holes =================
    holes = []
    for G in range(8):
        for slot in range(8):
            if gen.traffic_slot_valid(G, slot) and not COV["shape_traffic_G%d_slot%d" % (G, slot)]:
                holes.append("traffic G%d slot%d" % (G, slot))
    for f in range(6):
        if not COV["shape_car_f%d" % f]:
            holes.append("car frame %d" % f)
    for k in (0, 1):
        for kind in ("double", "single"):
            if not COV["shape_cloud%d_%s" % (k, kind)]:
                holes.append("cloud %d %s" % (k, kind))
    for ty in range(9):
        for a in range(7):
            # type 0 app 6 is an all-zero shape: there is no tile to show.
            # type 8 (terrain 5 = fog) rows >= $54 are hidden by the fog guard, so app 6 (row $60..$6F)
            # can never be displayed for terrain 5.
            if gen.rs_shape_id(ty, a, 0) not in m["col_tiles"] or (ty == 8 and a == 6):
                continue
            if not COV["shape_rs_t%d_a%d" % (ty, a)]:
                holes.append("roadside type %d app %d" % (ty, a))
    for s in range(25):
        if not COV["sel_tod_%d" % s if s < 20 else "sel_leg_%d" % s]:
            holes.append("set %d" % s)
    for ty in range(9):
        for a in range(7):
            if not COV["place_t%d_a%d" % (ty, a)]:
                holes.append("placement type %d app %d" % (ty, a))
    for y in range(3):
        if not COV["wheel_y%d" % y]:
            holes.append("wheel y%d" % y)
    if holes:
        print("COVERAGE HOLES: " + "; ".join(holes))

    # ================= run =================
    BUILD.mkdir(parents=True, exist_ok=True)
    VECTORS.write_bytes(V.finish())
    res = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(res.stdout)
    if res.returncode != 0:
        sys.stdout.write(res.stderr)
    out = {"vectors": V.n, "coverage": dict(COV), "coverage_holes": holes,
           "returncode": res.returncode, "examples": ex}
    REPORT.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(f"vectors {V.n}; coverage:")
    for k in sorted(COV):
        print(f"  {k}: {COV[k]}")
    if ex:
        print("PMG validation examples:", ex[:5])
    return 0 if res.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
