/*
 * proto_check.mjs - verify the Road Race GB raster prototype against the pixel model.
 *
 *   .\tests\gb\run_emu.ps1 tests/gb/proto_check.mjs -Machine gbc -Rom roms/road_race
 *   .\tests\gb\run_emu.ps1 tests/gb/proto_check.mjs -Machine dmg -Rom roms/road_race
 *
 * Prototype-specific (reads src/gb/proto_data.c and these symbols from the .noi):
 *   _proto_raster_tab, _proto_freeze, _proto_anim_phase, _gb_frame_counter, _proto_is_cgb,
 *   and (optional, test builds) _proto_isr_calls, _proto_isr_bad.
 *
 * For all 32 animation phases the script forces the phase through _gb_frame_counter, freezes
 * the table, lets two frames render, reads the live {SCX,SCY} table and the screenshot and
 * checks:
 *   - the table equals 48 + proto_curve_anim[phase][line-40] on lines 40..87, 48 on the rest of
 *     0..111, SCY 0 on 0..111, entry 112 = {0, 32} (dashboard);
 *   - every one of the 160x144 pixels equals the source picture sampled with that table
 *     (GBC: palette/tile attributes; DMG: 4 shades by luminance; BGP is the identity map);
 *   - at the straight phases 8 and 24 the screen equals the accepted mockup PNG;
 *   - natural (unpoked) frames at intervals, and optional ISR call / late counters.
 * Requires run_emu.ps1, which turns Gearboy's ColorCorrection off (nearest-colour mapping).
 */
import { mkdirSync, readFileSync, writeFileSync } from 'fs';
import * as c from './gearboy_client.mjs';
import { decodePng } from './png.mjs';
if (process.env.GB_SAVE_SHOTS) mkdirSync('shots/gb', { recursive: true });

const txt = r => r.map(x => x.text || '').join('');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const hex = v => v.toString(16).toUpperCase().padStart(4, '0');
const noi = readFileSync(process.env.GB_NOI || 'roms/road_race_gb.noi', 'utf8');
const sym = n => { const m = new RegExp(`DEF ${n} 0x([0-9A-Fa-f]+)`).exec(noi); return m ? parseInt(m[1], 16) : null; };
const need = n => { const a = sym(n); if (a === null) { console.error(`missing symbol ${n}`); process.exit(2); } return a; };

// ---- prototype data (same generator as src/gb/proto_data.c) ----
const src = readFileSync('src/gb/proto_data.c', 'utf8');
const parseU8 = name => {
    const m = new RegExp(`const uint8_t ${name}\\[\\d*\\] = \\{([\\s\\S]*?)\\};`).exec(src);
    return [...m[1].replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/0x([0-9A-Fa-f]{2})/g)].map(x => parseInt(x[1], 16));
};
const anim = (() => {
    const m = /const int8_t proto_curve_anim\[PROTO_ANIM_PHASES\]\[PROTO_CURVE_LINES\] = \{([\s\S]*?)\};/.exec(src);
    const v = [...m[1].replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/-?\d+/g)].map(x => parseInt(x[0], 10));
    return Array.from({ length: 32 }, (_, p) => v.slice(p * 48, p * 48 + 48));
})();
const PALWORDS = (() => {
    const m = /const uint16_t proto_gbc_palettes\[32\] = \{([\s\S]*?)\};/.exec(src);
    return [...m[1].replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/0x([0-9A-Fa-f]{4})/g)].map(x => parseInt(x[1], 16));
})();
const GBC = {
    tiles: parseU8('proto_gbc_tiles'), map: parseU8('proto_gbc_map'), attr: parseU8('proto_gbc_attr'),
    pals: Array.from({ length: 8 }, (_, p) => Array.from({ length: 4 }, (_, j) => {
        const w = PALWORDS[p * 4 + j];
        return [((w >> 0) & 31) << 3, ((w >> 5) & 31) << 3, ((w >> 10) & 31) << 3];
    })),
};
const DMG = { tiles: parseU8('proto_dmg_tiles'), map: parseU8('proto_dmg_map') };
const BASE_SCX = 48, CURVE_FIRST = 40, CURVE_LINES = 48;
const ALL_RGB = [...new Set(GBC.pals.flat().map(c => c.join(',')))].map(s => s.split(',').map(Number));
const nearestRgb = col => ALL_RGB.reduce((best, e) => {
    const d = (col[0] - e[0]) ** 2 + (col[1] - e[1]) ** 2 + (col[2] - e[2]) ** 2;
    return d < best.d ? { d, e } : best;
}, { d: Infinity, e: null }).e;
const lum = c => 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2];

