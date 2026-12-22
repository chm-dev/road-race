/*
 * pump.c - GB/GBC port of the Atari pump: fill, entry, beep countdown.
 * Literal transcription of tools/atari_pump_model.py.
 */
#pragma bank 9
#include "state.h"
#include "pump.h"

#define FUEL_END     0x29
#define ENTRY_SPEED  0x15
#define ENTRY_RANGE  0x49

void gb_beep_tick(void)                 /* $BDCD-$BDD6 */
{
    if (ZP(0x03) & 0x7F) ZP(0x03) = (uint8_t)(ZP(0x03) - 1);
}

void gb_pump_fill(void)                 /* $A98E-$A9C1 */
{
    if (!(ZP(0x20) & 0x40)) return;
    if (ZP(0x02) & 0x07) return;
    if (ZP(0x19) & 0x80) {              /* $A99C CLC / ROR: repair */
        ZP(0x19) = (uint8_t)(ZP(0x19) >> 1);
        ZP(0x03) = 0xFF;                /* repair beep */
    }
    if (ZP(0x03) & 0x7F) return;
    ZP(0x03) = 0x01;
    ZP(0x23) = (uint8_t)(ZP(0x23) + 1);
    if (ZP(0x23) < FUEL_END) return;
    ZP(0x20) = (uint8_t)((ZP(0x20) & 0xBF) | 0x20);
    ZP(0x19) = 0;
}

uint8_t gb_pump_entry(void)             /* $B3CA-$B40E */
{
    uint8_t diff, a, carry, side;

    if (ZP(0x69) != 0) return 0;
    if (ZP(0x20) & 0x20) return 0;
    if (ZP(0x21) != 0x02) return 0;
    if (ZP(0x2E) != 0) return 0;
    if (ZP(0x5F) >= ENTRY_SPEED) return 0;
    if (!(ZP(0x25) & 0x80)) return 0;
    diff = (uint8_t)(ZP(0x3F) - ZP(0x26));
    carry = (ZP(0x3F) >= ZP(0x26)) ? 1 : 0;     /* SBC: C = no borrow */
    a = carry ? diff : (uint8_t)(diff ^ 0xFF);   /* sub_8463 */
    side = (ZP(0x7B) & 0x80) ? 1 : 0;            /* $B3EB BIT $7B */
    if (side) {
        if (!carry) return 0;
    } else {
        if (carry) return 0;
    }
    if (a >= ENTRY_RANGE) return 0;
    /* entry_effect */
    ZP(0x1F) = 0;
    ZP(0x5F) = 0;
    ZP(0x1B) = 0;
    ZP(0x1A) = 0;
    ZP(0x20) = (uint8_t)(ZP(0x20) | 0x40);
    ZP(0x17) = (uint8_t)(ZP(0x17) & 0x01);
    return 1;
}
