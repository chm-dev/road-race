/*
 * steer.c - GB/GBC port of the Atari steer_input ($AADC-$AC74) with the view / horizon scroll.
 *
 * Literal transliteration of src/nes/road_live.s steer_input / view_scroll / sub_93AD, which
 * carries the Atari listing over branch for branch.  The lateral part ($29) is the same arithmetic
 * as speed.c's gb_steer_lateral / tools/atari_steer_model.lateral_step, but the Atari interleaves
 * it with the view scroll deltas, so the full routine lives here (the model function stays in
 * speed.c for its host check).
 *
 * State used (state.h): $A4,$A7,$A8,$A9,$AA,$AB work area; $02,$07,$26,$27,$28,$29,$31,$34,$3F,
 * $5A,$5C,$5D,$5E,$5F,$69,$6D,$77,$CA zero page; g_hzlo/g_hzhi = $0A0F/$0A10.  PORTA comes in as
 * an argument (the Atari reads PORTA for the stick nibble; $CA is the stick_bits copy made by the
 * speed head, tested at $AB40).
 */
#pragma bank 9
#include "state.h"
#include "steer.h"
#include "tables_road.h"

/* view_scroll $AB9C-$AC23: A = view delta -> $6D, X = horizon delta -> $07 / $0A0F / $0A10 / $31.
 * The horizon wraps at a 24-px period ($0A0F $62..$6D) unless city_near ($34 bit7) is set. */
static void view_scroll(uint8_t a, uint8_t x)
{
    uint8_t old, t;

    ZP(0x6D) = (uint8_t)(ZP(0x6D) + a);              /* CLC / ADC $6D / STA $6D */
    old = ZP(0x07);
    if (!(x & 0x80)) {
        /* L_ABE7: positive horizon delta */
        ZP(0xA7) = x;
        ZP(0xAA) = old;
        t = (uint8_t)((old & 0x07) + x);              /* ADC $A7 (C = 0) */
        ZP(0xA8) = t;
        ZP(0x07) = t & 0x07;
        if (t & 0xF8) {                               /* a whole byte rolled off the fine scroll */
            uint8_t lo = g_hzlo;                  /* L_ABFD: LMS -= 2, borrow into hi */
            g_hzlo = (uint8_t)(lo - 2);
            if (lo < 2) g_hzhi--;
            if (g_hzlo < 0x62 && !(ZP(0x34) & 0x80)) g_hzlo = 0x67;
        }
        /* L_AC15 */
        ZP(0xAA) = (uint8_t)((ZP(0x07) - old) & 0x07);
        ZP(0x31) = (uint8_t)(ZP(0x31) + ZP(0xAA));
    } else {
        /* X bit7: negative horizon delta */
        uint8_t t2 = (uint8_t)(old & 0x07);
        ZP(0xA7) = x;
        ZP(0xAA) = old;
        t = (uint8_t)(t2 + x);                        /* ADC $A7 (C = 0); carry out = t < t2 */
        ZP(0x07) = t & 0x07;
        if (t >= t2) {                                /* no carry: BCS skips the LMS update */
            uint8_t h = (uint8_t)(g_hzlo + 2);        /* L_ABB5: LMS += 2, carry into hi */
            if (h < g_hzlo) g_hzhi++;
            if (h >= 0x6D && !(ZP(0x34) & 0x80)) g_hzlo = 0x67;
            else g_hzlo = h;
        }
        /* L_ABCD */
        ZP(0xAA) = (uint8_t)((ZP(0x07) - old) & 0x07);
        ZP(0xAA) = (uint8_t)(8 - ZP(0xAA));
        ZP(0x31) = (uint8_t)(ZP(0x31) - ZP(0xAA));
    }
}

