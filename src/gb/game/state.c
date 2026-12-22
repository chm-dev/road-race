/*
 * state.c - shared GB/GBC game state (see state.h).  Reset values are set by the leg/game start
 * (later modules), not here: state.c only provides the storage.
 */
#pragma bank 9
#include "state.h"

uint8_t g_zp[0x100];
uint8_t g_hzlo;
uint8_t g_hzhi;
uint8_t g_BB22;
uint8_t g_8F10;
uint8_t g_BDB6;
uint8_t g_ADD3;
uint8_t g_ADD4;
uint8_t g_9F58;
uint8_t g_9F59;

/* flow / map / standings high-RAM state (see state.h) */
uint8_t g_flow_msg;
uint8_t g_flow_stand_flag;
uint8_t g_flow_block[12];
uint8_t g_flow_et_text[6];
uint8_t g_flow_mph[3];
uint8_t g_flow_from_text[13];
uint8_t g_flow_to_text[13];
uint8_t g_flow_status_line[32];
uint8_t g_flow_maptext[0x4D];
uint8_t g_flow_route;
uint8_t g_flow_7564;
#ifdef __SDCC
__at(0xA000) uint8_t g_stand_records[4][250];   /* SRAM: $7C00-$7FFF in the Atari map */
#else
uint8_t g_stand_records[4][250];
#endif
uint8_t g_BB4F;
uint8_t g_BBAB;
uint8_t g_8F15;

/* sprite / PMG source state (appended by the sprites port; see sprites.h) */
uint8_t g_spr_rs_dst;
uint8_t g_spr_r172;
uint8_t g_spr_wheel_y;
uint8_t g_spr_blink;
uint8_t g_spr_set;

/* sound state (appended by the sound port; see sound_state.h) */
uint8_t g_snd_pk[8];            /* virtual POKEY bytes: AUDF1 AUDC1 .. AUDF4 AUDC4 */
