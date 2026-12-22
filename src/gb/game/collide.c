/*
 * collide.c - Atari overlap latches ($0F P1PL, $10 M0PL|M3PL) at 1:1 (see collide.h).
 * Uses the generated collision data (spr_coll.c, bank 9 with this file) so collision and the drawn PMG use the same
 * data; the shapes are the Atari PMG rows, not the composed tiles.
 *
 * Fast version (perf-logic, 2026-12-20):
 *   The literal per-pixel loops (16 clocks x 2 bands x 2 shapes per row with two variable-shift helper
 *   calls each) cost ~39k M-cycles/game frame on GBC.  The same latches are computed here with byte
 *   operations only:
 *   - $0F P1 vs traffic: the car P1 pattern is double width at $3F (each P1 bit covers two clocks).
 *     Every row's P1 byte is a constant (gb_spr_car_p1), so for a band at x the whole 16-clock P1 window
 *     is "aligned" onto the traffic byte bits by a per-band 8-bit transform of the 7 distinct P1 row
 *     patterns.  The overlap is then a single AND per shape byte (A1x for 1x bands, A2x for 2x bands).
 *     x beyond 240 (traffic rows clipped at clock 255) is handled by the tmask / generic 16-bit path.
 *   - $10 missiles: the clocks a missile covers are a contiguous range of at most 2*mult <= 8 clocks.
 *     Per frame the car pair mask and the traffic bit masks of the low/high half of each missile are
 *     precomputed; per row only the 4 road-row bits select them and AND with p0/p1/p2/p3.
 *   C reference: gb_coll_latches_ref() is compiled for the host checks (zig cc) and for the standalone
 *   target test ROM (-DGB_COLL_C); the target build uses the hand-written sm83 asm below, which is
 *   verified byte-exact against the C reference in Gearboy (build/gb_perf_logic/colltest).
 */
#pragma bank 9
#include "state.h"
#include "collide.h"
#include "sprites.h"
#include "tables_road.h"
#include "../gen/spr_data.h"

#if defined(__SDCC) && !defined(GB_COLL_C_REF)
#define GB_COLL_ASM 1
#endif

#if !defined(GB_COLL_ASM)
#define GB_COLL_REF 1
#endif

#if defined(GB_COLL_REF) || defined(GB_COLL_ASM)
/* nibble -> bit k at positions 2k, 2k+1 (spread the 4 bits into 8) */
static const uint8_t coll_nib[16] = {
    0x00, 0x03, 0x0C, 0x0F, 0x30, 0x33, 0x3C, 0x3F,
    0xC0, 0xC3, 0xCC, 0xCF, 0xF0, 0xF3, 0xFC, 0xFF
};
/* P1 rows of gb_spr_car_p1: 6 distinct non-zero patterns + the zero rows */
static const uint8_t coll_p1pat[7] = { 0x3C, 0x7E, 0x42, 0x81, 0xFF, 0x99, 0x00 };
static const uint8_t coll_p1cls[13] = { 0, 1, 2, 2, 3, 3, 4, 6, 5, 3, 1, 6, 6 };
/* 0/1 double-size missile multiplier table (size_mult) */
static const uint8_t coll_mult[4] = { 1, 2, 1, 4 };
#endif

#ifdef GB_COLL_REF
/* ---- host-checked C reference (the target build replaces gb_coll_latches with the asm below) ---- */
static const uint8_t coll_nib_ref[16] = {
    0x00, 0x03, 0x0C, 0x0F, 0x30, 0x33, 0x3C, 0x3F,
    0xC0, 0xC3, 0xCC, 0xCF, 0xF0, 0xF3, 0xFC, 0xFF
};

/* pair-OR of a 16-bit window: bit k = v[2k] | v[2k+1] */
static uint8_t coll_collapse(uint16_t v)
{
    uint16_t t = (uint16_t)((v | (v >> 1)) & 0x5555u);
    t = (uint16_t)((t | (t >> 1)) & 0x3333u);
    t = (uint16_t)((t | (t >> 2)) & 0x0F0Fu);
    t = (uint16_t)((t | (t >> 4)) & 0x00FFu);
    return (uint8_t)t;
}

void gb_coll_latches_ref(void)
{
    uint8_t carx = ZP(0x3F);
    uint8_t out0f = 0, out10 = 0;
    uint8_t bx[2], bsh[2], btop[2], bk2[2], bG[2], bsplit[2];
    uint16_t btm[2];
    uint8_t hz, night, wy;
    uint8_t dst = g_spr_rs_dst;
    uint8_t m_on = (uint8_t)(dst != 0 && ZP(0x2D) != 0 && ZP(0x2E) < 7 && ZP(0x21) < 9);
    uint8_t m_app = ZP(0x2E);
    uint8_t m_ty = ZP(0x21);
    const uint8_t *m_row0 = 0;
    uint8_t m_mult[2], m_carm[2][2], m_trm[2][2][2];
    uint8_t r, k, part, d, mi;

    wy = (uint8_t)(g_spr_wheel_y % 3u);
    night = (uint8_t)((ZP(0x32) == 0 && ZP(0x00) < 4) ? 1 : 0);
    hz = (ZP(0x32) == 0) ? 0xFF : gb_spr_hg_coll[ZP(0x32) & 7u];
    for (k = 0; k < 2; k++) {
        uint8_t x = ZP(0x43 + k);
        uint8_t G, k2;
        bx[k] = x; bsh[k] = 0; btop[k] = 0; bk2[k] = 0; bG[k] = 0; bsplit[k] = 0; btm[k] = 0;
        if (x == 0) continue;
        if (hz != 0xFF) G = (uint8_t)(hz & 7u);
        else G = (uint8_t)((((uint8_t)(ZP(0x4C + k) - 0x97u) >> 1) + (night ? 3u : 0u)) & 7u);
        k2 = (uint8_t)(G * 2u + k);
        bsh[k] = (uint8_t)((G != 0 && G != 3) ? 1 : 0);
        btop[k] = (uint8_t)(0xBEu - gb_T1400[(uint8_t)(ZP(0x09) + 1 + k)]);
        bk2[k] = k2;
        bG[k] = G;
        if ((uint8_t)(x - carx) <= 15u) bsplit[k] = 1;
        else if ((uint8_t)(x - carx) >= 241u) bsplit[k] = 2;
        else continue;
        {
            uint16_t w = (uint16_t)(8u << bsh[k]);
            if ((uint16_t)x + w > 256u) {
                uint16_t L = (uint16_t)(256u - x);
                btm[k] = (uint16_t)(0xFFFFu << (16u - L));
            } else {
                btm[k] = 0xFFFFu;
            }
        }
    }

    /* missile half masks: low half = part 0 (base..base+mult-1), high half = part 1 */
    for (mi = 0; mi < 2; mi++) {
        uint8_t sizem = 0;
        m_mult[mi] = 0;
        m_carm[mi][0] = 0; m_carm[mi][1] = 0;
        m_trm[mi][0][0] = 0; m_trm[mi][0][1] = 0; m_trm[mi][1][0] = 0; m_trm[mi][1][1] = 0;
        if (!m_on) continue;
        if (m_app < 2) sizem = (m_app == 0) ? g_9F58 : g_9F59;
        {
            uint8_t base, spacing = gb_spr_spacing[sizem & 3u];
            if (mi == 0) {
                base = ZP(0x2D);
                m_mult[mi] = coll_mult[(sizem >> 6) & 3u];
            } else {
                base = (uint8_t)(ZP(0x2D) + (uint8_t)(3u * spacing));
                m_mult[mi] = coll_mult[sizem & 3u];
            }
            for (part = 0; part < 2; part++) {
                for (d = 0; d < m_mult[mi]; d++) {
                    uint8_t c = (uint8_t)(base + (uint8_t)(part * m_mult[mi]) + d);
                    if (c >= carx && c <= (uint8_t)(carx + 15u)) {
                        uint8_t t = (uint8_t)(c - carx);
                        m_carm[mi][part] |= (uint8_t)(1u << (7u - (t >> 1)));
                    }
                    for (k = 0; k < 2; k++) {
                        uint8_t dx;
                        if (bx[k] == 0 || c < bx[k]) continue;
                        dx = (uint8_t)(c - bx[k]);
                        if (dx >= (uint8_t)(8u << bsh[k])) continue;
                        dx >>= bsh[k];
                        m_trm[mi][part][k] |= (uint8_t)(1u << (7u - dx));
                    }
                }
            }
        }
    }
    if (m_on) m_row0 = gb_spr_rs_rows[(uint8_t)(m_ty * 7u + m_app)];

    for (r = 0; r < 13; r++) {
        uint8_t line = (uint8_t)(170u + r);
        uint8_t p0b, p1b;
        uint16_t q2;
        uint8_t tr_ok[2], p2b[2], p3b[2];

        if (r == 2) p0b = g_spr_r172 ? 0xBD : 0x3C;
        else if (r >= 10) p0b = gb_spr_wheels[wy][r - 10];
        else p0b = gb_spr_car_p0[r];
        p1b = gb_spr_car_p1[r];
        if (p1b & p0b) out0f |= 0x01u;
        q2 = (uint16_t)(((uint16_t)coll_nib_ref[p1b >> 4] << 8) | coll_nib_ref[p1b & 15u]);

        for (k = 0; k < 2; k++) {
            tr_ok[k] = 0;
            if (bx[k] == 0 || line < btop[k]) continue;
            {
                uint8_t row = (uint8_t)(line - btop[k]);
                if (row >= gb_spr_coll_h[bk2[k]]) continue;
                tr_ok[k] = 1;
                p2b[k] = gb_spr_coll_p2[bk2[k]][row];
                if (bG[k] == 1 && k == 0 && row == 8 && g_spr_blink) p2b[k] = 0xC3;
                p3b[k] = gb_spr_coll_p3[bk2[k]][row];
            }
        }

        for (k = 0; k < 2; k++) {
            uint16_t a;
            uint8_t al, dd;
            if (!tr_ok[k] || !bsplit[k]) continue;
            dd = (uint8_t)(bx[k] - carx);
            if (bsplit[k] == 1) a = (uint16_t)(q2 << dd);
            else a = (uint16_t)(q2 >> (uint8_t)(256u - dd));
            a &= btm[k];
            al = bsh[k] ? coll_collapse(a) : (uint8_t)(a >> 8);
            if (p2b[k] & al) out0f |= 0x04u;
            if (p3b[k] & al) out0f |= 0x08u;
        }

        if (m_on) {
            uint8_t ri = (uint8_t)((uint8_t)(170u + r) - dst);
            if (ri <= 16u) {
                uint8_t b = m_row0[ri];
                if (b) {
                    for (mi = 0; mi < 2; mi++) {
                        uint8_t mb = (mi == 0) ? (uint8_t)((b >> 6) & 3u) : (uint8_t)(b & 3u);
                        uint8_t cm;
                        if (!mb) continue;
                        cm = (uint8_t)(((mb & 2u) ? m_carm[mi][0] : 0u) | ((mb & 1u) ? m_carm[mi][1] : 0u));
                        if (cm & p0b) out10 |= 0x01u;
                        if (cm & p1b) out10 |= 0x02u;
                        for (k = 0; k < 2; k++) {
                            uint8_t tm;
                            if (!tr_ok[k]) continue;
                            tm = (uint8_t)(((mb & 2u) ? m_trm[mi][0][k] : 0u) | ((mb & 1u) ? m_trm[mi][1][k] : 0u));
                            if (tm & p2b[k]) out10 |= 0x04u;
                            if (tm & p3b[k]) out10 |= 0x08u;
                        }
                    }
                }
            }
        }
    }
    if (ZP(0x3E) & 0x80u) out0f = 0;
    ZP(0x0F) = out0f;
    ZP(0x10) = out10;
}
#endif /* GB_COLL_REF */

