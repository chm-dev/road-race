/*
 * host_sprites.c - host (x86) differential harness for the GB/GBC driving sprites:
 *   src/gb/game/sprites.c         gb_sprites_wheels ($B508), gb_spr_set_for_state / gb_spr_set_leg,
 *                                 gb_oam_build (OAM shadow + GBC palettes + DMG OBP)
 *   src/gb/game/roadside_place.c  gb_roadside_place ($B30F-$B3C8 + pump_entry)
 *   src/gb/game/collide.c         gb_coll_latches (ZP $0F P1PL, $10 M0PL|M3PL)
 * plus the generated tables src/gb/gen/spr_pool.c / spr_gfx.c / spr_coll.c.  Vectors are written by
 * tools/gb_host_sprites.py from the live Atari captures (tests/data/re_sprites_*, re_coll_*) and
 * seeded random states; the Python 1:1 reference is the expected side.  Exit 1 on any mismatch.
 *
 * Vector file (all integers little endian):
 *   header: 'GBS1' + uint32 record count
 *   each record starts with uint8 kind:
 *   0 wheel: 256 in ZP, uint8 porta, uint8 fire, uint8 init_r172,
 *            uint16 expected $7A, uint8 expected r172, uint8 expected wheel Y.
 *            gb_sprites_wheels(porta, fire); ZP(0x7A), g_spr_r172, g_spr_wheel_y compared.
 *   1 place: 256 in ZP, uint8 init g_9F58, g_9F59, init g_spr_rs_dst,
 *            256 expected ZP, uint8 expected g_spr_rs_dst.  gb_roadside_place(); whole ZP compared.
 *   2 coll : 256 in ZP, uint8 init rs_dst, r172, wheel_y, blink, g_9F58, g_9F59,
 *            uint8 expected ZP(0x0F), expected ZP(0x10).  gb_coll_latches(); bytes $0F/$10 compared
 *            (all other ZP bytes must be unchanged).
 *   3 oam  : 256 in ZP, uint8 init rs_dst, r172, wheel_y, set, g_9F58, g_9F59,
 *            160 expected OAM bytes, 64 expected GBC palette bytes (8 palettes x 4 x uint16 LE),
 *            2 expected OBP bytes, uint8 expected g_spr_blink, uint8 expected gb_spr_set_for_state().
 *            gb_spr_set_for_state() must equal the expected set; g_spr_select(set); gb_oam_build();
 *            OAM, palette, OBP and blink compared.
 *   4 set  : 256 in ZP, uint8 expected gb_spr_set_for_state(), uint8 expected gb_spr_set_leg().
 */
#include <stdio.h>
#include <string.h>

#include "state.h"
#include "sprites.h"
#include "roadside_place.h"
#include "collide.h"
#include "../gen/spr_tiles.h"

static int rd(FILE *f, void *b, size_t n) { return fread(b, 1, n, f) == n; }

static unsigned long bad;
static unsigned long shown;

static void fail(unsigned long rec, const char *what)
{
    bad++;
    if (shown < 20) {
        shown++;
        printf("MISMATCH kind %s record %lu\n", what, rec);
    }
}

