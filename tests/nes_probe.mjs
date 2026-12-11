/*
 * nes_probe.mjs - shared helpers for the Road Race NES Mesen tests.
 *
 *   startMesen()/stopMesen(): launch our own MesenCE-MCP (flags from AGENTS.md,
 *     port 9100) and stop only that PID.  Set MESEN_ATTACH=1 to use one that is
 *     already running instead (then restart it yourself between Lua runs:
 *     persistent Lua scripts survive mesen_load_rom).
 *   frameProbeLua(sym): persistent Lua probe of the Stage 2 frame structure.
 *     Hooks (addresses from the .noi): NMI vector, _nmi_exit, _frame_wait,
 *     _frame_wait_exit, _kxy_hit, _kxy_done, _vsync; write callbacks on $2006
 *     (row-select writes inside the band) and $4014 (OAM DMA).  Keeps min/max of
 *     every span over all frames and publishes them into CHR-RAM $1F00-$1FFF
 *     (sprite tiles $F0-$FF, unused by the ROM) at each end of frame.
 *   readProbe(): decode that mailbox.
 */
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { init, callTool, readBytes, writeBytes, stepFrames, sleep } from './mcp_client.mjs';

// NES controller bits (map/driving input, LESSONS.md RR8)
export const PAD = { A: 0x80, B: 0x40, SEL: 0x20, START: 0x10, UP: 0x08, DOWN: 0x04, LEFT: 0x02, RIGHT: 0x01 };

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
// RR_ROM=<path to a .nes> runs the suites on another build (its .noi next to it), e.g. roms\road_race_chrbank0.nes
export const ROM = process.env.RR_ROM ? path.resolve(process.env.RR_ROM) : path.join(ROOT, 'roms', 'road_race.nes');
export const NOI = ROM.replace(/\.nes$/, '.noi');

const MESEN_EXE = path.join(ROOT, 'MesenCE-MCP', 'MesenCE-MCP-Windows.exe');
const MESEN_ARGS = [
    '--mcp', '--mcp-port=9100', '--enableStdout', '--doNotSaveSettings',
    '--preferences.pauseWhenInBackground=false', '--preferences.pauseWhenInMenusAndConfig=false',
    '--preferences.disableOsd=true', '--video.videoFilter=None', '--nes.region=Ntsc',
    // a connected game pad's LT (rewind) / RT (fast forward) acts even in the background: rewind replays frames,
    // fires Lua callbacks twice and drops harness RAM writes (2026-12-05 smoke failures)
    '--preferences.enableRewind=false', '--preferences.allowBackgroundInput=false',
];

let child = null;

export async function startMesen() {
    if (process.env.MESEN_ATTACH === '1') { await init(); return; }
    child = spawn(MESEN_EXE, MESEN_ARGS, { stdio: 'ignore', windowsHide: false });
    const t0 = Date.now();
    for (;;) {
        await sleep(500);
        try { await init(); return; } catch (e) {
            if (Date.now() - t0 > 20000) { stopMesen(); throw new Error(`Mesen did not answer on :9100 (${e.message})`); }
        }
    }
}

export function stopMesen() {
    if (child && child.exitCode === null) {
        try { process.kill(child.pid); } catch { /* already gone */ }
    }
    child = null;
}

const statusFrame = async () => { const m = /frame=(\d+)/.exec(await callTool('mesen_get_status')); return m ? +m[1] : -1; };
// hard reset that ends up PAUSED at frame ~0 (a plain mesen_reset leaves the emulator running a few frames: a start that is not
// deterministic; 2026-12-06 nes_oam_dash flake). Call after loadRom / playback pause.
export async function hardResetPaused() {
    let f0 = await statusFrame();
    if (f0 < 20) {                                       // freshly loaded ROM: the counter must be able to go "back"
        await callTool('mesen_step', { cpuType: 'Nes', count: 30, stepType: 'PpuFrame' });
        f0 = await statusFrame();
    }
    await callTool('mesen_reset', { type: 'hard' });
    const t0 = Date.now();
    let f = await statusFrame();
    while (!(f >= 0 && f < f0) && Date.now() - t0 < 5000) { await sleep(50); f = await statusFrame(); }
    if (!(f >= 0 && f < f0)) throw new Error(`hard reset: frame counter did not restart (${f0} -> ${f})`);
    for (let k = 0; k < 20; k++) {
        await callTool('mesen_playback', { action: 'pause' });
        const a = await statusFrame(); await sleep(200); const b = await statusFrame();
        if (a === b) return;
    }
    throw new Error('hard reset: Mesen does not stay paused');
}

