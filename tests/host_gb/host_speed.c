/*
 * host_speed.c - host (x86) differential harness for src/gb/game/speed.c.
 *
 * Vector file (tools/gb_host_speed.py):
 *   header: 'GBS1' + uint32 count (little endian)
 *   records: kind byte + fixed fields (see tools/gb_host_speed.py)
 *     kind 0 speed frame : 8 state + 11 inputs + 13 expected
 *     kind 1 car x       : 6 inputs + 5 expected
 *     kind 2 steer step  : 7 inputs + 1 expected
 * Exit 1 on any mismatch.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "state.h"
#include "speed.h"

static int rd(FILE *f, void *b, size_t n) { return fread(b, 1, n, f) == n; }

static void set_speed_state(const unsigned char *s)
{
    ZP(0x5F) = s[0]; ZP(0x1E) = s[1]; ZP(0x1F) = s[2]; ZP(0x12) = s[3];
    ZP(0x19) = s[4]; ZP(0x2A) = s[5]; ZP(0x1B) = s[6]; ZP(0x1C) = s[7];
}

static void get_speed_out(unsigned char *o)
{
    o[0] = ZP(0x5F); o[1] = ZP(0x1E); o[2] = ZP(0x1F); o[3] = ZP(0x12);
    o[4] = ZP(0x19); o[5] = ZP(0x25); o[6] = ZP(0x2A); o[7] = ZP(0xAC);
    o[8] = ZP(0x1B); o[9] = ZP(0x1C); o[10] = ZP(0xCA); o[11] = g_BB22; o[12] = g_8F10;
}

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4];
    unsigned long count = 0, i, bad = 0, shown = 0;

    if (argc != 2) { fprintf(stderr, "usage: host_speed VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (!rd(f, magic, 4) || memcmp(magic, "GBS1", 4) != 0) { fprintf(stderr, "bad magic\n"); fclose(f); return 2; }
    if (!rd(f, b, 4)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    for (i = 0; i < count; i++) {
        unsigned char kind;
        if (!rd(f, &kind, 1)) { fprintf(stderr, "truncated at %lu\n", i); fclose(f); return 2; }
        if (kind == 0) {
            unsigned char s[8], in[11], exp[13], got[13];
            if (!rd(f, s, 8) || !rd(f, in, 11) || !rd(f, exp, 13)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            set_speed_state(s);
            ZP(0x02) = in[0]; ZP(0x3F) = in[1]; ZP(0x26) = in[2]; ZP(0x69) = in[3];
            ZP(0x5C) = in[4]; ZP(0x15) = in[5]; ZP(0x20) = in[6]; ZP(0x23) = in[7]; ZP(0x5D) = in[8];
            gb_speed_frame(in[9], in[10]);
            get_speed_out(got);
            if (memcmp(got, exp, 13) != 0) {
                int k;
                bad++;
                if (shown < 12) {
                    shown++;
                    printf("MISMATCH speed vector %lu:", i);
                    for (k = 0; k < 13; k++) if (got[k] != exp[k]) printf(" out[%d]=%02X(want %02X)", k, got[k], exp[k]);
                    printf(" in porta=%02X fire=%02X st=%02X %02X %02X %02X %02X %02X %02X %02X\n",
                           in[9], in[10], s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7]);
                }
            }
        } else if (kind == 1) {
            unsigned char in[6], exp[5], got[5];
            if (!rd(f, in, 6) || !rd(f, exp, 5)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            ZP(0x29) = in[0]; ZP(0x5D) = in[1]; ZP(0x5C) = in[2]; ZP(0x5E) = in[3]; ZP(0x5F) = in[4];
            gb_car_x(in[5]);
            got[0] = ZP(0x3F); got[1] = ZP(0x27); got[2] = ZP(0xA8); got[3] = ZP(0xAB); got[4] = ZP(0xC4);
            if (memcmp(got, exp, 5) != 0) {
                int k;
                bad++;
                if (shown < 12) {
                    shown++;
                    printf("MISMATCH car_x vector %lu:", i);
                    for (k = 0; k < 5; k++) if (got[k] != exp[k]) printf(" out[%d]=%02X(want %02X)", k, got[k], exp[k]);
                    printf(" in 29=%02X 5D=%02X 5C=%02X 5E=%02X 5F=%02X porta=%02X\n", in[0], in[1], in[2], in[3], in[4], in[5]);
                }
            }
        } else if (kind == 2) {
            unsigned char in[7], exp, got;
            if (!rd(f, in, 7) || !rd(f, &exp, 1)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            ZP(0x5F) = in[0]; ZP(0x02) = in[1]; ZP(0x5E) = in[2]; ZP(0x69) = in[3];
            ZP(0x77) = in[4]; ZP(0x29) = in[5];
            gb_steer_lateral(in[6]);
            got = ZP(0x29);
            if (got != exp) {
                bad++;
                if (shown < 12) {
                    shown++;
                    printf("MISMATCH steer vector %lu: got %02X want %02X (5F=%02X 02=%02X 5E=%02X 69=%02X 77=%02X 29=%02X porta=%02X)\n",
                           i, got, exp, in[0], in[1], in[2], in[3], in[4], in[5], in[6]);
                }
            }
        } else {
            fprintf(stderr, "bad kind %u at %lu\n", kind, i); fclose(f); return 2;
        }
    }
    fclose(f);
    printf("speed host check: %lu vectors, %lu differ\n", count, bad);
    return bad ? 1 : 0;
}
