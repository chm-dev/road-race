/*
 * flow.h - game flow logic for the GB/GBC port: leg timer / leg end / race end / standings /
 * map destination write / map marks / start hour / time-of-day.
 *
 * Reference: tools/nes_flow_model.py (the ground truth, validated against the Atari RAM dumps and
 * traces), tools/nes_flow_host.py (field_place model, BCD/port mirrors) and the NES port in
 * src/nes/flow.s, race.s, map.s.  Functions here mutate the shared state (state.h, flow globals
 * below); the victims of the model functions are the Atari zero page ZP(addr) and the named
 * high-RAM globals in state.h (g_flow_*, g_stand_records).  Display-only writes of the Atari
 * routines are NOT ported: the map bitmap mark bytes, the destination marker bytes at
 * ($CC:$CB), and the display-list writes (the renderer reads the exported state instead).
 *
 * Two layers:
 *   1. the model-exact routines (gb_* names matching tools/nes_flow_model.py): byte-exact on the
 *      state they own, checked by tests/host_gb_flow.ps1 / tools/gb_host_flow.py;
 *   2. the NES state machines (race.c, map.c, standings.c, input.c) on top of them, following
 *      src/nes/race.s, map.s, stctl.s and the live Atari captures tests/data/atari_flow_s62b.json.
 *
 * Arithmetic: the 2A03 has no decimal mode; the model's NMOS 6502 decimal ADC/SBC semantics are
 * reproduced by gb_dec_adc()/gb_dec_sbc() (Bruce Clark's algorithm).  Do not use binary + fix-up
 * for these routines: the model is the reference.
 */
#ifndef GB_GAME_FLOW_H
#define GB_GAME_FLOW_H

#include <stdint.h>

/* ---- BCD / NMOS 6502 decimal primitives (nes_flow_model.dec_adc / dec_sbc) ---- */
uint8_t gb_dec_adc(uint8_t a, uint8_t b, uint8_t c, uint8_t *carry);
uint8_t gb_dec_sbc(uint8_t a, uint8_t b, uint8_t c, uint8_t *carry);
uint8_t gb_bcd_bin(uint8_t v);          /* BCD -> binary */
uint8_t gb_bin_bcd(uint8_t v);          /* binary 0..99 -> BCD */

/* ---- state owned by this module (not Atari RAM bytes) ---- */
extern uint8_t g_flow_status_idx;       /* NES g_status: index of g_flow_status_line (0..13) */
extern uint8_t g_flow_place;            /* NES g_place: leg rank 1..11, 0 = blank (before first leg) */
extern uint8_t g_flow_visited[4];       /* map marks: city c -> bit c&7 of byte c>>3 (25 bits) */
extern uint8_t g_flow_final_action;     /* last gb_final_standings_check() result (GB_FINAL_*) */

#define GB_FINAL_NONE 0
#define GB_FINAL_WAIT 1
#define GB_FINAL_COMPLETED 2
#define GB_FINAL_DISQUALIFIED 3

/* ---- hooks of gb_leg_end (the model's mark_hook / city_hook arguments) ---- */
#define GB_LEG_HOOK_MARK 0x01           /* map_mark_leg(city_to) when player game */
#define GB_LEG_HOOK_SUB8000 0x02        /* sub_8000 state writes (map entry) */
#define GB_LEG_RET_MARKED 0x01
#define GB_LEG_RET_PLAYER 0x02
#define GB_LEG_RET_AVG 0x04             /* avg_mph valid (divisor != 0) */

/* ---- status line ---- */
#define GB_STATUS_N 14
const uint8_t *gb_flow_status_text(uint8_t index);  /* 32 Atari screen codes */
const char *gb_flow_status_ascii(uint8_t index);    /* trimmed ASCII (tables_flow.c) */
uint8_t gb_set_status_line(uint8_t index);          /* copy 32 cells to g_flow_status_line; returns 0xFF */

