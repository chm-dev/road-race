/*
 * flow.c - model-exact port of tools/nes_flow_model.py and the Atari flow routines it models.
 * See flow.h for the reference and the API overview.
 *
 * Every routine below is a literal port of the corresponding Python model function (same order of
 * reads/writes, same decimal arithmetic, same wrap-around quirks); the host check
 * tests/host_gb_flow.ps1 compares the C state byte for byte with the model on seeded vectors.
 */
#pragma bank 10
#include <string.h>

#include "state.h"
#include "flow.h"
#include "tables_flow.h"

/* ---- module state (see flow.h) ---- */
uint8_t g_flow_status_idx;
uint8_t g_flow_place;
uint8_t g_flow_visited[4];
uint8_t g_flow_final_action;

/* =====================================================================================================
 * BCD primitives: NMOS 6502 decimal ADC/SBC (Bruce Clark's algorithm, as in nes_flow_model.py)
 * ===================================================================================================== */
uint8_t gb_dec_adc(uint8_t a, uint8_t b, uint8_t c, uint8_t *carry)
{
    uint8_t al;
    uint16_t s;
    al = (uint8_t)((a & 0x0F) + (b & 0x0F) + c);
    if (al >= 0x0A) {
        al = (uint8_t)(((al + 0x06) & 0x0F) + 0x10);
    }
    s = (uint16_t)(a & 0xF0) + (uint16_t)(b & 0xF0) + al;
    if (s >= 0xA0) {
        s += 0x60;
    }
    *carry = (uint8_t)(s >= 0x100);
    return (uint8_t)s;
}

uint8_t gb_dec_sbc(uint8_t a, uint8_t b, uint8_t c, uint8_t *carry)
{
    int binres;
    int al;
    int res;
    binres = (int)a - (int)b - (1 - (int)c);
    al = (int)(a & 0x0F) - (int)(b & 0x0F) - (1 - (int)c);
    res = binres;
    if (binres < 0) {
        res -= 0x60;
    }
    if (al < 0) {
        res -= 0x06;
    }
    *carry = (uint8_t)(binres >= 0);
    return (uint8_t)res;
}

uint8_t gb_bcd_bin(uint8_t v)
{
    return (uint8_t)(((v >> 4) * 10u) + (v & 0x0Fu));
}

uint8_t gb_bin_bcd(uint8_t v)
{
    return (uint8_t)(((v / 10u) << 4) | (v % 10u));
}

/* =====================================================================================================
 * status text
 * ===================================================================================================== */
const uint8_t *gb_flow_status_text(uint8_t index)
{
    if (index >= GB_STATUS_N) {
        return gb_flow_status_raw[0];
    }
    return gb_flow_status_raw[index];
}

const char *gb_flow_status_ascii(uint8_t index)
{
    if (index >= GB_STATUS_N) {
        return gb_text_status[0];
    }
    return gb_text_status[index];
}

uint8_t gb_set_status_line(uint8_t index)
{
    uint8_t i;
    const uint8_t *src;
    src = gb_flow_status_text(index);
    for (i = 0; i < 32; i++) {
        g_flow_status_line[i] = src[i];
    }
    return 0xFF;                        /* the copy loop leaves Y = $FF */
}

/* =====================================================================================================
 * timers
 * ===================================================================================================== */
uint8_t gb_timer_is_zero(void)
{
    return (uint8_t)((ZP(0x37) | ZP(0x38)) == 0);
}

uint8_t gb_et_cap_reached(void)
{
    return (uint8_t)(ZP(0x73) == 0x59 && ZP(0x72) == 0x99 && ZP(0x71) == 0x09);
}

void gb_timer_tick(void)
{
    uint8_t c;
    uint8_t lo;
    uint8_t hi;
    lo = gb_dec_sbc(ZP(0x37), 1, 1, &c);
    ZP(0x37) = lo;
    if (c == 0) {
        ZP(0x37) = 0x59;
    }
    hi = gb_dec_sbc(ZP(0x38), 0, c, &c);
    ZP(0x38) = hi;
}

void gb_timer_out(void)
{
    ZP(0x5C) = 0;
    ZP(0x5D) = 1;
    ZP(0x38) = 1;
    g_flow_7564 = 0x36;
    gb_set_status_line(5);
    g_flow_status_idx = 5;
}

