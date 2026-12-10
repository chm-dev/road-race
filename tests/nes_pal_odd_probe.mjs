/*
 * nes_pal_odd_probe.mjs - diagnose pal_late_odd and the line-63 palette frame (smoke pal63_bad).
 * Same scripted drive as tests/nes_oam_measure.mjs (throttle, steer, brake, night, radar/police, dense traffic).
 *
 * Parity: g_2F bit 7 flips inside every logic frame, so a frame's parity is read AT THE WRITE (as nes_oam_measure
 * does); "odd" in the counters = bit set at the write. The per-frame count uses the first changed write's bit.
 *
 * Lua hooks (persistent; results in the test mailbox $0700-$07FF, read back with readBytes):
 *   - a mirror of the 25 palette shadow bytes and _rd_mask_top, seeded at arm time and updated on every CPU write
 *     (so "changed" means the value differs from the previous shadow value, not just a write);
 *   - a write is "late" when an NMI ran since _rd_frame_begin (the NMI upload already sent the shadow for this frame);
 *     a late CHANGED write shows one frame later. Writes outside the logic (no _rd_frame_begin) are counted as "other";
 *   - writers are bucketed by fixed-bank code label (nearest .noi label <= the PC; the PC is the instruction after the
 *     store, so a store at the end of a routine reports the next label);
 *   - the smoke band check at _rdk_band (line 63), run on EVERY frame: PPU palette vs shadow (the smoke's pr()/rd()
 *     comparison), correlated with the changed late writes since the last NMI (cur) and in the previous logic frame (prev);
 *   - $2007 writes with the PPU address in $3F00-$3F1F (palette writes), total and by writer.
 *
 *   node tests/nes_pal_odd_probe.mjs [out.json]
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
const hex = v => '$' + v.toString(16).toUpperCase().padStart(4, '0');

// fixed-bank code labels (>= $C000: unambiguous; every shadow writer found so far lives there), ascending
const LABELS = [];
{
    const seen = new Set();
    for (const [n, a] of Object.entries(SYM)) if (a >= 0xC000 && a <= 0xFFFF && !seen.has(a)) { seen.add(a); LABELS.push([a, n]); }
    LABELS.sort((x, y) => x[0] - y[0]);
}
const LNAME = LABELS.map(x => x[1]);

// mailbox layout ($0700-$07FF)
const K = ['frames', 'odd_n', 'even_n', 'par_chg', 'nmis', 'late_w', 'late_chg', 'late_chg_fr_odd', 'late_chg_fr_even',
    'mask_late_chg', 'other_w', 'other_chg', 'band_n', 'band_bad', 'band_bad_cur', 'band_bad_prev', 'band_bad_none',
    'p2007_pal', 'p2007_pal_sl63'];
const RT0 = 0x0728, RT_N = 12, RT_SZ = 12;     // routine rows: sym, late, chg, chgfr, other, pal2007 (u16 each)
const EV0 = RT0 + RT_N * RT_SZ, EV_N = 5;      // first changed late writes: frame u16, sl u8, wbit u8, pc u16, idx u8, val u8
const BV0 = EV0 + EV_N * 8, BV_N = 8;          // first band-bad frames: frame u16, flags u8 (1 odd-bit, 2 cur, 4 prev), n u8

function lua() {
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local function pr(i) return emu.read(i, emu.memType.nesPaletteRam) & 0x3F end
local A_NMI = rd(0xFFFA) + 256 * rd(0xFFFB)
local A = {fb=${S('rd_frame_begin')}, fe=${S('rd_frame_end')}, band=${S('rdk_band')}}
local G2F, PS, MT, ROADZ = ${S('g_2F')}, ${S('_crt0_paletteShadow')}, ${S('rd_mask_top')}, ${S('rd_road_z')}
local SA = {${LABELS.map(x => x[0]).join(',')}}
local NSA = #SA
local K = {${K.map(k => `'${k}'`).join(',')}}
local c = {}
for _, k in ipairs(K) do c[k] = 0 end
local mir = {}
for k = 0, 24 do mir[k] = rd(PS + k) end
mir[64] = rd(MT)
local rt, rtn = {}, {}
local ev, bv = {}, {}
local t = {fb = false, fr = 0, fbnm = 0, curchg = false, lastchg = false, frame_chg = false}
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.frameCount"], s["cpu.pc"] end
local function bitg() return (rd(G2F) & 0x80) ~= 0 end
local function sym(pc)                     -- index (1-based) of the nearest label <= pc, 0 if none
  local lo, hi, best = 1, NSA, 0
  while lo <= hi do local mid = (lo + hi) // 2; if SA[mid] <= pc then best = mid; lo = mid + 1 else hi = mid - 1 end end
  return best
end
local function row(s)
  local r = rt[s]
  if not r then r = {sym = s, late = 0, chg = 0, chgfr = 0, other = 0, pal = 0, lastfr = -1}; rt[s] = r; rtn[#rtn + 1] = r end
  return r
end
local EX, WR = emu.callbackType.exec, emu.callbackType.write
emu.addMemoryCallback(function() c.nmis = c.nmis + 1; t.curchg = false end, EX, A_NMI)
emu.addMemoryCallback(function()
  local _, sl, fc = now()
  t.fb = true; t.fr = fc; t.fbnm = c.nmis; t.frame_chg = false
end, EX, A.fb)
emu.addMemoryCallback(function()
  if not t.fb then return end
  c.frames = c.frames + 1
  if bitg() then c.odd_n = c.odd_n + 1 else c.even_n = c.even_n + 1 end
  t.lastchg = t.frame_chg
  t.fb = false
end, EX, A.fe)
local function sw(addr, val)
  local _, sl, fc, pc = now()
  local idx = addr - PS
  if addr == MT then idx = 64 end
  local old = mir[idx]
  mir[idx] = val
  local chg = old ~= val
  local s = sym(pc)
  if not t.fb then
    c.other_w = c.other_w + 1
    if chg then c.other_chg = c.other_chg + 1; row(s).other = row(s).other + 1 end
    return
  end
  if c.nmis == t.fbnm then return end                 -- before the NMI: the upload will carry it
  local wb = bitg()
  c.late_w = c.late_w + 1
  local r = row(s); r.late = r.late + 1
  if not chg then return end
  c.late_chg = c.late_chg + 1; r.chg = r.chg + 1
  if r.lastfr ~= t.fr then r.lastfr = t.fr; r.chgfr = r.chgfr + 1 end
  if idx == 64 then c.mask_late_chg = c.mask_late_chg + 1 end
  if not t.frame_chg then
    t.frame_chg = true
    if wb then c.late_chg_fr_odd = c.late_chg_fr_odd + 1 else c.late_chg_fr_even = c.late_chg_fr_even + 1 end
  end
  t.curchg = true
  if #ev < ${EV_N} then ev[#ev + 1] = {fr = t.fr, sl = sl, wb = wb and 1 or 0, pc = pc, idx = idx, val = val} end
end
emu.addMemoryCallback(function(addr, val) sw(addr, val) end, WR, PS, PS + 24)
emu.addMemoryCallback(function(addr, val) sw(addr, val) end, WR, MT, MT)
emu.addMemoryCallback(function(addr, val)
  local s = emu.getState()
  local va = s["ppu.videoRamAddr"] or 0
  if va >= 0x3F00 and va <= 0x3F1F then
    c.p2007_pal = c.p2007_pal + 1
    if s["ppu.scanline"] < 63 then c.p2007_pal_sl63 = c.p2007_pal_sl63 + 1 end
    local r = row(sym(s["cpu.pc"])); r.pal = r.pal + 1
  end
end, WR, 0x2007, 0x2007)
local MAP = {[0]=0, [1]=1, [2]=2, [3]=3, [5]=4, [6]=5, [7]=6, [9]=7, [10]=8, [13]=10, [14]=11, [15]=12}
emu.addMemoryCallback(function()                    -- every frame, no logic gate
  c.band_n = c.band_n + 1
  local bad = 0
  for i, k in pairs(MAP) do if pr(i) ~= rd(PS + k) then bad = bad + 1 end end
  if pr(11) ~= rd(ROADZ) then bad = bad + 1 end
  if bad > 0 then
    c.band_bad = c.band_bad + 1
    if t.curchg then c.band_bad_cur = c.band_bad_cur + 1
    elseif t.lastchg then c.band_bad_prev = c.band_bad_prev + 1
    else c.band_bad_none = c.band_bad_none + 1 end
    if #bv < ${BV_N} then bv[#bv + 1] = {fr = t.fr, fl = (bitg() and 1 or 0) + (t.curchg and 2 or 0) + (t.lastchg and 4 or 0), n = bad} end
  end
end, EX, A.band)
local function w16(a, v) if v > 65535 then v = 65535 end; if v < 0 then v = 0 end
  emu.write(a, v & 255, emu.memType.nesMemory); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesMemory) end
local function w8(a, v) emu.write(a, v & 255, emu.memType.nesMemory) end
emu.addEventCallback(function()
  for i, k in ipairs(K) do w16(${MB} + 2 * (i - 1), c[k]) end
  table.sort(rtn, function(x, y) return (x.chg + x.other + x.pal) > (y.chg + y.other + y.pal) end)
  for i = 1, ${RT_N} do local r = rtn[i]; local b = ${RT0} + ${RT_SZ} * (i - 1)
    if r and (r.chg + r.other + r.pal + r.late) > 0 then
      w16(b, r.sym); w16(b + 2, r.late); w16(b + 4, r.chg); w16(b + 6, r.chgfr); w16(b + 8, r.other); w16(b + 10, r.pal)
    else w16(b, 0); w16(b + 2, 0); w16(b + 4, 0); w16(b + 6, 0); w16(b + 8, 0); w16(b + 10, 0) end
  end
  for i = 1, ${EV_N} do local e = ev[i]; local b = ${EV0} + 8 * (i - 1)
    if e then w16(b, e.fr); w8(b + 2, e.sl); w8(b + 3, e.wb); w16(b + 4, e.pc); w8(b + 6, e.idx); w8(b + 7, e.val)
    else w16(b, 0); w8(b + 2, 0); w8(b + 3, 0); w16(b + 4, 0); w8(b + 6, 0); w8(b + 7, 0) end
  end
  for i = 1, ${BV_N} do local e = bv[i]; local b = ${BV0} + 4 * (i - 1)
    if e then w16(b, e.fr); w8(b + 2, e.fl); w8(b + 3, e.n) else w16(b, 0); w8(b + 2, 0); w8(b + 3, 0) end
  end
end, emu.eventType.endFrame)
emu.log("pal probe armed")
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
function drivePad(pad, g) {     // = tests/nes_oam_measure.mjs drivePad = tests/nes_smoke.mjs drivePad
    if (!(pad & PAD.A) || (pad & PAD.SEL)) return { pad, n: null };
    if (g.g_1F < 3 && g.g_12 === 0 && g.g_5F >= GEAR_CAP[g.g_1F]) return { pad: PAD.UP, n: 1 };
    let p = pad;
    if (!(pad & (PAD.LEFT | PAD.RIGHT | PAD.UP | PAD.B))) {
        const d = ((g.g_3F - g.g_26 + 128) & 0xFF) - 128;
        if (d > 3) p |= PAD.LEFT; else if (d < -3) p |= PAD.RIGHT;
    }
    return { pad: p, n: g.g_1F < 3 && g.g_5F >= GEAR_CAP[g.g_1F] - 2 ? 1 : p !== pad ? 2 : null };
}

function nameFor(pc) {                       // nearest fixed-bank label <= pc
    let best = '?';
    for (const [a, n] of LABELS) if (a <= pc) best = `${n}+$${(pc - a).toString(16)}`; else break;
    return best;
}

function decode(raw) {
    const out = { counters: {}, routines: [], first_changed_late_writes: [], band_bad_frames: [] };
    K.forEach((k, i) => { out.counters[k] = u16(raw, 2 * i); });
    for (let i = 0; i < RT_N; i++) {
        const b = RT0 - MB + RT_SZ * i, sym = u16(raw, b);
        if (sym === 0) continue;
        out.routines.push({ label: LNAME[sym - 1], late_writes: u16(raw, b + 2), changed_late_writes: u16(raw, b + 4),
            frames_with_changed_late: u16(raw, b + 6), other_writes_changed: u16(raw, b + 8), palette_2007: u16(raw, b + 10) });
    }
    for (let i = 0; i < EV_N; i++) {                // (plain JS: no template interpolation here)
        const b = EV0 - MB + 8 * i, fr = u16(raw, b);
        if (fr === 0 && raw[b + 3] === 0 && u16(raw, b + 4) === 0) continue;
        const pc = u16(raw, b + 4);
        out.first_changed_late_writes.push({ frame: fr, scanline: raw[b + 2], parity_at_write: raw[b + 3] ? 'odd' : 'even',
            pc: hex(pc), label: nameFor(pc), slot: raw[b + 6] === 64 ? 'mask' : 'shadow+' + raw[b + 6],
            value: hex(raw[b + 7]) });
    }
    for (let i = 0; i < BV_N; i++) {
        const b = BV0 - MB + 4 * i, fr = u16(raw, b);
        if (fr === 0 && raw[b + 2] === 0 && raw[b + 3] === 0) continue;
        const fl = raw[b + 2];
        out.band_bad_frames.push({ frame: fr, odd_at_write: !!(fl & 1), changed_late_before_nmi_63: !!(fl & 2),
            changed_late_in_prev_logic: !!(fl & 4), entries_bad: raw[b + 3] });
    }
    return out;
}

async function main() {
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await step(90);
        await writeBytes(S('rd_test_ctl'), [1]);
        await writeBytes(S('rd_test_pad'), [0]);
        const log = await callTool('mesen_run_lua_script', { code: lua(), waitMs: 500, persistent: true });
        if (!/pal probe armed/.test(log)) throw new Error(`Lua: ${String(log).slice(0, 400)}`);
        const script = [[30, 0], [420, PAD.A], [150, PAD.A | PAD.LEFT], [300, PAD.A | PAD.RIGHT], [450, PAD.A],
            [150, PAD.B], [200, PAD.A | PAD.LEFT]];
        // night: hour $79 $0F -> $08 by poke (the SELECT+direction helpers are removed, S6-2b)
        script.push([0, 'night'], [28, 0]);
        script.push([600, PAD.A], [200, PAD.A | PAD.RIGHT]);
        script.push([0, 'radar'], [4, 0], [600, PAD.A]);
        script.push([0, 'radar'], [4, 0], [900, PAD.A], [300, PAD.A | PAD.LEFT], [300, PAD.A | PAD.RIGHT], [900, PAD.A]);
        script.push([0, 'dense'], [3000, PAD.A], [400, PAD.A | PAD.LEFT], [400, PAD.A | PAD.RIGHT], [2000, PAD.A]);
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
        const res = { frames_stepped: frames, ...decode(raw) };
        const txt = JSON.stringify(res, null, 1);
        console.log(txt);
        if (OUT) fs.writeFileSync(OUT, txt + '\n');
    } finally {
        stopMesen();
    }
}
main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
