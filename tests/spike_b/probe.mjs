/*
 * probe.mjs - Mesen helpers for Stage 3 prototype B (from tests/nes_probe.mjs).
 *
 * Own MesenCE-MCP on port 9101 (prototype A uses 9100); stops only the PID it started.
 * frameProbeLua(S): persistent Lua probe of the prototype B frame:
 *   NMI vector, _nmi_vram_done, _nmi_exit, _frame_wait(_exit), _split_frame, _sp_hit, _sp_done,
 *   _lr_start, _lr_end; writes to $2005/$2006/$2000 inside the split, $2007 inside the NMI, $4014.
 * Results (min/max, counts, 100-cycle histograms of the live path) go to CHR-RAM $1C00-$1FFF
 * (pattern table 1 tiles $C0-$FF, unused by the ROM).
 */
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';

process.env.MESEN_MCP_URL ??= 'http://localhost:9101/mcp';
const mc = await import('../mcp_client.mjs');
export const { init, callTool, readBytes, writeBytes, sleep, symbolsFromNoi, requireSymbol, stepFrames } = mc;

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
export const ROM = path.join(ROOT, 'roms', 'spike_b.nes');
export const NOI = path.join(ROOT, 'roms', 'spike_b.noi');
const MESEN_EXE = path.join(ROOT, 'MesenCE-MCP', 'MesenCE-MCP-Windows.exe');
const MESEN_ARGS = [
    '--mcp', '--mcp-port=9101', '--enableStdout', '--doNotSaveSettings',
    '--preferences.pauseWhenInBackground=false', '--preferences.pauseWhenInMenusAndConfig=false',
    '--preferences.disableOsd=true', '--video.videoFilter=None', '--nes.region=Ntsc',
];
let child = null;

export async function startMesen() {
    child = spawn(MESEN_EXE, MESEN_ARGS, { stdio: 'ignore', windowsHide: false });
    const t0 = Date.now();
    for (;;) {
        await sleep(500);
        try { await init(); return child.pid; } catch (e) {
            if (Date.now() - t0 > 20000) { stopMesen(); throw new Error(`Mesen did not answer on :9101 (${e.message})`); }
        }
    }
}

export function stopMesen() {
    if (child && child.exitCode === null) { try { process.kill(child.pid); } catch { /* gone */ } }
    child = null;
}

export async function loadRom() {
    await callTool('mesen_load_rom', { filepath: ROM });
    await sleep(1500);
    await callTool('mesen_playback', { action: 'pause' });
}

export const NAMES = [
    'nmi',        // NMI vector -> _nmi_exit (last PPU register write of the NMI)
    'nmi_vram',   // NMI vector -> _nmi_vram_done (OAM DMA + palette + stripes)
    'nmi_exit_sl', 'nmi_exit_dot',
    'last2007_sl', 'last2007_dot',   // last $2007 write of the NMI (must be before line 261)
    'vram_bytes', // $2007 writes in the NMI minus the 32 palette bytes
    'win_a',      // _frame_wait_exit -> _replay_next (free)
    'poll',       // _split_frame -> _sp_hit (busy: waiting for the line-62 hit)
    'split',      // _sp_hit -> _sp_done (busy: horizon split + 13-line wait + road split)
    'replay',     // _replay_next -> _split_frame (trace replay in window A: stands in for game logic; not B's cost)
    'pal',        // _sp_done -> _lr_start (palette staging)
    'live_even',  // _lr_start -> _lr_end on even Atari frames (road shape changes)
    'live_odd',   // same on odd frames (markings)
    'free_b',     // _lr_end -> next NMI (free)
    'frame',      // NMI -> NMI
    'hit_sl', 'hit_dot',
    'hz_x_dot', 'hz_v_dot', 'rd_x_dot', 'rd_v_dot', 'rd_ctrl_dot',  // split write dots
    'hz_sl', 'rd_sl',
    'lr_cost', 'lr_bytes', 'lr_deferred', 'lr_miss', 'dma',
    'vram_even', 'vram_odd',   // NMI nametable bytes by the Atari parity of the frame whose list it drains
    'pend_run',   // longest run of consecutive frames a tile row stayed pending (deferred)
];

