/*
 * game_full_check.mjs - integrated game loop, full-race verification (Gearboy, GBC/DMG).
 *
 *   .\tests\gb\run_emu.ps1 tests\gb\game_full_check.mjs -Machine gbc
 *   .\tests\gb\run_emu.ps1 tests\gb\game_full_check.mjs -Machine dmg
 *
 * Drives the real input path and uses state pokes (ZP / flow globals) only to skip the long
 * driving time, as the lead asked ("use pokes/test hooks"):
 *   1. leg 1: map -> A -> driving; arrive by poking the remaining distance ($39/$3A = 0) ==
 *      the NES arrival branch in gb_city_step: $5D = 1 WELCOME tune, $6C = $90; the tune is
 *      finished by poking the tune cursor ($5D = $5F, $14 = 0) -> gb_map_leg_end -> leg end
 *      state ($3C/$3E/place/avg) -> map pending -> map screen -> A -> leg 2 starts driving
 *      (new destination, leg timer reloaded);
 *   2. timeout: timer ($37/$38) zero -> gb_timer_out (status 5 DISQUALIFIED, $5C=0, tune 1) ->
 *      tune end -> leg end -> map; g_flow_msg >= $7A -> final standings prompt
 *      (ZP $AE = 10 -> phase 3 -> release -> phase 4 -> START -> soft reset to attract);
 *   3. race completed + name entry: arrive at the route end (from $3C = route end $36 -> game
 *      over -> status 6 RACE COMPLETED), g_flow_msg >= $7A, ET = 0 ($71..$73) -> rank 0 ->
 *      final standings name-entry phase 0; UP/A enter letters, START finishes the name and the
 *      date (commit to g_stand_records), prompt rows hand-shaken by the screens, release ->
 *      phase 4, START -> soft reset;
 *   4. route view: on the map START (release edge) opens it (g_flow_screen 2), DOWN = next
 *      route, B = back to map, START/DOWN/UP = new game on the shown route.
 * Exit 1 on failure.  GB_SAVE_SHOTS=1 writes shots/gb/full_<tag>.png.
 * Slow frames (DMG) are handled by polling with a machine-dependent bound.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'fs';
import * as c from './gearboy_client.mjs';

const txt = r => r.map(x => x.text || '').join('');
const hex = v => v.toString(16).toUpperCase();
const noiPath = process.env.GB_NOI || 'roms/road_race_gb.noi';
if (!existsSync(noiPath)) { console.error('missing ' + noiPath); process.exit(1); }
const noi = readFileSync(noiPath, 'utf8');
const sym = n => { const m = new RegExp(`DEF ${n} 0x([0-9A-Fa-f]+)`).exec(noi); if (!m) throw new Error('symbol ' + n); return parseInt(m[1], 16); };
const S = {
    frame: sym('_gb_frame_counter'), zp: sym('_g_zp'), cgb: sym('_g_render_is_cgb'),
    demo: sym('_g_flow_demo'), mapPend: sym('_g_map_pend'), mapPick: sym('_g_map_pick'), mapC9: sym('_g_map_c9'),
    mapReq: sym('_g_flow_map_req'), legReq: sym('_g_flow_leg_req'), screen: sym('_g_flow_screen'),
    newgame: sym('_g_flow_newgame'), resetReq: sym('_g_flow_reset_req'), route: sym('_g_flow_route'),
    place: sym('_g_flow_place'), flowMsg: sym('_g_flow_msg'), statusIdx: sym('_g_flow_status_idx'),
    finalAct: sym('_g_flow_final_action'), pause: sym('_g_pause_active'), sprSet: sym('_g_spr_set'),
    msg: sym('_g_msg_index'), rmsg: sym('_g_render_msg'), active: sym('_g_active_bank'), ctl: sym('_g_test_ctl'),
    lock: sym('_g_stand_lock'), arm: sym('_g_stand_arm'), phase: sym('_g_stand_phase'), cur: sym('_g_stand_cur'),
    ch: sym('_g_stand_ch'), view: sym('_g_stand_view'), name: sym('_g_stand_name'), dirty: sym('_g_stand_dirty'),
    sram: 0xA000,
};

await c.init();
await c.call('debug_pause');
const step = async n => { const r = JSON.parse(txt(await c.call('debug_step_frame', { frames: n, mode: 'sync' }))); if (!r.success) throw new Error('step_frame: ' + JSON.stringify(r)); };
const pause = async () => { await c.call('debug_pause'); };
const rd = async (addr, size) => {
    const o = JSON.parse(txt(await c.call('read_memory', { area: 6, offset: hex(addr - 0xC000), size })));
    return o.data.trim().split(/\s+/).map(h => parseInt(h, 16));
};
const rdArea = async (area, off, size) => {
    const o = JSON.parse(txt(await c.call('read_memory', { area, offset: hex(off), size })));
    return o.data.trim().split(/\s+/).map(h => parseInt(h, 16));
};
const u8 = async a => (await rd(a, 1))[0];
const u16 = async a => { const b = await rd(a, 2); return b[0] | (b[1] << 8); };
const zp = async () => rd(S.zp, 256);
const zpSet = async (off, val) => { await c.call('write_memory', { area: 6, offset: hex(S.zp + off - 0xC000), bytes: [val].map(x => x.toString(16).padStart(2, '0')).join(' ') }); };
const wr = async (addr, arr) => { await c.call('write_memory', { area: 6, offset: hex(addr - 0xC000), bytes: arr.map(b => b.toString(16).padStart(2, '0')).join(' ') }); };
const btn = async (b, act) => { JSON.parse(txt(await c.call('controller_button', { action: act, button: b, player: 1 }))); };
const dump = async tag => {
    const z = await zp();
    const cs = JSON.parse(txt(await c.call('get_cpu_status', {})));
    console.log(`  dbg ${tag}: frame ${await u16(S.frame)} z02 ${z[2]} z5C ${hex(z[0x5C])} z5D ${z[0x5D]} z14 ${z[0x14]} z37 ${z[0x37]} z38 ${z[0x38]} z3C ${z[0x3C]} z3D ${z[0x3D]} zAE ${z[0xAE]} mapPend ${await u8(S.mapPend)} mapReq ${await u8(S.mapReq)} demo ${await u8(S.demo)} screen ${await u8(S.screen)} lock ${await u8(S.lock)} status ${await u8(S.statusIdx)} msg ${await u8(S.msg)} phase ${await u8(S.phase)} cur ${await u8(S.cur)} z6E..73=${[0x6E,0x6F,0x70,0x71,0x72,0x73].map(i=>z[i]).join(',')} cpu=${JSON.stringify(cs).slice(0, 160)}`);
};

let isCgb = 1, T = 1;
let fails = 0, checks = 0;
const ok = m => { checks++; console.log('ok    ' + m); };
const fail = m => { fails++; console.log('FAIL  ' + m); };
const check = (cond, m) => (cond ? ok(m) : fail(m));
const saveShots = !!process.env.GB_SAVE_SHOTS;
if (saveShots) mkdirSync('shots/gb', { recursive: true });
const shot = async name => {
    if (!saveShots) return;
    /* screens redraw with the display off in short bursts: wait until the LCD is on for two
     * consecutive 2-frame polls before grabbing the frame (otherwise the shot is blank) */
    let on = 0;
    for (let i = 0; i < 80 && on < 2; i++) {
        await step(2); await pause();
        const r = JSON.parse(txt(await c.call('get_lcd_registers', {})));
        const lcdc = parseInt(r.registers.find(x => x[0] === 'LCDC')[2], 16);
        on = (lcdc & 0x80) ? on + 1 : 0;
    }
    for (const x of await c.call('get_screenshot', {})) if (x.type === 'image') { writeFileSync(`shots/gb/full_${name}.png`, Buffer.from(x.data, 'base64')); break; }
};
/* poll a predicate over native frames; pollEvery native frames per poll */
const waitFor = async (pred, maxNative, pollEvery = 2) => {
    for (let n = 0; n < maxNative * T; n += pollEvery) {
        await step(pollEvery); await pause();
        if (await pred()) return true;
    }
    return false;
};
/* press a button until pred holds, release, then let one game frame pass */
const pressUntil = async (b, pred, maxNative) => {
    await btn(b, 'press');
    const got = await waitFor(pred, maxNative, 2);
    await btn(b, 'release');
    const f0 = await u16(S.frame);
    await waitFor(async () => (((await u16(S.frame)) - f0) & 0xFFFF) >= 1, 200, 2);
    return got;
};
/* press, hold across at least one game frame, release, then wait for pred (release-edge actions) */
const releaseTap = async (b, pred, maxNative) => {
    await btn(b, 'press');
    await frames(1);
    await step(2); await pause();
    await btn(b, 'release');
    return waitFor(pred, maxNative, 2);
};
const frames = async n => {
    const f0 = await u16(S.frame);
    await waitFor(async () => (((await u16(S.frame)) - f0) & 0xFFFF) >= n, 200 + n * 20, 2);
};