export async function loadRom() {
    await callTool('mesen_load_rom', { filepath: ROM });
    await sleep(1500);                                   // reset window (LESSONS.md)
    await callTool('mesen_playback', { action: 'pause' });
}

// ---- attract demo exit + leg start (LESSONS.md RR8: the ROM boots into the attract demo, not gameplay) ----
const u8 = async (S, n) => (await readBytes(S(n), 1))[0];

/*
 * exitAttract(S): leave the attract demo and the map pending with the boot default pick (g_map_pick = 1).
 * Code-truth flow (src/nes/map.s demo_frame): _rd_test_ctl = 1 + _rd_test_pad = 0, then a NEW press edge of
 * SELECT ends the demo (g_newgame = 1, g_map_pend = 1, st_lock = 1, hour restored).  SELECT is used (not B,
 * which is stick-down on the map, and not START, whose release opens the route view).  Releasing the pad
 * clears st_lock; map_frame then runs map_new_game (race_new_game + the default RIGHT / city 14 pick).
 * Does NOT start the leg: use startLeg(S).  Idempotent: if the demo is already off it only waits for the
 * map to settle.  Call it while the demo is running (right after loadRom + a few boot frames).
 */
export async function exitAttract(S) {
    // The demo arms a few dozen frames after reset and passes through _rd_demo == 2 (first frame, dm_prev = $FF,
    // which suppresses button edges) before == 1 (driving).  Wait for the driving state (or for the demo to be
    // already off) so the SELECT edge below is actually seen by demo_frame.
    for (let i = 0; i < 300; i++) {
        const d = await u8(S, '_rd_demo');
        if (d !== 2) break;
        await stepFrames(1);
    }
    if ((await u8(S, '_rd_demo')) !== 0) {               // demo running: hold SELECT until it ends
        await writeBytes(S('rd_test_ctl'), [1]);
        await writeBytes(S('rd_test_pad'), [0]);
        await stepFrames(1);
        await writeBytes(S('rd_test_pad'), [PAD.SEL]);
        for (let i = 0; i < 10; i++) {                   // hold + poll: the edge is seen within a frame or two
            await stepFrames(1);
            if ((await u8(S, '_rd_demo')) === 0) break;
        }
        await writeBytes(S('rd_test_pad'), [0]);
        await stepFrames(2);
    }
    for (let i = 0; i < 30; i++) {
        // map_frame -> map_new_game runs the same frame as the demo exit (rd_placeholder calls mode 2 while
        // g_map_pend), so the boot default pick (g_map_pick) is already set; st_lock clears on pad release.
        if (!(await u8(S, 'st_lock')) && (await u8(S, 'g_map_pend')) && (await u8(S, 'g_map_pick'))) return;
        await writeBytes(S('rd_test_pad'), [0]);
        await stepFrames(1);
    }
    throw new Error('exitAttract: map pending / st_lock / default pick did not settle');
}

/*
 * startLeg(S): from the map pending state (after exitAttract), a plain A press edge starts the leg
 * (map_frame mf_in: A edge + g_map_pick + g_5C bit 7 -> clk_start).  Ends in the driving state.
 */
export async function startLeg(S) {
    await writeBytes(S('rd_test_pad'), [PAD.A]);
    await stepFrames(2);
    await writeBytes(S('rd_test_pad'), [0]);
    await stepFrames(4);
    if ((await u8(S, 'g_map_pend'))) throw new Error('startLeg: leg did not start (g_map_pend still set)');
}

