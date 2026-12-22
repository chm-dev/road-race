/*
 * drive_frame.c - the driving-frame composition of the GB/GBC port: one call = the NES _rd_frame
 * drive portion (src/nes/road_live.s 194-275, Atari order $A280 .. $B553 / $BA5A tail).
 *
 * The individual pieces are the already host-checked modules (speed, collision, collide, city,
 * steer, traffic, road, dials, pump, roadside_place, sprites, race/flow); this file only wires
 * them in the NES order with the NES gates.  Call order and gates, with the NES lines:
 *
 *   df_frozen = gb_flow_frozen()        _rd_frz = g_map_pend | $5D           (194-193 / 211)
 *   $CA = porta << 4                    A280                                   (194-199)
 *   $11 = input_hold_pre($11)           A288 (stores the decrement)           (200-202)
 *   $5A/$5B rng step                    A2F8                                   (203-210)
 *   if (!df_frozen):
 *     gb_coll_latches()                 previous display's P1PL/M0PL|M3PL    (_coll at A319)
 *     gb_speed_head(porta)              $A2E7-$A317 off-road flag / stick bits
 *     $A9 = $AA = $5F                   Atari A2EB-A2EF (the NES coll.s keeps cl_a9/cl_aa
 *                                       private; collision.c reads ZP $A9/$AA like the Atari)
 *     gb_coll_decision()                $A319-$A39E                         (speed.s 72)
 *     gb_skid_tick()                    $A5AD (the NES runs it after the dead check; the dead
 *                                       check does not read $69, so before the combined body is
 *                                       equivalent)
 *     gb_speed_body(porta, fire)        $A578 dead check + $A72A-$A8C8 engine  (speed.s 73-...)
 *     gb_city_step(demo)                _rd_city, skipped when _rd_demo     (214-216)
 *     gb_steer_input(porta, demo)       steer_input (ends at $AC74)          (220-221)
 *     gb_traffic_object_step()          $AC77 police_hold + $ACDD-$AEDF      (steer fall-through
 *                                       + _rd_curve: count, curve_dist_step, objects, $09)
 *     if (!ZP(0x5D)):
 *       gb_road_curve_step()            $ACFF/$AEE0-$AF49 (curve state)      (284-286 + 651-653)
 *       gb_drive_scene_colours()        $AF4B-$AF83, the _rd_curve tail
 *   if (g_map_pend || !df_frozen):      geometry/car_x skipped only on a tune frame (288-310)
 *     if odd: gb_road_geometry_odd()    $AF85-$B176 + projection
 *     gb_car_x(porta)                   $B177-$B1D8 (returns itself when $5D)
 *     if odd: ZP(0x09)--
 *   if (!df_frozen):
 *     gb_dials_every(fire)              _ds_every $A8CA-$A98B                (226-228)
 *     gb_drive_timer_tick()             the $A9C1-$A9D4 timer block inside _ds_every (gated
 *                                       internally on map/tune/player/timer/frame)
 *   if (ZP(0x20) & 0x40): gb_pump_fill()   NES calls it on every frame (not gated by _rd_frz)
 *   if (!df_frozen || g_map_pend):      the tune frame jumps to rdf_end (237-241)
 *     if odd: gb_road_markings(); gb_traffic_hazard_attr()   (262-264, own $5D check)
 *     else:
 *       gb_road_geometry()              even geometry: the GB full pass (the NES _rd_even_geo
 *                                       D33 top_x reuse is NOT ported; same $7C/$7D-$96)
 *       gb_road_accumulate()            $B1E6-$B277
 *       if (!df_frozen) gb_traffic_roadside_step()   (251-252; own $5D check)
 *       gb_roadside_place()             $B30F-$B3C8 + $B3CA pump entry (own $5D check)
 *   if (!df_frozen): gb_sprites_wheels(porta, fire)   _pc_wheels            (266-268)
 *   gb_dials_tail()                     _ds_tail (its own $2F bit 7 parity) (270)
 *
 * The NES frame ends with _rd_sky (render state), _snd_frame_call (platform: gb_snd_frame) and
 * message selection (platform: gb_msg_select); those are not here (README "Driving frame order").
 *
 * Known deviation (reported to the orchestrator, needs a traffic.c split): on a tune frame
 * (g_map_pend == 0, $5D != 0) the NES still calls _rd_curve, which zeroes $FC/$A8 and recomputes
 * the object count $C2 before returning at $ACFC; the GB gb_traffic_object_step() bundles that
 * header with police_hold, which the NES skips on frozen frames, so this composite does not
 * call it on tune frames.  $C2 / $FC / $A8 are then stale for the tune frames (nothing reads
 * them before the next driving frame rewrites them).
 *
 * Composition workarounds (the pieces are individually host-checked; these two collisions only
 * appear when they are stacked in the NES order):
 *  - ZP($AC) is the rpm byte (speed.c writes it; gb_dials_every and the renderer read it) but the
 *    Atari road projection / accumulator also use $AC as work-area scratch ($B0A8-$B112,
 *    $B1E6-$B277).  The NES keeps the rpm in _ds_ac and the scratch in raw $AC; the GB has one
 *    byte, so this file saves the rpm after the speed/city/steer/curve section and restores it
 *    before gb_dials_every and at the end of the frame (the Atari scratch value is not observed).
 *  - gb_speed_body() ends with the $A8CA overrev block, which gb_dials_every() also begins with:
 *    the NES _rd_speed has no A8CA (its _ds_every does), so stacked they would run it twice.
 *    This file saves/restores $19/$03/g_8F10 around gb_speed_body(), leaving the one run at the
 *    dashboard point (which is also the only copy that sets the blown beep $03 = $8F).
 *
 * Module bugs the composite check exposes (reported, not fixed here; host_gb_frame counts them):
 *  - speed.c gb_car_x(): the $27 steering mask is inverted vs Atari $B197-$B1D5 / NES _rd_car_x
 *    (the NES gives $FF in the player game, 0 in attract; the clamp conditions are inverted too).
 *  - sprites.c gb_sprites_wheels(): the attract/down/brake test uses A pressed where the Atari
 *    $B50A-$B518 / NES _pc_wheels test A not pressed (tools/atari_sprite_model.wheel_y() has the
 *    correct `not fire`; the wheel part of tools/gb_host_sprites.py has the same inversion as C).
 */
