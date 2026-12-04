/*
 * xc.c - C versions of the Stage 4 extras (the reference the asm in xa.s is checked against).
 * Plain SDCC C with file-scope statics (AGENTS.md rules 1 and 3), written as the game would.
 */
#include <nes/nes.h>
#include "x.h"
#include "gen/xgen.h"

/* ------------------------------------------------------------------ (a) objects -> OAM */
static uint8_t s_i, s_r, s_c, s_slot, s_tile, s_y, s_n;
static int16_t s_xn, s_sx;

/* objects in rotated order (start = oam_start mod n: cycling policy), slots linear from 1, row-major */
void oam_c(void)
{
    s_slot = 1;
    if (ob_n) {
        s_i = oam_start % ob_n;
        for (s_n = ob_n; s_n; s_n--) {
            s_xn = (int16_t)(((uint16_t)xd_xn_hi[ob_x[s_i]] << 8) | xd_xn_lo[ob_x[s_i]]);
            s_y = ob_y[s_i] - 1u;
            s_tile = ob_t[s_i];
            for (s_r = 0; s_r < ob_h[s_i]; s_r++) {
                for (s_c = 0; s_c < ob_w[s_i]; s_c++) {
                    s_sx = s_xn + (int16_t)(s_c << 3);
                    if (s_sx < 0 || s_sx > 255) continue;
                    if (s_slot == 64u) goto full;
                    shadow_OAM[s_slot].y = s_y;
                    shadow_OAM[s_slot].tile = s_tile + (uint8_t)(s_c << 1);
                    shadow_OAM[s_slot].prop = ob_a[s_i];
                    shadow_OAM[s_slot].x = (uint8_t)s_sx;
                    s_slot++;
                }
                s_y += 16u;
                s_tile += (uint8_t)(ob_w[s_i] << 1);
            }
            if (++s_i == ob_n) s_i = 0;
        }
    }
full:
    oam_used = s_slot - 1u;
    for (; s_slot < 64u; s_slot++) shadow_OAM[s_slot].y = 0xF0u;   /* hide the rest */
}

/* ------------------------------------------------------------------ (c) collisions */
static uint8_t c_b, c_r, c_end, c_t, c_res, c_e8, c_m, c_ph, c_pl, c_ah, c_al;
static int16_t c_e;
static const uint8_t *c_p2, *c_p3, *c_wh, *c_wl, *c_mp;
static uint8_t c_mh[4], c_ml[4];          /* missile bit masks in player clocks: M0 left/right, M3 left/right */

static void mmask(uint8_t k, int16_t c, uint8_t w)
{
    uint8_t i;
    c_mh[k] = 0; c_ml[k] = 0;
    for (i = 0; i < w; i++, c++) {
        if (c >= 0 && c <= 15) {
            c_mh[k] |= xd_bit_hi[(uint8_t)c + 16u];
            c_ml[k] |= xd_bit_lo[(uint8_t)c + 16u];
        }
    }
}

void coll_c(void)
{
    /* traffic: P1 (player outline) vs P2|P3 of the band covering each player row */
    c_res = 0;
    for (c_b = 0; c_b < cb_n; c_b++) {
        c_e = (int16_t)pl_x - (int16_t)cb_T[c_b];
        if (c_e < -15 || c_e > 15) continue;
        c_e8 = (uint8_t)(c_e + 15);
        c_wh = xd_pm1_hi + ((uint16_t)c_e8 << 4);
        c_wl = xd_pm1_lo + ((uint16_t)c_e8 << 4);
        c_p2 = (const uint8_t *)(((uint16_t)cb_p2hi[c_b] << 8) | cb_p2lo[c_b]);
        c_p3 = (const uint8_t *)(((uint16_t)cb_p3hi[c_b] << 8) | cb_p3lo[c_b]);
        c_end = cb_r0[c_b + 1u];
        for (c_r = cb_r0[c_b]; c_r < c_end; c_r++) {
            c_t = c_p2[c_r] | c_p3[c_r];
            if (!c_t) continue;
            if (cb_dbl[c_b]) c_res |= (c_wh[c_r] & xd_exp_hi[c_t]) | (c_wl[c_r] & xd_exp_lo[c_t]);
            else c_res |= c_wh[c_r] & c_t;
        }
    }
    cc_p1 = c_res;

    /* roadside object: M0 (bits 1-0) and M3 (bits 7-6) vs P0 (player body) */
    c_res = 0;
    if (rs_r1 > rs_r0) {
        c_m = rs_dbl ? 2u : 1u;
        mmask(0, (int16_t)rs_hm0 - (int16_t)pl_x, c_m);
        mmask(1, (int16_t)rs_hm0 - (int16_t)pl_x + c_m, c_m);
        mmask(2, (int16_t)rs_hm3 - (int16_t)pl_x, c_m);
        mmask(3, (int16_t)rs_hm3 - (int16_t)pl_x + c_m, c_m);
        c_mp = (const uint8_t *)(((uint16_t)rs_phi << 8) | rs_plo);
        for (c_r = rs_r0; c_r < rs_r1; c_r++) {
            c_m = c_mp[c_r];
            if (!(c_m & 0xC3u)) continue;
            c_ah = 0; c_al = 0;
            if (c_m & 0x02u) { c_ah |= c_mh[0]; c_al |= c_ml[0]; }
            if (c_m & 0x01u) { c_ah |= c_mh[1]; c_al |= c_ml[1]; }
            if (c_m & 0x80u) { c_ah |= c_mh[2]; c_al |= c_ml[2]; }
            if (c_m & 0x40u) { c_ah |= c_mh[3]; c_al |= c_ml[3]; }
            c_ph = xd_exp_hi[p0rows[c_r]];
            c_pl = xd_exp_lo[p0rows[c_r]];
            c_res |= (c_ah & c_ph) | (c_al & c_pl);
        }
    }
    cc_m = c_res;
}