#ifndef GB_COLL_ASM
void gb_coll_latches(void)
{
    gb_coll_latches_ref();
}
#endif

#ifdef GB_COLL_ASM
/* ---- fast table form of the P1-vs-traffic overlap (generated/validated by
 * build/gb_perf_logic/gen_coll_tab.py against tools/gb_host_sprites.py::ref_latches) ---- */
const uint8_t coll_a1tab[31][6] = {
    { 0x0F, 0x3F, 0x30, 0xC0, 0xFF, 0xC3 },
    { 0x1F, 0x7F, 0x60, 0x80, 0xFF, 0x87 },
    { 0x3F, 0xFF, 0xC0, 0x00, 0xFF, 0x0F },
    { 0x7F, 0xFF, 0x80, 0x00, 0xFF, 0x1E },
    { 0xFF, 0xFF, 0x00, 0x00, 0xFF, 0x3C },
    { 0xFE, 0xFF, 0x01, 0x00, 0xFF, 0x78 },
    { 0xFC, 0xFF, 0x03, 0x00, 0xFF, 0xF0 },
    { 0xF8, 0xFE, 0x06, 0x01, 0xFF, 0xE1 },
    { 0xF0, 0xFC, 0x0C, 0x03, 0xFF, 0xC3 },
    { 0xE0, 0xF8, 0x18, 0x06, 0xFE, 0x86 },
    { 0xC0, 0xF0, 0x30, 0x0C, 0xFC, 0x0C },
    { 0x80, 0xE0, 0x60, 0x18, 0xF8, 0x18 },
    { 0x00, 0xC0, 0xC0, 0x30, 0xF0, 0x30 },
    { 0x00, 0x80, 0x80, 0x60, 0xE0, 0x60 },
    { 0x00, 0x00, 0x00, 0xC0, 0xC0, 0xC0 },
    { 0x00, 0x00, 0x00, 0x80, 0x80, 0x80 },
    { 0x07, 0x1F, 0x18, 0x60, 0x7F, 0x61 },
    { 0x03, 0x0F, 0x0C, 0x30, 0x3F, 0x30 },
    { 0x01, 0x07, 0x06, 0x18, 0x1F, 0x18 },
    { 0x00, 0x03, 0x03, 0x0C, 0x0F, 0x0C },
    { 0x00, 0x01, 0x01, 0x06, 0x07, 0x06 },
    { 0x00, 0x00, 0x00, 0x03, 0x03, 0x03 },
    { 0x00, 0x00, 0x00, 0x01, 0x01, 0x01 },
    { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 },
    { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 },
    { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 },
    { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 },
    { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 },
    { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 },
    { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 },
    { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 },
};

const uint8_t coll_a2tab[31][6] = {
    { 0x3C, 0x7E, 0x42, 0x81, 0xFF, 0x99 },
    { 0x7C, 0xFE, 0xC6, 0x83, 0xFF, 0xBB },
    { 0x78, 0xFC, 0x84, 0x02, 0xFE, 0x32 },
    { 0xF8, 0xFC, 0x8C, 0x06, 0xFE, 0x76 },
    { 0xF0, 0xF8, 0x08, 0x04, 0xFC, 0x64 },
    { 0xF0, 0xF8, 0x18, 0x0C, 0xFC, 0xEC },
    { 0xE0, 0xF0, 0x10, 0x08, 0xF8, 0xC8 },
    { 0xE0, 0xF0, 0x30, 0x18, 0xF8, 0xD8 },
    { 0xC0, 0xE0, 0x20, 0x10, 0xF0, 0x90 },
    { 0xC0, 0xE0, 0x60, 0x30, 0xF0, 0xB0 },
    { 0x80, 0xC0, 0x40, 0x20, 0xE0, 0x20 },
    { 0x80, 0xC0, 0xC0, 0x60, 0xE0, 0x60 },
    { 0x00, 0x80, 0x80, 0x40, 0xC0, 0x40 },
    { 0x00, 0x80, 0x80, 0xC0, 0xC0, 0xC0 },
    { 0x00, 0x00, 0x00, 0x80, 0x80, 0x80 },
    { 0x00, 0x00, 0x00, 0x80, 0x80, 0x80 },
    { 0x3E, 0x7F, 0x63, 0xC1, 0xFF, 0xDD },
    { 0x1E, 0x3F, 0x21, 0x40, 0x7F, 0x4C },
    { 0x1F, 0x3F, 0x31, 0x60, 0x7F, 0x6E },
    { 0x0F, 0x1F, 0x10, 0x20, 0x3F, 0x26 },
    { 0x0F, 0x1F, 0x18, 0x30, 0x3F, 0x37 },
    { 0x07, 0x0F, 0x08, 0x10, 0x1F, 0x13 },
    { 0x07, 0x0F, 0x0C, 0x18, 0x1F, 0x1B },
    { 0x03, 0x07, 0x04, 0x08, 0x0F, 0x09 },
    { 0x03, 0x07, 0x06, 0x0C, 0x0F, 0x0D },
    { 0x01, 0x03, 0x02, 0x04, 0x07, 0x04 },
    { 0x01, 0x03, 0x03, 0x06, 0x07, 0x06 },
    { 0x00, 0x01, 0x01, 0x02, 0x03, 0x02 },
    { 0x00, 0x01, 0x01, 0x03, 0x03, 0x03 },
    { 0x00, 0x00, 0x00, 0x01, 0x01, 0x01 },
    { 0x00, 0x00, 0x00, 0x01, 0x01, 0x01 },
};

