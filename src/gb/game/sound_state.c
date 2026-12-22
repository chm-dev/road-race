/*
 * sound_state.c - GB/GBC port of the Atari/NES sound state machine (see sound_state.h).
 *
 * Reference: src/nes/snd.s (snd_init, snd_frame, snd_road_rule, snd_vbi, snd_tune) and
 * tools/atari_sound_model.py (main_drive / main_map / road_sound / engine_sound / vbi_ch4 /
 * tune).  The flow request flags g_flow_map_req/g_flow_leg_req/g_flow_screen/g_flow_demo and
 * g_map_pend are owned by race.c/map.c; they are read here exactly where the NES snd_frame
 * reads _map_req/_rd_leg_req/g_screen/_rd_demo/g_map_pend.  gb_snd_frame() computes the
 * NES _rd_frz equivalent itself as g_map_pend || ZP(0x5D) (race.c gb_flow_frozen()).
 */
#pragma bank 12
#include "state.h"
#include "sound_state.h"
#include "sound_tables_state.h"
#include "race.h"
#include "map.h"

uint8_t g_snd_f2n;
uint8_t g_snd_c2n;

void gb_snd_boot(void) GB_BANKED                          /* NES snd_init / _snd_call mode 0 */
{
    uint8_t i;
    for (i = 0; i < 8; i++) g_snd_pk[i] = 0;
    g_snd_c2n = 0;
    g_snd_f2n = 0x30;
}

void gb_snd_silence(void) GB_BANKED                       /* sub_7A5B + NES held channel-2 clear */
{
    g_snd_pk[1] = 0;
    g_snd_pk[3] = 0;
    g_snd_pk[5] = 0;
    g_snd_pk[7] = 0;
    g_snd_c2n = 0;
}

void gb_snd_tune(void)                          /* tune_play $A60A register writes */
{
    uint8_t y = ZP(0x5D);
    uint8_t c = ZP(0x5C);
    uint8_t c3 = (uint8_t)(0xADu & c);

    g_snd_pk[6] = gb_snd_t_f4[y];
    g_snd_pk[4] = gb_snd_t_f3[y];
    g_snd_pk[2] = gb_snd_t_f2[y];
    g_snd_pk[3] = (uint8_t)(0xABu & c);
    g_snd_pk[5] = c3;
    g_snd_pk[7] = c3;
    if (c & 0x80u) {                            /* WELCOME: four voices */
        g_snd_pk[0] = gb_snd_t_f1[y];
        g_snd_pk[1] = 0xA9;
    } else {                                    /* SORRY: channel 1 only */
        g_snd_pk[0] = gb_snd_t_sorry[y];
        g_snd_pk[1] = 0xAF;
    }
}

void gb_snd_road_rule(void)                     /* snd_road_rule $A6D2-$A727 */
{
    uint8_t x = 0x30;
    uint8_t y, a, f;

    f = (uint8_t)(ZP(0x02) + 1u);               /* frame counter one short (computed for next frame) */
    if (ZP(0x38) == 0 && (f & 0x1Cu) == 0) {    /* last hour of the leg timer: 4 of every 32 frames */
        g_snd_f2n = 0xAF;
        g_snd_c2n = (uint8_t)((ZP(0x5C) & 0x0Fu) | 0xA0u);
        return;
    }
    if (ZP(0x32) != 0 && (ZP(0x5F) == 0 || (ZP(0x1B) & 0x80u) != 0)) {
        g_snd_f2n = 0x30;                       /* stopped/pushing on a hazard leg: silent (NES $00) */
        g_snd_c2n = 0;
        return;
    }
    if (ZP(0x62) != 0) y = 6;
    else if (ZP(0x63) != 0) y = 3;
    else y = 0;
    if ((ZP(0x77) & 0x40u) != 0 && (ZP(0x1B) & 0x80u) == 0 && ZP(0x5F) != 0) {   /* snow road */
        x = 0x05;
        a = (uint8_t)(ZP(0x5C) & 0x04u);
    } else {
        a = (uint8_t)(((y & ZP(0x5C)) & 0x0Fu) | 0xC0u);
    }
    g_snd_f2n = x;
    g_snd_c2n = a;
}

void gb_snd_vbi(void)                           /* snd_vbi $BDA7-$BDF5 */
{
    uint8_t x, a;

    if ((ZP(0x5C) & 0x80u) != 0 && (ZP(0x17) & 0x80u) != 0
        && !g_map_pend && ZP(0x5D) == 0) {      /* siren: tuned out on map/tune frames (NES _rd_frz) */
        if (g_BDB6 == 0xB8) {                   /* caught: triangle $00..$1F..$00, 256 frames */
            a = (uint8_t)(ZP(0x02) >> 2);
            if (a >= 0x20) a ^= 0x3F;
        } else {                                /* chase: saw $07..$00, 8 frames */
            a = (uint8_t)((ZP(0x02) & 0x07u) ^ 0x07u);
        }
        g_snd_pk[6] = (uint8_t)(a + 0x20u);
        x = 0xA8;
    } else {
        x = ZP(0x03);
        if (x & 0x7Fu) {
            ZP(0x03) = (uint8_t)(ZP(0x03) - 1u);
            if (ZP(0x03) & 0x80u) {             /* noise ramp (blown / repair): ignores the tune */
                g_snd_pk[7] = (uint8_t)(ZP(0x03) & 0x8Fu);
                g_snd_pk[6] = 0x10;
                return;
            }
            g_snd_pk[6] = 0x40;
            x = 0xAF;
        }
    }
    if (ZP(0x5D) == 0) g_snd_pk[7] = x;         /* during a tune AUDC4 belongs to the tune */
}

static void snd_frame_body(void)                        /* NES snd_frame / _snd_frame_call */
{
    if (g_flow_map_req != 0 || g_flow_leg_req != 0 || g_flow_demo != 0) {
        g_snd_pk[1] = 0;                        /* sf_mute (attract is muted too) */
        g_snd_pk[3] = 0;
        g_snd_pk[5] = 0;
        g_snd_pk[7] = 0;
        g_snd_c2n = 0;
        return;                                 /* no VBI part: $03 waits (NES), no channel-2 rule */
    }
    if (g_map_pend != 0) {                      /* map idle / standings */
        g_snd_pk[3] = 0;
        g_snd_pk[5] = 0;
        if (g_flow_screen != 0) {
            g_snd_pk[1] = 0;                    /* standings / route view: channel 1 off */
        } else {
            g_snd_pk[0] = 0x52;                 /* map idle engine $B7DA */
            g_snd_pk[1] = (uint8_t)(0x28u & ZP(0x5C));
        }
        g_snd_c2n = 0;
        gb_snd_vbi();
        return;
    }
    if (ZP(0x5D) != 0) {                        /* tune frame */
        gb_snd_tune();
        g_snd_c2n = 0;
        gb_snd_vbi();
        return;
    }
    /* driving frame: held channel 2 from the previous frame's road rule */
    g_snd_pk[2] = g_snd_f2n;
    g_snd_pk[3] = g_snd_c2n;
    g_snd_pk[5] = 0;
    gb_snd_vbi();
    gb_snd_road_rule();                         /* channel 2 of the next driving frame */
}

void gb_snd_frame(void) GB_BANKED
{
    snd_frame_body();
}

#ifdef __SDCC
/* One banked call per logic frame: gb_snd_frame + gb_snd_plat_frame (both bank 12) */
extern void gb_snd_plat_frame(void);
void gb_snd_frames(void) GB_BANKED
{
    snd_frame_body();
    gb_snd_plat_frame();
}
#endif
