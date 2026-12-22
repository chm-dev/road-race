#!/usr/bin/env python3
"""GB/GBC APU apply reference model (src/gb/game/sound.c gb_sound_apply / gb_sound_apply_boot).

    python -I tools/gb_sound_apply.py        # model self-check (directed expectations)

The pure C decision machine returns a delta list of APU register writes for one GbSoundOut
channel state; src/gb/gbsound.c writes that list to the Game Boy registers.  This module is the
Python reference of the same decisions; tools/gb_host_sound_apply.py checks the C against it on
directed sequences, converter-driven capture sequences and seeded random states.

Rules (register addresses are the low byte of $FFxx):
  boot   : NR52=$80, NR50=$77, NR51=$FF, NR10=0, all channel regs 0, wave RAM triangle ramp
           (32 samples 0..15,15..0 -> 01 23 45 67 89 AB CD EF FE DC BA 98 76 54 32 10)
  pulse  : off = on==0 or vol==0 -> NRx2=0 once (when it was on).
           start (off -> on): NRx1=duty<<6, NRx2=vol<<4, NRx3=x&FF, NRx4=(x>>8&7)|$80.
           running: duty change -> NRx1 + NRx4 trigger; vol change -> NRx2;
                    x change -> NRx3 if low changed, NRx4 (no trigger) if high changed.
           On = 1 only once; no writes for an unchanged running channel.
  wave   : off -> NR30=0 once. start: NR30=$80, NR32=vol<<5, NR33, NR34=(x>>8&7)|$80.
           running: vol code -> NR32; x low -> NR33; x high -> NR34 (no trigger).
  noise  : off -> NR42=0 once. start: NR42=vol<<4, NR43=(s<<4)|(short?8:0)|r, NR44=$80.
           running: vol -> NR42; r/s/short change -> NR43, and NR44=$80 when short changed.
  NRx4/NR44 bit 6 (length enable) is always 0; envelopes constant volume; NR10 sweep stays 0.
"""
from __future__ import annotations

# GbSoundOut field order used by the vector/harness (19 bytes, same as converter output):
OUT_FIELDS = ("p1_on", "p1_x", "p1_vol", "p1_duty",
              "p2_on", "p2_x", "p2_vol", "p2_duty",
              "w_on", "w_x", "w_vol",
              "n_on", "n_vol", "n_short", "n_r", "n_s")

WAVE_RAMP = (0x01, 0x23, 0x45, 0x67, 0x89, 0xAB, 0xCD, 0xEF,
             0xFE, 0xDC, 0xBA, 0x98, 0x76, 0x54, 0x32, 0x10)


def out_tuple(o) -> tuple:
    """Normalize a GbSoundOut-like value to the 16-field tuple:
    p1 {on,x,vol,duty}, p2 {on,x,vol,duty}, w {on,x,vol}, n {on,vol,short,r,s}.
    Accepts the dict returned by gb_sound_convert.gb_convert() (keys p1/p2/w/n), a dict keyed
    by OUT_FIELDS, or a 16-value sequence."""
    if isinstance(o, dict) and "p1" in o:
        return tuple(int(x) for x in (*o["p1"], *o["p2"], *o["w"], *o["n"]))
    if isinstance(o, dict):
        return tuple(int(o[k]) for k in OUT_FIELDS)
    return tuple(int(x) for x in o)


def pack19(o) -> bytes:
    """16-field tuple/value -> the 19-byte vector record used by the host harness."""
    p1_on, p1_x, p1_vol, p1_duty, p2_on, p2_x, p2_vol, p2_duty, \
        w_on, w_x, w_vol, n_on, n_vol, n_short, n_r, n_s = out_tuple(o)
    return bytes([p1_on, p1_x & 0xFF, (p1_x >> 8) & 0xFF, p1_vol, p1_duty,
                  p2_on, p2_x & 0xFF, (p2_x >> 8) & 0xFF, p2_vol, p2_duty,
                  w_on, w_x & 0xFF, (w_x >> 8) & 0xFF, w_vol,
                  n_on, n_vol, n_short, n_r, n_s])


def unpack19(b) -> tuple:
    """19-byte vector record -> 16-field tuple."""
    return (b[0], b[1] | (b[2] << 8), b[3], b[4],
            b[5], b[6] | (b[7] << 8), b[8], b[9],
            b[10], b[11] | (b[12] << 8), b[13],
            b[14], b[15], b[16], b[17], b[18])


