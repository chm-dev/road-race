/*
 * nes_race_trace.mjs - Stage 6 S6-2b (S1-S4): Mesen state trace of the BUILT ROM: arrival / timeout tune and leg end,
 * freeze, new game (routes 1-4), Tour marks, race end, game-over map, standings wait and rank.  State checks only.
 *
 *   node tools/nes_race_trace.mjs            # starts its own MesenCE-MCP on :9100 and stops only that PID
 *
 * Pokes (shortcuts, as the Altirra captures): arrival = $3A/$39 = 0 while driving; goal = city_to g_3D; ET g_71-g_73;
 * timeout = timer 0:01; route = g_route + g_newgame.  Screenshots: shots/s6_race/.
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol, stepFrames } from '../tests/mcp_client.mjs';
import { ROOT, NOI, startMesen, stopMesen, loadRom, hardResetPaused, exitAttract } from '../tests/nes_probe.mjs';

const PAD = { A: 0x80, B: 0x40, SEL: 0x20, START: 0x10, UP: 0x08, DOWN: 0x04, LEFT: 0x02, RIGHT: 0x01 };
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n) & 0xFFFF;
const FIELDS = ['g_02', 'g_map_pend', 'g_map_pick', 'g_5C', 'g_5D', 'g_14', 'g_37', 'g_38', 'g_39', 'g_3A', 'g_3C', 'g_3D',
    'g_5F', 'g_6D', 'g_23', 'g_29', 'g_6E', 'g_6F', 'g_70', 'g_71', 'g_72', 'g_73', 'g_35', 'g_goal', 'g_route', 'g_status',
    'g_msg', 'g_screen', 'g_AE', 'g_dfrom', 'g_dto', 'g_visit', 'g_34', 'g_hzhi', 'g_place', 'g_A2', 'g_A3', 'g_76',
    'g_1A', 'g_19', 'g_1B', 'g_20', 'g_17', 'g_79', '_tx_dirty', '_pc_wy'];

const results = [];
function check(name, ok, detail = '') {
    results.push({ name, ok: !!ok });
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  [${detail}]` : ''}`);
}

async function state() {
    const zp = await readBytes(0x0000, 0x100);
    const ram = await readBytes(0x0200, 0x600);
    const rd = a => (a < 0x100 ? zp[a] : ram[a - 0x200]);
    const v = {};
    for (const f of FIELDS) v[f] = rd(S(f));
    v.visit = [0, 1, 2, 3].reduce((m, i) => m + rd(S('g_visit') + i) * 256 ** i, 0);
    v.arrowY = ram[0x02F0 - 0x200];
    v.ringY = ram[0x02F8 - 0x200];
    return v;
}
const poke = (n, ...b) => writeBytes(S(n), b);
const setPad = p => poke('_rd_test_pad', p);
const step = async (n = 1) => { await callTool('mesen_step', { cpuType: 'Nes', count: n, stepType: 'PpuFrame' }); };
async function run(n, pad = 0) { await setPad(pad); await step(n); return state(); }
async function press(pad, after = 8) { await setPad(pad); await step(2); await setPad(0); await step(after); return state(); }

async function shot(name) {
    const dir = path.join(ROOT, 'shots', 's6_race');
    fs.mkdirSync(dir, { recursive: true });
    await callTool('mesen_take_screenshot', { outputFile: path.join(dir, name) });
}

async function boot() {
    await hardResetPaused();
    await stepFrames(90);
    await poke('_rd_test_ctl', 1);
    await setPad(0);
    await step(4);
    await exitAttract(S);                       // the ROM boots into the attract demo: end it -> map pending, new game
    return state();
}

/* A starts the leg; returns the first driving state after the road is back */
async function startLeg() {
    await press(PAD.A, 4);
    let s = await state();
    for (let i = 0; i < 20 && s.g_map_pend; i++) s = await run(2);
    return run(20);
}

/* the tune rule $A60A: one frame */
function tuneStep(d, t, player) {
    d = (d - 1) & 0xFF;
    if (d & 0x80) {
        d = player ? 2 : 7;
        t = (t + 1) & 0xFF;
        if (t === (player ? 0x60 : 0x22)) t = 0;
    }
    return [d, t];
}

/* from a tune state: step frame by frame to the map; every frame must follow the rule and the car must be frozen.
 * A frame step may land mid-logic, so a sample may equal the previous one (counted) but never anything else. */
