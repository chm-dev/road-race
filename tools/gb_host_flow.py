#!/usr/bin/env python3
"""Host differential check of the GB/GBC flow / race / map / standings / input modules.

    python -I tools/gb_host_flow.py [--fuzz N] [--no-build]

Compiles tests/host_gb/host_flow.c + the game modules with zig cc and runs binary vectors
(written to build/gb_logic/flow_vectors.bin) through the C harness.  Expected values come from:
  * tools/nes_flow_model.py for the model-exact routines (byte-exact, full flow state);
  * tools/nes_flow_host.py's field_place_model for field_place_tbd;
  * a Python reference of the NES port state machines (race.s/map.s/stctl.s) for the frame-level
    sequences, with the Atari live captures tests/data/atari_flow_s62b.json overriding the fields
    the capture measured (new game, Tour legs, tune, map scroll, rank rows).
Exit 1 on any mismatch.
"""
from __future__ import annotations

import argparse
import json
import random
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import nes_flow_model as fm  # noqa: E402
import nes_flow_host as fh    # noqa: E402
import host_standings as hs   # noqa: E402  (only its independent Picker model is used)

BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "flow_vectors.bin"
EXE = BUILD / "host_flow.exe"
CAPTURE = ROOT / "tests" / "data" / "atari_flow_s62b.json"
ROM = fm.load_image()

# ---- op ids (tests/host_gb/host_flow.c) ------------------------------------------------------
OP = {
    "nop": 0, "dec_adc": 1, "dec_sbc": 2, "bcd_bin": 3, "bin_bcd": 4,
    "timer_tick": 10, "timer_out": 11, "game_over": 12, "set_status_line": 13, "avg_mph": 14,
    "leg_end": 15, "race_end_check": 16, "final_standings": 17, "standings_rank": 18,
    "standings_insert": 19, "standings_select": 20, "leg_miles": 21, "leg_timer": 22,
    "map_select_dest": 23, "status_index": 24, "map_mark": 25, "map_scroll": 26,
    "tune_step": 27, "new_game": 28, "sub8000": 29, "from_city": 30, "city_text": 31,
    "field_place": 32, "et_format": 33, "et_tick": 34, "tod_tick": 35,
    "from_text_update": 36, "flow_init": 37, "stand_reset": 38, "name_commit": 39,
    "input_frame": 50, "input_porta": 51, "input_porta_map": 52, "input_fire": 53,
    "input_gbdk": 54, "map_reset": 60, "map_boot": 61, "map_new_game": 62, "map_select": 63,
    "map_leg_end": 64, "map_frame": 65, "race_new_game": 66, "race_tune": 67,
    "flow_timer_check": 68, "race_end": 69, "race_map_frame": 70, "race_clk_input": 71,
    "race_clk_input_gb": 72, "race_clk_start": 73, "drive_timer_tick": 74,
    "attract_boot": 80, "attract_frame": 81, "pause_frame": 82, "stand_open_final": 90,
    "stand_map_input": 91, "stand_screen_frame": 92, "stand_prompt_drawn": 93, "flow_boot": 94,
}

# ---- serialized state (same order as tests/host_gb/host_flow.c) ------------------------------
FIELDS = [
    ("zp", 256), ("msg", 1), ("stand_flag", 1), ("block", 12), ("et_text", 6), ("mph", 3),
    ("from_text", 13), ("to_text", 13), ("status_line", 32), ("maptext", 77), ("route", 1),
    ("t7564", 1), ("records", 1000), ("visited", 4), ("status_idx", 1), ("place", 1),
    ("final_action", 1), ("screen", 1), ("newgame", 1), ("map_req", 1), ("tx_dirty", 1),
    ("leg_req", 1), ("reset_req", 1), ("prerace", 1), ("clk_rep", 1), ("dfrom", 1), ("dto", 1),
    ("map_pend", 1), ("map_pick", 1), ("map_c9", 1), ("demo", 1), ("demo_prev", 1),
    ("demo_hour", 1), ("demo_pad", 1), ("pause_active", 1), ("pause_sel", 1), ("pause_tick", 1),
    ("st_name", 21), ("st_cur", 1), ("st_ch", 1), ("st_touch", 1), ("st_phase", 1),
    ("st_view", 1), ("st_dirty", 1), ("st_lock", 1), ("st_arm", 1), ("pad", 1), ("pad_prev", 1),
]
STATE_SIZE = sum(n for _, n in FIELDS)


class St:
    __slots__ = [n for n, _ in FIELDS]

    def __init__(self):
        for name, size in FIELDS:
            setattr(self, name, 0 if size == 1 else bytearray(size))

    def clone(self):
        o = St.__new__(St)
        for name, size in FIELDS:
            v = getattr(self, name)
            setattr(o, name, v if size == 1 else bytearray(v))
        return o

    def pack(self) -> bytes:
        out = []
        for name, size in FIELDS:
            v = getattr(self, name)
            out.append(bytes([v]) if size == 1 else bytes(v))
        return b"".join(out)

    @classmethod
    def unpack(cls, b: bytes) -> "St":
        o = cls()
        off = 0
        for name, size in FIELDS:
            if size == 1:
                setattr(o, name, b[off])
            else:
                setattr(o, name, bytearray(b[off:off + size]))
            off += size
        return o


# ---- model <-> state ------------------------------------------------------------------------
STATUS_RAW = []
for _i in range(14):
    if _i == 7:
        STATUS_RAW.append(bytes(32))
    else:
        ptr = ROM[fm.TAB_92AD + _i] | (ROM[fm.TAB_92BB + _i] << 8)
        STATUS_RAW.append(ROM[ptr:ptr + 32])
DEFAULT_RECORDS = b"".join(ROM[(0x7B + r) * 0x100:(0x7B + r) * 0x100 + 250] for r in range(1, 5))
CHARS = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:/!?=md"


def new_state(records=True) -> St:
    st = St()
    if records:
        st.records[:] = DEFAULT_RECORDS
    st.zp[0xB2] = 0x88
    st.zp[0xCC] = 0x0E
    st.route = 1
    return st


def seed_map(ram: bytearray, visited: bytes) -> None:
    """Initialise the Atari map-mark bitmap from the visited bitmask (model side only)."""
    mark = ROM[fm.TAB_1086:fm.TAB_1086 + 3]
    unmark = ROM[fm.TAB_1089:fm.TAB_1089 + 3]
    for c in range(25):
        addr = fm.city_mark_addr(ROM, c)
        pat = mark if (visited[c >> 3] >> (c & 7)) & 1 else unmark
        for x in range(3):
            ram[addr + 32 * x] = pat[x]


def machine(st: St) -> fm.Machine:
    ram = bytearray(0x10000)
    ram[0:256] = st.zp
    ram[0x070D] = st.msg
    ram[0x077E] = st.stand_flag
    ram[0x0786B:0x07877] = st.block
    ram[0x0905:0x090B] = st.et_text
    ram[0x0913:0x0916] = st.mph
    ram[0x0938:0x0945] = st.from_text
    ram[0x0950:0x095D] = st.to_text
    ram[0x0980:0x09A0] = st.status_line
    ram[0x09A4:0x09F1] = st.maptext
    ram[0x7519] = st.route
    ram[0x7564] = st.t7564
    for r in range(4):
        page = (0x7B + r + 1) << 8
        ram[page:page + 250] = st.records[r * 250:(r + 1) * 250]
    seed_map(ram, bytes(st.visited))
    return fm.Machine(ram, ROM)


def sync_from_model(st: St, m: fm.Machine) -> None:
    ram = m.ram
    st.zp[:] = ram[:256]
    st.msg = ram[0x070D]
    st.stand_flag = ram[0x077E]
    st.block[:] = ram[0x0786B:0x07877]
    st.et_text[:] = ram[0x0905:0x090B]
    st.mph[:] = ram[0x0913:0x0916]
    st.from_text[:] = ram[0x0938:0x0945]
    st.to_text[:] = ram[0x0950:0x095D]
    st.status_line[:] = ram[0x0980:0x09A0]
    st.maptext[:] = ram[0x09A4:0x09F1]
    st.route = ram[0x7519]
    st.t7564 = ram[0x7564]
    for r in range(4):
        page = (0x7B + r + 1) << 8
        st.records[r * 250:(r + 1) * 250] = ram[page:page + 250]
    vis = bytearray(4)
    for c in range(25):
        if ram[fm.city_mark_addr(ROM, c) + 64] & 0x0C == 0x08:
            vis[c >> 3] |= 1 << (c & 7)
    st.visited[:] = vis


# ---- Python reference of the C/NES helpers --------------------------------------------------
def dec_adc(a, b, c):
    return fm.dec_adc(a, b, c)


def glyph_to_internal(g: int) -> int:
    ch = CHARS[g]
    return ord(ch) if "a" <= ch <= "z" else ord(ch) - 0x20


def porta_drv(pad: int) -> int:
    if pad & 0x20:
        return 0xFF
    p = 0xFF
    if pad & 0x08:
        p &= ~0x01
    if pad & 0x02:
        p &= ~0x04
    if pad & 0x01:
        p &= ~0x08
    if pad & 0x40:
        p |= 0x01
        p &= ~0x02
    return p & 0xFF


