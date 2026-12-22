/*
 * race.h - NES race.s state machine on top of flow.c (tune counter, new game, race end, map frame
 * scroll + final-standings hand-over, START-hour clock) and the per-driving-frame flow calls.
 *
 * Reference: src/nes/race.s, flow.s, road_live.s (_rd_frame), src/nes/dash.s (timer countdown).
 * The model-exact routines live in flow.c (gb_*); these wrappers add the NES UI/state bytes and
 * the transitions the model does not cover.  Platform call order: README.md.
 */
#ifndef GB_GAME_RACE_H
#define GB_GAME_RACE_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


/* NES flow/race state globals (bytes the NES port keeps outside the Atari zero page) */
extern uint8_t g_flow_prerace;          /* 1 = no leg driven yet: SELECT+Left/Right picks the start hour */
extern uint8_t g_flow_clk_rep;          /* start-hour repeat countdown (Atari console_debounce $4A) */
extern uint8_t g_flow_tx_dirty;         /* text/state changed: renderer should redraw the map text */
extern uint8_t g_flow_map_req;          /* upload the map/standings screen before the next frame */
extern uint8_t g_flow_leg_req;          /* platform: start the leg (display off, leg state init) */
extern uint8_t g_flow_newgame;          /* request: next map frame runs map_new_game */
extern uint8_t g_flow_screen;           /* 0 map, 1 final standings, 2 route view */
extern uint8_t g_flow_reset_req;        /* platform: soft reset to attract (pause EXIT / final START) */
extern uint8_t g_flow_dfrom_city;       /* city shown as FROM (renderer) */
extern uint8_t g_flow_dto_city;         /* city shown as TO (renderer) */

void gb_race_state_init(void);
void gb_race_new_game(uint8_t route);   /* NES race_new_game: model new_game + the NES resets */
void gb_race_clk_input(uint8_t pad, uint8_t prev);      /* NES SELECT-only clk_input */
void gb_race_clk_input_gb(uint8_t pad, uint8_t prev);   /* GB D17: SELECT + Left/Right */
void gb_race_clk_start(void);           /* first leg of the game starts: ET=0, tod=hour*4 */
uint8_t gb_race_tune(void);             /* one tune frame; 1 = tune over (leg end ran) */
void gb_race_end(void);                 /* NES race_end: model race_end_check + FROM/TO text */
uint8_t gb_race_map_frame(void);        /* NES race_map_frame: scroll + final standings; 1 = due */

/* flow_timer_check (NES mode 3): ET clock + cap, timer zero -> timer_out, tod, tune step.
 * Returns GB_TIMER_EV_*; on a driving frame call before the state changers and skip them when
 * gb_flow_frozen() (map pending or tune). */
#define GB_TIMER_EV_NONE 0
#define GB_TIMER_EV_TIMEOUT 1
#define GB_TIMER_EV_LEGEND 2
uint8_t gb_flow_timer_check(void) GB_BANKED;

/* Dashboard sub_844D countdown, gated as the NES dash.s (_ds_every): not pending, not tune,
 * player game, timer != 0, frame_ctr & $1F == 0.  Returns 1 when it decremented. */
uint8_t gb_drive_timer_tick(void) GB_BANKED;

/* NES _rd_frz = map pending | tune ($5D).  The driving logic must skip its state changers while
 * this is non-zero (the render tail still runs). */
uint8_t gb_flow_frozen(void) GB_BANKED;

#endif /* GB_GAME_RACE_H */
