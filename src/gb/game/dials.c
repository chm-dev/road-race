/*
 * dials.c - GB/GBC port of the Atari dashboard logic (src/nes/dash.s _ds_every, _ds_distance,
 * ds_values).  Literal transliteration of the NES asm; the scratch bytes the NES keeps in its own
 * zero page stay C locals here, so no Atari work-area byte is touched except where the NES
 * touches the raw Atari work area as well.  State used: $02 frame_ctr, $03 beep_timer,
 * $17 radar, $19 overrev, $1B car_state, $1D fuel_sub, $1F gear, $20 pump flags, $23 fuel,
 * $2F odd_frame, $37/$38 timer, $39/$3A distance, $3E mode, $5C player_game, $5D tune_step,
 * $5F speed, $69 skid (not here), $6C dist_frac, $AC rpm, g_BB22 (rpm target), g_BB4F/g_BBAB
 * (needle positions), g_8F10 (rpm box), g_8F15 (radar light).
 */
#pragma bank 9
#include "state.h"
#include "dials.h"
#include "tables_road.h"

uint8_t gb_dv_rpm, gb_dv_mph, gb_dv_blink, gb_dv_lowfuel;
uint8_t gb_dv_rpm0, gb_dv_rpm1, gb_dv_mph0, gb_dv_mph1, gb_dv_mph2;
uint8_t gb_dv_odo0, gb_dv_odo1, gb_dv_odo2, gb_dv_odo3;
uint8_t gb_dv_timer0, gb_dv_timer1, gb_dv_timer2, gb_dv_timer3;

static uint8_t bcd2bin(uint8_t a)                    /* the NES bcd2bin helper (valid BCD 00..99) */
{
    return (uint8_t)((uint8_t)(a >> 4) * 10u + (a & 0x0Fu));
}

static uint8_t bin2bcd(uint8_t x)                    /* the NES bin2bcd table (0..99) */
{
    return (uint8_t)(((x / 10u) << 4) | (x % 10u));
}

void gb_distance_step(void)
{
    uint8_t a, y, x, v;

    a = (uint8_t)(ZP(0x5F) & ZP(0x5C));
    if (a == 0) return;
    y = 0;
    if (a >= 0x60) { a = (uint8_t)(a - 0x60); y = 1; }
    a >>= 2;                                             /* LSR A / LSR A */
    x = a;
    a = gb_T9173[x];
    /* bcd_add_frac: dist_frac + A (BCD); carry -> an extra mile count */
    v = (uint8_t)(bcd2bin(a) + bcd2bin(ZP(0x6C)));
    if (v >= 100u) { v = (uint8_t)(v - 100u); y++; }
    ZP(0x6C) = bin2bcd(v);
    if (y == 0) return;
    /* bcd_sub_t0: dist_lo - y (BCD decimal y), borrow -> dist_hi - 1 */
    v = bcd2bin(ZP(0x39));
    if (v >= y) {
        ZP(0x39) = bin2bcd((uint8_t)(v - y));
        return;
    }
    ZP(0x39) = bin2bcd((uint8_t)(v - y + 100u));
    if (ZP(0x3A) == 0) {
        ZP(0x39) = 0;                                   /* AA4B: floor at 0 when dist_hi = 0 */
        return;
    }
    ZP(0x3A) = bin2bcd((uint8_t)(bcd2bin(ZP(0x3A)) - 1u));   /* bcd_dec */
}

uint8_t gb_fuel_marker(void)
{
    return (uint8_t)(ZP(0x23) >> 1);
}

void gb_dials_every(uint8_t fire)
{
    uint8_t y, x, t;

    /* $A8CA overrev_check: $19 += 1 while rpm high ($AC < $1B), trigger down, gear < 3; $19
     * reaching $80 = engine blown and beep_timer $8F; otherwise $19 = 0.  $8F10 = box HPOS
     * ($40 shown, 0 hidden): $40 always while not over-revving, toggled by frame_ctr bit1 while. */
    y = 0x40;
    if (!(ZP(0x19) & 0x80)) {
        x = 0;
        if (ZP(0xAC) < 0x1Bu && fire && ZP(0x1F) < 3u) {
            if (!(ZP(0x02) & 0x02u)) y = 0;
            x = ZP(0x19);
            if (!(x & 0x80)) {
                x++;
                if (x & 0x80) ZP(0x03) = 0x8F;          /* $19 was $7F: engine blown beep */
            }
        }
        ZP(0x19) = x;
    }
    g_8F10 = y;

    /* $A8FB: $BB22 = $54 - rpm $AC (0 while pushing $1B bit7); rpm digits = BCD of
     * 2 x min($BB22, $31), tens / units * 8. */
    t = (uint8_t)(0x54 - ZP(0xAC));
    if (ZP(0x1B) & 0x80) t = 0;
    g_BB22 = t;
    x = (t >= 0x31u) ? 0x31u : t;
    t = gb_T8C26[x];
    gb_dv_rpm0 = (uint8_t)((t >> 1) & 0x78u);
    gb_dv_rpm1 = (uint8_t)((t << 3) & 0x78u);

    /* $A929 fuel_burn: player game, not at the pump ($20 bit6), speed != 0 (NES user rule),
     * every 32 frames: fuel_sub $1D -= $54 - min($AC, $40); borrow -> fuel -1 unless 0 or the
     * radar hold ($17 bit6).  No burn while pushing ($1B bit7). */
    if ((ZP(0x5C) & 0x80) && !(ZP(0x20) & 0x40) && ZP(0x5F) != 0 && !(ZP(0x02) & 0x1Fu)) {
        t = (ZP(0xAC) >= 0x41u) ? 0x40u : ZP(0xAC);
        if (!(ZP(0x1B) & 0x80)) {
            t = (uint8_t)(0x54 - t);
            if (ZP(0x1D) >= t) {
                ZP(0x1D) = (uint8_t)(ZP(0x1D) - t);
            } else {
                ZP(0x1D) = (uint8_t)(ZP(0x1D) - t);
                if (ZP(0x23) != 0 && !(ZP(0x17) & 0x40)) ZP(0x23)--;
            }
        }
    }

    /* $A95F low-fuel glyphs: fuel < 8, player game, frame_ctr bit3 clear. */
    gb_dv_lowfuel = 0;
    if ((ZP(0x5C) & 0x80) && ZP(0x23) < 8u && !(ZP(0x02) & 0x08u)) gb_dv_lowfuel = 1;

    /* $A97D radar light: $C2 while radar ($17 bit7) and frame_ctr bit1. */
    g_8F15 = 0;
    if ((ZP(0x17) & 0x80) && (ZP(0x02) & 0x02u)) g_8F15 = 0xC2;

    gb_dv_blink = (g_8F10 == 0x40u) ? 1 : 0;
}