def porta_map(pad: int) -> int:
    p = 0xFF
    if pad & 0x08:
        p &= ~0x01
    if pad & 0x02:
        p &= ~0x04
    if pad & 0x01:
        p &= ~0x08
    if pad & 0x40:
        p |= 0x01
        p &= ~0x02
    if pad & 0x04:
        p |= 0x01
        p &= ~0x02
    return p & 0xFF


def et_format(st: St) -> None:
    tab = ROM[0x9904:0x9914]
    z = st.zp
    st.et_text[0] = tab[z[0x71] & 0x0F]
    st.et_text[1] = tab[z[0x72] >> 4]
    st.et_text[2] = tab[z[0x72] & 0x0F]
    st.et_text[3] = 0x9A
    st.et_text[4] = tab[z[0x73] >> 4]
    st.et_text[5] = tab[z[0x73] & 0x0F]


def et_tick(st: St) -> None:
    z = st.zp
    a, c = dec_adc(z[0x73], 1, 0)
    if a >= 0x60:
        z[0x73] = 0
        c = 1
    else:
        z[0x73] = a
        c = 0
    z[0x72], c2 = dec_adc(z[0x72], 0, c)
    z[0x71], _ = dec_adc(z[0x71], 0, c2)


def tod_tick(st: St) -> None:
    z = st.zp
    z[0x18] = (z[0x18] - 1) & 0xFF
    if z[0x18] & 0x80:
        z[0x18] = 3
        if z[0x74] == 0:
            z[0x74] = 0xFF
            if (z[0x75] & 0x3F) == 0:
                z[0x75] = 0x3F
            else:
                if (z[0x75] & 0x3F) == 0x24:
                    z[0x75] = (z[0x75] - 0x0C) & 0xFF
                z[0x75] = (z[0x75] - 1) & 0xFF
        else:
            z[0x74] = (z[0x74] - 1) & 0xFF
    z[0x79] = (z[0x75] >> 2) & 0x0F


def status_line_of(idx: int) -> bytes:
    return STATUS_RAW[idx] if idx < 14 else STATUS_RAW[0]


# ==== model-exact op reference (returns result bytes, mutates st) ============================
def ref_op(st: St, name: str, a0=0, a1=0, a2=0) -> bytes:
    res = bytearray(16)
    m = None

    def sync(machine_):
        sync_from_model(st, machine_)

    if name == "nop":
        pass
    elif name == "dec_adc":
        r, c = dec_adc(a0, a1, a2)
        res[0], res[1] = r, c
    elif name == "dec_sbc":
        r, c = fm.dec_sbc(a0, a1, a2)
        res[0], res[1] = r, c
    elif name == "bcd_bin":
        res[0] = fm.bcd(a0)
    elif name == "bin_bcd":
        res[0] = fm.bcd_byte(a0)
    elif name == "timer_tick":
        m = machine(st)
        fm.timer_tick(m)
        sync(m)
    elif name == "timer_out":
        m = machine(st)
        fm.timer_out(m)
        sync(m)
        st.status_idx = 5
    elif name == "game_over":
        m = machine(st)
        fm.game_over_status(m)
        sync(m)
        st.status_idx = 6
    elif name == "set_status_line":
        m = machine(st)
        res[0] = fm.set_status_line(m, a0)
        sync(m)
    elif name == "avg_mph":
        m = machine(st)
        r = fm.avg_mph(m)
        sync(m)
        res[0] = 0 if r is None else 1
    elif name == "leg_end":
        m = machine(st)
        hooks = a0
        r = fm.leg_end(m, mark_hook=fm.map_mark_leg if hooks & 1 else None,
                       city_hook=fm.sub_8000_state if hooks & 2 else None)
        sync(m)
        res[0] = (1 if r["marked"] else 0) | (2 if r["player"] else 0) | (4 if r["avg"] is not None else 0)
    elif name == "race_end_check":
        m = machine(st)
        r = fm.race_end_check(m)
        sync(m)
        if r["game_over"]:
            st.status_idx = 6
        res[0] = 1 if r["game_over"] else 0
    elif name == "final_standings":
        m = machine(st)
        r = fm.final_standings_check(m)
        sync(m)
        act = {"none": 0, "wait": 1, "completed": 2, "disqualified": 3}[r["action"]]
        st.final_action = act
        res[0] = act
    elif name == "standings_rank":
        m = machine(st)
        res[0] = fm.standings_rank(m, a0)
    elif name == "standings_insert":
        m = machine(st)
        fm.standings_insert(m, a0, a1)
        sync(m)
    elif name == "standings_select":
        m = machine(st)
        fm.standings_select_route(m, a0)
        sync(m)
    elif name == "leg_miles":
        hi, lo = fm.leg_miles_for(ROM, a0)
        res[0], res[1] = hi, lo
    elif name == "leg_timer":
        mi, hh = fm.leg_timer_load(ROM, a0, a1, a2)
        res[0], res[1] = mi, hh
    elif name == "map_select_dest":
        m = machine(st)
        res[0] = 1 if fm.map_select_dest(m, a0) else 0
        sync(m)
    elif name == "status_index":
        m = machine(st)
        res[0] = fm.status_index(m)
    elif name == "map_mark":
        m = machine(st)
        fm.map_mark_leg(m, a0)
        sync(m)
    elif name == "map_scroll":
        m = machine(st)
        fm.map_scroll(m)
        sync(m)
    elif name == "tune_step":
        m = machine(st)
        res[0] = 1 if fm.tune_step(m) else 0
        sync(m)
    elif name == "new_game":
        m = machine(st)
        fm.new_game(m, a0)
        sync(m)
        st.status_idx = 1
    elif name == "sub8000":
        m = machine(st)
        fm.sub_8000_state(m)
        sync(m)
    elif name == "from_city":
        m = machine(st)
        res[0] = fm.from_city(m)
    elif name == "city_text":
        res[:13] = fm.city_text(machine(st), a0)
    elif name == "field_place":
        m = machine(st)
        res[0] = fh.field_place_model(m)
        sync(m)
    elif name == "et_format":
        et_format(st)
    elif name == "et_tick":
        et_tick(st)
    elif name == "tod_tick":
        tod_tick(st)
    elif name == "from_text_update":
        m = machine(st)
        st.from_text[:] = fm.city_text(m, fm.from_city(m))
    elif name == "flow_init":
        st.records[:] = DEFAULT_RECORDS
        st.msg = 0
        st.stand_flag = 0
        st.block[:] = bytes(12)
        st.et_text[:] = bytes(6)
        st.mph[:] = bytes(3)
        st.from_text[:] = bytes(13)
        st.to_text[:] = bytes(13)
        st.status_line[:] = bytes(32)
        st.maptext[:] = bytes(77)
        st.route = 1
        st.t7564 = 0
        st.visited[:] = bytes(4)
        st.status_idx = 0
        st.place = 0
        st.final_action = 0
    elif name == "stand_reset":
        st.records[:] = DEFAULT_RECORDS
    elif name == "name_commit":
        # same result as the Atari name_save sub_79DF with the 21 glyph cells as the name-entry buffer
        m = machine(st)
        src = 0x0510
        buf = bytearray(23)
        for i in range(17):
            buf[i] = glyph_to_internal(st.st_name[i])
        buf[17] = 0
        for i, cell in enumerate((17, 18, 19, 20)):
            g = st.st_name[cell]
            buf[18 + i * 0] = 0
        # picker cells 17,18 = month digits; 19,20 = day digits (Atari buffer 18,19 / 21,22)
        for i in range(4):
            g = st.st_name[17 + i]
            d = (g - 27) if 27 <= g <= 36 else 0
            pos = (18, 19, 21, 22)[i]
            buf[pos] = 0x10 + d
        m.ram[src:src + 23] = buf
        m.ram[0x9B] = (src - 1) & 0xFF
        m.ram[0x9C] = (src - 1) >> 8
        dest = ((0x7B + st.route) << 8) + 25 * a1
        m.ram[0x9D] = dest & 0xFF
        m.ram[0x9E] = dest >> 8
        fm.name_save(m)
        for r in range(4):
            page = (0x7B + r + 1) << 8
            st.records[r * 250:(r + 1) * 250] = m.ram[page:page + 250]
    else:
        raise ValueError(name)
    return bytes(res)


# ==== NES state-machine reference (mirrors race.c/map.c/standings.c) ==========================
def nes_map_select(st: St, porta: int) -> int:
    m = machine(st)
    old_ad, old_to = st.zp[0xAD], st.zp[0x3D]
    ok = fm.map_select_dest(m, porta)
    sync_from_model(st, m)
    if not ok:
        return 0
    st.map_pick = 1
    if st.zp[0xAD] != old_ad:
        st.msg = 0x5D
        st.zp[0x03] = 2
    if st.zp[0x3D] != old_to:
        st.tx_dirty = 1
    idx = fm.status_index(m)
    if idx != st.status_idx:
        st.status_idx = idx
        st.tx_dirty = 1
    st.status_line[:] = status_line_of(idx)
    return 1


