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
        oam_after_kernel();    /* window B start: sprites of the odd logic that just ended (D32: shown next frame) */
        rd_frame();            /* window B: road logic of the next frame */
        rd_wait();             /* NMI: OAM DMA, palette, scroll */
        oam_after_wait();      /* window A: sprites of the even logic that just ended */
        if (rd_leg_req) {      /* PLACEHOLDER (SELECT+A): next city, leg restart with the display off */
            rd_leg_req = 0;
            road_leg_start();
            rd_frame();        /* the restarted state's palette / jk / jh for the first band */
            rd_wait();
        }
    }
}
