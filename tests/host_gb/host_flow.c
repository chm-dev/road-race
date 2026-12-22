/*
 * host_flow.c - host (x86) differential harness for the GB/GBC flow modules
 * (flow.c, race.c, map.c, standings.c, input.c).
 *
 * Vector file (tools/gb_host_flow.py):
 *   header: 'GBF1' + uint32 record count
 *   record: u8 nsteps, state (init), then nsteps x
 *             u8 op, u8 a0, u8 a1, u8 a2, u8 result[16], state (expected)
 *   The state layout is the packed struct below (SIZE 1474 bytes); it is the whole logic state
 *   the flow modules own (Atari zero page, high-RAM flow bytes, standings records, NES UI state).
 *   `result` is the zero-padded return value of the op (0..16 bytes).
 * Exit 1 on any mismatch.
 */
#include <stdio.h>
#include <string.h>

#include "state.h"
#include "flow.h"
#include "race.h"
#include "map.h"
#include "standings.h"
#include "input.h"

typedef struct __attribute__((packed)) {
    uint8_t zp[256];
    uint8_t msg;
    uint8_t stand_flag;
    uint8_t block[12];
    uint8_t et_text[6];
    uint8_t mph[3];
    uint8_t from_text[13];
    uint8_t to_text[13];
    uint8_t status_line[32];
    uint8_t maptext[77];
    uint8_t route;
    uint8_t t7564;
    uint8_t records[4][250];
    uint8_t visited[4];
    uint8_t status_idx;
    uint8_t place;
    uint8_t final_action;
    uint8_t screen;
    uint8_t newgame;
    uint8_t map_req;
    uint8_t tx_dirty;
    uint8_t leg_req;
    uint8_t reset_req;
    uint8_t prerace;
    uint8_t clk_rep;
    uint8_t dfrom;
    uint8_t dto;
    uint8_t map_pend;
    uint8_t map_pick;
    uint8_t map_c9;
    uint8_t demo;
    uint8_t demo_prev;
    uint8_t demo_hour;
    uint8_t demo_pad;
    uint8_t pause_active;
    uint8_t pause_sel;
    uint8_t pause_tick;
    uint8_t st_name[21];
    uint8_t st_cur;
    uint8_t st_ch;
    uint8_t st_touch;
    uint8_t st_phase;
    uint8_t st_view;
    uint8_t st_dirty;
    uint8_t st_lock;
    uint8_t st_arm;
    uint8_t pad;
    uint8_t pad_prev;
} State;

typedef char host_flow_state_size_check[(sizeof(State) == 1474) ? 1 : -1];

enum {
    OP_NOP = 0,
    OP_DEC_ADC = 1, OP_DEC_SBC = 2, OP_BCD_BIN = 3, OP_BIN_BCD = 4,
    OP_TIMER_TICK = 10, OP_TIMER_OUT = 11, OP_GAME_OVER = 12, OP_SET_STATUS_LINE = 13,
    OP_AVG_MPH = 14, OP_LEG_END = 15, OP_RACE_END_CHECK = 16, OP_FINAL_STANDINGS = 17,
    OP_STANDINGS_RANK = 18, OP_STANDINGS_INSERT = 19, OP_STANDINGS_SELECT = 20,
    OP_LEG_MILES = 21, OP_LEG_TIMER = 22, OP_MAP_SELECT_DEST = 23, OP_STATUS_INDEX = 24,
    OP_MAP_MARK = 25, OP_MAP_SCROLL = 26, OP_TUNE_STEP = 27, OP_NEW_GAME = 28,
    OP_SUB8000 = 29, OP_FROM_CITY = 30, OP_CITY_TEXT = 31, OP_FIELD_PLACE = 32,
    OP_ET_FORMAT = 33, OP_ET_TICK = 34, OP_TOD_TICK = 35, OP_FROM_TEXT_UPDATE = 36,
    OP_FLOW_INIT = 37, OP_STAND_RESET = 38, OP_NAME_COMMIT = 39,
    OP_INPUT_FRAME = 50, OP_INPUT_PORTA = 51, OP_INPUT_PORTA_MAP = 52, OP_INPUT_FIRE = 53,
    OP_INPUT_GBDK = 54,
    OP_MAP_RESET = 60, OP_MAP_BOOT = 61, OP_MAP_NEW_GAME = 62, OP_MAP_SELECT = 63,
    OP_MAP_LEG_END = 64, OP_MAP_FRAME = 65,
    OP_RACE_NEW_GAME = 66, OP_RACE_TUNE = 67, OP_FLOW_TIMER_CHECK = 68, OP_RACE_END = 69,
    OP_RACE_MAP_FRAME = 70, OP_RACE_CLK_INPUT = 71, OP_RACE_CLK_INPUT_GB = 72,
    OP_RACE_CLK_START = 73, OP_DRIVE_TIMER_TICK = 74,
    OP_ATTRACT_BOOT = 80, OP_ATTRACT_FRAME = 81, OP_PAUSE_FRAME = 82,
    OP_STAND_OPEN_FINAL = 90, OP_STAND_MAP_INPUT = 91, OP_STAND_SCREEN_FRAME = 92,
    OP_STAND_PROMPT_DRAWN = 93, OP_FLOW_BOOT = 94
};

