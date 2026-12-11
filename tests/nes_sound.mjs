/*
 * nes_sound.mjs - Stage 7 step a in Mesen: what the 2A03 actually holds (emu.getState() apu.*), not the register writes.
 * Own Mesen on :9100 (stopped at the end).  Input by the test hook (rd_test_ctl = 1, rd_test_pad).
 *   - boot map idle, leg start, idle, throttle through the gears, coast, SELECT+A leg end (silent entry, then idle),
 *     route view, game over by timeout;
 *   - step b: traffic, brake, off road, skid, snow, last hour, push.  A persistent Lua hook at the end of every logic
 *     frame (_rd_frame_end) logs _snd_pk and the APU into a ring at $0700; every logged frame must satisfy
 *     APU = convert(_snd_pk) (tools/nes_sound_render.py), and each scenario must show its sound;
 *   - step c (same ring): map-pick beep, siren chase and after the catch (road moves to noise, beep timer stands still),
 *     engine blown ramp, pump repair and fuel clicks, name-entry key clicks;
 *   - message line: with RR_REF=<pre-sound .nes> (default roms/road_race_s62b.nes) all 16 lines are written on both ROMs
 *     and the message CHR (24 slots) and screen lines 28-39 must be identical (the writer and its data moved to bank 3).
 *
 *   node tests/nes_sound.mjs [shotdir]
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, ROM, NOI, startMesen, stopMesen, hardResetPaused } from './nes_probe.mjs';
import { readPng } from './png.mjs';

const SHOTS = process.argv[2] || path.join(ROOT, 'shots', 'sound');
fs.mkdirSync(SHOTS, { recursive: true });
const REF = path.resolve(process.env.RR_REF || path.join(ROOT, 'roms', 'road_race_s62b.nes'));
const PAD = { A: 0x80, B: 0x40, SEL: 0x20, START: 0x10, UP: 0x08, LEFT: 0x02, RIGHT: 0x01 };
const GEAR_CAP = [0x0F, 0x1F, 0x3F];
let SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
let failures = 0;
function check(name, ok, detail = '') { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + detail : ''}`); if (!ok) failures++; }
async function step(n) { while (n > 0) { const c = Math.min(n, 60); await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' }); n -= c; } }
const rb = async a => (await readBytes(a, 1))[0];
const pad = v => writeBytes(S('rd_test_pad'), [v]);

// engine pulse timer by AUDF, from the generated table
function engineTable() {
    const s = fs.readFileSync(path.join(ROOT, 'src', 'nes', 'gen', 'snd_tab.s'), 'utf8').split(/\r?\n/);
    const take = label => {
        const out = [];
        for (let i = s.findIndex(l => l.startsWith(label + '::')) + 1; out.length < 256; i++) out.push(...s[i].replace('.db', '').split(',').map(x => parseInt(x.trim(), 16)));
        return out;
    };
    const lo = take('snd_eng_lo'), hi = take('snd_eng_hi');
    return lo.map((v, i) => v | (hi[i] << 8));
}
const ENG = engineTable();

async function apu() {
    const log = await callTool('mesen_run_lua_script', { code: `
local s = emu.getState()
local k = {"square1.realPeriod","square1.envelope.volume","square1.envelope.lengthCounter.counter","square1.duty",
  "square1.sweepNegate","square2.envelope.volume","noise.envelope.volume","triangle.linearCounter","square1.envelope.constantVolume"}
local o = {}
for i, n in ipairs(k) do local v = s["apu." .. n]; if v == true then v = 1 elseif v == false then v = 0 end; o[#o+1] = tostring(v) end
emu.log("APU:" .. table.concat(o, ",") .. ";")
`, waitMs: 100 });
    const m = /APU:([0-9,]+);/.exec(log.replace(/\r?\n/g, ''));
    if (!m) throw new Error(`apu(): ${log.slice(0, 300)}`);
    const [per, vol, len, duty, neg, v2, vn, tri, cons] = m[1].split(',').map(Number);
    return { per, vol, len, duty, neg, v2, vn, tri, cons };
}
const fmt = a => `p1 period ${a.per} vol ${a.vol} len ${a.len} duty ${a.duty}; p2 vol ${a.v2} noise vol ${a.vn} tri ${a.tri}`;
const others0 = a => a.v2 === 0 && a.vn === 0 && a.tri === 0;
// freeze the logic (rd_test_ctl bit 1) and let the frame in progress finish: then the APU and _snd_pk belong to the same
// logic frame (the logic often runs past the NMI, so a plain frame step can stop between speed.s and the sound call)
async function freeze() { await writeBytes(S('rd_test_ctl'), [3]); await step(3); }
const thaw = () => writeBytes(S('rd_test_ctl'), [1]);
async function expectApu(name, per, vol) {
    const a = await apu();
    check(name, a.vol === vol && (per === null || a.per === per) && (vol === 0 || (a.len > 0 && a.neg === 1 && a.cons === 1)) && others0(a), fmt(a));
    return a;
}

async function boot(rom) {
    await callTool('mesen_load_rom', { filepath: rom });
    await new Promise(r => setTimeout(r, 1500));
    await callTool('mesen_playback', { action: 'pause' });
    await hardResetPaused();
    await step(90);
    await writeBytes(S('rd_test_pad'), [0]);
    await writeBytes(S('rd_test_ctl'), [1]);
    await step(4);
}
async function startLeg() {
    await pad(PAD.A); await step(3); await pad(0);
    for (let i = 0; i < 40 && await rb(S('g_map_pend')); i++) await step(2);
    await step(12);
}

async function engine() {
    await boot(ROM);
    await expectApu('boot map: engine idle, period 1800, volume 8', 1800, 8);
    await startLeg();
    check('A starts the leg', await rb(S('g_map_pend')) === 0);
    const idle = await expectApu('driving, stopped, no throttle: period 1800, volume 7', 1800, 7);
    check('12.5 % duty', idle.duty === 0);
    // throttle through the gears
    let cur = -1, bad = [], samples = 0, minPer = 9999, shifts = [], lastGear = 0, fullVol = 0, perAtSpeed = [];
    for (let f = 0; f < 700; f += 2) {
        const g1F = await rb(S('g_1F')), g12 = await rb(S('g_12')), sp = await rb(S('g_5F')), x = await rb(S('g_3F')), ref = await rb(S('g_26'));
        let p = PAD.A;
        const d = ((x - ref + 128) & 0xFF) - 128;
        if (g1F < 3 && g12 === 0 && sp >= GEAR_CAP[g1F]) p = PAD.UP;
        else if (d > 3) p |= PAD.LEFT; else if (d < -3) p |= PAD.RIGHT;
        if (p !== cur) { await pad(p); cur = p; }
        await step(2);
        await freeze();
        const a = await apu(), f1 = await rb(S('snd_pk')), c1 = await rb(S('snd_pk') + 1), spd = await rb(S('g_5F')), g = await rb(S('g_1F'));
        samples++;
        if (a.vol !== (c1 & 15) || a.per !== ENG[f1] || a.len === 0) bad.push(`f${f} AUDF1 ${f1} AUDC1 ${c1}: ${fmt(a)}`);
        if (a.vol === 15) fullVol++;
        if (g !== lastGear) { shifts.push(`gear ${g} at speed ${spd}: period ${a.per}`); lastGear = g; }
        minPer = Math.min(minPer, a.per);
        perAtSpeed.push([g, spd, a.per]);
        await thaw();
    }
    check('throttle: APU period / volume = the virtual POKEY on every sample, length counter loaded', bad.length === 0, bad.slice(0, 3).join(' | '));
    check('throttle: full volume 15', fullVol > samples / 2, `${fullVol}/${samples} samples at 15`);
    check('pitch rises with rpm through the gears (period falls)', minPer < 600 && shifts.length >= 3, `lowest period ${minPer}; ${shifts.join('; ')}`);
    // gear 3: from the lug pitch ($52 below $40) to the top of the table at the cap.  (The exact pitch law is the host
    // check's: here the speed read is the one AFTER the frame's update, the pitch the one before it.)
    const g3 = perAtSpeed.filter(([g]) => g === 3);
    check('gear 3: lug period 1800 below speed $40, the highest pitch at the top speed', g3.some(v => v[2] === 1800) && g3.some(v => v[1] >= 0x76 && v[2] <= ENG[0x18]), `${g3.length} samples, last speed ${g3.length ? g3[g3.length - 1][1] : '-'} period ${g3.length ? g3[g3.length - 1][2] : '-'}`);
    await pad(0); await step(6); await freeze();
    let a = await apu();
    check('coast: volume 7, same pitch law', a.vol === 7 && a.per === ENG[await rb(S('snd_pk'))] && a.vn === 0, fmt(a));
    await thaw(); await pad(0); await step(4);
    // SELECT+A: leg end shortcut -> map
    await pad(PAD.SEL | PAD.A); await step(2); await pad(0); await step(2);
    check('leg end: map pending', await rb(S('g_map_pend')) === 1);
    await expectApu('leg end: silent through the map upload', null, 0);
    await step(40);
    await expectApu('map after the leg end: idle again', 1800, 8);
    // route view (SELECT release on the map)
    await pad(PAD.SEL); await step(3); await pad(0); await step(30);
    const scr = await rb(S('g_screen'));
    check('SELECT on the map opens the route view', scr !== 0, `g_screen ${scr}`);
    await expectApu('route view: silent', null, 0);
    await writeBytes(S('snd_pk') + 1, [0x2F]); await step(2);
    check('route view: the sound call still runs there (a poked AUDC1 is cleared)', await rb(S('snd_pk') + 1) === 0);
    await pad(PAD.B); await step(3); await pad(0); await step(40);
    check('B returns to the map', await rb(S('g_screen')) === 0);
    await expectApu('back on the map: idle', 1800, 8);
    // game over by timeout
    await startLeg();
    await pad(PAD.A); await step(60);
    await writeBytes(S('g_37'), [0]); await writeBytes(S('g_38'), [0]); await step(4);
    check('timer 0: tune counter running, game over', await rb(S('g_5D')) !== 0 && await rb(S('g_5C')) === 0);
    await expectApu('tune frame (step d not built): silent', null, 0);
    await pad(0);
    let n = 0;
    for (; n < 500 && !await rb(S('g_map_pend')); n += 10) await step(10);
    await step(40);
    check('the tune ends on the map', await rb(S('g_map_pend')) === 1, `after ${n} frames`);
    await expectApu('game over map / standings: silent', null, 0);
    await step(600);
    await expectApu('later (standings): still silent', null, 0);
}

// ---- step b: per-logic-frame log of the virtual POKEY and the APU
const NE = 14, ES = 18;                      // ring entries / entry size at $0700; $07FF = next entry
const ringLua = () => `
local PK, FE = ${S('snd_pk')}, ${S('rd_frame_end')}
local n = 0
emu.addMemoryCallback(function()
  local s = emu.getState()
  local b = 0x0700 + (n % ${NE}) * ${ES}
  local function w(i, v) if v == true then v = 1 elseif v == false then v = 0 end; emu.write(b + i, v & 255, emu.memType.nesMemory) end
  for i = 0, 7 do w(i, emu.read(PK + i, emu.memType.nesMemory)) end
  local p1, p2, nz = s["apu.square1.realPeriod"], s["apu.square2.realPeriod"], s["apu.noise.timer.period"]
  w(8, p1); w(9, p1 >> 8); w(10, s["apu.square1.envelope.volume"] + 64 * s["apu.square1.duty"])
  w(11, p2); w(12, p2 >> 8); w(13, s["apu.square2.envelope.volume"] + 64 * s["apu.square2.duty"])
  w(14, nz); w(15, nz >> 8); w(16, s["apu.noise.envelope.volume"]); w(17, s["apu.noise.modeFlag"])
  n = n + 1
  emu.write(0x07FF, n % ${NE}, emu.memType.nesMemory)
end, emu.callbackType.exec, FE)
emu.log("ring armed")
`;
async function ring() {                      // the last NE logic frames, oldest first
    const raw = await readBytes(0x0700, 256), at = raw[0xFF];
    return Array.from({ length: NE }, (_, i) => {
        const e = raw.slice(((at + i) % NE) * ES, ((at + i) % NE) * ES + ES);
        return { pk: e.slice(0, 8), p1: { per: e[8] | e[9] << 8, vol: e[10] & 15, duty: e[10] >> 6 },
            p2: { per: e[11] | e[12] << 8, vol: e[13] & 15, duty: e[13] >> 6 },
            nz: { per: e[14] | e[15] << 8, vol: e[16], short: e[17] } };
    });
}
// run n frames, collecting every logic frame (each read covers the NE - 2 frames since the previous one)
async function collect(n, each = null) {
    const out = [];
    await step(NE); 
    for (let f = 0; f < n; f += NE - 2) {
        if (each) await each();
        await step(NE - 2);
        out.push(...(await ring()).slice(2));
    }
    return out;
}
function expectAll(frames) {
    const py = `import sys, json; sys.path.insert(0, r'${path.join(ROOT, 'tools')}'); import nes_sound_render as n
print(json.dumps([dict(n.convert(tuple(v)), P=n.NOISE_P) for v in json.load(sys.stdin)]))`;
    return JSON.parse(execFileSync('python', ['-I', '-c', py], { input: JSON.stringify(frames.map(f => f.pk)), encoding: 'utf8', maxBuffer: 1 << 26 }));
}
function checkApu(name, frames) {
    const exp = expectAll(frames);
    const bad = [];
    frames.forEach((f, i) => {
        const e = exp[i];
        const pulse = (got, want) => want ? got.per === want[0] && got.vol === want[1] && got.duty === want[2] : got.vol === 0;
        const noise = e.noise ? f.nz.vol === e.noise[1] && f.nz.per === e.P[e.noise[0]] - 1 && !!f.nz.short === e.noise[2] : f.nz.vol === 0;
        if (!pulse(f.p1, e.p1) || !pulse(f.p2, e.p2) || !noise) bad.push(`pk ${f.pk.map(b => b.toString(16)).join(' ')}: p1 ${JSON.stringify(f.p1)} p2 ${JSON.stringify(f.p2)} noise ${JSON.stringify(f.nz)}`);
    });
    check(`${name}: APU = convert(virtual POKEY) on every logic frame`, bad.length === 0, `${frames.length} frames${bad.length ? '; ' + bad.length + ' differ, first ' + bad[0] : ''}`);
}
const count = (frames, f) => frames.filter(f).length;

async function stepB() {
    await boot(ROM);
    const log = await callTool('mesen_run_lua_script', { code: ringLua(), waitMs: 500, persistent: true });
    if (!/ring armed/.test(log)) throw new Error(`ring: ${log.slice(0, 300)}`);
    await startLeg();
    let cur = -1;
    const drive = (extra = 0, steer = true) => async () => {
        const g1F = await rb(S('g_1F')), g12 = await rb(S('g_12')), sp = await rb(S('g_5F')), x = await rb(S('g_3F')), ref = await rb(S('g_26'));
        let p = PAD.A | extra;
        const d = ((x - ref + 128) & 0xFF) - 128;
        if (g1F < 3 && g12 === 0 && sp >= GEAR_CAP[g1F]) p = PAD.UP;
        else if (steer && d > 3) p |= PAD.LEFT; else if (steer && d < -3) p |= PAD.RIGHT;
        if (p !== cur) { await pad(p); cur = p; }
    };
    const set = async (name, v) => writeBytes(S(name), [v]);
    // a fresh moving car before a scenario: earlier ones may end stopped (police, blown engine, crash)
    const healthy = async () => { for (const [n, v] of [['g_19', 0], ['g_1B', 0], ['g_23', 0x29], ['g_15', 0], ['g_17', 0], ['g_69', 0], ['g_12', 0], ['g_1F', 3], ['g_5F', 0x58]]) await set(n, v); };
    // dense traffic
    await set('g_3D', 0x0C); await set('g_79', 0x0A); await set('g_3A', 0x12); await set('g_39', 0); await set('g_23', 0x29);
    let fr = await collect(1100, drive());
    checkApu('traffic', fr);
    const road = v => count(fr, f => f.p2.per === 1285 && f.p2.duty === 0 && f.p2.vol === v);
    check('traffic: road buzz on pulse 2 (87 Hz, 12.5 %) at volume 3 and 6', road(3) > 0 && road(6) > 0, `volume 3 on ${road(3)} frames, 6 on ${road(6)}`);
    // brake from a poked speed (the traffic run may end slow)
    await healthy(); await pad(PAD.B); cur = -1;
    fr = await collect(48);
    checkApu('brake', fr);
    const br = fr.filter(f => f.pk[1] === 0xC8);
    check('brake: pulse 1 warbles between periods 288 and 104, volume 8', br.length > 8 && br.every(f => f.p1.vol === 8 && (f.p1.per === 288 || f.p1.per === 104)) && count(br, f => f.p1.per === 288) > 0 && count(br, f => f.p1.per === 104) > 0, `${br.length} brake frames`);
    // off road: steer away from the road with throttle
    await healthy(); cur = -1;
    fr = await collect(120, drive());
    fr = await collect(300, async () => {
        const d = ((await rb(S('g_3F')) - await rb(S('g_26')) + 128) & 0xFF) - 128;
        const p = PAD.A | (d >= 0 ? PAD.RIGHT : PAD.LEFT);
        if (p !== cur) { await pad(p); cur = p; }
    });
    checkApu('off road', fr);
    const burst = fr.filter(f => (f.pk[1] & 0xE0) === 0x80);
    check('off road: noise bursts (period 1016), engine in between', burst.length > 2 && burst.every(f => f.nz.vol > 0 && f.nz.per === 1015) && count(fr, f => (f.pk[1] & 0xE0) === 0x20 && f.p1.vol > 0) > 20, `${burst.length} burst frames of ${fr.length}, $25 = ${await rb(S('g_25'))}`);
    // skid (poked values: traffic hit $8F, hazard hit $50)
    await healthy(); cur = -1;
    await collect(200, drive());
    await set('g_69', 0x8F);
    fr = await collect(96, drive());
    checkApu('skid $8F', fr);
    check('skid: noise fade then buzz', count(fr, f => f.pk[1] >= 0x09 && f.pk[1] <= 0x0F && f.nz.vol === f.pk[1]) > 8 && count(fr, f => f.pk[1] === 0xC5 && f.p1.vol === 5) > 8, `fade ${count(fr, f => f.pk[1] <= 0x0F)}, buzz ${count(fr, f => f.pk[1] === 0xC5)} frames`);
    await set('g_69', 0x50);            // low nibble 0: the next 8-frame tick ends it, so read at once
    await step(5);
    fr = (await ring()).slice(-5);
    checkApu('skid $50', fr);
    check('hazard skid: pulse 1 at the $1A pitch, volume 15', count(fr, f => (f.pk[0] & 0xFE) === 0x1A && f.p1.vol === 15) > 0, fr.map(f => f.pk.slice(0, 2).map(b => b.toString(16)).join('/')).join(' '));
    await set('g_69', 0);
    // last hour of the leg timer
    await set('g_38', 0); await set('g_37', 0x59);
    fr = await collect(96, drive());
    checkApu('last hour', fr);
    const beep = count(fr, f => f.p2.per === 615 && f.p2.duty === 2 && f.p2.vol === 15);
    check('last hour: 4-frame beep every 32 on pulse 2 (50 %)', beep >= 8 && beep <= 16, `${beep} beep frames of ${fr.length}`);
    await set('g_38', 8);
    // snow terrain
    await healthy(); await set('g_30', 0x0D); cur = -1;
    fr = await collect(240, drive());
    checkApu('snow', fr.slice(24));
    const sn = fr.slice(24);
    check('snow: road hiss on the noise channel (period 160, volume 4), engine volume halved', count(sn, f => f.nz.vol === 4 && f.nz.per === 159) > 50 && count(sn, f => f.pk[1] === 0x27 && f.p1.vol === 7) > 50 && count(sn, f => f.pk[1] === 0x2F) === 0, `${count(sn, f => f.nz.vol === 4)} hiss frames of ${sn.length}`);
    // out of fuel: coast down, then push with trigger taps
    await healthy(); await set('g_23', 0); await set('g_5F', 0x10);
    await pad(0); cur = -1;
    await collect(400);
    let tap = 0;
    fr = await collect(400, async () => { await pad((tap ^= 1) ? PAD.A : 0); });
    checkApu('push', fr);
    check('push: engine silent between noise scrapes', count(fr, f => f.nz.vol > 0 && (f.pk[1] & 0xE0) === 0x80) > 0 && count(fr, f => f.pk[1] === 0x20) > 20, `${count(fr, f => (f.pk[1] & 0xE0) === 0x80)} scrape frames, $1B = ${await rb(S('g_1B'))}, speed ${await rb(S('g_5F'))}`);
    await pad(0);
}

// ---- step c: channel 4
const isBeep = f => f.p2.per === 226 && f.p2.duty === 2 && f.p2.vol === 15;      // $AF / $40
async function ringAfter(n) { await step(n); return ring(); }

async function stepC() {
    await boot(ROM);
    const log = await callTool('mesen_run_lua_script', { code: ringLua(), waitMs: 500, persistent: true });
    if (!/ring armed/.test(log)) throw new Error(`ring: ${log.slice(0, 300)}`);
    const set = async (name, v) => writeBytes(S(name), [v]);
    // map pick: stick down changes the destination -> 2-frame beep
    let fr = await ringAfter(14);
    check('map idle: no beep without a new pick', count(fr, isBeep) === 0);
    await pad(PAD.B); await step(10); await pad(0);
    fr = await ring();
    checkApu('map pick', fr);
    check('a new destination on the map: beep for 2 frames', count(fr, isBeep) === 2, `${count(fr, isBeep)} beep frames, destination ${await rb(S('g_3D'))}`);
    await startLeg();
    // siren: radar on (chase), then after the catch
    await set('g_17', 0x80); await set('pump_beep', 20);
    await step(14); fr = await ring();
    checkApu('siren chase', fr);
    const per = f => (7 * f + 5) >> 1;
    const chase = new Set(Array.from({ length: 8 }, (_, i) => per(0x20 + i)));
    check('siren chase: pulse 2 saw over AUDF4 $20-$27, 50 %, volume 8', fr.every(f => f.p2.duty === 2 && f.p2.vol === 8 && chase.has(f.p2.per)) && new Set(fr.map(f => f.p2.per)).size >= 6, `${new Set(fr.map(f => f.p2.per)).size} pitches`);
    check('the beep timer stands still while the siren sounds', await rb(S('pump_beep')) === 20, `$03 = ${await rb(S('pump_beep'))}`);
    await set('pump_beep', 0); await set('g_BDB6', 0xB8);
    const caught = new Set();
    let road = 0;
    await set('g_62', 1);
    for (let i = 0; i < 24; i++) { await set('g_17', 0x80); await step(12); for (const f of (await ring()).slice(2)) { caught.add(f.pk[6]); if (f.nz.short && f.nz.vol > 0) road++; } }
    check('siren after the catch: triangle sweep over AUDF4 $20-$3F', Math.min(...caught) === 0x20 && Math.max(...caught) === 0x3F && caught.size === 32, `${caught.size} values $${Math.min(...caught).toString(16)}-$${Math.max(...caught).toString(16)}`);
    check('traffic during the siren is heard on the noise channel (short mode)', road > 0, `${road} frames`);
    await set('g_17', 0); await set('g_BDB6', 0xC2);
    // engine blown: gear 0 at its cap with the throttle down
    for (const n of ['g_15', 'g_16', 'g_17', 'g_1B', 'g_69']) await set(n, 0);     // a police stop would hold the car at 0
    await step(20);
    await set('g_1F', 0); await set('g_5F', 0x0F); await set('g_19', 0x78); await set('g_12', 0); await pad(PAD.A);
    fr = [];
    for (let i = 0; i < 4; i++) { await step(10); fr.push(...(await ring()).slice(4)); }
    checkApu('engine blown', fr);
    const ramp = [...new Set(fr.filter(f => f.pk[7] >= 0x80 && f.pk[7] <= 0x8F && f.pk[6] === 0x10).map(f => f.pk[7] & 15))];
    check('engine blown: noise ramp from volume 14 down to 0', ramp.includes(14) && ramp.includes(1) && ramp.length >= 14 && (await rb(S('g_19'))) >= 0x80, `volumes ${ramp.join(' ')}; $19 = $${(await rb(S('g_19'))).toString(16)}, speed ${await rb(S('g_5F'))}`);
    // pump: repair ramp ($FF), then one-frame clicks
    await pad(0); await set('g_5F', 0); await set('g_20', 0x40); await set('g_23', 0x10); await set('g_19', 0x80);
    fr = [];
    for (let i = 0; i < 20; i++) { await step(12); fr.push(...(await ring()).slice(2)); }
    checkApu('pump', fr);
    const nz = count(fr, f => f.pk[6] === 0x10 && f.pk[7] > 0x80);
    const clicks = [];
    fr.forEach((f, i) => { if (isBeep(f)) clicks.push(i); });
    const gaps = new Set(clicks.slice(1).map((v, i) => v - clicks[i]));
    check('pump repair: noise ramps for about 127 frames', nz >= 100 && nz <= 127, `${nz} ramp frames`);
    check('pump: a one-frame click every 8 frames while filling', clicks.length >= 8 && gaps.size === 1 && gaps.has(8), `${clicks.length} clicks, spacing ${[...gaps].join('/')}, fuel $${(await rb(S('g_23'))).toString(16)}`);
    await set('g_20', 0);
    // name entry: finish a race in 3rd place
    await set('g_19', 0); await set('g_23', 0x29); await set('g_3D', await rb(S('g_goal')));
    await set('g_71', 0); await set('g_72', 0x20); await set('g_73', 0x30); await set('g_6E', 0); await set('g_6F', 0x19); await set('g_70', 0x65);
    await set('g_3A', 0); await set('g_39', 0);
    for (let i = 0; i < 100 && !await rb(S('g_screen')); i++) await step(12);
    await step(60);
    check('final standings with name entry', await rb(S('g_screen')) === 1 && await rb(S('g_AE')) < 10 && await rb(S('st_phase')) === 0, `screen ${await rb(S('g_screen'))} row ${await rb(S('g_AE'))}`);
    const key = async (b) => { await pad(b); await step(3); await pad(0); await step(7); return ring(); };
    fr = await key(PAD.UP);
    check('name entry: choosing a letter is silent', count(fr, isBeep) === 0);
    for (const [name, b] of [['A accepts', PAD.A], ['B deletes', PAD.B], ['START ends the field', PAD.START]]) {
        fr = await key(b);
        checkApu(`name entry, ${name}`, fr);
        check(`name entry, ${name}: one 2-frame click`, count(fr, isBeep) === 2, `${count(fr, isBeep)} beep frames`);
    }
}

async function messages(rom, tag) {
    SYM = symbolsFromNoi(rom.replace(/\.nes$/, '.noi'));
    await boot(rom);
    await startLeg();
    const vram = requireSymbol(SYM, 'DSC_MSG_VRAM');
    const out = [];
    console.log(`INFO  ${tag}: $02 = ${await rb(S('g_02'))} after ${(await callTool('mesen_get_status')).match(/frame=\d+/)}`);
    await freeze();                                   // the frozen path still drains the message queue
    for (let line = 0; line < 16; line++) {
        await writeBytes(S('ds_msg_want'), [line]);
        await step(40);
        await writeBytes(S('_crt0_paletteShadow') + 9, [0x30]);        // the text colour cycles with $02: pin it
        await step(2);
        const chr = Array.from(await readBytes(vram, 384, 'NesChrRam'));
        const png = path.join(SHOTS, `msg_${tag}_${String(line).padStart(2, '0')}.png`);
        await callTool('mesen_take_screenshot', { outputFile: png });
        out.push({ chr, png, next: await rb(S('ds_msg_next')) });
    }
    SYM = symbolsFromNoi(NOI);
    return out;
}

async function main() {
    await startMesen();
    try {
        await engine();
        await stepB();
        const restart = async () => { stopMesen(); await new Promise(r => setTimeout(r, 1500)); await startMesen(); };   // persistent Lua hooks go with it
        await restart();
        await stepC();
        await restart();
        if (fs.existsSync(REF)) {
            const a = await messages(REF, 'ref'), b = await messages(ROM, 'new');
            let chrBad = [], pixBad = [], lit = new Set();
            for (let i = 0; i < 16; i++) {
                if (a[i].next !== 48 || b[i].next !== 48 || a[i].chr.some((v, k) => v !== b[i].chr[k])) chrBad.push(i);
                lit.add(a[i].chr.join(','));
                const x = readPng(a[i].png), y = readPng(b[i].png);
                let d = 0;
                for (let l = 28; l < 40; l++) for (let c = 0; c < 256; c++) {
                    const p = x.pixel(c, l), q = y.pixel(c, l);
                    if (p[0] !== q[0] || p[1] !== q[1] || p[2] !== q[2]) d++;
                }
                if (d) pixBad.push(`${i}: ${d} px`);
            }
            check(`message CHR identical to ${path.basename(REF)} on all 16 lines`, chrBad.length === 0 && lit.size > 10, `${lit.size} different line images; differing: ${chrBad.join(',') || 'none'}`);
            check('message line on screen (lines 28-39) identical', pixBad.length === 0, pixBad.join(', '));
        } else console.log(`INFO  no reference ROM ${REF}: message comparison skipped`);
    } finally {
        stopMesen();
    }
    console.log(failures ? `${failures} FAILED` : 'ALL PASS');
    process.exit(failures ? 1 : 0);
}
main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
