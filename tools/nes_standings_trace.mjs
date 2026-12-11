/*
 * nes_standings_trace.mjs - Stage 6 S5-S7: Mesen state / pixel trace of the BUILT ROM: final standings, name entry,
 * "press any key", route view (START release), and that the map and the road come back unchanged.
 *
 *   node tools/nes_standings_trace.mjs        # starts its own MesenCE-MCP on :9100 and stops only that PID
 *   then: python -I -B tools/nes_standings_trace_check.py      (pixels of the screenshots)
 *
 * Pokes (shortcuts, as nes_race_trace.mjs): arrival = $3A/$39 = 0; goal = city_to g_3D; ET g_71-g_73; total miles g_6F/g_70;
 * timeout = timer 0:01.  Buttons go through the pad test hook.  A Lua hook counts $2006/$2007 writes made while the
 * map or a standings screen is up, with rendering on, outside vblank.  Screenshots and cases: shots/standings/.
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol, stepFrames } from '../tests/mcp_client.mjs';
import { ROOT, NOI, startMesen, stopMesen, loadRom, hardResetPaused, exitAttract } from '../tests/nes_probe.mjs';

const PAD = { A: 0x80, B: 0x40, SEL: 0x20, START: 0x10, UP: 0x08, DOWN: 0x04, LEFT: 0x02, RIGHT: 0x01 };
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n) & 0xFFFF;
const OUT = path.join(ROOT, 'shots', 'standings');
const CHARS = ' ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:/!?=md';
const FIELDS = ['g_02', 'g_map_pend', 'g_map_pick', 'g_5C', 'g_5D', 'g_3C', 'g_3D', 'g_37', 'g_38', 'g_39', 'g_3A', 'g_23', 'g_35',
    'g_goal', 'g_route', 'g_status', 'g_place', 'g_screen', 'g_AE', 'g_msg', 'g_6E', 'g_6F', 'g_70', 'g_71', 'g_72', 'g_73',
    'g_mph0', 'g_mph1', 'g_mph2', 'g_A2', 'g_A3', 'g_visit', 'g_C9', 'g_AD', 'g_F3', 'g_F4', 'g_A8', 'g_newgame', 'st_cur',
    'st_phase', 'st_view', 'st_lock', 'st_arm', 'st_ch', '_map_req', 'g_14'];
const RACE = ['g_3C', 'g_3D', 'g_5C', 'g_5D', 'g_37', 'g_38', 'g_39', 'g_3A', 'g_23', 'g_35', 'g_goal', 'g_route', 'g_status',
    'g_place', 'g_msg', 'g_6E', 'g_6F', 'g_70', 'g_71', 'g_72', 'g_73', 'g_A2', 'g_A3', 'g_visit', 'g_C9', 'g_AD', 'g_F3', 'g_F4',
    'g_A8', 'g_map_pick', 'g_map_pend'];

const results = [], shots = [];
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
    v.name = Array.from({ length: 21 }, (_, i) => CHARS[rd(S('st_name') + i)] ?? '~').join('');
    v.oam = ram.slice(0, 256);
    return v;
}
const poke = (n, ...b) => writeBytes(S(n), b);
const setPad = p => poke('_rd_test_pad', p);
const step = async (n = 1) => { await callTool('mesen_step', { cpuType: 'Nes', count: n, stepType: 'PpuFrame' }); };
async function run(n, pad = 0) { await setPad(pad); await step(n); return state(); }
async function press(pad, after = 4) { await setPad(pad); await step(2); await setPad(0); await step(after); return state(); }
const vram = async (a, n) => Array.from(await readBytes(a, n, 'NesPpuMemory'));
const bcd = v => ((v / 10 | 0) << 4) | (v % 10);

/* screenshot once (g_02 & 31) is inside [lo, lo + 2]: prompt phase = bit 4, cursor phase = bit 3.  The picture lags the
   counter by a few frames (colours: one NMI; cursor: the vblank gate), so lo = 5 / 13 / 21, well inside a phase. */
