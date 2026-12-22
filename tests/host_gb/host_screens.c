/*
 * host_screens.c - host differential check of the GB/GBC non-gameplay screen composer (src/gb/screens.c).
 *
 * Reads vectors written by tools/gb_host_screens.py, pokes the flow state globals, calls
 * gb_screen_snapshot() for the map and standings/name-entry/route-view layouts in both GBC and DMG
 * modes and compares the full tile bytes (256 tiles x 16 B), the 1024-byte BG map, the 1024-byte
 * GBC attribute map and the dynamic map-marker state (40 OAM entries, GBC OBJ palette 0 words,
 * DMG OBP0 byte, marker sprite tile bytes) with the independent Python reference.  Exit 1 on
 * mismatch.
 *
 * Vector format: "GBS1", uint32 count; per record:
 *   uint8 state[128] (state[108] = g_render_theme, state[109..127] = the 19 g_dash_vals bytes),
 *   uint8 cgb, uint8 kind, uint8 pad[2],
 *   uint8 tiles[4096], uint8 tilemap[1024], uint8 attr[1024],
 *   uint8 oam[160], uint8 obj_pal[8] (4 little-endian RGB555 words), uint8 obp0,
 *   uint8 marker_tiles[96]
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "screens.h"
#include "render.h"
#include "game/state.h"
#include "game/flow.h"
#include "game/race.h"
#include "game/standings.h"

/* flow state globals referenced by screens.c (normally defined by state.c / flow.c / race.c /
 * standings.c; the snapshot composer only reads them) */
uint8_t g_zp[256];
uint8_t g_flow_route;
uint8_t g_flow_mph[3];
uint8_t g_flow_from_text[13];
uint8_t g_flow_to_text[13];
uint8_t g_flow_status_line[32];
uint8_t g_flow_status_idx;
uint8_t g_flow_place;
uint8_t g_flow_final_action;
uint8_t g_flow_screen;
uint8_t g_flow_dfrom_city;
uint8_t g_flow_dto_city;
uint8_t g_flow_visited[4];
uint8_t g_stand_name[GB_STAND_CELLS];
uint8_t g_stand_cur;
uint8_t g_stand_ch;
uint8_t g_stand_phase;
uint8_t g_stand_view;

/* dashboard theme + current values (normally filled by the renderer driving frame) */
uint8_t g_render_theme;
gb_dash_vals_t g_dash_vals;

#define ST_BYTES 128
#define OFF_CGB     ST_BYTES
#define OFF_KIND    (ST_BYTES + 1)
#define OFF_DATA    (ST_BYTES + 4)
#define OFF_TILES   (OFF_DATA)
#define OFF_MAP     (OFF_TILES + 4096)
#define OFF_ATTR    (OFF_MAP + 1024)
#define OFF_OAM     (OFF_ATTR + 1024)
#define OFF_OBJPAL  (OFF_OAM + 160)
#define OFF_OBP0    (OFF_OBJPAL + 8)
#define OFF_MTILES  (OFF_OBP0 + 1)
#define REC_BYTES   (OFF_MTILES + 96)

static uint8_t tiles[4096];
static uint8_t tilemap[1024];
static uint8_t attr[1024];
static uint8_t oam[160];
static uint8_t objpal[8];
static uint8_t obp0;
static uint8_t marker_tiles[96];

