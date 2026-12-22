/*
 * standings.h - NES stctl.s state machine: final standings screen, name-entry picker, route view
 * and the "PRESS START TO EXIT" / lock / arm input rules.  Records and rank are in flow.c.
 *
 * Reference: src/nes/stctl.s, src/nes/standings.s (string/record data only), src/nes/race.s
 * (race_map_frame -> g_screen = 1), docs/STAGE6_RACE_END_BUILD.md sections 9-12.
 * The renderer reads the globals below: g_stand_name (21 glyph cells: 17 name + 4 date digits),
 * g_stand_cur (0..20, 21 done), g_stand_ch (glyph shown), g_stand_phase, g_stand_view,
 * g_stand_dirty, g_stand_lock, g_stand_arm, g_flow_screen (race.h) and the records
 * (gb_stand_record()).
 */
#ifndef GB_GAME_STANDINGS_H
#define GB_GAME_STANDINGS_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


#define GB_STAND_NAME_CELLS 17
#define GB_STAND_CELLS 21

extern uint8_t g_stand_name[GB_STAND_CELLS];  /* NES glyph codes (tables_flow.c CHARS) */
extern uint8_t g_stand_cur;                   /* cell 0..20; 21 = done */
extern uint8_t g_stand_ch;                    /* glyph the picker shows */
extern uint8_t g_stand_touch;                 /* picker moved on this cell */
extern uint8_t g_stand_phase;                 /* 0 entry; 1,2 prompt rows to draw; 3 wait release; 4 wait press */
extern uint8_t g_stand_view;                  /* route shown by the route view, 1-4 */
extern uint8_t g_stand_dirty;                 /* name/date cells changed */
extern uint8_t g_stand_lock;                  /* no input until all buttons are up */
extern uint8_t g_stand_arm;                   /* the map has seen START up */

void gb_stand_state_init(void);
/* race_map_frame has just set g_flow_screen = 1: open the final standings (clears the picker,
 * date placeholders 44 'm' 45 'd', phase = g_AE < 10 ? 0 : 3; inserts the player record once
 * when the race was completed and g_AE < 10). */
void gb_stand_open_final(void);
/* the map's input part: returns 1 = no map input this frame (lock, or START opened the view). */
uint8_t gb_stand_map_input(uint8_t pad, uint8_t prev);
/* one frame with g_flow_screen != 0 (final standings or route view). */
void gb_stand_screen_frame(uint8_t pad, uint8_t prev);
/* renderer handshake: the prompt rows of the current st_phase (1, 2) have been written. */
void gb_stand_prompt_drawn(void) GB_BANKED;

#endif /* GB_GAME_STANDINGS_H */