void gb_game_over_status(void)
{
    ZP(0x5C) = 0;
    gb_set_status_line(6);
    g_flow_status_idx = 6;
}

/* =====================================================================================================
 * average mph ($848F): BCD repeated subtraction on the copy $A7-$AC; quotient $BD:$BE
 * ===================================================================================================== */
uint8_t gb_avg_mph(void)
{
    uint8_t x;
    uint8_t c;
    uint8_t a7;
    uint8_t c2;
    for (x = 5; x != 0xFF; x--) {       /* X = 5..0 as at $A69E */
        ZP(0xA7 + x) = ZP(0x6E + x);
    }
    ZP(0xAC) = gb_T40A6[ZP(0xAC)];      /* LDY $AC; LDA tab_40A6,Y; STA $AC */
    ZP(0xBD) = 0;
    ZP(0xBE) = 0;
    ZP(0xAD) = 0;
    if (ZP(0xAA) == 0 && ZP(0xAB) == 0 && ZP(0xAC) == 0) {
        return 0;                       /* divisor 0: the 6502 loop never ends */
    }
    for (;;) {
        ZP(0xAD) = gb_dec_sbc(ZP(0xAD), ZP(0xAC), 1, &c);
        ZP(0xA9) = gb_dec_sbc(ZP(0xA9), ZP(0xAB), c, &c);
        ZP(0xA8) = gb_dec_sbc(ZP(0xA8), ZP(0xAA), c, &c);
        if (c == 0) {
            a7 = gb_dec_sbc(ZP(0xA7), 0, c, &c2);
            if (c2 == 0) {
                break;
            }
            ZP(0xA7) = a7;
        }
        ZP(0xBE) = gb_dec_adc(ZP(0xBE), 1, 0, &c);
        ZP(0xBD) = gb_dec_adc(ZP(0xBD), 0, c, &c);
    }
    return 1;
}

/* =====================================================================================================
 * leg end ($A66D)
 * ===================================================================================================== */
uint8_t gb_leg_end(uint8_t hooks)
{
    uint8_t c;
    uint8_t ret;
    ZP(0xA3) = ZP(0x38);
    ZP(0xA2) = ZP(0x37);
    ZP(0x70) = gb_dec_adc(ZP(0xF4), ZP(0x70), 0, &c);
    ZP(0x6F) = gb_dec_adc(ZP(0xF3), ZP(0x6F), c, &c);
    ZP(0x6E) = gb_dec_adc(ZP(0x6E), 0, c, &c);
    ret = 0;
    if (ZP(0x5C) & 0x80) {
        ZP(0x3C) = ZP(0x3D);
        ZP(0xB7) = (uint8_t)((ZP(0xB7) >> 1) | 0x80);   /* SEC; ROR $B7 */
        if (hooks & GB_LEG_HOOK_MARK) {
            gb_map_mark_leg(ZP(0x3D));
        }
        ret |= GB_LEG_RET_MARKED;
    }
    if (ZP(0x5C) & 0x80) {
        ret |= GB_LEG_RET_PLAYER;
    }
    ZP(0x3E) = (uint8_t)((ZP(0x3E) >> 1) | 0x80);       /* SEC; ROR mode */
    if (hooks & GB_LEG_HOOK_SUB8000) {
        gb_sub_8000_state();
    }
    if (gb_avg_mph()) {
        g_flow_mph[0] = (uint8_t)((ZP(0xBD) & 0x0F) | 0x10);   /* $0913 = BD low */
        g_flow_mph[1] = (uint8_t)((ZP(0xBE) >> 4) | 0x10);     /* $0914 = BE high */
        g_flow_mph[2] = (uint8_t)((ZP(0xBE) & 0x0F) | 0x10);   /* $0915 = BE low */
        ret |= GB_LEG_RET_AVG;
    }
    return ret;
}

/* =====================================================================================================
 * race end check ($B945)
 * ===================================================================================================== */
