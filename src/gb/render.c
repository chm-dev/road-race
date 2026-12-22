/*
 * render.c - Road Race GB/GBC driving-screen renderer: WRAM state (double-buffered render banks,
 * machine flags, dashboard values) and bank accessor.  The pure per-frame table/colour builder is
 * in render_build.c (ROM bank 7); both are host-checked by tests/host_gb_render.ps1.
 *
 * Table (see render.h): 144 entries {SCX, SCY, ev}.
 *   display rows 0..9   horizon   (Atari beam 73..82), row = 236 + horizon-pool slot from the set
 *                       (mesa terrain $09..$0E / skyline city 0..24), SCX = d = w0 - S0 - 192*k0
 *   display rows 10..111 road      (beam 83..184): line L = 73+row; skyline extension lines
 *                       (phase sky, $33 != 8, L < 91-$33) are horizon rows from the skyline set;
 *                       the others are road rows: pair k = (L-83)>>1, p = ZP($E5-2k),
 *                       SCX = K_A[L] - p (row A) or K_B[L] - p (row B when SCX > 96);
 *                       lines 97..184 use the marking-on row (+88) when mark_on(L, $2B>>4)
 *   display rows 112..143 dashboard: SCY = row-112, SCX = 0
 * w0 = 4*(LMS & $7FF) + 16 - (ZP($07) & 7); phase = sky iff ($34 bit7) and LMS >= $2400.
 * K_A[L] = 192*CANON[L] + 40 - baseA[L], K_B[L] = K_A[L] + baseA[L] - baseB[L] (generated).
 *
 * Colour events (see render.h): the per-line colour rule is vbi_state + the Atari band schedule
 * ($8E1F first road lines, band_tables $7B19 band ends from page $14 + ZP($09), colours from
 * T91E1[0x37+terrain] or 2 + 0..6): horizon rows show the VBI colours, road rows start with the
 * horizon PF0/PF1 and switch to band colours at the band starts bs[6]=17, bs[xb] = 113 - F[xb+1]
 * (F[1..6] = band table bytes 1..6); the first road row rf = 10 + (sky ? 8 - $33 : 0).
 * GBC: palette 0 (horizon rows 240..255) and palette 1 (road rows + the mixed tile row 29) are
 * set at VBlank to the horizon colours, palette 1 is switched to the road colours at rf and its
 * entries 1/2 are rewritten at each band start.  DMG: BGP = identity on dashboard rows, the
 * message BGP on rows 0..7 while a message is shown (gb_r_msg_bgp), else the colour->shade map
 * of the theme (gb_r_shade[theme]) applied to the line's four colour registers.
 */
#include <stdint.h>
#include "render.h"
#include "gen/gb_render_data.h"
#include "game/state.h"

uint8_t g_render_theme;
uint8_t g_render_msg;
uint8_t g_build_bank;
uint8_t g_active_bank;
uint8_t g_tab_base;

#ifdef __SDCC
uint8_t __at(0xD000) g_rbank_mem[2048];
#else
uint8_t g_rbank_mem[2048];
#endif

gb_dash_vals_t g_dash_vals;
uint8_t g_dash_active;

uint8_t *gb_render_bank(uint8_t bank)
{
    return &g_rbank_mem[(uint16_t)(bank & 1u) * GB_RBANK_SIZE];
}

/* message window switch-off row (8 = message line, 24 = 3-row pause menu); set by gb_game_main.c */
uint8_t g_render_win_off = 8u;
