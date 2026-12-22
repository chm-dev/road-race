/*
 * map.c - NES map.s state machine.  See map.h.
 */
#pragma bank 10
#include "state.h"
#include "flow.h"
#include "race.h"
#include "map.h"
#include "standings.h"
#include "input.h"

uint8_t g_map_pend;
uint8_t g_map_pick;
uint8_t g_map_c9;

uint8_t g_flow_demo;
uint8_t g_flow_demo_prev;
uint8_t g_flow_demo_hour;
uint8_t g_flow_demo_pad;

uint8_t g_pause_active;
uint8_t g_pause_sel;
uint8_t g_pause_tick;

/* start speeds of gears 0-2 while the attract driver shifts up (map.s dm_cap) */
static const uint8_t dm_cap[3] = { 0x0F, 0x1F, 0x3F };

void gb_map_state_init(void)
{
    g_map_pend = 0;
    g_map_pick = 0;
    g_map_c9 = 0;
    g_flow_demo = 0;
    g_flow_demo_prev = 0;
    g_flow_demo_hour = 0;
    g_flow_demo_pad = 0;
    g_pause_active = 0;
    g_pause_sel = 0;
    g_pause_tick = 0;
}

void gb_map_reset(void)
{
    g_flow_route = 1;
    g_map_pend = 1;
    g_map_pick = 0;
    g_map_c9 = 0;
    ZP(0xAD) = 0;
}

void gb_map_boot(void)
{
    gb_map_select(0x07);
    gb_race_end();
}

void gb_map_new_game(void)
{
    gb_race_new_game(g_flow_route);
    gb_map_boot();
}

uint8_t gb_map_select(uint8_t porta)
{
    uint8_t old_ad;
    uint8_t old_to;
    uint8_t idx;
    old_ad = ZP(0xAD);
    old_to = ZP(0x3D);
    if (!gb_map_select_dest(porta)) {
        return 0;
    }
    g_map_pick = 1;
    if (ZP(0xAD) != old_ad) {           /* a new destination: scroll reset + pick beep */
        g_flow_msg = 0x5D;
        ZP(0x03) = 2;
    }
    if (ZP(0x3D) != old_to) {
        g_flow_tx_dirty = 1;
    }
    idx = gb_status_index();
    if (idx != g_flow_status_idx) {
        g_flow_status_idx = idx;
        g_flow_tx_dirty = 1;
    }
    gb_set_status_line(idx);            /* Atari B93F: the status line text always follows the pick */
    return 1;
}

void gb_map_leg_end(void)
{
    uint8_t ret;
    ret = gb_leg_end((uint8_t)(GB_LEG_HOOK_MARK | GB_LEG_HOOK_SUB8000));
    if (ret & GB_LEG_RET_PLAYER) {
        g_flow_place = gb_field_place();
    }
    g_map_pend = 1;
    g_flow_map_req = 1;
    g_map_pick = 0;
    g_map_c9 = 0;
    g_flow_msg = 0x5D;
    gb_map_boot();                      /* Atari $A6CD: default pick + race end */
}

uint8_t gb_map_frame(uint8_t pad, uint8_t prev) GB_BANKED
{
    uint8_t select_held;
    uint8_t c;
    select_held = (uint8_t)(pad & GB_PAD_SELECT);

    if (g_flow_newgame) {
        gb_map_new_game();
        return 0;
    }
    if (g_flow_screen) {
        gb_stand_screen_frame(pad, prev);
        return 0;
    }
    gb_race_map_frame();                /* status scroll + final standings due */
    if (g_flow_screen) {
        gb_stand_open_final();
        return 0;
    }
    if (gb_stand_map_input(pad, prev)) {
        return 0;                       /* locked buttons or START opened the route view */
    }
    gb_race_clk_input_gb(pad, prev);
    if (!(select_held && g_flow_prerace)) {
        if ((ZP(0x5C) & 0x80) && (pad & GB_PAD_A) && !(prev & GB_PAD_A) && g_map_pick) {
            g_map_pend = 0;
            gb_race_clk_start();
            g_flow_place = 11;          /* Atari $BA32: the 11TH PLACE template at every leg start */
            g_flow_leg_req = 1;
            return GB_MAP_LEG_START;
        }
    }
    if (g_flow_screen || g_stand_lock) {
        return 0;
    }
    if (select_held && g_flow_prerace) {
        return 0;                       /* GB D17: SELECT+Left/Right picks the hour, stick neutral */
    }
    c = (uint8_t)(g_map_c9 - 1);
    if (!(c & 0x80)) {
        g_map_c9 = c;
        return 0;
    }
    g_map_c9 = 7;
    gb_map_select(gb_input_porta_map(pad));
    gb_race_end();
    return 0;
}

/* =====================================================================================================
 * attract demo
 * ===================================================================================================== */
