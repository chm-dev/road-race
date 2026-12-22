/*
 * gbsound.h - platform GB/GBC APU apply layer for the sound port (src/gb/gbsound.c).
 *
 * The game logic and the POKEY->APU converter are plain C in src/gb/game/ (sound_state.c,
 * sound.c); this file is the only place that touches the Game Boy APU registers.  It uses the
 * pure register-write state machine in sound.c (gb_sound_apply / gb_sound_apply_boot, checked on
 * the host by tests/host_gb_sound_state.ps1): each call returns the register-write delta, and
 * gbsound.c writes it with GBDK register macros.
 *
 * Call order (docs/GB_SOUND_BUILD.md):
 *   boot / soft reset : gb_snd_boot(); gb_snd_plat_boot();
 *   every logic frame : ... all logic, then gb_snd_frame(); then gb_snd_plat_frame(); ...
 * Never call gb_snd_plat_frame() from the VBI/ISR: it runs gb_sound_convert() on g_snd_pk and
 * writes the APU once per logic frame in the main loop.
 */
#ifndef GB_GBSOUND_H
#define GB_GBSOUND_H

#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif

/* APU init: NR52 on, NR50 $77, NR51 $FF, NR10/NR30/NR41 init, every channel off, wave RAM =
 * 32-sample triangle ramp.  Resets the apply shadow (all channels off). */
void gb_snd_plat_boot(void) GB_BANKED;

/* One logic frame: gb_sound_convert(g_snd_pk, ZP(0x02)) -> g_snd_out, then apply the changed
 * registers to the GB APU (no writes when nothing changed). */
void gb_snd_plat_frame(void) GB_BANKED;

#endif /* GB_GBSOUND_H */