/* ------------------------------------------------------------------ (b) dashboard stripes */
#define DIG0      0x10u                    /* digit tiles '0'.. */
#define COLON     0x1Au
#define NT_TIMER  0x2368u
#define NT_MPH    0x2394u
#define CHR_ODO   0x1E00u                  /* 4 tiles, plane 0 only */
#define CHR_RPM   0x1E40u                  /* 6 tiles each */
#define CHR_MPHN  0x1EA0u

static uint8_t d_p, d_k, d_x, d_y, d_d0;
static uint16_t d_a;
static const uint8_t *d_s;

static void hdr(uint8_t n, uint16_t a)
{
    xchk[d_p++] = (uint8_t)(1u + 4u * (32u - n));
    xchk[d_p++] = 0;
    xchk[d_p++] = (uint8_t)(a >> 8);
    xchk[d_p++] = (uint8_t)a;
}

static void copy8(void)
{
    for (d_k = 0; d_k < 8u; d_k++) xchk[d_p++] = d_s[d_k];
}

static void needle(uint8_t idx, uint16_t a)
{
    d_s = xd_needle + (uint16_t)idx * 48u;
    for (d_y = 0; d_y < 6u; d_y++) {
        hdr(8, a);
        copy8();
        d_s += 8;
        a += 16u;
    }
}

void dash_c(void)
{
    d_p = 0;
    if (dh_parts & 1u) {
        hdr(5, NT_TIMER);
        xchk[d_p++] = DIG0 + (dh_thi >> 4);
        xchk[d_p++] = DIG0 + (dh_thi & 15u);
        xchk[d_p++] = COLON;
        xchk[d_p++] = DIG0 + (dh_tlo >> 4);
        xchk[d_p++] = DIG0 + (dh_tlo & 15u);
        /* mph = 2 * speed: hundreds by subtracting $32, the rest from tab_8C26 (BCD of 2*rem) */
        d_x = 0; d_y = dh_speed;
        while (d_y >= 0x32u) { d_y -= 0x32u; d_x++; }
        hdr(3, NT_MPH);
        xchk[d_p++] = DIG0 + d_x;
        xchk[d_p++] = DIG0 + (xd_bcd2[d_y] >> 4);
        xchk[d_p++] = DIG0 + (xd_bcd2[d_y] & 15u);
        /* rolling odometer: 4 tiles, plane 0 from the digit strip (Atari $BA90-$BB1F) */
        d_d0 = dh_dlo & 15u;
        hdr(8, CHR_ODO);
        d_s = xd_digits + (uint8_t)((d_d0 << 3) + xd_roll[dh_frac >> 4]); copy8();
        hdr(8, CHR_ODO + 16u);
        d_s = xd_digits + (uint8_t)(((dh_dlo & 0xF0u) >> 1) + xd_roll[d_d0]); copy8();
        d_x = (dh_dhi & 15u) << 3;
        if ((dh_dlo & 0xF0u) == 0x90u) d_x += xd_roll[d_d0];
        hdr(8, CHR_ODO + 32u);
        d_s = xd_digits + d_x; copy8();
        d_x = (dh_dhi & 0xF0u) >> 1;
        if ((dh_dhi & 15u) == 9u && (dh_dlo & 0xF0u) == 0x90u) d_x += xd_roll[d_d0];
        hdr(8, CHR_ODO + 48u);
        d_s = xd_digits + d_x; copy8();
    }
    if (dh_parts & 2u) needle(dh_mph, CHR_MPHN);
    if (dh_parts & 4u) needle(dh_rpm, CHR_RPM);
    xchk[d_p] = 0;
    xc_len = d_p;
}

/* ------------------------------------------------------------------ zone colours */
static const uint8_t ZREF_Y[3] = { 0x5Eu - (102u - 91u), 0x5Eu - (137u - 91u), 0x5Eu - (172u - 91u) };
static uint8_t z_i, z_b, z_c, z_v, z_g, z_rd;

void zone_c(void)
{
    z_g = xd_a2n[zn_ground >> 1];
    z_rd = xd_a2n[zn_road >> 1];
    for (z_i = 0; z_i < 3u; z_i++) {
        /* band of the reference line: bands X = 6..0 top to bottom, band X ends at line counter zn_end[X] */
        z_b = 6;
        while (z_b && ZREF_Y[z_i] <= zn_end[z_b]) z_b--;
        z_c = zn_col[z_b];
        z_v = xd_a2n[z_c >> 1];
        if ((z_v == z_g && (z_c >> 1) != (zn_ground >> 1)) || (z_v == z_rd && (z_c >> 1) != (zn_road >> 1))) {
            if (z_v == 0x0Fu) z_v = 0x2Du;
        }
        if (z_v == zc_cur[z_i]) {
            zc_cand[z_i] = 0xFFu; zc_age[z_i] = 0;
        } else {
            if (z_v == zc_cand[z_i]) zc_age[z_i]++;
            else { zc_cand[z_i] = z_v; zc_age[z_i] = 1; }
            if (zc_age[z_i] >= 5u) { zc_cur[z_i] = z_v; zc_cand[z_i] = 0xFFu; zc_age[z_i] = 0; }
        }
        zc_pal[z_i] = zc_cur[z_i];
    }
}