def nes_race_end(st: St) -> None:
    m = machine(st)
    old = st.status_idx
    r = fm.race_end_check(m)
    sync_from_model(st, m)
    over = r["game_over"]
    if over:
        st.status_idx = 6
    if st.status_idx != old:
        st.tx_dirty = 1
    frm = fm.from_city(m)
    if over:
        to = st.zp[0x3C] if ((st.zp[0x35] << 1) & 0xFF) else 0x1A
    else:
        to = st.zp[0x3D]
    if frm != st.dfrom or to != st.dto:
        st.tx_dirty = 1
    st.dfrom, st.dto = frm, to
    st.from_text[:] = fm.city_text(m, frm)


def nes_map_boot(st: St) -> None:
    nes_map_select(st, 0x07)
    nes_race_end(st)


def nes_map_leg_end(st: St) -> None:
    m = machine(st)
    r = fm.leg_end(m, mark_hook=fm.map_mark_leg, city_hook=fm.sub_8000_state)
    rank = fh.field_place_model(m) if r["player"] else None
    sync_from_model(st, m)
    if r["player"]:
        st.place = rank
    st.map_pend = 1
    st.map_req = 1
    st.map_pick = 0
    st.map_c9 = 0
    st.msg = 0x5D
    nes_map_boot(st)


def nes_race_new_game(st: St, route: int) -> None:
    st.zp[0x14] = 0
    st.place = 0
    st.map_pick = 0
    st.newgame = 0
    st.screen = 0
    st.zp[0xAE] = 0
    m = machine(st)
    fm.new_game(m, route)
    sync_from_model(st, m)
    st.status_idx = 1
    st.prerace = 1
    st.clk_rep = 0
    st.tx_dirty = 1
    st.map_req = 1
    st.map_pend = 1
    st.leg_req = 0
    st.dfrom, st.dto = st.zp[0x3C], st.zp[0x3D]
    st.from_text[:] = fm.city_text(m, fm.from_city(m))


def nes_map_new_game(st: St) -> None:
    nes_race_new_game(st, st.route)
    nes_map_boot(st)


def nes_race_clk_input(st: St, pad: int, prev: int) -> None:
    if not st.prerace:
        return
    if not (pad & 0x20):
        st.clk_rep = 0
        return
    st.clk_rep = (st.clk_rep - 1) & 0xFF
    if st.clk_rep & 0x80:
        st.clk_rep = 48
        st.zp[0x79] = (st.zp[0x79] - 1) & 0x0F
        st.status_idx = 3
        st.status_line[:] = status_line_of(3)
        st.tx_dirty = 1


def nes_race_clk_input_gb(st: St, pad: int, prev: int) -> None:
    if not st.prerace:
        return
    d = pad & 0x03
    if not (pad & 0x20) or d == 0 or d == 0x03:
        st.clk_rep = 0
        return
    st.clk_rep = (st.clk_rep - 1) & 0xFF
    if st.clk_rep & 0x80:
        st.clk_rep = 48
        if d & 0x01:
            st.zp[0x79] = (st.zp[0x79] - 1) & 0x0F
        else:
            st.zp[0x79] = (st.zp[0x79] + 1) & 0x0F
        st.status_idx = 3
        st.status_line[:] = status_line_of(3)
        st.tx_dirty = 1


def nes_race_clk_start(st: St) -> None:
    if not st.prerace:
        return
    st.prerace = 0
    st.zp[0x71] = st.zp[0x72] = st.zp[0x73] = 0
    st.zp[0x74] = 0xFF
    st.zp[0x75] = (st.zp[0x79] << 2) & 0xFF


def nes_race_tune(st: St) -> int:
    if st.zp[0x5D] == 0:
        return 0
    m = machine(st)
    over = fm.tune_step(m)
    sync_from_model(st, m)
    if not over:
        return 0
    nes_map_leg_end(st)
    return 1


def nes_flow_timer_check(st: St) -> int:
    if st.demo == 0:
        if (st.zp[0x5C] & 0x80) and st.zp[0x5D] == 0:
            if fm.et_cap_reached(machine(st)):
                m = machine(st)
                fm.timer_out(m)
                sync_from_model(st, m)
                st.status_idx = 5
                return 1
            if (st.zp[0x02] & 0x1F) == 0:
                et_tick(st)
        if (st.zp[0x37] | st.zp[0x38]) == 0:
            m = machine(st)
            fm.timer_out(m)
            sync_from_model(st, m)
            st.status_idx = 5
            return 1
    tod_tick(st)
    if nes_race_tune(st):
        return 2
    return 0


def nes_drive_timer_tick(st: St) -> int:
    if st.map_pend or st.zp[0x5D]:
        return 0
    if not (st.zp[0x5C] & 0x80):
        return 0
    if st.zp[0x37] == 0 and st.zp[0x38] == 0:
        return 0
    if st.zp[0x02] & 0x1F:
        return 0
    m = machine(st)
    fm.timer_tick(m)
    sync_from_model(st, m)
    return 1


def nes_map_scroll(st: St) -> None:
    if st.zp[0x02] & 7:
        return
    v = (st.msg + 2) & 0xFF
    st.msg = 0x5D if v >= 0xD4 else v


def nes_race_map_frame(st: St) -> int:
    nes_map_scroll(st)
    if st.screen:
        return 0
    if st.zp[0x5C] & 0x80:
        return 0
    if st.msg < 0x7A:
        return 0
    et_format(st)
    m = machine(st)
    r = fm.final_standings_check(m)
    sync_from_model(st, m)
    act = {"none": 0, "wait": 1, "completed": 2, "disqualified": 3}[r["action"]]
    st.final_action = act
    if act in (2, 3):
        st.screen = 1
        return 1
    return 0


def nes_map_reset(st: St) -> None:
    st.route = 1
    st.map_pend = 1
    st.map_pick = 0
    st.map_c9 = 0
    st.zp[0xAD] = 0


def stand_redraw(st: St) -> None:
    st.map_req = 1
    st.st_lock = 1
    st.st_dirty = 1


def commit_name(st: St) -> None:
    m = machine(st)
    src = 0x0510
    buf = bytearray(23)
    for i in range(17):
        buf[i] = glyph_to_internal(st.st_name[i])
    for i, pos in enumerate((18, 19, 21, 22)):
        g = st.st_name[17 + i]
        d = (g - 27) if 27 <= g <= 36 else 0
        buf[pos] = 0x10 + d
    m.ram[src:src + 23] = buf
    m.ram[0x9B] = (src - 1) & 0xFF
    m.ram[0x9C] = (src - 1) >> 8
    dest = ((0x7B + st.route) << 8) + 25 * st.zp[0xAE]
    m.ram[0x9D] = dest & 0xFF
    m.ram[0x9E] = dest >> 8
    fm.name_save(m)
    for r in range(4):
        page = (0x7B + r + 1) << 8
        st.records[r * 250:(r + 1) * 250] = m.ram[page:page + 250]


def nes_stand_open_final(st: St) -> None:
    st.st_name[:] = bytes(21)
    st.st_cur = 0
    st.st_ch = 0
    st.st_touch = 0
    st.st_name[17] = st.st_name[18] = 44
    st.st_name[19] = st.st_name[20] = 45
    st.st_phase = 0 if st.zp[0xAE] < 10 else 3
    if st.final_action == 2 and st.zp[0xAE] < 10:
        m = machine(st)
        fm.standings_insert(m, st.route, st.zp[0xAE])
        sync_from_model(st, m)
    stand_redraw(st)


def nes_stand_map_input(st: St, pad: int, prev: int) -> int:
    if st.st_lock:
        if pad:
            return 1
        st.st_lock = 0
        return 1
    if (prev & 0x10) and not (pad & 0x10) and st.st_arm and (st.zp[0x5C] & 0x80):
        st.st_view = st.route
        st.screen = 2
        stand_redraw(st)
        return 1
    if not (pad & 0x10):
        st.st_arm = 1
    return 0


def stand_goto(st: St, cell: int) -> None:
    st.st_cur = cell
    st.st_ch = 0 if cell < 17 else 27
    st.st_touch = 0
    st.st_dirty = 1
    if cell >= 21:
        st.st_phase = 1
        commit_name(st)


def stand_entry(st: St, newp: int) -> None:
    if newp & (0x80 | 0x40 | 0x10):
        st.zp[0x03] = 2
    cur = st.st_cur
    if newp & 0x80:
        st.st_name[cur] = st.st_ch
        stand_goto(st, cur + 1)
    elif newp & 0x40:
        if cur:
            st.st_name[cur] = 0
            st.st_name[cur - 1] = 0
            stand_goto(st, cur - 1)
    elif newp & 0x10:
        if st.st_touch:
            st.st_name[cur] = st.st_ch
        stand_goto(st, 17 if cur < 17 else 21)
    elif newp & 0x08:
        x = (st.st_ch + 1) & 0xFF
        if cur < 17:
            if x >= 39:
                x = 0
        elif x >= 37:
            x = 27
        st.st_ch = x
        st.st_touch = 1
        st.st_dirty = 1
    elif newp & 0x04:
        x = (st.st_ch - 1) & 0xFF
        if cur < 17:
            if x >= 39:
                x = 38
        elif x < 27:
            x = 36
        st.st_ch = x
        st.st_touch = 1
        st.st_dirty = 1


