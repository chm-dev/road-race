/*
 * nes_smoke.mjs - Stage 2 smoke test of roms/road_race.nes (own crt0/NMI scaffolding).
 *
 *   ./build.ps1
 *   node tests/nes_smoke.mjs            # starts its own MesenCE-MCP on :9100 and stops it
 *   $env:MESEN_ATTACH='1'; node tests/nes_smoke.mjs   # use a running Mesen (fresh one: Lua persists)
 *
 * Checks: iNES header; boot (display on, _XINIT copied); CHR-RAM tiles; palette;
 * kernel tables in RAM; nametable text; then over 300 stepped frames with a Lua
 * probe: one NMI and one OAM DMA per frame, main loop never loses a frame and
 * never calls vsync(), shadow OAM reaches the PPU while sprites move, the frame
 * counter reaches the nametable through the VRAM buffer, the kernel band starts
 * on the sprite-0 line every frame with every row-select write in hblank, and
 * screenshots spread over the 300 frames match the band pattern pixel for pixel.
 * Screenshots: shots/stage2/smoke_fNNN.png.
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, stepFrames, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, ROM, NOI, startMesen, stopMesen, loadRom, armProbe, readProbe, kernelTables, bandMismatches } from './nes_probe.mjs';
import { readPng } from './png.mjs';

const FRAMES = 300;
const SHOT_EVERY = 50;
const SHOT_DIR = path.join(ROOT, 'shots', 'stage2');

let failures = 0;
function check(name, ok, detail = '') {
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + detail : ''}`);
    if (!ok) failures++;
}
const eq = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const hex = a => a.map(v => v.toString(16).padStart(2, '0')).join(' ');
const u16 = b => b[0] | (b[1] << 8);
const digitsValue = d => d.reduce((v, x) => v * 10 + x, 0);

async function main() {
    if (!fs.existsSync(ROM) || !fs.existsSync(NOI)) throw new Error('Build first: ./build.ps1');
    const rom = fs.readFileSync(ROM);
    const mapper = ((rom[6] >> 4) & 0x0f) | (rom[7] & 0xf0);
    check('iNES magic', rom[0] === 0x4e && rom[1] === 0x45 && rom[2] === 0x53 && rom[3] === 0x1a);
    check('mapper 30, CHR-RAM', mapper === 30 && rom[5] === 0, `mapper=${mapper} chr=${rom[5]}`);
    check('size matches header', rom.length === 16 + rom[4] * 16384, `size=${rom.length} prg=${rom[4]}`);

    const SYM = symbolsFromNoi(NOI);
    const S = n => requireSymbol(SYM, n);

    await startMesen();
    try {
        await loadRom();

        // ---- boot state
        const disp = (await readBytes(S('_oam_valid_display_on'), 1))[0];
        check('display on after init', (disp & 0x40) === 0, `flags=0x${disp.toString(16)}`);
        check('_XINIT copied (test_mode = 3)', (await readBytes(S('test_mode'), 1))[0] === 3);
        check('OAM DMA page = $02', (await readBytes(S('_shadow_OAM_base'), 1))[0] === 2);

        // ---- CHR-RAM (NES planar: 8 bytes plane 0, 8 bytes plane 1)
        const chr = await readBytes(0, 0x600, 'NesChrRam');
        check('BG tile 1 solid', eq(chr.slice(0x10, 0x20), Array(16).fill(0xff)), hex(chr.slice(0x10, 0x20)));
        check('BG tile 2 left half', eq(chr.slice(0x20, 0x30), Array(16).fill(0xf0)), hex(chr.slice(0x20, 0x30)));
        const glyph0 = [0x3c, 0x66, 0x6e, 0x76, 0x66, 0x66, 0x3c, 0x00];
        check('font tile "0" ($30)', eq(chr.slice(0x300, 0x308), glyph0), hex(chr.slice(0x300, 0x310)));
        const spr = await readBytes(0x1000, 32, 'NesChrRam');
        check('sprite tile 0 (hit row)', eq(spr.slice(0, 16), [0xff, 0, 0, 0, 0, 0, 0, 0, 0xff, 0, 0, 0, 0, 0, 0, 0]), hex(spr.slice(0, 16)));
        check('sprite tile 1 (mover)', spr.slice(16, 32).some(v => v !== 0));

        // ---- palette
        const pal = await readBytes(0x3f00, 32, 'NesPpuMemory');
        check('BG palette 0', eq(pal.slice(0, 4), [0x0f, 0x16, 0x2a, 0x30]), hex(pal.slice(0, 4)));
        check('sprite palette 0', eq(pal.slice(17, 20), [0x27, 0x21, 0x30]), hex(pal.slice(16, 20)));

        // ---- kernel tables in RAM (fixed addresses, no page crossing)
        const { xs, ys, lo } = kernelTables();
        const kx = S('kt_x'), ky = S('kt_y'), kl = S('kt_lo');
        check('kt_x/kt_y/kt_lo at $069A/$0700/$0766', kx === 0x69a && ky === 0x700 && kl === 0x766,
            `${kx.toString(16)} ${ky.toString(16)} ${kl.toString(16)}`);
        for (const a of [kx, ky, kl]) check(`table $${a.toString(16)} no page crossing`, (a & 0xff) + 101 <= 0xff);
        check('kt_x matches model', eq(await readBytes(kx, 102), xs));
        check('kt_y matches model', eq(await readBytes(ky, 102), ys));
        check('kt_lo matches model', eq(await readBytes(kl, 102), lo));

        // ---- nametable text
        const txt = async (col, row, n) => String.fromCharCode(...await readBytes(0x2000 + row * 32 + col, n, 'NesPpuMemory'));
        const t1 = await txt(2, 1, 23), t2 = await txt(2, 2, 12);
        check('title text in nametable', t1 === 'ROAD RACE NES - STAGE 2', JSON.stringify(t1));
        check('"TEST PATTERN" label', t2 === 'TEST PATTERN', JSON.stringify(t2));

        // ---- run 300 frames under the probe
        await armProbe(S);
        await stepFrames(2);
        const before = {
            t: u16(await readBytes(S('sys_time'), 2)),
            loop: u16(await readBytes(S('loop_count'), 2)),
            nt: (await readBytes(0x2000 + 6 * 32 + 8, 5, 'NesPpuMemory')).map(v => v - 0x30),
        };
        const oamA = await readBytes(0, 256, 'NesSpriteRam');
        const ramA = await readBytes(0x200, 256);
        await stepFrames(1);
        const oamB = await readBytes(0, 256, 'NesSpriteRam');
        const ramB = await readBytes(0x200, 256);

        fs.mkdirSync(SHOT_DIR, { recursive: true });
        let shotsBad = 0, shots = 0;
        for (let f = 1; f < FRAMES; f += SHOT_EVERY) {
            const n = Math.min(SHOT_EVERY, FRAMES - f);
            await stepFrames(n);
            const file = path.join(SHOT_DIR, `smoke_f${String(f + n).padStart(3, '0')}.png`);
            await callTool('mesen_take_screenshot', { outputFile: file });
            const m = bandMismatches(readPng(file));
            shots++;
            if (m.bad) { shotsBad++; console.log(`      ${path.basename(file)}: ${m.bad} wrong band pixels, lines ${m.lines.join(',')}`); }
        }
        const after = {
            t: u16(await readBytes(S('sys_time'), 2)),
            loop: u16(await readBytes(S('loop_count'), 2)),
            nt: (await readBytes(0x2000 + 6 * 32 + 8, 5, 'NesPpuMemory')).map(v => v - 0x30),
            ram: await readBytes(S('counter_digits'), 5),
        };
        const p = await readProbe();
        const steps = FRAMES;   // 1 + the stepped chunks

        check('NMI counter: +1 per frame', ((after.t - before.t) & 0xffff) === steps, `delta=${(after.t - before.t) & 0xffff} frames=${steps}`);
        check('main loop: no lost frame', ((after.loop - before.loop) & 0xffff) === steps, `delta=${(after.loop - before.loop) & 0xffff}`);
        check('one NMI per band', Math.abs(p.nmis - p.frames) <= 1, `nmis=${p.nmis} bands=${p.frames}`);
        check('OAM DMA ($4014) exactly once per frame', p.dma.min === 1 && p.dma.max === 1, JSON.stringify(p.dma));
        check('vsync() never called by the loop', p.vsync_calls === 0, `calls=${p.vsync_calls}`);
        const moved = [1, 2, 3, 4, 5, 6, 7].filter(i => oamA[i * 4 + 3] !== oamB[i * 4 + 3]).length;
        check('PPU OAM follows the moving sprites frame to frame', moved === 7, `moved=${moved}/7`);
        const oamMatch = eq(oamB, ramB) || eq(oamB, ramA);
        check('PPU OAM = shadow OAM page $02 (this or previous frame)', oamMatch);
        check('sprite 0 at Y=74 X=16 in PPU OAM', oamB[0] === 74 && oamB[3] === 16, hex(oamB.slice(0, 4)));
        const vNt0 = digitsValue(before.nt), vNt1 = digitsValue(after.nt), vRam = digitsValue(after.ram);
        check('frame counter reaches the nametable via the VRAM buffer', vNt1 - vNt0 === steps && (vRam - vNt1 === 0 || vRam - vNt1 === 1),
            `nt ${vNt0} -> ${vNt1}, ram ${vRam}`);
        check('sprite-0 hit on line 75 every frame', p.hit_sl.min === 75 && p.hit_sl.max === 75, JSON.stringify(p.hit_sl));
        check('103 row-select writes per frame (102 + restore)', p.w_count.min === 103 && p.w_count.max === 103, JSON.stringify(p.w_count));
        check('every row-select write in hblank (dots 257-320)', p.w_dot.min >= 257 && p.w_dot.max <= 320 &&
            p.w_dot_restore.min >= 257 && p.w_dot_restore.max <= 320, `${JSON.stringify(p.w_dot)} restore ${JSON.stringify(p.w_dot_restore)}`);
        check('every X write after the visible line (dot >= 257)', p.x_dot.min >= 257 && p.x_dot_restore.min >= 257,
            `${JSON.stringify(p.x_dot)} restore ${JSON.stringify(p.x_dot_restore)}`);
        check('band lines 75..177', p.w_sl_first.min === 75 && p.w_sl_first.max === 75 && p.w_sl_last.min === 177 && p.w_sl_last.max === 177,
            `${JSON.stringify(p.w_sl_first)} ${JSON.stringify(p.w_sl_last)}`);
        check('band constant length', p.band.max - p.band.min <= 1, JSON.stringify(p.band));
        check(`band pixel-exact in ${shots} screenshots over ${FRAMES} frames`, shotsBad === 0, `bad=${shotsBad}`);
        console.log('probe', JSON.stringify(p));
    } finally {
        stopMesen();
    }
    console.log(failures ? `\n${failures} check(s) FAILED` : '\nALL PASS');
    process.exitCode = failures ? 1 : 0;
}

main().catch(e => { console.error(e); stopMesen(); process.exitCode = 2; });