/* ---- boot -> attract -> START -> map ---- */
const booted = await waitFor(async () => (await u16(S.frame)) >= 2, 600);
if (!booted) { console.error('FAIL  ROM did not reach the main loop'); process.exit(1); }
isCgb = (await u8(S.cgb)) ? 1 : 0;
T = isCgb ? 1 : 4;
const kind = isCgb ? 'gbc' : 'dmg';
console.log(`running ${kind} full-race checks`);
check(await waitFor(async () => (await u8(S.demo)) === 1 && (await u8(S.legReq)) === 0, 400), 'attract demo running');
const map1 = await pressUntil('start', async () => (await u8(S.demo)) === 0 && (await u8(S.mapPend)) === 1, 400);
check(map1, 'START leaves attract for the map');
check(await waitFor(async () => (await u8(S.mapReq)) === 0, 400) && await waitFor(async () => (await u8(S.lock)) === 0 && (await u8(S.mapPick)) === 1, 400), 'map screen entered, unlocked and destination picked');

/* ---- leg 1: start, arrival (distance 0) -> WELCOME tune -> leg end -> map ---- */
const leg1 = await pressUntil('a', async () => (await u8(S.mapPend)) === 0, 300);
check(leg1, 'leg 1 started from the map (A)');
check(await waitFor(async () => { const z = await zp(); return (z[0x37] | z[0x38]) !== 0; }, 200), 'leg 1 driving: leg timer loaded');
const z1 = await zp();
check(z1[0x02] > 0 && (z1[0x37] | z1[0x38]) !== 0, `leg 1 driving (timer ${z1[0x38]}:${z1[0x37]})`);
check(await waitFor(async () => (await u8(S.sprSet)) === 21, 200), 'leg 1: sprite LEG set uploaded');
await shot('leg1');
/* arrival: remaining distance $39/$3A = 0 -> gb_city_step sets $6C=$90 and $5D=1 (WELCOME tune) */
await zpSet(0x39, 0); await zpSet(0x3A, 0);
const arrived = await waitFor(async () => { const z = await zp(); return z[0x5D] !== 0 && z[0x6C] === 0x90; }, 200);
check(arrived, 'arrival branch: $5D tune 1 and $6C=$90 (WELCOME tune)');
const zArr = await zp();
check((zArr[0x5C] & 0x80) !== 0 && zArr[0x5D] !== 0, 'arrival: player flag set, tune running ($5D)');
check(await waitFor(async () => (await u8(S.msg)) === 1 || (await u8(S.msg)) <= 15, 100), 'arrival: message line selected');
await shot('welcome');
const dest1 = z1[0x3D] & 0x1F;
/* finish the arrival tune: player tune cursor goes 1..$5F (step 2 frames); poke just before wrap */
await zpSet(0x14, 0); await zpSet(0x5D, 0x5F);
const legEnd = await waitFor(async () => (await u8(S.mapPend)) === 1, 200);
check(legEnd, 'tune end -> gb_map_leg_end: g_map_pend 1');
const zEnd = await zp();
check((zEnd[0x3C] & 0x1F) === dest1, `leg end: from city $3C = leg 1 destination (${dest1} -> ${zEnd[0x3C] & 0x1F})`);
check((zEnd[0x3E] & 0x80) !== 0, 'leg end: $3E bit 7 set again (SEC/ROR $3E)');
const place1 = await u8(S.place);
check(place1 >= 1 && place1 <= 11, `leg end: g_flow_place = rank ${place1}`);
const mapAfterLeg1 = await waitFor(async () => (await u8(S.mapReq)) === 0 && (await u8(S.lock)) === 0 && (await u8(S.mapPick)) === 1, 400);
check(mapAfterLeg1, 'map screen re-entered after leg end (unlocked, destination picked)');
await shot('map_after_leg1');
/* next leg */
const leg2 = await pressUntil('a', async () => (await u8(S.mapPend)) === 0, 300);
check(leg2, 'leg 2 started from the map (A)');
check(await waitFor(async () => { const z = await zp(); return (z[0x37] | z[0x38]) !== 0 && ((z[0x02] + 1) & 0xff) !== 0; }, 400), 'leg 2 driving: leg timer loaded');
const z2 = await zp();
check(z2[0x02] !== 0 && (z2[0x37] | z2[0x38]) !== 0, `leg 2 driving (timer ${z2[0x38]}:${z2[0x37]}, dest ${z2[0x3D] & 0x1F})`);
check(((z2[0x3D] & 0x1F) !== dest1), `leg 2 destination changed (${dest1} -> ${z2[0x3D] & 0x1F})`);
await shot('leg2');