async function shotAt(name, lo, extra = {}) {
    let s = await state();
    for (let i = 0; i < 80; i++) {
        const p = s.g_02 & 31;
        if (p >= lo && p <= lo + 2) break;
        s = await run(1);
    }
    return shot(name, s, extra);
}
async function shot(name, s = null, extra = {}) {
    s = s ?? await state();
    fs.mkdirSync(OUT, { recursive: true });
    await callTool('mesen_take_screenshot', { outputFile: path.join(OUT, `${name}.png`) });
    if (s.g_screen) {
        const player = s.g_screen === 1 && s.g_AE < 10;
        shots.push({
            file: `${name}.png`, route: s.g_screen === 2 ? s.st_view : s.g_route, final: s.g_screen === 1,
            ae: s.g_screen === 1 ? s.g_AE : 11, status: s.g_status,
            et: `${s.g_71 & 15}${(s.g_72 >> 4)}${s.g_72 & 15}:${s.g_73 >> 4}${s.g_73 & 15}`,
            mph: s.g_mph0 * 100 + s.g_mph1 * 10 + s.g_mph2,
            miles: [s.g_6E, s.g_6F, s.g_70].reduce((a, b) => a * 100 + (b >> 4) * 10 + (b & 15), 0),
            name: s.name.slice(0, 17), date: `${s.name.slice(17, 19)}/${s.name.slice(19, 21)}`,
            phase: s.st_phase, frame: s.g_02,
            cursor: player && s.st_phase === 0 ? [s.st_cur, CHARS[s.st_ch], !(s.g_02 & 8)] : null, ...extra,
        });
    }
    return s;
}

const LUA = () => `
local mask, bad, total, first = 0, 0, 0, 0
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
emu.addMemoryCallback(function(a, v) mask = v end, emu.callbackType.write, 0x2001)
local function w()
  if rd(${S('g_map_pend')}) == 0 or rd(${S('g_screen')}) > 2 then return end
  total = total + 1
  local sl = emu.getState()["ppu.scanline"]
  if (mask & 0x18) ~= 0 and not (sl >= 241 and sl <= 260) then
    bad = bad + 1
    if first == 0 then first = sl + 1000 end
  end
end
emu.addMemoryCallback(w, emu.callbackType.write, 0x2006)
emu.addMemoryCallback(w, emu.callbackType.write, 0x2007)
emu.addEventCallback(function()
  local m = emu.memType.nesMemory
  emu.write(0x07C0, bad & 255, m); emu.write(0x07C1, (bad >> 8) & 255, m)
  emu.write(0x07C2, total & 255, m); emu.write(0x07C3, (total >> 8) & 255, m); emu.write(0x07C4, (total >> 16) & 255, m)
  emu.write(0x07C5, first & 255, m); emu.write(0x07C6, (first >> 8) & 255, m)
end, emu.eventType.endFrame)
emu.log("ppu hook armed")
`;
let ppuBad = 0, ppuTotal = 0, ppuFirst = 0, armed = false;
async function armPpu() {
    const log = await callTool('mesen_run_lua_script', { code: LUA(), waitMs: 500, persistent: true });
    if (!/ppu hook armed/.test(log)) throw new Error(`Lua hook did not arm: ${String(log).slice(0, 300)}`);
    armed = true;
}
/* a hard reset drops the Lua hook: add up its counts, reset, arm it again */
async function ppuSum() {
    const b = await readBytes(0x07C0, 7);
    ppuBad += b[0] | b[1] << 8;
    ppuTotal += b[2] | b[3] << 8 | b[4] << 16;
    ppuFirst = ppuFirst || (b[5] | b[6] << 8);
}

async function boot() {
    if (armed) await ppuSum();
    await hardResetPaused();
    await armPpu();
    await stepFrames(90);
    await poke('_rd_test_ctl', 1);
    await setPad(0);
    await step(4);
    await exitAttract(S);                       // the ROM boots into the attract demo: end it -> map pending, new game
    return state();
}
async function startLeg() {
    await press(PAD.A, 4);
    let s = await state();
    for (let i = 0; i < 20 && s.g_map_pend; i++) s = await run(2);
    return run(20);
}
/* what the map upload writes: NT0, $0000, the $1000 slots 0-31 and 44-121, the marker sprites */
async function mapPicture() {
    const s = await run(40);
    return {
        nt: await vram(0x2000, 1024), c0: await vram(0x0000, 4096),
        c1: [...await vram(0x1000, 512), ...await vram(0x12C0, 1248)], mk: s.oam.slice(240, 256),
    };
}
async function roadPicture() {
    return {
        nt: await vram(0x2000, 1024), c0: await vram(0x0000, 4096),
        c1: [...await vram(0x1000, 512), ...await vram(0x12C0, 1248)],
    };
}
const diffs = (a, b) => Object.keys(a).map(k => [k, a[k].reduce((n, v, i) => n + (v !== b[k][i]), 0)]).filter(x => x[1]);