static const uint8_t coll_cls[13] = { 0, 1, 2, 2, 3, 3, 4, 6, 5, 3, 1, 6, 6 };
static const uint8_t coll_col4[16] = { 0, 1, 1, 1, 2, 3, 3, 3, 2, 3, 3, 3, 2, 3, 3, 3 };
static const uint8_t coll_nib_asm[16] = {
    0x00, 0x03, 0x0C, 0x0F, 0x30, 0x33, 0x3C, 0x3F,
    0xC0, 0xC3, 0xCC, 0xCF, 0xF0, 0xF3, 0xFC, 0xFF
};
static const uint8_t coll_mult_asm[4] = { 1, 2, 1, 4 };
static const uint8_t coll_rmask[9] = { 0xFF, 0x7F, 0x3F, 0x1F, 0x0F, 0x07, 0x03, 0x01, 0x00 };
static const uint8_t coll_bits[16] = { 0x80, 0x80, 0x40, 0x40, 0x20, 0x20, 0x10, 0x10, 0x08, 0x08, 0x04, 0x04, 0x02, 0x02, 0x01, 0x01 };

/* scratch for the sm83 asm (WRAM) */
uint8_t coll_pr[26];
uint8_t coll_al[13];
uint8_t coll_binfo[16];
uint8_t coll_mcar[4];
uint8_t coll_mtrm[8];
uint8_t coll_out0f, coll_out10;
uint8_t coll_k, coll_night, coll_G;
uint8_t coll_bx, coll_bsh, coll_bk2, coll_btop, coll_br0, coll_br1;
uint8_t coll_bd, coll_bcase6, coll_bfast, coll_bbtmlo, coll_bbtmhi;
uint8_t coll_abtab_lo, coll_abtab_hi;
uint8_t coll_msizem, coll_mbase0, coll_mbase1, coll_mmult0, coll_mmult1;
uint8_t coll_mbase, coll_mmult, coll_mrow_lo, coll_mrow_hi;
uint8_t coll_mi, coll_part, coll_dd, coll_ci, coll_r, coll_b, coll_mb, coll_cm;
uint8_t coll_tmp, coll_tmp2, coll_rr, coll_acc;
uint8_t coll_mr0[2], coll_mr1[2], coll_mtop[2], coll_mp2b[4], coll_mp3b[4], coll_mrp2[2], coll_mrp3[2], coll_mcnt;
uint8_t coll_tlo, coll_thi, coll_tbase, coll_tsh, coll_tstart, coll_tmult, coll_tc0, coll_tc1, coll_mcaron, coll_bact[2];
uint8_t coll_mcarmon[2], coll_mtmon[4], coll_blinkr;

