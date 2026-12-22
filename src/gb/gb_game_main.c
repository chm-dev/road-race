/*
 * gb_game_main.c - integrated game loop of the Road Race GB/GBC port (ROM bank 14, GB_BANKED).
 *
 * gb_game_run(cgb) is called from main() (bank 0) after DISPLAY_OFF / GBC detect / cpu_fast.
 * Boot: SRAM on (g_stand_records lives at $A000), Atari zero-page boot state (the NES
 * src/nes/gen/road_state.s start values: $79 = 15, $09/$0A band table, $5C = $80, ...),
 * platform boot (tiles/map/palettes, display off), sound boot, flow boot (flow/race/map/stand
 * init, route 1, new game, attract boot), prime both render banks, LCD on, VBlank + STAT mode-0
 * interrupts.  The first frames are the attract driving demo.
 *
 * Main loop (see src/gb/game/README.md "Platform call order"):
 *   vsync(); gb_frame_counter++;
 *   g_test_ctl bit0 set -> render-only test mode (driving_check.mjs): the hook globals
 *   g_msg_index / g_render_theme / g_render_hz_set are forced, nothing else moves, sprites off.
 *   else one game frame:
 *     pad = gb_pad_from_gbdk(joypad()) -> gb_input_frame(pad)
 *     attract: eff = gb_attract_frame(pad); leaving the demo falls into the map path the same
 *              frame; otherwise the driving path with the synthetic pad and demo = 1.
 *     map path (g_map_pend): gb_map_frame(pad, prev); screens enter on g_flow_map_req (map for
 *              g_flow_screen == 0, standings/route view otherwise) else the matching frame
 *              function; gb_snd_frame(); gb_snd_plat_frame(); then a pending g_flow_leg_req:
 *              leg-start state init + clear + flag the video upload for the next driving frame.
 *     driving path: leave the active screen first; leg-start state init when the attract demo
 *              asks for it (g_flow_leg_req is cleared after gb_snd_frame); pending video upload
 *              (theme, horizon pool, sprite set; display off); gb_pause_frame(pad, prev) when
 *              not in the demo (paused -> pause menu window rows, no logic/sound/OAM); then
 *              ZP(0x02)++ / ZP(0x2F) ^= 0x80, gb_flow_timer_check(), drive frame logic
 *              (gb_drive_frame_logic(porta, fire, demo)), message select (gb_msg_select),
 *              gb_snd_frame(), gb_snd_plat_frame(), gb_oam_build() + OAM tile remap (DMG),
 *              render services (message line, theme/pool from state, OBJ on, sprite palette
 *              compare, dashboard poll), build the other render bank.
 *   g_flow_reset_req (pause EXIT, final standings START) or GB_PAUSE_EXIT -> soft reset to the
 *   attract demo at the end of the frame.
 *
 * Pause menu: the three-row window layer (rows 0..23, window switch-off event row 24) shows
 * PAUSE / RESUME / EXIT; the selected entry (g_pause_sel, g_pause_tick) blinks.  The 27 extracted
 * message glyphs contain no X, so the generator adds a 28th glyph tile (X, tile GB_TILE_GLYPH+27
 * = 181) for EXIT.  The render bank's message byte is forced on and g_render_win_off = 24 while
 * paused.
 *
 * Sprite tiles: gb_spr_upload_set(set) (bank 13) copies the 8x16 tile pairs of the leg's
 * combined day+night set (gb_spr_set_leg()) to VRAM: GBC bank 1 at tile 2*i, DMG at tile 2*i for
 * 2*i < 128 and at tile 2*i + 54 above (slot 181 unused).  OAM tile bytes (written by the sprites
 * agent as pair*2) get the same DMG remap here.
 */
