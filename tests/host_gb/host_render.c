/*
 * host_render.c - host differential check of the GB driving-screen renderer core (src/gb/render.c).
 *
 * Reads vectors written by tools/gb_host_render.py (real traced frames + seeded random states),
 * calls gb_render_build_frame() for both machine modes (GBC palette events / DMG BGP events) and
 * compares the 144-entry {SCX, SCY} table and the colour schedule the events describe (per-row
 * GBC BG palette words and per-row DMG BGP byte) with the Python reference.  Exit 1 on mismatch.
 *
 * Vector format: "GBH1", uint32 count; per record:
 *   uint8 zp[256], uint8 lms_lo, uint8 lms_hi, uint8 msg, uint8 theme, uint8 pad[4]
 *   uint8 exp_table[288]   (scx, scy per display line)
 *   uint8 exp_gbc[1792]    (per display row 0..111: 4 LE words palette 0, 4 LE words palette 1)
 *   uint8 exp_dmg[144]     (BGP per display row 0..143)
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "render.h"
#include "game/state.h"

static uint8_t exp_table[288];
static uint8_t exp_gbc[1792];
static uint8_t exp_dmg[144];

static uint16_t rd16(const uint8_t *p)
{
    return (uint16_t)(p[0] | ((uint16_t)p[1] << 8));
}

static void apply_gbc_event(uint16_t pal[8][4], const uint8_t *ev)
{
    uint8_t type = ev[0];
    uint8_t arg = ev[1];
    uint8_t i;
    if (type == GB_EV_FULL_PAL) {
        for (i = 0; i < 4; i++) {
            pal[arg & 7u][i] = rd16(&ev[2 + 2 * i]);
        }
    } else if (type == GB_EV_BAND) {
        uint16_t w = rd16(&ev[2]);
        pal[arg & 7u][1] = w;
        pal[arg & 7u][2] = w;
    }
}

int main(int argc, char **argv)
{
    FILE *f;
    uint8_t hdr[4];
    uint32_t n, rec;
    int failures = 0;
    uint32_t fail_table = 0, fail_gbc = 0, fail_dmg = 0;
    uint8_t *buf;

    if (argc < 2) {
        fprintf(stderr, "usage: %s vectors.bin\n", argv[0]);
        return 2;
    }
    f = fopen(argv[1], "rb");
    if (!f) {
        fprintf(stderr, "cannot open %s\n", argv[1]);
        return 2;
    }
    if (fread(hdr, 1, 4, f) != 4 || memcmp(hdr, "GBH1", 4) != 0 || fread(&n, 4, 1, f) != 1) {
        fprintf(stderr, "bad vector header\n");
        return 2;
    }
    buf = (uint8_t *)malloc(256 + 8 + 288 + 1792 + 144);
    if (!buf) return 2;
    for (rec = 0; rec < n; rec++) {
        uint8_t *p = buf;
        uint8_t i, row;
        uint8_t mode;
        if (fread(buf, 1, 256 + 8 + 288 + 1792 + 144, f) != 256 + 8 + 288 + 1792 + 144) {
            fprintf(stderr, "short vector file at record %u\n", rec);
            return 2;
        }
        memcpy(g_zp, p, 256);
        p += 256;
        g_hzlo = p[0];
        g_hzhi = p[1];
        g_render_msg = p[2] ? 1u : 0u;
        g_render_theme = p[3] & 1u;
        p += 8;
        memcpy(exp_table, p, 288);
        p += 288;
        memcpy(exp_gbc, p, 1792);
        p += 1792;
        memcpy(exp_dmg, p, 144);

        for (mode = 0; mode < 2; mode++) {
            uint8_t *bk;
            uint8_t *evs;
            /* mode 0 = GBC palette events, mode 1 = DMG BGP events */
            g_render_cgb = (uint8_t)(mode == 0 ? 1u : 0u);
            g_build_bank = 0u;
            gb_render_build_frame();
            bk = gb_render_bank(0u);
            evs = &bk[GB_RBANK_EVENTS_OFF];
            /* table */
            for (row = 0; row < 144; row++) {
                if (bk[GB_RBANK_SCX_OFF + row] != exp_table[row * 2] || bk[GB_RBANK_SCY_OFF + row] != exp_table[row * 2 + 1]) {
                    fail_table++;
                    if (fail_table <= 4) {
                        printf("table mismatch rec %u mode %u row %u: got %u,%u want %u,%u (zp $2B=%02X $33=%02X $34=%02X lms=%02X%02X)\n",
                               (unsigned)rec, mode, row, bk[GB_RBANK_SCX_OFF + row], bk[GB_RBANK_SCY_OFF + row], exp_table[row * 2],
                               exp_table[row * 2 + 1], g_zp[0x2B], g_zp[0x33], g_zp[0x34], g_hzhi, g_hzlo);
                    }
                    break;
                }
            }
            if (mode == 0) {
                uint16_t pal[8][4];
                memset(pal, 0, sizeof(pal));
                apply_gbc_event(pal, &evs[0 * GB_RBANK_EVENT_SIZE]);
                apply_gbc_event(pal, &evs[1 * GB_RBANK_EVENT_SIZE]);
                for (row = 0; row < 144; row++) {
                    uint8_t ev;
                    if (row > 0) {
                        ev = bk[GB_RBANK_EV_OFF + row];
                        if (ev) {
                            if (ev >= GB_RBANK_EVENT_COUNT) {
                                fail_gbc++;
                                break;
                            }
                            apply_gbc_event(pal, &evs[ev * GB_RBANK_EVENT_SIZE]);
                        }
                    }
                    if (row < 112) {
                        uint8_t j;
                        for (j = 0; j < 4; j++) {
                            if (pal[0][j] != rd16(&exp_gbc[row * 16 + 2 * j]) ||
                                pal[1][j] != rd16(&exp_gbc[row * 16 + 8 + 2 * j])) {
                                fail_gbc++;
                                if (fail_gbc <= 4) {
                                    printf("gbc palette mismatch rec %u row %u pal %u idx %u: got 0=%04X 1=%04X want 0=%04X 1=%04X\n",
                                           (unsigned)rec, row, j, j, pal[0][j], pal[1][j],
                                           rd16(&exp_gbc[row * 16 + 2 * j]), rd16(&exp_gbc[row * 16 + 8 + 2 * j]));
                                }
                                j = 4;
                                row = 144;
                            }
                        }
                    }
                }
            } else {
                uint8_t bgp = evs[0 * GB_RBANK_EVENT_SIZE + 1];
                if (evs[0] != GB_EV_BGP) {
                    fail_dmg++;
                }
                for (row = 0; row < 144; row++) {
                    uint8_t ev;
                    if (row > 0) {
                        ev = bk[GB_RBANK_EV_OFF + row];
                        if (ev) {
                            if (ev >= GB_RBANK_EVENT_COUNT) {
                                fail_dmg++;
                                break;
                            }
                            {
                                uint8_t *ep = &evs[ev * GB_RBANK_EVENT_SIZE];
                                if (ep[0] == GB_EV_BGP || ep[0] == GB_EV_BGP_WINOFF || ep[0] == GB_EV_DASH_BGP) {
                                    bgp = ep[1];
                                } else if (ep[0] != GB_EV_WINOFF && ep[0] != GB_EV_DASH) {
                                    fail_dmg++;
                                }
                            }
                        }
                    }
                    if (bgp != exp_dmg[row]) {
                        fail_dmg++;
                        if (fail_dmg <= 4) {
                            printf("dmg bgp mismatch rec %u row %u: got %02X want %02X (theme %u)\n",
                                   (unsigned)rec, row, bgp, exp_dmg[row], g_render_theme);
                        }
                        break;
                    }
                }
            }
        }
        (void)i;
    }
    free(buf);
    fclose(f);
    printf("vectors %u: table mismatches %u, gbc colour mismatches %u, dmg colour mismatches %u\n",
           (unsigned)n, (unsigned)fail_table, (unsigned)fail_gbc, (unsigned)fail_dmg);
    if (fail_table || fail_gbc || fail_dmg) {
        failures = 1;
    }
    return failures;
}
