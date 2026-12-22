/*
 * gb_platform.c - Road Race GB/GBC platform: VRAM / ROM-bank uploads, message window row,
 * dashboard base tiles and the dynamic dashboard cell queue (values -> pattern -> tile bytes,
 * written to VRAM in VBlank).  Bank 0 code; banked ROM data is read with SWITCH_ROM_MBC5.
 * VBlank-safe helpers: gb_plat_msg_vblank, gb_plat_apply_gbc_event, gb_plat_dash_vblank,
 * gb_plat_dash_busy (no banked calls in them).
 */
#include <gb/gb.h>
#include <stdint.h>
#include "gb_platform.h"
#include "screens.h"
#include "render.h"
#include "gen/gb_render_data.h"

/* fixed tables copied from gb_render_data.c (bank 14): this bank-0 code reads them directly */
static const uint8_t s_blank_tile[16] = {0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0};
static const uint16_t s_dash_pal[12] = {0,22165,12352,32402,0,22165,11097,4820,0,22165,24255,19999};
static const uint16_t s_msg_pal[4] = {28041,7520,0,0};

uint8_t g_plat_cgb;
uint8_t g_msg_cells[GB_WIN_ROWS][16];
uint8_t g_msg_dirty;
uint8_t g_dash_q_ready;
uint8_t g_dash_q_cell[4];
uint8_t g_dash_q_pal[4];
uint8_t g_dash_q_attr[4];
uint8_t g_dash_q_tile[4][16];

static uint8_t s_dash_cur[80][16];
static uint8_t s_dash_cur_pal[80];
static uint8_t s_dash_rec_val[GB_DYN_RECORDS];
static uint8_t s_dash_work[GB_DYN_RECORDS];
static uint8_t s_dash_in_last[GB_DASH_VAR_COUNT];
static uint8_t s_rec_cell[GB_DYN_RECORDS];
static uint8_t s_rec_var[GB_DYN_RECORDS];
static uint8_t s_rec_count[GB_DYN_RECORDS];
static uint8_t s_dash_theme;
static uint8_t s_dash_cgb;
static uint8_t s_tile_a[16];
static uint8_t s_tile_b[16];

/* ---- VRAM helpers ---- */
static void vram_write(uint16_t dst, const uint8_t *src, uint16_t n)
{
    volatile uint8_t *d = (volatile uint8_t *)dst;
    while (n) {
        *d++ = *src++;
        n--;
    }
}

static void vram_fill(uint16_t dst, uint8_t v, uint16_t n)
{
    volatile uint8_t *d = (volatile uint8_t *)dst;
    while (n) {
        *d++ = v;
        n--;
    }
}

/* Logical BG tile id -> VRAM address.  GBC: bank 0 tiles ($8000 + 16*id).  DMG: LCDC.4 = 0,
 * id 0..127 -> $9000 + 16*id (hardware slots 256..383), id 128..180 -> $8800 + 16*(id-128)
 * (hardware slots 128..180).  Slots 0..127 stay free for sprites. */
static uint16_t tile_addr(uint8_t id)
{
    if (g_plat_cgb) {
        return (uint16_t)(0x8000u + ((uint16_t)id << 4));
    }
    if (id < 128u) {
        return (uint16_t)(0x9000u + ((uint16_t)id << 4));
    }
    return (uint16_t)(0x8800u + ((uint16_t)(id - 128u) << 4));
}

/* Copy `count` tiles from a banked ROM array; the current bank is restored to 0 afterwards.
 * GBDK set_bkg_data (library assembly) does the block copy using the same tile-slot mapping
 * as tile_addr() below (LCDC.4 / id >= 128) and writes under the current VBK bank. */
static void put_tiles_banked(uint8_t id, const uint8_t *src, uint8_t count, uint8_t bank)
{
    SWITCH_ROM_MBC5(bank);
    set_bkg_data(id, count, src);
    SWITCH_ROM_MBC5(0);
}

