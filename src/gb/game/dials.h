/*
 * dials.h - Atari dashboard logic for the GB/GBC port (fuel burn, over-rev blink, rpm / mph
 * needle targets and steps, digits, odometer strip offsets, radar light, low fuel) and the
 * distance step.
 *
 * References: src/nes/dash.s _ds_every ($A8CA-$A98B) / _ds_distance ($AA20-$AA55) / ds_values
 * ($BA5A-$BBF8), docs/atari_disasm_a000_bfff.txt, docs/STAGE5_SPEED_RE.md, tools/atari_dials.py,
 * tools/atari_speed_model.py, tools/dash_relayout.py (unit variables gb_dv_* = the NES _ds_v_*).
 *
 * Driving-frame order (NES dash.s / road_live.s _rd_frame):
 *   ... speed, city, steer, road step ...
 *   gb_dials_every(fire);          // $A8CA-$A98B: over-rev blink, $BB22, rpm digits, fuel burn,
 *                                  //   low fuel, radar light (the NES also ticks the timer $A9C1
 *                                  //   here: flow owns the timer tick, call it at this point)
 *   if ($20 bit6) gb_pump_fill();  // pump.c: after fuel burn, as on the Atari
 *   ... geometry / markings ...
 *   gb_dials_tail();               // ds_values on the DS_PARITY frames ($2F bit7 set)
 *   ... message selection at the end of the frame (gb_msg_select, VBI side of the Atari) ...
 *
 * gb_dials_every() is the NES _ds_every without its timer-tick block and display-only sprite
 * writes; gb_dials_tail() is ds_values without the queue build.  Values match the NES dash.s
 * byte for byte (the fuel burn keeps the NES user rule: no burn while speed is 0; the Atari
 * also overwrote $AC there, the NES does not and neither does this port).
 */
#ifndef GB_GAME_DIALS_H
#define GB_GAME_DIALS_H

#include <stdint.h>

#define GB_FUEL_MAX 0x2Au          /* full tank $2A (fuel +1 per unit) */
#define GB_FUEL_MARK_RED 11u       /* fuel < 11: fuel marker red (NES DSC_MARK_RED, bottom quarter) */

/* $A8CA-$A98B: once per driving frame; fire = 1 while the trigger (pad A) is held. */
void gb_dials_every(uint8_t fire);

/* $BA5A-$BBF8: dashboard frame; returns at once unless $2F bit7 set (NES DS_PARITY). */
void gb_dials_tail(void);

/* $AA20-$AA55: BCD distance step (miles to go $39/$3A, dist_frac $6C); called by gb_city_step. */
void gb_distance_step(void);

/* Pure: fuel marker line offset = fuel >> 1 (0..$15); red when ZP($23) < GB_FUEL_MARK_RED. */
uint8_t gb_fuel_marker(void);

/* ---- display values (renderer inputs; same meaning and ranges as the NES dash.s _ds_v_*) ---- */
extern uint8_t gb_dv_rpm;      /* rpm needle position, clamped to $24 (shape = pos + 4 on the Atari) */
extern uint8_t gb_dv_mph;      /* mph needle position 0..$2B (0 = up, 11 = right, 22 = down, 33 = left) */
extern uint8_t gb_dv_blink;    /* rpm box shown: 1 = g_8F10 == $40, 0 = blink phase hidden */
extern uint8_t gb_dv_lowfuel;  /* low-fuel glyph flag: 1 = show (fuel < 8, frame_ctr bit3 clear) */
extern uint8_t gb_dv_rpm0;     /* rpm tens digit * 8  (index into the digit tables) */
extern uint8_t gb_dv_rpm1;     /* rpm units digit * 8 */
extern uint8_t gb_dv_mph0;     /* mph hundreds digit * 8 */
extern uint8_t gb_dv_mph1;     /* mph tens digit * 8 */
extern uint8_t gb_dv_mph2;     /* mph units digit * 8 */
extern uint8_t gb_dv_odo0;     /* odometer hundreds strip offset */
extern uint8_t gb_dv_odo1;     /* odometer tens strip offset */
extern uint8_t gb_dv_odo2;     /* odometer units strip offset */
extern uint8_t gb_dv_odo3;     /* odometer tenths strip offset */
extern uint8_t gb_dv_timer0;   /* timer digit * 8: timer_hi high nibble */
extern uint8_t gb_dv_timer1;   /* timer_hi low nibble */
extern uint8_t gb_dv_timer2;   /* timer_lo high nibble */
extern uint8_t gb_dv_timer3;   /* timer_lo low nibble */

#endif /* GB_GAME_DIALS_H */
