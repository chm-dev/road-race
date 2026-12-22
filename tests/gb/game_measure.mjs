/* Frame-budget / transition measurement for the integrated GB/GBC ROM (Gearboy, either machine).
 *  .\tests\gb\run_emu.ps1 tests\gb\game_measure.mjs -Machine gbc
 * Prints: attract (full loop) native frames per game frame, profiler breakdown by bank and top
 * functions, test-mode (services+C builder only) period, leg-start frame cost and display-off
 * upload cost.  Profiler units: 70,224 per native frame at any CPU speed;
 * M-cycles = units/2 (double speed GBC) or units/4 (single speed DMG). */
import { readFileSync } from 'fs';
import * as c from './gearboy_client.mjs';
const txt = r => r.map(x => x.text || '').join('');
const hex = v => v.toString(16).toUpperCase();
const noi = readFileSync(process.env.GB_NOI || 'roms/road_race_gb.noi', 'utf8');
const sym = n => { const m = new RegExp(`DEF ${n} 0x([0-9A-Fa-f]+)`).exec(noi); return m ? parseInt(m[1], 16) : null; };
const named = [...noi.matchAll(/DEF _?(.+?) 0x([0-9A-Fa-f]+)/g)].map(m => ({ n: m[1], a: parseInt(m[2], 16) })).sort((p, q) => p.a - q.a);
const nameOf = (addr, bank) => {
    let best = null;
    if (bank === 0) { for (const s of named) { if (s.a < 0x4000 && s.a <= addr && (!best || s.a > best.a)) best = s; } }
    else { const full = (bank << 16) | addr; for (const s of named) { if (s.a <= full && (s.a >> 16) === bank && (!best || s.a > best.a)) best = s; } }
    return best ? best.n : '?';
};
await c.init(); await c.call('debug_pause');
const step = async n => { while (n > 0) { const k = Math.min(n, 100); const r = JSON.parse(txt(await c.call('debug_step_frame', { frames: k, mode: 'sync' }))); if (!r.success) throw new Error(JSON.stringify(r)); n -= k; } };
const rd = async (addr, size) => { const o = JSON.parse(txt(await c.call('read_memory', { area: 6, offset: hex(addr - 0xC000), size }))); return o.data.trim().split(/\s+/).map(h => parseInt(h, 16)); };
const u8 = async a => (await rd(a, 1))[0];
const u16 = async a => { const b = await rd(a, 2); return b[0] | (b[1] << 8); };
const wr = async (addr, arr) => { await c.call('write_memory', { area: 6, offset: hex(addr - 0xC000), bytes: arr.map(b => b.toString(16).padStart(2, '0')).join(' ') }); };
const btn = async (b, act) => JSON.parse(txt(await c.call('controller_button', { action: act, button: b, player: 1 })));
const pause = async () => { await c.call('debug_pause'); };
const S = { frame: sym('_gb_frame_counter'), demo: sym('_g_flow_demo'), mapPend: sym('_g_map_pend'), mapReq: sym('_g_flow_map_req'), lock: sym('_g_stand_lock'), pick: sym('_g_map_pick'), ctl: sym('_g_test_ctl'), tf: sym('_g_test_frames') };
const prof = async () => JSON.parse(txt(await c.call('get_profiler_data', { count: 300, sort: 'exclusive' })));
const topFuncs = (data, gframes, n = 16) => (data.functions || []).slice(0, n).map(f => {
    const addr = parseInt(f.address, 16), bank = parseInt(f.bank, 16) || 0;
    return `${nameOf(addr, bank).slice(0, 26).padEnd(26)} b${String(bank).padStart(2)} addr ${addr.toString(16).toUpperCase().padStart(4, '0')} excl ${String(f.exclusive_cycles).padStart(8)} (${String(Math.round(f.exclusive_cycles / div / Math.max(1, gframes))).padStart(6)} M/f) incl ${String(f.inclusive_cycles).padStart(8)} calls/f ${(f.calls / Math.max(1, gframes)).toFixed(1)}`;
});
const findFn = (data, name) => {
    const a = sym('_' + name); if (a === null) return null;
    const bank = a >> 16; const addr = (a & 0xFFFF).toString(16).toUpperCase();
    return (data.functions || []).find(f => (f.address || '').toUpperCase() === addr && (parseInt(f.bank, 16) || 0) === bank) || null;
};