/* ---- timeout leg -> DISQUALIFIED final standings prompt -> soft reset ---- */
/* gb_avg_mph() at leg end divides the odometer BCD by the ET BCD in a decimal subtraction loop:
 * with ET = 1 (the few frames run so far) a 2441-mile odometer would need thousands of loop
 * iterations; give the test a realistic ET (all bytes high -> one iteration) */
await zpSet(0x71, 0x01); await zpSet(0x72, 0x23); await zpSet(0x73, 0x45);
await zpSet(0x37, 0); await zpSet(0x38, 0);
const timedOut = await waitFor(async () => { const z = await zp(); return z[0x5D] !== 0 && (z[0x5C] & 0x80) === 0 && (await u8(S.statusIdx)) === 5; }, 200);
check(timedOut, 'timer zero -> gb_timer_out: tune 1, $5C cleared, status 5 (DISQUALIFIED)');
await shot('timeout');
await zpSet(0x14, 0); await zpSet(0x5D, 0x21);   /* non-player tune target $22 */
const toMap2 = await waitFor(async () => (await u8(S.mapPend)) === 1 && (await u8(S.mapReq)) === 0, 300);
check(toMap2, 'timeout tune end -> leg end -> map screen');
if (!toMap2 && process.env.GB_DEBUG) await dump('toMap2');
/* timeout leg ends the race ($5C player flag is clear, so the map's A start cannot fire) */
/* g_flow_msg >= $7A -> final standings (DISQUALIFIED, $AE=10 -> phase 3 prompt) */
await wr(S.flowMsg, [0x7A]);
const finals1 = await waitFor(async () => (await u8(S.screen)) === 1, 300);
check(finals1, 'timeout: g_flow_msg >= $7A -> final standings (g_flow_screen 1)');
await waitFor(async () => { const z = await zp(); return z[0xAE] === 10; }, 100);
check((await zp())[0xAE] === 10, 'disqualified: ZP $AE = 10 (rank 10)');
const ph3 = await waitFor(async () => (await u8(S.phase)) === 3, 300);
check(ph3, 'disqualified: prompt rows handed over -> g_stand_phase 3');
await shot('disq_prompt');
await frames(1);
const ph4 = await waitFor(async () => (await u8(S.phase)) === 4, 200);
check(ph4, 'disqualified: pad released -> g_stand_phase 4');
const px = await pressUntil('start', async () => (await u8(S.demo)) !== 0, 400);
check(px && (await u8(S.screen)) === 0 && (await u8(S.mapPend)) === 0, 'disqualified prompt: START -> soft reset to attract');
check(await waitFor(async () => (await u8(S.legReq)) === 0 && (await u8(S.demo)) === 1, 400), 'attract demo runs after the soft reset');

