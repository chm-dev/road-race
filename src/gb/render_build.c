/*
 * render_build.c - Road Race GB/GBC driving-screen renderer builder (ROM bank 7): 144-entry
 * per-line table {SCX, SCY, event} and the GBC palette / DMG BGP event schedule, from the Atari
 * state.  Pure C reading only fixed bank-0 tables and WRAM; host-checked against
 * tools/gb_render_ref.py by tests/host_gb_render.ps1 (compiled without the bank pragma there).
 * See render.c for the layout description.
 */
#pragma bank 14
#ifdef __SDCC
#include <gb/gb.h>
#endif
#include <stdint.h>
#include "render.h"
#include "gen/gb_render_data.h"
#include "game/state.h"

/* ---- colour schedule (file-scope: SDCC local aliasing rule) ---- */
static uint8_t s_hz[4];       /* sky, pf0, pf1, pf2 (Atari colour bytes) */
static uint8_t s_ground;
static uint8_t s_road;
static uint8_t s_bands[7];    /* band colour of band xb (0..6) = $C1+xb */
static uint8_t s_starts[7];   /* display row where band xb starts */
static uint8_t s_ext;         /* skyline extension line count */
static uint8_t s_rf;          /* first road display row */
static uint8_t s_set;         /* horizon set index 0..30 */
static uint8_t *s_bk;         /* render bank being built */
static uint8_t *s_scx;        /* bank pages: SCX[] / SCY[] / EV[] */
static uint8_t *s_scy;
static uint8_t *s_ev;

static uint8_t hz_phase(void)
{
    uint16_t lms = (uint16_t)(((uint16_t)g_hzhi << 8) | g_hzlo);
    return (uint8_t)(((ZP(0x34) & 0x80u) && lms >= 0x2400u) ? 1u : 0u);
}

static uint8_t ext_count(void)
{
    if (hz_phase() && ZP(0x33) < 8u) {
        return (uint8_t)(8u - ZP(0x33));
    }
    return 0u;
}

static void hz_cols(uint8_t *out)
{
    uint8_t t = ZP(0x30);
    uint8_t g42 = ZP(0x42);
    uint8_t pf0, pf1, pf2;

    out[0] = ZP(0x00);
    if (ZP(0x33) != 8u) {
        uint8_t c = ZP(0x3D);
        if (c >= 25u) {
            c = 0u;
        }
        if (t == 0x0Eu) {
            pf0 = 4u;
            pf1 = 4u;
            pf2 = 4u;
        } else if (g42 && g42 != 6u) {
            pf0 = gb_r_vbi_city[0x00 + c];
            pf1 = gb_r_vbi_city[0x19 + c];
            pf2 = gb_r_vbi_city[0x32 + c];
        } else {
            pf0 = gb_r_vbi_city[0x4B + c];
            pf1 = gb_r_vbi_city[0x64 + c];
            pf2 = gb_r_vbi_city[0x7D + c];
        }
    } else if (g42 && t == 0x0Du && g42 == 6u) {
        pf2 = 8u;
        pf1 = 6u;
        pf0 = 4u;
    } else {
        uint8_t x = g42 ? t : ZP(0x79);
        if (x >= 16u) {
            x = 0u;
        }
        pf2 = gb_r_vbi_t91e1[x];
        pf1 = gb_r_vbi_t91e1[0x20 + x];
        pf0 = gb_r_vbi_t91e1[0x10 + x];
    }
    out[1] = pf0;
    out[2] = pf1;
    out[3] = pf2;
}

static uint8_t set_index(void)
{
    if (hz_phase()) {
        uint8_t c = ZP(0x3D);
        if (c >= 25u) {
            c = 0u;
        }
        return (uint8_t)(6u + c);
    }
    {
        uint8_t t = ZP(0x30);
        if (t < 9u) {
            t = 9u;
        } else if (t > 14u) {
            t = 14u;
        }
        return (uint8_t)(t - 9u);
    }
}

