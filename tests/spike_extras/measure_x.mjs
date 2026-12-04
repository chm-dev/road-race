/*
 * measure_x.mjs - Stage 4 extras micro-benchmarks in MesenCE-MCP (own process on port 9101).
 *
 *   ./tests/spike_extras/spike_extras.ps1
 *   node tests/spike_extras/measure_x.mjs <mode> [frames]     # mode 0 split dashboard, 1 all, 2 none
 *   -> tests/data/spike_extras_mode<mode>.json
 *
 * Lua (persistent): exec callback on _x_mark records cycles since the previous mark under the new
 * _x_id (min/max/sum); a span with an NMI inside is dropped (counted).  NMI: vector -> _nmi_exit
 * cycles, and positions (dots since line 241 dot 0) of the NMI's last $2007 write, its $2001 write
 * and _nmi_exit; the pre-render line starts at 20 * 341 = 6,820 dots.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';

process.env.MESEN_MCP_URL = process.env.MESEN_MCP_URL || 'http://localhost:9101/mcp';
const { init, callTool, readBytes, writeBytes, sleep, symbolsFromNoi, requireSymbol } = await import('../mcp_client.mjs');

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const ROM = path.join(ROOT, 'roms', 'spike_extras.nes');
const SYM = symbolsFromNoi(path.join(ROOT, 'roms', 'spike_extras.noi'));
const S = n => requireSymbol(SYM, n);
const MESEN_EXE = path.join(ROOT, 'MesenCE-MCP', 'MesenCE-MCP-Windows.exe');
const MESEN_ARGS = ['--mcp', '--mcp-port=9101', '--enableStdout', '--doNotSaveSettings',
    '--preferences.pauseWhenInBackground=false', '--preferences.pauseWhenInMenusAndConfig=false',
    '--preferences.disableOsd=true', '--video.videoFilter=None', '--nes.region=Ntsc'];
let child = null;

async function startMesen() {
    child = spawn(MESEN_EXE, MESEN_ARGS, { stdio: 'ignore' });
    const t0 = Date.now();
    for (;;) {
        await sleep(500);
        try { await init(); return; } catch (e) {
            if (Date.now() - t0 > 20000) { stopMesen(); throw new Error(`Mesen did not answer on :9101 (${e.message})`); }
        }
    }
}
function stopMesen() {
    if (child && child.exitCode === null) { try { process.kill(child.pid); } catch { /* gone */ } }
    child = null;
}
async function step(n) {
    while (n > 0) {
        const c = Math.min(n, 60);
        await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' });
        n -= c;
    }
}
const u16 = (b, o) => b[o] | (b[o + 1] << 8);
const MAILBOX = 0x0700;           // unused RAM in this ROM (BSS ends below $0700: checked by the build print)
const SPANS = { 1: 'calibration', 2: 'oam_c', 4: 'oam_a', 6: 'coll_c', 7: 'coll_a', 9: 'dash_c', 10: 'dash_a', 12: 'zone_c', 13: 'zone_a' };
const NMI = ['nmi_cycles', 'last_2007_pos', 'ppumask_pos', 'nmi_exit_pos'];

function lua() {
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local A_NMI = rd(0xFFFA) + 256 * rd(0xFFFB)
local A_MARK, A_ID, A_EXIT, A_FR = ${S('_x_mark')}, ${S('_x_id')}, ${S('_nmi_exit')}, ${S('_x_frame')}
local ev = {{65535, 0}, {65535, 0}}   -- packets of even x_frame: NMI cycles, last $2007 pos
local sp = {}
for i = 0, 15 do sp[i] = {65535, 0, 0, 0} end
local nm = {}
for i = 1, 4 do nm[i] = {65535, 0} end
local prev, nmi_seen, dropped, in_nmi, t_nmi, last7 = nil, false, 0, false, 0, -1
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.cycle"] end
local function pos(sl, dot) local l = (sl - 241) % 262; return l * 341 + dot end
local function upn(i, v) if v < nm[i][1] then nm[i][1] = v end; if v > nm[i][2] then nm[i][2] = v end end
emu.addMemoryCallback(function()
  local c = now(); local id = rd(A_ID)
  if prev and id <= 15 then
    if nmi_seen then dropped = dropped + 1 else
      local d = c - prev; local s = sp[id]
      if d < s[1] then s[1] = d end; if d > s[2] then s[2] = d end; s[3] = s[3] + d; s[4] = s[4] + 1
    end
  end
  prev = c; nmi_seen = false
end, emu.callbackType.exec, A_MARK)
emu.addMemoryCallback(function() t_nmi = now(); nmi_seen = true; in_nmi = true; last7 = -1 end, emu.callbackType.exec, A_NMI)
emu.addMemoryCallback(function()
  local c, sl, dot = now(); upn(1, c - t_nmi); upn(4, pos(sl, dot)); if last7 >= 0 then upn(2, last7) end; in_nmi = false
  if rd(A_FR) % 2 == 0 then local d = c - t_nmi; if d < ev[1][1] then ev[1][1] = d end; if d > ev[1][2] then ev[1][2] = d end
    if last7 >= 0 then if last7 < ev[2][1] then ev[2][1] = last7 end; if last7 > ev[2][2] then ev[2][2] = last7 end end end
end, emu.callbackType.exec, A_EXIT)
emu.addMemoryCallback(function() if in_nmi then local c, sl, dot = now(); last7 = pos(sl, dot) end end, emu.callbackType.write, 0x2007)
emu.addMemoryCallback(function() if in_nmi then local c, sl, dot = now(); upn(3, pos(sl, dot)) end end, emu.callbackType.write, 0x2001)
local function w16(a, v) if v > 65535 then v = 65535 end; if v < 0 then v = 0 end
  emu.write(a, v & 255, emu.memType.nesMemory); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesMemory) end
