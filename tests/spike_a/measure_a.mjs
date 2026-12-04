/*
 * measure_a.mjs - Stage 3 prototype A measurements in MesenCE-MCP (port 9100, own process).
 *
 *   ./tests/spike_a/spike_a.ps1
 *   node tests/spike_a/measure_a.mjs probe [frames]        # cycle/dot probe over the trace playback
 *   node tests/spike_a/measure_a.mjs shots n1,n2,...[:k]   # hold at stream frames, screenshot (+k following frames)
 *
 * probe: Lua exec/write callbacks (addresses from roms/spike_a.noi) keep min/max per span:
 *   nmi, win_a (frame_wait exit -> hit), logic even/odd (_spk_logic_begin -> _end, the verification
 *   checksum _spk_acc_end -> _spk_jk_begin excluded), geo (geometry + accumulate), jk, odd (marking
 *   pointer), kpoll (kernel entry -> hit = idle), band (hit -> done), win_b (done -> NMI), frame;
 *   band write dots: $2005 X (fine X applies at once), $2006 v<-t, $2000 (BG table switch).
 *   Result: tests/data/spike_a_probe.json.
 *   node tests/spike_a/measure_a.mjs seq start:count [subdir]  # free-running consecutive frames -> shots/<subdir>/
 * shots: shots/spike_a/f<n>.png + shots/spike_a/f<n>.json (nframe, jk[51], jh, err read back);
 *   compare with python -I tests/spike_a/compare_shots.py.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { init, callTool, readBytes, writeBytes, sleep, symbolsFromNoi, requireSymbol } from '../mcp_client.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const ROM = path.join(ROOT, 'roms', 'spike_a.nes');
const NOI = path.join(ROOT, 'roms', 'spike_a.noi');
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const MESEN_EXE = path.join(ROOT, 'MesenCE-MCP', 'MesenCE-MCP-Windows.exe');
const MESEN_ARGS = ['--mcp', '--mcp-port=9100', '--enableStdout', '--doNotSaveSettings',
    '--preferences.pauseWhenInBackground=false', '--preferences.pauseWhenInMenusAndConfig=false',
    '--preferences.disableOsd=true', '--video.videoFilter=None', '--nes.region=Ntsc'];
let child = null;

async function startMesen() {
    child = spawn(MESEN_EXE, MESEN_ARGS, { stdio: 'ignore' });
    const t0 = Date.now();
    for (;;) {
        await sleep(500);
        try { await init(); return; } catch (e) {
            if (Date.now() - t0 > 20000) { stopMesen(); throw new Error(`Mesen did not answer on :9100 (${e.message})`); }
        }
    }
}
function stopMesen() {
    if (child && child.exitCode === null) { try { process.kill(child.pid); } catch { /* gone */ } }
    child = null;
}
async function loadRom() {
    await callTool('mesen_load_rom', { filepath: ROM });
    await sleep(1500);
    await callTool('mesen_playback', { action: 'pause' });
}
async function step(n) {
    while (n > 0) {
        const c = Math.min(n, 60);
        await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' });
        n -= c;
    }
}
const u16 = (b, o) => b[o] | (b[o + 1] << 8);

const NAMES = ['nmi', 'win_a', 'logic_even', 'logic_odd', 'geo', 'jk', 'odd', 'kpoll', 'band', 'win_b', 'frame',
    'hit_sl', 'hit_dot', 'x_dot', 'vt_dot', 'c2000_dot', 'x_count', 'vt_count', 'c2000_count', 'ck', 'logic_end_sl', 'hz', 'pal', 'free_b'];
const MAILBOX = 0x0600;
const FR = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests', 'spike_a', 'gen', 'spk_index.json'), 'utf8')).frames.length;

