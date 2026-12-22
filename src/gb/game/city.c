/*
 * city.c - GB/GBC port of the Atari city approach / skyline/distance logic (src/nes/city.s).
 *
 * Literal transliteration of city.s _rd_city ($A9C1 / $A9D7-$AACE) and _rd_city_col (VBI
 * $BE70-$BECB); the distance step $AA20-$AA55 is gb_distance_step() in dials.c (NES _ds_distance),
 * the timer tick $A9C1-$A9D4 in front of the Atari code belongs to the flow module.  State used:
 * $5C player, $3A/$39 distance (BCD), $6C dist_frac, $34 city_near, $33 skyline_rows,
 * g_hzlo/g_hzhi ($0A0F/$0A10 horizon LMS), $A7/$A8/$A9 snapshot scratch, $7C road top x, $5E
 * road_curve, $5F speed, $1A gas_sign_tbd, $1B car_state, $20 pump_flags, $3D city_to, $30
 * terrain, $42 ground colour, $5D tune_step.  Display-only skyline row copies are not ported.
 */
#pragma bank 9
#include "state.h"
#include "city.h"
#include "dials.h"
#include "tables_drive.h"

/* $AA56-$AA7A gas_due_check: after the distance step; $A8/$A9 = the tens / units nibbles of $3A
 * before it.  The listing tests $F0 of $3A (every 100 miles, not every 10 as the old labels say):
 * tens nibble changed -> $1A = 0, $20 |= $80.  Else only while pushing ($1B bit7): units nibble
 * changed -> $1A += 1, $1A >= 3 -> as above. */
static void gas_due_check(void)
{
    if ((ZP(0x3A) & 0xF0) != ZP(0xA8)) goto set;
    if (!(ZP(0x1B) & 0x80)) return;
    if ((ZP(0x3A) & 0x0F) == ZP(0xA9)) return;
    ZP(0x1A)++;
    if (ZP(0x1A) < 3) return;
set:
    ZP(0x1A) = 0;
    ZP(0x20) |= 0x80;
}

void gb_city_step(uint8_t demo)
{
    uint8_t a, x;

    if (demo) return;                                           /* NES _rd_demo: _rd_city skipped */
    if (!(ZP(0x5C) & 0x80)) return;                             /* A9C1 BIT player_game / BPL */
    if (ZP(0x3A) < 0x13) {                                      /* A9D7 below 130 miles: city near */
        ZP(0x34) |= 0x80;
        if (g_hzlo < 0x16 && g_hzhi == 0x20) {          /* the drifting LMS reached the city */
            g_hzhi = 0x25;
            g_hzlo = 0x36;
        }
    }
    if ((ZP(0x39) | ZP(0x3A)) == 0) {                           /* A9FB arrival */
        ZP(0x6C) = 0x90;                                        /* AAD1 dist_frac = $90 */
        ZP(0x5D) = 0x01;                                        /* tune 1: WELCOME */
        return;
    }
    /* AA04 distance snapshot */
    ZP(0xA8) = (uint8_t)(ZP(0x3A) & 0xF0);
    ZP(0xA9) = (uint8_t)(ZP(0x3A) & 0x0F);
    ZP(0xA7) = (uint8_t)(ZP(0x39) & 0xF0);
    if ((ZP(0x5F) & ZP(0x5C)) == 0) return;                     /* AA16 speed & player_game */
    gb_distance_step();                                         /* AA20-AA55 */
    gas_due_check();                                            /* AA56-AA7A */
    if (g_hzhi < 0x24) return;                              /* AA7C skyline up? */
    if ((ZP(0x39) & 0xF0) == ZP(0xA7)) return;                  /* a mile ended (units digit changed) */
    if (ZP(0x5E) & 0xF8) return;                                /* AA8D on a straight road */
    x = ZP(0x33);                                               /* AA91 skyline_rows */
    if (x < 0x04) goto L_AAB5;
    if (x != 0x08) {                                            /* AA97 X != 8: one step down */
        ZP(0x33) = (uint8_t)(x - 2);
        return;                                                 /* AAB3 BPL: always taken for X 0..8 */
    }
    /* AA9B first rise step: LMS lo = $0B - (($7C >> 2) - 7) + $3C = $4E - ($7C >> 2) */
    a = (uint8_t)(ZP(0x7C) >> 2);
    a = (uint8_t)(a - 0x07);
    ZP(0xA7) = a;
    a = (uint8_t)(0x0B - ZP(0xA7));
    a = (uint8_t)(a + 0x3C);
    g_hzlo = a;
    ZP(0x33) = 0x06;
    return;
L_AAB5:
    a = g_hzlo;
    x = g_hzhi;
    if (x == 0x27 && a >= 0x56) return;                         /* AAB5 top LMS $2756 */
    a = (uint8_t)(a + 0x30);
    if (a < 0x30) g_hzhi++;
    g_hzlo = a;
}

void gb_city_colours(uint8_t *pf0, uint8_t *pf1, uint8_t *pf2)
{
    uint8_t c;

    if (ZP(0x33) == 0x08) return;                               /* BE72 normal horizon */
    if (ZP(0x30) == 0x0E) {                                     /* BE78 fog */
        *pf0 = 0x04;
        *pf1 = 0x04;
        *pf2 = 0x04;
        return;
    }
    c = ZP(0x3D);                                               /* BE83 city_to */
    if (ZP(0x42) != 0 && ZP(0x42) != 0x06) {                    /* day */
        *pf0 = gb_T4592[c];
        *pf1 = gb_T45AB[c];
        *pf2 = gb_T45C4[c];
    } else {                                                    /* night / snow at night */
        *pf0 = gb_T45DD[c];
        *pf1 = gb_T45F6[c];
        *pf2 = gb_T460F[c];
    }
}

uint16_t gb_horizon_w0(void)
{
    uint16_t l = (uint16_t)(((uint16_t)(g_hzhi & 0x07) << 8) | g_hzlo);
    return (uint16_t)((l << 2) + 12u - (uint16_t)(ZP(0x07) & 0x07));
}