#pragma bank 9
#include "state.h"
#include "drive_frame.h"
#include "speed.h"
#include "collision.h"
#include "collide.h"
#include "city.h"
#include "steer.h"
#include "traffic.h"
#include "road.h"
#include "dials.h"
#include "pump.h"
#include "roadside_place.h"
#include "sprites.h"
#include "race.h"
#include "map.h"
#include "tables_road.h"

/* NES _rd_frz: non-zero = no state changers this frame (g_map_pend or tune $5D, sampled once at
 * entry).  File scope, not a block local: it stays live across every call (SDCC aliasing rule). */
static uint8_t df_frozen;
/* rpm byte (NES _ds_ac): saved after the speed/city/steer/curve section and put back after the
 * odd geometry and the even accumulator, both of which use ZP($AC) as work-area scratch. */
static uint8_t df_rpm;
/* $A8CA overrev block: gb_speed_body() ends with the same block gb_dials_every() starts with
 * (speed.c $A8CA-$A906, dials.c $A8CA-$A98B); the NES/Atari run it once, at the dashboard point.
 * Its three outputs are saved across gb_speed_body() so gb_dials_every() applies it once. */
static uint8_t df_x19;
static uint8_t df_x03;
static uint8_t df_8f10;

/* $AF4B-$AF83 scene_colours.  Literal port of the NES routine (see drive_frame.h); the $A7 work
 * byte is written as on the Atari/NES (read back in the $0D / hour-0 special case). */
void gb_drive_scene_colours(void)
{
    uint8_t y = ZP(0x30);
    uint8_t a;
    uint8_t fog = (y == 0x0E) ? 1 : 0;

    if (!fog) {                                     /* AF4F: terrain not fog */
        a = gb_T90E1[0x1D + ZP(0x79)];              /* ground_colour_tab[hour] */
        ZP(0xA7) = a;
        if (a != 0) {                               /* day: the terrain's ground colour (AF5A) */
            a = gb_T90E1[0x1D + y];
        }
    } else {
        a = gb_T90E1[0x1D + y];                     /* AF5A: fog */
    }
    if (y == 0x0D && ZP(0xA7) == 0) {               /* AF5D: snow at night */
        ZP(0x42) = 0x06;
        a = 0x0E;
    } else {
        ZP(0x42) = a;                               /* AF6D */
    }
    ZP(0x77) = (uint8_t)(a << 3);                   /* AF6F: ground x8 */
    if (fog) {
        a = 0x02;                                   /* AF7B */
    } else {
        a = gb_T91E1[0x30 + ZP(0x79)];              /* sky_colour_tab[hour] */
    }
    ZP(0x00) = a;
    ZP(0x0B) = (uint8_t)(a ^ 0x03);
}