/* arrive at the route's goal with ET (hours, minutes) and total miles before this leg */
async function finish(hh, mm, milesBefore) {
    let s = await startLeg();
    if (s.g_35 === 4) await poke('g_3D', s.g_goal);
    await poke('g_71', bcd(hh / 100 | 0)); await poke('g_72', bcd(hh % 100)); await poke('g_73', bcd(mm));
    if (milesBefore !== undefined) {
        await poke('g_6E', bcd(milesBefore / 10000 | 0)); await poke('g_6F', bcd(milesBefore / 100 % 100 | 0));
        await poke('g_70', bcd(milesBefore % 100));
    }
    await poke('g_3A', 0); await poke('g_39', 0);
    for (let i = 0; i < 8 && !s.g_5D; i++) s = await run(1);
    for (let i = 0; i < 500 && !s.g_map_pend; i++) s = await run(1);
    for (let i = 0; i < 400 && !s.g_screen; i++) s = await run(1);
    return run(16);
}

async function typeName(word) {
    let s;
    for (const ch of word) {
        const i = CHARS.indexOf(ch), up = i <= 19;
        for (let k = 0; k < (up ? i : 39 - i); k++) s = await press(up ? PAD.UP : PAD.DOWN, 2);
        s = await press(PAD.A, 3);
    }
    return s;
}

