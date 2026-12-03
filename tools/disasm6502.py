#!/usr/bin/env python3
"""Small linear 6502 disassembler with Atari hardware/OS labels (official opcodes only).

Reads the file-order memory image from tools/dump_xex.py, so INIT code that is
overwritten at run time can still be read.

Usage:
    python -I tools/disasm6502.py START END [--image assets/atari/extracted/road_race_mem_0000_bfff.bin]
    python -I tools/disasm6502.py 0600 0695
"""

from __future__ import annotations

import argparse
from pathlib import Path

# mode: imp acc imm zp zpx zpy abs abx aby ind izx izy rel
_OPS = """
00 BRK imp|01 ORA izx|05 ORA zp|06 ASL zp|08 PHP imp|09 ORA imm|0A ASL acc|0D ORA abs|0E ASL abs
10 BPL rel|11 ORA izy|15 ORA zpx|16 ASL zpx|18 CLC imp|19 ORA aby|1D ORA abx|1E ASL abx
20 JSR abs|21 AND izx|24 BIT zp|25 AND zp|26 ROL zp|28 PLP imp|29 AND imm|2A ROL acc|2C BIT abs|2D AND abs|2E ROL abs
30 BMI rel|31 AND izy|35 AND zpx|36 ROL zpx|38 SEC imp|39 AND aby|3D AND abx|3E ROL abx
40 RTI imp|41 EOR izx|45 EOR zp|46 LSR zp|48 PHA imp|49 EOR imm|4A LSR acc|4C JMP abs|4D EOR abs|4E LSR abs
50 BVC rel|51 EOR izy|55 EOR zpx|56 LSR zpx|58 CLI imp|59 EOR aby|5D EOR abx|5E LSR abx
60 RTS imp|61 ADC izx|65 ADC zp|66 ROR zp|68 PLA imp|69 ADC imm|6A ROR acc|6C JMP ind|6D ADC abs|6E ROR abs
70 BVS rel|71 ADC izy|75 ADC zpx|76 ROR zpx|78 SEI imp|79 ADC aby|7D ADC abx|7E ROR abx
81 STA izx|84 STY zp|85 STA zp|86 STX zp|88 DEY imp|8A TXA imp|8C STY abs|8D STA abs|8E STX abs
90 BCC rel|91 STA izy|94 STY zpx|95 STA zpx|96 STX zpy|98 TYA imp|99 STA aby|9A TXS imp|9D STA abx
A0 LDY imm|A1 LDA izx|A2 LDX imm|A4 LDY zp|A5 LDA zp|A6 LDX zp|A8 TAY imp|A9 LDA imm|AA TAX imp|AC LDY abs|AD LDA abs|AE LDX abs
B0 BCS rel|B1 LDA izy|B4 LDY zpx|B5 LDA zpx|B6 LDX zpy|B8 CLV imp|B9 LDA aby|BA TSX imp|BC LDY abx|BD LDA abx|BE LDX aby
C0 CPY imm|C1 CMP izx|C4 CPY zp|C5 CMP zp|C6 DEC zp|C8 INY imp|C9 CMP imm|CA DEX imp|CC CPY abs|CD CMP abs|CE DEC abs
D0 BNE rel|D1 CMP izy|D5 CMP zpx|D6 DEC zpx|D8 CLD imp|D9 CMP aby|DD CMP abx|DE DEC abx
E0 CPX imm|E1 SBC izx|E4 CPX zp|E5 SBC zp|E6 INC zp|E8 INX imp|E9 SBC imm|EA NOP imp|EC CPX abs|ED SBC abs|EE INC abs
F0 BEQ rel|F1 SBC izy|F5 SBC zpx|F6 INC zpx|F8 SED imp|F9 SBC aby|FD SBC abx|FE INC abx
"""
OPS: dict[int, tuple[str, str]] = {}
for _e in _OPS.replace("\n", "|").split("|"):
    if _e.strip():
        _c, _m, _a = _e.split()
        OPS[int(_c, 16)] = (_m, _a)
SIZE = {"imp": 1, "acc": 1, "imm": 2, "zp": 2, "zpx": 2, "zpy": 2, "izx": 2, "izy": 2, "rel": 2,
        "abs": 3, "abx": 3, "aby": 3, "ind": 3}