def nes_stand_screen_frame(st: St, pad: int, prev: int) -> None:
    if st.st_lock:
        if pad == 0:
            st.st_lock = 0
        return
    newp = (pad & ~prev) & 0xFF
    if st.screen == 2:
        if newp & 0x08:
            st.route = st.st_view
            st.newgame = 1
            st.st_lock = 1
            return
        if newp & (0x04 | 0x10):
            st.st_view = 1 if st.st_view >= 4 else st.st_view + 1
            stand_redraw(st)
            return
        if newp & 0x40:
            st.screen = 0
            stand_redraw(st)
        return
    if st.screen != 1:
        return
    if st.st_phase == 0:
        stand_entry(st, newp)
    elif st.st_phase == 3:
        if pad == 0:
            st.st_phase = 4
    elif st.st_phase == 4:
        if newp & 0x10:
            st.reset_req = 1


def nes_attract_boot(st: St) -> None:
    st.demo = 2
    st.demo_prev = 0xFF
    st.demo_hour = st.zp[0x79]
    st.demo_pad = 0xFF
    st.map_pend = 0
    st.map_req = 0


def nes_attract_frame(st: St, pad: int) -> int:
    if st.demo == 0:
        return pad
    if st.demo == 2:
        st.demo = 1
        st.leg_req = 1
    if ((~st.demo_prev) & pad) & 0xF0:
        st.demo = 0
        st.leg_req = 0
        st.zp[0x79] = st.demo_hour
        st.newgame = 1
        st.map_pend = 1
        st.map_req = 1
        st.st_lock = 1
        st.demo_prev = pad
        st.demo_pad = pad
        return pad
    st.demo_prev = pad
    z = st.zp
    z[0x15] = z[0x17] = z[0x19] = z[0x1B] = 0
    z[0x37] = z[0x38] = z[0x39] = z[0x3A] = 0
    z[0x6C] = 0
    z[0x27] = 0
    z[0x29] = 0
    z[0x76] = 50
    z[0x23] = 0x2A
    cap = (0x0F, 0x1F, 0x3F)
    syn = 0
    gear = z[0x1F]
    up = False
    if gear != 0 and z[0x5F] < cap[gear - 1]:
        z[0x1F] = gear - 1
    elif gear < 3 and z[0x5F] >= cap[gear] and z[0x12] == 0:
        syn = 0x08
        up = True
    if not up and z[0x5F] < 71:
        syn = 0x80
    st.demo_pad = syn
    return syn


def nes_pause_frame(st: St, pad: int, prev: int) -> int:
    st.pause_tick = (st.pause_tick + 1) & 0xFF
    newp = (pad & ~prev) & 0xFF
    if not st.pause_active:
        if pad & 0x20:
            return 0
        if not (newp & 0x10):
            return 0
        if st.map_pend or st.zp[0x5D]:
            return 0
        st.pause_sel = 0
        st.pause_active = 1
        return 0x01
    if newp & (0x08 | 0x02):
        st.pause_sel = 0
    if newp & (0x04 | 0x01):
        st.pause_sel = 1
    if newp & 0x20:
        st.pause_sel ^= 1
    if newp & 0x40:
        st.pause_active = 0
        return 0
    if newp & (0x10 | 0x80):
        if st.pause_sel == 0:
            st.pause_active = 0
            return 0
        st.reset_req = 1
        st.pause_active = 0
        return 0x02
    return 0x01


def nes_map_frame(st: St, pad: int, prev: int) -> int:
    sel = pad & 0x20
    if st.newgame:
        nes_map_new_game(st)
        return 0
    if st.screen:
        nes_stand_screen_frame(st, pad, prev)
        return 0
    nes_race_map_frame(st)
    if st.screen:
        nes_stand_open_final(st)
        return 0
    if nes_stand_map_input(st, pad, prev):
        return 0
    nes_race_clk_input_gb(st, pad, prev)
    if not (sel and st.prerace):
        if (st.zp[0x5C] & 0x80) and (pad & 0x80) and not (prev & 0x80) and st.map_pick:
            st.map_pend = 0
            nes_race_clk_start(st)
            st.place = 11
            st.leg_req = 1
            return 1
    if st.screen or st.st_lock:
        return 0
    if sel and st.prerace:
        return 0
    c = (st.map_c9 - 1) & 0xFF
    if not (c & 0x80):
        st.map_c9 = c
        return 0
    st.map_c9 = 7
    nes_map_select(st, porta_map(pad))
    nes_race_end(st)
    return 0


def nes_state_op(st: St, name: str, a0=0, a1=0, a2=0) -> bytes:
    res = bytearray(16)
    if name == "input_frame":
        st.pad_prev = st.pad
        st.pad = a0
    elif name == "input_porta":
        res[0] = porta_drv(a0)
    elif name == "input_porta_map":
        res[0] = porta_map(a0)
    elif name == "input_fire":
        res[0] = 1 if a0 & 0x80 else 0
    elif name == "input_gbdk":
        pad = 0
        for kb, pb in ((0x10, 0x80), (0x20, 0x40), (0x40, 0x20), (0x80, 0x10),
                       (0x04, 0x08), (0x08, 0x04), (0x02, 0x02), (0x01, 0x01)):
            if a0 & kb:
                pad |= pb
        res[0] = pad
    elif name == "map_reset":
        nes_map_reset(st)
    elif name == "map_boot":
        nes_map_boot(st)
    elif name == "map_new_game":
        nes_map_new_game(st)
    elif name == "map_select":
        res[0] = nes_map_select(st, a0)
    elif name == "map_leg_end":
        nes_map_leg_end(st)
    elif name == "map_frame":
        res[0] = nes_map_frame(st, a0, a1)
    elif name == "race_new_game":
        nes_race_new_game(st, a0)
    elif name == "race_tune":
        res[0] = nes_race_tune(st)
    elif name == "flow_timer_check":
        res[0] = nes_flow_timer_check(st)
    elif name == "race_end":
        nes_race_end(st)
    elif name == "race_map_frame":
        res[0] = nes_race_map_frame(st)
    elif name == "race_clk_input":
        nes_race_clk_input(st, a0, a1)
    elif name == "race_clk_input_gb":
        nes_race_clk_input_gb(st, a0, a1)
    elif name == "race_clk_start":
        nes_race_clk_start(st)
    elif name == "drive_timer_tick":
        res[0] = nes_drive_timer_tick(st)
    elif name == "attract_boot":
        nes_attract_boot(st)
    elif name == "attract_frame":
        res[0] = nes_attract_frame(st, a0)
    elif name == "pause_frame":
        res[0] = nes_pause_frame(st, a0, a1)
    elif name == "stand_open_final":
        nes_stand_open_final(st)
    elif name == "stand_map_input":
        res[0] = nes_stand_map_input(st, a0, a1)
    elif name == "stand_screen_frame":
        nes_stand_screen_frame(st, a0, a1)
    elif name == "stand_prompt_drawn":
        if st.screen == 1 and st.st_phase in (1, 2):
            st.st_phase += 1
    elif name == "flow_boot":
        # C: gb_flow_init, input_init, race_state_init, map_state_init, stand_state_init,
        #    map_reset, map_new_game, attract_boot.  Standings records defaults; flow fields reset.
        ref_op(st, "flow_init")
        st.pad = 0
        st.pad_prev = 0
        for f in ("clk_rep", "tx_dirty", "map_req", "leg_req", "newgame", "screen", "reset_req",
                  "prerace", "dfrom", "dto"):
            setattr(st, f, 0)
        st.map_pend = 0
        st.map_pick = 0
        st.map_c9 = 0
        st.demo = 0
        st.demo_prev = 0
        st.demo_hour = 0
        st.demo_pad = 0
        st.pause_active = 0
        st.pause_sel = 0
        st.pause_tick = 0
        st.st_name[:] = bytes(21)
        st.st_cur = st.st_ch = st.st_touch = st.st_phase = st.st_view = 0
        st.st_dirty = st.st_lock = st.st_arm = 0
        nes_map_reset(st)
        nes_map_new_game(st)
        nes_attract_boot(st)
    else:
        raise ValueError(name)
    return bytes(res)


# ---- vector generation helpers --------------------------------------------------------------
class Vectors:
    def __init__(self):
        self.records: list[bytes] = []
        self.groups: dict[str, int] = {}
        self.steps_total = 0

    def add_sequence(self, group: str, init: St, ops: list[tuple]) -> St:
        """ops = [(op_name, (a0,a1,a2)) or (op_name, args, overrides)...]
        Each op's expected state is the Python reference result; optional overrides:
        tuple form (opname, args, state_override_dict, res_override_bytes).  Sequences longer
        than 255 steps are split into several records (the file's nsteps is one byte)."""
        body = []
        cur = init.clone()
        rec_init = init.clone()
        done = 0
        for item in ops:
            opname = item[0]
            args = item[1] if len(item) > 1 else ()
            sover = item[2] if len(item) > 2 else None
            rover = item[3] if len(item) > 3 else None
            a = tuple(args) + (0, 0, 0)
            opid = OP[opname]
            ref = cur.clone()
            if opid < 50 or opname in ("input_frame", "input_porta", "input_porta_map",
                                       "input_fire", "input_gbdk"):
                res = ref_op(ref, opname, a[0], a[1], a[2]) if opid < 50 else b""
                if opid >= 50:
                    res = nes_state_op(ref, opname, a[0], a[1], a[2])
            else:
                res = nes_state_op(ref, opname, a[0], a[1], a[2])
            exp = ref.clone()
            if sover:
                sover(exp)
            rb = bytearray(16)
            if rover is not None:
                rb[:len(rover)] = rover
            else:
                rb[:len(res)] = res
            body.append(bytes([opid, a[0] & 0xFF, a[1] & 0xFF, a[2] & 0xFF]) + bytes(rb) + exp.pack())
            cur = ref
            done += 1
            if len(body) == 255:
                self.records.append(bytes([255]) + rec_init.pack() + b"".join(body))
                rec_init = cur.clone()
                body = []
        if body:
            self.records.append(bytes([len(body)]) + rec_init.pack() + b"".join(body))
        self.groups[group] = self.groups.get(group, 0) + done
        self.steps_total += done
        return cur

    def write(self, path: Path) -> None:
        with open(path, "wb") as f:
            f.write(b"GBF1" + struct.pack("<I", len(self.records)))
            for rec in self.records:
                f.write(rec)


