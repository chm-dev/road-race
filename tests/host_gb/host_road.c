/*
 * host_road.c - host (x86) differential harness for src/gb/game/road.c.
 *
 * Reads the binary vector file written by tools/gb_host_road.py:
 *   header: 'GBR1' + uint32 count (little endian)
 *   record: 256-byte initial ZP, init hzlo, init hzhi, op, 256-byte expected ZP,
 *           expected hzlo, expected hzhi
 * Runs the C logic on each record and compares the whole Atari zero page + horizon LMS bytes
 * against the validated Python model (tools/road_model.py).  Exit 1 on any mismatch.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "state.h"
#include "road.h"

static int read_exact(FILE *f, void *buf, size_t n)
{
    return fread(buf, 1, n, f) == n;
}

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4];
    unsigned long count = 0, i;
    unsigned char init_zp[256], exp_zp[256];
    unsigned char init_lo, init_hi, exp_lo, exp_hi, op;
    unsigned long bad = 0, shown = 0;

    if (argc != 2) {
        fprintf(stderr, "usage: host_road VECTORS.bin\n");
        return 2;
    }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (!read_exact(f, magic, 4) || memcmp(magic, "GBR1", 4) != 0) {
        fprintf(stderr, "bad vector file magic\n");
        fclose(f);
        return 2;
    }
    {
        unsigned char b[4];
        if (!read_exact(f, b, 4)) { fprintf(stderr, "truncated header\n"); fclose(f); return 2; }
        count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) |
                ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    }
    for (i = 0; i < count; i++) {
        if (!read_exact(f, init_zp, 256) || !read_exact(f, &init_lo, 1) ||
            !read_exact(f, &init_hi, 1) || !read_exact(f, &op, 1) ||
            !read_exact(f, exp_zp, 256) || !read_exact(f, &exp_lo, 1) ||
            !read_exact(f, &exp_hi, 1)) {
            fprintf(stderr, "truncated vector %lu\n", i);
            fclose(f);
            return 2;
        }
        memcpy(g_zp, init_zp, 256);
        g_hzlo = init_lo;
        g_hzhi = init_hi;
        switch (op) {
        case 0: gb_road_curve_step(); break;
        case 1: gb_road_geometry(); break;
        case 2: gb_road_accumulate(); break;
        case 3: gb_road_markings(); break;
        default: fprintf(stderr, "bad op %u in vector %lu\n", op, i); fclose(f); return 2;
        }
        if (memcmp(g_zp, exp_zp, 256) != 0 || g_hzlo != exp_lo || g_hzhi != exp_hi) {
            int k, k2;
            bad++;
            if (shown < 12) {
                shown++;
                printf("MISMATCH vector %lu op %u: zp", i, op);
                k2 = 0;
                for (k = 0; k < 256 && k2 < 8; k++) {
                    if (g_zp[k] != exp_zp[k]) {
                        printf(" $%02X=%02X(want %02X)", k, g_zp[k], exp_zp[k]);
                        k2++;
                    }
                }
                if (g_hzlo != exp_lo) printf(" hzlo=%02X(want %02X)", g_hzlo, exp_lo);
                if (g_hzhi != exp_hi) printf(" hzhi=%02X(want %02X)", g_hzhi, exp_hi);
                printf("\n");
            }
        }
    }
    fclose(f);
    printf("road host check: %lu vectors, %lu differ\n", count, bad);
    return bad ? 1 : 0;
}
