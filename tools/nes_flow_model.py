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
        if d[STANDINGS_ROW] == DISQ_ROW:
            t_disq.add(bytes(d[page:page + 250]) == default, f"{name}: page changed on a disqualified run")
            t_disq.add(bytes(d[0x786B:0x7877]) == bytes(rom[TAB_8CF0:TAB_8CF0 + 12]),
                       f"{name}: $786B block != tab_8CF0")
            continue
        t_rank.add(row == d[STANDINGS_ROW], f"{name}: model row {row} dump AE {d[STANDINGS_ROW]} ET "
                   f"{d[ET_HI]:02X}{d[ET_MID]:02X}{d[ET_MIN]:02X} route {route}")
        # the $786B block: completed copies $0905-$090A (6 B); the dump's own copy is compared
        t_786.add(bytes(d[0x786B:0x7871]) == bytes(d[0x0905:0x090B]), f"{name}: $786B block != $0905-$090A")
        standings_insert(m2, route, d[STANDINGS_ROW])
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
