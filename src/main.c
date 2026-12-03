/*
 * main.c - shared entry point (NES now, GB in phase 2).
 *
 * Stage 2 scaffolding: the frame loop shape of decision 3a with a test picture.
 * No game logic yet; it will run as one block across window B + window A,
 * like the Atari's logic run (docs/FEASIBILITY.md).
 */
#include "platform.h"
#include "config.h"

void main(void)
{
    testpat_init();
    for (;;) {
        frame_wait();          /* NMI done: OAM, palette, VRAM buffer, scroll */
        testpat_window_a();    /* window A: NMI -> sprite-0 hit */
        frame_band();          /* road band, lines 76-177 */
        testpat_window_b();    /* window B: band end -> next NMI */
    }
}
