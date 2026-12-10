#!/usr/bin/env python3
"""Stage 6 flow host check: harness skeleton (step 1). The port check (step 2) diffs the NES flow code against the model.

What runs now:
  1. the model self-test (BCD primitives, no data needed);
  2. seeded vector generation: random VALID-BCD states for each routine (the inputs the Atari code can hold), run through
     the model, so the vector shapes and the model's paths are exercised before the port exists;
  3. the executor hook: run the same vector on the 6502 code of the Atari image (the routines in
     assets/atari/extracted/road_race_entry_0000_bfff.bin) and on the NES port (src/nes/flow.s, symbols from the
     built .noi). NOT available: tools/atari_traffic_model.py's Cpu asserts D clear (no decimal mode), so the Atari
     decimal code cannot run there. The routines are therefore MODEL-ONLY until an executor with decimal mode exists
     (the list is printed; a routine is only as good as its dump/trace validation in tools/nes_flow_model.py check).

    python -I tools/nes_flow_host.py [--fuzz N] [--seed S]

If src/nes/flow.s is absent the wrapper tests/host_flow.ps1 prints NO NES FLOW CODE YET and exits 0; this script
prints the same line in that case. When flow.s exists the port check runs (exit 2 until the executor exists).
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import nes_flow_model as model  # noqa: E402

FLOW_SRC = ROOT / "src" / "nes" / "flow.s"
NOI = ROOT / "roms" / "road_race.noi"

# Routines the port check must cover (Atari entry points in the image; the NES symbol is the port's name)
ROUTINES = {
    "leg_end": 0xA66D,
    "avg_mph": 0x848F,
    "race_end_check": 0xB945,
    "game_over_status": 0x8145,
    "timer_tick": 0x844D,
    "final_standings_check": 0xB7FD,
    "standings_rank": 0xB834,
    "standings_insert": 0x81D6,
    "leg_timer_load": 0xB90B,
}


def random_state(rng: random.Random, rom: bytes) -> bytearray:
    """A RAM image with the flow variables set to valid BCD (or legal) values; the rest is zero.
    Ranges are the ones the Atari code can hold: BCD minutes < 60, hours and miles 2 digits per byte."""
    ram = bytearray(0x10000)
    for k in (0x6E, 0x6F, 0x70, 0x71, 0x72, 0xF3, 0xF4, 0xA2, 0xA3):
        ram[k] = model.bcd_byte(rng.randrange(100))
    ram[0x71] = model.bcd_byte(rng.randrange(10))
    ram[0x72] = model.bcd_byte(rng.randrange(100))
    ram[0x73] = model.bcd_byte(rng.randrange(60))
    ram[0x37] = model.bcd_byte(rng.randrange(60))
    ram[0x38] = model.bcd_byte(rng.randrange(100))
    ram[0x3C] = rng.randrange(0, 27)
    ram[0x3D] = rng.randrange(0, 27)
    ram[0x36] = rng.randrange(0, 0x60)
    ram[0x35] = rng.choice([0x00, 0x04, 0x80])
    ram[0x5C] = rng.choice([0x00, 0xFF])
    ram[0x3E] = rng.choice([0x40, 0xA0])
    ram[0x070D] = rng.randrange(256)
    ram[0x7519] = rng.randrange(1, 5)
    ram[0x0980:0x09A0] = model.status_text(model.Machine(ram, rom), rng.choice([5, 6, 0, 1]))
    ram[0xB2] = 0x88
    ram[0xCC] = 0x0E
    return ram


def noi_symbols(path: Path) -> dict[str, int]:
    """Symbols from the built .noi ('name address' pairs, hex address); the port check resolves the routines here."""
    out: dict[str, int] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            out[parts[-2].lstrip("_")] = int(parts[-1].lstrip("$"), 16)
        except ValueError:
            continue
    return out


def model_fuzz(n: int, seed: int) -> dict[str, int]:
    """Run each model routine on n random states. Counts the vectors that ran without an exception."""
    rom = model.load_image()
    rng = random.Random(seed)
    counts = {k: 0 for k in ROUTINES}
    for _ in range(n):
        base = random_state(rng, rom)
        for name in ROUTINES:
            m = model.Machine(base, rom)
            if name == "leg_end":
                model.leg_end(m)
            elif name == "avg_mph":
                model.avg_mph(m)
            elif name == "race_end_check":
                model.race_end_check(m)
            elif name == "game_over_status":
                model.game_over_status(m)
            elif name == "timer_tick":
                model.timer_tick(m)
            elif name == "final_standings_check":
                model.final_standings_check(m)
            elif name == "standings_rank":
                model.standings_rank(m, m.ram[0x7519])
            elif name == "standings_insert":
                model.standings_insert(m, m.ram[0x7519], rng.randrange(11))
            elif name == "leg_timer_load":
                model.leg_timer_load(rom, rng.randrange(16), m.ram[0xA2], m.ram[0xA3])
            counts[name] += 1
    return counts


# ---- step 2a mirrors: the NES routines' arithmetic, line by line in Python (the 2A03 has no decimal mode, so the
# port's BCD is binary + fix-up).  These check the ALGORITHM against the model's decimal semantics (model.dec_adc,
# model.dec_sbc, model.timer_tick, model.timer_out, model.leg_timer_load).  They do not execute the 6502 code: the
# executed check is the Mesen trace (tools/nes_flow_trace.mjs + tools/nes_flow_trace_check.py).

def nes_b2n(a: int) -> int:
    """map.s map_b2n: A = BCD (0-99) -> binary: (tens << 3) + (tens << 1) + units."""
    t8 = (a & 0xF0) >> 1
    t2 = (a & 0xF0) >> 3
    return (t8 + t2 + (a & 0x0F)) & 0xFF


def nes_n2b(n: int) -> int:
    """map.s map_n2b: A = binary (0-99) -> BCD: subtract 10 into Y, then (Y << 4) | units."""
    y, a = 0, n
    while a >= 10:
        a -= 10
        y += 1
    assert y <= 9
    return ((y << 4) | a) & 0xFF


def nes_fl_add(a: int, b: int, c: int) -> tuple[int, int]:
    """flow.s fl_add: BCD a + b + carry c -> (BCD sum mod 100, carry out). Same instruction order as the asm."""
    fl_t = nes_b2n(a)
    s = (nes_b2n(b) + fl_t) & 0xFF          # CLC; ADC fl_t (sum <= 198, C stays 0)
    s = s + c                               # ADC fl_c (<= 199, C stays 0)
    cout = 0
    if s >= 100:                            # CMP #100; BCC
        s -= 100                            # SBC #100 with C = 1
        cout = 1
    return nes_n2b(s), cout


def nes_countdown(lo: int, hi: int) -> tuple[int, int]:
    """dash.s countdown (sub_844D port): lo != 0 -> lo = bcd_dec(lo); lo = 0 -> lo = $59 and hi = bcd_dec(hi).
    bcd_dec (dash.s): x = A - 1; if (x & $0F) >= $0A then x - 6; the caller keeps lo | hi != 0."""
    def bcd_dec(a: int) -> int:
        x = (a - 1) & 0xFF
        return (x - 6) & 0xFF if (x & 0x0F) >= 0x0A else x
    if lo != 0:
        return bcd_dec(lo), hi
    return 0x59, bcd_dec(hi)


def nes_timer_load(tab_min: int, tab_hr: int, carry_min: int, carry_hr: int) -> tuple[int, int]:
    """map.s pick timer (B90A-B929 port, binary): minutes s = b2n(carry_min) + b2n(tab_min); s >= 60 -> s - 60 (and
    -100 when still >= 100) with the hour carry; hours = b2n(tab_hr) + b2n(carry_hr) + carry, mod 100."""
    s = (nes_b2n(carry_min) + nes_b2n(tab_min)) & 0xFF
    ms_c = 0
    if s >= 60:
        ms_c = 1
        s -= 60
        if s >= 100:
            s -= 100
    minutes = nes_n2b(s)
    h = (nes_b2n(tab_hr) + nes_b2n(carry_hr) + ms_c) & 0xFF
    if h >= 100:
        h -= 100
    return minutes, nes_n2b(h)


def mirror_checks(rng: random.Random, n: int) -> list[tuple[str, int, int]]:
    """(name, cases, mismatches). Exhaustive where cheap, seeded random samples otherwise."""
    rom = model.load_image()
    out = []

    # 1. fl_add == model dec_adc on every valid BCD pair, carry 0 and 1 (the leg miles and the carry chain)
    bad = 0
    for a in range(100):
        for b in range(100):
            for c in (0, 1):
                want = model.dec_adc(model.bcd_byte(a), model.bcd_byte(b), c)
                got = nes_fl_add(model.bcd_byte(a), model.bcd_byte(b), c)
                bad += got != want
    out.append(("fl_add vs dec_adc: all valid pairs, carry 0/1", 20000, bad))

    # 2. the 3-byte miles chain of leg_end ($70 += $F4, $6F += $F3 + c, $6E += c) == the model's chain
    bad = 0
    for _ in range(n):
        tot = [model.bcd_byte(rng.randrange(100)) for _ in range(3)]          # $6E, $6F, $70
        leg = [model.bcd_byte(rng.randrange(100)) for _ in range(2)]          # $F3, $F4
        ram = bytearray(0x10000)
        ram[0x6E], ram[0x6F], ram[0x70] = tot
        ram[0xF3], ram[0xF4] = leg
        c = 0
        ram[0x70], c = model.dec_adc(ram[0xF4], ram[0x70], 0)                 # the model's leg_end lines
        ram[0x6F], c = model.dec_adc(ram[0xF3], ram[0x6F], c)
        ram[0x6E], c = model.dec_adc(ram[0x6E], 0x00, c)
        g70, c2 = nes_fl_add(tot[2], leg[1], 0)
        g6f, c2 = nes_fl_add(tot[1], leg[0], c2)
        g6e, _ = nes_fl_add(tot[0], 0, c2)
        bad += (g6e, g6f, g70) != (ram[0x6E], ram[0x6F], ram[0x70])
    out.append(("leg_end miles chain $6E-$70 vs model (random, carries)", n, bad))

    # 3. countdown: the dash.s port == model.timer_tick on every valid timer with lo | hi != 0
    bad = 0
    cases = 0
    for mm in range(60):
        for hh in range(100):
            lo, hi = model.bcd_byte(mm), model.bcd_byte(hh)
            if lo == 0 and hi == 0:
                continue
            m = model.Machine(bytearray(0x10000), rom)
            m.ram[0x37], m.ram[0x38] = lo, hi
            model.timer_tick(m)
            cases += 1
            bad += nes_countdown(lo, hi) != (m.ram[0x37], m.ram[0x38])
    out.append(("countdown (dash.s bcd_dec) vs model timer_tick: all valid timers, minute borrow incl.", cases, bad))

    # 4. timer_out post-state (the flow.s constants $5C, $5D, $38, status 5) == model.timer_out
    bad = 0
    for _ in range(n):
        ram = bytearray(0x10000)
        for _ in range(64):                 # sparse random RAM (the timer_out writes are constants)
            ram[rng.randrange(0x10000)] = rng.randrange(256)
        m = model.Machine(ram, rom)
        model.timer_out(m)
        ok = (m.ram[0x5C], m.ram[0x5D], m.ram[0x38]) == (0, 1, 1)
        bad += not ok
    out.append(("timer_out post-state $5C/$5D/$38 vs model (random RAM)", n, bad))

    # 5. the pick timer (map.s binary) == model.leg_timer_load, random table values and carries
    bad = 0
    for _ in range(n):
        tm, th = model.bcd_byte(rng.randrange(60)), model.bcd_byte(rng.randrange(100))
        cm, ch = model.bcd_byte(rng.randrange(100)), model.bcd_byte(rng.randrange(100))
        t = bytearray(0x9000)
        t[model.TAB_87E8] = tm
        t[model.TAB_87D8] = th
        want = model.leg_timer_load(t, 0, cm, ch)
        bad += nes_timer_load(tm, th, cm, ch) != want
    out.append(("pick timer (map.s binary) vs model leg_timer_load, random", n, bad))
    return out


def port_check(n: int = 20000) -> int:
    """Step 2a: the mirrors above (algorithm only). The executed NES check is the Mesen trace (tools/nes_flow_trace.mjs)."""
    syms = noi_symbols(NOI)
    rng = random.Random(0x2A)
    rows = mirror_checks(rng, n)
    bad_total = 0
    for name, cases, bad in rows:
        print(f"  {name:<92} {cases:>7} cases {bad:>5} mismatches")
        bad_total += bad
    # step 4g: flow_mph mirror vs the model's avg_mph (random BCD states + edge cases) and the RAM dumps
    rom = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()
    done, nbad, bad = mph_check(200, 0x4A, rom)
    print(f"  {'flow_mph mirror vs model avg_mph (random BCD + edge cases)':<92} {done:>7} cases {nbad:>5} mismatches")
    for line in bad[:5]:
        print("    " + line)
    bad_total += nbad
    dump_done, dump_bad = 0, 0
    for path in sorted(model.DEFAULT_DUMPS.glob("*_ram.bin")):
        ram = bytearray(path.read_bytes())
        if len(ram) != 0xC000:
            continue
        miles = bytes(ram[0x6E:0x71])
        ref = model.avg_mph(model.Machine(ram, rom))
        q4, digits = nes_mph(miles, ram[0x71], ram[0x72], ram[0x73], rom[model.TAB_40A6:model.TAB_40A6 + 256])
        dump_done += 1
        want = (0, 0, 0) if ref is None else (ref[0] & 0x0F, ref[1] >> 4, ref[1] & 0x0F)
        if digits != want:
            dump_bad += 1
            print(f"    dump {path.name}: model {ref} nes digits {digits}")
    print(f"  {'flow_mph mirror vs model avg_mph (all RAM dumps, state at the dump)':<92} {dump_done:>7} cases {dump_bad:>5} mismatches")
    bad_total += dump_bad
    # step 4g: flow_place mirror vs the literal listing model (random and directed rows, routes 1-4, ranks 1-11)
    pdone, pbad, plines = place_check(1000, 0x52, rom)
    print(f"  {'flow_place mirror vs field_place_model (random rows, routes 1-4)':<92} {pdone:>7} cases {pbad:>5} mismatches")
    for line in plines[:5]:
        print("    " + line)
    bad_total += pbad
    ddone, dbad, dlines, dhist = place_directed(1500, 0x61, rom)
    print(f"  {'flow_place mirror vs field_place_model (directed rows, ranks 1-11 covered)':<92} {ddone:>7} cases {dbad:>5} mismatches")
    for line in dlines[:5]:
        print("    " + line)
    bad_total += dbad
    print(f"port mirror check (flow.s algorithms, not an executor): {'PASS' if bad_total == 0 else 'FAIL'}; "
          f"{len(syms)} symbols in {NOI.name}")
    return 0 if bad_total == 0 else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuzz", type=int, default=200)
    ap.add_argument("--seed", type=int, default=6)
    args = ap.parse_args(argv)
    if model.selftest():
        return 1
    counts = model_fuzz(args.fuzz, args.seed)
    print(f"model vectors (seed {args.seed}): " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    if not FLOW_SRC.exists():
        print("NO NES FLOW CODE YET")
        return 0
    print("executor: none (2A03 has no decimal mode); step 2a runs the algorithm mirrors (port_check)")
    return port_check()



# ---- Stage 6 step 4g: flow_mph mirror (flow.s bcd_bin / bb_mul10 / fdiv / digit split) against the model's avg_mph

def nes_bcd_bin(src: bytes) -> int:
    """bcd_bin: BCD bytes (high first) -> binary; M = 10 M + nibble, 32-bit (as bb_mul10)."""
    m = 0
    for b in src:
        for nib in (b >> 4, b & 0x0F):
            m = (m * 10 + nib) & 0xFFFFFFFF
    return m


def nes_fdiv(m: int, d: int) -> tuple[int, int]:
    """fdiv: restoring divide, 32 steps, 4-byte dividend; D = 0 gives (0, 0) as the asm does."""
    if d == 0:
        return 0, 0
    r = 0
    for _ in range(32):
        top = (m >> 31) & 1
        m = (m << 1) & 0xFFFFFFFF
        r = ((r << 1) | top) & 0xFFFFFFFF
        t = r - d
        if t >= 0:
            r = t
            m |= 1
    return m, r


def nes_mph(miles: bytes, et_hi: int, et_lo: int, et_min: int, tab: bytes) -> tuple[int, tuple[int, int, int]]:
    """flow_mph: returns (Q mod 10000 binary, (hundreds, tens, units)).  N = miles x 100 (the Atari dividend
    $6E:$6F:$70:$AD with AD = 0), D = bcd(00, et_hi, et_lo, tab[min]) (the divisor $AA:$AB:$AC), Q = floor(N / D)."""
    d = nes_bcd_bin(bytes([0, et_hi, et_lo, tab[et_min]]))
    m = nes_bcd_bin(bytes(miles) + bytes([0]))
    q, _ = nes_fdiv(m, d)
    _, r1000 = nes_fdiv(q, 1000)
    h, r100 = nes_fdiv(r1000, 100)
    t, u = nes_fdiv(r100, 10)
    return q % 10000, (h, t, u)


def bcd_of(v: int) -> int:
    return ((v // 10) << 4) | (v % 10)


def rand_bcd(rng: random.Random, lo: int, hi: int) -> int:
    return bcd_of(rng.randint(lo, hi))


def mph_check(n: int, seed: int, rom: bytes) -> tuple[int, int, list[str]]:
    """Random valid-BCD states (the inputs the Atari code can hold) plus edge cases; the model's avg_mph is the reference.
    Quotients are kept small enough for the model's subtraction loop (it runs quotient-many iterations)."""
    rng = random.Random(seed)
    tab = rom[model.TAB_40A6:model.TAB_40A6 + 256]
    cases = []
    for _ in range(n):
        et_hi = rand_bcd(rng, 0, 9)
        if et_hi == 0:
            et_hi = rand_bcd(rng, 1, 9)        # divisor >= 10^4: the model's subtraction loop stays short
        et_lo = rand_bcd(rng, 0, 99)
        et_min = rand_bcd(rng, 0, 59)
        miles = bytes([rand_bcd(rng, 0, 99), rand_bcd(rng, 0, 99), rand_bcd(rng, 0, 99)])
        cases.append((miles, et_hi, et_lo, et_min))
    # edge cases: ET 0:00 (divisor 0: the NES shows 000), M = 0, ET 9:99:59, the 834 / 0:19 vector (the dump's miles
    # are not this vector: a check of the algorithm only), and a wrap: quotient 199999 (mod 10000 = 9999)
    cases += [
        (bytes([0x00, 0x83, 0x40]), 0x00, 0x00, 0x00),
        (bytes([0x00, 0x00, 0x00]), 0x09, 0x99, 0x59),
        (bytes([0x99, 0x99, 0x99]), 0x09, 0x99, 0x59),
        (bytes([0x00, 0x83, 0x40]), 0x00, 0x00, 0x19),
        (bytes([0x99, 0x99, 0x99]), 0x00, 0x05, 0x00),
    ]
    bad = []
    done = 0
    for miles, et_hi, et_lo, et_min in cases:
        q4, digits = nes_mph(miles, et_hi, et_lo, et_min, tab)
        ram = bytearray(0x10000)
        ram[0x6E:0x71] = miles
        ram[0x71] = et_hi
        ram[0x72] = et_lo
        ram[0x73] = et_min
        ref = model.avg_mph(model.Machine(ram, rom))
        if ref is None:
            ok = digits == (0, 0, 0) and q4 == 0
        else:
            bd, be = ref
            ok = (bcd_of(q4 // 100) == bd) and (bcd_of(q4 % 100) == be) and digits == (bd & 0x0F, be >> 4, be & 0x0F)
        done += 1
        if not ok:
            bad.append(f"miles {miles.hex()} et {et_hi:02X}{et_lo:02X}:{et_min:02X} ref {ref} nes q {q4} digits {digits}")
    return done, len(bad), bad




# ---- Stage 6 step 4g: field_place_tbd ($84CE-$85FE), a literal BCD model (NMOS decimal via nes_flow_model.dec_sbc)
# Inputs (Machine.ram): route $7519 (1-4), city_from $3C, route_goal $36, ET $71-$73, standings records at the page
# $7B+route (bytes 19-24 of each 25-byte record, rows 0-9).  Output: the rank $AE (1-11).  The listing's quirk is kept:
# avg_mph's "LDY $AC / LDA tab_40A6,Y / STA $AC" maps $AC again on every record (routes 1-3), so the divisor is
# tab[min] on the first record and tab[tab[min]] after that.  The Tour path sets $AC = 0 first (no quirk).


TAB_40A6 = model.TAB_40A6
dec_sbc = model.dec_sbc
dec_adc = model.dec_adc
Machine = model.Machine
TAB_8C21 = 0x8C21
TAB_7458 = 0x7458
TAB_7480 = 0x7480
TAB_8C26 = 0x8C26      # bcd_double_tab (route_goal - 26)
TAB_8C3F = 0x8C3F      # 0x50 (the Tour divisor's middle byte)
TAB_8D17 = 0x8D17
TAB_8D1A = 0x8D1A


def sub_8496(ram: bytearray) -> tuple[int, int]:
    """$8496: BCD repeated subtraction of (AA:AB:AC) from (A7:A8:A9:AD), AD = 0.  Returns (BD, BE)."""
    ram[0xBD] = 0
    ram[0xBE] = 0
    ram[0xAD] = 0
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


def field_place_model(m: Machine) -> int:
    """$84CE field_place_tbd: returns the rank (standings_row $AE, 1-11).  Writes the working bytes of the listing."""
    ram, rom = m.ram, m.rom
    route = ram[0x7519]
    city = ram[0x3C]
    rank = 1
    ram[0xAA], ram[0xAB], ram[0xAC] = ram[0x71], ram[0x72], ram[0x73]     # the ET as the divisor (84D8)
    page = (0x7B + route) << 8
    if route < 4:
        ptr = (rom[TAB_8D17 + route] << 8) | rom[TAB_8D1A + route]        # $9E:$9D checkpoint table of the route
        c0 = rom[ptr + city]
        c1 = rom[ptr + city + 25]
        for k in range(10):
            rec = page + 19 + 25 * k
            a9, c = dec_sbc(ram[rec + 2], c1, 1)
            a8, c = dec_sbc(ram[rec + 1], c0, c)
            if c:
                a7 = ram[rec]
            else:
                a7, c2 = dec_sbc(ram[rec], 0, 0)
                if not c2:
                    rank += 1                                              # record above the leg's miles: next
                    continue
            ram[0xA7], ram[0xA8], ram[0xA9] = a7, a8, a9
            ram[0xAC] = rom[TAB_40A6 + ram[0xAC]]                          # avg_mph: LDY $AC; LDA tab_40A6,Y; STA $AC
            if ram[0xAA] == 0 and ram[0xAB] == 0 and ram[0xAC] == 0:
                bd, be = 0, 0                                              # divisor 0: the listing never ends (NES: 0)
            else:
                bd, be = sub_8496(ram)
            idx = rom[TAB_8C21 + route] + rank - 1                         # sub_7B9E: X = tab_8C21[route] + row - 1
            hi, lo = rom[TAB_7458 + idx], rom[TAB_7480 + idx]
            if bd < hi or (bd == hi and be <= lo):
                rank += 1                                                  # carry clear: this row is passed
                continue
            return rank                                                    # carry set: place found
        return 11
    # Tour (route 4): ET test, then the cities x 2 divisor
    if ram[0x71] != 0 and ram[0x72] >= 0x41:
        return 11
    ram[0xAB] = rom[TAB_8C26 + ram[0x36] - 0x1A]
    ram[0xAA] = 0
    ram[0xAC] = 0
    ram[0xA7], ram[0xA8], ram[0xA9] = ram[0x71], ram[0x72], ram[0x73]
    cd, ce = sub_8496(ram)
    ram[0xAB] = rom[TAB_8C3F]
    for k in range(10):
        rec = page + 22 + 25 * k
        ram[0xA7], ram[0xA8], ram[0xA9] = ram[rec], ram[rec + 1], ram[rec + 2]
        ram[0xAA] = 0
        ram[0xAC] = 0
        bd, be = sub_8496(ram)
        if bd < cd or (bd == cd and be <= ce):
            rank += 1
            continue
        return rank
    return 11




# ---- Stage 6 step 4g: flow_place mirror (the binary arithmetic of flow.s) against field_place_model (BCD listing)

def place_mirror(route: int, city: int, goal: int, et: tuple, recs: list, rom: bytes) -> int:
    """flow_place as written in flow.s: binary 4-byte arithmetic, the AC quirk, the stop rules.  recs = 10 rows of the
    six bytes 19-24 of the standings record (miles, ET)."""
    tab = rom[TAB_40A6:TAB_40A6 + 256]
    rank = 1
    if route < 4:
        ptr = (rom[TAB_8D17 + route] << 8) | rom[TAB_8D1A + route]
        c0, c1 = rom[ptr + city], rom[ptr + city + 25]
        ac = et[2]
        cb = nes_bcd_bin(bytes([0, 0, c0, c1]))
        for k in range(10):
            r = recs[k]
            miles = nes_bcd_bin(bytes([0, r[0], r[1], r[2]]))
            diff = miles - cb
            if diff < 0:
                rank += 1
                continue
            ac = tab[ac]
            d = nes_bcd_bin(bytes([0, et[0], et[1], ac]))
            q, _ = nes_fdiv(((diff << 0) * 100) & 0xFFFFFFFF, d)
            rr = q % 10000
            idx = rom[TAB_8C21 + route] + rank - 1
            t = nes_bcd_bin(bytes([0, 0, rom[TAB_7458 + idx], rom[TAB_7480 + idx]]))
            if t < rr:
                return rank
            rank += 1
        return 11
    if et[0] != 0 and et[1] >= 0x41:
        return 11
    bd = rom[TAB_8C26 + goal - 0x1A]
    d1 = nes_bcd_bin(bytes([0, 0, bd, 0]))
    q1, _ = nes_fdiv(nes_bcd_bin(bytes([et[0], et[1], et[2], 0])), d1)
    r1 = q1 % 10000
    for k in range(10):
        r = recs[k]
        q2, _ = nes_fdiv(nes_bcd_bin(bytes([r[3], r[4], r[5], 0])), 5000)
        r2 = q2 % 10000
        if r1 < r2:
            return rank
        rank += 1
    return 11


def place_check(n: int, seed: int, rom: bytes) -> tuple[int, int, list]:
    rng = random.Random(seed)
    bad, done = [], 0
    for _ in range(n):
        route = rng.choice([1, 2, 3, 4])
        if route < 4:
            city = rng.randint(0, 26)
            goal = 0x0B
        else:
            city = rng.randint(0, 26)
            goal = rng.randint(0x1B, 0x32)     # goal 0x1A: bcd_double 0 -> the listing divides by zero (never ends)
        et_hi = rng.choice([0, 0, 0, 1, 2])
        et = (et_hi and rand_bcd(rng, 1, 9) or 0, rand_bcd(rng, 0, 99), rand_bcd(rng, 0, 59))
        if route < 4 and et[0] == 0 and et[1] < 1:
            et = (1, et[1], et[2])                     # divisor >= 10^4 keeps the model's loop short
        if route < 4 and et[0] == 0:
            et = (rand_bcd(rng, 1, 9), et[1], et[2])
        recs = []
        for k in range(10):
            miles = bytes(rand_bcd(rng, 0, 99) for _ in range(3))
            etr = bytes(rand_bcd(rng, 0, 99) for _ in range(3))
            recs.append(miles + etr)
        if route == 4:
            pass
        ram = bytearray(0x10000)
        ram[0x7519] = route
        ram[0x3C] = city
        ram[0x36] = goal
        ram[0x71], ram[0x72], ram[0x73] = et
        page = (0x7B + route) << 8
        for k in range(10):
            a = page + 19 + 25 * k
            ram[a:a + 6] = recs[k]
        ref = field_place_model(Machine(ram, rom))
        got = place_mirror(route, city, goal, et, [recs[k][0:6] for k in range(10)], rom)
        done += 1
        if ref != got:
            bad.append(f"route {route} city {city} goal {goal:02X} et {et[0]:02X}{et[1]:02X}:{et[2]:02X} model {ref} nes {got}")
    return done, len(bad), bad


def place_directed(n: int, seed: int, rom: bytes) -> tuple[int, int, list, dict]:
    """Directed rows: miles = checkpoint + diff (diff -40..250 miles, sometimes negative: the borrow path), a small ET
    (divisor 100-900) so the average lands in the threshold range.  Covers the ranks 1-11 and the routes 1-4."""
    rng = random.Random(seed)
    tab = rom[TAB_40A6:TAB_40A6 + 256]
    bad, hist, done = [], {}, 0
    for _ in range(n):
        route = rng.choice([1, 2, 3, 4])
        city = rng.randint(0, 26)
        goal = 0x0B if route < 4 else rng.randint(0x1B, 0x32)
        et = (0x00, bcd_of(rng.randint(0, 9)), bcd_of(rng.randint(0, 59)))
        if et[1] == 0 and et[2] == 0:
            et = (0x00, 0x01, et[2])
        recs = []
        if route < 4:
            ptr = (rom[TAB_8D17 + route] << 8) | rom[TAB_8D1A + route]
            c4 = nes_bcd_bin(bytes([0, 0, rom[ptr + city], rom[ptr + city + 25]]))
            for k in range(10):
                diff = rng.randint(-40, 250)
                miles = max(0, c4 + diff)
                m = bytes([bcd_of((miles // 10000) % 100), bcd_of((miles // 100) % 100), bcd_of(miles % 100)])
                recs.append(m + bytes(rng.randint(0, 0) for _ in range(3)))
        else:
            for k in range(10):
                etr = bytes([bcd_of(rng.randint(0, 0)), bcd_of(rng.randint(0, 2)), bcd_of(rng.randint(0, 59))])
                recs.append(bytes(3) + etr)
        ram = bytearray(0x10000)
        ram[0x7519] = route
        ram[0x3C] = city
        ram[0x36] = goal
        ram[0x71], ram[0x72], ram[0x73] = et
        page = (0x7B + route) << 8
        for k in range(10):
            ram[page + 19 + 25 * k: page + 25 + 25 * k] = recs[k]
        ref = field_place_model(Machine(ram, rom))
        got = place_mirror(route, city, goal, et, [r[0:6] for r in recs], rom)
        done += 1
        hist[ref] = hist.get(ref, 0) + 1
        if ref != got:
            bad.append(f"route {route} city {city} goal {goal:02X} et {et[1]:02X}:{et[2]:02X} model {ref} nes {got}")
    return done, len(bad), bad, hist

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