static void load_state(const State *s)
{
    memcpy(g_zp, s->zp, 256);
    g_flow_msg = s->msg;
    g_flow_stand_flag = s->stand_flag;
    memcpy(g_flow_block, s->block, 12);
    memcpy(g_flow_et_text, s->et_text, 6);
    memcpy(g_flow_mph, s->mph, 3);
    memcpy(g_flow_from_text, s->from_text, 13);
    memcpy(g_flow_to_text, s->to_text, 13);
    memcpy(g_flow_status_line, s->status_line, 32);
    memcpy(g_flow_maptext, s->maptext, 77);
    g_flow_route = s->route;
    g_flow_7564 = s->t7564;
    memcpy(g_stand_records, s->records, 1000);
    memcpy(g_flow_visited, s->visited, 4);
    g_flow_status_idx = s->status_idx;
    g_flow_place = s->place;
    g_flow_final_action = s->final_action;
    g_flow_screen = s->screen;
    g_flow_newgame = s->newgame;
    g_flow_map_req = s->map_req;
    g_flow_tx_dirty = s->tx_dirty;
    g_flow_leg_req = s->leg_req;
    g_flow_reset_req = s->reset_req;
    g_flow_prerace = s->prerace;
    g_flow_clk_rep = s->clk_rep;
    g_flow_dfrom_city = s->dfrom;
    g_flow_dto_city = s->dto;
    g_map_pend = s->map_pend;
    g_map_pick = s->map_pick;
    g_map_c9 = s->map_c9;
    g_flow_demo = s->demo;
    g_flow_demo_prev = s->demo_prev;
    g_flow_demo_hour = s->demo_hour;
    g_flow_demo_pad = s->demo_pad;
    g_pause_active = s->pause_active;
    g_pause_sel = s->pause_sel;
    g_pause_tick = s->pause_tick;
    memcpy(g_stand_name, s->st_name, 21);
    g_stand_cur = s->st_cur;
    g_stand_ch = s->st_ch;
    g_stand_touch = s->st_touch;
    g_stand_phase = s->st_phase;
    g_stand_view = s->st_view;
    g_stand_dirty = s->st_dirty;
    g_stand_lock = s->st_lock;
    g_stand_arm = s->st_arm;
    g_input_pad = s->pad;
    g_input_prev = s->pad_prev;
}

static void store_state(State *s)
{
    memcpy(s->zp, g_zp, 256);
    s->msg = g_flow_msg;
    s->stand_flag = g_flow_stand_flag;
    memcpy(s->block, g_flow_block, 12);
    memcpy(s->et_text, g_flow_et_text, 6);
    memcpy(s->mph, g_flow_mph, 3);
    memcpy(s->from_text, g_flow_from_text, 13);
    memcpy(s->to_text, g_flow_to_text, 13);
    memcpy(s->status_line, g_flow_status_line, 32);
    memcpy(s->maptext, g_flow_maptext, 77);
    s->route = g_flow_route;
    s->t7564 = g_flow_7564;
    memcpy(s->records, g_stand_records, 1000);
    memcpy(s->visited, g_flow_visited, 4);
    s->status_idx = g_flow_status_idx;
    s->place = g_flow_place;
    s->final_action = g_flow_final_action;
    s->screen = g_flow_screen;
    s->newgame = g_flow_newgame;
    s->map_req = g_flow_map_req;
    s->tx_dirty = g_flow_tx_dirty;
    s->leg_req = g_flow_leg_req;
    s->reset_req = g_flow_reset_req;
    s->prerace = g_flow_prerace;
    s->clk_rep = g_flow_clk_rep;
    s->dfrom = g_flow_dfrom_city;
    s->dto = g_flow_dto_city;
    s->map_pend = g_map_pend;
    s->map_pick = g_map_pick;
    s->map_c9 = g_map_c9;
    s->demo = g_flow_demo;
    s->demo_prev = g_flow_demo_prev;
    s->demo_hour = g_flow_demo_hour;
    s->demo_pad = g_flow_demo_pad;
    s->pause_active = g_pause_active;
    s->pause_sel = g_pause_sel;
    s->pause_tick = g_pause_tick;
    memcpy(s->st_name, g_stand_name, 21);
    s->st_cur = g_stand_cur;
    s->st_ch = g_stand_ch;
    s->st_touch = g_stand_touch;
    s->st_phase = g_stand_phase;
    s->st_view = g_stand_view;
    s->st_dirty = g_stand_dirty;
    s->st_lock = g_stand_lock;
    s->st_arm = g_stand_arm;
    s->pad = g_input_pad;
    s->pad_prev = g_input_prev;
}