// ---- Gearboy helpers ----
const step = async n => {
    while (n > 0) {
        const k = Math.min(n, 1000);
        const r = JSON.parse(txt(await c.call('debug_step_frame', { frames: k, mode: 'sync' })));
        if (!r.success) throw new Error(`debug_step_frame failed: ${JSON.stringify(r)}`);
        n -= k;
    }
};
const pause = () => c.call('debug_pause');
const readWram = async (addr, size) => {
    const o = JSON.parse(txt(await c.call('read_memory', { area: 6, offset: hex(addr - 0xC000), size })));
    return o.data.trim().split(/\s+/).map(h => parseInt(h, 16));
};
const writeWram = (addr, bytes) => c.call('write_memory', {
    area: 6, offset: hex(addr - 0xC000),
    bytes: (Array.isArray(bytes) ? bytes : [...bytes]).map(b => (b & 255).toString(16).padStart(2, '0')).join(' ')
});
const screenshot = async () => {
    for (const x of await c.call('get_screenshot', {})) if (x.type === 'image') {
        const buf = Buffer.from(x.data, 'base64');
        return { png: decodePng(buf), buf };
    }
    throw new Error('no screenshot image');
};
const shotFile = name => decodePng(readFileSync(`shots/gb_mockups/${name}`));

// ---- checks ----
const TAB = need('_proto_raster_tab'), FREEZE = need('_proto_freeze'), PHASE = need('_proto_anim_phase');
const FC = need('_gb_frame_counter'), ISCGB = need('_proto_is_cgb');
const CALLS = sym('_proto_isr_calls'), BAD = sym('_proto_isr_bad');
let failures = 0, checks = 0;
const fail = msg => { failures++; console.log('FAIL ' + msg); };

function checkTable(table, phase) {
    const bad = [];
    for (let i = 0; i < 112; i++) {
        const k = i - CURVE_FIRST;
        const want = BASE_SCX + (k >= 0 && k < CURVE_LINES ? anim[phase][k] : 0);
        if (table[i * 2] !== want || table[i * 2 + 1] !== 0) bad.push(`line ${i}: ${table[i * 2]},${table[i * 2 + 1]} want ${want},0`);
    }
    if (table[224] !== 0 || table[225] !== 32) bad.push(`entry 112: ${table[224]},${table[225]} want 0,32`);
    return bad;
}

