/*
 * screens.c - Road Race GB/GBC non-gameplay screen composition (pure C, no SDK headers).
 *
 * map, final standings, name entry and route view on the squeezed 4x8 Atari OS font (40 columns x
 * 18 rows) as designed in docs/GB_SCREENS_DESIGN.md.  All screen content is derived from the flow
 * state globals (state.h / flow.h / race.h / standings.h) and the generated static tables in
 * gen/screen_data.h; no game logic lives here.  The full screen is composed through gb_scr_io_t so
 * the host reference check (tests/host_gb/host_screens.c) and the target display-off upload
 * (screen_plat.c) run the same code.  Per-frame updates on the target only rewrite the fixed
 * dynamic pair tiles (map text 45, player row 16 + date 3 + field ET 3) and the static prompt rows.
 */
#include <stdint.h>
#include "screens.h"
#include "gen/screen_data.h"
#include "game/state.h"
#include "game/flow.h"
#include "game/race.h"
#include "game/standings.h"
#ifndef __SDCC
#include "render.h"
#include "screen_dash.h"
#endif

#define GLYPH_SPACE 0u
#define GLYPH_DIG0 27u
#define GLYPH_COLON 39u
#define GLYPH_SLASH 40u
#define COL_NONE 0xFFu

/* --------------------------------------------------------------------------------------------- */
static uint8_t colour_shade(uint8_t c)
{
    static const uint8_t t[7] = { 0, 0, 1, 0, 1, 0, 2 };
    return (c < 7u) ? t[c] : 3u;
}

static uint8_t colour_from_shade(uint8_t s)
{
    if (s == 1u) {
        return GB_SCR_COL_DIM;
    }
    if (s == 2u) {
        return GB_SCR_COL_GREEN;
    }
    return GB_SCR_COL_TEXT;
}

static void blank_tile(uint8_t cgb, uint8_t out[16])
{
    uint8_t i;
    for (i = 0u; i < 16u; i++) {
        out[i] = cgb ? 0x00u : 0xFFu;
    }
}

/* lean text pair composer: no cell structs, no colour lookup for GBC, DMG via 16-entry nibble
 * tables (gb_scr_shade_lo/hi).  lshade/rshade are DMG shades 0..2. */
#define TP_GBC_ROW(Y) do { \
        uint8_t lo_ = (uint8_t)((lp[Y] & 0xF0u) | (rp[Y] >> 4)); \
        out[(Y) * 2u] = lo_; \
        out[(Y) * 2u + 1u] = 0u; \
    } while (0)
#define TP_GBC_RULE_ROW(Y) do { \
        uint8_t lo_ = (uint8_t)((lp[Y] & 0xF0u) | (rp[Y] >> 4)); \
        if (rule) { lo_ = 0xFFu; } \
        out[(Y) * 2u] = lo_; \
        out[(Y) * 2u + 1u] = 0u; \
    } while (0)
#define TP_DMG_ROW(Y) do { \
        uint8_t ln_ = (uint8_t)((lp[Y] >> 4) + lbase); \
        uint8_t rn_ = (uint8_t)((rp[Y] >> 4) + rbase); \
        uint8_t lo_ = (uint8_t)(gb_scr_shade_lo[ln_] | (gb_scr_shade_lo[rn_] >> 4)); \
        uint8_t hi_ = (uint8_t)(gb_scr_shade_hi[ln_] | (gb_scr_shade_hi[rn_] >> 4)); \
        out[(Y) * 2u] = lo_; \
        out[(Y) * 2u + 1u] = hi_; \
    } while (0)
#define TP_DMG_RULE_ROW(Y) do { \
        uint8_t ln_ = (uint8_t)((lp[Y] >> 4) + lbase); \
        uint8_t rn_ = (uint8_t)((rp[Y] >> 4) + rbase); \
        uint8_t lo_ = (uint8_t)(gb_scr_shade_lo[ln_] | (gb_scr_shade_lo[rn_] >> 4)); \
        uint8_t hi_ = (uint8_t)(gb_scr_shade_hi[ln_] | (gb_scr_shade_hi[rn_] >> 4)); \
        if (rule) { lo_ = 0xFFu; hi_ = 0x00u; } \
        out[(Y) * 2u] = lo_; \
        out[(Y) * 2u + 1u] = hi_; \
    } while (0)