/* write the 4 colours of one GBC BG palette: BCPS = auto-increment | (palette << 3) selects byte 0
 * of the palette; 4 colours = 8 bytes fill the palette exactly (no spill into the next palette) */
static void set_gbc_palette(uint8_t pal, const uint16_t *words)
{
    uint8_t i;
    BCPS_REG = (uint8_t)(0x80u | ((pal & 7u) << 3));
    for (i = 0; i < 4u; i++) {
        uint16_t w = words[i];
        BCPD_REG = (uint8_t)w;
        BCPD_REG = (uint8_t)(w >> 8);
    }
}

/* ---- boot ---- */
void gb_plat_boot(uint8_t cgb, uint8_t theme) GB_BANKED
{
    uint8_t i;
    g_plat_cgb = cgb;
    /* the per-line tables hold 144 entries per page; the tails (entries 144..255) are never
     * written by the builder.  Zero them once so a stray STAT IRQ can never read a stale event
     * byte (pages: SCX 0x000..0x0FF, SCY 0x100..0x1FF, EV 0x200..0x2FF). */
    for (i = 0; i < 2u; i++) {
        uint8_t *bk = gb_render_bank(i);
        uint8_t j;
        for (j = 0u; j < 112u; j++) {
            bk[144u + j] = 0u;
            bk[GB_RBANK_SCY_OFF + 144u + j] = 0u;
            bk[GB_RBANK_EV_OFF + 144u + j] = 0u;
        }
    }
    set_bkg_data(GB_TILE_BLANK, 1u, s_blank_tile);
    put_tiles_banked(GB_TILE_FIXED, gb_fixed_tiles, 36u, GB_RENDER_BANK_GB_FIXED_TILES);
    SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_GLYPH_TILES);
    set_bkg_data((uint8_t)GB_TILE_GLYPH, 28u, gb_glyph_tiles);
    SWITCH_ROM_MBC5(0);
    gb_plat_load_pool(1u);                       /* mesa terrain $0A (set index 1) */
    SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_INIT_MAP);
    set_bkg_tiles(0u, 0u, 32u, 32u, gb_init_map);
    SWITCH_ROM_MBC5(0);
    if (cgb) {
        VBK_REG = VBK_ATTRIBUTES;
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_INIT_ATTR);
        set_bkg_tiles(0u, 0u, 32u, 32u, gb_init_attr);
        SWITCH_ROM_MBC5(0);
        VBK_REG = VBK_TILES;
    }
    vram_fill(0x9C00u, 0u, (uint16_t)(32u * GB_WIN_ROWS));   /* window rows 0..2 cells (blank) */
    if (cgb) {
        VBK_REG = VBK_ATTRIBUTES;
        vram_fill(0x9C00u, GB_PAL_MSG, (uint16_t)(32u * GB_WIN_ROWS));
        VBK_REG = VBK_TILES;
        {
            uint8_t p, j;
            for (p = 0u; p < 3u; p++) {
                uint16_t words[4];
                for (j = 0u; j < 4u; j++) {
                    words[j] = s_dash_pal[p * 4u + j];
                }
                set_gbc_palette((uint8_t)(GB_PAL_TEXT + p), words);
            }
        }
        set_gbc_palette(GB_PAL_MSG, s_msg_pal);
        /* palettes 0/1 are written at the first VBlank from the event schedule */
        BCPS_REG = (uint8_t)(0x80u | ((GB_PAL_HZ & 7u) << 3));
        for (i = 0u; i < 16u; i++) {
            BCPD_REG = 0x00u;
        }
    } else {
        BGP_REG = 0xE4u;
        OBP0_REG = 0xE4u;
        OBP1_REG = 0xE4u;
    }
    WY_REG = 0u;
    WX_REG = 7u;
    gb_plat_set_theme(theme, cgb);
}

