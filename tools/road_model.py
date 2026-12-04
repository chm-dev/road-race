#!/usr/bin/env python3
"""Stage 3: validated Python model of the Atari driving picture's road (spec section 7).

Hand transcription of the original 6502 code, carry-exact, layer by layer:

    geometry(mem)        $AF85-$B10A + $B173-$B177  even frames: per-segment slopes $7D-$96, view x $7C
    accumulate(mem)      $B1E6-$B277                even frames: per-line array $7E-$E5, $28, $26, DL $0A1E
    dl_build(mem)        $B5F9-$B7CB (+ sub_7AF8)   even frames: DL LMS bytes, HSCROL table $74A6-$750D
    markings(mem)        $B412-$B505                odd frames: centre-line pixels in the bitmap, $2B
    decode(mem)          DLI kernel $8D34-$8EB3     every frame: per beam line source address, HSCROL,
                                                     colours, traffic-car band (P2/P3) values

`mem` is a 64 KB bytearray (or a ReadTracker around one) holding the Atari RAM the code reads; the
functions write their outputs into it exactly where the Atari code does. `frame(mem)` runs the
road logic of one frame in the original order (input: RAM at $AF85); `decode` + `nes_lines` give the per-line
table for the NES kernel from the RAM at DLI entry.

Beam lines are Altirra beam_y (DL line + 8): horizon 70-82, road 83-184.
Per-line source: linear bitmap pixel of displayed wide-playfield pixel p (0..191) is
    4 * (A - $2000) + p - HSCROL          (render-checked against Altirra, tools/road_validate.py)
with A the line's fetch address (LMS, or LMS + 48 for the second line of a pair).
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin"

HORIZON_LINES = range(70, 83)        # beam lines
ROAD_LINES = range(83, 185)
BITMAP = 0x2000
ROW_BYTES = 48                       # DMACTL $3F: wide playfield, 48 bytes = 192 pixels per line


class ReadTracker:
    """bytearray wrapper that records every address read (documents the model inputs)."""

    def __init__(self, mem: bytearray):
        self.mem = mem
        self.reads: set[int] = set()
        self.writes: set[int] = set()

    def __getitem__(self, a: int) -> int:
        if a not in self.writes:
            self.reads.add(a)
        return self.mem[a]

    def __setitem__(self, a: int, v: int) -> None:
        self.writes.add(a)
        self.mem[a] = v & 0xFF


# --------------------------------------------------------------------------- 6502 helpers

def adc(a: int, m: int, c: int) -> tuple[int, int]:
    s = a + m + c
    return s & 0xFF, 1 if s > 0xFF else 0


def sbc(a: int, m: int, c: int) -> tuple[int, int]:
    s = a - m - (1 - c)
    return s & 0xFF, 1 if s >= 0 else 0


# --------------------------------------------------------------------------- layer r: road generator

def curve_step(mem) -> None:
    """$ACFF-$AD17 + $AEE0-$AF49: the random road, once per driving frame before geometry().

    Odd frames only (even frames: SEC at $ACF7 -> the PLP/BCS skips the step): $60 -= 2*speed; on
    its borrow the curve state $5E advances one step. $5E: bits 6-7 near curve, bits 4-5 far curve
    (0 straight, 1 / 3 the two directions; 2 never made), bits 0-2 = segment (7..1) where the far
    curve starts; it moves one segment toward the car per step and then the far curve becomes the
    near one. With no transition pending: $6A counts down one per step; at 0 a new far curve
    (rng_lo $5A & $30, $20 -> 0) and a new duration $6A = rng_hi $5B. Near a city ($34 bit7) the
    far curve is forced to 1 with a transition at 7; once the skyline is up ($0A10 >= $24) the far curve
    is straight and $34 gets ROR (bit7 stays set)."""
    m = mem
    if not (m[0x2F] & 0x80):
        return
    a7 = (m[0x5F] << 1) & 0xFF
    m[0x60], c = sbc(m[0x60], a7, 1)
    if c:
        return
    t = m[0x5E] & 7
    if t:
        if t >> 1:
            m[0x5E] = (m[0x5E] - 1) & 0xFF
        else:
            v = m[0x5E] & 0x30
            m[0x5E] = (v << 2 | v) & 0xFF
        return
    if m[0x34] & 0x80:
        a = m[0x5E] & 0xC0
        if m[0x0A10] >= 0x24:                     # skyline up (live, trace city_skyline)
            m[0x34] = (m[0x34] >> 1) | 0x80
            m[0x5E] = a | 0x07
        else:
            m[0x5E] = a | 0x17
        return
    if m[0x6A]:
        m[0x6A] = (m[0x6A] - 1) & 0xFF
        return
    a8 = m[0x5A] & 0x30
    if a8 == 0x20:
        a8 = 0
    m[0x6A] = m[0x5B]
    if (a8 ^ m[0x5E]) & 0x30:
        a8 |= 7
    m[0x5E] = ((m[0x5E] << 2) | a8) & 0xFF


# --------------------------------------------------------------------------- layer d: geometry

def geometry(mem) -> None:
    """$AF85-$B10A on an even frame (the odd-frame object projection at $B07F is not modelled here),
    then $B173-$B177: $7C = view x of the top road line pair."""
    m = mem
    m[0xC3] = m[0x5E] & 7
    m[0xC4] = 0
    ptr = m[0x09] | m[0x0A] << 8
    m[0xBB] = m[ptr]
    m[0xC0] = m[0xBB] >> 2
    for z in (0x78, 0x99, 0x97, 0x98, 0xA0, 0xA1):
        m[z] = 0
    x = 0
    y = 0
    c = 0
    while True:                                   # L_AFA7
        a = m[0x5E]
        if y < m[0xC3]:                           # CPY $C3 / BCC L_B000
            pass
        else:
            if y == m[0xC3] and y != 0:
                # segment where the curve changes: transition offset from $60 and tab_1463
                yy = (a >> 1) & 0x78
                a = m[0x1463 + yy]
                if a != 0x20:
                    m[0xA8] = a
                    m[0x78] = 4
                    m[0xA9] = 0
                    a = m[0x60] ^ 0xFF
                    a >>= 1                       # LSR (C = old bit0, then CLC)
                    a, c = sbc(a, m[0x60], 0)     # CLC / SBC $60
                    m[0xA9] = (m[0xA9] << 1 | c) & 0xFF          # ROL $A9
                    c = a >> 7; a = (a << 1) & 0xFF                # ASL A
                    nc = m[0xA9] >> 7; m[0xA9] = (m[0xA9] << 1 | c) & 0xFF; c = nc   # ROL $A9
                    if m[0xA8] & 0x40:                             # BIT $A8 / BVC
                        c = a >> 7; a = (a << 1) & 0xFF
                        nc = m[0xA9] >> 7; m[0xA9] = (m[0xA9] << 1 | c) & 0xFF; c = nc
                    c = a >> 7; a = (a << 1) & 0xFF                # L_AFDC: ASL A
                    nc = m[0x99] >> 7; m[0x99] = (m[0x99] << 1 | c) & 0xFF; c = nc   # ROL $99
                    c = a >> 7; a = (a << 1) & 0xFF                # ASL A
                    nc = m[0x99] >> 7; m[0x99] = (m[0x99] << 1 | c) & 0xFF; c = nc   # ROL $99
                    if not (m[0xA8] & 0x80):                       # BIT $A8 / BMI
                        a, c = adc(m[0x97], m[0xA9], c)
                    else:
                        a, c = sbc(1, m[0x99], c)
                        m[0x99] = a
                        a, c = sbc(m[0x97], m[0xA9], 1)
                    m[0x97] = a
                # L_AFFA
                y = m[0x98]
                a = m[0x5E]
            a = (a << 2) & 0xFF                   # L_AFFE: ASL A / ASL A
        m[0xC1] = a                               # L_B000
        m[0xBE] = m[0x9378 + y]
        a, c = sbc(m[0xBE], m[0x9377 + y], 1)
        y = m[0x10B9 + a]
        a = m[0x97]
        while True:                               # L_B012
            m[0xBF] = a
            s, c = adc(a, m[0xA0], 0)
            m[0xA0] = s
            if m[0xBF] & 0x80:                    # 16-bit signed accumulate into $A1:$A0
                if not c:
                    m[0xA1] = (m[0xA1] - 1) & 0xFF
            elif c:
                m[0xA1] = (m[0xA1] + 1) & 0xFF
            a, c = adc(m[0xBF], 8, 0)             # L_B025: CLC / ADC #8
            m[0x7D + x] = a
            # even frame: BIT odd_frame / BPL L_B032
            x += 1                                # L_B032
            if x == m[0xBE]:
                break                             # -> L_B066
            t = m[0x9380 + y]
            if m[0xC1] & 0x40:                    # BIT $C1 / BVC L_B059
                if m[0xC1] & 0x80:
                    a, c = adc(t, m[0x97], 0)     # CLC / ADC $97
                else:
                    a, c = adc(t ^ 0xFF, m[0x97], 1)   # EOR #$FF / SEC / ADC $97 = $97 - t
                y += 1
            else:
                a = m[0x97]                       # L_B059 (C unchanged)
            m[0x78] = (m[0x78] - 1) & 0xFF        # L_B049: DEC $78 / BNE L_B012
            if m[0x78] == 0:
                a, c = adc(a, m[0x99], 0)
                m[0x78] = 4
        # L_B066
        m[0x98] = (m[0x98] + 1) & 0xFF
        y = m[0x98]
        if y >= 8:
            break                                 # -> L_B05D
        if m[0xC1] & 0x40:                        # LDA #3 / BIT $C1 / BVC / BMI / LDA #$FD / ADC $97 (C=0)
            d = 3 if m[0xC1] & 0x80 else 0xFD
            m[0x97] = (d + m[0x97]) & 0xFF
    # L_B05D: $A9:$A0 >> 2, + view $6D
    m[0xA9] = m[0xA1]
    v = (m[0xA9] << 8 | m[0xA0]) >> 2             # LSR $A9 / ROR A twice
    m[0xA9] = (m[0xA9] >> 2) & 0xFF
    a, c = adc(v & 0xFF, m[0x6D], 0)
    # CPX #$19 / BCS (x = $1A here on even frames) -> car_x_from_lateral: ADC #$58 with C = 1
    m[0x7C] = (a + 0x58 + 1) & 0xFF


# --------------------------------------------------------------------------- layer c: accumulate

def accumulate(mem) -> None:
    """$B1E6-$B277 (even frames): top pair from $7C, per-line slope bytes expanded 4 lines per
    segment with a carried 1/16 fraction, positions summed through tab_0800 = -(v>>4) (8 -> +8)."""
    m = mem
    v = m[0x7C]
    m[0xE5] = v
    w = v ^ 0xF0
    m[0x750D] = w
    m[0x750C] = w
    m[0x0A1E] = m[0x0FF4 + (w & 0xF0)]           # pair 0 LMS lo (no base added)
    a = 0
    y = 0x19
    x = 0x61
    first = True
    while True:
        if not first:                             # L_B203
            x = m[0x9072 + y]
            a = ((a & 0x0F) + m[0x7D + y]) & 0xFF; m[0x82 + x] = a
            a = ((a & 0x0F) + m[0x7D + y]) & 0xFF; m[0x81 + x] = a
        first = False
        a = ((a & 0x0F) + m[0x7D + y]) & 0xFF; m[0x80 + x] = a   # L_B218
        a = ((a & 0x0F) + m[0x7D + y]) & 0xFF; m[0x7F + x] = a
        y -= 1
        if y == 0:
            break
    a = ((a & 0x0F) + m[0x7D]) & 0xFF; m[0x7F] = a
    a = ((a & 0x0F) + m[0x7D]) & 0xFF; m[0x7E] = a
    x = 0x64
    a = m[0x81 + x]
    while True:                                   # L_B23B: two lines per stored pair value
        for _ in range(2):
            a = (a + m[0x0800 + m[0x7D + x]]) & 0xFF
            x -= 1
            a = (a + m[0x0800 + m[0x7D + x]]) & 0xFF
            m[0x80 + x] = a
            x -= 1
        if x == 0:
            break
    xx = m[0x81]
    m[0x28] = 0x40 if xx < 0x11 else (0x80 if xx >= 0x3C else 0)
    m[0x26] = (xx + 0x50) & 0xFF


# --------------------------------------------------------------------------- layer b: DL build

def _row(m, src: int, hs: int, tab: int, base: int | None, dl: int) -> None:
    v = m[src] ^ 0xF0
    m[hs + 1] = v
    m[hs] = v
    a = m[tab + (v & 0xF0)]
    if base is not None:
        a = (a + m[base]) & 0xFF
    m[dl] = a


def _row_hi(m, src: int, hs: int, dl: int, hi: int) -> None:
    """rows whose LMS may cross a page: lo from tab_1002, hi = hi or hi-1 by the sign of the lo byte."""
    v = m[src] ^ 0xF0
    m[hs + 1] = v
    m[hs] = v
    a = m[0x1002 + (v & 0xF0)]
    m[dl + 1] = hi - 1 if a & 0x80 else hi
    m[dl] = a


def sub_7af8(mem) -> None:
    """city skyline rows: copies the horizon LMS into the top (8-$33)/2 road pairs while $33 < 8 (live, near a city)."""
    m = mem
    x = m[0x33]
    while x != 8:
        y = m[0x1004 + x]
        a, c = adc(m[0x0A0F], m[0x1009 + x], 0)
        m[0x0A1E + y] = a
        a, c = adc(m[0x0A10], m[0x1014 + x], c)
        m[0x0A1F + y] = a
        x = (x + 2) & 0xFF


def dl_build(mem) -> None:
    """$B5F9-$B7CB (even frames)."""
    m = mem
    v = m[0xE3] ^ 0xF0                            # pair 1
    m[0x750B] = v; m[0x750A] = v
    m[0x0A22] = (m[0x0FF4 + (v & 0xF0)] + 0x60) & 0xFF
    for x in (4, 2):                              # pairs 2, 3
        _row(m, 0xDD + x, 0x7504 + x, 0x1005, 0x90C6 + x, 0x0A26 + m[0x90B7 + x])
    _row_hi(m, 0xDD, 0x7504, 0x0A2E, 0x2E)        # pair 4
    sub_7af8(m)
    for x in (4, 2):                              # pairs 5, 6
        _row(m, 0xD7 + x, 0x74FE + x, 0x1001, 0x90C6 + x, 0x0A32 + m[0x90B7 + x])
    for x in (8, 6, 4, 2, 0):                     # pairs 7-11
        _row(m, 0xCF + x, 0x74F6 + x, 0x1013, 0x90C2 + x, 0x0A3A + m[0x90B3 + x])
    _row(m, 0xD3, 0x74FA, 0x1013, None, 0x0A42)   # pair 9 again: the jump-back row (no base, hi $2C)
    _row_hi(m, 0xCD, 0x74F4, 0x0A4E, 0x31)        # pair 12
    for zp, hs, dl, hi in ((0xBD, 0x74E4, 0x0A52, 0x34), (0xAD, 0x74D4, 0x0A72, 0x37),
                           (0x9D, 0x74C4, 0x0A92, 0x3A), (0x8D, 0x74B4, 0x0AB2, 0x3D)):
        for x in (0x0E, 0x0C, 0x0A, 0x08, 0x06, 0x04, 0x02):
            _row(m, zp + x, hs + x, 0x1001, 0x90BC + x, dl + m[0x90AD + x])
        _row_hi(m, zp, hs, dl + 0x1C, hi)         # pairs 20, 28, 36, 44 ($0A6E + $20k)
    for x in (0x0C, 0x0A, 0x08, 0x06, 0x04, 0x02):   # pairs 45-50
        _row(m, 0x7F + x, 0x74A6 + x, 0x1001, 0x90BE + x, 0x0AD2 + m[0x90AF + x])


# --------------------------------------------------------------------------- markings (odd frames)

MARK_PIX = (0xDF, 0xF7, 0xFD, 0x7F)            # step s writes pixel (s+1)%4 of its byte as colour 01


def marking_steps() -> list[tuple[int, int, int]]:
    """(step, address A, address B) of the 47 marking steps; B = A + 48 (the next bitmap row)."""
    out = []
    ptr = 0x2F37
    a, b = 2, 0x32
    for s in range(47):
        out.append((s, ptr + a, ptr + b))
        ptr += 0x60
        if s % 4 == 2:
            a += 1
            b += 1
    return out


def markings(mem) -> None:
    """$B412-$B505 (odd frames; skipped while tune_step $5D != 0)."""
    m = mem
    if m[0x5D]:
        return
    a = (m[0x5F] << 1) & 0xFF
    if a >= 0x76:
        a = 0x74
    m[0xA7] = a
    m[0x2B] = (m[0x2B] - a) & 0xFF
    phase = (m[0x2B] >> 4) & 0x0F
    table = 0x94EA if phase < 8 else 0x92F4
    mask = m[0x93EA + phase]
    m[0xA7] = mask
    for s, ad, bd in marking_steps():
        v = MARK_PIX[s % 4] if m[table + s] & mask else 0xFF
        m[ad] = v
        m[bd] = v
    m[0x2F39] = 0xDF
    m[0x2C39] = m[0x2FF9]
    m[0x2C69] = m[0x2FF9]


# --------------------------------------------------------------------------- layer a: decode (DLI kernel)

def dl_fetch(mem) -> dict[int, int]:
    """Fetch address of every mode-E line of the driving DL $0A00, by beam line."""
    m = mem
    out = {}
    line = 8
    i = 0x0A00
    cur = 0
    while True:
        b = m[i]
        mode = b & 0x0F
        if mode == 0:
            line += ((b >> 4) & 7) + 1
            i += 1
            continue
        if mode == 1:
            break
        if b & 0x40:
            cur = m[i + 1] | m[i + 2] << 8
            i += 3
        else:
            cur += ROW_BYTES if mode == 0x0E else 0
            i += 1
        if mode == 0x0E:
            out[line] = cur
        line += {2: 8, 6: 8, 0x0E: 1}[mode]
    return out


def decode(mem, hscrol_vbi: int, gtia0: dict[str, int]) -> tuple[dict[int, dict], list[tuple]]:
    """Line-level transcription of the DLI kernel $8D34-$8EB3.

    Returns (per_line, writes). writes = [(reg, beam_line, value, pc)]: every register store of the kernel
    with the beam line it takes effect on (a store at machine cycle >= 104 counts for the next line).
    Lines advance at each STA WSYNC, plus two measured crossings where the code itself runs past the
    end of a line under the horizon's playfield DMA ($8D74 and $8E1A). per_line[L] = register state
    at the end of beam line L (stores that land mid-line, x 21-91, split that line: spec 7c) plus
    the line's fetch address."""
    m = mem
    fetch = dl_fetch(m)
    st = dict(gtia0)
    st["HSCROL"] = hscrol_vbi
    lines: dict[int, dict] = {}
    writes: list[tuple] = []
    line = 69

    def wsync() -> None:
        nonlocal line
        lines[line] = dict(st)
        line += 1

    def w(pc: int, *regs_val) -> None:
        *regs, v = regs_val
        for r in regs:
            st[r] = v
            writes.append((r, line, v, pc))

    wsync()                                               # $8D4D (line 69)
    w(0x8D5A, "COLPF0", m[0x13])                          # line 70
    w(0x8D5F, "COLPF3", m[0x22])
    sizem = m[0x9F58 + m[0x2E]]
    w(0x8D67, "SIZEM", sizem)
    m[0x41] = m[0x9F54 + (sizem & 3)]
    h = m[0x2D]
    wsync()                                               # measured crossing: $8D74 lands at line 70 x112
    w(0x8D74, "HPOSM3", h)
    h = (h + m[0x41]) & 0xFF; w(0x8D7A, "HPOSM2", h)
    h = (h + m[0x41]) & 0xFF; w(0x8D7F, "HPOSM1", h)
    h = (h + m[0x41]) & 0xFF; w(0x8D84, "HPOSM0", h)
    xi = m[0x30] if m[0x42] else m[0x79]
    road_col = m[0x90E1 + xi]                             # SMC immediate $8E2D (COLPF2 = road)
    wsync()                                               # $8D95
    m[0x0C] = 0
    yv = 6
    first = True
    while yv >= 0:                                        # $8DA3 loop: dusk sky ramp COLBK from $0C
        if not first:
            wsync()
            if m[0x0C]:
                w(0x8DAA, "COLBK", m[0x0C])
        first = False
        if not (m[0x01] & 0x80):
            m[0x0C] = m[0x90F1 + m[0x01]]
            if yv & 1:
                m[0x01] = (m[0x01] - 1) & 0xFF
        yv -= 1
    wsync()                                               # $8DBF
    w(0x8DC4, "HPOSP0", m[0x3F]); w(0x8DC7, "HPOSP1", m[0x3F])   # player car
    w(0x8DCF, "COLPM1", 0x86)
    wsync()                                               # $8DD4
    w(0x8DD7, "PRIOR", 0x11)
    w(0x8DDA, "SIZEP0", 0x11); w(0x8DDD, "SIZEP1", 0x11)
    t = m[0x30]
    if t == 0x0E:                                         # fog: 2 x JSR to an RTS (timing pad), COLPM3 = 4
        colpm3 = 4
    elif t == 0x0D and m[0x42] == 6:                      # snow at night: road colour patched to 2
        road_col = 2
        colpm3 = 4
    else:
        colpm3 = m[0x105B + m[0x32]] if m[0x42] else m[0x1056 + m[0x32]]
    late = t == 0x0E or (t == 0x0D and m[0x42] != 6)
    if late:
        wsync()                                           # measured: the fog pad / snow-day branch puts $8E0F past x 104
    w(0x8E0F, "COLPM3", colpm3)
    if not late:
        wsync()                                           # measured crossing: $8E1A lands at line 81 (x 1-3) / 80 x 111-113
    w(0x8E1A, "COLPM0", 0 if m[0x42] else 2)
    ground = m[0x42]
    for xx in range(8, -1, -1):                           # $8E1F: first 8 road lines (X < $33)
        a = m[0x7506 + xx]
        wsync()
        if xx < m[0x33]:
            w(0x8E29, "HSCROL", a)
            w(0x8E2E, "COLBK", ground)
            w(0x8E31, "COLPF2", road_col)
    xb = 6                                                # $8E37: 7 traffic bands
    yv = 0x5E
    state = "band"
    while True:
        if state == "band":                               # L_8E5B
            yv -= 1
            w(0x8E5E, "COLPF1", m[0xC1 + xb]); w(0x8E61, "COLPF0", m[0xC1 + xb])
            wsync(); w(0x8E6A, "HSCROL", m[0x74A8 + yv])
            m[0x41] = m[0xF5 + xb]
            w(0x8E73, "COLPM2", m[0xBA + xb])
            wsync(); w(0x8E7C, "HSCROL", m[0x74A7 + yv])
            sz = m[0x9B5A + xb]
            w(0x8E82, "SIZEP2", sz); w(0x8E85, "SIZEP3", sz)
            w(0x8E8A, "HPOSP2", m[0x43 + xb]); w(0x8E8D, "HPOSP3", m[0x43 + xb])
            wsync(); w(0x8E96, "HSCROL", m[0x74A6 + yv])
            xb -= 1
            yv -= 1
            if yv & 0x80:
                break
            yv -= 1                                       # L_8E42
            state = "line"
        if state == "line":                               # L_8E43
            wsync(); w(0x8E49, "HSCROL", m[0x74A7 + yv])
            if yv != m[0x41]:
                yv -= 1                                   # L_8E3D
                if yv == 0:
                    break                                 # -> L_8E9D
                continue
            yv -= 1                                       # $8E50
            wsync(); w(0x8E57, "HSCROL", m[0x74A7 + yv])
            yv -= 1
            state = "band"
    wsync()                                               # $8EA0: end of the last road line
    lines[line] = dict(st)
    out = {}
    for ln in range(70, 185):
        rec = {k: lines[ln].get(k) for k in ("HSCROL", "COLBK", "COLPF0", "COLPF1", "COLPF2", "COLPF3", "COLPM2",
                                              "COLPM3", "HPOSP2", "HPOSP3", "SIZEP2", "SIZEP3", "HPOSP0", "COLPM0",
                                              "COLPM1", "PRIOR")}
        rec["addr"] = fetch.get(ln)
        out[ln] = rec
    return out, writes