async function main() {
    await startMesen();
    try {
        await loadRom();
        let s = await boot();
        const bootMap = await mapPicture();
        await shot('00_boot_map');
        s = await startLeg();
        const bootRoad = await roadPicture();

        // ================= S5: completed, rank 3 (route 1)
        s = await boot();
        s = await finish(20, 30, 1965);
        check('completed rank 3: standings up (g_screen 1, row 2, entry running, all sprites off)',
            s.g_screen === 1 && s.g_AE === 2 && s.st_phase === 0 && s.oam.filter((v, i) => i % 4 === 0).every(y => y === 0xF0),
            `screen ${s.g_screen} row ${s.g_AE} phase ${s.st_phase} mph ${s.g_mph0}${s.g_mph1}${s.g_mph2}`);
        s = await run(30);
        await shotAt('01_completed_rank3_cursor_on', 5);
        await shotAt('02_completed_rank3_cursor_off', 13);
        await shotAt('03_completed_rank3_prompt_inverse', 21);
        // title colour and prompt palette follow the frame counter
        const pals = new Set(); let palBad = 0;
        for (let i = 0; i < 40; i++) {
            s = await run(1);
            const p = await vram(0x3F00, 16);
            pals.add(p[9]);
            const hi = (s.g_02 & 16) !== 0;
            const prevHi = ((s.g_02 - 2) & 16) !== 0;
            if ((s.g_02 & 15) > 2 && hi === prevHi && !(p[6] === (hi ? 0x30 : 0x01) && p[7] === (hi ? 0x01 : 0x30))) palBad++;
        }
        check('title colour cycles and the prompt colours swap every 16 frames (PPU palette)', pals.size >= 4 && palBad === 0,
            `${pals.size} title colours, ${palBad} bad prompt frames`);

        // ================= S6: name entry
        s = await press(PAD.UP, 3);
        check('Up spins the letter (blank -> A)', s.st_ch === 1 && s.st_cur === 0);
        s = await press(PAD.DOWN, 3);
        s = await press(PAD.DOWN, 3);
        check('Down wraps (blank -> hyphen)', CHARS[s.st_ch] === '-');
        s = await press(PAD.UP, 3);
        s = await typeName('MIKE');
        check('typed MIKE', s.name.startsWith('MIKE ') && s.st_cur === 4, `"${s.name}" cur ${s.st_cur}`);
        await shotAt('04_entry_mike_cursor', 5);
        s = await press(PAD.UP, 3);
        for (let i = 0; i < 4; i++) s = await press(PAD.UP, 3);
        await shotAt('05_entry_picking_E', 5);
        s = await press(PAD.B, 4);
        check('B deletes one character', s.name.startsWith('MIK  ') && s.st_cur === 3, `"${s.name}" cur ${s.st_cur}`);
        s = await typeName('E');
        s = await press(PAD.START, 4);
        check('START finishes the name: cursor on the first date digit', s.st_cur === 17 && s.name.startsWith('MIKE '), `cur ${s.st_cur}`);
        for (let i = 0; i < 4; i++) { if (i === 1) for (let k = 0; k < 4; k++) s = await press(PAD.UP, 2); if (i === 2) s = await press(PAD.UP, 2); if (i === 3) for (let k = 0; k < 2; k++) s = await press(PAD.UP, 2); if (i < 3) s = await press(PAD.A, 4); }
        await shotAt('06_entry_date_cursor', 5);
        // the last digit with A held on: nothing more may happen
        await setPad(PAD.A); await step(30);
        s = await state();
        check('4th digit ends the entry (04/12); A held does not start the new game',
            s.st_phase === 3 && s.name.slice(17) === '0412' && s.g_newgame === 0 && s.g_screen === 1, `phase ${s.st_phase} date ${s.name.slice(17)}`);
        s = await run(40);
        check('released: waiting for a press', s.st_phase === 4 && s.g_screen === 1);
        await shotAt('07_press_any_key', 5);
        await shotAt('08_press_any_key_inverse', 21);
        s = await press(PAD.A, 40);
        check('press: new game on the same route, back on the map', s.g_screen === 0 && s.g_route === 1 && s.g_map_pend === 1 && s.g_5C === 0xFF && s.g_3C === 12 && s.g_6F === 0,
            `screen ${s.g_screen} route ${s.g_route} from ${s.g_3C}`);
        let d = diffs(bootMap, await mapPicture());
        check('map after the standings = the boot map (NT0, $0000, $1000 map slots, markers)', d.length === 0, JSON.stringify(d));
        await shot('09_new_game_map');
        s = await startLeg();
        d = diffs(bootRoad, await roadPicture());
        check('road after the standings = the road after a fresh boot (NT0, $0000, $1000 map slots)', d.length === 0, JSON.stringify(d));
        await shot('10_new_game_road');

        // ================= S5: disqualified, and completed outside the table
        s = await boot();
        s = await startLeg();
        await poke('g_37', 1); await poke('g_38', 0);
        for (let i = 0; i < 90 && !s.g_5D; i++) s = await run(1);
        for (let i = 0; i < 500 && !s.g_screen; i++) s = await run(1);
        s = await run(60);
        check('disqualified: standings without a row, waiting for a press', s.g_screen === 1 && s.g_AE === 10 && s.g_status === 5 && s.st_phase === 4);
        await shotAt('11_disqualified', 5);
        s = await press(PAD.B, 60);
        check('disqualified: press -> new game, B held does not move the pick', s.g_screen === 0 && s.g_5C === 0xFF && s.g_3D === 14, `to ${s.g_3D}`);
        check('new game after a timeout: tune delay $14 = 0 (warm_start clears it)', s.g_14 === 0, `g_14 ${s.g_14}`);

        s = await boot();
        s = await finish(99, 0, 1965);
        check('completed outside the table: row 10, waiting for a press', s.g_screen === 1 && s.g_AE === 10 && s.g_status === 6);
        s = await run(40);
        await shotAt('12_completed_not_ranked', 5);

        // rank 1 and rank 10 of the table
        for (const [hh, mm, row, name] of [[10, 0, 0, '13_rank1'], [27, 0, 9, '14_rank10']]) {
            s = await boot();
            s = await finish(hh, mm, 1965);
            s = await run(30);
            check(`rank ${row + 1}: player row ${row}`, s.g_screen === 1 && s.g_AE === row, `row ${s.g_AE}`);
            await shotAt(name, 5);
        }

        // ================= S7: route view (START release) on the map, and SELECT+A as the leg-end shortcut
        s = await boot();
        s = await startLeg();
        s = await press(PAD.SEL | PAD.A, 30);
        check('SELECT+A ended the leg', s.g_map_pend === 1 && s.g_screen === 0);
        const before = Object.fromEntries(RACE.map(f => [f, s[f]]));
        const legMap = await mapPicture();
        // SELECT from driving, released on the map: nothing
        s = await startLeg();
        await setPad(PAD.SEL); await step(4); await setPad(PAD.SEL | PAD.A); await step(3); await setPad(PAD.SEL); await step(40);
        s = await run(30);
        check('SELECT+A held into the map, then released: no route view', s.g_screen === 0 && s.g_map_pend === 1, `screen ${s.g_screen}`);
        await setPad(PAD.SEL); await step(3); await setPad(PAD.SEL | PAD.A); await step(3); await setPad(PAD.SEL); await step(3);
        s = await run(10);
        check('SELECT+A on the map does nothing', s.g_screen === 0 && s.g_map_pend === 1);

        s = await boot();
        s = await startLeg();
        s = await press(PAD.SEL | PAD.A, 30);
        s = await run(30);
        const race0 = RACE.map(f => s[f]);
        const map0 = await mapPicture();
        await setPad(PAD.START); await step(30);
        s = await state();
        check('START held: still the map', s.g_screen === 0);
        s = await run(30);
        check('START release: route view of the current route', s.g_screen === 2 && s.st_view === 1 && s.g_route === 1);
        await shotAt('15_view_route1', 5);
        for (const [r, n] of [[2, '16_view_route2'], [3, '17_view_route3'], [4, '18_view_route4'], [1, '19_view_route1_again']]) {
            s = await press(PAD.DOWN, 30);
            check(`Down: route ${r}`, s.g_screen === 2 && s.st_view === r && s.g_route === 1);
            await shotAt(n, 5);
        }
        await shotAt('20_view_prompt_inverse', 21);
        s = await press(PAD.DOWN, 30);                      // route 2 shown, then cancel
        await setPad(PAD.B); await step(60);
        s = await state();
        check('B (held): back to the map, the pick does not move', s.g_screen === 0 && s.g_3D === race0[1], `to ${s.g_3D}`);
        s = await run(40);
        const changed = RACE.filter((f, i) => s[f] !== race0[i] && f !== 'g_msg' && f !== 'g_C9');
        check('B: the race is untouched', changed.length === 0, changed.map(f => `${f} ${s[f]}`).join(', '));
        d = diffs(map0, await mapPicture());
        check('map after the route view = the map before it', d.length === 0, JSON.stringify(d));
        await shot('21_map_after_view');
        s = await startLeg();
        check('the race goes on after the view: A starts the picked leg', s.g_map_pend === 0 && s.g_5C === 0xFF);

        // Up on each route = new game there; the Tour included
        const want = { 2: [0, 24, 4], 3: [6, 17, 4], 4: [0, 0x1B, 0], 1: [12, 11, 4] };
        for (const r of [2, 3, 4, 1]) {
            s = await boot();
            await setPad(PAD.START); await step(3);
            s = await run(30);
            for (let i = 1; i < (r === 1 ? 5 : r); i++) s = await press(PAD.DOWN, 24);
            await setPad(PAD.UP); await step(50);
            s = await state();
            const [from, goal, mode] = want[r];
            check(`Up: new game on route ${r} (held Up does not move the pick)`,
                s.g_screen === 0 && s.g_route === r && s.g_3C === from && s.g_goal === goal && s.g_35 === mode && s.g_5C === 0xFF && s.g_map_pick === 1,
                `route ${s.g_route} from ${s.g_3C} goal ${s.g_goal} to ${s.g_3D}`);
            const to = s.g_3D;
            s = await run(40);
            check(`route ${r}: pick unchanged after release`, s.g_3D === to);
            await shot(`22_new_game_route${r}_map`);
        }

        // ================= Tour finish with a player row (MILES column)
        s = await boot();
        await poke('g_route', 4); await poke('g_newgame', 1);
        s = await run(30);
        const last = 24, mask = 0x01FFFFFF & ~(1 << last);
        await writeBytes(S('g_visit'), [mask & 0xFF, (mask >> 8) & 0xFF, (mask >> 16) & 0xFF, (mask >>> 24) & 0xFF]);
        await poke('g_goal', 0x32);
        await poke('g_3D', last);
        s = await startLeg();
        await poke('g_71', 0); await poke('g_72', 0x80); await poke('g_73', 0x05);
        await poke('g_6E', 0x01); await poke('g_6F', 0x00); await poke('g_70', 0x00);
        await poke('g_3A', 0); await poke('g_39', 0);
        for (let i = 0; i < 8 && !s.g_5D; i++) s = await run(1);
        for (let i = 0; i < 600 && !s.g_screen; i++) s = await run(1);
        s = await run(40);
        check('Tour finish: standings with a player row', s.g_screen === 1 && s.g_AE < 10 && s.g_route === 4, `row ${s.g_AE}`);
        s = await typeName('ABCDEFGHIJKLMNOPQ');
        check('17 name characters move the cursor to the date', s.st_cur === 17 && s.name.startsWith('ABCDEFGHIJKLMNOPQ'), `cur ${s.st_cur}`);
        await shotAt('23_tour_entry', 5);
        s = await press(PAD.START, 6);
        s = await run(40);
        check('START on the date ends the entry', s.st_phase === 4 && s.name.slice(17) === 'mmdd', `date ${s.name.slice(17)}`);
        await shotAt('24_tour_done', 5);

        await ppuSum();
        check('no $2006/$2007 write with rendering on outside vblank (map and standings frames, whole run)',
            ppuBad === 0 && ppuTotal > 100000, `${ppuBad} bad of ${ppuTotal} writes${ppuFirst ? `, first at scanline ${ppuFirst - 1000}` : ''}`);
    } finally {
        try { await setPad(0); await poke('_rd_test_ctl', 0); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.writeFileSync(path.join(OUT, 'cases.json'), JSON.stringify(shots, null, 1));
    const bad = results.filter(r => !r.ok).length;
    console.log(`nes_standings_trace: ${results.length - bad} PASS / ${bad} FAIL`);
    process.exit(bad ? 1 : 0);
}

main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
