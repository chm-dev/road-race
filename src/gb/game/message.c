/*
 * message.c - GB/GBC port of the Atari message selection (src/nes/snd.s msg_select; validated
 * model tools/atari_sound_model.py msg_index).  First match wins; see message.h for the index
 * contract.  Only reads the shared zero page (state.h).
 */
#pragma bank 10
#include "state.h"
#include "message.h"

uint8_t gb_msg_select(uint8_t demo) GB_BANKED
{
    uint8_t y;

    if (demo) return GB_MSG_ATTRACT;                    /* attract frames (NES _rd_demo) */
    if (!(ZP(0x5C) & 0x80)) {                           /* no player game: SORRY or attract line */
        return ZP(0x5D) ? 9u : GB_MSG_ATTRACT;
    }
    if (ZP(0x5D)) return 1;                             /* WELCOME while the arrival tune plays */
    if ((ZP(0x17) & 0xC0) == 0xC0 && ZP(0x5F) == 0 && ZP(0x76) == 0) {
        return (ZP(0x15) & 0x40) ? 10u : 7u;            /* OK, WISE GUY!! / WHERE'S THE FIRE */
    }
    if (ZP(0x20) & 0x40) return 11;                     /* at the pump: FILL'ER UP? */
    if (ZP(0x3A) != 0) {                                /* gas sign due: GAS ON LEFT / RIGHT */
        y = ZP(0x1A);
        if (y >= 2 || ((ZP(0x3A) & 0xF0) && (ZP(0x3A) & 0x0F) < 2)) {
            return (ZP(0x20) & 0x01) ? 8u : 12u;
        }
    }
    if (ZP(0x1B) & 0x40) return ZP(0x23) ? 4u : 5u;    /* dead: ENGINE BLOWN! / OUT OF GAS */
    if (ZP(0x1B) & 0x80) return 6;                      /* PUSH TO PUMP */
    if (ZP(0x17) & 0x80) return 3;                      /* RADAR WARNING */
    if (ZP(0x3A) == 0x13 || ZP(0x3A) == 0x12) return 13;   /* CITY LIMITS */
    if (ZP(0x23) < 9) return 2;                         /* LOW FUEL */
    return 0;
}

uint8_t gb_msg_colour(void) GB_BANKED
{
    return ZP(0x02);                                    /* VBI $BF75: COLPF0 = frame_ctr */
}