function checkPixels(png, table, cgb) {
    let mismatches = 0;
    if (cgb) {
        const cmap = new Map();
        for (let y = 0; y < 144; y++) for (let x = 0; x < 160; x++) {
            const c0 = png.px(x, y);
            if (!cmap.has(c0.join(','))) cmap.set(c0.join(','), nearestRgb(c0));
        }
        for (let y = 0; y < 144; y++) {
            const i = Math.min(y, 112) * 2, scx = table[i], scy = table[i + 1];
            for (let x = 0; x < 160; x++) {
                const sx = (scx + x) & 255, sy = (scy + y) & 255;
                const ti = GBC.map[(sy >> 3) * 32 + (sx >> 3)];
                const lo = GBC.tiles[ti * 16 + (sy & 7) * 2], hi = GBC.tiles[ti * 16 + (sy & 7) * 2 + 1];
                const b = 7 - (sx & 7), ci = ((lo >> b) & 1) | (((hi >> b) & 1) << 1);
                const want = GBC.pals[GBC.attr[(sy >> 3) * 32 + (sx >> 3)] & 7][ci];
                const got = cmap.get(png.px(x, y).join(','));
                if (got[0] !== want[0] || got[1] !== want[1] || got[2] !== want[2]) mismatches++;
            }
        }
    } else {
        const cols = [...new Set(Array.from({ length: 144 * 160 }, (_, i) => png.px(i % 160, Math.floor(i / 160)).join(',')))].map(s => s.split(',').map(Number));
        if (cols.length !== 4) { fail(`DMG screenshot has ${cols.length} colours, expected 4`); return 99999; }
        const shade = new Map(cols.sort((a, b) => lum(b) - lum(a)).map((c, i) => [c.join(','), i]));
        for (let y = 0; y < 144; y++) {
            const i = Math.min(y, 112) * 2, scx = table[i], scy = table[i + 1];
            for (let x = 0; x < 160; x++) {
                const sx = (scx + x) & 255, sy = (scy + y) & 255;
                const ti = DMG.map[(sy >> 3) * 32 + (sx >> 3)];
                const lo = DMG.tiles[ti * 16 + (sy & 7) * 2], hi = DMG.tiles[ti * 16 + (sy & 7) * 2 + 1];
                const b = 7 - (sx & 7), ci = ((lo >> b) & 1) | (((hi >> b) & 1) << 1);
                if (shade.get(png.px(x, y).join(',')) !== ci) mismatches++;
            }
        }
    }
    return mismatches;
}

function compareMockup(png, cgb) {
    // straight phases: screen must equal the accepted day mockup
    const mock = shotFile(cgb ? 'gb_gbc_driving_day.png' : 'gb_dmg_driving_day.png');
    let mism = 0;
    if (cgb) {
        const colors = [...new Set(Array.from({ length: 144 * 160 }, (_, i) => mock.px(i % 160, Math.floor(i / 160)).join(',')))].map(s => s.split(',').map(Number));
        const cmap = new Map();
        for (let y = 0; y < 144; y++) for (let x = 0; x < 160; x++) {
            const c0 = png.px(x, y).join(',');
            if (cmap.has(c0)) continue;
            const col = c0.split(',').map(Number);
            cmap.set(c0, colors.reduce((best, e) => {
                const d = (col[0] - e[0]) ** 2 + (col[1] - e[1]) ** 2 + (col[2] - e[2]) ** 2;
                return d < best.d ? { d, e } : best;
            }, { d: Infinity, e: null }).e.join(','));
        }
        for (let y = 0; y < 144; y++) for (let x = 0; x < 160; x++) {
            const want = mock.px(x, y), got = cmap.get(png.px(x, y).join(','));
            if (got !== want.join(',')) mism++;
        }
    } else {
        const mc = [...new Set(Array.from({ length: 144 * 160 }, (_, i) => mock.px(i % 160, Math.floor(i / 160)).join(',')))].map(s => s.split(',').map(Number))
            .sort((a, b) => lum(b) - lum(a)).map(c => c.join(','));
        const sc = [...new Set(Array.from({ length: 144 * 160 }, (_, i) => png.px(i % 160, Math.floor(i / 160)).join(',')))].map(s => s.split(',').map(Number))
            .sort((a, b) => lum(b) - lum(a)).map(c => c.join(','));
        if (mc.length !== 4 || sc.length !== 4) { fail(`mockup/shade count DMG ${mc.length}/${sc.length}`); return 99999; }
        for (let y = 0; y < 144; y++) for (let x = 0; x < 160; x++) {
            if (mc.indexOf(mock.px(x, y).join(',')) !== sc.indexOf(png.px(x, y).join(','))) mism++;
        }
    }
    return mism;
}

