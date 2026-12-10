/*
 * nes_oam_measure.mjs - Stage 5 step 3 prep (docs/STAGE5_OAM_DESIGN.md): where can the OAM build run?
 * Measures on the CURRENT ROM (no OAM builder yet), under a scripted drive like the smoke test's main drive:
 *   - per logic parity: net logic cycles, end scanline, idle cycles from the logic end to the sprite-0 hit (NMI time
 *     excluded) and "window A free" = hit - max(logic end, NMI end) (what a build placed after the odd logic gets);
 *   - window B = _rdk_done -> NMI entry (what a build placed before the even logic gets, always);
 *   - odd frames: _rd_road_step and dashboard-frame parts (for the design-worst argument), objects (non-zero $62-$68);
 *   - even frames that took the D33 full geometry pass;
 *   - every CPU write to the shadow OAM $0200-$02FF: slot, scanline, whether an NMI fell inside one frame's writes;
 *   - palette deadline: cycles _rdk_done -> each logic write to the palette shadow / _rd_mask_top before the NMI, and
 *     the writes that land after it (shown one frame late).
 *   - spare_* = cycles rd_kernel entry (end of the window A work) -> sprite-0 hit; aw_end_* = scanline of that entry;
 * OAM_APPROACH=1 adds a city approach (START = drift end, rise, skyline upload, arrival).
 * Own Mesen on :9100 (stopped at the end), mailbox RAM $0700-$07FF.  Does NOT write tests/data or shots.
 *
 *   node tests/nes_oam_measure.mjs [out.json]
 */
import fs from 'node:fs';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROM, NOI, startMesen, stopMesen, loadRom, hardResetPaused } from './nes_probe.mjs';

const OUT = process.argv[2] || null;
const MB = 0x0700;
const PAD = { A: 0x80, B: 0x40, SEL: 0x20, START: 0x10, UP: 0x08, DOWN: 0x04, LEFT: 0x02, RIGHT: 0x01 };
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const u16 = (b, o) => b[o] | (b[o + 1] << 8);

// min/max pairs (u16 each), then counters, then histograms
const PAIRS = ['logic_even', 'logic_odd', 'idle_even', 'idle_odd', 'freeA_even', 'freeA_odd', 'win_b', 'nmi',
    'rs_odd', 'ds_dash', 'odd_minus_rs', 'odd_minus_rs_ds', 'rs_even', 'dash_oam_sl', 'hit_sl', 'kpre', 'palw_even', 'palw_odd', 'nmi_even', 'nmi_odd', 'nmi_sky', 'nmi_end_sl', 'str_even', 'str_odd',
    'spare_even', 'spare_odd', 'aw_end_even', 'aw_end_odd'];
const CNTS = ['frames', 'even_n', 'odd_n', 'even_fullpass', 'oam_w0', 'oam_w13', 'oam_w4', 'oam_torn', 'oam_wA', 'oam_wB',
    'odd_endA', 'even_endA', 'odd_endA_max', 'even_endA_max', 'odd_endB_max', 'even_endB_max', 'kernel_n', 'dispoff', 'dispoff_at', 'anom', 'anom_at', 'anom_kind', 'anom_v', 'anom_sl', 'anom_dn', 'pal_late_even', 'pal_late_odd', 'pal_other', 'overrun_even', 'overrun_odd'];
const NB = 16, BW = 512;     // idle histograms: 16 buckets of 512 cycles
const P0 = 0, C0 = PAIRS.length * 4, H0 = C0 + CNTS.length * 2, X0 = H0 + 2 * NB * 2;   // X0: odd max per $C2 (8 u16)