static void calc_schedule(void)
{
    uint8_t t = ZP(0x30);
    uint8_t g42 = ZP(0x42);
    uint8_t y0, xb, prev, p09;

    hz_cols(s_hz);
    s_ground = g42;
    if (g42 && t == 0x0Du && g42 == 6u) {
        s_road = 2u;
    } else {
        uint8_t x = g42 ? t : ZP(0x79);
        if (x >= 0x2Du) {
            x = 0u;
        }
        s_road = gb_r_vbi_t90e1[x];
    }
    if (g42 == 0u || (t == 0x0Du && g42 == 6u)) {
        y0 = 2u;
    } else {
        uint8_t ti = t;
        if (ti >= 16u) {
            ti = 0u;
        }
        y0 = gb_r_vbi_t91e1[0x37 + ti];
    }
    for (xb = 0u; xb < 7u; xb++) {
        s_bands[xb] = (uint8_t)(y0 + 6u - xb);
    }
    p09 = ZP(0x09);
    s_starts[6] = 17u;
    prev = 17u;
    for (xb = 5u; ; xb--) {
        uint8_t raw = (uint8_t)(113u - gb_r_vbi_t1400[(uint8_t)(p09 + xb + 1u)]);
        if (raw < prev) {
            raw = prev;
        }
        s_starts[xb] = raw;
        prev = raw;
        if (xb == 0u) {
            break;
        }
    }
    s_ext = ext_count();
    s_rf = (uint8_t)(10u + s_ext);
    s_set = set_index();
}

/* Optimised table builder (inner loops are pointer-walking and 8-bit; horizon k0/rem come from the
 * generated div192 table, no 16-bit divide).  The structure is the same as the straightforward
 * version: horizon rows 0..9 (+ext skyline extension rows) all share SCX = d and take
 * row 236 + slot(k); road rows and dashboard rows follow; road lines 97..184 are processed two
 * per pair (shared p) with the marking-on variant row (+88). */
static void build_table(uint8_t *bk)
{
    uint8_t ext = s_ext;
    uint8_t phase = (uint8_t)((ZP(0x2B) >> 4) & 15u);
    const uint8_t *mark_tab = &gb_r_mark_on[(uint16_t)phase * 44u];
    uint16_t lms = (uint16_t)(((uint16_t)g_hzhi << 8) | g_hzlo);
    uint16_t w0 = (uint16_t)(4u * (lms & 0x7FFu) + 16u - (ZP(0x07) & 7u));
    uint8_t seti = s_set;
    int16_t x;
    uint16_t dv;
    uint8_t xi, kbase, d;
    int8_t k0, kk, kmin, kmax;
    uint8_t row, li, s, p, nh, blank, slot;
    const uint8_t *slots;
    uint8_t *scx_p = &bk[GB_RBANK_SCX_OFF];
    uint8_t *scy_p = &bk[GB_RBANK_SCY_OFF];
    uint8_t *ev_p = &bk[GB_RBANK_EV_OFF];

    x = (int16_t)(w0 - gb_r_hz_s0[seti]);
    xi = (uint8_t)((x >> 8) + 21);
    kbase = gb_r_div192[(uint16_t)xi * 2u];
    dv = (uint16_t)(gb_r_div192[(uint16_t)xi * 2u + 1u] + (uint8_t)x);
    k0 = (int8_t)kbase;
    if (dv >= 192u) {
        dv -= 192u;
        k0++;
        if (dv >= 192u) {
            dv -= 192u;
            k0++;
        }
    }
    d = (uint8_t)dv;
    kmin = (int8_t)gb_r_hz_kmin[seti];
    kmax = (int8_t)gb_r_hz_kmax[seti];
    blank = gb_r_hz_blank[seti];
    slots = &gb_r_hz_slots[(uint16_t)seti * 20u];
    nh = (uint8_t)(10u + ext);
    kk = (int8_t)(k0 + 3);
    for (row = 0u; row < nh; row++, kk++) {
        slot = blank;
        if (kk >= kmin && kk <= kmax) {
            uint8_t t = slots[(uint8_t)(kk - kmin)];
            if (t != 0xFFu) {
                slot = t;
            }
        }
        scx_p[row] = d;
        scy_p[row] = (uint8_t)((uint8_t)(236u + slot) - row);
        ev_p[row] = 0u;
    }
    /* road rows nh..23: L = 73+row = 83..96, li = row-10 = 0..13 (two-window lines) */
    for (; row < 24u; row++) {
        uint8_t rid;
        int16_t scx;
        li = (uint8_t)(row - 10u);
        p = ZP((uint8_t)(0xE5u - (li & 0xFEu)));
        scx = (int16_t)gb_r_road_ka[li] - (int16_t)p;
        rid = gb_r_road_rowa[li];
        if (scx > 96) {
            rid = gb_r_road_rowb[li];
            scx = (int16_t)gb_r_road_kb[li] - (int16_t)p;
        }
        scy_p[row] = (uint8_t)(rid - row);
        scx_p[row] = (uint8_t)scx;
        ev_p[row] = 0u;
    }
    /* road rows 24..111: L = 97..184, single window, marking rows, two display lines per pair */
    row = 24u;
    for (s = 0u; s < 44u; s++, row = (uint8_t)(row + 2u)) {
        uint8_t mark;
        li = (uint8_t)(14u + (s << 1));
        p = ZP((uint8_t)(0xE5u - li));
        mark = mark_tab[s];
        scx_p[row] = (uint8_t)(gb_r_road_ka[li] - p);
        scy_p[row] = (uint8_t)((uint8_t)(gb_r_road_rowa[li] + ((s == 0u || mark) ? 88u : 0u)) - row);
        ev_p[row] = 0u;
        scx_p[row + 1u] = (uint8_t)(gb_r_road_ka[li + 1u] - p);
        scy_p[row + 1u] = (uint8_t)((uint8_t)(gb_r_road_rowa[li + 1u] + (mark ? 88u : 0u)) - (uint8_t)(row + 1u));
        ev_p[row + 1u] = 0u;
    }
    /* dashboard rows 112..143: SCX = 0, SCY = (row-112) - row = 144 constant: the dashboard is
     * the contiguous source rows 0..31 shown at screen rows 112..143, so only the switch at the
     * road start is needed (the STAT ISR writes these constants at LY=111 and stops the per-line
     * interrupts for the dashboard rows; the VBlank handler re-arms the HBlank source). */
    for (row = 0u; row < 32u; row++) {
        scx_p[112u + row] = 0u;
        scy_p[112u + row] = 144u;
        ev_p[112u + row] = 0u;
    }
}