emu.addEventCallback(function()
  local b = ${MAILBOX}
  for i = 0, 15 do local s = sp[i]; w16(b, s[1]); w16(b + 2, s[2]); w16(b + 4, s[4] > 0 and (s[3] // s[4]) or 0); w16(b + 6, s[4]); b = b + 8 end
  for i = 1, 4 do w16(b, nm[i][1]); w16(b + 2, nm[i][2]); b = b + 4 end
  w16(b, dropped); b = b + 2
  w16(b, ev[1][1]); w16(b + 2, ev[1][2]); w16(b + 4, ev[2][1]); w16(b + 6, ev[2][2])
end, emu.eventType.endFrame)
emu.log("probe armed")
`;
}

const mode = Number(process.argv[2] ?? 0);
const frames = Number(process.argv[3] ?? 600);
if (S('s__BSS') + S('l__BSS') > MAILBOX) throw new Error('mailbox overlaps BSS');
await startMesen();
try {
    await callTool('mesen_load_rom', { filepath: ROM });
    await sleep(1500);
    await callTool('mesen_playback', { action: 'pause' });
    await writeBytes(S('_x_mode'), [mode]);
    await step(3);
    const log = await callTool('mesen_run_lua_script', { code: lua(), waitMs: 500, persistent: true });
    if (!/probe armed/.test(log)) throw new Error(`Lua: ${String(log).slice(0, 300)}`);
    await step(frames);
    const raw = await readBytes(MAILBOX, 16 * 8 + 4 * 4 + 2 + 8);
    const res = { rom: 'roms/spike_extras.nes', mode, mode_name: ['split dashboard (Atari 30 Hz: odd = digits+odometer+mph needle, even = rpm needle)', 'whole dashboard every frame', 'no dashboard stripes', 'observed scene (player + 4 traffic + roadside + 2 horizon, on screen), no collision contact, split dashboard'][mode], frames_stepped: frames, spans: {}, nmi: {} };
    for (const [id, name] of Object.entries(SPANS)) {
        const o = Number(id) * 8;
        res.spans[name] = { min: u16(raw, o), max: u16(raw, o + 2), mean: u16(raw, o + 4), n: u16(raw, o + 6) };
    }
    NMI.forEach((n, i) => { res.nmi[n] = { min: u16(raw, 128 + i * 4), max: u16(raw, 130 + i * 4) }; });
    res.spans_dropped_nmi_inside = u16(raw, 144);   // includes span 0 (crosses the NMI by design)
    res.nmi_even_x_frame = { nmi_cycles: { min: u16(raw, 146), max: u16(raw, 148) }, last_2007_pos: { min: u16(raw, 150), max: u16(raw, 152) } };
    res.prerender_starts_at_pos = 20 * 341;
    const rd1 = async n => (await readBytes(S(n), 1))[0];
    res.errors = { oam: await rd1('_x_err_oam'), coll: await rd1('_x_err_coll'), dash: await rd1('_x_err_dash'), zone: await rd1('_x_err_zone') };
    res.oam_checks = await rd1('_x_oam_checks');
    res.coll_mismatch_snapshot = Array.from(await readBytes(S('_x_dbg'), 64)).map(v => v.toString(16).padStart(2, '0')).join(' ');
    res.hits = { p1: await rd1('_x_hits_p1'), m: await rd1('_x_hits_m') };
    res.oam_used_last = await rd1('_oam_used');
    res.dash_len_last = await rd1('_xa_len');
    const cal = res.spans.calibration.min;
    res.net = {};
    for (const n of Object.values(SPANS)) if (n !== 'calibration') res.net[n] = { min: res.spans[n].min - cal, max: res.spans[n].max - cal, mean: res.spans[n].mean - cal };
    const shot = path.join(ROOT, 'shots', 'spike_extras', `mode${mode}_end.png`);
    fs.mkdirSync(path.dirname(shot), { recursive: true });
    await callTool('mesen_take_screenshot', { outputFile: shot });
    console.log(JSON.stringify(res, null, 1));
    const out = path.join(ROOT, 'tests', 'data', `spike_extras_mode${mode}.json`);
    fs.writeFileSync(out, JSON.stringify(res, null, 1) + '\n');
    console.log('wrote', out);
} finally { stopMesen(); }
