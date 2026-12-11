#!/usr/bin/env python3
"""Stage 7 sound: render POKEY captures and the proposed 2A03 mapping to WAV, and measure the mapping candidates.

    python -I tools/nes_sound_render.py render     WAV pairs -> build/sound_samples/
    python -I tools/nes_sound_render.py metrics    engine / traffic / brake candidate numbers -> stdout + metrics.json
    python -I tools/nes_sound_render.py stats      overlap / conflict counts from the captures
    python -I tools/nes_sound_render.py vectors    converter reference vectors (virtual POKEY -> APU) -> convert_vectors.json

`convert()` is the REFERENCE MODEL of the NES converter (docs/STAGE7_SOUND_DESIGN.md section 3): the asm must give
the same APU state for the same 8 virtual POKEY bytes.

POKEY model (AUDCTL = 0): channel underflow every 28 x (AUDF + 1) machine cycles; the polys advance every machine
cycle (tables as in atari800 pokeysnd.c); AUDC bit7 = 0 gates the underflow with poly5, bit5 = toggle, else bit6 =
sample poly4, else sample poly17.  The poly17 sequence is a stand-in maximal LFSR (noise only).  Linear mix.
2A03 model: pulse / triangle / noise sequencers and the non-linear mixer; no console filters except a DC blocker.
"""
import argparse
import json
import math
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'tests' / 'data'
OUT = ROOT / 'build' / 'sound_samples'
CPU = 1789772.5
RATE = 44100
A_FRAME = 29868          # Atari NTSC frame in machine cycles
N_FRAME = 29780.5        # NES NTSC frame

P4 = [1, 1, 1, 1, 0, 0, 0, 1, 0, 0, 1, 1, 0, 1, 0]
P5 = [1, 1, 1, 1, 0, 1, 1, 0, 1, 0, 0, 1, 1, 0, 0, 0, 0, 0, 1, 1, 1, 0, 0, 1, 0, 0, 0, 1, 0, 1, 0]


def _poly17():
    r, out = 0x1FFFF, bytearray(131071)
    for i in range(131071):
        out[i] = r & 1
        r = (r >> 1) | (((r ^ (r >> 5)) & 1) << 16)
    return out


P17 = _poly17()
NOISE_P = [4, 8, 16, 32, 64, 96, 128, 160, 202, 254, 380, 508, 762, 1016, 2034, 4068]
DUTY = [[0, 1, 0, 0, 0, 0, 0, 0], [0, 1, 1, 0, 0, 0, 0, 0], [0, 1, 1, 1, 1, 0, 0, 0], [1, 0, 0, 1, 1, 1, 1, 1]]
TRI = list(range(15, -1, -1)) + list(range(16))


# ------------------------------------------------------------------ captures
def _h(s):
    return int(s[1:], 16)


def regs(rec):
    return tuple(_h(rec[k]) for k in ('AUDF1', 'AUDC1', 'AUDF2', 'AUDC2', 'AUDF3', 'AUDC3', 'AUDF4', 'AUDC4'))


def load(name):
    """-> (list of 8-byte tuples, list of marks)"""
    d = json.loads((DATA / f'{name}.json').read_text())
    if isinstance(d, list):
        return [regs(r) for r in d], [r['mark'] for r in d]
    return [regs(r['pokey']) for r in d['frames']], [r.get('in', '') for r in d['frames']]


# ------------------------------------------------------------------ synthesis helpers
def integrate(times, levels, total):
    """piecewise-constant signal (levels[i] from times[i]) -> area-sampled at RATE"""
    t = np.asarray(times + [total], float)
    v = np.asarray(levels, float)
    area = np.concatenate(([0.0], np.cumsum(v * np.diff(t))))
    step = CPU / RATE
    edges = np.arange(0, int(total / step) + 1) * step
    return np.diff(np.interp(edges, t, area)) / step


def dc_block(x, fc=20.0):
    a = math.exp(-2 * math.pi * fc / RATE)
    y = np.empty_like(x)
    prev_x = x[0] if len(x) else 0.0
    prev_y = 0.0
    for i, s in enumerate(x.tolist()):
        prev_y = a * (prev_y + s - prev_x)
        prev_x = s
        y[i] = prev_y
    return y


