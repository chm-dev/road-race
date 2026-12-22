/*
 * gb_platform_vbl.c - VBlank-safe platform functions (ROM bank 14, GB_BANKED).
 *
 * These are called from the VBlank handler (gb_vblank.c), from bank-0 setup code (screen_plat.c)
 * and from the banked main loop.  They never switch ROM banks and only touch VRAM / palette RAM
 * (or LCDC).  The SWITCH_ROM users live in gb_platform.c (bank 0).
 */
#include <gb/gb.h>
#include <stdint.h>
#include "gb_platform.h"
#include "render.h"
#include "gen/gb_render_data.h"

#pragma bank 14

static uint8_t s_obj_on;

/* Logical BG tile id -> VRAM address (same mapping as gb_platform.c tile_addr; duplicated here
 * so this bank-14 code needs no cross-bank call). */
static uint16_t vbl_tile_addr(uint8_t id)
{
    if (g_plat_cgb) {
        return (uint16_t)(0x8000u + ((uint16_t)id << 4));
    }
    if (id < 128u) {
        return (uint16_t)(0x9000u + ((uint16_t)id << 4));
    }
    return (uint16_t)(0x8800u + ((uint16_t)(id - 128u) << 4));
}

/* ---- LCDC ---- */
void gb_plat_set_lcdc_local(uint8_t cgb, uint8_t on)
{
    uint8_t v;
    g_plat_cgb = cgb;
    /* BG on, BG map $9800, window map $9C00, window off; GBC tiles at $8000 (LCDC.4 = 1), DMG
     * signed layout (LCDC.4 = 0) so BG ids 0..127 live in slots 256..383.  OBJ bits come from
     * gb_plat_obj() only. */
    if (cgb) {
        v = (uint8_t)(LCDCF_BGON | LCDCF_BG8000 | LCDCF_WIN9C00);
    } else {
        v = (uint8_t)(LCDCF_BGON | LCDCF_WIN9C00);
    }
    if (on) {
        v |= LCDCF_ON;
        if (s_obj_on) {
            v |= (uint8_t)(LCDCF_OBJON | LCDCF_OBJ16);
        }
    }
    LCDC_REG = v;
}

void gb_plat_set_lcdc(uint8_t cgb, uint8_t on) GB_BANKED
{
    gb_plat_set_lcdc_local(cgb, on);
}

void gb_plat_obj(uint8_t on)
{
    s_obj_on = (uint8_t)(on ? 1u : 0u);
    if (on) {
        LCDC_REG |= (uint8_t)(LCDCF_OBJON | LCDCF_OBJ16);
    } else {
        LCDC_REG &= (uint8_t)~(LCDCF_OBJON | LCDCF_OBJ16);
    }
}

/* ---- message window rows (VBlank copy of the staged 16-cell rows) ---- */
static void msg_row_copy(uint16_t dst, const uint8_t *src)
{
    volatile uint8_t *d = (volatile uint8_t *)dst;
    d[0] = src[0]; d[1] = src[1]; d[2] = src[2]; d[3] = src[3];
    d[4] = src[4]; d[5] = src[5]; d[6] = src[6]; d[7] = src[7];
    d[8] = src[8]; d[9] = src[9]; d[10] = src[10]; d[11] = src[11];
    d[12] = src[12]; d[13] = src[13]; d[14] = src[14]; d[15] = src[15];
}

void gb_plat_msg_vblank(void)
{
    uint8_t dirty = g_msg_dirty;
    if (!dirty) {
        return;
    }
    g_msg_dirty = 0u;
    if (dirty & 1u) {
        msg_row_copy((uint16_t)0x9C02u, &g_msg_cells[0][0]);
    }
    if (dirty & 2u) {
        msg_row_copy((uint16_t)0x9C22u, &g_msg_cells[1][0]);
    }
    if (dirty & 4u) {
        msg_row_copy((uint16_t)0x9C42u, &g_msg_cells[2][0]);
    }
}