void gb_coll_latches(void)
{
    __asm
    ; ===================== 1. P1/P0 row pairs =====================
    ; coll_pr[2*r] = p0 row, coll_pr[2*r+1] = p1 row (unrolled copies)
    ld hl, #_gb_spr_car_p0
    ld de, #_coll_pr
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld hl, #_gb_spr_car_p1
    ld de, #(_coll_pr + 1)
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ld a, (hl+)
    ld (de), a
    inc de
    inc de
    ; row 2 = r172 ? $BD : $3C
    ld a, (_g_spr_r172)
    or a, a
    ld a, #0x3C
    jr z, 21403$
    ld a, #0xBD
21403$:
    ld (_coll_pr + 4), a
    ; wheels[wheel_y % 3] -> p0 rows 10..12 (coll_pr + 20, 22, 24)
    ld a, (_g_spr_wheel_y)
21404$:
    cp a, #3
    jr c, 21405$
    sub a, #3
    jr 21404$
21405$:
    ld l, a
    add a, l
    add a, l
    ld e, a
    ld d, #0
    ld hl, #_gb_spr_wheels
    add hl, de
    ld a, (hl+)
    ld (_coll_pr + 20), a
    ld a, (hl+)
    ld (_coll_pr + 22), a
    ld a, (hl+)
    ld (_coll_pr + 24), a
    ; ===================== 2. outputs + P1 & P0 bit0 =====================
    xor a
    ld (_coll_out0f), a
    ld (_coll_out10), a
    ld hl, #_coll_pr
    ld c, #0
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, (hl+)
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    ld a, c
    or a, a
    jr z, 21407$
    ld a, (_coll_out0f)
    or a, #0x01
    ld (_coll_out0f), a
21407$:

    ; night = (ZP(32)==0 && ZP(00)<4) ? 3 : 0
    ld a, (_g_zp + 0x32)
    or a, a
    jr nz, 21008$
    ld a, (_g_zp + 0x00)
    cp a, #4
    jr nc, 21008$
    ld a, #3
    jr 21009$
21008$:
    xor a
21009$:
    ld (_coll_night), a
    ; ===================== 3. bands: P1 vs traffic =====================
    xor a
    call coll_band_proc
    ld a, #1
    call coll_band_proc
    ; ===================== 4. missiles =====================
    ld a, (_g_spr_rs_dst)
    or a, a
    jr z, 21010$
    ld a, (_g_zp + 0x2D)
    or a, a
    jr z, 21010$
    ld a, (_g_zp + 0x2E)
    cp a, #7
    jr nc, 21010$
    ld a, (_g_zp + 0x21)
    cp a, #9
    jr nc, 21010$
    call coll_missile_proc
21010$:
    ; ===================== 5. $3E bit 7 clears $0F =====================
    ld a, (_g_zp + 0x3E)
    and a, #0x80
    jr z, 21011$
    xor a
    ld (_coll_out0f), a
21011$:
    ld a, (_coll_out0f)
    ld (_g_zp + 0x0F), a
    ld a, (_coll_out10)
    ld (_g_zp + 0x10), a
    ret

    ; ===================== band descriptor setup (A = k) =====================
coll_band_setup:
    ld (_coll_k), a
    ; bx = ZP(0x43 + k)
    ld hl, #(_g_zp + 0x43)
    ld e, a
    ld d, #0
    add hl, de
    ld a, (hl)
    ld (_coll_bx), a
    ; defaults
    xor a
    ld (_coll_bsh), a
    ld (_coll_bk2), a
    ld (_coll_btop), a
    ld (_coll_br0), a
    ld (_coll_br1), a
    ld (_coll_bd), a
    ld (_coll_bfast), a
    ld (_coll_bbtmlo), a
    ld (_coll_bbtmhi), a
    ld a, #0xFF
    ld (_coll_bcase6), a
    xor a
    ld (_coll_G), a
    ld a, (_coll_bx)
    or a, a
    jp z, 21190$                      ; inactive: write binfo and return
    ; ---- G ----
    ld a, (_g_zp + 0x32)
    or a, a
    jr z, 21101$
    and a, #0x07
    ld e, a
    ld d, #0
    ld hl, #_gb_spr_hg_coll
    add hl, de
    ld a, (hl)
    cp a, #0xFF
    jr z, 21101$
    and a, #0x07
    ld (_coll_G), a
    jr 21102$
21101$:
    ld hl, #(_g_zp + 0x4C)
    ld a, (_coll_k)
    ld e, a
    ld d, #0
    add hl, de
    ld a, (hl)
    sub a, #0x97
    srl a
    ld e, a
    ld a, (_coll_night)
    add a, e
    and a, #0x07
    ld (_coll_G), a
21102$:
    ; k2 = 2G + k
    ld a, (_coll_G)
    add a, a
    ld e, a
    ld a, (_coll_k)
    add a, e
    ld (_coll_bk2), a
    ; sh = (G != 0 && G != 3)
    ld a, (_coll_G)
    or a, a
    jr z, 21103$
    cp a, #3
    jr z, 21103$
    ld a, #1
    jr 21104$
21103$:
    xor a
21104$:
    ld (_coll_bsh), a
    ; top = $BE - T1400[ZP(09)+1+k]
    ld a, (_g_zp + 0x09)
    add a, #1
    ld e, a
    ld a, (_coll_k)
    add a, e
    ld e, a
    ld d, #0
    ld hl, #_gb_T1400
    add hl, de
    ld a, (hl)
    ld e, a
    ld a, #0xBE
    sub a, e
    ld (_coll_btop), a
    ; r0 = (top > 170) ? min(13, top-170) : 0
    cp a, #171
    jr c, 21110$
    sub a, #170
    cp a, #13
    jr c, 21111$
    ld a, #13
21111$:
    jr 21112$
21110$:
    xor a
21112$:
    ld (_coll_br0), a
    ; r1 = (top + coll_h[k2] > 170) ? min(13, top+h-170) : 0
    ld a, (_coll_bk2)
    ld e, a
    ld d, #0
    ld hl, #_gb_spr_coll_h
    add hl, de
    ld e, (hl)
    ld a, (_coll_btop)
    add a, e
    cp a, #171
    jr c, 21113$
    sub a, #170
    cp a, #13
    jr c, 21114$
    ld a, #13
21114$:
    jr 21115$
21113$:
    xor a
21115$:
    ld (_coll_br1), a
    ; d = bx - carx
    ld a, (_coll_bx)
    ld hl, #(_g_zp + 0x3F)
    sub a, (hl)
    ld (_coll_bd), a
    cp a, #16
    jr c, 21120$
    cp a, #241
    jp c, 21190$                      ; 16..240: no x overlap
    ld hl, #_coll_bd
    ld a, #15
    sub a, (hl)                       ; case = 15 + (256 - d)
21120$:
    ; case in A -> case6 = case*6 (max 30*6 = 180)
    ld b, a
    add a, a
    add a, b
    add a, a
    ld (_coll_bcase6), a
    ; fast = (x + w <= 256)
    ld a, (_coll_bsh)
    or a, a
    jr nz, 21122$
    ld a, (_coll_bx)
    cp a, #249
    jr c, 21123$
    jr 21124$
21122$:
    ld a, (_coll_bx)
    cp a, #241
    jr c, 21123$
21124$:
    xor a
    ld (_coll_bfast), a
    ; btm = 0xFFFF << (x - 240)
    ld a, (_coll_bx)
    sub a, #240
    ld b, a
    ld hl, #0xFFFF
21125$:
    sla l
    rl h
    dec b
    jr nz, 21125$
    ld a, l
    ld (_coll_bbtmlo), a
    ld a, h
    ld (_coll_bbtmhi), a
    jr 21126$
21123$:
    ld a, #1
    ld (_coll_bfast), a
21126$:
    ; abtab = (sh ? a2tab : a1tab) + case6
    ld hl, #_coll_a1tab
    ld a, (_coll_bsh)
    or a, a
    jr z, 21127$
    ld hl, #_coll_a2tab
21127$:
    ld a, (_coll_bcase6)
    ld e, a
    ld d, #0
    add hl, de
    ld a, l
    ld (_coll_abtab_lo), a
    ld a, h
    ld (_coll_abtab_hi), a
21190$:
    ; blinkflag = k==0 && bx!=0 && G==1 && g_spr_blink
    xor a
    ld (_coll_tmp), a
    ld a, (_coll_k)
    or a, a
    jr nz, 21191$
    ld a, (_coll_bx)
    or a, a
    jr z, 21191$
    ld a, (_coll_G)
    cp a, #1
    jr nz, 21191$
    ld a, (_g_spr_blink)
    or a, a
    jr z, 21191$
    ld a, #1
    ld (_coll_tmp), a
21191$:
    ; binfo[k] = {r0, r1, k2, top, sh, blink, bx, 0}
    ld a, (_coll_k)
    add a, a
    add a, a
    add a, a
    ld e, a
    ld d, #0
    ld hl, #_coll_binfo
    add hl, de
    ld a, (_coll_br0)
    ld (hl+), a
    ld a, (_coll_br1)
    ld (hl+), a
    ld a, (_coll_bk2)
    ld (hl+), a
    ld a, (_coll_btop)
    ld (hl+), a
    ld a, (_coll_bsh)
    ld (hl+), a
    ld a, (_coll_tmp)
    ld (hl+), a
    ld a, (_coll_bx)
    ld (hl+), a
    xor a
    ld (hl), a
    ret

    ; ===================== band row processing (A = k) =====================
coll_band_proc:
    call coll_band_setup
    ld a, (_coll_bx)
    or a, a
    jp z, 21090$
    ld a, (_coll_bcase6)
    cp a, #0xFF
    jp z, 21090$
    ld a, (_coll_br0)
    ld e, a
    ld a, (_coll_br1)
    cp a, e
    jp c, 21090$
    jp z, 21090$
    ; ---- al[0..12] ----
    ld a, (_coll_bfast)
    or a, a
    jp z, 21050$
    ; fast: unrolled lookups, classes 0,1,2,2,3,3,4,6,5,3,1,6,6
    ld a, (_coll_abtab_lo)
    add a, #0x00
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 0), a
    ld a, (_coll_abtab_lo)
    add a, #0x01
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 1), a
    ld a, (_coll_abtab_lo)
    add a, #0x02
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 2), a
    ld a, (_coll_abtab_lo)
    add a, #0x02
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 3), a
    ld a, (_coll_abtab_lo)
    add a, #0x03
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 4), a
    ld a, (_coll_abtab_lo)
    add a, #0x03
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 5), a
    ld a, (_coll_abtab_lo)
    add a, #0x04
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 6), a
    xor a
    ld (_coll_al + 7), a
    ld a, (_coll_abtab_lo)
    add a, #0x05
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 8), a
    ld a, (_coll_abtab_lo)
    add a, #0x03
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 9), a
    ld a, (_coll_abtab_lo)
    add a, #0x01
    ld l, a
    ld a, (_coll_abtab_hi)
    adc a, #0x00
    ld h, a
    ld a, (hl)
    ld (_coll_al + 10), a
    xor a
    ld (_coll_al + 11), a
    ld (_coll_al + 12), a
    jp 21070$
21050$:
    ; ---- generic (clipped x) al path ----
    xor a
    ld (_coll_rr), a
21051$:
    ld a, (_coll_rr)
    ld e, a
    ld d, #0
    ld hl, #_coll_cls
    add hl, de
    ld a, (hl)
    cp a, #6
    jp z, 21059$
    ; p1b = coll_pr[2*rr + 1]
    ld a, (_coll_rr)
    add a, a
    inc a
    ld e, a
    ld d, #0
    ld hl, #_coll_pr
    add hl, de
    ld a, (hl)
    ld (_coll_tmp2), a
    ; q2 low
    and a, #0x0F
    ld e, a
    ld d, #0
    ld hl, #_coll_nib_asm
    add hl, de
    ld a, (hl)
    ld (_coll_tmp), a
    ; q2 high
    ld a, (_coll_tmp2)
    swap a
    and a, #0x0F
    ld e, a
    ld d, #0
    ld hl, #_coll_nib_asm
    add hl, de
    ld a, (hl)
    ld (_coll_tmp2), a
    ; shift by d
    ld a, (_coll_bd)
    cp a, #16
    jr nc, 21052$
    ld b, a
    or a, a
    jr z, 21055$
21053$:
    ld a, (_coll_tmp)
    sla a
    ld (_coll_tmp), a
    ld a, (_coll_tmp2)
    adc a, a
    ld (_coll_tmp2), a
    dec b
    jr nz, 21053$
    jr 21055$
21052$:
    ld b, a
    xor a
    sub a, b
    ld b, a
21054$:
    ld a, (_coll_tmp2)
    srl a
    ld (_coll_tmp2), a
    ld a, (_coll_tmp)
    rra
    ld (_coll_tmp), a
    dec b
    jr nz, 21054$
