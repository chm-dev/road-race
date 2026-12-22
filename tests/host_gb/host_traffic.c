/*
 * host_traffic.c - host (x86) differential harness for src/gb/game/traffic.c and the odd-frame
 * geometry gb_road_geometry_odd in src/gb/game/road.c (plus gb_car_x from speed.c for the combined
 * odd pass).  Vectors are written by tools/gb_host_traffic.py from the validated Python models
 * (tools/atari_traffic_model.py, tools/road_model.py) on the real road traces and seeded random
 * states.  Exit 1 on any mismatch.
 *
 * Vector file (all integers little endian):
 *   header: 'GBT1' + uint32 record count
 *   each record starts with uint8 kind:
 *   0 RANDOM sequence: uint16 n, uint8 period_check, n expected bytes.
 *       gb_random_seed(); gb_random_inject_reset(); n reads must equal the expected bytes; if
 *       period_check, one more read must equal expected[0] (full 65,535 period wraps to the seed).
 *   1 RANDOM injection: uint8 n_inj, n_inj bytes, uint16 n_calls, uint8 exp_left, n_calls expected.
 *       gb_random_seed(); inject; gb_random() n_calls times must equal expected (injected bytes
 *       first, then the LFSR from the seed); gb_random_inject_left() == exp_left.
 *   2 object_step single: 256 in ZP, 4 injected bytes, init (g_ADD3,g_ADD4,g_BDB6),
 *       256 expected ZP, expected (g_ADD3,g_ADD4,g_BDB6), uint8 exp_left.
 *       gb_traffic_object_step(); all ZP except $60 compared ($60 is gb_road_curve_step's part).
 *   3 object_step + curve_step (combined, the NES _rd_curve order): 256 in ZP, 4 injected bytes,
 *       init (g_ADD3,g_ADD4,g_BDB6,g_hzhi), 256 expected ZP, expected (g_ADD3,g_ADD4,g_BDB6,g_hzhi),
 *       uint8 exp_left.  gb_traffic_object_step(); if (!ZP(0x5D)) gb_road_curve_step(); whole ZP.
 *   4 roadside_step: 256 in ZP, 4 injected bytes, init (g_9F58,g_9F59), 256 expected ZP,
 *       expected (g_9F58,g_9F59), uint8 exp_left.  gb_traffic_roadside_step(); whole ZP.
 *   5 odd geometry: 256 in ZP, 256 expected ZP.  gb_road_geometry_odd(); whole ZP
 *       (reference: odd_pass with the model's _car_x disabled = $AF85-$B176).
 *   6 odd geometry + car x + odd DEC $09: 256 in ZP, uint8 porta, 256 expected ZP.
 *       gb_road_geometry_odd(); gb_car_x(porta); if (ZP(0x2F) & 0x80) ZP(0x09)--; whole ZP except
 *       $27 (the model does not model the steering mask; reference = full odd_pass).
 *   7 hazard_attr: 256 in ZP, 256 expected ZP.  gb_traffic_hazard_attr(); whole ZP.
 *   8 leg start: 256 in ZP, init (g_ADD3,g_ADD4,g_BDB6), 256 expected ZP,
 *       expected (g_ADD3,g_ADD4,g_BDB6).  gb_traffic_leg(); whole ZP.
 *   9 odd geometry with a crafted band table (the dead $B0FE X >= $19 early exit): 256 in ZP,
 *       256 band-table bytes, 256 expected ZP.  gb_road_band_override = the table; geometry odd.
 *  10 odd geometry (crafted band table) + car x + odd DEC $09: as 9 + porta, expected ZP ($27 skipped).
 */
#include <stdio.h>
#include <string.h>

#include "state.h"
#include "traffic.h"
#include "road.h"
#include "speed.h"

static int rd(FILE *f, void *b, size_t n) { return fread(b, 1, n, f) == n; }

static unsigned long bad;
static unsigned long shown;