# ---- state generators -----------------------------------------------------------------------
def random_model_state(rng: random.Random, rom: bytes) -> St:
    st = new_state()
    z = st.zp
    for k in (0x6E, 0x6F, 0x70, 0x71, 0x72, 0xF3, 0xF4, 0xA2, 0xA3):
        z[k] = fm.bcd_byte(rng.randrange(100))
    z[0x71] = fm.bcd_byte(rng.randrange(10))
    z[0x72] = fm.bcd_byte(rng.randrange(100))
    z[0x73] = fm.bcd_byte(rng.randrange(60))
    z[0x37] = fm.bcd_byte(rng.randrange(60))
    z[0x38] = fm.bcd_byte(rng.randrange(100))
    z[0x3C] = rng.randrange(0, 27)
    z[0x3D] = rng.randrange(0, 27)
    z[0x36] = rng.randrange(0, 0x60)
    z[0x35] = rng.choice([0x00, 0x04, 0x80])
    z[0x5C] = rng.choice([0x00, 0xFF])
    z[0x3E] = rng.choice([0x40, 0xA0])
    z[0x79] = rng.randrange(16)
    z[0x75] = rng.randrange(0x40)
    z[0x18] = rng.randrange(4)
    z[0x74] = rng.randrange(256)
    z[0x14] = rng.randrange(256)
    z[0x5D] = rng.choice([0, 0, 1, 0x21, 0x5F])
    z[0x02] = rng.randrange(256)
    z[0x03] = rng.randrange(256)
    z[0x0A] = rng.randrange(256)
    z[0x20] = rng.randrange(256)
    z[0x42] = rng.randrange(256)
    z[0x9E] = z[0xA8] = z[0xAA] = rng.randrange(256)
    z[0xAE] = rng.randrange(11)
    z[0xAF] = rng.randrange(256)
    st.msg = rng.randrange(256)
    st.stand_flag = rng.randrange(256)
    st.block[:] = bytes(rng.randrange(256) for _ in range(12))
    st.et_text[:] = bytes(rng.randrange(256) for _ in range(6))
    st.mph[:] = bytes(rng.randrange(256) for _ in range(3))
    st.from_text[:] = bytes(rng.randrange(256) for _ in range(13))
    st.to_text[:] = bytes(rng.randrange(256) for _ in range(13))
    st.status_line[:] = fm.status_text(fm.Machine(bytes(0xC000), rom), rng.choice([0, 1, 5, 6, 8]))
    st.maptext[:] = bytes(rng.randrange(256) for _ in range(77))
    st.route = rng.randrange(1, 5)
    st.t7564 = rng.randrange(256)
    # some records are random (standings rank/insert, field_place), keep defaults otherwise
    if rng.random() < 0.5:
        for r in range(4):
            for i in range(10):
                a = (r * 250) + i * 25
                for j in (19, 20, 21, 22, 23, 24):
                    st.records[a + j] = fm.bcd_byte(rng.randrange(100))
    st.status_idx = rng.randrange(14)
    st.place = rng.randrange(12)
    st.final_action = rng.randrange(4)
    if rng.random() < 0.5:
        for c in range(25):
            if rng.random() < 0.5:
                st.visited[c >> 3] |= 1 << (c & 7)
    return st


def random_display_state(rng: random.Random) -> St:
    st = new_state()
    for i in range(256):
        st.zp[i] = rng.randrange(256)
    st.zp[0xB2] = 0x88
    st.zp[0xCC] = 0x0E
    for f in ("msg", "stand_flag", "route", "t7564", "screen", "newgame", "map_req", "tx_dirty",
              "leg_req", "reset_req", "prerace", "clk_rep", "dfrom", "dto", "map_c9", "demo",
              "demo_prev", "demo_hour", "demo_pad", "pause_active", "pause_sel", "pause_tick",
              "st_cur", "st_ch", "st_touch", "st_phase", "st_view", "st_dirty", "st_lock",
              "st_arm", "pad", "pad_prev"):
        setattr(st, f, rng.randrange(256))
    st.map_pend = rng.randrange(2)
    st.map_pick = rng.randrange(2)
    st.zp[0x79] = rng.randrange(16)          # hour: only 0..15 are legal
    st.records[:] = bytes(rng.randrange(256) for _ in range(1000))
    st.visited[:] = bytes(rng.randrange(256) for _ in range(3)) + bytes([rng.randrange(2)])
    st.block[:] = bytes(rng.randrange(256) for _ in range(12))
    st.et_text[:] = bytes(rng.randrange(256) for _ in range(6))
    st.mph[:] = bytes(rng.randrange(256) for _ in range(3))
    st.from_text[:] = bytes(rng.randrange(256) for _ in range(13))
    st.to_text[:] = bytes(rng.randrange(256) for _ in range(13))
    st.status_line[:] = bytes(rng.randrange(256) for _ in range(32))
    st.maptext[:] = bytes(rng.randrange(256) for _ in range(77))
    st.st_name[:] = bytes(rng.randrange(48) for _ in range(21))
    return st


