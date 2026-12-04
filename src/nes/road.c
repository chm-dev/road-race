/*
 * road.c - Stage 4 road display setup (prototype A in the main ROM, D19).
 *
 * Boot: road CHR ($0000 table), label font + sprite-0/hit tiles ($1000 table from $C0), both
 * nametables (vertical mirroring: 512 px wide rows) from bank 0 (gen/road_init.s), sprite 0 for
 * the hit on line BAND_HIT_LINE, scroll/PPUCTRL for the top region, then the Atari road state
 * (road_live.s _rd_reset).  Per frame everything is asm: _rd_kernel (gen/road_kernel.s) and
 * _rd_frame (road_live.s); src/main.c runs the loop.
 */
#include "platform.h"
#include "nes/gen/road_gen.h"

/* the generated layout must match the D15 geometry in config.h (tools/nes_road_gen.py reads
 * config.h too; this catches a stale src/nes/gen) */
typedef char assert_hit_line[(RD_HIT_LINE == BAND_HIT_LINE) ? 1 : -1];
typedef char assert_band_top[(RD_BAND_TOP_NES == BAND_TOP_NES) ? 1 : -1];
typedef char assert_road_top[(RD_ROAD_TOP_NES == ROAD_TOP_NES) ? 1 : -1];
typedef char assert_restore[(RD_RESTORE_LINE == ROAD_RESTORE_LINE) ? 1 : -1];
typedef char assert_band_lines[(RD_BAND_LINES == HORIZON_LINES + ROAD_LINES) ? 1 : -1];

extern const uint8_t rd_chr0[];
extern const uint8_t rd_chr1[];
extern const uint8_t rd_nt0[];
extern const uint8_t rd_nt1[];

#define PPUADDR_R (*(volatile uint8_t *)0x2006)
#define PPUDATA_R (*(volatile uint8_t *)0x2007)

static void vram_copy(uint16_t dst, const uint8_t *src, uint16_t n)
{
    PPUADDR_R = (uint8_t)(dst >> 8);
    PPUADDR_R = (uint8_t)dst;
    while (n) {
        PPUDATA_R = *src++;
        n--;
    }
}

static void vram_fill(uint16_t dst, uint8_t v, uint16_t n)
{
    PPUADDR_R = (uint8_t)(dst >> 8);
    PPUADDR_R = (uint8_t)dst;
    while (n) {
        PPUDATA_R = v;
        n--;
    }
}

void road_init(void)
{
    uint8_t i;

    display_off();                          /* the NMI leaves the PPU alone from now on */
    vram_fill(0x0000, 0, 0x2000);
    vram_copy(0x0000, rd_chr0, RD_CHR0_BYTES);
    vram_copy(0x1000u + (uint16_t)RD_FONT_BASE * 16u, rd_chr1, RD_CHR1_BYTES);
    vram_copy(0x2000, rd_nt0, 1024u);
    vram_copy(0x2400, rd_nt1, 1024u);

    /* sprite 0: one opaque pixel at (RD_HIT_X, BAND_HIT_LINE), behind the BG, over the BG hit
     * pixel (nametable row 239, tile $FF); all other sprites hidden */
    for (i = 0; i < 64u; i++) shadow_OAM[i].y = 0xF0u;
    shadow_OAM[0].y = BAND_HIT_LINE - 1u;   /* OAM Y + 1 = first line */
    shadow_OAM[0].tile = 0xFEu;
    shadow_OAM[0].prop = 0x20u;
    shadow_OAM[0].x = RD_HIT_X;

    bkg_scroll_x = 0;
    bkg_scroll_y = RD_TOP_SCROLL_Y;         /* line 62 shows row 239 (hit tile) */
    shadow_PPUCTRL = RD_CTRL_TOP;           /* NMI on, BG + sprites $1000, NT 0 */

    rd_reset();
}
