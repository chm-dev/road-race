/*
 * nes_smoke.mjs - Stage 4 smoke test + measurement of roms/road_race.nes (prototype A road, live, layout L1 with the
 * dashboard and the message line).
 *
 *   ./build.ps1
 *   node tests/nes_smoke.mjs            # starts its own MesenCE-MCP on :9100 and stops it
 *   $env:MESEN_ATTACH='1'; node tests/nes_smoke.mjs   # use a running Mesen (fresh one: Lua persists)
 *
 * Static: iNES header (mapper 30, CHR-RAM, VERTICAL mirroring, size); boot: display on, CHR-RAM ($0000 road tiles,
 * ground copies, $1000 static dashboard/hit/sprite tiles) and both nametables = the ROM's bank-0 init data, sprite 0
 * for the hit on line 59, no label rows.
 * Drive: a scripted pad (test hook _rd_test_ctl/_rd_test_pad: throttle, steer both ways, brake, night via
 * SELECT+right, low fuel via SELECT+down, radar via SELECT+B, message lines via SELECT+up) over ~3,000 frames under a
 * Lua probe: one NMI + one OAM DMA per frame, no lost frame, logic done before the hit line, sprite-0 hit on line 59,
 * 115 X writes / 115 v<-t writes per band all in hblank, constant kernel length; L1: rendering off/on in hblank of
 * lines 59/60 and 177/178, the dashboard palette in the PPU when rendering resumes for line 179, the band palette
 * (with $3F0B restored to the road colour) at line 63, the message colour = Atari COLPF0 (frame counter) above line
 * 59, cycling; dashboard: every needle step of the Atari rule (one step per update, short way round), needles drawn
 * on alternate builds (15 Hz), NMI stripes per vblank <= 12 and the NMI done before the pre-render line; cycle spans
 * of the frame logic (peak), the dashboard parts and the free time.
 * Model checks at frozen capture points (test hook bit 1; the dashboard keeps drawing while frozen):
 *   `python -I tools/nes_road_gen.py check`: road model + kernel emulation vs the screenshots (lines 63-177, 0 px);
 *   dashboard values vs the Atari formulas of spec 5j on the frozen state (JS model below);
 *   `python -I tools/dash_relayout.py --check-shots`: screenshot lines 179-210 vs the D26 M1 user-layout render of the
 *   Atari dashboard (0 px; fuel marker yellow / red below the bottom quarter, radar light), captures on both sides
 *   of the red threshold;
 *   message line (lines 30-37) vs the message tiles; lines 59-62 sky except the hit pixel.
 * D30 / D31 (2026-12-05): every PPUMASK write vs _rd_mask_top (NMI, line 59 = mask & $E0, line 60, line 178 plain), the
 * mask vs the Atari night test after rd_night_mask, night and day; the day ground ladder (rd_ground_n) on all 25
 * destinations by poke.  Night screenshots are compared in Mesen's emphasis colours (tests/data/mesen_emphasis_rgb.json,
 * tests/nes_emphasis_cal.mjs).
 * Output: tests/data/nes_stage4_probe.json, tests/data/nes_stage4_states.json, tests/data/nes_stage4_dash.json,
 * shots/stage4/*.png.
 * Stage 5 step 5 harness changes (2026-12-09, map port + pump):
 *   - Leg selection: SELECT+A starts a leg only after a stick pick while pending (src/nes/map.s). startLeg(origin) holds
 *     the stick directions (LEG_DIRS, 10 frames each) until g_map_pick is set, optionally sets the origin city $3C through
 *     the test mailbox, then SELECT+A. The "every destination" loop is now 25 legs with origin cities 0-24 (INFO line
 *     lists origin->destination); the mesa-terrain loop uses the same helper.
 *   - Pump: the SELECT+START placeholder and its "clears $19 and $1B" check are removed (the pump is entered by the car,
 *     pump.s). The engine repair before the speed rules is a poke of $19/$1B; the pump is checked by tests/host_pump.ps1
 *     and tools/nes_pump_trace.mjs.
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, ROM, NOI, startMesen, stopMesen, loadRom } from './nes_probe.mjs';

const SHOT_DIR = path.join(ROOT, 'shots', 'stage4');
const MAILBOX = 0x0700;
const NOCAR = 4;                        // Stage 5 step 3: test hook bit 2 = no player-car sprite (the band / dashboard / sky pixel checks
                                        // compare with sprite-free models; the car has its own render check, tests/nes_oam_m1.mjs)                 // free RAM (C/asm RAM ends below $0600, build.ps1)
const PAD = { A: 0x80, B: 0x40, SEL: 0x20, START: 0x10, UP: 0x08, DOWN: 0x04, LEFT: 0x02, RIGHT: 0x01 };

let failures = 0;
function check(name, ok, detail = '') {
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + detail : ''}`);
    if (!ok) failures++;
}
const eq = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const u16 = (b, o = 0) => b[o] | (b[o + 1] << 8);

const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
// ROM tables in bank 0 ($8000-$BFFF of PRG bank 0, the main thread's bank): read from the ROM FILE.  A CPU read of
// $8000+ returns the bank mapped at the pause point, which is not bank 0 when Mesen stops inside a trampoline
// (the collision window of bank 5, the odd OAM window of bank 4).  2026-12-08: the boot CHR "differences" were this.
const PRG_FILE = fs.readFileSync(ROM).subarray(16);
const romData = (name, n) => { const a = S(name) - 0x8000; return Array.from(PRG_FILE.subarray(a, a + n)); };
const CHR_POOL = (SYM._spr_chr_band ?? 0) ? 0x2000 : 0;   // Stage 5 step 3: -ChrBank 1 puts the mesa / skyline pool in CHR bank 1
const GEN = JSON.parse(fs.readFileSync(path.join(ROOT, 'src', 'nes', 'gen', 'road_gen.json'), 'utf8'));

const SKYGEN = JSON.parse(fs.readFileSync(path.join(ROOT, 'src', 'nes', 'gen', 'sky_gen.json'), 'utf8'));
const ROMB = fs.existsSync(ROM) ? fs.readFileSync(ROM) : null;

// D20: a set's record in the ROM (bank b at $8000) vs VRAM: tiles at $0200, NT0/NT1 T12-T13 [, T28]
async function vramSet(s) {
    const rec = ROMB.subarray(16 + s.bank * 16384 + (s.addr - 0x8000), 16 + s.bank * 16384 + (s.addr - 0x8000) + s.bytes);
    const parts = [[CHR_POOL + 0x0200, 16 * s.tiles, 'NesChrRam'], [0x2180, 64, 'NesPpuMemory'], [0x2580, 64, 'NesPpuMemory']];
    if (s.kind === 'sky') parts.push([0x2380, 32, 'NesPpuMemory'], [0x2780, 32, 'NesPpuMemory']);
    let off = 0, bad = 0;
    for (const [a, n, mt] of parts) {
        const v = await readBytes(a, n, mt);
        for (let i = 0; i < n; i++) if (v[i] !== rec[off + i]) bad++;
        off += n;
    }
    return { bad, bytes: off };
}

// D30 night emphasis / D31 day ground ladder (models: tools/spike_a_layout.py night_emphasis / GROUND_LADDER / ground_n)
// D30: night = the Atari's test in scene_colours $AF4B: not fog ($30 != $0E) and ground_colour_tab[$79] = 0 (tab $90FE
//      = _T90E1 + $1D, the Atari table the ROM carries); then PPUMASK above the dashboard = _shadow_PPUMASK | $E0.
// D31: ground COLBK $42 by the full Atari byte through the ladder (PORTING_PLAN.md D31), else the road map (fog: the
//      sky grey ladder, D29).  The ladder is also read back from src/nes/road_live.s (rd_gnd_a / rd_gnd_n) and must match.
const NIGHT_EMPH = 0xE0;
const GROUND_LADDER = new Map([[0x14, 0x18], [0xE2, 0x19], [0xC0, 0x0A], [0xE0, 0x07]]);
let T90E1 = null, A2N_RAW = null, A2N_SKY = null;
async function colourTables() {
    if (!T90E1) {
        T90E1 = Array.from(await readBytes(S('T90E1'), 45));
        A2N_RAW = Array.from(await readBytes(S('rd_a2n'), 128));
        A2N_SKY = A2N_RAW.slice();
        const sky = await readBytes(S('rd_a2n_sky'), 8);
        for (let i = 0; i < 8; i++) A2N_SKY[i] = sky[i];
    }
}
const nightEmph = g => (g.g_30 !== 0x0E && T90E1[0x1D + g.g_79] === 0) ? NIGHT_EMPH : 0;
const groundN = (c, fog) => GROUND_LADDER.has(c) ? GROUND_LADDER.get(c) : (fog ? A2N_SKY : A2N_RAW)[c >> 1];
function ladderInSource() {
    const src = fs.readFileSync(path.join(ROOT, 'src', 'nes', 'road_live.s'), 'utf8');
    const db = n => (src.match(new RegExp(`^${n}:\\s*\\.db\\s+([^;\\n]+)`, 'm')) || [, ''])[1].split(',').map(s => parseInt(s.trim(), 16));
    const a = db('rd_gnd_a'), n = db('rd_gnd_n');
    return { a, n, ok: a.length === 4 && a.every((v, i) => GROUND_LADDER.get(v) === n[i]) && GROUND_LADDER.size === 4 };
}
const ENDBOX = 0x05F0;                  // Stage 5 step 2: logic end scanline per parity, u16 x 8 ($05F0-$05FF)
const RING = 0x0580;                    // Stage 5 step 2: snapshot ring, 4 x SNAP + count ($0580-$05E8)
const MASKBOX = 0x06F6;                 // D30 probe counters: $06F6-$06FF (free: dash queue ends $06EF, snapshot $06F0-$06F5)

// D20: horizon colours BG0 slots 1-3 the NES must show (VBI $BE72-$BECB), or null while $33 = 8
let A2N = null;
async function cityColours(g) {
    if (!A2N) {     // sky + horizon: greys $00-$0E through the ladder _rd_a2n_sky (= spike_a_layout.SKY_GREYS)
        A2N = Array.from(await readBytes(S('rd_a2n'), 128));
        const sky = await readBytes(S('rd_a2n_sky'), 8);
        for (let i = 0; i < 8; i++) A2N[i] = sky[i];
    }
    if (g.g_33 === 8) return null;
    let v;
    if (g.g_30 === 0x0E) v = SKYGEN.colours.fog;
    else if (g.g_42 === 0 || g.g_42 === 6) v = SKYGEN.colours.night[g.g_3D];
    else v = SKYGEN.colours.day[g.g_3D];
    return v.map(x => A2N[x >> 1]);
}

const statusFrame = async () => { const m = /frame=(\d+)/.exec(await callTool('mesen_get_status')); return m ? +m[1] : -1; };
const msleep = ms => new Promise(r => setTimeout(r, ms));
async function hardResetPaused() {
    const f0 = await statusFrame();
    await callTool('mesen_reset', { type: 'hard' });
    const t0 = Date.now();
    let f = await statusFrame();
    while (!(f >= 0 && f < f0) && Date.now() - t0 < 5000) { await msleep(50); f = await statusFrame(); }   // counter restarted
    if (!(f >= 0 && f < f0)) throw new Error(`hard reset: frame counter did not restart (${f0} -> ${f})`);
    for (let k = 0; k < 20; k++) {
        await callTool('mesen_playback', { action: 'pause' });
        const a = await statusFrame(); await msleep(200); const b = await statusFrame();
        if (a === b) return;
    }
    throw new Error('hard reset: Mesen does not stay paused');
}

async function step(n) {
    while (n > 0) {
        const c = Math.min(n, 60);
        await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' });
        n -= c;
    }
}

// ---- leg selection (Stage 5 step 5, map port; docs/STAGE5_MAP_PORT.md section 2).  SELECT+A starts a leg only when a
// destination was picked while pending (g_map_pick).  The pick comes from the stick: map_frame reads _rd_porta on every
// 8th pending frame, so each stick direction is held for 10 frames until g_map_pick is set.  startLeg(origin):
//   driving -> SELECT+A is the arrival stand-in (pending again, city_from = city_to);
//   origin (optional) -> $3C = city_from written through the test mailbox, as the map's own city_from would be;
//   then the first stick direction that picks a destination is held, and SELECT+A starts that leg.
// Returns { city: city_to, dir } or { city: null } when no direction picked (the caller's checks then fail; nothing is skipped).
const LEG_DIRS = [PAD.UP, PAD.UP | PAD.LEFT, PAD.LEFT, PAD.LEFT | PAD.B, PAD.B, PAD.B | PAD.RIGHT, PAD.RIGHT, PAD.UP | PAD.RIGHT];
async function startLeg(origin) {
    const byte = async n => (await readBytes(S(n), 1))[0];
    if (!(await byte('g_map_pend'))) {
        await writeBytes(S('rd_test_pad'), [PAD.SEL]); await step(2);
        await writeBytes(S('rd_test_pad'), [PAD.SEL | PAD.A]); await step(2);
        await writeBytes(S('rd_test_pad'), [0]); await step(2);
    }
    if (origin !== undefined) await writeBytes(S('g_3C'), [origin]);
    let dir = null;
    for (const d of LEG_DIRS) {
        await writeBytes(S('rd_test_pad'), [d]); await step(10);
        await writeBytes(S('rd_test_pad'), [0]); await step(1);
        if (await byte('g_map_pick')) { dir = d; break; }
    }
    if (dir === null) return { city: null, dir: null };
    await writeBytes(S('rd_test_pad'), [PAD.SEL]); await step(2);
    await writeBytes(S('rd_test_pad'), [PAD.SEL | PAD.A]); await step(2);
    await writeBytes(S('rd_test_pad'), [0]); await step(8);
    return { city: await byte('g_3D'), dir };
}

const NAMES = ['nmi', 'win_a', 'kpoll', 'band', 'win_b', 'logic_even', 'logic_odd', 'free_b', 'frame',
    'geo', 'jk', 'steer', 'colours', 'zone', 'pre_geo', 'logic_end_sl', 'hit_sl', 'hit_dot',
    'x_dot', 'vt_dot', 'c2000_dot', 'x_count', 'vt_count', 'c2000_count', 'dma', 'nmi_sl', 'overrun_logic', 'idle',
    'off59_dot', 'on60_dot', 'off177_dot', 'on178_dot', 'w2001_count', 'ds_every', 'ds_dash', 'nmi_stripes',
    'nmi_end_sl', 'nmi_dash', 'rpm_gap', 'mph_gap', 'ds_built', 'logic_end_a', 'logic_end_b', 'nmi_sky', 'speed',
    'logic_even_78', 'logic_odd_78'];
const COUNTERS = ['pal179_bad', 'pal63_bad', 'msgcol_bad', 'msgcol_distinct', 'rpm_bad', 'mph_bad', 'steps',
    'draw_bad', 'w2001_other', 'blink_bad', 'blink_off', 'builds', 'overrun_n', 'frames_78'];
const CNT0 = NAMES.length * 4;
// Stage 5 step 1: per logic frame snapshot at _ds_every_end (after speed.s and overrev_check, before the geometry
// writes $26: what the Atari samples at $A929), written by the probe to free RAM $07EC-$07FF + $06F0-$06FF
const SNAP = ['nb', '02', '5F', '1E', '1F', '12', '19', '25', '2A', 'AC', '1B', '1C', 'CA', '3F', '26', '69', '15', '20',
    '23', '5C', '5D', '3E', 'BB22', '8F10', 'porta', 'pad'];
const SNAP_DEST = [...Array(20).keys()].map(i => 0x07EC + i).concat([...Array(16).keys()].map(i => 0x06F0 + i));
const snapSym = n => n === 'nb' ? S('rd_nbegin') : n === 'AC' ? S('ds_ac') : n === 'CA' ? 0xCA : n === '8F10' ? S('ds_hposp3')
    : n === 'porta' ? S('rd_porta') : n === 'pad' ? S('rd_pad') : S(`g_${n}`);
// Speed-model inputs of the collision decision ($A319-$A39E, atari_speed_model.py DEC_WATCH): $0F/$10 are the frame's
// _coll results (BSS on the NES, not zero page: the old $0F/$10 watch read 0 and never excluded a contact).  Own ring at
// $04C0 (2026-12-09: moved from $0490, the map port's BSS reached $0493; free RAM above s__HEAP, asserted in main;
// $04B0-$04B1 is the pal63 diagnostic): 4 x XTRA.length bytes, same slot index as RING.
const XTRA = ['0F', '10', '11', '17', '21', '7B', '32', '6D'];
const XRING = 0x04C0;
const xtraSym = n => n === '0F' ? S('_coll_0F') : n === '10' ? S('_coll_10') : n === '7B' ? 0x7B : S(`g_${n}`);

function probeLua() {
    const dp = GEN.dash_palettes;
    // -ChrBank 1 (Stage 5 step 3): the tail skips $3F01-$3F04 (not shown below line 178) and restores sprite palette 0
    // ($3F10 = backdrop, $3F11-$3F13 = the dashboard sprites' colours) for the bottom region
    const sp0 = (GEN.kernel_timing || {}).chrbank1_sprite_palette0;
    const dashPal = CHR_POOL ? [dp[0], -1, -1, -1, -1, dp[1], dp[2], dp[3], -1, dp[5], dp[6], dp[7], -1, dp[9], dp[10], dp[11], dp[0], ...sp0]
        : [dp[0], dp[0], dp[0], dp[0], dp[0], dp[1], dp[2], dp[3], -1, dp[5], dp[6], dp[7], -1, dp[9], dp[10], dp[11]];
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local function rd16(a) return rd(a) + 256 * rd(a + 1) end
local function pr(i) return emu.read(i, emu.memType.nesPaletteRam) & 0x3F end
local A_NMI = rd(0xFFFA) + 256 * rd(0xFFFB)
local A = {nmix=${S('nmi_exit')}, wi=${S('rd_wait')}, wx=${S('rd_wait_exit')}, ke=${S('rd_kernel')}, hit=${S('rdk_hit')},
  band=${S('rdk_band')}, tail=${S('rdk_tail')}, done=${S('rdk_done')}, rf=${S('rd_frame')},
  fb=${S('rd_frame_begin')}, fe=${S('rd_frame_end')}, sb=${S('rd_steer_begin')}, se=${S('rd_steer_end')},
  pe=${S('rd_pal_end')}, gb=${S('rd_geo_begin')}, ge=${S('rd_geo_end')}, je=${S('rd_jk_end')},
  zb=${S('rd_zone_begin')}, ze=${S('rd_zone_end')}, eb=${S('ds_every')}, ee=${S('ds_every_end')},
  db=${S('ds_dash_begin')}, de=${S('ds_dash_end')}, sp=${S('rd_speed')}, spe=${S('rd_speed_end')}}
local SNS = {${SNAP.map(snapSym).join(',')}}
local XS = {${XTRA.map(xtraSym).join(',')}}
local SND = {${SNAP_DEST.slice(0, SNAP.length).join(',')}}
local G5F = ${S('g_5F')}
local V = {qh=${S('ds_qh')}, sh=${S('_crt0_paletteShadow')}, road=${S('rd_road_z')}, a2n=${S('rd_a2n')}, g02=${S('g_02')},
  mnext=${S('ds_msg_next')}, bb4f=${S('g_BB4F')}, bbab=${S('g_BBAB')}, isp=${S('ds_in_speed')}, ibb=${S('ds_in_bb22')},
  g1b=${S('g_1B')}, nb=${S('ds_nbuilds')}, turn=${S('ds_turn')}, srpm=${S('ds_shown_rpm')}, smph=${S('ds_shown_mph')},
  vrpm=${S('ds_v_rpm')}, vmph=${S('ds_v_mph')}, nbeg=${S('rd_nbegin')}, built=${S('ds_built')}, ctl=${S('rd_test_ctl')}, p3=${S('ds_hposp3')}, skyj=${S('sky_jobs')},
  skyp=${S('rd_skyp')}, hx=${S('rd_hx')}, mask=${S('rd_mask_top')}, shm=${S('shadow_PPUMASK')}, doff=${S('_oam_valid_display_on')}, t90=${S('T90E1')}, g30=${S('g_30')}, g79=${S('g_79')}}
-- D30 PPUMASK counters (mailbox $06F6): u8 nmi/59/60/177/178/model mismatches (saturating), u16 line-60 writes night / day
local mk = {nmi=0, w59=0, w60=0, w177=0, w178=0, model=0, night=0, day=0}
local ri = 0
local pe = {0, 0, 0, 0, 0, 0, 0, 0}   -- even: A max, B max, A count, -; odd: same
local function mb(n) mk[n] = mk[n] + 1 end
local DP = {${dashPal.join(',')}}
local names = {${NAMES.map(n => `'${n}'`).join(',')}}
local cnames = {${COUNTERS.map(n => `'${n}'`).join(',')}}
local st, cn, seen = {}, {}, {}
for i, n in ipairs(names) do st[n] = {65535, 0} end
for i, n in ipairs(cnames) do cn[n] = 0 end
local function upd(n, v) local s = st[n]; if v < s[1] then s[1] = v end; if v > s[2] then s[2] = v end end
local function inc(n) cn[n] = cn[n] + 1 end
local t = {}
local inband, t5, t6, xc, vc, cc, dma, w1 = false, 0, 0, 0, 0, 0, 0, 0
local frames, nmis, even_n, odd_n, sum_even, sum_odd = 0, 0, 0, 0, 0, 0
local function now() local s = emu.getState(); return s["cpu.cycleCount"], s["ppu.scanline"], s["ppu.cycle"] end
local EX, WR = emu.callbackType.exec, emu.callbackType.write
local function on(addr, f) emu.addMemoryCallback(f, EX, addr) end
local function mstep(cur, tg)
  if tg == cur then return cur end
  local up
  if tg > cur then up = not (tg >= 0x16 and cur < 0x16) else up = (tg < 0x16 and cur >= 0x16) end
  if up then cur = cur + 1; if cur >= 0x2C then cur = cur - 0x2C end; return cur end
  cur = cur - 1; if cur < 0 then cur = 0x2B end; return cur
end
on(A_NMI, function() local c, sl = now()
  t.in_logic = (t.fb ~= nil)
  if t.done then upd('win_b', c - t.done) end
  if t.fe then upd('free_b', c - t.fe) end
  if t.nmi then upd('frame', c - t.nmi); upd('dma', dma) end
  upd('nmi_sl', sl); dma = 0; nmis = nmis + 1
  t.qh0 = rd(V.qh); t.sky = rd(V.skyj)
  t.nmi = c; t.done = nil; t.fe = nil end)
on(A.nmix, function() local c, sl, dot = now(); if t.nmi then upd('nmi', c - t.nmi) end
  local n = (rd(V.qh) - (t.qh0 or 0)) // 10
  if n < 0 then n = 0 end
  upd('nmi_stripes', n); upd('nmi_end_sl', sl)
  if n > 0 and t.nmi then upd('nmi_dash', c - t.nmi) end
  if (t.sky or 0) > 0 and t.nmi then upd('nmi_sky', c - t.nmi) end
  if t.nmi and (c - t.nmi) > 2153 and (c - t.nmi) > (t.lmax or 0) then   -- diagnostics: the longest NMI past the old peak
    t.lmax = c - t.nmi
    local d = {t.lmax & 255, t.lmax >> 8, nmis & 255, nmis >> 8, n, t.sky or 0, rd(V.skyj), sl}
    for i = 1, 8 do emu.write(${MAILBOX + 0xD8} + i - 1, d[i] & 255, emu.memType.nesMemory) end
  end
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
  t.hit = c; t.w1ok = true; w1 = 0 end)
on(A.band, function()
  inband = true; t5 = 0; t6 = 0; xc = 0; vc = 0; cc = 0
  -- band palette = shadow, BG2 slot 3 restored to the road colour
  local bad = 0
  local map = {[0]=0, [1]=1, [2]=2, [3]=3, [5]=4, [6]=5, [7]=6, [9]=7, [10]=8, [13]=10, [14]=11, [15]=12}
  for i, k in pairs(map) do if pr(i) ~= rd(V.sh + k) then bad = bad + 1 end end
  if pr(11) ~= rd(V.road) then bad = bad + 1 end
  if bad > 0 then inc('pal63_bad'); if cn.pal63_bad == 1 then   -- diagnostic: first bad frame (probe count) -> $04B0
    emu.write(0x04B0, frames & 255, emu.memType.nesMemory); emu.write(0x04B1, (frames >> 8) & 255, emu.memType.nesMemory) end end end)
on(A.tail, function()
  -- only count a band whose entry we saw (the hook can attach mid-band: tail first, counts 0)
  if inband then upd('x_count', xc); upd('vt_count', vc); upd('c2000_count', cc) end
  inband = false end)
on(A.done, function() local c = now()
  if t.hit then upd('band', c - t.hit) end
  if t.w1ok then upd('w2001_count', w1) end
  t.done = c; frames = frames + 1 end)
on(A.rf, function() if (rd(V.ctl) & 2) ~= 0 then t.lr = nil; t.lm = nil end end)
on(A.fb, function() t.fb = now(); t.even = false; t.gb = nil; t.stolen = 0; t.s78 = false end)
on(A.sb, function() t.sb = now() end)
on(A.se, function() local c = now(); if t.sb then upd('steer', c - t.sb) end; t.se = c end)
on(A.zb, function() t.zb = now() end)
on(A.ze, function() local c = now(); if t.zb then upd('zone', c - t.zb) end end)
on(A.pe, function() local c = now(); if t.se then upd('colours', c - t.se) end; t.se = nil
  t.mnext = rd(V.mnext); t.g02 = rd(V.g02)   -- what _ds_msgcol used for this frame's palette
  -- D30: rd_night_mask just ran (before _rd_pal_end): _rd_mask_top = shadow | $E0 at night (not fog, tab $90FE[$79] = 0)
  local want = rd(V.shm)
  if rd(V.g30) ~= 0x0E and rd(V.t90 + 0x1D + rd(V.g79)) == 0 then want = want | 0xE0 end
  if rd(V.mask) ~= want then mb('model') end
  if t.fb then upd('pre_geo', c - t.fb) end end)
on(A.eb, function() t.eb = now(); t.est = t.stolen or 0 end)
on(A.ee, function() local c = now(); if t.eb and (t.stolen or 0) == t.est then upd('ds_every', c - t.eb) end
  local p3 = rd(V.p3)
  if p3 == 0 then inc('blink_off'); if (rd(V.g02) & 2) ~= 0 then inc('blink_bad') end end
  for i = 1, #SNS do emu.write(SND[i], rd(SNS[i]), emu.memType.nesMemory) end
  local rb = ${RING} + (ri % 4) * ${SNAP.length}            -- Stage 5 step 2: ring of the last 4 snapshots
  for i = 1, #SNS do emu.write(rb + i - 1, rd(SNS[i]), emu.memType.nesMemory) end
  local xb = ${XRING} + (ri % 4) * ${XTRA.length}
  for i = 1, #XS do emu.write(xb + i - 1, rd(XS[i]), emu.memType.nesMemory) end
  ri = ri + 1; emu.write(${RING + 4 * SNAP.length}, ri & 255, emu.memType.nesMemory) end)
on(A.sp, function() t.sp = now(); t.spst = t.stolen or 0; t.s78 = (rd(G5F) >= 0x78) end)
on(A.spe, function() local c = now(); if t.sp and (t.stolen or 0) == t.spst then upd('speed', c - t.sp) end; t.sp = nil end)
on(A.db, function() t.db = now(); t.dst = t.stolen or 0; t.r0 = rd(V.bb4f); t.m0 = rd(V.bbab); t.nb0 = rd16(V.nb) end)
on(A.de, function() local c = now()
  if t.db and (t.stolen or 0) == t.dst then upd('ds_dash', c - t.db) end
  local sp, bb, cs = rd(V.isp), rd(V.ibb), rd(V.g1b)
  local tr = bb >> 1; if (cs & 0x80) ~= 0 then tr = 0 end
  local er = t.r0; if tr > er then er = er + 1 elseif tr < er then er = er - 1 end
  local tm = (sp >> 2) + 0x1A; if tm >= 0x2C then tm = tm - 0x2C end
  local em = mstep(t.m0, tm)
  inc('steps'); if rd(V.bb4f) ~= er then inc('rpm_bad') end; if rd(V.bbab) ~= em then inc('mph_bad') end
  if rd16(V.nb) ~= t.nb0 then
    inc('builds'); upd('ds_built', rd(V.built))
    if rd(V.turn) == 1 then
      if rd(V.srpm) ~= rd(V.vrpm) then inc('draw_bad') end
      local fr = rd16(V.nbeg)       -- logic frames (an NMI clock would count overruns)
      if t.lr then upd('rpm_gap', fr - t.lr) end; t.lr = fr
    else
      if rd(V.smph) ~= rd(V.vmph) then inc('draw_bad') end
      local fr = rd16(V.nbeg)
      if t.lm then upd('mph_gap', fr - t.lm) end; t.lm = fr
    end
  end end)
on(A.gb, function() t.gb = now(); t.even = true end)
on(A.gb, function() t.gst = t.stolen or 0 end)
on(A.ge, function() local c = now(); if t.gb then upd('geo', c - t.gb - ((t.stolen or 0) - (t.gst or 0))) end; t.ge = c; t.jst = t.stolen or 0 end)
on(A.je, function() local c = now(); if t.ge then upd('jk', c - t.ge - ((t.stolen or 0) - (t.jst or 0))) end end)
on(A.fe, function() local c, sl = now()
  if t.fb then
    local d = c - t.fb - (t.stolen or 0)
    if (t.stolen or 0) > 0 then upd('overrun_logic', d); inc('overrun_n') end
    if t.even then upd('logic_even', d); sum_even = sum_even + d; even_n = even_n + 1
    else upd('logic_odd', d); sum_odd = sum_odd + d; odd_n = odd_n + 1 end
    if t.s78 then inc('frames_78'); if t.even then upd('logic_even_78', d) else upd('logic_odd_78', d) end end
    upd('logic_end_sl', sl); if sl < 178 then upd('logic_end_a', sl) else upd('logic_end_b', sl) end
    -- per parity: max end line in window A (after the NMI) / in window B, and frames that ended in A
    local o = t.even and 0 or 4
    if sl < 178 then pe[o + 1] = math.max(pe[o + 1], sl); pe[o + 3] = pe[o + 3] + 1 else pe[o + 2] = math.max(pe[o + 2], sl) end
    -- D20 at every logic frame's end (not at a step boundary: D33 frames can still run there): set upload pending ->
    -- the horizon YTAB index must be 0 (blank rows)
    if rd(V.skyp) ~= 0 then pe[4] = pe[4] + 1; if rd(V.hx) ~= 0 then pe[8] = pe[8] + 1 end end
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
emu.addMemoryCallback(function(addr, val)
  local c, sl, dot = now()
  local m = rd(V.mask)
  if sl >= 240 then
    -- the NMI's PPUMASK write (nmi.s): _rd_mask_top; display off (bit 6 of _oam_valid_display_on): 0
    if (rd(V.doff) & 0x40) ~= 0 then if val ~= 0 then mb('nmi') end
    elseif val ~= m then mb('nmi') end
    return
  end
  w1 = w1 + 1
  -- D30 values: line 59 off = mask & $E0 (emphasis kept), 60 on = mask, 177 off = 0, 178 on = plain _shadow_PPUMASK
  if sl == 59 and val ~= (m & 0xE0) then mb('w59') end
  if sl == 60 then if val ~= m then mb('w60') end; if (m & 0xE0) ~= 0 then mb('night') else mb('day') end end
  if sl == 177 and val ~= 0 then mb('w177') end
  if sl == 178 and val ~= rd(V.shm) then mb('w178') end
  if sl == 59 then upd('off59_dot', dot)
    -- before the restore: BG2 slot 3 = the message colour = Atari COLPF0 (frame counter), or the sky while writing
    local want = pr(0)
    if (t.mnext or 0) >= 48 then want = rd(V.a2n + ((t.g02 or 0) >> 1)) end
    local got = pr(11)
    if t.mnext ~= nil and got ~= want then inc('msgcol_bad') end   -- (not in the frame the probe was armed)
    if not seen[got] then seen[got] = true; inc('msgcol_distinct') end
  elseif sl == 60 then upd('on60_dot', dot)
  elseif sl == 177 then upd('off177_dot', dot)
  elseif sl == 178 then upd('on178_dot', dot)
    local bad = 0
    for i = 0, #DP - 1 do if DP[i + 1] >= 0 and pr(i) ~= DP[i + 1] then bad = bad + 1 end end
    if bad > 0 then inc('pal179_bad') end
  else inc('w2001_other') end
end, WR, 0x2001)
emu.addMemoryCallback(function() dma = dma + 1 end, WR, 0x4014)
local function w16(a, v) if v > 65535 then v = 65535 end; if v < 0 then v = 0 end
  emu.write(a, v & 255, emu.memType.nesMemory); emu.write(a + 1, (v >> 8) & 255, emu.memType.nesMemory) end
emu.addEventCallback(function()
  local base = ${MAILBOX}
  for i, n in ipairs(names) do w16(base, st[n][1]); w16(base + 2, st[n][2]); base = base + 4 end
  for i, n in ipairs(cnames) do w16(base, cn[n]); base = base + 2 end
  w16(${MAILBOX + 0xE0}, frames); w16(${MAILBOX + 0xE2}, even_n); w16(${MAILBOX + 0xE4}, odd_n)
  w16(${MAILBOX + 0xE6}, sum_even // 1024); w16(${MAILBOX + 0xE8}, sum_odd // 1024); w16(${MAILBOX + 0xEA}, nmis)
  local mbx = ${MASKBOX}
  for i, n in ipairs({'nmi', 'w59', 'w60', 'w177', 'w178', 'model'}) do
    emu.write(mbx + i - 1, math.min(mk[n], 255), emu.memType.nesMemory) end
  w16(mbx + 6, mk.night); w16(mbx + 8, mk.day)
  for i = 1, 8 do w16(${ENDBOX} + 2 * (i - 1), pe[i]) end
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
    res.counters = {};
    COUNTERS.forEach((n, i) => { res.counters[n] = u16(raw, CNT0 + 2 * i); });
    res.pal63_first_frame = u16(await readBytes(0x04B0, 2), 0);   // diagnostic (lua band hook); 0 = none
    res.nmi_long = { cycles: u16(raw, 0xD8), nmi: u16(raw, 0xDA), stripes: raw[0xDC], sky_jobs_in: raw[0xDD], sky_jobs_out: raw[0xDE], end_sl: raw[0xDF] };
    return res;
}

const STATE_NAMES = ['g_5E', 'g_60', 'g_6D', 'g_26', 'g_28', 'g_5F', 'g_2F', 'g_09', 'g_0A', 'g_00', 'g_02', 'g_07',
    'g_0B', 'g_27', 'g_29', 'g_2B', 'g_30', 'g_31', 'g_32', 'g_34', 'g_3F', 'g_42', 'g_5A', 'g_5B', 'g_5C', 'g_5D',
    'g_61', 'g_69', 'g_6A', 'g_76', 'g_77', 'g_79', 'g_FC', 'g_hzlo', 'g_hzhi',
    'g_17', 'g_19', 'g_1B', 'g_1D', 'g_1F', 'g_20', 'g_23', 'g_37', 'g_38', 'g_39', 'g_3A', 'g_3E', 'g_6C',
    'g_BB22', 'g_BB4F', 'g_BBAB', 'g_33', 'g_3D', 'g_1E', 'g_12', 'g_25', 'g_2A', 'g_1C', 'g_15',
    // Stage 5 step 2 (tools/nes_road_gen.py STATE, same order)
    'g_11', 'g_16', 'g_24', 'g_75', 'g_2C', 'g_6B', 'g_21', 'g_22', 'g_BDB6', 'g_ADD3', 'g_ADD4', 'g_9F58',
    ...[0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4C, 0x4D, 0x4E, 0x4F, 0x50, 0x51, 0x52, 0x53, 0x54, 0x55, 0x56,
        0x57, 0x58, 0x59, 0x62, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68].map(a => `g_${a.toString(16).toUpperCase()}`)];
const DS_VARS = ['rpm', 'mph', 'blink', 'lowfuel', 'rpm0', 'rpm1', 'timer0', 'timer1', 'timer2', 'timer3',
    'mph0', 'mph1', 'mph2', 'odo0', 'odo1', 'odo2', 'odo3'];

// gen/road_state.s: the ZP block (9 bytes) then the BSS block, both in STATE_NAMES order
async function readState() {
    const zp = await readBytes(S('rd_state_zp'), 9), bss = await readBytes(S('rd_state_bss'), STATE_NAMES.length - 9);
    const v = [...zp, ...bss], g = {};
    STATE_NAMES.forEach((n, i) => { g[n] = v[i]; });
    return g;
}

// the NES dashboard values (what is drawn once the queue is idle), in tools/dash_g4.py RT.ram() terms
async function readDash() {
    const v = {};
    for (const n of DS_VARS) v[n] = (await readBytes(S(`ds_v_${n}`), 1))[0];
    for (const n of DS_VARS) if (/\d$/.test(n) && !n.startsWith('odo')) v[n] >>= 3;   // digit * 8 -> digit
    v.fuel = (await readBytes(S('g_23'), 1))[0];
    v.radar = (await readBytes(S('ds_hposm0'), 1))[0] === 0xC2 ? 1 : 0;
    return v;
}

// spec 5j / 5a formulas on the frozen Atari state (independent of the asm): what the dashboard must show
let TAB = null;
async function dashModel(g) {
    if (!TAB) TAB = { T8C26: await readBytes(S('T8C26'), 50), T8C58: await readBytes(S('T8C58'), 10), T8C62: await readBytes(S('T8C62'), 10) };
    const v = {};
    const r = TAB.T8C26[Math.min(g.g_BB22, 0x31)];
    v.rpm0 = r >> 4; v.rpm1 = r & 15;
    v.timer0 = g.g_38 >> 4; v.timer1 = g.g_38 & 15; v.timer2 = g.g_37 >> 4; v.timer3 = g.g_37 & 15;
    let s = g.g_5F, h = 0;
    while (s >= 0x32 && h < 2) { s -= 0x32; h++; }
    v.mph0 = h; v.mph1 = TAB.T8C26[s] >> 4; v.mph2 = TAB.T8C26[s] & 15;
    const ten = g.g_39 & 15, units = g.g_39 >> 4, tens = g.g_3A & 15, hund = g.g_3A >> 4;
    const roll = TAB.T8C62[ten], map = g.g_3E & 0x80;
    v.odo3 = ten * 8 + TAB.T8C58[g.g_6C >> 4];
    v.odo2 = units * 8 + roll;
    v.odo1 = tens * 8 + (!map && units === 9 ? roll : 0);
    v.odo0 = hund * 8 + (!map && tens === 9 && units === 9 ? roll : 0);
    v.rpm = Math.min(g.g_BB4F, 0x24); v.mph = g.g_BBAB;
    v.lowfuel = (g.g_5C & 0x80) && g.g_23 < 8 && !(g.g_02 & 8) ? 1 : 0;
    v.radar = (g.g_17 & 0x80) && ((g.g_02 >> 1) & 1) ? 1 : 0;
    v.fuel = g.g_23;
    return v;
}


function pyJson(args) {
    let out = '', ok = true;
    try { out = execFileSync('python', ['-I', ...args], { encoding: 'utf8', maxBuffer: 1 << 26 }); } catch (e) { out = String(e.stdout ?? e.message); ok = false; }
    return { ok, res: JSON.parse(out.slice(out.indexOf('{'))) };
}

// freeze the logic, let the frozen state show (the dashboard queue drains, deferred cells draw), read it + screenshot
async function capture(tag, pad, states, dashStates) {
    await writeBytes(S('rd_test_ctl'), [3 | NOCAR]);
    await step(8);
    const nb = u16(await readBytes(S('rd_nbegin'), 2)), ne = u16(await readBytes(S('rd_nend'), 2));
    const st = {
        frame: tag, pad, consistent: nb === ne, g: await readState(),
        jk: await readBytes(S('rd_jk'), 51), jh: (await readBytes(S('rd_jh'), 1))[0],
        F5: await readBytes(0xF5, 7), pal: await readBytes(S('_crt0_paletteShadow'), 25),
        zone_want: await readBytes(S('rd_zwant'), 3), zone_cur: await readBytes(S('rd_zcur'), 3),
        hx: (await readBytes(S('rd_hx'), 1))[0], ly: await readBytes(S('rd_ly'), 6), lc: await readBytes(S('rd_lc'), 6),
        sky_cur: (await readBytes(S('sky_cur'), 1))[0], sky_jobs: (await readBytes(S('rd_skyp'), 1))[0],
        mask_top: (await readBytes(S('rd_mask_top'), 1))[0], shadow_mask: (await readBytes(S('shadow_PPUMASK'), 1))[0],
    };
    await colourTables();
    st.emph = nightEmph(st.g);          // D30 model (checked against mask_top in main and in nes_road_gen.py check)
    st.shot = path.join(SHOT_DIR, `s${String(tag).padStart(4, '0')}.png`);
    await callTool('mesen_take_screenshot', { outputFile: st.shot });
    states.push(st);
    const q = await readBytes(S('ds_qn'), 2);
    const msg = await readBytes(S('ds_msg_want'), 3);
    dashStates.push({ frame: tag, shot: st.shot, dash: await readDash(), model: await dashModel(st.g), idle: q[0] === q[1],
        g2F: st.g.g_2F, msg: { want: msg[0], cur: msg[1], next: msg[2] }, sky: st.pal[0], msgcol: st.pal[9], hit: GEN.l1.hit,
        emph: st.emph });
    await writeBytes(S('rd_test_ctl'), [1 | NOCAR]);
    return st;
}

// ---- Stage 5 step 1: driving with real inputs (speed.s).  A = throttle (D17); gear 0-2 stop accelerating at their
//      cap ($0F/$1F/$3F, over-revving): shift up = pad Up alone (fire released, exactly up) for one frame once the
//      42-frame lock is over.  Returns the pad for the next chunk and a chunk length (1 near a shift).
const GEAR_CAP = [0x0F, 0x1F, 0x3F];
// Throttle-only pads (A without a direction) also steer toward the road like the Atari autopilot (atari_re_drive.py
// --dead 3): car x $3F (speed.s _rd_car_x, live since step 1) vs road x ref $26; LEFT lowers $3F, RIGHT raises it.
function drivePad(pad, g) {
    if (!(pad & PAD.A) || (pad & PAD.SEL)) return { pad, n: null };
    if (g.g_1F < 3 && g.g_12 === 0 && g.g_5F >= GEAR_CAP[g.g_1F]) return { pad: PAD.UP, n: 1 };
    let p = pad;
    if (!(pad & (PAD.LEFT | PAD.RIGHT | PAD.UP | PAD.B)) && g.g_3F !== undefined) {
        const d = ((g.g_3F - g.g_26 + 128) & 0xFF) - 128;
        if (d > 3) p |= PAD.LEFT; else if (d < -3) p |= PAD.RIGHT;
    }
    return { pad: p, n: g.g_1F < 3 && g.g_5F >= GEAR_CAP[g.g_1F] - 2 ? 1 : p !== pad ? 2 : null };
}

// Stage 5 step 2 (D33): odd frames now run geometry + projection before _ds_every, so a logic frame's snapshot can
// land after the PPU-frame step boundary: steps return 0, 1 or 2 logic frames.  The probe keeps the last 4 in a ring.
let ringSeen = null;
async function readSnaps() {
    const raw = await readBytes(RING, 4 * SNAP.length + 1);
    const xr = await readBytes(XRING, 4 * XTRA.length);
    const cnt = raw[4 * SNAP.length];
    if (ringSeen === null) { ringSeen = cnt; return []; }
    const d = (cnt - ringSeen) & 0xFF;
    if (d > 4) { ringSeen = cnt; return null; }                      // lost frames: break the segment
    const out = [];
    for (let k = 0; k < d; k++) {
        const slot = (ringSeen + k) % 4, o = {};
        SNAP.forEach((n, i) => { o[n] = raw[slot * SNAP.length + i]; });
        XTRA.forEach((n, i) => { o[n] = xr[slot * XTRA.length + i]; });
        out.push(o);
    }
    ringSeen = cnt;
    return out;
}

async function readSnap() {
    const a = await readBytes(0x07EC, 20), b = await readBytes(0x06F0, 16);
    const v = [...a, ...b], o = {};
    SNAP.forEach((n, i) => { o[n] = v[i]; });
    return o;
}

// Stage 5 step 1 speed rules on the NES vs tools/atari_speed_model.py: one logic frame per step, the probe's snapshot
// at _ds_every_end of each frame -> traces in the re_speed format (atari_re_drive.py --sample-pc A929), checked with
// `atari_speed_model.py check` (one-step: NES state of frame k-1 + inputs of frame k -> 13 bytes of frame k).
const PORTA_NAME = { 0xF: 'centre', 0xE: 'up', 0xD: 'down', 0xB: 'left', 0x7: 'right', 0xA: 'upleft', 0x6: 'upright',
    0x9: 'downleft', 0x5: 'downright' };
const WATCH = SNAP.filter(n => !['nb', 'porta', 'pad'].includes(n)).concat(XTRA);
async function speedRules() {
    const segs = [[]];
    const ev = { shift: [], lock_after_shift: null, gear_after_shift: null, brake0: false, blown: false, dead: false,
        push: false, push_taps: 0, repaired: null, floor: [], floor_hold: 0, offroad_dec_to0: false, max_speed: 0,
        excl: { cap: 0, brake: 0, floor: 0 } };
    // crash / skid window (game state, STAGE5_COLLISION_FORMAT.md): $69 (skid timer) or $11 (contact input hold).  A
    // frame inside it is not a stop, not a cap and not floor evidence; it is counted in ev.excl per check, never dropped
    // silently.  recs: every recorded logic frame of this drive (for the phase counts)
    const inWin = s => s['69'] !== 0 || s['11'] !== 0;
    const recs = [];
    const winCount = from => recs.slice(from).filter(r => r.win).length;
    let last = null, curPad = -1, f = 0;
    const dp = l => (l ? drivePad(PAD.A, { g_1F: l['1F'], g_12: l['12'], g_5F: l['5F'], g_3F: l['3F'], g_26: l['26'] }).pad : PAD.A);
    const sa = l => (l ? drivePad(PAD.A, { g_1F: 3, g_12: 1, g_5F: 0, g_3F: l['3F'], g_26: l['26'] }).pad : PAD.A);   // A + autopilot steering, no shift
    let prev3F = null;
    const brk = () => { if (segs[segs.length - 1].length) segs.push([]); last = null; };
    async function run(n, padFn, until) {                // n logic frames (a PPU-frame step gives 0, 1 or 2)
        let k = 0, guard = 0;
        while (k < n && guard++ < 3 * n + 10) {
            const pad = typeof padFn === 'function' ? padFn(last) : padFn;
            if (pad !== curPad) { await writeBytes(S('rd_test_pad'), [pad]); curPad = pad; }
            await step(1); f++;
            const ss = await readSnaps();
            if (ss === null) { brk(); continue; }
            for (const s of ss) {
                k++;
                if (last && s.nb !== ((last.nb + 1) & 0xFF)) brk();                   // a logic frame not sampled
                const nib = s.porta & 0x0F;
                if (!(nib in PORTA_NAME)) { brk(); last = s; prev3F = s['3F']; continue; }
                // $3F as the speed code saw it = before this frame's _rd_car_x ($B177 runs after $A306): the previous snapshot's
                segs[segs.length - 1].push({ f, in: PORTA_NAME[nib] + ((s.pad & PAD.A) ? '+F' : ''),
                    v: WATCH.map(w => (w === '3F' && prev3F !== null ? prev3F : s[w] ?? 0)) });
                recs.push({ s5F: s['5F'], win: inWin(s) });
                if (!inWin(s)) ev.max_speed = Math.max(ev.max_speed, s['5F']);
                if (last && s['1F'] === last['1F'] + 1 && s['12'] === 0x2A) ev.shift.push([last['1F'], s['1F']]);
                last = s; prev3F = s['3F'];
                if (until && until(s)) return s;
            }
        }
        return last;
    }
    await writeBytes(S('g_23'), [0x29]);                    // full tank (fuel burn follows the real rpm now)
    // Stage 5 step 2: the radar / police are live (traffic.s): a radar triggered in the main drive pulls the car over
    // (police_hold: speed and gear 0 for ~1,000 frames), which would block these scripted speed events.  Police off,
    // radar "done for this leg" ($17 = 1, as after a release $ACA5), so none starts here (host_traffic.ps1 covers them)
    await writeBytes(S('g_15'), [0]); await writeBytes(S('g_16'), [0]); await writeBytes(S('g_17'), [1]);
    if ((SYM.s__HEAP ?? 0) > RING) throw new Error(`RAM end $${SYM.s__HEAP.toString(16)} reaches the snapshot ring $0580`);
    if ((SYM.s__HEAP ?? 0) > XRING) throw new Error(`RAM end $${SYM.s__HEAP.toString(16)} reaches the decision ring $${XRING.toString(16)}`);
    await readSnaps();                                      // ring position now
    brk();
    // brake to 0 (B = stick down, fire released), stay stopped
    const brakeStart = recs.length;
    await run(400, PAD.B, s => s['5F'] === 0 && !inWin(s));
    let s = await run(8, PAD.B);
    ev.brake0 = s['5F'] === 0 && !inWin(s);
    for (let a = 0; a < 3 && !ev.brake0; a++) { s = await run(8, PAD.B, s => s['5F'] === 0 && !inWin(s)); ev.brake0 = s['5F'] === 0 && !inWin(s); }
    ev.excl.brake = winCount(brakeStart);
    // gear 0 to its cap $0F, 20 frames over-revving at the cap; shift (Up alone), Up held in the lock, Up+A in the lock
    await run(200, sa, s => s['5F'] >= 0x0F);
    await run(20, sa);
    s = await run(1, PAD.UP);
    ev.lock_after_shift = s['12']; ev.gear_after_shift = s['1F'];
    await run(8, PAD.UP);
    await run(6, PAD.UP | PAD.A);
    // gear 1 to $1F once the lock is over; Up+A without the lock: rpm forced #$13, over-rev counting
    await run(300, sa, s => s['12'] === 0 && s['5F'] >= 0x1F);
    await run(12, PAD.UP | PAD.A);
    // gears 2 and 3 (drivePad shifts), absolute cap #$78; up-left with fire (no shift); coast; B with A (ignored)
    // the cap is reached on a frame outside a crash / skid window; a crash in the climb restarts the climb (retries)
    const capStart = recs.length;
    for (let a = 0; a < 4 && !recs.slice(capStart).some(r => !r.win && r.s5F >= 0x78); a++)
        await run(900, dp, s => s['5F'] >= 0x78 && !inWin(s));
    ev.excl.cap = winCount(capStart);
    await run(12, sa);
    await run(5, PAD.UP | PAD.LEFT | PAD.A);
    await run(15, 0);
    await run(10, PAD.B | PAD.A);
    await run(10, PAD.DOWN | PAD.A);                    // stick down with fire: ignored (down_fire_ignored)
    // over-rev -> ENGINE BLOWN: brake to 0 (gear 0), Up+A (rpm #$13) for 128+ frames; dead coast, brake to 0 -> push
    await run(400, PAD.B, s => s['5F'] === 0);
    await run(170, PAD.UP | PAD.A, s => (s['19'] & 0x80) !== 0);
    ev.blown = (last['19'] & 0x80) !== 0;
    await run(40, sa);
    ev.dead = (last['1B'] & 0x40) !== 0;
    // dead, fire released, stick centred ON the road: coast_dead ($A860).  Revving in place the car can drift off a
    // curve (then the off-road rule turns the stick into "down": brake path), as it does since the step 2 traffic
    // changed the drive: put it back on the road by poke (car_lateral $29 whose car x $3F, _rd_car_x / $B177, is
    // nearest road x $26), outside the one-step traces (segment break), then 6 frames released.
    {
        const carX = x => {                                  // $B177-$B1CD (tools/atari_traffic_model._car_x)
            const a8 = ((x + 0x81) & 0xFF) >> 4;
            let s = (((x + 0x80) & 0xFF) >> 1) + a8;
            s = ((s & 0xFF) ^ 0xFF) + 0x5D + (s >> 8);
            const a = ((s & 0xFF) + 0x5F) & 0xFF;
            return a < 0x38 ? 0x38 : a >= 0xB8 ? 0xB8 : a;
        };
        const r26 = (await readBytes(S('g_26'), 1))[0];
        let best = 0;
        for (let x = 0; x < 256; x++) if (Math.abs(carX(x) - r26) < Math.abs(carX(best) - r26)) best = x;
        brk();
        await writeBytes(S('g_29'), [best]);
        await run(2, 0);
        brk();
        await run(6, 0);
    }
    await run(200, PAD.B, s => (s['1B'] & 0x80) !== 0);
    ev.push = (last['1B'] & 0x80) !== 0;
    const sp0 = last['5F'];
    for (let k = 0; k < 6; k++) { await run(3, PAD.A); await run(3, 0); }
    ev.push_taps = last['5F'] - sp0;
    await run(40, 0);
    // Engine repair by state poke ($19 = $1B = 0, what the faithful pump's fill ends with).  The SELECT+START placeholder
    // is gone (Stage 5 step 5 part 2): the pump is entered by the car pushed into a station (pump.s), not by a button.
    // Its checks are tests/host_pump.ps1 (host 6502 vs tools/atari_pump_model.py) and tools/nes_pump_trace.mjs (Mesen).
    brk();
    await writeBytes(S('g_19'), [0]); await writeBytes(S('g_1B'), [0]); await step(2); curPad = 0;
    const gr = await readState();
    ev.repaired = { g_19: gr.g_19, g_1B: gr.g_1B, g_23: gr.g_23 };
    // off road by real input (car x $3F: speed.s _rd_car_x): from gear 2 above #$14, steer LEFT with fire held until
    // $25 = $FF, keep LEFT + A (left clamp $38, $27 = 0) -> -2 per gate borrow to the floor #$12/#$13 and held there;
    // fire released -> down to 0; then the autopilot steers back onto the road
    // precondition (gear 2, speed above #$27) retried: a crash or the pump's push state can leave the car in gear 0
    for (let a = 0; a < 3 && !(last && last['1F'] === 2 && last['5F'] >= 0x28); a++) await run(600, dp, s => s['1F'] === 2 && s['5F'] >= 0x28);
    s = await run(400, PAD.LEFT | PAD.A, s => s['25'] === 0xFF);
    for (let a = 0; a < 3 && !(last && last['25'] === 0xFF); a++) s = await run(400, PAD.LEFT | PAD.A, s => s['25'] === 0xFF);
    ev.off_by_steer = { g_25: s['25'], g_3F: s['3F'], g_26: s['26'], g_5F: s['5F'] };
    // the floor is judged on the last 60 frames outside a crash / skid window (the window frames are counted in
    // ev.excl.floor); more off-road holding is run until there are 60 such frames
    const winRec = r => r.v[WATCH.indexOf('69')] !== 0 || r.v[WATCH.indexOf('11')] !== 0;
    // the evidence is 60 CONSECUTIVE frames, each outside a window and off road ($25 = $FF): a crash, or the car
    // drifting back onto the road on a curve, restarts the count; the frames not used are counted in ev.excl
    const offRec = r => r.v[WATCH.indexOf('25')] === 0xFF;
    const floorTail = seg => {
        const out = [];
        for (let i = seg.length - 1; i >= 0 && !winRec(seg[i]) && offRec(seg[i]) && out.length < 60; i--) out.unshift(seg[i]);
        return out;
    };
    const floorOK = t => t.length === 60 && t.every(r => [0x12, 0x13].includes(r.v[WATCH.indexOf('5F')]));
    const offStart = recs.length, holdIdx = segs[segs.length - 1].length;
    s = await run(240, PAD.LEFT | PAD.A);
    for (let a = 0; a < 8 && !floorOK(floorTail(segs[segs.length - 1])); a++)
        s = await run(60, PAD.LEFT | PAD.A);
    const tail = floorTail(segs[segs.length - 1]);
    ev.excl.floor = winCount(offStart);                 // window frames of the whole off-road hold
    ev.excl.floor_road = segs[segs.length - 1].length - holdIdx - tail.length - ev.excl.floor;   // on the road / not yet floor
    ev.floor = [...new Set(tail.map(r => r.v[WATCH.indexOf('5F')]))];
    ev.floor_off = tail.every(r => r.v[WATCH.indexOf('25')] === 0xFF);
    ev.floor_hold = tail.length;
    await run(200, 0, s => s['5F'] === 0 && !inWin(s));
    ev.offroad_dec_to0 = last['5F'] === 0 && !inWin(last);
    s = await run(600, dp, s => s['25'] === 0 && s['5F'] >= 0x10);
    ev.back_on_road = s['25'] === 0 && s['5F'] >= 0x10 && !(s['19'] & 0x80);
    await run(30, dp);
    await writeBytes(S('rd_test_pad'), [0]); curPad = 0;
    // traces -> model check
    const files = [];
    segs.filter(x => x.length > 1).forEach((x, i) => {
        const p = path.join(ROOT, 'build', 'speed_scratch', `nes_speed_seg${i}.json`);
        fs.mkdirSync(path.dirname(p), { recursive: true });
        fs.writeFileSync(p, JSON.stringify({ source: 'tests/nes_smoke.mjs speedRules', sample: '_ds_every_end',
            watch: WATCH.map(w => '$' + w.padStart(4, '0')), frames: x }) + '\n');
        files.push(p);
    });
    let out = '', ok = true;
    try { out = execFileSync('python', ['-I', path.join(ROOT, 'tools', 'atari_speed_model.py'), 'check', ...files], { encoding: 'utf8', maxBuffer: 1 << 26 }); }
    catch (e) { out = String(e.stdout ?? e.message); ok = false; }
    const rep = JSON.parse(fs.readFileSync(path.join(ROOT, 'build', 'speed_scratch', 'check_report.json'), 'utf8'));
    const res = { frames: 0, mismatch: {}, coverage: {}, excluded: {}, steps: f, ok };
    for (const r of Object.values(rep)) {
        res.frames += r.checked;
        for (const [k, v] of Object.entries(r.mismatch)) res.mismatch[k] = (res.mismatch[k] || 0) + v;
        for (const [k, v] of Object.entries(r.coverage)) res.coverage[k] = (res.coverage[k] || 0) + v;
        for (const [k, v] of Object.entries(r.excluded)) res.excluded[k] = (res.excluded[k] || 0) + v;
    }
    return { ev, res };
}

async function main() {
    if (!fs.existsSync(ROM) || !fs.existsSync(NOI)) throw new Error('Build first: ./build.ps1');
    const rom = fs.readFileSync(ROM);
    const mapper = ((rom[6] >> 4) & 0x0f) | (rom[7] & 0xf0);
    check('iNES magic', rom[0] === 0x4e && rom[1] === 0x45 && rom[2] === 0x53 && rom[3] === 0x1a);
    check('mapper 30, CHR-RAM', mapper === 30 && rom[5] === 0, `mapper=${mapper} chr=${rom[5]}`);
    check('vertical mirroring (byte 6 bits 3,0 = %01)', (rom[6] & 0x09) === 0x01, `byte6=0x${rom[6].toString(16)}`);
    check('size matches header (128 KiB PRG: bank 0, skyline banks 1-3, fixed bank 7)', rom.length === 16 + rom[4] * 16384 && rom[4] === 8, `size=${rom.length} prg=${rom[4]}`);
    const gen = GEN;

    fs.mkdirSync(SHOT_DIR, { recursive: true });
    await startMesen();
    const states = [], dashStates = [], mesaCaps = [];
    let probe = null;
    try {
        await loadRom();
        // deterministic start: loadRom lets the ROM run freely for its reset window (83-84 frames, wall-clock), and since
        // Stage 5 step 2 the boot frames already move traffic / RANDOM / rng, so runs differed.  A hard reset, then paused,
        // and a fixed number of stepped frames (the few frames Mesen runs between the reset and the pause still vary).
        // The reset is asynchronous and leaves Mesen RUNNING in real time (the `pause` sent by loadRom is lost), so the
        // boot frames before the first step varied with wall-clock time.  Wait until the reset has happened (frame
        // counter restarted), pause, and confirm the frame counter stands still.  (The 2026-12-05 run-to-run failures
        // were not this but Mesen's rewind hotkey on a game pad: see tests/nes_probe.mjs --preferences.enableRewind.)
        await hardResetPaused();
        await step(90);
        // ---- boot state
        const disp = (await readBytes(S('_oam_valid_display_on'), 1))[0];
        check('display on after init', (disp & 0x40) === 0, `flags=0x${disp.toString(16)}`);
        check('OAM DMA page = $02', (await readBytes(S('_shadow_OAM_base'), 1))[0] === 2);
        const nChr = gen.chr0_tiles * 16;
        const chrRom = romData('rd_chr0', nChr);
        const chr = await readBytes(0, nChr, 'NesChrRam');
        check(`CHR $0000: ${gen.chr0_tiles} road/horizon tiles = ROM data`, eq(chr, chrRom));
        const [g0, g1] = gen.ground_copies;
        const gc = await readBytes(16 * g0, 16 * (g1 - g0 + 1), 'NesChrRam');
        check(`CHR $0000 ${g0}-${g1}: solid-ground copies of tile 0 (double-duty cells)`,
            gc.every((v, i) => v === chrRom[i % 16]));
        const f1 = gen.chr1_first;
        const n1 = g1 - f1 + 1;
        const c1Rom = romData('rd_chr1', 16 * n1);
        const c1 = await readBytes(0x1000 + 16 * f1, 16 * n1, 'NesChrRam');
        const dyn = new Set(gen.dash.vaddr.filter(a => a < 0x2000).map(a => (a - 0x1000) >> 4));
        for (let s = 0; s < 24; s++) dyn.add(gen.idx.msg + s);         // message slots: written by the runtime
        let staticBad = 0;
        for (let k = f1; k <= g1; k++) if (!dyn.has(k) && !eq(c1.slice(16 * (k - f1), 16 * (k - f1 + 1)), c1Rom.slice(16 * (k - f1), 16 * (k - f1 + 1)))) staticBad++;
        check(`CHR $1000 ${f1}-${g1}: static dashboard and hit tiles = ROM data (${dyn.size} runtime tiles skipped)`, staticBad === 0, `${staticBad} differ`);
        const sp = gen.sprites;
        const sRom = romData('rd_spr1', 16 * sp.n), sVram = await readBytes(0x1000 + 16 * sp.first, 16 * sp.n, 'NesChrRam');
        check(`CHR $1000 ${sp.first}-${sp.first + sp.n - 1}: sprite tiles (sprite 0, fuel marker, radar light) = ROM data`, eq(sRom, sVram));
        const low1 = await readBytes(0x1000, 16 * gen.chr0_tiles, 'NesChrRam');
        const inSpr = i => (i >> 4) >= sp.first && (i >> 4) < sp.first + sp.n;   // sprite tiles: pool indices, never shown
        check(`CHR $1000 road/horizon indices blank (top/bottom regions; sprite tiles ${sp.first}-${sp.first + sp.n - 1} excepted)`,
            low1.every((v, i) => v === 0 || inSpr(i)));
        const ntDyn = new Set(gen.dash.nt_dyn);                       // rpm-box blink cells (nametable swaps)
        for (let i = 12 * 32; i < 14 * 32; i++) { ntDyn.add(0x2000 + i); ntDyn.add(0x2400 + i); }   // T12-T13: the mesa set
        for (const [nt, sym] of [[0x2000, 'rd_nt0'], [0x2400, 'rd_nt1']]) {
            const a = romData(sym, 1024), b = await readBytes(nt, 1024, 'NesPpuMemory');
            const bad = a.filter((v, i) => v !== b[i] && !ntDyn.has(nt + i)).length;
            check(`nametable $${nt.toString(16)} = ROM ${sym} (vertical mirroring: two distinct tables; ${ntDyn.size} blink / mesa cells skipped)`, bad === 0, `${bad} differ`);
        }
        const t11 = [...await readBytes(0x2000 + 11 * 32, 32, 'NesPpuMemory'), ...await readBytes(0x2400 + 11 * 32, 32, 'NesPpuMemory')];
        check('D20: T11 = the blank row (sky tile in all 64 cells)', t11.every(v => v === gen.l1.sky_tile));
        const g0b = await readState();
        const mset = SKYGEN.sets[g0b.g_30 - 9];
        const mres = await vramSet(mset);
        check(`D20 boot: mesa set of terrain $${g0b.g_30.toString(16)} in VRAM ($0000 pool ${mset.tiles} tiles, NT T12-T13) = ROM bank ${mset.bank} record`,
            mres.bad === 0 && (await readBytes(S('sky_cur'), 1))[0] === mset.id, `${mres.bad} bytes differ`);
        const oam = await readBytes(0, 4, 'NesSpriteRam');
        const hit = gen.l1.hit;
        const oamWant = [hit.line - hit.pixel_row - 1, gen.sprites.hit, 0x20, hit.screen_x];
        check(`sprite 0 (8x16) at Y=${oamWant[0]} tile ${oamWant[1]} X=${oamWant[3]} (hit on line ${hit.line})`, eq(oam, oamWant), oam.join(','));
        const nt0 = await readBytes(0x2000 + 28 * 32, 64, 'NesPpuMemory');
        check('no label rows: T28-T29 hold the sky tile', nt0.every(v => v === gen.l1.sky_tile));

        // ---- drive under the probe.  Stage 5 step 5 (2026-12-09): the car starts a leg first (startLeg, LA = city 12).  At boot
        //      the map is pending, and while pending the stick (the autopilot steers) picks a destination on every 8th pending
        //      frame: map_select then rewrites the distance $3A:$39, the timer and $32 during the drive tests.
        await writeBytes(S('rd_test_ctl'), [1 | NOCAR]);       // the test pad drives the stick (startLeg needs it)
        const lg0 = await startLeg(12);
        console.log(`INFO  leg start for the drive tests: city_to ${lg0.city}, stick dir $${(lg0.dir ?? 0).toString(16)}`);
        await writeBytes(S('rd_test_pad'), [0]);
        const log = await callTool('mesen_run_lua_script', { code: probeLua(), waitMs: 500, persistent: true });
        if (!/probe armed/.test(log)) throw new Error(`Lua: ${String(log).slice(0, 300)}`);
        const ov0 = (await readBytes(S('rd_overruns'), 1))[0];
        const seen = { speed: new Set(), curve: new Set(), view: new Set(), hz: new Set(), phase: new Set(), hour: new Set(),
            msg: new Set(), fuel: new Set(), radar: new Set(), lowfuel: new Set(), odo: new Set(), excl: 0 };
        // crash / skid window of the speed samples ($69 skid, $11 contact hold): such a sample is not speed evidence;
        // it is counted in seen.excl (reported by the speed cap check), never dropped silently
        const winNow = gg => gg.g_69 !== 0 || gg.g_11 !== 0;
        const script = [   // [frames, pad, captures every n frames]
            [30, 0, 0], [420, PAD.A, 140], [150, PAD.A | PAD.LEFT, 75], [300, PAD.A | PAD.RIGHT, 100], [450, PAD.A, 150],
            [150, PAD.B, 75], [200, PAD.A | PAD.LEFT, 100],
        ];
        // night: SELECT+RIGHT 7 presses (hour $0F -> $08), then drive on
        for (let k = 0; k < 7; k++) script.push([2, PAD.SEL | PAD.RIGHT, 0], [2, PAD.SEL, 0]);
        script.push([600, PAD.A, 150], [200, PAD.A | PAD.RIGHT, 100]);
        // dashboard: fuel -4 x 7 (33 -> 5: low fuel, red marker), radar on, drive; message line +1 x 3 (one capture after each)
        // (Stage 5 step 1: fuel burns at the real rpm: the tank is set to 35 first by poke, 35 -> 7)
        script.push([0, 'fuel35', 0]);
        for (let k = 0; k < 7; k++) script.push([2, PAD.SEL | PAD.DOWN, 0], [2, PAD.SEL, 0]);
        script.push([2, PAD.SEL | PAD.B, 0], [2, PAD.SEL, 0], [240, PAD.A, 60]);
        // SELECT+up = next message line.  'msgup' presses until ds_msg_want moves (2026-12-09: the third press of a plain
        // 2-frame script was lost in two runs, the line went 14 -> 15 -> 0; the retry reads the line back, nothing is faked)
        for (let k = 0; k < 3; k++) script.push([0, 'msgup', 0], [40, PAD.A, 40]);
        script.push([2, PAD.SEL | PAD.B, 0], [2, PAD.SEL, 0], [60, 0, 60]);
        let frame = 0;
        let g = await readState();
        for (const [n, pad, every] of script) {
            if (pad === 'fuel35') { await writeBytes(S('g_23'), [35]); continue; }
            if (pad === 'msgup') {                                  // SELECT+up edge, retried until the message line moves
                const before = (await readBytes(S('ds_msg_want'), 1))[0];
                for (let a = 0; a < 4; a++) {
                    await writeBytes(S('rd_test_pad'), [PAD.SEL | PAD.UP]); await step(3);
                    await writeBytes(S('rd_test_pad'), [PAD.SEL]); await step(3);
                    if ((await readBytes(S('ds_msg_want'), 1))[0] !== before) break;
                }
                console.log(`INFO  SELECT+up: message line ${before} -> ${(await readBytes(S('ds_msg_want'), 1))[0]}`);
                continue;
            }
            let left = n, cur = -1;
            while (left > 0) {
                const d = drivePad(pad, g);                                   // A: shift up at the gear caps
                if (d.pad !== cur) { await writeBytes(S('rd_test_pad'), [d.pad]); cur = d.pad; }
                // chunks end on multiples of 10 (the Stage 4 capture points: multiples of `every` that are also
                // multiples of 10, or the segment end), 1 frame near a shift
                const c = Math.min(left, every || 10, 10 - ((n - left) % 10), d.n ?? 10);
                await step(c);
                left -= c; frame += c;
                g = await readState();
                if (winNow(g)) seen.excl++; else seen.speed.add(g.g_5F);
                seen.curve.add(g.g_5E); seen.view.add(g.g_6D); seen.hz.add(g.g_hzlo * 8 + g.g_07);
                seen.phase.add(g.g_2B >> 4); seen.hour.add(g.g_79); seen.fuel.add(g.g_23); seen.radar.add(g.g_17 >> 7);
                seen.odo.add(g.g_3A * 256 + g.g_39);
                seen.msg.add((await readBytes(S('ds_msg_want'), 1))[0]);
                if (every && (n - left) % every === 0 && ((n - left) % 10 === 0 || left === 0)) {   // two captures: one of each frame parity
                    await capture(frame, cur, states, dashStates);
                    await step(1); frame += 1;
                    await capture(frame, cur, states, dashStates);
                    g = await readState();
                }
            }
        }
        // speed cap of the main drive: throttle (A alone, drivePad shifts) until the speed is #$78 outside a window; a
        // traffic crash restarts the climb, so up to 6 climbs of 600 frames (the samples above are the evidence)
        await writeBytes(S('g_23'), [0x29]);                  // fuel (the dashboard part ran it down): the climb must not stall
        for (let tries = 0; tries < 6 && !seen.speed.has(0x78); tries++) {
            let left = 600, cur = -1;
            while (left > 0 && !seen.speed.has(0x78)) {
                const d = drivePad(PAD.A, g);
                if (d.pad !== cur) { await writeBytes(S('rd_test_pad'), [d.pad]); cur = d.pad; }
                const c = Math.min(left, 10, d.n ?? 10);
                await step(c); left -= c; frame += c;
                g = await readState();
                if (winNow(g)) seen.excl++; else seen.speed.add(g.g_5F);
            }
        }
        // ---- Stage 5 step 1: speed rules on the NES vs the Atari model (one logic frame per step, real inputs)
        const nmiAt = async tag => console.log(`INFO  phase ${tag} at NMI ${u16(await readBytes(MAILBOX + 0xEA, 2))}`);
        await nmiAt('main drive end');
        const spd = await speedRules();
        await nmiAt('speed rules end');
        frame += spd.res.steps + 6;
        // ---- D20 city approach, natural (under the probe: NMI timing with the set upload): 131.0 miles to go, leg-start
        //      horizon (as SELECT+A sets it, without the display-off restart), throttle only (no steering)
        await writeBytes(S('rd_test_ctl'), [3 | NOCAR]);
        await step(2);
        await writeBytes(S('g_3A'), [0x13]); await writeBytes(S('g_39'), [0x10]);
        await writeBytes(S('g_34'), [0]); await writeBytes(S('g_hzhi'), [0x22]); await writeBytes(S('g_hzlo'), [0x67]);
        await writeBytes(S('g_33'), [8]); await writeBytes(S('g_5D'), [0]);
        await writeBytes(S('g_23'), [0x29]);                                 // full tank for the approach (Stage 5)
        // precondition (2026-12-09): the speed rules end blown and at rest in gear 0 (throttle at rest in gears 0-2 blows the
        // engine, dash.s overrev_check; the pump repair is not reached from there). Repaired, 70 mph in gear 3 by poke, as the
        // 25-leg loop does; the approach is then throttle only
        await writeBytes(S('g_19'), [0]); await writeBytes(S('g_1B'), [0]); await writeBytes(S('g_12'), [0]);
        await writeBytes(S('g_5F'), [0x46]); await writeBytes(S('g_1F'), [3]);
        await writeBytes(S('rd_test_pad'), [PAD.A]);
        await writeBytes(S('rd_test_ctl'), [1 | NOCAR]);
        let apad = PAD.A;
        const ev = { near: null, switch: null, upload_done: null, rise: {}, top: null, arrival: null };
        const apr = { colours_bad: 0, colours_checked: 0, blank_bad: 0, hz_log: [] };
        let last33 = 8, lastCap = frame, fa = 0;
        const cityA = (await readState()).g_3D;
        while (fa < 6000) {
            const g = await readState();
            const near = (g.g_34 & 0x80) !== 0;
            const fine = near && (g.g_hzhi >= 0x24 ? (ev.upload_done === null || g.g_33 !== last33) : (g.g_hzhi === 0x20 && g.g_hzlo < 0x40));
            const d = drivePad(PAD.A, g);                                    // throttle, shift up at the caps
            if (d.pad !== apad) { await writeBytes(S('rd_test_pad'), [d.pad]); apad = d.pad; }
            const n = fine || d.n ? 1 : 5;
            await step(n); fa += n; frame += n;
            const h = await readState();
            const jobs = (await readBytes(S('sky_jobs'), 1))[0];
            if ((h.g_34 & 0x80) && ev.near === null) ev.near = fa;
            if (h.g_hzhi >= 0x24 && ev.switch === null) ev.switch = fa;
            const curS = (await readBytes(S('sky_cur'), 1))[0];
            if (ev.switch !== null && ev.upload_done === null && jobs === 0 && curS === SKYGEN.set_sky0 + cityA) ev.upload_done = fa;
            if (ev.switch !== null && ev.upload_done === null) {             // uploading: every horizon line blank
                const nb = u16(await readBytes(S('rd_nbegin'), 2)), ne = u16(await readBytes(S('rd_nend'), 2));
                const skyp = (await readBytes(S('rd_skyp'), 1))[0], hx = (await readBytes(S('rd_hx'), 1))[0];
                if (nb === ne && skyp) { apr.blank_checked = (apr.blank_checked || 0) + 1; if (hx !== 0) apr.blank_bad++; }
            }
            if (h.g_33 !== last33) { ev.rise[h.g_33] = fa; last33 = h.g_33; await capture(frame, PAD.A, states, dashStates); lastCap = frame; }
            const want = await cityColours(h);
            if (want) {
                const pal = await readBytes(S('_crt0_paletteShadow'), 4);
                apr.colours_checked++;
                if (pal[1] !== want[0] || pal[2] !== want[1] || pal[3] !== want[2]) apr.colours_bad++;
            }
            if (fa % 50 < n) apr.hz_log.push([fa, h.g_hzhi, h.g_hzlo, h.g_07, h.g_33, h.g_34, jobs]);
            if (frame - lastCap >= 150) { await capture(frame, PAD.A, states, dashStates); lastCap = frame; }
            if (h.g_5D) { ev.arrival = fa; break; }
            if (h.g_33 === 2 && (h.g_hzhi > 0x27 || (h.g_hzhi === 0x27 && h.g_hzlo >= 0x56))) {
                if (ev.top === null) ev.top = fa;
                if (fa - ev.top >= 20) { await capture(frame, PAD.A, states, dashStates); break; }
            }
        }
        await nmiAt('approach end');
        await writeBytes(S('rd_test_pad'), [0]);
        await step(4); frame += 4;
        probe = await readProbe();
        {
            if ((SYM.s__HEAP ?? 0) > ENDBOX) throw new Error(`RAM end $${SYM.s__HEAP.toString(16)} reaches the probe box $05F0`);
            const b = await readBytes(ENDBOX, 16), w = k => u16(b, 2 * k);
            probe.logic_end_parity = { even: { end_a_max: w(0), end_b_max: w(1), frames_ending_in_a: w(2) },
                odd: { end_a_max: w(4), end_b_max: w(5), frames_ending_in_a: w(6) } };
            probe.sky_pending = { frames: w(3), not_blank: w(7) };
        }
        console.log(`INFO  longest NMI above 2,153 cycles: ${JSON.stringify(probe.nmi_long)}`);
        probe.overruns = ((await readBytes(S('rd_overruns'), 1))[0] - ov0) & 0xff;
        probe.skipped_builds = (await readBytes(S('ds_skipped'), 1))[0];
        probe.frames_stepped = frame;
        probe.captures = states.length;
        const p = probe, k = p.counters;
        const fmt = o => `${o.min}-${o.max}`;
        check('one NMI per band, every frame', Math.abs(p.nmis - p.frames_band) <= 1, `nmis=${p.nmis} bands=${p.frames_band}`);
        check('OAM DMA exactly once per frame', p.dma.min === 1 && p.dma.max === 1, fmt(p.dma));
        check('frame = 29,780 +-6 cycles (NMI latency jitter)', p.frame.min >= 29774 && p.frame.max <= 29786, fmt(p.frame));
        check(`sprite-0 hit on line ${hit.line} every frame`, p.hit_sl.min === hit.line && p.hit_sl.max === hit.line, `${fmt(p.hit_sl)} dot ${fmt(p.hit_dot)}`);
        check('115 X writes and 115 v<-t writes per band (115 lines)', p.x_count.min === 115 && p.x_count.max === 115 &&
            p.vt_count.min === 115 && p.vt_count.max === 115, `${fmt(p.x_count)} / ${fmt(p.vt_count)}`);
        check('every band X write after the visible line (dot >= 257)', p.x_dot.min >= 257 && p.x_dot.max <= 320, fmt(p.x_dot));
        check('every band v<-t write in hblank (dots 257-320)', p.vt_dot.min >= 257 && p.vt_dot.max <= 320, fmt(p.vt_dot));
        check('kernel constant length (hit -> done)', p.band.max - p.band.min <= 1, fmt(p.band));
        // L1: rendering off/on only in hblank (no tearing): off at dot >= 257 of 59 / 177, on at dots 257-320 of 60 / 178
        check('L1 line 59: rendering off in hblank (dot >= 257)', p.off59_dot.min >= 257, fmt(p.off59_dot));
        check('L1 line 60: rendering on in hblank (dots 257-320): line 61 starts clean', p.on60_dot.min >= 257 && p.on60_dot.max <= 320, fmt(p.on60_dot));
        check('L1 line 177: rendering off in hblank (dot >= 257)', p.off177_dot.min >= 257, fmt(p.off177_dot));
        check('L1 line 178: rendering on in hblank (dots 257-320): line 179 = dashboard row 0', p.on178_dot.min >= 257 && p.on178_dot.max <= 320, fmt(p.on178_dot));
        check('4 mid-frame $2001 writes per frame, none elsewhere', p.w2001_count.min === 4 && p.w2001_count.max === 4 && k.w2001_other === 0,
            `${fmt(p.w2001_count)}, other ${k.w2001_other}`);
        check('palette at line 179 = dashboard palettes (black backdrop, P0-P2 on BG1-BG3) every frame', k.pal179_bad === 0, `${k.pal179_bad} bad frames`);
        check('palette at line 63 = band shadow, $3F0B restored to the road colour, every frame', k.pal63_bad === 0, `${k.pal63_bad} bad frames, first at probe frame ${probe.pal63_first_frame} (diagnose: tests/nes_pal_odd_probe.mjs, changed late write to the band slots)`);
        check('message colour above line 59 = Atari COLPF0 (frame counter) every frame', k.msgcol_bad === 0, `${k.msgcol_bad} bad frames`);
        check('message colour cycles (>= 24 distinct NES colours seen)', k.msgcol_distinct >= 24, `${k.msgcol_distinct}`);
        check('needle steps = Atari rule ($BB21 rpm +-1 to target, $BB5C mph one step the short way) on every update',
            k.steps > 1000 && k.rpm_bad === 0 && k.mph_bad === 0, `${k.steps} updates, rpm ${k.rpm_bad} / mph ${k.mph_bad} differ`);
        check('needles drawn on alternate builds (D21 15 Hz): drawn = current position, every 4 frames',
            k.draw_bad === 0 && p.rpm_gap.min === 4 && p.mph_gap.min === 4 && p.rpm_gap.max <= 4 + 2 * probe.skipped_builds && p.mph_gap.max <= 4 + 2 * probe.skipped_builds,
            `bad ${k.draw_bad}; gaps rpm ${fmt(p.rpm_gap)}, mph ${fmt(p.mph_gap)} frames; ${k.builds} builds, ${probe.skipped_builds} skipped (queue busy); logic frames`);
        check('rpm box blink only in frame-bit-1-clear frames ($A8E3), and seen', k.blink_bad === 0 && k.blink_off > 0, `${k.blink_off} hidden frames`);
        check('NMI drains <= 12 stripes and ends before the pre-render line (scanlines 241-260)', p.nmi_stripes.max <= 12 && p.nmi_end_sl.max <= 260 && p.nmi_end_sl.min >= 241,
            `stripes ${fmt(p.nmi_stripes)}, end scanline ${fmt(p.nmi_end_sl)}, NMI ${fmt(p.nmi)} (with stripes ${fmt(p.nmi_dash)}, with a set upload ${fmt(p.nmi_sky)})`);
        // even frames run past the NMI into window A (as the Atari's logic spans both windows); the overrun guard
        // (rd_wait) then returns at once.  Needed: done before the hit line, so the kernel never misses it.
        check('logic always done before the sprite-0 line (window B or early window A)', p.logic_end_b.max <= 261 &&
            (p.logic_end_a.max === 0 || p.logic_end_a.max < hit.line), `end scanlines B ${fmt(p.logic_end_b)}, A ${p.logic_end_a.min > p.logic_end_a.max ? 'none' : fmt(p.logic_end_a)}, overrun frames ${p.overruns}`);
        check('both frame parities ran', p.even_frames > 100 && p.odd_frames > 100, `${p.even_frames}/${p.odd_frames}`);
        check('speed moved 0 -> absolute cap #$78 -> down (A + Up shifts / B)', seen.speed.has(0) && Math.max(...seen.speed) === 0x78 && seen.speed.size > 20, `${seen.speed.size} values, max ${Math.max(...seen.speed)}; excluded in crash/skid window: ${seen.excl} samples`);
        // ---- Stage 5 step 1 speed rules (speedRules above)
        {
            const { ev, res } = spd, mm = Object.values(res.mismatch).reduce((a, b) => a + b, 0), cv = res.coverage;
            check(`speed rules: NES = Atari model (atari_speed_model.py check, 13 bytes) on ${res.frames} logic frames`,
                res.frames > 900 && mm === 0 && Object.keys(res.mismatch).length === 16,
                `mismatches ${JSON.stringify(res.mismatch)}, excluded ${JSON.stringify(res.excluded)}`);
            const need = ['shift_to1', 'shift_to2', 'shift_to3', 'lock', 'lock_up', 'lock_up_fire', 'up_fire_rev', 'up_diag_noshift',
                'accel0', 'cap0', 'abs_cap', 'coast', 'brake', 'brake_at0', 'down_fire_ignored', 'overrev_inc', 'engine_blown',
                'overrev_gear3_immune', 'overrev_reset', 'dead_moving', 'dead_dec', 'coast_dead', 'dead_stopped', 'push', 'push_tap',
                'push_decay', 'offroad', 'off_fire_above', 'off_dec2_fire', 'off_fire_floor', 'off_gate_skip', 'off_dec2'];
            const miss = need.filter(t => !cv[t]);
            check(`speed rules: every visible rule exercised on the NES (${need.length} model branches)`, miss.length === 0,
                miss.length ? `missing ${miss.join(', ')}` : need.map(t => `${t} ${cv[t]}`).join(', '));
            check('speed rules: gear shift with lock (Up alone: gear +1, lock #$2A), gears 0->1->2->3',
                ev.gear_after_shift === 1 && ev.lock_after_shift === 0x2A && ev.shift.some(s => s[1] === 2) && ev.shift.some(s => s[1] === 3),
                `first shift gear ${ev.gear_after_shift} lock $${(ev.lock_after_shift ?? 0).toString(16)}; shifts ${JSON.stringify(ev.shift)}`);
            check('speed rules: B brakes to 0; absolute cap reached', ev.brake0 && ev.max_speed === 0x78,
                `max $${ev.max_speed.toString(16)}; brake0 ${ev.brake0}; excluded in window: cap ${ev.excl.cap}, brake ${ev.excl.brake}, floor ${ev.excl.floor}`);
            check('speed rules: over-rev -> ENGINE BLOWN ($19 = $80) -> dead coast -> push state; push taps', ev.blown && ev.dead && ev.push && ev.push_taps >= 4,
                `blown ${ev.blown} dead ${ev.dead} push ${ev.push} taps +${ev.push_taps}`);
            // (the old "PLACEHOLDER pump (SELECT+START) clears $19 and $1B" check is removed: the placeholder is gone; the
            //  repair above is a poke, so that check would only test the poke. The pump's own checks: tests/host_pump.ps1)
            check('speed rules: steering off the road (real input, car x $3F live) sets $25 = $FF; with A held the speed slows to and holds the #$12/#$13 floor; released: down to 0; autopilot back on the road',
                ev.off_by_steer && ev.off_by_steer.g_25 === 0xFF && ev.floor_off && ev.floor.length === 1 && [0x12, 0x13].includes(ev.floor[0]) &&
                ev.floor_hold >= 60 && ev.offroad_dec_to0 && ev.back_on_road,
                `off road at ${JSON.stringify(ev.off_by_steer)}; floor ${ev.floor.map(x => '$' + x.toString(16))} over the last ${ev.floor_hold} frames outside a window (all off road ${ev.floor_off}; excluded: window ${ev.excl.floor}, on road / before the floor ${ev.excl.floor_road}), to 0 ${ev.offroad_dec_to0}, back ${ev.back_on_road}`);
            probe.speed_rules = { ev, res };
        }
        console.log(`INFO  logic frames at speed #$78: ${k.frames_78} (even ${fmt(p.logic_even_78)}, odd ${fmt(p.logic_odd_78)} cycles); ` +
            `_rd_speed ${fmt(p.speed)} cycles; overrun frames ${k.overrun_n} of ${p.even_frames + p.odd_frames} (${(100 * k.overrun_n / Math.max(1, p.even_frames + p.odd_frames)).toFixed(1)}%)`);
        check('road curve state stepped', seen.curve.size >= 4, `${seen.curve.size} values of $5E`);
        check('view x and horizon moved (steering/curves)', seen.view.size >= 8 && seen.hz.size >= 8, `$6D ${seen.view.size}, horizon ${seen.hz.size}`);
        check('marking phase cycled through all 16 variants', seen.phase.size === 16, `${seen.phase.size}`);
        check('hour changed by SELECT+RIGHT to night ($79 = 8)', seen.hour.has(8), [...seen.hour].join(','));
        check('dashboard inputs moved: odometer, fuel (low), radar on/off, 4 message lines',
            seen.odo.size > 20 && Math.min(...seen.fuel) < 8 && seen.radar.size === 2 && seen.msg.size === 4,
            `odometer ${seen.odo.size} values, fuel min ${Math.min(...seen.fuel)}, radar ${[...seen.radar]}, msg ${[...seen.msg]}`);
        check('captures consistent (logic not mid-frame)', states.every(s => s.consistent), `${states.length} captures`);
        // dashboard values vs the Atari formulas (frozen state), queue idle
        const keys = ['rpm', 'mph', 'lowfuel', 'rpm0', 'rpm1', 'timer0', 'timer1', 'timer2', 'timer3', 'mph0', 'mph1', 'mph2',
            'odo0', 'odo1', 'odo2', 'odo3', 'fuel', 'radar'];
        const parity = (await readBytes(S('ds_parity'), 1))[0];
        const every = ['rpm0', 'rpm1', 'lowfuel', 'fuel', 'radar'];    // per frame on the Atari; the rest on dashboard frames
        const dBad = dashStates.filter(d => !d.idle || (((d.g2F & 0x80) === parity) ? keys : every).some(n => d.dash[n] !== d.model[n]));
        const nFull = dashStates.filter(d => (d.g2F & 0x80) === parity).length;
        check(`dashboard values = spec 5j formulas on ${dashStates.length} frozen states (${nFull} after a dashboard frame: digits, odometer, needles; all: rpm digits, low fuel, fuel, radar)`,
            dBad.length === 0, dBad.length ? JSON.stringify(dBad[0]).slice(0, 400) : '');
        // ---- D20 natural approach results
        const cityAset = SKYGEN.sets[SKYGEN.set_sky0 + cityA];
        const vA = await vramSet(cityAset);
        check(`D20 approach (${cityAset.name}): city near, drift to the switch, skyline upload, rise 8->6->4->2, top LMS >= $2756`,
            ev.near !== null && ev.switch !== null && ev.upload_done !== null && ev.rise[6] && ev.rise[4] && ev.rise[2] && ev.top !== null,
            JSON.stringify(ev));
        check(`D20 approach: skyline set in VRAM = ROM record (${vA.bytes} bytes)`, vA.bad === 0, `${vA.bad} differ`);
        // (Stage 5 step 2: counted by the probe at every logic frame's end; the old sample after a PPU-frame step needed the
        //  logic idle there, which D33 frames rarely are)
        check(`D20 approach: every horizon line blank while the set uploads (hx = 0 on every logic frame that ended with the set pending; ${p.sky_pending.frames} frames up to the approach end)`,
            p.sky_pending.not_blank === 0 && p.sky_pending.frames > 5, `${p.sky_pending.not_blank} frames not blank; old step-boundary samples ${apr.blank_checked || 0}`);
        check(`D20 approach: horizon colours = the city's (VBI $BE72) on every frame with $33 != 8 (${apr.colours_checked} frames)`,
            apr.colours_checked > 20 && apr.colours_bad === 0, `${apr.colours_bad} bad`);
        if (ev.switch !== null && ev.upload_done !== null)
            check(`D20 approach: upload done before the first rise step (switch +${ev.upload_done - ev.switch} frames, rise +${(ev.rise[6] ?? 1e9) - ev.switch})`,
                ev.upload_done <= (ev.rise[6] ?? 1e9), '');
        probe.city = { events: ev, colours_checked: apr.colours_checked, hz_log: apr.hz_log };

        // ---- D20 every destination: SELECT+A (next city, leg restart: mesa set with the display off), START (jump to the
        //      end of the drift), upload through the NMI; VRAM = ROM record; colours day / night / fog by poke ($33 = 2)
        const perCity = [], fogCaps = [], groundCaps = [], groundBad = [];
        let mesaBad = 0, colBad = 0, upMax = 0, upBad = 0, legStart = null;
        const legCities = [];
        // precondition (2026-12-09): repaired before the first leg start (the shift-lock check needs a car that is not dead)
        await writeBytes(S('g_19'), [0]); await writeBytes(S('g_1B'), [0]);
        for (let k = 0; k < 25; k++) {
            const leg = await startLeg(k);                   // origin city k (test mailbox $3C), stick picks, SELECT+A starts
            legCities.push(`${k}->${leg.city}`);
            if (leg.city === null) console.log(`INFO  origin ${k}: no stick direction picked a destination`);
            let g = await readState();
            const ms = await vramSet(SKYGEN.sets[g.g_30 - 9]);
            if (ms.bad) mesaBad++;
            if (k === 0) legStart = { g_5F: g.g_5F, g_1F: g.g_1F, g_12: g.g_12, g_1C: g.g_1C, g_15: g.g_15, g_69: g.g_69 };
            await writeBytes(S('rd_test_pad'), [PAD.START]); await step(1);
            // the leg start stopped the car (sub_8000): 70 mph in gear 3 by poke, coasting (no drag: speed held),
            // as the Stage 4 placeholder drove it; full tank
            await writeBytes(S('g_5F'), [0x46]); await writeBytes(S('g_1F'), [3]); await writeBytes(S('g_23'), [0x29]);
            await writeBytes(S('rd_test_pad'), [0]);
            let f = 0, cur = -1, jobs = 1, upAt = null, riseAt = null, swAt = null;
            const want = SKYGEN.set_sky0 + g.g_3D;
            let cpad = 0;
            while (f < 300) {
                // coasting at 70 mph: autopilot steering only (curves push the car since $3F is live, step 1)
                const xy = await readBytes(S('g_3F'), 1), rx = await readBytes(S('g_26'), 1);
                const dd = ((xy[0] - rx[0] + 128) & 0xFF) - 128;
                const np = dd > 3 ? PAD.LEFT : dd < -3 ? PAD.RIGHT : 0;
                if (np !== cpad) { await writeBytes(S('rd_test_pad'), [np]); cpad = np; }
                await step(1); f++;
                cur = (await readBytes(S('sky_cur'), 1))[0]; jobs = (await readBytes(S('sky_jobs'), 1))[0];
                if (swAt === null && (await readBytes(S('g_hzhi'), 1))[0] >= 0x24) swAt = f;
                if (upAt === null && cur === want && jobs === 0) upAt = f;
                if (riseAt === null && (await readBytes(S('g_33'), 1))[0] !== 8) riseAt = f;
                if (upAt !== null && riseAt !== null) break;
            }
            const hidden = (upAt !== null && riseAt !== null) ? Math.max(0, upAt - riseAt) : null;
            const s = SKYGEN.sets[want];
            const vs = await vramSet(s);
            if (vs.bad || cur !== want || upAt === null) upBad++;
            upMax = Math.max(upMax, (upAt ?? 999) - (swAt ?? 0));
            // D29: the first fog leg (terrain $0E), driving at 70 mph: frozen states (both parities) at day hour $0F and
            //      night hour 8 for the road model check (ground / road / zone colours through the fog grey ladder)
            if (g.g_30 === 0x0E && !fogCaps.length) {
                const hz = (await readBytes(S('g_79'), 1))[0];
                for (const hour of [0x0F, 0x08]) {
                    await writeBytes(S('g_79'), [hour]); await step(6);
                    for (let p = 0; p < 2; p++) {
                        const st = await capture(9000 + hour * 2 + p, cpad, states, dashStates);
                        fogCaps.push({ hour, g42: st.g.g_42, ground: st.pal[4], road: st.pal[6], road2: st.pal[12],
                            zones: [st.pal[5], st.pal[8], st.pal[11]], mask: st.mask_top, shadow_mask: st.shadow_mask });
                        await step(1);
                    }
                }
                await writeBytes(S('g_79'), [hz]); await step(2);
            }
            // colours by poke: rise state, day hour / night hour 8 / fog terrain $0E
            await writeBytes(S('rd_test_pad'), [0]);
            const h0 = (await readState());
            const cols = [];
            // (+ fog at night hour 8: D30 fog skips the hour, no emphasis)
            for (const [hour, terr] of [[0x0F, h0.g_30], [0x08, h0.g_30], [0x0F, 0x0E], [0x08, 0x0E]]) {
                await writeBytes(S('g_33'), [2]); await writeBytes(S('g_79'), [hour]); await writeBytes(S('g_30'), [terr]);
                await step(2);
                const gg = await readState();
                const w = await cityColours(gg);
                const pal = await readBytes(S('_crt0_paletteShadow'), 13);
                const ok = w && pal[1] === w[0] && pal[2] === w[1] && pal[3] === w[2];
                if (!ok) colBad++;
                cols.push({ hour, terr, g42: gg.g_42, want: w, got: [pal[1], pal[2], pal[3]] });
                // D31 ground (BG1-BG3 slot 1) and D30 mask on the same poked state
                await colourTables();
                const fog = gg.g_30 === 0x0E, gw = groundN(gg.g_42, fog), emph = nightEmph(gg);
                const mt = (await readBytes(S('rd_mask_top'), 1))[0], sm = (await readBytes(S('shadow_PPUMASK'), 1))[0];
                const gc = { city: g.g_3D, hour, terr: gg.g_30, g42: gg.g_42, want: gw, got: [pal[4], pal[7], pal[10]],
                    mask: mt, mask_want: sm | emph, emph };
                groundCaps.push(gc);
                if (gc.got.some(v => v !== gw) || mt !== (sm | emph)) groundBad.push(gc);
            }
            await writeBytes(S('g_30'), [h0.g_30]); await writeBytes(S('g_79'), [h0.g_79]); await writeBytes(S('g_33'), [8]);
            perCity.push({ city: g.g_3D, name: s.name, terrain: g.g_30, upload_frames: upAt - swAt, rise_frames: riseAt - swAt, hidden, vram_bad: vs.bad, cols });
        }
        check('D20 SELECT+A: mesa set restored in VRAM on every leg restart (25)', mesaBad === 0, `${mesaBad} bad`);
        console.log(`INFO  legs origin->destination (stick-picked, 25 origins): ${legCities.join(' ')}`);
    check(`D20 all 25 legs (origin cities): START -> skyline set uploaded by the NMI = ROM record (max ${upMax} frames after the switch)`,
            upBad === 0 && perCity.length === 25, `${upBad} bad`);
        check('D20 all 25 destinations: skyline colours day / night / fog = static tables (by poke, $33 = 2)', colBad === 0,
            colBad ? JSON.stringify(perCity.find(c => c.cols.some(x => !x.want || x.got.join() !== x.want.join()))).slice(0, 400) : '');
        check(`D29 fog leg driving, hour $0F and 8 (${fogCaps.length} captures): ground / road grey $2D (fog ladder), not black`,
            fogCaps.length === 4 && fogCaps.every(c => c.g42 === 0x02 && c.ground === 0x2D && c.road === 0x2D && c.road2 === 0x2D),
            JSON.stringify(fogCaps));
        console.log(`INFO  D29 fog zone colours (zones far/mid/near): ${fogCaps.map(c => `h${c.hour} ${c.zones.map(x => '$' + x.toString(16).padStart(2, '0')).join('/')}`).join(', ')}`);
        probe.fog_d29 = fogCaps;
        // ---- D30 / D31 on the poked per-city states (day $0F / night 8 / fog $0F / fog 8 on all 25 destinations)
        {
            const src = ladderInSource();
            check('D31 ladder in src/nes/road_live.s (rd_gnd_a / rd_gnd_n) = the D31 decision ($14->$18 $E2->$19 $C0->$0A $E0->$07)',
                src.ok, JSON.stringify(src));
            const day = groundCaps.filter(c => c.terr !== 0x0E && !c.emph);
            const hit = new Set(day.filter(c => GROUND_LADDER.has(c.g42)).map(c => c.g42));
            check(`D31 ground colour (BG1-BG3 slot 1) = ladder / road map on ${groundCaps.length} poked states (all 25 destinations x day, night, fog day, fog night); all 4 ladder entries hit by day, day ground never black`,
                groundBad.length === 0 && groundCaps.length === 100 && hit.size === 4 && day.every(c => c.got[0] !== 0x0F),
                `${groundBad.length} bad ${groundBad.length ? JSON.stringify(groundBad[0]) : ''}; ladder by day: ${[...hit].map(v => '$' + v.toString(16)).join(' ')}; ` +
                `day grounds ${[...new Set(day.map(c => c.got[0]))].map(v => '$' + v.toString(16).padStart(2, '0')).join(' ')}`);
            const nN = groundCaps.filter(c => c.emph).length;
            check(`D30 _rd_mask_top = _shadow_PPUMASK | $E0 exactly at night (not fog, tab $90FE[$79] = 0) on the poked states (${nN} night = every hour-8 non-fog case, ${groundCaps.length - nN} day / fog)`,
                groundCaps.every(c => c.mask === c.mask_want) && nN > 0 && nN === groundCaps.filter(c => c.hour === 0x08 && c.terr !== 0x0E).length && groundCaps.length - nN > 0,
                JSON.stringify(groundCaps.find(c => c.mask !== c.mask_want) || {}));
            check('D30 fog leg driving at night hour 8: no emphasis (fog skips the hour)', fogCaps.length === 4 &&
                fogCaps.every(c => c.mask === c.shadow_mask && (c.mask & NIGHT_EMPH) === 0), JSON.stringify(fogCaps.map(c => [c.hour, c.mask])));
            const sN = states.filter(s => s.emph).length;
            check(`D30 frozen captures: _rd_mask_top = model on all ${states.length} (${sN} night, ${states.length - sN} day)`,
                states.every(s => s.mask_top === (s.shadow_mask | s.emph)) && sN > 10 && states.length - sN > 10,
                JSON.stringify(states.filter(s => s.mask_top !== (s.shadow_mask | s.emph)).map(s => [s.frame, s.mask_top, s.shadow_mask, s.emph]).slice(0, 5)));
        }
        const terrs = new Set(perCity.map(c => c.terrain));
        check(`D20 SELECT+A reaches every leg terrain ($09-$0E: mesa sets checked above): ${[...terrs].map(t => '$' + t.toString(16)).join(' ')}`, terrs.size === 6);
        const hid = perCity.filter(c => c.hidden).map(c => `${c.name} ${c.hidden}`);
        check('Stage 5 leg start (SELECT+A, sub_8000 / $BA3D): speed 0, gear 0, shift lock #$10 counting down, $1C $15 $69 = 0',
            legStart && legStart.g_5F === 0 && legStart.g_1F === 0 && legStart.g_12 > 0 && legStart.g_12 < 0x10 && legStart.g_1C === 0 && legStart.g_15 === 0 && legStart.g_69 === 0,
            JSON.stringify(legStart));
        console.log(`INFO  D20 START: frames after the switch to the first rise step / to the upload done (70 mph by poke, coasting): rise ${Math.min(...perCity.map(c => c.rise_frames ?? 999))}-${Math.max(...perCity.map(c => c.rise_frames ?? 0))}, ` +
            `upload ${Math.min(...perCity.map(c => c.upload_frames ?? 999))}-${upMax}; art hidden (rise before upload done): ${hid.length ? hid.join(', ') : 'none'}`);
        probe.per_city = perCity.map(c => ({ city: c.city, terrain: c.terrain, upload_frames: c.upload_frames, rise_frames: c.rise_frames, hidden: c.hidden }));
        // ---- D20 mesa horizon per leg terrain, day (hour $0F) / night (hour 8; $0D = snow night, $0E = fog): screenshots
        //      for tools/nes_skyline_gen.py shots (Atari model render of lines 70-82 in the DLI/VBI model colours)
        const seenT = new Set();
        for (let k = 0; k < 25 && seenT.size < 6; k++) {
            await startLeg(k); await step(2);
            const t = (await readState()).g_30;
            if (seenT.has(t)) continue;
            seenT.add(t);
            for (const hour of [0x0F, 0x08]) {
                await writeBytes(S('g_79'), [hour]); await step(8);
                await writeBytes(S('rd_test_ctl'), [3 | NOCAR]); await step(4);
                const shot = path.join(SHOT_DIR, `mesa_t${t.toString(16)}_h${hour}.png`);
                await callTool('mesen_take_screenshot', { outputFile: shot });
                mesaCaps.push({ shot, g: await readState() });
                await writeBytes(S('rd_test_ctl'), [1 | NOCAR]);
            }
        }
        // ---- D30 PPUMASK writes over the whole run (Lua probe, every write compared with _rd_mask_top at write time)
        {
            const b = await readBytes(MASKBOX, 10);
            const mw = { nmi: b[0], w59: b[1], w60: b[2], w177: b[3], w178: b[4], model: b[5], night: u16(b, 6), day: u16(b, 8) };
            check('D30 PPUMASK writes on every frame: NMI = _rd_mask_top (0 with the display off), line 59 off = mask & $E0, line 60 on = mask, ' +
                'line 177 off = 0, line 178 on = plain _shadow_PPUMASK; mask = model after rd_night_mask (_rd_pal_end); night and day frames both seen',
                mw.nmi + mw.w59 + mw.w60 + mw.w177 + mw.w178 + mw.model === 0 && mw.night > 100 && mw.day > 100, JSON.stringify(mw));
            p.ppumask_d30 = mw;
        }
        // ---- car-ON phase (2026-12-06): every check above runs with NOCAR; the road-drift blocker (a _BSS temp used as a
        //      zero-page operand clobbered the road geometry $A0:$A1) only showed with the car sprite ON.  Throttle + auto
        //      steer for 500 frames with the car on: the road top x ($7C) must not jump between consecutive frames.
        {
            await writeBytes(S('rd_test_ctl'), [1]);
            await writeBytes(S('rd_test_pad'), [PAD.A]);
            let prev = null, worst = 0, jumps = 0;
            for (let f = 0; f < 500; f++) {
                const g = await readState();
                const x = (await readBytes(0x7C, 1))[0];
                if (f >= 20) {
                    if (prev !== null) { const d = Math.abs(((x - prev + 128) & 255) - 128); worst = Math.max(worst, d); if (d >= 20) jumps++; }
                    prev = x;
                }
                const dp = drivePad(PAD.A, g);
                await writeBytes(S('rd_test_pad'), [dp.pad]);
                await step(1);
            }
            await writeBytes(S('rd_test_pad'), [0]);
            check('car-ON drive (500 frames, throttle + auto steer): road top x ($7C) steady between consecutive frames (road-drift regression)',
                jumps === 0, `${jumps} jumps >= 20, worst ${worst}`);
        }
        {
            const e = p.logic_end_parity;      // read with the probe (before the per-city leg restarts, display off)
            console.log(`INFO  logic end per parity (scanline; window A = after the NMI, deadline hit line ${hit.line}): ` + JSON.stringify(e));
            check('logic ends before the sprite-0 line on both parities (main drive, speed rules, approach)',
                e.even.end_a_max < hit.line && e.odd.end_a_max < hit.line, JSON.stringify(e));
        }
        console.log('probe', JSON.stringify(p));
    } finally {
        stopMesen();
    }
    const statesFile = path.join(ROOT, 'tests', 'data', 'nes_stage4_states.json');
    const dashFile = path.join(ROOT, 'tests', 'data', 'nes_stage4_dash.json');
    fs.writeFileSync(statesFile, JSON.stringify(states) + '\n');
    fs.writeFileSync(dashFile, JSON.stringify(dashStates) + '\n');
    fs.writeFileSync(path.join(ROOT, 'tests', 'data', 'nes_stage4_probe.json'), JSON.stringify(probe, null, 1) + '\n');
    // ---- model checks (python)
    const road = pyJson([path.join(ROOT, 'tools', 'nes_road_gen.py'), 'check', statesFile]);
    const res = road.res;
    check(`road model check on ${res.states} frozen states (${res.even_states} even: jk/$26/$28 vs geometry+accumulate; ` +
        `colours vs DLI model; zone band rule; ${res.screenshots} screenshots vs kernel emulation)`, road.ok && res.bad === 0,
        res.bad ? JSON.stringify(res.results).slice(0, 600) : '');
    const dash = pyJson([path.join(ROOT, 'tools', 'dash_relayout.py'), '--check-shots', dashFile]);
    const dr = dash.res;
    check(`dashboard screenshots (lines 179-210) = D26 M1 user-layout render of the NES values on ${dr.states} captures`,
        dr.bad === 0, dr.bad ? JSON.stringify(dr.results).slice(0, 600) : '');
    const redMax = GEN.sprites.marker_geo.red_max_fuel;
    const nRed = dashStates.filter(d => d.dash.fuel <= redMax).length, nYel = dashStates.filter(d => d.dash.fuel > redMax).length;
    const nRadar = dashStates.filter(d => d.dash.radar).length;
    check(`fuel marker checked red (fuel <= ${redMax}, bottom 1/4 of $2A) and yellow in screenshots, radar light shown`,
        nRed > 0 && nYel > 0 && nRadar > 0, `${nRed} red / ${nYel} yellow / ${nRadar} radar-on captures`);
    check(`message line (lines 30-37, x 32-223) = the tiles of the shown line, rest of lines 0-58 sky (${dr.msg_checked} captures)`,
        dr.msg_bad === 0 && dr.msg_checked > 10, dr.msg_bad ? JSON.stringify(dr.msg_examples).slice(0, 300) : '');
    check('lines 0-62 outside the message = sky except the hit pixel (no tearing around the line-59 restore)', dr.sky_bad === 0,
        dr.sky_bad ? JSON.stringify(dr.sky_examples).slice(0, 300) : '');
    const mesaFile = path.join(ROOT, 'tests', 'data', 'nes_mesa_shots.json');
    fs.writeFileSync(mesaFile, JSON.stringify(mesaCaps) + '\n');
    const mz = pyJson([path.join(ROOT, 'tools', 'nes_skyline_gen.py'), 'shots', mesaFile]);
    const mt = new Set(mz.res.results.map(r => r.terrain));
    check(`D20 mesa horizon (lines 63-75) = Atari model render per terrain day / night / snow night / fog (${mz.res.captures} screenshots, terrains ${[...mt].join(' ')})`,
        mz.ok && mz.res.bad === 0 && mt.size === 6 && mz.res.captures === 12, mz.res.bad ? JSON.stringify(mz.res.results.filter(r => r.px_differ)).slice(0, 400) : '');
    console.log(failures ? `\n${failures} check(s) FAILED` : '\nALL PASS');
    process.exitCode = failures ? 1 : 0;
}

main().catch(e => { console.error(e); stopMesen(); process.exitCode = 2; });
