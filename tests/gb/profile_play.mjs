/*
 * profile_play.mjs - profile the ROM with Gearboy's function profiler.
 *
 *   .\tests\gb\run_emu.ps1 tests\gb\profile_play.mjs -ScriptArgs 30,120 -Machine gbc
 *   node tests/gb/profile_play.mjs [warmupFrames=30] [frames=120] [count=30]
 *
 * Steps warmup frames (boot), resets the profiler, steps `frames` more and prints:
 *   - total units/frame (Gearboy: 70,224 units per frame at any CPU speed; M-cycles = units/4
 *     at single speed, units/2 at double speed),
 *   - CPU busy units/frame = total - HALT (i.e. with the idle HALT time excluded),
 *   - the per-function table sorted by max (calls, calls/frame, avg, max units/call, exclusive/frame).
 * Gearboy loads the .noi passed by run_emu.ps1; without it (or for static functions) names are
 * addresses / SUB_ names.  Static functions need the relevant build to export symbols
 * (global functions are always in the .noi).
 *
 * Profiler collection only runs while the profiler is started; this script leaves it started.
 * GB_PROF_JSON=<file> dumps the full profiler JSON.
 */
import { writeFileSync } from 'fs';
import * as c from './gearboy_client.mjs';

const warmup = Number(process.argv[2] || 30);
const frames = Number(process.argv[3] || 120);
const count = Number(process.argv[4] || 30);
const txt = r => r.map(x => x.text || '').join('');

async function step(n) {
    while (n > 0) {
        const k = Math.min(n, 1000);
        const r = JSON.parse(txt(await c.call('debug_step_frame', { frames: k, mode: 'sync' })));
        if (!r.success) throw new Error(`debug_step_frame failed: ${JSON.stringify(r)}`);
        n -= k;
    }
}

await c.init();
await c.call('debug_pause');
await c.call('set_profiler', { action: 'start' });
await step(warmup);
await c.call('set_profiler', { action: 'reset' });
await step(frames);
await c.call('debug_pause');
const data = JSON.parse(txt(await c.call('get_profiler_data', { count: 1000, sort: 'max' })));
const cpu = JSON.parse(txt(await c.call('get_cpu_status', {})));
if (process.env.GB_PROF_JSON) writeFileSync(process.env.GB_PROF_JSON, JSON.stringify(data, null, 1));

const f = data.frames || 0;
const perFrame = v => (f > 0 ? v / f : 0);
const halt = data.functions.filter(x => x.type === 'halt' || x.name === '[HALT]');
const haltExcl = halt.reduce((a, x) => a + x.exclusive_cycles, 0);
const totalPerFrame = perFrame(data.total_cycles);
const busyPerFrame = perFrame(data.total_cycles - haltExcl);
const div = cpu.double_speed ? 2 : 4;
console.log(`frames ${f.toFixed(2)}  speed ${cpu.double_speed ? 'double (GBC)' : 'single (DMG)'}  cycles/frame ${data.frame_cycles}`);
console.log(`units/frame total ${totalPerFrame.toFixed(1)}  HALT ${perFrame(haltExcl).toFixed(1)}  CPU busy ${busyPerFrame.toFixed(1)}` +
    `  (M-cycles/frame: busy ${(busyPerFrame / div).toFixed(1)}, total ${(totalPerFrame / div).toFixed(1)})`);
console.log('name'.padEnd(28), 'calls'.padStart(6), 'call/fr'.padStart(7), 'avg'.padStart(8), 'max'.padStart(8), 'excl/fr'.padStart(9), 'type');
for (const x of data.functions.slice(0, count)) {
    console.log(String(x.name).padEnd(28), String(x.calls).padStart(6), perFrame(x.calls).toFixed(2).padStart(7),
        String(x.average_cycles).padStart(8), String(x.max_cycles).padStart(8), perFrame(x.exclusive_cycles).toFixed(1).padStart(9), x.type);
}
