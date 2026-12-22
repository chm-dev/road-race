/*
 * screen_dash.h - live map-screen dashboard cell composition (banked helper).
 *
 * Reads the generated renderer-derived dashboard model in src/gb/gen/screen_dash_data.c
 * (bank GB_SCREEN_DASH_BANK) and composes one of the 80 8x8 dashboard cells for the current
 * theme + the 19 g_dash_vals indices.  Callers must have GB_SCREEN_DASH_BANK mapped; functions
 * here never switch banks and are executed from a banked ROM window.  The map screen composes
 * its dashboard once at gb_screen_map_enter() (values are the last driving-frame values); the
 * accepted day/night base cells and the variable variants are the renderer's dashboard model.
 */
#ifndef GB_SCREEN_DASH_H
#define GB_SCREEN_DASH_H

#include <stdint.h>

/* cgb: 1 -> out[] is a GBC 2bpp tile and *out_pal is its palette 0..2 (screen palette
 * GB_SCR_MAP_PAL_DASH_TEXT + pal); 0 -> out[] is the derived DMG 2bpp tile (shade index pattern).
 * theme: 0 = day, 1 = night (renderer base cells).  vals: the 19 g_dash_vals bytes in
 * GB_DASH_* order.  cell: 0..79 (row-major 4 x 20 dashboard cells). */
void gb_scr_dash_cell(uint8_t cgb, uint8_t theme, const uint8_t *vals, uint8_t cell,
                      uint8_t out[16], uint8_t *out_pal);

#endif /* GB_SCREEN_DASH_H */
