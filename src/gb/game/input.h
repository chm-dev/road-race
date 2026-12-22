/*
 * input.h - pad byte mapping for the GB/GBC port, in the NES port's bit order.
 *
 * The flow/race state machines follow the NES port (src/nes/race.s, map.s, stctl.s): edges are
 * computed from the pad byte and the previous frame's byte.  The platform converts its own key
 * register (GBDK `keys`: bit0 right, bit1 left, bit2 up, bit3 down, bit4 A, bit5 B, bit6 select,
 * bit7 start) with gb_pad_from_gbdk() or builds the byte directly:
 *
 *     bit 7 A, 6 B, 5 SELECT, 4 START, 3 UP, 2 DOWN, 1 LEFT, 0 RIGHT
 *
 * D17 (driving): A = throttle (TRIG0), B = brake (stick down), Up = shift up, Left/Right = steer,
 * pad Down is NOT the driving stick.  PORTA (Atari, active low): bit0 up, bit1 down, bit2 left,
 * bit3 right; high nibble 1s.  While SELECT is held the driving stick is neutral (the NES
 * rd_placeholder does that; SELECT+A / SELECT+START test helpers are NOT ported).
 *
 * On the pre-race map D17 uses SELECT + Left/Right for the starting hour (race.c
 * gb_race_clk_input_gb); the map stick is neutral while SELECT is held there.
 *
 * Host check: tests/host_gb_flow.ps1 / tools/gb_host_flow.py (exhaustive pad mapping).
 */
#ifndef GB_GAME_INPUT_H
#define GB_GAME_INPUT_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


#define GB_PAD_A 0x80
#define GB_PAD_B 0x40
#define GB_PAD_SELECT 0x20
#define GB_PAD_START 0x10
#define GB_PAD_UP 0x08
#define GB_PAD_DOWN 0x04
#define GB_PAD_LEFT 0x02
#define GB_PAD_RIGHT 0x01

extern uint8_t g_input_pad;             /* current raw pad byte */
extern uint8_t g_input_prev;            /* previous frame's pad byte */

void gb_input_init(void);
void gb_input_frame(uint8_t pad) GB_BANKED;       /* edge state: prev = pad, pad = new */
uint8_t gb_input_pad(void);
uint8_t gb_input_prev(void);
uint8_t gb_input_new(void) GB_BANKED;             /* pad & ~prev */

/* D17 pad -> Atari PORTA (active-low stick nibble + $F0 high nibble); SELECT held = neutral. */
uint8_t gb_input_porta(uint8_t pad) GB_BANKED;
/* map variant: the same plus pad Down as stick down (NES map_frame $B8A4 path). */
uint8_t gb_input_porta_map(uint8_t pad);
uint8_t gb_input_fire(uint8_t pad) GB_BANKED;     /* 1 = A held (throttle / TRIG0) */
/* GBDK `keys` register -> the pad byte above. */
uint8_t gb_pad_from_gbdk(uint8_t keys) GB_BANKED;

#endif /* GB_GAME_INPUT_H */
