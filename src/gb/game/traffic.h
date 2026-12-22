/*
 * traffic.h - Atari road objects / traffic logic for the GB/GBC port:
 *   object_step    $AC77-$AEDF (police_hold, object count $C2 / hour $79, curve_dist_step $ACFF,
 *                  $61 band scroll, band shift / police_alongside / spawn, traffic speed $76,
 *                  hazard tables, radar_trigger, sub_83EF, band pointer $09)
 *   odd_geometry   $AF85-$B176 with the projection $B07F-$B170 at X == $C0 (gb_road_geometry_odd in road.c)
 *   roadside_step  $B280-$B30E even-frame roadside state (placement $B30F-$B3C8 is NOT here)
 *   hazard_attr    $B55B-$B562 odd-frame hazard-leg object attributes (tab_91C5[$32])
 *   leg            leg-start object state (NES _tr_leg: $800E-$801A/$803E-$8043/$8053-$8055,
 *                  map_start_drive $BA1F-$BA28/$BA3D)
 *   RANDOM         shared 16-bit Galois LFSR (NES _tr_random/_tr_seed, seed $ACE1, feedback $39)
 *
 * Reference: tools/atari_traffic_model.py (validated against the Altirra road traces / captures)
 * and src/nes/traffic.s, src/nes/road_live.s.
 *
 * Driving-frame order (the NES _rd_curve / _rd_road_step sequence, see traffic.c header):
 *   gb_traffic_object_step();                    // $AC77-$AEDF (does NOT write $60)
 *   if (!ZP(0x5D)) gb_road_curve_step();         // $ACFF/$AEE0-$AF49: $60 -= 2*$5F, $5E/$6A/$34
 *   ... colours ... geometry: odd -> gb_road_geometry_odd() (projection hook), even -> gb_road_geometry()
 *   gb_car_x(porta); on odd frames ZP(0x09)--;   // $B177-$B1D9 (speed.c + integrator)
 *   markings; on odd frames gb_traffic_hazard_attr() ($B55B)
 *   even frames: accumulate, then gb_traffic_roadside_step() ($B280-$B30E); placement not here
 *   gb_traffic_leg() at every leg start (with gb_random_seed() once at reset).
 */
#ifndef GB_GAME_TRAFFIC_H
#define GB_GAME_TRAFFIC_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


/* ---- RANDOM: NES _tr_random / _tr_seed (one shared generator for all four sites) ---- */
void gb_random_seed(void) GB_BANKED;          /* LFSR = $ACE1 (lo $E1, hi $AC); call at reset/boot */
uint8_t gb_random(void);            /* next byte: 8 LFSR shifts, returns the low byte */

/* Host-test hook (no effect on the game): while injected bytes are pending, gb_random() returns
 * them instead of advancing the LFSR, so host vectors can force the model's RANDOM bytes.
 * The game never calls these; the host harness injects one record's bytes and checks the count
 * of unread bytes against the model's RANDOM reads. */
#define GB_RANDOM_INJ_MAX 8
void gb_random_inject_reset(void);
void gb_random_inject_byte(uint8_t b);
uint8_t gb_random_inject_left(void);

/* $AC77-$AEDF: police_hold + count $C2 / hour $79 + curve_dist_step ($A7/$FC/$A8; $60 left to
 * gb_road_curve_step) + $61 band scroll + band shift / police_alongside / spawn ($AD83 RANDOM,
 * hazard tables, $76, radar_trigger) + band pointer $09.  Returns early at $5D (tune) after $C2/$79.
 * Notes for the integrator: (1) $79 is the model's $ACED hour_update, $79 = ($75 >> 2) & $0F (the
 * NES left $79 as a placeholder); (2) the model/this function still runs police_hold before its $5D
 * return, while the NES skips steer_input + _tr_police_hold on frozen tune frames. */
void gb_traffic_object_step(void);

/* $B280-$B30E: roadside distance/side/type/colour/SIZEM ($2C $6B $7B $20 $21 $22 $9F58/$9F59). */
void gb_traffic_roadside_step(void);

/* $B55B-$B562: on hazard legs ($32 != 0) $4C-$52 = tab_91C5[$32] (odd frames after projection). */
void gb_traffic_hazard_attr(void);

/* Leg start object state (NES _tr_leg): $16=$17=$6B=$2C=$24=0, $62-$68=0, g_BDB6=$C2,
 * g_ADD3=$7C, g_ADD4=$95, $11=$10.  The roadside placement state (NES _rs_dst) is not here. */
void gb_traffic_leg(void) GB_BANKED;

#endif /* GB_GAME_TRAFFIC_H */