static void do_op(uint8_t op, uint8_t a0, uint8_t a1, uint8_t a2, uint8_t *res)
{
    uint8_t c;
    uint8_t hi;
    uint8_t lo;
    memset(res, 0, 16);
    switch (op) {
    case OP_NOP:
        break;
    case OP_DEC_ADC:
        res[0] = gb_dec_adc(a0, a1, a2, &c);
        res[1] = c;
        break;
    case OP_DEC_SBC:
        res[0] = gb_dec_sbc(a0, a1, a2, &c);
        res[1] = c;
        break;
    case OP_BCD_BIN:
        res[0] = gb_bcd_bin(a0);
        break;
    case OP_BIN_BCD:
        res[0] = gb_bin_bcd(a0);
        break;
    case OP_TIMER_TICK:
        gb_timer_tick();
        break;
    case OP_TIMER_OUT:
        gb_timer_out();
        break;
    case OP_GAME_OVER:
        gb_game_over_status();
        break;
    case OP_SET_STATUS_LINE:
        res[0] = gb_set_status_line(a0);
        break;
    case OP_AVG_MPH:
        res[0] = gb_avg_mph();
        break;
    case OP_LEG_END:
        res[0] = gb_leg_end(a0);
        break;
    case OP_RACE_END_CHECK:
        res[0] = gb_race_end_check();
        break;
    case OP_FINAL_STANDINGS:
        res[0] = gb_final_standings_check();
        break;
    case OP_STANDINGS_RANK:
        res[0] = gb_standings_rank(a0);
        break;
    case OP_STANDINGS_INSERT:
        gb_standings_insert(a0, a1);
        break;
    case OP_STANDINGS_SELECT:
        gb_standings_select_route(a0);
        break;
    case OP_LEG_MILES:
        gb_leg_miles_for(a0, &hi, &lo);
        res[0] = hi;
        res[1] = lo;
        break;
    case OP_LEG_TIMER:
        gb_leg_timer_load(a0, a1, a2, &hi, &lo);
        res[0] = hi;
        res[1] = lo;
        break;
    case OP_MAP_SELECT_DEST:
        res[0] = gb_map_select_dest(a0);
        break;
    case OP_STATUS_INDEX:
        res[0] = gb_status_index();
        break;
    case OP_MAP_MARK:
        gb_map_mark_leg(a0);
        break;
    case OP_MAP_SCROLL:
        gb_map_scroll();
        break;
    case OP_TUNE_STEP:
        res[0] = gb_tune_step();
        break;
    case OP_NEW_GAME:
        gb_new_game(a0);
        break;
    case OP_SUB8000:
        gb_sub_8000_state();
        break;
    case OP_FROM_CITY:
        res[0] = gb_from_city();
        break;
    case OP_CITY_TEXT:
        gb_city_text(a0, &res[0]);
        break;
    case OP_FIELD_PLACE:
        res[0] = gb_field_place();
        break;
    case OP_ET_FORMAT:
        gb_et_format();
        break;
    case OP_ET_TICK:
        gb_et_tick();
        break;
    case OP_TOD_TICK:
        gb_tod_tick();
        break;
    case OP_FROM_TEXT_UPDATE:
        gb_from_text_update();
        break;
    case OP_FLOW_INIT:
        gb_flow_init();
        break;
    case OP_STAND_RESET:
        gb_standings_reset();
        break;
    case OP_NAME_COMMIT:
        gb_stand_name_commit(a0, a1, g_stand_name);
        break;
    case OP_INPUT_FRAME:
        gb_input_frame(a0);
        break;
    case OP_INPUT_PORTA:
        res[0] = gb_input_porta(a0);
        break;
    case OP_INPUT_PORTA_MAP:
        res[0] = gb_input_porta_map(a0);
        break;
    case OP_INPUT_FIRE:
        res[0] = gb_input_fire(a0);
        break;
    case OP_INPUT_GBDK:
        res[0] = gb_pad_from_gbdk(a0);
        break;
    case OP_MAP_RESET:
        gb_map_reset();
        break;
    case OP_MAP_BOOT:
        gb_map_boot();
        break;
    case OP_MAP_NEW_GAME:
        gb_map_new_game();
        break;
    case OP_MAP_SELECT:
        res[0] = gb_map_select(a0);
        break;
    case OP_MAP_LEG_END:
        gb_map_leg_end();
        break;
    case OP_MAP_FRAME:
        res[0] = gb_map_frame(a0, a1);
        break;
    case OP_RACE_NEW_GAME:
        gb_race_new_game(a0);
        break;
    case OP_RACE_TUNE:
        res[0] = gb_race_tune();
        break;
    case OP_FLOW_TIMER_CHECK:
        res[0] = gb_flow_timer_check();
        break;
    case OP_RACE_END:
        gb_race_end();
        break;
    case OP_RACE_MAP_FRAME:
        res[0] = gb_race_map_frame();
        break;
    case OP_RACE_CLK_INPUT:
        gb_race_clk_input(a0, a1);
        break;
    case OP_RACE_CLK_INPUT_GB:
        gb_race_clk_input_gb(a0, a1);
        break;
    case OP_RACE_CLK_START:
        gb_race_clk_start();
        break;
    case OP_DRIVE_TIMER_TICK:
        res[0] = gb_drive_timer_tick();
        break;
    case OP_ATTRACT_BOOT:
        gb_attract_boot();
        break;
    case OP_ATTRACT_FRAME:
        res[0] = gb_attract_frame(a0);
        break;
    case OP_PAUSE_FRAME:
        res[0] = gb_pause_frame(a0, a1);
        break;
    case OP_STAND_OPEN_FINAL:
        gb_stand_open_final();
        break;
    case OP_STAND_MAP_INPUT:
        res[0] = gb_stand_map_input(a0, a1);
        break;
    case OP_STAND_SCREEN_FRAME:
        gb_stand_screen_frame(a0, a1);
        break;
    case OP_STAND_PROMPT_DRAWN:
        gb_stand_prompt_drawn();
        break;
    case OP_FLOW_BOOT:
        gb_flow_boot();
        break;
    default:
        fprintf(stderr, "bad op %u\n", op);
        break;
    }
}