# Write names where read/write differ are given as "READ/WRITE".
LABELS = {
    # OS page 0 / 2 / 3
    0x0A: "DOSVEC", 0x0C: "DOSINI", 0x0E: "APPMHI", 0x12: "RTCLOK", 0x13: "RTCLOK+1", 0x14: "RTCLOK+2",
    0x42: "CRITIC", 0x4D: "ATRACT", 0x58: "SAVMSC", 0x6A: "RAMTOP",
    0x0200: "VDSLST", 0x0222: "VVBLKI", 0x0224: "VVBLKD", 0x0230: "SDLSTL", 0x0231: "SDLSTH",
    0x022F: "SDMCTL", 0x026F: "GPRIOR", 0x0244: "COLDST", 0x02C4: "COLOR0", 0x02C5: "COLOR1",
    0x02C6: "COLOR2", 0x02C7: "COLOR3", 0x02C8: "COLOR4", 0x02E0: "RUNAD", 0x02E2: "INITAD",
    0x02E4: "RAMSIZ", 0x02E5: "MEMTOP", 0x02E7: "MEMLO", 0x02F4: "CHBAS", 0x02FC: "CH",
    0x0300: "DDEVIC", 0x0301: "DUNIT", 0x0302: "DCOMND", 0x0303: "DSTATS", 0x0304: "DBUFLO",
    0x0305: "DBUFHI", 0x030A: "DAUX1", 0x030B: "DAUX2", 0x0340: "IOCB0", 0x0342: "ICCOM",
    0x0344: "ICBAL", 0x0345: "ICBAH", 0x0348: "ICBLL", 0x0349: "ICBLH",
    # GTIA
    0xD000: "HPOSP0/M0PF", 0xD001: "HPOSP1/M1PF", 0xD002: "HPOSP2/M2PF", 0xD003: "HPOSP3/M3PF",
    0xD004: "HPOSM0/P0PF", 0xD005: "HPOSM1/P1PF", 0xD006: "HPOSM2/P2PF", 0xD007: "HPOSM3/P3PF",
    0xD008: "SIZEP0/M0PL", 0xD009: "SIZEP1/M1PL", 0xD00A: "SIZEP2/M2PL", 0xD00B: "SIZEP3/M3PL",
    0xD00C: "SIZEM/P0PL", 0xD00D: "GRAFP0/P1PL", 0xD00E: "GRAFP1/P2PL", 0xD00F: "GRAFP2/P3PL",
    0xD010: "GRAFP3/TRIG0", 0xD011: "GRAFM/TRIG1", 0xD012: "COLPM0", 0xD013: "COLPM1",
    0xD014: "COLPM2/PAL", 0xD015: "COLPM3", 0xD016: "COLPF0", 0xD017: "COLPF1", 0xD018: "COLPF2",
    0xD019: "COLPF3", 0xD01A: "COLBK", 0xD01B: "PRIOR", 0xD01C: "VDELAY", 0xD01D: "GRACTL",
    0xD01E: "HITCLR", 0xD01F: "CONSOL",
    # POKEY
    0xD200: "AUDF1/POT0", 0xD201: "AUDC1", 0xD202: "AUDF2", 0xD203: "AUDC2", 0xD204: "AUDF3",
    0xD205: "AUDC3", 0xD206: "AUDF4", 0xD207: "AUDC4", 0xD208: "AUDCTL/ALLPOT", 0xD209: "STIMER/KBCODE",
    0xD20A: "SKREST/RANDOM", 0xD20B: "POTGO", 0xD20D: "SEROUT/SERIN", 0xD20E: "IRQEN/IRQST",
    0xD20F: "SKCTL/SKSTAT",
    # PIA
    0xD300: "PORTA", 0xD301: "PORTB", 0xD302: "PACTL", 0xD303: "PBCTL",
    # ANTIC
    0xD400: "DMACTL", 0xD401: "CHACTL", 0xD402: "DLISTL", 0xD403: "DLISTH", 0xD404: "HSCROL",
    0xD405: "VSCROL", 0xD407: "PMBASE", 0xD409: "CHBASE", 0xD40A: "WSYNC", 0xD40B: "VCOUNT",
    0xD40C: "PENH", 0xD40D: "PENV", 0xD40E: "NMIEN", 0xD40F: "NMIRES/NMIST",
    # OS ROM entry points
    0xE456: "CIOV", 0xE459: "SIOV", 0xE45C: "SETVBV", 0xE45F: "SYSVBV", 0xE462: "XITVBV",
    0xE474: "WARMSV", 0xE477: "COLDSV",
}


def label(addr: int, zp: bool) -> str:
    if addr in LABELS and (not zp or addr < 0x100):
        return LABELS[addr]
    return f"${addr:02X}" if zp else f"${addr:04X}"


def disasm(mem: bytes, start: int, end: int) -> list[str]:
    out, pc = [], start
    while pc <= end:
        op = mem[pc]
        if op not in OPS:
            out.append(f"{pc:04X}  {op:02X}        .byte ${op:02X}")
            pc += 1
            continue
        m, mode = OPS[op]
        n = SIZE[mode]
        b = mem[pc : pc + n]
        lo = b[1] if n > 1 else 0
        w = lo | (b[2] << 8) if n == 3 else lo
        arg = {
            "imp": "", "acc": "A", "imm": f"#${lo:02X}",
            "zp": label(lo, True), "zpx": label(lo, True) + ",X", "zpy": label(lo, True) + ",Y",
            "izx": f"({label(lo, True)},X)", "izy": f"({label(lo, True)}),Y",
            "abs": label(w, False), "abx": label(w, False) + ",X", "aby": label(w, False) + ",Y",
            "ind": f"({label(w, False)})",
            "rel": f"${(pc + 2 + (lo - 256 if lo & 0x80 else lo)) & 0xFFFF:04X}",
        }[mode]
        hexb = " ".join(f"{x:02X}" for x in b)
        out.append(f"{pc:04X}  {hexb:<9} {m} {arg}".rstrip())
        pc += n
    return out


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("start", type=lambda s: int(s, 16))
    ap.add_argument("end", type=lambda s: int(s, 16))
    ap.add_argument("--image", type=Path, default=root / "assets/atari/extracted/road_race_mem_0000_bfff.bin")
    args = ap.parse_args()
    mem = args.image.read_bytes() + b"\x00" * 4
    print("\n".join(disasm(mem, args.start, args.end)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
