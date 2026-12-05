/*
 * road.c - Stage 4 display setup: prototype A road (D19) in screen layout L1 (D25, docs/NES_SCREEN_LAYOUT.md).
 *
 * Boot: road CHR ($0000 table) + solid-ground copies of tile 0 at RD_GROUND_FIRST..LAST (the band sees ground
 * in the dashboard / message / hit cells), the $1000 table from RD_CHR1_FIRST (dashboard static tiles, message
 * slots, hit tile), the sprite tiles at RD_SPR1_FIRST (pool indices of $1000), both nametables (vertical mirroring: 512 px wide rows) from bank 0
 * (gen/road_init.s), sprite 0 for the hit on line BAND_HIT_LINE (8x16 sprites), scroll/PPUCTRL for the top region,
 * then the Atari road state (road_live.s _rd_reset) and the dashboard (dash.s _ds_boot: drawn directly).
 * Per frame everything is asm: _rd_kernel (gen/road_kernel.s), _rd_frame (road_live.s, dash.s); src/main.c
 * runs the loop.
 */
#include "platform.h"
#include "nes/gen/road_gen.h"

/* the generated layout must match the D15 geometry in config.h (tools/nes_road_gen.py reads config.h too; this
 * catches a stale src/nes/gen) */
typedef char assert_hit_line[(RD_HIT_LINE == BAND_HIT_LINE) ? 1 : -1];
typedef char assert_band_top[(RD_BAND_TOP_NES == BAND_TOP_NES) ? 1 : -1];
typedef char assert_road_top[(RD_ROAD_TOP_NES == ROAD_TOP_NES) ? 1 : -1];
typedef char assert_restore[(RD_RESTORE_LINE == ROAD_RESTORE_LINE) ? 1 : -1];
typedef char assert_band_lines[(RD_BAND_LINES == HORIZON_LINES + ROAD_LINES) ? 1 : -1];
typedef char assert_dash_line[(RD_DASH_LINE0 == DASH_TOP_LINE) ? 1 : -1];

extern const uint8_t rd_chr0[];
extern const uint8_t rd_chr1[];
extern const uint8_t rd_spr1[];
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
    for (i = RD_GROUND_FIRST; ; i++) {      /* solid-ground copies (double-duty cells, L1) */
        vram_copy((uint16_t)i * 16u, rd_chr0, 16u);
        if (i == RD_GROUND_LAST) break;
    }
    vram_copy(0x1000u + (uint16_t)RD_CHR1_FIRST * 16u, rd_chr1, RD_CHR1_BYTES);
    vram_copy(0x1000u + (uint16_t)RD_SPR1_FIRST * 16u, rd_spr1, RD_SPR1_BYTES);   /* sprite tiles (pool indices) */
    vram_copy(0x2000, rd_nt0, 1024u);
    vram_copy(0x2400, rd_nt1, 1024u);
#if CHR_BAND_BANK
    /* Stage 5 step 3 (CHR option 1): CHR-RAM bank 1 is the road band's bank (the kernel maps it on line 60 and maps
     * bank 0 back in the line-177 hblank).  $0000 = the band BG (road tiles + solid-ground copies; the mesa/skyline
     * pool is uploaded by sky_up.s into bank 1), $1000 = blank (lines 61-62 show T8/T9 with BG $1000) + the per-leg
     * sprite set (sprites.s _spr_upload).  Bank 1 RAM is undefined at power-on: cleared first. */
    chr_bank1();
    vram_fill(0x0000, 0, 0x2000);
    vram_copy(0x0000, rd_chr0, RD_CHR0_BYTES);
    for (i = RD_GROUND_FIRST; ; i++) {
        vram_copy((uint16_t)i * 16u, rd_chr0, 16u);
        if (i == RD_GROUND_LAST) break;
    }
    chr_bank0();
    /* red fuel marker (user 2026-12-05: the dashboard keeps sprite palette 0 only, restored on line 178): copies of
     * the marker tiles with colour 3 (plane 1 = plane 0) at bank 0 $1000 pairs 20/21 (pool indices, OAM tiles 41/43) */
    PPUADDR_R = (uint8_t)((0x1000u + 40u * 16u) >> 8);
    PPUADDR_R = (uint8_t)(0x1000u + 40u * 16u);
    for (i = 0; i < 64u; i++) PPUDATA_R = rd_spr1[32u + (uint8_t)(i & 0xF7u)];
#endif

    /* sprite 0 (8x16, tiles RD_SPR_HIT-1/RD_SPR_HIT of $1000): one opaque pixel in row RD_HIT_ROW, behind the BG,
     * over the BG hit pixel at (RD_HIT_X, BAND_HIT_LINE); all other sprites hidden (dash.s places 1-3) */
    for (i = 0; i < 64u; i++) shadow_OAM[i].y = 0xF0u;
    shadow_OAM[0].y = BAND_HIT_LINE - RD_HIT_ROW - 1u;   /* OAM Y + 1 = first line */
    shadow_OAM[0].tile = RD_SPR_HIT;
    shadow_OAM[0].prop = 0x20u;
    shadow_OAM[0].x = RD_HIT_X;

    bkg_scroll_x = RD_TOP_SCROLL_X;         /* NT1 + 16 px: the message at screen x 32-223 */
    bkg_scroll_y = RD_TOP_SCROLL_Y;         /* line 30 shows the message row, line 59 the hit row */
    shadow_PPUCTRL = RD_CTRL_TOP;           /* NMI on, 8x16 sprites, BG + sprites $1000, NT 1 */

    rd_reset();
    sky_load_mesa();                        /* D20: the leg terrain's mesa set into the $0000 pool / T12-T13 */
    spr_upload();                           /* the leg's sprite set -> CHR bank 1 $1000 (-ChrBank 0: wheel state only) */
    ds_boot();
}
