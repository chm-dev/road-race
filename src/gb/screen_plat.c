/*
 * screen_plat.c - Road Race GB/GBC non-gameplay screens: platform-facing part (GBDK).
 *
 * Thin hardware layer around screens.c: display-off uploads (build through gb_scr_io_t -> VRAM),
 * VBlank-safe dirty writes (queued pair tiles, one prompt row, GBC palette attributes) and the
 * restore of the driving screen through the renderer's platform API.  The pure composition lives
 * in screens.c and is host-checked against tools/gb_host_screens.py.
 *
 * Platform call order (docs/GB_SCREENS_BUILD.md):
 *   - main loop, when g_flow_map_req is set (screen change): gb_screen_map_enter() if g_flow_screen
 *     == 0 else gb_screen_stand_enter();
 *   - every pending frame after gb_map_frame(): gb_screen_map_frame() / gb_screen_stand_frame();
 *   - VBlank (gb_vbl_isr): if gb_screen_active(), call gb_screen_vblank() and return;
 *   - when the leg starts (g_map_pend falls) or the screen ends: gb_screen_leave().
 * The enter functions wait for VBlank, turn the display off via gb_plat_set_lcdc(cgb, 0), clear the
 * STAT mode-0 / LCD interrupt sources, upload with the screen ROM bank mapped and turn the display
 * back on with the renderer's LCDC (BG on, window off, DMG signed layout / GBC $8000).  The VBlank
 * path never re-arms STAT, so the driving raster ISR cannot run while a screen is up.  Map markers
 * are 8x16 OAM objects (VBlank DMAs shadow_OAM before gb_screen_vblank); screen_display_on() keeps
 * LCDC.OBJ on (OBJON|OBJ16), map_frame() rebuilds shadow_OAM + GBC OBJ palette 0 / DMG OBP0 every
 * frame, and gb_screen_leave() hides all 40 entries and restores the driving OBJ mode.  The live
 * dashboard is composed once at map enter from g_dash_vals/g_render_theme (banked helper
 * screen_dash.c + generated screen_dash_data.c in GB_SCREEN_DASH_BANK); no VBlank path is needed.
 * The integrated map path calls gb_plat_obj(0) before the frame, so map_frame() re-asserts the OBJ
 * LCDC bits each frame to keep the map markers visible.
 */
#include <gb/gb.h>
#include <gb/cgb.h>
#include <stdint.h>

#include "screens.h"
#include "gen/screen_dash_data.h"
#include "screen_dash.h"
#include "gb_platform.h"
#include "render.h"
#include "game/state.h"
#include "game/flow.h"
#include "game/race.h"
#include "game/standings.h"

#define SCR_Q 3u

static uint8_t s_active;          /* 0 none, 1 map, 2 standings/name entry/route view */
static uint8_t s_cgb;
/* Banked public screen entries may be called from a banked caller (the integrated game loop runs
 * in bank 14).  Fixed-bank code that switches ROM banks must restore the caller's mapping before
 * returning; CURRENT_BANK tracks it.  screen_upload is a nested helper, so it has its own slot. */
static uint8_t s_api_bank;
static uint8_t s_upload_bank;
static uint8_t s_marker_bank;

/* queued pair-tile patterns (drained by the VBlank handler) */
static uint8_t s_q_n;
static uint8_t s_q_id[SCR_Q];
static uint8_t s_q_pat[SCR_Q][16];

/* map text: next fixed slot to compose (0..GB_SCR_MAP_TEXT_N) */
static uint8_t s_map_text_next;

/* standings: pending fixed tiles (22 slots -> 3 bytes) */
static uint8_t s_fix_mask[3];

/* standings: prompt row jobs (row 15..17, variant GB_SCR_PROMPT_*) */
static uint8_t s_job_n;
static uint8_t s_job_row[4];
static uint8_t s_job_var[4];
static uint8_t s_cur_var[3];      /* variants currently queued/written for rows 15..17 */
static uint8_t s_row_ready;
static uint8_t s_row_row;
static uint8_t s_row_map[20];
static uint8_t s_row_attr[20];

/* standings: state signatures for the per-frame fixed-tile update */
static uint8_t s_last_phase;
static uint8_t s_last_cur;
static uint8_t s_last_ch;
static uint8_t s_last_blink;