uint8_t gb_race_end_check(void)
{
    uint8_t game_over;
    uint8_t x;
    uint8_t y;
    uint8_t i;
    game_over = 0;
    y = 0;
    x = 0;
    if ((uint8_t)(ZP(0x35) << 1) != 0) {
        if (ZP(0x3C) == ZP(0x36)) {
            x = ZP(0x3C);
            game_over = 1;
        }
    } else {
        if (ZP(0x36) >= 0x33) {
            x = 0x1A;
            game_over = 1;
        }
    }
    if (!game_over) {
        x = ZP(0x3D);
        y = gb_T94AD[x];
        if (y == 0) {
            game_over = 1;
            x = ZP(0x3D);
        }
    }
    if (game_over) {
        gb_game_over_status();
        y = 0xFF;
    }
    ZP(0xC6) = y;
    ZP(0xB1) = gb_T95AD[x];
    ZP(0xCB) = gb_T9516[x];
    for (i = 0; i < 13; i++) {
        g_flow_to_text[i] = gb_flow_city_codes[x][i];
    }
    /* the 5 marker bytes written at ($CC:$CB) are display-only and not stored here */
    return game_over;
}

/* =====================================================================================================
 * standings
 * ===================================================================================================== */
void gb_standings_select_route(uint8_t route)
{
    uint8_t page;
    page = (uint8_t)(0x7B + route);
    ZP(0x9E) = page;
    ZP(0xA8) = page;
    ZP(0xAA) = page;
    ZP(0xAE) = 0;
    ZP(0xAF) = 0;
}

uint8_t gb_standings_rank(uint8_t route)
{
    uint8_t row;
    uint8_t k;
    uint16_t base;
    uint8_t et[3];
    const uint8_t *page;
    if (route < 1 || route > 4) {
        return 10;
    }
    page = g_stand_records[route - 1];
    et[0] = ZP(0x71);
    et[1] = ZP(0x72);
    et[2] = ZP(0x73);
    for (row = 0; row < 10; row++) {
        base = (uint16_t)gb_T96C0[row] + 5u;
        for (k = 0; k < 3; k++) {
            if (et[k] < page[base + k]) {
                return row;
            }
            if (et[k] > page[base + k]) {
                break;
            }
        }
    }
    return 10;
}

void gb_standings_insert(uint8_t route, uint8_t row)
{
    uint8_t y;
    uint8_t k;
    uint8_t top;
    uint16_t src;
    uint16_t dst;
    uint16_t rec;
    uint8_t *page;
    if (route < 1 || route > 4 || row >= 10) {
        return;
    }
    page = g_stand_records[route - 1];
    if (row < 9) {
        top = gb_T96AD[row];
        src = (uint16_t)25u * row;
        dst = (uint16_t)25u * (row + 1u);
        for (y = top; ; y--) {
            page[dst + y] = page[src + y];
            if (y == 0) {
                break;
            }
        }
    }
    rec = (uint16_t)25u * row;
    for (k = 0; k < 6; k++) {
        page[rec + 19u + k] = ZP(0x6E + k);
    }
    for (k = 0; k < 19; k++) {
        page[rec + k] = 0x80;
    }
}

uint8_t gb_final_standings_check(void)
{
    uint8_t i;
    uint8_t row;
    if (g_flow_msg < 0x7A) {
        g_flow_final_action = GB_FINAL_WAIT;
        return GB_FINAL_WAIT;
    }
    if (g_flow_status_line[0] == 0x32) {            /* 'R' RACE COMPLETED */
        for (i = 5; i != 0xFF; i--) {
            g_flow_block[i] = g_flow_et_text[i];
        }
        gb_standings_select_route(g_flow_route);
        row = gb_standings_rank(g_flow_route);
        ZP(0xAE) = row;
        g_flow_stand_flag = (uint8_t)((g_flow_stand_flag >> 1) | 0x80);
        g_flow_final_action = GB_FINAL_COMPLETED;
        return GB_FINAL_COMPLETED;
    }
    if (g_flow_status_line[2] == 0x29) {            /* 'I' DISQUALIFIED */
        gb_standings_select_route(g_flow_route);
        for (i = 11; i != 0xFF; i--) {
            g_flow_block[i] = gb_T8CF0[i];
        }
        ZP(0xAE) = 10;
        g_flow_stand_flag = (uint8_t)((g_flow_stand_flag >> 1) | 0x80);
        g_flow_final_action = GB_FINAL_DISQUALIFIED;
        return GB_FINAL_DISQUALIFIED;
    }
    g_flow_final_action = GB_FINAL_NONE;
    return GB_FINAL_NONE;
}

