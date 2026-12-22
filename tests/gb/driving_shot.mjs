/*
 * driving_shot.mjs - boot the ROM, run N frames, save one 160x144 screenshot.
 * Generic (no game symbols): the duty-cycle-free capture used by the README examples.
 *
 *   .\tests\gb\run_emu.ps1 tests\gb\driving_shot.mjs -ScriptArgs day120,120 -Machine gbc
 *   node tests/gb/driving_shot.mjs <label> [frames]      (writes shots/gb/<label>.png)
 *
 * Frames are stepped deterministically from reset with Gearboy's debug_step_frame
 * (run_emu leaves the emulator paused at the boot state).  The emulator is paused
 * before the screenshot.  prints the CPU speed.
 */
import { mkdirSync, writeFileSync } from 'fs';
import * as c from './gearboy_client.mjs';

const label = process.argv[2] || 'driving';
const frames = Number(process.argv[3] || 120);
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
await step(frames);
await c.call('debug_pause');
const cpu = JSON.parse(txt(await c.call('get_cpu_status', {})));
mkdirSync('shots/gb', { recursive: true });
const out = `shots/gb/${label}.png`;
for (const x of await c.call('get_screenshot', {})) {
    if (x.type === 'image') writeFileSync(out, Buffer.from(x.data, 'base64'));
}
console.log(`wrote ${out} after ${frames} frames (GBC double speed: ${cpu.double_speed})`);