/* --------------------------------------------------------------------------------------------- */
static uint16_t tile_addr(uint8_t cgb, uint8_t id)
{
    if (cgb) {
        return (uint16_t)(0x8000u + ((uint16_t)id << 4));
    }
    if (id < 128u) {
        return (uint16_t)(0x9000u + ((uint16_t)id << 4));
    }
    return (uint16_t)(0x8800u + ((uint16_t)(id - 128u) << 4));
}

#define VRAM_COPY16(addr, src) do { \
        volatile uint8_t *vd_ = (volatile uint8_t *)(addr); \
        vd_[0] = (src)[0]; vd_[1] = (src)[1]; vd_[2] = (src)[2]; vd_[3] = (src)[3]; \
        vd_[4] = (src)[4]; vd_[5] = (src)[5]; vd_[6] = (src)[6]; vd_[7] = (src)[7]; \
        vd_[8] = (src)[8]; vd_[9] = (src)[9]; vd_[10] = (src)[10]; vd_[11] = (src)[11]; \
        vd_[12] = (src)[12]; vd_[13] = (src)[13]; vd_[14] = (src)[14]; vd_[15] = (src)[15]; \
    } while (0)

static void vram_put_tile(uint8_t id, const uint8_t *pat)
{
    VRAM_COPY16(tile_addr(s_cgb, id), pat);
}

/* copy a flat run of 16-byte tiles to contiguous VRAM tile area */
static void vram_copy_flat(uint16_t dst, const uint8_t *src, uint8_t n)
{
    volatile uint8_t *d = (volatile uint8_t *)dst;
    while (n != 0u) {
        VRAM_COPY16(d, src);
        d += 16;
        src += 16;
        n--;
    }
}

static void vram_put_cell(uint16_t addr, uint8_t tile, uint8_t attr)
{
    volatile uint8_t *dst = (volatile uint8_t *)addr;
    VBK_REG = VBK_TILES;
    *dst = tile;
    if (s_cgb) {
        VBK_REG = VBK_ATTRIBUTES;
        *dst = attr;
        VBK_REG = VBK_TILES;
    }
}

static void load_palette(uint8_t pal, const uint16_t *words)
{
    uint8_t i;
    BCPS_REG = (uint8_t)(0x80u | ((pal & 7u) << 3));   /* bit 7 auto-increment, bits 0-5 = colour index */
    for (i = 0u; i < 4u; i++) {
        uint16_t w = words[i];
        BCPD_REG = (uint8_t)w;
        BCPD_REG = (uint8_t)(w >> 8);
    }
}

static void load_palettes_map(void)
{
    uint8_t p;
    if (!s_cgb) {
        BGP_REG = 0xE4u;
        return;
    }
    VBK_REG = VBK_TILES;
    for (p = 0u; p < 7u; p++) {
        load_palette(p, gb_scr_pal_map[p]);
    }
}

static void load_palettes_stand(void)
{
    uint8_t p;
    if (!s_cgb) {
        BGP_REG = 0xE4u;
        return;
    }
    VBK_REG = VBK_TILES;
    for (p = 0u; p < 6u; p++) {
        load_palette(p, gb_scr_pal_stand[p]);
    }
}

static void queues_reset(void)
{
    uint8_t i;
    s_q_n = 0u;
    s_map_text_next = 0u;
    for (i = 0u; i < 3u; i++) {
        s_fix_mask[i] = 0u;
    }
    s_job_n = 0u;
    s_row_ready = 0u;
    s_row_row = 0u;
    for (i = 0u; i < 3u; i++) {
        s_cur_var[i] = 0u;
    }
}

static void screen_display_off_and_irqs(uint8_t cgb)
{
    wait_vbl_done();
    gb_plat_set_lcdc(cgb, 0u);
    STAT_REG = 0x00u;
    set_interrupts(VBL_IFLAG);
}

static void oam_hide_all(void)
{
    uint8_t i;
    for (i = 0u; i < 40u; i++) {
        shadow_OAM[i].y = 0u;
        shadow_OAM[i].x = 0u;
        shadow_OAM[i].tile = 0u;
        shadow_OAM[i].prop = 0u;
    }
}