async function verify(label, phase, cgb, opts = {}) {
    const table = await readWram(TAB, 256);
    const phaseNow = (await readWram(PHASE, 1))[0];
    const { png, buf } = await screenshot();
    if (process.env.GB_SAVE_SHOTS && label.startsWith('phase')) {
        writeFileSync(`shots/gb/proto_${cgb ? 'gbc' : 'dmg'}_phase${String(phase).padStart(2, '0')}.png`, buf);
    }
    const terr = checkTable(table, phase);
    const pix = checkPixels(png, table, cgb);
    let mock = '';
    if (phase === 8 || phase === 24) {
        const m = compareMockup(png, cgb);
        mock = ` mockup ${m === 0 ? 'ok' : 'FAIL(' + m + ')'}`;
        if (m !== 0) fail(`${label}: differs from accepted mockup in ${m} px`);
        checks++;
    }
    const ok = terr.length === 0 && pix === 0 && phaseNow === phase;
    checks++;
    let extra = '';
    if (CALLS !== null) extra += ` isr_calls=${(await readWram(CALLS, 1))[0]}`;
    if (BAD !== null) {
        const b = (await readWram(BAD, 1))[0];
        extra += ` isr_bad=${b}`;
    }
    if (!ok || opts.verbose) {
        console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}: phase ${phase} (anim_phase ${phaseNow}), pixels wrong ${pix}, table errors ${terr.length}${mock}${extra}`);
        if (terr.length) console.log('     ' + terr.slice(0, 4).join('; '));
        if (!ok) failures++;
    } else {
        console.log(`ok   ${label}: phase ${phase}, 160x144 pixels exact${mock}${extra}`);
    }
}

async function freezeAtCurrent() {
    await pause();
    await writeWram(FREEZE, [1]);
    await step(2);
    await pause();
}

async function forcePhase(p) {
    await pause();
    await writeWram(FREEZE, [0]);
    const v = ((p << 1) - 1) & 0xFFFF;
    await writeWram(FC, [v & 0xFF, v >> 8]);
    await step(1);                       // main loop: counter++ -> p*2, animate() -> phase p
    await freezeAtCurrent();
}

// ---- run ----
await c.init();
await c.call('debug_pause');
await step(10);
const isCgb = (await readWram(ISCGB, 1))[0] === 1;
const cpu = JSON.parse(txt(await c.call('get_cpu_status', {})));
console.log(`proto_check: ${isCgb ? 'GBC' : 'DMG'} path, double speed ${cpu.double_speed}, counters ${CALLS !== null ? 'on' : 'off'}`);

// call/late counters over a natural run (if this is a test build)
if (CALLS !== null || BAD !== null) {
    await pause(); await writeWram(FREEZE, [0]);
    const c0 = CALLS !== null ? (await readWram(CALLS, 1))[0] : 0;
    const b0 = BAD !== null ? (await readWram(BAD, 1))[0] : 0;
    await step(16);
    await pause();
    const c1 = CALLS !== null ? (await readWram(CALLS, 1))[0] : 0;
    const b1 = BAD !== null ? (await readWram(BAD, 1))[0] : 0;
    if (CALLS !== null) {
        const d = (c1 - c0 + 256) & 255;
        if (d !== 0) fail(`16 frames: ISR calls +${d}, expected 16*112 mod 256 = 0`);
        else console.log('ok   16 frames: ISR calls = 112/frame (mod 256 = 0)');
    }
    if (BAD !== null) {
        const d = (b1 - b0 + 256) & 255;
        if (d !== 0) fail(`16 frames: ${d} late ISR entries/writes`);
        else console.log('ok   16 frames: 0 late ISR entries/writes');
    }
}

// all 32 animation phases
let bad = 0;
for (let p = 0; p < 32; p++) {
    await forcePhase(p);
    await verify(`phase ${String(p).padStart(2)}`, p, isCgb);
}
// natural animation: run unpoked frames, freeze, check
await pause(); await writeWram(FREEZE, [0]);
for (let i = 0; i < 6; i++) {
    await step(37);
    await freezeAtCurrent();
    const ph = (await readWram(PHASE, 1))[0];
    await verify(`natural ${i}`, ph, isCgb);
    await writeWram(FREEZE, [0]);
}
console.log(failures ? `FAILED: ${failures} of ${checks} checks` : `PASS: ${checks} checks, all 32 phases pixel-exact`);
process.exit(failures ? 1 : 0);
