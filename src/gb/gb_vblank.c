/*
 * gb_vblank.c - VBlank work (ROM bank 14, GB_BANKED), run from the bank-0 VBlank vector after
 * GBDK's OAM DMA.
 *
 * Order: screens own VBlank while a screen is active (gb_screen_vblank); otherwise
 *   1. publish a completed render bank (single-bit handshake g_bank_ready -> g_build_bank),
 *   2. copy staged message window rows (gb_plat_msg_vblank),
 *   3. window enable = render bank message byte (the row event clears it again),
 *   4. GBC: the two VBlank palette events (events 0/1, full palettes 0/1); DMG: BGP of event 0,
 *   5. line-0 scroll pair,
 *   6. queued dashboard tiles/attrs (gb_plat_dash_vblank),
 *   7. sprites: GBC object palettes 0..n-1 from the shadow (OCPS auto-increment), DMG OBP0/1.
 * No STAT writes here (a STAT write raises a spurious DMG STAT IRQ, see main.c).
 */
#include <gb/gb.h>
#include <stdint.h>
#include "render.h"
#include "gb_platform.h"
#include "gb_vblank.h"
#include "screens.h"
#include "game/sprites.h"

extern uint8_t g_bank_ready;      /* main.c hook: a built render bank waits for publication */
extern uint8_t h_tab_base;        /* HRAM mirror of g_tab_base, read by the STAT ISR */

#pragma bank 14

#ifdef __SDCC
static void spr_pal_flush(void)
{
    __asm
        ld a, (_g_spr_pal_n)
        rrca
        rrca
        rrca
        and #0x0F
        jr Z, 00002$
        ld d, a
        ld hl, #_g_spr_pal
        ld c, #0x80
00001$:
        ld a, c
        ldh (0x6A), a
        ld a, (hl+)
        ldh (0x6B), a
        ld a, (hl+)
        ldh (0x6B), a
        ld a, (hl+)
        ldh (0x6B), a
        ld a, (hl+)
        ldh (0x6B), a
        ld a, (hl+)
        ldh (0x6B), a
        ld a, (hl+)
        ldh (0x6B), a
        ld a, (hl+)
        ldh (0x6B), a
        ld a, (hl+)
        ldh (0x6B), a
        ld a, c
        add a, #8
        ld c, a
        dec d
        jr nz, 00001$
00002$:
    __endasm;
}
#else
static void spr_pal_flush(void)
{
    uint8_t p, i;
    for (p = 0u; p < (uint8_t)(g_spr_pal_n >> 3); p++) {
        *(volatile uint8_t *)0xFF6Au = (uint8_t)(0x80u | (p << 3));
        for (i = 0u; i < 8u; i++) {
            *(volatile uint8_t *)0xFF6Bu = ((const uint8_t *)g_spr_pal)[(uint8_t)(p * 8u + i)];
        }
    }
}
#endif


void gb_vbl_work(void) GB_BANKED
{
    uint8_t *bk;

    if (g_scr_active) {
        gb_plat_scr_vblank();
        return;
    }
    if (g_bank_ready) {
        g_active_bank = g_build_bank;
        g_tab_base = (uint8_t)((GB_RBANK_ADDR0 >> 8) + ((uint16_t)g_active_bank << 2));
        h_tab_base = g_tab_base;
        g_bank_ready = 0u;
    }
    bk = gb_render_bank(g_active_bank);
    gb_plat_msg_vblank();
    if (bk[GB_RBANK_MSG_OFF]) {
        LCDC_REG |= LCDCF_WINON;
    } else {
        LCDC_REG &= (uint8_t)~LCDCF_WINON;
    }
    if (g_render_is_cgb) {
        gb_plat_apply_gbc_event(&bk[GB_RBANK_EVENTS_OFF]);
        gb_plat_apply_gbc_event(&bk[GB_RBANK_EVENTS_OFF + GB_RBANK_EVENT_SIZE]);
    } else {
        if (bk[GB_RBANK_EVENTS_OFF] == GB_EV_BGP) {
            BGP_REG = bk[GB_RBANK_EVENTS_OFF + 1u];
        }
    }
    SCX_REG = bk[GB_RBANK_SCX_OFF];
    SCY_REG = bk[GB_RBANK_SCY_OFF];
    gb_plat_dash_vblank(g_render_is_cgb);
    if (g_render_is_cgb) {
        /* all 8 object palettes from the shadow (OCPS set per palette: the auto-increment
         * stays inside one palette, 8 bytes = 4 colours) */
        spr_pal_flush();
        g_spr_pal_dirty = 0u;
    } else {
        OBP0_REG = g_spr_obp[0];
        OBP1_REG = g_spr_obp[1];
    }
}
