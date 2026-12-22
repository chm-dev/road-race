/*
 * host_sound.c - host (x86) differential harness for src/gb/game/sound.c.
 * Vector file (tools/gb_host_sound.py):
 *   header: 'GBS2' + uint32 count
 *   record: 8 POKEY bytes, frame byte, 19 expected GB channel bytes in the order
 *           p1 {on, x lo, x hi, vol, duty}, p2 {...}, w {on, x lo, x hi, vol},
 *           n {on, vol, short, r, s}
 */
#include <stdio.h>
#include <string.h>

#include "sound.h"

static int rd(FILE *f, void *b, size_t n) { return fread(b, 1, n, f) == n; }

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4];
    unsigned long count, i, bad = 0;
    if (argc != 2) { fprintf(stderr, "usage: host_sound VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (!rd(f, magic, 4) || memcmp(magic, "GBS2", 4) != 0) { fprintf(stderr, "bad magic\n"); fclose(f); return 2; }
    if (!rd(f, b, 4)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    for (i = 0; i < count; i++) {
        unsigned char pk[8], fr, exp[19], got[19];
        if (!rd(f, pk, 8) || !rd(f, &fr, 1) || !rd(f, exp, 19)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
        gb_sound_convert(pk, fr);
        got[0] = g_snd_out.p1_on; got[1] = g_snd_out.p1_x & 0xFF; got[2] = g_snd_out.p1_x >> 8;
        got[3] = g_snd_out.p1_vol; got[4] = g_snd_out.p1_duty;
        got[5] = g_snd_out.p2_on; got[6] = g_snd_out.p2_x & 0xFF; got[7] = g_snd_out.p2_x >> 8;
        got[8] = g_snd_out.p2_vol; got[9] = g_snd_out.p2_duty;
        got[10] = g_snd_out.w_on; got[11] = g_snd_out.w_x & 0xFF; got[12] = g_snd_out.w_x >> 8;
        got[13] = g_snd_out.w_vol;
        got[14] = g_snd_out.n_on; got[15] = g_snd_out.n_vol; got[16] = g_snd_out.n_short;
        got[17] = g_snd_out.n_r; got[18] = g_snd_out.n_s;
        if (memcmp(got, exp, 19) != 0) {
            int k;
            bad++;
            if (bad <= 8) {
                printf("MISMATCH vector %lu pk=%02X %02X %02X %02X %02X %02X %02X %02X fr=%u:\n  ",
                       i, pk[0], pk[1], pk[2], pk[3], pk[4], pk[5], pk[6], pk[7], fr);
                for (k = 0; k < 19; k++) if (got[k] != exp[k]) printf("[%d]=%02X want %02X ", k, got[k], exp[k]);
                printf("\n");
            }
        }
    }
    fclose(f);
    printf("sound host check: %lu vectors, %lu differ\n", count, bad);
    return bad ? 1 : 0;
}
