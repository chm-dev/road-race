/* GBC frame-cost breakdown by g_test_ctl hold bits (see gb_game_main.c driving_path):
 *   bit2 hold driving logic, bit3 hold sound, bit4 hold sprites/OAM, bit5 hold builder,
 *   bit6 hold render services, bit7 hold pad/input.
 * Measures CPU busy M-cycles per game frame (total profiler cycles minus [HALT]) for the full
 * loop and for each piece held, so the table gives each piece's wall-clock cost.
 *   .\tests\gb\run_emu.ps1 tests\gb\gbc_probe.mjs -Machine gbc -Rom roms\road_race_gbconly
 */
import { readFileSync } from 'fs';
import * as c from './gearboy_client.mjs';
const txt = r => r.map(x => x.text || '').join('');
const hex = v => v.toString(16).toUpperCase();
const noi = readFileSync(process.env.GB_NOI || 'roms/road_race_gb.noi', 'utf8');
const sym = n => { const m = new RegExp(`DEF ${n} 0x([0-9A-Fa-f]+)`).exec(noi); return m ? parseInt(m[1], 16) : null; };
await c.init(); await c.call('debug_pause');
const step = async n => { while (n > 0) { const k = Math.min(n, 100); const r = JSON.parse(txt(await c.call('debug_step_frame', { frames: k, mode: 'sync' }))); if (!r.success) throw new Error(JSON.stringify(r)); n -= k; } };
const pause = async () => { await c.call('debug_pause'); };
const rd = async (addr, size) => { const o = JSON.parse(txt(await c.call('read_memory', { area: 6, offset: hex(addr - 0xC000), size }))); return o.data.trim().split(/\s+/).map(h => parseInt(h, 16)); };
const u8 = async a => (await rd(a, 1))[0];
const u16 = async a => { const b = await rd(a, 2); return b[0] | (b[1] << 8); };
const wr = async (addr, arr) => { await c.call('write_memory', { area: 6, offset: hex(addr - 0xC000), bytes: arr.map(b => b.toString(16).padStart(2, '0')).join(' ') }); };
const S = { frame: sym('_gb_frame_counter'), ctl: sym('_g_probe_ctl'), demo: sym('_g_flow_demo') };
for (let i = 0; i < 400; i++) { await step(4); await pause(); if ((await u16(S.frame)) >= 2) break; }
for (let i = 0; i < 300; i++) { await step(4); await pause(); if ((await u8(S.demo)) === 1 && (await u16(S.frame)) >= 5) break; }
const cgb = await u8(sym('_g_render_is_cgb'));
const div = cgb ? 2 : 4, perFrameMC = cgb ? 35112 : 17556;
const N = Number(process.argv[2] || 120);
await c.call('set_profiler', { action: 'start' });
async function measure(ctl) {
    await wr(S.ctl, [ctl]);
    await step(12); await pause();                              /* let the held state settle */
    const f0 = await u16(S.frame);
    await c.call('set_profiler', { action: 'reset' });
    await step(N); await pause();
    const f1 = await u16(S.frame);
    const d = JSON.parse(txt(await c.call('get_profiler_data', { count: 1000, sort: 'exclusive' })));
    const fn = d.functions || [];
    const halt = fn.filter(x => x.type === 'halt' || x.name === '[HALT]').reduce((a, x) => a + x.exclusive_cycles, 0);
    const total = d.total_cycles || fn.reduce((a, x) => a + (x.exclusive_cycles || 0), 0);
    const gf = (f1 - f0) & 0xFFFF;
    return { gf, busy: (total - halt) / div / gf, halt: halt / div / gf, ng: N / gf, fps: 59.73 * gf / N, total: total / div / gf };
}
const combos = [
    ['full loop', 0],
    ['hold driving logic (bit0)', 0x01], ['hold sound (bit1)', 0x02],
    ['hold OAM build (bit2)', 0x04], ['hold OAM finish (bit3)', 0x08],
    ['hold builder (bit4)', 0x10], ['hold services (bit5)', 0x20],
    ['hold pad/input (bit6)', 0x40], ['hold attract frame (bit7)', 0x80],
    ['hold attract frame + driving logic', 0x01 | 0x80],
    ['hold logic+sound (1.0)', 0x01 | 0x02], ['hold logic+OAM build (1.0)', 0x01 | 0x04],
    ['hold logic+OAM finish (1.0)', 0x01 | 0x08], ['hold logic+builder (1.0)', 0x01 | 0x10],
    ['hold logic+services (1.0)', 0x01 | 0x20], ['hold logic+pad/input (1.0)', 0x01 | 0x40],
    ['hold all (skeleton)', 0xFF],
];
console.log(`cgb=${cgb} window=${N} native frames; M-cycles = units/${div}; capacity ${perFrameMC} M/native frame`);
console.log('mode'.padEnd(48), 'gf'.padStart(4), 'nat/gf'.padStart(7), 'fps'.padStart(6), 'busy/gf'.padStart(8), 'halt/gf'.padStart(8));
const res = {};
for (const [name, ctl] of combos) {
    const r = await measure(ctl);
    res[name] = r;
    console.log(name.padEnd(48), String(r.gf).padStart(4), r.ng.toFixed(2).padStart(7), r.fps.toFixed(1).padStart(6), String(Math.round(r.busy)).padStart(8), String(Math.round(r.halt)).padStart(8));
}
await wr(S.ctl, [0]);
const full = res['full loop'];
for (const [name, ctl] of combos.slice(1, 10)) {
    const r = res[name];
    console.log(`delta ${name.padEnd(34)}: ${Math.round(full.busy - r.busy).toString().padStart(7)} M/game frame (busy full ${Math.round(full.busy)}, held ${Math.round(r.busy)})`);
}
const base = res['hold driving logic (bit0)'];
if (base.ng < 1.05) {
    for (const name of ['hold logic+sound (1.0)', 'hold logic+OAM build (1.0)', 'hold logic+OAM finish (1.0)', 'hold logic+builder (1.0)', 'hold logic+services (1.0)', 'hold logic+pad/input (1.0)']) {
        const r = res[name];
        console.log(`same-period ${name.padEnd(30)}: ${Math.round(base.busy - r.busy).toString().padStart(7)} M/game frame (logic-held ${Math.round(base.busy)}, both ${Math.round(r.busy)})`);
    }
}
