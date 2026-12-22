/*
 * host_pump.c - host (x86) differential harness for src/gb/game/pump.c.
 * Vector file (tools/gb_host_pump.py):
 *   header: 'GBP1' + uint32 count
 *   kind 0 (fill): $19 $20 $23 $03, $02, expected $19 $20 $23 $03
 *   kind 1 (entry): $20 $69 $21 $2E $5F $25 $3F $26 $7B $1F $1B $1A $17, expected fired, $1F $1B $1A $20 $17 $5F
 *   kind 2 (beep): $03, expected $03
 */
#include <stdio.h>
#include <string.h>

#include "state.h"
#include "pump.h"

static int rd(FILE *f, void *b, size_t n) { return fread(b, 1, n, f) == n; }

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4];
    unsigned long count, i, bad = 0, shown = 0;
    if (argc != 2) { fprintf(stderr, "usage: host_pump VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (!rd(f, magic, 4) || memcmp(magic, "GBP1", 4) != 0) { fprintf(stderr, "bad magic\n"); fclose(f); return 2; }
    if (!rd(f, b, 4)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    for (i = 0; i < count; i++) {
        unsigned char kind;
        if (!rd(f, &kind, 1)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
        if (kind == 0) {
            unsigned char in[5], exp[4], got[4];
            if (!rd(f, in, 5) || !rd(f, exp, 4)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            ZP(0x19) = in[0]; ZP(0x20) = in[1]; ZP(0x23) = in[2]; ZP(0x03) = in[3]; ZP(0x02) = in[4];
            gb_pump_fill();
            got[0] = ZP(0x19); got[1] = ZP(0x20); got[2] = ZP(0x23); got[3] = ZP(0x03);
            if (memcmp(got, exp, 4) != 0) {
                bad++;
                if (shown < 12) {
                    shown++;
                    printf("MISMATCH fill %lu: in 19=%02X 20=%02X 23=%02X 03=%02X 02=%02X got %02X %02X %02X %02X want %02X %02X %02X %02X\n",
                           i, in[0], in[1], in[2], in[3], in[4], got[0], got[1], got[2], got[3], exp[0], exp[1], exp[2], exp[3]);
                }
            }
        } else if (kind == 1) {
            unsigned char in[13], exp[7], got[7];
            if (!rd(f, in, 13) || !rd(f, exp, 7)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            ZP(0x20) = in[0]; ZP(0x69) = in[1]; ZP(0x21) = in[2]; ZP(0x2E) = in[3]; ZP(0x5F) = in[4];
            ZP(0x25) = in[5]; ZP(0x3F) = in[6]; ZP(0x26) = in[7]; ZP(0x7B) = in[8]; ZP(0x1F) = in[9];
            ZP(0x1B) = in[10]; ZP(0x1A) = in[11]; ZP(0x17) = in[12];
            got[0] = gb_pump_entry();
            got[1] = ZP(0x1F); got[2] = ZP(0x1B); got[3] = ZP(0x1A); got[4] = ZP(0x20);
            got[5] = ZP(0x17); got[6] = ZP(0x5F);
            if (memcmp(got, exp, 7) != 0) {
                bad++;
                if (shown < 12) {
                    int k;
                    shown++;
                    printf("MISMATCH entry %lu:", i);
                    for (k = 0; k < 7; k++) if (got[k] != exp[k]) printf(" out[%d]=%02X(want %02X)", k, got[k], exp[k]);
                    printf(" in 20=%02X 69=%02X 21=%02X 2E=%02X 5F=%02X 25=%02X 3F=%02X 26=%02X 7B=%02X 1F=%02X 1B=%02X 1A=%02X 17=%02X\n",
                           in[0], in[1], in[2], in[3], in[4], in[5], in[6], in[7], in[8], in[9], in[10], in[11], in[12]);
                }
            }
        } else if (kind == 2) {
            unsigned char in, exp, got;
            if (!rd(f, &in, 1) || !rd(f, &exp, 1)) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
            ZP(0x03) = in;
            gb_beep_tick();
            got = ZP(0x03);
            if (got != exp) { bad++; if (shown < 12) { shown++; printf("MISMATCH beep %lu: %02X -> %02X want %02X\n", i, in, got, exp); } }
        } else { fprintf(stderr, "bad kind\n"); fclose(f); return 2; }
    }
    fclose(f);
    printf("pump host check: %lu vectors, %lu differ\n", count, bad);
    return bad ? 1 : 0;
}