void gb_plat_set_theme(uint8_t theme, uint8_t cgb) GB_BANKED
{
    g_plat_cgb = cgb;
    theme &= 1u;
    if (cgb) {
        put_tiles_banked(GB_TILE_DASH, gb_dash_base_gbc + (uint16_t)theme * 1280u, 80u,
                         GB_RENDER_BANK_GB_DASH_BASE_GBC);
        VBK_REG = VBK_ATTRIBUTES;
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DASH_BASE_PAL);
        {
            /* dashboard cells = map rows 0..3, cols 0..19 (20 cells per row); walk rows/cols
             * without the /20 %20 divisions (each was a library divu8 call) */
            const uint8_t *pp = gb_dash_base_pal + (uint16_t)theme * 80u;
            uint8_t row, col;
            for (row = 0u; row < 4u; row++) {
                volatile uint8_t *a = (volatile uint8_t *)(uint16_t)(0x9800u + ((uint16_t)row << 5));
                for (col = 0u; col < 20u; col++) {
                    a[col] = (uint8_t)(*pp++ + GB_PAL_TEXT);
                }
            }
        }
        SWITCH_ROM_MBC5(0);
        VBK_REG = VBK_TILES;
    } else {
        put_tiles_banked(GB_TILE_DASH, gb_dash_base_dmg + (uint16_t)theme * 1280u, 80u,
                         GB_RENDER_BANK_GB_DASH_BASE_DMG);
    }
    gb_plat_dash_shadow_reset(theme, cgb);
}

void gb_plat_load_pool(uint8_t seti) GB_BANKED
{
    const gb_pool_desc_t *d;
    uint8_t count;
    uint8_t bank;
    const uint8_t *tiles;
    const uint8_t *map;
    if (seti >= GB_HZ_SETS) {
        return;
    }
    /* gb_pool_desc lives in gb_render_data.c (bank 14): read the descriptor with its bank mapped,
     * then copy the fields out before switching to the set's tile/map bank. */
    SWITCH_ROM_MBC5(GB_RENDER_DATA_BANK);
    d = &gb_pool_desc[seti];
    count = d->count;
    bank = d->bank;
    tiles = d->tiles;
    map = d->map;
    SWITCH_ROM_MBC5(bank);
    set_bkg_data((uint8_t)GB_TILE_POOL, count, tiles);
    set_bkg_tiles(0u, 29u, 32u, 3u, map);
    SWITCH_ROM_MBC5(0);
}

/* ---- message window rows (staged in WRAM, copied to $9C00 by the VBlank handler) ---- */
void gb_plat_msg_prepare(uint8_t idx) GB_BANKED             /* message line idx (0..GB_MSG_COUNT-1) in row 0 */
{
    gb_plat_msg_prepare_row(0u, idx);
}

void gb_plat_msg_prepare_row(uint8_t row, uint8_t idx) GB_BANKED   /* table row idx in window row 0..2 */
{
    uint8_t i;
    if (row >= GB_WIN_ROWS || idx >= GB_MSG_ROW_COUNT) {
        return;
    }
    SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_MSG_ROWS);
    for (i = 0u; i < 16u; i++) {
        g_msg_cells[row][i] = (uint8_t)(GB_TILE_GLYPH + gb_msg_rows[(uint16_t)idx * 16u + i]);
    }
    SWITCH_ROM_MBC5(0);
    g_msg_dirty |= (uint8_t)(1u << row);
}

/* ---- dynamic dashboard ---------------------------------------------------------------------
 * 37 variable cells (33 single-variable, 3 multi-variable composed from per-variable pixel masks,
 * one multi-variable cell 24 left at its base pattern).  */
