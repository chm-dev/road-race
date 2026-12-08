/*
 * nes_boot_check.mjs - the boot-state VRAM checks of nes_smoke.mjs alone (CHR-RAM $0000-$01FF = rd_chr0, nametable
 * $2000 = rd_nt0), after the same deterministic boot (hard reset, paused, 90 frames).  Quick regression probe.
 *   node tests/nes_boot_check.mjs                 # roms/road_race.nes
 *   RR_ROM=<abs path>.nes node tests/nes_boot_check.mjs
 */
import fs from 'node:fs';
import { callTool, readBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROM, NOI, startMesen, stopMesen, loadRom } from './nes_probe.mjs';

const SYM = symbolsFromNoi(NOI);
const SYM_FILE = SYM;
const S = n => requireSymbol(SYM, n);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const statusFrame = async () => { const m = /frame=(\d+)/.exec(await callTool('mesen_get_status')); return m ? +m[1] : -1; };
async function hardResetPaused() {
    const f0 = await statusFrame();
    await callTool('mesen_reset', { type: 'hard' });
    const t0 = Date.now();
    let f = await statusFrame();
    while (!(f >= 0 && f < f0) && Date.now() - t0 < 5000) { await sleep(50); f = await statusFrame(); }
    for (let k = 0; k < 20; k++) {
        await callTool('mesen_playback', { action: 'pause' });
        const a = await statusFrame(); await sleep(200); const b = await statusFrame();
        if (a === b) return;
    }
    throw new Error('hard reset: Mesen does not stay paused');
}
async function step(n) {
    while (n > 0) { const c = Math.min(n, 60); await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' }); n -= c; }
}
const diffs = (a, b) => { const out = []; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) out.push(i); return out; };

async function main() {
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await step(90);
        const chr = await readBytes(0, 512, 'NesChrRam');
        const chrRom = await readBytes(S('rd_chr0'), 512);
        const nt = await readBytes(0x2000, 1024, 'NesPpuMemory');
        const ntRom = await readBytes(S('rd_nt0'), 1024);
        const dc = diffs(chr, chrRom), dn = diffs(nt, ntRom);
        const ov = (await readBytes(S('_rd_overruns'), 1))[0];
        console.log(`overrun counter after boot (_rd_overruns): ${ov}`);
        console.log(`sky jobs left at frame 90 (_sky_jobs): ${(await readBytes(S('_sky_jobs'), 1))[0]}`);
        console.log(`__current_bank at the pause (5 = paused inside the collision window): ${(await readBytes(S('__current_bank'), 1))[0]}`);
        const fileRef = (name, n) => { const raw = fs.readFileSync(ROM); const a = SYM_FILE[name] - 0x8000; return raw.subarray(16 + a, 16 + a + n); };
        const fc = fileRef('_rd_chr0', 512), fn = fileRef('_rd_nt0', 1024);
        console.log(`boot CHR $0000-$01FF vs the ROM file (bank 0): ${diffs(chr, fc).length} differ; nametable $2000 vs the ROM file: ${diffs(nt, fn).length} differ`);
        if (process.env.BOOT_EXTRA) {
            await step(Number(process.env.BOOT_EXTRA));
            const chr2 = await readBytes(0, 512, 'NesChrRam');
            const nt2 = await readBytes(0x2000, 1024, 'NesPpuMemory');
            console.log(`after ${process.env.BOOT_EXTRA} more frames: _sky_jobs ${(await readBytes(S('_sky_jobs'), 1))[0]}, CHR diffs ${diffs(chr2, chrRom).length}, nametable diffs ${diffs(nt2, ntRom).length}`);
        }
        const vars = ['g_69', 'g_5F', 'g_1F', 'g_11', 'g_15', 'g_17', 'g_BDB6', '_coll_0F', '_coll_10', '_rs_dst', 'g_21', 'g_32', 'g_9F58'];
        const vals = [];
        for (const v of vars) vals.push(`${v}=${(await readBytes(S(v), 1))[0]}`);
        console.log('boot state: ' + vals.join(' '));
        console.log(`ROM ${ROM}`);
        console.log(`(CPU read of rd_chr0, UNRELIABLE when Mesen pauses inside a trampoline: ${dc.length} differ)`);
        console.log(`(CPU read of rd_nt0, same caveat: ${dn.length} differ)`);
        const sample = i => `${i}:${chr[i].toString(16)}/${chrRom[i].toString(16)}`;
        if (dc.length) console.log('CHR sample (vram/rom): ' + dc.slice(0, 8).map(sample).join(' '));
    } finally {
        stopMesen();
    }
}

main().catch(e => { console.error('FAIL', e.message); process.exitCode = 1; });