static void text_pair_tile(uint8_t cgb, uint8_t lg, uint8_t rg, uint8_t lshade, uint8_t rshade,
                           uint8_t rule, uint8_t out[16])
{
    const uint8_t *lp = gb_scr_glyphs + ((uint16_t)lg << 3);
    const uint8_t *rp = gb_scr_glyphs + ((uint16_t)rg << 3);
    if (cgb) {
        TP_GBC_ROW(0); TP_GBC_ROW(1); TP_GBC_ROW(2); TP_GBC_ROW(3);
        TP_GBC_ROW(4); TP_GBC_ROW(5); TP_GBC_ROW(6); TP_GBC_RULE_ROW(7);
    } else {
        uint8_t lbase = (uint8_t)((lshade > 2u ? 2u : lshade) << 4);
        uint8_t rbase = (uint8_t)((rshade > 2u ? 2u : rshade) << 4);
        TP_DMG_ROW(0); TP_DMG_ROW(1); TP_DMG_ROW(2); TP_DMG_ROW(3);
        TP_DMG_ROW(4); TP_DMG_ROW(5); TP_DMG_ROW(6); TP_DMG_RULE_ROW(7);
    }
}

void gb_scr_pair_tile(uint8_t cgb, const gb_scr_cell_t *left, const gb_scr_cell_t *right,
                      uint8_t rule, uint8_t inv_fill, uint8_t out[16])
{
    uint8_t y;
    uint8_t lg = (left->glyph < GB_SCR_NGLYPHS) ? left->glyph : 0u;
    uint8_t rg = (right->glyph < GB_SCR_NGLYPHS) ? right->glyph : 0u;
    uint8_t lsh = colour_shade(left->colour);
    uint8_t rsh = colour_shade(right->colour);
    if (!left->inv && !right->inv) {
        text_pair_tile(cgb, lg, rg, lsh, rsh, rule, out);
        return;
    }
    for (y = 0u; y < 8u; y++) {
        uint8_t la = gb_scr_glyphs[((uint16_t)lg << 3) + y];
        uint8_t ra = gb_scr_glyphs[((uint16_t)rg << 3) + y];
        uint8_t lo = 0u, hi = 0u;
        uint8_t x;
        if (cgb) {
            for (x = 0u; x < 4u; x++) {
                uint8_t on = (uint8_t)((la >> (7u - x)) & 1u);
                uint8_t v = left->inv ? (on ? 0u : inv_fill) : (on ? 1u : 0u);
                lo = (uint8_t)((lo << 1) | (v & 1u));
                hi = (uint8_t)((hi << 1) | ((v >> 1) & 1u));
            }
            for (x = 0u; x < 4u; x++) {
                uint8_t on = (uint8_t)((ra >> (7u - x)) & 1u);
                uint8_t v = right->inv ? (on ? 0u : inv_fill) : (on ? 1u : 0u);
                lo = (uint8_t)((lo << 1) | (v & 1u));
                hi = (uint8_t)((hi << 1) | ((v >> 1) & 1u));
            }
            if (rule && y == 7u) {
                lo = 0xFFu;
                hi = 0x00u;
            }
        } else {
            for (x = 0u; x < 4u; x++) {
                uint8_t on = (uint8_t)((la >> (7u - x)) & 1u);
                uint8_t v;
                if (left->inv) {
                    v = on ? 3u : 0u;
                } else {
                    v = on ? lsh : 3u;
                }
                lo = (uint8_t)((lo << 1) | (v & 1u));
                hi = (uint8_t)((hi << 1) | ((v >> 1) & 1u));
            }
            for (x = 0u; x < 4u; x++) {
                uint8_t on = (uint8_t)((ra >> (7u - x)) & 1u);
                uint8_t v;
                if (right->inv) {
                    v = on ? 3u : 0u;
                } else {
                    v = on ? rsh : 3u;
                }
                lo = (uint8_t)((lo << 1) | (v & 1u));
                hi = (uint8_t)((hi << 1) | ((v >> 1) & 1u));
            }
            if (rule && y == 7u) {
                lo = 0xFFu;              /* the header rule forces shade 1 (DIM) on both planes low bit */
                hi = 0x00u;
            }
        }
        out[y * 2u] = lo;
        out[y * 2u + 1u] = hi;
    }
}

/* --------------------------------------------------------------------------------------------- */
/* static row-map lookups: 1-based local static tile index (tile id GB_SCR_STAT_ID0 + idx - 1) */
#define TILE_OF(idx) ((idx) ? (uint8_t)(GB_SCR_STAT_ID0 + (idx) - 1u) : 0u)

static uint8_t shared_idx(uint8_t route, uint8_t cgb, uint8_t slot, uint8_t pair)
{
    if (route < 1u || route > 4u || slot >= GB_SCR_SC_N || pair >= 20u) {
        return 0u;
    }
    return gb_scr_shared_rows[route - 1u][cgb ? 0u : 1u][slot][pair];
}

static uint8_t route_idx(uint8_t route, uint8_t cgb, uint8_t slot, uint8_t pair)
{
    if (route < 1u || route > 4u || slot >= GB_SCR_RC_N || pair >= 20u) {
        return 0u;
    }
    return gb_scr_route_rows[route - 1u][cgb ? 0u : 1u][slot][pair];
}

