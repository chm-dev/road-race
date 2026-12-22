/*
 * gbsound.c - platform GB/GBC APU apply (GBDK register writes).  See gbsound.h.
 *
 * The decisions (which registers to write, when to trigger) are the pure state machine in
 * src/gb/game/sound.c (gb_sound_apply / gb_sound_apply_boot, host-checked by
 * tools/gb_host_sound_apply.py against tools/gb_sound_apply.py).  This file keeps the write-list
 * buffer and the GBDK switch only.
 */
#pragma bank 12
#include <gb/gb.h>
#include <stdint.h>

#include "gbsound.h"
#include "game/sound.h"
#include "game/sound_state.h"
#include "game/state.h"

static GbSndApply s_apply;
static GbSndWrite s_writes[GB_SND_BOOT_WRITES_MAX];

/* APU registers NR10..NR52 are contiguous at $FF10-$FF26 and the wave RAM at $FF30-$FF3F, so
 * every register index the sound machine emits maps straight to $FF00 + reg. */
static void apu_write(uint8_t reg, uint8_t val)
{
    *(volatile uint8_t *)(uint16_t)(0xFF00u + (uint16_t)reg) = val;
}

void gb_snd_plat_boot(void) GB_BANKED
{
    uint8_t n, i;

    n = gb_sound_apply_boot(&s_apply, s_writes);
    for (i = 0; i < n; i++) apu_write(s_writes[i].reg, s_writes[i].val);
}

void gb_snd_plat_frame(void) GB_BANKED
{
    uint8_t n, i;

    gb_sound_convert(g_snd_pk, ZP(0x02));
    n = gb_sound_apply(&g_snd_out, &s_apply, s_writes);
    for (i = 0; i < n; i++) apu_write(s_writes[i].reg, s_writes[i].val);
}