void gb_drive_frame_logic(uint8_t porta, uint8_t fire, uint8_t demo) GB_BANKED
{
    uint8_t lo, hi;

    df_frozen = gb_flow_frozen();                   /* _rd_frz = g_map_pend | $5D */

    ZP(0xCA) = (uint8_t)(porta << 4);               /* $A280 LDA PORTA / 4 x ASL / STA $CA */
    ZP(0x11) = gb_input_hold_pre(ZP(0x11));         /* $A288: count down, store ($A28C STA $11) */
    lo = ZP(0x5A);                                  /* $A2F8 rng step: 16-bit shift, EOR feedback */
    hi = ZP(0x5B);
    ZP(0x5A) = (uint8_t)(((uint8_t)(lo << 1) | (uint8_t)(hi >> 7)) ^ hi);
    ZP(0x5B) = lo;

    if (!df_frozen) {
        gb_coll_latches();                          /* previous display's $0F/$10, before any state change */
        gb_speed_head(porta);                       /* $A306-$A317: $25, $CA */
        ZP(0xA9) = ZP(0x5F);                        /* Atari $A2EB-$A2EF (the NES coll.s uses statics) */
        ZP(0xAA) = ZP(0x5F);
        gb_coll_decision();                         /* $A319-$A39E, uses $0F/$10 */
        gb_skid_tick();                             /* $A5AD */
        /* gb_speed_body = dead check + $A72A-$A906 engine, whose tail is the $A8CA overrev block
         * that gb_dials_every also runs (the NES _rd_speed has no A8CA: _ds_every does).  Keep
         * only the dashboard's run (the NES/Atari order and the only one that sets the blown
         * beep $03 = $8F). */
        df_x19 = ZP(0x19);
        df_x03 = ZP(0x03);
        df_8f10 = g_8F10;
        gb_speed_body(porta, fire);                 /* $A578 dead check + speed engine */
        ZP(0x19) = df_x19;
        ZP(0x03) = df_x03;
        g_8F10 = df_8f10;
        gb_city_step(demo);                         /* $A9C1/$A9D7-$AACE (skips itself on demo) */
        gb_steer_input(porta, demo);                /* $AADC-$AC74 */
        gb_traffic_object_step();                   /* $AC77 police_hold + $ACDD-$AEDF */
        if (!ZP(0x5D)) {
            gb_road_curve_step();                   /* $ACFF/$AEE0-$AF49 */
            gb_drive_scene_colours();               /* $AF4B-$AF83 */
        }
    }

    /* The rpm byte for the dashboard and the frame end (the NES keeps it in _ds_ac, separate
     * from the Atari work-area $AC).  speed.c wrote it (or, frozen, it is the previous frame's);
     * the road geometry projection and the accumulator use ZP($AC) as work-area scratch (the
     * Atari $AC: $B0A8-$B112, $B1E6-$B277), so it is put back before the dashboard and at the
     * end of the frame. */
    df_rpm = ZP(0xAC);

    /* $B177 car x / geometry: a map-pending frame still runs it, a tune frame skips it. */
    if (g_map_pend || !df_frozen) {
        if (ZP(0x2F) & 0x80) {
            gb_road_geometry_odd();                 /* $AF85-$B176 + projection */
        }
        gb_car_x(porta);                            /* $B177-$B1D8 (returns itself when $5D) */
        if (ZP(0x2F) & 0x80) {
            ZP(0x09)--;                             /* $B1D9 odd band table pointer step */
        }
        ZP(0xAC) = df_rpm;
    }

    if (!df_frozen) {
        gb_dials_every(fire);                       /* $A8CA-$A98B */
        (void)gb_drive_timer_tick();                /* $A9C1-$A9D4 timer block (gated internally) */
    }
    if (ZP(0x20) & 0x40) {                          /* NES: bit g_20 / bvc skip, not gated by _rd_frz */
        gb_pump_fill();                             /* $A98E-$A9C1 */
    }

    if (!df_frozen || g_map_pend) {                 /* tune frames jump to rdf_end */
        if (ZP(0x2F) & 0x80) {
            gb_road_markings();                     /* $B412-$B505, own $5D check */
            gb_traffic_hazard_attr();               /* $B55B-$B562 */
        } else {
            gb_road_geometry();                     /* even geometry: GB full pass */
            gb_road_accumulate();                   /* $B1E6-$B277 */
            if (!df_frozen) {
                gb_traffic_roadside_step();         /* $B280-$B30E, own $5D check */
            }
            gb_roadside_place();                    /* $B30F-$B3C8 + $B3CA pump entry, own $5D check */
        }
    }

    if (!df_frozen) {
        gb_sprites_wheels(porta, fire);             /* $B508-$B553 */
    }
    gb_dials_tail();                                /* $BA5A-$BBF8 on its $2F bit 7 parity */
    ZP(0xAC) = df_rpm;                              /* the accumulator's scratch $AC is not the rpm */
}