export function frameProbeLua(S) {
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local function rd16(a) return rd(a) + 256 * rd(a + 1) end
local A_NMI = rd(0xFFFA) + 256 * rd(0xFFFB)
local A = { nvd = ${S('nmi_vram_done')}, nx = ${S('nmi_exit')}, fw = ${S('frame_wait')}, fwx = ${S('frame_wait_exit')},
  sf = ${S('split_frame')}, rp = ${S('replay_next')}, hit = ${S('sp_hit')}, spd = ${S('sp_done')}, ls = ${S('lr_start')}, le = ${S('lr_end')} }
local V = { cur = ${S('cur')}, tgt = ${S('tgt')}, odd = ${S('sb_odd')}, cost = ${S('lr_cost')}, bytes = ${S('lr_bytes')}, defer = ${S('lr_deferred')}, miss = ${S('lr_miss')} }
local names = {${NAMES.map(n => `'${n}'`).join(',')}}
local st = {}
for i, n in ipairs(names) do st[n] = {65535, 0} end
local function upd(n, v) local s = st[n]; if v < s[1] then s[1] = v end; if v > s[2] then s[2] = v end end
local hist = {}; for i = 0, 255 do hist[i] = 0 end      -- [0..127] even, [128..255] odd, 200-cycle buckets
local cnt = { frames = 0, defer_frames = 0, defer_rows = 0, miss = 0, live_even_sum = 0, live_even_n = 0, live_odd_sum = 0, live_odd_n = 0, vram_over = 0 }
local t = {}
local ls_c, ls_odd = nil, 0
local ls_nmi, nmi_c0 = 0, nil
local lost = 0
local last_odd = 0
local run = {}; for i = 0, 12 do run[i] = 0 end
local innmi, insplit, n2007, n2005, n2006 = false, false, 0, 0, 0
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.cycle"] end
local EX, WR = emu.callbackType.exec, emu.callbackType.write
emu.addMemoryCallback(function()
  local c = now()
  if t.le then upd('free_b', c - t.le) end
  if t.nmi then upd('frame', c - t.nmi); upd('dma', t.dma or 0) end
  t = { nmi = c, dma = 0 }
  nmi_c0 = c
  innmi = true; n2007 = 0
end, EX, A_NMI)
emu.addMemoryCallback(function() local c = now(); if t.nmi then upd('nmi_vram', c - t.nmi) end end, EX, A.nvd)
emu.addMemoryCallback(function()
  local c, sl, dot = now()
  if t.nmi then upd('nmi', c - t.nmi) end
  if ls_c and nmi_c0 then ls_nmi = ls_nmi + (c - nmi_c0) + 7 + 22 end
  upd('nmi_exit_sl', sl); upd('nmi_exit_dot', dot)
  innmi = false
  local vb = n2007 - 32; if vb < 0 then vb = 0 end
  upd('vram_bytes', vb)
  if last_odd == 1 then upd('vram_odd', vb) else upd('vram_even', vb) end
end, EX, A.nx)
emu.addMemoryCallback(function() local c = now(); t.fwx = c end, EX, A.fwx)
emu.addMemoryCallback(function() local c = now(); if t.fwx then upd('win_a', c - t.fwx) end; t.rp = c end, EX, A.rp)
emu.addMemoryCallback(function() local c = now(); if t.rp then upd('replay', c - t.rp) end; t.sf = c end, EX, A.sf)
emu.addMemoryCallback(function()
  local c, sl, dot = now()
  if t.sf then upd('poll', c - t.sf) end
  upd('hit_sl', sl); upd('hit_dot', dot)
  t.hit = c; insplit = true; n2005 = 0; n2006 = 0
end, EX, A.hit)
emu.addMemoryCallback(function() local c = now(); if t.hit then upd('split', c - t.hit) end; t.spd = c; insplit = false end, EX, A.spd)
emu.addMemoryCallback(function() local c = now(); if t.spd then upd('pal', c - t.spd) end; ls_c = c; ls_nmi = 0; ls_odd = rd(V.odd) end, EX, A.ls)
emu.addMemoryCallback(function()
  local c = now()
  if ls_c then
    local d = c - ls_c - ls_nmi; ls_c = nil
    if ls_nmi > 0 then lost = lost + 1 end
    local b = math.floor(d / 200); if b > 127 then b = 127 end
    if ls_odd == 1 then upd('live_odd', d); hist[128 + b] = hist[128 + b] + 1; cnt.live_odd_sum = cnt.live_odd_sum + d; cnt.live_odd_n = cnt.live_odd_n + 1
    else upd('live_even', d); hist[b] = hist[b] + 1; cnt.live_even_sum = cnt.live_even_sum + d; cnt.live_even_n = cnt.live_even_n + 1 end
  end
  t.le = c
  last_odd = ls_odd
  for i = 0, 12 do
    if rd(V.cur + i) ~= rd(V.tgt + i) then run[i] = run[i] + 1; upd('pend_run', run[i]) else run[i] = 0 end
  end
  upd('lr_cost', rd16(V.cost)); upd('lr_bytes', rd(V.bytes)); upd('lr_deferred', rd(V.defer)); upd('lr_miss', rd(V.miss))
  cnt.frames = cnt.frames + 1
  if rd(V.defer) > 0 then cnt.defer_frames = cnt.defer_frames + 1; cnt.defer_rows = cnt.defer_rows + rd(V.defer) end
  cnt.miss = cnt.miss + rd(V.miss)
end, EX, A.le)
emu.addMemoryCallback(function()
  if not innmi then return end
  n2007 = n2007 + 1
  local c, sl, dot = now()
  if n2007 > 32 then upd('last2007_sl', sl); upd('last2007_dot', dot) end
end, WR, 0x2007)
emu.addMemoryCallback(function()
  if not insplit then return end
  n2005 = n2005 + 1
  local c, sl, dot = now()
  if n2005 == 2 then upd('hz_x_dot', dot); upd('hz_sl', sl) elseif n2005 == 4 then upd('rd_x_dot', dot); upd('rd_sl', sl) end
end, WR, 0x2005)
emu.addMemoryCallback(function()
  if not insplit then return end
  n2006 = n2006 + 1
  local c, sl, dot = now()
  if n2006 == 2 then upd('hz_v_dot', dot) elseif n2006 == 4 then upd('rd_v_dot', dot) end
end, WR, 0x2006)
emu.addMemoryCallback(function()
  if not insplit then return end
  local c, sl, dot = now(); upd('rd_ctrl_dot', dot)
end, WR, 0x2000)
emu.addMemoryCallback(function() if t then t.dma = (t.dma or 0) + 1 end end, WR, 0x4014)
local function w16(a, v) if v > 65535 then v = 65535 end; if v < 0 then v = 0 end; emu.write(a, v & 255, emu.memType.nesChrRam); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesChrRam) end
emu.addEventCallback(function()
  local base = 0x1C00
  for i, n in ipairs(names) do w16(base, st[n][1]); w16(base + 2, st[n][2]); base = base + 4 end
  base = 0x1D00
  for i = 0, 255 do w16(base + 2 * i, hist[i]) end
  local o = 0x1F00
  for i, k in ipairs({'frames','defer_frames','defer_rows','miss','live_even_n','live_odd_n'}) do w16(o, cnt[k]); o = o + 2 end
  w16(o, cnt.live_even_sum % 65536); w16(o + 2, math.floor(cnt.live_even_sum / 65536))
  w16(o + 4, cnt.live_odd_sum % 65536); w16(o + 6, math.floor(cnt.live_odd_sum / 65536))
  w16(o + 8, lost)
end, emu.eventType.endFrame)
emu.log("probe B armed nmi=" .. string.format("%04X", A_NMI))
`;
}

export async function armProbe(S) {
    const log = await callTool('mesen_run_lua_script', { code: frameProbeLua(S), waitMs: 500, persistent: true });
    if (!/probe B armed/.test(log)) throw new Error(`Lua probe did not arm: ${String(log).slice(0, 400)}`);
}

export async function readProbe() {
    const raw = await readBytes(0x1C00, 1024, 'NesChrRam');
    const u16 = o => raw[o] | (raw[o + 1] << 8);
    const res = {};
    NAMES.forEach((n, i) => { res[n] = { min: u16(i * 4), max: u16(i * 4 + 2) }; });
    const hist = [];
    for (let i = 0; i < 256; i++) hist.push(u16(0x100 + 2 * i));
    const o = 0x300;
    const keys = ['frames', 'defer_frames', 'defer_rows', 'miss', 'live_even_n', 'live_odd_n'];
    keys.forEach((k, i) => { res[k] = u16(o + 2 * i); });
    const se = u16(o + 12) + 65536 * u16(o + 14), so = u16(o + 16) + 65536 * u16(o + 18);
    res.live_even_mean = res.live_even_n ? Math.round(se / res.live_even_n) : 0;
    res.live_odd_mean = res.live_odd_n ? Math.round(so / res.live_odd_n) : 0;
    res.live_crossed_nmi = u16(o + 20);
    const pct = (h, p) => { const n = h.reduce((a, b) => a + b, 0); let c = 0; for (let i = 0; i < h.length; i++) { c += h[i]; if (c >= p * n) return i * 200 + 199; } return -1; };
    res.live_even_p95_le = pct(hist.slice(0, 128), 0.95);
    res.live_odd_p95_le = pct(hist.slice(128), 0.95);
    res.hist_even = hist.slice(0, 128);
    res.hist_odd = hist.slice(128);
    return res;
}
