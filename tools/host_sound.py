#!/usr/bin/env python3
"""Stage 7 host check (no emulator): the NES sound asm of the BUILT ROM in the host 6502 interpreter of
tools/atari_traffic_model.py, against the Python models and the Atari captures.

  1. converter (src/nes/snd.s snd_convert, bank 3): APU writes trapped and decoded = tools/nes_sound_render.py
     convert() for every distinct POKEY state of all captures + the synthetic set, all 256 AUDF values per sound
     class, and random 8-byte fuzz.  The APU registers carry over from call to call; $4003 / $4007 / $400B must be
     written exactly when period bits 8-10 of an audible channel change.
  2. driving sound: AUDF1 / AUDC1 (src/nes/speed.s from _rd_a6d2) and AUDF2 / AUDC2 (snd.s snd_road_rule) =
     tools/atari_sound_model.py road_sound() + engine_sound() on (a) the state of every driving frame of
     tests/data/re_snd_*.json, also compared with the Atari's own registers, and (b) random states through the whole
     _rd_speed.  Speed / gear state is not compared here: tests/host_speed.ps1 does, byte for byte.  That the end-of-frame
     inputs of the road rule equal the ones at $A6D2 is measured in Mesen (tests/nes_sound_margin.mjs).
  3. channel 4: snd_vbi = vbi_ch4() on the captures (also against the Atari's AUDF4 / AUDC4) and random states; the
     engine-blown beep of dash.s; the message writer's queue for all 16 lines.
  4. frame dispatch (_snd_frame_call) for every frame type; init register values.
  5. cycles of snd_convert and of the whole _snd_frame_call (no DMA); --bench prints only this table.

    python -I tools/host_sound.py [--fuzz N] [--seed S] [--rom roms/road_race.nes]      (build first)
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sound_model as am                           # noqa: E402
import nes_sound_render as nsr                           # noqa: E402
from atari_traffic_model import Cpu                      # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'tests' / 'data'
SENT = 0x07F0
SND_BANK = 3
SPEED_VARS = ('02', '12', '15', '1B', '1C', '1F', '20', '25', '2A', '32', '38', '5C', '5F', '62', '63', '69', '77')


def noi(path: Path) -> dict[str, int]:
    out = {}
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) == 3 and p[0] == 'DEF':
            out[p[1]] = int(p[2], 16)
    return out


class NesCpu(Cpu):
    """No Atari hardware hooks; writes to $4000-$4017 are logged."""

    def __init__(self, mem, log):
        super().__init__(mem)
        self.log = log

    def rd(self, a):
        return self.m[a]

    def wr(self, a, v):
        if 0x4000 <= a <= 0x4017:
            self.log.append((a, v & 0xFF))
        self.m[a] = v & 0xFF


class Nes:
    def __init__(self, rom_path: Path):
        rom = rom_path.read_bytes()
        nb = rom[4]
        prg = rom[16:16 + nb * 0x4000]
        fixed = prg[(nb - 1) * 0x4000:nb * 0x4000]
        self.sym = noi(rom_path.with_suffix('.noi'))
        for s in ('_snd_call', 'snd_entry', 'snd_convert', '_snd_pk', '_rd_speed', '_rd_eng', '_ds_ac', '_rd_frz',
                  '_rd_leg_req', 'g_map_pend', 'g_screen', 'g_5C', 'g_77', '_coll_call'):
            if s not in self.sym:
                raise SystemExit(f'{s} missing from the .noi (build first)')
        self.snd = bytearray(0x10000)                    # bank 3 mapped
        self.snd[0x8000:0xC000] = prg[SND_BANK * 0x4000:(SND_BANK + 1) * 0x4000]
        self.snd[0xC000:] = fixed
        self.drv = bytearray(0x10000)                    # bank 0 mapped (speed.s)
        self.drv[0x8000:0xC000] = prg[:0x4000]
        self.drv[0xC000:] = fixed
        self.drv[self.sym['_coll_call']] = 0x60          # collisions: tests/host_collision.ps1
        self.log: list = []

    def cpu_addr(self, name):
        return self.sym[name] & 0xFFFF

    def start(self, mem, entry, a=0):
        cpu = NesCpu(mem, self.log)
        cpu.sp = 0xFD
        cpu.a = a
        cpu.push((SENT - 1) >> 8)
        cpu.push((SENT - 1) & 0xFF)
        return cpu, self.cpu_addr(entry)

    def call(self, mem, entry, a=0):
        cpu, pc = self.start(mem, entry, a)
        cpu.run(pc, {SENT}, limit=20000)
        return cpu.cycles


# --------------------------------------------------------------------------- 1. converter
class Apu:
    """Register state as the 2A03 keeps it."""

    def __init__(self):
        self.r = [0] * 0x18

    def apply(self, log):
        for a, v in log:
            self.r[a - 0x4000] = v

    def decode(self):
        r = self.r
        out = {}
        for name, base in (('p1', 0), ('p2', 4)):
            c = r[base]
            if c & 0x30 != 0x30:
                raise AssertionError(f'{name}: control ${c:02X} without length halt + constant volume')
            out[name] = (r[base + 2] | (r[base + 3] & 7) << 8, c & 15, c >> 6) if c & 15 else None
        if r[8] not in (0x80, 0xFF):
            raise AssertionError(f'$4008 = ${r[8]:02X}')
        out['tri'] = (r[10] | (r[11] & 7) << 8) if r[8] == 0xFF else None
        c = r[12]
        if c & 0x30 != 0x30:
            raise AssertionError(f'noise control ${c:02X}')
        out['noise'] = (r[14] & 15, c & 15, bool(r[14] & 0x80)) if c & 15 else None
        return out


def want(v, stale_p1=0):
    return nsr.convert(tuple(v), stale_p1=stale_p1)


def captured_states():
    seqs = []
    for name in ('atari_pokey_drive', 'atari_pokey_tunes', 're_blown_beep', 're_pump_beeps'):
        seqs.append((name, nsr.load(name)[0]))
    for p in sorted(DATA.glob('re_snd_*.json')):
        d = json.loads(p.read_text(encoding='utf-8'))
        if 'zp' not in d:
            continue
        seqs.append((p.stem, [tuple(bytes.fromhex(f['pk'])[:8]) for f in d['frames'] if 'pk' in f]))
    seqs.append(('synthetic', nsr.scenarios()['synth_brake_offroad_skid_snow_lasthour']))
    return seqs


def class_sweep():
    """Every AUDF value in every sound class, plus the priority combinations."""
    v_ = nsr.v_
    for f in range(256):
        yield v_(f, 0x2F)                                # engine
        yield v_(f, 0xC8)                                # buzz on ch1
        yield v_(f, 0x8F)                                # noise ch1
        yield v_(f, 0x05)                                # skid fade
        yield v_(f2=f, c2=0xC6)                          # road
        yield v_(f2=f, c2=0x04)                          # snow
        yield v_(f2=f, c2=0xAF)                          # last-hour beep
        yield v_(f4=f, c4=0xAF)                          # click
        yield v_(f4=f, c4=0xA8, f2=0x30, c2=0xC6)        # siren over road
        yield v_(f4=f, c4=0x8E)                          # noise ramp
        yield v_(0x20, 0x2F, f, 0xAF, 0, 0, 0x27, 0xA8)  # last-hour beep displaced to the triangle
        yield v_(f, 0xA9, f, 0xAB, f, 0xAD, f, 0xAD)     # WELCOME
        yield v_(f, 0xAF, f, 0, f, 0, f, 0)              # SORRY
        yield v_(f, 0xAF, f, 0, f, 0, 0x10, 0x8E)        # SORRY with a noise-ramp beep (D2)
        yield v_(f, 0x27, f, 0xFF, 0, 0, f, 0x80)        # the volume-only quirk (D1)


def audc_sweep(seed):
    """Every AUDC byte on every channel, and every combination of the classes on channels 1-4 (random pitches)."""
    v_ = nsr.v_
    rng = random.Random(seed)
    for c in range(256):
        for f in (0, 1, 2, 0x30, 0xAF):
            yield v_(f, c)
            yield v_(f2=f, c2=c)
            yield v_(f4=f, c4=c)
            yield v_(f4=f, c4=c, f2=0x30, c2=0xC6)
            yield v_(f4=f, c4=c, f2=0xAF, c2=0xAF)
            yield v_(f, 0xA9, f3=f, c3=c, f4=f, c4=0)
            yield v_(f, 0xAF, f4=f, c4=c)
    kinds = (0x00, 0xA8, 0xAF, 0xEF, 0x27, 0x2F, 0xC6, 0x8F, 0x04, 0xFF)
    for c1 in kinds:
        for c2 in kinds:
            for c3 in (0x00, 0xAD, 0x8F):
                for c4 in kinds:
                    f = [rng.choice([0, 1, 2, 3, 0x30, 0xAF, rng.randrange(256)]) for _ in range(4)]
                    yield (f[0], c1, f[1], c2, f[2], c3, f[3], c4)


def rand_state(rng):
    def audc():
        if rng.random() < 0.4:
            return rng.choice([0x00, 0x20, 0x27, 0x2F, 0x80, 0x87, 0x8F, 0xA0, 0xA8, 0xA9, 0xAB, 0xAD, 0xAF, 0xC0, 0xC3,
                               0xC6, 0xC8, 0xFF, 0x04, 0x05])
        return rng.randrange(256)

    def audf():
        return rng.choice([0, 1, 2, 0x30, 0x0A, 0x0B, 0x52, 0xFF]) if rng.random() < 0.3 else rng.randrange(256)

    return tuple(audc() if i & 1 else audf() for i in range(8))


def check_converter(nes, fuzz, seed):
    mem = nes.snd
    pk = nes.sym['_snd_pk']
    apu = Apu()
    nes.log.clear()
    nes.call(mem, '_snd_call', 0)                        # init: the registers the converter relies on
    init = dict(nes.log)
    exp_init = {0x4015: 0x0F, 0x4017: 0x40, 0x4001: 0x08, 0x4005: 0x08, 0x4000: 0x30, 0x4004: 0x30, 0x400C: 0x30,
                0x4008: 0x80, 0x4010: 0, 0x4002: 0, 0x4006: 0, 0x400A: 0, 0x400E: 0, 0x4003: 0x08, 0x4007: 0x08,
                0x400B: 0x08, 0x400F: 0x08}
    bad_init = {f'${k:04X}': (init.get(k), v) for k, v in exp_init.items() if init.get(k) != v}
    order_ok = nes.log[0] == (0x4015, 0x0F)
    apu.apply(nes.log)
    n = Counter()
    bad = []
    max_cyc = [0]

    def one(tag, v):
        for i, b in enumerate(v):
            mem[pk + i] = b
        before = list(apu.r)
        nes.log.clear()
        max_cyc[0] = max(max_cyc[0], nes.call(mem, 'snd_convert'))
        apu.apply(nes.log)
        got, exp = apu.decode(), want(v, before[2] | (before[3] & 7) << 8)
        n[tag] += 1
        if got != exp:
            bad.append((tag, [f'{b:02X}' for b in v], got, exp))
        written = Counter(a for a, _ in nes.log)
        for ch, hi, audible in (('p1', 3, got['p1']), ('p2', 7, got['p2']), ('tri', 11, got['tri'] is not None)):
            changed = bool(audible) and (apu.r[hi] & 7) != (before[hi] & 7)
            if written[0x4000 + hi] != int(changed):
                bad.append((tag, [f'{b:02X}' for b in v], f'${0x4000 + hi:04X} written {written[0x4000 + hi]}x, '
                            f'high bits changed {changed}', None))

    distinct = set()
    for name, seq in captured_states():
        for v in seq:                                    # in capture order (real high-byte changes)
            distinct.add(tuple(v))
            one('capture', v)
    for v in class_sweep():
        one('sweep', v)
    for v in audc_sweep(seed):
        one('sweep', v)
    rng = random.Random(seed)
    for _ in range(fuzz):
        one('fuzz', rand_state(rng))
    ok = not bad and not bad_init and order_ok
    print(f"converter: {n['capture']} capture frames ({len(distinct)} distinct), {n['sweep']} class-sweep states, "
          f"{n['fuzz']} random: {len(bad)} mismatches; init {'ok' if not bad_init and order_ok else bad_init}; "
          f"max snd_convert {max_cyc[0]} cycles")
    for b in bad[:120]:
        print('   ', b)
    return ok


# --------------------------------------------------------------------------- 2. driving sound (channels 1 and 2)
def load_speed(nes, mem, s, porta, fire):
    for k in SPEED_VARS:
        mem[nes.sym[f'g_{k}']] = s[int(k, 16)]
    mem[0xCA] = s[0xCA]
    mem[nes.sym['_rd_porta']] = 0xF0 | porta
    mem[nes.sym['_rd_pad']] = 0x80 if fire else 0


def snapshot(nes, mem):
    s = {int(k, 16): mem[nes.sym[f'g_{k}']] for k in SPEED_VARS}
    s[0xCA] = mem[0xCA]
    s[0x78] = s[0x02] & 1
    return s


def drive_expect(s, porta, fire, old):
    """-> AUDF1 AUDC1 AUDF2 AUDC2 of road_sound() + engine_sound() with the leftover X = 0 (RE doc D1)."""
    s = dict(s)
    r = dict.fromkeys(am.REGS, 0)
    r['F1'], r['C1'], r['F2'], r['C2'] = old
    am.road_sound(s, 0, r)
    am.engine_sound(s, porta, fire, r)
    return r['F1'], r['C1'], r['F2'], r['C2']


def tags(s, porta, fire):
    """Which sounds this frame exercises."""
    out = []
    if s[0x69]:
        out.append('skid hit' if s[0x69] < 0x80 else 'skid fade' if s[0x69] & 15 >= 9 else 'skid buzz')
    else:
        e = drive_expect(s, porta, fire, (0, 0, 0, 0))
        out.append({0x20: 'engine', 0xC0: 'brake', 0x80: 'off road / push noise'}[e[1] & 0xE0])
    if s[0x38] == 0 and s[0x02] & 0x1C == 0:
        out.append('last-hour beep')
    elif s[0x32] and (s[0x5F] == 0 or s[0x1B] & 0x80):
        out.append('hazard stopped (quirk)')
    elif s[0x77] & 0x40 and not s[0x1B] & 0x80 and s[0x5F]:
        out.append('snow road')
    else:
        out.append('road 6' if s[0x62] else 'road 3' if s[0x63] else 'road 0')
    if s[0x77] & 0x40:
        out.append('snow (halved)')
    return out


def road_rule(nes, s):
    """snd.s snd_road_rule on the state at $A603 (the frame counter one short, as at the end of the previous frame)."""
    mem = nes.snd
    for k in ('32', '38', '5C', '5F', '1B', '62', '63', '77'):
        mem[nes.sym[f'g_{k}']] = s[int(k, 16)]
    mem[nes.sym['g_02']] = (s[0x02] - 1) & 0xFF
    nes.call(mem, 'snd_road_rule')
    return mem[nes.sym['snd_f2n']], mem[nes.sym['snd_c2n']]


def check_drive_captures(nes):
    mem = nes.drv
    pk = nes.sym['_snd_pk']
    n, bad, live_bad, quirk_x = Counter(), [], [], Counter()
    frames = 0
    for p in sorted(DATA.glob('re_snd_*.json')):
        if 'zp' not in json.loads(p.read_text(encoding='utf-8')):
            continue
        d = am.load(p)
        prev = None
        for i, f in enumerate(d['frames']):
            if 'main' in f and prev is not None:
                s = am.state(d, f['main'])
                if not s[0x5D]:
                    porta, fire = am.PORTA[f['in'][0]], bool(f['in'][1])
                    old = tuple(prev[:4])
                    load_speed(nes, mem, s, porta, fire)
                    mem[pk:pk + 4] = bytes(old)
                    nes.call(mem, '_rd_a6d2')
                    got = tuple(mem[pk:pk + 2]) + road_rule(nes, s)
                    exp = drive_expect(s, porta, fire, old)
                    t = tags(s, porta, fire)
                    n.update(t)
                    frames += 1
                    if got != exp:
                        bad.append((p.stem, i, t, 'asm', bytes(got).hex(), 'model', bytes(exp).hex()))
                    if 'hazard stopped (quirk)' in t:
                        quirk_x[f['x']] += 1
                    if 'pk_vbi' in f:
                        atari = tuple(bytes.fromhex(f['pk_vbi'])[:4])
                        if got != atari:
                            live_bad.append((p.stem, i, t, 'asm', bytes(got).hex(), 'atari', bytes(atari).hex()))
            if 'pk' in f:
                prev = bytes.fromhex(f['pk'])
    print(f"channels 1+2, capture states: {frames} driving frames: {len(bad)} mismatches against the model, "
          f"{len(live_bad)} against the Atari's AUDF1/AUDC1/AUDF2/AUDC2")
    print(f"    frames per sound: {dict(sorted(n.items()))}; leftover X on the quirk frames: {dict(quirk_x)}")
    for b in (bad + live_bad)[:10]:
        print('   ', b)
    return not bad and not live_bad and frames > 15000


def rand_speed(rng):
    pick = lambda *o: rng.choice(o)()
    sp = pick(lambda: rng.randrange(0x80), lambda: rng.choice([0, 1, 2, 3]), lambda: rng.randrange(0x09, 0x16),
              lambda: rng.randrange(0x1B, 0x22), lambda: rng.randrange(0x3C, 0x43), lambda: rng.randrange(0x74, 0x80))
    s = {0x5F: sp, 0x1F: rng.randrange(4), 0x02: rng.randrange(256),
         0x12: pick(lambda: 0, lambda: 0, lambda: 1, lambda: rng.randrange(0x2B)),
         0x2A: pick(lambda: rng.randrange(256), lambda: rng.randrange(0x30)),
         0x1B: pick(lambda: 0, lambda: 0, lambda: 0x40, lambda: 0x80, lambda: 0xC0, lambda: rng.randrange(256)),
         0x1C: rng.choice([0, 0x80]), 0x15: 0 if rng.random() < 0.9 else rng.randrange(0x80, 0x100),
         0x20: 0 if rng.random() < 0.9 else rng.choice([0x40, 0xFF]), 0x25: rng.choice([0, 0, 0xFF]),
         0x5C: 0xFF if rng.random() < 0.85 else 0, 0x69: 0 if rng.random() < 0.85 else rng.randrange(1, 256),
         0x77: rng.choice([0, 0x20, 0x40, 0x48, 0xBF]), 0xCA: 0,
         0x32: rng.choice([0, 0, 0, 1, 4]), 0x38: rng.choice([0, 0, 1, 8]), 0x62: rng.choice([0, 0, 1, 0x80]),
         0x63: rng.choice([0, 0, 1, 0x80])}
    porta = rng.choice(list(am.PORTA.values())) if rng.random() < 0.5 else rng.randrange(16)
    fire = rng.random() < 0.55
    s[0xCA] = (porta << 4) & 0xFF
    if s[0x25]:
        s[0xCA] &= 0xDF
    return s, porta, fire


def check_drive_fuzz(nes, count, seed):
    mem = nes.drv
    pk = nes.sym['_snd_pk']
    rng = random.Random(seed)
    n, bad = Counter(), []
    stop = nes.cpu_addr('_rd_a6d2')
    max_cyc = 0
    for i in range(count):
        s, porta, fire = rand_speed(rng)
        load_speed(nes, mem, s, porta, fire)
        # whole _rd_speed: off road from the car position, dead check and skid tick as in the ROM
        mem[nes.sym['g_3F']] = 0x80
        mem[nes.sym['g_26']] = 0x80 if not s[0x25] else 0x20
        mem[nes.sym['g_19']] = 0
        mem[nes.sym['g_23']] = 20
        mem[nes.sym['g_5D']] = 0
        old = tuple(rng.randrange(256) for _ in range(4))
        mem[pk:pk + 4] = bytes(old)
        cpu, pc = nes.start(mem, '_rd_speed')
        cpu.run(pc, {stop}, limit=20000)
        at = snapshot(nes, mem)
        cpu.run(stop, {SENT}, limit=20000)
        max_cyc = max(max_cyc, cpu.cycles)
        got = tuple(mem[pk:pk + 2]) + road_rule(nes, at)
        exp = drive_expect(at, porta, fire, old)
        t = tags(at, porta, fire)
        n.update(t)
        if got != exp:
            bad.append((i, t, 'asm', bytes(got).hex(), 'model', bytes(exp).hex(), {f'{k:02X}': v for k, v in at.items()}, porta, fire))
    print(f"channels 1+2, random states through _rd_speed: {count} frames: {len(bad)} mismatches; max _rd_speed {max_cyc} "
          f"cycles (collisions stubbed)")
    print(f"    frames per sound: {dict(sorted(n.items()))}")
    for b in bad[:6]:
        print('   ', b)
    return not bad


# --------------------------------------------------------------------------- 3. channel 4 (VBI), setters, messages
def run_vbi(nes, v, f4c4, map_pend=0):
    mem, sym = nes.snd, nes.sym
    for k in ('02', '5C', '5D', '17'):
        mem[sym[f'g_{k}']] = v[int(k, 16)]
    mem[sym['g_BDB6']] = v[0xBDB6]
    mem[sym['_pump_beep']] = v[0x03]
    mem[sym['g_map_pend']] = map_pend
    pk = sym['_snd_pk']
    mem[pk + 6], mem[pk + 7] = f4c4
    nes.call(mem, 'snd_vbi')
    return (mem[pk + 6], mem[pk + 7]), mem[sym['_pump_beep']]


def vbi_model(v, f4c4):
    v = dict(v)
    r = dict.fromkeys(am.REGS, 0)
    r['F4'], r['C4'] = f4c4
    am.vbi_ch4(v, r)
    return (r['F4'], r['C4']), v[0x03]


def vbi_tag(v):
    if v[0x5C] & 0x80 and v[0x17] & 0x80:
        return 'siren caught' if v[0xBDB6] == 0xB8 else 'siren chase'
    if v[0x03] & 0x7F:
        return 'noise ramp' if (v[0x03] - 1) & 0x80 else 'tone beep'
    return 'idle'


def check_vbi(nes, count, seed):
    n, bad, live_bad, live = Counter(), [], [], 0
    for p in sorted(DATA.glob('re_snd_*.json')):
        if 'zp' not in json.loads(p.read_text(encoding='utf-8')):
            continue
        d = am.load(p)
        for i, f in enumerate(d['frames']):
            if 'vbi' not in f or 'pk_vbi' not in f:
                continue
            v = am.state(d, f['vbi'])
            before = tuple(bytes.fromhex(f['pk_vbi'])[6:8])
            got = run_vbi(nes, v, before)
            exp = vbi_model(v, before)
            tag = vbi_tag(v)
            n[tag] += 1
            if got != exp:
                bad.append((p.stem, i, tag, got, exp))
            end = am.state(d, f['end'])
            if not (end[0x04] >= 2 or end[0x4B] & 0x80):              # pause / idle blanking: no NES counterpart
                live += 1
                if got[0] != tuple(bytes.fromhex(f['pk'])[6:8]):
                    live_bad.append((p.stem, i, tag, got[0], tuple(bytes.fromhex(f['pk'])[6:8])))
    print(f"channel 4, capture states: {sum(n.values())} frames {dict(n)}: {len(bad)} mismatches against vbi_ch4() "
          f"(registers and $03), {len(live_bad)} against the Atari's AUDF4/AUDC4 on {live} frames")
    for b in (bad + live_bad)[:8]:
        print('   ', b)
    rng = random.Random(seed)
    fbad, fn = [], Counter()
    for _ in range(count):
        v = {0x02: rng.randrange(256), 0x5C: rng.choice([0xFF, 0xFF, 0]), 0x5D: rng.choice([0, 0, 0, 1, 0x5F]),
             0x17: rng.choice([0, 0, 1, 0x40, 0x80, 0xC0, 0xC1]), 0xBDB6: rng.choice([0xB8, 0xC2]),
             0x03: rng.choice([0, 1, 2, 0x7F, 0x80, 0x81, 0x8F, 0xFF, rng.randrange(256)])}
        before = (rng.randrange(256), rng.randrange(256))
        pend = int(rng.random() < 0.15)
        got = run_vbi(nes, v, before, pend)
        exp = vbi_model(dict(v, **{}) if not pend else {**v, 0x17: 0}, before)
        fn[vbi_tag({**v, 0x17: 0} if pend else v)] += 1
        if got != exp:
            fbad.append((v, before, pend, got, exp))
    print(f"channel 4, random states: {count} ({dict(fn)}; a pending map hides the siren): {len(fbad)} mismatches")
    for b in fbad[:6]:
        print('   ', b)
    return not bad and not live_bad and not fbad and live > 15000


def check_setters(nes):
    """dash.s $A8F2: the engine-blown beep, once, when the over-rev counter reaches $80."""
    mem, sym = nes.drv, nes.sym
    bad = []
    for over, want_over, want_beep in ((0x7E, 0x7F, 0), (0x7F, 0x80, 0x8F), (0x80, 0x80, 0), (0xC0, 0xC0, 0)):
        mem[sym['g_19']], mem[sym['_ds_ac']], mem[sym['_rd_pad']], mem[sym['g_1F']] = over, 0x16, 0x80, 0
        mem[sym['g_5C']], mem[sym['_pump_beep']] = 0xFF, 0
        nes.call(mem, '_ds_every')
        got = (mem[sym['g_19']], mem[sym['_pump_beep']])
        if got != (want_over, want_beep):
            bad.append((over, got, (want_over, want_beep)))
    print(f'engine blown: $19 $7E..$C0 through _ds_every, $03 = $8F only on the step to $80: {len(bad)} mismatches {bad}')
    return not bad


def check_messages(nes):
    """Every line through the build writer: the 48 queue entries = the message tiles of the line on both planes."""
    mem, sym = nes.snd, nes.sym
    msg = ROOT / 'assets' / 'nes' / 'dashboard' / 'msg'
    chr_, nt = (msg / 'msg.chr').read_bytes(), (msg / 'msg_nt.bin').read_bytes()
    q, qlim, vram = sym['_ds_q'], sym['DSC_QLIM'], sym['DSC_MSG_VRAM']
    bad, cyc, per_build = [], 0, set()
    for line in range(16):
        for start in (0, 100, qlim - 20, qlim - 10):                  # queue already used by the dashboard units
            mem[sym['_ds_msg_want']], mem[sym['_ds_msg_cur']], mem[sym['_ds_msg_next']] = line, 0xFF, 48
            got, builds = {}, 0
            qw = start
            while builds < 60 and (builds == 0 or mem[sym['_ds_msg_next']] < 48):
                mem[sym['ds_qw']] = qw
                c = nes.call(mem, '_snd_msg_call')
                end = mem[sym['ds_qw']]
                for x in range(qw, end, 10):
                    got[mem[q + x] << 8 | mem[q + x + 1]] = bytes(mem[q + x + 2:q + x + 10])
                per_build.add((end - qw) // 10)
                if end > qlim:
                    bad.append((line, start, 'queue overrun', end))
                cyc = max(cyc, c)
                builds += 1
                qw = 0 if start == qlim - 10 else start             # a full queue is empty again on the next build
            want = {vram + 8 * st: chr_[16 * nt[24 * line + st // 2]:16 * nt[24 * line + st // 2] + 8] for st in range(48)}
            if got != want:
                bad.append((line, start, len(got)))
    print(f'message writer: 16 lines x 4 queue fill levels: {len(bad)} mismatches {bad[:4]}; stripes per build '
          f'{sorted(per_build)}; max _snd_msg_call {cyc} cycles')
    return not bad


# --------------------------------------------------------------------------- 3. dispatch, 4. cycles
def check_frame(nes, count, seed):
    """_snd_frame_call: which frame type writes what, the held channel 2 and the VBI part, against the models."""
    mem, sym = nes.snd, nes.sym
    pk = sym['_snd_pk']
    rng = random.Random(seed)
    bad, n = [], Counter()
    nes.call(mem, '_snd_call', 0)
    held = (0x30, 0)                                     # init
    for i in range(count):
        upload, leg = rng.random() < 0.05, rng.random() < 0.03
        pend, screen = rng.random() < 0.3, int(rng.random() < 0.15)
        frz = 1 if pend or rng.random() < 0.1 else 0
        before = tuple(rand_state(rng))
        mem[pk:pk + 8] = bytes(before)
        g5c = rng.choice([0xFF, 0xFF, 0])
        # a tune frame: g_5D is the tune's step and indexes the tables (WELCOME 96 steps, SORRY only 34)
        g5d = ((rng.randrange(1, 0x22) if not g5c & 0x80 else rng.choice([1, 0x30, 0x5F]))
               if frz and not pend else 0)
        g = {0x02: rng.randrange(256), 0x5C: g5c, 0x5D: g5d,
             0x17: rng.choice([0, 0, 0x80, 0xC1]), 0xBDB6: rng.choice([0xB8, 0xC2]), 0x03: rng.choice([0, 0, 2, 0x8F, 0x80]),
             0x38: rng.choice([0, 1]), 0x32: rng.choice([0, 0, 1]), 0x5F: rng.choice([0, 20]), 0x1B: rng.choice([0, 0x80]),
             0x62: rng.choice([0, 1]), 0x63: rng.choice([0, 1]), 0x77: rng.choice([0, 0x40])}
        for k, v in g.items():
            name = {0xBDB6: 'g_BDB6', 0x03: '_pump_beep'}.get(k, f'g_{k:02X}')
            mem[sym[name]] = v
        mem[sym['_map_req']], mem[sym['_rd_leg_req']] = int(upload), int(leg)
        mem[sym['g_map_pend']], mem[sym['g_screen']], mem[sym['_rd_frz']] = int(pend), screen, frz
        nes.call(mem, '_snd_frame_call')
        got = (tuple(mem[pk:pk + 8]), mem[sym['_pump_beep']], mem[sym['snd_c2n']])
        exp = list(before)
        r = dict(zip(am.REGS, before))
        beep, nheld = g[0x03], 0
        if upload or leg:
            kind = 'upload / leg start'
            exp[1] = exp[3] = exp[5] = exp[7] = 0
        else:
            if pend:
                exp[3] = exp[5] = 0
                if screen:
                    kind = 'standings'
                    exp[1] = 0
                else:
                    kind = 'map'
                    am.main_map({0x4B: 0, 0x04: 0, 0x5C: g[0x5C]}, r)
                    exp[0], exp[1] = r['F1'], r['C1']
            elif frz:
                kind = 'tune frame (step d)'
                # snd_tune (step g_5D) writes all four channels; WELCOME (g_5C bit 7) has four voices,
                # SORRY only channel 1 (C2-C4 zero)
                welcome = g[0x5C] & 0x80
                step = g[0x5D]
                exp[0] = (am.T_CH1 if welcome else am.T_SORRY)[step]
                exp[1] = 0xA9 if welcome else 0xAF
                exp[2], exp[3] = am.T_CH2[step], 0xAB & g[0x5C]
                exp[4], exp[5] = am.T_CH3[step], 0xAD & g[0x5C]
                exp[6], exp[7] = am.T_CH4[step], 0xAD & g[0x5C]
            else:
                kind = 'driving'
                exp[2], exp[3] = held
                exp[5] = 0
            # the VBI part: a pending map or a tune frame masks the siren ($17); the tune keeps AUDC4
            v = {**g, 0x17: 0} if (pend or frz) else dict(g)
            (exp[6], exp[7]), beep = vbi_model(v, (exp[6], exp[7]))
            if kind == 'driving':
                rr = dict.fromkeys(am.REGS, 0)
                am.road_sound({**g, 0x02: (g[0x02] + 1) & 0xFF}, 0, rr)
                held, nheld = (rr['F2'], rr['C2']), rr['C2']
        if kind != 'driving':
            held = (held[0], 0)
        n[kind] += 1
        if got != (tuple(exp), beep, nheld):
            bad.append((i, kind, bytes(got[0]).hex(), bytes(exp).hex(), got[1:], (beep, nheld)))
    print(f'frame dispatch: {count} calls ({dict(n)}): {len(bad)} mismatches')
    for b in bad[:6]:
        print('   ', b)
    return not bad


# --------------------------------------------------------------------------- 4. cycles
def driving_states():
    """Every combination of the registers channels 1, 2 and 4 can hold on a driving frame (finished sound)."""
    c1 = [(0x2A, 0x2F), (0x13, 0x2F), (0x52, 0x27), (0x0A, 0xC8), (0x0B, 0xC8), (0x2E, 0x8F), (0x06, 0x09), (0x1A, 0x2F),
          (0x0A, 0xC5), (0x52, 0x20)]
    c2 = [(0x30, 0x00), (0x30, 0xC0), (0x30, 0xC3), (0x30, 0xC6), (0x05, 0x04), (0xAF, 0xAF)]
    c4 = [(0, 0), (0x20, 0xA8), (0x3F, 0xA8), (0x40, 0xAF), (0x10, 0x8E), (0x10, 0x8F)]
    return [a + b + (0, 0) + d for a in c1 for b in c2 for d in c4]


PRIME = (0x52, 0x2F, 0xFF, 0xAF, 0, 0, 0x03, 0xA8)       # leaves other period high bytes on every pitched channel


def bench(nes):
    """Cycles of snd_convert (conversion + APU writes, rts included) and of the whole per-frame call from the caller's
    side (bank switch included).  Same states and same priming for every ROM."""
    mem, sym = nes.snd, nes.sym
    pk = sym['_snd_pk']
    nes.call(mem, '_snd_call', 0)

    new_frame = 'snd_road_rule' in sym

    def frame_call(v):
        if new_frame:                                     # ROMs with the held channel 2: feed it and the VBI part
            c4 = v[7]
            mem[sym['snd_f2n']], mem[sym['snd_c2n']] = v[2], v[3]
            mem[sym['g_17']], mem[sym['g_5C']] = (0x80 if c4 == 0xA8 else 0), 0xFF
            mem[sym['g_BDB6']], mem[sym['g_5D']], mem[sym['g_02']] = 0xB8, 0, 0x9C
            mem[sym['_pump_beep']] = {0xAF: 2, 0x8E: 0x8F, 0x8F: 0x90}.get(c4, 0)
            for k, x in (('38', 1), ('32', 1), ('5F', 5), ('1B', 0), ('62', 0), ('63', 1), ('77', 0x40)):
                mem[sym[f'g_{k}']] = x                    # the longest path of the road rule
        if '_snd_frame_call' in sym:
            return nes.call(mem, '_snd_frame_call')
        return nes.call(mem, '_snd_call', 2)

    for a in ('g_map_pend', '_rd_leg_req', '_rd_frz') + (('_map_req', 'g_screen') if new_frame else ()):
        mem[sym[a]] = 0

    def run(states):
        conv = whole = total = 0
        for v in states:
            for entry in ('conv', 'whole'):
                mem[pk:pk + 8] = bytes(PRIME)
                nes.call(mem, 'snd_convert')
                mem[pk:pk + 8] = bytes(v)
                if entry == 'conv':
                    conv = max(conv, nes.call(mem, 'snd_convert'))
                else:
                    c = frame_call(v)
                    whole = max(whole, c)
                    total += c
        nes.log.clear()
        return conv, whole, total // len(states)

    sets = (('engine only (step a driving)', [nsr.v_(f, 0x2F) for f in range(0x0B, 0x53)]),
            ('engine + road', [nsr.v_(f, 0x2F, 0x30, 0xC6) for f in range(0x0B, 0x53)]),
            ('every driving combination', driving_states()),
            ('every captured state', sorted({tuple(v) for _, q in captured_states() for v in q})),
            ('every state (tunes, sweep)', list(class_sweep())))
    print(f"{'states':32s} {'convert max':>11s} {'frame call max':>14s} {'mean':>6s}")
    for name, states in sets:
        conv, whole, mean = run(states)
        print(f'{name:32s} {conv:11d} {whole:14d} {mean:6d}')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', default=str(ROOT / 'roms' / 'road_race.nes'))
    ap.add_argument('--fuzz', type=int, default=20000)
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--bench', action='store_true', help='cycle table only (also runs on older sound ROMs)')
    a = ap.parse_args()
    nes = Nes(Path(a.rom))
    if a.bench:
        bench(nes)
        return 0
    ok = check_converter(nes, a.fuzz, a.seed)
    ok = check_drive_captures(nes) and ok
    ok = check_drive_fuzz(nes, a.fuzz, a.seed) and ok
    ok = check_vbi(nes, a.fuzz, a.seed) and ok
    ok = check_setters(nes) and ok
    ok = check_messages(nes) and ok
    ok = check_frame(nes, a.fuzz, a.seed) and ok
    bench(nes)
    print('RESULT:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