/* =====================================================================================================
 * map destination write ($B8A7-$B929)
 * ===================================================================================================== */
void gb_leg_miles_for(uint8_t x, uint8_t *hi, uint8_t *lo)
{
    uint8_t t;
    t = gb_T86E1[x];
    *hi = (uint8_t)(t >> 4);
    *lo = (uint8_t)(((t << 4) & 0xF0) | (gb_T87C8[x] >> 4));
}

void gb_leg_timer_load(uint8_t x, uint8_t carry_min, uint8_t carry_hours,
                       uint8_t *minutes, uint8_t *hours)
{
    uint8_t a;
    uint8_t c;
    uint8_t c2;
    uint8_t a7;
    uint8_t a2;
    uint8_t y;
    a = gb_dec_adc(gb_T87E8[x], carry_min, 0, &c);
    if (c) {                            /* B913: SBC #$60 with the carry from the ADC */
        a = gb_dec_sbc(a, 0x60, 1, &c);
        c = 1;
        y = a;
    } else {                            /* B918: STA $A7; SEC; SBC #$60 */
        a7 = a;
        a2 = gb_dec_sbc(a, 0x60, 1, &c2);
        if (c2) {
            y = a2;
            c = 1;
        } else {
            y = a7;
            c = 0;
        }
    }
    *hours = gb_dec_adc(gb_T87D8[x], carry_hours, c, &c);
    *minutes = y;
}

uint8_t gb_map_select_dest(uint8_t porta)
{
    uint8_t a;
    uint8_t y;
    uint8_t row;
    if (ZP(0x3C) >= 25) {
        return 0;                       /* the Atari leg tables cover cities 0-24 only */
    }
    uint8_t x;
    uint8_t hi;
    uint8_t lo;
    uint8_t minutes;
    uint8_t hours;
    a = (uint8_t)(porta | ZP(0x35));
    a = (uint8_t)(a & 0x0F);
    a = (uint8_t)(a & ZP(0x5C));
    for (y = 7; ; y--) {
        if (gb_T910E[y] == a) {
            break;
        }
        if (y == 0) {
            return 0;
        }
    }
    row = (uint8_t)(gb_T86C8[ZP(0x3C)] + y);
    ZP(0xAD) = (uint8_t)(gb_T8600[row] & 0x1F);
    ZP(0x3D) = ZP(0xAD);
    ZP(0x32) = (uint8_t)(gb_T8600[row] >> 5);
    if (ZP(0x32)) {
        ZP(0xA9) = (uint8_t)(ZP(0x32) + 9);
    } else {
        ZP(0xA9) = 0;
    }
    ZP(0xA8) = gb_T8700[row];
    x = (uint8_t)(ZP(0xA8) & 0x0F);
    ZP(0x3A) = gb_T86E1[x];
    ZP(0x39) = gb_T87C8[x];
    gb_leg_miles_for(x, &hi, &lo);
    ZP(0xF3) = hi;
    ZP(0xF4) = lo;
    gb_leg_timer_load(x, ZP(0xA2), ZP(0xA3), &minutes, &hours);
    ZP(0x37) = minutes;
    ZP(0x38) = hours;
    return 1;
}

uint8_t gb_status_index(void)
{
    uint8_t t;
    if (ZP(0xA9)) {
        return ZP(0xA9);
    }
    t = (uint8_t)(ZP(0xA8) >> 4);
    return (uint8_t)(t >= 5 ? t + 3 : 0);
}

/* =====================================================================================================
 * map marks (visited mask) / map scroll / tune
 * ===================================================================================================== */
uint8_t gb_city_visited(uint8_t city)
{
    if (city >= 25) {
        return 0;
    }
    return (uint8_t)((g_flow_visited[city >> 3] >> (city & 7)) & 1);
}

void gb_visited_clear(void)
{
    g_flow_visited[0] = 0;
    g_flow_visited[1] = 0;
    g_flow_visited[2] = 0;
    g_flow_visited[3] = 0;
}

