/*
 * host_frame.c - host (x86) differential harness for the GB/GBC driving-frame composition
 * (src/gb/game/drive_frame.c: gb_drive_frame_logic + gb_drive_scene_colours).
 *
 * The composite is compared byte-exact against the NES _rd_frame drive portion (src/nes/
 * road_live.s) run in the host 6502 interpreter by tools/gb_host_frame.py.  This C program has
 * two modes:
 *   host_frame emit  FRAME_IN.bin  FRAME_OUT.bin   load each input vector, compute the collision
 *                                                  latches (gb_coll_latches on the frame-start
 *                                                  state), run gb_drive_frame_logic and write the
 *                                                  post-frame state.  tools/gb_host_frame.py then
 *                                                  runs the NES reference (feeding it the latches)
 *                                                  and compares; it writes FRAME_VEC.bin.
 *   host_frame check FRAME_VEC.bin                 re-run every vector and compare the post state
 *                                                  with the expected record (exit 1 on mismatch).
 *   host_frame skip  FRAME_IN.bin                  sanity: the composite must never write the
 *                                                  caller-owned bytes $02, $2F and g_map_pend
 *                                                  (the platform increments/toggles these); run on
 *                                                  every input, exit 1 if any of them changes.
 *
 * Input record (FRAME_IN, 301 bytes, little endian):
 *   porta, fire, demo, map_pend g_map_pend,
 *   hr[12]  hzlo, hzhi, g_BB22, g_BB4F, g_BBAB, g_8F10, g_8F15, g_BDB6, g_ADD3, g_ADD4, g_9F58, g_9F59
 *   spr[4]  g_spr_rs_dst, g_spr_r172, g_spr_wheel_y, g_spr_blink
 *   zp[256]
 *   snd[8]  g_snd_pk[0..7]
 *   dv[17]  gb_dv_rpm, mph, blink, lowfuel, rpm0, rpm1, mph0, mph1, mph2, odo0..3, timer0..3
 * Output record (FRAME_OUT, 299 bytes):
 *   latch[2] ZP(0x0F), ZP(0x10) of gb_coll_latches() on the frame-start state
 *   zp[256], hr[12], spr[4], snd[8], dv[17] after gb_drive_frame_logic()
 * A check vector is the 301-byte input followed by the 299-byte expected output.
 */
#include <stdio.h>
#include <string.h>

#include "state.h"
#include "drive_frame.h"
#include "dials.h"
#include "collide.h"
#include "race.h"
#include "map.h"
#include "sprites.h"
#include "sound_state.h"
#include "traffic.h"

#define NHR 12
#define NSPR 4
#define NSND 8
#define NDV 17
#define IN_LEN (4 + NHR + NSPR + 256 + NSND + NDV)
#define OUT_LEN (2 + 256 + NHR + NSPR + NSND + NDV)

static int rd(FILE *f, void *b, size_t n) { return fread(b, 1, n, f) == n; }

static void load_common(const unsigned char *in, unsigned char *porta, unsigned char *fire,
                        unsigned char *demo)
{
    const unsigned char *p = in;
    *porta = *p++; *fire = *p++; *demo = *p++; g_map_pend = *p++;
    g_hzlo = *p++; g_hzhi = *p++; g_BB22 = *p++; g_BB4F = *p++; g_BBAB = *p++; g_8F10 = *p++;
    g_8F15 = *p++; g_BDB6 = *p++; g_ADD3 = *p++; g_ADD4 = *p++; g_9F58 = *p++; g_9F59 = *p++;
    g_spr_rs_dst = *p++; g_spr_r172 = *p++; g_spr_wheel_y = *p++; g_spr_blink = *p++;
    memcpy(g_zp, p, 256); p += 256;
    memcpy(g_snd_pk, p, NSND); p += NSND;
    gb_dv_rpm = p[0]; gb_dv_mph = p[1]; gb_dv_blink = p[2]; gb_dv_lowfuel = p[3];
    gb_dv_rpm0 = p[4]; gb_dv_rpm1 = p[5]; gb_dv_mph0 = p[6]; gb_dv_mph1 = p[7]; gb_dv_mph2 = p[8];
    gb_dv_odo0 = p[9]; gb_dv_odo1 = p[10]; gb_dv_odo2 = p[11]; gb_dv_odo3 = p[12];
    gb_dv_timer0 = p[13]; gb_dv_timer1 = p[14]; gb_dv_timer2 = p[15]; gb_dv_timer3 = p[16];
}