uint8_t gb_scr_route_shown(void)
{
    uint8_t r = (g_flow_screen == 2u) ? g_stand_view : g_flow_route;
    if (r < 1u || r > 4u) {
        r = 1u;
    }
    return r;
}

static uint8_t have_player_row(void)
{
    if (g_flow_screen == 2u) {
        return (uint8_t)((g_stand_view == g_flow_route) && (ZP(0xAE) < 10u) &&
                          (g_flow_final_action == GB_FINAL_COMPLETED));
    }
    if (g_flow_screen == 1u) {
        return (uint8_t)(ZP(0xAE) < 10u);
    }
    return 0u;
}

static uint8_t date_row_present(void)
{
    return (uint8_t)((g_flow_screen == 1u) && (ZP(0xAE) < 10u));
}

static uint8_t disq_field(void)
{
    return (uint8_t)((g_flow_screen == 1u) && (ZP(0xAE) >= 10u));
}

uint8_t gb_scr_stand_prompt_variant(uint8_t row)
{
    if (g_flow_screen == 2u) {
        if (row == 15u) {
            return GB_SCR_PROMPT_RACE1;
        }
        if (row == 16u) {
            return GB_SCR_PROMPT_RACE2;
        }
        return GB_SCR_PROMPT_NONE;
    }
    if (g_flow_screen != 1u) {
        return GB_SCR_PROMPT_NONE;
    }
    if (ZP(0xAE) >= 10u) {
        return (row == 17u) ? GB_SCR_PROMPT_ANY : GB_SCR_PROMPT_NONE;
    }
    if (row == 17u) {
        return (g_stand_phase >= 1u) ? GB_SCR_PROMPT_ANY : GB_SCR_PROMPT_NONE;
    }
    if (row == 15u) {
        return (g_stand_phase <= 1u) ? GB_SCR_PROMPT_HINT1 : GB_SCR_PROMPT_CON1;
    }
    if (row == 16u) {
        return (g_stand_phase <= 1u) ? GB_SCR_PROMPT_HINT2 : GB_SCR_PROMPT_CON2;
    }
    return GB_SCR_PROMPT_NONE;
}

/* --------------------------------------------------------------------------------------------- */
/* ET digits of the player's clock ($71/$72/$73 BCD): digit(e0) + 2dig(e1) + ':' + 2dig(e2)      */
static void et_digits(uint8_t out[6])
{
    out[0] = (uint8_t)(GLYPH_DIG0 + (ZP(0x71) & 0x0Fu));
    out[1] = (uint8_t)(GLYPH_DIG0 + ((ZP(0x72) >> 4) & 0x0Fu));
    out[2] = (uint8_t)(GLYPH_DIG0 + (ZP(0x72) & 0x0Fu));
    out[3] = GLYPH_COLON;
    out[4] = (uint8_t)(GLYPH_DIG0 + ((ZP(0x73) >> 4) & 0x0Fu));
    out[5] = (uint8_t)(GLYPH_DIG0 + (ZP(0x73) & 0x0Fu));
}

static uint8_t bcd100(uint8_t b)
{
    return (uint8_t)(((b >> 4) & 0x0Fu) * 10u + (b & 0x0Fu));
}

/* decimal right-justified into width cells (the top digit may overflow the width) */
static void put_decimal(uint8_t *dst, uint8_t width, uint16_t v)
{
    uint8_t i;
    for (i = 0u; i < width; i++) {
        dst[width - 1u - i] = (uint8_t)(GLYPH_DIG0 + (v % 10u));
        if (v < 10u) {
            i++;
            break;
        }
        v = (uint16_t)(v / 10u);
    }
    while (i < width) {
        dst[width - 1u - i] = GLYPH_SPACE;
        i++;
    }
}

