/*
 * nes_measure.mjs - Stage 2 frame-structure timing with the own crt0/NMI.
 *
 *   ./build.ps1
 *   node tests/nes_measure.mjs [test_mode] [frames]     # default 3 300
 * test_mode: bit 0 = queue the 5-digit counter (VRAM buffer), bit 1 = move sprites.
 * Starts its own MesenCE-MCP (one Lua run per process), pokes test_mode, arms the
 * probe of tests/nes_probe.mjs and keeps min/max over the frames.  Writes
 * tests/data/nes_stage2_mode<m>.json and shots/stage2/measure_mode<m>.png.
 * Compare with tests/data/nes_kernel_mode1.json (Stage 0, GBDK runtime).
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, writeBytes, stepFrames, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, NOI, startMesen, stopMesen, loadRom, armProbe, readProbe, bandMismatches } from './nes_probe.mjs';
import { readPng } from './png.mjs';

const MODE = Number(process.argv[2] ?? 3);
const FRAMES = Number(process.argv[3] ?? 300);
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);

await startMesen();
try {
    await loadRom();
    await writeBytes(S('test_mode'), [MODE]);
    await stepFrames(10);
    await armProbe(S);
    await stepFrames(2);
    await stepFrames(FRAMES);
    const res = { test_mode: MODE, frames_stepped: FRAMES + 2, ...(await readProbe()) };
    const shot = path.join(ROOT, 'shots', 'stage2', `measure_mode${MODE}.png`);
    fs.mkdirSync(path.dirname(shot), { recursive: true });
    await callTool('mesen_take_screenshot', { outputFile: shot });
    res.band_pixel_mismatches = bandMismatches(readPng(shot)).bad;
    console.log(JSON.stringify(res, null, 1));
    const out = path.join(ROOT, 'tests', 'data', `nes_stage2_mode${MODE}.json`);
    fs.writeFileSync(out, JSON.stringify(res, null, 1) + '\n');
    console.log('wrote', out, 'and', shot);
} finally {
    stopMesen();
}
