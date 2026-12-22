/*
 * test_stubs.c - flow state globals + minimal platform stubs for the standalone screen test ROM.
 * Not part of the real build: the real platform links the flow modules / renderer platform.  The
 * globals keep the names and types of the src/gb/game headers so the Node test can poke them through the
 * .noi; gb_stand_prompt_drawn() mirrors the flow's phase increment (1->2->3) so the standalone ROM
 * can exercise the prompt handshake without linking the flow state machine.
 */
#include <gb/gb.h>
#include <stdint.h>
#include "screens.h"
#include "render.h"
#include "gb_platform.h"
#include "game/state.h"
#include "game/flow.h"
#include "game/race.h"
#include "game/standings.h"

/* renderer globals referenced by screen_plat.c (stubs) */
uint8_t g_render_theme;
uint8_t g_render_msg;
uint8_t g_render_cgb;
gb_dash_vals_t g_dash_vals;
uint8_t g_build_bank;
uint8_t g_active_bank;
uint8_t g_tab_base;
static uint8_t s_blank_bank[4] = { 0, 0, 0, 0 };

uint8_t *gb_render_bank(uint8_t bank)
{
    (void)bank;
    return s_blank_bank;
}

void gb_plat_set_lcdc(uint8_t cgb, uint8_t on) GB_BANKED
{
    uint8_t v;
    if (cgb) {
        v = (uint8_t)(LCDCF_BGON | LCDCF_BG8000 | LCDCF_WIN9C00);
    } else {
        v = (uint8_t)(LCDCF_BGON | LCDCF_WIN9C00);
    }
    if (on) {
        v |= LCDCF_ON;
    }
    LCDC_REG = v;
}

void gb_plat_boot(uint8_t cgb, uint8_t theme) GB_BANKED
{
    (void)cgb;
    (void)theme;
}

/* flow state (normally state.c / flow.c / race.c / standings.c) */
uint8_t g_zp[256];
uint8_t g_flow_route;
uint8_t g_flow_mph[3];
uint8_t g_flow_from_text[13];
uint8_t g_flow_to_text[13];
uint8_t g_flow_status_line[32];
uint8_t g_flow_status_idx;
uint8_t g_flow_place;
uint8_t g_flow_final_action;
uint8_t g_flow_screen;
uint8_t g_flow_map_req;
uint8_t g_flow_tx_dirty;
uint8_t g_flow_dfrom_city;
uint8_t g_flow_dto_city;
uint8_t g_flow_visited[4];
uint8_t g_stand_name[GB_STAND_CELLS];
uint8_t g_stand_cur;
uint8_t g_stand_ch;
uint8_t g_stand_phase;
uint8_t g_stand_view;
uint8_t g_stand_dirty;

void gb_stand_prompt_drawn(void) GB_BANKED
{
    if (g_flow_screen == 1u && (g_stand_phase == 1u || g_stand_phase == 2u)) {
        g_stand_phase++;
    }
}