void gb_plat_dash_shadow_reset(uint8_t theme, uint8_t cgb)
{
    uint8_t i, r;
    s_dash_theme = theme & 1u;
    s_dash_cgb = cgb;
    {
        const uint8_t *src;
        uint8_t *dst;
        if (cgb) {
            SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DASH_BASE_GBC);
            src = gb_dash_base_gbc + (uint16_t)s_dash_theme * 1280u;
        } else {
            SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DASH_BASE_DMG);
            src = gb_dash_base_dmg + (uint16_t)s_dash_theme * 1280u;
        }
        dst = &s_dash_cur[0][0];
        for (i = 0u; i < 80u; i++) {
            for (r = 0u; r < 16u; r++) {
                *dst++ = *src++;
            }
        }
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DASH_BASE_PAL);
        src = gb_dash_base_pal + (uint16_t)s_dash_theme * 80u;
        dst = &s_dash_cur_pal[0];
        for (i = 0u; i < 80u; i++) {
            *dst++ = *src++;
        }
        SWITCH_ROM_MBC5(0);
    }
    SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_REC_CELL);
    for (r = 0u; r < GB_DYN_RECORDS; r++) {
        s_rec_cell[r] = gb_dyn_rec_cell[r];
        s_rec_var[r] = gb_dyn_rec_var[r];
        s_rec_count[r] = gb_dyn_rec_count[r];
        s_dash_rec_val[r] = 0xFFu;
        s_dash_work[r] = 0xFFu;
    }
    SWITCH_ROM_MBC5(0);
    for (i = 0u; i < GB_DASH_VAR_COUNT; i++) {
        s_dash_in_last[i] = 0xFFu;
    }
    g_dash_q_ready = 0u;
}

static void dash_load_pattern(uint16_t pid, uint8_t *out)
{
    const uint8_t *src;
    uint8_t y;
    if (s_dash_cgb) {
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_GBC_TILES);
        src = gb_dyn_gbc_tiles + pid * 16u;
    } else {
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_DMG_TILES);
        src = gb_dyn_dmg_tiles + pid * 16u;
    }
    for (y = 0u; y < 16u; y++) {
        out[y] = src[y];
    }
}

static uint8_t dash_pattern_pal(uint16_t pid)
{
    uint8_t p;
    SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_GBC_PAL);
    p = gb_dyn_gbc_pal[pid];
    return p;
}

static void dash_compute_cell(uint8_t cell, uint8_t *out, uint8_t *out_pal)
{
    uint8_t r, nrec = 0u, single = 0xFFu;
    uint16_t base_pid, off;

    for (r = 0u; r < GB_DYN_RECORDS; r++) {
        if (s_rec_cell[r] == cell) {
            nrec++;
            single = r;
        }
    }
    if (nrec == 0u) {
        for (r = 0u; r < 16u; r++) {
            out[r] = s_dash_cur[cell][r];
        }
        *out_pal = s_dash_cur_pal[cell];
        return;
    }
    if (nrec == 1u) {
        r = single;
        if (s_dash_work[r] != 0xFFu) {
            SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_REC_PATS_OFF);
            off = gb_dyn_rec_pats_off[r];
            SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_PATS);
            base_pid = gb_dyn_pats[off + s_dash_work[r]];
            dash_load_pattern(base_pid, out);
            *out_pal = s_dash_cgb ? dash_pattern_pal(base_pid) : 0u;
            return;
        }
    }
    /* multi-variable cell: base pattern + masked pixels of each variable's variant */
    SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DASH_BASE_PID);
    base_pid = gb_dash_base_pid[(uint16_t)s_dash_theme * 80u + cell];
    SWITCH_ROM_MBC5(0);
    if (base_pid == 0xFFFFu) {
        for (r = 0u; r < 16u; r++) {
            out[r] = s_dash_cur[cell][r];
        }
        *out_pal = s_dash_cur_pal[cell];
        return;
    }
    dash_load_pattern(base_pid, out);
    *out_pal = s_dash_cgb ? dash_pattern_pal(base_pid) : 0u;
    for (r = 0u; r < GB_DYN_RECORDS; r++) {
        uint8_t y;
        uint16_t pid, moff;
        if (s_rec_cell[r] != cell || s_dash_work[r] == 0xFFu) {
            continue;
        }
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_REC_PATS_OFF);
        off = gb_dyn_rec_pats_off[r];
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_PATS);
        pid = gb_dyn_pats[off + s_dash_work[r]];
        if (pid == base_pid) {
            continue;
        }
        dash_load_pattern(pid, s_tile_b);
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_REC_MASK_OFF);
        moff = gb_dyn_rec_mask_off[r];
        SWITCH_ROM_MBC5(GB_RENDER_BANK_GB_DYN_MASKS);
        for (y = 0u; y < 8u; y++) {
            uint8_t m = gb_dyn_masks[moff + y];
            out[y * 2u] = (uint8_t)((out[y * 2u] & (uint8_t)~m) | (s_tile_b[y * 2u] & m));
            out[y * 2u + 1u] = (uint8_t)((out[y * 2u + 1u] & (uint8_t)~m) | (s_tile_b[y * 2u + 1u] & m));
        }
    }
}

