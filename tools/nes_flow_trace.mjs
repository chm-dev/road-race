/*
 * nes_flow_trace.mjs - Stage 6 step 2a: per-frame Mesen state log of the flow port (leg timer, leg end, timer out,
 * pending freeze) on the BUILT ROM.  Check: python -I tools/nes_flow_trace_check.py build/flow_scratch/mesen_flow.json
 *
 *   node tools/nes_flow_trace.mjs            # starts its own MesenCE-MCP on :9100 and stops only that PID
 *
 * Sequence (pad OFF except for the events; the test hook _rd_test_ctl = 1 feeds _rd_test_pad).  The ROM boots into the
 * attract demo, so it is ended first (exitAttract: SELECT tap) and the map pending state is what gets logged.  A leg
 * starts on a plain A press after at least one released frame (map.s map_frame); SELECT+A while driving is the arrival
 * stand-in.
 *   1. boot (pending): 60 frames, no input (the freeze: nothing moves, the timer does not run)
 *   2. pick: stick down 40 frames (map picks every 8th pending frame), release, A starts the leg
 *   3. drive 300 frames (the leg timer counts down by whole minutes on frame & $1F == 0)
 *   4. leg end with the miles total poked to $6E-$70 = 00 99 95 (BCD carry chain); A is then HELD for 40 frames (the
 *      default pick must not start), released, pending 80 frames
 *   5. A press with no stick input: the default destination starts; drive 200 frames; second leg end; pending; A press
 *   6. drive 10 frames, timer out: poke $37 = $01, $38 = $00 (0:01 left), drive until timer_out; 60 frames
 *   7. leg end with $5C = 0 (no city copy, no default pick), then an A press that must not start anything
 * Every frame (one PpuFrame step) the logic state is logged; the poke frames and the events are tagged in "ev".
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol, stepFrames } from '../tests/mcp_client.mjs';
import { ROOT, ROM, NOI, startMesen, stopMesen, loadRom, hardResetPaused, exitAttract } from '../tests/nes_probe.mjs';

const PAD = { A: 0x80, B: 0x40, SEL: 0x20 };        // B = stick DOWN (as tools/nes_pump_trace.mjs)
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);

const FIELDS = {
    f02: 'g_02', pend: 'g_map_pend', pick: 'g_map_pick', c5C: 'g_5C', c5D: 'g_5D', t37: 'g_37', t38: 'g_38',
    m6E: 'g_6E', m6F: 'g_6F', m70: 'g_70', a2: 'g_A2', a3: 'g_A3', f3: 'g_F3', f4: 'g_F4', c3C: 'g_3C',
    c3D: 'g_3D', a8: 'g_A8', s3A: 'g_3A', stat: 'g_status', place: 'g_place', s5F: 'g_5F', s23: 'g_23', st: 'g_flow_status', nend: '_rd_nend',
};

// two read blocks: zero page + the low RAM the flow variables live in (the stack and the mirror are not read)
const BLOCKS = [[0x0000, 0x0100], [0x0200, 0x0800]];

async function sample(addr) {
    const blocks = [];
    for (const [lo, hi] of BLOCKS) blocks.push({ lo, bytes: await readBytes(lo, hi - lo) });
    const v = {};
    for (const [name, a] of Object.entries(addr)) {
        const blk = blocks.find(b => a >= b.lo && a < b.lo + b.bytes.length);
        if (!blk) throw new Error(`field ${name} at $${a.toString(16)} is outside the read blocks`);
        v[name] = blk.bytes[a - blk.lo];
    }
    return v;
}

const addrs = () => Object.fromEntries(Object.entries(FIELDS).map(([k, n]) => [k, typeof n === 'number' ? n : S(n)]));

async function setPad(p) { await writeBytes(S('_rd_test_pad'), [p]); }

async function shot(name) {
    const dir = path.join(ROOT, 'shots', 'map_text_centred');
    fs.mkdirSync(dir, { recursive: true });
    await callTool('mesen_take_screenshot', { outputFile: path.join(dir, name) });
}

async function logFrames(log, addr, n, ev = null) {
    for (let i = 0; i < n; i++) {
        await callTool('mesen_step', { cpuType: 'Nes', count: 1, stepType: 'PpuFrame' });
        const s = await sample(addr);
        log.push({ f: log.length, ev: i === 0 ? ev : null, ...s });
    }
}

async function main() {
    const addr = addrs();
    const log = [];
    const result = { rom: path.relative(ROOT, ROM), noi: path.relative(ROOT, NOI), fields: Object.keys(FIELDS), frames: log };
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        // boot first: rd_reset (road_state / _rd_reset) clears _rd_test_ctl, so the test hook is enabled after it
        await stepFrames(90);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await setPad(0);
        await exitAttract(S);                       // the ROM boots into the attract demo: end it -> map pending
        await logFrames(log, addr, 60, 'boot');

        const press = async (pad, ev, n) => {            // one frame with the buttons, then released
            await setPad(pad);
            await logFrames(log, addr, 1, ev);
            await setPad(0);
            await logFrames(log, addr, n, `${ev}_after`);
        };
        await setPad(PAD.B);
        await logFrames(log, addr, 40, 'pick1');
        await setPad(0);
        await logFrames(log, addr, 5, 'pick1_release');
        await press(PAD.A, 'start1', 300);

        await writeBytes(S('g_6E'), [0x00]);
        await writeBytes(S('g_6F'), [0x99]);
        await writeBytes(S('g_70'), [0x95]);
        await logFrames(log, addr, 1, 'poke_miles_00_99_95');
        await setPad(PAD.SEL | PAD.A);
        await logFrames(log, addr, 1, 'leg_end1');
        await setPad(PAD.A);                              // A stays down after the leg end
        await logFrames(log, addr, 40, 'a_held');
        await setPad(0);
        await logFrames(log, addr, 80, 'pending1');
        await shot('after_leg.png');

        await press(PAD.A, 'start2_default', 200);        // no stick input since the leg end

        await press(PAD.SEL | PAD.A, 'leg_end2', 120);
        await press(PAD.A, 'start3_default', 10);

        await writeBytes(S('g_37'), [0x01]);
        await writeBytes(S('g_38'), [0x00]);
        await logFrames(log, addr, 1, 'poke_timer_0001');
        await logFrames(log, addr, 60, 'timeout_wait');

        await press(PAD.SEL | PAD.A, 'leg_end3_after_timeout', 60);
        await press(PAD.A, 'a_after_timeout', 30);
        await shot('after_timeout.png');
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    const dir = path.join(ROOT, 'build', 'flow_scratch');
    fs.mkdirSync(dir, { recursive: true });
    const outFile = path.join(dir, 'mesen_flow.json');
    fs.writeFileSync(outFile, JSON.stringify(result));
    console.log(`wrote ${outFile}: ${log.length} frames`);
}

main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