/* OAM shadow + OBJ palette for the current marker state.  The per-frame map function calls this
 * during the frame (GBDK's VBlank handler DMAs shadow_OAM to OAM before gb_screen_vblank runs). */
static void markers_apply(void)
{
    uint16_t pal[4];
    uint8_t obp;
    uint8_t i;
    s_marker_bank = CURRENT_BANK;
    SWITCH_ROM_MBC5(GB_SCREEN_DASH_BANK);
    gb_scr_markers_build((uint8_t *)shadow_OAM, pal, &obp);
    SWITCH_ROM_MBC5(s_marker_bank);
    if (s_cgb) {
        OCPS_REG = 0x80u;            /* auto-increment, OBJ palette 0 */
        for (i = 0u; i < 4u; i++) {
            OCPD_REG = (uint8_t)pal[i];
            OCPD_REG = (uint8_t)(pal[i] >> 8);
        }
    } else {
        OBP0_REG = obp;
    }
}

static void screen_display_on(uint8_t cgb)
{
    SCX_REG = 0u;
    SCY_REG = 0u;
    WY_REG = 0u;
    WX_REG = 7u;
    VBK_REG = VBK_TILES;
    gb_plat_set_lcdc(cgb, 1u);
    /* gb_plat_set_lcdc() leaves OBJ off; the screens (and the driving sprites agent) use
     * 8x16 sprites, so keep OBJ on.  On non-map screens all 40 OAM entries are hidden. */
    LCDC_REG |= (uint8_t)(LCDCF_OBJON | LCDCF_OBJ16);
    set_interrupts(VBL_IFLAG);       /* LCD/STAT interrupt stays off while a screen is up */
}

static void screen_upload(uint8_t kind)
{
    gb_scr_io_t io;
    uint8_t cgb = s_cgb;
    uint8_t row, col;
    s_upload_bank = CURRENT_BANK;
    /* the builder reports only non-blank cells: clear the visible 18x20 BG map cells and (GBC)
     * attributes first (SCX/SCY are 0, WX = 7 disables the window; the screen does not scroll) */
    VBK_REG = VBK_TILES;
    for (row = 0u; row < 18u; row++) {
        volatile uint8_t *d = (volatile uint8_t *)(0x9800u + ((uint16_t)row << 5));
        for (col = 0u; col < 20u; col++) {
            d[col] = 0u;
        }
    }
    if (cgb) {
        VBK_REG = VBK_ATTRIBUTES;
        for (row = 0u; row < 18u; row++) {
            volatile uint8_t *d = (volatile uint8_t *)(0x9800u + ((uint16_t)row << 5));
            for (col = 0u; col < 20u; col++) {
                d[col] = 0u;
            }
        }
        VBK_REG = VBK_TILES;
    }
    SWITCH_ROM_MBC5(GB_SCREEN_BANK);
    if (kind == 0u) {
        /* static map picture tiles: direct contiguous VRAM copies */
        if (cgb) {
            vram_copy_flat((uint16_t)(0x8000u + ((uint16_t)GB_SCR_MAP_T_PIC0 << 4)), gb_scr_map_tiles_gbc,
                           GB_SCR_MAP_PIC_N);
        } else {
            /* signed tile addressing: ids < 128 at $9000, ids >= 128 at $8800 */
            vram_copy_flat((uint16_t)(0x9000u + ((uint16_t)GB_SCR_MAP_T_PIC0 << 4)), gb_scr_map_tiles_dmg,
                           GB_SCR_MAP_PIC_N);
        }
        /* three 8x16 marker objects in the unused sprite slots 234..239 (GBC bank 0, DMG
         * $8000 addressing); they do not collide with the screens' BG ids (max 233) */
        vram_copy_flat((uint16_t)(0x8000u + ((uint16_t)GB_SCR_MARKER_TILE_ARROW << 4)),
                       gb_scr_marker_tiles, GB_SCR_MARKER_TILES);
        /* live 80-cell dashboard: compose each cell from the renderer-derived model for the current
         * theme and last driving values, upload its tile and its BG map cell/attribute.  Values are
         * frozen while the map is up (the renderer fills g_dash_vals only in driving frames), so the
         * static enter upload is enough; no per-frame dashboard work or extra VBlank path. */
        {
            uint8_t cell, drow = 14u, dcol = 0u, pat[16], pal;
            uint8_t theme = (uint8_t)(g_render_theme & 1u);
            SWITCH_ROM_MBC5(GB_SCREEN_DASH_BANK);
            for (cell = 0u; cell < GB_SCR_MAP_DASH_N; cell++) {
                uint8_t id = (uint8_t)(GB_SCR_MAP_T_DASH0 + cell);
                gb_scr_dash_cell(cgb, theme, g_dash_vals.v, cell, pat, &pal);
                vram_put_tile(id, pat);
                vram_put_cell((uint16_t)(0x9800u + ((uint16_t)drow << 5) + dcol), id,
                              cgb ? (uint8_t)(GB_SCR_MAP_PAL_DASH_TEXT + pal) : 0u);
                dcol++;
                if (dcol == 20u) {
                    dcol = 0u;
                    drow++;
                }
            }
            SWITCH_ROM_MBC5(GB_SCREEN_BANK);
        }
    } else {
        /* static text tiles: precomposed patterns live in GB_SCREEN_PAT_BANK */
        uint8_t route = gb_scr_route_shown();
        uint8_t mode = cgb ? 0u : 1u;
        uint8_t count = gb_scr_stat_count[route - 1u][mode];
        uint8_t i;
        const uint8_t *base;
        SWITCH_ROM_MBC5(GB_SCREEN_PAT_BANK);
        base = cgb ? gb_scr_stat_pat_gbc : gb_scr_stat_pat_dmg;
        for (i = 0u; i < count; i++) {
            uint8_t pi = gb_scr_stat_load[route - 1u][mode][i];
            VRAM_COPY16(tile_addr(cgb, (uint8_t)(GB_SCR_STAT_ID0 + i)), base + ((uint16_t)pi << 4));
        }
        SWITCH_ROM_MBC5(GB_SCREEN_BANK);
    }
    io.put_tile = vram_put_tile;
    io.put_cell = vram_put_cell;
    gb_screen_build(&io, cgb, kind);
    SWITCH_ROM_MBC5(s_upload_bank);
}