21055$:
    ; & btm
    ld hl, #_coll_bbtmlo
    ld a, (_coll_tmp)
    and a, (hl)
    ld (_coll_tmp), a
    ld hl, #_coll_bbtmhi
    ld a, (_coll_tmp2)
    and a, (hl)
    ld (_coll_tmp2), a
    ; al
    ld a, (_coll_bsh)
    or a, a
    jr z, 21056$
    ; collapse16 via col4
    ld a, (_coll_tmp)
    and a, #0x0F
    ld e, a
    ld d, #0
    ld hl, #_coll_col4
    add hl, de
    ld a, (hl)
    ld (_coll_acc), a
    ld a, (_coll_tmp)
    swap a
    and a, #0x0F
    ld e, a
    ld d, #0
    ld hl, #_coll_col4
    add hl, de
    ld a, (hl)
    add a, a
    add a, a
    ld hl, #_coll_acc
    or a, (hl)
    ld (hl), a
    ld a, (_coll_tmp2)
    and a, #0x0F
    ld e, a
    ld d, #0
    ld hl, #_coll_col4
    add hl, de
    ld a, (hl)
    add a, a
    add a, a
    add a, a
    add a, a
    ld hl, #_coll_acc
    or a, (hl)
    ld (hl), a
    ld a, (_coll_tmp2)
    swap a
    and a, #0x0F
    ld e, a
    ld d, #0
    ld hl, #_coll_col4
    add hl, de
    ld a, (hl)
    add a, a
    add a, a
    add a, a
    add a, a
    add a, a
    add a, a
    ld hl, #_coll_acc
    or a, (hl)
    jr 21057$
21056$:
    ld a, (_coll_tmp2)
21057$:
    ld b, a
    ld a, (_coll_rr)
    ld e, a
    ld d, #0
    ld hl, #_coll_al
    add hl, de
    ld (hl), b
    jr 21060$
21059$:
    ld a, (_coll_rr)
    ld e, a
    ld d, #0
    ld hl, #_coll_al
    add hl, de
    xor a
    ld (hl), a
21060$:
    ld a, (_coll_rr)
    inc a
    ld (_coll_rr), a
    cp a, #13
    jp nz, 21051$
21070$:
    ; ---- P2 row test ----
    ld a, (_coll_br1)
    ld b, a
    ld a, (_coll_br0)
    ld c, a
    ld a, b
    sub a, c
    ld b, a
    ld a, (_coll_br0)
    add a, #170
    ld e, a
    ld hl, #_coll_btop
    ld a, e
    sub a, (hl)
    ld e, a
    ld a, (_coll_bk2)
    ld l, a
    add a, a
    ld h, a
    add a, a
    add a, a
    add a, h
    add a, l
    add a, e
    ld e, a
    ld d, #0
    ld hl, #_gb_spr_coll_p2
    add hl, de
    ld d, h
    ld e, l
    ld a, (_coll_br0)
    ld hl, #_coll_al
    add a, l
    ld l, a
    jr nc, 21071$
    inc h
21071$:
    ld c, #0
21072$:
    ld a, (de)
    inc de
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    dec b
    jr nz, 21072$
    ; blink override p2 row 8 = $C3
    ld a, (_coll_k)
    or a, a
    jr nz, 21073$
    ld a, (_coll_G)
    cp a, #1
    jr nz, 21073$
    ld a, (_g_spr_blink)
    or a, a
    jr z, 21073$
    ld a, (_coll_btop)
    sub a, #162
    cp a, #13
    jr nc, 21073$
    ld e, a
    ld d, #0
    ld hl, #_coll_al
    add hl, de
    ld a, (hl)
    and a, #0xC3
    or a, c
    ld c, a
21073$:
    ld a, c
    or a, a
    jr z, 21074$
    ld a, (_coll_out0f)
    or a, #0x04
    ld (_coll_out0f), a
21074$:
    ; ---- P3 row test ----
    ld a, (_coll_br1)
    ld b, a
    ld a, (_coll_br0)
    ld c, a
    ld a, b
    sub a, c
    ld b, a
    ld a, (_coll_br0)
    add a, #170
    ld e, a
    ld hl, #_coll_btop
    ld a, e
    sub a, (hl)
    ld e, a
    ld a, (_coll_bk2)
    ld l, a
    add a, a
    ld h, a
    add a, a
    add a, a
    add a, h
    add a, l
    add a, e
    ld e, a
    ld d, #0
    ld hl, #_gb_spr_coll_p3
    add hl, de
    ld d, h
    ld e, l
    ld a, (_coll_br0)
    ld hl, #_coll_al
    add a, l
    ld l, a
    jr nc, 21075$
    inc h
21075$:
    ld c, #0
21076$:
    ld a, (de)
    inc de
    and a, (hl)
    inc hl
    or a, c
    ld c, a
    dec b
    jr nz, 21076$
    ld a, c
    or a, a
    jr z, 21090$
    ld a, (_coll_out0f)
    or a, #0x08
    ld (_coll_out0f), a
21090$:
    ret

    ; ===================== missile latches =====================
coll_missile_proc:
    xor a
    ld (_coll_mcar + 0), a
    ld (_coll_mcar + 1), a
    ld (_coll_mcar + 2), a
    ld (_coll_mcar + 3), a
    ld (_coll_mtrm + 0), a
    ld (_coll_mtrm + 1), a
    ld (_coll_mtrm + 2), a
    ld (_coll_mtrm + 3), a
    ld (_coll_mtrm + 4), a
    ld (_coll_mtrm + 5), a
    ld (_coll_mtrm + 6), a
    ld (_coll_mtrm + 7), a
    ld (_coll_mcaron), a
    ; sizem = app<2 ? (app==0 ? g_9F58 : g_9F59) : 0
    ld a, (_g_zp + 0x2E)
    cp a, #2
    jr nc, 21800$
    or a, a
    jr nz, 21801$
    ld a, (_g_9F58)
    jr 21802$
21801$:
    ld a, (_g_9F59)
    jr 21802$
21800$:
    xor a
21802$:
    ld (_coll_msizem), a
    ld a, (_g_zp + 0x2D)
    ld (_coll_mbase0), a
    ; mult0 = coll_mult[(sizem>>6)&3]
    ld a, (_coll_msizem)
    rlca
    rlca
    and a, #0x03
    ld e, a
    ld d, #0
    ld hl, #_coll_mult_asm
    add hl, de
    ld a, (hl)
    ld (_coll_mmult0), a
    ; mult1 = coll_mult[sizem & 3]
    ld a, (_coll_msizem)
    and a, #0x03
    ld e, a
    ld d, #0
    ld hl, #_coll_mult_asm
    add hl, de
    ld a, (hl)
    ld (_coll_mmult1), a
    ; spacing -> base1 = base0 + 3*spacing
    ld a, (_coll_msizem)
    and a, #0x03
    ld e, a
    ld d, #0
    ld hl, #_gb_spr_spacing
    add hl, de
    ld a, (hl)
    ld e, a
    add a, e
    add a, e
    ld e, a
    ld a, (_coll_mbase0)
    add a, e
    ld (_coll_mbase1), a
    ; mrow = gb_spr_rs_rows + (ZP(21)*7 + ZP(2E))*17
    ld a, (_g_zp + 0x21)
    ld e, a
    add a, a
    add a, a
    add a, a
    sub a, e
    ld e, a
    ld a, (_g_zp + 0x2E)
    add a, e
    ld l, a
    ld h, #0
    add hl, hl
    add hl, hl
    add hl, hl
    add hl, hl
    ld e, a
    ld d, #0
    add hl, de
    ld de, #_gb_spr_rs_rows
    add hl, de
    ld a, l
    ld (_coll_mrow_lo), a
    ld a, h
    ld (_coll_mrow_hi), a
    ; ================= interval mask precompute =================
    xor a
    ld (_coll_mi), a
21810$:
    ld a, (_coll_mi)
    or a, a
    jr nz, 21811$
    ld a, (_coll_mbase0)
    ld (_coll_mbase), a
    ld a, (_coll_mmult0)
    ld (_coll_mmult), a
    jr 21812$
21811$:
    ld a, (_coll_mbase1)
    ld (_coll_mbase), a
    ld a, (_coll_mmult1)
    ld (_coll_mmult), a
21812$:
    xor a
    ld (_coll_part), a
21813$:
    ; start = base + (part ? mult : 0)
    xor a
    ld e, a
    ld a, (_coll_part)
    or a, a
    jr z, 21814$
    ld a, (_coll_mmult)
    ld e, a
21814$:
    ld a, (_coll_mbase)
    add a, e
    ld (_coll_tstart), a
    ld a, (_coll_mmult)
    ld (_coll_tmult), a
    ; ================= fast single-clock path (mult == 1) =================
    ld a, (_coll_tmult)
    cp a, #1
    jr z, 22120$
    jp 22127$
