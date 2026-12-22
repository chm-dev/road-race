/*
 * speed.c - GB/GBC port of the Atari speed code (tools/atari_speed_model.py) and the steering
 * lateral step / car x.  Literal transcription of the model functions; the scratch bytes live in
 * the shared Atari zero page (state.h) at their original addresses.
 *
 * State layout used here (Atari address -> role):
 *   $5F speed, $1E accel_frac, $1F gear, $12 shift_lock, $19 overrev ($80 blown), $2A offroad_frac,
 *   $1B car_state (bit7 pushing, bit6 dead), $1C trig_latch, $25 off-road flag, $AC rpm,
 *   $CA stick_bits, $02 frame_ctr, $3F car x, $26 road x, $69 skid, $5C player_game, $15 police_stop,
 *   $20 pump flags, $23 fuel, $5D tune_step, $29 car_lateral, $5E road_curve, $77 ground_x8,
 *   $A8/$AB/$C4 work-area scratch.  $BB22 / $8F10 are high-RAM outputs (g_BB22 / g_8F10).
 */
#pragma bank 9
#include "state.h"
#include "speed.h"
#include "sound_state.h"
#include "tables_road.h"

/* $108C[gear], $1098[gear], $109B[gear], $109C[gear], $10A6[gear], $10B5[gear], $9373[gear] */
static const uint8_t TAB_108C[4] = { 0xE0, 0xC0, 0x80, 0x60 };
static const uint8_t TAB_1098[4] = { 0xF3, 0x10, 0x20, 0x40 };
static const uint8_t TAB_109B[4] = { 0x40, 0x0F, 0x1F, 0x3F };
static const uint8_t TAB_109C[4] = { 0x0F, 0x1F, 0x3F, 0x7F };
static const uint8_t TAB_10A6[4] = { 0x4C, 0x4A, 0x38, 0x23 };
static const uint8_t TAB_10B5[4] = { 0x46, 0x2A, 0x3C, 0x52 };
static const uint8_t TAB_9373[4] = { 0x0F, 0x0F, 0x1F, 0x3F };
/* $9283[speed >> 4] = gb_T9283 (tables_road.c) */

#define RPM_BASE 0x1423u

static uint8_t rpm_of(uint8_t gear, uint8_t speed)
{
    uint8_t i;
    if (speed == 0) return 0x52;                      /* idle */
    /* TAB_10A6[gear] + (speed & TAB_9373[gear]) + $1400 - $1423 (RPM_BASE): always 0..$68 */
    i = (uint8_t)(TAB_10A6[gear] - 0x23);
    i = (uint8_t)(i + (uint8_t)(speed & TAB_9373[gear]));
    return gb_T1423[i];
}

static void auto_gear(void)                           /* $83A0 */
{
    ZP(0x1F) = gb_T9283[ZP(0x5F) >> 4];
}

static uint8_t offroad_gate(void)                     /* $8435: carry = no borrow */
{
    uint8_t sub;
    auto_gear();
    sub = ZP(0x5F) ? (uint8_t)(ZP(0x5F) + 0x10) : 0;
    if (ZP(0x2A) >= sub) {
        ZP(0x2A) = (uint8_t)(ZP(0x2A) - sub);
        return 1;
    }
    ZP(0x2A) = (uint8_t)(ZP(0x2A) - sub);
    return 0;
}

/* $A8B3-$A8BF VOL and $A891-$A8A0 noise: channel-1 POKEY writes of the speed code. */
static void snd_vol(uint8_t y, uint8_t dist)
{
    if (ZP(0x77) & 0x40) y >>= 1;                    /* snow: half the volume (previous frame's $77) */
    g_snd_pk[1] = (uint8_t)(((y & ZP(0x5C)) & 0x0Fu) | dist);
}

static void snd_noise(void)                          /* $A891 off road / push scrape */
{
    g_snd_pk[0] = (uint8_t)(((ZP(0x5F) >> 3) ^ 0x0Fu) + 0x1Fu);
    snd_vol(0x0F, 0x80);
}

