/*
 * nes_map_screen_trace.mjs - Stage 6: Mesen trace of the map screen on the BUILT ROM (map 2 x 1,
 * docs/STAGE6_MAP_2X1_BUILD.md).  Checks: tests/host_map_screen.ps1.
 * Modes: (default) | chr | marker | text | place | mph | real | start <name>.
 *
 *   node tools/nes_map_screen_trace.mjs     # starts its own MesenCE-MCP on :9100 and stops only that PID
 *
 * Sequence (pad OFF except the events; _rd_test_ctl = 1 feeds _rd_test_pad after boot, as nes_flow_trace.mjs):
 *   1. boot (pending): 120 frames; dump PPU (NT0, CHR $0000, CHR $1000) and state; screenshot  -> pending_a.png
 *   2. pick: stick down 40 frames; SELECT+A starts the leg (road_leg_start after the restore)
 *   3. drive 60 frames; dump NT0 (must equal the road NT0 after the restore); screenshot  -> driving.png
 *   4. leg end (SELECT+A while driving) -> pending; 120 frames; dump PPU; screenshot  -> pending_b.png
 * Every frame: g_map_pend, g_map_pick, _map_req, _shadow_PPUCTRL, _bkg_scroll_x, rd_leg_req, $5D, plus the events.
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol, stepFrames, sleep } from '../tests/mcp_client.mjs';
import { ROOT, ROM, NOI, startMesen, stopMesen, loadRom, hardResetPaused, exitAttract } from '../tests/nes_probe.mjs';

const PAD = { A: 0x80, B: 0x40, SEL: 0x20, UP: 0x08 };       // B = stick DOWN; UP = stick UP (14 -> 6, step 4e)
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const SHOTS = path.join(ROOT, 'shots', 'map_screen');
const OUT_DIR = path.join(ROOT, 'build', 'map_scratch');

const FIELDS = {
    pend: 'g_map_pend', pick: 'g_map_pick', mapreq: '_map_req', ctrl: '_shadow_PPUCTRL', scx: '_bkg_scroll_x',
    legreq: '_rd_leg_req', c5D: 'g_5D', g71: 'g_71', g72: 'g_72', g73: 'g_73', g02: 'g_02', txd: '_tx_dirty', c3C: 'g_3C', c3D: 'g_3D',
    stat: 'g_status', place: 'g_place', mph0: 'g_mph0', mph1: 'g_mph1', mph2: 'g_mph2',
    st: '_sys_time',
};

async function state(addr) {
    const v = {};
    for (const [k, n] of Object.entries(addr)) v[k] = (await readBytes(n, 1))[0];
    return v;
}

// Text VRAM (docs/STAGE6_MAP_TEXT_CENTRED.md): NT rows 2-5 = rank, ET/MPH, FROM, TO; row 7 = road conditions (row 6 blank)
const NT_RANK = 0x2040, NT_ET = 0x2060, NT_COND = 0x20E0;
const vram = async (a, n) => Array.from(await readBytes(a, n, 'NesPpuMemory'));
// all text rows of a map frame: rows 0-9 of NT0 and the attribute rows 0-1
const textBand = async () => ({ nt: await vram(0x2000, 320), attr: await vram(0x23C0, 16) });

// $3F0B (message colour slot, dash.s) and $3F0D-$3F0F (BG palette 3: the conditions row's yellow); constant on the map
async function textPal() {
    const p = await readBytes(0, 32, 'NesPaletteRam');
    return [p[0x0B], p[0x0D], p[0x0E], p[0x0F]];
}

// PPU palette RAM entries the map flashes: $3F02 (crosses), $3F19 (arrow), $3F1A (ring)
async function flashPal() {
    const p = await readBytes(0, 32, 'NesPaletteRam');
    return [p[0x02], p[0x19], p[0x1A]];
}

// step until the palette showed the wanted arrow / ring colours on two frames running: a screenshot (the last rendered
// frame) then shows them too
async function stepToPhase(arrow, ring) {
    let seen = 0;
    for (let i = 0; i < 48; i++) {
        const p = await flashPal();
        seen = (p[1] === arrow && p[2] === ring) ? seen + 1 : 0;
        if (seen === 2) return p;
        await stepFrames(1);
    }
    throw new Error(`flash phase ${arrow.toString(16)}/${ring.toString(16)} not reached`);
}

async function ppuDump() {
    const nt = await readBytes(0x2000, 1024, 'NesPpuMemory');
    const nt1 = await readBytes(0x2400, 1024, 'NesPpuMemory');
    const c0 = await readBytes(0x0000, 4096, 'NesPpuMemory');     // whole $0000 table: tiles 0-140 and the status glyphs 142-205
    const c1 = await readBytes(0x1000, 4096, 'NesPpuMemory');
    return { nt: Array.from(nt), nt1: Array.from(nt1), chr0: Array.from(c0), chr1: Array.from(c1) };
}

async function shot(name) {
    fs.mkdirSync(SHOTS, { recursive: true });
    const file = path.join(SHOTS, name);
    await callTool('mesen_take_screenshot', { outputFile: file });
    return file;
}

async function setPad(p) { await writeBytes(S('_rd_test_pad'), [p]); }

async function logFrames(log, addr, n, ev = null) {
    for (let i = 0; i < n; i++) {
        await callTool('mesen_step', { cpuType: 'Nes', count: 1, stepType: 'PpuFrame' });
        log.push({ f: log.length, ev: i === 0 ? ev : null, ...(await state(addr)), pal: await flashPal(), tpal: await textPal() });
    }
}

async function main() {
    const addr = Object.fromEntries(Object.entries(FIELDS).map(([k, n]) => [k, S(n)]));
    const log = [];
    const dumps = {};
    const shots = {};
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await stepFrames(90);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);
        await exitAttract(S);                         // the ROM boots into the attract demo: end it -> map pending
        await logFrames(log, addr, 120, 'boot_pending');
        dumps.pending_a = await ppuDump();
        dumps.pending_a_state = await state(addr);
        dumps.pending_a_pal = Array.from(await readBytes(S('__crt0_paletteShadow'), 25));
        dumps.pending_a_oam = Array.from(await readBytes(0x2F0, 16));
        dumps.pending_a_oam_all = Array.from(await readBytes(0x200, 256));
        await stepToPhase(0x28, 0x35);
        dumps.pending_a_flash = await flashPal();
        shots.pending_a = await shot('pending_a.png');
        await stepToPhase(0x08, 0x07);
        shots.flash_dim = await shot('flash_dim.png');
        await logFrames(log, addr, 300, 'flash_cycle');         // more than one 256-frame cross cycle

        await setPad(PAD.UP);
        await logFrames(log, addr, 40, 'pick');
        await setPad(0);
        await logFrames(log, addr, 5, 'pick_release');
        await logFrames(log, addr, 6, 'pick_settle');
        dumps.pick = await ppuDump();
        dumps.pick_state = await state(addr);
        dumps.pick_oam = Array.from(await readBytes(0x2F0, 16));
        await stepToPhase(0x28, 0x35);
        shots.pick = await shot('pending_pick.png');
        await setPad(PAD.A);
        await logFrames(log, addr, 1, 'leg_start');
        await setPad(0);
        await logFrames(log, addr, 200, 'driving');
        dumps.driving = await ppuDump();
        dumps.driving_pal = Array.from(await readBytes(S('__crt0_paletteShadow'), 25));
        dumps.driving_oam = Array.from(await readBytes(0x2F0, 16));
        dumps.driving_state = await state(addr);
        shots.driving = await shot('driving.png');

        await setPad(PAD.SEL | PAD.A);
        await logFrames(log, addr, 1, 'leg_end');
        await setPad(0);
        await logFrames(log, addr, 120, 'pending_b');
        dumps.pending_b = await ppuDump();
        dumps.pending_b_state = await state(addr);
        dumps.pending_b_ppupal = Array.from(await readBytes(0, 32, 'NesPaletteRam'));
        dumps.pending_b_oam = Array.from(await readBytes(0x2F0, 16));
        await stepToPhase(0x28, 0x35);
        shots.pending_b = await shot('pending_b.png');
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.mkdirSync(OUT_DIR, { recursive: true });
    const outFile = path.join(OUT_DIR, 'mesen_map.json');
    fs.writeFileSync(outFile, JSON.stringify({ rom: path.relative(ROOT, ROM), frames: log, dumps, shots }));
    console.log(`wrote ${outFile}: ${log.length} frames`);
}

// ---- Stage 6 step 4g: MPH scenario (`node tools/nes_map_screen_trace.mjs mph`).  Five leg ends with forced ET (and the
// miles as the game has them); before each press the zero page is read (the model's input), after the leg end the ET
// row cells 19-21 (VRAM $2097-$2099) and the RAM digits g_mph0-2 are read.  Check: python -I -B tools/nes_map_screen_check.py mph
const MPH_ET = [[0x00, 0x00, 0x19], [0x00, 0x00, 0x21], [0x00, 0x00, 0x00], [0x00, 0x02, 0x30], [0x09, 0x99, 0x59]];

async function mphMain() {
    const log = [];
    const cases = [];
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await stepFrames(90);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);
        await exitAttract(S);                         // the ROM boots into the attract demo: end it -> map pending
        await stepFrames(120);
        await setPad(PAD.UP);
        await stepFrames(40);
        await setPad(0);
        await stepFrames(11);
        await setPad(PAD.A);
        await stepFrames(1);
        await setPad(0);
        await stepFrames(200);
        for (let c = 0; c < MPH_ET.length; c++) {
            const et = MPH_ET[c];
            await writeBytes(S('g_71'), et);                       // ET hours hi, hours lo, minutes (BCD)
            const zp0 = Array.from(await readBytes(0x0000, 256));  // the model's input (zero page)
            const pre_miles = Array.from(await readBytes(S('g_6E'), 3));   // miles total (BCD) before the leg end
            const pre_leg = Array.from(await readBytes(S('g_F3'), 2));     // leg miles (BCD, $F3 $F4) added by the leg end
            const et0 = Array.from(await readBytes(S('g_71'), 3));
            await setPad(PAD.SEL | PAD.A);                         // leg end (SELECT+A while driving)
            await stepFrames(1);
            await setPad(0);
            const et1 = Array.from(await readBytes(S('g_71'), 3));
            const pend1 = (await readBytes(S('g_map_pend'), 1))[0];
            await stepFrames(120);
            // the ET row is NT row 3 ($2060); MPH digits = Atari cells 19-21 = columns 23-25
            const row = await vram(NT_ET + 23, 3);
            const mph = Array.from(await readBytes(S('g_mph0'), 3));
            const shot1 = await shot(`mph_${c}.png`);
            cases.push({ c, et_set: et, et_before: et0, et_after: et1, zp_before: zp0, pre_miles, pre_leg, pend_after: pend1,
                         vram_cells_19_21: row, g_mph: mph, shot: path.relative(ROOT, shot1) });
            log.push(c);
            // next leg: stick UP picks a destination (pending), SELECT+A starts it, drive 200 frames
            await setPad(PAD.UP);
            await stepFrames(40);
            await setPad(0);
            await stepFrames(11);
            await setPad(PAD.A);
            await stepFrames(1);
            await setPad(0);
            await stepFrames(200);
        }
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.mkdirSync(OUT_DIR, { recursive: true });
    const outFile = path.join(OUT_DIR, 'mesen_mph.json');
    fs.writeFileSync(outFile, JSON.stringify({ rom: path.relative(ROOT, ROM), cases }));
    console.log(`wrote ${outFile}: ${cases.length} leg ends`);
}

// ---- text scenario (`node tools/nes_map_screen_trace.mjs text`).  Boot (pending): the untouched boot text, then every
// status index 0-13 (g_status), every rank 0-11 (g_place), every city as FROM and as TO, clock / MPH digit cases, and
// transitions, each forced with _tx_dirty = 1; NT rows 0-9 and attribute rows 0-1 are read.  Last, the state of the
// mockup (cl_map) for a screenshot.  Check: python -I -B tools/nes_map_text_2x_check.py
async function textMain() {
    const results = [];
    let boot;
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await stepFrames(90);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);
        await exitAttract(S);                         // the ROM boots into the attract demo: end it -> map pending
        await stepFrames(120);
        const st = {};
        for (const [k, n] of Object.entries({ k: 'g_status', rank: 'g_place', from: 'g_3C', to: 'g_3D' })) st[k] = (await readBytes(S(n), 1))[0];
        Object.assign(st, { g71: 0, g72: 0, g73: 0, mph: [0, 0, 0] });
        boot = { mode: 'boot', ...st, ...(await textBand()) };
        const force = async (mode, change) => {
            Object.assign(st, change);
            await writeBytes(S('g_status'), [st.k]);
            await writeBytes(S('g_place'), [st.rank]);
            await writeBytes(S('g_3C'), [st.from]);
            await writeBytes(S('g_3D'), [st.to]);
            await writeBytes(S('g_goal'), [0xFF]);                    // S6-2b: a poked city must not end the race
            await writeBytes(S('g_dfrom'), [st.from]);                // the FROM / TO shown (race.s)
            await writeBytes(S('g_dto'), [st.to]);
            await writeBytes(S('g_71'), [st.g71]);
            await writeBytes(S('g_72'), [st.g72]);
            await writeBytes(S('g_73'), [st.g73]);
            for (let i = 0; i < 3; i++) await writeBytes(S(`g_mph${i}`), [st.mph[i]]);
            await writeBytes(S('_tx_dirty'), [1]);
            await stepFrames(8);
            results.push({ mode, ...st, ...(await textBand()) });
        };
        for (let k = 0; k <= 13; k++) {
            await force('status', { k });
            if (k === 6 || k === 8 || k === 13) await shot(`text_status_${k}.png`);     // 6 = longest, 13 = trimmed
        }
        await force('status', { k: 0 });
        for (let r = 0; r <= 11; r++) {
            await force('place', { rank: r });
            if (r === 1 || r === 11) await shot(`text_place_${r}.png`);
        }
        for (let c = 0; c < 27; c++) await force('names', { from: c, to: (c + 13) % 27 });
        const digitCases = [[0x00, 0x00, 0x00, 0, 0, 0], [0x12, 0x34, 0x56, 1, 2, 3], [0x99, 0x09, 0x90, 9, 0, 9], [0x07, 0x50, 0x21, 4, 5, 6]];
        for (const [g71, g72, g73, m0, m1, m2] of digitCases) await force('digits', { from: 0, to: 14, g71, g72, g73, mph: [m0, m1, m2] });
        const seq = [['status', 0], ['place', 10], ['status', 0], ['place', 1], ['status', 13], ['place', 11], ['status', 8]];
        for (const [mode, v] of seq) await force(mode, mode === 'status' ? { k: v } : { rank: v });
        // the mockup's state: FROM Albuquerque, TO St. Louis, ET 000:21, MPH 382, rank 11, normal conditions
        await force('mockup', { k: 0, rank: 11, from: 14, to: 9, g71: 0x00, g72: 0x00, g73: 0x21, mph: [3, 8, 2] });
        await shot('text_mockup_state.png');
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.mkdirSync(OUT_DIR, { recursive: true });
    const outFile = path.join(OUT_DIR, 'mesen_text.json');
    fs.writeFileSync(outFile, JSON.stringify({ rom: path.relative(ROOT, ROM), boot, results }));
    console.log(`wrote ${outFile}: ${results.length} cases + boot`);
}

// ---- Stage 6 step 4g: place scenario (`node tools/nes_map_screen_trace.mjs place`).  Route 1 (the NES's route), 11 leg
// ends with a forced destination (g_3D = city_from after the copy) and ET; ranks 1-11 are reachable with the default
// standings records (tools/nes_flow_host.py: the grid search).  Before each press: ET and g_3D written, and the RAM
// read back.  After the press: g_place, g_status and the text rows.  Check: python -I -B tools/nes_map_text_2x_check.py
const PLACE_CASES = [
    { city: 1, et: [0x00, 0x01, 0x00] }, { city: 7, et: [0x00, 0x03, 0x09] }, { city: 7, et: [0x00, 0x03, 0x22] },
    { city: 7, et: [0x00, 0x03, 0x13] }, { city: 7, et: [0x00, 0x03, 0x10] }, { city: 1, et: [0x00, 0x05, 0x00] },
    { city: 1, et: [0x00, 0x05, 0x03] }, { city: 1, et: [0x00, 0x05, 0x02] }, { city: 1, et: [0x00, 0x05, 0x57] },
    { city: 19, et: [0x00, 0x05, 0x34] }, { city: 0, et: [0x00, 0x01, 0x00] },
];

async function placeMain() {
    const cases = [];
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await stepFrames(90);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);
        await exitAttract(S);                         // the ROM boots into the attract demo: end it -> map pending
        await stepFrames(120);
        for (let c = 0; c < PLACE_CASES.length; c++) {
            const pc = PLACE_CASES[c];
            await setPad(PAD.UP);                                   // pick (pending)
            await stepFrames(40);
            await setPad(0);
            await stepFrames(11);
            const pk = { a8: (await readBytes(S('g_A8'), 1))[0], a9: (await readBytes(S('g_A9'), 1))[0],
                         status: (await readBytes(S('g_status'), 1))[0], rank: (await readBytes(S('g_place'), 1))[0],
                         rankRow: await vram(NT_RANK, 32), condRow: await vram(NT_COND, 32),   // after the pick
                         buf: Array.from(await readBytes(0x0100, 128)),                     // diag: the transfer buffer
                         txd: (await readBytes(S('_tx_dirty'), 1))[0] };
            await setPad(PAD.A);                          // start the leg (plain A on the map, 2026-12-09)
            await stepFrames(1);
            await setPad(0);
            await stepFrames(60);                                   // driving
            await writeBytes(S('g_3D'), [pc.city]);                 // city_to -> city_from at the leg end
            await writeBytes(S('g_71'), pc.et);
            const et0 = Array.from(await readBytes(S('g_71'), 3));
            const c3d = (await readBytes(S('g_3D'), 1))[0];
            const pre_leg = Array.from(await readBytes(S('g_F3'), 2));
            await setPad(PAD.SEL | PAD.A);                          // leg end
            await stepFrames(1);
            await setPad(0);
            const et1 = Array.from(await readBytes(S('g_71'), 3));
            await stepFrames(120);
            const rank = (await readBytes(S('g_place'), 1))[0];   // read after the leg end (it runs a frame after the press)
            const rankRow = await vram(NT_RANK, 32);
            const condRow = await vram(NT_COND, 32);
            const stat = (await readBytes(S('g_status'), 1))[0];
            cases.push({ c, city: pc.city, et_set: pc.et, et_before: et0, et_after: et1, g_3D: c3d, pre_leg, pick: pk,
                         g_place: rank, g_status: stat, rankRow, condRow });
            if (c === 0 || c === 1 || c === 10) await shot(`place_${c}.png`);
        }
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.mkdirSync(OUT_DIR, { recursive: true });
    const outFile = path.join(OUT_DIR, 'mesen_place.json');
    fs.writeFileSync(outFile, JSON.stringify({ rom: path.relative(ROOT, ROM), cases }));
    console.log(`wrote ${outFile}: ${cases.length} leg ends`);
}
// ---- Bug B (2026-12-09 report): SELECT+A start, frame by frame.  `node tools/nes_map_screen_trace.mjs start`.
// Each sequence is [pad, frames, label]; every frame logs the pick / pending / leg-request state and the pad.
const UPB = 0x08, SELA = 0x20 | 0x80;
// 2026-12-09 (user): the map start is a plain A press (edge) with a pick; SELECT+A on the map does nothing.
const A_BTN = 0x80;
const START_SEQS = {
    // boot: the arrow is on city 14 (the boot pick, mode 8): a plain A press starts the boot leg LA -> Albuquerque
    boot_a: [[0, 120, 'boot'], [A_BTN, 1, 'A_boot'], [0, 90, 'driving']],
    // boot leg, then SELECT+A (leg end, pending, default pick: the A press after it starts the default destination)
    boot_repick: [[0, 120, 'boot'], [A_BTN, 1, 'A_boot'], [0, 60, 'driving'], [SELA, 1, 'leg_end'], [0, 30, 'pending'],
                  [A_BTN, 1, 'A_default_after_leg'], [0, 90, 'driving2']],
    // A with no pick (nothing), then a stick pick, then a plain A press (must start: pend 1 -> 0)
    pick_then_a: [[0, 120, 'boot'], [A_BTN, 1, 'A_nopick'], [0, 20, 'settle'], [UPB, 40, 'up'], [0, 11, 'rel'],
                  [A_BTN, 1, 'A_pick'], [0, 60, 'after']],
    // a pick, then SELECT+A on the map (must do nothing: pend stays 1), then a plain A press (must start)
    selA_map: [[0, 120, 'boot'], [UPB, 40, 'up'], [0, 11, 'rel'], [SELA, 1, 'selA_pick'], [0, 30, 'after_selA'],
               [A_BTN, 1, 'A_pick'], [0, 60, 'after']],
    // A held through the pick: the stick pick happens while A is down (no edge after the pick: no start); then A is
    // released and pressed again (edge after the pick: start)
    a_held_pick: [[0, 120, 'boot'], [A_BTN, 20, 'A_held_before_pick'], [A_BTN | UPB, 40, 'A_held_and_UP'],
                  [A_BTN, 11, 'A_held_UP_released'], [0, 10, 'A_released'], [A_BTN, 1, 'A_press'], [0, 60, 'after']],
    // driving: a plain A press with a pick starts; then A held (throttle) with a new SELECT press must NOT end the leg
    // (pend stays 0); a clean SELECT+A (A and SELECT both new) ends it (pend 1)
    drive_sel_a_held: [[0, 120, 'boot'], [UPB, 40, 'up'], [0, 11, 'rel'], [A_BTN, 1, 'start'], [0, 30, 'drive'],
                       [A_BTN, 10, 'throttle'], [SELA, 3, 'sel_new_while_A_driving'], [0, 5, 'rel3'], [SELA, 1, 'leg_end'],
                       [0, 60, 'pending_b']],
};

const START_FIELDS = { pend: 'g_map_pend', pick: 'g_map_pick', legreq: '_rd_leg_req', mapreq: '_map_req',
    ctrl: '_shadow_PPUCTRL', c9: 'g_C9', c3D: 'g_3D', stat: 'g_status', place: 'g_place', txd: '_tx_dirty',
    pad: '_rd_pad', padprev: '_rd_pad_prev', porta: '_rd_porta', f3: 'g_F3', f4: 'g_F4', a8: 'g_A8', a9: 'g_A9',
    c3C: 'g_3C', t37: 'g_37', t38: 'g_38' };

async function startMain(name) {
    const seq = START_SEQS[name];
    if (!seq) throw new Error('unknown start sequence: ' + name);
    const addr = Object.fromEntries(Object.entries(START_FIELDS).map(([k, n]) => [k, S(n)]));
    const log = [];
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await stepFrames(90);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);
        for (const [pad, n, label] of seq) {
            await setPad(pad);
            for (let i = 0; i < n; i++) {
                await callTool('mesen_step', { cpuType: 'Nes', count: 1, stepType: 'PpuFrame' });
                log.push({ f: log.length, label: i === 0 ? label : null, pad_set: pad, ...(await state(addr)) });
            }
        }
        await shot(`start_${name}.png`);
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.mkdirSync(OUT_DIR, { recursive: true });
    const outFile = path.join(OUT_DIR, `mesen_start_${name}.json`);
    fs.writeFileSync(outFile, JSON.stringify({ rom: path.relative(ROOT, ROM), seq: name, frames: log }));
    console.log(`wrote ${outFile}: ${log.length} frames`);
}

// ---- Bug B, REAL pad path: `node tools/nes_map_screen_trace.mjs real`.  The test hook stays OFF (_rd_test_ctl = 0), so
// the pad is read from $4016 (rd_pad_read); the buttons go through mesen_input_override (latched, cleared after each step).
const REAL_SEQ = [[[], 120, 'boot'], [['A'], 1, 'A_nopick'], [[], 20, 'settle'], [['Up'], 40, 'up'],
                  [[], 11, 'rel'], [['Select', 'A'], 1, 'selA_pick_nothing'], [[], 30, 'after_selA'],
                  [['A'], 1, 'A_pick'], [[], 60, 'after']];

async function realMain() {
    const addr = Object.fromEntries(Object.entries(START_FIELDS).map(([k, n]) => [k, S(n)]));
    const log = [];
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await stepFrames(90);
        for (const [buttons, n, label] of REAL_SEQ) {
            await callTool('mesen_input_override', { action: 'set', port: 0, buttons: buttons.join(',') });
            for (let i = 0; i < n; i++) {
                await callTool('mesen_step', { cpuType: 'Nes', count: 1, stepType: 'PpuFrame' });
                log.push({ f: log.length, label: i === 0 ? label : null, pad_set: buttons.join('+'), ...(await state(addr)) });
            }
            await callTool('mesen_input_override', { action: 'set', port: 0, buttons: '' });
        }
        await shot('start_real.png');
    } finally {
        try { await callTool('mesen_input_override', { action: 'set', port: 0, buttons: '' }); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.mkdirSync(OUT_DIR, { recursive: true });
    const outFile = path.join(OUT_DIR, 'mesen_start_real.json');
    fs.writeFileSync(outFile, JSON.stringify({ rom: path.relative(ROOT, ROM), seq: 'real', frames: log }));
    console.log(`wrote ${outFile}: ${log.length} frames`);
}

// ---- Bug A (2026-12-09 report): destination marker (OAM 60) for every city 0-26.  `node tools/nes_map_screen_trace.mjs marker`.
// The city is poked (g_3D) and _tx_dirty = 1 (the same path as a pick: tx_build -> mk_update); OAM 60 and a screenshot per city.
async function markerMain() {
    const res = [];
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await stepFrames(90);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);
        await exitAttract(S);                         // the ROM boots into the attract demo: end it -> map pending
        await stepFrames(120);
        // every city for the arrow (the ring 13 cities on), then the (to, from) pairs of the Altirra screenshots:
        // map_flash A, B, C and cl_map
        const cases = Array.from({ length: 27 }, (_, c) => [c, (c + 13) % 27]).concat([[14, 12], [6, 12], [7, 6], [9, 14]]);
        for (let k = 0; k < cases.length; k++) {
            const [c, from] = cases[k];
            await writeBytes(S('g_3D'), [c]);
            await writeBytes(S('g_3C'), [from]);
            await writeBytes(S('g_goal'), [0xFF]);                    // S6-2b: a poked city must not end the race
            await writeBytes(S('g_dfrom'), [from]);
            await writeBytes(S('g_dto'), [c]);
            await writeBytes(S('_tx_dirty'), [1]);
            await stepFrames(6);
            await stepToPhase(0x28, 0x35);
            const oam = Array.from(await readBytes(0x2F0, 16));         // OAM 60-61 arrow, 62-63 ring
            const f = await shot(k < 27 ? `marker_c${String(c).padStart(2, '0')}.png` : `marker_pair_${c}_${from}.png`);
            res.push({ c, from, oam, shot: path.relative(ROOT, f) });
        }
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.mkdirSync(OUT_DIR, { recursive: true });
    const outFile = path.join(OUT_DIR, 'mesen_marker.json');
    fs.writeFileSync(outFile, JSON.stringify({ rom: path.relative(ROOT, ROM), cities: res }));
    console.log(`wrote ${outFile}: ${res.length} cities`);
}

// ---- CHR restore (`node tools/nes_map_screen_trace.mjs chr`).  Reference = all 32 KiB CHR-RAM at the FIRST entry of
// _map_upload_entry (boot, after road_init, before the map wrote anything).  Then at _road_leg_start (right after
// map_restore) for two map visits, and while driving.  Check: python -I -B tools/nes_map_chr_check.py
async function chrDump() {
    const chr = [];
    for (let a = 0; a < 0x8000; a += 0x1000) chr.push(...await readBytes(a, 0x1000, 'NesChrRam'));
    const nt = Array.from(await readBytes(0x2000, 0x800, 'NesPpuMemory'));
    return { chr, nt };
}

async function runToExec(address, before) {
    await callTool('mesen_breakpoint', { action: 'set', address: `0x${address.toString(16)}`, type: 'Execute',
        memoryType: 'NesMemory', cpuType: 'Nes' });
    await before();
    let pc = '';
    for (let i = 0; i < 100; i++) {
        await sleep(100);
        pc = String(await callTool('mesen_evaluate_expression', { expression: 'PC', cpuType: 'Nes' }));
        const m = /^\D*(\d+)/.exec(pc);
        if (m && Number(m[1]) === address) {
            await callTool('mesen_breakpoint', { action: 'remove_all' });
            return;
        }
    }
    await callTool('mesen_breakpoint', { action: 'remove_all' });
    throw new Error(`breakpoint $${address.toString(16)} not reached; PC ${pc}`);
}

// Boot reference: all 32 KiB of CHR-RAM in the road_init state, before anything writes the map.  The ROM now boots
// into the attract demo (2026-12-11), so the old marker (the first _map_req == 1 at boot) never fires - demo_boot
// clears _map_req (map.s) and only a demo exit sets it again.  Instead, capture during the demo at the first frame
// where the CHR $0000 table equals road_init's layout (map_rd_chr0 from gen/road_chr0_save.s, the same data
// nes_map_chr_check.py derives): the demo never writes $0000 - its dashboard writes only $1000 tiles ~195-253 and
// the road view scrolls NT0, not CHR - so this is a genuine pre-map reference.  Then end the demo (exitAttract) so
// chrMain continues from the map-pending state.
async function bootReference() {
    const rd = fs.readFileSync(path.join(ROOT, 'src', 'nes', 'gen', 'road_chr0_save.s'), 'ascii').split(/\r?\n/);
    const chr0 = [];
    for (let i = rd.findIndex(l => l.startsWith('map_rd_chr0::')) + 1; i < rd.length; i++) {
        const m = /^\s*\.db\s+(.*)/.exec(rd[i]);
        if (m) chr0.push(...m[1].split(',').filter(x => x.trim()).map(x => parseInt(x, 16)));
        else if (rd[i].trim() && !rd[i].trim().startsWith(';')) break;
    }
    // The expected $0000 table (4096 B): tiles 0-31 = map_rd_chr0, 32-121 = 0, 122-254 = map_rd_chr0 tile 0 repeated,
    // 255 = 0.
    const exp = new Array(4096).fill(0);
    for (let i = 0; i < 512 && i < chr0.length; i++) exp[i] = chr0[i];
    for (let n = 122; n < 255; n++) for (let k = 0; k < 16; k++) exp[16 * n + k] = chr0[k];
    const startFrame = /frame=(\d+)/.exec(await callTool('mesen_get_status'))[1];
    // The demo arms a few dozen frames after reset and passes through _rd_demo == 2 (first frame, dm_prev = $FF,
    // which suppresses button edges) before settling at == 1 (driving).  Wait for == 1 so the SELECT exit below
    // (exitAttract) is seen by demo_frame's edge test.  The demo never writes CHR $0000, so the reference is still
    // a genuine pre-map road_init state here.
    let armed = -1;
    for (let f = 0; f < 300; f++) {
        if ((await readBytes(S('_rd_demo'), 1))[0] === 1) { armed = f; break; }
        await stepFrames(1);
    }
    if (armed < 0) throw new Error(`attract demo never reached the driving state (reload started at frame ${startFrame})`);
    let ref = null, at = -1;
    for (let f = 0; f < 120; f++) {
        const c0 = await readBytes(0x0000, 4096, 'NesChrRam');
        if (c0.every((v, i) => v === exp[i])) { ref = await chrDump(); at = f; break; }
        await stepFrames(1);
    }
    if (!ref) throw new Error(`no boot reference (CHR $0000 never matched road_init; reload started at frame ${startFrame})`);
    await exitAttract(S);                       // end the demo -> map pending (chrMain continues from there)
    console.log(`boot reference: captured during the demo at +${at} frames (CHR $0000 == road_init), demo ended -> map pending`);
    return ref;
}

async function chrMain() {
    const dumps = {};
    await startMesen();
    try {
        await loadRom();
        await loadRom();                                            // paused reload: starts at frame ~1
        dumps.boot = await bootReference();
        await stepFrames(90);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);
        await stepFrames(60);
        dumps.map1 = await chrDump();
        for (let v = 1; v <= 2; v++) {
            if (v === 2) {
                await setPad(PAD.SEL | PAD.A);                      // leg end
                await stepFrames(1);
                await setPad(0);
                await stepFrames(120);
                await setPad(PAD.UP);                               // pick
                await stepFrames(40);
                await setPad(0);
                await stepFrames(11);
            }
            await setPad(PAD.A);                                    // leg start: restore, then road_leg_start
            await runToExec(S('_road_leg_start'), () => callTool('mesen_playback', { action: 'resume' }));
            await callTool('mesen_playback', { action: 'pause' });
            dumps[`restored${v}`] = await chrDump();
            await setPad(0);
            await stepFrames(200);
            dumps[`driving${v}`] = await chrDump();
            await shot(`road_after_map_${v}.png`);
        }
    } finally {
        try { await callTool('mesen_breakpoint', { action: 'remove_all' }); await setPad(0);
            await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    fs.mkdirSync(OUT_DIR, { recursive: true });
    const outFile = path.join(OUT_DIR, 'mesen_chr.json');
    fs.writeFileSync(outFile, JSON.stringify({ rom: path.relative(ROOT, ROM), dumps }));
    console.log(`wrote ${outFile}: ${Object.keys(dumps).join(', ')}`);
}

if (process.argv[2] === 'chr') {
    chrMain().catch(e => { console.error(e); stopMesen(); process.exit(1); });
} else if (process.argv[2] === 'real') {
    realMain().catch(e => { console.error(e); stopMesen(); process.exit(1); });
} else if (process.argv[2] === 'marker') {
    markerMain().catch(e => { console.error(e); stopMesen(); process.exit(1); });
} else if (process.argv[2] === 'start') {
    startMain(process.argv[3] || 'pick_then_selA').catch(e => { console.error(e); stopMesen(); process.exit(1); });
} else if (process.argv[2] === 'place') {
    placeMain().catch(e => { console.error(e); stopMesen(); process.exit(1); });
} else if (process.argv[2] === 'text') {
    textMain().catch(e => { console.error(e); stopMesen(); process.exit(1); });
} else if (process.argv[2] === 'mph') {
    mphMain().catch(e => { console.error(e); stopMesen(); process.exit(1); });
} else {
    main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
}