22120$:
    ; ---- car ----
    ld a, (_g_zp + 0x3F)
    cp a, #241
    jr nc, 22121$
    ld hl, #(_g_zp + 0x3F)
    ld a, (_coll_tstart)
    sub a, (hl)
    cp a, #16
    jr nc, 22121$
    ld e, a
    ld d, #0
    ld hl, #_coll_bits
    add hl, de
    ld a, (hl)
    ld e, a
    ld a, (_coll_mi)
    add a, a
    ld c, a
    ld a, (_coll_part)
    add a, c
    ld c, a
    ld hl, #_coll_mcar
    ld a, c
    add a, l
    ld l, a
    jr nc, 22122$
    inc h
22122$:
    ld a, (hl)
    or a, e
    ld (hl), a
22121$:
    ; ---- band 0 ----
    ld hl, #(_coll_binfo + 6)
    ld a, (hl)
    or a, a
    jr z, 22123$
    ld a, (_coll_tstart)
    sub a, (hl)
    jr c, 22123$
    ld e, a
    ld hl, #(_coll_binfo + 4)
    bit 0, (hl)
    jr z, 22124$
    ld a, e
    cp a, #16
    jr nc, 22123$
    jr 22125$
22124$:
    ld a, e
    cp a, #8
    jr nc, 22123$
    add a, a
    ld e, a
22125$:
    ld d, #0
    ld hl, #_coll_bits
    add hl, de
    ld a, (hl)
    ld e, a
    ld a, (_coll_mi)
    add a, a
    add a, a
    ld c, a
    ld a, (_coll_part)
    add a, a
    add a, c
    ld c, a
    ld hl, #_coll_mtrm
    ld a, c
    add a, l
    ld l, a
    jr nc, 22126$
    inc h
22126$:
    ld a, (hl)
    or a, e
    ld (hl), a
22123$:
    ; ---- band 1 ----
    ld hl, #(_coll_binfo + 14)
    ld a, (hl)
    or a, a
    jr z, 22128$
    ld a, (_coll_tstart)
    sub a, (hl)
    jr c, 22128$
    ld e, a
    ld hl, #(_coll_binfo + 12)
    bit 0, (hl)
    jr z, 22129$
    ld a, e
    cp a, #16
    jr nc, 22128$
    jr 22130$
22129$:
    ld a, e
    cp a, #8
    jr nc, 22128$
    add a, a
    ld e, a
22130$:
    ld d, #0
    ld hl, #_coll_bits
    add hl, de
    ld a, (hl)
    ld e, a
    ld a, (_coll_mi)
    add a, a
    add a, a
    ld c, a
    ld a, (_coll_part)
    add a, a
    add a, c
    inc a
    ld c, a
    ld hl, #_coll_mtrm
    ld a, c
    add a, l
    ld l, a
    jr nc, 22131$
    inc h
22131$:
    ld a, (hl)
    or a, e
    ld (hl), a
22128$:
    jp 21819$
22127$:

    ; ---- car mask ----
    ld a, (_g_zp + 0x3F)
    cp a, #241
    jr nc, 21820$
    ld (_coll_tbase), a
    ld (_coll_tlo), a
    add a, #15
    ld (_coll_thi), a
    ld a, #1
    ld (_coll_tsh), a
    call coll_rangemask
    ld e, a
    ld a, (_coll_mi)
    add a, a
    ld c, a
    ld a, (_coll_part)
    add a, c
    ld c, a
    ld hl, #_coll_mcar
    ld a, c
    add a, l
    ld l, a
    jr nc, 21821$
    inc h
21821$:
    ld a, (hl)
    or a, e
    ld (hl), a
21820$:
    ; ---- band 0 mask ----
    ld a, (_coll_binfo + 6)
    or a, a
    jr z, 21830$
    ld (_coll_tbase), a
    ld (_coll_tlo), a
    ld a, (_coll_binfo + 4)
    or a, a
    jr nz, 21831$
    ld a, (_coll_tbase)
    add a, #7
    jr 21832$
21831$:
    ld a, (_coll_tbase)
    add a, #15
21832$:
    jr nc, 21833$
    ld a, #255
21833$:
    ld (_coll_thi), a
    ld a, (_coll_binfo + 4)
    ld (_coll_tsh), a
    call coll_rangemask
    ld e, a
    ld a, (_coll_mi)
    add a, a
    add a, a
    ld c, a
    ld a, (_coll_part)
    add a, a
    add a, c
    ld c, a
    ld hl, #_coll_mtrm
    ld a, c
    add a, l
    ld l, a
    jr nc, 21834$
    inc h
21834$:
    ld a, (hl)
    or a, e
    ld (hl), a
21830$:
    ; ---- band 1 mask ----
    ld a, (_coll_binfo + 14)
    or a, a
    jr z, 21840$
    ld (_coll_tbase), a
    ld (_coll_tlo), a
    ld a, (_coll_binfo + 12)
    or a, a
    jr nz, 21841$
    ld a, (_coll_tbase)
    add a, #7
    jr 21842$
21841$:
    ld a, (_coll_tbase)
    add a, #15
21842$:
    jr nc, 21843$
    ld a, #255
21843$:
    ld (_coll_thi), a
    ld a, (_coll_binfo + 12)
    ld (_coll_tsh), a
    call coll_rangemask
    ld e, a
    ld a, (_coll_mi)
    add a, a
    add a, a
    ld c, a
    ld a, (_coll_part)
    add a, a
    add a, c
    inc a
    ld c, a
    ld hl, #_coll_mtrm
    ld a, c
    add a, l
    ld l, a
    jr nc, 21844$
    inc h
21844$:
    ld a, (hl)
    or a, e
    ld (hl), a
21840$:
21819$:
    ; part++, mi++
    ld a, (_coll_part)
    inc a
    ld (_coll_part), a
    cp a, #2
    jp nz, 21813$
    ld a, (_coll_mi)
    inc a
    ld (_coll_mi), a
    cp a, #2
    jp nz, 21810$
    ; mcaron = OR(mcar[0..3])
    ld a, (_coll_mcar + 0)
    ld hl, #(_coll_mcar + 1)
    or a, (hl)
    ld hl, #(_coll_mcar + 2)
    or a, (hl)
    ld hl, #(_coll_mcar + 3)
    or a, (hl)
    ld (_coll_mcaron), a
    ; per-mi mask zero flags: car (2), tm (4: mi0k0, mi0k1, mi1k0, mi1k1)
    ld a, (_coll_mcar + 0)
    ld hl, #(_coll_mcar + 1)
    or a, (hl)
    ld (_coll_mcarmon + 0), a
    ld a, (_coll_mcar + 2)
    ld hl, #(_coll_mcar + 3)
    or a, (hl)
    ld (_coll_mcarmon + 1), a
    ld a, (_coll_mtrm + 0)
    ld hl, #(_coll_mtrm + 2)
    or a, (hl)
    ld (_coll_mtmon + 0), a
    ld a, (_coll_mtrm + 1)
    ld hl, #(_coll_mtrm + 3)
    or a, (hl)
    ld (_coll_mtmon + 1), a
    ld a, (_coll_mtrm + 4)
    ld hl, #(_coll_mtrm + 6)
    or a, (hl)
    ld (_coll_mtmon + 2), a
    ld a, (_coll_mtrm + 5)
    ld hl, #(_coll_mtrm + 7)
    or a, (hl)
    ld (_coll_mtmon + 3), a
    ; ---- per-band row-loop descriptors ----
    ld a, (_coll_binfo + 2)
    ld l, a
    add a, a
    ld h, a
    add a, a
    add a, a
    add a, h
    add a, l
    ld e, a
    ld d, #0
    ld hl, #_gb_spr_coll_p2
    add hl, de
    ld a, l
    ld (_coll_mp2b + 0), a
    ld a, h
    ld (_coll_mp2b + 1), a
    ld hl, #_gb_spr_coll_p3
    add hl, de
    ld a, l
    ld (_coll_mp3b + 0), a
    ld a, h
    ld (_coll_mp3b + 1), a
    ld a, (_coll_binfo + 0)
    ld (_coll_mr0 + 0), a
    ld a, (_coll_binfo + 1)
    ld (_coll_mr1 + 0), a
    ld a, (_coll_binfo + 3)
    ld (_coll_mtop + 0), a
    ld a, (_coll_binfo + 10)
    ld l, a
    add a, a
    ld h, a
    add a, a
    add a, a
    add a, h
    add a, l
    ld e, a
    ld d, #0
    ld hl, #_gb_spr_coll_p2
    add hl, de
    ld a, l
    ld (_coll_mp2b + 2), a
    ld a, h
    ld (_coll_mp2b + 3), a
    ld hl, #_gb_spr_coll_p3
    add hl, de
    ld a, l
    ld (_coll_mp3b + 2), a
    ld a, h
    ld (_coll_mp3b + 3), a
    ld a, (_coll_binfo + 8)
    ld (_coll_mr0 + 1), a
    ld a, (_coll_binfo + 9)
    ld (_coll_mr1 + 1), a
    ld a, (_coll_binfo + 11)
    ld (_coll_mtop + 1), a
    ; ---- row range: r_start = max(0, dst-170); r_end = min(13, dst-153) ----
    ld a, (_g_spr_rs_dst)
    cp a, #171
    jr c, 21850$
    sub a, #170
    jr 21851$
