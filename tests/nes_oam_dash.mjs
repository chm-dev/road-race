/*
 * nes_oam_dash.mjs - Stage 5 step 3 M1: the dashboard sprites (fuel marker full / low = yellow / red, radar light on /
 * off) must look the same in the -ChrBank 1 ROM (marker red = sprite palette 0 colour 3, palette 0 restored by the
 * kernel tail on line 178) as in the -ChrBank 0 ROM (palette 1 red).  Also: with junk in the band's sprite palette 0
 * (shadow $3F11-$3F13) the -ChrBank 1 dashboard sprites do not change (the tail restore works), and lines 178-239
 * outside the sprite boxes are compared as well (line 178 = the palette-write streak: reported, not required equal).
 *
 *   node tests/nes_oam_dash.mjs <rom1.nes> <rom0.nes> [shotdir]       (each ROM's .noi next to it)
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol, sleep } from './mcp_client.mjs';
import { ROOT, startMesen, stopMesen, hardResetPaused, exitAttract, startLeg } from './nes_probe.mjs';

const [ROM1, ROM0] = [process.argv[2], process.argv[3]];
const SHOTS = process.argv[4] || path.join(ROOT, 'shots', 'oam_m1');
fs.mkdirSync(SHOTS, { recursive: true });
let failures = 0;
function check(name, ok, detail = '') { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + detail : ''}`); if (!ok) failures++; }
async function step(n) { while (n > 0) { const c = Math.min(n, 60); await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' }); n -= c; } }

async function shots(rom, tag, junk) {
    const SYM = symbolsFromNoi(rom.replace(/\.nes$/, '.noi'));
    const S = n => requireSymbol(SYM, n);
    await callTool('mesen_load_rom', { filepath: rom });
    await sleep(1500);
    await callTool('mesen_playback', { action: 'pause' });
    await hardResetPaused();
    await step(90);                    // the ROM boots into the attract demo
    await exitAttract(S);              // -> map pending
    await startLeg(S);                 // -> driving: the demo clears g_17 every frame, so the radar light "on"
                                       //   state is only capturable here
    await writeBytes(S('rd_test_ctl'), [1]);
    await writeBytes(S('rd_test_pad'), [0]);
    await step(60);
    const out = {};
    for (const [fuel, fname] of [[40, 'full'], [5, 'low']]) {
        // the radar light blinks (2 frames on / 2 off) and the screenshot shows the OAM DMA'd one frame earlier: only
        // capture when the light state is the same on two consecutive frames (2026-12-06: the capture phase, not the ROM,
        // differed between the two ROMs and made this test fail)
        let prevLight = null;
        for (let k = 0; k < 24 && !(out[`${fname}_on`] && out[`${fname}_off`]); k++) {
            await writeBytes(S('g_23'), [fuel]);
            await writeBytes(S('g_17'), [0x80]);
            if (junk) await writeBytes(S('_crt0_paletteShadow') + 13, [0x30, 0x14, 0x2A]);
            await step(1);
            const oam = Array.from(await readBytes(4, 12, 'NesSpriteRam'));      // what this frame was drawn from
            const light = oam[8] < 0xEF ? 'on' : 'off';
            const stable = light === prevLight;
            prevLight = light;
            if (!stable) continue;
            const key = `${fname}_${light}`;
            if (out[key]) continue;
            const f = path.join(SHOTS, `dash_${tag}_${key}.png`);
            await callTool('mesen_take_screenshot', { outputFile: f });
            out[key] = { file: f, oam };
        }
    }
    return out;
}

async function main() {
    await startMesen();
    let a, b, c;
    try {
        a = await shots(ROM1, 'bank1', false);
        c = await shots(ROM1, 'bank1junk', true);
        b = await shots(ROM0, 'bank0', false);
    } finally {
        stopMesen();
    }
    for (const key of ['full_on', 'full_off', 'low_on', 'low_off']) {
        if (!a[key] || !b[key] || !c[key]) { check(`${key}: captured in all three runs`, false); continue; }
        const r = JSON.parse(execFileSync('python', ['-I', path.join(ROOT, 'tools', 'nes_oam_dashcmp.py'), a[key].file, b[key].file, c[key].file,
            JSON.stringify(a[key].oam), JSON.stringify(b[key].oam)], { encoding: 'utf8' }));
        check(`${key}: marker / light pixels -ChrBank 1 = -ChrBank 0`, r.box_bad === 0, `${r.box_bad} of ${r.box_px} px (boxes ${JSON.stringify(r.boxes)})`);
        check(`${key}: -ChrBank 1 with junk band sprite palette 0 = without (line-178 restore)`, r.junk_bad === 0, `${r.junk_bad} px differ in lines 179-239`);
        console.log(`INFO  ${key}: line 178 differs in ${r.l178} px (palette-write streak), lines 179-239 outside the boxes ${r.rest_bad} px (digits / needles state)`);
    }
    console.log(failures ? `${failures} FAILED` : 'ALL PASS');
    process.exit(failures ? 1 : 0);
}
main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
