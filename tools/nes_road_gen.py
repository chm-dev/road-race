#!/usr/bin/env python3
"""Stage 4: generated data for the MAIN ROM road (src/nes/gen/*), prototype A brought into the game.

Reuses the validated prototype A layout and kernel generator (tools/spike_a_layout.py, tools/spike_a_gen.py;
the spike's own outputs in tests/spike_a/gen are NOT touched).  Differences from the spike:
  * no trace stream: the road runs LIVE from game state (src/nes/road_live.s); the traces only fix the
    layout constants (D_k, KH, row spans), as in the spike, and the start state (day trace frame 0);
  * the zone band colours are computed at run time: per zone a reference beam line, the band X that covers
    it from the band ends $F5-$FB (walk X = 6 down while $F5,X >= T_ref), its colour $C1,X, the contrast
    rule and a 5-frame hold (spike_a_layout.ZoneColours).  T_ref is fitted here and checked on every frame
    of the checked traces against the DLI kernel model (road_model.decode);
  * D15 geometry is read from src/config.h and must agree with the layout constants;
  * screen layout L1 (docs/NES_SCREEN_LAYOUT.md, D25/D26): label rows dropped, dashboard / message / hit tile as
    double-duty cells (ground copies in $0000 from 122, art in $1000), dashboard attributes, the kernel head (hit
    on line 59 + message-colour restore) and tail (dashboard palettes, v for line 179) patched into the spike
    kernel, the dashboard update units from assets/nes/dashboard/M1_user/runtime.json (D26 M1 square pixels, the
    user's layout: tools/dash_relayout.py --runtime); sprite tiles in the $1000 pool indices 32-39.
    tools/nes_layout_check.py must PASS on the output (build.ps1 -Gen runs it).

Outputs (all generated, do not edit):
  src/nes/gen/road_data.s    page-aligned tables (_ROADTAB: TX TC TN VAR T0800 T1400 T9377) + small Atari tables,
                             colour LUT, reference thresholds, KH (_RODATA)
  src/nes/gen/road_init.s    CHR + nametables + attributes + the $1000 table from tile 122 (_ROADINIT, bank 0, boot)
  src/nes/gen/road_kernel.s  115-line kernel + jk build (spike_a_gen.kernel_asm, symbols renamed _spk_ -> _rd_,
                             L1 head/tail: kernel_l1)
  src/nes/gen/dash_gen.s     dashboard update units (code + tables) (_ROADINIT, bank 0)
  src/nes/gen/snd_msg.s      message line tiles + rows (PRG bank 3, read by src/nes/snd.s; Stage 7)
  src/nes/gen/road_state.s   Atari game-state variables (ZP + BSS, remapped low Atari addresses) + start values
  src/nes/gen/road_gen.h     constants for C (checked against src/config.h at compile time)

    python -I tools/nes_road_gen.py gen   [--check-traces day,night,snow,fog,city,steering]
    python -I tools/nes_road_gen.py check STATES.json     # NES RAM states (tests/nes_smoke.mjs) vs the models
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spike_a_layout as L  # noqa: E402
import spike_a_gen as S  # noqa: E402
import road_model as rm  # noqa: E402
from road_validate import base_memory, load  # noqa: E402

ROOT = L.ROOT
OUT = ROOT / "src" / "nes" / "gen"
CONFIG_H = ROOT / "src" / "config.h"
LAYOUT_TRACES = ["day", "night"]                  # as the spike (layout constants, zone split)
CHECK_TRACES = ["day", "night", "snow", "fog", "city", "steering"]   # city_skyline: horizon drift, not supported
REF_LINES = L.REF_LINES                           # (102, 137, 172)

# Atari game state the NES keeps (low Atari zero page is owned by the NES runtime, so these are remapped).
# (name, Atari address, zero page?)  Work area $78-$E5 and the band ends $F5-$FB stay at their own addresses.
STATE = [
    ("g_5E", 0x5E, True),   # road_curve
    ("g_60", 0x60, True),   # curve_dist
    ("g_6D", 0x6D, True),   # view_x
    ("g_26", 0x26, True),   # road_x_ref (accumulate out)
    ("g_28", 0x28, True),   # road_edge_flags (accumulate out)
    ("g_5F", 0x5F, True),   # speed
    ("g_2F", 0x2F, True),   # odd_frame
    ("g_09", 0x09, True),   # band_tab_ptr lo
    ("g_0A", 0x0A, True),   # band_tab_ptr hi ($14)
    ("g_00", 0x00, False),  # sky_colour
    ("g_02", 0x02, False),  # frame_ctr
    ("g_07", 0x07, False),  # horizon_fine
    ("g_0B", 0x0B, False),
    ("g_27", 0x27, False),
    ("g_29", 0x29, False),  # car_lateral
    ("g_2B", 0x2B, False),  # mark_phase
    ("g_30", 0x30, False),  # terrain
    ("g_31", 0x31, False),  # horizon_obj_x
    ("g_32", 0x32, False),  # road_hazard
    ("g_34", 0x34, False),  # city_near
    ("g_3F", 0x3F, False),  # car_x
    ("g_42", 0x42, False),  # ground_colour
    ("g_5A", 0x5A, False),  # rng_lo
    ("g_5B", 0x5B, False),  # rng_hi
    ("g_5C", 0x5C, False),  # player_game
    ("g_5D", 0x5D, False),  # tune_step
    ("g_61", 0x61, False),  # object distance (band pointer source)
    ("g_69", 0x69, False),  # crash
    ("g_6A", 0x6A, False),  # curve_len
    ("g_76", 0x76, False),  # traffic_speed
    ("g_77", 0x77, False),  # ground_x8
    ("g_79", 0x79, False),  # start_time (hour index)
    ("g_FC", 0xFC, False),  # speed - traffic_speed
    ("g_hzlo", 0x0A0F, False),  # horizon LMS lo (DL $0A0F)
    ("g_hzhi", 0x0A10, False),  # horizon LMS hi (DL $0A10)
    # dashboard inputs (Stage 4 L1; src/nes/dash.s); appended so the order above stays as the smoke test reads it
    ("g_17", 0x17, False),  # radar (bit7 radar on)
    ("g_19", 0x19, False),  # overrev counter (bit7 engine blown)
    ("g_1B", 0x1B, False),  # car_state (bit7 pushing, bit6 dead)
    ("g_1D", 0x1D, False),  # fuel_sub
    ("g_1F", 0x1F, False),  # gear (src/nes/speed.s)
    ("g_20", 0x20, False),  # pump flags (bit6 at the pump)
    ("g_23", 0x23, False),  # fuel 0..$2A
    ("g_37", 0x37, False),  # timer_lo (BCD minutes)
    ("g_38", 0x38, False),  # timer_hi (BCD hours)
    ("g_39", 0x39, False),  # dist_lo (BCD, miles to go x10)
    ("g_3A", 0x3A, False),  # dist_hi
    ("g_3E", 0x3E, False),  # mode (bit7 map)
    ("g_6C", 0x6C, False),  # dist_frac (BCD)
    ("g_BB22", 0xBB22, False),  # SMC: rpm needle target raw ($54 - $AC, 0 while pushing)
    ("g_BB4F", 0xBB4F, False),  # SMC: rpm needle position
    ("g_BBAB", 0xBBAB, False),  # SMC: mph needle position
    # city approach / skyline (D20; src/nes/city.s); appended for the same reason
    ("g_33", 0x33, False),  # skyline_rows (8 = none; 6/4/2 = extension pairs, $AA91)
    ("g_3D", 0x3D, False),  # city_to (skyline set, colours)
    # Stage 5 step 1 speed / gears / engine (src/nes/speed.s, docs/STAGE5_SPEED_RE.md); appended for the same reason
    ("g_1E", 0x1E, False),  # accel_frac
    ("g_12", 0x12, False),  # shift_lock (frames left; #$10 at a leg start)
    ("g_25", 0x25, False),  # off-road flag ($FF off road)
    ("g_2A", 0x2A, False),  # offroad_frac (offroad_gate pacing)
    ("g_1C", 0x1C, False),  # trig_latch (push: trigger press edge)
    ("g_15", 0x15, False),  # police_stop (bit7: brake path; police_hold / police_alongside, step 2)
    # Stage 5 step 2 road objects / traffic (src/nes/traffic.s, docs/STAGE5_TRAFFIC_RE.md); appended for the same reason
    ("g_11", 0x11, False),  # input_hold (police release 5, leg start #$10; read by collisions, later)
    ("g_16", 0x16, False),  # radar_timer
    ("g_24", 0x24, False),  # hazard table index (counts down)
    ("g_75", 0x75, False),  # tod: PLACEHOLDER (clock not ported; only the $AE3C gate reads it), start value of the trace
    ("g_2C", 0x2C, False),  # roadside distance
    ("g_6B", 0x6B, False),  # roadside step counter
    ("g_21", 0x21, False),  # roadside object type
    ("g_22", 0x22, False),  # roadside object colour
    ("g_BDB6", 0xBDB6, False),  # SMC: VBI JMP operand lo ($C2, police lights $B8; read by the VBI port, later)
    ("g_ADD3", 0xADD3, False),  # SMC: hazard table address lo (Atari address, $95xx)
    ("g_ADD4", 0xADD4, False),  # SMC: hazard table address hi
    ("g_9F58", 0x9F58, False),  # SIZEM table ($9F58 = $9F59) of the new roadside object
] + [(f"g_{a:02X}", a, False) for a in
     list(range(0x43, 0x4A)) + list(range(0x4C, 0x53)) + list(range(0x53, 0x5A)) + list(range(0x62, 0x69))]
# ^ per-band object arrays, contiguous in this order: $43-$49 car x (projection), $4C-$52 attribute, $53-$59 shape
#   offset (projection), $62-$68 object type

# Atari tables copied from the memory image (address, length, NES label)
ATARI_SMALL = [
    (0x10B9, 64, "_T10B9"),        # road_geometry
    (0x9072, 32, "_T9072"),        # seg_line_tab (accumulate)
    (0x9273, 16, "_T9273"),        # sub_93AD steering step (frame_ctr & 15)
    (0x90E1, 45, "_T90E1"),        # road colour [$30/$79]; ground_colour_tab $90FE = _T90E1 + $1D
    (0x91E1, 72, "_T91E1"),        # horizon COLPF2; $91F1 COLPF0, $9201 COLPF1, $9211 sky, $9218 band base
    (0x8C26, 50, "_T8C26"),        # bcd_double_tab: BCD of 2x (rpm/mph digits)
    (0x8C58, 10, "_T8C58"),        # odometer tenths roll [dist_frac >> 4]
    (0x8C62, 10, "_T8C62"),        # odometer roll of the next digit [tenths]
    (0x9173, 24, "_T9173"),        # distance step per speed / 4 (BCD hundredths)
    (0x9283, 8, "_T9283"),         # auto_gear table [speed >> 4] (PLACEHOLDER gear source)
]
# Stage 5 step 2 tables (src/nes/traffic.s), in bank 0 (_ROADINIT, mapped at all times in the main thread)
ATARI_BANK0 = [
    (0x93B7, 18, "_T93B7"),        # hazard table addresses: lo $93B7+X / tab_93BE, hi tab_93BE+X / $93C5; switch lo
                                   # tab_93BB+Y, hi tab_93C2+Y ($93B7-$93B9 are code bytes, never read)
    (0x9548, 84, "_T9548"),        # construction hazard tables $9573-$958A ($957C at a leg start; index lo - $48 + Y;
                                   # 84 bytes: exact for $24 up to $13 on every table address, not only <= 4)
    (0x9748, 20, "_T9748"),        # steering hazard table $9748 (20 entries; $93BA/$93C1 = $48/$97, not $9548)
    (0x9643, 25, "_T9643"),        # city_limit_class [city_to]
    (0x9673, 24, "_T9673"),        # limit_sub [class] $9673, hour_limit_adj [$79] $967B = _T9673 + 8
    (0x9116, 21, "_T9116"),        # roadside colour $9116 [type], tab_911F $911F = +9 (shape), tab_9127 $9127 = +$11
    (0x10F6, 9, "_T10F6"),         # roadside SIZEM [type]
    (0x91C5, 6, "_T91C5"),         # hazard-leg object attribute [$32] ($B55B sub_9227: $4C-$52 on odd frames)
]

# Stage 5 step 5 map destination (src/nes/map.s, PRG bank 5; spec docs/STAGE5_STEP5_RE.md section 10): read from the
# full $0000-$BFFF dump (not the trace).  Index of the 16-entry tables = terrain-row byte & $0F (Atari B8E9 AND #$0F).
MAP_DUMP = ROOT / "assets" / "atari" / "extracted" / "road_race_mem_0000_bfff.bin"
MAP_TABLES = [
    (0x8600, 200, "_map_leg_rows"),    # leg row [city_from * 8 + Y]: bits 0-4 city_to, bits 5-7 hazard ($32)
    (0x8700, 200, "_map_leg_terr"),    # terrain row, same index: $A8; terrain $30 = (row >> 4) + 8
    (0x86C8, 25, "_map_city_row"),     # city_leg_row[city] = city * 8 (the Atari's $B3 low byte)
    (0x910E, 8, "_map_stick"),         # map_stick_dirs: 8 directions, Y = 7 down to 0
    (0x86E1, 16, "_map_dist_hi"),      # tab_86E1: dist_hi $3A; leg miles $F3 (>> 4), $F4 (<< 4 | tab_87C8 >> 4)
    (0x87C8, 16, "_map_dist_lo"),      # tab_87C8: dist_lo $39
    (0x87D8, 16, "_map_tim_hr"),       # tab_87D8: leg timer hours $38 (BCD)
    (0x87E8, 16, "_map_tim_min"),      # tab_87E8: leg timer minutes $37 (BCD, wraps at 60)
]

# --------------------------------------------------------------------------- layout L1 (docs/NES_SCREEN_LAYOUT.md)
DASH_RT =ROOT / "assets" / "nes" / "dashboard" / "M1_user" / "runtime.json"   # D26
MSG_DIR = ROOT / "assets" / "nes" / "dashboard" / "msg"
MSG_T, MSG_LINE0 = 5, 30          # message cells in T5 of NT1, shown on NES lines 30-37
HIT_LINE = 59                     # sprite-0 hit (moved 62 -> 59: the message colour is restored in its hblank)
OLD_HIT_LINE, OLD_HIT_X = 62, 16  # the kernel generator's timing reference (spike_a_gen: hit line 62, x 16)
DB_T0 = 14                        # dashboard tile rows T14-T17 of NT1
DASH_LINE0 = 179                  # D25: dashboard row 0 on NES line 179 (line 178 blank: palette write)
TOP_Y = (8 * MSG_T - MSG_LINE0) % 240
IDX_DASH = 121                    # dashboard tile k (>= 1) -> $1000 / $0000 index 121 + k (122..121 + N)
DASH_TILES = len(bytes.fromhex(json.loads(DASH_RT.read_text(encoding="utf-8"))["static_chr"])) // 16  # N + 1 (0 blank)
IDX_MSG = IDX_DASH + DASH_TILES   # 24 message slots after the dashboard tiles
IDX_HIT = IDX_MSG + 24            # BG hit tile ($1000 art, $0000 ground copy)
IDX_GROUND0, IDX_GROUND1 = 122, IDX_HIT   # $0000: solid-ground copies of tile 0 (written at boot)
if IDX_GROUND1 > 255:
    raise SystemExit(f"L1: {IDX_GROUND1 - 255} ground-copy slots short (dashboard {DASH_TILES - 1} tiles)")
SPR1_FIRST = 32                   # sprite tiles in the $1000 pool indices (never shown by the top/bottom windows)
SPR_HIT, SPR_MARK_L, SPR_MARK_R, SPR_LIGHT = 33, 35, 37, 39   # 8x16 OAM tile numbers (odd = $1000: tiles n-1, n)
SPR1_N = 8                        # tiles 32-39
CTRL_TOP = 0xB9                   # NMI on, 8x16 sprites, BG $1000, NT1 (top and bottom regions)
CTRL_BAND = 0xA8                  # NMI on, 8x16 sprites, BG $0000 (the band)
Q_ENTRIES, Q_ENTRY = 24, 10       # dashboard stripe queue (src/nes/dash.s): 24 x (addr hi, lo, 8 bytes)


# --------------------------------------------------------------------------- config.h (D15)
def config_values() -> dict[str, int]:
    txt = CONFIG_H.read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"#define\s+(\w+)\s+\(?\s*(0x[0-9A-Fa-f]+|\d+)u?\s*\)?", txt):
        out[m.group(1)] = int(m.group(2), 0)
    return out


def check_config() -> dict[str, int]:
    c = config_values()
    want = {"ATARI_WIN_CLOCK0": 0x20 + L.VIS0, "ATARI_WIDTH": L.VIS1 - L.VIS0, "NES_X_MARGIN": L.MARGIN,
            "ROAD_TOP_NES": 83 - L.NES_DY, "ROAD_LINES": 102, "HORIZON_LINES": len(L.HZ),
            "BAND_TOP_NES": 70 - L.NES_DY, "BAND_HIT_LINE": HIT_LINE, "ROAD_RESTORE_LINE": 185 - L.NES_DY,
            "DASH_TOP_LINE": DASH_LINE0}
    for k, v in want.items():
        if c.get(k) != v:
            raise SystemExit(f"src/config.h {k} = {c.get(k)} but the prototype A layout needs {v}")
    return c


# --------------------------------------------------------------------------- band at a reference line
def band_walk(F, T: int) -> int:
    x = 6
    while x > 0 and F[x] >= T:
        x -= 1
    return x


def fit_ref_thresholds(names: list[str]) -> tuple[list[int], dict]:
    """T per reference line such that band_walk($F5-$FB, T) is the band whose colour the DLI kernel model
    shows on that line, on every frame of the traces."""
    ok = {Lr: set(range(1, 100)) for Lr in REF_LINES}
    n = 0
    for rec in L.frames(names):
        zd = rec["zd"]
        F = [zd[0xF5 + i] for i in range(7)]
        C = [zd[0xC1 + i] for i in range(7)]
        for Lr in REF_LINES:
            c = rec["nl"][Lr]["colpf0"]
            ok[Lr] = {T for T in ok[Lr] if C[band_walk(F, T)] == c}
        n += 1
    res = []
    for Lr in REF_LINES:
        if not ok[Lr]:
            raise SystemExit(f"no band threshold reproduces line {Lr} on all {n} frames")
        s = sorted(ok[Lr])
        res.append(s[len(s) // 2])
    return res, {"frames": n, "valid_T": {Lr: [min(ok[Lr]), max(ok[Lr])] for Lr in REF_LINES}}


# --------------------------------------------------------------------------- nametables, layout L1
def nametables_l1(lay, rows, zones, rt: dict):
    """Road nametables as built + L1: label rows dropped (T28-T29 = sky), dashboard / message / hit tile as
    double-duty cells over solid-ground road cells (their index = a ground copy in $0000, the art in $1000).
    Returns the road CHR order, both nametables, the $1000 image from IDX_GROUND0 and the layout facts."""
    order, _nt, nts, _t1000, _ = S.build_nametables(lay, rows, zones)
    if len(order) > IDX_GROUND0:
        raise SystemExit(f"{len(order)} road/horizon tiles: L1 reserves $0000 indices {IDX_GROUND0}+ for ground copies")
    t0 = order[0]
    if t0[:8] != b"\xff" * 8 or t0[8:] != bytes(8):
        raise SystemExit("road tile 0 is not solid ground (value 1)")
    if bytes(16) not in order:
        raise SystemExit("no all-sky tile in the road/horizon set")
    sky = order.index(bytes(16))
    nts = [bytearray(b) for b in nts]
    for half in (0, 1):                                 # T28-T29: former labels -> sky (skyline rows 17-21 later)
        for ty in (28, 29):
            for tx in range(32):
                nts[half][ty * 32 + tx] = sky
    orig = {}                                           # overlay cell -> road tile index it replaces

    def put(half, ty, tx, idx, what):
        orig[f"{half * 32 + tx},{ty}"] = {"road_tile": nts[half][ty * 32 + tx], "what": what, "index": idx}
        nts[half][ty * 32 + tx] = idx
    # message: first run of 24 solid-ground cells in T5 of NT1
    c0 = next((c for c in range(0, 9) if all(nts[1][MSG_T * 32 + c + k] == 0 for k in range(24))), None)
    if c0 is None:
        raise SystemExit(f"no 24 solid-ground cells in T{MSG_T} of NT1 for the message line")
    x_top = (8 * (32 + c0 - 4)) % 512                   # message at screen x 32..223
    hit_row = (TOP_Y + HIT_LINE) % 240
    hit_t, hit_r = divmod(hit_row, 8)
    hit_c = None
    for sc in (31, 30, 29, 28, 1, 2, 3):                 # as tools/nes_layout_check.py: prefer the right edge
        c = (x_top // 8 + sc) % 64
        if nts[c // 32][hit_t * 32 + c % 32] == 0 and not (hit_t == MSG_T and c // 32 == 1 and c0 <= c % 32 < c0 + 24):
            hit_c = c
            break
    if hit_c is None:
        raise SystemExit(f"no solid-ground cell for the hit tile in T{hit_t}")
    hit_x = (hit_c * 8 - x_top) % 512
    for s in range(24):
        put(1, MSG_T, c0 + s, IDX_MSG + s, "msg")
    put(hit_c // 32, hit_t, hit_c % 32, IDX_HIT, "hit")
    dchr = bytes.fromhex(rt["static_chr"])
    if any(dchr[:16]):
        raise SystemExit("dashboard tile 0 is not blank")
    for d in range(4):
        for tx in range(32):
            k = rt["nt"][d * 32 + tx]
            put(1, DB_T0 + d, tx, 0 if k == 0 else IDX_DASH + k, f"dash{d}")
    # attributes of the dashboard rows (NT1): dash_g4 palettes P0-P2 -> BG1-BG3 (ground is colour 1 there)
    a = rt["attr"]
    if DB_T0 % 4 != 2:
        raise SystemExit("dashboard attribute patch assumes T14 = lower half of an attribute row")
    for bx in range(8):
        top = sum((((a[bx] >> (2 * q)) & 3) + 1) << (2 * q) for q in range(2))           # d0-d1 quadrants
        bot = sum((((a[bx] >> (4 + 2 * q)) & 3) + 1) << (2 * q) for q in range(2))       # d2-d3 quadrants
        r0, r1 = 960 + (DB_T0 // 4) * 8 + bx, 960 + (DB_T0 // 4 + 1) * 8 + bx
        nts[1][r0] = (nts[1][r0] & 0x0F) | (top << 4)
        nts[1][r1] = (nts[1][r1] & 0xF0) | bot
    if any(((a[bx] >> s) & 3) == 3 for bx in range(8) for s in range(0, 8, 2)):
        raise SystemExit("dashboard uses a 4th palette: L1 maps P0-P2 to BG1-BG3 only")
    # $1000 image from IDX_GROUND0: dashboard static tiles, message slots (blank), hit tile
    t1 = bytearray((IDX_GROUND1 + 1 - IDX_GROUND0) * 16)

    def put1(idx, data):
        t1[(idx - IDX_GROUND0) * 16:(idx - IDX_GROUND0) * 16 + len(data)] = data
    for k in range(1, len(dchr) // 16):
        put1(IDX_DASH + k, dchr[16 * k:16 * k + 16])
    hit = bytearray(16)
    hit[hit_r] = 0x80                                    # one opaque pixel (colour 1), column 0, row 5
    put1(IDX_HIT, hit)
    # sprite tiles ($1000 from SPR1_FIRST): sprite 0 (hit pixel + blank), fuel marker left/right, radar light
    spr = bytearray(SPR1_N * 16)
    spr[0:16] = hit
    sp = rt["sprites"]
    spr[32:64] = bytes(sp["marker"]["tiles_left"])
    spr[64:96] = bytes(sp["marker"]["tiles_right"])
    spr[96:128] = bytes(sp["light"]["tiles"])
    meta = {"msg_cols64": [32 + c0, 32 + c0 + 23], "top_scroll_x": x_top, "top_scroll_y": TOP_Y,
            "hit": {"line": HIT_LINE, "tile_row": hit_t, "pixel_row": hit_r, "col64": hit_c, "screen_x": hit_x},
            "sky_tile": sky, "overlay": orig}
    return order, [bytes(b) for b in nts], bytes(t1), bytes(spr), meta


# --------------------------------------------------------------------------- outputs
def rename(asm: str) -> str:
    asm = asm.replace("tools/spike_a_gen.py", "tools/spike_a_gen.py kernel_asm via tools/nes_road_gen.py")
    asm = asm.replace("spk_kernel.s", "road_kernel.s").replace(".module spk_kernel", ".module road_kernel\n        .include    \"chr_cfg.inc\"     ; CHR_BAND_BANK (build.ps1 -ChrBank)")
    asm = asm.replace("_spk_", "_rd_").replace("spk_sled_end", "rd_sled_end").replace("_kxa_", "_rdk_")
    if "spk" in asm:
        raise SystemExit("kernel rename left a spk symbol")
    return asm


def delay_rd(n: int) -> list[str]:
    """exactly n cycles (S.delay, any length): nop sled calls of <= 132 cycles."""
    out = []
    while n > 132 + 12:
        out += S.delay(120)
        n -= 120
    return [s.replace("_spk_", "_rd_").replace("spk_sled_end", "rd_sled_end") for s in out + S.delay(n)]


def CHR_BANK_WRITE(v: int, why: str) -> list[str]:
    """Stage 5 step 3 (CHR option 1): 6 cycles in both builds; -ChrBank 1 (chr_cfg.inc CHR_BAND_BANK) writes the mapper-30
    register through .identity (PRG bank 0 | CHR bank << 5), -ChrBank 0 reads the same address instead (same cycles)."""
    return [".if CHR_BAND_BANK",
            f"        lda     #0x{v:02X}",
            f"        sta     0x{0xC000 + v:04X}          ; {why}",
            ".else",
            f"        lda     #0x{v:02X}",
            f"        bit     0x{0xC000 + v:04X}          ; (-ChrBank 0: same 6 cycles, no write)",
            ".endif"]


def kernel_l1(asm: str, hit_x: int, x_top: int, pal: list[int], spr_pal0: list[int]) -> tuple[str, dict]:
    """L1 changes to the generated kernel: hit on line 59 + message-colour restore and blank line 60 (head),
    8x16 sprites, dashboard palette write on line 177/178 + scroll for line 179 (tail)."""
    head_old = ("_rd_kernel::\n        ldx     #0\n1$:     bit     0x2002          ; previous frame's hit flag clears\n"
                "        bvs     1$\n2$:     bit     0x2002          ; sprite-0 hit on line 62\n        bvc     2$\n"
                "_rdk_hit::\n        bit     *_rd_dummy     ; 3\n        jsr     rd_sled_end-9  ; 30\n")
    if asm.count(head_old) != 1:
        raise SystemExit("kernel head differs from the expected spike_a_gen output")
    # timing: the line-0 X write must keep its dot.  Old: hit (line 62, x 16) + 80 cycles; new hit (line 59, x hit_x)
    # fires (3 lines - (hit_x - 16) dots) earlier, so the head is that much longer than the old 33-cycle delay.
    dots = (OLD_HIT_LINE - HIT_LINE) * 341 - (hit_x - OLD_HIT_X)
    if dots % 3:
        raise SystemExit(f"hit x {hit_x}: head delay {dots} dots is not whole cycles")
    head_len = 33 + dots // 3                            # _rdk_hit -> line-0 block
    t_off = 8                                            # sta $2001 (off) ends 8 cycles after _rdk_hit
    t_on = t_off + 118                                   # on in hblank 60 (window 112-125 cycles after off)
    y61 = (TOP_Y + 61) % 240
    head_on = t_on
    h = ["_rd_kernel::",
         "        ldx     #0x3F           ; preloaded: line-59 palette restore ($3F0B)",
         "        ldy     #0x0B",
         "        lda     *_rd_mask_top   ; D30: lines 59-60 off, but keep the night emphasis (no bright stripe)",
         "        and     #0xE0",
         "1$:     bit     0x2002          ; previous frame's hit flag clears",
         "        bvs     1$",
         f"2$:     bit     0x2002          ; sprite-0 hit on line {HIT_LINE}",
         "        bvc     2$",
         "_rdk_hit::",
         "        nop",
         "        nop",
         "        sta     0x2001          ; 8: rendering off (hblank 59)",
         "        stx     0x2006",
         "        sty     0x2006          ; v = $3F0B",
         "        lda     *_rd_road_z     ; road colour (the NMI uploaded the message colour into BG2 slot 3)",
         "        sta     0x2007          ; 23: $3F0B restored; v = $3F0C (sky copy): line 60 shows the sky",
         f"        lda     #0x{0x04 if x_top & 256 else 0:02X}",
         "        sta     0x2006          ; NT bit of the top region",
         f"        lda     #{y61}",
         "        sta     0x2005          ; Y of line 61 (a blank road row)",
         f"        lda     #{x_top & 255}",
         f"        sta     0x2005          ; X {x_top}",
         f"        lda     #0x{(((x_top >> 3) & 31) | ((y61 >> 3) & 7) << 5):02X}",
         "        sta     0x2006          ; 47: v <- t"]
    h += CHR_BANK_WRITE(0x20, "CHR bank 1 for the road band (rendering off: lines 59-60; first fetch with it = line 61)")
    h += delay_rd(t_on - 7 - 47 - 6)
    h += ["        lda     *_rd_mask_top           ; D30: PPUMASK + night emphasis (road_live.s rd_night_mask)",
          f"        sta     0x2001          ; {t_on}: rendering on (hblank 60)"]
    h += delay_rd(head_len - t_on)
    h += ["_rdk_band::"]
    asm = asm.replace(head_old, "\n".join(h) + "\n")
    if asm.count("        lda     #0x88\n        sta     0x2000") != 1:
        raise SystemExit("kernel line-0 PPUCTRL write not found")
    asm = asm.replace("        lda     #0x88\n        sta     0x2000", f"        lda     #0x{CTRL_BAND:02X}\n        sta     0x2000")
    i0 = asm.index("        ; ---- restore (line 178)")
    i1 = asm.index("_rdk_done::")
    # tail, in the cycles of the 116th line block (X write would end at 47, v <- t at 51): BG $1000 + NT1 at 47,
    # off at 55 (hblank 177), $3F00-$3F0F (black backdrop + dashboard palettes P0-P2 -> BG1-BG3; v ends on $3F10 =
    # the black backdrop), v = T14 row 0 of NT1, fine X 0, on in hblank 178 (window 104-117 cycles after off).
    def pal_tail(start: int, vals: list, note: str, t_on_min: int) -> tuple[list[str], int, int]:
        """after the off write (cycle 55, A = 0, Y = CTRL_TOP): v = $3F00 + start, the sequential palette writes, v for
        line 179, fine X 0, on.  Returns (lines, cycles of the writes, t_on)."""
        cnt = {}
        for v in vals:
            if v is not None and v != pal[0]:
                cnt[v] = cnt.get(v, 0) + 1
        common = sorted(cnt, key=lambda v: (-cnt[v], v))[:2]
        t = ["        stx     0x2006"]
        if start:
            t += [f"        ldy     #0x{start:02X}", f"        sty     0x2006          ; v = $3F{start:02X}"]
            cyc = 65
        else:
            t += ["        sta     0x2006          ; v = $3F00"]
            cyc = 63
        t += [f"        ldx     #0x{common[0]:02X}", f"        ldy     #0x{common[1]:02X}"]
        regs = {"x": common[0], "y": common[1], "a": None}
        cyc += 4
        if vals[0] == pal[0]:                                # (the -ChrBank 0 tail as before: A = the backdrop first)
            t += [f"        lda     #0x{pal[0]:02X}"]
            regs["a"] = pal[0]
            cyc += 2
        for k, v in enumerate(vals):
            a = start + k
            if v is None:
                t.append(f"        stx     0x2007          ; $3F{a:02X} (never shown)")
            else:
                r = next((n for n in ("a", "x", "y") if regs[n] == v), None)
                if r is None:
                    t.append(f"        lda     #0x{v:02X}")
                    regs["a"] = v
                    r = "a"
                    cyc += 2
                t.append(f"        st{r}     0x2007          ; $3F{a:02X} = ${v:02X}")
            cyc += 4
        vhi, vlo = 0x04 | ((DB_T0 >> 3) & 3), (DB_T0 & 7) << 5   # v: fine Y 0 (bits 12-14 clear), NT1, coarse Y DB_T0
        t += [f"        lda     #0x{vhi:02X}", "        sta     0x2006", f"        lda     #0x{vlo:02X}",
              f"        sta     0x2006          ; v = ${vhi:02X}{vlo:02X}: T{DB_T0} row 0 of NT1 (fine Y 0), x 0 ({note})",
              "        lda     #0", "        sta     0x2005          ; fine X 0"]
        cyc += 18
        t_on = max(t_on_min, cyc + 7)
        if t_on > 55 + 117:
            raise SystemExit(f"dashboard palette tail too long: {cyc + 7} > {55 + 117} (on-write window 104-117 after off)")
        t += delay_rd(t_on - 7 - cyc)
        t += ["        lda     *_shadow_PPUMASK", f"        sta     0x2001          ; {t_on}: rendering on (hblank 178)"]
        return t, cyc - 55, t_on

    vals = [pal[0]] * 5 + pal[1:4] + [None] + pal[5:8] + [None] + pal[9:12]
    t = ["_rdk_tail::"]
    t += delay_rd(35)
    t += CHR_BANK_WRITE(0x00, "CHR bank 0 back: cycle 41 of the block = dot >= 246 of line 177 (the last visible-pixel fetch is dot 240)")
    t += [f"        ldy     #0x{CTRL_TOP:02X}", "        sty     0x2000          ; 47: BG $1000, NT1 (t only)",
          "        lda     #0", "        ldx     #0x3F", "        sta     0x2001          ; 55: rendering off (hblank 177)"]
    t0, cyc0, on0 = pal_tail(0, vals, "v was on $3F10 = black", 55 + 111)
    # -ChrBank 1 (user 2026-12-05: all 4 sprite palettes for the band): start at $3F05 ($3F00-$3F04 are not shown below
    # line 178: BG0 and the never-shown $3F04), then $3F10 = the black backdrop through its mirror and sprite palette 0
    # = the dashboard's (fuel marker yellow, radar light, marker red as colour 3)
    sp0 = [pal[0]] + list(spr_pal0)
    t1, cyc1, on1 = pal_tail(5, vals[5:] + sp0, "v was on $3F14", 55 + 111)
    t += [".if CHR_BAND_BANK"] + t1 + [".else"] + t0 + [".endif"]
    asm = asm[:i0] + "\n".join(t) + "\n" + asm[i1:]
    asm = asm.replace(".globl  _rd_kernel, _rdk_hit, _rdk_done,", ".globl  _rd_kernel, _rdk_hit, _rdk_band, _rdk_tail, _rdk_done, _rd_road_z, _shadow_PPUMASK, _rd_mask_top,")
    timing = {"head_cycles": head_len, "off59": t_off, "on60": head_on, "tail_off": 55, "tail_on": on0,
              "palette_write_cycles": cyc0, "chrbank1_tail_on": on1, "chrbank1_palette_write_cycles": cyc1,
              "chrbank1_sprite_palette0": list(spr_pal0)}
    return asm, timing


SKY_LINES = 13 + 6                # kernel lines 0-12 (horizon) + 13-18 (road lines 83-88, skyline mode)


def kernel_sky(asm: str) -> str:
    """D20 / L1 section 6: per-line Y from YTAB.  Lines 0-12: Y = _sky_YT[hx + j], coarse-Y bits _sky_YC[hx + j]
    (hx in ZP from src/nes/city.s); lines 13-18: Y from ZP _rd_ly, bits from _rd_lc (road rows, or skyline rows in
    skyline mode, where city.s also points jk[0..2] at jh).  Same cycles and the same write positions per line."""
    for i in range(SKY_LINES):
        beam = L.BAND[i]
        y = L.y_of_line(beam)
        ylo = ((y & 0x38) << 2) & 0xFF
        src = "_rd_jh          ; 4 abs" if beam < 83 else f"_rd_jk+{(beam - 83) // 2}          ; 4 abs"
        old = (f"        lda     #{y}\n        sta     *_rd_ytmp\n        nop\n        nop\n        bit     *_rd_dummy\n"
               f"        ldy     {src}\n        lda     _rd_TC,y\n        ora     #0x{ylo:02X}\n")
        if asm.count(old) != 1:
            raise SystemExit(f"kernel line {i}: unexpected spike_a_gen output")
        if i < 13:
            new = (f"        ldx     *_rd_hx         ; 3: YTAB index of the frame (city.s)\n"
                   f"        lda     _sky_YT+{i},x   ; 4 (page-aligned: never crosses)\n"
                   f"        sta     *_rd_ytmp       ; 3\n"
                   f"        ldy     {src}\n        lda     _rd_TC,y\n"
                   f"        ora     _sky_YC+{i},x   ; 4: coarse-Y bits of the row\n")
        else:
            e = i - 13
            new = ("        nop\n        nop\n        bit     *_rd_dummy\n        bit     *_rd_dummy\n"
                   f"        ldy     {src}\n        lda     _rd_TC,y\n"
                   f"        ora     _rd_lc+{e}      ; 4: coarse-Y bits (road row or skyline row)\n")
            tail = "        tax\n        lda     _rd_TN,y\n        sta     0x2006          ; NT bit (t only)\n"
            old2 = old + tail + "        lda     *_rd_ytmp\n"
            if asm.count(old2) != 1:
                raise SystemExit(f"kernel line {i}: unexpected spike_a_gen output (Y read)")
            asm = asm.replace(old2, new + tail + f"        lda     *_rd_ly+{e}      ; 3: Y (city.s)\n")
            continue
        asm = asm.replace(old, new)
    asm = asm.replace(".globl  _rd_kernel,", ".globl  _sky_YT, _sky_YC, _rd_hx, _rd_ly, _rd_lc\n        .globl  _rd_kernel,", 1)
    return asm


def dash_asm(rt: dict) -> tuple[str, str, dict]:
    """gen/dash_gen.s: dashboard update units (tools/dash_g4.py --runtime, checked there against the Atari render)
    as unrolled code + tables, in bank 0 (_ROADINIT: mapped at all times).  The message CHR/NT is returned as a second
    file, gen/snd_msg.s, for PRG bank 3 (its only reader is src/nes/snd.s; the name sorts after sky_data.s, so the
    skyline records, addressed absolutely by sky_tab.s, do not move).
    A unit = one bitplane of one dynamic cell; if its key (variable values) differs from the drawn key it appends
    one stripe (VRAM address hi/lo + 8 bytes) to the queue _ds_q at Y = *ds_qw; queue full -> stop (deferred)."""
    units = rt["units"]
    sp = rt["sprites"]
    vars_ = []
    for u in units:
        for v in ([u["var"]] if u["kind"] == "tab" else u["vars"]):
            if v not in vars_:
                vars_.append(v)

    def ndrawn(u) -> int:
        return 1 if u["kind"] in ("tab", "tab2") else len(u["vars"])

    def nt_index(k: int) -> int:
        return 0 if k == 0 else IDX_DASH + k
    pal0 = [int(s[1:], 16) for s in sp["palette0"]]
    pal1 = [int(s[1:], 16) for s in sp["palette1"]]
    mk, li = sp["marker"], sp["light"]
    o = [";", "; dash_gen.s - GENERATED by tools/nes_road_gen.py from assets/nes/dashboard/M1_user/runtime.json",
         ";   (tools/dash_relayout.py --runtime, D26) and assets/nes/dashboard/msg (tools/dash_msg.py).  Do not edit.", ";",
         "        .module dash_gen",
         "        .globl  _ds_build_units, _ds_drawn, _ds_turn, _ds_shown_rpm, _ds_shown_mph, _ds_q, ds_qw",
         "        .globl  _ds_unit_vaddr",
         "        .globl  " + ", ".join(f"_ds_v_{v}" for v in vars_),
         "; ---- constants for src/nes/dash.s (global absolute symbols)",
         f"DSC_DRAWN_N == {sum(ndrawn(u) for u in units)}",
         f"DSC_SPR_PAL01 == 0x{pal0[0]:02X}", f"DSC_SPR_PAL02 == 0x{pal0[1]:02X}", f"DSC_SPR_PAL03 == 0x{pal0[2]:02X}",
         f"DSC_SPR_PAL11 == 0x{pal1[0]:02X}", f"DSC_SPR_PAL12 == 0x{pal1[1]:02X}", f"DSC_SPR_PAL13 == 0x{pal1[2]:02X}",
         f"DSC_SPR_MARK_L == {SPR_MARK_L}", f"DSC_SPR_MARK_R == {SPR_MARK_R}", f"DSC_SPR_LIGHT == {SPR_LIGHT}",
         f"DSC_MARK_OAMY0 == {DASH_LINE0 + mk['row_fuel0'] - 1}      ; OAM Y of the marker at fuel 0/1 (- fuel/2)",
         f"DSC_MARK_X == {mk['x'][0]}", f"DSC_MARK_RED == {mk['red_max_fuel'] + 1}      ; fuel < this: red (palette 1)",
         f"DSC_LIGHT_OAMY == {DASH_LINE0 + li['row0'] - 1}", f"DSC_LIGHT_X == {li['x']}",
         f"DSC_MSG_VRAM == 0x{0x1000 + 16 * IDX_MSG:04X}",
         f"DSC_QLIM == {Q_ENTRIES * Q_ENTRY}",
         "        .area   _BSS"]
    for v in vars_:
        kind = "needle position" if v in ("rpm", "mph") else "0/1" if v in ("blink", "lowfuel") else \
            "strip offset" if v.startswith("odo") else "digit * 8"
        o.append(f"_ds_v_{v}::   .ds 1           ; {kind}")
    nd = sum(ndrawn(u) for u in units)
    o += [f"_ds_drawn::     .ds {nd}          ; drawn key per unit ($FF = unknown: redraw)",
          "_ds_turn::      .ds 1           ; needle turn: 0 = rpm, 1 = mph (D21: each needle at 15 Hz)",
          "_ds_shown_rpm:: .ds 1           ; needle positions last drawn (tests)",
          "_ds_shown_mph:: .ds 1",
          "        .area   _ROADINIT", "_ds_build_units::"]
    lim = Q_ENTRIES * Q_ENTRY
    di = 0
    vaddrs = []
    code_groups = {"rpm": [], "mph": [], "rest": []}
    nt_dyn = []
    for ui, u in enumerate(units):
        end = f"dsu{ui}_end"
        if u["kind"] == "nt":
            # nametable stripe: 8 cells of dashboard row u["row"] from u["x0"]; variable cells from tables
            va = 0x2400 + 32 * (DB_T0 + u["row"]) + u["x0"]
            vaddrs.append(va)
            c = [f"; unit {ui}: nametable ${va:04X} (row {u['row']} x {u['x0']}-{u['x0'] + 7}) {'+'.join(u['vars'])}"]
            for k, v in enumerate(u["vars"]):
                c += [f"        lda     _ds_v_{v}", f"        cmp     _ds_drawn+{di + k}", f"        bne     dsu{ui}_d"]
            c += [f"        jmp     {end}", f"dsu{ui}_d:", "        ldy     *ds_qw", f"        cpy     #{lim}",
                  f"        bcc     dsu{ui}_go", "        jmp     ds_full", f"dsu{ui}_go:"]
            for k, v in enumerate(u["vars"]):
                c += [f"        lda     _ds_v_{v}", f"        sta     _ds_drawn+{di + k}"]
            c += [f"        lda     #0x{va >> 8:02X}", "        sta     _ds_q,y", f"        lda     #0x{va & 255:02X}",
                  "        sta     _ds_q+1,y"]
            for j, b in enumerate(u["bytes"]):
                if "k" in b:
                    c += [f"        lda     #{nt_index(b['k'])}"]
                else:
                    nt_dyn.append(va + j)
                    c += [f"        lda     _ds_v_{b['var']}"]
                    if b["var"] != "blink":
                        c += ["        lsr     a", "        lsr     a", "        lsr     a"]
                    c += ["        tax", f"        lda     dsu{ui}_b{j},x"]
                c += [f"        sta     _ds_q+{2 + j},y"]
            di += len(u["vars"])
            c += ["        tya", "        clc", f"        adc     #{Q_ENTRY}", "        sta     *ds_qw", f"{end}:"]
            code_groups["rest"].append(c)
            continue
        va = 0x1000 + 16 * (IDX_DASH + u["tile"]) + 8 * u["plane"]
        vaddrs.append(va)
        c = [f"; unit {ui}: cell {u['cell']} tile {IDX_DASH + u['tile']} plane {u['plane']} {u['kind']} "
             f"{u.get('var') or '+'.join(u['vars'])}"]
        if u["kind"] in ("tab", "tab2"):
            if len(u["rows"]) > 32:
                raise SystemExit(f"unit {ui}: {len(u['rows'])} rows > 32")
            if u["kind"] == "tab":
                c += [f"        ldx     _ds_v_{u['var']}"]
            else:                                   # key = 10 * blink + digit (rpm digit cell inside the blinking box)
                b, dv = u["vars"]
                c += [f"        lda     _ds_v_{dv}", "        lsr     a", "        lsr     a", "        lsr     a",
                      f"        ldx     _ds_v_{b}", f"        beq     dsu{ui}_k", "        clc", "        adc     #10",
                      f"dsu{ui}_k:", "        tax"]
            c += [f"        lda     dsu{ui}_ids,x", f"        cmp     _ds_drawn+{di}",
                  f"        bne     dsu{ui}_d", f"        jmp     {end}", f"dsu{ui}_d:", "        ldy     *ds_qw", f"        cpy     #{lim}", f"        bcc     dsu{ui}_go",
                  "        jmp     ds_full", f"dsu{ui}_go:", f"        sta     _ds_drawn+{di}",
                  "        asl     a", "        asl     a", "        asl     a", "        tax",
                  f"        lda     #0x{va >> 8:02X}", "        sta     _ds_q,y", f"        lda     #0x{va & 255:02X}",
                  "        sta     _ds_q+1,y"]
            for j in range(8):
                c += [f"        lda     dsu{ui}_rows+{j},x", f"        sta     _ds_q+{2 + j},y"]
            di += 1
        else:
            v1 = u["vars"][0]
            v2 = u["vars"][1] if len(u["vars"]) > 1 else None
            c += [f"        lda     _ds_v_{v1}", f"        cmp     _ds_drawn+{di}"]
            if v2:
                c += [f"        bne     dsu{ui}_d", f"        lda     _ds_v_{v2}", f"        cmp     _ds_drawn+{di + 1}"]
            c += [f"        bne     dsu{ui}_d", f"        jmp     {end}", f"dsu{ui}_d:", "        ldy     *ds_qw", f"        cpy     #{lim}",
                  f"        bcc     dsu{ui}_go", "        jmp     ds_full", f"dsu{ui}_go:",
                  f"        ldx     _ds_v_{v1}", f"        stx     _ds_drawn+{di}",
                  f"        lda     #0x{va >> 8:02X}", "        sta     _ds_q,y", f"        lda     #0x{va & 255:02X}",
                  "        sta     _ds_q+1,y"]
            for j in range(8):
                c.append(f"        lda     dsu{ui}_t0+{j},x")
                if u["base"][j]:
                    c.append(f"        eor     #0x{u['base'][j]:02X}")
                c.append(f"        sta     _ds_q+{2 + j},y")
            if v2:
                c += [f"        ldx     _ds_v_{v2}", f"        stx     _ds_drawn+{di + 1}"]
                for j in range(8):
                    c += [f"        lda     dsu{ui}_t1+{j},x", f"        eor     _ds_q+{2 + j},y", f"        sta     _ds_q+{2 + j},y"]
            di += len(u["vars"])
        c += ["        tya", "        clc", f"        adc     #{Q_ENTRY}", "        sta     *ds_qw", f"{end}:"]
        code_groups[u["group"] if u["group"] in ("rpm", "mph") else "rest"].append(c)
    o += ["        lda     _ds_turn", "        beq     ds_rpm", "        jmp     ds_mph", "ds_rpm:"]
    for c in code_groups["rpm"]:
        o += c
    o += ["        lda     _ds_v_rpm", "        sta     _ds_shown_rpm", "        jmp     ds_rest", "ds_mph:"]
    for c in code_groups["mph"]:
        o += c
    o += ["        lda     _ds_v_mph", "        sta     _ds_shown_mph", "ds_rest:"]
    for c in code_groups["rest"]:
        o += c
    o += ["ds_full:", "        rts", "; ---- tables"]
    for ui, u in enumerate(units):
        if u["kind"] in ("tab", "tab2"):
            o += [f"dsu{ui}_ids:", S.db(u["ids"]), f"dsu{ui}_rows:", S.db(sum(u["rows"], []))]
        elif u["kind"] == "nt":
            for j, b in enumerate(u["bytes"]):
                if "var" in b:
                    o += [f"dsu{ui}_b{j}:", S.db([nt_index(k) for k in b["tiles"]])]
        else:
            for k, t in enumerate(u["tables"]):
                o += [f"dsu{ui}_t{k}:", S.db(t)]
    o += ["_ds_unit_vaddr::      ; VRAM address per unit (tests)", S.db(sum(([a >> 8, a & 255] for a in vaddrs), []))]
    msg_chr = (MSG_DIR / "msg.chr").read_bytes()
    msg_nt = (MSG_DIR / "msg_nt.bin").read_bytes()
    if any(msg_chr[16 * k + 8:16 * k + 16] != bytes(8) for k in range(len(msg_chr) // 16)):
        raise SystemExit("message tiles use plane 1")
    o += [""]
    tiles = [msg_chr[16 * k:16 * k + 8] for k in range(len(msg_chr) // 16)]
    if len(msg_nt) != 16 * 24:
        raise SystemExit(f"msg_nt.bin: {len(msg_nt)} bytes, expected 16 lines x 24 slots")
    m = [";", "; snd_msg.s - GENERATED by tools/nes_road_gen.py from assets/nes/dashboard/msg (tools/dash_msg.py).  Do not edit.",
         ";", "        .module snd_msg", "        .globl  _ds_msg_lines", "        .area   _CODE_3"]
    m += ["_ds_msg_lines::       ; 16 lines x 24 slots x 8 bytes: every slot's tile pre-expanded (plane 0 = plane 1, so a",
          "                      ; slot's 8 bytes feed both stripes); dash_msg.py line order",
          S.db(b"".join(tiles[msg_nt[24 * ln + sl]] for ln in range(16) for sl in range(24))), ""]
    lines = list(json.loads((MSG_DIR / "layout.json").read_text(encoding="utf-8"))["lines"])
    info = {"units": len(units), "drawn_bytes": nd, "vars": vars_, "vaddr": vaddrs, "msg_lines": lines,
            "unit_cells": [u.get("cell") for u in units], "unit_planes": [u.get("plane") for u in units],
            "unit_kinds": [u["kind"] for u in units], "unit_groups": [u["group"] for u in units],
            "nt_dyn": nt_dyn}
    return "\n".join(o), "\n".join(m), info


def state_asm(init: dict[str, int]) -> str:
    zp = [s for s in STATE if s[2]]
    bss = [s for s in STATE if not s[2]]
    o = [";", "; road_state.s - GENERATED by tools/nes_road_gen.py (do not edit).",
         "; Atari game state kept by the NES (low Atari addresses remapped; the Atari work area $78-$E5 and the",
         "; band ends $F5-$FB are used at their own addresses).  Start values: day trace frame 0 (leg start).", ";",
         "        .module road_state",
         "        .globl  " + ", ".join(n for n, _, _ in STATE),
         "        .globl  _rd_state_zp, _rd_state_bss, _rd_init_zp, _rd_init_bss, _rd_state_init",
         "        .area   _ZP", "_rd_state_zp::"]
    for n, a, _ in zp:
        o.append(f"{n}::   .ds 1           ; Atari ${a:02X}")
    o += ["        .area   _BSS", "_rd_state_bss::"]
    for n, a, _ in bss:
        o.append(f"{n}::   .ds 1           ; Atari ${a:02X}" if a < 0x100 else f"{n}::   .ds 1           ; Atari ${a:04X}")
    o += ["        .area   _RODATA",
          f"_rd_init_zp::          ; {len(zp)} bytes", S.db([init[n] for n, _, _ in zp]),
          f"_rd_init_bss::         ; {len(bss)} bytes", S.db([init[n] for n, _, _ in bss]),
          "        .area   _CODE",
          "_rd_state_init::       ; copy the start values",
          f"        ldx     #{len(zp) - 1}",
          "1$:     lda     _rd_init_zp,x", "        sta     *_rd_state_zp,x", "        dex", "        bpl     1$",
          f"        ldx     #{len(bss) - 1}",
          "2$:     lda     _rd_init_bss,x", "        sta     _rd_state_bss,x", "        dex", "        bpl     2$",
          "        rts", ""]
    return "\n".join(o)


def generate_map() -> None:
    """src/nes/gen/map_tab.s (PRG bank 5): the map destination tables, straight from the full memory dump."""
    mem = MAP_DUMP.read_bytes()
    d = [";", "; map_tab.s - GENERATED by tools/nes_road_gen.py (do not edit).  Stage 5 step 5 map tables (src/nes/map.s),",
         f"; PRG bank 5.  Source: {MAP_DUMP.relative_to(ROOT).as_posix()} (Atari $0000-$BFFF dump).", ";",
         "        .module map_tab",
         "        .globl  " + ", ".join(n for _, _, n in MAP_TABLES),
         "        .area   _CODE_5"]
    for a, n_, name in MAP_TABLES:
        d += [f"{name}::            ; Atari ${a:04X}, {n_} bytes", S.db(list(mem[a:a + n_]))]
    d += [""]
    (OUT / "map_tab.s").write_text("\n".join(d), encoding="utf-8")


def generate(check_names: list[str]) -> None:
    cfg = check_config()
    lay = L.Layout(LAYOUT_TRACES)
    _, a2n = L.palette_maps()
    rows = L.build_rows(lay, L.BITMAP_BIN.read_bytes())
    recs_c = [L.band_colour_counts(r, a2n) for k, r in enumerate(L.frames(LAYOUT_TRACES)) if k % 8 == 0]
    _, zones = L.zone_split(a2n, recs_c)
    if zones != [[7, 0], [1, 2, 3], [4, 5]]:
        raise SystemExit(f"zone split {zones} differs from the spike's: check the attribute code")
    T, tinfo = fit_ref_thresholds(check_names)
    rt = json.loads(DASH_RT.read_text(encoding="utf-8"))
    # D20: the horizon rows (Y 96-111) are no longer boot data: the mesa / skyline sets are uploaded per leg into the
    # $0000 pool (tools/nes_skyline_gen.py, src/nes/sky_up.s); at boot T11-T13 hold the sky tile (T11 = blank row)
    rows = rows.copy()
    rows[88:112] = 0
    order, nts, t1000, spr1, l1 = nametables_l1(lay, rows, zones, rt)
    if len(order) > 32:
        raise SystemExit(f"{len(order)} road tiles: the horizon pool starts at $0000 slot 32")
    tx, tc, tn = S.scroll_tables()
    doc0 = load(ROOT / "tests" / "data" / "road_trace_day.json.gz")
    mem0 = base_memory(doc0)
    var = L.var_table()

    # start state: day trace frame 0
    rec0 = next(iter(L.frames(["day"])))
    zg = rec0["zg"]
    init = {}
    for n, a, _ in STATE:
        init[n] = rec0["hz_lo"] if a == 0x0A0F else rec0["hz_hi"] if a == 0x0A10 else zg[a] if a < 0x100 else rec0["mem"][a]
    init["g_2F"] = 0x80                     # the first frame toggles it: even, geometry runs
    init["g_0A"] = 0x14                     # rd_reset points it at the NES copy (_T1400)
    init["g_FC"] = 0
    init["g_12"] = 0x10                     # leg start: map_start_drive $BA41 (rd_reset also runs _rd_speed_leg)
    if init["g_5C"] != 0xFF:
        raise SystemExit("day frame 0 is not a player game ($5C)")

    OUT.mkdir(parents=True, exist_ok=True)
    a2n_lut = [int(a2n[k]) for k in range(128)]
    d = [";", "; road_data.s - GENERATED by tools/nes_road_gen.py (do not edit)", ";",
         "        .module road_data",
         "        .globl  _rd_TX, _rd_TC, _rd_TN, _rd_var, _T0800, _T1400, _T9377",
         "        .globl  " + ", ".join(n for _, _, n in ATARI_SMALL + ATARI_BANK0),
         "        .globl  _rd_a2n, _rd_a2n_sky, _rd_ref_t, _rd_kh",
         "; ---- page-aligned (build places _ROADTAB on a page): kernel tables TX/TC/TN, VAR rows (64-byte stride,",
         ";      lda [vp],y never crosses), Atari pages $0800 (pos_delta_tab), $1400 (band ends, curve_entry_tab",
         ";      $1463 = _T1400+$63), $9377 (seg_end_tab $9378, curve_inc_tab $9380)",
         "        .area   _ROADTAB",
         "_rd_TX::", S.db(tx), "_rd_TC::", S.db(tc), "_rd_TN::", S.db(tn),
         "_rd_var::            ; VAR[phase][s]: $80 = centre-line step s on (64-byte stride)",
         S.db(sum((v + [0] * (64 - len(v)) for v in var), [])),
         "_T0800::", S.db(mem0[0x0800:0x0900]),
         "_T1400::", S.db(mem0[0x1400:0x1500]),
         "_T9377::", S.db(mem0[0x9377:0x9477]),
         "        .area   _RODATA"]
    for a, n_, name in ATARI_SMALL:
        d += [f"{name}::            ; Atari ${a:04X}, {n_} bytes", S.db(mem0[a:a + n_])]
    d += ["        .area   _ROADINIT       ; bank 0 (Stage 5 step 2 tables, src/nes/traffic.s)"]
    for a, n_, name in ATARI_BANK0:
        d += [f"{name}::            ; Atari ${a:04X}, {n_} bytes", S.db(mem0[a:a + n_])]
    d += ["        .area   _RODATA"]
    d += ["_rd_a2n::            ; Atari colour >> 1 -> NES colour (tests/data/palette_map.json)", S.db(a2n_lut),
          "_rd_a2n_sky::        ; sky + horizon greys $00-$0E (spike_a_layout.SKY_GREYS; rd_sky_n in road_live.s), "
          "road area in fog (D29, rd_road_n)",
          S.db([int(v) for v in L.sky_a2n(a2n)[:8]]),
          f"_rd_ref_t::          ; band-walk thresholds of the zone reference lines {list(REF_LINES)} (fitted on "
          f"{tinfo['frames']} frames: {','.join(check_names)})",
          S.db(T),
          "_rd_kh::              ; horizon a0 = 4*($0A0F-$63) - $07 + KH", S.db([lay.KH]), ""]
    (OUT / "road_data.s").write_text("\n".join(d), encoding="utf-8")

    i = [";", "; road_init.s - GENERATED by tools/nes_road_gen.py (do not edit).  Boot-time VRAM data, bank 0.", ";",
         "        .module road_init",
         "        .globl  _rd_chr0, _rd_chr1, _rd_spr1, _rd_nt0, _rd_nt1",
         "        .area   _ROADINIT",
         "_rd_chr0::           ; road tiles, $0000 table (horizon pool 32-121: per-leg sets, sky_data.s)",
         S.db(b"".join(order)),
         f"_rd_chr1::           ; $1000 table from tile {IDX_GROUND0}: dashboard {IDX_DASH + 1}-{IDX_DASH + len(rt['nt'])}, message "
         f"{IDX_MSG}-{IDX_MSG + 23} (blank), hit {IDX_HIT}",
         S.db(t1000),
         f"_rd_spr1::           ; $1000 sprite tiles {SPR1_FIRST}-{SPR1_FIRST + SPR1_N - 1}: sprite 0 {SPR_HIT}, fuel marker "
         f"{SPR_MARK_L}/{SPR_MARK_R}, radar light {SPR_LIGHT} (8x16 pairs, pool indices)",
         S.db(spr1),
         "_rd_nt0::", S.db(nts[0]), "_rd_nt1::", S.db(nts[1]), ""]
    (OUT / "road_init.s").write_text("\n".join(i), encoding="utf-8")
    pal = [int(s[1:], 16) for s in rt["palettes"]]
    kern, ktiming = kernel_l1(rename(S.kernel_asm(lay)), l1["hit"]["screen_x"], l1["top_scroll_x"], pal,
                             [int(c[1:], 16) for c in rt["sprites"]["palette0"][:2]] + [int(rt["sprites"]["palette1"][0][1:], 16)])
    kern = kernel_sky(kern)
    (OUT / "road_kernel.s").write_text(kern, encoding="utf-8")
    dash_s, msg_s, dinfo = dash_asm(rt)
    (OUT / "dash_gen.s").write_text(dash_s, encoding="utf-8")
    (OUT / "snd_msg.s").write_text(msg_s, encoding="utf-8")
    (OUT / "road_state.s").write_text(state_asm(init), encoding="utf-8")
    generate_map()
    hdr = ["/* road_gen.h - GENERATED by tools/nes_road_gen.py (do not edit) */", "#ifndef ROAD_GEN_H", "#define ROAD_GEN_H",
           f"#define RD_CHR0_BYTES {len(order) * 16}u", f"#define RD_CHR0_TILES {len(order)}u",
           f"#define RD_CHR1_FIRST {IDX_GROUND0}u", f"#define RD_CHR1_BYTES {len(t1000)}u",
           f"#define RD_GROUND_FIRST {IDX_GROUND0}u", f"#define RD_GROUND_LAST {IDX_GROUND1}u",
           f"#define RD_TOP_SCROLL_X {l1['top_scroll_x'] & 255}u", f"#define RD_TOP_NT {1 if l1['top_scroll_x'] & 256 else 0}u",
           f"#define RD_TOP_SCROLL_Y {TOP_Y}u", f"#define RD_CTRL_TOP 0x{CTRL_TOP:02X}u",
           f"#define RD_HIT_X {l1['hit']['screen_x']}u", f"#define RD_HIT_ROW {l1['hit']['pixel_row']}u",
           f"#define RD_SPR1_FIRST {SPR1_FIRST}u", f"#define RD_SPR1_BYTES {len(spr1)}u",
           f"#define RD_SPR_HIT {SPR_HIT}u", f"#define RD_SPR_MARK_L {SPR_MARK_L}u", f"#define RD_SPR_MARK_R {SPR_MARK_R}u",
           f"#define RD_SPR_LIGHT {SPR_LIGHT}u",
           f"#define RD_MSG_SLOT0 {IDX_MSG}u", f"#define RD_DASH_LINE0 {DASH_LINE0}u",
           f"#define RD_DS_UNITS {dinfo['units']}u", f"#define RD_DS_DRAWN {dinfo['drawn_bytes']}u",
           f"#define RD_HIT_LINE {HIT_LINE}u", f"#define RD_BAND_TOP_NES {70 - L.NES_DY}u",
           f"#define RD_ROAD_TOP_NES {83 - L.NES_DY}u", f"#define RD_RESTORE_LINE {185 - L.NES_DY}u",
           f"#define RD_BAND_LINES {len(L.BAND)}u", f"#define RD_KH {lay.KH}u",
           f"#define RD_STATE_ZP {sum(1 for s in STATE if s[2])}u", f"#define RD_STATE_BSS {sum(1 for s in STATE if not s[2])}u",
           "#endif", ""]
    (OUT / "road_gen.h").write_text("\n".join(hdr), encoding="utf-8")
    meta = {"zones": zones, "ref_lines": list(REF_LINES), "ref_T": T, "ref_fit": tinfo, "D": lay.D, "KH": lay.KH,
            "chr0_tiles": len(order), "init": init, "persist": L.PERSIST, "contrast": {f"{k:02X}": v for k, v in L.CONTRAST.items()},
            "contrast_fog": {f"{k:02X}": v for k, v in L.CONTRAST_FOG.items()},
            "l1": l1, "kernel_timing": ktiming, "dash": dinfo, "ground_copies": [IDX_GROUND0, IDX_GROUND1],
            "chr1_first": IDX_GROUND0, "dash_line0": DASH_LINE0, "ctrl_top": CTRL_TOP, "ctrl_band": CTRL_BAND,
            "dash_palettes": pal, "queue": {"entries": Q_ENTRIES, "entry_bytes": Q_ENTRY},
            "idx": {"dash": IDX_DASH, "dash_tiles": DASH_TILES - 1, "msg": IDX_MSG, "hit": IDX_HIT},
            "sprites": {"first": SPR1_FIRST, "n": SPR1_N, "hit": SPR_HIT, "marker": [SPR_MARK_L, SPR_MARK_R],
                        "light": SPR_LIGHT, "palette0": rt["sprites"]["palette0"], "palette1": rt["sprites"]["palette1"],
                        "marker_geo": {k: v for k, v in rt["sprites"]["marker"].items() if not k.startswith("tiles")},
                        "light_geo": {k: v for k, v in rt["sprites"]["light"].items() if k != "tiles"}}}
    (OUT / "road_gen.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    print(f"gen: {len(order)} road/horizon tiles, ref thresholds {T} (valid ranges {tinfo['valid_T']} on "
          f"{tinfo['frames']} frames of {','.join(check_names)}), KH {lay.KH}, zones {zones}, config.h D15 values match")


# --------------------------------------------------------------------------- check NES states against the models
def band_base(m) -> int:
    """band_tables $7B34-$7B46: COLPF0/1 of band 6 ($C7 = base, $C1 = base + 6)."""
    y = 2
    if m[0x42]:
        if not (m[0x30] == 0x0D and m[0x42] == 6):
            y = m[0x9218 + m[0x30]]
    return y


def check(states_path: Path) -> int:
    meta = json.loads((OUT / "road_gen.json").read_text())
    nes_rgb, a2n = L.palette_maps()
    lay = rows = None
    doc0 = load(ROOT / "tests" / "data" / "road_trace_day.json.gz")
    mem0 = base_memory(doc0)
    rec0 = next(iter(L.frames(["day"])))
    states = json.loads(states_path.read_text())
    bad = 0
    out = []
    for st in states:
        g = {k: int(v) for k, v in st["g"].items()}
        m = bytearray(rec0["mem"])                  # DL, bitmap etc. of a real driving frame
        m[0:0x100] = rec0["zd"]
        for n, a, _ in STATE:
            if n in g:
                m[a] = g[n]
        m[0x33] = g.get("g_33", 8)                  # skyline rise state: the VBI's city colours (D20)
        m[0x0A] = 0x14                              # Atari page of the band table
        errs = []
        # (1) road geometry + accumulate on the NES inputs (even frames only: jk is built on even frames)
        if not (g["g_2F"] & 0x80):
            mm = bytearray(m)
            rm.geometry(mm)
            rm.accumulate(mm)
            jk = [max(meta["D"][k] - mm[0xE5 - 2 * k], -64) & 0xFF for k in range(51)]
            if jk != st["jk"]:
                errs.append(f"jk differs at {[k for k in range(51) if jk[k] != st['jk'][k]][:6]}")
            if mm[0x28] != g["g_28"] or mm[0x26] != g["g_26"]:
                errs.append(f"$26/$28 model {mm[0x26]:02X}/{mm[0x28]:02X} NES {g['g_26']:02X}/{g['g_28']:02X}")
        # (1b) Stage 5 step 2 (D33): odd frames run road_geometry + the object projection ($B07F) before the DEC $09:
        #      the Atari model (tools/atari_traffic_model.py odd_pass) on the frozen inputs ($09 + 1) must give the NES
        #      projection outputs $43-$49 $53-$59 $62-$68 (the lights type rewrite is idempotent)
        if g["g_2F"] & 0x80 and "g_43" in g:
            import atari_traffic_model as TM
            mo = bytearray(m)
            mo[0x09] = (g["g_09"] + 1) & 0xFF
            TM.odd_pass(mo)
            bad_p = [a for a in TM.PROJ_OUT if mo[a] != g[f"g_{a:02X}"]]
            if bad_p:
                errs.append(f"projection model vs NES differs at {[f'${a:02X}' for a in bad_p[:6]]}")
        # (2) horizon: a0 (= d), YTAB index hx, rows of lines 83-88 (tools/nes_skyline_gen.py sky_state = city.s)
        sk = sky_model(st, g)
        for key in ("jh", "hx", "ly", "lc"):
            if key in st and sk[key] != st[key]:
                errs.append(f"{key} model {sk[key]} NES {st[key]}")
        if sk["npairs"] and not (g["g_2F"] & 0x80) and errs and errs[0].startswith("jk differs"):
            jk_m = [max(meta["D"][k] - mm[0xE5 - 2 * k], -64) & 0xFF for k in range(51)]
            for n in range(sk["npairs"]):
                jk_m[n] = sk["jh"]
            if jk_m == st["jk"]:
                errs.pop(0)                         # jk[0..npairs-1] = jh in skyline mode (city.s)
        # (3) colours through the DLI kernel model: band ends from ($09), band colours, VBI horizon state
        ptr = g["g_09"] | 0x14 << 8             # the NES points g_0A at its copy of page $1400
        for i in range(7):
            m[0xF5 + i] = m[ptr + i]
        if [m[0xF5 + i] for i in range(7)] != st["F5"]:
            errs.append(f"$F5-$FB model {[m[0xF5 + i] for i in range(7)]} NES {st['F5']}")
        b = band_base(m)
        for x in range(7):
            m[0xC1 + x] = (b + 6 - x) & 0xFF
        nl, _ = rm.decode(m, g["g_07"], rm.vbi_state(m))
        pal = st["pal"]
        skn = L.sky_a2n(a2n)                    # sky + horizon: grey ladder (SKY_GREYS)
        fog = g["g_30"] == L.FOG_TERRAIN
        rdn = L.road_a2n(a2n, fog)              # road: the grey ladder in fog only (D29)
        day = g["g_42"] != 0 and not (g["g_42"] == 6 and g["g_30"] == 0x0D)     # D42
        gnd = L.ground_n(a2n, nl[184]["COLBK"], fog)     # ground: D31 day ladder (exact byte), else as the road
        exp_base = [skn[nl[70]["COLBK"] >> 1], skn[nl[82]["COLPF0"] >> 1], skn[nl[82]["COLPF1"] >> 1],
                    skn[nl[82]["COLPF2"] >> 1], gnd, L.day_road(int(rdn[nl[184]["COLPF2"] >> 1]), day)]
        got_base = [pal[0], pal[1], pal[2], pal[3], pal[4], pal[6]]
        if [int(v) for v in exp_base] != got_base:
            errs.append(f"base palette model {[int(v) for v in exp_base]} NES {got_base}")
        if pal[7] != pal[4] or pal[10] != pal[4]:
            errs.append(f"ground not in all three zone palettes: {pal[4]} {pal[7]} {pal[10]}")
        # D30: emphasis above the dashboard from the Atari night test (tab $90FE of the Atari memory)
        emph = L.night_emphasis(m, g["g_30"], g["g_79"])
        if "mask_top" in st and st["mask_top"] != (st["shadow_mask"] | emph):
            errs.append(f"_rd_mask_top ${st['mask_top']:02X}, model ${st['shadow_mask'] | emph:02X} (D30)")
        zc = L.ZoneColours(a2n, meta["zones"], fog=fog, ground_ladder=True, day=day)
        nlz = {Lr: {"colpf0": nl[Lr]["COLPF0"]} for Lr in REF_LINES}
        nlz[184] = {"colbk": nl[184]["COLBK"], "colpf2": nl[184]["COLPF2"]}
        want = [zc.band(nlz, Lr) for Lr in REF_LINES]
        if want != st["zone_want"]:
            errs.append(f"zone wanted colours model {want} NES {st['zone_want']}")
        # (4) screenshot (frozen state) vs a host emulation of the kernel on that state (whole 256 px)
        px = None
        if st.get("shot"):
            if lay is None:
                lay = L.Layout(LAYOUT_TRACES)
                rows = L.build_rows(lay, L.BITMAP_BIN.read_bytes())
            px = render_diff(lay, rows, meta, st, g, L.emphasis_rgb(nes_rgb, emph))   # lines 63-177: emphasis (D30)
            if px["bad"]:
                errs.append(f"screenshot differs from the kernel emulation: {px}")
        out.append({"frame": st.get("frame"), "even": not (g["g_2F"] & 0x80), "errors": errs, "px": px,
                    "night": bool(emph), "ladder": nl[184]["COLBK"] in L.GROUND_LADDER})
        bad += bool(errs)
    print(json.dumps({"states": len(states), "bad": bad, "even_states": sum(o["even"] for o in out),
                      "screenshots": sum(1 for o in out if o["px"] is not None),
                      "night_states": sum(o["night"] for o in out), "ladder_states": sum(o["ladder"] for o in out),
                      "mask_checked": sum(1 for s in states if "mask_top" in s),
                      "results": [o for o in out if o["errors"]][:10]}, indent=1))
    return 1 if bad else 0


def sky_model(st, g) -> dict:
    """city.s _rd_sky on the state (tools/nes_skyline_gen.py sky_state): set in VRAM from _sky_cur."""
    import nes_skyline_gen as SG
    sm = json.loads((OUT / "sky_gen.json").read_text(encoding="utf-8"))
    cur = st.get("sky_cur", 0)
    if cur == 0xFF:
        kind, c = None, 0
    elif cur >= sm["set_sky0"]:
        kind, c = "sky", 0
    else:
        kind, c = "mesa", sm["sets"][cur]["c"]
    return SG.sky_state(g["g_hzlo"], g["g_hzhi"], g["g_07"], kind, c, g.get("g_33", 8), bool(st.get("sky_jobs", 0)))


_SKY_ROWS: dict = {}


def sky_rows(cur: int) -> dict:
    """VRAM rows Y -> 512 values of the set uploaded (decoded from the generated records)."""
    import nes_skyline_gen as SG
    if cur not in _SKY_ROWS:
        sm = json.loads((OUT / "sky_gen.json").read_text(encoding="utf-8"))
        _SKY_ROWS[cur] = SG.decode_set(sm, sm["sets"][cur]) if cur != 0xFF else {}
    return _SKY_ROWS[cur]


def render_diff(lay, rows, meta, st, g, nes_rgb) -> dict:
    """What the kernel shows for jk/jh/vp(phase)/palette of the state, vs the Mesen screenshot, lines 63-177.
    Horizon lines and lines 83-88: Y from YTAB (hx) / ly (city.s), rows of the uploaded set (D20)."""
    from PIL import Image
    shot = np.asarray(Image.open(st["shot"]).convert("RGB")).astype(np.int16)
    pal = list(st["pal"])
    pal[9] = pal[6]                                 # BG2 slot 3: the message colour above line 59, the road colour in the band
    zones = meta["zones"]
    phase = (g["g_2B"] >> 4) & 15
    sm = json.loads((OUT / "sky_gen.json").read_text(encoding="utf-8"))
    srows = sky_rows(st.get("sky_cur", 0))
    nes = np.zeros((len(L.BAND), 256), dtype=np.int16)
    for i, Lb in enumerate(L.BAND):
        a0 = st["jh"] if Lb < 83 else st["jk"][(Lb - 83) // 2]
        s = L.scroll_x(a0 - 256 if a0 >= 192 else a0)
        y = L.y_of_line(Lb)
        if i < SKY_LINES:
            y = sm["yt"][st["hx"] + i] if i < 13 else st["ly"][i - 13]
        pi = L.area_palette_index(y, zones)
        slots = [pal[0]] + pal[1 + 3 * pi:4 + 3 * pi]
        yy = y + (L.VAR_OFF if Lb in L.MARKED and L.mark_on(Lb, phase) else 0)
        xs = (s + np.arange(256)) & 511
        if i < SKY_LINES and (y in srows or y == sm["y_blank"]):
            row = srows.get(y, np.zeros(512, np.uint8))
            nes[i] = np.array(slots)[row[xs]]
        else:
            nes[i] = np.array(slots)[rows[yy, xs]]
    band = shot[70 - L.NES_DY:185 - L.NES_DY]
    d = np.any(band != nes_rgb[nes].astype(np.int16), axis=2)
    return {"bad": int(d.sum()), "lines": sorted({L.BAND[i] - L.NES_DY for i in np.nonzero(d.any(axis=1))[0]})[:10]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("gen", "check"))
    ap.add_argument("states", nargs="?", type=Path)
    ap.add_argument("--check-traces", default=",".join(CHECK_TRACES))
    a = ap.parse_args()
    if a.cmd == "gen":
        generate(a.check_traces.split(","))
        return 0
    if not a.states:
        raise SystemExit("check needs a states JSON")
    return check(a.states)


if __name__ == "__main__":
    raise SystemExit(main())