21850$:
    xor a
21851$:
    ld (_coll_r), a
    ld a, (_g_spr_rs_dst)
    cp a, #154
    jr c, 21852$
    sub a, #153
    cp a, #13
    jr c, 21853$
    ld a, #13
    jr 21853$
21852$:
    xor a
21853$:
    ld b, a
    ld a, (_coll_r)
    cp a, b
    jp nc, 21890$
    sub a, b
    cpl
    inc a
    ld (_coll_mcnt), a
    ; DE = &coll_pr + 2*r_start ; HL = mrow + ri_start
    ld a, (_coll_r)
    add a, a
    ld e, a
    ld d, #0
    ld hl, #_coll_pr
    add hl, de
    ld d, h
    ld e, l
    ld a, (_g_spr_rs_dst)
    ld c, a
    ld a, (_coll_r)
    add a, #170
    sub a, c
    ld c, a
    ld a, (_coll_mrow_lo)
    add a, c
    ld l, a
    ld a, (_coll_mrow_hi)
    adc a, #0
    ld h, a
    ; adjusted band row bases: mp2b/mp3b += 170 - top (16-bit); blink_r = top0 - 162
    ld a, (_coll_mtop + 0)
    ld e, a
    ld a, #170
    sub a, e
    ld c, a
    ld d, #0
    jr nc, 21845$
    ld d, #255
21845$:
    ld a, (_coll_mp2b + 0)
    add a, c
    ld l, a
    ld a, (_coll_mp2b + 1)
    adc a, d
    ld h, a
    ld a, l
    ld (_coll_mp2b + 0), a
    ld a, h
    ld (_coll_mp2b + 1), a
    ld a, (_coll_mp3b + 0)
    add a, c
    ld l, a
    ld a, (_coll_mp3b + 1)
    adc a, d
    ld h, a
    ld a, l
    ld (_coll_mp3b + 0), a
    ld a, h
    ld (_coll_mp3b + 1), a
    ld a, (_coll_mtop + 1)
    ld e, a
    ld a, #170
    sub a, e
    ld c, a
    ld d, #0
    jr nc, 21846$
    ld d, #255
21846$:
    ld a, (_coll_mp2b + 2)
    add a, c
    ld l, a
    ld a, (_coll_mp2b + 3)
    adc a, d
    ld h, a
    ld a, l
    ld (_coll_mp2b + 2), a
    ld a, h
    ld (_coll_mp2b + 3), a
    ld a, (_coll_mp3b + 2)
    add a, c
    ld l, a
    ld a, (_coll_mp3b + 3)
    adc a, d
    ld h, a
    ld a, l
    ld (_coll_mp3b + 2), a
    ld a, h
    ld (_coll_mp3b + 3), a
    ld a, (_coll_mtop + 0)
    sub a, #162
    ld (_coll_blinkr), a
    ; recompute row pointers (adjusted-pointer math clobbered DE/HL)
    ld a, (_coll_r)
    add a, a
    ld e, a
    ld d, #0
    ld hl, #_coll_pr
    add hl, de
    ld d, h
    ld e, l
    ld a, (_g_spr_rs_dst)
    ld c, a
    ld a, (_coll_r)
    add a, #170
    sub a, c
    ld c, a
    ld a, (_coll_mrow_lo)
    add a, c
    ld l, a
    ld a, (_coll_mrow_hi)
    adc a, #0
    ld h, a
21860$:
    ld a, (hl+)
    or a, a
    jr nz, 21861$
    inc de
    inc de
    jp 21880$
21861$:
    ld (_coll_b), a
    ld a, (de)
    inc de
    ld (_coll_tmp), a
    ld a, (de)
    inc de
    ld (_coll_tmp2), a
    push hl
    ; ---- k=0 row prep ----
    ld a, (_coll_r)
    ld hl, #(_coll_mr0 + 0)
    cp a, (hl)
    jr c, 22100$
    ld hl, #(_coll_mr1 + 0)
    cp a, (hl)
    jr c, 22101$
22100$:
    xor a
    ld (_coll_mrp2 + 0), a
    ld (_coll_mrp3 + 0), a
    ld (_coll_bact + 0), a
    jp 22102$
22101$:
    ld c, a
    ld a, (_coll_mp2b + 0)
    add a, c
    ld l, a
    ld a, (_coll_mp2b + 1)
    adc a, #0
    ld h, a
    ld a, (hl)
    ld (_coll_mrp2 + 0), a
    ld a, (_coll_binfo + 5)
    or a, a
    jr z, 22103$
    ld a, (_coll_blinkr)
    cp a, c
    jr nz, 22103$
    ld a, #0xC3
    ld (_coll_mrp2 + 0), a
22103$:
    ld a, (_coll_mp3b + 0)
    add a, c
    ld l, a
    ld a, (_coll_mp3b + 1)
    adc a, #0
    ld h, a
    ld a, (hl)
    ld (_coll_mrp3 + 0), a
    ld hl, #(_coll_mrp2 + 0)
    or a, (hl)
    ld (_coll_bact + 0), a
22102$:
    ; ---- k=1 row prep ----
    ld a, (_coll_r)
    ld hl, #(_coll_mr0 + 1)
    cp a, (hl)
    jr c, 22110$
    ld hl, #(_coll_mr1 + 1)
    cp a, (hl)
    jr c, 22111$
22110$:
    xor a
    ld (_coll_mrp2 + 1), a
    ld (_coll_mrp3 + 1), a
    ld (_coll_bact + 1), a
    jp 22112$
22111$:
    ld c, a
    ld a, (_coll_mp2b + 2)
    add a, c
    ld l, a
    ld a, (_coll_mp2b + 3)
    adc a, #0
    ld h, a
    ld a, (hl)
    ld (_coll_mrp2 + 1), a
    ld a, (_coll_mp3b + 2)
    add a, c
    ld l, a
    ld a, (_coll_mp3b + 3)
    adc a, #0
    ld h, a
    ld a, (hl)
    ld (_coll_mrp3 + 1), a
    ld hl, #(_coll_mrp2 + 1)
    or a, (hl)
    ld (_coll_bact + 1), a
22112$:
    ; skip row if no car mask and no band row active
    ld hl, #_coll_bact
    ld a, (hl)
    inc hl
    or a, (hl)
    ld hl, #_coll_mcaron
    or a, (hl)
    jp z, 21879$
    ; ---- mi = 0 ----
21870$:
    ld a, (_coll_b)
    swap a
    and a, #0x0F
    srl a
    srl a
    or a, a
    jp z, 21875$
    ld (_coll_mb), a
    ; car tests mi=0
    ld a, (_coll_mcarmon + 0)
    or a, a
    jr z, 22004$
    ld b, #0
    ld a, (_coll_mb)
    and a, #0x02
    jr z, 22000$
    ld a, (_coll_mcar + 0)
    or a, b
    ld b, a
22000$:
    ld a, (_coll_mb)
    and a, #0x01
    jr z, 22001$
    ld a, (_coll_mcar + 1)
    or a, b
    ld b, a
22001$:
    ld a, b
    ld hl, #_coll_tmp
    and a, (hl)
    jr z, 22002$
    ld a, (_coll_out10)
    or a, #0x01
    ld (_coll_out10), a