/* --------------------------------------------------------------------------------------------- */
/* map screen text rows (4 rows x 40 cells), rows 0..3                                          */
static void map_row_glyphs(uint8_t row, uint8_t buf[40])
{
    uint8_t i;
    for (i = 0u; i < 40u; i++) {
        buf[i] = GLYPH_SPACE;
    }
    if (row == 0u) {
        uint8_t et[6];
        et_digits(et);
        for (i = 0u; i < 3u; i++) {
            buf[i] = gb_scr_et_prefix[i];
        }
        for (i = 0u; i < 6u; i++) {
            buf[3u + i] = et[i];
        }
        for (i = 0u; i < 6u; i++) {
            buf[9u + i] = gb_scr_mph_infix[i];
        }
        for (i = 0u; i < 3u; i++) {
            buf[15u + i] = (uint8_t)(GLYPH_DIG0 + (g_flow_mph[i] & 0x0Fu));
        }
    } else if (row == 1u || row == 2u) {
        const uint8_t *prefix = (row == 1u) ? gb_scr_from_prefix : gb_scr_to_prefix;
        const uint8_t *src = (row == 1u) ? g_flow_from_text : g_flow_to_text;
        uint8_t tmp[13];
        uint8_t first = 13u, last = 0u, n;
        for (i = 0u; i < 6u; i++) {
            buf[i] = prefix[i];
        }
        for (i = 0u; i < 13u; i++) {
            tmp[i] = gb_scr_internal_to_glyph[(uint8_t)(src[i] & 0x7Fu)];
        }
        for (i = 0u; i < 13u; i++) {
            if (tmp[i] != GLYPH_SPACE) {
                if (first == 13u) {
                    first = i;
                }
                last = i;
            }
        }
        if (first < 13u) {
            n = (uint8_t)(last - first + 1u);
            if (n > 14u) {
                n = 14u;
            }
            for (i = 0u; i < n; i++) {
                buf[6u + i] = tmp[first + i];
            }
        }
    } else {
        /* row 3: rank line when the status is the plain road-conditions one, else the status text */
        uint8_t rank = g_flow_place;
        uint8_t si = g_flow_status_idx;
        uint8_t tmp[40];
        uint8_t len = 0u, start;
        if (rank >= 1u && rank <= 11u && (si == 0u || si == 4u)) {
            for (i = 0u; i < 15u; i++) {
                tmp[len++] = gb_scr_place_a[i];
            }
            if (rank >= 10u) {
                tmp[len++] = (uint8_t)(GLYPH_DIG0 + 1u);
                tmp[len++] = (uint8_t)(GLYPH_DIG0 + (uint8_t)(rank - 10u));
            } else {
                tmp[len++] = (uint8_t)(GLYPH_DIG0 + rank);
            }
            tmp[len++] = gb_scr_rank_suffix[rank][0];
            tmp[len++] = gb_scr_rank_suffix[rank][1];
            for (i = 0u; i < 6u; i++) {
                tmp[len++] = gb_scr_place_b[i];
            }
        } else {
            uint8_t raw[32];
            uint8_t first = 32u, last = 0u;
            for (i = 0u; i < 32u; i++) {
                uint8_t c = g_flow_status_line[i];
                raw[i] = (uint8_t)(c & 0x7Fu);
            }
            for (i = 0u; i < 32u; i++) {
                if (raw[i] != 0u && raw[i] != 0x0Eu) {
                    if (first == 32u) {
                        first = i;
                    }
                    last = i;
                }
            }
            if (first < 32u) {
                for (i = first; i <= last; i++) {
                    uint8_t g = gb_scr_internal_to_glyph[raw[i]];
                    tmp[len++] = (raw[i] == 0u) ? GLYPH_SPACE : g;
                }
            }
        }
        if (len > 40u) {
            len = 40u;
        }
        start = (uint8_t)((40u - len) >> 1);
        for (i = 0u; i < len; i++) {
            buf[start + i] = tmp[i];
        }
    }
}

static void map_pair_cells(uint8_t row, uint8_t pair, gb_scr_cell_t *c0, gb_scr_cell_t *c1,
                           uint8_t *pal, uint8_t *inv_fill)
{
    uint8_t buf[40];
    uint8_t colour = (row < 3u) ? GB_SCR_COL_TEXT : GB_SCR_COL_YELLOW;
    uint8_t col = (uint8_t)(pair * 2u);
    map_row_glyphs(row, buf);
    c0->glyph = buf[col];
    c0->colour = colour;
    c0->inv = 0u;
    c1->glyph = buf[col + 1u];
    c1->colour = colour;
    c1->inv = 0u;
    *pal = (row < 3u) ? GB_SCR_MAP_PAL_TEXT : GB_SCR_MAP_PAL_YELLOW;
    *inv_fill = 0u;
}

static void map_slot_pos(uint8_t slot, uint8_t *row, uint8_t *pair)
{
    if (slot < 9u) {
        *row = 0u;
        *pair = slot;
    } else if (slot < 19u) {
        *row = 1u;
        *pair = (uint8_t)(slot - 9u);
    } else if (slot < 29u) {
        *row = 2u;
        *pair = (uint8_t)(slot - 19u);
    } else {
        *row = 3u;
        *pair = (uint8_t)(slot - 29u + 2u);
    }
}

void gb_scr_map_text_tile(uint8_t slot, uint8_t cgb, uint8_t out[16])
{
    gb_scr_cell_t a, b;
    uint8_t pal, fill, row, pair;
    if (slot >= GB_SCR_MAP_TEXT_N) {
        blank_tile(cgb, out);
        return;
    }
    map_slot_pos(slot, &row, &pair);
    map_pair_cells(row, pair, &a, &b, &pal, &fill);
    gb_scr_pair_tile(cgb, &a, &b, 0u, 0u, out);
}

