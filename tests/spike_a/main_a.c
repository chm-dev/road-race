/*
 * main_a.c - Stage 3 prototype A (per-scanline X+Y hblank kernel road), NES only, NOT the game.
 *
 * Plays back the recorded Altirra road traces (day, then night; tests/data/road_trace_*.json.gz) one
 * trace frame per NES frame: window A runs the carried-over road_geometry/road_accumulate on the traced
 * inputs (spk_frame.s, atari_road.s), then the 115-line kernel (gen/spk_kernel.s) draws the horizon and
 * the road from nametable rows holding the extracted bitmap resampled 1.5x (D15).
 *
 * Screen: lines 0-62 and 178-239 render through BG pattern table $1000 (road tiles blank there: only
 * the label font shows); the band (lines 63-177) uses table $0000.  Vertical mirroring (512 px wide).
 * Frame: NMI (src/nes/nmi.s, unchanged) -> window A (idle) -> kernel -> window B: spk_frame_logic.
 */
#include <nes/nes.h>
#include "gen/spk_gen.h"

extern void frame_wait(void);
extern void spk_kernel(void);
extern void spk_frame_logic(void);
extern void spk_stream_reset(void);

extern const uint8_t spk_chr0[];
extern const uint16_t spk_chr0_len;
extern const uint8_t spk_chr1[];
extern const uint8_t spk_nt0[];
extern const uint8_t spk_nt1[];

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

void main(void)
{
    uint8_t i;

    display_off();                       /* NMI leaves the PPU alone from now on */
    vram_fill(0x0000, 0, 0x2000);
    vram_copy(0x0000, spk_chr0, spk_chr0_len);
    vram_copy(0x1000u + (uint16_t)SPK_FONT_BASE * 16u, spk_chr1, SPK_CHR1_BYTES);
    vram_copy(0x2000, spk_nt0, 1024u);
    vram_copy(0x2400, spk_nt1, 1024u);

    /* sprite 0: one opaque pixel at (16, 62), behind the BG, over the BG hit pixel (nametable row 239) */
    for (i = 0; i < 64u; i++) shadow_OAM[i].y = 0xF0u;
    shadow_OAM[0].y = 61u;               /* OAM Y + 1 = first line */
    shadow_OAM[0].tile = 0xFEu;
    shadow_OAM[0].prop = 0x20u;
    shadow_OAM[0].x = 16u;

    bkg_scroll_x = 0;
    bkg_scroll_y = SPK_TOP_SCROLL_Y;     /* line 62 shows row 239 */
    shadow_PPUCTRL = SPK_CTRL_TOP;       /* BG $1000, sprites $1000, NT 0 */

    spk_stream_reset();
    spk_frame_logic();                   /* first frame: palette, horizon, jk */
    display_on();
    for (;;) {
        frame_wait();                    /* NMI: OAM DMA, palette (of the state computed below), scroll */
        spk_kernel();                    /* window A idle -> sprite-0 hit line 62, band lines 63-177 */
        spk_frame_logic();               /* window B: next frame's state, like the Atari (logic after the
                                            band); its palette must reach the shadow before the NMI that
                                            precedes the band showing it */
    }
}
