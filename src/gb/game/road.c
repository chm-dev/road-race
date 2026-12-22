/*
 * road.c - Atari road logic for the GB/GBC port: curve_step ($ACFF-$AF49), geometry ($AF85-$B10A
 * + $B173-$B177), accumulate ($B1E6-$B277), marking phase ($B412-$B505 part).
 *
 * Transcribed from the validated Python model tools/road_model.py (curve_step, geometry,
 * accumulate, markings) function by function, with the same carry/borrow sequences and the same
 * scratch bytes in the Atari work area.  Display-list writes (dl_build, sub_7af8, the bitmap
 * marking loop) are display-only and live in the renderer instead (road.h).
 */
#pragma bank 9
#include "state.h"
#include "road.h"
#include "tables_road.h"

#if defined(__SDCC) && !defined(GB_ROAD_C_REF)
#define GB_ROAD_ASM 1
#endif

/* tables_road.c names: gb_T0800, gb_T10B9, gb_T1400, gb_T1463, gb_T9072, gb_T9377, gb_T93EA */

/* Host-test hook (see road.h): NULL in the game -> the Atari page $14 from the image. */
const uint8_t *gb_road_band_override;

static uint8_t band_byte(uint8_t i)
{
    return gb_road_band_override ? gb_road_band_override[i] : gb_T1400[i];
}

/* ------------------------------------------------------------------------- curve_step
 * $ACFF-$AD17 + $AEE0-$AF49.  Model: road_model.curve_step.  The Atari's band_tab pointer
 * ($09/$0A) is not touched here. */
void gb_road_curve_step(void)
{
    uint8_t a7, t, a, a8;
    uint8_t c;

    if (!(ZP(0x2F) & 0x80)) return;
    a7 = (uint8_t)(ZP(0x5F) << 1);
    ZP(0x60) = gb_sbc(ZP(0x60), a7, 1, &c);
    if (c) return;
    t = ZP(0x5E) & 7;
    if (t) {
        if (t >> 1) {
            ZP(0x5E) = (uint8_t)(ZP(0x5E) - 1);
        } else {
            a = ZP(0x5E) & 0x30;
            ZP(0x5E) = (uint8_t)((a << 2) | a);
        }
        return;
    }
    if (ZP(0x34) & 0x80) {
        a = ZP(0x5E) & 0xC0;
        if (g_hzhi >= 0x24) {
            ZP(0x34) = (uint8_t)((ZP(0x34) >> 1) | 0x80);
            ZP(0x5E) = (uint8_t)(a | 0x07);
        } else {
            ZP(0x5E) = (uint8_t)(a | 0x17);
        }
        return;
    }
    if (ZP(0x6A)) {
        ZP(0x6A) = (uint8_t)(ZP(0x6A) - 1);
        return;
    }
    a8 = ZP(0x5A) & 0x30;
    if (a8 == 0x20) a8 = 0;
    ZP(0x6A) = ZP(0x5B);
    if ((a8 ^ ZP(0x5E)) & 0x30) a8 |= 7;
    ZP(0x5E) = (uint8_t)((ZP(0x5E) << 2) | a8);
}

/* ------------------------------------------------------------------------- odd projection $B07F-$B170
 * Model _project() (and _b0fe/_hide): object $C4 sits in segment X.  Writes $43,Y car x, $53,Y shape
 * offset, $62,Y lights type, then the next band entry into $BB/$C0.  Returns 1 if $B0FE took the
 * X >= $19 path (sets $7C, early exit of the pass); car x $3F is done later by gb_car_x as on the
 * Atari/NES (the model's _car_x call is the geometry tail's job). */