/* --------------------------------------------------------------------------------------------- */
/* standings / name entry / route view dynamic rows                                              */
static uint8_t date_cell_glyph(uint8_t cell, uint8_t *inv)
{
    uint8_t g;
    if (g_stand_phase == 0u && g_stand_cur == cell) {
        g = g_stand_ch;
        *inv = (uint8_t)(((ZP(0x02) & 8u) == 0u) ? 1u : 0u);
    } else {
        g = g_stand_name[cell];
        *inv = 0u;
    }
    if (g == 44u) {
        g = 13u;                       /* design previews show the placeholders as MM/DD */
    } else if (g == 45u) {
        g = 4u;
    }
    if (g >= GB_SCR_NGLYPHS) {
        g = GLYPH_SPACE;
    }
    return g;
}

static void player_row_build(uint8_t g[32], uint8_t inv[32])
{
    uint8_t i;
    uint8_t rank = (uint8_t)(ZP(0xAE) + 1u);
    uint8_t et[6];
    for (i = 0u; i < 32u; i++) {
        g[i] = GLYPH_SPACE;
        inv[i] = 0u;
    }
    if (rank >= 10u) {
        g[0] = (uint8_t)(GLYPH_DIG0 + 1u);
        g[1] = (uint8_t)(GLYPH_DIG0 + (uint8_t)(rank - 10u));
    } else {
        g[0] = GLYPH_SPACE;
        g[1] = (uint8_t)(GLYPH_DIG0 + rank);
    }
    for (i = 0u; i < 17u; i++) {
        uint8_t cell = (uint8_t)(3u + i);
        if (g_stand_phase == 0u && g_stand_cur == i) {
            g[cell] = g_stand_ch;
            inv[cell] = (uint8_t)(((ZP(0x02) & 8u) == 0u) ? 1u : 0u);
        } else {
            g[cell] = g_stand_name[i];
        }
        if (g[cell] >= GB_SCR_NGLYPHS) {
            g[cell] = GLYPH_SPACE;
        }
    }
    {
        uint16_t value;
        if (gb_scr_route_shown() == 4u) {
            value = (uint16_t)(((uint16_t)(ZP(0x6E) & 0x0Fu) * 10000u) +
                               (uint16_t)bcd100(ZP(0x6F)) * 100u + (uint16_t)bcd100(ZP(0x70)));
        } else {
            value = (uint16_t)((uint16_t)(g_flow_mph[0] & 0x0Fu) * 100u +
                               (uint16_t)(g_flow_mph[1] & 0x0Fu) * 10u +
                               (uint16_t)(g_flow_mph[2] & 0x0Fu));
        }
        if (value >= 10000u) {
            put_decimal(&g[20], 5u, value);     /* 5-digit Tour miles use the separator cell 20 */
        } else {
            put_decimal(&g[21], 4u, value);
        }
    }
    et_digits(et);
    for (i = 0u; i < 6u; i++) {
        g[26u + i] = et[i];
    }
}

static void stand_fixed_pair_cells(uint8_t slot, gb_scr_cell_t *a, gb_scr_cell_t *b,
                                   uint8_t *inv_fill)
{
    *inv_fill = 0u;
    if (slot < 3u) {
        uint8_t et[6];
        uint8_t idx = (uint8_t)((slot) * 2u);
        et_digits(et);
        a->glyph = et[idx];
        b->glyph = et[idx + 1u];
        a->colour = GB_SCR_COL_TEXT;
        b->colour = GB_SCR_COL_TEXT;
        a->inv = 0u;
        b->inv = 0u;
    } else if (slot < 19u) {
        /* player row pairs 0..15 */
        if (have_player_row()) {
            uint8_t g[32], inv[32];
            uint8_t pair = (uint8_t)(slot - 3u);
            player_row_build(g, inv);
            a->glyph = g[pair * 2u];
            b->glyph = g[pair * 2u + 1u];
            a->colour = GB_SCR_COL_YELLOW;
            b->colour = GB_SCR_COL_YELLOW;
            a->inv = inv[pair * 2u];
            b->inv = inv[pair * 2u + 1u];
            *inv_fill = 1u;
        } else {
            a->glyph = 0u;
            b->glyph = 0u;
            a->colour = GB_SCR_COL_TEXT;
            b->colour = GB_SCR_COL_TEXT;
            a->inv = 0u;
            b->inv = 0u;
        }
    } else {
        /* date field pairs 0..2 (columns 20..25: c17 c18 / c19 c20 blank) */
        if (date_row_present()) {
            uint8_t pair = (uint8_t)(slot - 19u);
            uint8_t inv0 = 0u, inv1 = 0u, g0, g1;
            if (pair == 0u) {
                g0 = date_cell_glyph(17u, &inv0);
                g1 = date_cell_glyph(18u, &inv1);
            } else if (pair == 1u) {
                g0 = GLYPH_SLASH;
                inv0 = 0u;
                g1 = date_cell_glyph(19u, &inv1);
            } else {
                g0 = date_cell_glyph(20u, &inv0);
                g1 = GLYPH_SPACE;
                inv1 = 0u;
            }
            a->glyph = g0;
            b->glyph = g1;
            a->colour = GB_SCR_COL_DIM;
            b->colour = GB_SCR_COL_DIM;
            a->inv = inv0;
            b->inv = inv1;
            *inv_fill = 2u;
        } else {
            a->glyph = 0u;
            b->glyph = 0u;
            a->colour = GB_SCR_COL_TEXT;
            b->colour = GB_SCR_COL_TEXT;
            a->inv = 0u;
            b->inv = 0u;
        }
    }
}

