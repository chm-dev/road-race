/*
 * traffic.c - GB/GBC port of the Atari road objects / traffic logic (see traffic.h).
 *
 * Literal transcription of tools/atari_traffic_model.py:
 *   object_step(m, rnd)   $AC77-$AEDF  -> gb_traffic_object_step() + helpers
 *   odd_pass / _project   $AF85-$B176  -> gb_road_geometry_odd() in road.c (projection + _b0fe + _hide)
 *   roadside_step(m, rnd) $B280-$B30E  -> gb_traffic_roadside_step()
 * and the NES traffic.s routines the model omits:
 *   _tr_hazard_attr       $B55B-$B562  -> gb_traffic_hazard_attr()
 *   _tr_leg               leg start    -> gb_traffic_leg()
 *   _tr_random / _tr_seed              -> gb_random() / gb_random_seed()
 *
 * COMPOSITION WITH road.c (the NES _rd_curve / _rd_road_step sequence)
 * ---------------------------------------------------------------
 * The model's object_step includes the $AD0D "$60 -= $A7" of curve_dist_step and reports its carry
 * as info["curve_c"] for curve_step; road.c's gb_road_curve_step() performs the same subtraction
 * itself ($60 -= 2*$5F) and branches on the borrow.  To compose without subtracting twice,
 * gb_traffic_object_step() does everything the model's object_step does EXCEPT the $60 write
 * (it still writes $A7, $FC, $A8, $61, the shift/spawn state and $09).  The caller then runs
 * gb_road_curve_step(), like the NES _rd_curve_sequence:
 *
 *     gb_traffic_object_step();              // $AC77-$AEDF (police_hold, $C2/$79, $A7/$FC/$A8, $61,
 *                                            //   objects/spawn, $09 band pointer)
 *     if (!ZP(0x5D)) gb_road_curve_step();   // $ACFF/$AEE0-$AF49: $60 -= 2*$5F, $5E/$6A/$34
 *     ... scene_colours / renderer ...
 *     if odd: gb_road_geometry_odd();        // $AF85-$B176 (+projection at X == $C0; road.c)
 *             gb_car_x(porta);               // $B177-$B1D8 (speed.c)
 *             ZP(0x09)--;                    // $B1D9 odd DEC band_tab_ptr (as the NES _rd_road_step)
 *             gb_road_markings();
 *             gb_traffic_hazard_attr();      // $B55B (odd, after projection; live check)
 *     else:   gb_road_geometry();            // $AF85-$B176 even/full pass
 *             gb_car_x(porta);
 *             gb_road_accumulate();
 *             gb_traffic_roadside_step();    // $B280-$B30E
 *     gb_traffic_leg() + gb_random_seed() at reset / leg start.
 *
 * On tune frames ($5D != 0) the Atari/NES jump at $ACFC ($ACFA -> drive_tail), so the curve step,
 * geometry, car x, markings and roadside step are skipped; the model's object_step returns after
 * $C2/$79 (and police_hold is part of object_step as in the model).
 *
 * NOT PORTED (display-only or other modules): the $B29E PMG missile-row clear $0B9C-$0BB8
 * (renderer/OAM), roadside placement $B30F-$B3C8 (renderer/integration, with gb_pump_entry),
 * the $B173-$B1DE car-x tail ($3F/$27/$A8/$AB/$C4, speed.c gb_car_x; odd $09-- in the caller),
 * the 16-entry band table page $1400 (tables_road.c gb_T1400; trace p09 == image on all 4,938
 * frames, verified by tools/gb_host_traffic.py).
 *
 * Host check: tests/host_gb_traffic.ps1 / tools/gb_host_traffic.py.
 */
#pragma bank 9
#include "state.h"
#include "traffic.h"
#include "tables_road.h"

/* ------------------------------------------------------------------------- RANDOM (shared LFSR)
 * NES _tr_random: 16-bit Galois LFSR, state lo/hi, 8 shifts per read, feedback $39 when bit15
 * (hi bit7) shifts out, returns the low byte; _tr_seed: lo=$E1 hi=$AC (state $ACE1), period 65535.
 * One generator shared by $AD83, sub_83EF, $B2D5 and $B2F7 (as POKEY's counter on the Atari). */