export const PROBE_NAMES = [
    'nmi',        // NMI vector -> _nmi_exit (add 7 for the interrupt, 22 for pla/rti)
    'nmi_to_a',   // NMI vector -> _frame_wait_exit (NMI + return to main)
    'win_a',      // _frame_wait_exit -> _kxy_hit (window A, sprite-0 polling included)
    'band',       // _kxy_hit -> _kxy_done (kernel)
    'work_b',     // _kxy_done -> _frame_wait (test work in window B)
    'free_b',     // _frame_wait -> next NMI (window B left idle)
    'win_b',      // _kxy_done -> next NMI (window B total)
    'frame',      // NMI -> NMI
    'hit_sl', 'hit_dot',
    'w_dot',      // dot of the 102 band-line row-select writes (second $2006), restore excluded
    'w_count',    // row-select writes per frame (102 + 1 restore)
    'w_sl_first', 'w_sl_last',
    'dma',        // $4014 writes per frame
    'nmi_sl',     // scanline at NMI entry
    'x_dot',      // dot of the 102 band-line X writes ($2005 first write): fine X applies at once
    'w_dot_restore', // the restore sequence after line 177 (immediate loads: earlier phase)
    'x_dot_restore',
];

export function frameProbeLua(S) {
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local A_NMI = rd(0xFFFA) + 256 * rd(0xFFFB)
local A_NMIX, A_FW, A_FWX = ${S('nmi_exit')}, ${S('frame_wait')}, ${S('frame_wait_exit')}
local A_HIT, A_DONE, A_VSYNC = ${S('kxy_hit')}, ${S('kxy_done')}, ${S('vsync')}
local names = {${PROBE_NAMES.map(n => `'${n}'`).join(',')}}
local st = {}
for i, n in ipairs(names) do st[n] = {65535, 0} end
local function upd(n, v) local s = st[n]; if v < s[1] then s[1] = v end; if v > s[2] then s[2] = v end end
local t = {}
local inband, tog, tog5, xc = false, 0, 0, 0
local wc, wf, wl = 0, -1, -1
local frames, nmis, vsyncs, dma_n = 0, 0, 0, 0
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.cycle"] end
local EX, WR = emu.callbackType.exec, emu.callbackType.write
emu.addMemoryCallback(function()
  local c, sl = now()
  if t.done then upd('win_b', c - t.done) end
  if t.fw then upd('free_b', c - t.fw) end
  if t.nmi then upd('frame', c - t.nmi); upd('dma', dma_n) end
  dma_n = 0; nmis = nmis + 1
  upd('nmi_sl', sl)
  t.nmi = c; t.done = nil; t.fw = nil; t.fwx = nil
end, EX, A_NMI)
emu.addMemoryCallback(function()
  local c = now(); if t.nmi then upd('nmi', c - t.nmi) end
end, EX, A_NMIX)
emu.addMemoryCallback(function()
  local c = now(); if t.nmi then upd('nmi_to_a', c - t.nmi) end; t.fwx = c
end, EX, A_FWX)
emu.addMemoryCallback(function()
  local c = now(); if t.done then upd('work_b', c - t.done); t.fw = c end
end, EX, A_FW)
emu.addMemoryCallback(function()
  local c, sl, dot = now()
  if t.fwx then upd('win_a', c - t.fwx) end
  upd('hit_sl', sl); upd('hit_dot', dot)
  t.hit = c; inband = true; wc = 0; wf = -1; wl = -1; tog = 0; tog5 = 0; xc = 0
end, EX, A_HIT)
emu.addMemoryCallback(function()
  local c = now()
  if t.hit then upd('band', c - t.hit) end
  t.done = c; t.hit = nil; inband = false
  upd('w_count', wc)
  if wf >= 0 then upd('w_sl_first', wf); upd('w_sl_last', wl) end
  frames = frames + 1
end, EX, A_DONE)
emu.addMemoryCallback(function() vsyncs = vsyncs + 1 end, EX, A_VSYNC)
emu.addMemoryCallback(function() dma_n = dma_n + 1 end, WR, 0x4014)
emu.addMemoryCallback(function()
  if not inband then return end
  tog = 1 - tog
  if tog == 0 then
    local c, sl, dot = now()
    wc = wc + 1
    if wc <= 102 then upd('w_dot', dot) else upd('w_dot_restore', dot) end
    if wf < 0 then wf = sl end
    wl = sl
  end
end, WR, 0x2006)
emu.addMemoryCallback(function()
  if not inband then return end
  tog5 = 1 - tog5
  if tog5 == 0 then
    local c, sl, dot = now(); xc = xc + 1
    if xc <= 102 then upd('x_dot', dot) else upd('x_dot_restore', dot) end
  end
end, WR, 0x2005)
local function w16(a, v) if v > 65535 then v = 65535 end; emu.write(a, v & 255, emu.memType.nesChrRam); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesChrRam) end
emu.addEventCallback(function()
  local base = 0x1F00
  for i, n in ipairs(names) do w16(base, st[n][1]); w16(base + 2, st[n][2]); base = base + 4 end
  w16(0x1FF0, frames); w16(0x1FF2, nmis); w16(0x1FF4, vsyncs)
end, emu.eventType.endFrame)
emu.log("probe armed nmi=" .. string.format("%04X", A_NMI))
`;
}

export async function armProbe(S) {
    const log = await callTool('mesen_run_lua_script', { code: frameProbeLua(S), waitMs: 500, persistent: true });
    if (!/probe armed/.test(log)) throw new Error(`Lua probe did not arm: ${String(log).slice(0, 300)}`);
}

export async function readProbe() {
    const raw = await readBytes(0x1F00, 256, 'NesChrRam');
    const u16 = o => raw[o] | (raw[o + 1] << 8);
    const res = { frames: u16(0xF0), nmis: u16(0xF2), vsync_calls: u16(0xF4) };
    PROBE_NAMES.forEach((n, i) => { res[n] = { min: u16(i * 4), max: u16(i * 4 + 2) }; });
    return res;
}

/* ---- the Stage 0 test pattern seen through the kernel tables (testpat.c) ---- */
export const BAND_TOP = 76;
export const BAND_LINES = 102;

export function kernelTables() {
    const xs = [], ys = [], lo = [];
    for (let i = 0; i < BAND_LINES; i++) {
        const x = Math.floor((48 * i * i) / 10201);
        const y = BAND_TOP + i - 16 * Math.floor(i / 25);
        xs.push(x); ys.push(y); lo.push((((y & 0xF8) << 2) | (x >> 3)) & 0xFF);
    }
    return { xs, ys, lo };
}

/* 1 = colour 3 (white), 0 = colour 0, for nametable rows 9-21 of testpat.c */
export function patternPixel(x, y) {
    const c = x >> 3, r = y >> 3;
    if (((c + (r >> 1)) & 3) === 0) return 1;
    return (x & 7) < 4 ? 1 : 0;
}

/* Count band pixels (lines 76-177) that differ from the expected picture. */
export function bandMismatches(img) {
    const { xs, ys } = kernelTables();
    let bad = 0;
    const lines = new Set();
    for (let i = 0; i < BAND_LINES; i++) {
        const L = BAND_TOP + i;
        for (let x = 0; x < 256; x++) {
            const exp = patternPixel((x + xs[i]) & 0xFF, ys[i]);
            const [r, g, b] = img.pixel(Math.floor(x * img.width / 256), Math.floor(L * img.height / 240));
            const got = (r + g + b) / 3 > 128 ? 1 : 0;
            if (got !== exp) { bad++; lines.add(L); }
        }
    }
    return { bad, lines: [...lines].slice(0, 20) };
}
