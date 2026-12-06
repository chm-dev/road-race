/*
 * nes_curve_repro.mjs - road-drift blocker (BUGS&FEATS 2026-12-06): drive with a scripted pad and log the road state
 * every frame so two ROMs / two builds can be compared.
 *
 *   node tests/nes_curve_repro.mjs <rom> <noi> <out.json> [frames=1500] [mode=auto|manual] [leg_skip=0]
 *
 * mode auto  : A held + autopilot steering toward the road ($3F vs $26, as nes_smoke drivePad), shifts by the cap rule.
 * mode manual: A held, steer LEFT/RIGHT in pulses (like a player correcting a curve), shifts by the cap rule.
 * Per frame: $5E $60 $6D $7C $26 $28 $3F $5F $2F, horizon, jk[51] max step, jk[0], jk[50].  Screenshots at start,
 * every 150 frames and when a jump of the road is detected.
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, startMesen, stopMesen } from './nes_probe.mjs';

const [rom, noi, out, framesArg, mode = 'auto'] = process.argv.slice(2);
const FRAMES = +(framesArg || 1500);
const SYM = symbolsFromNoi(noi);
const S = n => requireSymbol(SYM, n);
const PAD = { A: 0x80, B: 0x40, SEL: 0x20, START: 0x10, UP: 0x08, DOWN: 0x04, LEFT: 0x02, RIGHT: 0x01 };
const GEAR_CAP = [0x0F, 0x1F, 0x3F];
const msleep = ms => new Promise(r => setTimeout(r, ms));
const statusFrame = async () => { const m = /frame=(\d+)/.exec(await callTool('mesen_get_status')); return m ? +m[1] : -1; };

async function hardResetPaused() {
    const f0 = await statusFrame();
    await callTool('mesen_reset', { type: 'hard' });
    const t0 = Date.now();
    let f = await statusFrame();
    while (!(f >= 0 && f < f0) && Date.now() - t0 < 5000) { await msleep(50); f = await statusFrame(); }
    for (let k = 0; k < 20; k++) {
        await callTool('mesen_playback', { action: 'pause' });
        const a = await statusFrame(); await msleep(200); const b = await statusFrame();
        if (a === b) return;
    }
    throw new Error('Mesen does not stay paused');
}
async function step(n) {
    while (n > 0) { const c = Math.min(n, 60); await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' }); n -= c; }
}
const ZP = ['5E', '60', '6D', '7C', '26', '28', '3F', '5F', '2F', '1F', '12', '5A', '07'];
const zpAddr = n => { const v = SYM['g_' + n]; return v !== undefined ? v : parseInt(n, 16); };

async function main() {
    await startMesen();
    try {
        await callTool('mesen_load_rom', { filepath: path.resolve(rom) });
        await msleep(1500);
        await callTool('mesen_playback', { action: 'pause' });
        await hardResetPaused();
        await step(90);
        const lua = `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local n = 0
emu.addMemoryCallback(function()
  local o = 0x1E00
  local v = {rd(0xA0), rd(0xA1), rd(${S('rd_geo_ok')}), rd(${S('g_5E')}), rd(${S('rd_geo_5E')}), rd(${S('g_60')}), rd(${S('rd_geo_60')}), rd(${S('g_6D')}), rd(${S('g_2F')})}
  for i, x in ipairs(v) do emu.write(o + i - 1, x, emu.memType.nesChrRam) end
  n = n + 1; emu.write(0x1E80, n & 255, emu.memType.nesChrRam)
end, emu.callbackType.exec, ${S('rd_even_geo')})
emu.log("armed")`;
        await callTool('mesen_run_lua_script', { code: lua, waitMs: 300, persistent: true });
        await writeBytes(S('rd_test_ctl'), [process.env.NOCAR === '1' ? 5 : 1]);
        await writeBytes(S('rd_test_pad'), [0]);
        const shotDir = path.join(ROOT, 'shots', 'curve_repro', path.basename(out, '.json'));
        fs.mkdirSync(shotDir, { recursive: true });
        const rows = [];
        let pad = PAD.A, hold = 0, cnt = 0;
        let prev = null;
        for (let f = 0; f < FRAMES; f++) {
            const g = {};
            const zp = await readBytes(0, 256);
            for (const n of ZP) { const a = zpAddr(n); g[n] = a < 256 ? zp[a] : (await readBytes(a, 1))[0]; }
            const ex = await readBytes(0xA0, 2); const ov = (await readBytes(S('rd_overruns'), 1))[0]; const gok = (await readBytes(S('rd_geo_ok'), 1))[0]; const eg = Array.from(await readBytes(0x1E00, 0x81, 'NesChrRam')); const hzlo = (await readBytes(S('g_hzlo'), 1))[0], hzhi = (await readBytes(S('g_hzhi'), 1))[0];
            const jk = Array.from(await readBytes(S('rd_jk'), 51));
            let ms = 0;
            for (let i = 1; i < 51; i++) ms = Math.max(ms, Math.abs(((jk[i] - jk[i - 1] + 128) & 255) - 128));
            const row = { f, ...g, hz: hzlo + 256 * hzhi, EG: eg.slice(0,9).concat([eg[0x80]]), A0: ex[0], A1: ex[1], ov, gok, jk0: jk[0], jk50: jk[50], maxstep: ms, pad };
            rows.push(row);
            if (f % 150 === 0 || (prev && Math.abs(((row['7C'] - prev['7C'] + 128) & 255) - 128) > 24)) {
                await callTool('mesen_take_screenshot', { outputFile: path.join(shotDir, `f${String(f).padStart(5, '0')}.png`) });
            }
            prev = row;
            // next pad
            let p = PAD.A;
            if (g['1F'] < 3 && g['12'] === 0 && g['5F'] >= GEAR_CAP[g['1F']]) p = PAD.UP;
            else if (mode === 'auto' || (mode.startsWith('late') && f < +mode.slice(4))) {
                const d = ((g['3F'] - g['26'] + 128) & 0xFF) - 128;
                if (d > 3) p |= PAD.LEFT; else if (d < -3) p |= PAD.RIGHT;
            } else if (mode === 'none') {          // throttle only, never steers\n            } else {                               // manual: 40-frame pulses of alternating steering
                cnt++;
                const ph = Math.floor(cnt / 40) % 4;
                if (ph === 1) p |= PAD.LEFT; else if (ph === 3) p |= PAD.RIGHT;
            }
            pad = p;
            await writeBytes(S('rd_test_pad'), [pad]);
            await step(1);
        }
        fs.writeFileSync(out, JSON.stringify({ rom, mode, rows }));
        console.log(`wrote ${out} (${rows.length} frames)`);
        if (process.env.CHECK === '1') {           // regression check for the 2026-12-06 road-drift blocker (car sprite ON)
            let alt = 0, worst = 0;
            for (let i = 1; i < rows.length; i++) {
                const d = Math.abs(((rows[i]['7C'] - rows[i - 1]['7C'] + 128) & 255) - 128);
                worst = Math.max(worst, d); if (d >= 20) alt++;
            }
            const ok = alt === 0 && process.env.NOCAR !== '1';
            console.log(`${ok ? 'PASS' : 'FAIL'}  car-on road top x ($7C) steady between consecutive frames (odd/even parity): ${alt} jumps >= 20, worst ${worst}`);
            if (!ok) process.exitCode = 1;
        }
    } finally { stopMesen(); }
}
main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
