/*
 * speed.h - Atari speed / throttle / coast / brake / gear / off-road / over-rev logic and the
 * steering lateral step / car x, ported to C for the GB/GBC port.
 *
 * Reference: tools/atari_speed_model.py (frame, auto_gear, offroad_gate, _throttle, _coast_or_brake,
 * _brake_path), tools/atari_steer_model.py (lateral_step), src/nes/speed.s (_rd_speed, _rd_car_x).
 * One call of gb_speed_frame() is the Atari speed code of one driving logic frame; it mutates the
 * shared zero page (state.h) and returns nothing.  The collision decision ($A319-$A39E) and the
 * skid tick ($A5AD) are NOT part of this module: the caller runs gb_speed_head(), then the
 * collision / skid code, then gb_speed_body() (the model's optional `dec` block); without
 * collisions gb_speed_frame() = head + body.
 */
#ifndef GB_GAME_SPEED_H
#define GB_GAME_SPEED_H

#include <stdint.h>

/* $A2E7-$A317 speed_update head: off-road flag $25 (|$3F-$26| >= $29) and stick_bits $CA. */
void gb_speed_head(uint8_t porta);

/* $A578-$A906: dead check, rpm $AC, throttle/coast/brake/push/shift/off-road, clamp, over-rev,
 * rpm needle target $BB22 and the over-rev blink byte $8F10. */
void gb_speed_body(uint8_t porta, uint8_t fire);

/* head + body without a collision decision (host vectors, attract or simple callers). */
void gb_speed_frame(uint8_t porta, uint8_t fire);

/* $B177-$B1D8: car x $3F from lateral $29, clamp $38..$B8, steering mask $27 (reads porta). */
void gb_car_x(uint8_t porta);

/* $AADC lateral part: the per-frame change of $29 (model atari_steer_model.lateral_step).  The
 * Atari's view scroll / horizon scroll part of steer_input lives in the renderer side. */
void gb_steer_lateral(uint8_t porta);

/* Atari PORTA stick-0 nibble (active low), from a GB d-pad state.  GB pad bits: 0 right, 1 left,
 * 2 up, 3 down (1 = pressed). */
uint8_t gb_porta_from_pad(uint8_t pad);

#endif /* GB_GAME_SPEED_H */