class Apply:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.p1_on = self.p1_vol = self.p1_duty = self.p1_x = 0
        self.p2_on = self.p2_vol = self.p2_duty = self.p2_x = 0
        self.w_on = self.w_vol = self.w_x = 0
        self.n_on = self.n_vol = self.n_short = self.n_r = self.n_s = 0

    @staticmethod
    def boot_writes() -> list[tuple[int, int]]:
        w = [(0x26, 0x80), (0x24, 0x77), (0x25, 0xFF), (0x10, 0x00),
             (0x11, 0), (0x12, 0), (0x13, 0), (0x14, 0),
             (0x16, 0), (0x17, 0), (0x18, 0), (0x19, 0),
             (0x1A, 0), (0x1B, 0), (0x1C, 0), (0x1D, 0), (0x1E, 0),
             (0x20, 0), (0x21, 0), (0x22, 0), (0x23, 0)]
        w += [(0x30 + i, b) for i, b in enumerate(WAVE_RAMP)]
        return w

    def boot(self) -> list[tuple[int, int]]:
        self.reset()
        return self.boot_writes()

    def _pulse(self, base: int, on: int, vol: int, duty: int, x: int, ch: int) -> list[tuple[int, int]]:
        w: list[tuple[int, int]] = []
        duty &= 3
        vol &= 15
        x &= 0x7FF
        s_on, s_vol, s_duty, s_x = getattr(self, f"p{ch}_on"), getattr(self, f"p{ch}_vol"), \
            getattr(self, f"p{ch}_duty"), getattr(self, f"p{ch}_x")
        if not on or vol == 0:
            if s_on:
                w.append((base + 1, 0x00))
                s_on = 0
                s_vol = 0
        elif not s_on:
            w += [(base, duty << 6), (base + 1, vol << 4), (base + 2, x & 0xFF),
                  (base + 3, ((x >> 8) & 7) | 0x80)]
            s_on, s_vol, s_duty, s_x = 1, vol, duty, x
        else:
            old_lo, old_hi = s_x & 0xFF, (s_x >> 8) & 7
            new_lo, new_hi = x & 0xFF, (x >> 8) & 7
            trig = 0
            if duty != s_duty:
                w.append((base, duty << 6))
                s_duty = duty
                trig = 1
            if vol != s_vol:
                w.append((base + 1, vol << 4))
                s_vol = vol
            if new_lo != old_lo:
                w.append((base + 2, new_lo))
            if trig or new_hi != old_hi:
                w.append((base + 3, new_hi | (0x80 if trig else 0)))
            s_x = x
        setattr(self, f"p{ch}_on", s_on)
        setattr(self, f"p{ch}_vol", s_vol)
        setattr(self, f"p{ch}_duty", s_duty)
        setattr(self, f"p{ch}_x", s_x)
        return w

    def _wave(self, on: int, vol: int, x: int) -> list[tuple[int, int]]:
        w: list[tuple[int, int]] = []
        vol &= 3
        x &= 0x7FF
        if not on or vol == 0:
            if self.w_on:
                w.append((0x1A, 0x00))
                self.w_on = 0
                self.w_vol = 0
        elif not self.w_on:
            w += [(0x1A, 0x80), (0x1C, vol << 5), (0x1D, x & 0xFF), (0x1E, ((x >> 8) & 7) | 0x80)]
            self.w_on, self.w_vol, self.w_x = 1, vol, x
        else:
            old_lo, old_hi = self.w_x & 0xFF, (self.w_x >> 8) & 7
            new_lo, new_hi = x & 0xFF, (x >> 8) & 7
            if vol != self.w_vol:
                w.append((0x1C, vol << 5))
                self.w_vol = vol
            if new_lo != old_lo:
                w.append((0x1D, new_lo))
            if new_hi != old_hi:
                w.append((0x1E, new_hi))
            self.w_x = x
        return w

    def _noise(self, on: int, vol: int, short: int, r: int, s: int) -> list[tuple[int, int]]:
        w: list[tuple[int, int]] = []
        vol &= 15
        r &= 7
        s &= 15
        short = 1 if short else 0
        nr43 = (s << 4) | (0x08 if short else 0) | r
        if not on or vol == 0:
            if self.n_on:
                w.append((0x21, 0x00))
                self.n_on = 0
                self.n_vol = 0
        elif not self.n_on:
            w += [(0x21, vol << 4), (0x22, nr43), (0x23, 0x80)]
            self.n_on, self.n_vol, self.n_short, self.n_r, self.n_s = 1, vol, short, r, s
        else:
            if vol != self.n_vol:
                w.append((0x21, vol << 4))
                self.n_vol = vol
            if short != self.n_short or r != self.n_r or s != self.n_s:
                w.append((0x22, nr43))
                if short != self.n_short:
                    w.append((0x23, 0x80))
                self.n_short, self.n_r, self.n_s = short, r, s
        return w

    def step(self, o) -> list[tuple[int, int]]:
        p1_on, p1_x, p1_vol, p1_duty, p2_on, p2_x, p2_vol, p2_duty, \
            w_on, w_x, w_vol, n_on, n_vol, n_short, n_r, n_s = out_tuple(o)
        w = self._pulse(0x11, p1_on, p1_vol, p1_duty, p1_x, 1)
        w += self._pulse(0x16, p2_on, p2_vol, p2_duty, p2_x, 2)
        w += self._wave(w_on, w_vol, w_x)
        w += self._noise(n_on, n_vol, n_short, n_r, n_s)
        return w


