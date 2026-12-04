/*
 * x.h - Stage 4 extras micro-benchmarks (tests/spike_extras/, NOT the game): shared state.
 * The C versions (xc.c) and the asm versions (xa.s) read the same inputs; main_x.c compares outputs.
 */
#ifndef X_H
#define X_H
#include <stdint.h>

#define X_NOBJ 16u

/* marker: Lua records cycles between consecutive x_mark() calls under the new x_id */
extern uint8_t x_id;
extern void x_mark(void);
#define MARK(n) do { x_id = (n); x_mark(); } while (0)

/* ---- (a) objects -> shadow OAM (8x16 sprites; slot 0 = sprite-0 hit, never written) */
extern uint8_t ob_n;
extern uint8_t ob_x[X_NOBJ];    /* Atari hpos (colour clock); NES x = (((x-$2C)*3)>>1)+2 (D15) */
extern uint8_t ob_y[X_NOBJ];    /* NES top line */
extern uint8_t ob_w[X_NOBJ];    /* sprites wide (8 px each) */
extern uint8_t ob_h[X_NOBJ];    /* sprite rows (16 lines each) */
extern uint8_t ob_t[X_NOBJ];    /* first tile (odd = pattern table $1000 in 8x16 mode) */
extern uint8_t ob_a[X_NOBJ];    /* attributes */
extern uint8_t oam_start;       /* first slot this frame (1..63): per-frame rotation = flicker policy */
extern uint8_t oam_used;        /* out: sprites emitted */

/* ---- (c) collisions, Atari semantics (P1PL, M0PL|M3PL bit 0), player rows beam 170-182 */
extern uint8_t pl_x;            /* player hpos $3F */
extern uint8_t p0rows[13];      /* player P0 (body) rows, animated */
extern uint8_t cb_n;            /* traffic bands covering the 13 player rows (1..3) */
extern uint8_t cb_r0[4];        /* first player row of each band; cb_r0[cb_n] = 13 */
extern uint8_t cb_T[3], cb_dbl[3];
extern uint8_t cb_p2lo[3], cb_p2hi[3], cb_p3lo[3], cb_p3hi[3];  /* shape row r of player row r */
extern uint8_t rs_r0, rs_r1;    /* player rows [r0, r1) covered by the roadside object (r1 = r0: none) */
extern uint8_t rs_plo, rs_phi;  /* missile rows, indexed by player row */
extern uint8_t rs_hm0, rs_hm3, rs_dbl;
extern uint8_t co_p1, co_m;     /* out: asm */
extern uint8_t cc_p1, cc_m;     /* out: C */

/* ---- (b) dashboard: transfer-buffer stripes (asm -> $0100, drained by the NMI; C -> xchk) */
extern uint8_t dh_tlo, dh_thi, dh_speed, dh_dlo, dh_dhi, dh_frac, dh_rpm, dh_mph, dh_parts;
extern uint8_t xchk[256];
extern uint8_t xc_len, xa_len;

/* ---- zone colours (runtime ZoneColours) */
extern uint8_t zn_end[7], zn_col[7], zn_ground, zn_road;
extern uint8_t zn_cur[3], zn_cand[3], zn_age[3];       /* asm state, output -> palette shadow 5/8/11 */
extern uint8_t zc_cur[3], zc_cand[3], zc_age[3], zc_pal[3];

void oam_c(void);
void coll_c(void);
void dash_c(void);
void zone_c(void);
extern void oam_a(void);
extern void coll_a(void);
extern void dash_a(void);
extern void zone_a(void);
extern void dash_commit(void);  /* asm: terminator + valid bit (both versions build the same bytes) */

#endif
