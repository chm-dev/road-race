/*
 * sound_state.h - GB/GBC port of the Atari sound state machine (virtual POKEY interface).
 *
 * The game logic keeps the NES virtual POKEY: eight bytes AUDF1, AUDC1 .. AUDF4, AUDC4 in
 * g_snd_pk, written by the logic at the Atari's own points and converted to the GB APU once per
 * logic frame (sound.c / gbsound.c).  Reference: src/nes/snd.s (the proven NES runtime port) and
 * tools/atari_sound_model.py (the Atari ground truth):
 *   channel 1  engine / skid / brake / off-road / push: written inside speed.c (gb_speed_engine,
 *              the $A72A-$A8C8 block) -> g_snd_pk[0..1]
 *   channel 2  road / traffic / snow / last-hour beep: gb_snd_road_rule ($A6D2) computed at the
 *              end of a driving frame for the next frame (held in g_snd_f2n/g_snd_c2n)
 *   channel 3  tunes only (tune_play $A60A): gb_snd_tune, tables sound_tables_state.c
 *   channel 4  siren / beeps / blown / repair: gb_snd_vbi ($BDA7-$BDF5), which also counts the
 *              beep timer ZP(0x03) once per frame (no count while the siren sounds)
 *   message selection stays in message.c: the platform calls gb_msg_select(demo) separately.
 *
 * Platform call order (see docs/GB_SOUND_BUILD.md and src/gb/game/README.md):
 *   boot / soft reset : gb_snd_boot()            (after the Atari boot state is set)
 *   every logic frame : ... all flow / driving / map logic ...
 *                       gb_snd_frame()           (ONE call, at the very end, before clearing
 *                                                 g_flow_map_req / g_flow_leg_req, see below)
 *                       gb_snd_plat_frame()      (gbsound.c: convert + GB APU register writes;
 *                                                 NOT from the VBI/ISR)
 *   gb_snd_frame() dispatches on the same flags as the NES snd_frame: g_flow_map_req /
 *   g_flow_leg_req (silence, beep timer waits), attract demo (silence), g_map_pend (map idle /
 *   standings silence), ZP(0x5D) != 0 (tune frame), otherwise driving (held channel 2, VBI part,
 *   then the channel-2 rule for the next frame).  It includes the VBI part and the beep count:
 *   do NOT call gb_beep_tick() or gb_snd_vbi() separately when gb_snd_frame() runs.  Keep the
 *   request flags set until after gb_snd_frame() (clear g_flow_leg_req in the leg-start init
 *   that follows, and g_flow_map_req in the renderer's upload step for the next frame).
 */
#ifndef GB_GAME_SOUND_STATE_H
#define GB_GAME_SOUND_STATE_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


/* Virtual POKEY registers: F1 C1 F2 C2 F3 C3 F4 C4 (Atari $D200-$D207 order). */
extern uint8_t g_snd_pk[8];

/* Channel 2 held for the next driving frame (NES snd_f2n / snd_c2n). */
extern uint8_t g_snd_f2n;
extern uint8_t g_snd_c2n;

/* NES snd_init / _snd_call mode 0: clear g_snd_pk, held channel 2 = $30/0.  Does not touch the
 * beep timer ZP(0x03) (as the NES). */
void gb_snd_boot(void) GB_BANKED;

/* NES snd_frame: once per logic frame at the very end (driving, map, standings, tune frames),
 * before the platform consumes/clears g_flow_map_req / g_flow_leg_req.  Includes the VBI part
 * (siren / beeps / $03 countdown) and the channel-2 rule.  Message selection is separate. */
void gb_snd_frame(void) GB_BANKED;
void gb_snd_frames(void) GB_BANKED; /* one banked call: gb_snd_frame + gb_snd_plat_frame */

/* NES snd_road_rule ($A6D2): channel 2 for the next driving frame -> g_snd_f2n/g_snd_c2n.
 * Uses ZP(0x02)+1 (it runs at the end of a frame for the next one, as the NES). */
void gb_snd_road_rule(void);

/* NES snd_vbi ($BDA7): channel 4 siren / beeps / noise ramp and the ZP(0x03) countdown.  Called
 * by gb_snd_frame(); exported for host checks and for a platform that drives the split by hand
 * (then it must not also call gb_snd_frame(), and must call gb_beep_tick() never). */
void gb_snd_vbi(void);   /* plain: called only inside sound_state.c (same bank 12) */

/* tune_play ($A60A) register writes for the current step ZP(0x5D) and ZP(0x5C): all four
 * channels (WELCOME $5C bit7 set: four voices; SORRY: channel 1 only).  Does not step the tune
 * (flow.c gb_tune_step does that earlier in the frame). */
void gb_snd_tune(void);

/* Atari sub_7A5B: clear AUDC1..AUDC4 and the held channel 2 (everything silent). */
void gb_snd_silence(void) GB_BANKED;

#endif /* GB_GAME_SOUND_STATE_H */