static uint8_t lfsr_lo = 0xE1;
static uint8_t lfsr_hi = 0xAC;

/* host-test injection queue (never filled by the game) */
static uint8_t inj_buf[GB_RANDOM_INJ_MAX];
static uint8_t inj_head;
static uint8_t inj_count;

void gb_random_seed(void) GB_BANKED
{
    lfsr_lo = 0xE1;
    lfsr_hi = 0xAC;
}

void gb_random_inject_reset(void)
{
    inj_head = 0;
    inj_count = 0;
}

void gb_random_inject_byte(uint8_t b)
{
    if (inj_count < GB_RANDOM_INJ_MAX) {
        uint8_t at = (uint8_t)(inj_head + inj_count);
        if (at >= GB_RANDOM_INJ_MAX) at = (uint8_t)(at - GB_RANDOM_INJ_MAX);
        inj_buf[at] = b;
        inj_count++;
    }
}

uint8_t gb_random_inject_left(void)
{
    return inj_count;
}

uint8_t gb_random(void)
{
    uint8_t lo, hi, i, carry;

    if (inj_count) {
        uint8_t v = inj_buf[inj_head];
        inj_head++;
        if (inj_head >= GB_RANDOM_INJ_MAX) inj_head = 0;
        inj_count--;
        return v;
    }
    lo = lfsr_lo;
    hi = lfsr_hi;
    for (i = 0; i < 8; i++) {
        carry = (uint8_t)(hi >> 7);
        hi = (uint8_t)((hi << 1) | (lo >> 7));
        lo = (uint8_t)(lo << 1);
        if (carry) lo ^= 0x39;
    }
    lfsr_lo = lo;
    lfsr_hi = hi;
    return lo;
}

/* ------------------------------------------------------------------------- hazard table read
 * Model: hz_tab = ($ADD3 | $ADD4<<8) + Y; a = m[hz_tab].  The only addresses the code stores are
 * tab_93BE ($7C), tab_93C5 ($95) at the leg start and the steering/construction tables:
 * $9548 + (lo - $48) (construction, ADD4 = $95) or $9748 + (lo - $48) (steering, ADD4 = $97). */
static uint8_t traffic_hazard_byte(uint8_t yy)
{
    uint8_t idx = (uint8_t)(g_ADD3 - 0x48 + yy);
    if (g_ADD4 == 0x97) return gb_T9748[idx];
    return gb_T9548[idx];
}

/* sub_83EF: tab_9127[RANDOM & 3] = gb_T9116[$11 + (r & 3)] */
static uint8_t traffic_sub_83ef(void)
{
    return gb_T9116[0x11 + (uint8_t)(gb_random() & 3)];
}

/* ------------------------------------------------------------------------- object step $AC77-$AEDF
 * Model object_step() minus the $60 -= $A7 line (owned by gb_road_curve_step, see header). */
