/*
 * host_drive.c - host (x86) differential harness for the GB/GBC driving HUD modules:
 *   src/gb/game/steer.c   (gb_steer_input)
 *   src/gb/game/city.c    (gb_city_step, gb_city_colours, gb_horizon_w0)
 *   src/gb/game/dials.c   (gb_dials_every, gb_dials_tail, gb_distance_step)
 *   src/gb/game/message.c (gb_msg_select)
 *
 * Vector file (tools/gb_host_drive.py): header 'GBD1' + uint32 count, then records:
 *   kind, zp[256], hr[5] (g_BB22, g_BB4F, g_BBAB, g_8F10, g_8F15), hzlo, hzhi, kind inputs, expected
 *   kind 0 steer   inputs: porta, demo           expected: zp[256] hr[5] hzlo hzhi
 *   kind 1 city    inputs: demo                  expected: zp[256] hr[5] hzlo hzhi
 *   kind 2 colour  inputs: pf0, pf1, pf2         expected: pf0, pf1, pf2
 *   kind 3 every   inputs: fire                  expected: zp[256] hr[5] hzlo hzhi disp[4]
 *                  disp = blink, lowfuel, rpm0, rpm1
 *   kind 4 tail    inputs: none                  expected: zp[256] hr[5] hzlo hzhi disp[13]
 *                  disp = rpm, mph, timer0..3, odo0..3, mph0..2
 *   kind 5 message inputs: demo                  expected: index
 *   kind 6 distance inputs: none                 expected: zp[256] hr[5] hzlo hzhi
 *   kind 7 w0      inputs: none                  expected: w0 lo, hi
 * Every function's whole output state is compared; exit 1 on any mismatch.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "state.h"
#include "steer.h"
#include "city.h"
#include "dials.h"
#include "message.h"

static unsigned char zin[256], hin[5];
static unsigned long bad_count = 0, shown = 0;

static int rd(FILE *f, void *b, size_t n) { return fread(b, 1, n, f) == n; }

static void set_state(const unsigned char *zp, const unsigned char *hr, unsigned char lo, unsigned char hi)
{
    memcpy(g_zp, zp, 256);
    g_BB22 = hr[0]; g_BB4F = hr[1]; g_BBAB = hr[2]; g_8F10 = hr[3]; g_8F15 = hr[4];
    g_hzlo = lo; g_hzhi = hi;
}

static void get_state(unsigned char *o)
{
    memcpy(o, g_zp, 256);
    o[256] = g_BB22; o[257] = g_BB4F; o[258] = g_BBAB; o[259] = g_8F10; o[260] = g_8F15;
    o[261] = g_hzlo; o[262] = g_hzhi;
}

static void zero_display(void)
{
    gb_dv_rpm = 0; gb_dv_mph = 0; gb_dv_blink = 0; gb_dv_lowfuel = 0;
    gb_dv_rpm0 = 0; gb_dv_rpm1 = 0; gb_dv_mph0 = 0; gb_dv_mph1 = 0; gb_dv_mph2 = 0;
    gb_dv_odo0 = 0; gb_dv_odo1 = 0; gb_dv_odo2 = 0; gb_dv_odo3 = 0;
    gb_dv_timer0 = 0; gb_dv_timer1 = 0; gb_dv_timer2 = 0; gb_dv_timer3 = 0;
}

static void disp_every(unsigned char *o)
{
    o[0] = gb_dv_blink; o[1] = gb_dv_lowfuel; o[2] = gb_dv_rpm0; o[3] = gb_dv_rpm1;
}

static void disp_tail(unsigned char *o)
{
    o[0] = gb_dv_rpm; o[1] = gb_dv_mph;
    o[2] = gb_dv_timer0; o[3] = gb_dv_timer1; o[4] = gb_dv_timer2; o[5] = gb_dv_timer3;
    o[6] = gb_dv_odo0; o[7] = gb_dv_odo1; o[8] = gb_dv_odo2; o[9] = gb_dv_odo3;
    o[10] = gb_dv_mph0; o[11] = gb_dv_mph1; o[12] = gb_dv_mph2;
}

static void mismatch(unsigned long idx, unsigned kind, const unsigned char *exp, const unsigned char *got,
                     unsigned n, const char *what)
{
    unsigned k;
    bad_count++;
    if (shown < 12) {
        shown++;
        printf("MISMATCH kind %u vector %lu:", kind, idx);
        for (k = 0; k < n; k++)
            if (got[k] != exp[k]) printf(" %s[%u]=%02X(want %02X)", what, k, got[k], exp[k]);
        printf("\n");
    }
}

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4], kind, hz[2], in[3], exp[300], got[300], got2[3], exp2[3];
    unsigned long count = 0, i;

    if (argc != 2) { fprintf(stderr, "usage: host_drive VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (!rd(f, magic, 4) || memcmp(magic, "GBD1", 4) != 0) { fprintf(stderr, "bad magic\n"); fclose(f); return 2; }
    if (!rd(f, b, 4)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    for (i = 0; i < count; i++) {
        if (!rd(f, &kind, 1)) { fprintf(stderr, "truncated at %lu\n", i); fclose(f); return 2; }
        if (!rd(f, zin, 256) || !rd(f, hin, 5) || !rd(f, hz, 2)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
        zero_display();
        set_state(zin, hin, hz[0], hz[1]);
        switch (kind) {
        case 0: {                                   /* steer: porta, demo */
            if (!rd(f, in, 2) || !rd(f, exp, 263)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            gb_steer_input(in[0], in[1]);
            get_state(got);
            if (memcmp(got, exp, 263) != 0) mismatch(i, kind, exp, got, 263, "state");
            break;
        }
        case 1: {                                   /* city: demo */
            if (!rd(f, in, 1) || !rd(f, exp, 263)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            gb_city_step(in[0]);
            get_state(got);
            if (memcmp(got, exp, 263) != 0) mismatch(i, kind, exp, got, 263, "state");
            break;
        }
        case 2: {                                   /* city colours: pf0,pf1,pf2 */
            if (!rd(f, in, 3) || !rd(f, exp2, 3)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            got2[0] = in[0]; got2[1] = in[1]; got2[2] = in[2];
            gb_city_colours(&got2[0], &got2[1], &got2[2]);
            if (memcmp(got2, exp2, 3) != 0) mismatch(i, kind, exp2, got2, 3, "pf");
            break;
        }
        case 3: {                                   /* dials every: fire */
            if (!rd(f, in, 1) || !rd(f, exp, 267)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            gb_dials_every(in[0]);
            get_state(got);
            disp_every(got + 263);
            if (memcmp(got, exp, 267) != 0) mismatch(i, kind, exp, got, 267, "state");
            break;
        }
        case 4: {                                   /* dials tail */
            if (!rd(f, exp, 276)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            gb_dials_tail();
            get_state(got);
            disp_tail(got + 263);
            if (memcmp(got, exp, 276) != 0) mismatch(i, kind, exp, got, 276, "state");
            break;
        }
        case 5: {                                   /* message: demo */
            if (!rd(f, in, 1) || !rd(f, exp, 1)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            got[0] = gb_msg_select(in[0]);
            if (got[0] != exp[0]) mismatch(i, kind, exp, got, 1, "idx");
            break;
        }
        case 6: {                                   /* distance step */
            if (!rd(f, exp, 263)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            gb_distance_step();
            get_state(got);
            if (memcmp(got, exp, 263) != 0) mismatch(i, kind, exp, got, 263, "state");
            break;
        }
        case 7: {                                   /* horizon w0 */
            uint16_t w;
            if (!rd(f, exp, 2)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            w = gb_horizon_w0();
            got[0] = (unsigned char)w; got[1] = (unsigned char)(w >> 8);
            if (memcmp(got, exp, 2) != 0) mismatch(i, kind, exp, got, 2, "w0");
            break;
        }
        default:
            fprintf(stderr, "bad kind %u at %lu\n", kind, i); fclose(f); return 2;
        }
    }
    fclose(f);
    printf("drive host check: %lu vectors, %lu differ\n", count, bad_count);
    return bad_count ? 1 : 0;
}