void gb_map_mark_leg(uint8_t y)
{
    uint8_t mark;
    uint8_t c;
    uint8_t was;
    uint8_t last;
    mark = (uint8_t)(ZP(0xB7) & 0x80);
    if (mark) {
        c = (y >= 25) ? 0 : y;          /* cities 25/26 alias city 0 in tab_93FA/tab_9415 */
        was = gb_city_visited(c);
        g_flow_visited[c >> 3] |= (uint8_t)(1u << (c & 7));
        if (!was && ZP(0x35) == 0) {
            ZP(0x36)++;
        }
        return;
    }
    last = (y >= 25) ? 24 : y;
    for (c = 0; c <= last; c++) {
        g_flow_visited[c >> 3] &= (uint8_t)~(1u << (c & 7));
    }
}

void gb_map_scroll(void)
{
    uint8_t v;
    if (ZP(0x02) & 7) {
        return;
    }
    v = (uint8_t)(g_flow_msg + 2);
    g_flow_msg = (v >= 0xD4) ? 0x5D : v;
}

uint8_t gb_tune_step(void)
{
    uint8_t player;
    uint8_t y;
    ZP(0x14)--;
    if (ZP(0x14) & 0x80) {
        player = (uint8_t)(ZP(0x5C) & 0x80);
        ZP(0x14) = player ? 2 : 7;
        y = (uint8_t)(ZP(0x5D) + 1);
        if (y == (player ? 0x60 : 0x22)) {
            y = 0;
        }
        ZP(0x5D) = y;
    }
    return (uint8_t)(ZP(0x5D) == 0);
}

/* =====================================================================================================
 * new game ($A3BE-$A41C + screen_enter $A250) and the map-entry state writes (sub_8000)
 * ===================================================================================================== */
void gb_sub_8000_state(void)
{
    static const uint8_t zeros[] = {
        0x15, 0x16, 0x17, 0x1F, 0x6B, 0x2C, 0x24, 0x29, 0x34, 0x5D, 0x5F, 0x69, 0xC9, 0x1C
    };
    uint8_t i;
    uint8_t x;
    for (i = 0; i < (uint8_t)sizeof(zeros); i++) {
        ZP(zeros[i]) = 0;
    }
    for (x = 0; x < 7; x++) {
        ZP(0x62 + x) = 0;
    }
    ZP(0x6C) = 0x90;
    ZP(0x20) &= 0x9F;
    g_flow_msg = 0x5D;
    g_flow_mph[0] = 0x10;
    g_flow_mph[1] = 0x10;
    g_flow_mph[2] = 0x10;
    ZP(0x42) = gb_T90FE[ZP(0x79)];
    ZP(0xCC) = 0x0E;
    ZP(0xB2) = 0x88;
}

void gb_new_game(uint8_t route)
{
    static const uint8_t zeros[] = { 0x1B, 0x1A, 0x19, 0x20, 0x34, 0xA2, 0xA3 };
    uint8_t x;
    uint8_t a;
    if (route < 1 || route > 4) {
        route = 1;
    }
    ZP(0x03) = 2;
    ZP(0xBA) = 0x14;
    for (x = 0x14; x != 0xFF; x--) {    /* $5F-$73 */
        ZP(0x5F + x) = 0;
    }
    ZP(0x5C) = 0xFF;
    for (x = 0; x < (uint8_t)sizeof(zeros); x++) {
        ZP(zeros[x]) = 0;
    }
    ZP(0x74) = 0xFF;
    ZP(0x75) = (uint8_t)(ZP(0x79) << 2);
    gb_set_status_line(1);
    g_flow_status_idx = 1;
    ZP(0x3E) = (uint8_t)((ZP(0x3E) >> 1) | 0x80);
    for (x = 0x4D; x != 0xFF; x--) {    /* sub_7BC1: map text cells $09A4-$09F0 */
        g_flow_maptext[x] = 0x0E;
    }
    g_flow_route = route;
    if (route == 4) {
        a = 0;
        ZP(0x35) = 0;
    } else {
        a = gb_T1075[route];
        ZP(0x35) = 4;
    }
    ZP(0x3C) = a;
    ZP(0x36) = gb_T107A[route];
    ZP(0xB7) >>= 1;                     /* CLC / ROR: unmark all */
    gb_map_mark_leg(0x18);
    ZP(0xB7) = (uint8_t)((ZP(0xB7) >> 1) | 0x80);   /* SEC / ROR: mark the start city */
    gb_map_mark_leg(ZP(0x3C));
    gb_sub_8000_state();
    ZP(0x0A) = 0x14;
    ZP(0x5A) = 0x78;
    ZP(0x76) = 0x24;
    ZP(0x37) = 0x24;
    ZP(0x23) = 0x2A;
}