void gb_attract_boot(void) GB_BANKED
{
    g_flow_demo = 2;                    /* the leg is not started yet */
    g_flow_demo_prev = 0xFF;            /* a button held at power-on must be released first */
    g_flow_demo_hour = ZP(0x79);
    g_flow_demo_pad = 0xFF;
    g_map_pend = 0;
    g_flow_map_req = 0;
}

uint8_t gb_attract_active(void)
{
    return (uint8_t)(g_flow_demo != 0);
}

/* banked wrapper for callers outside bank 10 (gb_game_main); same-bank callers use the plain
 * gb_attract_active() directly and skip the bcall trampoline */
uint8_t gb_attract_active_b(void) GB_BANKED
{
    return gb_attract_active();
}

uint8_t gb_attract_frame(uint8_t pad) GB_BANKED
{
    uint8_t syn;
    uint8_t gear;
    uint8_t up;

    if (g_flow_demo == 0) {
        return pad;
    }
    if (g_flow_demo == 2) {             /* first frame */
        g_flow_demo = 1;
        g_flow_leg_req = 1;
    }
    if (((uint8_t)~g_flow_demo_prev & pad) & 0xF0) {    /* A B SELECT START: leave the demo */
        g_flow_demo = 0;
        g_flow_leg_req = 0;
        ZP(0x79) = g_flow_demo_hour;
        g_flow_newgame = 1;
        g_map_pend = 1;
        g_flow_map_req = 1;
        g_stand_lock = 1;               /* the map waits for the release */
        g_flow_demo_prev = pad;
        g_flow_demo_pad = pad;
        return pad;
    }
    g_flow_demo_prev = pad;
    /* hold the car alive: no police, no dead engine, full tank, clock and distance left */
    ZP(0x15) = 0;
    ZP(0x17) = 0;
    ZP(0x19) = 0;
    ZP(0x1B) = 0;
    ZP(0x37) = 0;
    ZP(0x38) = 0;
    ZP(0x39) = 0;
    ZP(0x3A) = 0;
    ZP(0x6C) = 0;
    ZP(0x27) = 0;
    ZP(0x29) = 0;
    ZP(0x76) = 50;                      /* DEMO_TRAFFIC: other cars 100 mph */
    ZP(0x23) = 0x2A;
    syn = 0;
    gear = ZP(0x1F);
    up = 0;
    if (gear != 0 && ZP(0x5F) < dm_cap[gear - 1]) {
        ZP(0x1F) = (uint8_t)(gear - 1); /* lugging after a crash: one gear down, then gas */
    } else if (gear < 3 && ZP(0x5F) >= dm_cap[gear] && ZP(0x12) == 0) {
        syn = GB_PAD_UP;               /* exactly up (fire released): shift up */
        up = 1;
    }
    if (!up && ZP(0x5F) < 71) {         /* DEMO_SPEED = 71 (142 mph) */
        syn = GB_PAD_A;
    }
    g_flow_demo_pad = syn;
    return syn;
}

/* =====================================================================================================
 * pause menu (NES addition from map.s)
 * ===================================================================================================== */
uint8_t gb_pause_frame(uint8_t pad, uint8_t prev) GB_BANKED
{
    uint8_t newp;
    g_pause_tick++;
    newp = (uint8_t)((uint8_t)~prev & pad);
    if (!g_pause_active) {
        if (pad & GB_PAD_SELECT) {
            return 0;
        }
        if (!(newp & GB_PAD_START)) {
            return 0;
        }
        if (g_map_pend || ZP(0x5D)) {
            return 0;
        }
        g_pause_sel = 0;
        g_pause_active = 1;
        return GB_PAUSE_ACTIVE;
    }
    if (newp & (GB_PAD_UP | GB_PAD_LEFT)) {
        g_pause_sel = 0;
    }
    if (newp & (GB_PAD_DOWN | GB_PAD_RIGHT)) {
        g_pause_sel = 1;
    }
    if (newp & GB_PAD_SELECT) {
        g_pause_sel ^= 1;
    }
    if (newp & GB_PAD_B) {
        g_pause_active = 0;             /* resume */
        return 0;
    }
    if (newp & (GB_PAD_START | GB_PAD_A)) {
        if (g_pause_sel == 0) {
            g_pause_active = 0;
            return 0;
        }
        g_flow_reset_req = 1;           /* EXIT = soft reset to attract */
        g_pause_active = 0;
        return GB_PAUSE_EXIT;
    }
    return GB_PAUSE_ACTIVE;
}

/* =====================================================================================================
 * flow boot (convenience): flow state only; the platform's ZP boot state must be set first
 * ===================================================================================================== */
void gb_flow_boot(void) GB_BANKED
{
    gb_flow_init();
    gb_input_init();
    gb_race_state_init();
    gb_map_state_init();
    gb_stand_state_init();
    gb_map_reset();
    gb_map_new_game();                  /* route 1 new game + default pick + race end */
    gb_attract_boot();
}