void gb_plat_dash_poll(const gb_dash_vals_t *vals, uint8_t cgb, uint8_t theme) GB_BANKED
{
    uint8_t i, r, changed = 0u;
    uint8_t dirty[10];

    if (g_dash_q_ready != 0u) {
        return;
    }
    if (s_dash_cgb != cgb || s_dash_theme != (theme & 1u)) {
        return;
    }
    for (i = 0u; i < GB_DASH_VAR_COUNT; i++) {
        if (s_dash_in_last[i] != vals->v[i]) {
            changed = 1u;
            break;
        }
    }
    if (!changed) {
        return;
    }
    for (i = 0u; i < GB_DASH_VAR_COUNT; i++) {
        s_dash_in_last[i] = vals->v[i];
    }
    for (i = 0u; i < 10u; i++) {
        dirty[i] = 0u;
    }
    for (r = 0u; r < GB_DYN_RECORDS; r++) {
        uint8_t v = vals->v[s_rec_var[r]];
        if (v >= s_rec_count[r]) {
            v = (uint8_t)(s_rec_count[r] - 1u);
        }
        s_dash_work[r] = v;
        if (v != s_dash_rec_val[r]) {
            uint8_t c = s_rec_cell[r];
            dirty[c >> 3] |= (uint8_t)(1u << (c & 7u));
        }
    }
    for (i = 0u; i < 80u; i++) {
        uint8_t bit = (uint8_t)(1u << (i & 7u));
        if (!(dirty[i >> 3] & bit)) {
            continue;
        }
        if (g_dash_q_ready >= 4u) {
            break;
        }
        {
            uint8_t pal = 0u, same = 1u;
            dash_compute_cell(i, s_tile_a, &pal);
            for (r = 0u; r < 16u; r++) {
                if (s_tile_a[r] != s_dash_cur[i][r]) {
                    same = 0u;
                    break;
                }
            }
            if (!same || (cgb && pal != s_dash_cur_pal[i])) {
                uint8_t q = g_dash_q_ready;
                g_dash_q_cell[q] = i;
                g_dash_q_pal[q] = pal;
                g_dash_q_attr[q] = (uint8_t)((cgb && pal != s_dash_cur_pal[i]) ? 1u : 0u);
                for (r = 0u; r < 16u; r++) {
                    g_dash_q_tile[q][r] = s_tile_a[r];
                    s_dash_cur[i][r] = s_tile_a[r];
                }
                s_dash_cur_pal[i] = pal;
                g_dash_q_ready = (uint8_t)(q + 1u);
            }
        }
        for (r = 0u; r < GB_DYN_RECORDS; r++) {
            if (s_rec_cell[r] == i) {
                s_dash_rec_val[r] = s_dash_work[r];
            }
        }
    }
    SWITCH_ROM_MBC5(0);
}

/* ---- screens API wrappers: banked entry points into the bank-0 screen_plat.c (see header) ---- */
void gb_plat_scr_map_enter(void) GB_BANKED
{
    gb_screen_map_enter();
}

void gb_plat_scr_map_frame(void) GB_BANKED
{
    gb_screen_map_frame();
}

void gb_plat_scr_stand_enter(void) GB_BANKED
{
    gb_screen_stand_enter();
}

void gb_plat_scr_stand_frame(void) GB_BANKED
{
    gb_screen_stand_frame();
}

void gb_plat_scr_leave(void) GB_BANKED
{
    gb_screen_leave();
}


void gb_plat_scr_vblank(void) GB_BANKED
{
    gb_screen_vblank();
}
