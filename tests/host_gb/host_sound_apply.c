/*
 * host_sound_apply.c - host (x86) check of the pure GB APU apply machine (sound.c gb_sound_apply /
 * gb_sound_apply_boot) against tools/gb_sound_apply.py.
 *
 * Vector file (tools/gb_host_sound_apply.py):
 *   header: 'GBSA' + uint32 record count (little endian)
 *   record: op byte (0 boot, 1 apply step, 2 reset), 19 input bytes (GbSoundOut order:
 *           p1 {on, x lo, x hi, vol, duty}, p2 {...}, w {on, x lo, x hi, vol},
 *           n {on, vol, short, r, s}; ignored for boot/reset), expected count byte,
 *           expected count x (reg, val) bytes.  The apply shadow persists across records.
 * Exit 1 on any mismatch.
 */
#include <stdio.h>
#include <string.h>

#include "sound.h"

/* converter order: p1 on, x lo, x hi, vol, duty; p2 ...; w on, x lo, x hi, vol; n on, vol, short, r, s */
static GbSoundOut load_out(const unsigned char *b)
{
    GbSoundOut o;
    o.p1_on = b[0]; o.p1_x = (uint16_t)(b[1] | (b[2] << 8)); o.p1_vol = b[3]; o.p1_duty = b[4];
    o.p2_on = b[5]; o.p2_x = (uint16_t)(b[6] | (b[7] << 8)); o.p2_vol = b[8]; o.p2_duty = b[9];
    o.w_on = b[10]; o.w_x = (uint16_t)(b[11] | (b[12] << 8)); o.w_vol = b[13];
    o.n_on = b[14]; o.n_vol = b[15]; o.n_short = b[16]; o.n_r = b[17]; o.n_s = b[18];
    return o;
}

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4];
    unsigned long count = 0, i, bad = 0, shown = 0;
    GbSndApply st;
    uint8_t n;

    if (argc != 2) { fprintf(stderr, "usage: host_sound_apply VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (fread(magic, 1, 4, f) != 4 || memcmp(magic, "GBSA", 4) != 0) { fprintf(stderr, "bad magic\n"); fclose(f); return 2; }
    if (fread(b, 1, 4, f) != 4) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    gb_sound_apply_reset(&st);
    for (i = 0; i < count; i++) {
        unsigned char op, in[19], expn;
        GbSndWrite got[64];
        unsigned char expw[128];
        if (fread(&op, 1, 1, f) != 1 || fread(in, 1, 19, f) != 19 || fread(&expn, 1, 1, f) != 1) {
            fprintf(stderr, "truncated at %lu\n", i); fclose(f); return 2;
        }
        if (fread(expw, 1, (size_t)expn * 2u, f) != (size_t)expn * 2u) {
            fprintf(stderr, "truncated expected at %lu\n", i); fclose(f); return 2;
        }
        if (op == 0) {
            n = gb_sound_apply_boot(&st, got);
        } else if (op == 1) {
            GbSoundOut o = load_out(in);
            n = gb_sound_apply(&o, &st, got);
        } else if (op == 2) {
            gb_sound_apply_reset(&st);
            n = 0;
        } else {
            fprintf(stderr, "bad op %u at %lu\n", op, i); fclose(f); return 2;
        }
        {
            int mismatch = (n != expn);
            unsigned int k;
            for (k = 0; k < (unsigned int)n && !mismatch; k++) {
                if (got[k].reg != expw[2 * k] || got[k].val != expw[2 * k + 1]) mismatch = 1;
            }
            if (mismatch) {
                bad++;
                if (shown < 12) {
                    unsigned int j;
                    shown++;
                    printf("MISMATCH record %lu op %u: got %u writes, want %u\n", i, op, n, expn);
                    for (j = 0; j < (unsigned int)n && j < 64; j++)
                        printf("   got  %02X=%02X\n", got[j].reg, got[j].val);
                    for (j = 0; j < (unsigned int)expn; j++)
                        printf("   want %02X=%02X\n", expw[2 * j], expw[2 * j + 1]);
                }
            }
        }
    }
    fclose(f);
    printf("apply host check: %lu records, %lu differ\n", count, bad);
    return bad ? 1 : 0;
}
