/*
 * collide.h - the two Atari overlap latches the collision decision consumes, computed on the GB at
 * 1:1 from the same PMG sources as the OAM builder:
 *   ZP(0x0F) = P1PL   : player P1 (car body, double width at $3F, lines 170..182) against P0 (same
 *                        position), P2 and P3 (traffic bands 0 and 1)  -> bits 0, 2, 3
 *   ZP(0x10) = M0PL|M3PL : the roadside object's outer missiles M3 ($2D) and M0 ($2D + 3*spacing)
 *                        against P0..P3 -> bits 0..3
 * The Atari DLI stores the latches from the display (its PMG was written by the previous logic);
 * the decision ($A319) only tests $0F != 0 and $10 bit 0.  The GB host check compares both whole
 * bytes with the live capture latches (re_coll_* `l`, re_sprites next zero page $0F/$10).
 *
 * Reference: docs/STAGE5_COLLISION_RE.md, tools/atari_collision_model.py overlap(), src/nes/coll.s
 * (which uses precomputed 1.5x tables).  The GB uses the raw 8-bit rows: P1/P0 double width (each
 * bit = 2 clocks), P2/P3 1x or 2x (shape attr $97/$91 = 1x for bands 0/1), missiles 1/2/4 clocks
 * per bit with tab_9F54[SIZEM & 3] spacing; all at x = colour clock - $30 / beam = line - 73.
 *
 * Call order: gb_coll_latches() at the start of the driving frame (before gb_speed_head or any
 * other state change; the PMG sources are the previous frame's: $3F $43-$44 $4C-$4D $53-$54 $00
 * $09 $32 $3E and the sprites state g_spr_rs_dst/g_spr_r172/g_spr_wheel_y/g_spr_blink/g_9F58),
 * then gb_speed_head(porta), then gb_coll_decision() (which reads $0F/$10), then gb_skid_tick().
 * g_spr_blink comes from the last gb_oam_build() (the display being read); gb_coll_latches() must
 * therefore run before the next gb_oam_build().
 */
#ifndef GB_GAME_COLLIDE_H
#define GB_GAME_COLLIDE_H

#include <stdint.h>

void gb_coll_latches(void);

#endif /* GB_GAME_COLLIDE_H */