function probeLua() {
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local A_NMI = rd(0xFFFA) + 256 * rd(0xFFFB)
local A = {nmix=${S('nmi_exit')}, fwx=${S('frame_wait_exit')}, lb=${S('spk_logic_begin')}, le=${S('spk_logic_end')},
  gb=${S('spk_geo_begin')}, ae=${S('spk_acc_end')}, jb=${S('spk_jk_begin')}, je=${S('spk_jk_end')},
  ob=${S('spk_odd_begin')}, oe=${S('spk_odd_end')}, hb=${S('spk_hz_begin')}, he=${S('spk_hz_end')}, pb=${S('spk_pal_begin')}, ke=${S('spk_kernel')}, hit=${S('kxa_hit')}, done=${S('kxa_done')}}
local names = {${NAMES.map(n => `'${n}'`).join(',')}}
local st = {}
for i, n in ipairs(names) do st[n] = {65535, 0} end
local function upd(n, v) local s = st[n]; if v < s[1] then s[1] = v end; if v > s[2] then s[2] = v end end
local t = {}
local inband, t5, t6, xc, vc, cc = false, 0, 0, 0, 0, 0
local frames, even_n, odd_n = 0, 0, 0
local sum_even, sum_odd = 0, 0
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.cycle"] end
local EX, WR = emu.callbackType.exec, emu.callbackType.write
local function on(addr, f) emu.addMemoryCallback(f, EX, addr) end
on(A_NMI, function() local c = now()
  if t.done then upd('win_b', c - t.done) end
  if t.le then upd('free_b', c - t.le) end; t.le = nil
  if t.nmi then upd('frame', c - t.nmi) end
  t.nmi = c; t.done = nil end)
on(A.nmix, function() local c = now(); if t.nmi then upd('nmi', c - t.nmi) end end)
on(A.fwx, function() t.fwx = now() end)
on(A.lb, function() t.lb = now(); t.even = false; t.ck = 0; t.ob = nil; t.gb = nil; t.hb = nil; t.pb = nil end)
on(A.gb, function() t.gb = now(); t.even = true end)
on(A.ae, function() local c = now(); upd('geo', c - t.gb); t.ae = c end)
on(A.jb, function() local c = now(); t.ck = c - t.ae; upd('ck', t.ck); t.jb = c end)
on(A.je, function() local c = now(); upd('jk', c - t.jb) end)
on(A.ob, function() t.ob = now() end)
on(A.hb, function() t.hb = now() end)
on(A.he, function() local c = now(); if t.hb then upd('hz', c - t.hb) end end)
on(A.pb, function() t.pb = now() end)
on(A.oe, function() local c = now(); if t.ob then upd('odd', c - t.ob) end end)
on(A.le, function() local c, sl = now()
  if t.lb and t.fwx then
    local d = c - t.lb - t.ck
    if t.even then upd('logic_even', d); sum_even = sum_even + d; even_n = even_n + 1
    else upd('logic_odd', d); sum_odd = sum_odd + d; odd_n = odd_n + 1 end
    upd('logic_end_sl', sl); if t.pb then upd('pal', c - t.pb) end; t.le = c
  end end)
on(A.ke, function() t.ke = now() end)
on(A.hit, function() local c, sl, dot = now()
  if t.ke then upd('kpoll', c - t.ke) end
  if t.fwx then upd('win_a', c - t.fwx) end
  upd('hit_sl', sl); upd('hit_dot', dot)
  t.hit = c; inband = true; t5 = 0; t6 = 0; xc = 0; vc = 0; cc = 0 end)
on(A.done, function() local c = now()
  if t.hit then upd('band', c - t.hit) end
  t.done = c; inband = false
  upd('x_count', xc); upd('vt_count', vc); upd('c2000_count', cc)
  frames = frames + 1 end)
emu.addMemoryCallback(function()
  if not inband then return end
  t5 = 1 - t5
  if t5 == 0 then local c, sl, dot = now(); xc = xc + 1; upd('x_dot', dot) end
end, WR, 0x2005)
emu.addMemoryCallback(function()
  if not inband then return end
  t6 = 1 - t6
  if t6 == 0 then local c, sl, dot = now(); vc = vc + 1; upd('vt_dot', dot) end
end, WR, 0x2006)
emu.addMemoryCallback(function()
  if not inband then return end
  local c, sl, dot = now(); cc = cc + 1; upd('c2000_dot', dot)
end, WR, 0x2000)
local function w16(a, v) if v > 65535 then v = 65535 end; if v < 0 then v = 0 end
  emu.write(a, v & 255, emu.memType.nesMemory); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesMemory) end
