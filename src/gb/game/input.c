/*
 * input.c - pad byte / edge state / PORTA mapping (D17).  See input.h.
 */
#pragma bank 10
#include "input.h"

uint8_t g_input_pad;
uint8_t g_input_prev;

void gb_input_init(void)
{
    g_input_pad = 0;
    g_input_prev = 0;
}

void gb_input_frame(uint8_t pad) GB_BANKED
{
    g_input_prev = g_input_pad;
    g_input_pad = pad;
}

uint8_t gb_input_pad(void)
{
    return g_input_pad;
}

uint8_t gb_input_prev(void)
{
    return g_input_prev;
}

uint8_t gb_input_new(void) GB_BANKED
{
    return (uint8_t)(g_input_pad & (uint8_t)~g_input_prev);
}

uint8_t gb_input_porta(uint8_t pad) GB_BANKED
{
    uint8_t porta;
    if (pad & GB_PAD_SELECT) {
        return 0xFF;                    /* NES rd_placeholder: neutral while SELECT is held */
    }
    porta = 0xFF;
    if (pad & GB_PAD_UP) {
        porta &= (uint8_t)~0x01;
    }
    if (pad & GB_PAD_LEFT) {
        porta &= (uint8_t)~0x04;
    }
    if (pad & GB_PAD_RIGHT) {
        porta &= (uint8_t)~0x08;
    }
    if (pad & GB_PAD_B) {               /* B = stick down; B wins over Up */
        porta |= 0x01;
        porta &= (uint8_t)~0x02;
    }
    return porta;
}

uint8_t gb_input_porta_map(uint8_t pad)
{
    uint8_t porta;
    porta = 0xFF;
    if (pad & GB_PAD_UP) {
        porta &= (uint8_t)~0x01;
    }
    if (pad & GB_PAD_LEFT) {
        porta &= (uint8_t)~0x04;
    }
    if (pad & GB_PAD_RIGHT) {
        porta &= (uint8_t)~0x08;
    }
    if (pad & GB_PAD_B) {
        porta |= 0x01;
        porta &= (uint8_t)~0x02;
    }
    if (pad & GB_PAD_DOWN) {            /* NES map_frame: pad Down is stick down too, wins over Up */
        porta |= 0x01;
        porta &= (uint8_t)~0x02;
    }
    return porta;
}

uint8_t gb_input_fire(uint8_t pad) GB_BANKED
{
    return (uint8_t)((pad & GB_PAD_A) ? 1 : 0);
}

uint8_t gb_pad_from_gbdk(uint8_t keys) GB_BANKED
{
    uint8_t pad;
    pad = 0;
    if (keys & 0x10) {                  /* A */
        pad |= GB_PAD_A;
    }
    if (keys & 0x20) {                  /* B */
        pad |= GB_PAD_B;
    }
    if (keys & 0x40) {                  /* SELECT */
        pad |= GB_PAD_SELECT;
    }
    if (keys & 0x80) {                  /* START */
        pad |= GB_PAD_START;
    }
    if (keys & 0x04) {                  /* UP */
        pad |= GB_PAD_UP;
    }
    if (keys & 0x08) {                  /* DOWN */
        pad |= GB_PAD_DOWN;
    }
    if (keys & 0x02) {                  /* LEFT */
        pad |= GB_PAD_LEFT;
    }
    if (keys & 0x01) {                  /* RIGHT */
        pad |= GB_PAD_RIGHT;
    }
    return pad;
}