def pokey_render(frames, channels=(0, 1, 2, 3)):
    total = len(frames) * A_FRAME
    mix = None
    for c in channels:
        times, levels = [0.0], [0.0]
        t_next, out, last, f = 28, 0, 0.0, 0
        for n, fr in enumerate(frames):
            audf, audc = fr[2 * c], fr[2 * c + 1]
            vol = audc & 15
            start, end = n * A_FRAME, (n + 1) * A_FRAME
            lv = out * vol
            if lv != last:
                times.append(start)
                levels.append(lv)
                last = lv
            while t_next < end:
                t = t_next
                if (audc & 0x80) or P5[t % 31]:
                    if audc & 0x20:
                        out ^= 1
                    elif audc & 0x40:
                        out = P4[t % 15]
                    else:
                        out = P17[t % 131071]
                    # pure tones above ~16 kHz are inaudible: hold them at the mean
                    lv = out * vol if not (audc & 0xA0 == 0xA0 and audf < 2) else 0
                    if lv != last:
                        times.append(t)
                        levels.append(lv)
                        last = lv
                t_next = t + 28 * (audf + 1)
        s = integrate(times, levels, total)
        mix = s if mix is None else mix + s
    return mix / 60.0


# ------------------------------------------------------------------ converter (REFERENCE MODEL)
class Mapping:
    def __init__(self, **kw):
        self.engine_mode = 'pulse'      # 'pulse' | 'pulse+tri' | 'tri' | 'noise_long' | 'noise_short'
        self.engine_k = 5               # pulse pitch = k x f0, f0 = 63920 / (62 (F + 1))
        self.engine_duty = 0            # 0 = 12.5 %, 1 = 25 %, 2 = 50 %
        self.engine_vol = {0x0F: 15, 0x08: 8, 0x07: 7}      # POKEY volume -> pulse volume (identity elsewhere)
        self.traffic_mode = 'pulse'     # road sound ($C0/$C3/$C6, AUDF $30): 'pulse' (pulse 2, 87 Hz) | 'noise'
        self.traffic_idx = 8            # noise channel index when displaced by the siren / in 'noise' mode
        self.traffic_short = True       # that noise in short (93-step) mode
        self.traffic_vol = {3: 3, 6: 6}
        self.tune_arp = False           # False: drop WELCOME voice 2 (octave double); True: alternate with voice 3
        self.__dict__.update(kw)


DEFAULT = Mapping(engine_mode='pulse+tri')    # what the built ROM ships (ENG_PULSE = 1 in snd.s: the engine pulse
                                              # timer also runs the triangle an octave down); keep this in sync with
                                              # src/nes/snd.s - the reference model must mirror the ROM


def engine_period(f, k):
    """pulse timer value of the 5-bit-poly engine at k x f0 (the asm uses a generated table, AUDF $00-$7F)"""
    return min(2047, int(round(28 * 62 * (f + 1) / (16 * k))) - 1)


def noise_index(f):
    """17-bit / 5+17 poly: LFSR step = 28 (F+1) cycles -> log-nearest 2A03 noise period"""
    want = math.log(28 * (f + 1))
    return min(range(16), key=lambda i: abs(math.log(NOISE_P[i]) - want))


def pure_pulse(f):
    return (7 * f + 5) >> 1             # = 3.5 (F+1) - 1


def pure_tri(f):
    return (7 * f + 3) >> 2             # = 1.75 (F+1) - 1