/* ---- model-exact flow routines (call sequence: see README.md) ---- */
uint8_t gb_timer_is_zero(void);         /* $A572: $37 | $38 == 0 */
uint8_t gb_et_cap_reached(void);        /* $A527: ET 9:99:59 */
void gb_timer_tick(void);               /* $844D: one minute down (BCD), borrow to hours */
void gb_timer_out(void);                /* $A5E4 */
void gb_game_over_status(void);         /* $8145 */
uint8_t gb_avg_mph(void);               /* $848F: 1 = quotient in $BD:$BE, 0 = divisor 0 */
uint8_t gb_leg_end(uint8_t hooks);      /* $A66D; returns GB_LEG_RET_* */
uint8_t gb_race_end_check(void);        /* $B945; 1 = game over */
uint8_t gb_final_standings_check(void); /* $B7FD; returns GB_FINAL_* (sets g_flow_final_action) */
uint8_t gb_standings_rank(uint8_t route);           /* $B834 rank loop: 0..9 or 10 */
void gb_standings_insert(uint8_t route, uint8_t row); /* $81BD shift + blank record */
void gb_standings_select_route(uint8_t route);      /* $846D */
void gb_leg_miles_for(uint8_t x, uint8_t *hi, uint8_t *lo);   /* $B8EC-$B908 */
void gb_leg_timer_load(uint8_t x, uint8_t carry_min, uint8_t carry_hours,
                       uint8_t *minutes, uint8_t *hours);     /* $B90B-$B929 */
uint8_t gb_map_select_dest(uint8_t porta);          /* $B8A7-$B929; 1 = a direction matched */
uint8_t gb_status_index(void);          /* $B92C rule */
void gb_map_mark_leg(uint8_t y);        /* $8155, as the visited-city mark state */
uint8_t gb_city_visited(uint8_t city);  /* 1 = city marked visited */
void gb_visited_clear(void);
void gb_map_scroll(void);               /* map DLI: $070D += 2 every 8th frame, wrap $D4 -> $5D */
uint8_t gb_tune_step(void);             /* $A60A one tune frame; 1 = the tune is over */
void gb_new_game(uint8_t route);        /* $A3BE + $A250 state (not the pick / race end) */
void gb_sub_8000_state(void);           /* the state writes of map entry $8000 */
uint8_t gb_from_city(void);             /* sub_8000 FROM rule */
void gb_city_text(uint8_t city, uint8_t out[13]);     /* 13-cell city field */
uint8_t gb_field_place(void);           /* $84CE field_place_tbd: rank 1..11 */
void gb_et_format(void);                /* sub_7A14: ET digits -> g_flow_et_text ($0905-$090A) */
void gb_et_tick(void);                  /* clock_update: +1 ET minute (BCD) */
void gb_tod_tick(void);                 /* tod_tick $A5BF + hour $79 */
void gb_from_text_update(void);         /* gb_city_text(gb_from_city()) -> g_flow_from_text */

/* ---- standings record helpers ---- */
void gb_flow_init(void);                /* default standings -> g_stand_records, flow state clear */
void gb_standings_reset(void);          /* default standings -> g_stand_records */
const uint8_t *gb_stand_record(uint8_t route, uint8_t row);          /* 25 bytes, route 1..4 */
const uint8_t *gb_stand_default_record(uint8_t route, uint8_t row);  /* default image bytes */
/* name-entry commit: 21 glyph cells (17 name + 4 date digits) -> record row bytes 0..18 */
void gb_stand_name_commit(uint8_t route, uint8_t row, const uint8_t cells[21]);
/* records <-> the picker glyph set (0 space, 1-26 A-Z, 27-36 0-9, 37 '.', 38 '-') */
uint8_t gb_glyph_from_internal(uint8_t b);
uint8_t gb_internal_from_glyph(uint8_t g);

/* ---- text accessors for the renderer (tables_flow.c) ---- */
const char *gb_text_city_name(uint8_t city);     /* 0..26, trimmed ASCII */
const char *gb_text_status_line(uint8_t index);  /* 0..13, trimmed ASCII */
const char *gb_text_message(uint8_t index);      /* 0..15 (14 Atari lines + 2 attract lines) */
const char *gb_text_message_trim(uint8_t index);
const char *gb_text_route_name(uint8_t route);   /* 1..4 */
const char *gb_text_name_charset(void);          /* 46-char glyph set string */

#endif /* GB_GAME_FLOW_H */