#include <gb/gb.h>
#include <stdint.h>
#include "render.h"
#include "gb_platform.h"
#include "screens.h"
#include "gb_spr_upload.h"
#include "game/state.h"
#include "game/flow.h"
#include "game/map.h"
#include "game/race.h"
#include "game/input.h"
#include "game/message.h"
#include "game/traffic.h"
#include "game/drive_frame.h"
#include "game/sprites.h"
#include "game/sound_state.h"
#include "gbsound.h"
#include "gen/gb_render_data.h"
#include "gen/gb_boot_state.h"

#pragma bank 14

/* hooks owned by main.c */
extern volatile uint16_t gb_frame_counter;
extern uint8_t g_test_ctl;
uint8_t g_test_frames;   /* test-mode frame counter (driving_check waits for the mode switch) */
uint8_t g_scr_active;    /* shadow of screen_plat active state: set on screen enter, cleared on leave */
extern uint8_t g_render_is_cgb;
extern uint8_t g_msg_index;
extern uint8_t g_msg_shown;
extern uint8_t g_render_hz_set;
extern uint8_t g_hz_loaded;
extern uint8_t g_theme_loaded;
extern uint8_t g_bank_ready;

/* window height selector read by render_build.c: row where the message window is switched off
 * (8 = one message row, 24 = the three-row pause menu) */
/* GBC object palette shadow (written by the VBlank handler when dirty) */
extern uint8_t g_spr_pal_n;  /* defined in sprites.c */
extern uint8_t h_tab_base;      /* HRAM mirror of g_tab_base (main.c), read by the STAT ISR */
uint8_t g_spr_pal_dirty;

static uint8_t s_prev_pad;
/* profiling-only hook (tests/gb/gbc_probe.mjs): bit0 hold driving logic, bit1 hold sound,
 * bit2 hold OAM build, bit3 hold OAM finish, bit4 hold builder, bit5 hold render services,
 * bit6 hold pad/input, bit7 hold attract demo frame.  Default 0; never read by the game tests. */
uint8_t g_probe_ctl;
static uint8_t s_leg_video_pending;   /* leg started: upload theme/pool/sprite set on the driving frame */
static uint8_t s_leg_clear_req;       /* clear g_flow_leg_req after this frame's gb_snd_frame */
static uint8_t s_reset_pending;
static uint8_t s_force_pal;           /* returning from a screen: rewrite the GBC object palettes */
static uint8_t s_pause_rows;          /* window rows 1/2 hold pause text: blank them after the pause */
static uint8_t s_pause_r1 = 0xFFu;    /* staged pause rows (only re-stage on change) */
static uint8_t s_pause_r2 = 0xFFu;

/* ---- Atari zero-page boot state (generated from the NES road_state.s start values) ---- */
static void boot_state(void)
{
    gb_boot_state_init();
    gb_random_seed();
}

/* ---- theme / horizon pool derived from the Atari state ---- */
static uint8_t theme_from_state(void)
{
    uint8_t g = ZP(0x42);
    /* NES city.s _rd_city_col: night = ground colour $42 of 0 or 6 */
    return (uint8_t)((g == 0u || g == 6u) ? 1u : 0u);
}

static uint8_t pool_set_from_state(void)
{
    uint16_t lms = (uint16_t)(((uint16_t)g_hzhi << 8) | (uint16_t)g_hzlo);
    if ((ZP(0x34) & 0x80u) && lms >= 0x2400u) {
        uint8_t c = (uint8_t)(6u + ((ZP(0x3D) < 24u) ? ZP(0x3D) : 24u));
        if (c >= 25u) {
            c = 0u;
        }
        return c;
    }
    {
        uint8_t t = ZP(0x30);
        if (t < 9u) {
            t = 9u;
        }
        if (t > 14u) {
            t = 14u;
        }
        return (uint8_t)(t - 9u);
    }
}

