/*
 * sound.h - GB/GBC sound converter: virtual POKEY bytes -> Game Boy APU channel state.
 *
 * The logic keeps the NES virtual POKEY interface: 8 bytes AUDF1, AUDC1 .. AUDF4, AUDC4 (one
 * byte per POKEY register, exactly what tools/atari_sound_model.py writes).  gb_sound_convert()
 * maps them to the four GB channels once per logic frame (reference model:
 * tools/gb_sound_convert.py gb_convert(); the NES decision logic is
 * tools/nes_sound_render.py convert(), whose channel-allocation choices are kept):
 *   p1/p2  pulse channels: x = 11-bit frequency value, vol 0..15, duty 0=12.5 % 1=25 % 2=50 %
 *   w      wave channel: triangle wave (platform writes the 32-sample ramp), x, 100 % volume
 *   n      noise channel: GB divisor code r (0..7), shift s (0..15), short = 7-bit LFSR mode,
 *          vol 0..15
 * g_snd_out is flat static state (the platform's gb_sound_apply() writes the NR registers and
 * gb_sound_update() is the frame entry).  Host check: tests/host_gb_sound.ps1.
 */
#ifndef GB_GAME_SOUND_H
#define GB_GAME_SOUND_H

#include <stdint.h>

typedef struct {
    uint8_t p1_on;       /* 0 / 1 */
    uint8_t p1_vol;      /* 0..15 */
    uint8_t p1_duty;     /* 0..2 */
    uint8_t p2_on;
    uint8_t p2_vol;
    uint8_t p2_duty;
    uint8_t w_on;
    uint8_t w_vol;       /* NR32 volume code: 1 = 100 % */
    uint8_t n_on;
    uint8_t n_vol;       /* 0..15 */
    uint8_t n_short;     /* 1 = 7-bit (short) LFSR */
    uint8_t n_r;         /* divisor code 0..7 */
    uint8_t n_s;         /* clock shift 0..15 */
    uint16_t p1_x;       /* 11-bit frequency value (2048 - 131072/f) */
    uint16_t p2_x;
    uint16_t w_x;
} GbSoundOut;

extern GbSoundOut g_snd_out;

/* pk[0..7] = AUDF1, AUDC1, AUDF2, AUDC2, AUDF3, AUDC3, AUDF4, AUDC4.  frame = logic frame
 * counter (only the NES tune arpeggio uses its parity; the shipped mapping ignores it, kept for
 * interface parity with the NES converter). */
void gb_sound_convert(const uint8_t pk[8], uint8_t frame);

/* GB x value from an NES 2A03 pulse/triangle timer t (exposed for the host check / tests). */
uint16_t gb_sound_x(uint16_t t);

/* ---------------------------------------------------------------------------------------------
 * GB APU apply: pure register-write decision machine (host-checked, tools/gb_sound_apply.py).
 * The platform (src/gb/gbsound.c) feeds g_snd_out and writes the returned list to the APU; it
 * keeps the GbSndApply shadow between frames in a static.  The write list is a delta since the
 * previous call: no write is produced for a value that did not change.  Register addresses are
 * the low byte of $FFxx (0x10..0x26 NRxx, 0x30..0x3F wave RAM).  Triggers (NR14/NR24/NR34/NR44
 * bit 7) happen only when a channel starts or its duty / LFSR waveform changes; a frequency
 * change on a running channel writes only NRx3 / NRx4 (trigger bit clear).  A channel is off
 * (and its DAC disabled) when on == 0 or vol == 0.  NRx4/NR44 bit 6 (length enable) is always 0,
 * envelopes are constant volume (period 0, no direction) and NR10 sweep is 0.  NR50 = $77 and
 * NR51 = $FF are written once at boot.
 * ------------------------------------------------------------------------------------------- */
#define GB_SND_WRITES_MAX       20u
#define GB_SND_BOOT_WRITES_MAX  40u

typedef struct {
    uint8_t reg;        /* $FF00 | reg is the register address */
    uint8_t val;
} GbSndWrite;

typedef struct {
    uint8_t p1_on, p1_vol, p1_duty;
    uint16_t p1_x;
    uint8_t p2_on, p2_vol, p2_duty;
    uint16_t p2_x;
    uint8_t w_on, w_vol;
    uint16_t w_x;
    uint8_t n_on, n_vol, n_short, n_r, n_s;
} GbSndApply;

/* All channels off, nothing written yet. */
void gb_sound_apply_reset(GbSndApply *st);

/* Boot/reset write list: NR52 on, NR50 $77, NR51 $FF, NR10 = 0, every channel register off,
 * wave RAM = 32-sample triangle ramp (0..15, 15..0), then *st = all off.  Returns the count. */
uint8_t gb_sound_apply_boot(GbSndApply *st, GbSndWrite out[]);

/* One frame from g_snd_out: append the register writes to out[], update *st, return the count. */
uint8_t gb_sound_apply(const GbSoundOut *o, GbSndApply *st, GbSndWrite out[]);

#endif /* GB_GAME_SOUND_H */
