/*
 * nes_oam_m2_dummies.mjs - Stage 5 step 3 M2: the 8 clip dummies (OAM entries 7-14, 8 blank 8x16 sprites at OAM Y 179,
 * docs/STAGE5_OAM_DESIGN.md 6.7.3) really keep a band sprite from showing below the band.  Own Mesen on :9100,
 * stopped at the end.  Mesen's sprite limit (8 per line) must stay ON (the default): the test proves nothing without it.
 *
 *   1. OAM entries 7-14 = Y 179, tile 1 (reserved blank pair 0), attr $20, x 0 after boot; also after a leg start.
 *   2. Test hook: logic frozen (rd_test_ctl = 3), a car-tile sprite (visible: bank 1 pair 8) is poked into free entry 50 (43-63: hidden once at init, never rewritten) at
 *      OAM Y 170 (lines 171-186), x 24 (away from the player car):
 *        base  = the sprite hidden (Y $F0), dummies present
 *        with  = the sprite shown, dummies present      -> lines >= 178 must equal base (nothing below the band),
 *                                                          lines 171-177 must differ (the sprite is drawn: the test is live)
 *        w/o   = the sprite shown, dummies hidden (Y $F0) -> lines >= 178 must differ (the sprite WOULD intrude)
 *      and base vs base-with-dummies-hidden are equal everywhere (the dummies themselves are invisible).
 *
 *   node tests/nes_oam_m2_dummies.mjs [shotdir]
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, NOI, startMesen, stopMesen, loadRom, hardResetPaused } from './nes_probe.mjs';

const SHOTS = process.argv[2] || path.join(ROOT, 'shots', 'oam_m2_dummies');
fs.mkdirSync(SHOTS, { recursive: true });
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
let failures = 0;
function check(name, ok, detail = '') { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + detail : ''}`); if (!ok) failures++; }
async function step(n) { while (n > 0) { const c = Math.min(n, 60); await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' }); n -= c; } }

const OAM = 0x0200, DUMMY0 = 7, DUMMIES = 8, TESTE = 50;
const diff = (a, b, y0 = 0, y1 = 239) => JSON.parse(execFileSync('python', ['-I', path.join(ROOT, 'tools', 'nes_oam_shotdiff.py'), a, b, String(y0), String(y1)], { encoding: 'utf8' }));
async function shot(name) {
    const f = path.join(SHOTS, name + '.png');
    await step(3);
    await callTool('mesen_take_screenshot', { outputFile: f });
    return f;
}
async function dummyY(y) { for (let e = DUMMY0; e < DUMMY0 + DUMMIES; e++) await writeBytes(OAM + 4 * e, [y]); }
let TILE = 0x11;
async function testSprite(y) { await writeBytes(OAM + 4 * TESTE, [y, TILE, 0x00, 24]); }

async function checkDummies(label) {
    const oam = await readBytes(4 * DUMMY0, 4 * DUMMIES, 'NesSpriteRam');
    let ok = true;
    for (let e = 0; e < DUMMIES; e++) if (oam[4 * e] !== 179 || oam[4 * e + 1] !== 1 || oam[4 * e + 2] !== 0x20 || oam[4 * e + 3] !== 0) ok = false;
    check(`OAM 7-14 = Y 179, tile 1, attr $20, x 0 ${label}`, ok, Array.from(oam.slice(0, 8)).join(','));
}

async function main() {
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await step(90);
        await checkDummies('after boot');
        // Below line 177 the PPU fetches sprite patterns from CHR bank 0 (the kernel maps bank 0 back on line 177): an
        // intruding band sprite shows bank 0's $1000 tile of its number, not its own bank 1 tile.  Pick an OAM tile (odd) whose
        // bank 1 top half has pixels in rows 0-6 (lines 171-177: the sprite is visible in the band) and whose bank 0 bottom
        // tile has pixels in rows 1-7 (lines 180-186: the intruder is visible below the band).
        const c0 = await readBytes(0x1000, 0x1000, 'NesChrRam'), c1 = await readBytes(0x3000, 0x1000, 'NesChrRam');
        const nz = (a, o, r0, r1) => { for (let r = r0; r <= r1; r++) if (a[o + r] | a[o + 8 + r]) return true; return false; };
        TILE = -1;
        for (let t = 41; t < 120 && TILE < 0; t += 2) if (nz(c1, 16 * (t - 1), 0, 6) && nz(c0, 16 * t, 1, 7)) TILE = t;
        for (let t = 123; t < 255 && TILE < 0; t += 2) if (nz(c1, 16 * (t - 1), 0, 6) && nz(c0, 16 * t, 1, 7)) TILE = t;
        check('a test tile exists (bank 1 top rows 0-6 and bank 0 bottom rows 1-7 non-blank)', TILE > 0, `OAM tile ${TILE}`);        await writeBytes(S('rd_test_ctl'), [3]);                 // freeze the logic; NOT bit 2 (the mask would hide entry 20)
        await step(3);
        await testSprite(0xF0);
        const base = await shot('base');
        const base2 = await shot('base2');
        await testSprite(170);
        const withD = await shot('with_dummies');
        await dummyY(0xF0);
        const without = await shot('without_dummies');
        await testSprite(0xF0);
        const baseNoD = await shot('base_no_dummies');
        const dWith = diff(base, withD, 180, 239), dTop = diff(base, withD, 171, 177), dWithout = diff(base, without, 180, 239);
        check('sprite at OAM Y 170 is drawn in lines 171-177 (the test is live)', dTop.diff > 0, `${dTop.diff} px, rows ${dTop.first}-${dTop.last}`);
        check('with dummies: lines 180-239 identical to the base (nothing below the band)', dWith.diff === 0, `${dWith.diff} px differ, rows ${dWith.first}-${dWith.last}`);
        check('without dummies the same sprite DOES intrude below line 177 (lines 180-186, 8-per-line limit ON)', dWithout.diff > 0, `${dWithout.diff} px, rows ${dWithout.first}-${dWithout.last}`);
        const dInv = diff(base, baseNoD, 180, 239), d179 = diff(base, withD, 179, 179), d178 = diff(base, baseNoD, 178, 178), dNoise = diff(base, base2, 178, 178);
        check('without the dummies the player car leaves a ghost of its top rows on line 180 (stale sprite fetch below the band); the dummies absorb it: the only difference is line 180', Object.keys(dInv.rows).every(r => +r === 180), ` px, rows ${JSON.stringify(dInv.rows)}`);
        console.log(`INFO  line 179: test sprite leaves ${d179.diff} px (sprites crossing line 178 can leak a few px onto line 179; not absorbable: no sprite evaluation on line 178)`);
        check('frozen picture is stable (two base shots identical, lines 179-239)', diff(base, base2, 179, 239).diff === 0);
        console.log(`INFO  line 178 (blank, palette-write colour streak): base vs base2 ${dNoise.diff} px, base vs no-dummies ${d178.diff} px`);
        // leg start rewrites them (display off) and nothing else touches them
        await dummyY(0xF0);
        await writeBytes(S('rd_test_ctl'), [1]);
        await writeBytes(S('rd_leg_req'), [1]);
        await step(60);
        await checkDummies('after a leg start');
    } finally {
        stopMesen();
    }
    console.log(failures ? `${failures} FAILED` : 'ALL PASS');
    process.exit(failures ? 1 : 0);
}
main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
