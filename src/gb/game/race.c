/*
 * race.c - NES race.s / flow.s state machine.  See race.h.
 */
#pragma bank 10
#include "state.h"
#include "flow.h"
#include "race.h"
#include "map.h"
#include "input.h"

uint8_t g_flow_prerace;
uint8_t g_flow_clk_rep;
uint8_t g_flow_tx_dirty;
uint8_t g_flow_map_req;
uint8_t g_flow_leg_req;
uint8_t g_flow_newgame;
uint8_t g_flow_screen;
uint8_t g_flow_reset_req;
uint8_t g_flow_dfrom_city;
uint8_t g_flow_dto_city;

void gb_race_state_init(void)
{
    g_flow_prerace = 0;
    g_flow_clk_rep = 0;
    g_flow_tx_dirty = 0;
    g_flow_map_req = 0;
    g_flow_leg_req = 0;
    g_flow_newgame = 0;
    g_flow_screen = 0;
    g_flow_reset_req = 0;
    g_flow_dfrom_city = 0;
    g_flow_dto_city = 0;
}

/* =====================================================================================================
 * new game (NES race_new_game + model new_game)
 * ===================================================================================================== */
void gb_race_new_game(uint8_t route)
{
    ZP(0x14) = 0;                       /* warm_start clears the zero page; NES clears g_14 */
    g_flow_place = 0;
    g_map_pick = 0;
    g_flow_newgame = 0;
    g_flow_screen = 0;
    ZP(0xAE) = 0;
    gb_new_game(route);                 /* model new_game: state, route, marks, sub_8000, message */
    g_flow_status_idx = 1;
    g_flow_prerace = 1;
    g_flow_clk_rep = 0;
    g_flow_tx_dirty = 1;
    g_flow_map_req = 1;
    g_map_pend = 1;
    g_flow_leg_req = 0;
    g_flow_dfrom_city = ZP(0x3C);
    g_flow_dto_city = ZP(0x3D);
    gb_from_text_update();
}

/* =====================================================================================================
 * starting hour
 * ===================================================================================================== */
void gb_race_clk_input(uint8_t pad, uint8_t prev)
{
    (void)prev;
    if (!g_flow_prerace) {
        return;
    }
    if (!(pad & GB_PAD_SELECT)) {
        g_flow_clk_rep = 0;
        return;
    }
    g_flow_clk_rep--;
    if (g_flow_clk_rep & 0x80) {
        g_flow_clk_rep = 48;
        ZP(0x79) = (uint8_t)((ZP(0x79) - 1) & 0x0F);
        g_flow_status_idx = 3;
        gb_set_status_line(3);
        g_flow_tx_dirty = 1;
    }
}

void gb_race_clk_input_gb(uint8_t pad, uint8_t prev)
{
    uint8_t dir;
    (void)prev;
    if (!g_flow_prerace) {
        return;
    }
    dir = (uint8_t)(pad & (GB_PAD_LEFT | GB_PAD_RIGHT));
    if (!(pad & GB_PAD_SELECT) || dir == 0 || dir == (GB_PAD_LEFT | GB_PAD_RIGHT)) {
        g_flow_clk_rep = 0;
        return;
    }
    g_flow_clk_rep--;
    if (g_flow_clk_rep & 0x80) {
        g_flow_clk_rep = 48;
        if (dir & GB_PAD_RIGHT) {
            ZP(0x79) = (uint8_t)((ZP(0x79) - 1) & 0x0F);    /* Atari OPTION direction: later */
        } else {
            ZP(0x79) = (uint8_t)((ZP(0x79) + 1) & 0x0F);    /* GB convenience: earlier */
        }
        g_flow_status_idx = 3;
        gb_set_status_line(3);
        g_flow_tx_dirty = 1;
    }
}

void gb_race_clk_start(void)
{
    if (!g_flow_prerace) {
        return;
    }
    g_flow_prerace = 0;
    ZP(0x71) = 0;
    ZP(0x72) = 0;
    ZP(0x73) = 0;
    ZP(0x74) = 0xFF;
    ZP(0x75) = (uint8_t)(ZP(0x79) << 2);
}

/* =====================================================================================================
 * tune counter / timer check / timer tick
 * ===================================================================================================== */
uint8_t gb_race_tune(void)
{
    if (ZP(0x5D) == 0) {
        return 0;
    }
    if (!gb_tune_step()) {
        return 0;
    }
    gb_map_leg_end();                   /* Atari leg_end tail -> map; sets pending + default pick */
    return 1;
}

uint8_t gb_flow_timer_check(void) GB_BANKED
{
    if (!gb_attract_active()) {
        if ((ZP(0x5C) & 0x80) && ZP(0x5D) == 0) {
            if (gb_et_cap_reached()) {
                gb_timer_out();
                return GB_TIMER_EV_TIMEOUT;
            }
            if ((ZP(0x02) & 0x1F) == 0) {
                gb_et_tick();
            }
        }
        if (gb_timer_is_zero()) {
            gb_timer_out();
            return GB_TIMER_EV_TIMEOUT;
        }
    }
    gb_tod_tick();
    if (gb_race_tune()) {
        return GB_TIMER_EV_LEGEND;
    }
    return GB_TIMER_EV_NONE;
}

uint8_t gb_drive_timer_tick(void) GB_BANKED
{
    if (g_map_pend || ZP(0x5D)) {
        return 0;
    }
    if (!(ZP(0x5C) & 0x80)) {
        return 0;
    }
    if (ZP(0x37) == 0 && ZP(0x38) == 0) {
        return 0;
    }
    if (ZP(0x02) & 0x1F) {
        return 0;
    }
    gb_timer_tick();
    return 1;
}

uint8_t gb_flow_frozen(void) GB_BANKED
{
    return (uint8_t)(g_map_pend || ZP(0x5D) != 0);
}

/* =====================================================================================================
 * race end
 * ===================================================================================================== */
void gb_race_end(void)
{
    uint8_t old_status;
    uint8_t over;
    uint8_t from;
    uint8_t to;
    old_status = g_flow_status_idx;
    over = gb_race_end_check();         /* model: C6/B1/CB, TO text, game over/status line 6 */
    if (g_flow_status_idx != old_status) {
        g_flow_tx_dirty = 1;
    }
    from = gb_from_city();
    if (over) {
        to = (uint8_t)(((uint8_t)(ZP(0x35) << 1) != 0) ? ZP(0x3C) : 0x1A);
    } else {
        to = ZP(0x3D);
    }
    if (from != g_flow_dfrom_city || to != g_flow_dto_city) {
        g_flow_tx_dirty = 1;
    }
    g_flow_dfrom_city = from;
    g_flow_dto_city = to;
    gb_from_text_update();
}

/* =====================================================================================================
 * map frame: status scroll + final standings hand-over (NES race_map_frame, Atari wait/rank)
 * ===================================================================================================== */
uint8_t gb_race_map_frame(void)
{
    uint8_t act;
    gb_map_scroll();
    if (g_flow_screen) {
        return 0;
    }
    if (ZP(0x5C) & 0x80) {
        return 0;
    }
    if (g_flow_msg < 0x7A) {
        return 0;
    }
    gb_et_format();
    act = gb_final_standings_check();
    if (act == GB_FINAL_COMPLETED || act == GB_FINAL_DISQUALIFIED) {
        g_flow_screen = 1;
        return 1;
    }
    return 0;
}