static uint8_t brake_path(uint8_t fire, uint8_t off, uint8_t ac)   /* $A86D */
{
    uint8_t c;
    if (off) {                                        /* $A877 off road */
        c = offroad_gate();
        if (c) {                                      /* off_gate_skip: volume only */
            snd_vol((ZP(0x1B) == 0) ? 0x07 : 0x00, 0x20);
            return ac;
        }
        if (ZP(0x5F) >= 0x14 || !fire) ZP(0x5F) = (uint8_t)(ZP(0x5F) - 2);
        snd_noise();
        return ac;
    }
    if (ZP(0x5F) == 0) {
        snd_vol(7, 0x20);
        return ac;
    }
    auto_gear();                                      /* $A8A1: gear from the speed before the decrement */
    ZP(0x5F) = (uint8_t)(ZP(0x5F) - 1);
    g_snd_pk[0] = (uint8_t)(0x0Au | (ZP(0x02) & 1u)); /* $A8A6 AUDF1 = $0A | parity */
    snd_vol(8, 0xC0);
    return ac;
}

static uint8_t coast_or_brake(uint8_t fire, uint8_t ca, uint8_t off, uint8_t ac)  /* $A860 */
{
    if (ca & 0x20) {
        snd_vol((ZP(0x1B) & 0x40) ? 0x00 : 0x07, 0x20);    /* coast (a dead engine is silent) */
        return ac;
    }
    return brake_path(fire, off, ac);
}

static uint8_t throttle(uint8_t fire, uint8_t ca, uint8_t off, uint8_t ac)       /* $A801 */
{
    uint8_t sp, g, ab;
    uint16_t sum;
    if (!fire) return coast_or_brake(fire, ca, off, ac);
    sp = ZP(0x5F);
    if (off) {
        if (sp == 0x12 || sp == 0x13) {               /* $A817 */
            if (offroad_gate()) {
                snd_vol(7, 0x20);
                return ac;
            }
            snd_noise();
            return ac;
        }
        if (sp > 0x13) return coast_or_brake(fire, ca, off, ac);       /* $A81E */
        /* below #$12: normal acceleration */
    }
    if (sp >= 0x78) {                                 /* $A820 absolute cap: volume 7 */
        snd_vol(7, 0x20);
        return ac;
    }
    g = ZP(0x1F);
    if (g && sp < TAB_109B[g]) {                      /* $A856 lugging: +1 per 16 frames */
        if ((ZP(0x02) & 0x0F) == 0) ZP(0x5F) = (uint8_t)(ZP(0x5F) + 1);
        snd_vol(0x0F, 0x20);
        return ac;
    }
    if (ZP(0x02) & 0x03) {                            /* $A834 every 4 frames */
        snd_vol(0x0F, 0x20);
        return ac;
    }
    if (sp >= TAB_109C[g]) {                          /* $A83C per-gear cap */
        snd_vol(0x0F, 0x20);
        return ac;
    }
    ab = (uint8_t)(sp + TAB_108C[g]);                 /* $A841 */
    sum = (uint16_t)ZP(0x1E) + ab;
    ZP(0x1E) = (uint8_t)sum;
    ZP(0x5F) = (uint8_t)(sp + (sum >> 8));
    snd_vol(0x0F, 0x20);                              /* $A829 / L_A853 full volume */
    return ac;
}

void gb_speed_head(uint8_t porta)
{
    uint8_t d, ca, off;
    d = (uint8_t)(ZP(0x3F) - ZP(0x26));
    if (ZP(0x3F) < ZP(0x26)) d ^= 0xFF;
    ca = (uint8_t)(porta << 4);
    off = (d >= 0x29) ? 1 : 0;
    if (off) ca &= 0xDF;                               /* $A311 */
    ZP(0x25) = off ? 0xFF : 0x00;
    ZP(0xCA) = ca;
}

/*
 * $A72A-$A8C8: rpm, lug override, attract / police / pump / dead / push / shift / throttle /
 * coast / brake / off road / clamp, the over-rev check and the channel-1 POKEY writes (g_snd_pk[0..1]).
 * Separated from the dead check above so the host sound check can drive the sound block on the
 * capture state at $A603 (the Atari capture snapshot is taken after its own dead check).
 */
