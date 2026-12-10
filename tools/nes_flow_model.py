#!/usr/bin/env python3
"""Stage 6 step 1: flow logic model (the ground truth for the NES flow port, step 2).

Carried over from the Atari listing (docs/atari_disasm_a000_bfff.txt, _8000_9fff, _4000_7fff); write-up in
docs/STAGE6_FLOW_MODEL.md, spec in docs/STAGE6_MAP_RE.md (subsystems 7, 8, 10, 11). Routines modelled, each one a
function that mutates a RAM image exactly as the 6502 does (decimal mode = NMOS 6502 semantics):

    dec_adc / dec_sbc        the 6502 decimal ADC / SBC (NMOS, Bruce Clark's algorithm; carry as the CPU sets it)
    leg_end                  $A66D: carry $A2:$A3 <- timer $37:$38; miles $F3:$F4 added to $6E-$70 (BCD); player
                             game: city_from = city_to; SEC/ROR mode; then avg_mph ($A7-$AC copy) and the MPH digits
    avg_mph                  $848F/$8496: BCD repeated subtraction, $BD:$BE = quotient (quirks kept: see the function)
    race_end_check           $B945: route race over (city_from == $36) or Tour race over ($36 >= $33); destination
                             test tab_94AD[city_to] == 0 is a game over too; writes $C6, $B1, $CB, the TO name at $0950
                             and the destination marker (5 bytes at ($CC:$CB))
    game_over_status         $8145: $5C = 0, status 6 (RACE COMPLETED)
    timer_out                $A5E4: $5C = 0, $5D = 1, $38 = 1, status 5 (DISQUALIFIED), tab_7564 = $36
    timer_tick               $844D: one minute down per 32 drive frames (BCD), borrow from hours
    set_status_line          $7B76: copies the 32-byte status text of index X to $0980
    final_standings_check    $B7FD: waits for $070D >= $7A (input), then the status text test ($0980 = 'R' completed,
                             $0982 = 'I' disqualified); completed -> rank; disqualified -> $AE = $0A
    standings_rank           the rank loop of $B834-$B84C (record ET compared 3 bytes, strictly less inserts)
    standings_insert         $81BD/$81ED: rows AE..8 move down one 25-byte record, the new record gets $80 name/date
                             and $6E-$73 at bytes 19-24

Notation: $xx = a RAM address, tab_xxxx / rom(...) = a ROM table read from the XEX image. Inputs the NES port must
supply are listed in docs/STAGE6_FLOW_MODEL.md section 4 and passed in as arguments or hooks.

Validation (the reference is the Atari, not this model):

    python -I tools/nes_flow_model.py check [--dumps DIR] [--traces DIR]

checks the model against the RAM dumps (build/state_trace_scratch/*_ram.bin), the leg-end and timer transitions of
the live traces (arrive.json, timerout.json, finish.json) and the standings JSON (tests/data/atari_standings.json).
Exit 1 if a strict check has a mismatch. `python -I tools/nes_flow_model.py selftest` checks the BCD primitives
against decimal arithmetic.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin"
DEFAULT_DUMPS = ROOT / "build" / "state_trace_scratch"
STANDINGS_JSON = ROOT / "tests" / "data" / "atari_standings.json"
S62B_CAPTURE = ROOT / "tests" / "data" / "atari_flow_s62b.json"   # tools/atari_flow_trace.py

# ---- ROM tables (addresses on the Atari; the image is $0000-$BFFF, all loaded from the XEX)
TAB_92AD = 0x92AD        # status text pointer lo, index X
TAB_92BB = 0x92BB        # status text pointer hi
TAB_9328 = 0x9328        # destination marker, 5 bytes
TAB_94AD = 0x94AD        # destination test, index city
TAB_9516 = 0x9516        # destination marker pointer lo, index city
CITY_NAME_LO = 0x95AD    # city name pointer lo, index city (hi = $B2)
TAB_40A6 = 0x40A6        # minutes (BCD) -> hundredths of an hour (BCD)
TAB_8CF0 = 0x8CF0        # 12 bytes: the disqualified record block copied to $786B
STANDINGS_DATE_OFS = 0x96C0
STANDINGS_ROW_OFS = 0x96B6  # 25 * row (row 0..9, read at $96B6+X)
TAB_96AD = 0x96AD        # copy count per row (Y start), row 0..8
TAB_96B7 = 0x96B7        # destination offset per row (25 * (row + 1))

# ---- RAM
ZP_CB = 0xCB
ZP_CC = 0xCC
ZP_C6 = 0xC6
ZP_B1 = 0xB1
ZP_B2 = 0xB2
ZP_B7 = 0xB7
TIMER_LO = 0x37
TIMER_HI = 0x38
MILES_TOTAL = 0x6E        # $6E-$70 BCD, $6E high
LEG_MILES_HI = 0xF3
LEG_MILES_LO = 0xF4
CARRY_MIN = 0xA2          # $A2 = timer lo copy (minutes)
CARRY_HOURS = 0xA3        # $A3 = timer hi copy (hours)
ET_HI = 0x71              # elapsed time $71-$73 BCD
ET_MID = 0x72
ET_MIN = 0x73
PLAYER_GAME = 0x5C
TUNE_STEP = 0x5D
MODE = 0x3E
CITY_FROM = 0x3C
CITY_TO = 0x3D
ROUTE_MODE = 0x35
ROUTE_GOAL = 0x36
ROUTE = 0x7519            # route 1-4 (LDX $7519 at $81BF, $846D)
MSG_TIMER = 0x070D
STATUS_LINE = 0x0980      # 32 bytes
TO_NAME = 0x0950          # 13 bytes
STANDINGS_FLAG = 0x077E
STANDINGS_ROW = 0xAE
TAB_7564 = 0x7564
DEST_BUF = 0x0950
MPH_DIGITS = (0x0913, 0x0914, 0x0915)
STATUS_TEST_COMPLETED = (0x0980, 0x32)   # 'R' (RACE COMPLETED: status 6)
STATUS_TEST_DISQ = (0x0982, 0x29)        # 'I' (DISQUALIFIED: status 5, D at $0981)
MSG_WAIT = 0x7A
DISQ_ROW = 0x0A


class Machine:
    """RAM image (a copy of the Atari RAM, $0000-$BFFF) plus the ROM image for constant tables."""

    def __init__(self, ram: bytes | bytearray, rom: bytes | bytearray):
        self.ram = bytearray(ram)
        self.rom = bytes(rom)


# ---- decimal arithmetic, NMOS 6502 (Bruce Clark's algorithm, carry as the CPU sets it)

def dec_adc(a: int, b: int, c: int) -> tuple[int, int]:
    """6502 ADC with D set: returns (result, carry out)."""
    al = (a & 0x0F) + (b & 0x0F) + c
    if al >= 0x0A:
        al = ((al + 0x06) & 0x0F) + 0x10
    s = (a & 0xF0) + (b & 0xF0) + al
    if s >= 0xA0:
        s += 0x60
    return s & 0xFF, 1 if s >= 0x100 else 0


def dec_sbc(a: int, b: int, c: int) -> tuple[int, int]:
    """6502 SBC with D set: c is the carry in (1 = no borrow). Returns (result, carry out)."""
    binres = a - b - (1 - c)
    al = (a & 0x0F) - (b & 0x0F) - (1 - c)
    res = binres
    if binres < 0:
        res -= 0x60
    if al < 0:
        res -= 0x06
    return res & 0xFF, 1 if binres >= 0 else 0


def bcd(v: int) -> int:
    return ((v >> 4) * 10) + (v & 0x0F)


def bcd_byte(n: int) -> int:
    return ((n // 10) << 4) | (n % 10)


# ---- status text

def status_text(m: Machine, index: int) -> bytes:
    ptr = m.rom[TAB_92AD + index] | (m.rom[TAB_92BB + index] << 8)
    return m.rom[ptr:ptr + 32]


def set_status_line(m: Machine, index: int) -> int:
    """$7B76: copies the 32 bytes of status text `index` to $0980. Returns the Y left by the copy loop (0xFF)."""
    for y in range(31, -1, -1):
        m.ram[STATUS_LINE + y] = status_text(m, index)[y]
    return 0xFF


def game_over_status(m: Machine) -> int:
    """$8145: $5C = 0, status 6. Returns Y (clobbered by set_status_line)."""
    m.ram[PLAYER_GAME] = 0
    return set_status_line(m, 6)


def timer_out(m: Machine) -> None:
    """$A5E4: game over by time. The caller then continues at hour_update ($ACED; hook in the port)."""
    m.ram[PLAYER_GAME] = 0
    m.ram[TUNE_STEP] = 1
    m.ram[TIMER_HI] = 1
    m.ram[TAB_7564] = 0x36
    set_status_line(m, 5)


def timer_is_zero(m: Machine) -> bool:
    """$A572-$A576: the timer test each driving frame (ORA of $37 and $38)."""
    return (m.ram[TIMER_LO] | m.ram[TIMER_HI]) == 0


def et_cap_reached(m: Machine) -> bool:
    """$A527-$A537: elapsed time 9:99:59 -> timer_out (the cap)."""
    return m.ram[ET_MIN] == 0x59 and m.ram[ET_MID] == 0x99 and m.ram[ET_HI] == 0x09


def timer_tick(m: Machine) -> None:
    """$844D (sub_844D): one minute down, BCD. Called on drive frames with frame_ctr & $1F == 0 (gate in the caller)."""
    lo, c = dec_sbc(m.ram[TIMER_LO], 1, 1)
    m.ram[TIMER_LO] = lo
    if c == 0:
        m.ram[TIMER_LO] = 0x59
    hi, _ = dec_sbc(m.ram[TIMER_HI], 0, c)
    m.ram[TIMER_HI] = hi


# ---- leg end and average speed

def avg_mph(m: Machine) -> tuple[int, int] | None:
    """$848F avg_mph on the miles $6E-$70 and the ET $71-$73, copied to $A7-$AC first (X = 5..0 as at $A69E).

    Returns (BD, BE) = (miles x 100) / (hours * 100 + tab_40A6[minutes]) by BCD repeated subtraction, or None when the
    divisor is 0 (the 6502 loop never ends: the caller must not reach it). The remainder bytes $A7-$A9 and $AD are
    left as the 6502 leaves them, including the wrapped values of the final failed subtraction.
    """
    ram = m.ram
    for x in range(5, -1, -1):
        ram[0xA7 + x] = ram[MILES_TOTAL + x]
    ram[0xAC] = m.rom[TAB_40A6 + ram[0xAC]]      # LDY $AC; LDA tab_40A6,Y; STA $AC
    ram[0xBD] = 0
    ram[0xBE] = 0
    ram[0xAD] = 0
    if ram[0xAA] == 0 and ram[0xAB] == 0 and ram[0xAC] == 0:
        return None
    while True:
        ram[0xAD], c = dec_sbc(ram[0xAD], ram[0xAC], 1)
        ram[0xA9], c = dec_sbc(ram[0xA9], ram[0xAB], c)
        ram[0xA8], c = dec_sbc(ram[0xA8], ram[0xAA], c)
        if not c:
            a7, c2 = dec_sbc(ram[0xA7], 0, c)
            if not c2:
                break
            ram[0xA7] = a7
        ram[0xBE], c = dec_adc(ram[0xBE], 0x01, 0)
        ram[0xBD], _ = dec_adc(ram[0xBD], 0x00, c)
    return ram[0xBD], ram[0xBE]


def mph_digits(bd: int, be: int) -> tuple[int, int, int]:
    """Screen codes of the three MPH digits as leg_end writes them: $0913 = BD low, $0914 = BE high, $0915 = BE low."""
    return (bd & 0x0F) | 0x10, (be >> 4) | 0x10, (be & 0x0F) | 0x10


def leg_end(m: Machine, mark_hook=None, city_hook=None) -> dict:
    """$A66D leg_end. Hooks (inputs, not modelled here): mark_hook(m, city_to) = map_mark_leg (Tour: $36 += new marks);
    city_hook(m) = sub_8000 (map reset) and field_place_tbd / map_select_dest. Returns a dict of what happened."""
    ram = m.ram
    ram[CARRY_HOURS] = ram[TIMER_HI]          # LDA timer_hi; STA carry_hours ($A3)
    ram[CARRY_MIN] = ram[TIMER_LO]            # LDA timer_lo; STA carry_min ($A2)
    c = 0
    ram[0x70], c = dec_adc(ram[0xF4], ram[0x70], 0)
    ram[0x6F], c = dec_adc(ram[LEG_MILES_HI], ram[0x6F], c)
    ram[MILES_TOTAL], c = dec_adc(ram[MILES_TOTAL], 0x00, c)
    marked = False
    if ram[PLAYER_GAME] & 0x80:
        ram[CITY_FROM] = ram[CITY_TO]
        ram[ZP_B7] = (ram[ZP_B7] >> 1) | 0x80    # SEC; ROR $B7
        if mark_hook is not None:
            mark_hook(m, ram[CITY_TO])
        marked = True
    ram[MODE] = (ram[MODE] >> 1) | 0x80          # SEC; ROR mode
    if city_hook is not None:
        city_hook(m)
    avg = avg_mph(m)
    digits = mph_digits(*avg) if avg is not None else None
    if digits is not None:
        ram[MPH_DIGITS[2]], ram[MPH_DIGITS[1]], ram[MPH_DIGITS[0]] = digits[2], digits[1], digits[0]
    return {"avg": avg, "digits": digits, "marked": marked, "player": bool(ram[PLAYER_GAME] & 0x80)}


# ---- race end

def race_end_check(m: Machine) -> dict:
    """$B945 race_end_check (after the map leg). Returns the outcome and everything it writes.

    Route race (route_mode << 1 != 0): over when city_from == route_goal ($36). Otherwise the destination test:
    tab_94AD[city_to] == 0 is over too. Tour (route_mode << 1 == 0): over when $36 >= $33 (X = $1A); otherwise the same
    destination test as the route race. A game over runs game_over_status (Y = $FF from its status copy).
    Inputs: $B2 (name pointer hi), $CC (marker pointer hi) are read from the RAM image.
    """
    ram = m.ram
    game_over = False
    y = 0
    x = None
    if (ram[ROUTE_MODE] << 1) & 0xFF:
        if ram[CITY_FROM] == ram[ROUTE_GOAL]:
            x = ram[CITY_FROM]
            game_over = True
    else:
        if ram[ROUTE_GOAL] >= 0x33:
            x = 0x1A
            game_over = True
    if not game_over:
        x = ram[CITY_TO]
        y = m.rom[TAB_94AD + x]
        if y == 0:
            game_over = True
            x = ram[CITY_TO]
    if game_over:
        y = game_over_status(m)
    ram[ZP_C6] = y
    ram[ZP_B1] = m.rom[CITY_NAME_LO + x]
    ram[ZP_CB] = m.rom[TAB_9516 + x]
    for i in range(12, -1, -1):
        ram[TO_NAME + i] = 0
    # name: first byte = (bits 7-6) placement, low 6 bits = first char; then chars until bit 7 (last char, bit 7 clear)
    ptr = ram[ZP_B1] | (ram[ZP_B2] << 8)
    b0 = m.rom[ptr]
    pos = (b0 >> 6) & 0x03
    ram[TO_NAME + pos] = b0 & 0x3F
    k = 1
    while True:
        b = m.rom[ptr + k]
        ram[TO_NAME + pos + k] = b & 0x7F
        if b & 0x80:
            break
        k += 1
    mk = ram[ZP_CB] | (ram[ZP_CC] << 8)
    for i in range(4, -1, -1):
        ram[(mk + i) & 0xFFFF] = m.rom[TAB_9328 + i]
    return {"game_over": game_over, "x": x, "c6": y, "b1": ram[ZP_B1], "cb": ram[ZP_CB],
            "to_text": bytes(ram[TO_NAME:TO_NAME + 13]), "marker_addr": mk}


# ---- standings

def standings_page(route: int) -> int:
    return (0x7B + route) << 8


def standings_rank(m: Machine, route: int, et: tuple[int, int, int] | None = None) -> int:
    """$B834-$B84C rank loop: first row whose record ET (page + 25X + 22..24) is strictly greater than yours
    (equal records are passed). Returns 0..9, or 10 when no row is above yours (not in the table)."""
    ram = m.ram
    if et is None:
        et = (ram[ET_HI], ram[ET_MID], ram[ET_MIN])
    page = standings_page(route)
    for row in range(10):
        base = page + m.rom[STANDINGS_DATE_OFS + row] + 5 - 0  # ADC #5 on the low byte (no page carry in use)
        rec = (ram[(base + 0) & 0xFFFF], ram[(base + 1) & 0xFFFF], ram[(base + 2) & 0xFFFF])
        for k in range(3):
            if et[k] < rec[k]:
                return row
            if et[k] > rec[k]:
                break
    return 10


def standings_insert(m: Machine, route: int, row: int) -> None:
    """$81BD standings_insert_render (the shift and the record write only; the 10-row text render is not modelled).
    row 0..8: rows row..8 move down one 25-byte record in one block copy (the 6502 copies Y = tab_96AD[row] down to 0;
    row 9 is lost), then row `row` is written. row 9: written. row >= 10: nothing.
    Record: bytes 0-18 = $80 (name, date blank), bytes 19-24 = $6E-$70 then $71-$73."""
    if row >= 10:
        return
    ram = m.ram
    page = standings_page(route)
    if row < 9:
        top = m.rom[TAB_96AD + row]
        src = page + 25 * row
        dst = page + 25 * (row + 1)
        for y in range(top, -1, -1):
            ram[dst + y] = ram[src + y]
    rec = page + 25 * row
    for k in range(6):
        ram[rec + 19 + k] = ram[MILES_TOTAL + k]
    for k in range(19):
        ram[rec + k] = 0x80


def standings_select_route(m: Machine, route: int) -> None:
    """$846D: the page pointers ($9E/$A8/$AA = $7B+route), $AE = $AF = 0 (the DL text pointers are not modelled)."""
    m.ram[0x9E] = m.ram[0xA8] = m.ram[0xAA] = (0x7B + route) & 0xFF
    m.ram[STANDINGS_ROW] = 0
    m.ram[0xAF] = 0


def final_standings_check(m: Machine, route: int | None = None) -> dict:
    """$B7FD final_standings_check. The message timer test is the input: the caller passes the wait as
    MSG_TIMER >= $7A in RAM. Returns the action taken and the row/flags the 6502 leaves.

    Completed ('R' at $0980): copies $0905-$090A (6 B) to $786B, standings_select_route, rank loop -> $AE, then
    sub_81B3 and the flag. Disqualified ('I' at $0982): standings_select_route, copies tab_8CF0 (12 B) to $786B,
    $AE = $0A, then sub_81B3 and the flag. sub_81B3 ($81B3: tab_13BE/13BF DL pointers) is not modelled.
    The caller runs standings_insert_render ($81BD) after the flag, as the 6502 does through the standings loop.
    """
    ram = m.ram
    if route is None:
        route = ram[ROUTE]
    if ram[MSG_TIMER] < MSG_WAIT:
        return {"action": "wait"}
    if ram[STATUS_TEST_COMPLETED[0]] == STATUS_TEST_COMPLETED[1]:
        for x in range(5, -1, -1):
            ram[0x786B + x] = ram[0x0905 + x]
        standings_select_route(m, route)
        row = standings_rank(m, route)
        ram[STANDINGS_ROW] = row
        ram[STANDINGS_FLAG] = (ram[STANDINGS_FLAG] >> 1) | 0x80
        return {"action": "completed", "row": row}
    if ram[STATUS_TEST_DISQ[0]] == STATUS_TEST_DISQ[1]:
        standings_select_route(m, route)
        for x in range(11, -1, -1):
            ram[0x786B + x] = m.rom[TAB_8CF0 + x]
        ram[STANDINGS_ROW] = DISQ_ROW
        ram[STANDINGS_FLAG] = (ram[STANDINGS_FLAG] >> 1) | 0x80
        return {"action": "disqualified", "row": DISQ_ROW}
    return {"action": "none"}


# ---- leg timer allowance (map_select_dest, $B8E7-$B92B: the pick loads the leg miles and the timer)

TAB_86E1 = 0x86E1        # leg miles (table index X = the destination, 0-15)
TAB_87C8 = 0x87C8
TAB_87D8 = 0x87D8        # allowance hours (BCD)
TAB_87E8 = 0x87E8        # allowance minutes (BCD)


def leg_miles_for(rom: bytes | bytearray, x: int) -> tuple[int, int]:
    """$B8EC-$B908: F3 = tab_86E1[X] >> 4; F4 = (tab_86E1[X] << 4) | (tab_87C8[X] >> 4)  (BCD miles, 3 digits)."""
    t = rom[TAB_86E1 + x]
    return t >> 4, ((t << 4) & 0xF0) | (rom[TAB_87C8 + x] >> 4)


def leg_timer_load(rom: bytes | bytearray, x: int, carry_min: int, carry_hours: int) -> tuple[int, int]:
    """$B90B-$B929: timer minutes ($37) and hours ($38) of the leg = allowance[X] + carry ($A2:$A3), decimal.
    Minutes wrap at 60 (SBC #$60) and carry one into the hours. Returns (minutes, hours)."""
    a, c = dec_adc(rom[TAB_87E8 + x], carry_min, 0)
    if c:                                   # B913: SBC #$60 with the carry from the ADC; SEC; BCS (taken)
        a, _ = dec_sbc(a, 0x60, 1)
        c = 1
        y = a                               # TAY; BCS L_B922 (carry set)
    else:                                   # B918: STA $A7; SEC; SBC #$60
        a7 = a
        a2, c2 = dec_sbc(a, 0x60, 1)
        if c2:
            y, c = a2, 1
        else:
            y, c = a7, 0                    # LDY $A7
    hours, _ = dec_adc(rom[TAB_87D8 + x], carry_hours, c)
    return y, hours


STICK_DIRS = 0x910E      # map_stick_dirs: 8 stick nibbles
CITY_LEG_ROW = 0x86C8    # city -> offset into the 8-entry leg rows at $8600 (destination, hazard) / $8700 (terrain)


def map_select_dest(m: Machine, a: int) -> bool:
    """$B8A7-$B929 map_select_dest with A = PORTA (leg_end calls it with A = $07, $A6CD). False = no direction matched
    (the 6502 goes to race_end_check without writing). Writes $3D, $32, $A9, $A8, $3A, $39, $F3, $F4, $37, $38, $AD.
    The status line (B92C), the beep and the scroller are not modelled here (status_index below)."""
    ram, rom = m.ram, m.rom
    a = (a | ram[ROUTE_MODE]) & 0x0F & ram[PLAYER_GAME]
    dirs = rom[STICK_DIRS:STICK_DIRS + 8]
    for y in range(7, -1, -1):
        if dirs[y] == a:
            break
    else:
        return False
    row = rom[CITY_LEG_ROW + ram[CITY_FROM]] + y
    ram[0xAD] = ram[CITY_TO] = rom[0x8600 + row] & 0x1F
    ram[0x32] = rom[0x8600 + row] >> 5
    ram[0xA9] = ram[0x32] + 9 if ram[0x32] else 0
    ram[0xA8] = rom[0x8700 + row]
    x = ram[0xA8] & 0x0F
    ram[0x3A] = rom[TAB_86E1 + x]
    ram[0x39] = rom[TAB_87C8 + x]
    ram[LEG_MILES_HI], ram[0xF4] = leg_miles_for(rom, x)
    ram[TIMER_LO], ram[TIMER_HI] = leg_timer_load(rom, x, ram[CARRY_MIN], ram[CARRY_HOURS])
    return True


def status_index(m: Machine) -> int:
    """$B92C-$B93E: the status line of the picked leg."""
    if m.ram[0xA9]:
        return m.ram[0xA9]
    t = m.ram[0xA8] >> 4
    return t + 3 if t >= 5 else 0


# ---- S6-2b: map_mark_leg, the status line scroll byte, the tune counter, new game, name save

TAB_93FA = 0x93FA        # city -> map bitmap address hi
TAB_9415 = 0x9415        # city -> map bitmap address lo
TAB_1086 = 0x1086        # visited pattern (3 rows)
TAB_1089 = 0x1089        # not visited pattern
TAB_1096 = 0x1096        # keep mask (3 rows)
ROUTE_START = 0x1075
ROUTE_END = 0x107A
MSG_START = 0x5D
MSG_END = 0xD4
TUNE_DELAY = 0x14


def city_mark_addr(rom: bytes | bytearray, city: int) -> int:
    return (rom[TAB_93FA + city] << 8) | rom[TAB_9415 + city]


def map_mark_leg(m: Machine, y: int) -> None:
    """$8155: Y = city. $B7 bit 7 set = mark (one city; Tour $35 = 0: a newly marked city does $36 += 1), clear =
    unmark cities Y..0. Rows are written third to first (X = 2..0, +32 each): the test byte is the third write."""
    ram, rom = m.ram, m.rom
    while True:
        addr = city_mark_addr(rom, y)
        last = 0
        for x in (2, 1, 0):
            last = ram[addr]
            pat = TAB_1086 if ram[ZP_B7] & 0x80 else TAB_1089
            ram[addr] = (last & rom[TAB_1096 + x]) | rom[pat + x]
            addr += 32
        if ram[ZP_B7] & 0x80:
            break
        y -= 1
        if y < 0:
            return
    if last & 0x0C == 0x04 and ram[ROUTE_MODE] == 0:
        ram[ROUTE_GOAL] = (ram[ROUTE_GOAL] + 1) & 0xFF


def visited_cities(m: Machine) -> set:
    """The cities whose map mark is in the visited pattern (third row of the mark, bits 3-2 = 10)."""
    return {c for c in range(25) if m.ram[city_mark_addr(m.rom, c) + 64] & 0x0C == 0x08}


def map_scroll(m: Machine) -> None:
    """Map DLI $8FD1-$8FED, one map frame: $070D += 2 when frame_ctr & 7 == 0 (HSCROL 7); >= $D4 -> $5D."""
    ram = m.ram
    if ram[0x02] & 7:
        return
    v = (ram[MSG_TIMER] + 2) & 0xFF
    ram[MSG_TIMER] = MSG_START if v >= MSG_END else v


def tune_step(m: Machine) -> bool:
    """$A60A-$A668 without the sound: one frame with $5D != 0. True = the tune is over (leg_end on this frame)."""
    ram = m.ram
    ram[TUNE_DELAY] = (ram[TUNE_DELAY] - 1) & 0xFF
    if ram[TUNE_DELAY] & 0x80:
        player = ram[PLAYER_GAME] & 0x80
        ram[TUNE_DELAY] = 2 if player else 7
        y = (ram[TUNE_STEP] + 1) & 0xFF
        if y == (0x60 if player else 0x22):
            y = 0
        ram[TUNE_STEP] = y
    return ram[TUNE_STEP] == 0


def new_game(m: Machine, route: int) -> None:
    """start_pressed $A3BE-$A41C and screen_enter $A250-$A261: the game state (not the road display, sound or the map
    bitmap other than the city marks). The caller then runs map_select_dest(m, 0x07) and race_end_check."""
    ram, rom = m.ram, m.rom
    ram[0x03] = 2                                    # beep
    ram[0xBA] = 0x14
    for x in range(0x14, -1, -1):
        ram[0x5F + x] = 0
    ram[PLAYER_GAME] = 0xFF
    for a in (0x1B, 0x1A, 0x19, 0x20, 0x34, 0xA2, 0xA3):
        ram[a] = 0
    ram[0x74] = 0xFF
    ram[0x75] = (ram[0x79] << 2) & 0xFF
    set_status_line(m, 1)
    ram[MODE] = (ram[MODE] >> 1) | 0x80
    for x in range(0x4D, -1, -1):                    # sub_7BC1
        ram[0x09A4 + x] = 0x0E
    ram[ROUTE] = route
    a = rom[ROUTE_START + route]
    if route == 4:
        a = 0
        ram[ROUTE_MODE] = 0
    else:
        ram[ROUTE_MODE] = 4                          # left by warm_start $A200-$A208 for this route
    ram[CITY_FROM] = a
    ram[ROUTE_GOAL] = rom[ROUTE_END + route]
    ram[ZP_B7] >>= 1                                 # CLC / ROR: unmark all
    map_mark_leg(m, 0x18)
    ram[ZP_B7] = (ram[ZP_B7] >> 1) | 0x80            # SEC / ROR: mark the start city
    map_mark_leg(m, ram[CITY_FROM])
    sub_8000_state(m)
    ram[0x0A] = 0x14
    ram[0x5A] = 0x78
    ram[0x76] = 0x24
    ram[TIMER_LO] = 0x24
    ram[0x23] = 0x2A


def sub_8000_state(m: Machine) -> None:
    """The state writes of sub_8000 (map entry: new game, OPTION, leg end); drawing and PMG not modelled."""
    ram = m.ram
    for a in (0x15, 0x16, 0x17, 0x1F, 0x6B, 0x2C, 0x24, 0x29, 0x34, TUNE_STEP, 0x5F, 0x69, 0xC9, 0x1C):
        ram[a] = 0
    for x in range(7):
        ram[0x62 + x] = 0
    ram[0x6C] = 0x90
    ram[0x20] &= 0x9F
    ram[MSG_TIMER] = MSG_START
    ram[0x0913] = ram[0x0914] = ram[0x0915] = 0x10
    ram[0x42] = m.rom[0x90FE + ram[0x79]]
    ram[ZP_CC] = 0x0E                                # $8075-$807B: marker and name pointer high bytes
    ram[ZP_B2] = 0x88


def from_city(m: Machine) -> int:
    """sub_8000 $807D, $8099-$80B2: the city shown as FROM."""
    ram = m.ram
    x = ram[CITY_FROM]
    if (ram[ROUTE_MODE] << 1) & 0xFF:
        if x == ram[ROUTE_GOAL]:
            x = m.rom[ROUTE_START + ram[ROUTE]]
    elif ram[ROUTE_GOAL] >= 0x34:
        x = m.rom[ROUTE_START + ram[ROUTE]]
    return x


def city_text(m: Machine, city: int) -> bytes:
    """The 13-cell name field as sub_8000 / race_end_check build it."""
    ptr = m.rom[CITY_NAME_LO + city] | 0x8800
    out = bytearray(13)
    pos = (m.rom[ptr] >> 6) & 3
    out[pos] = m.rom[ptr] & 0x3F
    k = 1
    while True:
        b = m.rom[ptr + k]
        out[pos + k] = b & 0x7F
        if b & 0x80:
            return bytes(out)
        k += 1


def name_save(m: Machine) -> None:
    """sub_79DF (name entry done): ($9B + 1) 19 bytes -> record ($9D); then the 4 date digits at screen offsets 18, 19,
    21, 22 -> 2 BCD bytes at record offsets 17, 18 (the name is the 17 bytes 0-16)."""
    ram = m.ram
    ram[0x9B] = (ram[0x9B] + 1) & 0xFF
    src = ram[0x9B] | (ram[0x9C] << 8)
    dst = ram[0x9D] | (ram[0x9E] << 8)
    for y in range(0x12, -1, -1):
        ram[dst + y] = ram[(src + y) & 0xFFFF]
    y = 0x12
    for x in range(2):
        a8 = (ram[(src + y) & 0xFFFF] << 4) & 0xFF
        y += 1
        ram[0x077A + x] = (ram[(src + y) & 0xFFFF] & 0x0F) | a8
        y += 2
    ram[dst + 0x12] = ram[0x077B]
    ram[dst + 0x11] = ram[0x077A]


# ---- self test of the BCD primitives (the NMOS decimal rules for valid BCD equal decimal arithmetic)

def selftest() -> int:
    bad = 0
    for a in range(100):
        for b in range(100):
            for c in (0, 1):
                r, cy = dec_adc(bcd_byte(a), bcd_byte(b), c)
                t = a + b + c
                if r != bcd_byte(t % 100) or cy != (1 if t >= 100 else 0):
                    bad += 1
                r, cy = dec_sbc(bcd_byte(a), bcd_byte(b), c)
                t = a - b - (1 - c)
                if r != bcd_byte(t % 100) or cy != (1 if t >= 0 else 0):
                    bad += 1
    print(f"selftest: BCD ADC/SBC over all valid pairs, carry in 0/1: {'PASS' if bad == 0 else f'FAIL {bad}'}")
    return bad


# ---- validation against the Atari data

def load_image() -> bytes:
    data = IMAGE.read_bytes()
    if len(data) != 0xC000:
        raise SystemExit(f"image size {len(data)} != 49152")
    return data


def load_dump(path: Path) -> bytes:
    data = path.read_bytes()
    if len(data) != 0xC000:
        raise SystemExit(f"dump {path} is {len(data)} bytes")
    return data


def trace_samples(path: Path) -> tuple[list[str], list[dict]]:
    j = json.loads(path.read_text(encoding="utf-8"))
    addrs = [f"{int(a.lstrip('$'), 16):02X}" for a in j["addrs"]]
    out = []
    for s in j["samples"]:
        out.append({"frame": s["frame"], "tok": s["tok"], "v": dict(zip(addrs, s["v"]))})
    return addrs, out


class Tally:
    def __init__(self, name: str, strict: bool):
        self.name = name
        self.strict = strict
        self.cases = 0
        self.mismatches = 0
        self.notes: list[str] = []

    def add(self, ok: bool, note: str = "") -> None:
        self.cases += 1
        if not ok:
            self.mismatches += 1
            if note and len(self.notes) < 12:
                self.notes.append(note)


def check_s62b(rom: bytes, dumps: dict, traces_dir: Path) -> list:
    """map_mark_leg, the FROM rule, name_save on the older dumps; the tune, scroll byte, new game, race end and Tour
    on the live captures of tools/atari_flow_trace.py."""
    out = []
    t_from = Tally("from_city (sub_8000 FROM rule): text == dump $0938 (map dumps)", strict=True)
    t_vis = Tally("map_mark_leg: visited cities in the dump bitmap == $36 - $1A (Tour dumps)", strict=True)
    t_name = Tally("name_save (sub_79DF): record == dump (dumps taken after a saved name)", strict=True)
    for name, d in dumps.items():
        m = Machine(d, rom)
        # cond_*: city_from poked after sub_8000 drew FROM (tools/atari_coverage.py); tourfin_*: $36 poked
        if d[MODE] & 0x80 and not d[STANDINGS_FLAG] & 0x80 and d[ZP_B2] == 0x88 and not name.startswith("cond_"):
            t_from.add(city_text(m, from_city(m)) == bytes(d[0x0938:0x0945]), f"{name}: from {d[CITY_FROM]}")
        if d[ROUTE] == 4 and d[ROUTE_MODE] == 0 and d[ROUTE_GOAL] > 0x1A and not name.startswith("tourfin_"):
            t_vis.add(len(visited_cities(m)) == d[ROUTE_GOAL] - 0x1A,
                      f"{name}: {len(visited_cities(m))} marked, $36 {d[ROUTE_GOAL]}")
        if d[STANDINGS_FLAG] & 0x80 and d[0xAE] < 10 and d[0xAF] >= 0x15:
            dst = d[0x9D] | (d[0x9E] << 8)
            m.ram[0x9B] = (m.ram[0x9B] - 1) & 0xFF
            m.ram[dst:dst + 19] = bytes(19)
            name_save(m)
            t_name.add(bytes(m.ram[dst:dst + 19]) == bytes(d[dst:dst + 19]),
                       f"{name}: model {bytes(m.ram[dst:dst + 19]).hex()} dump {bytes(d[dst:dst + 19]).hex()}")
    out += [t_from, t_vis, t_name]

    if not S62B_CAPTURE.exists():
        print(f"NOTE: {S62B_CAPTURE.name} missing, the S6-2b capture checks are skipped")
        return out
    cap = json.loads(S62B_CAPTURE.read_text(encoding="utf-8"))

    t_tune = Tally("tune_step: $14 / $5D per frame vs the live arrival and timeout tunes", strict=True)
    t_len = Tally("tune length: frames to the leg end from $14 at the start (live)", strict=True)
    seqs = [cap[r][k] for r in ("route", "over") for k in ("tune1", "tune2", "tune3")] + [cap["timeout"]["tune"]]
    for seq in seqs:
        start = None
        for i, (a, b) in enumerate(zip(seq, seq[1:])):
            if not a["tune"] or (b["f"] - a["f"]) & 0xFF != 1:
                continue
            if start is None:
                start = (i, a["t14"], a["tune"], a["player"])
            m = Machine(bytes(0x100), rom)
            m.ram[0x14], m.ram[0x5D], m.ram[0x5C] = a["t14"], a["tune"], a["player"]
            tune_step(m)
            t_tune.add((m.ram[0x14], m.ram[0x5D]) == (b["t14"], b["tune"]),
                       f"{a['t14']},{a['tune']} -> model {m.ram[0x14]},{m.ram[0x5D]} live {b['t14']},{b['tune']}")
            if b["tune"] == 0:
                m.ram[0x14], m.ram[0x5D], n = start[1], start[2], 0
                while not tune_step(m):
                    n += 1
                t_len.add(i + 1 - start[0] == n + 1, f"live {i + 1 - start[0]} model {n + 1}")
                break
    out += [t_tune, t_len]

    t_msg = Tally("map_scroll: $070D per map frame vs live (frames without a reset)", strict=True)
    for run in ("route", "over", "timeout", "tour"):
        for key in ("map0", "after"):
            seq = cap[run].get(key, [])
            for a, b in zip(seq, seq[1:]):
                if (b["f"] - a["f"]) & 0xFF != 1 or b["msg"] == 0x5D:
                    continue
                m = Machine(bytes(0x800), rom)
                m.ram[0x02], m.ram[MSG_TIMER] = b["f"], a["msg"]
                map_scroll(m)
                t_msg.add(m.ram[MSG_TIMER] == b["msg"], f"{run}/{key} f {b['f']}: {a['msg']} -> {b['msg']}")
    out.append(t_msg)

    t_new = Tally("new_game + default pick + race_end_check vs live after START (routes 1 and 4)", strict=True)
    for run, route in (("route", 1), ("tour", 4)):
        live = cap[run]["newgame"]
        m = Machine(rom, rom)
        new_game(m, route)
        map_select_dest(m, 0x07)
        frm = city_text(m, from_city(m)).hex()
        res = race_end_check(m)
        got = (m.ram[CITY_FROM], m.ram[CITY_TO], m.ram[ROUTE_GOAL], m.ram[ROUTE_MODE], m.ram[PLAYER_GAME], frm,
               res["to_text"].hex(), status_text(m, status_index(m)).hex())
        want = (live["from"], live["to"], live["goal"], live["rmode"], live["player"], live["from_txt"], live["to_txt"],
                live["status"])
        t_new.add(got == want, f"route {route}: {got} != {want}")
    out.append(t_new)

    t_end = Tally("race end / final standings vs live: $5C, FROM, TO, marker, $AE (goal, tie, timeout, Tour)", strict=True)
    for run, route in (("route", 1), ("over", 1), ("timeout", 1), ("tour", 4)):
        live = cap[run]["standings"]
        m = Machine(rom, rom)
        et = tuple(bytes.fromhex(live["et"]))
        row = standings_rank(m, route, et) if run != "timeout" else DISQ_ROW
        t_end.add(row == live["row"], f"{run}: row {row} live {live['row']} ET {live['et']}")
        if run != "timeout":
            m.ram[ROUTE], m.ram[ROUTE_MODE] = route, 0 if route == 4 else 4
            m.ram[ROUTE_GOAL], m.ram[CITY_FROM], m.ram[CITY_TO] = live["goal"], live["from"], live["to"]
            m.ram[PLAYER_GAME], m.ram[ZP_B2], m.ram[ZP_CC] = 0xFF, 0x88, 0x0E
            frm = city_text(m, from_city(m)).hex()
            res = race_end_check(m)
            t_end.add(res["game_over"] and live["player"] == 0 and live["marker"] == 0xFF and frm == live["from_txt"]
                      and res["to_text"].hex() == live["to_txt"], f"{run}: texts / marker {live['marker']}")
        flagged = next((r for r in cap[run]["after"] if r["flag"] & 0x80), None)
        t_end.add(flagged is not None and flagged["msg"] >= MSG_WAIT, f"{run}: no flag at $070D >= $7A")
    out.append(t_end)

    t_tour = Tally("Tour replay: leg_end + map_mark_leg: $36, FROM, TO, $5C per leg vs live", strict=True)
    m = Machine(rom, rom)
    new_game(m, 4)
    map_select_dest(m, 0x07)
    race_end_check(m)
    for i, leg in enumerate(cap["tour"]["legs"]):
        end = leg["end"]
        m.ram[CITY_TO] = leg["to"]
        m.ram[ZP_B7] = 0x80

        def city_hook(mm):
            sub_8000_state(mm)
        leg_end(m, mark_hook=map_mark_leg, city_hook=city_hook)
        frm = city_text(m, from_city(m)).hex()
        map_select_dest(m, 0x07)
        res = race_end_check(m)
        got = (m.ram[CITY_FROM], m.ram[ROUTE_GOAL], m.ram[PLAYER_GAME], frm, res["to_text"].hex())
        want = (end["from"], end["goal"], end["player"], end["from_txt"], end["to_txt"])
        t_tour.add(got == want, f"leg {i + 1}: {got} != {want}")
    out.append(t_tour)
    return out


def check(dumps_dir: Path, traces_dir: Path) -> int:
    rom = load_image()
    results: list[Tally] = []
    selftest_bad = selftest()

    dumps = {p.name[:-len("_ram.bin")]: load_dump(p) for p in sorted(dumps_dir.glob("*_ram.bin"))}
    print(f"dumps: {len(dumps)} from {dumps_dir}")

    # (0) the ROM tables used by the model are the same bytes as the RAM copies in the dumps (not written by the game)
    t_tables = Tally("tables: model ROM image == dump RAM at the tables", strict=True)
    tables = [(TAB_92AD, 14), (TAB_92BB, 14), (TAB_9328, 5), (TAB_94AD, 28), (TAB_9516, 28), (CITY_NAME_LO, 28),
              (TAB_40A6, 0x60), (TAB_8CF0, 12), (STANDINGS_DATE_OFS, 10), (STANDINGS_ROW_OFS, 10), (TAB_96AD, 9),
              (TAB_86E1, 16), (TAB_87C8, 16), (TAB_87D8, 16), (TAB_87E8, 16)]
    for name, d in dumps.items():
        for base, n in tables:
            got = bytes(d[base:base + n])
            want = bytes(rom[base:base + n])
            if base == TAB_40A6:
                # index 0x0E (not a BCD minute) is RAM in some dumps: the game writes there
                got, want = got[:0x0E] + got[0x0F:], want[:0x0E] + want[0x0F:]
            t_tables.add(got == want, f"{name} table {base:04X}")
    results.append(t_tables)

    # (1) avg_mph. BD:BE is the last avg_mph result of ANY caller (leg end, dashboard, standings), so only the
    # leg-end snapshots are strict: the trace shows the leg end, the MPH screen digits equal BD:BE.
    t_avg = Tally("avg_mph: BD:BE vs dump, all dumps (info: other callers overwrite BD:BE)", strict=False)
    t_avg_leg = Tally("avg_mph: BD:BE vs dump, leg-end snapshots (arrive_b, arrive_c, cl_map)", strict=True)
    for name, d in dumps.items():
        m = Machine(d, rom)
        avg = avg_mph(m)
        got = (d[0xBD], d[0xBE])
        t_avg.add(avg == got, f"{name}: model {avg} dump {got}")
        if name in ("arrive_b", "arrive_c", "cl_map"):
            digits_ok = tuple(d[a] for a in MPH_DIGITS) == mph_digits(*avg)
            t_avg_leg.add(avg == got and digits_ok, f"{name}: model {avg} dump {got} digits {digits_ok}")
    results += [t_avg, t_avg_leg]

    # (2) race_end_check on the map dumps: $C6, $CB, $B1, TO text, the marker bytes; $5C = 0 is the race end
    t_re = Tally("race_end_check: C6 / CB / B1 / TO text / marker vs dump (map dumps, $3E bit7)", strict=True)
    t_re_flag = Tally("race_end_check: game-over flag vs $5C (map dumps; 5C=0 can also come from timer_out)", strict=False)
    for name, d in dumps.items():
        if not d[MODE] & 0x80:
            continue
        m = Machine(d, rom)
        out = race_end_check(m)
        ok_c6 = m.ram[ZP_C6] == d[ZP_C6]
        ok_cb = m.ram[ZP_CB] == d[ZP_CB]
        ok_b1 = m.ram[ZP_B1] == d[ZP_B1]
        ok_txt = bytes(d[TO_NAME:TO_NAME + 13]) == out["to_text"]
        mk = out["marker_addr"]
        ok_mk = bytes(d[mk:mk + 5]) == bytes(rom[TAB_9328:TAB_9328 + 5]) if mk < 0xC000 - 5 else False
        t_re.add(ok_c6 and ok_cb and ok_b1 and ok_txt, f"{name}: C6 {m.ram[ZP_C6]:02X}/{d[ZP_C6]:02X} CB "
                 f"{m.ram[ZP_CB]:02X}/{d[ZP_CB]:02X} B1 {m.ram[ZP_B1]:02X}/{d[ZP_B1]:02X} text {ok_txt}")
        t_re.add(ok_mk, f"{name}: marker at {mk:04X} not the 5 tab_9328 bytes")
        t_re_flag.add((d[PLAYER_GAME] == 0) == out["game_over"],
                      f"{name}: model game_over {out['game_over']} dump 5C {d[PLAYER_GAME]:02X} "
                      f"route_mode {d[ROUTE_MODE]} from {d[CITY_FROM]} goal {d[ROUTE_GOAL]} to {d[CITY_TO]}")
    results += [t_re, t_re_flag]

    # (3) game over texts: the status line in the dump is one of the 14 texts; the text for 6 / 5 has the test chars
    t_status = Tally("status line: dump $0980 text is one of the 14 table texts (map dumps)", strict=True)
    texts = [status_text(Machine(b"\0" * 0xC000, rom), i) for i in range(14)]
    for name, d in dumps.items():
        if d[MODE] & 0x80:
            line = bytes(d[STATUS_LINE:STATUS_LINE + 32])
            t_status.add(line in texts, f"{name}: status line {line.hex()}")
    results.append(t_status)
    t_test = Tally("status test: 'R' at $0980 only for text 6, 'I' at $0982 only for text 5", strict=True)
    idx_r = [i for i, t in enumerate(texts) if t[0] == 0x32]
    idx_i = [i for i, t in enumerate(texts) if t[2] == 0x29]
    t_test.add(idx_r == [6] and idx_i == [5], f"R at {idx_r}, I at {idx_i}")
    results.append(t_test)

    # (4) standings: default page check; rank and insert against the dumps' pages and AE
    standings = json.loads(STANDINGS_JSON.read_text(encoding="utf-8"))
    t_def = Tally("standings: default pages in the image == atari_standings.json (routes 1-4)", strict=True)
    for rk, rt in standings["routes"].items():
        route = int(rk)
        raws = [r["raw"] for r in rt["rows"]]
        page = standings_page(route)
        img = bytes(rom[page:page + 250])
        t_def.add(img == bytes.fromhex("".join(raws)), f"route {route} image page != json")
    results.append(t_def)

    # Dumps with the standings flag ($077E bit 7) set: the rank the flag run computed (model, from the default page
    # and the dump's ET) must equal the dump's $AE, and the page must be the default with that one insert.
    # The disqualified runs (AE = 10) must leave the page at the default.
    t_rank = Tally("standings: rank (model, default page, dump ET) vs dump $AE (flagged dumps)", strict=True)
    t_ins = Tally("standings: insert of the model vs dump page (flagged dumps, AE < 10)", strict=True)
    t_disq = Tally("standings: disqualified (AE = 10): page == default (flagged dumps)", strict=True)
    t_name = Tally("standings: new row name/date = $80 blank (info: the dumps hold the typed name, name entry input)",
                   strict=False)
    t_786 = Tally("final_standings_check: $786B block == $0905-$090A (completed flagged dumps)", strict=True)
    for name, d in sorted(dumps.items()):
        if not (d[STANDINGS_FLAG] & 0x80):
            continue
        route = d[ROUTE]
        page = standings_page(route)
        default = bytes(rom[page:page + 250])
        pre = bytearray(d)
        pre[page:page + 250] = default
        m2 = Machine(pre, rom)
        row = standings_rank(m2, route)
        # row 10 is also a completed race outside the table: the disqualified one has the 'I' text ($0982)
        if d[STANDINGS_ROW] == DISQ_ROW and d[STATUS_TEST_DISQ[0]] == STATUS_TEST_DISQ[1]:
            t_disq.add(bytes(d[page:page + 250]) == default, f"{name}: page changed on a disqualified run")
            t_disq.add(bytes(d[0x786B:0x7877]) == bytes(rom[TAB_8CF0:TAB_8CF0 + 12]),
                       f"{name}: $786B block != tab_8CF0")
            continue
        t_rank.add(row == d[STANDINGS_ROW], f"{name}: model row {row} dump AE {d[STANDINGS_ROW]} ET "
                   f"{d[ET_HI]:02X}{d[ET_MID]:02X}{d[ET_MIN]:02X} route {route}")
        # the $786B block: completed copies $0905-$090A (6 B); the dump's own copy is compared
        t_786.add(bytes(d[0x786B:0x7871]) == bytes(d[0x0905:0x090B]), f"{name}: $786B block != $0905-$090A")
        standings_insert(m2, route, d[STANDINGS_ROW])
        if d[STANDINGS_ROW] >= 10:                # completed but outside the table: no row written
            t_ins.add(bytes(d[page:page + 250]) == default, f"{name}: page changed for row 10")
            continue
        # the name and date of the new row (bytes 0-18) come from name entry (an input): compared separately
        row0 = page + 25 * d[STANDINGS_ROW]
        want = bytearray(d[page:page + 250])
        got = bytearray(m2.ram[page:page + 250])
        name_bytes = want[row0 - page:row0 - page + 19]
        for i in range(19):
            want[row0 - page + i] = got[row0 - page + i]
        t_ins.add(got == want, f"{name}: page {page:04X} insert mismatch outside the name (AE {d[STANDINGS_ROW]})")
        t_name.add(bytes(name_bytes) == bytes(got[row0 - page:row0 - page + 19]),
                   f"{name}: new row name/date {bytes(name_bytes).hex()} (name entry input)")
    results += [t_rank, t_ins, t_name, t_disq, t_786]

    # (5) leg_end transitions in the live traces (10-frame samples): carry, miles, city, mode
    t_leg = Tally("leg_end: carry $A2:$A3, total $6E-$70, city_from, mode, on the live trace transitions", strict=True)
    # The leg miles $F3:$F4 are set when the destination is picked (map), so they are read from a driving dump of
    # the same leg (finish_a: driving, total 0, leg 1 = 834 miles, the leg the arrive/timerout traces drive).
    drv = dumps["finish_a"]
    assert not drv[MODE] & 0x80 and drv[MILES_TOTAL:MILES_TOTAL + 3] == bytes(3)
    leg_miles = (drv[LEG_MILES_HI], drv[LEG_MILES_LO])
    for tr in ("arrive.json", "timerout.json"):
        path = traces_dir / tr
        if not path.exists():
            continue
        _, samples = trace_samples(path)
        for a, b in zip(samples, samples[1:]):
            va, vb = a["v"], b["v"]
            # a leg end: the carry ($A2:$A3) and the total ($6E-$70) change in the same window
            if (va["A2"], va["A3"]) == (vb["A2"], vb["A3"]) or (va["6E"], va["6F"], va["70"]) == (vb["6E"], vb["6F"], vb["70"]):
                continue
            d = bytearray(drv)
            for k in ("37", "38", "6E", "6F", "70", "71", "72", "73", "3C", "3D", "3E", "5C", "A2", "A3"):
                d[int(k, 16)] = va[k]
            d[LEG_MILES_HI], d[LEG_MILES_LO] = leg_miles
            m = Machine(d, rom)
            leg_end(m)
            want = {k: vb[k] for k in ("A2", "A3", "6E", "6F", "70", "3C", "3E")}
            got = {k: m.ram[int(k, 16)] for k in want}
            t_leg.add(got == want, f"{tr} f{a['frame']}->f{b['frame']}: model {got} trace {want}")
    results.append(t_leg)

    # (5b) the leg miles table and the timer allowance load at the pick ($B8E7-$B929), on the two pick transitions
    t_miles = Tally("leg miles table (tab_86E1/tab_87C8): every dump's $F3:$F4 is one of the 16 entries (or 0000)",
                    strict=True)
    table_miles = {leg_miles_for(rom, x) for x in range(16)} | {(0, 0)}
    for name, d in dumps.items():
        t_miles.add((d[LEG_MILES_HI], d[LEG_MILES_LO]) in table_miles, f"{name}: F3:F4 {d[LEG_MILES_HI]:02X}{d[LEG_MILES_LO]:02X}")
    results.append(t_miles)
    t_alw = Tally("leg timer load at the pick: allowance[X] + carry ($A2:$A3) vs the trace timer (arrive, finish)",
                  strict=True)
    for tr, ref in (("arrive.json", "arrive_c"), ("finish.json", "finish_b")):
        path = traces_dir / tr
        if not path.exists():
            continue
        _, samples = trace_samples(path)
        for a, b in zip(samples, samples[1:]):
            va, vb = a["v"], b["v"]
            if va["3D"] == vb["3D"] or (va["37"], va["38"]) == (vb["37"], vb["38"]):
                continue
            if (va["5C"] & 0x80) == 0 or (va["3E"] & 0x80) == 0:
                continue
            x = next((i for i in range(16) if leg_miles_for(rom, i) == (dumps[ref][LEG_MILES_HI], dumps[ref][LEG_MILES_LO])), None)
            # the carry is $A2:$A3 (the leg-end copy of the timer); finish.json has no $A2/$A3, the timer is frozen
            # on the map so the pre-pick timer is the same value there
            carry_min, carry_hours = va.get("A2", va["37"]), va.get("A3", va["38"])
            got = leg_timer_load(rom, x, carry_min, carry_hours) if x is not None else None
            t_alw.add(got == (vb["37"], vb["38"]), f"{tr} f{a['frame']}->f{b['frame']}: X {x} model {got} trace "
                      f"{(vb['37'], vb['38'])} (carry {carry_min},{carry_hours})")
    results.append(t_alw)

    # (5c) the default destination of leg_end ($A6CD: map_select_dest with A = $07) against the dumps taken on the map
    # after a leg with no stick input (arrive_b/c, cl_map), and no pick after a timeout (timerout_b/c: $5C = 0)
    t_def_pick = Tally("leg-end default pick: $3D, $A8, $3A/$39, $F3/$F4, $37/$38, status vs the map dumps after a leg", strict=True)
    for name in ("arrive_b", "arrive_c", "cl_map"):
        d = dumps[name]
        m = Machine(d, rom)
        m.ram[PLAYER_GAME] = 0xFF
        ok = map_select_dest(m, 0x07)
        keys = (CITY_TO, 0xA8, 0x3A, 0x39, LEG_MILES_HI, 0xF4, TIMER_LO, TIMER_HI)
        got = [m.ram[k] for k in keys]
        want = [d[k] for k in keys]
        line = bytes(d[STATUS_LINE:STATUS_LINE + 32]) == status_text(m, status_index(m))
        t_def_pick.add(ok and got == want and line, f"{name}: model {got} dump {want} status line {line}")
    for name in ("timerout_b", "timerout_c"):
        d = dumps[name]
        m = Machine(d, rom)
        ok = map_select_dest(m, 0x07)
        t_def_pick.add(not ok and d[PLAYER_GAME] == 0 and m.ram == bytearray(d), f"{name}: pick {ok} 5C {d[PLAYER_GAME]}")
    results.append(t_def_pick)

    # (6) countdown: the timer moves by whole minutes, one per 32 frames (bounds on the sample windows)
    t_cd = Tally("timer_tick: minutes lost between samples in the window of 32-frame ticks (bounds)", strict=True)
    for tr in ("arrive.json", "timerout.json", "finish.json"):
        path = traces_dir / tr
        if not path.exists():
            continue
        _, samples = trace_samples(path)
        for a, b in zip(samples, samples[1:]):
            if str(b["tok"]).startswith("poke") or str(a["tok"]).startswith("poke"):
                continue
            va, vb = a["v"], b["v"]
            ta = bcd(va["38"]) * 60 + bcd(va["37"])
            tb = bcd(vb["38"]) * 60 + bcd(vb["37"])
            if tb >= ta or tb == 0 and vb["38"] == 1:
                continue            # no countdown, or the timer_out set $38 = 1
            lost = ta - tb
            span = b["frame"] - a["frame"]
            lo, hi = span // 32, -(-span // 32)
            t_cd.add(lo <= lost <= hi, f"{tr} f{a['frame']}->f{b['frame']}: lost {lost} in {span} frames")
    results.append(t_cd)

    # (6b) final standings decision on the finish trace: the first sample with $070D >= $7A and the 'R' test
    t_fs = Tally("final_standings_check: decision and $AE at the first sample with $070D >= $7A (finish.json)",
                 strict=True)
    path = traces_dir / "finish.json"
    if path.exists():
        _, samples = trace_samples(path)
        # trace values are decimal; the first sample after the finish with the message timer at or above $7A
        hit = next((s for s in samples if s["frame"] > 1000 and s["v"]["70D"] >= MSG_WAIT
                    and s["v"]["980"] == 0x32), None)
        if hit is not None:
            v = hit["v"]
            d = bytearray(dumps["finish_b"])
            for k in ("37", "38", "71", "72", "73", "AE"):
                d[int(k, 16)] = v[k]
            d[0x5C] = v["5C"]
            d[STATUS_LINE] = v["980"]
            d[STATUS_LINE + 2] = v["982"]
            d[MSG_TIMER] = v["70D"]
            d[ROUTE] = 1
            d[STANDINGS_FLAG] = 0
            d[standings_page(1):standings_page(1) + 250] = rom[standings_page(1):standings_page(1) + 250]
            m = Machine(d, rom)
            res = final_standings_check(m)
            t_fs.add(res["action"] == "completed" and m.ram[STANDINGS_ROW] == v["AE"],
                     f"f{hit['frame']}: model {res} vs trace AE {v['AE']} (flag set at the next samples)")
    results.append(t_fs)

    # (7) timer_out: the status and flags it leaves, on the dumps that come from it
    t_to = Tally("timer_out: post-state constants $5C, $38, tab_7564, status 5 (3 timeout dumps of one run)",
                 strict=True)
    for name, d in dumps.items():
        if not name.startswith("timerout"):
            continue
        m = Machine(d, rom)
        timer_out(m)
        ok = (m.ram[PLAYER_GAME] == d[PLAYER_GAME] and m.ram[TIMER_HI] == d[TIMER_HI]
              and m.ram[TAB_7564] == d[TAB_7564]
              and bytes(m.ram[STATUS_LINE:STATUS_LINE + 32]) == bytes(d[STATUS_LINE:STATUS_LINE + 32]))
        t_to.add(ok, f"{name}: status/flags differ")
    results.append(t_to)

    results += check_s62b(rom, dumps, traces_dir)

    # report
    print()
    print(f"{'check':<100} {'cases':>6} {'mism':>5}  kind")
    total_strict = 0
    for t in results:
        kind = "strict" if t.strict else "info"
        print(f"{t.name:<100} {t.cases:>6} {t.mismatches:>5}  {kind}")
        if t.strict:
            total_strict += t.mismatches
        for n in t.notes:
            print(f"      - {n}")
    print(f"selftest BCD: {'PASS' if selftest_bad == 0 else 'FAIL'}")
    print("strict mismatches:", total_strict + selftest_bad)
    return 0 if (total_strict + selftest_bad) == 0 else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--dumps", type=Path, default=DEFAULT_DUMPS)
    c.add_argument("--traces", type=Path, default=DEFAULT_DUMPS)
    sub.add_parser("selftest")
    args = ap.parse_args(argv)
    if args.cmd == "selftest":
        return 1 if selftest() else 0
    return check(args.dumps, args.traces)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
