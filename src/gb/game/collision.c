/*
 * collision.c - GB/GBC port of the Atari collision decision and skid tick.
 * Literal transcription of tools/atari_collision_model.py decision() / skid_tick(); the tables
 * $1066 / $106B / $9320 come from the Atari image (tables_road.c).  $9283 is gb_T9283.
 */
#pragma bank 9
#include "state.h"
#include "collision.h"
#include "tables_road.h"

void gb_coll_decision(void)
{
    uint8_t a9 = ZP(0xA9);
    uint8_t y = 0;
    uint8_t have_y = 0;
    uint8_t a;

    /* finish(speed): L_A396 */
    #define COLL_FINISH(speed_) do { \
        uint8_t sp_ = (speed_); \
        ZP(0xA9) = a9; \
        ZP(0x5F) = sp_; \
        if (sp_ < ZP(0xAA)) ZP(0x1F) = gb_T9283[sp_ >> 4]; \
    } while (0)

    if (ZP(0x3E) & 0x80) {                  /* $A2F1 BIT mode / JMP L_A394 */
        COLL_FINISH(a9);
        return;
    }
    if ((ZP(0x10) & 1) && ZP(0x69) == 0) {  /* $A319 */
        if (ZP(0x21)) {
            a9 = 1;
            ZP(0x69) = (ZP(0x7B) & 0x80) ? 0x9F : 0x8F;
        } else {
            y = 1;
            have_y = 1;
        }
    }
    if (!have_y) {                          /* L_A337 */
        if (ZP(0x11)) {
            ZP(0x11) = (uint8_t)(ZP(0x11) - 1);
            COLL_FINISH(a9);
            return;
        }
        if (!ZP(0x0F)) {
            COLL_FINISH(a9);
            return;
        }
        y = ZP(0x32);
        have_y = 1;
    }
    if (y == 0) {                           /* L_A346 */
        if (ZP(0x69)) {
            COLL_FINISH(a9);
            return;
        }
        if (ZP(0x17) & 0x80) {              /* radar: police stop */
            if (ZP(0x15) & 0x40) {
                COLL_FINISH(0);
                return;
            }
            ZP(0x15) = (uint8_t)(ZP(0x15) | 0xC0);
            a9 = 0x10;
            g_BDB6 = 0xB8;
            COLL_FINISH(a9);
            return;
        }
        a9 = 1;
    } else if (a9 >= 0x10) {                /* L_A36A */
        a9 = (uint8_t)(a9 - 4);
    }
    a = gb_T1066[y];                        /* L_A375 */
    if (ZP(0x6D) & 0x80) a = gb_T106B[y];
    if (y == 0) a = (uint8_t)((a & 0xF0) | gb_T9320[ZP(0x5F) >> 4]);
    ZP(0x69) = a;
    COLL_FINISH(a9);
    #undef COLL_FINISH
}

void gb_skid_tick(void)
{
    if (ZP(0x02) & 7) return;
    if ((ZP(0x69) & 0x0F) == 0) {
        ZP(0x69) = 0;
    } else {
        ZP(0x69) = (uint8_t)(ZP(0x69) - 1);
    }
}

uint8_t gb_input_hold_pre(uint8_t hold)
{
    return hold ? (uint8_t)(hold - 1) : 0;
}
