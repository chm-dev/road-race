/*
 * main.c - shared entry point (NES now, GB in phase 2).
 *
 * Stage 4: prototype A road in the main ROM, driven live from game state.  The frame loop is the
 * Atari's order: band first, then the frame's logic (window B), whose palette the next NMI uploads
 * before the band that shows it.  Game logic beyond the road is Stage 5.
 */
#include "platform.h"
#include "config.h"

void main(void)
{
    road_init();               /* display off: VRAM, sprite 0, road state */
    rd_frame();                /* first frame: palette, jk/jh/vp */
    display_on();
    frame_wait();              /* first NMI with the display on */
    rd_overruns = 0;
    for (;;) {
        rd_kernel();           /* window A idle -> hit line 59 -> band lines 63-177 -> dashboard palettes */
        rd_frame();            /* window B: road logic of the next frame */
        rd_wait();             /* NMI: OAM DMA, palette, scroll */
    }
}