/* ---- events ----
 * Fixed event slots (no per-frame allocator, no stale table references): build_table zeroes every
 * row's event byte, then this function writes the events used by this frame.
 *   slot 0: VBlank palette 0 (GBC) / BGP (DMG)        slot 1: VBlank palette 1 (GBC) / none (DMG)
 *   slot 2: road-start full palette / road-start BGP  (table row rf -> 2)
 *   slot 3: message window off (row 8 -> 3); DMG also writes the horizon BGP
 *   slots 4..10: band colours of bands 0..6 (table row of the band start -> 4+xb; when several
 *                bands share a start row the lowest xb is the active one and is written last)
 *   slot 11: DMG dashboard BGP $E4 (row 112 -> 11)
 */
static uint8_t shade_of(uint8_t col)
{
    return gb_r_shade[(uint16_t)(g_render_theme & 1u) * 128u + (col >> 1)];
}

static uint8_t bgp_of4(uint8_t c0, uint8_t c1, uint8_t c2, uint8_t c3)
{
    return (uint8_t)((shade_of(c0) & 3u) | ((shade_of(c1) & 3u) << 2) | ((shade_of(c2) & 3u) << 4) |
                     ((shade_of(c3) & 3u) << 6));
}

static uint16_t word_of(uint8_t col)
{
    return gb_r_atari555[col >> 1];
}

uint8_t g_render_cgb = 1u;      /* 1 = GBC palette events, 0 = DMG BGP events (platform sets at boot) */

static uint8_t *ev_at(uint8_t ev)
{
    return &s_bk[GB_RBANK_EVENTS_OFF + ((uint16_t)(ev & 15u) << 4)];
}

static void ev_row(uint8_t row, uint8_t ev)
{
    s_bk[GB_RBANK_EV_OFF + row] = ev;
}

static void putw(uint8_t *p, uint16_t w)
{
    p[0] = (uint8_t)w;
    p[1] = (uint8_t)(w >> 8);
}

static void put_pal4(uint8_t ev, uint8_t arg, uint16_t w0, uint16_t w1, uint16_t w2, uint16_t w3)
{
    uint8_t *p = ev_at(ev);
    p[0] = GB_EV_FULL_PAL;
    p[1] = arg;
    putw(p + 2, w0);
    putw(p + 4, w1);
    putw(p + 6, w2);
    putw(p + 8, w3);
}

/* message window: the switch-off row comes from g_render_win_off (8 = one message row,
 * 24 = the three-row pause menu).  The event table holds one event per display row, so a tall
 * window's off row is moved down past a road start / band start row it would collide with (the
 * extra rows are blank window cells). */
static uint8_t s_wrow;

static uint8_t win_off_row(void)
{
    uint8_t w = (uint8_t)g_render_win_off;
    uint8_t xb;

    if (w <= 8u) {
        return 8u;
    }
    for (;;) {
        uint8_t clash = 0u;
        if (w == s_rf || w == 112u) {
            clash = 1u;
        }
        for (xb = 0u; xb < 7u; xb++) {
            uint8_t st = s_starts[xb];
            if (st == w && st > s_rf && st <= 111u) {
                clash = 1u;
            }
        }
        if (!clash) {
            return w;
        }
        w++;
        if (w >= 143u) {
            return 142u;
        }
    }
}

