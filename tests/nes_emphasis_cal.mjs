/*
 * nes_emphasis_cal.mjs - Mesen's RGB for the 64 NES colours under the D30 night emphasis (PPUMASK $E0), measured.
 *
 *   ./build.ps1
 *   node tests/nes_emphasis_cal.mjs     # starts its own MesenCE-MCP on :9100 and stops it (never with a smoke test)
 *
 * Why: Mesen's emphasis colours are not a simple scale of its 64-colour palette (greys: x0.70, not 0.9^2*1.1), so
 * the screenshot checks (tools/nes_road_gen.py check, dash_g4.py check_shots, nes_skyline_gen.py shots) take them from
 * this table.  Method: the ROM frozen at night (hour 8, test hook _rd_test_ctl = 3: the NMI keeps writing
 * PPUMASK = _rd_mask_top = shadow | $E0); a Lua hook at _nmi_exit overwrites palette RAM $3F00 (backdrop) with colour
 * k after the NMI's palette upload, so the sky lines 0-58 show k under emphasis; screenshot, pixel (8, 12).  The same
 * at day (hour $0F, no emphasis) must reproduce tests/data/palette_map.json (sanity of the method).
 * Output: tests/data/mesen_emphasis_rgb.json {"E0": [64 x "RRGGBB"], "plain": [...], ...}.
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, NOI, startMesen, stopMesen, loadRom } from './nes_probe.mjs';

const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const OUT = path.join(ROOT, 'tests', 'data', 'mesen_emphasis_rgb.json');
const SHOT = path.join(ROOT, 'shots', 'emph_cal.png');
const BOX = 0x0700;                     // test mailbox: colour k for the Lua hook
const PX = [8, 12];                     // sky pixel (outside the message line 30-37 and the hit pixel on line 59)

async function step(n) { await callTool('mesen_step', { cpuType: 'Nes', count: n, stepType: 'PpuFrame' }); }

// PNG pixel via python (PIL), as the checks read the screenshots
import { execFileSync } from 'node:child_process';
function pixel(file) {
    const out = execFileSync('python', ['-I', '-c',
        `import sys;from PIL import Image;print(*Image.open(sys.argv[1]).convert('RGB').getpixel((${PX[0]},${PX[1]})))`, file],
    { encoding: 'utf8' });
    return out.trim().split(/\s+/).map(Number);
}
const hex = c => c.map(v => v.toString(16).padStart(2, '0').toUpperCase()).join('');

async function sweep(hour) {
    await writeBytes(S('rd_test_ctl'), [1]);
    await writeBytes(S('g_79'), [hour]);
    await step(4);
    await writeBytes(S('rd_test_ctl'), [3]);            // freeze the logic: _rd_mask_top stays
    await step(2);
    const mask = (await readBytes(S('rd_mask_top'), 1))[0];
    const res = [];
    for (let k = 0; k < 64; k++) {
        await writeBytes(BOX, [k]);
        await step(2);
        await callTool('mesen_take_screenshot', { outputFile: SHOT });
        res.push(hex(pixel(SHOT)));
    }
    return { mask, res };
}

async function main() {
    fs.mkdirSync(path.dirname(SHOT), { recursive: true });
    await startMesen();
    let night, day, g30;
    try {
        await loadRom();
        await step(30);
        g30 = (await readBytes(S('g_30'), 1))[0];
        const lua = `emu.addMemoryCallback(function()
  emu.write(0, emu.read(${BOX}, emu.memType.nesMemory) & 0x3F, emu.memType.nesPaletteRam) end, emu.callbackType.exec, ${S('nmi_exit')})
emu.log("cal armed")`;
        const log = await callTool('mesen_run_lua_script', { code: lua, waitMs: 300, persistent: true });
        if (!/cal armed/.test(log)) throw new Error(`Lua: ${String(log).slice(0, 300)}`);
        night = await sweep(0x08);
        day = await sweep(0x0F);
    } finally {
        stopMesen();
    }
    const pm = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests', 'data', 'palette_map.json'), 'utf8')).nes_palette.rgb
        .map(s => s.toUpperCase());
    const plainBad = day.res.map((v, k) => v === pm[k] ? null : `$${k.toString(16)} ${v} != ${pm[k]}`).filter(Boolean);
    const ok = (night.mask & 0xE0) === 0xE0 && (day.mask & 0xE0) === 0 && plainBad.length === 0 && g30 !== 0x0E;
    const doc = {
        generated_by: 'tests/nes_emphasis_cal.mjs', emulator: 'MesenCE-MCP (NTSC, videoFilter None)',
        method: 'ROM frozen at hour 8 (night: _rd_mask_top & $E0 = $E0) / hour $0F; Lua at _nmi_exit sets palette RAM $3F00 = k; ' +
            `screenshot pixel (${PX}) on a sky line`,
        terrain: g30, mask_night: night.mask, mask_day: day.mask, plain_matches_palette_map: plainBad.length === 0,
        E0: night.res, plain: day.res,
    };
    fs.writeFileSync(OUT, JSON.stringify(doc, null, 1) + '\n');
    console.log(`night mask $${night.mask.toString(16)}, day mask $${day.mask.toString(16)}; plain vs palette_map: ` +
        `${plainBad.length ? plainBad.join(', ') : 'all 64 equal'}`);
    console.log(ok ? `PASS  wrote ${OUT}` : 'FAIL  calibration not valid');
    process.exitCode = ok ? 0 : 1;
}

main().catch(e => { console.error(e); stopMesen(); process.exitCode = 1; });