void gb_traffic_object_step(void)
{
    uint8_t a, c, r, x;

    /* ---- police_hold $AC77 ---- */
    if ((ZP(0x15) & 0x80) && ZP(0x63)) {
        ZP(0x1F) = 0;
        ZP(0x5F) = 0;
        ZP(0x76) = 0;
        if (ZP(0x16) == 0xFF) {                       /* $ACA1 release */
            ZP(0x16) = 0;
            ZP(0x15) = 0;
            ZP(0x17) = 1;
            ZP(0x11) = 5;
            ZP(0x76) = 0x3A;
        } else {
            uint8_t msk = (ZP(0x15) & 0x40) ? 3 : 1;
            if (!(ZP(0x02) & msk)) ZP(0x16) = (uint8_t)(ZP(0x16) + 1);
        }
    } else if (!(ZP(0x5C) & 0x80) || ZP(0x5D) || !ZP(0x23) || ZP(0x1B)) {
        ZP(0x17) &= 0x3F;                             /* $ACB4-$ACCD */
    } else if (ZP(0x16)) {
        ZP(0x16) = (uint8_t)(ZP(0x16) - 1);
    } else if (ZP(0x17) & 0x80) {
        ZP(0x17) |= 0x40;
    }
    /* ---- $ACDD: $FC = $A8 = 0, count $C2 = non-zero $62-$68, $79 = (tod >> 2) & $0F ---- */
    ZP(0xFC) = 0;
    ZP(0xA8) = 0;
    {
        uint8_t n = (uint8_t)((ZP(0x62) != 0) + (ZP(0x63) != 0) + (ZP(0x64) != 0)
                              + (ZP(0x65) != 0) + (ZP(0x66) != 0) + (ZP(0x67) != 0)
                              + (ZP(0x68) != 0));
        ZP(0x79) = (uint8_t)((ZP(0x75) >> 2) & 0x0F);  /* $ACED hour_update */
        ZP(0xC2) = n;
    }
    if (ZP(0x5D)) return;                             /* $ACFC JMP drive_tail: tune */
    if (ZP(0x2F) & 0x80) {                            /* curve_dist_step $ACFF (odd) */
        ZP(0xA7) = (uint8_t)(ZP(0x5F) << 1);
        ZP(0xFC) = (uint8_t)(ZP(0x5F) - ZP(0x76));
        ZP(0xA8) = (uint8_t)(ZP(0xFC) << 1);
        /* $60 -= $A7 is done by gb_road_curve_step() */
    }
    /* ---- $AD19: $61 -= $A8 (carry = borrow) ---- */
    {
        uint8_t a61 = ZP(0x61);
        uint8_t a8v = ZP(0xA8);
        ZP(0x61) = (uint8_t)(a61 - a8v);
        c = (uint8_t)(a61 >= a8v);
    }
    if (ZP(0xFC) & 0x80) {                            /* traffic faster: $AD21 */
        if (!c) goto band_ptr;                        /* borrow: no shift */
        for (x = 6; x > 0; x--) {                     /* objects one band away, new at band 0 */
            ZP(0x62 + x) = ZP(0x61 + x);
            ZP(0x4C + x) = ZP(0x4B + x);
        }
    } else {                                          /* player faster: $AD39 */
        if (c) goto band_ptr;
        a = (uint8_t)(ZP(0x62) & 0xFE);
        if (a == 0x1E || (ZP(0x00) < 4 && a == 0x56)) {  /* police_alongside $AD51 */
            if ((ZP(0x1B) & 0xC0) || ZP(0x5F) < 0x23 || ZP(0x5F) >= 0x78) {
                ZP(0x17) = 1;                         /* $AD74 chase over */
            } else if (ZP(0x17) & 0xFE) {
                ZP(0x15) |= 0x80;                     /* police stop */
                g_BDB6 = 0xB8;                        /* VBI police lights */
            }
        }
        for (x = 0; x < 6; x++) {                     /* objects one band closer, new at band 6 */
            ZP(0x62 + x) = ZP(0x63 + x);
            ZP(0x4C + x) = ZP(0x4D + x);
        }
    }
    /* ---- $AD83 spawn ---- */
    r = gb_random();
    x = ZP(0x32);                                     /* road_hazard -> density cap afterwards */
    if (x == 0) {                                     /* $ADE5 traffic speed $76 / cap */
        if (ZP(0x17) & 0x80) {
            a = 0x1B;                                 /* radar on */
        } else {
            uint8_t cls = gb_T9643[ZP(0x3D)];         /* city_limit_class */
            if (!(cls & 0x80)) {
                cls = (uint8_t)(cls + gb_T9673[8 + ZP(0x79)]);      /* + hour_limit_adj[$79] */
                if (cls & 0x80) cls = 0;
            }
            x = (uint8_t)(cls & 0x7F);
            if (ZP(0x34) & 0x80) x++;                 /* last 130 miles: +1 */
            a = (uint8_t)(0x4A - gb_T9673[x]);        /* $4A - limit_sub[class] */
        }
        ZP(0x76) = a;
    } else if (x < 3) {                               /* $ADD8: cap 1 (condemned) / 0 (rain), speed 0 */
        x = (x == 1) ? 1 : 0;
        ZP(0x76) = 0;
    } else {                                          /* hazard legs: steering / construction tables */
        if (x == 3) {                                 /* $ADA8 STEERING TEST */
            if (!ZP(0x34)) ZP(0x5E) = 0;
            g_ADD3 = gb_T93B7[3];                     /* $93B7+3 = $93BA = $48 */
            g_ADD4 = gb_T93B7[7 + 3];                 /* $93BE+3 = $93C1 = $97 */
        } else if (r >= 0xFC) {                       /* construction table switch */
            uint8_t yy = (uint8_t)(r & 7);
            if (yy >= 6) yy = (uint8_t)(yy - 4);
            g_ADD3 = gb_T93B7[4 + yy];                /* $93BB+Y */
            g_ADD4 = gb_T93B7[11 + yy];               /* $93C2+Y */
        }
        {
            uint8_t yy = (uint8_t)(ZP(0x24) - 1);     /* $ADBE: table index counts down */
            if (yy & 0x80) yy = (x == 3) ? 0x13 : 4;
            ZP(0x24) = yy;
            ZP(0x76) = 0;
            a = traffic_hazard_byte(yy);
        }
        goto aea3;
    }
    /* ---- $AE0E radar_trigger ---- */
    if (!(ZP(0x17) & 0x80) && !(ZP(0x17) & 1) && ZP(0x30) < 0x0D && ZP(0x23) >= 5
        && !ZP(0x32) && !(ZP(0xFC) & 0x80) && !ZP(0xC2)) {
        ZP(0x16) = 0xFF;
        ZP(0x17) |= 0x81;
    }
    /* ---- $AE37 gates and near / far spawn ---- */
    a = r;
    if (x < ZP(0xC2)) goto ae81;                      /* density cap */
    {
        uint8_t hb = ZP(0x5B);
        if (ZP(0x75) >= 0xE0 && !(hb & 0x40)) goto ae81;
        if (hb & 0x80) goto ae81;
        a = (uint8_t)((a & 0xE1) | 0x16);
        if (ZP(0xFC) & 0x80) {                        /* $AE4C near spawn (band 0) */
            if (!(ZP(0x15) & 0x80) && (ZP(0x17) & 0xC0)) goto ae81;
            if (ZP(0x63)) goto ae81;
            a = (uint8_t)((a & 0xFE) | ((ZP(0x26) >= ZP(0x3F)) ? 1 : 0));
            ZP(0x62) = a;                             /* side bit0 = road_x >= car_x */
            a = traffic_sub_83ef();
            if (ZP(0x15) & 0x80) {                    /* police stop */
                if (ZP(0x5F)) goto ae81;
                ZP(0x62) = (uint8_t)((ZP(0x62) & 1) | 0x1E);   /* police car */
                a = 0x9B;
            }
            ZP(0x4C) = a;
            goto band_ptr;
        }
        if ((a & 0x80) && !(hb & 3)) a &= 0xEF;       /* $AE95 far: clear type bit4 */
    }
aea3:
    /* ---- $AEA3 far spawn (band 6) ---- */
    if (ZP(0x15) & 0x80) goto ae81;
    if (ZP(0x17) & 0x80) {
        if (!(ZP(0x17) & 0x40)) goto ae81;
        if (ZP(0xC2)) goto band_ptr;                  /* police car waits until no objects */
        ZP(0x68) = (uint8_t)((a & 1) | 0x1E);
        ZP(0x52) = 0x9B;
        goto band_ptr;
    }
    ZP(0x68) = a;
    if ((a & 0x10) || ZP(0x00) >= 4) {
        a = traffic_sub_83ef();
    } else {
        a = 0x9B;
    }
    ZP(0x52) = a;
    goto band_ptr;
ae81:
    /* ---- $AE81 no object ---- */
    if (ZP(0xFC) & 0x80) {
        ZP(0x62) = 0;
        ZP(0x4C) = 0x9B;
    } else {
        ZP(0x68) = 0;
        ZP(0x52) = 0x9B;
    }
band_ptr:
    /* ---- $AED2 band pointer (odd frames) ---- */
    if (ZP(0x2F) & 0x80) {
        ZP(0x09) = (uint8_t)(((ZP(0x61) >> 1) & 0x78) + 0x5C);
    }
}