void gb_speed_engine(uint8_t porta, uint8_t fire)
{
    uint8_t ac, off, ca, g, sp, x, y;

    off = (ZP(0x25) & 0x80) ? 1 : 0;
    ca = ZP(0xCA);

    /* $A72A rpm, $A743 skid skip */
    g = ZP(0x1F);
    sp = ZP(0x5F);
    ac = rpm_of(g, sp);
    if (ZP(0x69)) {                                   /* $A743-$A761 skid sound: nothing else runs */
        if (ZP(0x69) & 0x80) {
            if ((ZP(0x69) & 0x0F) >= 9) {             /* fade: volume n, pitch n ^ $0F */
                y = (uint8_t)(ZP(0x69) & 0x0F);
                g_snd_pk[0] = (uint8_t)((y ^ 0x0Fu) | (ZP(0x02) & 1u));
                g_snd_pk[1] = (uint8_t)((y & ZP(0x5C)) & 0x0Fu);
            } else {                                  /* buzz */
                g_snd_pk[0] = (uint8_t)(0x0Au | (ZP(0x02) & 1u));
                g_snd_pk[1] = (uint8_t)(((0x05u & ZP(0x5C)) & 0x0Fu) | 0xC0u);
            }
        } else {                                      /* hazard hit */
            g_snd_pk[0] = (uint8_t)(0x1Au | (ZP(0x02) & 1u));
            g_snd_pk[1] = (uint8_t)(((0x0Fu & ZP(0x5C)) & 0x0Fu) | 0x20u);
        }
    } else {
        g_snd_pk[0] = ac;                             /* $A77A AUDF1 = rpm */
        if (g && sp < TAB_1098[g]) {                  /* $A78F lug rpm */
            ac = TAB_10B5[g];
            g_snd_pk[0] = ac;                         /* $A792 */
        }
        if (!(ZP(0x5C) & 0x80)) {                     /* $A797 attract: creep, AUDC1 = $20 */
            if (!(0x46 < ZP(0x5F)) && (ZP(0x02) & 7) == 0) {
                ZP(0x5F) = (uint8_t)(ZP(0x5F) + 1);
                auto_gear();
            }
            g_snd_pk[1] = 0x20;
        } else if (ZP(0x15) & 0x80) {                 /* $A7B2 police stop */
            ac = brake_path(fire, off, ac);
        } else if (ZP(0x20) & 0x40) {                 /* $A7B9 at the pump: volume 0 */
            snd_vol(0, 0x20);
        } else if (ZP(0x1B) & 0x40) {                 /* $A7BD dead and coasting */
            ac = coast_or_brake(fire, ca, off, ac);
        } else if (ZP(0x1B) & 0x80) {                 /* $A7C6 pushing: sub_7B50 + offroad_gate */
            if ((ZP(0x02) & 0x1F) == 0) ZP(0x5F) = (uint8_t)(ZP(0x5F) - 1);
            if (fire) {
                if (!(ZP(0x1C) & 0x80)) {
                    if (ZP(0x5F) < 0x10) ZP(0x5F) = (uint8_t)(ZP(0x5F) + 1);
                    ZP(0x1C) = 0x80;
                }
            } else {
                ZP(0x1C) = 0;
                ZP(0x1F) = 0;
            }
            if (offroad_gate()) snd_vol(0, 0x20);
            else snd_noise();
        } else {
            if (ZP(0x12)) {                           /* $A7D5 shift lock */
                ZP(0x12) = (uint8_t)(ZP(0x12) - 1);
            } else if (porta == 0xA || porta == 0x6) { /* up-left / up-right: no shift */
            } else if (porta == 0xE) {                /* $A7DE exactly up */
                if (fire) {
                    ac = 0x13;                        /* $A7EC */
                    g_snd_pk[0] = 0x13;               /* $A7EE */
                } else {
                    ZP(0x12) = 0x2A;                  /* $A7F5 */
                    if (ZP(0x1F) < 3) ZP(0x1F) = (uint8_t)(ZP(0x1F) + 1);
                }
            }
            ac = throttle(fire, ca, off, ac);
        }
    }

    /* $A8C2 clamp */
    if (ZP(0x5F) & 0x80) ZP(0x5F) = 0;

    /* $A8CA overrev_check */
    y = 0x40;
    if (!(ZP(0x19) & 0x80)) {
        x = 0;
        if (ac < 0x1B && fire && ZP(0x1F) < 3) {
            if ((ZP(0x02) & 0x02) == 0) y = 0;
            x = (uint8_t)(ZP(0x19) + 1);
            /* if x >= 0x80: engine blown (bit7 becomes set) */
        } else if (ac < 0x1B && fire) {
            /* overrev gear 3 immune: x stays 0 */
        } else if (ac < 0x1B && ZP(0x19)) {
            /* overrev reset: x stays 0 */
        }
        ZP(0x19) = x;
    }
    ZP(0xAC) = ac;
    g_BB22 = (ZP(0x1B) & 0x80) ? 0x00 : (uint8_t)(0x54 - ac);
    g_8F10 = y;
}