/* ---- race completed -> final standings + name entry -> soft reset ---- */
await pressUntil('start', async () => (await u8(S.demo)) === 0 && (await u8(S.mapPend)) === 1, 400);
check(await waitFor(async () => (await u8(S.mapReq)) === 0 && (await u8(S.lock)) === 0 && (await u8(S.mapPick)) === 1, 400), 'fresh game: map ready');
check(await pressUntil('a', async () => (await u8(S.mapPend)) === 0, 300), 'fresh game: leg started');
check(await waitFor(async () => { const z = await zp(); return z[0x02] > 0 && (z[0x37] | z[0x38]) !== 0; }, 400), 'fresh game: driving');
/* arrival -> tune -> leg end -> map */
await zpSet(0x39, 0); await zpSet(0x3A, 0);
check(await waitFor(async () => { const z = await zp(); return z[0x5D] !== 0 && z[0x6C] === 0x90; }, 200), 'fresh game: arrival branch');
await zpSet(0x14, 0); await zpSet(0x5D, 0x5F);
check(await waitFor(async () => (await u8(S.mapPend)) === 1 && (await u8(S.mapReq)) === 0, 300), 'fresh game: map after leg');
check(await waitFor(async () => (await u8(S.lock)) === 0, 300), 'fresh game: map unlocked');
/* arrive at the route end: from $3C = route end city $36 -> game over -> status 6 RACE COMPLETED */
const zR = await zp();
await zpSet(0x3C, zR[0x36]);
const over = await waitFor(async () => { const z = await zp(); return (z[0x5C] & 0x80) === 0 && (await u8(S.statusIdx)) === 6; }, 400);
check(over, 'route end: game over -> status 6 (RACE COMPLETED), player flag cleared');
await wr(S.flowMsg, [0x7A]);
await zpSet(0x71, 0); await zpSet(0x72, 0); await zpSet(0x73, 0);   /* ET 00:00:00 -> rank 0 */
const finals2 = await waitFor(async () => (await u8(S.screen)) === 1, 300);
check(finals2, 'completed: final standings opened (g_flow_screen 1)');
const rank = await waitFor(async () => (await zp())[0xAE] === 0, 200);
check(rank, 'completed: standings rank 0 (ZP $AE = 0), name-entry phase');
check(await waitFor(async () => (await u8(S.phase)) === 0 && (await u8(S.cur)) === 0, 400), 'name entry: phase 0, cell 0');
const name0 = await rd(S.name, 21);
check(name0[17] === 0x2C && name0[18] === 0x2C && name0[19] === 0x2D && name0[20] === 0x2D, `name entry: date placeholders m/m/d/d (${name0.slice(17).join(',')})`);
check(await waitFor(async () => (await u8(S.lock)) === 0, 300), 'name entry: picker unlocked');
await shot('name_entry');
/* UP -> glyph 1, A -> cell 0 = 1, moves to cell 1 (glyph resets to blank); UP -> glyph 1; A -> cell 1 = 1 */
check(await pressUntil('up', async () => (await u8(S.ch)) === 1, 200), 'name entry: UP -> glyph 1');
check(await pressUntil('a', async () => { const n = await rd(S.name, 21); return n[0] === 1 && (await u8(S.cur)) === 1; }, 200), 'name entry: A commits cell 0 = 1, moves to cell 1');
check(await waitFor(async () => (await u8(S.ch)) === 0, 200), 'name entry: new cell starts blank (g_stand_ch 0)');
check(await pressUntil('up', async () => (await u8(S.ch)) === 1, 200), 'name entry: UP -> glyph 1');
check(await pressUntil('a', async () => { const n = await rd(S.name, 21); return n[1] === 1 && (await u8(S.cur)) === 2; }, 200), 'name entry: A commits cell 1 = 1, moves to cell 2');
await shot('name_typed');
check(await pressUntil('start', async () => (await u8(S.cur)) === 17, 200), 'name entry: START finishes the name -> date cell 17');
check(await pressUntil('start', async () => (await u8(S.cur)) === 21, 200), 'name entry: START finishes the date -> commit (cell 21)');
const committed = await waitFor(async () => (await u8(S.phase)) >= 1, 200);
check(committed, 'name entry: committed -> prompt phase');
const phC = await waitFor(async () => (await u8(S.phase)) === 3 || (await u8(S.phase)) === 4, 400);
check(phC, 'name entry: prompt rows handed over -> phase 3/4');
await shot('final_prompt');
check(await waitFor(async () => (await u8(S.phase)) === 4, 200), 'name entry: pad released -> phase 4');
/* record row 0 of route 1 in SRAM: player name cells converted to record bytes */
let sramOk = false;
try {
    const rec = await rdArea(3, 0, 25);
    sramOk = rec[0] !== 0 && rec[1] !== 0;
    console.log(`  sram record route1 row0: ${rec.join(',')}`);
} catch (e) { console.log('  sram read not available: ' + e.message); }
check(sramOk, 'name commit: record row 0 written in SRAM ($A000)');
const pxe = await pressUntil('start', async () => (await u8(S.demo)) !== 0, 400);
check(pxe && (await u8(S.screen)) === 0 && (await u8(S.mapPend)) === 0, 'final standings START -> soft reset to attract');
check(await waitFor(async () => (await u8(S.demo)) === 1 && (await u8(S.legReq)) === 0, 400), 'attract demo runs after the final standings reset');