/* --------------------------------------------------------------------------------------------- */
uint8_t gb_screen_active(void)
{
    return (uint8_t)(s_active != 0u);
}

void gb_screen_map_enter(void)
{
    uint8_t cgb = g_render_cgb;
    s_api_bank = CURRENT_BANK;
    s_active = 1u;
    s_cgb = cgb;
    queues_reset();
    screen_display_off_and_irqs(cgb);
    screen_upload(0u);
    SWITCH_ROM_MBC5(GB_SCREEN_BANK);
    load_palettes_map();
    markers_apply();
    SWITCH_ROM_MBC5(s_api_bank);
    g_flow_map_req = 0u;
    g_flow_tx_dirty = 0u;
    s_map_text_next = GB_SCR_MAP_TEXT_N;   /* the enter upload already built every text tile */
    screen_display_on(cgb);
}

void gb_screen_stand_enter(void)
{
    uint8_t cgb = g_render_cgb;
    uint8_t row;
    s_api_bank = CURRENT_BANK;
    s_active = 2u;
    s_cgb = cgb;
    queues_reset();
    screen_display_off_and_irqs(cgb);
    screen_upload(1u);
    SWITCH_ROM_MBC5(GB_SCREEN_BANK);
    load_palettes_stand();
    SWITCH_ROM_MBC5(s_api_bank);
    s_last_phase = g_stand_phase;
    s_last_cur = g_stand_cur;
    s_last_ch = g_stand_ch;
    s_last_blink = (uint8_t)(((ZP(0x02) & 8u) == 0u) ? 1u : 0u);
    for (row = 15u; row <= 17u; row++) {
        s_cur_var[row - 15u] = gb_scr_stand_prompt_variant(row);
    }
    oam_hide_all();                  /* standings/name entry/route view use no sprites */
    g_stand_dirty = 0u;
    g_flow_map_req = 0u;
    screen_display_on(cgb);
}