#ifndef GB_ROAD_ASM
static uint8_t road_project(uint8_t x, uint8_t y)
{
    uint8_t yy, t, a, c, zf, cf;
    uint16_t v;

    ZP(0xBD) = y;
    yy = ZP(0xC4);
    t = ZP(0x62 + yy);
    if (t) {
        a = (uint8_t)(t >> 1);
        cf = (uint8_t)(t & 1);
        a &= 0x08;
        zf = (a == 0) ? 1 : 0;
        a = zf ? 0x08 : (cf ? 0x0D : 0x03);           /* shape base: lane (bit4) / non-lane */
        ZP(0xAB) = (uint8_t)((ZP(0xAB) >> 1) | (cf << 7));   /* ROR $AB */
        a = gb_sbc(a, ZP(0x7D + x), 1, &c);
        ZP(0xAC) = a;
        a = 0;
        ZP(0xA9) = 0;
        if (!zf) {                                    /* lane offset by depth: ((X^$1F)*5 - $25) */
            uint8_t aa = (uint8_t)(x ^ 0x1F);
            ZP(0xAA) = aa;
            a = (uint8_t)(aa << 2);
            a = gb_adc(a, aa, 0, &c);
            a = gb_sbc(a, 0x24, c, &c);
            if (!(ZP(0xAB) & 0x80)) {
                a ^= 0xFF;
                ZP(0xA9) = (uint8_t)(ZP(0xA9) - 1);
            }
        }
        a = gb_adc(a, ZP(0xA0), 0, &c);               /* L_B0BD */
        ZP(0xA8) = a;
        a = gb_adc(ZP(0xA1), ZP(0xA9), c, &c);
        ZP(0xA9) = a;
        t = (uint8_t)(ZP(0xBB) & 3);                  /* position inside the segment */
        if (t == 0) a = (uint8_t)(ZP(0xAC) << 1);
        else if (t == 1) a = ZP(0xAC);
        else if (t == 2) a = 0;
        else a = gb_sbc(0, ZP(0xAC), 1, &c);
        a = gb_adc(a, 0x0A, 0, &c);                   /* L_B0E2 */
        ZP(0xAC) = a;
        a >>= 2;
        if (ZP(0xAC) & 0x80) {
            a |= 0xC0;
            a = gb_adc(a, ZP(0xA8), 0, &c);
            if (!c) ZP(0xA9) = (uint8_t)(ZP(0xA9) - 1);
        } else {
            a = gb_adc(a, ZP(0xA8), 0, &c);
            if (c) ZP(0xA9) = (uint8_t)(ZP(0xA9) + 1);
        }
        /* $B0FE: ($A9:A) >> 2 + $6D; X >= $19 -> $7C and early exit */
        v = (uint16_t)((((uint16_t)ZP(0xA9) << 8) | a) >> 2);
        ZP(0xA9) = (uint8_t)(ZP(0xA9) >> 2);
        a = gb_adc((uint8_t)v, ZP(0x6D), 0, &c);
        if (x >= 0x19) {
            ZP(0x7C) = (uint8_t)(a + 0x58 + 1);
            return 1;
        }
        a = gb_adc(a, 0x3C, 0, &c);
        yy = ZP(0xC4);
        if (yy < 2) {                                 /* bands 0-1: $B7 and attribute $97 test */
            ZP(0xB7) = x;
            if (ZP(0x4C + yy) != 0x97) {
                a = gb_sbc(a, 3, 1, &c);
            }
        }
        if (a >= 0xE0) a = 0;
        if (a >= 0x78) a = 0x77;
        ZP(0x43 + yy) = (uint8_t)(a + 0x3F);
        t = ZP(0x0B);                                 /* sky ^ 3: lights / none / fog bands 0-4 */
        if (t == 0) {
            ZP(0x62 + yy) = (uint8_t)((ZP(0x62 + yy) & 0x11) | 0x46);
            a = gb_T9116[9 + yy];                     /* tab_911F */
        } else if (t >= 2) {
            a = gb_T9116[9 + yy];
        } else if (yy < 5) {
            ZP(0x62 + yy) = (uint8_t)((ZP(0x62 + yy) & 0x11) | 0x46);
            a = gb_T9116[9 + yy];
        } else {                                      /* hidden */
            ZP(0x43 + yy) = 0;
            a = (yy >= 6) ? 0x8E : 0x97;
        }
    } else {
        ZP(0x43 + yy) = 0;                            /* hidden */
        a = (yy >= 6) ? 0x8E : 0x97;
    }
    a = gb_sbc(a, ZP(0xBB), 1, &c);                  /* L_B15A */
    ZP(0x53 + yy) = a;
    ZP(0xC4) = (uint8_t)(ZP(0xC4) + 1);
    ZP(0xBB) = band_byte((uint8_t)(ZP(0x09) + ZP(0xC4)));   /* next band entry */
    ZP(0xC0) = (uint8_t)((ZP(0xBB) >> 2) - 1);
    return 0;
}
#endif

/* ------------------------------------------------------------------------- geometry
 * $AF85-$B10A on an even frame followed by $B173-$B177; the model's geometry().  The same loop on
 * an odd frame has the object projection hook at X == $C0 ($B02A -> $B07F gb_traffic_project, back
 * to $B032: traffic.c); if the projection's $B0FE takes X >= $19 it sets $7C and ends the pass
 * early.  $B177 car x ($3F/$27/$A8/$AB/$C4) and the odd DEC $09 are NOT in this routine
 * (gb_car_x in speed.c + the caller's ZP(0x09)--, as the NES _rd_road_step). */
