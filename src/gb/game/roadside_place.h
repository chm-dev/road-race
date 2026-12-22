/*
 * roadside_place.h - Atari roadside placement $B30F-$B3C8 plus the pump-entry tail $B3CA-$B40E,
 * ported to C for the GB/GBC port at 1:1 low resolution (the PMG missile-row copies $B397/$B3B4,
 * the dashboard row restore sub_7A8F and the FILL'ER UP display are display-only and not here).
 *
 * Inputs (shared zero page): $2C $6B $30 (terrain) $21 (type) $7B (side / road pair bytes) and
 * g_9F56? no: g_9F58/g_9F59 (SIZEM patched by the roadside pick).  Outputs: $2D (x, 0 = off),
 * $2E (approach 0..5, 6 = fog-hidden), g_spr_rs_dst ($B4 - row = PMG line of shape row 0; 0 = none),
 * and the pump entry effects when the car stops at the gas station ($5F/$1F/$1B/$1A/$20/$17).
 *
 * Call order (NES road_live.s / roadside.s): on every EVEN driving frame, after the roadside step
 *   gb_traffic_roadside_step()   ($B280-$B30E; returns early itself when $5D != 0)
 *   gb_roadside_place()          ($B30F-$B3C8 + $B3CA pump_entry): does nothing when $5D != 0
 * The function checks $5D itself (the Atari's $B280 never falls through to $B30F on tune frames).
 * On the row-0 path ($B346) $2D/$2E and the old shape stay unchanged (the old object remains);
 * on fog-hidden rows ($B32A) $2D = 0, $2E = 6 and the object is gone; every path ends in
 * gb_pump_entry(), as $B3CA is the common tail.
 *
 * Reference: tools/atari_sprite_model.py roadside_place() (validated against the live missile
 * lines / $2D $2E on the 9 re_sprites captures), src/nes/roadside.s _rs_place, docs/STAGE5_SPRITES_RE.md.
 * The dead $B364 fall-through (push + 4 + pair == 0 mod 256, never seen live: the Atari would run
 * $B366 with a pulled stack) stores x = 0 (hidden) here, like the NES reference.
 */
#ifndef GB_GAME_ROADSIDE_PLACE_H
#define GB_GAME_ROADSIDE_PLACE_H

#include <stdint.h>

void gb_roadside_place(void);

#endif /* GB_GAME_ROADSIDE_PLACE_H */
