/*
 * Stage 0 feasibility test ROM (NES only, not shipped).
 *
 * Shows a test pattern and runs a per-scanline scroll kernel over a 102-line band
 * (the Atari road), started from the main loop by a sprite-0 hit, with GBDK's own
 * NMI (OAM DMA, VRAM transfer buffer, scroll) running as usual.
 *
 * k_mode (written by tests/feasibility/measure.mjs, or the default below):
 *   bit 0: 0 = kernel_x (X only), 1 = kernel_xy (X + row select)
 *   bit 1: queue 8 set_vram_byte() writes per frame (dashboard-like VRAM load)
 *
 * mark_a()/mark_b() are empty functions the Lua probe hooks: mark_a = main loop
 * resumes after vsync(), mark_b = kernel finished.
 */
#include <nes/nes.h>
#include <stdint.h>

#ifndef K_MODE_DEFAULT
#define K_MODE_DEFAULT 1
#endif

#define BAND_TOP 76u      /* first band line; the sprite-0 hit line is BAND_TOP-1 */
#define SPR0_X   16u

extern void kernel_x(void);
extern void kernel_xy(void);

uint8_t k_phase;
volatile uint8_t k_mode = K_MODE_DEFAULT;
uint8_t k_digit;

static const uint8_t tiles[3 * 16] = {
    /* 0: empty */
    0,0,0,0,0,0,0,0, 0,0,0,0,0,0,0,0,
    /* 1: solid colour 3 */
    0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF, 0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,
    /* 2: left half colour 3 */
    0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,0xF0, 0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,0xF0,
};
/* sprite: top row opaque only, so the hit happens on its first line
   (true in both GB-interleaved and NES-planar byte order) */
static const uint8_t spr_tile[16] = { 0xFF,0xFF,0,0,0,0,0,0, 0,0,0,0,0,0,0,0 };
static const palette_color_t pal[4] = { 0x0F, 0x16, 0x2A, 0x30 };

void mark_a(void) { }
void mark_b(void) { }

static uint8_t row[32];

void main(void)
{
    uint8_t r, c;

    DISPLAY_OFF;
    set_bkg_palette(0, 1, pal);
    set_sprite_palette(0, 1, pal);
    set_bkg_data(0, 3, tiles);
    set_sprite_data(0, 1, spr_tile);
    for (r = 0; r < 30; r++) {
        for (c = 0; c < 32; c++)
            row[c] = (((c + (r >> 1)) & 3) == 0) ? 1 : 2;
        set_bkg_tiles(0, r, 32, 1, row);
    }
    set_sprite_tile(0, 0);
    move_sprite(0, SPR0_X, BAND_TOP - 2u);   /* OAM y+1 = first line drawn (checked in Mesen) */
    move_bkg(0, 0);
    SHOW_BKG;
    SHOW_SPRITES;
    DISPLAY_ON;

    while (1) {
        vsync();
        mark_a();
        if (k_mode & 2u) {
            /* 8 queued single-byte writes, like dashboard digit updates */
            for (c = 0; c < 8; c++)
                set_vram_byte((uint8_t *)(0x2000u + 32u * 28u + 4u + c), (uint8_t)(1u + ((k_digit + c) & 1u)));
            k_digit++;
        }
        if (k_mode & 1u)
            kernel_xy();
        else
            kernel_x();
        mark_b();
        k_phase++;
    }
}
