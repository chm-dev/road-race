/*
 * screens_check.mjs - Gearboy pixel check of the standalone non-gameplay screens test ROM.
 *
 *   .\tests\gb_screens\run_emu.ps1 tests/gb_screens/screens_check.mjs -ScriptArgs gbc -Machine gbc
 *   .\tests\gb_screens\run_emu.ps1 tests/gb_screens/screens_check.mjs -ScriptArgs dmg -Machine dmg
 *
 * Reads build/gb_screens_impl/test_cases.json (written by tools/gb_host_screens.py): per case the
 * flow state bytes, the expected reference PNG and optional incremental stages (writes + frames +
 * expected PNG).  Pokes the state globals through the .noi (WRAM), sets g_test_case to make the
 * test main re-enter the screen, steps deterministic frames, captures a 160x144 screenshot, saves
 * it under shots/gb_screens/impl/ and compares it pixel-exactly with the reference.  Writes
 * build/gb_screens_impl/emu_report.json.  Exit 1 on any pixel difference.
 */
import { readFileSync, writeFileSync, mkdirSync, existsSync } from 'fs';
import { dirname } from 'path';
import * as c from './gearboy_client.mjs';
import { decodePng } from './png.mjs';

const machine = process.argv[2] || 'gbc';
const wantCgb = machine === 'gbc' ? 1 : 0;
const txt = r => r.map(x => x.text || '').join('');
const hex = n => n.toString(16);

function parseNoi(path) {
    const syms = {};
    for (const line of readFileSync(path, 'utf8').split(/\r?\n/)) {
        const m = /^DEF (\S+) 0x([0-9A-Fa-f]+)/.exec(line);
        if (m) syms[m[1]] = parseInt(m[2], 16);
    }
    return syms;
}
const syms = parseNoi(process.env.GB_NOI || 'build/gb_screens_impl/screens_test.noi');
function sym(name) {
    const a = syms['_' + name];
    if (a === undefined) throw new Error(`symbol ${name} missing from .noi`);
    if (a < 0xC000 || a >= 0xE000) throw new Error(`symbol ${name} not in WRAM: 0x${a.toString(16)}`);
    return a;
}
async function writeWram(addr, bytes) {
    const arr = Array.isArray(bytes) ? bytes : [...bytes];
    const r = await c.call('write_memory', {
        area: 6, offset: hex(addr - 0xC000),
        bytes: arr.map(b => (b & 255).toString(16).padStart(2, '0')).join(' ')
    });
    // Gearboy reports tool-level errors in the content text; nothing to parse on success
    void r;
}
async function writeSym(name, bytes) { await writeWram(sym(name), bytes); }
async function writeByte(name, v) { await writeWram(sym(name), [v]); }
async function readByte(name) {
    const o = JSON.parse(txt(await c.call('read_memory', {
        area: 6, offset: hex(sym(name) - 0xC000), size: 1
    })));
    return parseInt(o.data.trim(), 16);
}

async function step(n) {
    while (n > 0) {
        const k = Math.min(n, 1000);
        const r = JSON.parse(txt(await c.call('debug_step_frame', { frames: k, mode: 'sync' })));
        if (!r.success) throw new Error(`debug_step_frame failed: ${JSON.stringify(r)}`);
        n -= k;
    }
}
async function screenshotPng() {
    for (const x of await c.call('get_screenshot', {})) {
        if (x.type === 'image') return Buffer.from(x.data, 'base64');
    }
    throw new Error('no screenshot image');
}

// state layout must match tools/gb_host_screens.py / tests/host_gb/host_screens.c (128 bytes)
async function applyState(buf) {
    await writeSym('g_flow_screen', [buf[2]]);
    await writeSym('g_flow_route', [buf[3]]);
    await writeSym('g_flow_final_action', [buf[9]]);
    await writeSym('g_flow_status_idx', [buf[10]]);
    await writeSym('g_flow_place', [buf[11]]);
    await writeSym('g_stand_phase', [buf[5]]);
    await writeSym('g_stand_cur', [buf[6]]);
    await writeSym('g_stand_ch', [buf[7]]);
    await writeSym('g_stand_view', [buf[8]]);
    await writeWram(sym('g_zp') + 0x02, [buf[12]]);
    await writeWram(sym('g_zp') + 0xAE, [buf[4]]);
    await writeWram(sym('g_zp') + 0x6E, [...buf.subarray(14, 17)]);
    await writeWram(sym('g_zp') + 0x71, [...buf.subarray(17, 20)]);
    await writeSym('g_flow_mph', [...buf.subarray(20, 23)]);
    await writeSym('g_flow_from_text', [...buf.subarray(23, 36)]);
    await writeSym('g_flow_to_text', [...buf.subarray(36, 49)]);
    await writeSym('g_flow_status_line', [...buf.subarray(49, 81)]);
    await writeSym('g_stand_name', [...buf.subarray(81, 102)]);
    await writeSym('g_flow_dfrom_city', [buf[102]]);
    await writeSym('g_flow_dto_city', [buf[103]]);
    await writeSym('g_flow_visited', [...buf.subarray(104, 108)]);
await writeSym('g_render_theme', [buf[108]]);
await writeSym('g_dash_vals', [...buf.subarray(109, 128)]);
}

