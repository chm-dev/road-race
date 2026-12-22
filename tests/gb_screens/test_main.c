/*
 * test_main.c - standalone Gearboy test ROM main for the non-gameplay screens (NOT the platform
 * main: src/gb/main.c is untouched).  Boots, installs a VBlank handler that drains the screen
 * queues, then watches the exported g_test_case hook: whenever the test script pokes it, the
 * screen is (re)entered according to g_flow_screen (0 map, 1/2 standings/name entry/route view).
 * The frame functions run every frame while a screen is active.
 *
 * The test script (tests/gb_screens/screens_check.mjs) pokes the flow state globals through the
 * .noi, sets g_test_case, steps frames and compares Gearboy screenshots with the reference PNGs
 * in build/gb_screens_impl/refs/.
 */
#include <gb/gb.h>
#include <gb/cgb.h>
#include <stdint.h>

#include "screens.h"
#include "render.h"
#include "gb_platform.h"
#include "game/state.h"
#include "game/flow.h"
#include "game/race.h"
#include "game/standings.h"

volatile uint8_t g_test_case;
volatile uint8_t g_test_loops;
volatile uint8_t g_test_enters;
volatile uint8_t g_test_active;

void test_vbl(void)
{
    gb_screen_vblank();
}

void main(void)
{
    uint8_t cgb;
    uint8_t seen = 0u;                /* g_test_case starts at 0: no screen until the test pokes it */

    DISPLAY_OFF;
    cgb = (uint8_t)((_cpu == CGB_TYPE) ? 1u : 0u);
    g_render_cgb = cgb;
    g_render_theme = 0u;
    if (cgb) {
        cpu_fast();
    }
    gb_plat_set_lcdc(cgb, 1u);
    add_VBL(test_vbl);
    set_interrupts(VBL_IFLAG);
    for (;;) {
        vsync();
        g_test_loops++;
        if (g_test_case != seen) {
            seen = g_test_case;
            g_test_enters++;
            if (g_flow_screen == 0u) {
                gb_screen_map_enter();
            } else {
                gb_screen_stand_enter();
            }
        }
        g_test_active = gb_screen_active();
        if (g_test_active) {
            if (g_flow_screen == 0u) {
                gb_screen_map_frame();
            } else {
                gb_screen_stand_frame();
            }
        }
    }
}