/* ---- leg start: NES _rd_reset's _rd_leg_state / _rd_speed_leg / _tr_leg / sprite leg init ---- */
static void leg_state_init(void)
{
    ZP(0x30) = (uint8_t)((uint8_t)(ZP(0xA8) >> 4) + 8u);
    g_hzlo = 0x67u;
    g_hzhi = 0x22u;
    ZP(0x33) = 8u;
    ZP(0x34) = 0u;
    ZP(0x5D) = 0u;
    ZP(0x6C) = 0u;
    ZP(0x20) &= 0x9Fu;
    /* NES speed.s _rd_speed_leg */
    ZP(0x1F) = 0u;
    ZP(0x5F) = 0u;
    ZP(0x69) = 0u;
    ZP(0x1C) = 0u;
    ZP(0x15) = 0u;
    ZP(0x29) = 0u;
    ZP(0x12) = 0x10u;
    ZP(0xAC) = 0x52u;                   /* idle rpm (NES _ds_ac) */
    /* Atari fire-on-map CLC/ROR on $3E: bit 7 left clear for the driving frames */
    ZP(0x3E) = (uint8_t)(ZP(0x3E) >> 1);
    gb_traffic_leg();
    gb_spr_leg_init();
}

/* the platform part of the leg start: display off, theme + horizon pool + sprite set upload */
static void leg_video_init(void)
{
    uint8_t t = theme_from_state();
    uint8_t ps = pool_set_from_state();
    uint8_t set;
    wait_vbl_done();
    gb_plat_set_lcdc_local(g_render_is_cgb, 0u);
    gb_plat_set_theme(t, g_render_is_cgb);
    g_theme_loaded = t;
    g_render_theme = t;
    gb_plat_load_pool(ps);
    g_hz_loaded = ps;
    g_render_hz_set = ps;
    set = gb_spr_set_leg();
    gb_spr_select(set);
    gb_spr_upload_set(set);
    gb_plat_set_lcdc_local(g_render_is_cgb, 1u);
    gb_plat_obj(1u);
}

/* ---- sprites: DMG OAM tile remap + GBC palette shadow copy ---- */
static void oam_finish(void)
{
#ifdef PLATFORM_GBC_ONLY
    s_force_pal = 0u;             /* GBC: VBlank flushes object palettes straight from g_spr_pal */
#else
    uint8_t i;
    if (g_render_is_cgb) {
        s_force_pal = 0u;         /* GBC: VBlank flushes object palettes straight from g_spr_pal */
        return;
    }
    {
        uint8_t *p = g_spr_oam;
        for (i = 0u; i < 40u; i++) {
            uint8_t t = p[2];
            if (t >= 128u) {
                p[2] = (uint8_t)(t + 54u);
            }
            p += 4;
        }
    }
    s_force_pal = 0u;
#endif
}

/* ---- hot-path inlines of bank-10 input/message helpers (avoid 6 banked calls per game frame) ---- */
static uint8_t pad_from_keys(uint8_t keys)
{
    uint8_t pad = 0u;
    if (keys & 0x10u) pad |= GB_PAD_A;
    if (keys & 0x20u) pad |= GB_PAD_B;
    if (keys & 0x40u) pad |= GB_PAD_SELECT;
    if (keys & 0x80u) pad |= GB_PAD_START;
    if (keys & 0x04u) pad |= GB_PAD_UP;
    if (keys & 0x08u) pad |= GB_PAD_DOWN;
    if (keys & 0x02u) pad |= GB_PAD_LEFT;
    if (keys & 0x01u) pad |= GB_PAD_RIGHT;
    return pad;
}

static uint8_t input_porta_fast(uint8_t pad)
{
    uint8_t porta;
    if (pad & GB_PAD_SELECT) {
        return 0xFFu;
    }
    porta = 0xFFu;
    if (pad & GB_PAD_UP) porta &= (uint8_t)~0x01u;
    if (pad & GB_PAD_LEFT) porta &= (uint8_t)~0x04u;
    if (pad & GB_PAD_RIGHT) porta &= (uint8_t)~0x08u;
    if (pad & GB_PAD_B) {
        porta |= 0x01u;
        porta &= (uint8_t)~0x02u;
    }
    return porta;
}