uint8_t gb_from_city(void)
{
    uint8_t x;
    x = ZP(0x3C);
    if ((uint8_t)(ZP(0x35) << 1) != 0) {
        if (x == ZP(0x36)) {
            x = gb_T1075[g_flow_route];
        }
    } else if (ZP(0x36) >= 0x34) {
        x = gb_T1075[g_flow_route];
    }
    return x;
}

void gb_city_text(uint8_t city, uint8_t out[13])
{
    uint8_t i;
    if (city >= 27) {
        city = 0;
    }
    for (i = 0; i < 13; i++) {
        out[i] = gb_flow_city_codes[city][i];
    }
}

void gb_from_text_update(void)
{
    gb_city_text(gb_from_city(), g_flow_from_text);
}

/* =====================================================================================================
 * field_place_tbd ($84CE) and sub_8496 ($8496): the BCD repeated subtraction
 * ===================================================================================================== */
static uint8_t fp_route;
static uint8_t fp_rank;
static uint8_t fp_k;
static uint8_t fp_idx;
static uint8_t fp_c0;
static uint8_t fp_c1;
static uint8_t fp_bd;
static uint8_t fp_be;
static uint8_t fp_a7;
static uint8_t fp_a8;
static uint8_t fp_a9;

static void fp_sub_8496(void)
{
    uint8_t c;
    uint8_t a7;
    uint8_t c2;
    ZP(0xBD) = 0;
    ZP(0xBE) = 0;
    ZP(0xAD) = 0;
    for (;;) {
        ZP(0xAD) = gb_dec_sbc(ZP(0xAD), ZP(0xAC), 1, &c);
        ZP(0xA9) = gb_dec_sbc(ZP(0xA9), ZP(0xAB), c, &c);
        ZP(0xA8) = gb_dec_sbc(ZP(0xA8), ZP(0xAA), c, &c);
        if (c == 0) {
            a7 = gb_dec_sbc(ZP(0xA7), 0, c, &c2);
            if (c2 == 0) {
                break;
            }
            ZP(0xA7) = a7;
        }
        ZP(0xBE) = gb_dec_adc(ZP(0xBE), 1, 0, &c);
        ZP(0xBD) = gb_dec_adc(ZP(0xBD), 0, c, &c);
    }
}