// ---- boot: run until the main loop starts (frame counter >= 2)
for (let i = 0; i < 400; i++) { await step(4); await pause(); if ((await u16(S.frame)) >= 2) break; }
for (let i = 0; i < 300; i++) { await step(4); await pause(); if ((await u8(S.demo)) === 1 && (await u16(S.frame)) >= 5) break; }
const machine = await u8(sym('_g_render_is_cgb'));
const kind = machine ? 'gbc' : 'dmg';
const perFrameMC = machine ? 35112 : 17556;
const div = machine ? 2 : 4;

// ---- attract: full game loop
const f0 = await u16(S.frame);
await c.call('set_profiler', { action: 'start' }); await c.call('set_profiler', { action: 'reset' });
const N = machine ? 120 : 240;
await step(N); await pause();
const f1 = await u16(S.frame);
const data = await prof();
await c.call('set_profiler', { action: 'stop' });
const gf = (f1 - f0) & 0xFFFF;
console.log(`[${kind}] attract (full loop): ${gf} game frames in ${N} native = ${(N / gf).toFixed(2)} native/game (~${(59.73 * gf / N).toFixed(1)} fps), ~${Math.round(N / gf * perFrameMC)} M-cycles/frame`);
// profiler breakdown by bank (exclusive)
const framesProf = data.frames || 0;
const byBank = new Map();
for (const f of data.functions || []) { const b = parseInt(f.bank, 16) || 0; byBank.set(b, (byBank.get(b) || 0) + f.exclusive_cycles); }
const sumEx = [...byBank.values()].reduce((a, b) => a + b, 0);
const lbl = { 0: 'plat/GBDK/runtime', 8: 'screens', 9: 'drive logic', 10: 'flow/map/race/msg', 11: 'sprites', 12: 'sound', 13: 'spr upload', 14: 'render_build+main+vbl' };
console.log(`[${kind}] profiler: ${framesProf.toFixed(1)} native frames (${(framesProf / (N / gf)).toFixed(1)} per game frame); exclusive cycles ≈ total CPU by bank:`);
for (const [b, u] of [...byBank.entries()].sort((p, q) => q[1] - p[1])) {
    console.log(`   bank ${String(b).padStart(2)} ${(lbl[b] || '').padEnd(20)} ${String(u).padStart(9)} ${(100 * u / sumEx).toFixed(1).padStart(5)}%  (~${Math.round(u / div / gf)} M/game frame)`);
}
const rbsym = sym('_gb_render_build_frame');
console.log(`   dbg noi gb_render_build_frame=${rbsym === null ? 'null' : rbsym.toString(16)}; bank14 entries: ` + (data.functions || []).filter(f => (parseInt(f.bank, 16) || 0) === 14).map(f => `${f.address}/${f.calls}/${f.inclusive_cycles}`).join(' '));
console.log(`[${kind}] top exclusive functions:`);
for (const l of topFuncs(data, gf, 14)) console.log('   ' + l);
for (const nm of ['gb_render_build_frame', 'gb_drive_frame_logic', 'gb_spr_upload_set', 'gb_plat_set_theme', 'gb_plat_load_pool', 'gb_oam_build', 'oam_finish', 'gb_snd_frame', 'gb_snd_plat_frame', 'gb_flow_timer_check', 'gb_pause_frame']) {
    const f = findFn(data, nm);
    if (f) console.log(`   ${nm.padEnd(24)} incl ${String(f.inclusive_cycles).padStart(8)} (~${Math.round(f.inclusive_cycles / div / gf)} M/frame) excl ${String(f.exclusive_cycles).padStart(8)} calls/f ${(f.calls / gf).toFixed(2)}`);
    else console.log(`   ${nm.padEnd(24)} (not in profiler top list)`);
}
// ---- longer rate window (period precision: whole game frames over many native frames)
{
    const L = machine ? 1200 : 1200;
    const fa = await u16(S.frame);
    await step(L); await pause();
    const fb = await u16(S.frame);
    const gfl = (fb - fa) & 0xFFFF;
    console.log(`[${kind}] attract rate over ${L} native frames: ${gfl} game frames = ${(L / gfl).toFixed(3)} native/game (~${(59.73 * gfl / L).toFixed(2)} fps)`);
}
// ---- test mode (render services + C builder only)
await wr(S.ctl, [1]);
const tf0 = await u8(S.tf);
for (let i = 0; i < 300; i++) { await step(2); await pause(); if ((((await u8(S.tf)) - tf0) & 0xFF) >= 2) break; }
const f2 = await u16(S.frame);
await step(N); await pause();
const f3 = await u16(S.frame);
const gfT = (f3 - f2) & 0xFFFF;
const mFull = Math.round(N / gf * perFrameMC), mTest = Math.round(N / gfT * perFrameMC);
console.log(`[${kind}] test mode (services + C builder + VBlank): ${gfT} game frames in ${N} native = ${(N / gfT).toFixed(2)} native/game (~${(59.73 * gfT / N).toFixed(1)} fps), ~${mTest} M/frame`);
console.log(`[${kind}] implied game logic + sound + OAM + flow ~${mFull - mTest} M/game frame (${(100 * (mFull - mTest) / mFull).toFixed(0)}% of the frame)`);
// ---- START -> map, A -> leg start: transitions
await wr(S.ctl, [0]); await step(4); await pause();
const wait = async (pred, max) => { for (let i = 0; i < max; i++) { await step(1); await pause(); if (await pred()) return i + 1; } return -1; };
await btn('start', 'press');
let stepped = 0, hit = false;
for (let i = 0; i < 300; i++) { await step(1); await pause(); stepped++; if ((await u8(S.demo)) === 0 && (await u8(S.mapPend)) === 1) { hit = true; break; } }
await btn('start', 'release');
const mapFrames = await wait(async () => (await u8(S.mapReq)) === 0, 300);
const readyFrames = await wait(async () => (await u8(S.lock)) === 0 && (await u8(S.pick)) === 1, 400);
console.log(`[${kind}] START->map: demo left after ${stepped} native frames (hit=${hit}); map screen entered after +${mapFrames}; map ready (unlocked, picked) after +${readyFrames}`);
// leg start: A on the map -> g_map_pend 0 in the map frame, then the leg-start frame (driving) follows
await btn('a', 'press');
let nleg = 0, started = false;
for (let i = 0; i < 300; i++) {
    await step(1); await pause(); nleg++;
    if ((await u8(S.mapPend)) === 0) { started = true; break; }
}
await btn('a', 'release');
console.log(`[${kind}] map A: leg requested after ${nleg} native frames (started=${started})`);
// the leg-start frame = next game frame; time it and count native frames with the LCD off
const lcdOnNow = async () => { const r = JSON.parse(txt(await c.call('get_lcd_registers', {}))); const l = r.registers.find(x => x[0] === 'LCDC'); return (parseInt(l[2], 16) & 0x80) !== 0; };
const fA = await u16(S.frame);
await c.call('set_profiler', { action: 'start' }); await c.call('set_profiler', { action: 'reset' });
let n = 0; while (((await u16(S.frame)) === fA) && n < 600) { await step(1); await pause(); n++; }
const fB = await u16(S.frame);
let legN = 0, black = 0;
for (let i = 0; i < 600; i++) { await step(1); await pause(); legN++; if (!(await lcdOnNow())) black++; if ((await u16(S.frame)) !== fB) break; }
const d2 = await prof();
await c.call('set_profiler', { action: 'stop' });
console.log(`[${kind}] leg-start frame: ~${legN} native frames (LCD sampled off ${black} of them); profiled frames ${(d2.frames || 0).toFixed(1)}`);
for (const l of topFuncs(d2, 1, 10)) console.log('   leg-top: ' + l);
const bank13 = (d2.functions || []).filter(f => (parseInt(f.bank, 16) || 0) === 13).map(f => `${nameOf(parseInt(f.address, 16), 13)} incl ${f.inclusive_cycles} units (~${(f.inclusive_cycles / div / perFrameMC).toFixed(2)} native frames) excl ${f.exclusive_cycles} calls ${f.calls}`);
for (const l of bank13.slice(0, 5)) console.log('   bank13: ' + l);
for (const nm of ['gb_spr_upload_set', 'gb_plat_set_theme', 'gb_plat_load_pool', 'gb_render_build_frame', 'gb_render_build_frame_fast']) {
    const f = findFn(d2, nm);
    if (f) console.log(`   leg-start: ${nm.padEnd(24)} calls ${f.calls} incl ${f.inclusive_cycles} units (~${(f.inclusive_cycles / div / perFrameMC).toFixed(2)} native frames) excl ${f.exclusive_cycles}`);
}
const a0 = await u16(S.frame);
await step(6); await pause();
const a1 = await u16(S.frame);
console.log(`   leg-start window frames ${a0} -> ${a1} (profiled ${(d2.frames || 0).toFixed(1)} native frames)`);
const fa = await u16(S.frame);
await step(N); await pause();
const fb = await u16(S.frame);
console.log(`[${kind}] driving after leg start: ${((fb - fa) & 0xFFFF)} game frames in ${N} native = ${(N / Math.max(1, ((fb - fa) & 0xFFFF))).toFixed(2)} native/game (~${(59.73 * ((fb - fa) & 0xFFFF) / N).toFixed(1)} fps)`);