static uint8_t msg_select_fast(uint8_t demo)
{
    uint8_t y;
    if (demo) return GB_MSG_ATTRACT;
    if (!(ZP(0x5C) & 0x80u)) {
        return ZP(0x5D) ? 9u : GB_MSG_ATTRACT;
    }
    if (ZP(0x5D)) return 1u;
    if ((ZP(0x17) & 0xC0u) == 0xC0u && ZP(0x5F) == 0u && ZP(0x76) == 0u) {
        return (ZP(0x15) & 0x40u) ? 10u : 7u;
    }
    if (ZP(0x20) & 0x40u) return 11u;
    if (ZP(0x3A) != 0u) {
        y = ZP(0x1A);
        if (y >= 2u || ((ZP(0x3A) & 0xF0u) && (ZP(0x3A) & 0x0Fu) < 2u)) {
            return (ZP(0x20) & 0x01u) ? 8u : 12u;
        }
    }
    if (ZP(0x1B) & 0x40u) return ZP(0x23) ? 4u : 5u;
    if (ZP(0x1B) & 0x80u) return 6u;
    if (ZP(0x17) & 0x80u) return 3u;
    if (ZP(0x3A) == 0x13u || ZP(0x3A) == 0x12u) return 13u;
    if (ZP(0x23) < 9u) return 2u;
    return 0u;
}

/* ---- spring build helper (never build while a finished bank waits to be published) ---- */
static void build_next_bank(void)
{
    if (!(g_test_ctl & 2u) && !g_bank_ready) {
        g_build_bank = (uint8_t)(g_active_bank ^ 1u);
        gb_render_build_frame_fast();
        g_bank_ready = 1u;
    }
}

/* ---- render-only test mode (g_test_ctl bit0): stage-0 semantics for driving_check.mjs ---- */
static void test_mode_frame(void)
{
    g_test_frames = (uint8_t)(g_test_frames + 1u);
    gb_plat_obj(0u);
    g_render_win_off = 8u;
    if (s_pause_rows) {
        gb_plat_msg_prepare_row(1u, 0u);
        gb_plat_msg_prepare_row(2u, 0u);
        s_pause_rows = 0u;
        s_pause_r1 = 0xFFu;
        s_pause_r2 = 0xFFu;
    }
    if (g_msg_index != g_msg_shown) {
        if (g_msg_index < GB_MSG_COUNT) {
            gb_plat_msg_prepare(g_msg_index);
        }
        g_msg_shown = g_msg_index;
    }
    g_render_msg = (uint8_t)((g_msg_index < GB_MSG_COUNT) ? 1u : 0u);
    if ((uint8_t)(g_render_theme & 1u) != g_theme_loaded) {
        wait_vbl_done();
        gb_plat_set_lcdc_local(g_render_is_cgb, 0u);
        gb_plat_set_theme((uint8_t)(g_render_theme & 1u), g_render_is_cgb);
        g_theme_loaded = (uint8_t)(g_render_theme & 1u);
        gb_plat_set_lcdc_local(g_render_is_cgb, 1u);
    }
    if (g_render_hz_set != g_hz_loaded) {
        wait_vbl_done();
        gb_plat_set_lcdc_local(g_render_is_cgb, 0u);
        gb_plat_load_pool(g_render_hz_set);
        g_hz_loaded = g_render_hz_set;
        gb_plat_set_lcdc_local(g_render_is_cgb, 1u);
    }
    build_next_bank();
    if (g_dash_active) {
        gb_plat_dash_poll(&g_dash_vals, g_render_is_cgb, (uint8_t)(g_render_theme & 1u));
    }
}

