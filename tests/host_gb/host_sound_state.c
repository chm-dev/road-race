/*
 * host_sound_state.c - host (x86) differential harness for src/gb/game/sound_state.c and the
 * channel-1 sound writes of src/gb/game/speed.c.
 *
 * Vector file (tools/gb_host_sound_state.py):
 *   header: 'GBSS' + uint32 record count (little endian)
 *   record (286 bytes): op(1), pk_in(8), zp(256), aux(8), held(2), exp(11)
 *     op 0 boot   : gb_snd_boot()               (compare pk[8], f2n, c2n)
 *     op 1 engine : gb_speed_engine(porta, fire) (compare pk[0..1])
 *     op 2 road   : gb_snd_road_rule()          (compare f2n, c2n)
 *     op 3 vbi    : gb_snd_vbi()                (compare pk[6..7], ZP(0x03))
 *     op 4 tune   : gb_snd_tune()               (compare pk[0..7])
 *     op 5 frame  : gb_snd_frame()              (compare pk[0..7], ZP(0x03), f2n, c2n)
 *     op 6 body   : gb_speed_head + gb_speed_body (compare pk[0..1])
 *   aux  = g_BDB6, g_map_pend, g_flow_screen, g_flow_demo, g_flow_map_req, g_flow_leg_req, porta, fire
 *   held = g_snd_f2n, g_snd_c2n before the call
 *   exp  = pk[0..7], ZP(0x03), g_snd_f2n, g_snd_c2n
 * Exit 1 on any mismatch.
 */
#include <stdio.h>
#include <string.h>

#include "state.h"
#include "sound_state.h"
#include "speed.h"

/* src/gb/game/speed.c: the $A72A-$A8C8 block separated from the dead check (sound port). */
void gb_speed_engine(uint8_t porta, uint8_t fire);

/* normally defined in map.c / race.c; the harness links only the game state + sound + speed */
uint8_t g_map_pend;
uint8_t g_flow_screen;
uint8_t g_flow_demo;
uint8_t g_flow_map_req;
uint8_t g_flow_leg_req;

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], b[4];
    unsigned long count = 0, i, bad = 0, shown = 0;

    if (argc != 2) { fprintf(stderr, "usage: host_sound_state VECTORS.bin\n"); return 2; }
    f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 2; }
    if (fread(magic, 1, 4, f) != 4 || memcmp(magic, "GBSS", 4) != 0) {
        fprintf(stderr, "bad magic\n"); fclose(f); return 2;
    }
    if (fread(b, 1, 4, f) != 4) { fprintf(stderr, "truncated\n"); fclose(f); return 2; }
    count = (unsigned long)b[0] | ((unsigned long)b[1] << 8) | ((unsigned long)b[2] << 16) | ((unsigned long)b[3] << 24);
    for (i = 0; i < count; i++) {
        unsigned char op, pk_in[8], zp[256], aux[8], held[2], exp[11], got[11];
        unsigned char pk[8];
        uint8_t porta, fire;

        if (fread(&op, 1, 1, f) != 1 || fread(pk_in, 1, 8, f) != 8 || fread(zp, 1, 256, f) != 256
            || fread(aux, 1, 8, f) != 8 || fread(held, 1, 2, f) != 2 || fread(exp, 1, 11, f) != 11) {
            fprintf(stderr, "truncated at %lu\n", i); fclose(f); return 2;
        }
        memcpy(g_zp, zp, 256);
        memcpy(g_snd_pk, pk_in, 8);
        g_snd_f2n = held[0];
        g_snd_c2n = held[1];
        g_BDB6 = aux[0];
        g_map_pend = aux[1];
        g_flow_screen = aux[2];
        g_flow_demo = aux[3];
        g_flow_map_req = aux[4];
        g_flow_leg_req = aux[5];
        porta = aux[6];
        fire = aux[7];

        switch (op) {
        case 0: gb_snd_boot(); break;
        case 1: gb_speed_engine(porta, fire); break;
        case 2: gb_snd_road_rule(); break;
        case 3: gb_snd_vbi(); break;
        case 4: gb_snd_tune(); break;
        case 5: gb_snd_frame(); break;
        case 6: gb_speed_head(porta); gb_speed_body(porta, fire); break;
        default: fprintf(stderr, "bad op %u at %lu\n", op, i); fclose(f); return 2;
        }

        memcpy(got, g_snd_pk, 8);
        got[8] = ZP(0x03);
        got[9] = g_snd_f2n;
        got[10] = g_snd_c2n;

        {
            int fail = 0;
            if (op == 0) {
                if (memcmp(got, exp, 8) != 0 || got[9] != exp[9] || got[10] != exp[10]) fail = 1;
            } else if (op == 1 || op == 6) {
                if (got[0] != exp[0] || got[1] != exp[1]) fail = 1;
            } else if (op == 2) {
                if (got[9] != exp[9] || got[10] != exp[10]) fail = 1;
            } else if (op == 3) {
                if (got[6] != exp[6] || got[7] != exp[7] || got[8] != exp[8]) fail = 1;
            } else if (op == 4) {
                if (memcmp(got, exp, 8) != 0) fail = 1;
            } else if (op == 5) {
                if (memcmp(got, exp, 11) != 0) fail = 1;
            }
            if (fail) {
                int k;
                bad++;
                if (shown < 12) {
                    shown++;
                    printf("MISMATCH vector %lu op %u porta %02X fire %02X flags(mp/sc/demo/mreq/lreq)=%u/%u/%u/%u/%u held=%02X/%02X\n"
                           "   zp: 02=%02X 03=%02X 17=%02X 5C=%02X 5D=%02X 69=%02X 77=%02X BDB6=%02X\n",
                           i, op, porta, fire, aux[1], aux[2], aux[3], aux[4], aux[5], held[0], held[1],
                           zp[0x02], zp[0x03], zp[0x17], zp[0x5C], zp[0x5D], zp[0x69], zp[0x77], aux[0]);
                    for (k = 0; k < 11; k++) if (got[k] != exp[k]) printf("   [%d] got %02X want %02X\n", k, got[k], exp[k]);
                }
            }
        }
    }
    fclose(f);
    printf("sound state host check: %lu vectors, %lu differ\n", count, bad);
    return bad ? 1 : 0;
}

