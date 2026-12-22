/*
 * collision.h - Atari collision decision ($A319-$A39E), the two input_hold decrements' second part
 * ($A33B) and the skid tick ($A5AD-$A5BD), ported to C for the GB/GBC port.
 *
 * Reference: tools/atari_collision_model.py decision()/skid_tick(), docs/STAGE5_COLLISION_RE.md,
 * src/nes/coll.s.  The Atari's two overlap latches are inputs: $0F = P1PL (car P1 against traffic,
 * bit 0 = hit) and $10 bit 0 = M0PL|M3PL (roadside object's outer missiles against P0).  The GB port
 * computes those latches itself (collision geometry is a separate module); this file only holds the
 * consequence decision the original makes from them.
 */
#ifndef GB_GAME_COLLISION_H
#define GB_GAME_COLLISION_H

#include <stdint.h>

/* $A319-$A39E.  Inputs in the shared zero page: $3E $10 $0F $69 $21 $7B $11 $32 $0F $17 $15 $6D
 * $5F $A9 $AA $1F, and g_BDB6 (police-lights SMC byte).  Outputs: $69 $5F $1F $15 $11 $A9, g_BDB6.
 * The caller sets $A9 = $AA = $5F before the call, as the Atari does. */
void gb_coll_decision(void);

/* $A5AD-$A5BD: skid countdown, once per frame after the decision. */
void gb_skid_tick(void);

/* $A288-$A28E: input_hold pre-decrement (the Atari drive_input does this before $A33B's second
 * decrement when a latch is held).  Returns the decremented value without storing it. */
uint8_t gb_input_hold_pre(uint8_t hold);

#endif /* GB_GAME_COLLISION_H */
