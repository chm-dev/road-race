/*
 * steer.h - Atari steer_input ($AADC-$AC74) including the view / horizon scroll (view_scroll
 * $AB9C-$AC23), ported to C for the GB/GBC port.
 *
 * Reference: src/nes/road_live.s steer_input / view_scroll / sub_93AD (the NES carries it over
 * line by line), docs/atari_disasm_a000_bfff.txt $AADC-$AC74, tools/atari_steer_model.py (the
 * lateral step only).  speed.c's gb_steer_lateral() implements the model's lateral part and stays
 * the host-checked lateral function; gb_steer_input() is the complete routine the driving frame
 * calls once per frame (before road geometry):
 *
 *   in:  porta (active-low PORTA stick nibble: bit0 up, bit1 down, bit2 left, bit3 right)
 *        demo  = 1 on attract frames (NES _rd_demo: follow the road on curves too)
 *   out: $A4 ($28 | ~porta), $A9 curve push, $A8 steer step, $AB half step, $29 car_lateral,
 *        $6D view_x, $07 horizon fine scroll (0..7), $0A0F/$0A10 horizon LMS (g_hzlo/g_hzhi),
 *        $31 horizon object x, $5A rng_lo (INC on the no-steer player path).
 *
 * The Atari runs this after the city / distance code and before the curve state is used; the $34
 * city_near bit stops the horizon wrap, $0A10 >= $24 (skyline up) stops the horizon scroll at the
 * road edges, $5D tune frames skip the curve push.  $A7/$A8/$A9/$AA/$AB are Atari work-area
 * scratch written exactly as the listing does.
 */
#ifndef GB_GAME_STEER_H
#define GB_GAME_STEER_H

#include <stdint.h>

/* $AADC-$AC74 (steer_input + view_scroll; falls into police_hold at $AC77 = the caller's
 * gb_traffic_object_step / police_hold, as on the NES). */
void gb_steer_input(uint8_t porta, uint8_t demo);

#endif /* GB_GAME_STEER_H */