/* ---- palette event (GBC, VBlank; the STAT ISR handles per-line events in asm) ---- */
#ifdef __SDCC
void gb_plat_apply_gbc_event(const uint8_t *ev)
{
    __asm
        ld a, (de)              ; type
        cp #0x01                ; GB_EV_BAND?
        jr NZ, 00002$
        inc de
        ld a, (de)              ; palette id
        and #0x07
        add a, a
        add a, a
        add a, a
        or #0x82                ; auto-increment, colour 1
        ldh (0x68), a           ; BCPS
        inc de
        ld a, (de)
        ldh (0x69), a           ; BCPD x4
        inc de
        ld a, (de)
        ldh (0x69), a
        inc de
        ld a, (de)
        ldh (0x69), a
        inc de
        ld a, (de)
        ldh (0x69), a
        ret
00002$:
        or a, a                 ; GB_EV_FULL_PAL (0)?
        ret NZ
        inc de
        ld a, (de)              ; palette id
        and #0x07
        add a, a
        add a, a
        add a, a
        or #0x80                ; auto-increment, colour 0
        ldh (0x68), a           ; BCPS
        inc de
        ld a, (de)
        ldh (0x69), a           ; BCPD x8
        inc de
        ld a, (de)
        ldh (0x69), a
        inc de
        ld a, (de)
        ldh (0x69), a
        inc de
        ld a, (de)
        ldh (0x69), a
        inc de
        ld a, (de)
        ldh (0x69), a
        inc de
        ld a, (de)
        ldh (0x69), a
        inc de
        ld a, (de)
        ldh (0x69), a
        inc de
        ld a, (de)
        ldh (0x69), a
    __endasm;
}
#else
void gb_plat_apply_gbc_event(const uint8_t *ev)
{
    uint8_t type = ev[0];
    uint8_t arg = ev[1];
    const uint8_t *p = ev + 2;
    if (type == GB_EV_FULL_PAL) {
        BCPS_REG = (uint8_t)(0x80u | ((arg & 7u) << 3));
        BCPD_REG = p[0];
        BCPD_REG = p[1];
        BCPD_REG = p[2];
        BCPD_REG = p[3];
        BCPD_REG = p[4];
        BCPD_REG = p[5];
        BCPD_REG = p[6];
        BCPD_REG = p[7];
    } else if (type == GB_EV_BAND) {
        BCPS_REG = (uint8_t)(0x82u | ((arg & 7u) << 3));
        BCPD_REG = p[0];
        BCPD_REG = p[1];
        BCPD_REG = p[2];
        BCPD_REG = p[3];
    }
}
#endif

/* ---- dynamic dashboard VBlank drain ---- */
void gb_plat_dash_vblank(uint8_t cgb)
{
    uint8_t q, i;
    volatile uint8_t *dst;
    if (g_dash_q_ready == 0u) {
        return;
    }
    (void)cgb;
    if (g_plat_cgb) {
        VBK_REG = VBK_TILES;
    }
    for (q = 0u; q < g_dash_q_ready; q++) {
        dst = (volatile uint8_t *)vbl_tile_addr((uint8_t)(GB_TILE_DASH + g_dash_q_cell[q]));
        for (i = 0u; i < 16u; i++) {
            dst[i] = g_dash_q_tile[q][i];
        }
    }
    if (g_plat_cgb) {
        VBK_REG = VBK_ATTRIBUTES;
        for (q = 0u; q < g_dash_q_ready; q++) {
            if (g_dash_q_attr[q]) {
                uint8_t c = g_dash_q_cell[q];
                uint8_t row, col, t;
                row = 0u;
                t = c;
                while (t >= 20u) {
                    t = (uint8_t)(t - 20u);
                    row++;
                }
                col = t;
                *(volatile uint8_t *)(uint16_t)(0x9800u + ((uint16_t)row << 5) + col) =
                    (uint8_t)(g_dash_q_pal[q] + GB_PAL_TEXT);
            }
        }
        VBK_REG = VBK_TILES;
    }
    g_dash_q_ready = 0u;
}

uint8_t gb_plat_dash_busy(void)
{
    return g_dash_q_ready;
}