void gb_screen_map_frame(void)
{
    if (s_active != 1u) {
        return;
    }
    s_api_bank = CURRENT_BANK;
    /* the integrated map path calls gb_plat_obj(0) before this function every frame; keep the
     * marker OAM objects enabled while the map screen owns the display */
    LCDC_REG |= (uint8_t)(LCDCF_OBJON | LCDCF_OBJ16);
    if (g_flow_tx_dirty) {
        g_flow_tx_dirty = 0u;
        s_map_text_next = 0u;
    }
    /* Markers are rebuilt every frame from the flow state (visited mask, FROM/TO cities, race
     * completed status) and the ZP(0x02) flash phase, so any flow update is picked up without
     * needing g_flow_tx_dirty; g_flow_tx_dirty still restarts the map text tiles. */
    SWITCH_ROM_MBC5(GB_SCREEN_BANK);
    markers_apply();
    if (s_q_n == 0u && s_map_text_next < GB_SCR_MAP_TEXT_N) {
        uint8_t n = 0u;
        while (n < SCR_Q && s_map_text_next < GB_SCR_MAP_TEXT_N) {
            gb_scr_map_text_tile(s_map_text_next, s_cgb, s_q_pat[n]);
            s_q_id[n] = (uint8_t)(GB_SCR_MAP_T_TEXT0 + s_map_text_next);
            n++;
            s_map_text_next++;
        }
        s_q_n = n;
    }
    SWITCH_ROM_MBC5(s_api_bank);
}

static void fix_mark(uint8_t slot)
{
    if (slot < GB_SCR_FIX_N) {
        s_fix_mask[slot >> 3] |= (uint8_t)(1u << (slot & 7u));
    }
}

static void fix_mark_all(void)
{
    uint8_t i;
    for (i = 0u; i < GB_SCR_FIX_N; i++) {
        fix_mark(i);
    }
}

static void fix_mark_cursor_cell(uint8_t cell)
{
    if (cell < 17u) {
        /* name cell 0..16 is player-row cell 3..19 (rank cells 0..1 and cell 2 are fixed) */
        fix_mark((uint8_t)(GB_SCR_FIX_PLAYER0 + ((uint8_t)(cell + 3u) >> 1)));
    } else if (cell < 21u) {
        uint8_t pair = (cell <= 18u) ? 0u : ((cell == 19u) ? 1u : 2u);
        fix_mark((uint8_t)(GB_SCR_FIX_DATE0 + pair));
    }
}

static void job_push(uint8_t row, uint8_t variant)
{
    if (s_job_n < 4u) {
        s_job_row[s_job_n] = row;
        s_job_var[s_job_n] = variant;
        s_job_n++;
    }
}