def source(rec: dict) -> dict:
    """Per-line source for the NES: linear bitmap pixel shown at wide-playfield pixel 0, its row and x."""
    p0 = 4 * (rec["addr"] - BITMAP) - (rec["HSCROL"] & 0x0F)
    return {"pix0": p0, "row": p0 // 192, "x": p0 % 192}


def vbi_state(mem) -> dict[str, int]:
    """Registers the VBI ($BE13-$BED2, driving, $33 = 8) leaves for the horizon lines. Also sets $13
    (COLPF0 of the horizon, written by the DLI at line 70). Sky COLBK = $00 (already includes the
    VBI's dusk ramp, $BE1D-$BE31)."""
    m = mem
    t = m[0x30]
    st = {"COLBK": m[0x00], "PRIOR": 0x04}
    pm = 0x02 if t == 0x0E else (0x0D if m[0x42] else 0x09)
    st["COLPM0"] = st["COLPM1"] = st["SIZEP0"] = st["SIZEP1"] = pm
    st["HPOSP0"] = m[0x31]
    st["HPOSP1"] = (m[0x31] + 0x70) & 0xFF
    if m[0x33] != 8:                                 # city skyline shown ($BE78-$BEA6): colours per city_to
        c = m[0x3D]
        if t == 0x0E:
            y = a = x = 0x04
        elif m[0x42] and m[0x42] != 6:
            y, a, x = m[0x45C4 + c], m[0x45AB + c], m[0x4592 + c]
        else:
            y, a, x = m[0x460F + c], m[0x45F6 + c], m[0x45DD + c]
    elif m[0x42] and t == 0x0D and m[0x42] == 6:
        y, a, x = 0x08, 0x06, 0x04                   # snow at night
    else:
        x = t if m[0x42] else m[0x79]
        y, a, x = m[0x91E1 + x], m[0x9201 + x], m[0x91F1 + x]
    st["COLPF2"], st["COLPF1"] = y, a
    m[0x13] = x
    return st


# --------------------------------------------------------------------------- frame

def frame(mem) -> None:
    """The road logic of one driving frame, in the original order. Input: RAM as at $AF85 (zero page after
    curve_step, which runs earlier in the frame: call curve_step(mem) first when starting from the previous
    frame's state). Even frames ($2F bit7 clear): geometry, accumulate, DL build (+ skyline rows). Odd
    frames: markings + skyline rows. The display decode needs the zero page at DLI entry (traffic x, band
    tables, colours are set later in the frame): decode(mem_at_dli, mem_at_dli[$07], vbi_state(mem_at_dli))."""
    if mem[0x2F] & 0x80:
        markings(mem)
        sub_7af8(mem)                                 # $B5F3: odd frames also refresh the skyline rows
    else:
        geometry(mem)
        accumulate(mem)
        dl_build(mem)

def load_image() -> bytearray:
    return bytearray(IMAGE.read_bytes()) + bytearray(0x10000 - 0xC000)


def nes_lines(per_line: dict[int, dict], mem) -> list[dict]:
    """The table the NES kernel needs, one entry per beam line 70..184: fetch address, linear start pixel
    pix0 (wide-playfield pixel p shows bitmap pixel pix0 + p), row = pix0 // 192, x = pix0 % 192, HSCROL,
    the four playfield colours, plus the marking phase of the frame ($2B >> 4)."""
    out = []
    for ln in range(70, 185):
        r = per_line[ln]
        s = source(r)
        out.append({"line": ln, "addr": r["addr"], "pix0": s["pix0"], "row": s["row"], "x": s["x"],
                    "hscrol": r["HSCROL"] & 15, "colbk": r["COLBK"], "colpf0": r["COLPF0"],
                    "colpf1": r["COLPF1"], "colpf2": r["COLPF2"], "mark_phase": (mem[0x2B] >> 4) & 15})
    return out


def main() -> int:
    import argparse
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from road_validate import base_memory, bitmap_at, load
    ap = argparse.ArgumentParser(description="print the per-line table of one traced frame (model output)")
    ap.add_argument("trace", type=Path)
    ap.add_argument("--frame", type=int, default=0)
    args = ap.parse_args()
    doc = load(args.trace)
    f = doc["frames"][args.frame]
    zg = bytes.fromhex(f["zg"])
    m = base_memory(doc)
    m[0:0x100] = zg
    dd = bytes.fromhex(f["zd_diff"])
    for k in range(0, len(dd), 2):
        m[dd[k]] = dd[k + 1]
    m[0x0A00:0x0AF0] = bytes.fromhex(f["dl"]); m[0x74A6:0x750F] = bytes.fromhex(f["hs"])
    m[0x2000:0x4000] = bitmap_at(doc, f)
    per_line, _ = decode(m, m[0x07], vbi_state(m))
    print("line  addr  pix0  row   x  hs colbk pf0 pf1 pf2 phase")
    for e in nes_lines(per_line, m):
        print(f"{e['line']:4d} ${e['addr']:04X} {e['pix0']:5d} {e['row']:4d} {e['x']:3d} {e['hscrol']:3d}   "
              f"${e['colbk']:02X} ${e['colpf0']:02X} ${e['colpf1']:02X} ${e['colpf2']:02X} {e['mark_phase']:3d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