22002$:
    ld a, b
    ld hl, #_coll_tmp2
    and a, (hl)
    jr z, 22004$
    ld a, (_coll_out10)
    or a, #0x02
    ld (_coll_out10), a
22004$:
    ; tm tests mi=0 k=0
    ld a, (_coll_mtmon + 0)
    or a, a
    jr z, 22008$
    ld a, (_coll_bact + 0)
    or a, a
    jr z, 22008$
    ld b, #0
    ld a, (_coll_mb)
    and a, #0x02
    jr z, 22005$
    ld a, (_coll_mtrm + 0)
    or a, b
    ld b, a
22005$:
    ld a, (_coll_mb)
    and a, #0x01
    jr z, 22006$
    ld a, (_coll_mtrm + 2)
    or a, b
    ld b, a
22006$:
    ld a, b
    ld hl, #_coll_mrp2
    and a, (hl)
    jr z, 22007$
    ld a, (_coll_out10)
    or a, #0x04
    ld (_coll_out10), a
22007$:
    ld a, b
    ld hl, #_coll_mrp3
    and a, (hl)
    jr z, 22008$
    ld a, (_coll_out10)
    or a, #0x08
    ld (_coll_out10), a
22008$:
    ; tm tests mi=0 k=1
    ld a, (_coll_mtmon + 1)
    or a, a
    jr z, 22012$
    ld a, (_coll_bact + 1)
    or a, a
    jr z, 22012$
    ld b, #0
    ld a, (_coll_mb)
    and a, #0x02
    jr z, 22009$
    ld a, (_coll_mtrm + 1)
    or a, b
    ld b, a
22009$:
    ld a, (_coll_mb)
    and a, #0x01
    jr z, 22010$
    ld a, (_coll_mtrm + 3)
    or a, b
    ld b, a
22010$:
    ld a, b
    ld hl, #(_coll_mrp2 + 1)
    and a, (hl)
    jr z, 22011$
    ld a, (_coll_out10)
    or a, #0x04
    ld (_coll_out10), a
22011$:
    ld a, b
    ld hl, #(_coll_mrp3 + 1)
    and a, (hl)
    jr z, 22012$
    ld a, (_coll_out10)
    or a, #0x08
    ld (_coll_out10), a
22012$:
    ; ---- mi = 1 ----
21875$:
    ld a, (_coll_b)
    and a, #0x03
    or a, a
    jp z, 21879$
    ld (_coll_mb), a
    ; car tests mi=1
    ld a, (_coll_mcarmon + 1)
    or a, a
    jr z, 22017$
    ld b, #0
    ld a, (_coll_mb)
    and a, #0x02
    jr z, 22013$
    ld a, (_coll_mcar + 2)
    or a, b
    ld b, a
22013$:
    ld a, (_coll_mb)
    and a, #0x01
    jr z, 22014$
    ld a, (_coll_mcar + 3)
    or a, b
    ld b, a
22014$:
    ld a, b
    ld hl, #_coll_tmp
    and a, (hl)
    jr z, 22015$
    ld a, (_coll_out10)
    or a, #0x01
    ld (_coll_out10), a
22015$:
    ld a, b
    ld hl, #_coll_tmp2
    and a, (hl)
    jr z, 22017$
    ld a, (_coll_out10)
    or a, #0x02
    ld (_coll_out10), a
22017$:
    ; tm tests mi=1 k=0
    ld a, (_coll_mtmon + 2)
    or a, a
    jr z, 22021$
    ld a, (_coll_bact + 0)
    or a, a
    jr z, 22021$
    ld b, #0
    ld a, (_coll_mb)
    and a, #0x02
    jr z, 22018$
    ld a, (_coll_mtrm + 4)
    or a, b
    ld b, a
22018$:
    ld a, (_coll_mb)
    and a, #0x01
    jr z, 22019$
    ld a, (_coll_mtrm + 6)
    or a, b
    ld b, a
22019$:
    ld a, b
    ld hl, #_coll_mrp2
    and a, (hl)
    jr z, 22020$
    ld a, (_coll_out10)
    or a, #0x04
    ld (_coll_out10), a
22020$:
    ld a, b
    ld hl, #_coll_mrp3
    and a, (hl)
    jr z, 22021$
    ld a, (_coll_out10)
    or a, #0x08
    ld (_coll_out10), a
22021$:
    ; tm tests mi=1 k=1
    ld a, (_coll_mtmon + 3)
    or a, a
    jr z, 22025$
    ld a, (_coll_bact + 1)
    or a, a
    jr z, 22025$
    ld b, #0
    ld a, (_coll_mb)
    and a, #0x02
    jr z, 22022$
    ld a, (_coll_mtrm + 5)
    or a, b
    ld b, a
22022$:
    ld a, (_coll_mb)
    and a, #0x01
    jr z, 22023$
    ld a, (_coll_mtrm + 7)
    or a, b
    ld b, a
22023$:
    ld a, b
    ld hl, #(_coll_mrp2 + 1)
    and a, (hl)
    jr z, 22024$
    ld a, (_coll_out10)
    or a, #0x04
    ld (_coll_out10), a
22024$:
    ld a, b
    ld hl, #(_coll_mrp3 + 1)
    and a, (hl)
    jr z, 22025$
    ld a, (_coll_out10)
    or a, #0x08
    ld (_coll_out10), a
22025$:
21879$:
    pop hl
21880$:
    ld a, (_coll_r)
    inc a
    ld (_coll_r), a
    ld a, (_coll_mcnt)
    dec a
    ld (_coll_mcnt), a
    jp nz, 21860$
21890$:
    ret

    ; ================= interval -> bit mask (coll_rangemask) =================
    ; in: _coll_tlo/_coll_thi target, _coll_tbase base, _coll_tsh shift (0/1),
    ;     _coll_tstart/_coll_tmult clock run; out: A = mask (0 if none)
coll_rangemask:
    ld a, (_coll_tstart)
    ld e, a
    ld a, (_coll_tmult)
    dec a
    add a, e
    ld e, a
    jp c, 21910$
    ; no wrap: c0 = max(lo,start), c1 = min(hi,end)
    ld a, (_coll_tlo)
    ld c, a
    ld a, (_coll_tstart)
    cp a, c
    jr c, 21901$
    ld c, a
21901$:
    ld a, (_coll_thi)
    ld b, a
    ld a, e
    cp a, b
    jr c, 21902$
    ld a, b
21902$:
    ld (_coll_tc1), a
    ld a, c
    ld (_coll_tc0), a
    jp 21905$
21910$:
    ; clock run wraps: high piece [start,255] then low piece [0,end]
    ld a, (_coll_thi)
    ld hl, #_coll_tstart
    cp a, (hl)
    jr c, 21911$
    ; high piece: c1 = hi; c0 = max(lo,start)
    ld (_coll_tc1), a
    ld a, (_coll_tlo)
    ld c, a
    ld a, (_coll_tstart)
    cp a, c
    jr c, 21912$
    ld c, a
21912$:
    ld a, c
    ld (_coll_tc0), a
    jp 21905$
21911$:
    ; low piece [0,end]: c0 = lo; c1 = min(hi,end)
    ld a, (_coll_tlo)
    ld (_coll_tc0), a
    ld a, (_coll_thi)
    cp a, e
    jr c, 21913$
    ld a, e
21913$:
    ld (_coll_tc1), a
21905$:
    ; if c0 > c1 -> 0
    ld a, (_coll_tc0)
    ld hl, #_coll_tc1
    cp a, (hl)
    jr c, 21920$
    jr z, 21920$
    xor a
    ret
21920$:
    ; d0 = (c0-base)>>sh ; d1 = (c1-base)>>sh
    ld a, (_coll_tc0)
    ld hl, #_coll_tbase
    sub a, (hl)
    ld c, a
    ld a, (_coll_tc1)
    sub a, (hl)
    ld b, a
    ld a, (_coll_tsh)
    or a, a
    jr z, 21921$
    srl c
    srl b
21921$:
    ld hl, #_coll_rmask
    ld e, c
    ld d, #0
    add hl, de
    ld a, (hl)
    ld (_coll_tmp), a
    ld hl, #_coll_rmask
    ld a, b
    inc a
    ld e, a
    ld d, #0
    add hl, de
    ld a, (hl)
    ld hl, #_coll_tmp
    xor a, (hl)
    ret

    __endasm;
}
#endif