int main(int argc, char **argv)
{
    FILE *f;
    uint8_t hdr[4];
    uint32_t n, rec;
    uint8_t *buf;
    unsigned fail_tiles = 0, fail_map = 0, fail_attr = 0;
    unsigned fail_oam = 0, fail_objpal = 0, fail_obp0 = 0, fail_mtiles = 0;
    uint8_t snaps = 0;
    gb_scr_snapshot_t *snap;
    uint8_t *st;

    if (argc < 2) {
        fprintf(stderr, "usage: %s vectors.bin\n", argv[0]);
        return 2;
    }
    f = fopen(argv[1], "rb");
    if (!f) {
        fprintf(stderr, "cannot open %s\n", argv[1]);
        return 2;
    }
    if (fread(hdr, 1, 4, f) != 4 || memcmp(hdr, "GBS1", 4) != 0 || fread(&n, 4, 1, f) != 1) {
        fprintf(stderr, "bad vector header\n");
        return 2;
    }
    buf = (uint8_t *)malloc(REC_BYTES);
    snap = (gb_scr_snapshot_t *)malloc(sizeof(gb_scr_snapshot_t));
    if (!buf || !snap) {
        return 2;
    }
    for (rec = 0; rec < n; rec++) {
        uint8_t cgb, kind;
        uint16_t i;
        if (fread(buf, 1, REC_BYTES, f) != REC_BYTES) {
            fprintf(stderr, "short vector file at record %u\n", (unsigned)rec);
            return 2;
        }
        st = buf;
        cgb = buf[OFF_CGB];
        kind = buf[OFF_KIND];
        memset(g_zp, 0, sizeof(g_zp));
        memset(g_stand_name, 0, sizeof(g_stand_name));
        g_zp[0x02] = st[12];
        memcpy(&g_zp[0x6E], st + 14, 6);
        ZP(0xAE) = st[4];
        g_flow_screen = st[2];
        g_flow_route = st[3];
        g_stand_phase = st[5];
        g_stand_cur = st[6];
        g_stand_ch = st[7];
        g_stand_view = st[8];
        g_flow_final_action = st[9];
        g_flow_status_idx = st[10];
        g_flow_place = st[11];
        memcpy(g_flow_mph, st + 20, 3);
        memcpy(g_flow_from_text, st + 23, 13);
        memcpy(g_flow_to_text, st + 36, 13);
        memcpy(g_flow_status_line, st + 49, 32);
        memcpy(g_stand_name, st + 81, 21);
        g_flow_dfrom_city = st[102];
        g_flow_dto_city = st[103];
        memcpy(g_flow_visited, st + 104, 4);
        g_render_theme = st[108];
        memcpy(g_dash_vals.v, st + 109, GB_DASH_VAR_COUNT);
        memcpy(tiles, buf + OFF_TILES, 4096);
        memcpy(tilemap, buf + OFF_MAP, 1024);
        memcpy(attr, buf + OFF_ATTR, 1024);
        memcpy(oam, buf + OFF_OAM, 160);
        memcpy(objpal, buf + OFF_OBJPAL, 8);
        obp0 = buf[OFF_OBP0];
        memcpy(marker_tiles, buf + OFF_MTILES, 96);

        gb_screen_snapshot(snap, cgb, kind);
        snaps++;
        for (i = 0; i < 4096; i++) {
            if (snap->tiles[i / 16][i % 16] != tiles[i]) {
                fail_tiles++;
                if (fail_tiles <= 8) {
                    printf("tile mismatch rec %u cgb %u kind %u tile %u byte %u: got %02X want %02X\n",
                           (unsigned)rec, cgb, kind, (unsigned)(i / 16), (unsigned)(i % 16),
                           snap->tiles[i / 16][i % 16], tiles[i]);
                }
                break;
            }
        }
        for (i = 0; i < 1024; i++) {
            if (snap->tilemap[i] != tilemap[i]) {
                fail_map++;
                if (fail_map <= 8) {
                    printf("map mismatch rec %u cgb %u kind %u cell %u (row %u col %u): got %u want %u\n",
                           (unsigned)rec, cgb, kind, (unsigned)i, (unsigned)(i / 32), (unsigned)(i % 32),
                           snap->tilemap[i], tilemap[i]);
                }
                break;
            }
        }
        for (i = 0; i < 1024; i++) {
            if (snap->attr[i] != attr[i]) {
                fail_attr++;
                if (fail_attr <= 8) {
                    printf("attr mismatch rec %u cgb %u kind %u cell %u: got %u want %u\n",
                           (unsigned)rec, cgb, kind, (unsigned)i, snap->attr[i], attr[i]);
                }
                break;
            }
        }
        for (i = 0; i < 160; i++) {
            if (snap->oam[i] != oam[i]) {
                fail_oam++;
                if (fail_oam <= 8) {
                    printf("marker OAM mismatch rec %u cgb %u kind %u byte %u: got %02X want %02X\n",
                           (unsigned)rec, cgb, kind, (unsigned)i, snap->oam[i], oam[i]);
                }
                break;
            }
        }
        for (i = 0; i < 4; i++) {
            uint16_t got = snap->obj_pal[i];
            uint16_t want = (uint16_t)(objpal[i * 2] | ((uint16_t)objpal[i * 2 + 1] << 8));
            if (got != want) {
                fail_objpal++;
                if (fail_objpal <= 8) {
                    printf("marker palette mismatch rec %u cgb %u kind %u colour %u: got %04X want %04X\n",
                           (unsigned)rec, cgb, kind, (unsigned)i, got, want);
                }
                break;
            }
        }
        if (snap->obp0 != obp0) {
            fail_obp0++;
            if (fail_obp0 <= 8) {
                printf("marker OBP0 mismatch rec %u cgb %u kind %u: got %02X want %02X\n",
                       (unsigned)rec, cgb, kind, snap->obp0, obp0);
            }
        }
        for (i = 0; i < 96; i++) {
            if (snap->marker_tiles[i] != marker_tiles[i]) {
                fail_mtiles++;
                if (fail_mtiles <= 8) {
                    printf("marker tile mismatch rec %u cgb %u kind %u byte %u: got %02X want %02X\n",
                           (unsigned)rec, cgb, kind, (unsigned)i, snap->marker_tiles[i], marker_tiles[i]);
                }
                break;
            }
        }
    }
    free(buf);
    free(snap);
    fclose(f);
    printf("vectors %u (%u snapshots): tile %u, map %u, attr %u, OAM %u, OBJ palette %u, OBP0 %u, "
           "marker tile %u mismatches\n",
           (unsigned)n, (unsigned)snaps, fail_tiles, fail_map, fail_attr, fail_oam, fail_objpal,
           fail_obp0, fail_mtiles);
    return (fail_tiles || fail_map || fail_attr || fail_oam || fail_objpal || fail_obp0 ||
            fail_mtiles) ? 1 : 0;
}
