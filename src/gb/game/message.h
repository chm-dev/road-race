/*
 * message.h - Atari driving message-line selection (VBI $BED4 and msg_select $BEEA-$BF72) for the
 * GB/GBC port.
 *
 * Reference: src/nes/snd.s msg_select, tools/atari_sound_model.py msg_index (validated against
 * the live re_snd_* captures), assets/gb/messages.json (the 16 lines: msg0..msg13 = the Atari
 * tab_8CFC/tab_8D0A lines, attract_8A0C = '"START" ENGINE', attract_8A1B = '"SELECT" FIELD').
 *
 * gb_msg_select() is called once per frame at the end of the driving frame (the Atari runs it in
 * the VBI; the NES at the end of _snd_frame_call, after all logic) and returns:
 *   0..13  message line (0 blank, 1 WELCOME, 2 LOW FUEL, 3 RADAR WARNING, 4 ENGINE BLOWN!,
 *          5 OUT OF GAS, 6 PUSH TO PUMP, 7 WHERE'S THE FIRE, 8 GAS ON LEFT, 9 SORRY,
 *          10 OK, WISE GUY!!, 11 FILL'ER UP?, 12 GAS ON RIGHT, 13 CITY LIMITS)
 *   14     the attract line '"START" ENGINE' (NES _ds_msg_want 14; also the non-player, non-tune
 *          state = the "attract" result of atari_sound_model.msg_index).  The 15 '"SELECT" FIELD'
 *          line follows "press any key" and is chosen by the flow/attract code, not here.
 * demo != 0 = attract frames (NES _rd_demo): always 14.
 * Inputs: $5C player_game, $5D tune_step, $17 radar, $5F speed, $76 traffic_speed, $15
 * police_stop, $20 pump flags, $3A dist_hi, $1A gas_sign_tbd, $1B car_state, $23 fuel.
 *
 * The Atari writes the chosen line's display-list address in the VBI; the GB renderer picks the
 * text by index from assets/gb/messages.json.
 */
#ifndef GB_GAME_MESSAGE_H
#define GB_GAME_MESSAGE_H

#include <stdint.h>
#ifndef GB_BANKED
#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif
#endif


#define GB_MSG_ATTRACT 14u      /* '"START" ENGINE' line index */

/* VBI message selection: 0..13 (message line) or 14 (attract line). */
uint8_t gb_msg_select(uint8_t demo) GB_BANKED;

/* VBI $BF75 rule: the message colour byte is the frame counter ($02) every frame.  The renderer
 * maps this Atari colour byte through its palette (message colour = COLPF0 = frame_ctr). */
uint8_t gb_msg_colour(void) GB_BANKED;

#endif /* GB_GAME_MESSAGE_H */