/* ---- driving-screen render services (state-derived; test mode never calls this) ---- */
static void game_render_services(void)
{
    uint8_t t, ps;

    if (g_msg_index != g_msg_shown) {
        if (g_msg_index < GB_MSG_COUNT) {
            gb_plat_msg_prepare(g_msg_index);
        }
        g_msg_shown = g_msg_index;
    }
    g_render_msg = (uint8_t)((g_msg_index < GB_MSG_COUNT) ? 1u : 0u);
    g_render_win_off = 8u;
    if (s_pause_rows) {
        gb_plat_msg_prepare_row(1u, 0u);
        gb_plat_msg_prepare_row(2u, 0u);
        s_pause_rows = 0u;
        s_pause_r1 = 0xFFu;
        s_pause_r2 = 0xFFu;
    }
    t = theme_from_state();
    if (t != g_theme_loaded) {
        wait_vbl_done();
        gb_plat_set_lcdc_local(g_render_is_cgb, 0u);
        gb_plat_set_theme(t, g_render_is_cgb);
        g_theme_loaded = t;
        gb_plat_set_lcdc_local(g_render_is_cgb, 1u);
    }
    g_render_theme = t;
    ps = pool_set_from_state();
    if (ps != g_hz_loaded) {
        wait_vbl_done();
        gb_plat_set_lcdc_local(g_render_is_cgb, 0u);
        gb_plat_load_pool(ps);
        g_hz_loaded = ps;
        gb_plat_set_lcdc_local(g_render_is_cgb, 1u);
    }
    g_render_hz_set = ps;
    gb_plat_obj(1u);
    if (g_dash_active) {
        gb_plat_dash_poll(&g_dash_vals, g_render_is_cgb, (uint8_t)(t & 1u));
    }
}

/* ---- pause menu overlay (window rows 0..2): PAUSE / RESUME / STOP, selected entry blinks ---- */
static void pause_rows_stage(void)
{
    uint8_t blink = (uint8_t)((g_pause_tick & 8u) ? 8u : 0u);
    uint8_t r1 = (uint8_t)((g_pause_sel == 0u) ? (blink ? 17u : 0u) : 17u);
    uint8_t r2 = (uint8_t)((g_pause_sel == 1u) ? (blink ? 18u : 0u) : 18u);
    if (r1 != s_pause_r1) {
        gb_plat_msg_prepare_row(1u, r1);
        s_pause_r1 = r1;
    }
    if (r2 != s_pause_r2) {
        gb_plat_msg_prepare_row(2u, r2);
        s_pause_r2 = r2;
    }
    if (!s_pause_rows) {
        gb_plat_msg_prepare_row(0u, 16u);       /* PAUSE */
        s_pause_rows = 1u;
    }
}

static void pause_frame_render(void)
{
    pause_rows_stage();
    g_render_msg = 1u;
    g_render_win_off = 24u;
    gb_plat_obj(0u);                            /* no sprites behind the pause menu */
    build_next_bank();
}

/* ---- map / standings / route-view path ---- */
static void map_frame_path(uint8_t pad, uint8_t prev)
{
    (void)gb_map_frame(pad, prev);
    gb_plat_obj(0u);
    if (g_flow_map_req) {
        if (g_flow_screen == 0u) {
            gb_plat_scr_map_enter();
        } else {
            gb_plat_scr_stand_enter();
        }
        g_scr_active = 1u;
    }
    if (g_flow_screen == 0u) {
        if (g_scr_active) {
            gb_plat_scr_map_frame();
        }
    } else {
        if (g_scr_active) {
            gb_plat_scr_stand_frame();
        }
    }
    gb_snd_frames();
    if (g_flow_leg_req) {
        leg_state_init();
        g_flow_leg_req = 0u;
        s_leg_video_pending = 1u;
    }
    if (g_flow_reset_req) {
        g_flow_reset_req = 0u;
        s_reset_pending = 1u;
    }
}

/* ---- driving path (attract and player legs) ---- */
/* g_test_ctl profiling bits (driving path only; bit0 = render-only test mode, bit1 = freeze build):
 *   bit2 hold driving logic, bit3 hold sound, bit4 hold sprites/OAM, bit5 hold builder,
 *   bit6 hold render services, bit7 hold pad/input.  The bits are independent so a profiler can
 *   subtract one piece's cost from the full frame (tests/gb/gbc_probe.mjs). */