/* (The odd-frame projection $B07F-$B170 is part of the geometry pass and lives in road.c's
 * gb_road_geometry_odd(), so road.c has no link dependency on traffic.c.) */

/* ------------------------------------------------------------------------- roadside step $B280-$B30E
 * Model roadside_step().  The status of the new roadside object is $21 (type), $22 (colour),
 * g_9F58/g_9F59 (SIZEM table).  The PMG missile-row clear $0B9C-$0BB8 is display-only (not here);
 * placement $B30F-$B3C8 is the renderer/integration's. */
void gb_traffic_roadside_step(void)
{
    uint8_t a, c, y, r;

    if (ZP(0x5D)) return;
    ZP(0xA4) = (uint8_t)(ZP(0x5F) << 1);
    ZP(0x2C) = gb_sbc(ZP(0x2C), ZP(0xA4), 1, &c);
    if (c) return;
    ZP(0x6B) = (uint8_t)(ZP(0x6B) - 1);
    if ((ZP(0x6B) & 7) != 7) return;
    ZP(0x6B) = (uint8_t)(ZP(0x6B) - 1);
    ZP(0x7B) ^= 0xFF;
    if (ZP(0x20) & 0x80) {                            /* $B285 gas station due */
        a = (uint8_t)((ZP(0x20) & 1) ^ 1);
        ZP(0x20) = a;
        ZP(0x7B) = (uint8_t)((ZP(0x7B) >> 1) | ((a & 1) << 7));
        y = 2;
    } else {                                          /* $B2C1 roadside_pick */
        if (ZP(0x3D) < 6) ZP(0xA8) = 0xF8;
        else if (ZP(0x3D) < 12) ZP(0xA8) = 0xFC;
        else ZP(0xA8) = 0xFE;
        r = gb_random();
        if (ZP(0x00) >= 4 && r >= ZP(0xA8)) {
            y = 0;
        } else if (r < 0x10) {
            y = 1;
        } else {
            y = (uint8_t)(ZP(0x30) - 6);
        }
    }
    ZP(0x21) = y;
    a = gb_T9116[y];                                  /* roadside colour [type] */
    if (y == 3) a = (uint8_t)((gb_random() & 0xF0) | 0x08);
    if (ZP(0x00) < 4) a = 4;                          /* night */
    ZP(0x22) = a;
    a = gb_T10F6[y];                                  /* SIZEM table [$21] */
    g_9F58 = a;
    g_9F59 = a;
}