static void dump_zp(const char *what, unsigned long rec, const unsigned char *got,
                    const unsigned char *exp, int skip27)
{
    int k, n = 0;
    if (shown >= 16) return;
    shown++;
    printf("MISMATCH %s record %lu: ", what, rec);
    for (k = 0; k < 256 && n < 10; k++) {
        if (skip27 && k == 0x27) continue;
        if (got[k] != exp[k]) {
            printf("$%02X=%02X(want %02X) ", k, got[k], exp[k]);
            n++;
        }
    }
    printf("\n");
}

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4];
    unsigned long count, i;
    unsigned char in[256], exp[256], inj[4];
    static unsigned char bandbuf[256];

    if (argc != 2) { fprintf(stderr, "usage: host_traffic VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (!rd(f, magic, 4) || memcmp(magic, "GBT1", 4) != 0) { fprintf(stderr, "bad magic\n"); fclose(f); return 2; }
    if (!rd(f, b, 4)) { fprintf(stderr, "truncated header\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    for (i = 0; i < count; i++) {
        unsigned char kind;
        if (!rd(f, &kind, 1)) { fprintf(stderr, "truncated at %lu\n", i); fclose(f); return 2; }
        if (kind == 0) {
            unsigned char nb[2], pc;
            unsigned n, k;
            unsigned char first = 0;
            if (!rd(f, nb, 2) || !rd(f, &pc, 1)) { fprintf(stderr, "truncated kind 0\n"); fclose(f); return 2; }
            n = (unsigned)nb[0] | ((unsigned)nb[1] << 8);
            gb_random_seed();
            gb_random_inject_reset();
            for (k = 0; k < n; k++) {
                unsigned char e, g;
                if (!rd(f, &e, 1)) { fprintf(stderr, "truncated kind 0 bytes\n"); fclose(f); return 2; }
                if (k == 0) first = e;
                g = gb_random();
                if (g != e) {
                    bad++;
                    if (shown < 16) { shown++; printf("MISMATCH RANDOM seq record %lu byte %u: %02X want %02X\n", i, k, g, e); }
                }
            }
            if (pc) {
                unsigned char g = gb_random();
                if (g != first) {
                    bad++;
                    if (shown < 16) { shown++; printf("MISMATCH RANDOM period record %lu: %02X want %02X\n", i, g, first); }
                }
            }
        } else if (kind == 1) {
            unsigned char n_inj, exp_left, e;
            unsigned char expb[64];
            unsigned n_calls, k;
            unsigned char xb[2];
            if (!rd(f, &n_inj, 1) || n_inj > 8 || !rd(f, inj, n_inj) || !rd(f, xb, 2) ||
                !rd(f, &exp_left, 1)) { fprintf(stderr, "truncated kind 1\n"); fclose(f); return 2; }
            n_calls = (unsigned)xb[0] | ((unsigned)xb[1] << 8);
            if (n_calls > 64 || !rd(f, expb, n_calls)) { fprintf(stderr, "truncated kind 1 bytes\n"); fclose(f); return 2; }
            gb_random_seed();
            gb_random_inject_reset();
            for (k = 0; k < n_inj; k++) gb_random_inject_byte(inj[k]);
            for (k = 0; k < n_calls; k++) {
                e = gb_random();
                if (e != expb[k]) {
                    bad++;
                    if (shown < 16) { shown++; printf("MISMATCH RANDOM inj record %lu call %u: %02X want %02X\n", i, k, e, expb[k]); }
                }
            }
            if (gb_random_inject_left() != exp_left) {
                bad++;
                if (shown < 16) { shown++; printf("MISMATCH RANDOM inj left record %lu: %u want %u\n", i, gb_random_inject_left(), exp_left); }
            }
        } else if (kind == 2 || kind == 3) {
            unsigned char init[4], einit[4], exp_left, got[256];
            gb_random_inject_reset();
            if (!rd(f, in, 256) || !rd(f, inj, 4) || !rd(f, init, kind == 2 ? 3 : 4) ||
                !rd(f, exp, 256) || !rd(f, einit, kind == 2 ? 3 : 4) || !rd(f, &exp_left, 1)) {
                fprintf(stderr, "truncated kind %u\n", kind); fclose(f); return 2;
            }
            memcpy(g_zp, in, 256);
            g_ADD3 = init[0]; g_ADD4 = init[1]; g_BDB6 = init[2];
            if (kind == 3) g_hzhi = init[3];
            { unsigned k; for (k = 0; k < 4; k++) gb_random_inject_byte(inj[k]); }
            gb_traffic_object_step();
            if (kind == 3 && !ZP(0x5D)) gb_road_curve_step();
            memcpy(got, g_zp, 256);
            if (kind == 2) {
                got[0x60] = in[0x60];                    /* not part of the single check */
                if (memcmp(got, exp, 256) != 0) { bad++; dump_zp("object_step", i, got, exp, 0); }
            } else {
                if (memcmp(got, exp, 256) != 0) { bad++; dump_zp("object_step+curve_step", i, got, exp, 0); }
            }
            if (g_ADD3 != einit[0] || g_ADD4 != einit[1] || g_BDB6 != einit[2] ||
                (kind == 3 && g_hzhi != einit[3])) {
                bad++;
                if (shown < 16) { shown++; printf("MISMATCH kind %u globals record %lu: add3=%02X/%02X add4=%02X/%02X bdb6=%02X/%02X hzhi=%02X/%02X\n",
                    kind, i, g_ADD3, einit[0], g_ADD4, einit[1], g_BDB6, einit[2], g_hzhi, (kind == 3 ? einit[3] : g_hzhi)); }
            }
            if (gb_random_inject_left() != exp_left) {
                bad++;
                if (shown < 16) { shown++; printf("MISMATCH kind %u RANDOM left record %lu: %u want %u\n", kind, i, gb_random_inject_left(), exp_left); }
            }
        } else if (kind == 4) {
            unsigned char init[2], einit[2], exp_left, got[256];
            gb_random_inject_reset();
            if (!rd(f, in, 256) || !rd(f, inj, 4) || !rd(f, init, 2) || !rd(f, exp, 256) ||
                !rd(f, einit, 2) || !rd(f, &exp_left, 1)) {
                fprintf(stderr, "truncated kind 4\n"); fclose(f); return 2;
            }
            memcpy(g_zp, in, 256);
            g_9F58 = init[0]; g_9F59 = init[1];
            { unsigned k; for (k = 0; k < 4; k++) gb_random_inject_byte(inj[k]); }
            gb_traffic_roadside_step();
            memcpy(got, g_zp, 256);
            if (memcmp(got, exp, 256) != 0) { bad++; dump_zp("roadside_step", i, got, exp, 0); }
            if (g_9F58 != einit[0] || g_9F59 != einit[1]) {
                bad++;
                if (shown < 16) { shown++; printf("MISMATCH roadside globals record %lu: 9F58=%02X/%02X 9F59=%02X/%02X\n", i, g_9F58, einit[0], g_9F59, einit[1]); }
            }
            if (gb_random_inject_left() != exp_left) {
                bad++;
                if (shown < 16) { shown++; printf("MISMATCH roadside RANDOM left record %lu: %u want %u\n", i, gb_random_inject_left(), exp_left); }
            }
        } else if (kind == 5) {
            unsigned char got[256];
            if (!rd(f, in, 256) || !rd(f, exp, 256)) { fprintf(stderr, "truncated kind 5\n"); fclose(f); return 2; }
            memcpy(g_zp, in, 256);
            gb_road_geometry_odd();
            memcpy(got, g_zp, 256);
            if (memcmp(got, exp, 256) != 0) { bad++; dump_zp("geometry_odd", i, got, exp, 0); }
        } else if (kind == 6) {
            unsigned char porta, got[256];
            if (!rd(f, in, 256) || !rd(f, &porta, 1) || !rd(f, exp, 256)) { fprintf(stderr, "truncated kind 6\n"); fclose(f); return 2; }
            memcpy(g_zp, in, 256);
            gb_road_geometry_odd();
            gb_car_x(porta);
            if (ZP(0x2F) & 0x80) ZP(0x09) = (unsigned char)(ZP(0x09) - 1);
            memcpy(got, g_zp, 256);
            {
                int k, diff = 0;
                for (k = 0; k < 256; k++) if (k != 0x27 && got[k] != exp[k]) { diff = 1; break; }
                if (diff) { bad++; dump_zp("geometry_odd+car_x", i, got, exp, 1); }
            }
        } else if (kind == 7) {
            unsigned char got[256];
            if (!rd(f, in, 256) || !rd(f, exp, 256)) { fprintf(stderr, "truncated kind 7\n"); fclose(f); return 2; }
            memcpy(g_zp, in, 256);
            gb_traffic_hazard_attr();
            memcpy(got, g_zp, 256);
            if (memcmp(got, exp, 256) != 0) { bad++; dump_zp("hazard_attr", i, got, exp, 0); }
        } else if (kind == 8) {
            unsigned char init[3], einit[3], got[256];
            if (!rd(f, in, 256) || !rd(f, init, 3) || !rd(f, exp, 256) || !rd(f, einit, 3)) {
                fprintf(stderr, "truncated kind 8\n"); fclose(f); return 2;
            }
            memcpy(g_zp, in, 256);
            g_ADD3 = init[0]; g_ADD4 = init[1]; g_BDB6 = init[2];
            gb_traffic_leg();
            memcpy(got, g_zp, 256);
            if (memcmp(got, exp, 256) != 0) { bad++; dump_zp("leg", i, got, exp, 0); }
            if (g_ADD3 != einit[0] || g_ADD4 != einit[1] || g_BDB6 != einit[2]) {
                bad++;
                if (shown < 16) { shown++; printf("MISMATCH leg globals record %lu: add3=%02X/%02X add4=%02X/%02X bdb6=%02X/%02X\n",
                    i, g_ADD3, einit[0], g_ADD4, einit[1], g_BDB6, einit[2]); }
            }
        } else if (kind == 9 || kind == 10) {
            unsigned char porta = 0, got[256];
            if (!rd(f, in, 256) || !rd(f, bandbuf, 256) ||
                (kind == 10 && !rd(f, &porta, 1)) || !rd(f, exp, 256)) {
                fprintf(stderr, "truncated kind %u\n", kind); fclose(f); return 2;
            }
            memcpy(g_zp, in, 256);
            gb_road_band_override = bandbuf;
            gb_road_geometry_odd();
            if (kind == 10) {
                gb_car_x(porta);
                if (ZP(0x2F) & 0x80) ZP(0x09) = (unsigned char)(ZP(0x09) - 1);
            }
            gb_road_band_override = 0;
            memcpy(got, g_zp, 256);
            if (kind == 9) {
                if (memcmp(got, exp, 256) != 0) { bad++; dump_zp("geometry_odd_early", i, got, exp, 0); }
            } else {
                int k, diff = 0;
                for (k = 0; k < 256; k++) if (k != 0x27 && got[k] != exp[k]) { diff = 1; break; }
                if (diff) { bad++; dump_zp("geometry_odd_early+car_x", i, got, exp, 1); }
            }
        } else {
            fprintf(stderr, "bad kind %u at %lu\n", kind, i); fclose(f); return 2;
        }
    }
    fclose(f);
    printf("traffic host check: %lu records, %lu differ\n", count, bad);
    return bad ? 1 : 0;
}
