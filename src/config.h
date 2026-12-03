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

/* ---- Atari playfield (mode E) ---- */
#define ATARI_WIDTH          160u   /* mode-E pixels per line */

/* ---- Horizontal scale 1.5x (D3): 160 Atari px -> 240 NES px ---- */
#define NES_X_MARGIN         8u     /* (256 - 240) / 2 */
/* x_nes = (x_atari * 3) >> 1 + 8.  x * 3 overflows uint8_t: widen first. */
#define X_ATARI_TO_NES(x)    ((uint8_t)((((uint16_t)(x) * 3u) >> 1) + NES_X_MARGIN))

/* ---- Vertical: one Atari scanline = one NES scanline ---- */
/* Road band: Atari DL lines 75-176 (102 lines).  Stage 0 drew them on NES
 * lines 76-177 with the sprite-0 hit on line 75; the final vertical
 * placement is fixed in Stage 4 (PORTING_PLAN.md section 4). */
#define ROAD_LINES           102u
#define ROAD_TOP_NES         76u    /* first band line on the NES screen */
#define ROAD_HIT_LINE        (ROAD_TOP_NES - 1u)
#define ROAD_RESTORE_LINE    (ROAD_TOP_NES + ROAD_LINES)   /* 178: first line after the band */

#endif /* CONFIG_H */
