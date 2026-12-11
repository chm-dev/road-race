/*
 * nes_sound_margin.mjs - Stage 7 CPU margin (docs/STAGE7_SOUND_DESIGN.md 6.2): kernel idle = rd_kernel entry ->
 * sprite-0 hit, per frame, in dense traffic by poke (the recipe of nes_oam_m2.mjs), then the costlier sound states (snow,
 * off road, skids, brake, last hour; all by pad / poke) and a city approach with leg end at the end.
 * Also counts logic frames whose palette (_rd_pal_end) is only ready after the NMI, frames with idle below 400, and the
 * minimum idle per script section.  MSG=1 (when recording): the message line changes every 40 frames, as step e will
 * make it do in play (the writer is otherwise idle).  MSGINJ=1 (when replaying): the same, injected blind at fixed frame
 * counts, so the drive stays the one recorded without messages.  Idle is also kept by the parity of the logic frame before
 * it (odd = $2F bit 7: the dashboard builds, and with them the message stripes, run there) and for frames with a build.
 * Run on two ROMs to compare:  node tests/nes_sound_margin.mjs ; RR_ROM=roms\road_race_s62b.nes node ...
 * Also: the cost of the sound call (NMI time inside it subtracted), kernel hits against NMIs (a lost frame).
 * For an exact before / after, patch the `lda #2 / jsr _snd_call` of a ROM copy to NOPs (same boot, same drive).
 * PADS=<file>: the first run records the pad sequence there, later runs replay it (identical inputs on every ROM; the
 * autopilot alone reads state mid-frame and drifts between ROMs).
 * Channel 2 check (ROMs with _rd_a6d2): the rule evaluated on live RAM where the Atari computes it ($A6D2) against the
 * AUDF2 / AUDC2 that frame actually plays (computed at the end of the previous frame).
 * Own Mesen on :9100 (stopped at the end), mailbox RAM $0700.
 */
import fs from 'node:fs';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROM, NOI, startMesen, stopMesen, loadRom, hardResetPaused } from './nes_probe.mjs';

const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const PAD = { A: 0x80, B: 0x40, START: 0x10, UP: 0x08, LEFT: 0x02, RIGHT: 0x01 };
const GEAR_CAP = [0x0F, 0x1F, 0x3F];
const NB = 40, BW = 256;                    // idle histogram: 256-cycle buckets
const SECTIONS = ['dense traffic'];
const CALL = SYM._snd_frame_call ?? SYM._snd_call ?? 0;     // step-a ROMs: _snd_call with A = 2
const ANY_A = !!SYM._snd_frame_call;