#ifndef GB_ROAD_ASM
static void road_geometry_common(uint8_t odd)
{
    uint8_t a, c, t, nc;
    uint8_t x, y;
    uint8_t s;

    ZP(0xC3) = ZP(0x5E) & 7;
    ZP(0xC4) = 0;
    ZP(0xBB) = band_byte(ZP(0x09));            /* ptr = $09 | $0A<<8; hi is always $14, page gb_T1400 */
    ZP(0xC0) = ZP(0xBB) >> 2;
    ZP(0x78) = 0;
    ZP(0x99) = 0;
    ZP(0x97) = 0;
    ZP(0x98) = 0;
    ZP(0xA0) = 0;
    ZP(0xA1) = 0;
    x = 0;
    y = 0;
    c = 0;
    for (;;) {                                /* L_AFA7 */
        a = ZP(0x5E);
        if (y >= ZP(0xC3)) {
            if (y == ZP(0xC3) && y != 0) {
                uint8_t yy = (uint8_t)((a >> 1) & 0x78);
                a = gb_T1463[yy];
                if (a != 0x20) {
                    ZP(0xA8) = a;
                    ZP(0x78) = 4;
                    ZP(0xA9) = 0;
                    a = (uint8_t)(ZP(0x60) ^ 0xFF);
                    a >>= 1;                            /* LSR (C = old bit0), then CLC */
                    c = 0;
                    a = gb_sbc(a, ZP(0x60), 0, &c);     /* SBC $60 with C = 0 */
                    ZP(0xA9) = (uint8_t)((ZP(0xA9) << 1) | c);
                    c = a >> 7; a = (uint8_t)(a << 1);
                    nc = ZP(0xA9) >> 7; ZP(0xA9) = (uint8_t)((ZP(0xA9) << 1) | c); c = nc;
                    if (ZP(0xA8) & 0x40) {
                        c = a >> 7; a = (uint8_t)(a << 1);
                        nc = ZP(0xA9) >> 7; ZP(0xA9) = (uint8_t)((ZP(0xA9) << 1) | c); c = nc;
                    }
                    c = a >> 7; a = (uint8_t)(a << 1);
                    nc = ZP(0x99) >> 7; ZP(0x99) = (uint8_t)((ZP(0x99) << 1) | c); c = nc;
                    c = a >> 7; a = (uint8_t)(a << 1);
                    nc = ZP(0x99) >> 7; ZP(0x99) = (uint8_t)((ZP(0x99) << 1) | c); c = nc;
                    if (!(ZP(0xA8) & 0x80)) {
                        a = gb_adc(ZP(0x97), ZP(0xA9), c, &c);
                    } else {
                        a = gb_sbc(1, ZP(0x99), c, &c);
                        ZP(0x99) = a;
                        a = gb_sbc(ZP(0x97), ZP(0xA9), 1, &c);
                    }
                    ZP(0x97) = a;
                }
                y = ZP(0x98);                      /* L_AFFA */
                a = ZP(0x5E);
            }
            a = (uint8_t)(a << 2);                     /* L_AFFE: ASL A / ASL A */
        }
        ZP(0xC1) = a;                                  /* L_B000 */
        ZP(0xBE) = gb_T9377[0x01 + y];                 /* seg_end_tab $9378 */
        /* SBC $9377,y with carry in = 1 (the model's sbc(..., 1) = a - m) */
        a = gb_sbc(ZP(0xBE), gb_T9377[0x00 + y], 1, &c);
        y = gb_T10B9[a];
        a = ZP(0x97);
        for (;;) {                                     /* L_B012 */
            ZP(0xBF) = a;
            s = gb_adc(a, ZP(0xA0), 0, &c);
            ZP(0xA0) = s;
            if (ZP(0xBF) & 0x80) {
                if (!c) ZP(0xA1) = (uint8_t)(ZP(0xA1) - 1);
            } else if (c) {
                ZP(0xA1) = (uint8_t)(ZP(0xA1) + 1);
            }
            a = gb_adc(ZP(0xBF), 8, 0, &c);
            ZP(0x7D + x) = a;
            if (odd && x == ZP(0xC0)) {                /* $B02A: object $C4 in segment X */
                if (road_project(x, y)) return;        /* $B0FE X >= $19: $7C set, early end */
                y = ZP(0xBD);
            }
            x++;
            if (x == ZP(0xBE)) break;                  /* -> L_B066 */
            if (ZP(0xC1) & 0x40) {
                t = gb_T9377[0x09 + y];                /* curve_inc_tab $9380 */
                if (ZP(0xC1) & 0x80) {
                    a = gb_adc(t, ZP(0x97), 0, &c);
                } else {
                    a = gb_adc((uint8_t)(t ^ 0xFF), ZP(0x97), 1, &c);
                }
                y++;
            } else {
                a = ZP(0x97);                          /* L_B059 (C unchanged) */
            }
            ZP(0x78) = (uint8_t)(ZP(0x78) - 1);        /* L_B049 */
            if (ZP(0x78) == 0) {
                a = gb_adc(a, ZP(0x99), 0, &c);
                ZP(0x78) = 4;
            }
        }
        ZP(0x98) = (uint8_t)(ZP(0x98) + 1);            /* L_B066 */
        y = ZP(0x98);
        if (y >= 8) break;                             /* -> L_B05D */
        if (ZP(0xC1) & 0x40) {
            uint8_t d = (ZP(0xC1) & 0x80) ? 3 : 0xFD;
            ZP(0x97) = (uint8_t)(d + ZP(0x97));
        }
    }
    /* L_B05D: $A9:$A0 >> 2 + view $6D; car_x_from_lateral ADC #$58 with C = 1 -> $7C */
    ZP(0xA9) = ZP(0xA1);
    {
        uint16_t v = (uint16_t)(((uint16_t)ZP(0xA9) << 8) | ZP(0xA0)) >> 2;
        ZP(0xA9) = (uint8_t)(ZP(0xA9) >> 2);
        a = gb_adc((uint8_t)v, ZP(0x6D), 0, &c);
        ZP(0x7C) = (uint8_t)(a + 0x58 + 1);
    }
}

