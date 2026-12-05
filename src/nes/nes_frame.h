/*
 * nes_frame.h - NES frame structure (Stage 2 decision 3a: own NMI / crt0; Stage 4: prototype A road).
 *
 *   NMI (nmi.s, line 241)  OAM DMA + palette + VRAM buffer + scroll, every frame
 *   rd_wait()              returns after the NMI that follows the last rd_frame()   -> window A
 *   rd_kernel()            window A idle until the sprite-0 hit on line 59 (message colour restored,
 *                          line 60 blank), then the 115-line X+Y kernel: horizon lines 63-75, road
 *                          lines 76-177, then the dashboard palettes (line 178 blank) -> window B
 *   rd_frame()             window B: one Atari driving frame of road logic (asm, road_live.s);
 *                          palette shadow for the next NMI, jk/jh/vp for the next band
 */
#ifndef NES_FRAME_H
#define NES_FRAME_H

#include <stdint.h>
#include "config.h"

/* crt0.s / nmi.s */
extern volatile uint16_t sys_time;          /* +1 per NMI */
void frame_wait(void) NO_OVERLAY_LOCALS;    /* wait for the next NMI (never polls $2002) */

/* road.c */
void road_init(void);                        /* VRAM, sprite 0, scroll, road state (display off) */

/* road_live.s / gen/road_kernel.s (asm, no arguments) */
void rd_reset(void) NO_OVERLAY_LOCALS;
void rd_frame(void) NO_OVERLAY_LOCALS;
void rd_wait(void) NO_OVERLAY_LOCALS;        /* overrun guard: returns at once if the NMI already came */
void rd_kernel(void) NO_OVERLAY_LOCALS;
extern uint8_t rd_overruns;

/* dash.s: dashboard + message line (layout L1); called by road_init with the display off */
void ds_boot(void) NO_OVERLAY_LOCALS;

/* city.s / sky_up.s: city approach + skyline (D20).  sky_load_mesa() needs the display off. */
void sky_load_mesa(void) NO_OVERLAY_LOCALS;  /* upload the mesa set of the leg terrain ($30) at once */
void rd_leg_state(void) NO_OVERLAY_LOCALS;   /* PLACEHOLDER: next city + leg start state (SELECT+A) */
extern uint8_t rd_leg_req;                   /* PLACEHOLDER: set by SELECT+A (road_live.s) */
void road_leg_start(void) NO_OVERLAY_LOCALS; /* city.s: display off, leg state, mesa upload, display on */

/* sprites.s (Stage 5 step 3, D32 one frame late): OAM after the kernel (last logic odd) / after rd_wait (even);
 * per-leg sprite set -> CHR-RAM bank 1 (display off); CHR bank for direct PPU writes at boot (display off) */
void oam_after_kernel(void) NO_OVERLAY_LOCALS;
void oam_after_wait(void) NO_OVERLAY_LOCALS;
void spr_upload(void) NO_OVERLAY_LOCALS;
void chr_bank1(void) NO_OVERLAY_LOCALS;
void chr_bank0(void) NO_OVERLAY_LOCALS;

#endif /* NES_FRAME_H */