static void dump_hex(const char *what, const unsigned char *got, const unsigned char *exp, int n)
{
    int i, k = 0;
    if (shown >= 20) return;
    printf("  %s:", what);
    for (i = 0; i < n && k < 8; i++) {
        if (got[i] != exp[i]) {
            printf(" [%d]=%02X(want %02X)", i, got[i], exp[i]);
            k++;
        }
    }
    printf("\n");
}

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4];
    unsigned long count, i, recno = 0;
    unsigned char in[256], exp[256], got[256];
    unsigned char oam_got[160], oam_exp[160], pal_got[64], pal_exp[64];
    unsigned char init[8];

    if (argc != 2) { fprintf(stderr, "usage: host_sprites VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (!rd(f, magic, 4) || memcmp(magic, "GBS1", 4) != 0) { fprintf(stderr, "bad magic\n"); fclose(f); return 2; }
    if (!rd(f, b, 4)) { fprintf(stderr, "truncated header\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);

    for (i = 0; i < count; i++) {
        unsigned char kind;
        if (!rd(f, &kind, 1)) { fprintf(stderr, "truncated record %lu\n", i); fclose(f); return 2; }
        if (kind == 0) {                       /* wheel */
            unsigned char porta, fire, r172, e7a, er172, ewy;
            if (!rd(f, in, 256) || !rd(f, &porta, 1) || !rd(f, &fire, 1) || !rd(f, &r172, 1) ||
                !rd(f, &e7a, 1) || !rd(f, &er172, 1) || !rd(f, &ewy, 1)) break;
            memcpy(g_zp, in, 256);
            g_spr_r172 = r172;
            g_spr_wheel_y = 0xAA;
            gb_sprites_wheels(porta, fire);
            if (g_zp[0x7A] != e7a || g_spr_r172 != er172 || g_spr_wheel_y != ewy) {
                bad++;
                if (shown < 20) {
                    shown++;
                    printf("MISMATCH wheel record %lu: $7A=%02X(want %02X) r172=%u(want %u) wy=%u(want %u)\n",
                           i, g_zp[0x7A], e7a, g_spr_r172, er172, g_spr_wheel_y, ewy);
                }
            }
            recno++;
        } else if (kind == 1) {                 /* roadside placement */
            unsigned char e9f58, e9f59, ers, ersdst;
            if (!rd(f, in, 256) || !rd(f, &e9f58, 1) || !rd(f, &e9f59, 1) || !rd(f, &ers, 1) ||
                !rd(f, exp, 256) || !rd(f, &ersdst, 1)) break;
            memcpy(g_zp, in, 256);
            g_9F58 = e9f58;
            g_9F59 = e9f59;
            g_spr_rs_dst = ers;
            gb_roadside_place();
            if (memcmp(g_zp, exp, 256) != 0 || g_spr_rs_dst != ersdst) {
                bad++;
                if (shown < 20) {
                    shown++;
                    printf("MISMATCH place record %lu: rs_dst=%02X(want %02X)\n", i, g_spr_rs_dst, ersdst);
                    dump_hex("ZP", g_zp, exp, 256);
                }
            }
            recno++;
        } else if (kind == 2) {                 /* collision latches */
            unsigned char ers, r172, wy, blink, e9f58, e9f59, e0f, e10;
            if (!rd(f, in, 256) || !rd(f, &ers, 1) || !rd(f, &r172, 1) || !rd(f, &wy, 1) ||
                !rd(f, &blink, 1) || !rd(f, &e9f58, 1) || !rd(f, &e9f59, 1) ||
                !rd(f, &e0f, 1) || !rd(f, &e10, 1)) break;
            memcpy(g_zp, in, 256);
            g_spr_rs_dst = ers;
            g_spr_r172 = r172;
            g_spr_wheel_y = wy;
            g_spr_blink = blink;
            g_9F58 = e9f58;
            g_9F59 = e9f59;
            gb_coll_latches();
            if (g_zp[0x0F] != e0f || g_zp[0x10] != e10) {
                bad++;
                if (shown < 20) {
                    shown++;
                    printf("MISMATCH coll record %lu: $0F=%02X(want %02X) $10=%02X(want %02X)\n",
                           i, g_zp[0x0F], e0f, g_zp[0x10], e10);
                }
            }
            recno++;
        } else if (kind == 3) {                 /* OAM + palettes */
            unsigned char ers, r172, wy, set, e9f58, e9f59, eblink, eset;
            unsigned int j;
            if (!rd(f, in, 256) || !rd(f, &ers, 1) || !rd(f, &r172, 1) || !rd(f, &wy, 1) ||
                !rd(f, &set, 1) || !rd(f, &e9f58, 1) || !rd(f, &e9f59, 1) ||
                !rd(f, oam_exp, 160) || !rd(f, pal_exp, 64) || !rd(f, init, 2) ||
                !rd(f, &eblink, 1) || !rd(f, &eset, 1)) break;
            memcpy(g_zp, in, 256);
            g_spr_rs_dst = ers;
            g_spr_r172 = r172;
            g_spr_wheel_y = wy;
            g_9F58 = e9f58;
            g_9F59 = e9f59;
            if (gb_spr_set_for_state() != eset) {
                bad++;
                if (shown < 20) { shown++; printf("MISMATCH set record %lu: %u(want %u)\n", i, gb_spr_set_for_state(), eset); }
            }
            gb_spr_select(set);
            gb_oam_build();
            memcpy(oam_got, g_spr_oam, 160);
            for (j = 0; j < 32; j++) {
                pal_got[2 * j] = (unsigned char)(g_spr_pal[j >> 2][j & 3] & 0xFF);
                pal_got[2 * j + 1] = (unsigned char)(g_spr_pal[j >> 2][j & 3] >> 8);
            }
            if (memcmp(oam_got, oam_exp, 160) != 0 || memcmp(pal_got, pal_exp, 64) != 0 ||
                g_spr_obp[0] != init[0] || g_spr_obp[1] != init[1] || g_spr_blink != eblink) {
                bad++;
                if (shown < 20) {
                    shown++;
                    printf("MISMATCH oam record %lu: blink=%u(want %u) obp=%02X/%02X(want %02X/%02X)\n",
                           i, g_spr_blink, eblink, g_spr_obp[0], g_spr_obp[1], init[0], init[1]);
                    dump_hex("OAM", oam_got, oam_exp, 160);
                    dump_hex("PAL", pal_got, pal_exp, 64);
                }
            }
            recno++;
        } else if (kind == 4) {                 /* set selection */
            unsigned char etod, eleg;
            if (!rd(f, in, 256) || !rd(f, &etod, 1) || !rd(f, &eleg, 1)) break;
            memcpy(g_zp, in, 256);
            if (gb_spr_set_for_state() != etod || gb_spr_set_leg() != eleg) {
                bad++;
                if (shown < 20) {
                    shown++;
                    printf("MISMATCH setsel record %lu: tod=%u(want %u) leg=%u(want %u)\n",
                           i, gb_spr_set_for_state(), etod, gb_spr_set_leg(), eleg);
                }
            }
            recno++;
        } else {
            fprintf(stderr, "bad kind %u at record %lu\n", kind, i);
            fclose(f);
            return 2;
        }
    }
    fclose(f);
    if (i != count) { fprintf(stderr, "truncated at record %lu of %lu\n", i, count); return 2; }
    printf("host_sprites: %lu records, %lu mismatches\n", recno, bad);
    return bad ? 1 : 0;
}