void gb_road_geometry(void)
{
    road_geometry_common(0);
}

void gb_road_geometry_odd(void)
{
    road_geometry_common(1);
}
#else
/* Target sm83 version of the geometry pass, validated against the C reference above over random
 * states in the Gearboy equivalence ROM (build/gb_perf_logic2/eq_road_main.c).  The projection
 * hook calls the C road_project() (SDCC passes x in A, y in E, returns the early-exit flag in A);
 * the even pass disables the hook by setting $C0 = $FF during the pass and restoring it at the
 * end (the C reference's $C0 is never read after the pass). */
uint8_t road_geo_odd;               /* 0 = gb_road_geometry, 1 = gb_road_geometry_odd */
uint8_t road_pj_x, road_pj_y, road_pj_yy, road_pj_t, road_pj_a, road_pj_cf, road_pj_zf;

void road_project_asm(void)
{
    __asm
    ; Target sm83 road_project (B = x, C = y; returns the $B0FE early-exit flag in A).
    ; Validated against the C reference below over random states in build/gb_perf_logic2/eq_road_main.c.
    ld a, c
    ld (_g_zp + 0xBD), a
    ld (_road_pj_y), a
    ld a, b
    ld (_road_pj_x), a
    ; yy = ZP(C4); t = ZP(62 + yy)
    ld a, (_g_zp + 0xC4)
    ld (_road_pj_yy), a
    ld e, a
    ld d, #0
    ld hl, #(_g_zp + 0x62)
    add hl, de
    ld a, (hl)
    ld (_road_pj_t), a
    or a, a
    jp z, 22010$                      ; hidden path (t == 0)
    ; zf = (t>>1 & 8) == 0  <=>  (t & 0x10) == 0 ; cf = t & 1
    and a, #0x01
    ld (_road_pj_cf), a
    ld a, (_road_pj_t)
    and a, #0x10
    jr z, 22000$
    xor a
    jr 22001$
22000$:
    ld a, #1
22001$:
    ld (_road_pj_zf), a
    ; base = zf ? 0x08 : (cf ? 0x0D : 0x03)
    ld a, (_road_pj_zf)
    or a, a
    jr z, 22002$
    ld a, #0x08
    jr 22003$
22002$:
    ld a, (_road_pj_cf)
    or a, a
    ld a, #0x03
    jr z, 22003$
    ld a, #0x0D
22003$:
    ld (_road_pj_a), a
    ; ZP(AB) = (ZP(AB) >> 1) | (cf << 7)
    ld a, (_g_zp + 0xAB)
    srl a
    ld e, a
    ld a, (_road_pj_cf)
    rrca
    or a, e
    ld (_g_zp + 0xAB), a
    ; slope = ZP(7D + x)
    ld hl, #(_g_zp + 0x7D)
    ld a, (_road_pj_x)
    ld e, a
    ld d, #0
    add hl, de
    ld a, (_road_pj_a)
    sub a, (hl)                       ; base - slope
    ld (_g_zp + 0xAC), a
    xor a
    ld (_g_zp + 0xA9), a
    ld a, (_road_pj_zf)
    or a, a
    jr nz, 22005$                     ; zf (lane bit clear) skips the lane offset
    ; aa = x ^ 0x1F; ZP(AA) = aa; a = 5*aa; a = a - 0x24 - !carry
    ld a, (_road_pj_x)
    xor a, #0x1F
    ld (_g_zp + 0xAA), a
    ld e, a
    add a, a
    add a, a
    add a, e                          ; 5*aa
    ccf                               ; SM83 SBC borrow-in = !carry
    sbc a, #0x24
    ld (_road_pj_a), a
    ld a, (_g_zp + 0xAB)
    and a, #0x80
    jr nz, 22004$
    ld a, (_road_pj_a)
    cpl
    ld (_road_pj_a), a
    ld a, (_g_zp + 0xA9)
    dec a
    ld (_g_zp + 0xA9), a
22004$:
    ld a, (_road_pj_a)
22005$:
    ; a += ZP(A0); ZP(A8) = a; ZP(A9) = ZP(A1) + ZP(A9) + carry
    ld hl, #(_g_zp + 0xA0)
    add a, (hl)
    ld (_g_zp + 0xA8), a
    ld a, (_g_zp + 0xA1)
    ld hl, #(_g_zp + 0xA9)
    adc a, (hl)
    ld (_g_zp + 0xA9), a
    ; t = ZP(BB) & 3
    ld a, (_g_zp + 0xBB)
    and a, #0x03
    jr z, 22020$
    cp a, #1
    jr z, 22021$
    cp a, #2
    jr z, 22022$
    ; t == 3: a = -ZP(AC)
    ld hl, #(_g_zp + 0xAC)
    xor a
    sub a, (hl)
    jr 22023$
22020$:
    ld a, (_g_zp + 0xAC)
    add a, a
    jr 22023$
22021$:
    ld a, (_g_zp + 0xAC)
    jr 22023$
22022$:
    xor a
22023$:
    add a, #0x0A
    ld (_g_zp + 0xAC), a
    srl a
    srl a
    ld hl, #(_g_zp + 0xAC)
    bit 7, (hl)
    jr z, 22030$
    or a, #0xC0
    ld hl, #(_g_zp + 0xA8)
    add a, (hl)
    jr c, 22031$
    ld hl, #(_g_zp + 0xA9)
    dec (hl)
    jr 22031$
22030$:
    ld hl, #(_g_zp + 0xA8)
    add a, (hl)
    jr nc, 22031$
    ld hl, #(_g_zp + 0xA9)
    inc (hl)
22031$:
    ; v = (A9:A) >> 2: low = (a>>2) | ((A9&3)<<6); A9 >>= 2
    ld (_road_pj_a), a
    ld hl, #(_g_zp + 0xA9)
    ld a, (hl)
    ld b, a
    and a, #0x03
    rrca
    rrca
    ld e, a
    ld a, b
    srl a
    srl a
    ld (hl), a
    ld a, (_road_pj_a)
    srl a
    srl a
    or a, e
    ld hl, #(_g_zp + 0x6D)
    add a, (hl)
    ld (_road_pj_a), a
    ; X >= $19: ZP(7C) = a + $59, return 1
    ld a, (_road_pj_x)
    cp a, #0x19
    jr c, 22040$
    ld a, (_road_pj_a)
    add a, #0x59
    ld (_g_zp + 0x7C), a
    ld a, #1
    ret
22040$:
    ld a, (_road_pj_a)
    add a, #0x3C
    ld (_road_pj_a), a
    ; yy = ZP(C4)
    ld a, (_g_zp + 0xC4)
    ld (_road_pj_yy), a
    cp a, #2
    jr nc, 22050$
    ; YY < 2: ZP(B7) = x; if ZP(4C + yy) != 0x97: a -= 3
    ld a, (_road_pj_x)
    ld (_g_zp + 0xB7), a
    ld hl, #(_g_zp + 0x4C)
    ld a, (_road_pj_yy)
    ld e, a
    ld d, #0
    add hl, de
    ld a, (hl)
    cp a, #0x97
    jr z, 22050$
    ld a, (_road_pj_a)
    sub a, #0x03
    ld (_road_pj_a), a
22050$:
    ld a, (_road_pj_a)
    cp a, #0xE0
    jr c, 22051$
    xor a
22051$:
    cp a, #0x78
    jr c, 22052$
    ld a, #0x77
22052$:
    ld (_road_pj_a), a
    ; ZP(43 + yy) = a + 0x3F
    ld hl, #(_g_zp + 0x43)
    ld a, (_road_pj_yy)
    ld e, a
    ld d, #0
    add hl, de
    ld a, (_road_pj_a)
    add a, #0x3F
    ld (hl), a
    ; t = ZP(0B): 0 or 1&yy<5 -> lights shape + base; >=2 -> base; 1&yy>=5 -> hidden
    ld a, (_g_zp + 0x0B)
    cp a, #0
    jr z, 22060$
    cp a, #2
    jr nc, 22065$
    ld a, (_road_pj_yy)
    cp a, #5
    jr nc, 22070$
22060$:
    ld hl, #(_g_zp + 0x62)
    ld a, (_road_pj_yy)
    ld e, a
    ld d, #0
    add hl, de
    ld a, (hl)
    and a, #0x11
    or a, #0x46
    ld (hl), a
22065$:
    ld hl, #(_gb_T9116 + 9)
    ld a, (_road_pj_yy)
    ld e, a
    ld d, #0
    add hl, de
    ld a, (hl)
    jr 22080$
22070$:
    ld hl, #(_g_zp + 0x43)
    ld a, (_road_pj_yy)
    ld e, a
    ld d, #0
    add hl, de
    xor a
    ld (hl), a
    ld a, (_road_pj_yy)
    cp a, #6
    ld a, #0x97
    jr c, 22080$
    ld a, #0x8E
    jr 22080$
22010$:
    ; t == 0: hidden
    ld hl, #(_g_zp + 0x43)
    ld a, (_road_pj_yy)
    ld e, a
    ld d, #0
    add hl, de
    xor a
    ld (hl), a
    ld a, (_road_pj_yy)
    cp a, #6
    ld a, #0x97
    jr c, 22080$
    ld a, #0x8E
22080$:
    ld hl, #(_g_zp + 0xBB)
    sub a, (hl)
    ld b, a
    ; ZP(53 + yy) = a
    ld hl, #(_g_zp + 0x53)
    ld a, (_road_pj_yy)
    ld e, a
    ld d, #0
    add hl, de
    ld (hl), b
    ; ZP(C4) += 1; ZP(BB) = band_byte(ZP(09) + ZP(C4)); ZP(C0) = (ZP(BB) >> 2) - 1
    ld a, (_g_zp + 0xC4)
    inc a
    ld (_g_zp + 0xC4), a
    ld e, a
    ld a, (_g_zp + 0x09)
    add a, e
    ld e, a
    ld d, #0
    ld a, (_gb_road_band_override)
    ld l, a
    ld a, (_gb_road_band_override + 1)
    ld h, a
    ld a, l
    or a, h
    jr nz, 22081$
    ld hl, #_gb_T1400
22081$:
    add hl, de
    ld a, (hl)
    ld (_g_zp + 0xBB), a
    srl a
    srl a
    dec a
    ld (_g_zp + 0xC0), a
    xor a
    ret
    __endasm;
}


