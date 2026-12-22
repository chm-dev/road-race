/*
 * state.h - shared game state for the GB/GBC port (plain C, no SDK headers).
 *
 * The game logic keeps the Atari zero page as one flat 256-byte array, so the validated Python
 * models (which index a 64 KB Atari `mem` image) port literally:
 *     Python  mem[0x5E]   ->  ZP(0x5E)
 *     Python  mem[0x80+x] ->  ZP(0x80 + x)
 * Low zero page is NOT remapped (unlike the NES port, the GB has no runtime living there).  The
 * Atari work area $78-$E5 and the band ends $F5-$FB therefore sit at their own addresses.
 *
 * High-RAM/ROM state is converted: Atari ROM tables become const arrays (tables_road.c etc.);
 * the few high-RAM bytes the logic changes are named globals in state.c.  Nothing here is
 * graphics state: rendering reads these bytes through its own interface.
 */
#ifndef GB_GAME_STATE_H
#define GB_GAME_STATE_H

#include <stdint.h>

extern uint8_t g_zp[0x100];          /* the Atari zero page $00-$FF */
#define ZP(a) (g_zp[(uint8_t)(a)])

/* ---- high-RAM state the logic reads/writes (Atari address in the comment) ---- */
extern uint8_t g_hzlo;               /* $0A0F horizon LMS lo (display list) */
extern uint8_t g_hzhi;               /* $0A10 horizon LMS hi */
extern uint8_t g_BB22;               /* SMC: rpm needle target raw ($54 - rpm, 0 while pushing) */
extern uint8_t g_8F10;               /* SMC: rpm box blink HPOS (0 / $40 in the dashboard) */
extern uint8_t g_BDB6;               /* $BDB6 SMC: VBI police-lights target ($C2 / $B8) */
extern uint8_t g_ADD3;               /* $ADD3 SMC: hazard table address lo (Atari address $95xx / $9748 lo $48) */
extern uint8_t g_ADD4;               /* $ADD4 SMC: hazard table address hi ($95 / $97) */
extern uint8_t g_9F58;               /* $9F58 SIZEM table entry of the roadside object ($9F58 = $9F59) */
extern uint8_t g_9F59;               /* $9F59 second SIZEM mode byte (written together with $9F58) */

/* ---- flow / map / standings high-RAM state (appended by the flow port; Atari address in the comment) ---- */
extern uint8_t g_flow_msg;           /* $070D map status-line scroll byte, final-standings wait (>= $7A) */
extern uint8_t g_flow_stand_flag;    /* $077E standings flag, bit7 = standings / route select due */
extern uint8_t g_flow_block[12];     /* $0786B-$07876 record block (ET digits 6 B / disqualified block 12 B) */
extern uint8_t g_flow_et_text[6];    /* $0905-$090A ET digits (Atari screen codes $10-$19) */
extern uint8_t g_flow_mph[3];        /* $0913-$0915 MPH digits (Atari screen codes $10-$19) */
extern uint8_t g_flow_from_text[13]; /* $0938-$0944 FROM name field (Atari internal codes) */
extern uint8_t g_flow_to_text[13];   /* $0950-$095C TO name field (Atari internal codes) */
extern uint8_t g_flow_status_line[32]; /* $0980-$099F status line (Atari internal codes; 'R' at +0 / 'I' at +2) */
extern uint8_t g_flow_maptext[0x4D]; /* $09A4-$09F0 map text cells (cleared to $0E by sub_7BC1) */
extern uint8_t g_flow_route;         /* $7519 route 1-4 (4 = U.S. Tour) */
extern uint8_t g_flow_7564;          /* $7564 tab_7564 (timer_out writes $36) */
#ifdef __SDCC
extern __at(0xA000) uint8_t g_stand_records[4][250];   /* SRAM (MBC5, ENABLE_RAM) */
#else
extern uint8_t g_stand_records[4][250];
#endif /* $7C00-$7FFF standings records, 4 routes x 10 x 25 bytes */
extern uint8_t g_BB4F;               /* $BB4F SMC: rpm needle position (drawn clamped to $24) */
extern uint8_t g_BBAB;               /* $BBAB SMC: mph needle position 0..$2B */
extern uint8_t g_8F15;               /* $8F15 SMC: radar light HPOS ($C2 shown / 0 off) */

/* ---- sprite / PMG source state (appended by the sprites port; see sprites.h) ---- */
extern uint8_t g_spr_rs_dst;         /* Atari _rs_dst: PMG line of the roadside shape row 0 (0 = none/hidden) */
extern uint8_t g_spr_r172;           /* P0 line-172 byte state (Atari tab_0CAC): 0 = $3C, 1 = $BD */
extern uint8_t g_spr_wheel_y;        /* Y used for the player wheel rows at $B541 (0..2) */
extern uint8_t g_spr_blink;          /* blink state of the last OAM build (attr-$99 band 0 row $3A = $C3) */
extern uint8_t g_spr_set;            /* sprite tile set currently loaded in VRAM (gb_spr_select) */

/* ---- sound state (appended by the sound port; see sound_state.h) ---- */
extern uint8_t g_snd_pk[8];          /* virtual POKEY bytes: AUDF1,AUDC1 .. AUDF4,AUDC4 (g_snd_pk[0..7]) */

/* ---- helpers ---- */
/* 6502 ADC/SBC without decimal mode; carry in/out as 0/1.  C has no carry, so the ports spell the
 * 6502 sequences out; these two cover the common add/subtract-with-carry forms. */
static inline uint8_t gb_adc(uint8_t a, uint8_t b, uint8_t c, uint8_t *carry)
{
    uint16_t s = (uint16_t)a + b + c;
    *carry = (uint8_t)(s >> 8);
    return (uint8_t)s;
}
static inline uint8_t gb_sbc(uint8_t a, uint8_t b, uint8_t c, uint8_t *carry)
{
    uint16_t d = (uint16_t)a - b - (1u - c);
    *carry = (uint8_t)(d < 0x100u);
    return (uint8_t)d;
}

#endif /* GB_GAME_STATE_H */