const ruleLua = SYM._rd_a6d2 === undefined ? '' : `
local G = {f=${S('g_02')}, t=${S('g_38')}, p=${S('g_5C')}, h=${S('g_32')}, v=${S('g_5F')}, d=${S('g_1B')}, a=${S('g_62')}, b=${S('g_63')}, s=${S('g_77')}}
local PK = ${S('snd_pk')}
local want, rn, rexact, raud = nil, 0, 0, 0
local function rr(a) return emu.read(a, emu.memType.nesMemory) end
emu.addMemoryCallback(function()
  local F, c = rr(G.f), rr(G.p)
  if rr(G.t) == 0 and (F & 0x1C) == 0 then want = {0xAF, (0x0F & c) | 0xA0}; return end
  local pitch, vol, dist = 0x30, 0, 0
  if not (rr(G.h) ~= 0 and (rr(G.v) == 0 or rr(G.d) >= 0x80)) then
    dist, vol = 0xC0, 6
    if rr(G.a) == 0 then vol = 3; if rr(G.b) == 0 then vol = 0 end end
    if (rr(G.s) & 0x40) ~= 0 and rr(G.d) < 0x80 and rr(G.v) ~= 0 then pitch, dist, vol = 5, 0, 4 end
  end
  want = {pitch, (vol & c & 0x0F) | dist}
end, emu.callbackType.exec, ${S('rd_a6d2')})
emu.addMemoryCallback(function()
  if want == nil then return end
  local f2, c2 = rr(PK + 2), rr(PK + 3)
  rn = rn + 1
  if f2 ~= want[1] or c2 ~= want[2] then
    rexact = rexact + 1
    if (c2 & 15) ~= (want[2] & 15) or ((c2 & 15) ~= 0 and (c2 ~= want[2] or f2 ~= want[1])) then raud = raud + 1 end
  end
  want = nil
end, emu.callbackType.exec, ${S('rd_frame_end')})
emu.addEventCallback(function()
  local function w(a, v) emu.write(a, v & 255, emu.memType.nesMemory); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesMemory) end
  w(0x07F2, rn); w(0x07F4, rexact); w(0x07F6, raud)
end, emu.eventType.endFrame)
`;
const lua = `
local A = {ke=${S('rd_kernel')}, hit=${S('rdk_hit')}, fe=${S('rd_frame_end')}, call=${CALL}}
local EX = emu.callbackType.exec
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"] end
local ke, imin, nhit, nnmi, h, cmin, cmax, c0, ret, taint = nil, 65535, 0, 0, {}, 65535, 0, nil, nil, 0
for i = 0, ${NB - 1} do h[i] = 0 end
local tn, inside = nil, 0
emu.addMemoryCallback(function() if tn then inside = inside + now() - tn + 29; tn = nil end end, EX, ${S('nmi_exit')})
local nmapf, ndoff = 0, 0
local MAPP, DOFF = ${S('g_map_pend')}, ${S('_oam_valid_display_on')}
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
emu.addMemoryCallback(function() nnmi = nnmi + 1; if c0 then tn = now() end; if (rd(DOFF) & 0x40) ~= 0 then ndoff = ndoff + 1 elseif rd(MAPP) ~= 0 then nmapf = nmapf + 1 end; if (rd(DOFF) & 0x40) ~= 0 or rd(MAPP) ~= 0 then taint = 4 end end, EX, rd(0xFFFA) + 256 * rd(0xFFFB))
emu.addMemoryCallback(function() ke = now() end, EX, A.ke)
local smin, n400 = {}, 0
local par, built, pmin = 0, false, {65535, 65535, 65535, 65535}      -- even, odd, with a message build, odd without one
emu.addMemoryCallback(function() if ke and taint == 0 then
  local d = now() - ke
  local k = par + 1; if d < pmin[k] then pmin[k] = d end
  if built then if d < pmin[3] then pmin[3] = d end elseif par == 1 and d < pmin[4] then pmin[4] = d end
end end, EX, A.hit)
local lastbuilt = false
emu.addMemoryCallback(function() par = (rd(${S('g_2F')}) >= 128) and 1 or 0; built = lastbuilt; lastbuilt = false end, EX, ${S('rd_frame_end')})
${SYM._snd_msg_call === undefined ? '' : `emu.addMemoryCallback(function() lastbuilt = true end, EX, ${SYM._snd_msg_call})`}
for i = 0, 15 do smin[i] = 65535 end
emu.addMemoryCallback(function()
  if ke and taint == 0 then local d = now() - ke; local k = rd(0x07F0) & 15; if d < smin[k] then smin[k] = d end; if d < 400 then n400 = n400 + 1 end end
end, EX, A.hit)
emu.addMemoryCallback(function()
  nhit = nhit + 1
  if taint > 0 then taint = taint - 1; ke = nil; return end
  if ke then local d = now() - ke; if d < imin then imin = d end; local b = d // ${BW}; if b > ${NB - 1} then b = ${NB - 1} end; h[b] = h[b] + 1; ke = nil end
end, EX, A.hit)
-- sound call mode 2: entry (A = 2) -> the rts back at the call site (_rd_frame_end follows)
if A.call ~= 0 then
  emu.addMemoryCallback(function() if ${ANY_A} or emu.getState()["cpu.a"] == 2 then c0 = now(); inside = 0 end end, EX, A.call)
  emu.addMemoryCallback(function()
    if c0 then local d = now() - c0 - inside; if d < cmin then cmin = d end; if d > cmax then cmax = d end; c0 = nil end
  end, EX, A.fe)
end
local plate, nfb = 0, 0
emu.addMemoryCallback(function() nfb = nnmi end, EX, ${S('rd_frame_begin')})
emu.addMemoryCallback(function() if nnmi ~= nfb and rd(MAPP) == 0 then plate = plate + 1 end end, EX, ${S('rd_pal_end')})
local function w16(a, v) if v > 65535 then v = 65535 end; emu.write(a, v & 255, emu.memType.nesMemory); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesMemory) end
emu.addEventCallback(function()
  w16(0x0700, imin); w16(0x0702, nhit); w16(0x0704, nnmi); w16(0x0706, cmin); w16(0x0708, cmax); w16(0x070A, nmapf); w16(0x070C, ndoff); w16(0x070E, plate)
  for i = 0, ${NB - 1} do w16(0x0710 + 2 * i, h[i]) end
  for i = 0, 15 do w16(0x0770 + 2 * i, smin[i]) end
  w16(0x0764, n400)
  for i = 1, 4 do w16(0x07E0 + 2 * i, pmin[i]) end
end, emu.eventType.endFrame)
${ruleLua}
emu.log("margin probe armed")
`;

