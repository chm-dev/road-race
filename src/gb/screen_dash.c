/*
 * screen_dash.c - live map-screen dashboard composition and map-marker state builder, in their
 * own ROM bank next to the generated screen_dash_data tables.  It must not contain
 * SWITCH_ROM_MBC5: callers in the fixed bank map GB_SCREEN_DASH_BANK before calling and switch
 * back afterwards.  gb_scr_markers_build() lives here (with its position/colour tables) so the
 * fixed bank keeps the marker code out of the tight bank-0 budget.
 */
#include <stdint.h>
#include "gen/screen_dash_data.h"
#include "gen/screen_data.h"
#include "screen_dash.h"
#include "screens.h"
#include "game/state.h"
#include "game/flow.h"
#include "game/race.h"

#pragma bank 8

static void dash_copy(uint8_t out[16], uint16_t slot)
{
    const uint8_t *src = &gb_scr_dash_tiles[(uint16_t)(slot << 4)];
    uint8_t i;
    for (i = 0u; i < 16u; i++) {
        out[i] = src[i];
    }
}

/* GBC tile index pattern -> DMG shade pattern (renderer-validated shade maps for the 3 dashboard
 * palettes; dashboard pattern encoding is theme-independent in the renderer). */
static void dash_to_dmg(uint8_t out[16], uint8_t pal)
{
    const uint8_t *sm = &gb_scr_dash_shade[(uint8_t)(pal << 2)];
    uint8_t y, x, lo, hi, nlo, nhi, v;
    for (y = 0u; y < 8u; y++) {
        lo = out[(uint8_t)(y << 1)];
        hi = out[(uint8_t)((y << 1) + 1u)];
        nlo = 0u;
        nhi = 0u;
        for (x = 0u; x < 8u; x++) {
            v = (uint8_t)(((lo >> (7u - x)) & 1u) | (((hi >> (7u - x)) & 1u) << 1));
            v = sm[v];
            nlo = (uint8_t)((nlo << 1) | (v & 1u));
            nhi = (uint8_t)((nhi << 1) | ((v >> 1) & 1u));
        }
        out[(uint8_t)(y << 1)] = nlo;
        out[(uint8_t)((y << 1) + 1u)] = nhi;
    }
}

void gb_scr_dash_cell(uint8_t cgb, uint8_t theme, const uint8_t *vals, uint8_t cell,
                      uint8_t out[16], uint8_t *out_pal)
{
    uint8_t r0, r1, pal, i;
    uint16_t slot;
    theme &= 1u;
    r0 = gb_scr_dash_rec_start[cell];
    r1 = gb_scr_dash_rec_start[(uint8_t)(cell + 1u)];
    if (r1 == r0) {
        /* no variable record: theme base cell */
        slot = gb_scr_dash_base_slot[(uint16_t)((uint16_t)theme * 80u) + cell];
        dash_copy(out, slot);
        pal = gb_scr_dash_pal[slot];
    } else if (r1 == (uint8_t)(r0 + 1u)) {
        /* one variable: the variant pattern replaces the whole cell */
        uint8_t v = vals[gb_scr_dash_rec_var[r0]];
        uint8_t count = gb_scr_dash_rec_count[r0];
        if (v >= count) {
            v = (uint8_t)(count - 1u);
        }
        slot = gb_scr_dash_pats[(uint16_t)(gb_scr_dash_rec_pats_off[r0] + v)];
        dash_copy(out, slot);
        pal = gb_scr_dash_pal[slot];
    } else if ((gb_scr_dash_multi_ok[cell] & (uint8_t)(1u << theme)) == 0u) {
        /* renderer fallback: a multi-variable cell whose theme base pattern is not in the
         * pattern bank (night cell 70) keeps its base cell */
        slot = gb_scr_dash_base_slot[(uint16_t)((uint16_t)theme * 80u) + cell];
        dash_copy(out, slot);
        pal = gb_scr_dash_pal[slot];
    } else {
        /* multi-variable cell: start from the theme base cell and overlay each variable's masked
         * variant pixels (the variables share the base palette) */
        slot = gb_scr_dash_base_slot[(uint16_t)((uint16_t)theme * 80u) + cell];
        dash_copy(out, slot);
        pal = gb_scr_dash_pal[slot];
        for (i = r0; i < r1; i++) {
            uint8_t v = vals[gb_scr_dash_rec_var[i]];
            uint8_t count = gb_scr_dash_rec_count[i];
            uint16_t vslot;
            uint16_t moff;
            const uint8_t *vt;
            if (v >= count) {
                v = (uint8_t)(count - 1u);
            }
            vslot = gb_scr_dash_pats[(uint16_t)(gb_scr_dash_rec_pats_off[i] + v)];
            vt = &gb_scr_dash_tiles[(uint16_t)(vslot << 4)];
            moff = gb_scr_dash_rec_mask_off[i];
            {
                uint8_t y, m;
                for (y = 0u; y < 8u; y++) {
                    m = gb_scr_dash_masks[(uint16_t)(moff + y)];
                    out[(uint8_t)(y << 1)] = (uint8_t)((out[(uint8_t)(y << 1)] & (uint8_t)(~m)) |
                                                       (vt[(uint8_t)(y << 1)] & m));
                    out[(uint8_t)((y << 1) + 1u)] =
                        (uint8_t)((out[(uint8_t)((y << 1) + 1u)] & (uint8_t)(~m)) |
                                  (vt[(uint8_t)((y << 1) + 1u)] & m));
                }
            }
        }
    }
    if (!cgb) {
        dash_to_dmg(out, pal);
    }
    *out_pal = pal;
}

