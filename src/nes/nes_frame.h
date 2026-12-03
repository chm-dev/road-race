/*
 * nes_frame.h - NES frame structure (Stage 2 decision 3a: own NMI / crt0).
 *
 *   NMI (nmi.s, line 241)  OAM DMA + palette + VRAM buffer + scroll, every frame
 *   frame_wait()           returns after the next NMI           -> window A
 *   frame_band()           sprite-0 hit on line 75, then the 102-line X+Y
 *                          kernel (lines 76-177)                -> window B
 *   window B               runs until the next NMI
 * Later the game logic runs as one block across window B + the next window A,
 * like the Atari (docs/FEASIBILITY.md).
 */
#ifndef NES_FRAME_H
#define NES_FRAME_H

#include <stdint.h>
#include "config.h"

/* crt0.s / nmi.s */
extern volatile uint16_t sys_time;          /* +1 per NMI */
void frame_wait(void) NO_OVERLAY_LOCALS;    /* wait for the next NMI (never polls $2002) */

/* kernel.s: per-line tables in RAM (fixed addresses, docs/NES_RAM_MAP.md) */
extern uint8_t kt_x[ROAD_LINES];
extern uint8_t kt_y[ROAD_LINES];
extern uint8_t kt_lo[ROAD_LINES];
void kernel_xy(void) NO_OVERLAY_LOCALS;

/* frame.c */
void frame_band(void);                       /* window A -> band -> window B */

/* testpat.c (Stage 2 scaffolding test picture only) */
void testpat_init(void);
void testpat_window_a(void);
void testpat_window_b(void);

#endif /* NES_FRAME_H */
