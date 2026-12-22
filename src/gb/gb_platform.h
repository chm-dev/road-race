/*
 * gb_platform.h - Road Race GB/GBC platform layer: VRAM/ROM-bank uploads, dashboard dynamic
 * updates, message window rows, sprite-tile allocation and the VBlank-safe LCDC/palette helpers.
 *
 * Banking: the SWITCH_ROM users stay in bank 0 (gb_platform.c: boot, theme, pool, message
 * prepare, dashboard shadow/poll) and are GB_BANKED because banked callers reach them through
 * the bcall runtime (which restores the caller's bank; gb_plat_dash_shadow_reset is only called
 * from bank-0 setup code, so it stays plain).  The VBlank-safe helpers live in gb_platform_vbl.c
 * (bank 14) and never switch ROM banks: gb_plat_obj, gb_plat_msg_vblank,
 * gb_plat_apply_gbc_event, gb_plat_dash_vblank and gb_plat_dash_busy are plain direct calls for
 * the bank-14 VBlank handler / main loop (no bcall per line/frame); only gb_plat_set_lcdc has
 * bank-0 callers and stays GB_BANKED (gb_plat_set_lcdc_local is the plain same-bank entry).
 */
#ifndef GB_PLATFORM_H
#define GB_PLATFORM_H

#include <stdint.h>
#include "render.h"

/* ---- tile-slot allocation (see docs/GB_STAGE0_MEASUREMENTS.md) ----------------------------
 * Logical BG tile ids (both machines, generated in gb_render_data.h):
 *   0 blank, 1..36 fixed playfield, 37..73 horizon pool, 74..153 dashboard cells, 154..181
 *   message glyphs (28: 27 Atari glyphs + a hand-made X for the pause EXIT entry).
 * GBC: all BG tiles are in VRAM bank 0 ($8000 + 16*id), BG map attributes select palette 0..7
 *      (bank bit 3 = 0); sprite tiles use VRAM bank 1 ($8000..$97FF, 256 tile slots) selected per
 *      OAM object with attribute bit 3; sprite palettes are OBP0..7 (OCPS/OCPD).
 * DMG: LCDC.4 = 0 signed BG layout: BG tile id 0..127 -> hardware slot 256+id ($9000-$97FF),
 *      BG id 128..181 -> hardware slot 128..181 ($8800-$8D5F).  Hardware slots 0..127
 *      ($8000-$87FF) are sprite-only; slots 182..255 are unused by the BG and free for shared
 *      sprite tiles.  -> sprites: exclusive slots 0..127, then shared slots 182..255.
 * Sprite tile mapping (gb_spr_upload.c / gb_game_main.c): OAM tile byte = t (8x16 pair start,
 *   even).  GBC: t is the VRAM bank-1 slot.  DMG: t < 128 stays t, t >= 128 is moved to t + 54
 *   (slots 182..235 of the 8x16-set range 0..181, slot 181 stays unused).
 * OAM: g_spr_oam[160] sits on a 256-byte-aligned WRAM page (__at(0xCE00), src/gb/game/sprites.c)
 *      and is the OAM DMA source (SET_SHADOW_OAM_ADDRESS at boot); gb_oam_build fills it and
 *      vsync() runs the OAM DMA every VBlank.  LCDC.1 OBJON / LCDC.2 OBJ16 are enabled by
 *      gb_plat_obj(1) while the driving screen shows sprites; gb_plat_obj(0) turns them off for
 *      the map/standings screens and the test mode (the screens own OBJ/OAM while active).
 * ------------------------------------------------------------------------------------------ */
#define GB_GBC_BG_TILE_BANK 0u
#define GB_GBC_SPRITE_TILE_BANK 1u
#define GB_DMG_SPRITE_SLOT_FIRST 0u
#define GB_DMG_SPRITE_SLOT_LAST 127u
#define GB_DMG_SHARED_SLOT_FIRST 182u
#define GB_DMG_SHARED_SLOT_LAST 255u
#define GB_DMG_SPRITE_REMAP_ADD 54u
#define GB_BG_TILE_IDS 182u

