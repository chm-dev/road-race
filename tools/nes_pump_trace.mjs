/*
 * nes_pump_trace.mjs - Stage 5 step 5 part 2: per-frame Mesen state log of the NES pump on the BUILT ROM.
 *
 *   node tools/nes_pump_trace.mjs            # starts its own MesenCE-MCP on :9100 and stops only that PID
 *
 * Sequence (as tests/nes_map_probe.mjs): hard reset, a few boot frames, attract demo ended (exitAttract: SELECT tap,
 * test hook _rd_test_ctl = 1), stick down picks a destination, a plain A edge starts the leg, the car settles.
 * Then two scenarios, poked at the pump (the entry itself is not poked: it
 * is evaluated by the code from the live $2E/$21/$25/$3F/$26/$7B/$69 values):
 *   A  fuel fill:   $20 = $41 (at the pump), $23 = 0, $19 = 0, beep 0, speed 0, 340 frames (41 steps x 8 = 328)
 *   B  engine fix:  $20 = $41, $23 = $26, $19 = $80 (blown), beep 0, speed 0, 160 frames
 * Every frame (one PpuFrame step) the logic state and the inputs of the model are read: $02 $2F $5C $5D $5F $69 $21 $2E
 * $25 $3F $26 $7B $20 $23 $1B $19 $1A $1F $17 and the beep $03 (_pump_beep). The log goes to build/pump_scratch/
 * (git-ignored). Check: python -I tools/nes_pump_trace_check.py build/pump_scratch/mesen_pump.json
 * Only stops the MesenCE-MCP it started. Pads: the test hook (_rd_test_ctl bit 0 = the pad reads _rd_test_pad).
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol, stepFrames } from '../tests/mcp_client.mjs';
import { ROOT, ROM, NOI, startMesen, stopMesen, loadRom, hardResetPaused, exitAttract } from '../tests/nes_probe.mjs';

const PAD = { A: 0x80, B: 0x40, SEL: 0x20 };        // B = the stick DOWN in the map probe's naming (tests/nes_map_probe.mjs)
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const ZP = [0x00, 0x80];                              // zero page block read per frame
const RAM = [0x0300, 0x0600];                         // RAM block read per frame (all the RAM variables below are inside)

const FIELDS = () => ({
    '02': S('g_02'), '2F': S('g_2F'), '5C': S('g_5C'), '5D': S('g_5D'), '5F': S('g_5F'), '69': S('g_69'),
    '21': S('g_21'), '2E': S('g_2E'), '25': S('g_25'), '3F': S('g_3F'), '26': S('g_26'), '7B': 0x7B,
    '20': S('g_20'), '23': S('g_23'), '1B': S('g_1B'), '19': S('g_19'), '1A': S('g_1A'), '1F': S('g_1F'),
    '17': S('g_17'), '03': S('_pump_beep'), 'pm': S('_pump_mode'), 'nb': S('_rd_nbegin'), 'ne': S('_rd_nend'),
});

async function sample(addr) {
    const zp = await readBytes(ZP[0], ZP[1] - ZP[0]);
    const ram = await readBytes(RAM[0], RAM[1] - RAM[0]);
    const v = {};
    for (const [name, a] of Object.entries(addr)) {
        if (a < ZP[1]) v[name] = zp[a - ZP[0]];
        else if (a >= RAM[0] && a < RAM[1]) v[name] = ram[a - RAM[0]];
        else throw new Error(`field ${name} at $${a.toString(16)} is outside the read blocks`);
    }
    return v;
}

async function setPad(p) { await writeBytes(S('_rd_test_pad'), [p]); }

async function logFrames(addr, n) {
    const out = [];
    for (let f = 0; f < n; f++) {
        await callTool('mesen_step', { cpuType: 'Nes', count: 1, stepType: 'PpuFrame' });
        out.push({ f, ...(await sample(addr)) });
    }
    return out;
}

async function main() {
    const addr = FIELDS();
    const result = { rom: path.relative(ROOT, ROM), noi: path.relative(ROOT, NOI), fields: Object.keys(addr), scenarios: {} };
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await stepFrames(90);                         // the ROM boots into the attract demo; rd_reset runs first
        await exitAttract(S);                         // -> map pending with the boot default pick (test hook on)
        await setPad(PAD.B);                          // stick down: pick a destination (map.s)
        await stepFrames(40);
        await setPad(0);
        await stepFrames(5);
        await setPad(PAD.A);                          // plain A edge: start the leg (map.s map_frame mf_in)
        await stepFrames(2);
        await setPad(0);
        await stepFrames(120);                        // the leg settles (sets the state the pump reads)
        // persistent exec hook on the trampoline entry: counts the calls by mode (A) into $07E0-$07E3 (no ROM symbol there)
        const lua = `
local n0, n1 = 0, 0
emu.addMemoryCallback(function()
  local st = emu.getState()
  if st["cpu.a"] == 1 then n1 = n1 + 1 else n0 = n0 + 1 end
  emu.write(0x07E0, n0 & 0xFF, emu.memType.nesMemory)
  emu.write(0x07E1, (n0 >> 8) & 0xFF, emu.memType.nesMemory)
  emu.write(0x07E2, n1 & 0xFF, emu.memType.nesMemory)
  emu.write(0x07E3, (n1 >> 8) & 0xFF, emu.memType.nesMemory)
end, emu.callbackType.exec, ${S('_pump_call')})
`;
        await callTool('mesen_run_lua_script', { code: lua, persistent: true });
        const pre = await sample(addr);
        result.start = pre;

        // A: fuel fill at the pump
        await writeBytes(S('g_20'), [0x41]);
        await writeBytes(S('g_23'), [0x00]);
        await writeBytes(S('g_19'), [0x00]);
        await writeBytes(S('_pump_beep'), [0x00]);
        await writeBytes(S('g_5F'), [0x00]);
        const c0 = await readBytes(0x07E0, 4);
        result.scenarios.A = await logFrames(addr, 340);
        result.callsAfterA = await readBytes(0x07E0, 4);
        result.callsBeforeA = c0;

        // B: blown engine repaired at the pump (fuel 26 as the Atari trace)
        await writeBytes(S('g_20'), [0x41]);
        await writeBytes(S('g_23'), [0x26]);
        await writeBytes(S('g_19'), [0x80]);
        await writeBytes(S('_pump_beep'), [0x00]);
        await writeBytes(S('g_5F'), [0x00]);
        result.scenarios.B = await logFrames(addr, 160);
        result.calls = await readBytes(0x07E0, 4);
    } finally {
        try { await setPad(0); await writeBytes(S('_rd_test_ctl'), [0]); } catch { /* Mesen may be gone */ }
        stopMesen();
    }
    const dir = path.join(ROOT, 'build', 'pump_scratch');
    fs.mkdirSync(dir, { recursive: true });
    const outFile = path.join(dir, 'mesen_pump.json');
    fs.writeFileSync(outFile, JSON.stringify(result, null, 1));
    console.log(`wrote ${outFile}: A ${result.scenarios.A.length} frames, B ${result.scenarios.B.length} frames`);
}

main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