void gb_road_geometry(void)
{
    __asm
    xor a
    ld (_road_geo_odd), a
    jr road_geo_common
    __endasm;
}

void gb_road_geometry_odd(void)
{
    __asm
    ld a, #1
    ld (_road_geo_odd), a
road_geo_common:
    ; ---- init $AF85-$AF9B
    ld a, (_g_zp + 0x5E)
    and a, #0x07
    ld (_g_zp + 0xC3), a
    xor a
    ld (_g_zp + 0xC4), a
    ld (_g_zp + 0x78), a
    ld (_g_zp + 0x99), a
    ld (_g_zp + 0x97), a
    ld (_g_zp + 0x98), a
    ld (_g_zp + 0xA0), a
    ld (_g_zp + 0xA1), a
    ld b, a                         ; x = 0
    ld c, a                         ; y = 0
    ld a, (_g_zp + 0x09)
    ld hl, #_gb_T1400
    ld e, a
    ld d, #0
    add hl, de
    ld a, (hl)
    ld (_g_zp + 0xBB), a
    srl a
    srl a
    ld (_g_zp + 0xC0), a
    ld a, (_road_geo_odd)
    or a
    jr nz, 20501$
    ld a, #0xFF                     ; even pass: projection hook off
    ld (_g_zp + 0xC0), a
20501$:
    ld de, #(_g_zp + 0x7D)          ; slope store pointer
20502$:                             ; L_AFA7
    ld a, (_g_zp + 0xC3)
    cp a, c
    jp c, 20506$                    ; y > C3
    jp z, 20504$                    ; y == C3
    ld a, (_g_zp + 0x5E)            ; y < C3: no shift
    jp 20510$
20504$:
    ld a, c
    or a
    jr z, 20506$                    ; y == C3 == 0
    push de                         ; keep the slope pointer (curve entry uses DE)
    ld a, (_g_zp + 0x5E)
    srl a
    and a, #0x78
    ld e, a
    ld d, #0
    ld hl, #(_gb_T1400 + 0x63)
    add hl, de
    ld a, (hl)
    cp a, #0x20
    jr z, 20507$                    ; L_AFFA
    ld (_g_zp + 0xA8), a
    ld a, #4
    ld (_g_zp + 0x78), a
    xor a
    ld (_g_zp + 0xA9), a
    ld a, (_g_zp + 0x60)
    cpl
    srl a
    scf
    ld hl, #(_g_zp + 0x60)
    sbc a, (hl)
    ccf                             ; SM83 borrow -> 6502 carry for ROL $A9
    ld hl, #(_g_zp + 0xA9)
    rl (hl)
    sla a
    rl (hl)
    ld hl, #(_g_zp + 0xA8)
    bit 6, (hl)
    jr z, 20508$
    sla a
    ld hl, #(_g_zp + 0xA9)
    rl (hl)
20508$:
    sla a
    ld hl, #(_g_zp + 0x99)
    rl (hl)
    sla a
    rl (hl)
    ld hl, #(_g_zp + 0xA8)
    bit 7, (hl)
    jr nz, 20509$
    ld hl, #(_g_zp + 0xA9)
    ld a, (_g_zp + 0x97)
    adc a, (hl)
    ld (_g_zp + 0x97), a
    jr 20507$
20509$:
    ld a, #1
    ld hl, #(_g_zp + 0x99)
    ccf                             ; C6502 input -> SM83 borrow
    sbc a, (hl)
    ld (hl), a
    ld a, (_g_zp + 0x97)
    ld hl, #(_g_zp + 0xA9)
    sub a, (hl)
    ld (_g_zp + 0x97), a
20507$:
    pop de
20505$:                             ; L_AFFA
    ld a, (_g_zp + 0x98)
    ld c, a
20506$:                             ; L_AFFE
    ld a, (_g_zp + 0x5E)
    sla a
    sla a
20510$:                             ; L_B000
    ld (_g_zp + 0xC1), a
    push de
    ld a, c
    ld hl, #_gb_T9377
    ld e, a
    ld d, #0
    add hl, de
    inc hl
    ld a, (hl)
    ld (_g_zp + 0xBE), a            ; BE = seg_end_tab[y] = T9377[y+1]
    dec hl
    sub a, (hl)
    ld e, a
    ld d, #0
    ld hl, #_gb_T10B9
    add hl, de
    ld c, (hl)                      ; y = T10B9[T9377[y+1] - T9377[y]]
    pop de
    ld a, (_g_zp + 0x97)
20511$:                             ; L_B012
    ld (_g_zp + 0xBF), a
    ld hl, #(_g_zp + 0xA0)
    add a, (hl)
    ld (hl), a
    ld hl, #(_g_zp + 0xBF)
    bit 7, (hl)
    jr z, 20512$
    jr c, 20513$
    ld hl, #(_g_zp + 0xA1)
    dec (hl)
    jr 20513$
20512$:
    jr nc, 20513$
    ld hl, #(_g_zp + 0xA1)
    inc (hl)
20513$:
    ld a, (_g_zp + 0xBF)
    add a, #0x08
    ld (de), a
    ld a, (_g_zp + 0xC0)
    cp a, b
    jr nz, 20514$
    push bc
    push de
    call _road_project_asm
    pop de
    pop bc
    or a
    jp nz, 20591$                   ; early exit ($B0FE x >= $19)
    ld a, (_g_zp + 0xBD)
    ld c, a
20514$:
    inc b
    inc de
    ld a, (_g_zp + 0xBE)
    cp a, b
    jr z, 20520$                    ; x == BE -> L_B066
    ld a, (_g_zp + 0xC1)
    bit 6, a
    jr z, 20517$                    ; L_B059
    ld hl, #(_gb_T9377 + 9)
    ld a, c
    add a, l
    ld l, a
    jr nc, 20515$
    inc h
20515$:
    ld a, (hl)                      ; curve_inc_tab[y]
    ld hl, #(_g_zp + 0xC1)
    bit 7, (hl)
    jr z, 20516$
    ld hl, #(_g_zp + 0x97)
    add a, (hl)
    jr 20518$
20516$:
    cpl
    scf
    ld hl, #(_g_zp + 0x97)
    adc a, (hl)
20518$:
    inc c
    jr 20519$
20517$:                             ; L_B059
    ld a, (_g_zp + 0x97)
20519$:                             ; L_B049
    ld hl, #(_g_zp + 0x78)
    dec (hl)
    jr nz, 20511$
    ld hl, #(_g_zp + 0x99)
    add a, (hl)
    ld hl, #(_g_zp + 0x78)
    ld (hl), #4
    jr 20511$
20520$:                             ; L_B066
    ld hl, #(_g_zp + 0x98)
    inc (hl)
    ld c, (hl)
    ld a, c
    cp a, #8
    jr nc, 20530$                   ; -> L_B05D
    ld a, (_g_zp + 0xC1)
    bit 6, a
    jr z, 20521$
    bit 7, a
    jr z, 20522$
    ld a, #3
    jr 20523$
20522$:
    ld a, #0xFD
20523$:
    ld hl, #(_g_zp + 0x97)
    add a, (hl)
    ld (hl), a
20521$:
    jp 20502$                       ; L_AFA7
20530$:                             ; L_B05D
    ld a, (_g_zp + 0xA1)
    ld (_g_zp + 0xA9), a
    ld a, (_g_zp + 0xA9)
    ld b, a
    and a, #3
    rrca
    rrca
    ld c, a
    ld a, b
    srl a
    srl a
    ld (_g_zp + 0xA9), a
    ld a, (_g_zp + 0xA0)
    srl a
    srl a
    or a, c
    ld hl, #(_g_zp + 0x6D)
    add a, (hl)
    add a, #0x59
    ld (_g_zp + 0x7C), a
    ld a, (_road_geo_odd)
    or a
    jr nz, 20590$
    ld a, (_g_zp + 0xBB)
    srl a
    srl a
    ld (_g_zp + 0xC0), a
20590$:
20591$:
    ret
    __endasm;
}
#endif

