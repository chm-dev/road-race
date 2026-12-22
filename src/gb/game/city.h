/*
 * city.h - Atari city approach / skyline / distance logic for the GB/GBC port.
 *
 *   gb_city_step       $A9C1, $A9D7-$AACE (NES city.s _rd_city): player-game gate, city_near, the
 *                      horizon -> skyline switch, arrival, distance snapshot, distance step
 *                      ($AA20-$AA55, gb_distance_step in dials.c), gas_due_check ($AA56-$AA7A) and
 *                      the skyline rise ($AA7C-$AACE).  The NES calls it before steer_input.
 *   gb_city_colours    VBI $BE70-$BECB (NES _rd_city_col): while $33 != 8 the horizon colours are
 *                      the destination city's (fog terrain $0E: $04 x 3; night = ground colour $42
 *                      0 or 6: tab_45DD/45F6/460F; else day tab_4592/45AB/45C4).  Inputs/outputs
 *                      are the normal horizon COLPF0/1/2 the renderer's colour code computed.
 *   gb_horizon_w0      the skyline window start of the NES _rd_sky: w0 = 4*(LMS & $7FF) + 12 - fine
 *                      (LMS = g_hzlo/g_hzhi = $0A0F/$0A10, fine = $07); pure function of the state.
 *
 * The Atari timer tick $A9C1-$A9D4 (sub_844D) that sits in front of this code is owned by the
 * flow module and is NOT here; the caller runs it first.  The display list skyline rows
 * (sub_7af8 / skyline_rows) are renderer state.  demo != 0 = the NES _rd_demo attract frame: the
 * whole city step is skipped (the NES _rd_frame skips _rd_city while _rd_demo is set, the Atari
 * gate is player_game bit7, which is the same check inside here).
 */
#ifndef GB_GAME_CITY_H
#define GB_GAME_CITY_H

#include <stdint.h>

void gb_city_step(uint8_t demo);

/* Pure horizon colour selector: pf0, pf1, pf2 hold the normal COLPF0/1/2 in and the city's out. */
void gb_city_colours(uint8_t *pf0, uint8_t *pf1, uint8_t *pf2);

/* Pure: horizon window start (renderer's _rd_sky w0), 16-bit. */
uint16_t gb_horizon_w0(void);

#endif /* GB_GAME_CITY_H */