uint8_t gb_field_place(void)
{
    uint8_t c;
    uint8_t c2;
    uint16_t rec;
    uint8_t thr_hi;
    uint8_t thr_lo;
    const uint8_t *page;
    const uint8_t *chk;
    fp_route = g_flow_route;
    fp_rank = 1;
    ZP(0xAA) = ZP(0x71);
    ZP(0xAB) = ZP(0x72);
    ZP(0xAC) = ZP(0x73);
    if (fp_route < 4) {
        if (fp_route < 1) {
            return 1;
        }
        page = g_stand_records[fp_route - 1];
        chk = gb_Tcheckpoints[fp_route - 1];
        for (fp_k = 0; fp_k < 10; fp_k++) {
            rec = (uint16_t)(19u + 25u * fp_k);
            fp_c0 = chk[ZP(0x3C)];
            fp_c1 = chk[ZP(0x3C) + 25];
            fp_a9 = gb_dec_sbc(page[rec + 2], fp_c1, 1, &c);
            fp_a8 = gb_dec_sbc(page[rec + 1], fp_c0, c, &c);
            if (c) {
                fp_a7 = page[rec];
            } else {
                fp_a7 = gb_dec_sbc(page[rec], 0, 0, &c2);
                if (!c2) {
                    fp_rank++;
                    continue;
                }
            }
            ZP(0xA7) = fp_a7;
            ZP(0xA8) = fp_a8;
            ZP(0xA9) = fp_a9;
            ZP(0xAC) = gb_T40A6[ZP(0xAC)];      /* LDY $AC; LDA tab_40A6,Y; STA $AC */
            if (ZP(0xAA) == 0 && ZP(0xAB) == 0 && ZP(0xAC) == 0) {
                fp_bd = 0;
                fp_be = 0;
            } else {
                fp_sub_8496();
                fp_bd = ZP(0xBD);
                fp_be = ZP(0xBE);
            }
            fp_idx = (uint8_t)(gb_T8C21[fp_route] + fp_rank - 1);
            thr_hi = gb_T7458[fp_idx];
            thr_lo = gb_T7480[fp_idx];
            if (fp_bd < thr_hi || (fp_bd == thr_hi && fp_be <= thr_lo)) {
                fp_rank++;
                continue;
            }
            return fp_rank;
        }
        return 11;
    }
    /* Tour (route 4) */
    if (ZP(0x71) != 0 && ZP(0x72) >= 0x41) {
        return 11;
    }
    ZP(0xAB) = gb_flow_T8C26[ZP(0x36) - 0x1A];
    ZP(0xAA) = 0;
    ZP(0xAC) = 0;
    ZP(0xA7) = ZP(0x71);
    ZP(0xA8) = ZP(0x72);
    ZP(0xA9) = ZP(0x73);
    if (ZP(0xAB) == 0) {
        fp_bd = 0;
        fp_be = 0;
    } else {
        fp_sub_8496();
        fp_bd = ZP(0xBD);
        fp_be = ZP(0xBE);
    }
    ZP(0xAB) = gb_T8C3F[0];
    for (fp_k = 0; fp_k < 10; fp_k++) {
        rec = (uint16_t)(22u + 25u * fp_k);
        page = g_stand_records[3];
        ZP(0xA7) = page[rec];
        ZP(0xA8) = page[rec + 1];
        ZP(0xA9) = page[rec + 2];
        ZP(0xAA) = 0;
        ZP(0xAC) = 0;
        fp_sub_8496();
        if (ZP(0xBD) < fp_bd || (ZP(0xBD) == fp_bd && ZP(0xBE) <= fp_be)) {
            fp_rank++;
            continue;
        }
        return fp_rank;
    }
    return 11;
}

/* =====================================================================================================
 * ET text / ET clock / tod
 * ===================================================================================================== */
void gb_et_format(void)
{
    g_flow_et_text[0] = gb_T9904[ZP(0x71) & 0x0F];
    g_flow_et_text[1] = gb_T9904[ZP(0x72) >> 4];
    g_flow_et_text[2] = gb_T9904[ZP(0x72) & 0x0F];
    g_flow_et_text[3] = 0x9A;           /* map_frame $B7DD: the ':' cell */
    g_flow_et_text[4] = gb_T9904[ZP(0x73) >> 4];
    g_flow_et_text[5] = gb_T9904[ZP(0x73) & 0x0F];
}

void gb_et_tick(void)
{
    uint8_t a;
    uint8_t c;
    a = gb_dec_adc(ZP(0x73), 1, 0, &c);
    if (a >= 0x60) {
        ZP(0x73) = 0;
        c = 1;
    } else {
        ZP(0x73) = a;
        c = 0;
    }
    a = gb_dec_adc(ZP(0x72), 0, c, &c);
    ZP(0x72) = a;
    a = gb_dec_adc(ZP(0x71), 0, c, &c);
    ZP(0x71) = a;
}

void gb_tod_tick(void)
{
    uint8_t d;
    ZP(0x18)--;
    d = ZP(0x18);
    if (d & 0x80) {
        ZP(0x18) = 3;
        if (ZP(0x74) == 0) {
            ZP(0x74) = 0xFF;
            if ((ZP(0x75) & 0x3F) == 0) {
                ZP(0x75) = 0x3F;
            } else {
                if ((ZP(0x75) & 0x3F) == 0x24) {
                    ZP(0x75) = (uint8_t)(ZP(0x75) - 0x0C);
                }
                ZP(0x75)--;
            }
        } else {
            ZP(0x74)--;
        }
    }
    ZP(0x79) = (uint8_t)((ZP(0x75) >> 2) & 0x0F);
}

/* =====================================================================================================
 * standings records / name commit / glyph conversion
 * ===================================================================================================== */
void gb_standings_reset(void)
{
    uint8_t r;
    for (r = 0; r < 4; r++) {
        memcpy(g_stand_records[r], gb_flow_stand_default[r], 250);
    }
}

