/*
 * roadside_place.c - $B30F-$B3C8 placement + pump_entry tail (see roadside_place.h).
 */
#pragma bank 9
#include "state.h"
#include "roadside_place.h"
#include "sprites.h"
#include "pump.h"
#include "tables_road.h"

void gb_roadside_place(void)
{
    uint8_t a, y, push, ty, s, lo, hi;

    if (ZP(0x5D)) return;                          /* tune frames: placement is not reached */
    a = gb_T1400[(uint8_t)(0x5Cu + (uint8_t)(((ZP(0x2C) >> 1) & 0x78u) | (ZP(0x6B) & 7u)))];   /* tab_145C */
    if (ZP(0x30) == 0x0E && a >= 0x54) {           /* fog: far objects hidden */
        ZP(0x2D) = 0;
        ZP(0x2E) = 6;
        g_spr_rs_dst = 0;
        gb_pump_entry();
        return;
    }
    if (a == 0) {                                  /* row 0: nothing placed, old object stays */
        gb_pump_entry();
        return;
    }
    y = a;
    push = (uint8_t)(a >> 2);
    ZP(0x2E) = (uint8_t)(push >> 2);               /* approach 0..5 */
    ty = (uint8_t)(a & 0xFEu);
    if (ZP(0x21) == 0) {                           /* type 0: own x formula ($B379) */
        s = (uint8_t)((((uint8_t)(ty >> 1)) ^ 0x3Fu) + 0x19u);
        ZP(0x2D) = (uint8_t)(s + ZP(0x7B + ty));
    } else if (ZP(0x7B) & 0x80u) {                 /* object side bit7: $B366 */
        s = (uint8_t)((uint8_t)(0x60u - y) + 0x30u);         /* carry of +$30 discarded */
        lo = (uint8_t)(s + (uint8_t)(push ^ 0x1Fu));
        hi = (uint8_t)(lo < s);                     /* carry into the next add */
        ZP(0x2D) = (uint8_t)(lo + ZP(0x7B + ty) + hi);
    } else {                                       /* other side: push + 4 + pair ($B35D) */
        ZP(0x2D) = (uint8_t)((uint8_t)(push + 4u) + ZP(0x7B + ty));
        /* v & $FF == 0 would fall through $B364 into $B366 with a pulled stack (never seen live):
           keep x = 0 (hidden), as the NES reference does. */
    }
    g_spr_rs_dst = (uint8_t)(0xB4u - a);           /* PMG line of the shape's row 0 */
    /* double-size missiles (approach 0/1, tab_9F58/59 = SIZEM patched by the pick): x - 4 */
    if ((ZP(0x2E) == 0 && g_9F58) || (ZP(0x2E) == 1 && g_9F59)) {
        ZP(0x2D) = (uint8_t)(ZP(0x2D) - 4u);
    }
    gb_pump_entry();                                /* $B3CA tail */
}