async function runTune(first, label, midPad = 0) {
    let p = first, frames = 0, bad = 0, moved = 0, same = 0, over = 0;
    const frozen = ['g_37', 'g_38', 'g_5F', 'g_23', 'g_6D', 'g_29', 'g_39', 'g_3A', 'g_71', 'g_72', 'g_73', '_pc_wy'];
    let [d, t] = [p.g_14, p.g_5D];
    let expect = 0;
    for (let [x, y] = [d, t]; y; expect++) [x, y] = tuneStep(x, y, p.g_5C);
    for (let i = 0; i < 400; i++) {
        await setPad(i === 40 ? midPad : 0);
        await step(1);
        const c = await state();
        const dsteps = (c.g_02 - p.g_02) & 0xFF;
        if (dsteps === 0) { same++; continue; }
        frames += dsteps;
        for (let k = 0; k < dsteps && t; k++) [d, t] = tuneStep(d, t, first.g_5C);
        if (c.g_14 !== d || c.g_5D !== t) { bad++; if (bad < 4) console.log(`   ${label} frame ${frames}: $14 ${c.g_14}/${d} $5D ${c.g_5D}/${t}`); }
        if (!c.g_5D && !over) over = frames;           // the leg end itself runs longer than the step
        if (c.g_map_pend) { p = c; break; }
        for (const f of frozen) if (c[f] !== p[f]) { moved++; if (moved < 6) console.log(`   ${label} frame ${frames}: ${f} ${p[f]} -> ${c[f]}`); }
        p = c;
    }
    check(`${label}: tune follows $A60A frame by frame to the leg end`, bad === 0 && p.g_map_pend === 1 && p.g_5D === 0, `${frames} logic frames, expected ${expect}, ${same} repeats`);
    check(`${label}: $5D returns to 0 after exactly the expected logic frames`, over === expect, `${over} / ${expect}`);
    check(`${label}: car frozen during the tune (timer, speed, fuel, view, lateral, distance, ET, wheels)`, moved === 0, `${moved} changes`);
    return run(10);
}

