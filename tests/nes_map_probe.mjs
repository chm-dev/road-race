/*
 * nes_map_probe.mjs - diagnosis of the map destination input (SELECT+A / stick down), roms/road_race.nes.
 *
 *   ./build.ps1 (or the ROM already built)
 *   node tests/nes_map_probe.mjs        # starts its own MesenCE-MCP on :9100 and stops it
 *
 * Input: the test hook (_rd_test_ctl bit 0 = the pad reads _rd_test_pad), as the other tests do. The real pad is
 * not read while the hook is on; the hook is cleared at the end.
 * Steps (per frame, one frame per mesen_step):
 *   1. no input, 120 frames: g_map_pend, g_3C, g_35, g_5C, g_C9 (expect 1, 12, 4, $FF, countdown 7..0)
 *   2. stick DOWN (pad B, 0x40) for 40 frames: _rd_porta, g_C9, g_map_pick, g_3D, g_32 (expect PORTA low nibble
 *      $D while held, map_select every 8th pending frame = g_C9 reloads to 7, g_map_pick 1)
 *   3. release 5 frames, SELECT+A (0xA0) for one frame, then 60 frames: _map_mode, g_map_pend, g_map_pick,
 *      _rd_leg_req, g_3C, g_3D, g_32
 * Prints one line per frame and the summary.  Addresses come from roms/road_race.noi (RR_ROM overrides the ROM).
 */
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { NOI, startMesen, stopMesen, loadRom, hardResetPaused } from './nes_probe.mjs';

const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const PAD = { A: 0x80, B: 0x40, SEL: 0x20 };
const hex = v => '$' + v.toString(16).toUpperCase().padStart(2, '0');

async function frame() {
    await callTool('mesen_step', { cpuType: 'Nes', count: 1, stepType: 'PpuFrame' });
}

async function snap() {
    const b = await readBytes(S('_map_mode'), 9);            // _map_mode, ms_y, g_map_pend, g_map_pick, g_C9, g_3C, g_35, g_AD, g_A2
    const c = await readBytes(S('_rd_test_ctl'), 4);         // _rd_test_ctl, _rd_test_pad, _rd_leg_req, _rd_porta
    const [g32] = await readBytes(S('g_32'), 1);
    const [g5C] = await readBytes(S('g_5C'), 1);
    const [g3D] = await readBytes(S('g_3D'), 1);
    return {
        mode: b[0], pend: b[2], pick: b[3], C9: b[4], g3C: b[5], g35: b[6],
        testPad: c[1], legReq: c[2], porta: c[3], g32, g5C, g3D,
    };
}

const fmt = s => `mode=${s.mode} pend=${s.pend} pick=${s.pick} C9=${s.C9} 3C=${s.g3C} 3D=${s.g3D} 35=${hex(s.g35)} ` +
    `5C=${hex(s.g5C)} 32=${s.g32} PORTA=${hex(s.porta)} testPad=${hex(s.testPad)} legReq=${s.legReq}`;

async function setPad(p) {
    await writeBytes(S('_rd_test_pad'), [p]);
}

async function main() {
    const log = [];
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);

        console.log('--- step 1: no input');
        for (let f = 0; f < 120; f++) {
            await frame();
            const s = await snap();
            log.push({ step: 1, f, ...s });
            if (f < 10 || f % 10 === 9) console.log(`s1 f${f} ${fmt(s)}`);
        }

        console.log('--- step 2: stick DOWN (pad B) for 40 frames');
        await setPad(PAD.B);
        for (let f = 0; f < 40; f++) {
            await frame();
            const s = await snap();
            log.push({ step: 2, f, ...s });
            console.log(`s2 f${f} ${fmt(s)}`);
        }

        console.log('--- step 3: release 5 frames, then SELECT+A (1 frame), then 60 frames');
        await setPad(0);
        for (let f = 0; f < 5; f++) { await frame(); }
        await setPad(PAD.SEL | PAD.A);
        await frame();
        await setPad(0);
        for (let f = 0; f < 60; f++) {
            await frame();
            const s = await snap();
            log.push({ step: 3, f, ...s });
            console.log(`s3 f${f} ${fmt(s)}`);
        }
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    return log;
}

main().then(log => {
    const pickedAt = log.find(e => e.step === 2 && e.pick === 1);
    console.log(`summary: first pick in step 2 at frame ${pickedAt ? pickedAt.f : 'never'}`);
}).catch(e => { console.error('FAILED', e); process.exitCode = 1; });
