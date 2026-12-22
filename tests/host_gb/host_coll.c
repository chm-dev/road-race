/*
 * host_coll.c - host (x86) differential harness for src/gb/game/collision.c.
 * Vector file (tools/gb_host_collision.py):
 *   header: 'GBC1' + uint32 count (little endian)
 *   kind 0 (decision): 16 input bytes ($10 $0F $69 $21 $7B $11 $32 $17 $15 $6D $5F $A9 $AA $1F $3E, bdb6)
 *                      + 7 expected output bytes ($69 $5F $1F $15 $11 $A9 bdb6)
 *   kind 1 (skid tick): $02, $69, expected $69
 */
#include <stdio.h>
#include <string.h>

#include "state.h"
#include "collision.h"

static int rd(FILE *f, void *b, size_t n) { return fread(b, 1, n, f) == n; }

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4];
    unsigned long count, i, bad = 0, shown = 0;
    if (argc != 2) { fprintf(stderr, "usage: host_coll VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (!rd(f, magic, 4) || memcmp(magic, "GBC1", 4) != 0) { fprintf(stderr, "bad magic\n"); fclose(f); return 2; }
    if (!rd(f, b, 4)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    for (i = 0; i < count; i++) {
        unsigned char kind;
        if (!rd(f, &kind, 1)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
        if (kind == 0) {
            unsigned char in[16], exp[7], got[7];
            static const unsigned char addrs[15] = { 0x10, 0x0F, 0x69, 0x21, 0x7B, 0x11, 0x32, 0x17,
                                                     0x15, 0x6D, 0x5F, 0xA9, 0xAA, 0x1F, 0x3E };
            int k;
            if (!rd(f, in, 16) || !rd(f, exp, 7)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            for (k = 0; k < 15; k++) ZP(addrs[k]) = in[k];
            g_BDB6 = in[15];
            gb_coll_decision();
            got[0] = ZP(0x69); got[1] = ZP(0x5F); got[2] = ZP(0x1F); got[3] = ZP(0x15);
            got[4] = ZP(0x11); got[5] = ZP(0xA9); got[6] = g_BDB6;
            if (memcmp(got, exp, 7) != 0) {
                bad++;
                if (shown < 12) {
                    shown++;
                    printf("MISMATCH coll vector %lu:", i);
                    for (k = 0; k < 7; k++) if (got[k] != exp[k]) printf(" out[%d]=%02X(want %02X)", k, got[k], exp[k]);
                    printf(" in 10=%02X 0F=%02X 69=%02X 21=%02X 7B=%02X 11=%02X 32=%02X 17=%02X 15=%02X 6D=%02X 5F=%02X A9=%02X AA=%02X 1F=%02X 3E=%02X bdb6=%02X\n",
                           in[0], in[1], in[2], in[3], in[4], in[5], in[6], in[7], in[8], in[9], in[10], in[11], in[12], in[13], in[14], in[15]);
                }
            }
        } else if (kind == 1) {
            unsigned char in[2], exp, got;
            if (!rd(f, in, 2) || !rd(f, &exp, 1)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            ZP(0x02) = in[0]; ZP(0x69) = in[1];
            gb_skid_tick();
            got = ZP(0x69);
            if (got != exp) {
                bad++;
                if (shown < 12) { shown++; printf("MISMATCH tick vector %lu: got %02X want %02X (02=%02X 69=%02X)\n", i, got, exp, in[0], in[1]); }
            }
        } else { fprintf(stderr, "bad kind\n"); fclose(f); return 2; }
    }
    fclose(f);
    printf("collision host check: %lu vectors, %lu differ\n", count, bad);
    return bad ? 1 : 0;
}