# ---- build vector groups --------------------------------------------------------------------
def add_model_tests(v: Vectors, rng: random.Random, fuzz: int) -> None:
    rom = ROM
    # BCD primitives: a sampled grid of valid pairs and carries, plus random raw bytes
    for a in range(0, 100, 10):
        for b in range(0, 100, 10):
            for c in (0, 1):
                st = new_state()
                v.add_sequence("bcd", st, [("dec_adc", (fm.bcd_byte(a), fm.bcd_byte(b), c)),
                                           ("dec_sbc", (fm.bcd_byte(a), fm.bcd_byte(b), c))])
    for _ in range(1200):
        st = new_state()
        v.add_sequence("bcd", st, [("dec_adc", (rng.randrange(256), rng.randrange(256), rng.randrange(2))),
                                   ("dec_sbc", (rng.randrange(256), rng.randrange(256), rng.randrange(2))),
                                   ("bcd_bin", (fm.bcd_byte(rng.randrange(100)),)),
                                   ("bin_bcd", (rng.randrange(100),))])

    # timer_tick: all valid timers (not 00:00) and all hours with random minutes
    for mm in range(60):
        for hh in range(100):
            if mm == 0 and hh == 0:
                continue
            st = new_state()
            st.zp[0x37] = fm.bcd_byte(mm)
            st.zp[0x38] = fm.bcd_byte(hh)
            v.add_sequence("timer_tick", st, [("timer_tick", ())])
    # timer_out / game_over / set_status_line
    for _ in range(200):
        st = random_model_state(rng, rom)
        v.add_sequence("timer_out", st, [("timer_out", ())])
    for i in range(14):
        st = random_model_state(rng, rom)
        if i == 7:
            # index 7 points into RAM in the Atari table and is never selected: the port tables
            # it as blank; do not ask the model for its (unrelated) 32 bytes there.
            def zero_line(e):
                e.status_line[:] = bytes(32)
            v.add_sequence("status_line", st, [("set_status_line", (i,), zero_line)])
        else:
            v.add_sequence("status_line", st, [("set_status_line", (i,))])
    for _ in range(100):
        st = random_model_state(rng, rom)
        v.add_sequence("game_over", st, [("game_over", ())])

    # avg_mph: random valid BCD + edge vectors (same as nes_flow_host.mph_check)
    cases = []
    for _ in range(300):
        et_hi = fm.bcd_byte(rng.randrange(1, 10)) if rng.randrange(3) else 0
        et_lo = fm.bcd_byte(rng.randrange(100))
        et_min = fm.bcd_byte(rng.randrange(60))
        miles = bytes(fm.bcd_byte(rng.randrange(100)) for _ in range(3))
        cases.append((miles, et_hi, et_lo, et_min))
    cases += [(bytes([0x00, 0x83, 0x40]), 0x00, 0x00, 0x00),
              (bytes([0x00, 0x00, 0x00]), 0x09, 0x99, 0x59),
              (bytes([0x99, 0x99, 0x99]), 0x09, 0x99, 0x59),
              (bytes([0x00, 0x83, 0x40]), 0x00, 0x00, 0x19),
              (bytes([0x99, 0x99, 0x99]), 0x00, 0x05, 0x00)]
    for miles, et_hi, et_lo, et_min in cases:
        st = new_state()
        st.zp[0x6E:0x71] = miles
        st.zp[0x71], st.zp[0x72], st.zp[0x73] = et_hi, et_lo, et_min
        st.zp[0xAA], st.zp[0xAB], st.zp[0xAC] = et_hi, et_lo, et_min
        v.add_sequence("avg_mph", st, [("avg_mph", ())])

    # leg_end: random states, both hook combinations
    for i in range(400):
        st = random_model_state(rng, rom)
        hooks = rng.choice([0, 1, 2, 3])
        v.add_sequence("leg_end", st, [("leg_end", (hooks,))])

    # map_select_dest: every city x every PORTA low nibble, plus random high bits and states
    dirs = ROM[fm.STICK_DIRS:fm.STICK_DIRS + 8]
    for city in range(25):
        for porta in range(16):
            st = new_state()
            st.zp[0x3C] = city
            st.zp[0x3D] = rng.randrange(25)
            st.zp[0xAD] = rng.randrange(25)
            st.zp[0x5C] = 0xFF
            st.zp[0x35] = rng.choice([0, 4])
            st.zp[0x79] = rng.randrange(16)
            v.add_sequence("map_select_dest", st, [("map_select_dest", (porta,))])
    for _ in range(400):
        st = random_model_state(rng, rom)
        st.zp[0x5C] = 0xFF if rng.random() < 0.8 else rng.randrange(256)
        st.zp[0x3C] = rng.randrange(25)      # the Atari row tables are only defined for cities 0-24
        v.add_sequence("map_select_dest", st, [("map_select_dest", (rng.randrange(256),))])

    # leg miles / timer load: all X, random carries
    for x in range(16):
        for _ in range(20):
            st = new_state()
            v.add_sequence("leg_miles", st, [("leg_miles", (x,))])
            v.add_sequence("leg_timer", st, [("leg_timer", (x, rng.randrange(256), rng.randrange(256)))])

    # status_index
    for _ in range(300):
        st = new_state()
        st.zp[0xA8] = rng.randrange(256)
        st.zp[0xA9] = rng.choice([0, rng.randrange(14)])
        v.add_sequence("status_index", st, [("status_index", ())])

    # race_end_check: every city_from x goal x route (4 routes) as host_race; plus random states
    for route in (1, 2, 3, 4):
        goals = range(0x1B, 0x34) if route == 4 else range(25)
        for goal in goals:
            for city in range(25):
                st = new_state()
                st.zp[0x35] = 0 if route == 4 else 4
                st.zp[0x36], st.zp[0x3C], st.zp[0x3D] = goal, city, (city + 3) % 25
                st.zp[0x5C] = 0xFF
                st.route = route
                v.add_sequence("race_end_check", st, [("race_end_check", ())])
    for _ in range(300):
        st = random_model_state(rng, rom)
        st.zp[0x3C] = rng.randrange(27)
        st.zp[0x3D] = rng.randrange(27)
        st.zp[0x36] = rng.randrange(0, 0x60)
        v.add_sequence("race_end_check", st, [("race_end_check", ())])

    # final_standings_check
    for _ in range(400):
        st = random_model_state(rng, rom)
        st.status_line[:] = STATUS_RAW[rng.choice([5, 6, 0, 1, 8])]
        st.msg = rng.choice([0, 0x79, 0x7A, 0x7B, 0xD3, 0xFF])
        st.route = rng.randrange(1, 5)
        v.add_sequence("final_standings", st, [("final_standings", ())])

    # standings_rank: tie / below / above every record of every route + random ETs
    for route in (1, 2, 3, 4):
        page = fm.standings_page(route)
        ets = []
        for row in range(10):
            rec = tuple(ROM[page + 25 * row + 22:page + 25 * row + 25])
            val = fm.bcd(rec[0]) * 10000 + fm.bcd(rec[1]) * 100 + fm.bcd(rec[2])
            ets += [rec, _bcd3(max(val - 1, 0)), _bcd3(val + 1)]
        ets += [_bcd3(rng.randrange(100000)) for _ in range(200)] + [(0, 0, 0), (9, 0x99, 0x59)]
        for et in ets:
            st = new_state()
            st.zp[0x71], st.zp[0x72], st.zp[0x73] = et
            v.add_sequence("standings_rank", st, [("standings_rank", (route,))])
    # standings_insert: every route, row 0..11, defaults and random tables
    for route in (1, 2, 3, 4):
        for row in range(12):
            st = new_state()
            for k in range(3):
                st.zp[0x6E + k] = fm.bcd_byte(rng.randrange(100))
            for k in range(3):
                st.zp[0x71 + k] = fm.bcd_byte(rng.randrange(100))
            v.add_sequence("standings_insert", st, [("standings_insert", (route, row))])
    for _ in range(200):
        st = random_model_state(rng, rom)
        v.add_sequence("standings_insert", st, [("standings_insert", (rng.randrange(1, 5), rng.randrange(13)))])
    # standings_select_route
    for route in range(1, 5):
        st = random_model_state(rng, rom)
        v.add_sequence("standings_select", st, [("standings_select", (route,))])
    # map_scroll
    for _ in range(800):
        st = new_state()
        st.zp[0x02] = rng.randrange(256)
        st.msg = rng.choice([0x5D, 0x7A, 0xD2, 0xD3, 0xD4, 0xFF, rng.randrange(256)])
        v.add_sequence("map_scroll", st, [("map_scroll", ())])
    # tune_step
    for player in (0xFF, 0x00):
        for step in range(0, 0x60 if player else 0x22):
            for d in (0, 1, 2, 7, 0x80, 0xFF, rng.randrange(256)):
                st = new_state()
                st.zp[0x14], st.zp[0x5D], st.zp[0x5C] = d, step, player
                v.add_sequence("tune_step", st, [("tune_step", ())])
    for _ in range(200):
        st = random_model_state(rng, rom)
        v.add_sequence("tune_step", st, [("tune_step", ())])
    # new_game: routes 1-4, random ZP states
    for k in range(400):
        route = 1 + k % 4
        st = random_display_state(rng)
        st.route = route
        v.add_sequence("new_game", st, [("new_game", (route,))])
    # sub_8000_state
    for _ in range(200):
        st = random_display_state(rng)
        v.add_sequence("sub8000", st, [("sub8000", ())])
    # from_city / city_text
    for _ in range(300):
        st = new_state()
        st.zp[0x3C] = rng.randrange(27)
        st.zp[0x3D] = rng.randrange(27)
        st.zp[0x35] = rng.choice([0, 4, 0x80])
        st.zp[0x36] = rng.randrange(0x40)
        st.route = rng.randrange(1, 5)
        v.add_sequence("from_city", st, [("from_city", ()), ("city_text", (rng.randrange(27),))])
    # field_place: random and directed rows (like nes_flow_host place_check/place_directed)
    for _ in range(800):
        route = rng.choice([1, 2, 3, 4])
        st = new_state()
        st.zp[0x3C] = rng.randint(0, 26)
        st.zp[0x36] = 0x0B if route < 4 else rng.randint(0x1B, 0x32)
        et_hi = rng.choice([0, 0, 0, 1, 2])
        et = (fm.bcd_byte(rng.randint(1, 9)) if et_hi else 0, fm.bcd_byte(rng.randint(0, 99)),
              fm.bcd_byte(rng.randint(0, 59)))
        if route < 4 and et[0] == 0:
            et = (fm.bcd_byte(rng.randint(1, 9)), et[1], et[2])
        st.zp[0x71], st.zp[0x72], st.zp[0x73] = et
        for k in range(10):
            a = (route - 1) * 250 + k * 25
            for j in (19, 20, 21, 22, 23, 24):
                st.records[a + j] = fm.bcd_byte(rng.randrange(100))
        st.route = route
        v.add_sequence("field_place", st, [("field_place", ())])
    for _ in range(1200):
        route = rng.choice([1, 2, 3, 4])
        st = new_state()
        city = rng.randint(0, 26)
        st.zp[0x3C] = city
        st.zp[0x36] = 0x0B if route < 4 else rng.randint(0x1B, 0x32)
        et = (0, fm.bcd_byte(rng.randint(0, 9)), fm.bcd_byte(rng.randint(0, 59)))
        if et[1] == 0 and et[2] == 0:
            et = (0, 1, et[2])
        st.zp[0x71], st.zp[0x72], st.zp[0x73] = et
        if route < 4:
            ptr = (ROM[0x8D17 + route] << 8) | ROM[0x8D1A + route]
            c4 = fh.nes_bcd_bin(bytes([0, 0, ROM[ptr + city], ROM[ptr + city + 25]]))
            for k in range(10):
                diff = rng.randint(-40, 250)
                miles = max(0, c4 + diff)
                m = bytes([fm.bcd_byte((miles // 10000) % 100), fm.bcd_byte((miles // 100) % 100),
                           fm.bcd_byte(miles % 100)])
                st.records[(route - 1) * 250 + k * 25 + 19:(route - 1) * 250 + k * 25 + 22] = m
        else:
            for k in range(10):
                etr = bytes([0, fm.bcd_byte(rng.randint(0, 2)), fm.bcd_byte(rng.randint(0, 59))])
                st.records[(route - 1) * 250 + k * 25 + 22:(route - 1) * 250 + k * 25 + 25] = etr
        st.route = route
        v.add_sequence("field_place", st, [("field_place", ())])
    # map marks (visited mask semantics) and new_game/tour marks
    for _ in range(400):
        st = random_model_state(rng, rom)
        st.zp[0xB7] = rng.choice([0x80, 0x00]) | (st.zp[0xB7] & 0x7F)
        st.zp[0x36] = rng.randrange(0x1A, 0x34)
        st.zp[0x35] = rng.choice([0, 4])
        v.add_sequence("map_mark", st, [("map_mark", (rng.randrange(27),))])
    # et format / et tick / tod tick (independent references derived from the Atari/NES asm)
    for _ in range(400):
        st = new_state()
        for a in (0x71, 0x72, 0x73, 0x18, 0x74, 0x75, 0x79):
            st.zp[a] = rng.randrange(256)
        v.add_sequence("et_tod", st, [("et_format", ()), ("et_tick", ()), ("tod_tick", ()),
                                      ("tod_tick", ()), ("tod_tick", ()), ("tod_tick", ()),
                                      ("tod_tick", ())])
    # from_text_update
    for _ in range(100):
        st = random_model_state(rng, rom)
        v.add_sequence("from_text", st, [("from_text_update", ())])
    # flow_init / stand_reset
    for _ in range(50):
        st = random_display_state(rng)
        v.add_sequence("flow_init", st, [("flow_init", ())])
        v.add_sequence("stand_reset", st, [("stand_reset", ())])
    # name commit vs the Atari name_save model
    for _ in range(400):
        route, row = rng.randrange(1, 5), rng.randrange(10)
        st = random_display_state(rng)
        st.route = route
        st.zp[0xAE] = row
        cells = []
        for i in range(17):
            cells.append(rng.choice([0, rng.randint(1, 26), rng.randint(27, 36), 37, 38]))
        for i in range(4):
            cells.append(rng.randint(27, 36))
        st.st_name[:] = bytes(cells)
        v.add_sequence("name_commit", st, [("name_commit", (route, row))])


def _bcd3(v: int) -> tuple:
    return (fm.bcd_byte(v // 10000), fm.bcd_byte((v // 100) % 100), fm.bcd_byte(v % 100))


def add_input_tests(v: Vectors) -> None:
    # every pad byte through the pure mappings, and edge state for a spread of prev bytes
    for pad in range(256):
        st = new_state()
        st.pad = 0
        st.pad_prev = 0
        v.add_sequence("input", st, [("input_porta", (pad,)), ("input_porta_map", (pad,)),
                                     ("input_fire", (pad,)), ("input_gbdk", (pad,))])
    for pad in range(256):
        for prev in (0, 0xFF, 0x80, 0x10, 0x04):
            st = new_state()
            st.pad = prev
            st.pad_prev = 0
            v.add_sequence("input_edge", st, [("input_frame", (pad,))])


# ---- NES state-machine sequence tests + captures --------------------------------------------
def add_core_scenarios(v: Vectors, rng: random.Random) -> None:
    # boot / map / pick / leg start / drive frames / leg end / race end
    for route in (1, 2, 3, 4):
        st = new_state()
        st.zp[0x79] = 15
        st.route = route
        seq = [("race_new_game", (route,)), ("map_boot", ()), ("map_frame", (0x80, 0x00)),
               ("map_frame", (0x80, 0x80)), ("map_frame", (0x00, 0x80)),
               ("map_frame", (0x00, 0x00))]
        v.add_sequence("scenario_newgame", st, seq) if route == 1 else v.add_sequence("scenario_newgame2", st, seq)

    # map pick countdown: random pad frames, new game route 1/4
    for k in range(30):
        st = new_state()
        st.zp[0x79] = rng.randrange(16)
        route = rng.choice([1, 2, 3, 4])
        st.route = route
        init = st.clone()
        ops = [("race_new_game", (route,)), ("map_boot", ())]
        pad, prev = 0, 0
        for f in range(120):
            pad = rng.choice([0, 0x80, 0x04, 0x08, 0x01, 0x02, 0x40, 0x20, 0x10, 0x90, 0x88])
            ops.append(("map_frame", (pad, prev)))
            prev = pad
        v.add_sequence("scenario_map", init, ops)

    # driving flow: tune / timer / leg end
    for k in range(40):
        st = new_state()
        st.route = rng.choice([1, 2, 3, 4])
        st.zp[0x5C] = 0xFF
        st.zp[0x5D] = 0
        st.zp[0x71:0x74] = bytes([fm.bcd_byte(rng.randrange(10)), fm.bcd_byte(rng.randrange(100)),
                                 fm.bcd_byte(rng.randrange(60))])
        st.zp[0x37] = fm.bcd_byte(rng.randrange(60))
        st.zp[0x38] = fm.bcd_byte(rng.randrange(18))
        st.zp[0x3C] = rng.randrange(25)
        st.zp[0x3D] = rng.randrange(25)
        st.zp[0x36] = rng.randrange(0x1B, 0x34) if st.route == 4 else rng.randrange(25)
        st.zp[0x35] = 0 if st.route == 4 else 4
        st.zp[0x14] = rng.randrange(256)
        ops = []
        for f in range(80):
            st.zp[0x02] = f
            pad0 = rng.choice([0, 0x80, 0x40, 0x01, 0x02])
            ops.append(("input_frame", (pad0,)))
            ops.append(("flow_timer_check", ()))
            ops.append(("drive_timer_tick", ()))
        v.add_sequence("scenario_drive", st, ops)

    # timer out + final standings through the map frames
    for route in (1, 2, 3, 4):
        st = new_state()
        st.route = route
        st.zp[0x79] = 15
        st.zp[0x5C] = 0xFF
        st.zp[0x37] = 0x01
        st.zp[0x38] = 0x00
        st.zp[0x71], st.zp[0x72], st.zp[0x73] = 0, 0, 19
        st.zp[0x36] = 0x0B if route < 4 else 0x33
        st.zp[0x3C] = 0x0B if route < 4 else 0x18
        ops = [("race_new_game", (route,)), ("race_clk_start", ()),
               ("flow_timer_check", ()), ("map_leg_end", ())]
        pad, prev = 0, 0
        for f in range(140):
            st.zp[0x02] = f
            ops.append(("map_frame", (0x00, 0x00)))
        v.add_sequence("scenario_timeout", st, ops)

    # name entry + route view: random button sequences on the final-standings state
    for seq_i in range(40):
        route = rng.randrange(1, 5)
        st = new_state()
        st.route = route
        st.zp[0x79] = 15
        st.zp[0x5C] = 0x00
        st.screen = 1
        st.zp[0xAE] = rng.randrange(10)
        st.status_idx = 6
        st.status_line[:] = STATUS_RAW[6]
        st.final_action = 2
        st.msg = 0x7A
        st.zp[0x71], st.zp[0x72], st.zp[0x73] = 0, 0x19, 0x59
        ops = [("stand_open_final", ())]
        pad, prev = 0, 0
        weights = [0x80] * 8 + [0x08] * 6 + [0x04] * 4 + [0x40] * 3 + [0x10] * 2 + [0x02, 0x01]
        done = False
        for step in range(160):
            if done:
                break
            pad = rng.choice(weights)
            ops.append(("stand_screen_frame", (pad, prev)))
            if rng.random() < 0.2:
                ops.append(("stand_screen_frame", (pad, pad)))
            ops.append(("stand_screen_frame", (0, pad)))
            if st.st_phase in (1, 2):
                ops.append(("stand_prompt_drawn", ()))
            prev = 0
            if rng.random() < 0.5:
                ops.append(("stand_prompt_drawn", ()))
            done = False
        # release / START / route view
        ops += [("stand_prompt_drawn", ()), ("stand_prompt_drawn", ()),
                ("stand_screen_frame", (0, 0)), ("stand_screen_frame", (0x10, 0)),
                ("stand_screen_frame", (0x10, 0x10)), ("stand_screen_frame", (0, 0x10)),
                ("stand_screen_frame", (0x01, 0)), ("stand_screen_frame", (0, 0)),
                ("stand_screen_frame", (0x08, 0)), ("stand_screen_frame", (0, 0)),
                ("map_frame", (0, 0))]
        v.add_sequence("scenario_entry", st, ops)

    # route view input
    for _ in range(40):
        st = new_state()
        st.route = rng.randrange(1, 5)
        st.screen = 2
        st.st_view = st.route
        st.map_pend = 1
        st.st_lock = 1 if rng.random() < 0.5 else 0
        st.st_arm = rng.randrange(2)
        ops = []
        pad = prev = 0
        for step in range(40):
            pad = rng.choice([0, 0x08, 0x04, 0x10, 0x40, 0x02, 0x20, 0x80])
            ops.append(("map_frame", (pad, prev)))
            prev = pad
        v.add_sequence("scenario_view", st, ops)

    # attract demo and pause
    for _ in range(20):
        st = new_state()
        st.zp[0x79] = 15
        st.route = rng.randrange(1, 5)
        st.map_pend = 0
        st.demo = 2
        st.demo_prev = 0xFF
        ops = [("attract_frame", (0,))]
        for f in range(40):
            pad = rng.choice([0, 0, 0, 0x80, 0x40, 0x10, 0x20, 0x08, 0x01, 0x02])
            ops.append(("attract_frame", (pad,)))
            ops.append(("input_frame", (pad,)))
            ops.append(("map_frame", (pad, 0)))
        v.add_sequence("scenario_attract", st, ops)
    for _ in range(30):
        st = new_state()
        st.zp[0x5C] = 0xFF
        st.zp[0x5D] = rng.choice([0, 0, 1])
        st.map_pend = rng.choice([0, 0, 1])
        ops = []
        pad = prev = 0
        for f in range(60):
            pad = rng.choice([0, 0, 0x10, 0x08, 0x04, 0x20, 0x40, 0x80])
            ops.append(("pause_frame", (pad, prev)))
            ops.append(("input_frame", (pad,)))
            prev = pad
        v.add_sequence("scenario_pause", st, ops)


def add_picker_model_tests(v: Vectors, rng: random.Random) -> None:
    """Name-entry picker vs tools/host_standings.py's independent Picker model (written from the
    stctl.s rules, validated against the NES code by host_standings.check_entry).  The picker
    cells / cursor / glyph / touch / done are overridden from the Picker after every frame, so the
    C must match the independent model, not just our own transcription."""
    keys = [0x80] * 8 + [0x08] * 6 + [0x04] * 4 + [0x40] * 3 + [0x10] * 2 + [0x02, 0x01]
    for seq in range(50):
        route = rng.randrange(1, 5)
        st = new_state()
        st.route = route
        st.screen = 1
        st.st_phase = 0
        st.st_lock = 0
        st.st_arm = 0
        st.st_cur = 0
        st.st_ch = 0
        st.st_touch = 0
        st.st_view = route
        st.st_name[:] = bytes([0] * 17 + [44, 44, 45, 45])
        st.zp[0xAE] = rng.randrange(10)
        st.zp[0x5C] = 0
        st.zp[0x79] = 15
        st.final_action = 2
        st.status_idx = 6
        st.status_line[:] = STATUS_RAW[6]
        st.records[(route - 1) * 250 + st.zp[0xAE] * 25 + 19:
                   (route - 1) * 250 + st.zp[0xAE] * 25 + 25] = bytes(
                       [fm.bcd_byte(rng.randrange(100)) for _ in range(6)])
        p = hs.Picker()

        def picker_override(e, pstate):
            e.st_name[:] = bytes(CHARS.index(c) for c in pstate[0])
            e.st_cur = pstate[1]
            e.st_ch = CHARS.index(pstate[2])
            e.st_touch = 1 if pstate[3] else 0
            e.st_phase = 1 if pstate[4] else 0

        def snap(p=p):
            return (list(p.cells), p.cur, p.ch, p.spun, p.done)

        ops = []
        for step in range(80):
            if p.done:
                break
            k = rng.choice(keys)
            p.press(k)
            ops.append(("stand_screen_frame", (k, 0), (lambda e, s=snap(): picker_override(e, s))))
            ops.append(("stand_screen_frame", (0, k), (lambda e, s=snap(): picker_override(e, s))))
        if ops:
            v.add_sequence("picker_model", st, ops)


def add_capture_tests(v: Vectors, cap: dict) -> None:
    # new game + default pick + race end: route 1 and Tour (over is route 1 too)
    for run, route in (("route", 1), ("over", 1), ("tour", 4)):
        live = cap[run]["newgame"]
        st = new_state()
        st.zp[0x79] = 15
        st.route = route

        def over_newgame(e, live=live):
            e.zp[0x3C] = live["from"]
            e.zp[0x3D] = live["to"]
            e.zp[0x36] = live["goal"]
            e.zp[0x35] = live["rmode"]
            e.zp[0x5C] = live["player"]
            e.from_text[:] = bytes.fromhex(live["from_txt"])
            e.to_text[:] = bytes.fromhex(live["to_txt"])
            e.status_line[:] = bytes.fromhex(live["status"])
        v.add_sequence("capture_newgame_" + run, st,
                       [("map_new_game", (), over_newgame)])

    # tune transitions (route, over, timeout): compare $14 / $5D with the live next sample
    seqs = [cap[r][k] for r in ("route", "over") for k in ("tune1", "tune2", "tune3")]
    seqs += [cap["timeout"]["tune"]]
    for si, seq in enumerate(seqs):
        for a, b in zip(seq, seq[1:]):
            if not a["tune"] or (b["f"] - a["f"]) & 0xFF != 1 or not b["tune"]:
                continue
            st = new_state()
            st.zp[0x14], st.zp[0x5D], st.zp[0x5C] = a["t14"], a["tune"], a["player"]

            def over_tune(e, a=a, b=b):
                e.zp[0x14] = b["t14"]
                e.zp[0x5D] = b["tune"]
            v.add_sequence("capture_tune", st, [("tune_step", (), over_tune)])
    # map scroll transitions
    for run in ("route", "over", "timeout", "tour"):
        for key in ("map0", "after"):
            seq = cap[run].get(key, [])
            for a, b in zip(seq, seq[1:]):
                if (b["f"] - a["f"]) & 0xFF != 1 or b["msg"] == 0x5D:
                    continue
                st = new_state()
                st.zp[0x02] = b["f"]
                st.msg = a["msg"]

                def over_msg(e, b=b):
                    e.msg = b["msg"]
                v.add_sequence("capture_scroll", st, [("map_scroll", (), over_msg)])

    # Tour: every leg through new game + leg end + default pick + race end
    tour = cap["tour"]
    live_ng = tour["newgame"]

    def over_tour_ng(e, live=live_ng):
        e.zp[0x3C] = live["from"]
        e.zp[0x3D] = live["to"]
        e.zp[0x36] = live["goal"]
        e.zp[0x35] = live["rmode"]
        e.zp[0x5C] = live["player"]
        e.from_text[:] = bytes.fromhex(live["from_txt"])
        e.to_text[:] = bytes.fromhex(live["to_txt"])
        e.status_line[:] = bytes.fromhex(live["status"])
    base = new_state()
    base.zp[0x79] = 15
    base.route = 4
    m = machine(base)
    fm.new_game(m, 4)
    sync_from_model(base, m)
    base.status_idx = 1
    base.prerace = 1
    base.clk_rep = 0
    base.tx_dirty = 1
    base.map_req = 1
    base.map_pend = 1
    base.leg_req = 0
    base.dfrom, base.dto = base.zp[0x3C], base.zp[0x3D]
    base.from_text[:] = fm.city_text(m, fm.from_city(m))
    nes_map_boot(base)
    over_tour_ng(base)
    cur = base
    for leg in tour["legs"]:
        end = leg["end"]
        init = cur.clone()
        init.zp[0x3D] = leg["to"]
        init.zp[0xB7] = 0x80

        def over_leg(e, end=end):
            e.zp[0x3C] = end["from"]
            e.zp[0x36] = end["goal"]
            e.zp[0x5C] = end["player"]
            e.from_text[:] = bytes.fromhex(end["from_txt"])
            e.to_text[:] = bytes.fromhex(end["to_txt"])
        cur = v.add_sequence("capture_tour", init, [("map_leg_end", (), over_leg)])

    # rank rows seen live (goal tie / outside / timeout / Tour)
    for run, route in (("route", 1), ("over", 1), ("timeout", 1), ("tour", 4)):
        live = cap[run]["standings"]
        et = bytes.fromhex(live["et"])
        st = new_state()
        st.zp[0x71], st.zp[0x72], st.zp[0x73] = et
        st.route = route
        if run != "timeout":
            v.add_sequence("capture_rank", st, [("standings_rank", (route,), None, bytes([live["row"]]))])
        # final standings row from the live status text
        st2 = new_state()
        st2.route = route
        st2.zp[0x71], st2.zp[0x72], st2.zp[0x73] = et
        st2.status_line[:] = bytes.fromhex(live["status"])
        st2.msg = 0x7A
        st2.zp[0x5C] = 0
        st2.status_idx = 5 if live["status"][0] != 0x32 else 6

        def over_rank(e, live=live):
            if live["status"][0] == 0x32:
                e.zp[0xAE] = live["row"]
        v.add_sequence("capture_final", st2, [("race_map_frame", (), over_rank)])


# ---- compile + run --------------------------------------------------------------------------
def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    game = ROOT / "src" / "gb" / "game"
    srcs = [ROOT / "tests" / "host_gb" / "host_flow.c"] + [
        game / n for n in ("flow.c", "race.c", "map.c", "standings.c", "input.c", "state.c",
                           "tables_flow.c")]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(game), *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuzz", type=int, default=200)
    ap.add_argument("--no-build", action="store_true")
    args = ap.parse_args()
    rng = random.Random(0x5EED)
    v = Vectors()
    add_model_tests(v, rng, args.fuzz)
    add_input_tests(v)
    add_core_scenarios(v, random.Random(0xC0DE))
    add_picker_model_tests(v, random.Random(0x91C4))
    if CAPTURE.exists():
        add_capture_tests(v, json.loads(CAPTURE.read_text(encoding="utf-8")))
    else:
        print("capture file missing: capture checks skipped")
    v.write(VECTORS)
    print(f"vectors: {len(v.records)} sequences, {v.steps_total} steps, "
          f"{VECTORS.stat().st_size / 1e6:.1f} MB")
    if not args.no_build:
        compile_c()
    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("FLOW HOST CHECK FAILED")
        return 1
    print("FLOW HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())

