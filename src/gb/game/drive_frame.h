/*
 * drive_frame.h - one driving-logic frame in the NES _rd_frame order (src/nes/road_live.s
 * _rd_frame, around lines 190-276), without the platform-only parts.
 *
 * The caller has already, for this frame:
 *   - read the pad, updated its edge state and run the attract / map / pause state machines;
 *   - run gb_flow_timer_check() (ET clock, timer-out, tod tick, tune step; it may set $5D and
 *     g_map_pend and owns the $37/$38/$75/$79/$5D updates of the frame);
 *   - incremented ZP(0x02) and toggled ZP(0x2F) (not paused; the NES order is $02++ / $2F ^= $80
 *     before the drive logic);
 *   - decided porta = gb_input_porta(pad), fire = gb_input_fire(pad), demo = (g_flow_demo != 0).
 *
 * gb_drive_frame_logic() then runs exactly the NES _rd_frame drive portion (the "frozen" state
 * is gb_flow_frozen() = g_map_pend || ZP(0x5D), sampled once at entry like the NES _rd_frz):
 *   $CA / $11 input_hold / $5A:$5B RNG step (every frame, frozen or not);
 *   if not frozen: collision latches + speed (head, decision, skid tick, body), city, steer,
 *   traffic objects (+ police_hold), curve step + scene_colours when $5D = 0;
 *   geometry / car_x / odd band-pointer step (map-pending frames still run it, tune frames do not);
 *   if not frozen: dashboard inputs + timer tick (gb_drive_timer_tick), then the pump fill when
 *   $20 bit 6 (always, as the NES: not gated by _rd_frz);
 *   even frames: even geometry + accumulate + roadside step (not frozen) + roadside placement
 *   (always; its $5D/pump-entry checks are inside); odd frames: markings + hazard attributes
 *   (skipped on tune frames, run on map-pending frames);
 *   if not frozen: sprite wheels; always: gb_dials_tail() (its own parity).
 * It does NOT do the NES frame-end work that belongs to the platform: the NES _rd_sky render
 * state (the renderer derives the horizon from g_hzlo/g_hzhi/$07/$33), gb_oam_build(), the
 * dashboard render queue, gb_snd_frame(), gb_msg_select() or the VBlank.
 *
 * No SDK headers, no heap, flat state.  Host check: tests/host_gb_frame.ps1 ->
 * tools/gb_host_frame.py (the composite against the NES drive routines in the host 6502).
 */
#ifndef GB_GAME_DRIVE_FRAME_H
#define GB_GAME_DRIVE_FRAME_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


void gb_drive_frame_logic(uint8_t porta, uint8_t fire, uint8_t demo) GB_BANKED;

/* $AF4B-$AF83 scene_colours: ground colour $42, ground x8 $77, sky $00, $0B from terrain $30,
 * the hour $79 and the ground / sky colour tables ($90E1+$1D, $90E1, $91E1+$30); the $A7 work
 * byte is written as in the Atari/NES.  It is the tail of the NES _rd_curve: only on frames
 * with !g_map_pend and ZP(0x5D) == 0 (gb_drive_frame_logic calls it at that point).  No GB
 * game module owned it (the renderer's main.c still has a local demo copy); it also feeds
 * speed/steer ($77 snow bit), city ($42 day/night) and the sprites ($42). */
void gb_drive_scene_colours(void);

#endif /* GB_GAME_DRIVE_FRAME_H */
