/*
 * pump.h - Atari gas-station pump: pump_fill ($A98E-$A9C1), pump_entry ($B3CA-$B40E) and the VBI
 * beep countdown part ($BDCD-$BDD6), ported to C for the GB/GBC port.
 *
 * Reference: tools/atari_pump_model.py (pump_fill, pump_entry, entry_effect, beep_vbi), src/nes/pump.s.
 * car_dead_check and overrev_reset_stopped are not here: they belong to the speed code
 * (speed.c gb_speed_body).  The caller decides the call sites exactly as the Atari does:
 *   gb_pump_fill()  every driving frame after the dashboard work ($A98E), and only while
 *                   $20 bit6 (the function tests it itself, cheap);
 *   gb_pump_entry() from the roadside placement on placement frames with $5D = 0 (the caller
 *                   skips it on tune frames, as the Atari's $B282 does).
 */
#ifndef GB_GAME_PUMP_H
#define GB_GAME_PUMP_H

#include <stdint.h>

void gb_pump_fill(void);
uint8_t gb_pump_entry(void);         /* 1 = the car entered the pump (pump_entry fired) */
void gb_beep_tick(void);             /* VBI beep countdown $BDCD, once per frame */

#endif