void gb_scr_stand_fixed_tile(uint8_t slot, uint8_t cgb, uint8_t out[16])
{
    gb_scr_cell_t a, b;
    uint8_t inv_fill;
    if (slot >= GB_SCR_FIX_N) {
        blank_tile(cgb, out);
        return;
    }
    stand_fixed_pair_cells(slot, &a, &b, &inv_fill);
    gb_scr_pair_tile(cgb, &a, &b, 0u, inv_fill, out);
}

void gb_scr_prompt_row(uint8_t cgb, uint8_t route, uint8_t variant, uint8_t map[20], uint8_t pal[20])
{
    uint8_t p;
    uint8_t slot = (variant >= 1u && variant <= 7u) ? (uint8_t)(GB_SCR_SC_HINT1 + (variant - 1u)) : 0u;
    for (p = 0u; p < 20u; p++) {
        uint8_t idx = (variant >= 1u && variant <= 7u) ? shared_idx(route, cgb, slot, p) : 0u;
        uint8_t id = idx ? (uint8_t)(GB_SCR_STAT_ID0 + idx - 1u) : 0u;
        map[p] = id;
        pal[p] = id ? gb_scr_shared_pal[slot] : 0u;
    }
}

/* --------------------------------------------------------------------------------------------- */
/* full screen builder                                                                          */
/* The builder only reports non-blank cells (tile or attribute non-zero): the host snapshot is
 * zero-filled first and the target upload clears the VRAM map/attributes before calling it. */
static void build_map(const gb_scr_io_t *io, uint8_t cgb)
{
    uint8_t row, col, i, pat[16];
    uint8_t rb[40];
    blank_tile(cgb, pat);
    io->put_tile(GB_SCR_T_BLANK, pat);
    for (row = 0u; row < 4u; row++) {
        uint8_t pair0, npair;
        gb_scr_cell_t a, b;
        uint8_t colour = (row < 3u) ? GB_SCR_COL_TEXT : GB_SCR_COL_YELLOW;
        map_row_glyphs(row, rb);
        if (row == 0u) {
            pair0 = 0u;
            npair = 9u;
        } else if (row == 1u || row == 2u) {
            pair0 = 0u;
            npair = 10u;
        } else {
            pair0 = 2u;
            npair = 16u;
        }
        for (i = 0u; i < npair; i++) {
            uint8_t p = (uint8_t)(pair0 + i);
            a.glyph = rb[p * 2u];
            b.glyph = rb[p * 2u + 1u];
            a.colour = colour;
            b.colour = colour;
            a.inv = 0u;
            b.inv = 0u;
            gb_scr_pair_tile(cgb, &a, &b, 0u, 0u, pat);
            io->put_tile((uint8_t)(GB_SCR_MAP_T_TEXT0 + (row == 0u ? p : (row == 1u ? 9u + p :
                             (row == 2u ? 19u + p : 29u + (p - 2u))))), pat);
        }
    }
    /* map rows 0..13: text rows 0..3 and the picture rows 4..13.  The 32-row dashboard
     * (rows 14..17) is composed from the live renderer model in the screen target / host
     * snapshot, using its own 80 dedicated tile slots. */
    for (row = 0u; row < 14u; row++) {
        for (col = 0u; col < 20u; col++) {
            uint8_t id = 0u, attr = 0u;
            if (row < 4u) {
                uint8_t slot = 0xFFu;
                if (row == 0u && col < 9u) {
                    slot = col;
                } else if (row == 1u && col < 10u) {
                    slot = (uint8_t)(9u + col);
                } else if (row == 2u && col < 10u) {
                    slot = (uint8_t)(19u + col);
                } else if (row == 3u && col >= 2u && col < 18u) {
                    slot = (uint8_t)(29u + col - 2u);
                }
                if (slot != 0xFFu) {
                    id = (uint8_t)(GB_SCR_MAP_T_TEXT0 + slot);
                    attr = (row < 3u) ? GB_SCR_MAP_PAL_TEXT : GB_SCR_MAP_PAL_YELLOW;
                }
            } else if (col >= 2u && col < 18u) {
                id = (uint8_t)(GB_SCR_MAP_T_PIC0 + gb_scr_map_pic_ids[(row - 4u) * 16u + (col - 2u)]);
                attr = GB_SCR_MAP_PAL_PICTURE;
            }
            if (id != 0u || attr != 0u) {
                io->put_cell((uint16_t)(0x9800u + ((uint16_t)row << 5) + col), id, attr);
            }
        }
    }
}