/* ------------------------------------------------------------------------- accumulate
 * $B1E6-$B277 (even frames): positions $E5..$7E, $28, $26.  Model: road_model.accumulate. */
#ifdef GB_ROAD_ASM
void gb_road_accumulate(void)
{
    __asm
    ; Target sm83 version of the C reference below (host-checked; this asm is validated against
    ; it over random states in the Gearboy equivalence ROM build/gb_perf_logic2/eq_road_main.c).
    ; Loop 1 ($B1E6-$B233): y = $19..1.  gb_T9072[y] = 4*(y-1)+1, so the stores
    ; 0x82+x/0x81+x/0x80+x/0x7F+x are the descending contiguous range $E1..$7E: 2 adds for
    ; y=$19, 4 adds for each y=$18..1, then the two y=0 adds at $7F/$7E.
    ld a, (_g_zp + 0x7C)
    ld (_g_zp + 0xE5), a
    xor a
    ld hl, #(_g_zp + 0x96)      ; slope pointer ZP($7D+y), y=$19
    ld de, #(_g_zp + 0xE1)      ; store pointer, descending
    and a, #0x0F
    add a, (hl)
    ld (de), a
    dec de
    and a, #0x0F
    add a, (hl)
    ld (de), a
    dec de
    dec hl                      ; y=$18
    ld b, #24
20200$:
    and a, #0x0F
    add a, (hl)
    ld (de), a
    dec de
    and a, #0x0F
    add a, (hl)
    ld (de), a
    dec de
    and a, #0x0F
    add a, (hl)
    ld (de), a
    dec de
    and a, #0x0F
    add a, (hl)
    ld (de), a
    dec de
    dec hl
    dec b
    jr nz, 20200$
    and a, #0x0F                ; y=0: ZP($7D)
    add a, (hl)
    ld (de), a
    dec de
    and a, #0x0F
    add a, (hl)
    ld (de), a
    ; Loop 2 ($B23B): read ZP($E1) down to ZP($7E); gb_T0800[v] = -(signed(v >> 4)) (the table
    ; is 16 x $00, 16 x $FF, ... 16 x $F1, 16 x $08, ... 16 x $01).  Store every second read
    ; to ZP($E3) down to ZP($81).
    ld a, (_g_zp + 0xE5)        ; C: a = ZP(0x81 + 0x64) = ZP($E5)
    ld b, a
    ld hl, #(_g_zp + 0xE1)      ; input pointer
    ld de, #(_g_zp + 0xE3)      ; output pointer
    ld c, #25
20201$:
    ld a, (hl-)
    swap a
    and a, #0x0F
    xor a, #0xF7
    add a, #0x09
    add a, b
    ld b, a
    ld a, (hl-)
    swap a
    and a, #0x0F
    xor a, #0xF7
    add a, #0x09
    add a, b
    ld b, a
    ld a, b
    ld (de), a
    dec de
    dec de
    ld a, (hl-)
    swap a
    and a, #0x0F
    xor a, #0xF7
    add a, #0x09
    add a, b
    ld b, a
    ld a, (hl-)
    swap a
    and a, #0x0F
    xor a, #0xF7
    add a, #0x09
    add a, b
    ld b, a
    ld a, b
    ld (de), a
    dec de
    dec de
    dec c
    jr nz, 20201$
    ld a, (_g_zp + 0x81)        ; xx
    ld c, a
    cp a, #0x11
    jr c, 20202$
    cp a, #0x3C
    jr c, 20203$
    ld a, #0x80
    jr 20204$
20202$:
    ld a, #0x40
    jr 20204$
20203$:
    xor a
20204$:
    ld (_g_zp + 0x28), a
    ld a, c
    add a, #0x50
    ld (_g_zp + 0x26), a
    ret
    __endasm;
}
#else
void gb_road_accumulate(void)
{
    uint8_t a, v, x, y;
    uint8_t first = 1;

    v = ZP(0x7C);
    ZP(0xE5) = v;
    /* $750C/$750D (HSCROL table) and $0A1E (DL) are display-only: not written on GB */
    a = 0;
    y = 0x19;
    x = 0x61;
    for (;;) {
        if (!first) {                                  /* L_B203 */
            x = gb_T9072[y];
            a = (uint8_t)((a & 0x0F) + ZP(0x7D + y));
            ZP(0x82 + x) = a;
            a = (uint8_t)((a & 0x0F) + ZP(0x7D + y));
            ZP(0x81 + x) = a;
        }
        first = 0;
        a = (uint8_t)((a & 0x0F) + ZP(0x7D + y));
        ZP(0x80 + x) = a;
        a = (uint8_t)((a & 0x0F) + ZP(0x7D + y));
        ZP(0x7F + x) = a;
        y--;
        if (y == 0) break;
    }
    a = (uint8_t)((a & 0x0F) + ZP(0x7D));
    ZP(0x7F) = a;
    a = (uint8_t)((a & 0x0F) + ZP(0x7D));
    ZP(0x7E) = a;
    x = 0x64;
    a = ZP(0x81 + x);
    for (;;) {                                         /* L_B23B: two lines per stored pair value */
        uint8_t i;
        for (i = 0; i < 2; i++) {
            a = (uint8_t)(a + gb_T0800[ZP(0x7D + x)]);
            x--;
            a = (uint8_t)(a + gb_T0800[ZP(0x7D + x)]);
            ZP(0x80 + x) = a;
            x--;
        }
        if (x == 0) break;
    }
    {
        uint8_t xx = ZP(0x81);
        ZP(0x28) = (xx < 0x11) ? 0x40 : (xx >= 0x3C ? 0x80 : 0);
        ZP(0x26) = (uint8_t)(xx + 0x50);
    }
}
#endif

/* ------------------------------------------------------------------------- markings (phase only)
 * $B412-$B505.  The bitmap writes (47 steps, variants, $2F39 fix-up) are display-only on GB; the
 * state the renderer uses is the phase in $2B>>4, and the scratch $A7 (mask) is kept so host state
 * comparisons stay complete. */
void gb_road_markings(void)
{
    uint8_t a, phase;

    if (ZP(0x5D)) return;
    a = (uint8_t)(ZP(0x5F) << 1);
    if (a >= 0x76) a = 0x74;
    ZP(0xA7) = a;
    ZP(0x2B) = (uint8_t)(ZP(0x2B) - a);
    phase = (ZP(0x2B) >> 4) & 0x0F;
    ZP(0xA7) = gb_T93EA[phase];
}

/* ------------------------------------------------------------------------- renderer helpers */
uint8_t gb_road_pair_a0(uint8_t k)
{
    uint8_t d = GB_ROAD_D;
    uint8_t p = ZP((uint8_t)(0xE5 - 2 * k));
    uint8_t a;
    uint8_t c;

    a = gb_sbc(d, p, 1, &c);
    if (!c && a < 192) a = 192;
    return a;
}