void gb_screen_stand_frame(void)
{
    uint8_t blink;
    uint8_t need_all = 0u;
    uint8_t guard;

    if (s_active != 2u) {
        return;
    }
    s_api_bank = CURRENT_BANK;
    blink = (uint8_t)(((ZP(0x02) & 8u) == 0u) ? 1u : 0u);
    if (g_stand_dirty || g_stand_phase != s_last_phase) {
        need_all = 1u;
    } else if (g_stand_cur != s_last_cur) {
        if (g_stand_phase == 0u) {
            fix_mark_cursor_cell(s_last_cur);
            fix_mark_cursor_cell(g_stand_cur);
        }
    } else if (g_stand_ch != s_last_ch) {
        if (g_stand_phase == 0u) {
            fix_mark_cursor_cell(g_stand_cur);
        }
    } else if (blink != s_last_blink) {
        if (g_stand_phase == 0u && g_stand_cur < 21u) {
            fix_mark_cursor_cell(g_stand_cur);
        }
    }
    if (need_all) {
        fix_mark_all();
    }
    g_stand_dirty = 0u;
    s_last_phase = g_stand_phase;
    s_last_cur = g_stand_cur;
    s_last_ch = g_stand_ch;
    s_last_blink = blink;

    /* prompt handshake: each call draws the next prompt state, then tells the flow it is drawn */
    guard = 4u;
    while (guard != 0u && g_flow_screen == 1u && ZP(0xAE) < 10u) {
        guard--;
        if (g_stand_phase == 1u) {
            job_push(17u, GB_SCR_PROMPT_ANY);
            s_cur_var[2] = GB_SCR_PROMPT_ANY;
            gb_stand_prompt_drawn();
        } else if (g_stand_phase == 2u) {
            job_push(15u, GB_SCR_PROMPT_CON1);
            job_push(16u, GB_SCR_PROMPT_CON2);
            s_cur_var[0] = GB_SCR_PROMPT_CON1;
            s_cur_var[1] = GB_SCR_PROMPT_CON2;
            gb_stand_prompt_drawn();
        } else {
            break;
        }
    }

    if (s_q_n == 0u) {
        uint8_t n = 0u;
        if (s_job_n != 0u && !s_row_ready) {
            uint8_t j;
            uint8_t route = gb_scr_route_shown();
            SWITCH_ROM_MBC5(GB_SCREEN_BANK);
            gb_scr_prompt_row(s_cgb, route, s_job_var[0], s_row_map, s_row_attr);
            SWITCH_ROM_MBC5(s_api_bank);
            s_row_row = s_job_row[0];
            s_row_ready = 1u;
            for (j = 1u; j < s_job_n; j++) {
                s_job_row[j - 1u] = s_job_row[j];
                s_job_var[j - 1u] = s_job_var[j];
            }
            s_job_n--;
        }
        if ((s_fix_mask[0] | s_fix_mask[1] | s_fix_mask[2]) != 0u) {
            uint8_t slot;
            SWITCH_ROM_MBC5(GB_SCREEN_BANK);
            for (slot = 0u; slot < GB_SCR_FIX_N && n < SCR_Q; slot++) {
                if (s_fix_mask[slot >> 3] & (uint8_t)(1u << (slot & 7u))) {
                    gb_scr_stand_fixed_tile(slot, s_cgb, s_q_pat[n]);
                    s_q_id[n] = (uint8_t)(GB_SCR_T_ET0 + slot);
                    s_fix_mask[slot >> 3] &= (uint8_t)~(1u << (slot & 7u));
                    n++;
                }
            }
            SWITCH_ROM_MBC5(s_api_bank);
            s_q_n = n;
        }
    }
}

void gb_screen_vblank(void)
{
    uint8_t i, q;
    if (!s_active) {
        return;
    }
    if (s_cgb) {
        VBK_REG = VBK_TILES;
    }
    for (q = 0u; q < s_q_n; q++) {
        volatile uint8_t *dst = (volatile uint8_t *)tile_addr(s_cgb, s_q_id[q]);
        const uint8_t *src = s_q_pat[q];
        for (i = 0u; i < 16u; i++) {
            dst[i] = src[i];
        }
    }
    s_q_n = 0u;
    if (s_row_ready) {
        volatile uint8_t *row = (volatile uint8_t *)(uint16_t)(0x9800u + ((uint16_t)s_row_row << 5));
        for (i = 0u; i < 20u; i++) {
            row[i] = s_row_map[i];
        }
        if (s_cgb) {
            VBK_REG = VBK_ATTRIBUTES;
            for (i = 0u; i < 20u; i++) {
                row[i] = s_row_attr[i];
            }
            VBK_REG = VBK_TILES;
        }
        s_row_ready = 0u;
    }
}

void gb_screen_leave(void)
{
    uint8_t cgb;
    const uint8_t *bk;
    if (!s_active) {
        return;
    }
    cgb = g_render_cgb;
    screen_display_off_and_irqs(cgb);
    s_active = 0u;
    queues_reset();
    /* Hide every marker entry; the driving sprites' OAM builder rewrites all 40 entries when
     * the leg resumes (GBDK's VBlank DMA transfers whichever shadow is current). */
    oam_hide_all();
    /* driving screen: the renderer's own display-off upload (tiles, map, attrs, palettes, window row) */
    gb_plat_boot(cgb, (uint8_t)(g_render_theme & 1u));
    bk = gb_render_bank(g_active_bank);
    SCX_REG = bk[0];
    SCY_REG = bk[1];
    VBK_REG = VBK_TILES;
    gb_plat_set_lcdc(cgb, 1u);
    /* gb_plat_set_lcdc() clears OBJ; restore the driving sprite mode expected by the sprites
     * agent (8x16 OBJ, all 40 entries hidden until its OAM builder runs). */
    LCDC_REG |= (uint8_t)(LCDCF_OBJON | LCDCF_OBJ16);
    STAT_REG = STATF_MODE00;
    set_interrupts(VBL_IFLAG | LCD_IFLAG);
}