void gb_steer_input(uint8_t porta, uint8_t demo)
{
    uint8_t a, x, y, t;

    ZP(0xA4) = (uint8_t)(((porta & 0x0F) ^ 0x0F) | ZP(0x28));      /* AADC */
    x = ZP(0x02) & 0x0F;
    a = ZP(0x5F);
    if (a >= 0x58) a = 0x58;
    a >>= 1;                                                        /* steer_step 1 */
    ZP(0xA9) = (uint8_t)((uint8_t)(a + gb_T9273[x]) >> 4);          /* curve push */
    if (ZP(0x77) & 0x40) a >>= 1;                                   /* snow */
    if (ZP(0x69)) a = 0x0C;                                         /* skid */
    if (a < 8) a = 8;
    a >>= 1;                                                        /* steer_step 2 */
    ZP(0xA8) = (uint8_t)((uint8_t)(a + gb_T9273[x]) >> 4);          /* steer step */
    a >>= 1;                                                        /* h2 >> 1 */
    a >>= 1;                                                        /* steer_step 3 */
    ZP(0xAB) = (uint8_t)((uint8_t)(a + gb_T9273[x]) >> 4);          /* half step */
    if (ZP(0x5F) == 0) return;                                      /* AB19 JMP police_hold */
    y = 1;                                                          /* LDY #1 */

    if (ZP(0x69)) {
        if (ZP(0x69) & 0x10) goto L_AB78;
        goto L_AB44;
    }
    if (demo) goto L_auto;                                          /* NES _rd_demo */
    if (ZP(0x5C)) goto L_AB40;
    if (ZP(0x5E)) goto L_AC25;
L_auto:
    t = (uint8_t)(ZP(0x3F) - ZP(0x26));
    if ((t & 0xFC) == 0) goto L_AC25;
    if (ZP(0x3F) < ZP(0x26)) goto L_AB44;                           /* BCC */
    goto L_AB78;

L_AB40:
    if (ZP(0xCA) & 0x80) goto L_AB71;                               /* BIT stick_bits / BMI */
    /* L_AB44: steer right (delta = -$A8) */
L_AB44:
    a = (uint8_t)(0 - ZP(0xA8));
    x = a;
    ZP(0x29) = (uint8_t)(ZP(0x29) + (uint8_t)(a & ZP(0x27)));
    if (ZP(0xA4) == 0x48) x = 0;
    if (ZP(0x28) & 0x40) {                                          /* L_AB63 */
        a = 0;
        if (g_hzhi >= 0x24) x = 0;
    }
    view_scroll(a, x);
    goto L_AC25;

L_AB71:
    ZP(0x5A)++;                                                     /* INC rng_lo */
    if (!(ZP(0xCA) & 0x40)) goto L_AB78;                            /* BVC (V = bit6 of $CA from BIT) */
    goto L_AC25;

    /* L_AB78: steer left (delta = +$A8) */
L_AB78:
    a = ZP(0xA8);
    x = a;
    ZP(0x29) = (uint8_t)(ZP(0x29) + (uint8_t)(a & ZP(0x27)));
    if (ZP(0xA4) == 0x84) x = 0;
    if (!(ZP(0x28) & 0x80)) goto L_AB8E;
    a = 0;
    if (g_hzhi >= 0x24) x = 0;
L_AB8E:
    view_scroll(a, x);
    goto L_AC25;

L_AC25:
    y--;
    if (y & 0x80) return;                                           /* BMI -> police_hold */
    if (ZP(0x5D)) return;
    if (!(ZP(0x5E) & 0x40)) return;                                 /* BIT $5E / BVC */
    if (ZP(0x5E) & 0x80) goto L_AC53;
    /* L_AC32: near curve, push -$AB */
    x = ZP(0xA9);
    a = (uint8_t)(0 - ZP(0xAB));
    ZP(0xAB) = a;
    ZP(0x29) = (uint8_t)(ZP(0x29) + (uint8_t)(a & ZP(0x27)));
    a = 0;
    if (ZP(0x28) & 0x40) goto L_AC50;                               /* BVS */
    if (ZP(0xA4) != 0x84) goto L_AC72;
    a = 0;                                                          /* L_AC6E */
    goto L_AC50;
L_AC53:
    x = (uint8_t)(0 - ZP(0xA9));
    ZP(0x29) = (uint8_t)(ZP(0x29) + (uint8_t)(ZP(0xAB) & ZP(0x27)));
    a = 0;
    if (ZP(0x28) & 0x80) goto L_AC50;                               /* BMI */
    if (ZP(0xA4) != 0x48) goto L_AC72;
    a = 0;                                                          /* L_AC6E */
    goto L_AC50;
L_AC72:
    a = ZP(0xAB);
L_AC50:
    view_scroll(a, x);
    goto L_AC25;
}
