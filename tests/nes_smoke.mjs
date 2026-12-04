/*
 * nes_smoke.mjs - Stage 4 smoke test + measurement of roms/road_race.nes (prototype A road, live).
 *
 *   ./build.ps1
 *   node tests/nes_smoke.mjs            # starts its own MesenCE-MCP on :9100 and stops it
 *   $env:MESEN_ATTACH='1'; node tests/nes_smoke.mjs   # use a running Mesen (fresh one: Lua persists)
 *
 * Static: iNES header (mapper 30, CHR-RAM, VERTICAL mirroring, size); boot: display on, CHR-RAM and both
 * nametables = the ROM's bank-0 init data, sprite 0 for the hit on line 62, PPU palette = shadow.
 * Drive: a scripted pad (test hook _rd_test_ctl/_rd_test_pad: throttle, steer both ways, brake, night via
 * SELECT+right) over ~2,550 frames under a Lua probe: one NMI + one OAM DMA per frame, no lost frame, logic done
 * before the hit line (even frames run past the NMI: overrun guard), sprite-0 hit on line 62, 116 X writes per frame all after dot 256, 116 v<-t writes in hblank, constant band;
 * cycle spans of the frame logic (peak) and the free time; the road state really moves (speed, curve
 * steps, view, horizon, marking phase).
 * Model check: at capture points the logic is frozen (test hook bit 1), the state + palette shadow + jk/jh
 * are read and a screenshot taken; `python -I tools/nes_road_gen.py check` reruns the validated road model
 * (geometry/accumulate, DLI kernel colours, ZoneColours band rule) on the NES inputs and emulates the kernel
 * on the frozen state against the screenshot (0 px expected).
 * Output: tests/data/nes_stage4_probe.json, tests/data/nes_stage4_states.json, shots/stage4/*.png.
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, ROM, NOI, startMesen, stopMesen, loadRom } from './nes_probe.mjs';

const SHOT_DIR = path.join(ROOT, 'shots', 'stage4');
const MAILBOX = 0x0700;                 // free RAM (C/asm RAM ends far below, build.ps1)
const PAD = { A: 0x80, B: 0x40, SEL: 0x20, LEFT: 0x02, RIGHT: 0x01 };

let failures = 0;
function check(name, ok, detail = '') {
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + detail : ''}`);
    if (!ok) failures++;
}
const eq = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const u16 = (b, o = 0) => b[o] | (b[o + 1] << 8);

const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);

async function step(n) {
    while (n > 0) {
        const c = Math.min(n, 60);
        await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' });
        n -= c;
    }
}

const NAMES = ['nmi', 'win_a', 'kpoll', 'band', 'win_b', 'logic_even', 'logic_odd', 'free_b', 'frame',
    'geo', 'jk', 'steer', 'colours', 'zone', 'pre_geo', 'logic_end_sl', 'hit_sl', 'hit_dot',
    'x_dot', 'vt_dot', 'c2000_dot', 'x_count', 'vt_count', 'c2000_count', 'dma', 'nmi_sl', 'overrun_logic', 'idle'];

function probeLua() {
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local A_NMI = rd(0xFFFA) + 256 * rd(0xFFFB)
local A = {nmix=${S('nmi_exit')}, wi=${S('rd_wait')}, wx=${S('rd_wait_exit')}, ke=${S('rd_kernel')}, hit=${S('rdk_hit')}, done=${S('rdk_done')},
  fb=${S('rd_frame_begin')}, fe=${S('rd_frame_end')}, sb=${S('rd_steer_begin')}, se=${S('rd_steer_end')},
  pe=${S('rd_pal_end')}, gb=${S('rd_geo_begin')}, ge=${S('rd_geo_end')}, je=${S('rd_jk_end')},
  zb=${S('rd_zone_begin')}, ze=${S('rd_zone_end')}}
local names = {${NAMES.map(n => `'${n}'`).join(',')}}
local st = {}
for i, n in ipairs(names) do st[n] = {65535, 0} end
local function upd(n, v) local s = st[n]; if v < s[1] then s[1] = v end; if v > s[2] then s[2] = v end end
local t = {}
local inband, t5, t6, xc, vc, cc, dma = false, 0, 0, 0, 0, 0, 0
local frames, nmis, even_n, odd_n, sum_even, sum_odd = 0, 0, 0, 0, 0, 0
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.cycle"] end
local EX, WR = emu.callbackType.exec, emu.callbackType.write
local function on(addr, f) emu.addMemoryCallback(f, EX, addr) end
on(A_NMI, function() local c, sl = now()
  t.in_logic = (t.fb ~= nil)
  if t.done then upd('win_b', c - t.done) end
  if t.fe then upd('free_b', c - t.fe) end
  if t.nmi then upd('frame', c - t.nmi); upd('dma', dma) end
  upd('nmi_sl', sl); dma = 0; nmis = nmis + 1
  t.nmi = c; t.done = nil; t.fe = nil end)
on(A.nmix, function() local c = now(); if t.nmi then upd('nmi', c - t.nmi) end
  -- NMI cycles stolen from an overrunning logic frame: vector..exit + 22 (pla/tay/pla/tax/pla/rti) + 7 entry
  if t.in_logic and t.nmi then t.stolen = (t.stolen or 0) + (c - t.nmi) + 29 end
  if t.wi and t.nmi then t.wnmi = (t.wnmi or 0) + (c - t.nmi) + 29 end end)
on(A.wi, function() t.wi = now(); t.wnmi = 0; t.widle = 0 end)
on(A.wx, function() local c = now(); t.wx = c; if t.wi then t.widle = c - t.wi - t.wnmi end; t.wi = nil end)
on(A.ke, function() t.ke = now(); t.wi = nil end)
on(A.hit, function() local c, sl, dot = now()
  if t.ke then upd('kpoll', c - t.ke); upd('idle', (t.widle or 0) + c - t.ke) end
  t.widle = 0
  if t.wx then upd('win_a', c - t.wx) end
  upd('hit_sl', sl); upd('hit_dot', dot)
  t.hit = c; inband = true; t5 = 0; t6 = 0; xc = 0; vc = 0; cc = 0 end)
on(A.done, function() local c = now()
  if t.hit then upd('band', c - t.hit) end
  t.done = c; inband = false
  upd('x_count', xc); upd('vt_count', vc); upd('c2000_count', cc)
  frames = frames + 1 end)
on(A.fb, function() t.fb = now(); t.even = false; t.gb = nil; t.stolen = 0 end)
on(A.sb, function() t.sb = now() end)
on(A.se, function() local c = now(); if t.sb then upd('steer', c - t.sb) end; t.se = c end)
on(A.zb, function() t.zb = now() end)
on(A.ze, function() local c = now(); if t.zb then upd('zone', c - t.zb) end end)
on(A.pe, function() local c = now(); if t.se then upd('colours', c - t.se) end; t.se = nil
  if t.fb then upd('pre_geo', c - t.fb) end end)
on(A.gb, function() t.gb = now(); t.even = true end)
on(A.gb, function() t.gst = t.stolen or 0 end)
on(A.ge, function() local c = now(); if t.gb then upd('geo', c - t.gb - ((t.stolen or 0) - (t.gst or 0))) end; t.ge = c; t.jst = t.stolen or 0 end)
on(A.je, function() local c = now(); if t.ge then upd('jk', c - t.ge - ((t.stolen or 0) - (t.jst or 0))) end end)
on(A.fe, function() local c, sl = now()
  if t.fb then
    local d = c - t.fb - (t.stolen or 0)
    if (t.stolen or 0) > 0 then upd('overrun_logic', d) end
    if t.even then upd('logic_even', d); sum_even = sum_even + d; even_n = even_n + 1
    else upd('logic_odd', d); sum_odd = sum_odd + d; odd_n = odd_n + 1 end
    upd('logic_end_sl', sl)
  end
  if t.done then t.fe = c else t.fe = nil end; t.fb = nil end)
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
emu.addMemoryCallback(function() dma = dma + 1 end, WR, 0x4014)
local function w16(a, v) if v > 65535 then v = 65535 end; if v < 0 then v = 0 end
  emu.write(a, v & 255, emu.memType.nesMemory); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesMemory) end
emu.addEventCallback(function()
  local base = ${MAILBOX}
  for i, n in ipairs(names) do w16(base, st[n][1]); w16(base + 2, st[n][2]); base = base + 4 end
  w16(${MAILBOX + 0xE0}, frames); w16(${MAILBOX + 0xE2}, even_n); w16(${MAILBOX + 0xE4}, odd_n)
  w16(${MAILBOX + 0xE6}, sum_even // 1024); w16(${MAILBOX + 0xE8}, sum_odd // 1024); w16(${MAILBOX + 0xEA}, nmis)
end, emu.eventType.endFrame)
emu.log("probe armed")
`;
}

async function readProbe() {
    const raw = await readBytes(MAILBOX, 256);
    const res = { frames_band: u16(raw, 0xE0), even_frames: u16(raw, 0xE2), odd_frames: u16(raw, 0xE4), nmis: u16(raw, 0xEA) };
    res.logic_even_mean = Math.round(u16(raw, 0xE6) * 1024 / Math.max(1, res.even_frames));
    res.logic_odd_mean = Math.round(u16(raw, 0xE8) * 1024 / Math.max(1, res.odd_frames));
    NAMES.forEach((n, i) => { res[n] = { min: u16(raw, i * 4), max: u16(raw, i * 4 + 2) }; });
    return res;
}

const STATE_NAMES = ['g_5E', 'g_60', 'g_6D', 'g_26', 'g_28', 'g_5F', 'g_2F', 'g_09', 'g_0A', 'g_00', 'g_02', 'g_07',
    'g_0B', 'g_27', 'g_29', 'g_2B', 'g_30', 'g_31', 'g_32', 'g_34', 'g_3F', 'g_42', 'g_5A', 'g_5B', 'g_5C', 'g_5D',
    'g_61', 'g_69', 'g_6A', 'g_76', 'g_77', 'g_79', 'g_FC', 'g_hzlo', 'g_hzhi'];

// gen/road_state.s: the ZP block (9 bytes) then the BSS block, both in STATE_NAMES order
async function readState() {
    const zp = await readBytes(S('rd_state_zp'), 9), bss = await readBytes(S('rd_state_bss'), STATE_NAMES.length - 9);
    const v = [...zp, ...bss], g = {};
    STATE_NAMES.forEach((n, i) => { g[n] = v[i]; });
    return g;
}

// freeze the logic, let two frames show the frozen state, read it + screenshot
async function capture(tag, pad, states) {
    await writeBytes(S('rd_test_ctl'), [3]);
    await step(2);
    const nb = u16(await readBytes(S('rd_nbegin'), 2)), ne = u16(await readBytes(S('rd_nend'), 2));
    const st = {
        frame: tag, pad, consistent: nb === ne, g: await readState(),
        jk: await readBytes(S('rd_jk'), 51), jh: (await readBytes(S('rd_jh'), 1))[0],
        F5: await readBytes(0xF5, 7), pal: await readBytes(S('_crt0_paletteShadow'), 25),
        zone_want: await readBytes(S('rd_zwant'), 3), zone_cur: await readBytes(S('rd_zcur'), 3),
        ppu_pal: await readBytes(0x3F00, 16, 'NesPpuMemory'),
    };
    st.shot = path.join(SHOT_DIR, `s${String(tag).padStart(4, '0')}.png`);
    await callTool('mesen_take_screenshot', { outputFile: st.shot });
    states.push(st);
    await writeBytes(S('rd_test_ctl'), [1]);
    return st;
}

async function main() {
    if (!fs.existsSync(ROM) || !fs.existsSync(NOI)) throw new Error('Build first: ./build.ps1');
    const rom = fs.readFileSync(ROM);
    const mapper = ((rom[6] >> 4) & 0x0f) | (rom[7] & 0xf0);
    check('iNES magic', rom[0] === 0x4e && rom[1] === 0x45 && rom[2] === 0x53 && rom[3] === 0x1a);
    check('mapper 30, CHR-RAM', mapper === 30 && rom[5] === 0, `mapper=${mapper} chr=${rom[5]}`);
    check('vertical mirroring (byte 6 bits 3,0 = %01)', (rom[6] & 0x09) === 0x01, `byte6=0x${rom[6].toString(16)}`);
    check('size matches header (32 KiB PRG)', rom.length === 16 + rom[4] * 16384 && rom[4] === 2, `size=${rom.length} prg=${rom[4]}`);
    const gen = JSON.parse(fs.readFileSync(path.join(ROOT, 'src', 'nes', 'gen', 'road_gen.json'), 'utf8'));

    fs.mkdirSync(SHOT_DIR, { recursive: true });
    await startMesen();
    const states = [];
    let probe = null;
    try {
        await loadRom();
        await step(3);
        // ---- boot state
        const disp = (await readBytes(S('_oam_valid_display_on'), 1))[0];
        check('display on after init', (disp & 0x40) === 0, `flags=0x${disp.toString(16)}`);
        check('OAM DMA page = $02', (await readBytes(S('_shadow_OAM_base'), 1))[0] === 2);
        const nChr = gen.chr0_tiles * 16;
        const chrRom = await readBytes(S('rd_chr0'), nChr);
        const chr = await readBytes(0, nChr, 'NesChrRam');
        check(`CHR $0000: ${gen.chr0_tiles} road/horizon tiles = ROM data`, eq(chr, chrRom));
        const font = await readBytes(S('rd_chr1'), 1024);
        check('CHR $1C00-$1FFF: font + hit tiles = ROM data', eq(await readBytes(0x1C00, 1024, 'NesChrRam'), font));
        for (const [nt, sym] of [[0x2000, 'rd_nt0'], [0x2400, 'rd_nt1']]) {
            const a = await readBytes(S(sym), 1024), b = await readBytes(nt, 1024, 'NesPpuMemory');
            check(`nametable $${nt.toString(16)} = ROM ${sym} (vertical mirroring: two distinct tables)`, eq(a, b));
        }
        const oam = await readBytes(0, 4, 'NesSpriteRam');
        check('sprite 0 at Y=61 tile $FE X=16 (hit on line 62)', eq(oam, [61, 0xfe, 0x20, 16]), oam.join(','));
        const txt = async (nt, col, row, n) => (await readBytes(nt + row * 32 + col, n, 'NesPpuMemory'))
            .map(v => ' 0123456789:-.+ABCDEFGHIJKLMNOPQRSTUVWXYZ/'[v - 0xC0] ?? '?').join('');
        const title = await txt(0x2000, 3, 28, 23);
        check('label text in nametable 0', title === 'ROAD RACE NES - STAGE 4', JSON.stringify(title));

        // ---- drive under the probe
        await writeBytes(S('rd_test_ctl'), [1]);
        await writeBytes(S('rd_test_pad'), [0]);
        const log = await callTool('mesen_run_lua_script', { code: probeLua(), waitMs: 500, persistent: true });
        if (!/probe armed/.test(log)) throw new Error(`Lua: ${String(log).slice(0, 300)}`);
        const ov0 = (await readBytes(S('rd_overruns'), 1))[0];
        const seen = { speed: new Set(), curve: new Set(), view: new Set(), hz: new Set(), phase: new Set(), hour: new Set() };
        const script = [   // [frames, pad, captures every n frames]
            [30, 0, 0], [420, PAD.A, 140], [150, PAD.A | PAD.LEFT, 75], [300, PAD.A | PAD.RIGHT, 100], [450, PAD.A, 150],
            [150, PAD.B, 75], [200, PAD.A | PAD.LEFT, 100],
        ];
        // night: SELECT+RIGHT 7 presses (hour $0F -> $08), then drive on
        for (let k = 0; k < 7; k++) script.push([2, PAD.SEL | PAD.RIGHT, 0], [2, PAD.SEL, 0]);
        script.push([600, PAD.A, 150], [200, PAD.A | PAD.RIGHT, 100]);
        let frame = 0;
        for (const [n, pad, every] of script) {
            await writeBytes(S('rd_test_pad'), [pad]);
            let left = n;
            while (left > 0) {
                const c = Math.min(left, every || 10, 10);
                await step(c);
                left -= c; frame += c;
                const g = await readState();
                seen.speed.add(g.g_5F); seen.curve.add(g.g_5E); seen.view.add(g.g_6D); seen.hz.add(g.g_hzlo * 8 + g.g_07);
                seen.phase.add(g.g_2B >> 4); seen.hour.add(g.g_79);
                if (every && (n - left) % every === 0) {                              // two captures: one of each frame parity
                    await capture(frame, pad, states);
                    await step(1); frame += 1;
                    await capture(frame, pad, states);
                }
            }
        }
        probe = await readProbe();
        probe.overruns = ((await readBytes(S('rd_overruns'), 1))[0] - ov0) & 0xff;
        probe.frames_stepped = frame;
        probe.captures = states.length;
        const p = probe;
        const fmt = o => `${o.min}-${o.max}`;
        check('one NMI per band, every frame', Math.abs(p.nmis - p.frames_band) <= 1, `nmis=${p.nmis} bands=${p.frames_band}`);
        check('OAM DMA exactly once per frame', p.dma.min === 1 && p.dma.max === 1, fmt(p.dma));
        check('frame = 29,780 +-6 cycles (NMI latency jitter)', p.frame.min >= 29774 && p.frame.max <= 29786, fmt(p.frame));
        check('sprite-0 hit on line 62 every frame', p.hit_sl.min === 62 && p.hit_sl.max === 62, fmt(p.hit_sl));
        check('116 X writes and 116 v<-t writes per frame (115 lines + restore)', p.x_count.min === 116 && p.x_count.max === 116 &&
            p.vt_count.min === 116 && p.vt_count.max === 116, `${fmt(p.x_count)} / ${fmt(p.vt_count)}`);
        check('every X write after the visible line (dot >= 257)', p.x_dot.min >= 257 && p.x_dot.max <= 320, fmt(p.x_dot));
        check('every v<-t write in hblank (dots 257-320)', p.vt_dot.min >= 257 && p.vt_dot.max <= 320, fmt(p.vt_dot));
        check('band constant length', p.band.max - p.band.min <= 1, fmt(p.band));
        // even frames run past the NMI into window A (as the Atari's logic spans both windows); the overrun guard
        // (rd_wait) then returns at once.  Needed: done before the hit line, so the kernel never misses it.
        check('logic always done before the sprite-0 line (window B or early window A)', p.logic_end_sl.max <= 261 &&
            (p.logic_end_sl.min >= 178 || p.logic_end_sl.max < 62), `end scanlines ${fmt(p.logic_end_sl)}, overrun frames ${p.overruns}`);
        check('both frame parities ran', p.even_frames > 100 && p.odd_frames > 100, `${p.even_frames}/${p.odd_frames}`);
        check('speed moved 0 -> max -> down (A/B)', seen.speed.has(0) && Math.max(...seen.speed) === 0x46 && seen.speed.size > 20, `${seen.speed.size} values, max ${Math.max(...seen.speed)}`);
        check('road curve state stepped', seen.curve.size >= 4, `${seen.curve.size} values of $5E`);
        check('view x and horizon moved (steering/curves)', seen.view.size >= 8 && seen.hz.size >= 8, `$6D ${seen.view.size}, horizon ${seen.hz.size}`);
        check('marking phase cycled through all 16 variants', seen.phase.size === 16, `${seen.phase.size}`);
        check('hour changed by SELECT+RIGHT to night ($79 = 8)', seen.hour.has(8), [...seen.hour].join(','));
        check('captures consistent (logic not mid-frame)', states.every(s => s.consistent), `${states.length} captures`);
        // PPU palette = shadow (NES layout: $3F00 bd, $3F01-03 P0, $3F05-07 P1 ...)
        const palOk = states.every(s => [1, 2, 3].every(i => s.ppu_pal[i] === s.pal[i]) && s.ppu_pal[0] === s.pal[0] &&
            [0, 1, 2].every(z => [1, 2, 3].every(i => s.ppu_pal[4 * (z + 1) + i] === s.pal[1 + 3 * (z + 1) + i - 1])));
        check('PPU palette = palette shadow on every capture', palOk);
        const night = states.filter(s => s.g.g_42 === 0);
        check('night reached (ground colour $42 = 0)', night.length > 0, `${night.length} night captures`);
        console.log('probe', JSON.stringify(p));
    } finally {
        stopMesen();
    }
    const statesFile = path.join(ROOT, 'tests', 'data', 'nes_stage4_states.json');
    fs.writeFileSync(statesFile, JSON.stringify(states) + '\n');
    fs.writeFileSync(path.join(ROOT, 'tests', 'data', 'nes_stage4_probe.json'), JSON.stringify(probe, null, 1) + '\n');
    // ---- model check on the captured states (python, validated road model)
    let out = '';
    let ok = true;
    try {
        out = execFileSync('python', ['-I', path.join(ROOT, 'tools', 'nes_road_gen.py'), 'check', statesFile], { encoding: 'utf8' });
    } catch (e) { out = String(e.stdout ?? e.message); ok = false; }
    const res = JSON.parse(out.slice(out.indexOf('{')));
    check(`model check on ${res.states} frozen states (${res.even_states} even: jk/$26/$28 vs geometry+accumulate; ` +
        `colours vs DLI model; zone band rule; ${res.screenshots} screenshots vs kernel emulation)`, ok && res.bad === 0,
        res.bad ? JSON.stringify(res.results).slice(0, 600) : '');
    console.log(failures ? `\n${failures} check(s) FAILED` : '\nALL PASS');
    process.exitCode = failures ? 1 : 0;
}

main().catch(e => { console.error(e); stopMesen(); process.exitCode = 2; });
