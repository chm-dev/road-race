/*
 * nes_measure.mjs - RETIRED 2026-12-11 (full NES regression run).
 *
 * This was the Stage 2 (prototype era) frame-structure timing tool.  It no longer applies to the game:
 *   - it poked `test_mode` (bit 0 = queue the 5-digit counter, bit 1 = move sprites), a symbol the current
 *     build does not have (the test hooks are now _rd_test_ctl / _rd_test_pad);
 *   - it armed the tests/nes_probe.mjs frameProbeLua with the old kernel symbols kxy_hit / kxy_done; the
 *     current kernel exports _rdk_hit / _rdk_done (and _rdk_band / _rdk_tail);
 *   - it compared the band pixels against the testpat.c pattern, which the current game does not draw.
 *
 * The frame structure of the current ROM is measured by:
 *   - tests/nes_smoke.mjs (its own Lua probe: nmi / win_a / band / win_b / free_b spans, hit scanline and dot,
 *     kernel length, palette deadlines) and
 *   - tests/nes_sound_margin.mjs (kernel idle cycles in the costly states).
 * The Stage 2 numbers are historical: tests/data/nes_stage2_mode*.json, tests/data/nes_kernel_mode*.json,
 * docs/FEASIBILITY.md section 5.
 */
console.log('RETIRED: Stage 2 frame-structure tool - see the header of this file. ' +
    'Current frame-structure coverage: tests/nes_smoke.mjs probe, tests/nes_sound_margin.mjs.');
process.exit(0);