/* dynamic map markers (pure state -> OAM/palette; map frame copies these to shadow_OAM and the
 * GBC OBJ palette 0 / DMG OBP0 registers).  Marker OAM slots: visits 0..24, arrow 25, ring 26;
 * marker sprite tiles are 234/236/238, uploaded by screen_plat.c from the base screen bank. */
void gb_scr_markers_build(uint8_t oam[160], uint16_t pal[4], uint8_t *obp0)
{
    uint8_t phase = ZP(0x02);
    uint8_t arrow_lit = (uint8_t)(((phase & 4u) == 0u) ? 1u : 0u);
    uint8_t ring_lit = (uint8_t)(((phase & 8u) == 0u) ? 1u : 0u);
    uint8_t ci = (uint8_t)((phase >> 1) & 0x7Fu);
    uint8_t arrow_dmg = arrow_lit ? GB_SCR_MARKER_ARROW_LIT_DMG : GB_SCR_MARKER_ARROW_DIM_DMG;
    uint8_t ring_dmg = ring_lit ? GB_SCR_MARKER_RING_LIT_DMG : GB_SCR_MARKER_RING_DIM_DMG;
    uint8_t c;
    uint8_t *p;
    for (c = 0u; c < 160u; c++) {
        oam[c] = 0u;
    }
    pal[0] = 0u;
    pal[1] = arrow_lit ? GB_SCR_MARKER_ARROW_LIT_RGB : GB_SCR_MARKER_ARROW_DIM_RGB;
    pal[2] = ring_lit ? GB_SCR_MARKER_RING_LIT_RGB : GB_SCR_MARKER_RING_DIM_RGB;
    pal[3] = gb_scr_marker_cross_rgb[ci];
    *obp0 = (uint8_t)((uint8_t)(arrow_dmg << 2) | (uint8_t)(ring_dmg << 4) |
                      (uint8_t)(gb_scr_marker_cross_dmg[ci] << 6));
    /* destination arrow: NES hides it when g_flow_status_idx == 6 (race completed, $C6 = $FF) */
    if (g_flow_status_idx != 6u) {
        c = g_flow_dto_city;
        if (c < GB_SCR_MARKER_CITY_N) {
            uint8_t x = gb_scr_marker_arrow_x[c];
            uint8_t y = gb_scr_marker_arrow_y[c];
            if (x != 0u || y != 0u) {
                p = &oam[(uint8_t)(GB_SCR_OAM_ARROW << 2)];
                p[0] = y;
                p[1] = x;
                p[2] = GB_SCR_MARKER_TILE_ARROW;
                p[3] = 0u;
            }
        }
    }
    /* start ring at the FROM city */
    c = g_flow_dfrom_city;
    if (c < GB_SCR_MARKER_CITY_N) {
        uint8_t x = gb_scr_marker_ring_x[c];
        uint8_t y = gb_scr_marker_ring_y[c];
        if (x != 0u || y != 0u) {
            p = &oam[(uint8_t)(GB_SCR_OAM_RING << 2)];
            p[0] = y;
            p[1] = x;
            p[2] = GB_SCR_MARKER_TILE_RING;
            p[3] = 0u;
        }
    }
    /* visited-city crosses, cities 0..24 in GB OAM slots 0..24 (arrow 25, ring 26) */
    for (c = 0u; c < GB_SCR_MARKER_CITIES; c++) {
        if ((g_flow_visited[c >> 3] & (uint8_t)(1u << (c & 7u))) != 0u) {
            uint8_t x = gb_scr_marker_cross_x[c];
            uint8_t y = gb_scr_marker_cross_y[c];
            if (x != 0u || y != 0u) {
                p = &oam[(uint8_t)((GB_SCR_OAM_CROSS0 + c) << 2)];
                p[0] = y;
                p[1] = x;
                p[2] = GB_SCR_MARKER_TILE_CROSS;
                p[3] = 0u;
            }
        }
    }
}
