/*
 * main.c - shared entry point (NES now, GB in phase 2).
 *
 * Stage 4: prototype A road in the main ROM, driven live from game state.  The frame loop is the
 * Atari's order: band first, then the frame's logic (window B), whose palette the next NMI uploads
 * before the band that shows it.  Game logic beyond the road is Stage 5.
 */
#include "platform.h"
#include "config.h"

/* Stage 6 step 4 (src/nes/mapscreen.s, fixed-bank stubs in _FIXHI): pending frames show the map instead of the road.
 * map_or_rd_kernel = rd_kernel() unless pending (then the map frame, same position in the loop); map_or_oam_* =
 * oam_after_* unless pending; map_upload_entry / map_restore_entry = display off + upload / restore + display on. */
extern uint8_t map_req;                 /* 1 = upload the map before the next map frame (set at boot and leg end) */
extern void map_or_rd_kernel(void);
extern void map_or_oam_kernel(void);
extern void map_or_oam_wait(void);
extern void map_upload_entry(void);
extern void map_restore_entry(void);

void main(void)
{
    road_init();               /* display off: VRAM, sprite 0, road state */
    rd_frame();                /* first frame: palette, jk/jh/vp */
    display_on();
    frame_wait();              /* first NMI with the display on */
    rd_overruns = 0;
    for (;;) {
        if (map_req) map_upload_entry();
        map_or_rd_kernel();    /* window A idle -> hit line 59 -> band lines 63-177 (or the map frame on pending) */
        map_or_oam_kernel();   /* window B start: sprites of the odd logic that just ended (D32) */
        rd_frame();            /* window B: road logic of the next frame */
        rd_wait();             /* NMI: OAM DMA, palette, scroll */
        map_or_oam_wait();     /* window A: sprites of the even logic that just ended */
        if (rd_leg_req) {      /* PLACEHOLDER (SELECT+A): next city, leg restart with the display off */
            rd_leg_req = 0;
            map_restore_entry();   /* the road NT0 and control state, before the leg state (Stage 6 step 4) */
            road_leg_start();
            rd_frame();        /* the restarted state's palette / jk / jh for the first band */
            rd_wait();
        }
    }
}