static void store_state(unsigned char *o)
{
    unsigned char *p = o + 2;
    memcpy(p, g_zp, 256); p += 256;
    *p++ = g_hzlo; *p++ = g_hzhi; *p++ = g_BB22; *p++ = g_BB4F; *p++ = g_BBAB; *p++ = g_8F10;
    *p++ = g_8F15; *p++ = g_BDB6; *p++ = g_ADD3; *p++ = g_ADD4; *p++ = g_9F58; *p++ = g_9F59;
    *p++ = g_spr_rs_dst; *p++ = g_spr_r172; *p++ = g_spr_wheel_y; *p++ = g_spr_blink;
    memcpy(p, g_snd_pk, NSND); p += NSND;
    *p++ = gb_dv_rpm; *p++ = gb_dv_mph; *p++ = gb_dv_blink; *p++ = gb_dv_lowfuel;
    *p++ = gb_dv_rpm0; *p++ = gb_dv_rpm1; *p++ = gb_dv_mph0; *p++ = gb_dv_mph1; *p++ = gb_dv_mph2;
    *p++ = gb_dv_odo0; *p++ = gb_dv_odo1; *p++ = gb_dv_odo2; *p++ = gb_dv_odo3;
    *p++ = gb_dv_timer0; *p++ = gb_dv_timer1; *p++ = gb_dv_timer2; *p++ = gb_dv_timer3;
}

/* The latches of the frame-start state: gb_coll_latches() on the loaded state, then reload the
 * state (it only writes $0F/$10, but keep the composite's inputs exactly the vector's). */
static void latch_pre(unsigned char *latch)
{
    unsigned char zp[256];
    memcpy(zp, g_zp, 256);
    gb_coll_latches();
    latch[0] = g_zp[0x0F];
    latch[1] = g_zp[0x10];
    memcpy(g_zp, zp, 256);                          /* restore: $0F/$10 are not composite inputs */
}

static int read_count(FILE *f, unsigned long *count)
{
    unsigned char b[4];
    if (!rd(f, b, 4)) return 0;
    *count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) |
             ((unsigned long)b[3] << 24);
    return 1;
}

static const struct { unsigned char off; const char *name; } ZP_NAMES[] = {
    { 0x02, "$02 frame_ctr" }, { 0x11, "$11 input_hold" }, { 0x20, "$20 pump" }, { 0x2F, "$2F odd" },
    { 0x37, "$37 timer_lo" }, { 0x38, "$38 timer_hi" }, { 0x3E, "$3E mode" }, { 0x3F, "$3F car_x" },
    { 0x5D, "$5D tune" }, { 0x5F, "$5F speed" }, { 0x69, "$69 skid" }, { 0x09, "$09 band" },
    { 0x6D, "$6D view_x" }, { 0x1F, "$1F gear" }, { 0x23, "$23 fuel" }, { 0xA9, "$A9" }, { 0xAA, "$AA" }
};

static void report(unsigned long rec, const unsigned char *got, const unsigned char *exp)
{
    int i, k = 0;
    printf("MISMATCH vector %lu:", rec);
    for (i = 0; i < 256; i++) {
        if (got[2 + i] != exp[2 + i]) {
            if (k < 10) printf(" ZP[$%02X]=%02X(want %02X)", i, got[2 + i], exp[2 + i]);
            k++;
        }
    }
    if (k > 10) printf(" ... %d ZP bytes", k);
    k = 0;
    for (i = 0; i < NHR; i++) {
        if (got[2 + 256 + i] != exp[2 + 256 + i]) {
            if (k < 12) printf(" HR[%d]=%02X(want %02X)", i, got[2 + 256 + i], exp[2 + 256 + i]);
            k++;
        }
    }
    {
        int fields[3] = { NSPR, NSND, NDV };
        const char *fnames[3] = { "SPR", "SND", "DV" };
        int base = 2 + 256 + NHR, n, j;
        for (n = 0; n < 3; n++) {
            for (j = 0; j < fields[n]; j++) {
                if (got[base + j] != exp[base + j]) {
                    if (k < 20) printf(" %s[%d]=%02X(want %02X)", fnames[n], j, got[base + j], exp[base + j]);
                    k++;
                }
            }
            base += fields[n];
        }
    }
    printf("\n");
    for (i = 0; i < (int)(sizeof(ZP_NAMES) / sizeof(ZP_NAMES[0])); i++) {
        unsigned char a = ZP_NAMES[i].off;
        if (got[2 + a] != exp[2 + a]) printf("    %s: %02X -> %02X\n", ZP_NAMES[i].name, exp[2 + a], got[2 + a]);
    }
}

