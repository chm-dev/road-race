/*
 * standings.c - NES stctl.s state machine (final standings, name-entry picker, route view).
 * See standings.h.
 */
#pragma bank 10
#include "state.h"
#include "flow.h"
#include "race.h"
#include "standings.h"
#include "input.h"
#include "tables_flow.h"

uint8_t g_stand_name[GB_STAND_CELLS];
uint8_t g_stand_cur;
uint8_t g_stand_ch;
uint8_t g_stand_touch;
uint8_t g_stand_phase;
uint8_t g_stand_view;
uint8_t g_stand_dirty;
uint8_t g_stand_lock;
uint8_t g_stand_arm;

void gb_stand_state_init(void)
{
    uint8_t i;
    for (i = 0; i < GB_STAND_CELLS; i++) {
        g_stand_name[i] = 0;
    }
    g_stand_cur = 0;
    g_stand_ch = 0;
    g_stand_touch = 0;
    g_stand_phase = 0;
    g_stand_view = 0;
    g_stand_dirty = 0;
    g_stand_lock = 0;
    g_stand_arm = 0;
}

static void stand_redraw(void)
{
    g_flow_map_req = 1;
    g_stand_lock = 1;
    g_stand_dirty = 1;
}

void gb_stand_open_final(void)
{
    uint8_t i;
    for (i = 0; i < GB_STAND_CELLS; i++) {
        g_stand_name[i] = 0;
    }
    g_stand_cur = 0;
    g_stand_ch = 0;
    g_stand_touch = 0;
    g_stand_name[17] = GB_NAME_GLYPH_M;
    g_stand_name[18] = GB_NAME_GLYPH_M;
    g_stand_name[19] = GB_NAME_GLYPH_D;
    g_stand_name[20] = GB_NAME_GLYPH_D;
    g_stand_phase = (ZP(0xAE) < 10) ? 0 : 3;
    if (g_flow_final_action == GB_FINAL_COMPLETED && ZP(0xAE) < 10) {
        gb_standings_insert(g_flow_route, ZP(0xAE));
    }
    stand_redraw();
}

uint8_t gb_stand_map_input(uint8_t pad, uint8_t prev)
{
    if (g_stand_lock) {
        if (pad != 0) {
            return 1;
        }
        g_stand_lock = 0;
        return 1;
    }
    if ((prev & GB_PAD_START) && !(pad & GB_PAD_START) && g_stand_arm && (ZP(0x5C) & 0x80)) {
        g_stand_view = g_flow_route;
        g_flow_screen = 2;
        stand_redraw();
        return 1;
    }
    if (!(pad & GB_PAD_START)) {
        g_stand_arm = 1;
    }
    return 0;
}

/* jump to a picker cell: new cell starts blank (name) / '0' (date); at 21 the entry is done */
static void stand_goto(uint8_t cell)
{
    g_stand_cur = cell;
    g_stand_ch = (cell < GB_STAND_NAME_CELLS) ? 0 : GB_DATE_ZERO;
    g_stand_touch = 0;
    g_stand_dirty = 1;
    if (cell >= GB_STAND_CELLS) {
        g_stand_phase = 1;
        gb_stand_name_commit(g_flow_route, ZP(0xAE), g_stand_name);
    }
}

static void stand_entry(uint8_t newp)
{
    uint8_t x;
    uint8_t cur;

    if (newp & (GB_PAD_A | GB_PAD_B | GB_PAD_START)) {
        ZP(0x03) = 2;                   /* key click */
    }
    if (newp & GB_PAD_A) {
        cur = g_stand_cur;
        g_stand_name[cur] = g_stand_ch;
        stand_goto((uint8_t)(cur + 1));
        return;
    }
    if (newp & GB_PAD_B) {
        cur = g_stand_cur;
        if (cur == 0) {
            return;
        }
        g_stand_name[cur] = 0;
        g_stand_name[cur - 1] = 0;
        stand_goto((uint8_t)(cur - 1));
        return;
    }
    if (newp & GB_PAD_START) {
        cur = g_stand_cur;
        if (g_stand_touch) {
            g_stand_name[cur] = g_stand_ch;
        }
        if (cur < GB_STAND_NAME_CELLS) {
            stand_goto(GB_STAND_NAME_CELLS);
        } else {
            stand_goto(GB_STAND_CELLS);
        }
        return;
    }
    if (newp & GB_PAD_UP) {
        x = (uint8_t)(g_stand_ch + 1);
        if (g_stand_cur < GB_STAND_NAME_CELLS) {
            if (x >= GB_NAME_SET_N) {
                x = 0;
            }
        } else {
            if (x >= GB_DATE_ZERO + 10) {
                x = GB_DATE_ZERO;
            }
        }
        g_stand_ch = x;
        g_stand_touch = 1;
        g_stand_dirty = 1;
        return;
    }
    if (newp & GB_PAD_DOWN) {
        x = (uint8_t)(g_stand_ch - 1);
        if (g_stand_cur < GB_STAND_NAME_CELLS) {
            if (x >= GB_NAME_SET_N) {
                x = (uint8_t)(GB_NAME_SET_N - 1);
            }
        } else {
            if (x < GB_DATE_ZERO) {
                x = (uint8_t)(GB_DATE_ZERO + 9);
            }
        }
        g_stand_ch = x;
        g_stand_touch = 1;
        g_stand_dirty = 1;
        return;
    }
}

void gb_stand_screen_frame(uint8_t pad, uint8_t prev)
{
    uint8_t newp;
    if (g_stand_lock) {
        if (pad == 0) {
            g_stand_lock = 0;
        }
        return;
    }
    newp = (uint8_t)((uint8_t)~prev & pad);
    if (g_flow_screen == 2) {
        /* route view */
        if (newp & GB_PAD_UP) {         /* yes: a new game on the shown route */
            g_flow_route = g_stand_view;
            g_flow_newgame = 1;
            g_stand_lock = 1;
            return;
        }
        if (newp & (GB_PAD_DOWN | GB_PAD_START)) {  /* no: the next route */
            if (g_stand_view >= 4) {
                g_stand_view = 1;
            } else {
                g_stand_view++;
            }
            stand_redraw();
            return;
        }
        if (newp & GB_PAD_B) {          /* back to the map, the race untouched */
            g_flow_screen = 0;
            stand_redraw();
        }
        return;
    }
    if (g_flow_screen != 1) {
        return;
    }
    if (g_stand_phase == 0) {
        stand_entry(newp);
    } else if (g_stand_phase == 3) {
        if (pad == 0) {
            g_stand_phase = 4;
        }
    } else if (g_stand_phase == 4) {
        if (newp & GB_PAD_START) {
            g_flow_reset_req = 1;       /* NES jmp [$FFFC]: soft reset to the attract demo */
        }
    }
}

void gb_stand_prompt_drawn(void) GB_BANKED
{
    if (g_flow_screen == 1 && (g_stand_phase == 1 || g_stand_phase == 2)) {
        g_stand_phase++;
    }
}
