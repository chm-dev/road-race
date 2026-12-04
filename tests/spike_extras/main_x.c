/*
 * main_x.c - Stage 4 extras micro-benchmarks, NES only, NOT the game (no road kernel).
 *
 * Every frame (window A, right after the NMI): build a worst-case scene from an LFSR, then run each
 * extra in C and in asm between x_mark() probe calls (tests/spike_extras/measure_x.mjs records the
 * cycles between consecutive marks), and compare C vs asm outputs (x_err_*).  The asm dashboard
 * stripes go into the real transfer buffer, so the NMI (src/nes/nmi.s, unchanged) drains them: its
 * length and the scanline of its last VRAM write are measured too.
 *
 * x_mode (written by the test before running): 0 = dashboard split like the Atari's 30 Hz update
 * (odd frames: timer + mph + odometer + mph needle, even frames: rpm needle), 1 = everything every
 * frame, 2 = no dashboard stripes (NMI baseline), 3 = observed scene (4 traffic cars, all on screen) with
 * nothing within collision reach, dashboard split as mode 0.
 *
 * Marks (span = cycles from the previous mark): 1 calibration, 2 oam_c, 4 oam_a, 6 coll_c, 7 coll_a,
 * 9 dash_c, 10 dash_a, 12 zone_c, 13 zone_a.  Others are bookkeeping, ignored.
 */
#include <nes/nes.h>
#include "x.h"
#include "gen/xgen.h"

uint8_t x_id, x_mode, x_frame;
uint8_t x_err_oam, x_err_coll, x_err_dash, x_err_zone;
uint8_t x_hits_p1, x_hits_m;
uint8_t x_dbg[64];
extern uint8_t xa_pk[];

uint8_t ob_n, ob_x[X_NOBJ], ob_y[X_NOBJ], ob_w[X_NOBJ], ob_h[X_NOBJ], ob_t[X_NOBJ], ob_a[X_NOBJ];
uint8_t oam_start, oam_used, x_oam_used_c, oam_c_now, x_oam_checks;

uint8_t pl_x, p0rows[13];
uint8_t cb_n, cb_r0[4], cb_T[3], cb_dbl[3], cb_p2lo[3], cb_p2hi[3], cb_p3lo[3], cb_p3hi[3];
uint8_t rs_r0, rs_r1, rs_plo, rs_phi, rs_hm0, rs_hm3, rs_dbl;
uint8_t co_p1, co_m, cc_p1, cc_m;

uint8_t dh_tlo, dh_thi, dh_speed, dh_dlo, dh_dhi, dh_frac, dh_rpm, dh_mph, dh_parts;
uint8_t xchk[256];
uint8_t xoam[256];
uint8_t xc_len, xa_len;

uint8_t zn_end[7], zn_col[7], zn_ground, zn_road;
uint8_t zn_cur[3], zn_cand[3], zn_age[3];
uint8_t zc_cur[3], zc_cand[3], zc_age[3], zc_pal[3];

extern void frame_wait(void);
extern uint8_t _crt0_paletteShadow[];

static uint16_t lfsr = 0xACE1u;
static uint8_t i, k, r, ph;

static uint8_t rnd(void)
{
    uint8_t b = (uint8_t)(((lfsr >> 0) ^ (lfsr >> 2) ^ (lfsr >> 3) ^ (lfsr >> 5)) & 1u);
    lfsr = (lfsr >> 1) | ((uint16_t)b << 15);
    return (uint8_t)lfsr;
}

static uint8_t bcd(uint8_t hi_max)
{
    uint8_t a = rnd() % hi_max, b = rnd() % 10u;
    return (uint8_t)((a << 4) | b);
}

static void obj(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t t)
{
    ob_x[ob_n] = x; ob_y[ob_n] = y; ob_w[ob_n] = w; ob_h[ob_n] = h; ob_t[ob_n] = t; ob_a[ob_n] = ob_n & 3u;
    ob_n++;
}