int main(int argc, char **argv)
{
    FILE *f, *fo;
    unsigned char in[IN_LEN], got[OUT_LEN], exp[OUT_LEN];
    unsigned long count, i, bad = 0, shown = 0, nchange = 0;

    if (argc == 4 && strcmp(argv[1], "emit") == 0) {
        if (!(f = fopen(argv[2], "rb"))) { perror(argv[2]); return 2; }
        if (!read_count(f, &count)) { fprintf(stderr, "bad header\n"); return 2; }
        if (!(fo = fopen(argv[3], "wb"))) { perror(argv[3]); return 2; }
        for (i = 0; i < count; i++) {
            unsigned char porta, fire, demo;
            if (!rd(f, in, IN_LEN)) { fprintf(stderr, "truncated input %lu\n", i); fclose(f); fclose(fo); return 2; }
            load_common(in, &porta, &fire, &demo);
            latch_pre(got);
            gb_random_seed();
            gb_drive_frame_logic(porta, fire, demo);
            store_state(got);
            if (fwrite(got, 1, OUT_LEN, fo) != OUT_LEN) { fprintf(stderr, "write failed\n"); return 2; }
        }
        fclose(f); fclose(fo);
        printf("emit: %lu vectors -> %s\n", count, argv[3]);
        return 0;
    }
    if (argc == 3 && strcmp(argv[1], "check") == 0) {
        if (!(f = fopen(argv[2], "rb"))) { perror(argv[2]); return 2; }
        if (!read_count(f, &count)) { fprintf(stderr, "bad header\n"); return 2; }
        for (i = 0; i < count; i++) {
            unsigned char porta, fire, demo;
            if (!rd(f, in, IN_LEN) || !rd(f, exp, OUT_LEN)) { fprintf(stderr, "truncated vector %lu\n", i); fclose(f); return 2; }
            load_common(in, &porta, &fire, &demo);
            latch_pre(got);
            gb_random_seed();
            gb_drive_frame_logic(porta, fire, demo);
            store_state(got);
            if (memcmp(got, exp, OUT_LEN) != 0) {
                bad++;
                if (shown < 12) { shown++; report(i, got, exp); }
            }
        }
        fclose(f);
        printf("check: %lu vectors, %lu mismatching\n", count, bad);
        return bad ? 1 : 0;
    }
    if (argc == 3 && strcmp(argv[1], "skip") == 0) {
        /* The composite must not write the caller-owned bytes $02 (frame counter, incremented by
         * the platform before the call), $2F (odd_frame, toggled by the platform) or g_map_pend
         * (the flow's map state); map frames may be skipped by the caller, so this file can be
         * any input set. */
        if (!(f = fopen(argv[2], "rb"))) { perror(argv[2]); return 2; }
        if (!read_count(f, &count)) { fprintf(stderr, "bad header\n"); return 2; }
        for (i = 0; i < count; i++) {
            unsigned char porta, fire, demo;
            unsigned char z02, z2f, mp;
            if (!rd(f, in, IN_LEN)) { fprintf(stderr, "truncated input %lu\n", i); fclose(f); return 2; }
            load_common(in, &porta, &fire, &demo);
            z02 = g_zp[0x02]; z2f = g_zp[0x2F]; mp = g_map_pend;
            gb_random_seed();
            gb_drive_frame_logic(porta, fire, demo);
            if (g_zp[0x02] != z02 || g_zp[0x2F] != z2f || g_map_pend != mp) {
                nchange++;
                if (nchange <= 10) printf("CALLER-BYTE vector %lu: $02 %02X->%02X $2F %02X->%02X map_pend %u->%u\n",
                                          i, z02, g_zp[0x02], z2f, g_zp[0x2F], mp, g_map_pend);
            }
        }
        fclose(f);
        printf("skip sanity: %lu vectors, %lu violations\n", count, nchange);
        return nchange ? 1 : 0;
    }
    fprintf(stderr, "usage: host_frame emit IN OUT | check VEC | skip IN\n");
    return 2;
}