/* message window: 3 map rows ($9C00, $9C20, $9C40), 16 glyph cells each at cells 2..17 */
#define GB_WIN_ROWS 3u

/* shared platform state (WRAM): the VBlank-safe helpers (bank 14) and the bank-0 setup code
 * both use these. */
extern uint8_t g_plat_cgb;
extern uint8_t g_msg_cells[GB_WIN_ROWS][16];
extern uint8_t g_msg_dirty;                 /* bit r = window row r staged in g_msg_cells[r] */
extern uint8_t g_dash_q_ready;
extern uint8_t g_dash_q_cell[4];
extern uint8_t g_dash_q_pal[4];
extern uint8_t g_dash_q_attr[4];
extern uint8_t g_dash_q_tile[4][16];
/* GBC sprite palette drain (gb_game_main compares, the VBlank handler writes the shadow) */
extern uint8_t g_spr_pal_n;                 /* bytes to write (8 * palettes in use) */
extern uint8_t g_spr_pal_dirty;

/* bank 0 (gb_platform.c) */
void gb_plat_boot(uint8_t cgb, uint8_t theme) GB_BANKED;          /* display off: tiles, maps, attrs, palettes */
void gb_plat_set_theme(uint8_t theme, uint8_t cgb) GB_BANKED;     /* display off: dashboard base tiles + attrs */
void gb_plat_load_pool(uint8_t seti) GB_BANKED;                   /* display off: horizon pool tiles + 96 map cells */
void gb_plat_msg_prepare(uint8_t idx) GB_BANKED;                  /* main loop: stage message line idx in row 0 */
void gb_plat_msg_prepare_row(uint8_t row, uint8_t idx) GB_BANKED; /* main loop: stage table row idx in row 0..2 */
void gb_plat_dash_shadow_reset(uint8_t theme, uint8_t cgb);      /* bank-0 setup only */
void gb_plat_dash_poll(const gb_dash_vals_t *vals, uint8_t cgb, uint8_t theme) GB_BANKED;

/* screens API wrappers (gb_platform.c, bank 0, GB_BANKED): screen_plat.c switches ROM banks
 * internally, so banked callers must reach it through a banked call (the bcall runtime restores
 * the caller's bank on return).  g_scr_active is the main loop's shadow of the screen-active
 * state (set when a screen enters, cleared when it leaves): the VBlank handler and main loop
 * read it directly instead of a bcall every frame. */
extern uint8_t g_scr_active;
void gb_plat_scr_map_enter(void) GB_BANKED;
void gb_plat_scr_map_frame(void) GB_BANKED;
void gb_plat_scr_stand_enter(void) GB_BANKED;
void gb_plat_scr_stand_frame(void) GB_BANKED;
void gb_plat_scr_leave(void) GB_BANKED;
void gb_plat_scr_vblank(void) GB_BANKED;

/* bank 14 (gb_platform_vbl.c): plain direct calls inside bank 14 (VBlank handler, main loop);
 * gb_plat_set_lcdc remains GB_BANKED for bank-0 callers (main.c, screen_plat.c). */
void gb_plat_set_lcdc_local(uint8_t cgb, uint8_t on);          /* LCDC = mode bits (+ ON + OBJ if on) */
void gb_plat_set_lcdc(uint8_t cgb, uint8_t on) GB_BANKED;      /* banked wrapper for bank-0 callers */
void gb_plat_obj(uint8_t on);                                  /* LCDC OBJON|OBJ16 enable */
void gb_plat_msg_vblank(void);                                 /* VBlank: copy dirty window rows */
void gb_plat_apply_gbc_event(const uint8_t *ev);               /* VBlank: GBC palette event */
void gb_plat_dash_vblank(uint8_t cgb);                         /* VBlank: queued dashboard tiles/attrs */
uint8_t gb_plat_dash_busy(void);

#endif /* GB_PLATFORM_H */