def selfcheck() -> int:
    """Directed expectations independent of the C: catches a broken reference early."""
    bad = []

    def chk(name, got, exp):
        if got != exp:
            bad.append((name, got, exp))

    a = Apply()
    b = a.boot()
    chk("boot first", b[:4], [(0x26, 0x80), (0x24, 0x77), (0x25, 0xFF), (0x10, 0x00)])
    chk("boot len", len(b), 37)
    chk("boot wave", b[-16:], [(0x30 + i, v) for i, v in enumerate(WAVE_RAMP)])
    z = (0,) * 16
    chk("off after boot", a.step(z), [])
    on1 = (1, 0x5F3, 15, 2) + (0, 0, 0, 0) + (0, 0, 0) + (0, 0, 0, 0, 0)
    chk("p1 start", a.step(on1), [(0x11, 0x80), (0x12, 0xF0), (0x13, 0xF3), (0x14, 0x85)])
    chk("steady", a.step(on1), [])
    f_lo = (1, 0x5E3, 15, 2) + (0,) * 12
    chk("p1 low", a.step(f_lo), [(0x13, 0xE3)])
    f_hi = (1, 0x6E3, 15, 2) + (0,) * 12
    chk("p1 high", a.step(f_hi), [(0x14, 0x06)])
    duty = (1, 0x6E3, 15, 1) + (0,) * 12
    chk("p1 duty retrigger", a.step(duty), [(0x11, 0x40), (0x14, 0x86)])
    vol = (1, 0x6E3, 7, 1) + (0,) * 12
    chk("p1 vol", a.step(vol), [(0x12, 0x70)])
    v0 = (1, 0x6E3, 0, 1) + (0,) * 12
    chk("p1 vol 0 off", a.step(v0), [(0x12, 0x00)])
    chk("p1 still off", a.step(v0), [])
    chk("p1 restart", a.step(vol), [(0x11, 0x40), (0x12, 0x70), (0x13, 0xE3), (0x14, 0x86)])
    w_on = (0,) * 8 + (1, 0x7D0, 1) + (0,) * 5
    chk("wave start", a.step(w_on), [(0x12, 0x00), (0x1A, 0x80), (0x1C, 0x20), (0x1D, 0xD0), (0x1E, 0x87)])
    w_f = (0,) * 8 + (1, 0x7D1, 1) + (0,) * 5
    chk("wave low", a.step(w_f), [(0x1D, 0xD1)])
    w_off = (0,) * 8 + (0, 0, 0) + (0,) * 5
    chk("wave off", a.step(w_off), [(0x1A, 0x00)])
    n_on = (0,) * 11 + (1, 9, 1, 3, 4)
    chk("noise start", a.step(n_on), [(0x21, 0x90), (0x22, 0x4B), (0x23, 0x80)])
    n_rate = (0,) * 11 + (1, 9, 1, 2, 4)
    chk("noise rate", a.step(n_rate), [(0x22, 0x4A)])
    n_short = (0,) * 11 + (1, 9, 0, 2, 4)
    chk("noise short", a.step(n_short), [(0x22, 0x42), (0x23, 0x80)])
    n_vol = (0,) * 11 + (1, 3, 0, 2, 4)
    chk("noise vol", a.step(n_vol), [(0x21, 0x30)])
    n_off = (0,) * 11 + (1, 0, 0, 2, 4)
    chk("noise vol 0", a.step(n_off), [(0x21, 0x00)])
    for item in bad[:20]:
        print("SELFCHECK MISMATCH", item)
    print(f"apply model selfcheck: {'ok' if not bad else str(len(bad)) + ' mismatches'}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(selfcheck())
