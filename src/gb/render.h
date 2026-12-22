/*
 * render.h - Road Race GB/GBC driving-screen renderer core (pure C, no SDK headers).
 *
 * The per-frame state is a double-buffered 1 KiB "render bank" in WRAM (two banks at fixed
 * addresses, 0xC800 and 0xCC00 on the GB; the STAT HBlank ISR reads the active bank's page
 * number from g_tab_base):
 *
 *   offset 0x000   SCX[144]: display lines 0..143 (one page) - read by the HBlank ISR for line n
 *                  at LY = n-1; line 0 is written by the VBlank handler.  SCY = row_id - row id
 *                  (the BG scroll adds the screen row), so the source row id is (SCY + row) & 0xFF.
 *   offset 0x100   SCY[144] (one page)
 *   offset 0x200   event byte per display line, EV[144] (one page; 0 = none)
 *   offset 0x1C0   msg_active (1 = window/message active for this frame; VBlank enables the window)
 *   offset 0x300   16 event records x 16 bytes:
 *                    byte 0  type: 0x00 set BG palette (byte1 = palette, bytes 2..9 = 4 RGB555 words)
 *                                  0x01 set band: palette byte1 entries 1 and 2 = word (bytes 2..3)
 *                                  0x02 set BGP (byte1)
 *                                  0x82 set BGP (byte1) and clear window enable (LCDC.5)
 *                                  0x83 clear window enable (LCDC.5)
 *                                  0x84 dashboard (line 112): SCX=0, SCY=144, stop the per-line
 *                                       STAT source until the VBlank handler re-arms it
 *                                  0x85 as 0x84 and set BGP (byte1) - DMG dashboard event
 *                    event 0 and 1 are applied by the VBlank handler; events 2..15 are named by
 *                    the table's event byte (0 = none) and applied by the ISR while it loads
 *                    that line's pair.
 *
 * gb_render_build_frame() fills the bank selected by g_build_bank from the Atari state
 * (g_zp, g_hzlo/g_hzhi) and the two flags g_render_theme / g_render_msg.  It is a pure function
 * of the state: host-checked against tools/gb_render_ref.py over all traces and random states
 * (tests/host_gb_render.ps1).
 */
#ifndef GB_RENDER_H
#define GB_RENDER_H

#include <stdint.h>

#ifdef __SDCC
#define GB_BANKED __banked
#else
#define GB_BANKED
#endif

#define GB_TABLE_LINES 144u
#define GB_RBANK_SCX_OFF 0x000u   /* 144 bytes (page 0 of the bank) */
#define GB_RBANK_SCY_OFF 0x100u   /* 144 bytes (page 1) */
#define GB_RBANK_EV_OFF 0x200u    /* 144 bytes (page 2) */
#define GB_RBANK_SIZE 1024u
#define GB_RBANK_MSG_OFF 0x1C0u
#define GB_RBANK_EVENTS_OFF 0x300u
#define GB_RBANK_EVENT_SIZE 16u
#define GB_RBANK_EVENT_COUNT 16u
#define GB_RBANK_ADDR0 0xD000u
#define GB_RBANK_ADDR1 0xD400u

#define GB_EV_NONE 0xFFu
#define GB_EV_FULL_PAL 0x00u
#define GB_EV_BAND 0x01u
#define GB_EV_BGP 0x02u
#define GB_EV_BGP_WINOFF 0x82u
#define GB_EV_WINOFF 0x83u
#define GB_EV_DASH 0x84u       /* dashboard switch (line 112): SCX=0, SCY=144, stop the HBlank source */
#define GB_EV_DASH_BGP 0x85u   /* as 0x84, and BGP = byte1 (DMG dashboard shades $E4) */

/* Global state the builder consumes (filled by the platform main loop and the game modules). */
extern uint8_t g_render_is_cgb;  /* platform hook: 1 = GBC path */
extern uint8_t g_render_win_off;  /* message window switch-off row (8 msg, 24 pause) */
extern uint8_t g_render_theme;    /* 0 = day shade table, 1 = night */
extern uint8_t g_render_msg;      /* 1 = message window active this frame */
extern uint8_t g_render_cgb;      /* 1 = GBC palette events, 0 = DMG BGP events (boot) */
extern uint8_t g_build_bank;      /* bank the main loop builds next (0/1) */
extern uint8_t g_active_bank;     /* bank on screen (VBlank swaps) */
extern uint8_t g_tab_base;        /* active bank page: 0xD0 or 0xD4; read by the STAT ISR */
/* g_rbank_mem: two 1 KiB banks at GB WRAM 0xD000/0xD400 (defined in render.c, __at(0xD000)) */

void gb_render_build_frame(void) GB_BANKED;   /* render_build.c C reference (not linked; host checks) */
void gb_render_build_frame_fast(void) GB_BANKED;  /* render_fast.c (bank 14 with gb_render_data.c); built-in builder */
uint8_t *gb_render_bank(uint8_t bank);

/* ---- dashboard values API (dials agent) -------------------------------------------------
 * Single-variable cells resolve straight from the pattern tables.  The four multi-variable
 * cells: 29 (timer0+timer1), 35 (mph1+mph2) and 70 (odo1+odo2) are composed from per-variable
 * pixel masks (the variables affect disjoint pixels and share one palette); cell 24
 * (blink+rpm0+rpm1) overlaps and is not driven by this API (it keeps its base pattern; the
 * dials agent can add composed patterns to the generator when blink's exact art is wired).
 * The platform polls g_dash_vals when g_dash_active != 0 (see main.c / gb_dash_poll). */
enum {
    GB_DASH_FUEL = 0, GB_DASH_BLINK, GB_DASH_MPH, GB_DASH_RPM, GB_DASH_TIMER0, GB_DASH_TIMER1,
    GB_DASH_TIMER2, GB_DASH_TIMER3, GB_DASH_MPH0, GB_DASH_MPH1, GB_DASH_MPH2, GB_DASH_RADAR,
    GB_DASH_LOWFUEL, GB_DASH_ODO0, GB_DASH_ODO1, GB_DASH_ODO2, GB_DASH_ODO3, GB_DASH_RPM0,
    GB_DASH_RPM1, GB_DASH_VAR_COUNT
};
typedef struct { uint8_t v[GB_DASH_VAR_COUNT]; } gb_dash_vals_t;
extern gb_dash_vals_t g_dash_vals;
extern uint8_t g_dash_active;

#endif /* GB_RENDER_H */
