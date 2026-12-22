/*
 * screens.h - Road Race GB/GBC non-gameplay screens: map, final standings, name entry, route view.
 *
 * Pure composition (screens.c, no SDK headers, host-checked against tools/gb_host_screens.py):
 *   the screen text is the squeezed Atari OS font (4x8 px cells, 40 columns x 18 rows); a BG map
 *   tile holds two 4-px cells (a "pair").  Design: docs/GB_SCREENS_DESIGN.md; generated data:
 *   src/gb/gen/screen_data.h (tools/gb_screen_data_gen.py).
 *
 * Target-facing API (screen_plat.c, GBDK only):
 *   gb_screen_map_enter()     display-off upload of the map screen (tiles/map/attrs/palettes)
 *                             incl. the live 80-cell dashboard composed from g_dash_vals for
 *                             g_render_theme (last driving values/theme; map is otherwise static)
 *   gb_screen_map_frame()     main loop, every frame while the map screen is shown
 *   gb_screen_stand_enter()   display-off upload of final standings / name entry / route view
 *   gb_screen_stand_frame()   main loop, every frame while g_flow_screen is 1 or 2
 *   gb_screen_vblank()        VBlank: drain the queued tile / map-row / palette writes
 *   gb_screen_leave()         display-off restore of the driving screen (renderer platform API);
 *                             clears OAM and restores the driving 8x16 OBJ LCDC bits
 *   gb_screen_active()        1 while a non-driving screen owns the display
 *
 * Platform hook (main.c / ISR, see docs/GB_SCREENS_BUILD.md): in gb_vbl_isr() call
 * gb_screen_vblank() and return while gb_screen_active(); keep the raw STAT HBlank ISR disabled
 * (the enter functions clear STAT mode 0 and the LCD interrupt, and the screen VBlank path never
 * re-arms it).  The screen entry functions wait for VBlank, turn the display off through
 * gb_plat_set_lcdc(cgb, 0), upload and turn it back on.  The main loop calls the enter function
 * when g_flow_map_req is set (g_flow_screen == 0 -> map, else stand), the frame function each
 * pending frame, and gb_screen_leave() when g_map_pend falls (leg start) before the driving path.
 */
#ifndef GB_SCREENS_H
#define GB_SCREENS_H

#include <stdint.h>
#include "gen/screen_data.h"

/* cell colours (GB_SCR_COL_* in screen_data.h) */
typedef struct {
    uint8_t glyph;      /* glyph code 0..47 (0 = space) */
    uint8_t colour;     /* GB_SCR_COL_* (GBC palette / DMG shade source) */
    uint8_t inv;        /* 1 = inverse cell (name-entry cursor) */
} gb_scr_cell_t;

/* ---- pure composition -------------------------------------------------------------------- */

/* 8x8 pair tile = two 4x8 cells.  cgb: index 1 = fg, 0 = bg; inverse cell: 0 = glyph, inv_fill = fill.
 * dmg: index (shade) = fg shade on background shade 3; inverse cell: 3 = glyph, 0 = fill (yellow).
 * rule: the 1-px rule line under the header row (bottom pixel row set to the fg / DIM shade 1). */
void gb_scr_pair_tile(uint8_t cgb, const gb_scr_cell_t *left, const gb_scr_cell_t *right,
                      uint8_t rule, uint8_t inv_fill, uint8_t out[16]);

/* state helpers shared by the target frame code and the host snapshot builder */
uint8_t gb_scr_route_shown(void);                     /* 1..4 */
uint8_t gb_scr_stand_prompt_variant(uint8_t row);     /* rows 15..17: GB_SCR_PROMPT_* */

/* compose one fixed dynamic tile (see GB_SCR_FIX_* / GB_SCR_MAP_TEXT_N) */
void gb_scr_stand_fixed_tile(uint8_t slot, uint8_t cgb, uint8_t out[16]);
void gb_scr_map_text_tile(uint8_t slot, uint8_t cgb, uint8_t out[16]);

/* prompt row map (tile ids + GBC palette attributes) for one of the static prompt variants */
void gb_scr_prompt_row(uint8_t cgb, uint8_t route, uint8_t variant, uint8_t map[20], uint8_t pal[20]);

/* Dynamic map markers (map screen only): fill all 40 OAM entries (Y, X, tile, attr; all zero =
 * hidden), the four RGB555 words of GBC OBJ palette 0 and the DMG OBP0 byte for the current
 * g_flow_dfrom_city / g_flow_dto_city / g_flow_visited[] / g_flow_status_idx and ZP(0x02)
 * flash phase.  Tile bytes 234/236/238 are the 8x16 objects uploaded from gb_scr_marker_tiles;
 * attr 0 selects GBC VRAM bank 0 + OBJ palette 0, and DMG OBP0.  Host snapshot uses this too. */
void gb_scr_markers_build(uint8_t oam[160], uint16_t pal[4], uint8_t *obp0);

/* full-screen build through an output interface.  kind: 0 = map screen (g_flow_screen == 0),
 * 1 = final standings / name entry / route view.
 *   gb_screen_build()        dynamic part: blank tile, fixed/ET/player/date/map-text tiles, BG map
 *                            cells (map + GBC attributes), only non-blank cells reported.  Reads
 *                            the base tables in bank GB_SCREEN_BANK only; the target upload calls
 *                            it with that bank mapped.
 *   gb_screen_build_static() HOST ONLY (#ifndef __SDCC): precomposed static tile sets: the
 *                            108 map picture tiles (map), or the shown route/mode static text
 *                            tiles (standings, patterns+load table in bank GB_SCREEN_PAT_BANK).
 *                            The target screen_plat.c copies the map picture / standings tiles
 *                            straight to VRAM with the right bank mapped.  The live map
 *                            dashboard is not in this static set: it is composed at map enter
 *                            through gb_scr_dash_cell() from the generated renderer model in
 *                            bank GB_SCREEN_DASH_BANK (80 dedicated tile slots 109..188). */
typedef struct {
    void (*put_tile)(uint8_t id, const uint8_t *pat);
    void (*put_cell)(uint16_t addr, uint8_t tile, uint8_t attr);
} gb_scr_io_t;
void gb_screen_build(const gb_scr_io_t *io, uint8_t cgb, uint8_t kind);
#ifndef __SDCC
void gb_screen_build_static(const gb_scr_io_t *io, uint8_t cgb, uint8_t kind);
/* host-check snapshot (screens.c; not compiled on target) */
typedef struct {
    uint8_t tiles[256][16];
    uint8_t tilemap[1024];
    uint8_t attr[1024];
    uint8_t oam[160];                         /* marker entries; hidden entries are all zero */
    uint16_t obj_pal[4];                      /* GBC OBJ palette 0 words for this phase */
    uint8_t obp0;                             /* DMG OBP0 byte for this phase */
    uint8_t marker_tiles[GB_SCR_MARKER_TILES * 16];
} gb_scr_snapshot_t;
void gb_screen_snapshot(gb_scr_snapshot_t *s, uint8_t cgb, uint8_t kind);
#endif

/* ---- target-facing API (screen_plat.c) ---------------------------------------------------- */
void gb_screen_map_enter(void);
void gb_screen_map_frame(void);
void gb_screen_stand_enter(void);
void gb_screen_stand_frame(void);
void gb_screen_vblank(void);
void gb_screen_leave(void);
uint8_t gb_screen_active(void);

#endif /* GB_SCREENS_H */