/* worst case by design (spec 7c/7e): player car + 7 traffic cars (two nearest double width) + roadside
   object (17 lines) + 2 horizon objects; x over the whole hpos range (partial and full clipping) */
static void scene(void)
{
    const uint8_t *p;
    ob_n = 0;
    pl_x = 0x60u + (rnd() & 0x3Fu);
    obj(pl_x, 163, 3, 1, 0x01);                                   /* player: 13 lines, 16 cc */
    for (k = (x_mode == 3u) ? 3u : 0u; k < 7u; k++)                /* traffic, bands 6..0 top to bottom */
        obj((x_mode == 3u) ? (uint8_t)(0x30u + (rnd() & 0x7Fu)) : rnd(), (uint8_t)(84u + 13u * k),
            (k >= 5u) ? 3u : 2u, 1, (uint8_t)(0x11u + 8u * k));
    obj((x_mode == 3u) ? (uint8_t)(0x30u + (rnd() & 0x7Fu)) : rnd(), 120, 3, 2, 0x51);  /* roadside object, 17 lines */
    obj(0x31u + (rnd() & 7u), 64, 3, 1, 0x71);                     /* horizon objects P0, P1 */
    obj(0xA1u + (rnd() & 7u), 64, 3, 1, 0x71);
    oam_start = x_frame;                                           /* object-order rotation */

    /* collisions: two double-width bands cover the 13 player rows; even frames overlap the player */
    for (r = 0; r < 13u; r++) p0rows[r] = xd_p0[r];
    p0rows[2] = (x_frame & 2u) ? 0xBDu : 0x3Cu;                    /* wheel animation ($0CAC) */
    p0rows[10] = rnd(); p0rows[11] = rnd(); p0rows[12] = rnd();     /* $0CB4-$0CB6 */
    cb_n = 2; cb_r0[0] = 0; cb_r0[1] = 6; cb_r0[2] = 13;
    for (k = 0; k < 2u; k++) {
        cb_T[k] = (x_frame & 1u) ? rnd() : (uint8_t)(pl_x - 15u + (rnd() % 31u));
        cb_dbl[k] = 1;
        p = xd_shape + (rnd() & 0xE0u);
        cb_p2lo[k] = (uint8_t)(uint16_t)p; cb_p2hi[k] = (uint8_t)((uint16_t)p >> 8);
        p = xd_shape + (rnd() & 0xE0u) + 3u;
        cb_p3lo[k] = (uint8_t)(uint16_t)p; cb_p3hi[k] = (uint8_t)((uint16_t)p >> 8);
    }
    rs_r0 = 0; rs_r1 = 13;
    p = xd_mshape + (rnd() & 0xE0u);
    rs_plo = (uint8_t)(uint16_t)p; rs_phi = (uint8_t)((uint16_t)p >> 8);
    rs_hm0 = (uint8_t)(pl_x - 4u + (rnd() & 15u));
    rs_hm3 = (uint8_t)(rs_hm0 + 6u);
    rs_dbl = x_frame & 1u;
    if (x_mode == 3u) {                                            /* typical: nothing within reach */
        cb_T[0] = pl_x ^ 0x80u; cb_T[1] = pl_x ^ 0x80u;
        rs_r1 = rs_r0;
    }

    /* dashboard: every item changes (worst case) */
    dh_thi = bcd(10); dh_tlo = bcd(6);
    dh_speed = rnd() % 121u;
    dh_dlo = bcd(10); dh_dhi = bcd(10); dh_frac = bcd(10);
    if (rnd() & 1u) dh_dlo |= 0x90u;
    if (rnd() & 1u) dh_dhi = (uint8_t)((dh_dhi & 0xF0u) | 9u);
    dh_rpm = rnd() % 37u;
    dh_mph = rnd() % 44u;
    if (x_mode == 1u) dh_parts = 7;
    else if (x_mode == 2u) dh_parts = 0;
    else dh_parts = (x_frame & 1u) ? 3u : 4u;

    /* zone colours: band ends rising with X (band 6 = top), colours and ground/road random */
    for (k = 0; k < 7u; k++) {
        zn_end[k] = (uint8_t)(k * 12u + (rnd() & 7u));
        zn_col[k] = (rnd() & 3u) ? (uint8_t)(0x02u + k) : rnd();
    }
    zn_ground = (rnd() & 1u) ? 0x00u : 0x42u;
    zn_road = (rnd() & 1u) ? 0x04u : 0x08u;
}