function lua() {
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local A_NMI = rd(0xFFFA) + 256 * rd(0xFFFB)
local A = {nmix=${S('nmi_exit')}, fb=${S('rd_frame_begin')}, fe=${S('rd_frame_end')}, ke=${S('rd_kernel')},
  hit=${S('rdk_hit')}, done=${S('rdk_done')}, se=${S('rd_steer_end')}, pe=${S('rd_pal_end')}, db=${S('ds_dash_begin')},
  de=${S('ds_dash_end')}, gb=${S('rd_geo_begin')}, ag=${S('atari_geometry')}}
local G2F, G62 = ${S('g_2F')}, ${S('g_62')}
local pairs_ = {${PAIRS.map(n => `'${n}'`).join(',')}}
local cnts = {${CNTS.map(n => `'${n}'`).join(',')}}
local st, cn = {}, {}
for i, n in ipairs(pairs_) do st[n] = {65535, 0} end
for i, n in ipairs(cnts) do cn[n] = 0 end
local he, ho, oc = {}, {}, {}
for i = 0, ${NB - 1} do he[i] = 0; ho[i] = 0 end
for i = 0, 7 do oc[i] = 0 end
local taint = 0
local function upd(n, v) if cn.kernel_n < 4 or taint > 0 then return end; if v < 0 then v = 0 end; local s = st[n]; if v < s[1] then s[1] = v end; if v > s[2] then s[2] = v end end
local function inc(n) cn[n] = cn[n] + 1 end
local function mx(n, v) if v > cn[n] then cn[n] = v end end
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.cycle"] end
local EX, WR = emu.callbackType.exec, emu.callbackType.write
local function on(a, f) emu.addMemoryCallback(f, EX, a) end
local nmicyc, innmi = 0, false
local t = {}
local DOFF = ${S('_oam_valid_display_on')}
local SKYJ, QH = ${S('sky_jobs')}, ${S('ds_qh')}
on(A_NMI, function() local c = now(); innmi = true
  if (rd(DOFF) & 0x40) ~= 0 then inc('dispoff'); if cn.dispoff_at == 0 then cn.dispoff_at = cn.kernel_n end; taint = 4 end
  if t.done and (c - t.done) < 10000 then upd('win_b', c - t.done) end; t.done = nil
  t.nmi = c; t.nmis = (t.nmis or 0) + 1; t.npar = (rd(G2F) & 0x80) ~= 0; t.nsky = rd(SKYJ); t.qh0 = rd(QH) end)
on(A.nmix, function() local c = now(); innmi = false
  if t.nmi then local d = c - t.nmi; upd('nmi', d); nmicyc = nmicyc + d + 29; t.nmiend = c + 22
    local _, sl = now(); upd('nmi_end_sl', sl)
    local n = (rd(QH) - (t.qh0 or 0)) // 10; if n < 0 then n = 0 end
    if (t.nsky or 0) > 0 then upd('nmi_sky', d) elseif t.npar then upd('nmi_odd', d); upd('str_odd', n) else upd('nmi_even', d); upd('str_even', n) end end end)
on(A.fb, function() t.fb = now(); t.fbn = nmicyc; t.fbnm = t.nmis or 0; t.dn = t.done; t.even = false; t.rs = nil; t.ds = nil end)
on(A.se, function() t.se = now(); t.sen = nmicyc end)
on(A.pe, function() local c = now(); if t.se then t.rs = (c - t.se) - (nmicyc - t.sen) end end)
on(A.db, function() t.db = now(); t.dbn = nmicyc end)
on(A.de, function() local c = now(); if t.db then t.ds = (c - t.db) - (nmicyc - t.dbn) end end)
on(A.gb, function() t.even = true end)
on(A.ag, function() if t.even then inc('even_fullpass') end end)
on(A.fe, function() local c, sl = now()
  if not t.fb then return end
  local d = (c - t.fb) - (nmicyc - t.fbn)
  if d < 3000 and cn.kernel_n >= 4 then inc('anom'); if cn.anom == 1 then cn.anom_at = cn.kernel_n; cn.anom_kind = 1; cn.anom_v = d + 32768; cn.anom_sl = sl; cn.anom_dn = (t.nmis or 0) - (t.fbnm or 0) end; t.fb = nil; t.last = nil; return end
  local odd = (rd(G2F) & 0x80) ~= 0
  local rs = t.rs or 0
  if taint > 0 then t.last = nil; t.fb = nil; return end
  if odd then
    upd('logic_odd', d); inc('odd_n'); upd('rs_odd', rs)
    if t.ds then upd('ds_dash', t.ds) end
    upd('odd_minus_rs', d - rs); upd('odd_minus_rs_ds', d - rs - (t.ds or 0))
    local k = 0; for j = 0, 6 do if rd(G62 + j) ~= 0 then k = k + 1 end end; if d > oc[k] then oc[k] = d end
    if sl < 178 then inc('odd_endA'); mx('odd_endA_max', sl) else mx('odd_endB_max', sl) end
  else
    upd('logic_even', d); inc('even_n'); upd('rs_even', rs)
    if sl < 178 then inc('even_endA'); mx('even_endA_max', sl) else mx('even_endB_max', sl) end
  end
  t.last = {c = c, n = nmicyc, odd = odd}
  t.fb = nil end)
on(A.ke, function() local c, sl = now(); t.ke = c; t.kpar = nil
  -- window A ends here (main calls rd_kernel right after oam_after_wait): scanline (0 = still in vblank / pre-render)
  if t.last then t.kpar = t.last.odd; if sl < 0 or sl >= 178 then sl = 0 end; upd(t.kpar and 'aw_end_odd' or 'aw_end_even', sl) end end)
on(A.hit, function() local c, sl = now()
  if taint > 0 then taint = taint - 1 end
  upd('hit_sl', sl); inc('kernel_n')
  if t.ke then upd('kpre', c - t.ke) end
  if t.ke and t.kpar ~= nil then upd(t.kpar and 'spare_odd' or 'spare_even', c - t.ke); t.kpar = nil end
  local L = t.last
  if L and (c - L.c) < 20000 then
    local idle = (c - L.c) - (nmicyc - L.n)
    if idle < 1000 and cn.kernel_n >= 4 then inc('anom'); if cn.anom == 1 then cn.anom_at = cn.kernel_n; cn.anom_kind = 2; cn.anom_v = idle + 32768; cn.anom_sl = sl; cn.anom_dn = c - L.c end; t.last = nil; return end
    local s0 = L.c; if t.nmiend and t.nmiend > s0 then s0 = t.nmiend end
    local fa = c - s0
    local b = idle // ${BW}; if b > ${NB - 1} then b = ${NB - 1} end; if b < 0 then b = 0 end
    if L.odd then upd('idle_odd', idle); upd('freeA_odd', fa); ho[b] = ho[b] + 1
    else upd('idle_even', idle); upd('freeA_even', fa); he[b] = he[b] + 1 end
  end
  t.last = nil end)
on(A.done, function() t.done = now(); inc('frames') end)
-- shadow OAM writes by the CPU (DMA reads are not writes)
local ow = {}
emu.addMemoryCallback(function(addr, val)
  local c, sl = now()
  local slot = (addr - 0x200) >> 2
  if slot == 0 then inc('oam_w0') elseif slot <= 3 then inc('oam_w13') else inc('oam_w4') end
  if slot >= 1 and slot <= 3 then
    upd('dash_oam_sl', sl)
    if sl < 178 then inc('oam_wA') else inc('oam_wB') end
    -- torn: an NMI (DMA) between the first and the last write of one _ds_every pass
    if ow.first == nil or (c - ow.first) > 4000 then ow.first = c; ow.nm = t.nmis or 0
    elseif (t.nmis or 0) ~= ow.nm then inc('oam_torn'); ow.nm = t.nmis or 0 end
  end
end, WR, 0x0200, 0x02FF)
-- palette deadline: the NMI uploads the palette shadow and _rd_mask_top; a write after the NMI that followed the
-- logic's start shows one frame late.  palw_* = wall cycles _rdk_done -> write (writes before the NMI only)
local PS, MT = ${S('_crt0_paletteShadow')}, ${S('rd_mask_top')}
local function palw(addr, val)
  local c = now()
  if not t.fb then inc('pal_other'); return end
  local odd = (rd(G2F) & 0x80) ~= 0
  if (t.nmis or 0) ~= t.fbnm then if odd then inc('pal_late_odd') else inc('pal_late_even') end; return end
  if t.dn then if odd then upd('palw_odd', c - t.dn) else upd('palw_even', c - t.dn) end end
end
emu.addMemoryCallback(palw, WR, PS, PS + 24)
emu.addMemoryCallback(palw, WR, MT, MT)
-- logic still running at the NMI (road_live.s _rd_wait; the ROM's counter is 8 bit and wraps), by parity
emu.addMemoryCallback(function() if (rd(G2F) & 0x80) ~= 0 then inc('overrun_odd') else inc('overrun_even') end end, WR, ${S('rd_overruns')}, ${S('rd_overruns')})
local function w16(a, v) if v > 65535 then v = 65535 end; if v < 0 then v = 0 end
  emu.write(a, v & 255, emu.memType.nesMemory); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesMemory) end
emu.addEventCallback(function()
  local b = ${MB}
  for i, n in ipairs(pairs_) do w16(b, st[n][1]); w16(b + 2, st[n][2]); b = b + 4 end
  for i, n in ipairs(cnts) do w16(b, cn[n]); b = b + 2 end
  for i = 0, ${NB - 1} do w16(b, he[i]); b = b + 2 end
  for i = 0, ${NB - 1} do w16(b, ho[i]); b = b + 2 end
  for i = 0, 7 do w16(b, oc[i]); b = b + 2 end
end, emu.eventType.endFrame)
emu.log("oam probe armed")
`;
}

async function step(n) {
    while (n > 0) { const c = Math.min(n, 60); await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' }); n -= c; }
}
const GEAR_CAP = [0x0F, 0x1F, 0x3F];
async function rs() {
    const g = {};
    for (const n of ['g_1F', 'g_12', 'g_5F', 'g_3F', 'g_26']) g[n] = (await readBytes(S(n), 1))[0];
    return g;
}
function drivePad(pad, g) {     // = tests/nes_smoke.mjs drivePad
    if (!(pad & PAD.A) || (pad & PAD.SEL)) return { pad, n: null };
    if (g.g_1F < 3 && g.g_12 === 0 && g.g_5F >= GEAR_CAP[g.g_1F]) return { pad: PAD.UP, n: 1 };
    let p = pad;
    if (!(pad & (PAD.LEFT | PAD.RIGHT | PAD.UP | PAD.B))) {
        const d = ((g.g_3F - g.g_26 + 128) & 0xFF) - 128;
        if (d > 3) p |= PAD.LEFT; else if (d < -3) p |= PAD.RIGHT;
    }
    return { pad: p, n: g.g_1F < 3 && g.g_5F >= GEAR_CAP[g.g_1F] - 2 ? 1 : p !== pad ? 2 : null };
}

async function main() {
    if (!fs.existsSync(ROM)) throw new Error('Build first');
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();                 // deterministic start (two ROMs must see the same drive)
        await step(90);
        await writeBytes(S('rd_test_ctl'), [1]);
        await writeBytes(S('rd_test_pad'), [0]);
        const log = await callTool('mesen_run_lua_script', { code: lua(), waitMs: 500, persistent: true });
        if (!/oam probe armed/.test(log)) throw new Error(`Lua: ${String(log).slice(0, 400)}`);
        // the smoke main drive (throttle, both ways, brake, night, low fuel, radar/police x2) + a long throttle run
        const script = [[30, 0], [420, PAD.A], [150, PAD.A | PAD.LEFT], [300, PAD.A | PAD.RIGHT], [450, PAD.A],
            [150, PAD.B], [200, PAD.A | PAD.LEFT]];
        // night: hour $79 $0F -> $08 by poke (the SELECT+direction helpers are removed, S6-2b)
        script.push([0, 'night'], [28, 0]);
        script.push([600, PAD.A], [200, PAD.A | PAD.RIGHT]);
        script.push([0, 'radar'], [4, 0], [600, PAD.A]);
        script.push([0, 'radar'], [4, 0], [900, PAD.A], [300, PAD.A | PAD.LEFT], [300, PAD.A | PAD.RIGHT], [900, PAD.A]);
        // dense traffic as capture D of docs/STAGE5_TRAFFIC_LIVE.md, by poke: city_to LA ($3D = $0C, class 4), hour
        // $79 = $0A (+2), 120 miles to go ($34 bit7: +1) -> density cap 7; also starts the city approach (NMI set upload)
        script.push([0, 'dense'], [3000, PAD.A], [400, PAD.A | PAD.LEFT], [400, PAD.A | PAD.RIGHT], [2000, PAD.A]);
        // city approach: START = jump to the drift end (road_live.s test helper, _rd_skip_state), then drive the rise,
        // the skyline switch (NMI set upload) and the approach
        if (process.env.OAM_APPROACH === '1') script.push([2, PAD.START], [2, 0], [2500, PAD.A]);
        let frames = 0, g = await rs();
        for (const [n, pad] of script) {
            if (pad === 'night') { await writeBytes(S('g_79'), [0x08]); continue; }
            if (pad === 'radar') { await writeBytes(S('g_17'), [(await readBytes(S('g_17'), 1))[0] ^ 0x80]); continue; }
            if (pad === 'dense') {
                await writeBytes(S('g_3D'), [0x0C]); await writeBytes(S('g_79'), [0x0A]);
                await writeBytes(S('g_3A'), [0x12]); await writeBytes(S('g_39'), [0x00]); await writeBytes(S('g_23'), [0x29]);
                continue;
            }
            let left = n, cur = -1;
            while (left > 0) {
                const d = drivePad(pad, g);
                if (d.pad !== cur) { await writeBytes(S('rd_test_pad'), [d.pad]); cur = d.pad; }
                const c = Math.min(left, 10, d.n ?? 10);
                await step(c); left -= c; frames += c;
                g = await rs();
            }
        }
        await writeBytes(S('rd_test_pad'), [0]);
        await step(2);
        const raw = await readBytes(MB, 256);
        const res = { frames_stepped: frames };
        PAIRS.forEach((n, i) => { res[n] = { min: u16(raw, P0 + i * 4), max: u16(raw, P0 + i * 4 + 2) }; });
        CNTS.forEach((n, i) => { res[n] = u16(raw, C0 + i * 2); });
        res.overrun_even >>= 1; res.overrun_odd >>= 1;       // the counter is an INC: two bus writes per overrun
        res.hist_idle_even = [...Array(NB).keys()].map(i => u16(raw, H0 + i * 2));
        res.hist_idle_odd = [...Array(NB).keys()].map(i => u16(raw, H0 + NB * 2 + i * 2));
        res.odd_max_by_objects = [...Array(8).keys()].map(i => u16(raw, X0 + i * 2));
        res.overruns = (await readBytes(S('rd_overruns'), 1))[0];
        res.end_state = { sky_cur: (await readBytes(S('sky_cur'), 1))[0], g_33: (await readBytes(S('g_33'), 1))[0],
            g_34: (await readBytes(S('g_34'), 1))[0], g_3A: (await readBytes(S('g_3A'), 1))[0], g_5D: (await readBytes(S('g_5D'), 1))[0] };
        const txt = JSON.stringify(res, null, 1);
        console.log(txt);
        if (OUT) fs.writeFileSync(OUT, txt + '\n');
    } finally {
        stopMesen();
    }
}
main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