static void build_stand(const gb_scr_io_t *io, uint8_t cgb)
{
    uint8_t route = gb_scr_route_shown();
    uint8_t row, col, i, pat[16];
    blank_tile(cgb, pat);
    io->put_tile(GB_SCR_T_BLANK, pat);
    for (i = 0u; i < GB_SCR_FIX_N; i++) {
        gb_scr_stand_fixed_tile(i, cgb, pat);
        io->put_tile((uint8_t)(GB_SCR_T_ET0 + i), pat);
    }
    for (row = 0u; row < 18u; row++) {
        for (col = 0u; col < 20u; col++) {
            uint16_t addr = (uint16_t)(0x9800u + ((uint16_t)row << 5) + col);
            uint8_t id = 0u, at = 0u;
            if (row == 0u) {
                uint8_t idx = shared_idx(route, cgb, GB_SCR_SC_TITLE, col);
                id = TILE_OF(idx);
                if (id) {
                    at = gb_scr_shared_pal[GB_SCR_SC_TITLE];
                }
            } else if (row == 1u) {
                if (disq_field()) {
                    uint8_t idx = shared_idx(route, cgb, GB_SCR_SC_FIELDQ, col);
                    id = TILE_OF(idx);
                    if (id) {
                        at = gb_scr_shared_pal[GB_SCR_SC_FIELDQ];
                    }
                } else if (col >= 14u && col <= 16u) {
                    id = (uint8_t)(GB_SCR_T_ET0 + (col - 14u));
                    at = GB_SCR_PAL_TEXT;
                } else {
                    uint8_t idx = shared_idx(route, cgb, GB_SCR_SC_FIELD_LABEL, col);
                    id = TILE_OF(idx);
                    if (id) {
                        at = gb_scr_shared_pal[GB_SCR_SC_FIELD_LABEL];
                    }
                }
            } else if (row == 2u) {
                uint8_t idx = route_idx(route, cgb, GB_SCR_RC_ROUTE, col);
                id = TILE_OF(idx);
                if (id) {
                    at = gb_scr_route_pal[GB_SCR_RC_ROUTE];
                }
            } else if (row == 3u) {
                uint8_t idx = route_idx(route, cgb, GB_SCR_RC_HEADER, col);
                id = TILE_OF(idx);
                if (id) {
                    at = gb_scr_route_pal[GB_SCR_RC_HEADER];
                }
            } else if (row < 14u) {
                uint8_t ridx = (uint8_t)(row - 4u);       /* display row index 0..9 */
                uint8_t have = have_player_row();
                uint8_t ae = ZP(0xAE);
                if (have && ridx == ae) {
                    if (col < 16u) {
                        id = (uint8_t)(GB_SCR_T_PLAYER0 + col);
                        at = GB_SCR_PAL_YELLOW;
                    }
                } else {
                    uint8_t rec = ridx;
                    if (have && ridx > ae) {
                        rec = (uint8_t)(ridx - 1u);
                    }
                    if (rec > 9u) {
                        rec = 9u;
                    }
                    if (col == 0u) {
                        uint8_t idx = shared_idx(route, cgb, GB_SCR_SC_RANKS, ridx);
                        id = TILE_OF(idx);
                        if (id) {
                            at = gb_scr_shared_pal[GB_SCR_SC_RANKS];
                        }
                    } else if (col < 16u) {
                        uint8_t idx = route_idx(route, cgb, (uint8_t)(GB_SCR_RC_REC0 + rec), col);
                        id = TILE_OF(idx);
                        if (id) {
                            at = gb_scr_route_pal[GB_SCR_RC_REC0];
                        }
                    }
                }
            } else if (row == 14u) {
                if (date_row_present()) {
                    if (col >= 7u && col <= 8u) {
                        uint8_t idx = shared_idx(route, cgb, GB_SCR_SC_DATE_LABEL, col);
                        id = TILE_OF(idx);
                        if (id) {
                            at = gb_scr_shared_pal[GB_SCR_SC_DATE_LABEL];
                        }
                    } else if (col >= 10u && col <= 12u) {
                        id = (uint8_t)(GB_SCR_T_DATE0 + (col - 10u));
                        at = GB_SCR_PAL_CURSOR_DIM;
                    }
                }
            } else {
                uint8_t variant = gb_scr_stand_prompt_variant(row);
                if (variant >= 1u && variant <= 7u) {
                    uint8_t slot = (uint8_t)(GB_SCR_SC_HINT1 + (variant - 1u));
                    uint8_t idx = shared_idx(route, cgb, slot, col);
                    id = TILE_OF(idx);
                    if (id) {
                        at = gb_scr_shared_pal[slot];
                    }
                }
            }
            if (id != 0u || at != 0u) {
                io->put_cell(addr, id, at);
            }
        }
    }
}