void main(void)
{
    for (i = 0; i < 64u; i++) shadow_OAM[i].y = 0xF0u;
    for (k = 0; k < 3u; k++) { zn_cur[k] = zc_cur[k] = 0xFFu; zn_cand[k] = zc_cand[k] = 0xFFu; }
    shadow_PPUCTRL |= 0x20u;              /* 8x16 sprites */
    display_on();
    SHOW_SPRITES;
    SHOW_BKG;
    for (;;) {
        frame_wait();
        x_frame++;
        scene();

        MARK(0);
        MARK(1);                          /* calibration: two marks back to back */
        ph = x_frame & 7u;                /* one C version per frame (they are slow): 0 oam, 1 coll, 2-3 dash */
        oam_c_now = ph == 0u;
        if (oam_c_now) {
            oam_c();
            MARK(2);
            for (i = 0; i < 255u; i++) xoam[i] = ((uint8_t *)shadow_OAM)[i];
            xoam[255] = ((uint8_t *)shadow_OAM)[255];
            x_oam_used_c = oam_used;
            for (i = 0; i < 64u; i++) shadow_OAM[i].y = 0x55u;     /* asm must rewrite every slot 1..63 */
            shadow_OAM[0].y = xoam[0];
        }
        MARK(3);
        oam_a();
        MARK(4);
        if (oam_c_now) {
            for (i = 0; i < 255u; i++) if (xoam[i] != ((uint8_t *)shadow_OAM)[i]) { x_err_oam++; break; }
            if (xoam[255] != ((uint8_t *)shadow_OAM)[255] || x_oam_used_c != oam_used) x_err_oam++;
            x_oam_checks++;
        }

        MARK(5);
        if (ph == 1u) { coll_c(); MARK(6); }
        coll_a();
        MARK(7);
        if (ph == 1u && (cc_p1 != co_p1 || !cc_m != !co_m)) {   /* m: hit/no hit (different mask spaces) */
            x_err_coll++;
            if (!x_dbg[0]) {
                x_dbg[0] = 1; x_dbg[1] = cc_p1; x_dbg[2] = co_p1; x_dbg[3] = cc_m; x_dbg[4] = co_m;
                x_dbg[5] = pl_x; x_dbg[6] = rs_hm0; x_dbg[7] = rs_hm3; x_dbg[8] = rs_dbl; x_dbg[9] = rs_plo; x_dbg[10] = rs_phi;
                x_dbg[11] = cb_T[0]; x_dbg[12] = cb_T[1];
                for (i = 0; i < 13u; i++) x_dbg[16u + i] = p0rows[i];
                for (i = 0; i < 20u; i++) x_dbg[32u + i] = xa_pk[i];
            }
        }
        if (co_p1) x_hits_p1++;
        if (co_m) x_hits_m++;

        MARK(8);
        if (ph == 2u || ph == 3u) { dash_c(); MARK(9); }
        dash_a();
        MARK(10);
        if (ph != 2u && ph != 3u) { /* no C this frame */ }
        else if (xc_len != xa_len) x_err_dash++;
        else {
            for (i = 0; i <= xc_len; i++) if (xchk[i] != ((uint8_t *)0x0100)[i]) { x_err_dash++; break; }
        }
        dash_commit();

        MARK(11);
        zone_c();
        MARK(12);
        zone_a();
        MARK(13);
        for (k = 0; k < 3u; k++) {
            if (zc_pal[k] != _crt0_paletteShadow[5u + 3u * k] || zc_cur[k] != zn_cur[k] ||
                zc_cand[k] != zn_cand[k] || zc_age[k] != zn_age[k]) { x_err_zone++; break; }
        }
    }
}