int main(int argc, char **argv)
{
    FILE *f;
    unsigned char magic[4], hdr[4];
    unsigned long count, rec, step, bad = 0, shown = 0, cases = 0;
    State init;
    State exp;
    State got;
    unsigned char meta[4];
    unsigned char res[16];
    unsigned char res_exp[16];

    if (argc != 2) {
        fprintf(stderr, "usage: host_flow VECTORS.bin\n");
        return 2;
    }
    f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 2;
    }
    if (fread(magic, 1, 4, f) != 4 || memcmp(magic, "GBF1", 4) != 0) {
        fprintf(stderr, "bad magic\n");
        fclose(f);
        return 2;
    }
    if (fread(hdr, 1, 4, f) != 4) {
        fprintf(stderr, "truncated\n");
        fclose(f);
        return 2;
    }
    count = (unsigned long)hdr[0] | ((unsigned long)hdr[1] << 8) |
            ((unsigned long)hdr[2] << 16) | ((unsigned long)hdr[3] << 24);
    for (rec = 0; rec < count; rec++) {
        unsigned char nsteps;
        if (fread(&nsteps, 1, 1, f) != 1) {
            fprintf(stderr, "truncated\n");
            fclose(f);
            return 2;
        }
        if (fread(&init, 1, sizeof(init), f) != sizeof(init)) {
            fprintf(stderr, "truncated\n");
            fclose(f);
            return 2;
        }
        load_state(&init);
        for (step = 0; step < nsteps; step++) {
            if (fread(meta, 1, 4, f) != 4 || fread(res_exp, 1, 16, f) != 16 ||
                fread(&exp, 1, sizeof(exp), f) != sizeof(exp)) {
                fprintf(stderr, "truncated\n");
                fclose(f);
                return 2;
            }
            do_op(meta[0], meta[1], meta[2], meta[3], res);
            store_state(&got);
            cases++;
            if (memcmp(res, res_exp, 16) != 0 || memcmp(&got, &exp, sizeof(State)) != 0) {
                bad++;
                if (shown < 14) {
                    int k;
                    shown++;
                    printf("MISMATCH record %lu step %lu op %u args %02X %02X %02X: results",
                           rec, step, meta[0], meta[1], meta[2], meta[3]);
                    for (k = 0; k < 6; k++) {
                        printf(" %02X/%02X", res[k], res_exp[k]);
                    }
                    printf("\n");
                    if (memcmp(&got, &exp, sizeof(State)) != 0) {
                        const unsigned char *gp = (const unsigned char *)&got;
                        const unsigned char *ep = (const unsigned char *)&exp;
                        int shownb = 0;
                        for (k = 0; k < (int)sizeof(State); k++) {
                            if (gp[k] != ep[k]) {
                                if (shownb < 12) {
                                    printf("    state byte %d: got %02X want %02X\n", k, gp[k], ep[k]);
                                }
                                shownb++;
                            }
                        }
                    }
                }
            }
        }
    }
    fclose(f);
    printf("flow host check: %lu sequences, %lu steps, %lu differ\n", count, cases, bad);
    return bad ? 1 : 0;
}