static void driving_path(uint8_t eff, uint8_t pad, uint8_t prev, uint8_t demo)
{
    uint8_t porta, fire, pause_res = 0u, paused = 0u;

    if (g_scr_active) {
        gb_plat_scr_leave();
        g_scr_active = 0u;
        s_force_pal = 1u;
    }
    if (g_flow_leg_req) {                       /* attract demo first frame: leg start */
        leg_state_init();
        s_leg_video_pending = 1u;
        s_leg_clear_req = 1u;
    }
    if (s_leg_video_pending) {
        leg_video_init();
        s_leg_video_pending = 0u;
    }
    if (!demo) {
        pause_res = gb_pause_frame(pad, prev);
        if (pause_res != 0u) {
            paused = 1u;
            pause_frame_render();
        } else if (s_pause_rows) {
            gb_plat_obj(1u);
        }
    }
    if (!paused) {
        /* frame counters, then the NES driving frame composition */
        ZP(0x02)++;
        ZP(0x2F) ^= 0x80u;
        if (!(g_probe_ctl & 0x01u)) {
            (void)gb_flow_timer_check();
            porta = input_porta_fast(eff);
            fire = (uint8_t)((eff & GB_PAD_A) ? 1u : 0u);
            gb_drive_frame_logic(porta, fire, demo);
            g_msg_index = msg_select_fast(demo);
        }
        if (!(g_probe_ctl & 0x02u)) {
            gb_snd_frames();
        }
        if (s_leg_clear_req) {
            s_leg_clear_req = 0u;
            g_flow_leg_req = 0u;
        }
        if (g_flow_reset_req) {
            g_flow_reset_req = 0u;
            s_reset_pending = 1u;
        }
        if (!(g_probe_ctl & 0x04u)) {
            gb_oam_build();
        }
        if (!(g_probe_ctl & 0x08u)) {
            oam_finish();
        }
        if (!(g_probe_ctl & 0x20u)) {
            game_render_services();
        }
        if (!(g_probe_ctl & 0x10u)) {
            build_next_bank();
        }
    }
    if (pause_res == GB_PAUSE_EXIT) {
        s_reset_pending = 1u;
    }
}

/* ---- soft reset to the attract demo (pause EXIT, final standings START) ---- */
static void soft_reset(void)
{
    uint8_t cgb = g_render_is_cgb;
    wait_vbl_done();
    if (g_scr_active) {
        gb_plat_scr_leave();
        g_scr_active = 0u;
    }
    g_render_theme = 0u;
    wait_vbl_done();
    gb_plat_set_lcdc_local(cgb, 0u);
    gb_plat_obj(0u);
    boot_state();
    gb_snd_boot();
    gb_snd_plat_boot();
    gb_flow_boot();
    g_flow_reset_req = 0u;
    g_flow_leg_req = 0u;
    gb_plat_set_theme(0u, cgb);
    g_theme_loaded = 0u;
    gb_plat_load_pool(1u);
    g_hz_loaded = 1u;
    g_render_hz_set = 1u;
    gb_plat_msg_prepare_row(1u, 0u);
    gb_plat_msg_prepare_row(2u, 0u);
    g_msg_index = 0xFFu;
    g_msg_shown = 0xFFu;
    g_render_msg = 0u;
    g_render_win_off = 8u;
    g_build_bank = 0u;
    gb_render_build_frame_fast();
    g_build_bank = 1u;
    gb_render_build_frame_fast();
    g_build_bank = 0u;
    g_active_bank = 0u;
    g_tab_base = (uint8_t)(GB_RBANK_ADDR0 >> 8);
    h_tab_base = g_tab_base;
    g_bank_ready = 1u;
    SCX_REG = gb_render_bank(0u)[0];
    SCY_REG = gb_render_bank(0u)[1];
    gb_plat_set_lcdc_local(cgb, 1u);
    s_prev_pad = 0u;
    s_leg_video_pending = 0u;
    s_leg_clear_req = 0u;
    s_pause_rows = 0u;
    s_pause_r1 = 0xFFu;
    s_pause_r2 = 0xFFu;
    s_force_pal = 1u;
}

