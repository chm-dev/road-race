/* GBC performance profiler (Gearboy).  Measures the attract/driving loop, dumps the profiler
 * function table (exclusive/inclusive/calls/max) with .noi symbol names, the active render bank's
 * per-line event table (event types per line + predicted STAT ISR M-cycles), and writes the raw
 * data to build/gb_render/prof_gbc.json for analysis.
 *   .\tests\gb\run_emu.ps1 tests\gb\gbc_profile.mjs -Machine gbc -Rom roms/road_race_gbconly
 * Profiler units: 70,224 per native frame (T-cycles at 4.19 MHz); CPU M-cycles = units / 2 at
 * double speed.  HBlank (GBC double speed): 87..204 units (mode 3 is 172..289 of a 456-unit line
 * after the 80-unit mode 2) = 43..102 M-cycles. */
import { readFileSync, writeFileSync } from 'fs';
import * as c from './gearboy_client.mjs';
const txt = r => r.map(x => x.text || '').join('');
const hex = v => v.toString(16).toUpperCase();
const noi = readFileSync(process.env.GB_NOI || 'roms/road_race_gbc.noi', 'utf8');
const sym = n => { const m = new RegExp(`DEF ${n} 0x([0-9A-Fa-f]+)`).exec(noi); return m ? parseInt(m[1], 16) : null; };
const named = [...noi.matchAll(/DEF (_?[\w.$]+) 0x([0-9A-Fa-f]+)/g)].map(m => ({ n: m[1], a: parseInt(m[2], 16) })).sort((p, q) => p.a - q.a);
const nameOf = (addr, bank) => {
    let best = null;
    if (bank === 0) { for (const s of named) { if (s.a < 0x4000 && s.a <= addr && (!best || s.a > best.a)) best = s; } }
    else { const full = (bank << 16) | addr; for (const s of named) { if (s.a <= full && (s.a >> 16) === bank && (!best || s.a > best.a)) best = s; } }
    return best ? `${best.n}+${(bank === 0 ? addr - best.a : addr - (best.a & 0xFFFF)).toString(16)}` : '?';
};
await c.init(); await c.call('debug_pause');
const step = async n => { while (n > 0) { const k = Math.min(n, 100); const r = JSON.parse(txt(await c.call('debug_step_frame', { frames: k, mode: 'sync' }))); if (!r.success) throw new Error(JSON.stringify(r)); n -= k; } };
const pause = async () => { await c.call('debug_pause'); };
const rd = async (addr, size) => { const o = JSON.parse(txt(await c.call('read_memory', { area: 6, offset: hex(addr - 0xC000), size }))); return o.data.trim().split(/\s+/).map(h => parseInt(h, 16)); };
const u8 = async a => (await rd(a, 1))[0];
const u16 = async a => { const b = await rd(a, 2); return b[0] | (b[1] << 8); };
const S = { frame: sym('_gb_frame_counter'), demo: sym('_g_flow_demo'), tab: sym('_g_tab_base'), bank: sym('_g_active_bank'), msg: sym('_g_msg_shown') };
const prof = async n => JSON.parse(txt(await c.call('get_profiler_data', { count: n || 400, sort: 'exclusive' })));
const args = process.argv.slice(2);
const N = parseInt(args[0] || '240', 10);
const outFile = args[1] || 'build/gb_render/prof_gbc.json';

for (let i = 0; i < 400; i++) { await step(4); await pause(); if ((await u16(S.frame)) >= 2) break; }
for (let i = 0; i < 300; i++) { await step(4); await pause(); if ((await u8(S.demo)) === 1 && (await u16(S.frame)) >= 5) break; }
const cgb = await u8(sym('_g_render_is_cgb'));
const div = cgb ? 2 : 4, perFrameMC = cgb ? 35112 : 17556;
const f0 = await u16(S.frame);
await c.call('set_profiler', { action: 'start' }); await c.call('set_profiler', { action: 'reset' });
await step(N); await pause();
const f1 = await u16(S.frame);
const data = await prof(800);
await c.call('set_profiler', { action: 'stop' });
const gf = (f1 - f0) & 0xFFFF;
const fn = data.functions || [];
const sumEx = fn.reduce((a, f) => a + f.exclusive_cycles, 0);
const sumIn = fn.reduce((a, f) => a + f.inclusive_cycles, 0);
console.log(`cgb=${cgb} window=${N} native frames, ${gf} game frames = ${(N / gf).toFixed(3)} native/game (~${(59.73 * gf / N).toFixed(2)} fps), elapsed=${data.frames ? data.frames.toFixed(1) : '?'} frames`);
console.log(`sum exclusive=${sumEx} (${(sumEx / N / 70224 * 100).toFixed(1)}% of capacity ${N * 70224}), sum inclusive=${sumIn}; per function rows=${fn.length}`);
// event table (active render bank in WRAM $D000-$D7FF; g_tab_base = 0xD0/0xD4)
const base = ((await u8(S.tab)) << 8) || 0xD000;
const ev = await rd(base + 0x200, 144);
const recs = await rd(base + 0x300, 256);
// STAT ISR M-cycles at double speed (profiler units / 2; measured build/gb_render/isr_bench.mjs):
// base 49, single-colour 0x00 71, window-off 0x83 71, full palette 0x04 117, band 0x01 101,
// 0x82 88, DMG 0x02 84
const isrM = { 0x00: 71, 0x04: 117, 0x01: 101, 0x02: 84, 0x82: 88, 0x83: 71 };
const counts = {};
let eventLines = 0, worst = 0, worstType = -1, worstLine = -1, sumIsr = 0;
for (let ly = 0; ly < 144; ly++) {
    const idx = ev[ly];                 // EV byte = record byte offset in page 3 (0 = none)
    const t = idx ? recs[idx] : -1;
    const cost = idx ? (isrM[t] ?? -1) : 49;
    if (idx) { eventLines++; counts[t] = (counts[t] || 0) + 1; }
    sumIsr += cost;
    if (cost > worst) { worst = cost; worstType = t; worstLine = ly; }
}
console.log(`events: ${eventLines} event lines of 144; types ${JSON.stringify(counts)}; ISR M/frame: base49, sum=${sumIsr} avg=${(sumIsr / 144).toFixed(1)} max=${worst} (line ${worstLine} type ${worstType}); HBlank window 43..102 M-cycles (87..204 units at double speed)`);
console.log(`events (line:type): ${[...ev].map((e, i) => e ? `${i}:${recs[e]}` : null).filter(Boolean).join(' ')}`);
console.log(`per-game-frame M-cycles (units/${div}/${gf}) and calls/frame; top 34 exclusive:`);
for (const f of fn.slice(0, 34)) {
    const addr = parseInt(f.address, 16), bank = parseInt(f.bank, 16) || 0;
    const keys = Object.keys(f).filter(k => k !== 'address' && k !== 'bank' && k !== 'exclusive_cycles' && k !== 'inclusive_cycles' && k !== 'calls');
    console.log(`  ${nameOf(addr, bank).slice(0, 34).padEnd(34)} b${String(bank).padStart(2)} ${addr.toString(16).toUpperCase().padStart(4, '0')} excl ${String(Math.round(f.exclusive_cycles / div / gf)).padStart(7)}/f incl ${String(Math.round(f.inclusive_cycles / div / gf)).padStart(7)}/f calls/f ${(f.calls / gf).toFixed(1).padStart(6)} ${keys.map(k => `${k}=${f[k]}`).join(' ')}`);
}
writeFileSync(outFile, JSON.stringify({ N, gf, cgb, ev: [...ev], recs: [...recs], functions: fn }, null, 0));
console.log('raw ->', outFile);