void gb_flow_init(void)
{
    uint8_t i;
    gb_standings_reset();
    g_flow_msg = 0;
    g_flow_stand_flag = 0;
    for (i = 0; i < 12; i++) {
        g_flow_block[i] = 0;
    }
    for (i = 0; i < 6; i++) {
        g_flow_et_text[i] = 0;
    }
    for (i = 0; i < 3; i++) {
        g_flow_mph[i] = 0;
    }
    for (i = 0; i < 13; i++) {
        g_flow_from_text[i] = 0;
        g_flow_to_text[i] = 0;
    }
    for (i = 0; i < 32; i++) {
        g_flow_status_line[i] = 0;
    }
    for (i = 0; i < 0x4D; i++) {
        g_flow_maptext[i] = 0;
    }
    g_flow_route = 1;
    g_flow_7564 = 0;
    gb_visited_clear();
    g_flow_status_idx = 0;
    g_flow_place = 0;
    g_flow_final_action = GB_FINAL_NONE;
}

const uint8_t *gb_stand_record(uint8_t route, uint8_t row)
{
    if (route < 1 || route > 4 || row >= 10) {
        return g_stand_records[0];
    }
    return &g_stand_records[route - 1][25 * row];
}

const uint8_t *gb_stand_default_record(uint8_t route, uint8_t row)
{
    if (route < 1 || route > 4 || row >= 10) {
        return gb_flow_stand_default[0];
    }
    return &gb_flow_stand_default[route - 1][25 * row];
}

uint8_t gb_glyph_from_internal(uint8_t b)
{
    char ch;
    uint8_t i;
    b &= 0x7F;
    ch = (b < 0x40) ? (char)(b + 0x20) : (char)b;
    for (i = 0; gb_text_name_chars[i] != 0; i++) {
        if (gb_text_name_chars[i] == ch) {
            return i;
        }
    }
    return 0;
}

uint8_t gb_internal_from_glyph(uint8_t g)
{
    char ch;
    if (g >= 46) {
        return 0;
    }
    ch = gb_text_name_chars[g];
    if (ch >= 'a' && ch <= 'z') {
        return (uint8_t)ch;             /* lowercase is its own internal code */
    }
    return (uint8_t)(ch - 0x20);
}

void gb_stand_name_commit(uint8_t route, uint8_t row, const uint8_t cells[21])
{
    uint8_t i;
    uint8_t d;
    uint16_t rec;
    uint8_t *page;
    if (route < 1 || route > 4 || row >= 10) {
        return;
    }
    page = g_stand_records[route - 1];
    rec = (uint16_t)25u * row;
    for (i = 0; i < 17; i++) {
        page[rec + i] = gb_internal_from_glyph(cells[i]);
    }
    d = cells[17];
    page[rec + 17] = (uint8_t)((((d >= 27 && d <= 36) ? d - 27 : 0) << 4) |
                               ((cells[18] >= 27 && cells[18] <= 36) ? cells[18] - 27 : 0));
    d = cells[19];
    page[rec + 18] = (uint8_t)((((d >= 27 && d <= 36) ? d - 27 : 0) << 4) |
                               ((cells[20] >= 27 && cells[20] <= 36) ? cells[20] - 27 : 0));
}

/* =====================================================================================================
 * text accessors (renderer)
 * ===================================================================================================== */
const char *gb_text_city_name(uint8_t city)
{
    if (city >= 27) {
        return gb_text_city[0];
    }
    return gb_text_city[city];
}

const char *gb_text_status_line(uint8_t index)
{
    if (index >= GB_STATUS_N) {
        return gb_text_status[0];
    }
    return gb_text_status[index];
}

const char *gb_text_message(uint8_t index)
{
    if (index >= 16) {
        return gb_text_msg[0];
    }
    return gb_text_msg[index];
}

const char *gb_text_message_trim(uint8_t index)
{
    if (index >= 16) {
        return gb_text_msg_trim[0];
    }
    return gb_text_msg_trim[index];
}

const char *gb_text_route_name(uint8_t route)
{
    if (route < 1 || route > 4) {
        return gb_text_route[0];
    }
    return gb_text_route[route - 1];
}

const char *gb_text_name_charset(void)
{
    return gb_text_name_chars;
}