/* ---- one game frame ---- */
static void game_frame(void)
{
    uint8_t pad = (g_probe_ctl & 0x40u) ? s_prev_pad : pad_from_keys(joypad());
    uint8_t prev = s_prev_pad;
    uint8_t eff = pad;
    uint8_t demo = 0u;
    uint8_t map_path = 0u;

    s_prev_pad = pad;
    if (!(g_probe_ctl & 0x40u)) {
        g_input_prev = g_input_pad;
        g_input_pad = pad;
    }
    if (g_flow_demo != 0u) {
        if (!(g_probe_ctl & 0x80u)) {
            eff = gb_attract_frame(pad);
            if (g_flow_demo == 0u) {
                map_path = 1u;                  /* demo left: map path the same frame */
                eff = pad;
            } else {
                demo = 1u;
            }
        } else {
            eff = 0xFFu;                        /* profiling: hold attract demo frame */
            demo = 1u;
        }
    } else if (g_map_pend) {
        map_path = 1u;
    }
    if (map_path) {
        map_frame_path(pad, prev);
    } else {
        driving_path(eff, pad, prev, demo);
    }
    if (s_reset_pending) {
        s_reset_pending = 0u;
        soft_reset();
    }
}

/* ---- boot + main loop ---- */
void gb_game_run(uint8_t cgb) GB_BANKED
{
    ENABLE_RAM;                                 /* MBC5 SRAM on: g_stand_records at $A000 */
    SET_SHADOW_OAM_ADDRESS((void *)g_spr_oam); /* OAM DMA from the page-aligned g_spr_oam ($CE00) */
    boot_state();
    gb_plat_boot(cgb, 0u);
    g_render_theme = 0u;
    g_render_hz_set = 1u;
    g_hz_loaded = 1u;
    g_theme_loaded = 0u;
    gb_snd_boot();
    gb_snd_plat_boot();
    gb_flow_boot();
    g_render_msg = 0u;
    g_render_win_off = 8u;
    g_msg_index = 0xFFu;
    g_msg_shown = 0xFFu;
    gb_plat_msg_prepare_row(1u, 0u);
    gb_plat_msg_prepare_row(2u, 0u);
    g_build_bank = 0u;
    gb_render_build_frame_fast();
    g_build_bank = 1u;
    gb_render_build_frame_fast();
    g_build_bank = 0u;
    g_active_bank = 0u;
    g_tab_base = (uint8_t)(GB_RBANK_ADDR0 >> 8);
    h_tab_base = g_tab_base;
    g_bank_ready = 1u;                          /* first VBlank republishes bank 0 */
    SCX_REG = gb_render_bank(0u)[0];
    SCY_REG = gb_render_bank(0u)[1];
    gb_plat_set_lcdc_local(cgb, 1u);
    STAT_REG = STATF_MODE00;
    set_interrupts(VBL_IFLAG | LCD_IFLAG);

    for (;;) {
        vsync();
        gb_frame_counter = (uint16_t)(gb_frame_counter + 1u);
        if (g_test_ctl & 1u) {
            test_mode_frame();
        } else {
            game_frame();
        }
        /* OAM DMA source for the vsync() of this frame: the screen code draws its markers into
         * GBDK's shadow_OAM ($C000), the driving loop uses the page-aligned g_spr_oam ($CE00). */
        if (g_scr_active) {
            SET_SHADOW_OAM_ADDRESS((void *)shadow_OAM);
        } else {
            SET_SHADOW_OAM_ADDRESS((void *)g_spr_oam);
        }
    }
}