/* ---- route view (map START release edge) ---- */
await pressUntil('start', async () => (await u8(S.demo)) === 0 && (await u8(S.mapPend)) === 1, 400);
check(await waitFor(async () => (await u8(S.mapReq)) === 0 && (await u8(S.lock)) === 0 && (await u8(S.arm)) !== 0, 400), 'route view: fresh map ready, arm set');
const rsel = await releaseTap('start', async () => (await u8(S.screen)) === 2, 300);
check(rsel, 'map START release -> route view (g_flow_screen 2)');
check(await waitFor(async () => { const v = await u8(S.view); return v === (await u8(S.route)); }, 200), `route view: g_stand_view = g_flow_route (${await u8(S.view)})`);
await waitFor(async () => (await u8(S.lock)) === 0, 300);
await shot('route_view');
check(await pressUntil('down', async () => (await u8(S.view)) === 2, 300), 'route view: DOWN -> next route (view 2)');
await waitFor(async () => (await u8(S.lock)) === 0, 300);
check(await pressUntil('b', async () => (await u8(S.screen)) === 0, 300), 'route view: B -> back to the map (screen 0)');
check(await waitFor(async () => (await u8(S.mapReq)) === 0 && (await u8(S.lock)) === 0, 400), 'route view: map screen ready again');
check(await releaseTap('start', async () => (await u8(S.screen)) === 2, 300), 'route view opened again (START release)');
check(await waitFor(async () => (await u8(S.lock)) === 0, 300), 'route view: unlocked');
check(await pressUntil('down', async () => (await u8(S.view)) === 2, 300), 'route view: view 2 selected');
await waitFor(async () => (await u8(S.lock)) === 0, 300);
const newRoute = await pressUntil('up', async () => { const ng = await u8(S.newgame); return ng === 0 && (await u8(S.route)) === 2 && (await u8(S.screen)) === 0; }, 400);
check(newRoute, 'route view: UP -> new game on route 2 (g_flow_newgame consumed, g_flow_route 2)');
const zN = await zp();
const stN = await u8(S.statusIdx);
check(zN[0x5C] === 0xFF && stN <= 10, `route 2: new game state ($5C=$FF, status ${stN})`);
check(await waitFor(async () => (await u8(S.mapReq)) === 0 && (await u8(S.lock)) === 0, 400), 'route 2: map screen ready');
await shot('route2_map');

if (fails) { console.log(`FAILED: ${fails} of ${checks + fails} checks (${kind})`); process.exit(1); }
console.log(`PASS: ${checks} checks (${kind})`);
