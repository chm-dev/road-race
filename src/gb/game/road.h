/*
 * road.h - Atari road generator / geometry / accumulate / markings, ported to C for the GB/GBC
 * port.  Reference: tools/road_model.py (validated on the Altirra traces) and src/nes/atari_road.s
 * / road_live.s comments.  All functions mutate the shared state (state.h) exactly as the Atari
 * routines mutate RAM.
 *
 * The Atari display-list writes of dl_build / sub_7af8 (RAM $0A00, $74A6.., $750C/D) are display
 * only and are NOT ported here: the GB renderer consumes the state outputs ($7C, $7D-$96,
 * $E5-2k pair positions, $2B marking phase, $28/$26 edge flags, $0A0F/$0A10 horizon LMS) instead.
 * Host check: tests/host_gb_road.ps1 / tools/gb_host_road.py.
 */
#ifndef GB_GAME_ROAD_H
#define GB_GAME_ROAD_H

#include <stdint.h>

/* $ACFF-$AF49: random road curve state (odd frames / when $2F bit7 set).  Input $2F,$5F,$60,$5E,$34,
 * $6A,$5A,$5B,$0A10; output $60,$5E,$6A,$34. */
void gb_road_curve_step(void);

/* $AF85-$B10A + $B173-$B177: segment slopes $7D-$96, sum $A0:$A1, view x $7C.  Reads $5E,$60,$09/$0A,
 * $0A0F/$0A10? (not: geometry), writes the work area.  Even/full pass (no projection; the caller uses
 * this on even frames; gb_road_geometry_odd on odd frames). */
void gb_road_geometry(void);

/* $AF85-$B176 on an odd frame: the same geometry loop with the object-projection hook at X == $C0
 * ($B02A -> $B07F gb_traffic_project, back to $B032; if $B0FE sets $7C for X >= $19 the pass ends
 * early).  Writes the geometry scratch + $43-$49/$53-$59/$62-$68/$C4/$BB/$C0/$BD/$B7/... and $7C.
 * Does NOT do the $B177 car x ($3F/$27/$A8/$AB/$C4, gb_car_x in speed.c) nor the odd DEC $09:
 * the caller runs gb_car_x(porta) and ZP(0x09)-- after it, as the NES _rd_road_step. */
void gb_road_geometry_odd(void);

/* Host-test hook (not used by the game, left NULL): when non-NULL the geometry reads its band
 * table page from this 256-byte table instead of gb_T1400, so tools/gb_host_traffic.py can
 * exercise the dead $B0FE X >= $19 early exit with a crafted band table. */
extern const uint8_t *gb_road_band_override;

/* $B1E6-$B277: per-line positions $E5..$7E, edge flags $28, road x $26 (even frames). */
void gb_road_accumulate(void);

/* $B412-$B505 marking phase part: $2B, $A7.  The bitmap writes are display-only; the renderer uses
 * the phase ($2B >> 4) to choose dash-variant source rows. */
void gb_road_markings(void);

/* ---- renderer helpers (pure functions of the state; no state changes) ---- */
/* a0 for road pair k (0..50) in 0..255, exactly the NES _rd_jk build: a0 = D - p, p = ZP($E5-2k),
 * clamped to 192..255 when the subtraction borrows.  D is the validated layout constant 139
 * (tools/spike_a_layout.py's D[0]; tools/nes_road_gen.py checks all 51 D entries are equal). */
#define GB_ROAD_D 139u
uint8_t gb_road_pair_a0(uint8_t k);

#endif /* GB_GAME_ROAD_H */