void gb_dials_tail(void)
{
    uint8_t a, x, t, tenths, units_h, tens;

    if (!(ZP(0x2F) & 0x80)) return;                      /* DS_PARITY frames only */
    if (ZP(0x5C) & 0x80) {                              /* $BA5A timer digits, player game only */
        gb_dv_timer0 = (uint8_t)((ZP(0x38) >> 1) & 0x78u);
        gb_dv_timer1 = (uint8_t)((ZP(0x38) << 3) & 0x78u);
        gb_dv_timer2 = (uint8_t)((ZP(0x37) >> 1) & 0x78u);
        gb_dv_timer3 = (uint8_t)((ZP(0x37) << 3) & 0x78u);
    }

    /* $BA90 odometer: rolling strip offsets of tenths, units, tens, hundreds; the next digit
     * rolls by tab_8C62[tenths] when the lower one is 9 (not on the map frame, $3E bit7). */
    tenths = (uint8_t)(ZP(0x39) & 0x0Fu);
    gb_dv_odo3 = (uint8_t)(gb_T8C58[ZP(0x6C) >> 4] + (uint8_t)(tenths << 3));
    units_h = (uint8_t)(ZP(0x39) & 0xF0u);
    gb_dv_odo2 = (uint8_t)((uint8_t)(units_h >> 1) + gb_T8C62[tenths]);
    tens = (uint8_t)(ZP(0x3A) & 0x0Fu);
    a = (uint8_t)(tens << 3);
    if (!(ZP(0x3E) & 0x80) && units_h == 0x90u) a = (uint8_t)(a + gb_T8C62[tenths]);
    gb_dv_odo1 = a;
    a = (uint8_t)((ZP(0x3A) & 0xF0u) >> 1);
    if (!(ZP(0x3E) & 0x80) && tens == 0x09u && units_h == 0x90u) a = (uint8_t)(a + gb_T8C62[tenths]);
    gb_dv_odo0 = a;

    /* $BB21 rpm needle: target = $BB22 >> 1 (0 while pushing), +-1 per update, drawn <= $24. */
    a = g_BB22;
    a >>= 1;
    if (ZP(0x1B) & 0x80) a = 0;
    if (a != g_BB4F) {
        if (a > g_BB4F) g_BB4F++;
        else g_BB4F--;
    }
    gb_dv_rpm = (g_BB4F >= 0x24u) ? 0x24u : g_BB4F;

    /* $BB5C mph needle: target = (speed >> 2) + $1A mod $2C, one step the short way (split at
     * $16); position kept in $BBAB and normalized to 0..$2B after a step. */
    a = (uint8_t)((ZP(0x5F) >> 2) + 0x1Au);
    if (a >= 0x2Cu) a = (uint8_t)(a - 0x2Cu);
    if (a != g_BBAB) {
        uint8_t inc;
        if (a > g_BBAB) {
            inc = !(a >= 0x16u && g_BBAB < 0x16u);
        } else {
            inc = (a < 0x16u && g_BBAB >= 0x16u);
        }
        if (inc) {
            g_BBAB++;
        } else {
            g_BBAB--;
            if (g_BBAB & 0x80) g_BBAB = 0x2B;
        }
        if (g_BBAB >= 0x2Cu) g_BBAB = (uint8_t)(g_BBAB - 0x2Cu);
    }
    gb_dv_mph = g_BBAB;

    /* $BBC9 mph digits: hundreds = speed div $32, tens/units = BCD of 2 x the rest. */
    x = 0;
    t = ZP(0x5F);
    if (t >= 0x32u) {
        t = (uint8_t)(t - 0x32u);
        x++;
        if (t >= 0x32u) {
            t = (uint8_t)(t - 0x32u);
            x++;
        }
    }
    gb_dv_mph0 = (uint8_t)(x << 3);
    a = gb_T8C26[t];
    gb_dv_mph1 = (uint8_t)((a >> 1) & 0x78u);
    gb_dv_mph2 = (uint8_t)((a << 3) & 0x78u);
}