/* ------------------------------------------------------------------------- $B55B-$B562 hazard attr
 * Odd frames after the projection, on hazard legs ($32 != 0): every object attribute $4C-$52 =
 * tab_91C5[$32] ($9F/$9D; docs/STAGE5_TRAFFIC_LIVE.md finding 1 via sub_9227). */
void gb_traffic_hazard_attr(void)
{
    uint8_t x, a;

    x = ZP(0x32);
    if (!x) return;
    a = gb_T91C5[x];
    for (x = 0; x < 7; x++) ZP(0x4C + x) = a;
}

/* ------------------------------------------------------------------------- leg start (NES _tr_leg)
 * sub_8000 object part / map_start_drive: $16=$17=0, $6B=$2C=$24=0, $62-$68=0, g_BDB6=$C2 (VBI
 * police lights), g_ADD3=$7C/g_ADD4=$95 (tab_93BE/93C5 = construction table lo/hi), $11=$10. */
void gb_traffic_leg(void) GB_BANKED
{
    uint8_t x;

    ZP(0x16) = 0;
    ZP(0x17) = 0;
    ZP(0x6B) = 0;
    ZP(0x2C) = 0;
    ZP(0x24) = 0;
    for (x = 0; x < 7; x++) ZP(0x62 + x) = 0;
    g_BDB6 = 0xC2;
    g_ADD3 = gb_T93B7[7];                             /* tab_93BE = $7C */
    g_ADD4 = gb_T93B7[14];                            /* tab_93C5 = $95 */
    ZP(0x11) = 0x10;
}
