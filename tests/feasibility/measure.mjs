/*
 * measure.mjs - Stage 0: timing of the per-scanline scroll kernel in MesenCE-MCP.
 *
 * Start Mesen first (flags in AGENTS.md, port 9100), build with
 * tests/feasibility/build.ps1, then:
 *     node tests/feasibility/measure.mjs <mode> [frames]
 * mode: 0 = X kernel, 1 = X+Y kernel, 2/3 = same + 8 set_vram_byte per frame.
 * Restart Mesen between runs (persistent Lua survives reloads).
 *
 * A Lua probe stamps cpu cycle / scanline / dot at: NMI entry, mark_a (main loop
 * back from vsync), sprite-0 hit detected, mark_b (kernel done), and every
 * $2005/$2006 write inside the band.  Over N frames it keeps min/max of:
 *   nmi_to_a  : NMI entry -> mark_a (GBDK NMI + vsync return)
 *   win_a     : mark_a -> hit detected (free CPU before the band, polling included)
 *   band      : hit -> mark_b (kernel)
 *   win_b     : mark_b -> next NMI entry (free CPU after the band)
 *   frame     : NMI -> NMI
 * plus the dot range of the row-select writes and the number of writes per frame.
 */
import path from 'node:path';
import fs from 'node:fs';
import { init, callTool, readBytes, writeBytes, sleep, symbolsFromNoi, requireSymbol, stepFrames } from '../mcp_client.mjs';

const ROM = path.resolve('build/feasibility/kernel_test.nes');
const SYM = symbolsFromNoi(path.resolve('build/feasibility/kernel_test.noi'));
const S = n => requireSymbol(SYM, n);
const MODE = Number(process.argv[2] ?? 1);
const FRAMES = Number(process.argv[3] ?? 300);
const xy = (MODE & 1) === 1;
const hitSym = xy ? 'kxy_hit' : 'kx_hit';
const doneSym = xy ? 'kxy_done' : 'kx_done';

const lua = `
local A_NMI = emu.read(0xFFFA, emu.memType.nesMemory) + 256 * emu.read(0xFFFB, emu.memType.nesMemory)
local A_MARKA, A_MARKB, A_HIT = ${S('mark_a')}, ${S('mark_b')}, ${S(hitSym)}
local K_LO, K_HI = ${S('kernel_x')}, ${S(doneSym)}
local XY = ${xy ? 'true' : 'false'}
local st = {}
local names = {'nmi_to_a','win_a','band','win_b','frame','hit_sl','hit_dot','w_dot','w_sl_first','w_sl_last','w_count','x_dot','nmi_sl'}
for i, n in ipairs(names) do st[n] = {65535, 0} end
local function upd(n, v) local s = st[n]; if v < s[1] then s[1] = v end; if v > s[2] then s[2] = v end end
local t = {}
local inband = false
local wc, wfirst, wlast = 0, -1, -1
local frames = 0
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.cycle"] end
emu.addMemoryCallback(function()
  local c, sl = now()
  if t.markb then upd('win_b', c - t.markb) end
  if t.nmi then upd('frame', c - t.nmi) end
  upd('nmi_sl', sl)
  t.nmi = c; t.markb = nil
end, emu.callbackType.exec, A_NMI)
emu.addMemoryCallback(function()
  local c = now()
  if t.nmi then upd('nmi_to_a', c - t.nmi) end
  t.marka = c
end, emu.callbackType.exec, A_MARKA)
emu.addMemoryCallback(function()
  local c, sl, dot = now()
  if t.marka then upd('win_a', c - t.marka) end
  upd('hit_sl', sl); upd('hit_dot', dot)
  t.hit = c; inband = true; wc = 0; wfirst = -1; wlast = -1
end, emu.callbackType.exec, A_HIT)
emu.addMemoryCallback(function()
  local c = now()
  if t.hit then upd('band', c - t.hit) end
  t.markb = c; inband = false
  upd('w_count', wc)
  if wfirst >= 0 then upd('w_sl_first', wfirst); upd('w_sl_last', wlast) end
  frames = frames + 1
end, emu.callbackType.exec, A_MARKB)
-- writes: XY -> the second $2006 write of each line (v <- t); X -> each $2005 write
local tog = 0
emu.addMemoryCallback(function(addr, value)
  if not inband then return end
  local c, sl, dot = now()
  if XY then
    if addr == 0x2006 then
      tog = 1 - tog
      if tog == 0 then wc = wc + 1; upd('w_dot', dot); if wfirst < 0 then wfirst = sl end; wlast = sl end
    end
  else
    if addr == 0x2005 then wc = wc + 1; upd('x_dot', dot); if wfirst < 0 then wfirst = sl end; wlast = sl end
  end
end, emu.callbackType.write, 0x2005, 0x2006)
emu.addEventCallback(function()
  local base = 0x1F00
  for i, n in ipairs(names) do
    local s = st[n]
    for j = 1, 2 do
      local v = s[j]; if v > 65535 then v = 65535 end
      emu.write(base, v & 255, emu.memType.nesChrRam); emu.write(base + 1, v >> 8, emu.memType.nesChrRam)
      base = base + 2
    end
  end
  emu.write(0x1FF0, frames & 255, emu.memType.nesChrRam)
  emu.write(0x1FF1, (frames >> 8) & 255, emu.memType.nesChrRam)
end, emu.eventType.endFrame)
emu.log("armed nmi=" .. string.format("%04X", A_NMI))
`;

await init();
await callTool('mesen_load_rom', { filepath: ROM });
await sleep(1500);
await callTool('mesen_playback', { action: 'pause' });
await writeBytes(S('k_mode'), [MODE]);
await stepFrames(10);                       // settle in the new mode
const log = await callTool('mesen_run_lua_script', { code: lua, waitMs: 500, persistent: true });
console.log('lua:', JSON.stringify(log).slice(0, 200));
await stepFrames(2);                        // discard the partial first frame...
await stepFrames(FRAMES);
const raw = await readBytes(0x1F00, 256, 'NesChrRam');
const names = ['nmi_to_a', 'win_a', 'band', 'win_b', 'frame', 'hit_sl', 'hit_dot', 'w_dot', 'w_sl_first', 'w_sl_last', 'w_count', 'x_dot', 'nmi_sl'];
const res = { mode: MODE, frames_profiled: raw[0xF0] | (raw[0xF1] << 8) };
names.forEach((n, i) => {
    const o = i * 4;
    res[n] = { min: raw[o] | (raw[o + 1] << 8), max: raw[o + 2] | (raw[o + 3] << 8) };
});
const shot = path.resolve(`shots/stage0/nes_kernel_mode${MODE}.png`);
fs.mkdirSync(path.dirname(shot), { recursive: true });
await callTool('mesen_take_screenshot', { outputFile: shot });
console.log(JSON.stringify(res, null, 1));
fs.mkdirSync(path.resolve('tests/data'), { recursive: true });
fs.writeFileSync(path.resolve(`tests/data/nes_kernel_mode${MODE}.json`), JSON.stringify(res, null, 1));
console.log('screenshot', shot);