static void build_schedule_events(void)
{
    uint8_t rf = s_rf;
    uint8_t active = 0xFFu;
    uint8_t xb;

    s_wrow = win_off_row();
    if (g_render_cgb) {
        uint16_t hz0 = word_of(s_hz[0]);
        uint16_t hz1 = word_of(s_hz[1]);
        uint16_t hz2 = word_of(s_hz[2]);
        uint16_t hz3 = word_of(s_hz[3]);
        uint16_t gnd = word_of(s_ground);
        uint16_t rd = word_of(s_road);
        uint8_t pf0 = s_hz[1], pf1 = s_hz[2];
        uint8_t *p;

        put_pal4(0u, 0u, hz0, hz1, hz2, hz3);
        put_pal4(1u, 1u, hz0, hz1, hz2, hz3);
        for (xb = 0u; xb < 7u; xb++) {
            if (s_starts[xb] <= rf) {
                active = xb;
                break;
            }
        }
        if (active != 0xFFu) {
            pf0 = s_bands[active];
            pf1 = s_bands[active];
        }
        put_pal4(2u, 1u, gnd, word_of(pf0), word_of(pf1), rd);
        ev_row(rf, 2u);
        if (g_render_msg) {
            p = ev_at(3u);
            p[0] = GB_EV_WINOFF;
            p[1] = 0u;
            ev_row(s_wrow, 3u);
        }
        for (xb = 7u; xb-- > 0u; ) {
            uint8_t st = s_starts[xb];
            if (st > rf && st <= 111u) {
                p = ev_at((uint8_t)(4u + xb));
                p[0] = GB_EV_BAND;
                p[1] = 1u;
                putw(p + 2, word_of(s_bands[xb]));
                putw(p + 4, word_of(s_bands[xb]));   /* colours 1 and 2 (ISR writes 4 bytes) */
                ev_row(st, (uint8_t)(4u + xb));
            }
        }
    } else {
        uint8_t hz_bgp = bgp_of4(s_hz[0], s_hz[1], s_hz[2], s_hz[3]);
        uint8_t gnd = (uint8_t)shade_of(s_ground);
        uint8_t rd = (uint8_t)shade_of(s_road);
        uint8_t pf0 = s_hz[1], pf1 = s_hz[2];
        uint8_t *p = ev_at(0u);

        p[0] = GB_EV_BGP;
        p[1] = (uint8_t)(g_render_msg ? gb_r_msg_bgp[0] : hz_bgp);
        { uint8_t *p1 = ev_at(1u); p1[0] = GB_EV_NONE; }
        for (xb = 0u; xb < 7u; xb++) {
            if (s_starts[xb] <= rf) {
                active = xb;
                break;
            }
        }
        if (active != 0xFFu) {
            pf0 = s_bands[active];
            pf1 = s_bands[active];
        }
        p = ev_at(2u);
        p[0] = GB_EV_BGP;
        p[1] = (uint8_t)(gnd | (shade_of(pf0) << 2) | (shade_of(pf1) << 4) | (rd << 6));
        if (s_wrow <= 8u || rf >= s_wrow) {
            ev_row(rf, 2u);
        }
        if (g_render_msg) {
            p = ev_at(3u);
            p[0] = GB_EV_BGP_WINOFF;
            p[1] = hz_bgp;
            ev_row(s_wrow, 3u);
        }
        for (xb = 7u; xb-- > 0u; ) {
            uint8_t st = s_starts[xb];
            if (st > rf && st <= 111u) {
                uint8_t c = (uint8_t)shade_of(s_bands[xb]);
                p = ev_at((uint8_t)(4u + xb));
                p[0] = GB_EV_BGP;
                p[1] = (uint8_t)(gnd | (c << 2) | (c << 4) | (rd << 6));
                if (s_wrow <= 8u || st >= s_wrow) {
                    ev_row(st, (uint8_t)(4u + xb));
                }
            }
        }
        /* line 112: the dashboard rows switch to the dashboard shades $E4 */
        p = ev_at(11u);
        p[0] = GB_EV_BGP;
        p[1] = 0xE4u;
        if (s_wrow <= 8u || 112u >= s_wrow) {
            ev_row(112u, 11u);
        }
    }
}

void gb_render_build_frame(void) GB_BANKED
{
    uint8_t *bk = gb_render_bank(g_build_bank);
    s_bk = bk;
    s_scx = &bk[GB_RBANK_SCX_OFF];
    s_scy = &bk[GB_RBANK_SCY_OFF];
    s_ev = &bk[GB_RBANK_EV_OFF];
    calc_schedule();
    build_table(bk);
    build_schedule_events();
    bk[GB_RBANK_MSG_OFF] = (uint8_t)(g_render_msg ? 1u : 0u);
}