/*
 * Pixel comparison in the same units as tests/gb/driving_check.mjs:
 *   GBC: compare RGB555 codes (the emulator expands 5-bit with bit replication, the reference PNG
 *        stores design RGB; both are shifted >> 3).
 *   DMG: Gearboy renders its own green 4-colour LCD palette, the reference stores the accepted DMG
 *        shades, so both sides are mapped to their shade rank (0 = lightest .. 3 = darkest).
 */
function pixelView(png, cgb) {
    if (cgb) {
        return { n: 0, f: (x, y) => { const p = png.px(x, y); return `${p[0] >> 3},${p[1] >> 3},${p[2] >> 3}`; } };
    }
    const set = new Set();
    for (let y = 0; y < png.h; y++) for (let x = 0; x < png.w; x++) set.add(png.px(x, y).join(','));
    const cols = [...set].map(k => k.split(',').map(Number));
    const lum = c => 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2];
    cols.sort((a, b) => lum(b) - lum(a));
    const idx = new Map(cols.map((c, i) => [c.join(','), i]));
    return { n: cols.length, f: (x, y) => String(idx.get(png.px(x, y).join(','))) };
}

function compare(actualPng, expectedPath) {
    const act = decodePng(actualPng);
    const exp = decodePng(readFileSync(expectedPath));
    if (act.w !== exp.w || act.h !== exp.h) throw new Error(`size mismatch ${act.w}x${act.h} vs ${exp.w}x${exp.h}`);
    const cgb = wantCgb === 1;
    const va = pixelView(act, cgb), vb = pixelView(exp, cgb);
    if (!cgb && va.n !== vb.n) {
        return { count: act.w * act.h, first: [[0, 0, `palette ${va.n}`, `palette ${vb.n}`]] };
    }
    const first = [];
    let count = 0;
    for (let y = 0; y < act.h; y++) {
        for (let x = 0; x < act.w; x++) {
            if (va.f(x, y) !== vb.f(x, y)) {
                count++;
                if (first.length < 12) first.push([x, y, va.f(x, y), vb.f(x, y)]);
            }
        }
    }
    return { count, first };
}

async function main() {
    const cases = JSON.parse(readFileSync('build/gb_screens_impl/test_cases.json', 'utf8'))
        .filter(cs => cs.cgb === wantCgb);
    mkdirSync('shots/gb_screens/impl', { recursive: true });
    mkdirSync('build/gb_screens_impl', { recursive: true });
    await c.init();
    await c.call('debug_pause');
    await step(8);                       // boot finishes in ~1 frame; reach the main loop
    let testCase = 1;
    const report = { machine, cases: [] };
    let failed = 0;
    for (const cs of cases) {
        const buf = Buffer.from(cs.state, 'hex');
        await writeByte('g_test_active', 0);        // re-arm the enter-wait poll
        await applyState(buf);
        await writeByte('g_test_case', testCase++ & 0xFF);
        // wait until the main loop reports the screen entered (display-off upload is several frames)
        let waited = 0;
        while (waited < 200 && (await readByte('g_test_active')) !== 1) {
            await step(1);
            waited++;
        }
        if ((await readByte('g_test_active')) !== 1) throw new Error(`${cs.name}: screen enter did not finish`);
        await step(4);
        await c.call('debug_pause');
        let png = await screenshotPng();
        const out = `shots/gb_screens/impl/${machine}_${cs.name}.png`;
        writeFileSync(out, png);
        let res = compare(png, cs.png);
        report.cases.push({ name: cs.name, png: out, expected: cs.png, pixels: res.count, first: res.first });
        console.log(`${machine} ${cs.name}: ${res.count === 0 ? 'PASS' : 'FAIL'} (${res.count} px)`);
        if (res.count !== 0) { failed++; console.log('   first diffs:', JSON.stringify(res.first.slice(0, 4))); }
        for (const st of (cs.stages || [])) {
            if (st.state) await applyState(Buffer.from(st.state, 'hex'));
            for (const [name, val] of Object.entries(st.writes || {})) {
                await writeSym(name, Buffer.from(val, 'hex'));
            }
            await step(st.frames || 16);
            await c.call('debug_pause');
            png = await screenshotPng();
            const out2 = `shots/gb_screens/impl/${machine}_${cs.name}_${st.name}.png`;
            writeFileSync(out2, png);
            res = compare(png, st.png);
            report.cases.push({ name: `${cs.name}_${st.name}`, png: out2, expected: st.png, pixels: res.count, first: res.first });
            console.log(`${machine} ${cs.name}_${st.name}: ${res.count === 0 ? 'PASS' : 'FAIL'} (${res.count} px)`);
            if (res.count !== 0) { failed++; console.log('   first diffs:', JSON.stringify(res.first.slice(0, 4))); }
        }
    }
    writeFileSync('build/gb_screens_impl/emu_report.json', JSON.stringify(report, null, 1) + '\n');
    console.log(`${machine}: ${report.cases.length} screens, ${failed} failed`);
    process.exit(failed ? 1 : 0);
}

await main();