const step = async n => { while (n > 0) { const c = Math.min(n, 60); await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' }); n -= c; } };
const rb = async n => (await readBytes(S(n), 1))[0];
const rs = async () => ({ g_1F: await rb('g_1F'), g_12: await rb('g_12'), g_5F: await rb('g_5F'), g_3F: await rb('g_3F'), g_26: await rb('g_26') });
function drivePad(pad, g) {
    if (!(pad & PAD.A)) return { pad, n: null };
    if (g.g_1F < 3 && g.g_12 === 0 && g.g_5F >= GEAR_CAP[g.g_1F]) return { pad: PAD.UP, n: 1 };
    let p = pad;
    if (!(pad & (PAD.LEFT | PAD.RIGHT | PAD.UP | PAD.B))) {
        const d = ((g.g_3F - g.g_26 + 128) & 0xFF) - 128;
        if (d > 3) p |= PAD.LEFT; else if (d < -3) p |= PAD.RIGHT;
    }
    return { pad: p, n: g.g_1F < 3 && g.g_5F >= GEAR_CAP[g.g_1F] - 2 ? 1 : p !== pad ? 2 : null };
}

await startMesen();
try {
    await loadRom();
    await hardResetPaused();
    // align on the LOGIC frame counter, not the video frame: the sound build's display-off init is one frame longer, and
    // one frame of offset shifts the random generator against the inputs
    await step(60);
    const nend = async () => { const v = await readBytes(S('rd_nend'), 2); return v[0] | (v[1] << 8); };
    while (await nend() < 50) await step(1);
    await writeBytes(S('rd_test_pad'), [0]);
    await writeBytes(S('rd_test_ctl'), [1]);
    await writeBytes(S('rd_test_pad'), [PAD.A]); await step(3); await writeBytes(S('rd_test_pad'), [0]); await step(40);
    if (await rb('g_map_pend')) throw new Error('the leg did not start');
    await writeBytes(S('g_3D'), [0x0C]); await writeBytes(S('g_79'), [0x0A]);
    await writeBytes(S('g_3A'), [0x12]); await writeBytes(S('g_39'), [0x00]); await writeBytes(S('g_23'), [0x29]);
    const log = await callTool('mesen_run_lua_script', { code: lua, waitMs: 500, persistent: true });
    if (!/armed/.test(log)) throw new Error(`Lua: ${log.slice(0, 300)}`);
    const script = [[300, PAD.A], [200, PAD.A | PAD.LEFT], [300, PAD.A]];
    SECTIONS.length = 1;
    for (let k = 0; k < 6; k++) script.push([400, PAD.A], [100, PAD.A | (k & 1 ? PAD.LEFT : PAD.RIGHT)]);
    const dense = () => [['g_3D', 0x0C], ['g_79', 0x0A], ['g_3A', 0x12], ['g_39', 0x00], ['g_23', 0x29]].map(([n, v]) => [0, { n, v }]);
    const terr = await rb('g_30');
    const sec = name => { SECTIONS.push(name); return [0, { sec: SECTIONS.length - 1 }]; };
    // costlier sound states, in dense traffic
    script.push(sec('brake, off road'), ...dense(), [300, PAD.A], [200, PAD.B], [200, PAD.A], [200, PAD.A | PAD.LEFT], [200, PAD.A], [200, PAD.A | PAD.RIGHT]);
    script.push(sec('last hour'));
    script.push([0, { n: 'g_38', v: 0 }], [0, { n: 'g_37', v: 0x59 }], [300, PAD.A], [0, { n: 'g_38', v: 8 }]);
    script.push(sec('skids'));
    for (let k = 0; k < 6; k++) script.push([0, { n: 'g_69', v: k & 1 ? 0x50 : 0x8F }], [100, PAD.A]);
    script.push(sec('snow (brake, off road, skids)'));
    script.push([0, { n: 'g_30', v: 0x0D }], ...dense(), [600, PAD.A], [150, PAD.B], [200, PAD.A], [200, PAD.A | PAD.LEFT], [150, PAD.A]);
    for (let k = 0; k < 3; k++) script.push([0, { n: 'g_69', v: 0x8F }], [100, PAD.A]);
    const poke = (n, v) => [0, { n, v }];
    script.push(poke('g_30', terr), sec('siren'), ...dense(), poke('g_BDB6', 0xC2));
    for (let k = 0; k < 6; k++) script.push(poke('g_17', 0x80), [100, PAD.A]);
    script.push(poke('g_BDB6', 0xB8));
    for (let k = 0; k < 6; k++) script.push(poke('g_17', 0x80), [100, PAD.A]);
    script.push(poke('g_17', 0), poke('g_15', 0), poke('g_BDB6', 0xC2), sec('hazard, out of fuel, push, pump'), poke('g_32', 1), poke('g_23', 1), [900, PAD.A]);
    for (let k = 0; k < 40; k++) script.push([5, PAD.A], [5, 0]);
    script.push(poke('g_19', 0x80), poke('g_20', 0x40), [250, 0], poke('g_20', 0), poke('g_32', 0), poke('g_1B', 0), poke('g_19', 0), poke('g_23', 0x29), [300, PAD.A]);
    script.push(sec('city approach, leg end'), [0, { n: 'g_30', v: terr }], [100, PAD.A], [200, PAD.B], [2, PAD.START], [2, 0], [1500, PAD.A]);
    const PADS = process.env.PADS || null;
    const replay = PADS && fs.existsSync(PADS) ? JSON.parse(fs.readFileSync(PADS, 'utf8')) : null;
    const rec = [];
    let g = await rs(), done = 0, nextMsg = 0, line = 0;
    await writeBytes(0x07F0, [0]);
    if (replay) {
        let next = 0, ln = 0;
        for (const [pad, c] of replay) {
            if (process.env.MSGINJ === '1' && done >= next) { next = done + 40; ln = (ln + 1) % 14; await writeBytes(S('ds_msg_want'), [ln]); }
            if (pad === '@sec') { await writeBytes(0x07F0, [c]); continue; }
            if (typeof pad === 'string') { await writeBytes(S(pad), [c]); continue; }        // a poke: [symbol, value]
            await writeBytes(S('rd_test_pad'), [pad]); await step(c); done += c;
        }
        g = await rs();
    } else {
        for (const [n, pad] of script) {
            if (typeof pad === 'object') {
                if (pad.sec !== undefined) { await writeBytes(0x07F0, [pad.sec]); rec.push(['@sec', pad.sec]); }
                else { await writeBytes(S(pad.n), [pad.v]); rec.push([pad.n, pad.v]); }
                continue;
            }
            let left = n, cur = -1;
            while (left > 0) {
                const d = drivePad(pad, g);
                if (d.pad !== cur) { await writeBytes(S('rd_test_pad'), [d.pad]); cur = d.pad; }
                const c = Math.min(left, 10, d.n ?? 10);
                if (process.env.MSG === '1' && done >= nextMsg) {
                    nextMsg = done + 40; line = (line + 1) % 14;
                    await writeBytes(S('ds_msg_want'), [line]); rec.push(['ds_msg_want', line]);
                }
                rec.push([cur, c]);
                await step(c); left -= c; done += c;
                g = await rs();
            }
        }
        if (PADS) fs.writeFileSync(PADS, JSON.stringify(rec));
    }
    const raw = await readBytes(0x0700, 0x90);
    const u16 = o => raw[o] | (raw[o + 1] << 8);
    const hist = Array.from({ length: NB }, (_, i) => u16(0x10 + 2 * i));
    const below = lim => hist.slice(0, lim / BW).reduce((a, b) => a + b, 0);
    const logic = u16(2);
    console.log(JSON.stringify({
        rom: ROM.split(/[\\/]/).pop(), frames: done, nmis: u16(4), kernel_hits: u16(2), map_nmis: u16(10), display_off_nmis: u16(12), palette_late: u16(14), idle_min: u16(0),
        frames_idle_below: { 512: below(512), 1024: below(1024), 1536: below(1536), 2048: below(2048), 2560: below(2560), 3072: below(3072) },
        idle_below_400: u16(0x64),
        min_by_parity: await (async () => { const r = await readBytes(0x07E2, 8); const v = i => r[2 * i] | r[2 * i + 1] << 8; return { even: v(0), odd: v(1), with_message_build: v(2), odd_without_build: v(3) }; })(),
        min_by_section: Object.fromEntries(SECTIONS.map((n, i) => [n, u16(0x70 + 2 * i)])),
        channel2: SYM._rd_a6d2 === undefined ? null : await (async () => { const r = await readBytes(0x07F2, 6); return { driving_frames: r[0] | r[1] << 8, registers_differ: r[2] | r[3] << 8, audibly_differ: r[4] | r[5] << 8 }; })(),
        sound_call_cycles: CALL ? { min: u16(6), max: u16(8) } : null,
        end: { nend: await nend(), rng: await rb('g_5A'), g_02: await rb('g_02'), g_3A: await rb('g_3A'), speed: g.g_5F, g_5D: await rb('g_5D'), pend: await rb('g_map_pend') },
    }));
} finally { stopMesen(); }