emu.addEventCallback(function()
  local base = ${MAILBOX}
  for i, n in ipairs(names) do w16(base, st[n][1]); w16(base + 2, st[n][2]); base = base + 4 end
  w16(${MAILBOX + 0xE0}, frames); w16(${MAILBOX + 0xE2}, even_n); w16(${MAILBOX + 0xE4}, odd_n)
  w16(${MAILBOX + 0xE6}, sum_even // 1024); w16(${MAILBOX + 0xE8}, sum_odd // 1024)
end, emu.eventType.endFrame)
emu.log("probe armed")
`;
}

async function probe(frames) {
    await startMesen();
    try {
        await loadRom();
        await step(5);
        const log = await callTool('mesen_run_lua_script', { code: probeLua(), waitMs: 500, persistent: true });
        if (!/probe armed/.test(log)) throw new Error(`Lua: ${String(log).slice(0, 300)}`);
        await step(frames);
        const raw = await readBytes(MAILBOX, 256);
        const res = { rom: 'roms/spike_a.nes', frames_stepped: frames, frames_band: u16(raw, 0xE0),
            even_frames: u16(raw, 0xE2), odd_frames: u16(raw, 0xE4) };
        res.logic_even_mean = Math.round(u16(raw, 0xE6) * 1024 / Math.max(1, res.even_frames));
        res.logic_odd_mean = Math.round(u16(raw, 0xE8) * 1024 / Math.max(1, res.odd_frames));
        NAMES.forEach((n, i) => { res[n] = { min: u16(raw, i * 4), max: u16(raw, i * 4 + 2) }; });
        const e = await readBytes(S('spk_err'), 1);
        res.model_checksum_errors = e[0];
        const nf = await readBytes(S('spk_nframe'), 2);
        res.nframe_end = u16(nf, 0);
        const shot = path.join(ROOT, 'shots', 'spike_a', 'probe_end.png');
        fs.mkdirSync(path.dirname(shot), { recursive: true });
        await callTool('mesen_take_screenshot', { outputFile: shot });
        console.log(JSON.stringify(res, null, 1));
        const out = path.join(ROOT, 'tests', 'data', 'spike_a_probe.json');
        fs.writeFileSync(out, JSON.stringify(res, null, 1) + '\n');
        console.log('wrote', out);
    } finally { stopMesen(); }
}

async function shots(spec) {
    const [list, kk] = spec.split(':');
    const targets = list.split(',').map(Number).sort((a, b) => a - b);
    const follow = Number(kk ?? 0);
    const dir = path.join(ROOT, 'shots', 'spike_a');
    fs.mkdirSync(dir, { recursive: true });
    await startMesen();
    try {
        await loadRom();
        await writeBytes(S('spk_hold'), [1]);       // hold from now on; advance with spk_step
        await step(3);
        const nframe = async () => u16(await readBytes(S('spk_nframe'), 2), 0);
        for (const t of targets) {
            for (let k = 0; k <= follow; k++) {
                const want = t + k;
                let cur = await nframe();
                while (cur !== want) {
                    const n = Math.min((want - cur + FR) % FR, 250);
                    await writeBytes(S('spk_step'), [n]);
                    await step(n + 1);
                    cur = await nframe();
                }
                await step(2);                          // two frames showing the held state
                const shot = path.join(dir, `f${want}.png`);
                await callTool('mesen_take_screenshot', { outputFile: shot });
                const jk = await readBytes(S('spk_jk'), 51);
                const jh = (await readBytes(S('spk_jh'), 1))[0];
                const err = (await readBytes(S('spk_err'), 1))[0];
                const vp = await readBytes(S('spk_vp'), 2);
                fs.writeFileSync(path.join(dir, `f${want}.json`), JSON.stringify({ nframe: await nframe(), jk, jh, err, vp }) + '\n');
                console.log('shot', want, 'err', err);
            }
        }
    } finally { stopMesen(); }
}

// seq start:count - FREE-RUNNING consecutive frames (palette timing as in normal play): hold to reach
// start-1, release, then one screenshot per frame.  The band on screen shows stream frame nframe-1 (the
// window-B logic already advanced to nframe when Mesen stops), so files are named by the shown frame.
async function seq(spec, sub) {
    const [s0, cnt] = spec.split(':').map(Number);
    const dir = path.join(ROOT, 'shots', sub ?? 'spike_a');
    fs.mkdirSync(dir, { recursive: true });
    await startMesen();
    try {
        await loadRom();
        await writeBytes(S('spk_hold'), [1]);
        await step(3);
        const nframe = async () => u16(await readBytes(S('spk_nframe'), 2), 0);
        let cur = await nframe();
        while (cur !== s0 - 1) {
            const n = Math.min((s0 - 1 - cur + FR) % FR, 250);
            await writeBytes(S('spk_step'), [n]);
            await step(n + 1);
            cur = await nframe();
        }
        await step(2);
        await writeBytes(S('spk_hold'), [0]);
        for (let k = 0; k < cnt; k++) {
            await step(1);
            const shown = (await nframe()) - 1;
            await callTool('mesen_take_screenshot', { outputFile: path.join(dir, `f${shown}.png`) });
            const err = (await readBytes(S('spk_err'), 1))[0];
            fs.writeFileSync(path.join(dir, `f${shown}.json`), JSON.stringify({ nframe: shown, jk: null, jh: null, err, free_running: true }) + '\n');
            console.log('seq shot', shown, 'err', err);
        }
    } finally { stopMesen(); }
}

const mode = process.argv[2] ?? 'probe';
if (mode === 'seq') { await seq(process.argv[3] ?? '430:12', process.argv[4]); process.exit(0); }
if (mode === 'probe') await probe(Number(process.argv[3] ?? 2650));
else if (mode === 'shots') await shots(process.argv[3] ?? '20');
else throw new Error(`unknown mode ${mode}`);
