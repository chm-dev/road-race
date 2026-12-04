/*
 * config.h - geometry and scale, defined once (PORTING_PLAN.md section 4).
 *
 * Game logic keeps Atari coordinates (mode-E X 0..159, Atari scanlines);
 * only the draw layer converts.  Asm files that copy one of these values
 * must carry a compile-time check in a C file (see nes/frame.c).
 */
#ifndef CONFIG_H
#define CONFIG_H

#include <stdint.h>

/* ---- Atari playfield (mode E, wide playfield DMACTL=$3F) ---- */
/* The game fetches 192 px per line (p = 0 at colour clock / HPOS $20).
 * Visible window (D15, user 2026-12-03): colour clocks $2C-$D3 = p 12..179,
 * 168 px, the part Altirra shows.  Atari X used by the draw layer is the
 * colour clock (HPOS value); mode-E pixel p = clock - $20. */
#define ATARI_WIN_CLOCK0     0x2Cu  /* first visible colour clock */
#define ATARI_WIDTH          168u   /* visible mode-E pixels per line */

/* ---- Horizontal scale 1.5x: 168 Atari px -> 252 NES px (D3 + D15) ---- */
#define NES_X_MARGIN         2u     /* (256 - 252) / 2 */
/* x_nes = ((clock - $2C) * 3) >> 1 + 2, for clocks $2C..$D3.  Widen first.
 * Same rule as tools/resample15.py --window visible. */
#define X_ATARI_TO_NES(clk)  ((uint8_t)(((((uint16_t)(clk) - ATARI_WIN_CLOCK0) * 3u) >> 1) + NES_X_MARGIN))

/* ---- Vertical: one Atari scanline = one NES scanline ---- */
/* Stage 4 placement (prototype A, D19): NES line = Atari beam line - 7.
 * Horizon beam 70-82 (13 lines) -> NES 63-75, road beam 83-184 (102 lines)
 * -> NES 76-177.  Layout L1 (D25, docs/NES_SCREEN_LAYOUT.md): sprite-0 hit
 * on line 59 (message colour restored in its hblank, line 60 blank),
 * line 178 blank (dashboard palette write), dashboard from line 179 (one
 * line below the Atari's beam 185).  Plain literals: tools/nes_road_gen.py
 * reads these and fails if they disagree with the layout; src/nes/road.c
 * checks the generated header against them at compile time. */
#define HORIZON_LINES        13u
#define ROAD_LINES           102u
#define BAND_TOP_NES         63u    /* first horizon line on the NES screen */
#define ROAD_TOP_NES         76u    /* first road line on the NES screen */
#define BAND_HIT_LINE        59u    /* sprite-0 hit line: the kernel starts here */
#define ROAD_RESTORE_LINE    178u   /* first line after the band */
#define DASH_TOP_LINE        179u   /* dashboard row 0 (D25) */

#endif /* CONFIG_H */
