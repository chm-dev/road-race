#!/usr/bin/env python3
"""Stage 5 step 2: Python model of the Atari road objects (traffic) - spawn, traffic speed, odd geometry
pass and object projection - validated against the Altirra road traces (`tests/data/road_trace_*.json.gz`).

Hand transcription of the original 6502 code (carry-exact), plus a small host 6502 interpreter that runs the
original bytes from the load image (independent cross-check and exact instruction cycle counts):

    object_step(m, rnd)      $AC77-$AEDF  police hold/timer, object count $C2, $61 band scroll (odd frames),
                                          band shift, spawn ($AD83 RANDOM, sub_83EF), traffic speed $76,
                                          radar_trigger, band pointer $09 (odd)
    odd_pass(m, override)    $AF85-$B177  road_geometry with the odd-frame object projection hook ($B07F-$B170);
                                          `override` = 26 slope bytes to project with instead of the pass's own
                                          (the "reuse the previous even frame's slopes" test)
    Cpu                      NMOS 6502 interpreter, cycles = base + branch taken + page cross (no DMA)

Write-up: docs/STAGE5_TRAFFIC_RE.md. Run:

    python -I tools/atari_traffic_model.py                 # all traces: validation + reuse test + costs
    python -I tools/atari_traffic_model.py --json out.json # also dump the per-frame mismatch detail
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import road_model as rm          # noqa: E402  (load_image, adc/sbc, geometry for the even pass)
import road_validate as rv       # noqa: E402  (trace loader)

ROOT = rm.ROOT
TRACES = ("day", "night", "snow", "fog", "city", "city_skyline", "steering")
adc, sbc = rm.adc, rm.sbc

# --------------------------------------------------------------------------- host 6502 interpreter

_OPS: dict[int, tuple[str, str, int]] = {}


def _grp(mn: str, codes: str) -> None:
    modes = ("imm", "zp", "zpx", "abs", "absx", "absy", "indx", "indy")
    cyc = {"imm": 2, "zp": 3, "zpx": 4, "abs": 4, "absx": 4, "absy": 4, "indx": 6, "indy": 5}
    for md, c in zip(modes, codes.split()):
        if c != "--":
            _OPS[int(c, 16)] = (mn, md, (6 if md in ("absx", "absy", "indy") and mn == "STA" else
                                         5 if md in ("absx", "absy") and mn == "STA" else cyc[md]))


for _mn, _c in (("ORA", "09 05 15 0D 1D 19 01 11"), ("AND", "29 25 35 2D 3D 39 21 31"),
                ("EOR", "49 45 55 4D 5D 59 41 51"), ("ADC", "69 65 75 6D 7D 79 61 71"),
                ("STA", "-- 85 95 8D 9D 99 81 91"), ("LDA", "A9 A5 B5 AD BD B9 A1 B1"),
                ("CMP", "C9 C5 D5 CD DD D9 C1 D1"), ("SBC", "E9 E5 F5 ED FD F9 E1 F1")):
    _grp(_mn, _c)
_OPS[0x9D] = ("STA", "absx", 5); _OPS[0x99] = ("STA", "absy", 5); _OPS[0x91] = ("STA", "indy", 6)
for _mn, _b in (("ASL", 0x00), ("ROL", 0x20), ("LSR", 0x40), ("ROR", 0x60)):
    _OPS[_b + 0x0A] = (_mn, "acc", 2); _OPS[_b + 0x06] = (_mn, "zp", 5); _OPS[_b + 0x16] = (_mn, "zpx", 6)
    _OPS[_b + 0x0E] = (_mn, "abs", 6); _OPS[_b + 0x1E] = (_mn, "absx", 7)
for _mn, _b in (("DEC", 0xC0), ("INC", 0xE0)):
    _OPS[_b + 0x06] = (_mn, "zp", 5); _OPS[_b + 0x16] = (_mn, "zpx", 6)
    _OPS[_b + 0x0E] = (_mn, "abs", 6); _OPS[_b + 0x1E] = (_mn, "absx", 7)
_OPS.update({0x86: ("STX", "zp", 3), 0x96: ("STX", "zpy", 4), 0x8E: ("STX", "abs", 4),
             0xA2: ("LDX", "imm", 2), 0xA6: ("LDX", "zp", 3), 0xB6: ("LDX", "zpy", 4), 0xAE: ("LDX", "abs", 4),
             0xBE: ("LDX", "absy", 4),
             0x84: ("STY", "zp", 3), 0x94: ("STY", "zpx", 4), 0x8C: ("STY", "abs", 4),
             0xA0: ("LDY", "imm", 2), 0xA4: ("LDY", "zp", 3), 0xB4: ("LDY", "zpx", 4), 0xAC: ("LDY", "abs", 4),
             0xBC: ("LDY", "absx", 4),
             0xC0: ("CPY", "imm", 2), 0xC4: ("CPY", "zp", 3), 0xCC: ("CPY", "abs", 4),
             0xE0: ("CPX", "imm", 2), 0xE4: ("CPX", "zp", 3), 0xEC: ("CPX", "abs", 4),
             0x24: ("BIT", "zp", 3), 0x2C: ("BIT", "abs", 4),
             0x4C: ("JMP", "abs", 3), 0x6C: ("JMP", "ind", 5), 0x20: ("JSR", "abs", 6), 0x60: ("RTS", "imp", 6),
             0x40: ("RTI", "imp", 6), 0x9A: ("TXS", "imp", 2),
             0x48: ("PHA", "imp", 3), 0x68: ("PLA", "imp", 4), 0x08: ("PHP", "imp", 3), 0x28: ("PLP", "imp", 4)})
for _c, _mn in ((0x10, "BPL"), (0x30, "BMI"), (0x50, "BVC"), (0x70, "BVS"), (0x90, "BCC"), (0xB0, "BCS"),
                (0xD0, "BNE"), (0xF0, "BEQ")):
    _OPS[_c] = (_mn, "rel", 2)
for _c, _mn in ((0x18, "CLC"), (0x38, "SEC"), (0xB8, "CLV"), (0x58, "CLI"), (0x78, "SEI"),
                (0xD8, "CLD"), (0xF8, "SED"), (0xAA, "TAX"), (0xA8, "TAY"), (0x8A, "TXA"),
                (0x98, "TYA"), (0xE8, "INX"), (0xC8, "INY"), (0xCA, "DEX"), (0x88, "DEY"), (0xEA, "NOP")):
    _OPS[_c] = (_mn, "imp", 2)          # CLI/SEI/CLD/SED: the host does not emulate the I/D flags (no-op)
_PX = {"absx", "absy", "indy"}       # +1 on page cross for reads


class Cpu:
    """Minimal NMOS 6502 (no decimal mode: asserts D clear). RANDOM ($D20A) and PORTA ($D300) are hooks."""

    def __init__(self, mem: bytearray, rnd=None, porta: int = 0xFF):
        self.m = mem
        self.a = self.x = self.y = 0
        self.sp = 0xFF
        self.c = self.z = self.n = self.v = 0
        self.rnd = rnd or (lambda: 0)
        self.porta = porta
        self.cycles = 0
        self.by_pc: Counter = Counter()
        self.rnd_reads: list[tuple[int, int]] = []   # (pc, value)
        self.pc = 0
        self.hook = None                              # hook(cpu, pc) before each instruction (debug)

    def rd(self, a: int) -> int:
        if a == 0xD20A:
            v = self.rnd() & 0xFF
            self.rnd_reads.append((self.pc, v))
            return v
        if a == 0xD300:
            return self.porta
        return self.m[a]

    def wr(self, a: int, v: int) -> None:
        self.m[a] = v & 0xFF

    def nz(self, v: int) -> int:
        v &= 0xFF
        self.z = int(v == 0); self.n = v >> 7
        return v

    def push(self, v: int) -> None:
        self.m[0x100 + self.sp] = v & 0xFF; self.sp = (self.sp - 1) & 0xFF

    def pull(self) -> int:
        self.sp = (self.sp + 1) & 0xFF; return self.m[0x100 + self.sp]

    def run(self, pc: int, stop: set[int], limit: int = 200000) -> int:
        self.pc = pc
        m = self.m
        for _ in range(limit):
            if self.pc in stop:
                return self.pc
            pc0 = self.pc
            if self.hook:
                self.hook(self, pc0)
            op = m[pc0]
            mn, md, cyc = _OPS[op]
            b1 = m[(pc0 + 1) & 0xFFFF]; b2 = m[(pc0 + 2) & 0xFFFF]
            ea = None
            if md in ("imp", "acc"):
                self.pc = pc0 + 1
            elif md in ("imm", "zp", "zpx", "zpy", "indx", "indy", "rel"):
                self.pc = pc0 + 2
                if md == "zp": ea = b1
                elif md == "zpx": ea = (b1 + self.x) & 0xFF
                elif md == "zpy": ea = (b1 + self.y) & 0xFF
                elif md == "indx":
                    p = (b1 + self.x) & 0xFF; ea = m[p] | m[(p + 1) & 0xFF] << 8
                elif md == "indy":
                    base = m[b1] | m[(b1 + 1) & 0xFF] << 8; ea = (base + self.y) & 0xFFFF
                    if mn != "STA" and (base & 0xFF00) != (ea & 0xFF00): cyc += 1
            else:
                self.pc = pc0 + 3
                base = b1 | b2 << 8
                if md == "abs": ea = base
                elif md == "absx": ea = (base + self.x) & 0xFFFF
                elif md == "absy": ea = (base + self.y) & 0xFFFF
                elif md == "ind": ea = m[base] | m[(base & 0xFF00) | ((base + 1) & 0xFF)] << 8
                if md in _PX and mn not in ("STA", "ASL", "ROL", "LSR", "ROR", "INC", "DEC") and \
                        (base & 0xFF00) != (ea & 0xFF00):
                    cyc += 1
            val = (lambda: b1) if md == "imm" else (lambda: self.rd(ea))
            if mn == "LDA": self.a = self.nz(val())
            elif mn == "LDX": self.x = self.nz(val())
            elif mn == "LDY": self.y = self.nz(val())
            elif mn == "STA": self.wr(ea, self.a)
            elif mn == "STX": self.wr(ea, self.x)
            elif mn == "STY": self.wr(ea, self.y)
            elif mn == "ORA": self.a = self.nz(self.a | val())
            elif mn == "AND": self.a = self.nz(self.a & val())
            elif mn == "EOR": self.a = self.nz(self.a ^ val())
            elif mn == "ADC":
                v = val(); s = self.a + v + self.c
                self.v = int(((self.a ^ s) & (v ^ s) & 0x80) != 0); self.c = int(s > 0xFF); self.a = self.nz(s)
            elif mn == "SBC":
                v = val(); s = self.a - v - (1 - self.c)
                self.v = int(((self.a ^ v) & (self.a ^ s) & 0x80) != 0); self.c = int(s >= 0); self.a = self.nz(s)
            elif mn in ("CMP", "CPX", "CPY"):
                r = {"CMP": self.a, "CPX": self.x, "CPY": self.y}[mn]; v = val()
                self.c = int(r >= v); self.nz(r - v)
            elif mn == "BIT":
                v = val(); self.z = int((self.a & v) == 0); self.n = v >> 7; self.v = (v >> 6) & 1
            elif mn in ("ASL", "ROL", "LSR", "ROR"):
                v = self.a if md == "acc" else self.rd(ea)
                if mn == "ASL": c = v >> 7; v = v << 1
                elif mn == "ROL": c = v >> 7; v = v << 1 | self.c
                elif mn == "LSR": c = v & 1; v = v >> 1
                else: c = v & 1; v = v >> 1 | self.c << 7
                self.c = c; v = self.nz(v)
                if md == "acc": self.a = v
                else: self.wr(ea, v)
            elif mn in ("INC", "DEC"):
                v = self.nz(self.rd(ea) + (1 if mn == "INC" else -1)); self.wr(ea, v)
            elif mn == "INX": self.x = self.nz(self.x + 1)
            elif mn == "INY": self.y = self.nz(self.y + 1)
            elif mn == "DEX": self.x = self.nz(self.x - 1)
            elif mn == "DEY": self.y = self.nz(self.y - 1)
            elif mn == "TAX": self.x = self.nz(self.a)
            elif mn == "TAY": self.y = self.nz(self.a)
            elif mn == "TXA": self.a = self.nz(self.x)
            elif mn == "TYA": self.a = self.nz(self.y)
            elif mn == "CLC": self.c = 0
            elif mn == "SEC": self.c = 1
            elif mn == "CLV": self.v = 0
            elif mn in ("CLI", "SEI", "CLD", "SED"): pass    # the host keeps no I/D flags
            elif mn == "TXS": self.sp = self.x
            elif mn == "RTI":
                lo = self.pull(); hi = self.pull(); p = self.pull()
                self.n = p >> 7; self.v = (p >> 6) & 1; self.z = (p >> 1) & 1; self.c = p & 1
                self.pc = (hi << 8 | lo) & 0xFFFF
            elif mn == "NOP": pass
            elif mn == "PHA": self.push(self.a)
            elif mn == "PLA": self.a = self.nz(self.pull())
            elif mn == "PHP": self.push(self.n << 7 | self.v << 6 | 0x30 | self.z << 1 | self.c)
            elif mn == "PLP":
                p = self.pull(); self.n = p >> 7; self.v = (p >> 6) & 1; self.z = (p >> 1) & 1; self.c = p & 1
                assert not p & 0x08, "decimal mode"
            elif mn == "JMP": self.pc = ea
            elif mn == "JSR":
                r = pc0 + 2; self.push(r >> 8); self.push(r & 0xFF); self.pc = ea
            elif mn == "RTS":
                lo = self.pull(); hi = self.pull(); self.pc = ((hi << 8 | lo) + 1) & 0xFFFF
            elif md == "rel":
                f = {"BPL": not self.n, "BMI": self.n, "BVC": not self.v, "BVS": self.v, "BCC": not self.c,
                     "BCS": self.c, "BNE": not self.z, "BEQ": self.z}[mn]
                if f:
                    t = (self.pc + (b1 - 256 if b1 & 0x80 else b1)) & 0xFFFF
                    cyc += 1 + (1 if (t & 0xFF00) != (self.pc & 0xFF00) else 0)
                    self.pc = t
            else:
                raise NotImplementedError(f"{mn} at ${pc0:04X}")
            self.cycles += cyc
            self.by_pc[pc0] += cyc
        raise RuntimeError(f"no stop after {limit} instructions (pc ${self.pc:04X})")


# --------------------------------------------------------------------------- layer o: odd pass + projection

PROJ_LO, PROJ_HI = 0xB07F, 0xB170      # credits category T_obj_proj (by instruction address)


def odd_pass(m, override: list[int] | None = None, odd: bool | None = None) -> dict:
    """$AF85-$B177 on an odd frame: road_geometry (same loop as road_model.geometry) with the object projection
    ($B02A: at X == $C0 jump to $B07F, back to $B032). `override` (26 slope bytes): the projection reads these
    instead of the pass's own ($7D,X and the $A0:$A1 prefix sum of slope-8); the pass's own slopes still go to
    $7D-$96. Returns {'proj': [(Y, X), ...], 'early': X or None}. Writes $43,Y $53,Y $62,Y $7C $7D-$96 $C4 $BB
    $C0 $A0 $A1 $A8-$AC $B7 $BD and the geometry scratch (like the Atari)."""
    if odd is None:
        odd = bool(m[0x2F] & 0x80)
    m[0xC3] = m[0x5E] & 7
    m[0xC4] = 0
    ptr = m[0x09] | m[0x0A] << 8
    m[0xBB] = m[ptr]
    m[0xC0] = m[0xBB] >> 2
    for z in (0x78, 0x99, 0x97, 0x98, 0xA0, 0xA1):
        m[z] = 0
    o_a0 = o_a1 = 0                               # prefix sum of the override slopes
    x = y = c = 0
    out = {"proj": [], "early": None}
    while True:                                   # L_AFA7
        a = m[0x5E]
        if y >= m[0xC3]:
            if y == m[0xC3] and y != 0:
                yy = (a >> 1) & 0x78
                a = m[0x1463 + yy]
                if a != 0x20:
                    m[0xA8] = a; m[0x78] = 4; m[0xA9] = 0
                    a = (m[0x60] ^ 0xFF) >> 1
                    a, c = sbc(a, m[0x60], 0)
                    m[0xA9] = (m[0xA9] << 1 | c) & 0xFF
                    c = a >> 7; a = (a << 1) & 0xFF
                    nc = m[0xA9] >> 7; m[0xA9] = (m[0xA9] << 1 | c) & 0xFF; c = nc
                    if m[0xA8] & 0x40:
                        c = a >> 7; a = (a << 1) & 0xFF
                        nc = m[0xA9] >> 7; m[0xA9] = (m[0xA9] << 1 | c) & 0xFF; c = nc
                    c = a >> 7; a = (a << 1) & 0xFF
                    nc = m[0x99] >> 7; m[0x99] = (m[0x99] << 1 | c) & 0xFF; c = nc
                    c = a >> 7; a = (a << 1) & 0xFF
                    nc = m[0x99] >> 7; m[0x99] = (m[0x99] << 1 | c) & 0xFF; c = nc
                    if not (m[0xA8] & 0x80):
                        a, c = adc(m[0x97], m[0xA9], c)
                    else:
                        a, c = sbc(1, m[0x99], c); m[0x99] = a
                        a, c = sbc(m[0x97], m[0xA9], 1)
                    m[0x97] = a
                y = m[0x98]
                a = m[0x5E]
            a = (a << 2) & 0xFF
        m[0xC1] = a                               # L_B000
        m[0xBE] = m[0x9378 + y]
        a, c = sbc(m[0xBE], m[0x9377 + y], 1)
        y = m[0x10B9 + a]
        a = m[0x97]
        while True:                               # L_B012
            m[0xBF] = a
            s, c = adc(a, m[0xA0], 0); m[0xA0] = s
            if m[0xBF] & 0x80:
                if not c: m[0xA1] = (m[0xA1] - 1) & 0xFF
            elif c:
                m[0xA1] = (m[0xA1] + 1) & 0xFF
            a, c = adc(m[0xBF], 8, 0)
            m[0x7D + x] = a
            if override is not None:              # the slopes the projection sees instead
                bf = (override[x] - 8) & 0xFF
                v = (o_a1 << 8 | o_a0) + (bf - 256 if bf & 0x80 else bf)
                o_a0, o_a1 = v & 0xFF, (v >> 8) & 0xFF
            if odd and x == m[0xC0]:              # $B02A BIT odd_frame / CPX $C0 / BEQ L_B07F
                if override is not None:
                    sv = (m[0x7D + x], m[0xA0], m[0xA1])
                    m[0x7D + x], m[0xA0], m[0xA1] = override[x], o_a0, o_a1
                r = _project(m, x, y, out)
                if override is not None:
                    m[0x7D + x] = sv[0]; m[0xA0], m[0xA1] = sv[1], sv[2]
                if r == "early":
                    return out
                y = m[0xBD]
            x += 1                                # L_B032
            if x == m[0xBE]:
                break
            t = m[0x9380 + y]
            if m[0xC1] & 0x40:
                if m[0xC1] & 0x80:
                    a, c = adc(t, m[0x97], 0)
                else:
                    a, c = adc(t ^ 0xFF, m[0x97], 1)
                y += 1
            else:
                a = m[0x97]
            m[0x78] = (m[0x78] - 1) & 0xFF
            if m[0x78] == 0:
                a, c = adc(a, m[0x99], 0)
                m[0x78] = 4
        m[0x98] = (m[0x98] + 1) & 0xFF            # L_B066
        y = m[0x98]
        if y >= 8:
            break
        if m[0xC1] & 0x40:
            d = 3 if m[0xC1] & 0x80 else 0xFD
            m[0x97] = (d + m[0x97]) & 0xFF
    # L_B05D -> L_B0FE (X = $1A): $7C from the full sum (the road's own sum, not the override)
    m[0xA9] = m[0xA1]
    _b0fe(m, m[0xA0], x)
    return out


def _b0fe(m, a: int, x: int) -> int | None:
    """L_B0FE: ($A9:A) >> 2 + $6D; X >= $19 -> car_x_from_lateral ($7C = A + $58 + C). Returns A for X < $19."""
    v = (m[0xA9] << 8 | a) >> 2
    m[0xA9] = (m[0xA9] >> 2) & 0xFF
    a, c = adc(v & 0xFF, m[0x6D], 0)
    if x >= 0x19:
        m[0x7C] = (a + 0x58 + 1) & 0xFF           # BCS taken: C = 1 from CPX
        _car_x(m)
        return None
    return a


def _car_x(m) -> None:
    """$B177-$B1CD: car x $3F from the lateral position $29, clamped $38..$B8 ($27 needs PORTA: not modelled)."""
    a, c = adc(m[0x29], 0x81, 0)
    a8 = a >> 4
    a, c = adc(m[0x29], 0x80, 0)
    a = a >> 1
    a, c = adc(a, a8, 0)
    a, c = adc(a ^ 0xFF, 0x5D, c)
    a, c = adc(a, 0x5F, 0)
    m[0xA8] = a8
    m[0x3F] = 0x38 if a < 0x38 else (0xB8 if a >= 0xB8 else a)
    m[0xAB] = 0
    m[0xC4] = 6
    if m[0x2F] & 0x80:                            # $B1D9: odd frames DEC band_tab_ptr
        m[0x09] = (m[0x09] - 1) & 0xFF


def _project(m, x: int, y: int, out: dict) -> str | None:
    """$B07F-$B170: object $C4 sits in segment X = $C0. Writes $43,Y (HPOS of the band's car), $53,Y (shape offset
    against the band start $BB), $62,Y (night/dusk: type -> lights), then the next band entry from ($09)."""
    m[0xBD] = y
    yy = m[0xC4]
    t = m[0x62 + yy]
    out["proj"].append((yy, x))
    if t:
        a = t >> 1; cflag = t & 1
        a &= 0x08
        zflag = a == 0
        if zflag:
            a = 0x08
        else:
            a = 0x0D if cflag else 0x03
        m[0xAB] = (m[0xAB] >> 1) | (cflag << 7)   # ROR $AB
        a, c = sbc(a, m[0x7D + x], 1)
        m[0xAC] = a
        a = 0                                     # LDA #$00 / STA $A9
        m[0xA9] = 0
        if not zflag:                            # lane offset by depth: (X^$1F)*5 - $25, mirrored by side
            aa = x ^ 0x1F
            m[0xAA] = aa
            a = (aa << 2) & 0xFF
            a, c = adc(a, aa, 0)
            a, c = sbc(a, 0x24, c)
            if not (m[0xAB] & 0x80):
                a ^= 0xFF
                m[0xA9] = (m[0xA9] - 1) & 0xFF
        a, c = adc(a, m[0xA0], 0)                 # L_B0BD
        m[0xA8] = a
        a, c = adc(m[0xA1], m[0xA9], c)
        m[0xA9] = a
        f = m[0xBB] & 3                           # position inside the segment
        if f == 0:
            a = (m[0xAC] << 1) & 0xFF
        elif f == 1:
            a = m[0xAC]
        elif f == 2:
            a = 0
        else:
            a, c = sbc(0, m[0xAC], 1)
        a, c = adc(a, 0x0A, 0)                    # L_B0E2
        m[0xAC] = a
        a = a >> 2
        if m[0xAC] & 0x80:
            a |= 0xC0
            a, c = adc(a, m[0xA8], 0)
            if not c:
                m[0xA9] = (m[0xA9] - 1) & 0xFF
        else:
            a, c = adc(a, m[0xA8], 0)
            if c:
                m[0xA9] = (m[0xA9] + 1) & 0xFF
        a = _b0fe(m, a, x)
        if a is None:
            out["early"] = x
            return "early"
        a, c = adc(a, 0x3C, 0)
        yy = m[0xC4]
        if yy < 2:
            m[0xB7] = x
            if m[0x4C + yy] != 0x97:
                a, c = sbc(a, 3, 1)
        if a >= 0xE0:
            a = 0
        if a >= 0x78:
            a = 0x77
        m[0x43 + yy] = (a + 0x3F) & 0xFF
        k = m[0x0B]
        hide = False
        if k == 0:
            lights = True
        elif k >> 1:
            lights = False
        else:
            lights = yy < 5
            hide = not lights
        if hide:
            a = _hide(m, yy)
        else:
            if lights:
                m[0x62 + yy] = (m[0x62 + yy] & 0x11) | 0x46
            a = m[0x911F + yy]
    else:
        a = _hide(m, yy)
    a, c = sbc(a, m[0xBB], 1)                     # L_B15A
    m[0x53 + yy] = a
    m[0xC4] = (m[0xC4] + 1) & 0xFF
    ptr = m[0x09] | m[0x0A] << 8
    m[0xBB] = m[ptr + m[0xC4]]
    m[0xC0] = ((m[0xBB] >> 2) - 1) & 0xFF
    return None


def _hide(m, yy: int) -> int:
    m[0x43 + yy] = 0
    return 0x8E if yy >= 6 else 0x97


# --------------------------------------------------------------------------- layer s: object step / spawn

def object_step(m, rnd) -> dict:
    """$AC77-$AEDF (police hold/timer, $C2, $61 band scroll, band shift, spawn, $76, radar, $09).
    `rnd()` returns the next POKEY RANDOM byte. Returns what happened. Stops before curve_step ($AEE0)."""
    info = {"event": None, "rnd": [], "spawn": None}

    def R():
        v = rnd() & 0xFF
        info["rnd"].append(v)
        return v

    def sub_83ef() -> int:
        return m[0x9127 + (R() & 3)]

    # police_hold $AC77
    if (m[0x15] & 0x80) and m[0x63]:
        m[0x1F] = 0; m[0x5F] = 0; m[0x76] = 0
        if m[0x16] == 0xFF:                       # $ACA1: A is still 0 here
            m[0x16] = 0; m[0x15] = 0; m[0x17] = 1; m[0x11] = 5; m[0x76] = 0x3A
            info["event"] = "police_release"
        else:
            msk = 3 if (m[0x15] & 0x40) else 1
            if not (m[0x02] & msk):
                m[0x16] = (m[0x16] + 1) & 0xFF
    elif not (m[0x5C] & 0x80) or m[0x5D] or not m[0x23] or m[0x1B]:
        m[0x17] &= 0x3F
    elif m[0x16]:
        m[0x16] = (m[0x16] - 1) & 0xFF
    elif m[0x17] & 0x80:
        m[0x17] |= 0x40
    # $ACDD
    m[0xFC] = 0; m[0xA8] = 0
    n = sum(1 for k in range(7) if m[0x62 + k])
    m[0x79] = (m[0x75] >> 2) & 0x0F
    m[0xC2] = n
    if m[0x5D]:
        info["event"] = "tune"
        return info
    odd = bool(m[0x2F] & 0x80)
    if odd:                                       # curve_dist_step $ACFF
        m[0xA7] = (m[0x5F] << 1) & 0xFF
        fc, _ = sbc(m[0x5F], m[0x76], 1)
        m[0xFC] = fc
        m[0xA8] = (fc << 1) & 0xFF
        m[0x60], cc = sbc(m[0x60], m[0xA7], 1)
    else:
        cc = 1
    info["curve_c"] = cc                          # PHP: consumed by curve_step
    m[0x61], c1 = sbc(m[0x61], m[0xA8], 1)
    fneg = bool(m[0xFC] & 0x80)
    if fneg:
        if not c1:
            return _band_ptr(m, info)
        for k in range(6, 0, -1):                 # traffic faster: objects move one band away, new one at 0
            m[0x62 + k] = m[0x61 + k]; m[0x4C + k] = m[0x4B + k]
        info["event"] = "shift_up"
    else:
        if c1:
            return _band_ptr(m, info)
        a = m[0x62] & 0xFE
        alongside = a == 0x1E or (m[0x00] < 4 and a == 0x56)
        if alongside:                             # police_alongside $AD51
            info["alongside"] = True
            if (m[0x1B] & 0xC0) or m[0x5F] < 0x23 or m[0x5F] >= 0x78:
                m[0x17] = 1
            elif m[0x17] & 0xFE:
                m[0x15] |= 0x80
                m[0xBDB6] = 0xB8
        for k in range(6):                        # player faster: objects move one band closer, new one at 6
            m[0x62 + k] = m[0x63 + k]; m[0x4C + k] = m[0x4D + k]
        info["event"] = "shift_down"
    # spawn $AD83
    r = R()
    x = m[0x32]
    hz_tab = None
    if x == 0:                                    # $ADE5
        if m[0x17] & 0x80:
            a = 0x1B
        else:                                     # $ADED traffic speed
            cls = m[0x9643 + m[0x3D]]
            if not (cls & 0x80):
                cls, _ = adc(cls, m[0x967B + m[0x79]], 0)
                if cls & 0x80:
                    cls = 0
            x = cls & 0x7F
            if m[0x34] & 0x80:
                x += 1
            a, _ = sbc(0x4A, m[0x9673 + x], 1)
        m[0x76] = a
    elif x < 3:                                   # $ADD8
        x = 1 if x == 1 else 0
        m[0x76] = 0
    else:
        if x == 3:                                # $ADA8 STEERING TEST
            if not m[0x34]:
                m[0x5E] = 0
            lo, hi = m[0x93B7 + x], m[0x93BE + x]
            m[0xADD3], m[0xADD4] = lo, hi
        elif r >= 0xFC:
            yy = r & 7
            if yy >= 6:
                yy -= 4
            m[0xADD3], m[0xADD4] = m[0x93BB + yy], m[0x93C2 + yy]
        yy = (m[0x24] - 1) & 0xFF                 # $ADBE
        if yy & 0x80:
            yy = 0x13 if x == 3 else 4
        m[0x24] = yy
        m[0x76] = 0
        hz_tab = (m[0xADD3] | m[0xADD4] << 8) + yy
        a = m[hz_tab]
        info["spawn"] = ("hazard", a)
        _aea3(m, a, info, sub_83ef)
        return _band_ptr(m, info)
    # $AE0E radar checks -> radar_trigger $AE2D
    if not (m[0x17] & 0x80) and not (m[0x17] & 1) and m[0x30] < 0x0D and m[0x23] >= 5 \
            and not m[0x32] and not (m[0xFC] & 0x80) and not m[0xC2]:
        m[0x16] = 0xFF; m[0x17] |= 0x81
        info["radar"] = True
    # $AE37
    a = r
    if x < m[0xC2]:
        return _ae81(m, info)
    hb = m[0x5B]
    if m[0x75] >= 0xE0 and not (hb & 0x40):
        return _ae81(m, info)
    if hb & 0x80:
        return _ae81(m, info)
    a = (a & 0xE1) | 0x16
    if fneg:                                      # new object behind the player, band 0
        if not (m[0x15] & 0x80) and (m[0x17] & 0xC0):
            return _ae81(m, info)
        if m[0x63]:
            return _ae81(m, info)
        t = (a & 0xFE) | (1 if m[0x26] >= m[0x3F] else 0)
        m[0x62] = t
        a = sub_83ef()
        if m[0x15] & 0x80:
            if m[0x5F]:
                return _ae81(m, info)
            m[0x62] = (m[0x62] & 1) | 0x1E
            a = 0x9B
        m[0x4C] = a
        info["spawn"] = ("near", m[0x62], a)
        return _band_ptr(m, info)
    if a & 0x80 and not (hb & 3):                 # $AE95
        a &= 0xEF
    _aea3(m, a, info, sub_83ef)
    return _band_ptr(m, info)


def _aea3(m, a: int, info: dict, sub_83ef) -> None:
    if m[0x15] & 0x80:
        _ae81(m, info); return
    if m[0x17] & 0x80:
        if not (m[0x17] & 0x40):
            _ae81(m, info); return
        if m[0xC2]:
            info["spawn"] = ("none_police_wait",); return
        m[0x68] = (a & 1) | 0x1E; m[0x52] = 0x9B
        info["spawn"] = ("police", m[0x68]); return
    m[0x68] = a
    if (a & 0x10) or m[0x00] >= 4:
        b = sub_83ef()
    else:
        b = 0x9B
    m[0x52] = b
    if not info.get("spawn"):
        info["spawn"] = ("far", a, b)


def _ae81(m, info: dict) -> dict:
    if m[0xFC] & 0x80:
        m[0x62] = 0; m[0x4C] = 0x9B
    else:
        m[0x68] = 0; m[0x52] = 0x9B
    info["spawn"] = info.get("spawn") or ("none",)
    return _band_ptr(m, info)                     # -> L_AED2


def _band_ptr(m, info: dict) -> dict:
    if m[0x2F] & 0x80:
        m[0x09] = (((m[0x61] >> 1) & 0x78) + 0x5C) & 0xFF
    return info


# --------------------------------------------------------------------------- layer p: roadside pick (even frames)

def roadside_step(m, rnd) -> dict:
    """$B280-$B30E (even frames, after road_accumulate): roadside distance $2C -= 2*speed; per borrow $6B-1;
    when ($6B & 7) reaches 7 a new roadside object: gas station (pump flag $20 bit7) or roadside_pick $B2C1
    (POKEY RANDOM at $B2D5, colour RANDOM at $B2F7 for type 3). Writes $2C $6B $A4 $7B $20 $21 $22 $A8,
    SIZEM tab $9F58/$9F59, clears missile rows $0B9C-$0BB8. Stops at $B30F (placement, not modelled here)."""
    info = {"new": None, "rnd": []}

    def R():
        v = rnd() & 0xFF
        info["rnd"].append(v)
        return v

    if m[0x5D]:
        return info
    m[0xA4] = (m[0x5F] << 1) & 0xFF
    m[0x2C], c = sbc(m[0x2C], m[0xA4], 1)
    if c:
        return info
    m[0x6B] = (m[0x6B] - 1) & 0xFF
    if (m[0x6B] & 7) != 7:
        return info
    m[0x6B] = (m[0x6B] - 1) & 0xFF
    for k in range(0x1D):
        m[0x0B9C + k] = 0
    m[0x7B] ^= 0xFF
    if m[0x20] & 0x80:                            # gas station due
        a = (m[0x20] & 1) ^ 1
        m[0x20] = a
        m[0x7B] = (m[0x7B] >> 1) | ((a & 1) << 7)
        y = 2
    else:                                         # roadside_pick $B2C1
        thr = 0xF8 if m[0x3D] < 6 else (0xFC if m[0x3D] < 12 else 0xFE)
        m[0xA8] = thr
        r = R()
        if m[0x00] >= 4 and r >= thr:
            y = 0
        elif r < 0x10:
            y = 1
        else:
            y = (m[0x30] - 6) & 0xFF
    m[0x21] = y
    a = m[0x9116 + y]
    if y == 3:
        a = (R() & 0xF0) | 0x08
    if m[0x00] < 4:
        a = 4
    m[0x22] = a
    m[0x9F59] = m[0x9F58] = m[0x10F6 + y]
    info["new"] = y
    return info


# --------------------------------------------------------------------------- validation on the traces

PROJ_OUT = [0x43 + k for k in range(7)] + [0x53 + k for k in range(7)] + [0x62 + k for k in range(7)]
SLOPES = list(range(0x7D, 0x97))
STEP_OUT = [0x61, 0x76, 0x16, 0x17, 0x24, 0xC2, 0xFC, 0x79] + list(range(0x62, 0x69)) + \
    list(range(0x4C, 0x53))
RS_OUT = [0x21, 0x22, 0x2C, 0x6B, 0x7B, 0x20]
STEP_RESTORE = [0x61, 0x76, 0x16, 0x17, 0x24, 0x09, 0x60, 0x00] + list(range(0x62, 0x69)) + list(range(0x4C, 0x53))


def d15(clock: int) -> int:
    return (((clock - 0x2C) * 3) >> 1) + 2


def frames_of(name: str):
    doc = rv.load(ROOT / "tests" / "data" / f"road_trace_{name}.json.gz")
    base = rv.base_memory(doc)
    out = []
    for f in doc["frames"]:
        zg = bytes.fromhex(f["zg"])
        zd = bytearray(zg)
        dd = bytes.fromhex(f["zd_diff"])
        for k in range(0, len(dd), 2):
            zd[dd[k]] = dd[k + 1]
        out.append({"i": f["i"], "zg": zg, "zd": bytes(zd), "p09": bytes.fromhex(f["p09"]),
                    "dl10": bytes.fromhex(f["dl"])[0x10], "acc": bytes.fromhex(f["acc"]) if f.get("acc") else None,
                    "s9f": bytes.fromhex(f["s9f"]) if f.get("s9f") else None})
    return base, out


def mem_for(base: bytearray, fr: dict) -> bytearray:
    m = bytearray(base)
    m[0:0x100] = fr["zg"]
    ptr = fr["zg"][9] | fr["zg"][10] << 8
    m[ptr:ptr + 8] = fr["p09"]
    m[0x0A10] = fr["dl10"]
    return m


def emu_pass(m: bytearray) -> tuple[Cpu, int]:
    cpu = Cpu(m)
    cpu.x = cpu.y = 0
    cpu.run(0xAF85, {0xB1DF})
    proj = sum(v for pc, v in cpu.by_pc.items() if PROJ_LO <= pc <= PROJ_HI)
    return cpu, proj


def contiguous(a: dict, b: dict) -> bool:
    return b["zg"][0x02] == (a["zg"][0x02] + 1) & 0xFF


def run_all(verbose: bool = False) -> dict:
    res: dict = {"per_trace": {}, "reuse": Counter(), "reuse_dx": Counter(), "reuse_dx_nes": Counter(),
                 "reuse_split": Counter(), "next_even": Counter(), "cost": defaultdict(list), "detail": [],
                 "step": Counter(), "spawn_r": Counter(), "roadside": Counter(), "speed76": Counter()}
    for name in TRACES:
        base, frs = frames_of(name)
        st = Counter()
        for i, fr in enumerate(frs):
            zg, zd = fr["zg"], fr["zd"]
            odd = bool(zg[0x2F] & 0x80)
            if zg[0x5D]:
                continue
            # ---- emulator vs hand model, whole pass (both parities)
            me = mem_for(base, fr)
            cpu, proj_cyc = emu_pass(me)
            mh = mem_for(base, fr)
            out = odd_pass(mh)
            res["cost"][("odd" if odd else "even", "geom")].append(cpu.cycles - proj_cyc)
            res["cost"][("odd" if odd else "even", "proj")].append(proj_cyc)
            res["cost"][("odd" if odd else "even", "nobj")].append(sum(1 for k in range(7) if zg[0x62 + k]))
            res["cost"][("odd" if odd else "even", "geom_AF85-B176_like_credits")].append(
                sum(v for pc, v in cpu.by_pc.items() if 0xAF85 <= pc <= 0xB176 and not PROJ_LO <= pc <= PROJ_HI))
            if odd:
                nob = sum(1 for k in range(7) if zg[0x62 + k])
                res["cost"][("odd", f"proj_{nob}obj")].append(proj_cyc)
            cmp_addr = [a for a in range(0x100) if a not in (0x27,)]
            d = [a for a in cmp_addr if me[a] != mh[a]]
            st["hand_vs_emu_frames"] += 1
            if d:
                st["hand_vs_emu_bad"] += 1
                if verbose:
                    print(name, fr["i"], "hand vs emu", [(hex(a), me[a], mh[a]) for a in d[:8]])
            if out["early"] is not None:
                st["early_exit_frames"] += 1
            # ---- live checks (odd frames: projection + slopes; DLI ZP after this frame's logic)
            if odd:
                ns = out["early"] + 1 if out["early"] is not None else 26
                ds = [a for a in SLOPES[:ns] if mh[a] != zd[a]]
                st["odd_slopes_frames"] += 1
                st["odd_slopes_bad"] += bool(ds)
                for a in PROJ_OUT:
                    st[f"byte_n_{a:02X}"] += 1
                    if mh[a] != zd[a]:
                        st[f"byte_bad_{a:02X}"] += 1
                dp = [a for a in PROJ_OUT if mh[a] != zd[a]]
                st["proj_frames"] += 1
                st["proj_bad"] += bool(dp)
                if dp and verbose:
                    print(name, fr["i"], "proj vs live", [(hex(a), mh[a], zd[a]) for a in dp])
                # ---- reuse test: slopes of the previous even frame's pass
                if i > 0 and contiguous(frs[i - 1], fr) and not (frs[i - 1]["zg"][0x2F] & 0x80) \
                        and not frs[i - 1]["zg"][0x5D]:
                    mp = mem_for(base, frs[i - 1])
                    rm.geometry(mp)
                    ev = [mp[a] for a in SLOPES]
                    if frs[i - 1]["acc"] is not None:          # the even pass is validated: also check it here
                        acc = frs[i - 1]["acc"]
                        st["even_geom_acc_frames"] += 1
                        st["even_geom_acc_bad"] += any(ev[k] != acc[1 + k] for k in range(26))
                    own = [mh[a] for a in SLOPES]
                    mr = mem_for(base, fr)
                    o2 = odd_pass(mr, override=ev)
                    nobj = [k for k in range(7) if zg[0x62 + k]]
                    proj_y = {yy for yy, _ in out["proj"]}
                    bad = [k for k in range(7) if mr[0x43 + k] != mh[0x43 + k] or mr[0x53 + k] != mh[0x53 + k]
                           or mr[0x62 + k] != mh[0x62 + k]]
                    trans = (zg[0x5E] & 7) != 0 and mem_for(base, fr)[0x1463 + ((zg[0x5E] >> 1) & 0x78)] != 0x20
                    stepped = (zg[0x5E] != frs[i - 1]["zg"][0x5E])
                    moved60 = zg[0x60] != frs[i - 1]["zg"][0x60]
                    slopes_eq = own == ev
                    r = res["reuse"]
                    r["frames"] += 1
                    r["frames_with_objects"] += bool(nobj)
                    r["objects"] += len(nobj)
                    r["slopes_equal"] += slopes_eq
                    r["frames_bad"] += bool(bad)
                    r["objects_bad"] += len(bad)
                    r["early_differs"] += (o2["early"] != out["early"])
                    key = ("transition" if trans else "no_transition") + ("+5E_step" if stepped else "")
                    res["reuse_split"][(key, "frames")] += 1
                    res["reuse_split"][(key, "bad")] += bool(bad)
                    res["reuse_split"][(key, "slopes_equal")] += slopes_eq
                    res["reuse_split"][(key, "objects")] += len(nobj)
                    res["reuse_split"][(key, "objects_bad")] += len(bad)
                    res["reuse_split"][("60_moved" if moved60 else "60_same", "frames")] += 1
                    res["reuse_split"][("60_moved" if moved60 else "60_same", "bad")] += bool(bad)
                    for k in bad:
                        dx = ((mr[0x43 + k] - mh[0x43 + k] + 128) & 0xFF) - 128
                        res["reuse_dx"][dx] += 1
                        if mr[0x43 + k] and mh[0x43 + k]:
                            res["reuse_dx_nes"][d15(mr[0x43 + k]) - d15(mh[0x43 + k])] += 1
                        else:
                            res["reuse_dx_nes"]["shown/hidden"] += 1
                    if bad:
                        res["detail"].append({"trace": name, "i": fr["i"], "key": key, "objs": [
                            (k, mh[0x43 + k], mr[0x43 + k]) for k in bad]})
                # ---- the other direction: odd pass slopes vs the NEXT even frame's pass
                if i + 1 < len(frs) and contiguous(fr, frs[i + 1]) and not frs[i + 1]["zg"][0x5D]:
                    mn = mem_for(base, frs[i + 1])
                    rm.geometry(mn)
                    own = [mh[a] for a in SLOPES]
                    res["next_even"]["frames"] += 1
                    res["next_even"]["equal"] += own == [mn[a] for a in SLOPES]
                    res["next_even"]["early_skip"] += out["early"] is not None
            # ---- roadside pick (even frames): ZP at $AF85 -> ZP at the DLI (+ SIZEM tab)
            if not odd:
                rr = res["roadside"]
                hit = None
                for r in range(256):
                    for r2 in range(0, 256, 16):
                        mp = mem_for(base, fr)
                        q = [r, r2]
                        inf = roadside_step(mp, lambda: q.pop(0) if q else 0)
                        dd = [a for a in RS_OUT if mp[a] != zd[a]]
                        if fr["s9f"] is not None and inf["new"] is not None:
                            dd += [a for a in (0x9F58, 0x9F59) if mp[a] != fr["s9f"][a - 0x9F58]]
                        if not dd:
                            hit = (r, r2, inf)
                            break
                        if len(inf["rnd"]) < 2:
                            break
                    if hit or not inf["rnd"]:
                        break
                rr["frames"] += 1
                if hit is None:
                    rr["bad"] += 1
                    if verbose:
                        print(name, fr["i"], "roadside", [(hex(a), mp[a], zd[a]) for a in dd])
                else:
                    if hit[2]["new"] is not None:
                        rr[f"new_type_{hit[2]['new']}"] += 1
                    me3 = mem_for(base, fr); mh3 = mem_for(base, fr)
                    q4 = [hit[0], hit[1]]; q5 = [hit[0], hit[1]]
                    c3 = Cpu(me3, rnd=lambda: q4.pop(0) if q4 else 0)
                    c3.run(0xB280, {0xB30F, 0xB412})
                    res["cost"][("roadside_B280-B30E", "new" if hit[2]["new"] is not None else "none")].append(c3.cycles)
                    roadside_step(mh3, lambda: q5.pop(0) if q5 else 0)
                    rr["emu_bad"] += any(me3[a] != mh3[a] for a in list(range(0x100)) + [0x9F58, 0x9F59] +
                                         list(range(0x0B9C, 0x0BB9)))
            # ---- object step / spawn: previous frame's DLI state + this frame's early bytes
            if i > 0 and contiguous(frs[i - 1], fr) and not frs[i - 1]["zg"][0x5D]:
                pz = frs[i - 1]["zd"]
                live = zg
                rs = res["step"]
                ok_r = None
                cands = range(256)
                for r in cands:
                    for r2 in range(4):
                        ms = mem_for(base, fr)
                        for a in STEP_RESTORE:
                            ms[a] = pz[a]
                        ms[0x5E], ms[0x6A] = frs[i - 1]["zg"][0x5E], frs[i - 1]["zg"][0x6A]
                        q = [r, r2]
                        info = object_step(ms, lambda: q.pop(0) if q else 0)
                        dd = [a for a in STEP_OUT + [0x09] if ms[a] != live[a]]
                        if not dd:
                            ok_r = (r, r2, info)
                            break
                        if not info["rnd"]:
                            break
                    if ok_r or not info["rnd"]:
                        break
                ev = info["event"] if ok_r is None else ok_r[2]["event"]
                rs[("frames", str(ev))] += 1
                if ok_r is None:
                    rs[("bad", str(ev))] += 1
                    if verbose:
                        print(name, fr["i"], "step", ev, [(hex(a), ms[a], live[a]) for a in dd[:8]])
                else:
                    inf = ok_r[2]
                    if inf["rnd"]:
                        rs[("rnd_frames", str(ev))] += 1
                        sp = inf["spawn"]
                        res["spawn_r"][sp[0]] += 1
                        res["speed76"][f"{name} $76=${zg[0x76]:02X}"] += 1
                    # emulator cross-check of the hand model with the same RANDOM values
                    me2 = mem_for(base, fr)
                    for a in STEP_RESTORE:
                        me2[a] = pz[a]
                    me2[0x5E], me2[0x6A] = frs[i - 1]["zg"][0x5E], frs[i - 1]["zg"][0x6A]
                    q2 = [ok_r[0], ok_r[1]]
                    cpu = Cpu(me2, rnd=lambda: q2.pop(0) if q2 else 0)
                    cpu.run(0xAC77, {0xAEE0})
                    res["cost"][("step_AC77-AEDF", ("odd " if odd else "even ") + str(ev))].append(cpu.cycles)
                    mh2 = mem_for(base, fr)
                    for a in STEP_RESTORE:
                        mh2[a] = pz[a]
                    mh2[0x5E], mh2[0x6A] = frs[i - 1]["zg"][0x5E], frs[i - 1]["zg"][0x6A]
                    q3 = [ok_r[0], ok_r[1]]
                    object_step(mh2, lambda: q3.pop(0) if q3 else 0)
                    de = [a for a in STEP_OUT + [0x09, 0x5E, 0x15] if me2[a] != mh2[a]]
                    rs["emu_checked"] += 1
                    rs["emu_bad"] += bool(de)
        res["per_trace"][name] = dict(st)
    return res


def worst_case_search(base: bytearray, n: int = 3000, seed: int = 1) -> dict:
    """Static cost by search: random inputs through the original code (emulator), odd and even parity.
    Band tables = the 16 real ones at $145C (odd-frame pointer $5C + 8k); object types from the spawn rule.
    Split like tools/atari_credits.py: geom = $AF85-$B176 minus proj ($B07F-$B170); tail $B177-$B1DE apart.
    Also checks the hand model (odd_pass) against the emulator on every input."""
    rng = random.Random(seed)
    res: dict = defaultdict(lambda: [10 ** 9, 0])
    hand_bad = 0

    def put(k, v):
        res[k][0] = min(res[k][0], v); res[k][1] = max(res[k][1], v)

    for _ in range(n):
        m = bytearray(base)
        for z in range(0x100):
            m[z] = rng.randrange(256)
        m[0x5E] = rng.choice([0x00, 0x40, 0xC0]) | rng.choice([0x00, 0x10, 0x30]) | rng.randrange(8)
        m[0x09], m[0x0A] = 0x5C + 8 * rng.randrange(16), 0x14
        nobj = rng.randrange(8)
        occ = rng.sample(range(7), nobj)
        for k in range(7):
            r = rng.randrange(256)
            m[0x62 + k] = ((r & 0xE1) | 0x16) & (0xFF if rng.random() < 0.8 else 0xEF) if k in occ else 0
            m[0x4C + k] = rng.choice([0x9B, 0x97, 0x9B, 0x99])
        for odd in (0x80, 0x00):
            mm = bytearray(m); mm[0x2F] = odd
            cpu, proj = emu_pass(mm)
            geom = sum(v for pc, v in cpu.by_pc.items() if 0xAF85 <= pc <= 0xB176 and not PROJ_LO <= pc <= PROJ_HI)
            tail = cpu.cycles - geom - proj
            par = "odd" if odd else "even"
            put((par, "geom"), geom); put((par, "tail_B177-B1DE"), tail)
            if odd:
                put(("odd", f"proj_{nobj}obj"), proj); put(("odd", "proj"), proj)
                put(("odd", "geom+proj+tail"), cpu.cycles)
            mh = bytearray(m); mh[0x2F] = odd
            odd_pass(mh)
            hand_bad += any(mh[a] != mm[a] for a in range(0x100) if a != 0x27)
    out = {f"{k[0]} {k[1]}": tuple(v) for k, v in sorted(res.items())}
    out["hand_vs_emu_bad_inputs"] = hand_bad
    return out


def step_fuzz(base: bytearray, n: int = 20000, seed: int = 2) -> dict:
    """object_step (hand) vs the original code $AC77-$AEDF (emulator) on random states covering every path
    (far/near spawn, police car, radar, alongside, hazard legs 1-5, tune). Same RANDOM values for both."""
    rng = random.Random(seed)
    bad = 0
    paths = Counter()
    for _ in range(n):
        m = bytearray(base)
        for z in range(0x100):
            m[z] = rng.randrange(256)
        m[0x2F] = rng.choice([0x00, 0x80])
        m[0x5D] = 0 if rng.random() < 0.95 else 1
        m[0x32] = rng.choice([0, 0, 0, 0, 1, 2, 3, 4, 5])
        m[0x15] = rng.choice([0, 0, 0, 0x80, 0xC0])
        m[0x17] = rng.choice([0, 0, 1, 0x80, 0x81, 0xC1, 0x40])
        m[0x1B] = rng.choice([0, 0, 0, 0x40, 0x80])
        m[0x34] = rng.choice([0, 0, 0x80, 0xC0])
        m[0x3D] = rng.randrange(25)
        m[0x30] = rng.choice([0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E])
        m[0x5C] = rng.choice([0xFF, 0xFF, 0x00])
        m[0x24] = rng.randrange(0x14)
        m[0x63] = rng.choice([0, 0, m[0x63]])
        lo, hi = m[0x93BB + rng.randrange(7)], m[0x93C2 + rng.randrange(7)]
        m[0xADD3], m[0xADD4] = lo, hi
        empty = rng.random() < 0.25
        for k in range(7):
            if empty or rng.random() < 0.5:
                m[0x62 + k] = 0
        if rng.random() < 0.1:
            m[0x62] = rng.choice([0x1E, 0x1F, 0x56, 0x57])
        rq = [rng.randrange(256) for _ in range(4)]
        me = bytearray(m); mh = bytearray(m)
        q1 = list(rq); q2 = list(rq)
        cpu = Cpu(me, rnd=lambda: q1.pop(0))
        cpu.run(0xAC77, {0xAEE0, 0xB7CD})
        info = object_step(mh, lambda: q2.pop(0))
        paths[(info["event"], (info["spawn"] or ("-",))[0])] += 1
        addrs = list(range(0x100)) + [0xADD3, 0xADD4, 0xBDB6]
        d = [a for a in addrs if me[a] != mh[a]]
        if d or len(q1) != len(q2):
            bad += 1
            if bad <= 5:
                print("step_fuzz mismatch", info, [(hex(a), me[a], mh[a]) for a in d[:8]], len(q1), len(q2))
    return {"inputs": n, "bad": bad, "paths": {str(k): v for k, v in sorted(paths.items(), key=str)}}


def summarise(res: dict) -> None:
    print("== per trace (hand model vs emulator, odd pass vs live DLI zero page)")
    tot = Counter()
    for name, st in res["per_trace"].items():
        tot.update(st)
        print(f"  {name:13s} hand=emu {st.get('hand_vs_emu_frames', 0) - st.get('hand_vs_emu_bad', 0)}/"
              f"{st.get('hand_vs_emu_frames', 0)}  odd slopes {st.get('odd_slopes_frames', 0) - st.get('odd_slopes_bad', 0)}/"
              f"{st.get('odd_slopes_frames', 0)}  projection {st.get('proj_frames', 0) - st.get('proj_bad', 0)}/"
              f"{st.get('proj_frames', 0)}  early exits {st.get('early_exit_frames', 0)}  "
              f"even geom vs acc {st.get('even_geom_acc_frames', 0) - st.get('even_geom_acc_bad', 0)}/"
              f"{st.get('even_geom_acc_frames', 0)}")
    print("  per byte mismatches (projection outputs, all traces):",
          {a: tot.get(f"byte_bad_{a:02X}", 0) for a in [f"{x:02X}" for x in PROJ_OUT] if tot.get(f"byte_bad_{a}", 0)} or "none",
          "of", tot.get("byte_n_43", 0), "frames each")
    print("== reuse test (projection with the previous even frame's slopes)")
    print("  ", dict(res["reuse"]))
    for k, v in sorted(res["reuse_split"].items()):
        print("   ", k, v)
    print("   x delta (colour clocks):", sorted(res["reuse_dx"].items(), key=lambda t: str(t[0])))
    print("   x delta (NES px, D15):  ", sorted(res["reuse_dx_nes"].items(), key=lambda t: str(t[0])))
    print("== odd pass slopes vs the next even frame's pass:", dict(res["next_even"]))
    print("== object step / spawn vs live:", sorted(res["step"].items(), key=str))
    print("   spawn kinds:", dict(res["spawn_r"]))
    print("== roadside pick (even frames) vs live:", dict(res["roadside"]))
    print("== $76 at spawn events (trace, value):", dict(res["speed76"]))
    print("== cycles (emulated, no DMA): min / mean / max")
    for k, v in sorted(res["cost"].items()):
        v = sorted(v)
        print(f"   {k}: {v[0]} / {sum(v) / len(v):.0f} / {v[-1]}  (n={len(v)})")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path, help="write the result detail here")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--search", type=int, default=3000, help="random inputs for the static worst-case search")
    ap.add_argument("--fuzz", type=int, default=20000, help="random states for the object_step cross-check")
    args = ap.parse_args()
    res = run_all(args.verbose)
    summarise(res)
    base, _ = frames_of("day")
    wc = worst_case_search(base, args.search)
    print("== static cost by search over", args.search, "random inputs (emulated), (min, max):")
    for k, v in wc.items():
        print("   ", k, v)
    sf = step_fuzz(base, args.fuzz)
    print("== object_step hand vs emulator on random states:", sf)
    res["search"] = wc
    res["fuzz"] = sf
    if args.json:
        args.json.write_text(json.dumps({k: (v if not isinstance(v, (Counter, defaultdict)) else
                                             {str(kk): vv for kk, vv in v.items()}) for k, v in res.items()
                                         if k != "cost"}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