def buzz_period(f):
    """4-bit poly on channel 1 (brake $C8 / skid $C5, AUDF $0A/$0B): repetition = 28 (F+1) x 15/gcd cycles"""
    cyc = 28 * (f + 1) * (15 // math.gcd(28 * (f + 1) % 15 or 15, 15))
    return min(2047, int(round(cyc / 16)) - 1)


def convert(v, m=DEFAULT, frame=0, stale_p1=0):
    """virtual POKEY (F1,C1,F2,C2,F3,C3,F4,C4) -> APU state dict {p1,p2: (t, vol, duty), tri: t|None, noise: (idx, vol, short)}
    stale_p1: the pulse 1 period already in $4002/$4003 (a WELCOME octave branch with AUDF2 < 2 re-enables
    pulse 1 at $7F without touching the period registers, so the ROM plays the previous period)."""
    f1, c1, f2, c2, f3, c3, f4, c4 = v
    p1 = p2 = tri = None
    noise = {}                          # priority -> (idx, vol, short)
    d1, d2, d4 = c1 >> 5, c2 >> 5, c4 >> 5
    # AUDC bit 4 = volume-only (a DC level, no tone): silent (STAGE7_SOUND_RE.md D1, the $FF quirk on channel 2)
    v1, v2, v3, v4 = [0 if c & 0x10 else c & 15 for c in (c1, c2, c3, c4)]
    pure = (5, 7)
    if d1 in pure and v1:               # ---- tune (only the tunes use a pure tone on channel 1)
        if v3 or (v4 and d4 in pure):   # WELCOME (not a SORRY with a noise-ramp beep on channel 4: D2)
            if f1 >= 2:
                tri = pure_tri(f1)
            # pulse 1 = voice 4, or voice 2 at 25 % duty / volume 15 when its AUDF sits exactly one octave
            # under voice 4 in 8-bit AUDF space (AUDF2 = 2 AUDF4 + 1 or + 2, wrapped): voice 2's 2nd
            # harmonic is then voice 4, so both are heard. Not gated on AUDF4: the ROM never looks at it here.
            if ((2 * f4 + 1) & 0xFF == f2 or (2 * f4 + 2) & 0xFF == f2) and v4:
                p1 = (pure_pulse(f2), 15, 1) if f2 >= 2 else (stale_p1, 15, 1)
            elif v4 and f4 >= 2:
                p1 = (pure_pulse(f4), v4, 2)
            src = (f3, v3)
            if m.tune_arp and v2 and f2 >= 2 and (frame & 1):
                src = (f2, v2)
            if src[1] and src[0] >= 2:
                p2 = (pure_pulse(src[0]), src[1], 2)
        elif f1 >= 2:                   # SORRY
            p1 = (pure_pulse(f1), v1, 2)
    else:
        if v1:
            if d1 in (1, 3):            # engine (5-bit poly)
                vol = m.engine_vol.get(v1, v1)
                if m.engine_mode in ('pulse', 'pulse+tri'):
                    p1 = (min(2047, engine_period(f1, m.engine_k)), vol, m.engine_duty)
                if m.engine_mode == 'pulse+tri':
                    tri = min(2047, engine_period(f1, m.engine_k))      # same timer = one octave below the pulse
                if m.engine_mode == 'tri':
                    tri = min(2047, engine_period(f1, m.engine_k))
                if m.engine_mode == 'noise_long':
                    noise[1] = (noise_index(f1), vol, False)
                if m.engine_mode == 'noise_short':
                    cyc = 28 * 62 * (f1 + 1) / 93.0
                    noise[1] = (min(range(16), key=lambda i: abs(math.log(NOISE_P[i] / cyc))), vol, True)
            elif d1 == 6:               # brake / skid buzz
                p1 = (buzz_period(f1), v1, 0)           # 12.5 % (design 2.4 / 3)
            else:                       # off road (17-bit), skid fade (5+17)
                noise[2] = (noise_index(f1), v1, False)
        road = None
        if v2:
            if d2 in pure:              # last-hour beep
                if f2 >= 2:
                    p2 = (pure_pulse(f2), v2, 2)
            elif d2 == 6:               # road / traffic buzz
                road = m.traffic_vol.get(v2, v2)
            else:                       # snow road
                noise[1] = (noise_index(f2), v2, False)
        if road and p2 is None and m.traffic_mode == 'pulse':
            p2 = (buzz_period(f2), road, 0)
        if v4:
            if d4 in pure:              # siren / click / start beep: wins pulse 2
                if d2 in pure and v2 and f2 >= 2:
                    tri = pure_tri(f2)  # the last-hour beep moves to the triangle
                if f4 >= 2:
                    p2 = (pure_pulse(f4), v4, 2)
                if road and c4 == 0xA8 and m.traffic_mode == 'pulse':   # siren: the road moves to the noise channel
                    noise.setdefault(0, (m.traffic_idx, road, m.traffic_short))
            else:                       # blown / repair: wins the noise channel
                noise[3] = (noise_index(f4), v4, False)
        if road and m.traffic_mode == 'noise':
            noise.setdefault(0, (m.traffic_idx, road, m.traffic_short))
    n = noise[max(noise)] if noise else None
    return {'p1': p1, 'p2': p2, 'tri': tri, 'noise': n}


# ------------------------------------------------------------------ 2A03 render
def apu_render(states):
    total = int(len(states) * N_FRAME)
    chans = []
    for ch in ('p1', 'p2', 'tri', 'noise'):
        times, levels = [0.0], [0.0]
        pos, t_next, lfsr, last, hi = 0, 0.0, 1, 0, None
        for n, st in enumerate(states):
            start, end = n * N_FRAME, (n + 1) * N_FRAME
            s = st[ch]
            if ch in ('p1', 'p2'):
                if s is None:
                    lv, step = 0, None
                else:
                    t, vol, duty = s
                    if hi != (t >> 8):          # $4003 write: sequencer restart
                        pos, hi = 0, t >> 8
                    step = 2 * (t + 1) if t >= 8 else None
                    lv = DUTY[duty][pos] * vol if step else 0
            elif ch == 'tri':
                if s is None:
                    step = None
                    lv = TRI[pos]               # a halted triangle holds its level
                else:
                    step = s + 1
                    lv = TRI[pos]
            else:
                if s is None:
                    lv, step = 0, None
                else:
                    idx, vol, short = s
                    step = NOISE_P[idx]
                    lv = 0 if lfsr & 1 else vol
            if lv != last:
                times.append(start)
                levels.append(lv)
                last = lv
            if step is None:
                t_next = end
                continue
            t_next = max(t_next, start)
            while t_next < end:
                if ch in ('p1', 'p2'):
                    pos = (pos + 1) & 7
                    lv = DUTY[duty][pos] * vol
                elif ch == 'tri':
                    pos = (pos + 1) & 31
                    lv = TRI[pos]
                else:
                    bit = (lfsr ^ (lfsr >> (6 if short else 1))) & 1
                    lfsr = (lfsr >> 1) | (bit << 14)
                    lv = 0 if lfsr & 1 else vol
                if lv != last:
                    times.append(t_next)
                    levels.append(lv)
                    last = lv
                t_next += step
        chans.append(integrate(times, levels, total))
    p1, p2, tr, no = chans
    pp = p1 + p2
    pulse = np.divide(95.88, np.divide(8128.0, pp, out=np.full_like(pp, 1e12), where=pp > 1e-9) + 100)
    g = tr / 8227.0 + no / 12241.0
    tnd = np.divide(159.79, np.divide(1.0, g, out=np.full_like(g, 1e12), where=g > 1e-12) + 100)
    return (pulse + tnd) * 1.6


def run_nes(frames, m=DEFAULT):
    return apu_render([convert(v, m, i) for i, v in enumerate(frames)])


def write_wav(path, x, gain=1.0):
    y = np.clip(dc_block(x) * gain, -1, 1)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((y * 32000).astype('<i2').tobytes())


# ------------------------------------------------------------------ scenarios
LIVE_ENGINE = None


def live_engine_values():
    """AUDF1 values seen with an engine AUDC1 in the captures"""
    s = set()
    for name in ('atari_pokey_drive', 'atari_pokey_tunes', 're_blown_beep', 're_pump_beeps'):
        for v in load(name)[0]:
            if v[1] >> 5 == 1 and v[1] & 15:
                s.add(v[0])
    return sorted(s)


def v_(f1=0, c1=0, f2=0, c2=0, f3=0, c3=0, f4=0, c4=0):
    return (f1, c1, f2, c2, f3, c3, f4, c4)


def segment(name, cond_start, before=60, length=600):
    fr, _ = load(name)
    for i, v in enumerate(fr):
        if cond_start(v):
            return fr[max(0, i - before):max(0, i - before) + length]
    raise SystemExit(f'segment not found in {name}')


def scenarios():
    drive, marks = load('atari_pokey_drive')
    i0 = marks.index('gear0') - 60
    i1 = marks.index('fast') + 200
    out = {}
    out['engine_idle_to_top'] = [v_(v[0], v[1]) for v in drive[i0:i1]]      # engine channel only
    out['engine_sweep_all_rpm'] = [v_(f, 0x2F) for f in reversed(live_engine_values()) for _ in range(6)]
    out['engine_traffic'] = [v_(*v[:4]) for v in drive[i0:i1]]
    out['siren'] = drive[marks.index('police') - 100:marks.index('police') + 400]
    out['pump_clicks'] = segment('re_pump_beeps', lambda v: v[7] == 0xAF, 120, 600)
    out['pump_repair'] = segment('re_pump_beeps', lambda v: v[7] == 0x8F, 60, 300)
    out['blown'] = segment('re_blown_beep', lambda v: v[7] == 0x8E, 120, 240)
    tunes, tm = load('atari_pokey_tunes')
    a = next(i for i, v in enumerate(tunes) if v[1] == 0xA9)
    out['tune_welcome'] = tunes[a - 30:a + 310]
    b = next(i for i, v in enumerate(tunes) if v[1] == 0xAF)
    out['tune_sorry'] = tunes[b - 60:b + 290]
    # not captured live (spec 6a, static values): brake, off road, skid, last-hour beep, snow road
    syn = []
    syn += [v_(0x2A, 0x2F, 0x30, 0xC3)] * 60
    syn += [v_(0x0A | (i & 1), 0xC8, 0x30, 0xC3) for i in range(60)]                     # brake
    syn += [v_(0x52, 0x27, 0x30, 0xC3)] * 30
    syn += [v_(0x1F + (((s >> 3)) ^ 0x0F), 0x8F, 0x30, 0xC3) for s in range(0x13, 0, -1) for _ in range(4)]   # off road
    syn += [v_(0x2A, 0x2F, 0x30, 0xC3)] * 30
    syn += [v_(0x0A | (i & 1), 0xC5, 0x30, 0xC3) for i in range(24)]                     # rain skid
    syn += [v_(0x0F ^ n, n, 0x30, 0xC3) for n in range(15, 8, -1) for _ in range(8)]     # skid fade
    syn += [v_(0x2A, 0x2F, 0x05, 0x04)] * 60                                            # snow road
    syn += [v_(0x2A, 0x2F, 0xAF if (i & 0x1C) == 0 else 0x30, 0xAF if (i & 0x1C) == 0 else 0xC3) for i in range(128)]
    out['synth_brake_offroad_skid_snow_lasthour'] = syn
    return out


# ------------------------------------------------------------------ metrics
BANDS = [40 * 2 ** (i / 3) for i in range(25)]          # 1/3 octave, 40 Hz .. 10 kHz


def band_db(x):
    x = dc_block(x)[RATE // 20:]
    n = 8192
    win = np.hanning(n)
    spec = 0
    for s in range(0, len(x) - n, n // 2):
        spec = spec + np.abs(np.fft.rfft(x[s:s + n] * win)) ** 2
    fr = np.fft.rfftfreq(n, 1 / RATE)
    e = np.array([spec[(fr >= lo) & (fr < hi)].sum() for lo, hi in zip(BANDS[:-1], BANDS[1:])])
    db = 10 * np.log10(e + 1e-12)
    db = np.maximum(db, db.max() - 35)
    return db - db.mean()


def lsd(a, b):
    return float(np.sqrt(np.mean((a - b) ** 2)))


def centroid(x):
    x = dc_block(x)
    sp = np.abs(np.fft.rfft(x)) ** 2
    fr = np.fft.rfftfreq(len(x), 1 / RATE)
    sel = (fr > 30) & (fr < 12000)
    return float((sp[sel] * fr[sel]).sum() / sp[sel].sum())


def steady(v, m, nes, frames=36):
    return run_nes([v] * frames, m) if nes else pokey_render([v] * frames)


def metrics():
    res = {}
    live = live_engine_values()
    probe = [f for f in (0x52, 0x4A, 0x45, 0x3C, 0x30, 0x2A, 0x24, 0x20, 0x1D, 0x16, 0x13, 0x0B)]
    ref = {f: band_db(steady(v_(f, 0x2F), DEFAULT, False)) for f in probe}
    refc = {f: centroid(steady(v_(f, 0x2F), DEFAULT, False)) for f in probe}
    cands = []
    for k in (5, 6, 8):
        for duty, dn in ((0, '12'), (1, '25'), (2, '50')):
            cands.append((f'pulse k{k} d{dn}', Mapping(engine_k=k, engine_duty=duty)))
    cands += [('pulse k5 d12 + tri', Mapping(engine_mode='pulse+tri')),
              ('pulse k7 d12', Mapping(engine_k=7)),
              ('triangle (k5 timer)', Mapping(engine_mode='tri')),
              ('noise long', Mapping(engine_mode='noise_long')),
              ('noise short', Mapping(engine_mode='noise_short'))]
    allf = list(range(0x0B, 0x53))
    rows = []
    for name, m in cands:
        d = [lsd(ref[f], band_db(steady(v_(f, 0x2F), m, True))) for f in probe]
        cr = [centroid(steady(v_(f, 0x2F), m, True)) / refc[f] for f in probe]
        keys = []
        for f in allf:
            s = convert(v_(f, 0x2F), m)
            if m.engine_mode.startswith('noise'):
                keys.append(NOISE_P[s['noise'][0]])
            else:
                t = s['p1'][0] if s['p1'] else s['tri']
                keys.append(t)
        steps = [abs(1200 * math.log2((a + 1) / (b + 1))) for a, b in zip(keys, keys[1:])]
        if m.engine_mode.startswith('noise'):
            steps = [abs(1200 * math.log2(a / b)) for a, b in zip(keys, keys[1:])]
        row = dict(name=name, lsd_db=round(float(np.mean(d)), 2), lsd_max=round(max(d), 2),
                   centroid_ratio=round(float(np.median(cr)), 2), distinct_steps=len(set(keys)),
                   max_jump_cents=round(max(steps)), live_distinct=len({keys[f - 0x0B] for f in live if f <= 0x52}))
        rows.append(row)
        print('%-22s LSD %5.2f dB (max %5.2f)  centroid x%4.2f  distinct %2d/72 (live %2d/%2d)  max step %4d cents'
              % (name, row['lsd_db'], row['lsd_max'], row['centroid_ratio'], row['distinct_steps'],
                 row['live_distinct'], len(live), row['max_jump_cents']))
    ideal = max(1200 * math.log2((f + 2) / (f + 1)) for f in allf[:-1])
    print('ideal max step (POKEY itself): %d cents; live engine AUDF values: %d, $%02X-$%02X; $1E/$3D present: %s'
          % (ideal, len(live), live[0], live[-1], any(f in live for f in (0x1E, 0x3D))))
    res['engine'] = rows
    # road sound: AUDC2 $C6 / AUDF2 $30
    tref = band_db(steady(v_(f2=0x30, c2=0xC6), DEFAULT, False))
    rows = []
    for idx in (11, 12, 13, 14, 15):
        a = band_db(apu_render([{'p1': None, 'p2': None, 'tri': None, 'noise': (idx, 6, False)}] * 36))
        rows.append(dict(name=f'noise long idx {idx} (P={NOISE_P[idx]})', lsd_db=round(lsd(tref, a), 2)))
    for idx in (8, 9):
        a = band_db(apu_render([{'p1': None, 'p2': None, 'tri': None, 'noise': (idx, 6, True)}] * 36))
        rows.append(dict(name=f'noise short idx {idx} (P={NOISE_P[idx]})', lsd_db=round(lsd(tref, a), 2)))
    for duty in (0, 1):
        a = band_db(apu_render([{'p1': None, 'p2': (buzz_period(0x30), 6, duty), 'tri': None, 'noise': None}] * 36))
        rows.append(dict(name=f'pulse 87 Hz duty {duty}', lsd_db=round(lsd(tref, a), 2)))
    res['traffic'] = rows
    for r in rows:
        print('road  %-28s LSD %5.2f dB' % (r['name'], r['lsd_db']))
    # brake
    bref = band_db(pokey_render([v_(0x0A | (i & 1), 0xC8) for i in range(36)]))
    for duty in (0, 1, 2):
        a = band_db(apu_render([{'p1': (buzz_period(0x0A | (i & 1)), 8, duty), 'p2': None, 'tri': None, 'noise': None}
                                for i in range(36)]))
        res.setdefault('brake', []).append(dict(name=f'pulse duty {duty}', lsd_db=round(lsd(bref, a), 2)))
    for idx in (9, 10, 11):
        a = band_db(apu_render([{'p1': None, 'p2': None, 'tri': None, 'noise': (idx, 8, False)}] * 36))
        res['brake'].append(dict(name=f'noise idx {idx}', lsd_db=round(lsd(bref, a), 2)))
    for r in res['brake']:
        print('brake %-28s LSD %5.2f dB' % (r['name'], r['lsd_db']))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'metrics.json').write_text(json.dumps(res, indent=1))


# ------------------------------------------------------------------ stats
def stats():
    kind = {0: '5+17', 1: 'p5', 2: '5+4', 3: 'p5', 4: 'p17', 5: 'pure', 6: 'p4', 7: 'pure'}
    for name in ('atari_pokey_drive', 'atari_pokey_tunes', 're_blown_beep', 're_pump_beeps'):
        fr, _ = load(name)
        n_poly = [0] * 5
        n_noise = [0] * 4
        road = {'frames': 0, 'pulse 2': 0, 'noise (siren)': 0, 'not heard': 0}
        for v in fr:
            aud = [(c, kind[v[2 * c + 1] >> 5]) for c in range(4) if v[2 * c + 1] & 15]
            poly = [a for a in aud if a[1] != 'pure']
            n_poly[len(poly)] += 1
            if v[1] >> 5 in (5, 7) and v[1] & 15:
                continue                                        # tune frame
            # sources that want the NES noise channel (default mapping): ch1 17-bit / 5+17, ch2 snow, ch4 poly
            n_noise[sum(1 for c, k in poly if (c == 0 and k in ('p17', '5+17')) or (c == 1 and k != 'p4') or c == 3)] += 1
            if v[3] >> 5 == 6 and v[3] & 15:
                a = convert(v)
                road['frames'] += 1
                if a['p2'] and a['p2'][2] == 0:
                    road['pulse 2'] += 1
                elif a['noise'] and a['noise'][2]:
                    road['noise (siren)'] += 1
                else:
                    road['not heard'] += 1
        print('%-18s %5d frames; poly channels at once 0:%d 1:%d 2:%d 3+:%d; noise-channel claimants 0:%d 1:%d 2+:%d; '
              'road %s' % (name, len(fr), n_poly[0], n_poly[1], n_poly[2], sum(n_poly[3:]), n_noise[0], n_noise[1],
                           sum(n_noise[2:]), road))


def render():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fr in scenarios().items():
        a = pokey_render(fr)
        b = run_nes(fr)
        gain = 0.7 / max(1e-6, np.abs(dc_block(a)).max(), np.abs(dc_block(b)).max())
        write_wav(OUT / f'{name}__atari.wav', a, gain)
        write_wav(OUT / f'{name}__nes.wav', b, gain)
        print('%-42s %5.1f s' % (name, len(fr) / 60))
    alts = {
        'engine_idle_to_top': [('alt_k8_d12', Mapping(engine_k=8)), ('alt_pulse_tri', Mapping(engine_mode='pulse+tri')),
                               ('alt_k5_d25', Mapping(engine_duty=1)),
                               ('alt_noise_long', Mapping(engine_mode='noise_long')),
                               ('alt_noise_short', Mapping(engine_mode='noise_short'))],
        'engine_traffic': [('alt_road_noise', Mapping(traffic_mode='noise'))],
        'tune_welcome': [('alt_arpeggio', Mapping(tune_arp=True))],
    }
    sc = scenarios()
    for name, lst in alts.items():
        for tag, m in lst:
            b = run_nes(sc[name], m)
            write_wav(OUT / f'{name}__nes_{tag}.wav', b, 0.7 / max(1e-6, np.abs(dc_block(b)).max()))
            print(f'{name}__nes_{tag}')


def vectors():
    seen, out = set(), []
    for name in ('atari_pokey_drive', 'atari_pokey_tunes', 're_blown_beep', 're_pump_beeps'):
        for v in load(name)[0]:
            if v not in seen:
                seen.add(v)
                out.append(dict(pokey=list(v), apu=convert(v)))
    for fr in scenarios()['synth_brake_offroad_skid_snow_lasthour']:
        if fr not in seen:
            seen.add(fr)
            out.append(dict(pokey=list(fr), apu=convert(fr)))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'convert_vectors.json').write_text(json.dumps(out))
    print(len(out), 'distinct vectors')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cmd', choices=['render', 'metrics', 'stats', 'vectors'])
    {'render': render, 'metrics': metrics, 'stats': stats, 'vectors': vectors}[ap.parse_args().cmd]()
