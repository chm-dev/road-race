/*
 * gb_spr_upload.c - sprite tile set upload, ROM bank 13 (with spr_pool.c, whose
 * gb_spr_pool / gb_spr_set_tiles / gb_spr_set_n it reads directly - same bank, no switching).
 *
 * A set has up to GB_SPR_SET_MAX (91) 8x16 pairs; pair i is 32 bytes (top 8x8 tile + bottom 8x8
 * tile of gb_spr_pool[pool id]).  OAM tile bytes are pair*2 (even).  Destination tile:
 *   GBC : tile 2*i in VRAM bank 1 ($8000 + 32*i) - OAM attribute bit 3 selects the bank.
 *   DMG : tile 2*i for 2*i < 128 ($8000 + 32*i); tile 2*i + 54 for i >= 64 (slots 182..235;
 *         slot 181 stays unused, BG ids 128..180 live at slots 128..180).
 * Call with the display off (leg-start video init) - this is not a VBlank routine.
 */
#include <gb/gb.h>
#include <stdint.h>
#include "gb_spr_upload.h"
#include "gen/spr_tiles.h"

#pragma bank 13

extern uint8_t g_render_is_cgb;

void gb_spr_upload_set(uint8_t set) GB_BANKED
{
    uint8_t n, i, j;
    const uint8_t *src;
    uint16_t base;
    if (set >= GB_SPR_SET_COUNT) {
        return;
    }
    n = gb_spr_set_n[set];
    if (n > GB_SPR_SET_MAX) {
        n = GB_SPR_SET_MAX;
    }
    if (g_render_is_cgb) {
        VBK_REG = VBK_ATTRIBUTES;               /* VRAM bank 1 = sprite tiles */
    }
    for (i = 0u; i < n; i++) {
        src = gb_spr_pool[gb_spr_set_tiles[set][i]];
        base = (uint16_t)(0x8000u + ((uint16_t)i << 5));
        if (!g_render_is_cgb && i >= 64u) {
            base = (uint16_t)(base + 864u);     /* tile 2*i + 54 (54 * 16 bytes) */
        }
        {
            volatile uint8_t *d = (volatile uint8_t *)base;
            const uint8_t *s = src;
            for (j = 0u; j < 32u; j++) {
                *d++ = *s++;
            }
        }
    }
    if (g_render_is_cgb) {
        VBK_REG = VBK_TILES;                    /* back to BG tiles (bank 0) */
    }
}
