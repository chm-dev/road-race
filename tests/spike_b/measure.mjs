/*
 * measure.mjs - Stage 3 prototype B measurements in MesenCE-MCP (port 9101, own process).
 *
 *   ./tests/spike_b/spike_b.ps1
 *   node tests/spike_b/measure.mjs [cap]        # cap = live-path VRAM cost cap in cycles (default: ROM value)
 *   python -I tools/spike_b_compare.py          # screenshots vs the model render
 *
 * 1. one full pass of the recorded stream (day 1990 + night 600 frames) with the Lua probe
 *    -> tests/data/spike_b_measure.json (CPU spans, VRAM bytes, split dots, deferrals)
 * 2. held frames (the replay stops on one stream frame until every row is on screen)
 *    -> shots/spike_b/hold_<frame>.png
 * 3. frames in motion (paused at arbitrary points, the frame on screen as it is)
 *    -> shots/spike_b/motion_<k>.png; tests/data/spike_b_shots.json lists frame index per shot
 */
import fs from 'node:fs';
import path from 'node:path';
import { ROOT, NOI, startMesen, stopMesen, loadRom, armProbe, readProbe, callTool, readBytes, writeBytes,
    symbolsFromNoi, requireSymbol, stepFrames, sleep } from './probe.mjs';

const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const CAP = process.argv[2] ? Number(process.argv[2]) : null;
const SHOTS = path.join(ROOT, 'shots', 'spike_b');
fs.mkdirSync(SHOTS, { recursive: true });
const rd16 = async a => { const b = await readBytes(a, 2); return b[0] | (b[1] << 8); };
const w16 = (a, v) => writeBytes(a, [v & 255, (v >> 8) & 255]);

await startMesen();
const shots = [];
try {
    await loadRom();
    if (CAP !== null) await w16(S('lr_cap'), CAP);
    await stepFrames(4);
    await w16(S('sb_goto'), 0);
    await stepFrames(4);
    await armProbe(S);
    // ---- 1. one pass of the stream at full speed
    const loops0 = await rd16(S('sb_loops'));
    const st0 = await rd16(S('sys_time')), it0 = await rd16(S('sb_iter'));
    await callTool('mesen_playback', { action: 'resume' });
    const t0 = Date.now();
    for (;;) {
        await sleep(2000);
        if ((await rd16(S('sb_loops'))) > loops0) break;
        if (Date.now() - t0 > 600000) throw new Error('stream pass did not finish in 10 min');
    }
    await callTool('mesen_playback', { action: 'pause' });
    const st1 = await rd16(S('sys_time')), it1 = await rd16(S('sb_iter'));
    const res = { cap: CAP ?? await rd16(S('lr_cap')), nmis: (st1 - st0) & 0xFFFF, loop_passes: (it1 - it0) & 0xFFFF, ...(await readProbe()) };
    // ---- 3. motion shots (before the hold shots: the stream is running)
    for (let k = 0; k < 16; k++) {
        await callTool('mesen_playback', { action: 'resume' });
        await sleep(500 + 237 * k);
        await callTool('mesen_playback', { action: 'pause' });
        await stepFrames(1);
        const f = await rd16(S('sb_shown'));
        const file = path.join(SHOTS, `motion_${k}.png`);
        await callTool('mesen_take_screenshot', { outputFile: file });
        shots.push({ file: path.relative(ROOT, file), frame: f, kind: 'motion' });
    }
    // ---- 2. held frames
    await writeBytes(S('sb_hold'), [1]);
    for (const f of [0, 400, 700, 1000, 1200, 1400, 1700, 1990, 2100, 2300, 2500]) {
        await w16(S('sb_goto'), f);
        await stepFrames(8);
        const g = await rd16(S('sb_shown'));
        const file = path.join(SHOTS, `hold_${f}.png`);
        await callTool('mesen_take_screenshot', { outputFile: file });
        shots.push({ file: path.relative(ROOT, file), frame: g, kind: 'hold' });
    }
    console.log(JSON.stringify({ ...res, hist_even: undefined, hist_odd: undefined }, null, 1));
    fs.writeFileSync(path.join(ROOT, 'tests', 'data', 'spike_b_measure.json'), JSON.stringify(res, null, 1) + '\n');
    fs.writeFileSync(path.join(ROOT, 'tests', 'data', 'spike_b_shots.json'), JSON.stringify(shots, null, 1) + '\n');
    console.log('wrote tests/data/spike_b_measure.json, tests/data/spike_b_shots.json,', shots.length, 'shots');
} finally {
    stopMesen();
}