void gb_speed_body(uint8_t porta, uint8_t fire)
{
    /* $A578 car_dead_check: tune off, player game */
    if (ZP(0x5D) == 0 && (ZP(0x5C) & 0x80)) {
        if ((ZP(0x19) & 0x80) || ZP(0x23) == 0) {
            if (ZP(0x5F) != 0 && !(ZP(0x1B) & 0x80)) {
                ZP(0x1B) |= 0x40;
                if ((ZP(0x02) & 0x0F) == 0) ZP(0x5F) = (uint8_t)(ZP(0x5F) - 1);
            } else {
                ZP(0x1F) = 0;
                ZP(0x1B) = (uint8_t)((ZP(0x1B) & 0xBF) | 0x80);
            }
        }
    }
    gb_speed_engine(porta, fire);
}

void gb_speed_frame(uint8_t porta, uint8_t fire)
{
    gb_speed_head(porta);
    gb_speed_body(porta, fire);
}

/* $B177-$B1D8 car x from lateral $29 (port from src/nes/speed.s _rd_car_x; the Atari listing's
 * $B173 car_x_from_lateral plus the clamp / steering-mask part). */
void gb_car_x(uint8_t porta)
{
    uint8_t a, x, y, t;

    if (ZP(0x5D)) return;
    a = (uint8_t)(ZP(0x29) + 0x81);
    a >>= 4;
    ZP(0xA8) = a;
    t = (uint8_t)((uint8_t)(ZP(0x29) + 0x80) >> 1);
    a = (uint8_t)~(uint8_t)(t + a);                   /* t + $A8 never carries (max $8E) */
    x = (uint8_t)(a + 0xBC);                          /* gb_adc(+$5D,0); gb_adc(+$5F,0) */
    ZP(0xAB) = porta;
    y = 0xFF;
    if (!(ZP(0x5C) & 0x80)) y = 0;                     /* player game: $FF; attract: 0 (NES _rd_car_x) */
    if (x < 0x38) {
        x = 0x38;
        if (porta & 0x08) {                            /* NES B19E: A is PORTA here (lda _rd_porta); iny, then dey */
            y++;
            if ((porta & 0x04) && (ZP(0x5E) & 0x40) && !(ZP(0x5E) & 0x80)) y--;
        }
    } else if (x >= 0xB8) {
        x = 0xB8;
        if (porta & 0x04) {
            y++;
            if ((porta & 0x08) && (ZP(0x5E) & 0x80)) y--;
        }
    }
    ZP(0x3F) = x;
    ZP(0x27) = y;
    ZP(0xAB) = 0;
    ZP(0xC4) = 6;
}

/* $AADC lateral part: model atari_steer_model.lateral_step */
void gb_steer_lateral(uint8_t porta)
{
    uint8_t speed = ZP(0x5F);
    uint8_t a, d, step, push, dl;

    if (speed == 0) return;
    a = speed < 0x58 ? speed : 0x58;
    a >>= 1;
    if (ZP(0x77) & 0x40) a >>= 1;                     /* snow */
    if (ZP(0x69)) a = 0x0C;                           /* skid */
    if (a < 8) a = 8;
    d = gb_T9273[ZP(0x02) & 15];
    step = (uint8_t)(((a >> 1) + d) >> 4);
    push = (uint8_t)(((a >> 3) + d) >> 4);
    dl = 0;
    if (ZP(0x69)) {
        dl = (ZP(0x69) & 0x10) ? step : (uint8_t)(-step);
    } else if (!(porta & 0x04)) {                     /* stick left pressed (active low) */
        dl = step;
    } else if (!(porta & 0x08)) {                     /* stick right pressed */
        dl = (uint8_t)(-step);
    }
    if (ZP(0x5E) & 0x40) {
        if (ZP(0x5E) & 0x80) dl = (uint8_t)(dl + push);
        else dl = (uint8_t)(dl - push);
    }
    ZP(0x29) = (uint8_t)(ZP(0x29) + dl);
}

uint8_t gb_porta_from_pad(uint8_t pad)
{
    /* GB pad bits: 0 right, 1 left, 2 up, 3 down.  Atari PORTA low nibble: bit0 up, bit1 down,
     * bit2 left, bit3 right, active low. */
    uint8_t p = 0x0F;
    if (pad & 0x04) p &= ~0x01;      /* up    -> PORTA bit0 */
    if (pad & 0x08) p &= ~0x02;      /* down  -> PORTA bit1 */
    if (pad & 0x02) p &= ~0x04;      /* left  -> PORTA bit2 */
    if (pad & 0x01) p &= ~0x08;      /* right -> PORTA bit3 */
    return p;
}