void gb_screen_build(const gb_scr_io_t *io, uint8_t cgb, uint8_t kind)
{
    if (kind == 0u) {
        build_map(io, cgb);
    } else {
        build_stand(io, cgb);
    }
}

#ifndef __SDCC
/* host-only reference builders and snapshot: not linked into the target (bank 0 is tight). */
void gb_screen_build_static(const gb_scr_io_t *io, uint8_t cgb, uint8_t kind)
{
    uint8_t i, j, pat[16];
    if (kind == 0u) {
        const uint8_t *src = cgb ? gb_scr_map_tiles_gbc : gb_scr_map_tiles_dmg;
        for (i = 0u; i < GB_SCR_MAP_PIC_N; i++) {
            for (j = 0u; j < 16u; j++) {
                pat[j] = src[((uint16_t)i << 4) + j];
            }
            io->put_tile((uint8_t)(GB_SCR_MAP_T_PIC0 + i), pat);
        }
    } else {
        uint8_t route = gb_scr_route_shown();
        uint8_t mode = cgb ? 0u : 1u;
        uint8_t count = gb_scr_stat_count[route - 1u][mode];
        const uint8_t *base = cgb ? gb_scr_stat_pat_gbc : gb_scr_stat_pat_dmg;
        for (i = 0u; i < count; i++) {
            uint8_t pi = gb_scr_stat_load[route - 1u][mode][i];
            for (j = 0u; j < 16u; j++) {
                pat[j] = base[((uint16_t)pi << 4) + j];
            }
            io->put_tile((uint8_t)(GB_SCR_STAT_ID0 + i), pat);
        }
    }
}
#endif

/* --------------------------------------------------------------------------------------------- */
/* host snapshot builder (not used on the target)                                                */
#ifndef __SDCC
static gb_scr_snapshot_t *s_snap;

static void snap_put_tile(uint8_t id, const uint8_t *pat)
{
    uint8_t i;
    for (i = 0u; i < 16u; i++) {
        s_snap->tiles[id][i] = pat[i];
    }
}

static void snap_put_cell(uint16_t addr, uint8_t tile, uint8_t attr)
{
    uint16_t off = (uint16_t)(addr - 0x9800u);
    s_snap->tilemap[off & 0x3FFu] = tile;
    s_snap->attr[off & 0x3FFu] = attr;
}

void gb_screen_snapshot(gb_scr_snapshot_t *s, uint8_t cgb, uint8_t kind)
{
    gb_scr_io_t io;
    uint16_t i;
    uint8_t *p = (uint8_t *)s;
    for (i = 0u; i < (uint16_t)sizeof(gb_scr_snapshot_t); i++) {
        p[i] = 0u;
    }
    s_snap = s;
    io.put_tile = snap_put_tile;
    io.put_cell = snap_put_cell;
    gb_screen_build_static(&io, cgb, kind);
    gb_screen_build(&io, cgb, kind);
    if (kind == 0u) {
        uint8_t cell, pat[16], pal;
        uint8_t theme = (uint8_t)(g_render_theme & 1u);
        for (cell = 0u; cell < GB_SCR_MAP_DASH_N; cell++) {
            uint16_t addr;
            gb_scr_dash_cell(cgb, theme, g_dash_vals.v, cell, pat, &pal);
            for (i = 0u; i < 16u; i++) {
                s->tiles[GB_SCR_MAP_T_DASH0 + cell][i] = pat[i];
            }
            addr = (uint16_t)(0x9800u + (((uint16_t)(14u + (uint8_t)(cell / 20u)) << 5)) +
                              (uint8_t)(cell % 20u));
            s->tilemap[(uint16_t)(addr - 0x9800u)] = (uint8_t)(GB_SCR_MAP_T_DASH0 + cell);
            s->attr[(uint16_t)(addr - 0x9800u)] = cgb ? (uint8_t)(GB_SCR_MAP_PAL_DASH_TEXT + pal) : 0u;
        }
    }
    for (i = 0u; i < (uint16_t)(GB_SCR_MARKER_TILES * 16u); i++) {
        s->marker_tiles[i] = gb_scr_marker_tiles[i];
    }
    if (kind == 0u) {
        gb_scr_markers_build(s->oam, s->obj_pal, &s->obp0);
    }
    s_snap = 0;
}
#endif
