/*
 * map.h - NES map.s state machine: destination pending frames, map pick countdown, leg start on
 * the A edge, leg end (pending + default pick), attract demo, pause menu, and the flow boot.
 *
 * Reference: src/nes/map.s (map_reset, map_boot, map_frame, map_leg_end, map_select, demo_*,
 * pause_frame), src/nes/road_live.s (rd_placeholder, _rd_reset, _rd_frame).
 *
 * The platform calls gb_map_frame() once per frame while the map/standings/route-view screens
 * are up (g_map_pend != 0).  It returns GB_MAP_LEG_START when the A edge started a leg; the
 * platform then runs its leg-start state init (road/traffic/city/dashboard) and clears
 * g_flow_leg_req.  When g_map_pend == 0 the next frame is a driving frame.
 */
#ifndef GB_GAME_MAP_H
#define GB_GAME_MAP_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


/* map state (NES map.s BSS) */
extern uint8_t g_map_pend;              /* 1 = destination pending: the map is shown, car frozen */
extern uint8_t g_map_pick;              /* 1 = a stick direction picked a destination */
extern uint8_t g_map_c9;                /* Atari $C9: pick countdown 7..0, stick read when it goes negative */

/* attract demo state (NES map.s _rd_demo / dm_prev / dm_hour) */
extern uint8_t g_flow_demo;             /* 0 off, 2 boot (leg not started), 1 driving */
extern uint8_t g_flow_demo_prev;        /* real pad of the previous demo frame */
extern uint8_t g_flow_demo_hour;        /* $79 at demo_boot */
extern uint8_t g_flow_demo_pad;         /* synthetic pad of the last demo frame */

/* pause menu (NES map.s pz_sel / pz_tick; rd_paused) */
extern uint8_t g_pause_active;
extern uint8_t g_pause_sel;             /* 0 RESUME, 1 EXIT */
extern uint8_t g_pause_tick;            /* flash counter */

#define GB_MAP_LEG_START 1
#define GB_PAUSE_ACTIVE 0x01
#define GB_PAUSE_EXIT 0x02

void gb_map_state_init(void);
void gb_flow_boot(void) GB_BANKED;                /* flow-owned state only; see README.md for the full boot */
void gb_map_reset(void);                /* route 1, pending, no destination */
void gb_map_boot(void);                 /* default pick ($07) + race end */
void gb_map_new_game(void);             /* race_new_game(g_flow_route) + map_boot */
uint8_t gb_map_select(uint8_t porta);   /* wrapper around gb_map_select_dest: pick, msg, beep, status */
void gb_map_leg_end(void);              /* leg end + pending + default pick (tune end / test hook) */
uint8_t gb_map_frame(uint8_t pad, uint8_t prev) GB_BANKED;   /* one map/pending frame; GB_MAP_LEG_START = leg started */

/* attract demo: gb_attract_frame returns the synthetic pad to use for this frame (the real pad
 * when the demo is not active).  On the exit frame it sets g_flow_newgame/g_map_pend and the
 * platform should call gb_map_frame() for the same frame. */
void gb_attract_boot(void) GB_BANKED;
uint8_t gb_attract_frame(uint8_t pad) GB_BANKED;
/* gb_attract_active: plain for same-bank callers (race.c gb_flow_timer_check, bank 10);
 * gb_attract_active_b: GB_BANKED wrapper for callers in other banks (gb_game_main, bank 14) */
uint8_t gb_attract_active(void);
uint8_t gb_attract_active_b(void) GB_BANKED;

/* pause menu, called once per driving frame before the driving logic.  Returns 0 nothing/resumed,
 * GB_PAUSE_ACTIVE while the menu is up (skip the driving logic), GB_PAUSE_EXIT on EXIT (soft reset;
 * g_flow_reset_req is set). */
uint8_t gb_pause_frame(uint8_t pad, uint8_t prev) GB_BANKED;

#endif /* GB_GAME_MAP_H */