async function main() {
    await startMesen();
    try {
        await loadRom();
        // ---- S3: boot = new game on route 1
        let s = await boot();
        check('boot: route 1 new game (from 12, to 14, goal 11, mode 4, player, fuel $2A, mark of city 12 only)',
            s.g_3C === 12 && s.g_3D === 14 && s.g_goal === 11 && s.g_35 === 4 && s.g_5C === 0xFF && s.g_23 === 0x2A && s.visit === (1 << 12) && s.g_dfrom === 12 && s.g_dto === 14,
            `from ${s.g_3C} to ${s.g_3D} goal ${s.g_goal} 5C ${s.g_5C} fuel ${s.g_23} visit ${s.visit.toString(16)}`);
        check('boot: tune delay $14', s.g_14 === Number(process.env.BOOT14 ?? 0), `g_14 ${s.g_14}`);
        // ---- S7: START release on the map opens the route view (user decision 2026-12-11; stctl.s sm_start).
        // START is no longer inert on the map, and SELECT + direction no longer change hour / fuel / radar.
        await setPad(PAD.START); await step(4);
        check('START held: still the map', (await state()).g_screen === 0);
        s = await run(10);                                   // release: the route view opens
        check('START release on the map opens the route view (S7)', (await state()).g_screen === 2);
        await press(PAD.B, 30);                              // B leaves it, back on the map
        // ---- removed helpers: SELECT + direction must not touch the race state
        const pre = await state();
        await setPad(PAD.SEL); await step(2);
        for (const p of [PAD.LEFT, PAD.RIGHT, PAD.UP, PAD.DOWN, PAD.B]) { await setPad(PAD.SEL | p); await step(3); await setPad(PAD.SEL); await step(3); }
        await setPad(0); await step(30);
        let t = await state();
        check('SELECT + direction / B helpers are gone (hour, fuel, radar unchanged)', t.g_79 === pre.g_79 && t.g_23 === pre.g_23 && t.g_17 === pre.g_17, `hour ${t.g_79} fuel ${t.g_23} radar ${t.g_17}`);
        // restore the new game so the tests below start from a clean route 1 (the block above ran on the map)
        await poke('g_newgame', 1);
        s = await run(12);

        // ---- S1: arrival tune (first tune after power on)
        s = await startLeg();
        check('A starts the boot leg', s.g_map_pend === 0 && s.g_5D === 0);
        s = await run(150, PAD.A);
        await poke('g_3A', 0); await poke('g_39', 0);
        await setPad(0);
        for (let i = 0; i < 6 && !s.g_5D; i++) s = await run(1);
        check('arrival: distance 0 starts the tune ($5D)', s.g_5D === 1 && s.g_map_pend === 0, `5D ${s.g_5D} 14 ${s.g_14}`);
        const miles0 = [s.g_6E, s.g_6F, s.g_70];
        s = await runTune(s, 'arrival 1', PAD.START);
        check('arrival 1: leg end (city_from = 14, miles added, default pick, city 14 marked, $14 = 2)',
            s.g_3C === 14 && s.g_3D !== 14 && s.g_map_pick === 1 && (s.g_6F !== miles0[1] || s.g_70 !== miles0[2]) && s.visit === ((1 << 12) | (1 << 14)) && s.g_14 === 2,
            `from ${s.g_3C} to ${s.g_3D} miles ${s.g_6E},${s.g_6F},${s.g_70} visit ${s.visit.toString(16)}`);

        // second tune: $14 = 2 from the first one
        s = await startLeg();
        await poke('g_3A', 0); await poke('g_39', 0);
        for (let i = 0; i < 6 && !s.g_5D; i++) s = await run(1);
        s = await runTune(s, 'arrival 2');

        // SELECT+A still ends a leg at once
        s = await startLeg();
        const from3 = s.g_3D;
        s = await press(PAD.SEL | PAD.A, 10);
        check('SELECT+A ends the leg while driving', s.g_map_pend === 1 && s.g_3C === from3 && s.g_5D === 0);

        // ---- timeout: SORRY tune, then the map, DISQUALIFIED, standings due with row 10
        s = await startLeg();
        const cityFrom = s.g_3C, cityTo = s.g_3D;
        await poke('g_37', 1); await poke('g_38', 0);
        for (let i = 0; i < 80 && !s.g_5D; i++) s = await run(1);
        check('timeout: $5C = 0, tune starts, status 5', s.g_5C === 0 && s.g_5D === 1 && s.g_status === 5);
        s = await runTune(s, 'timeout', PAD.START);
        check('timeout: map without a pick, city_from unchanged, FROM / TO of the leg', s.g_3C === cityFrom && s.g_dfrom === cityFrom && s.g_dto === cityTo && s.g_map_pick === 0, `${s.g_dfrom} -> ${s.g_dto}`);
        s = await press(PAD.A, 10);
        check('timeout map: A starts nothing', s.g_map_pend === 1);
        await shot('disqualified_map.png');
        s = await run(150);
        check('timeout: standings due (g_screen 1) with row 10, still a pending frame', s.g_screen === 1 && s.g_AE === 10 && s.g_map_pend === 1 && s.g_msg >= 0x7A, `screen ${s.g_screen} row ${s.g_AE} msg ${s.g_msg}`);

        // ---- S4: route finish.  ET = record of row 1 of route 1 (a tie): rank 2
        s = await boot();
        s = await startLeg();
        const rec = SYM.map_rec & 0xFFFF;                 // bank 5 data: read from the ROM file
        const rom = fs.readFileSync(path.join(ROOT, 'roms', 'road_race.nes'));
        const off = 16 + 5 * 0x4000 + (rec - 0x8000);
        const et = [rom[off + 9], rom[off + 10], rom[off + 11]];
        await poke('g_3D', 11);
        await poke('g_71', et[0]); await poke('g_72', et[1]); await poke('g_73', et[2]);
        await poke('g_3A', 0); await poke('g_39', 0);
        for (let i = 0; i < 6 && !s.g_5D; i++) s = await run(1);
        await setPad(0);
        for (let i = 0; i < 400 && !s.g_map_pend; i++) s = await run(1);
        s = await run(2);                            // the first pending sample may land inside leg_end
        const atEnd = s;
        check('route finish: game over at the leg end ($5C 0, status 6, from 11, FROM = start city 12, TO = 11)',
            s.g_5C === 0 && s.g_status === 6 && s.g_3C === 11 && s.g_dfrom === 12 && s.g_dto === 11 && s.g_screen === 0, `5C ${s.g_5C} status ${s.g_status} from ${s.g_dfrom} to ${s.g_dto} screen ${s.g_screen}`);
        let wait = 0, onMap = null;
        while (!s.g_screen && wait < 400) {
            s = await run(1); wait++;
            if (wait === 60) { onMap = s; await shot('completed_map.png'); }
        }
        check('route finish: standings due about 120 frames later with row 2 (tie with row 1 is passed)', s.g_screen === 1 && s.g_AE === 2 && wait >= 105 && wait <= 135, `wait ${wait} row ${s.g_AE} msg ${s.g_msg}`);
        check('game-over map: destination marker hidden, start ring shown', onMap && onMap.arrowY === 0xF0 && onMap.ringY !== 0xF0, `arrow ${onMap?.arrowY} ring ${onMap?.ringY}`);
        s = await run(60);
        const nend = s.g_02;
        for (const p of [PAD.A, PAD.DOWN, PAD.B, PAD.START]) s = await press(p, 12);
        s = await press(PAD.SEL | PAD.A, 12);
        check('game over (standings up): no leg starts and the race state stays on A / stick / START / SELECT+A; frames keep running',
            s.g_map_pend === 1 && s.g_3C === 11 && s.g_5C === 0 && s.g_status === 6 && s.g_02 !== nend, `pend ${s.g_map_pend} f ${nend} -> ${s.g_02}`);

        // ---- S3: new game on every route (hand-over g_newgame)
        const want = { 1: [12, 11, 4], 2: [0, 24, 4], 3: [6, 17, 4], 4: [0, 0x1B, 0] };
        for (const r of [2, 3, 1, 4]) {
            await poke('g_route', r); await poke('g_newgame', 1);
            s = await run(12);
            const [from, goal, mode] = want[r];
            check(`new game route ${r}: from ${from} goal ${goal} mode ${mode}, state reset, default pick`,
                s.g_3C === from && s.g_goal === goal && s.g_35 === mode && s.g_5C === 0xFF && s.g_screen === 0 && s.g_AE === 0 && s.g_map_pick === 1
                && s.g_dfrom === from && s.g_dto === s.g_3D && s.visit === (1 << from) && s.g_23 === 0x2A && s.g_6E === 0 && s.g_6F === 0 && s.g_70 === 0
                && s.g_71 === 0 && s.g_72 === 0 && s.g_73 === 0 && s.g_A2 === 0 && s.g_A3 === 0 && s.g_place === 0 && s.g_status !== 6,
                `from ${s.g_3C} goal ${s.g_goal} mode ${s.g_35} to ${s.g_3D} visit ${s.visit.toString(16)} status ${s.g_status}`);
        }
        // ---- Tour: marks.  Leg 1 to a new city, leg 2 back (revisit)
        const origin = s.g_3C, first = s.g_3D;
        s = await startLeg();
        s = await press(PAD.SEL | PAD.A, 10);
        check('Tour: a new city adds 1 to $36', s.g_goal === 0x1C && s.visit === ((1 << origin) | (1 << first)), `goal ${s.g_goal}`);
        await shot('tour_map.png');
        await poke('g_3D', origin);                      // by poke: drive back
        s = await startLeg();
        s = await press(PAD.SEL | PAD.A, 10);
        check('Tour: a revisited city adds nothing', s.g_goal === 0x1C && s.g_3C === origin, `goal ${s.g_goal} from ${s.g_3C}`);
        // finish: every city but one marked by poke ($36 = $32), then arrive in the last one
        const last = 24;
        const mask = 0x01FFFFFF & ~(1 << last);
        await writeBytes(S('g_visit'), [mask & 0xFF, (mask >> 8) & 0xFF, (mask >> 16) & 0xFF, (mask >>> 24) & 0xFF]);
        await poke('g_goal', 0x32);
        await poke('g_3D', last);
        s = await startLeg();
        s = await press(PAD.SEL | PAD.A, 12);
        check('Tour finish: $36 = $33, game over, FROM = last city, TO = city 26 (TOUR)', s.g_goal === 0x33 && s.g_5C === 0 && s.g_status === 6 && s.g_dfrom === last && s.g_dto === 26, `goal ${s.g_goal} from ${s.g_dfrom} to ${s.g_dto}`);
        s = await run(60);
        await shot('tour_completed_map.png');
        s = await run(100);
        check('Tour finish: standings due, marker hidden', s.g_screen === 1 && s.arrowY === 0xF0, `row ${s.g_AE}`);
    } finally {
        try { await setPad(0); await poke('_rd_test_ctl', 0); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    const bad = results.filter(r => !r.ok).length;
    console.log(`nes_race_trace: ${results.length - bad} PASS / ${bad} FAIL`);
    process.exit(bad ? 1 : 0);
}

main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
