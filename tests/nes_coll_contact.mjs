/*
 * nes_coll_contact.mjs - Stage 5 step 4 (collisions) Mesen check on roms/road_race.nes: a real contact driven in the
 * emulator, every logic frame compared with the reference (tools/nes_coll_trace_check.py -> tools/nes_coll_ref.py).
 *
 *   node tests/nes_coll_contact.mjs [out.json]      # starts its own MesenCE-MCP on :9100 and stops it
 *   python -I tools/nes_coll_trace_check.py build/coll_contact.json
 *
 * Probe (persistent Lua, exec callbacks, fixed bank, always mapped): at _coll_call entry the 25 inputs of
 * src/nes/coll.s go to the mailbox $0700-$0718, at the return to the caller (_coll_call + 11) the 9 outputs go to
 * $0720-$0728, and the frame sequence number goes to $0730 (entry) / $0731 (exit).  After every frame the test reads
 * the mailbox (one record per frame, the logic of that frame) and keeps the records.
 * Drive: the test pad holds A (throttle, _rd_test_ctl bit 0) on a straight road with radar off.  Contact: on a frame
 * whose entry state has a traffic car of band 0 or 1 inside the band window, no skid and no input hold, $3F is poked
 * to the car's x - 2 (a 2-colour-clock overlap), so the next logic frame decides the contact.  The record then shows
 * the decision; the test runs 200 frames after the first contact (skid countdown, speed) and stops.
 * Output (default build/coll_contact.json): frames with entry / exit bytes and the poke frames.
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, NOI, startMesen, stopMesen, loadRom, exitAttract, startLeg } from './nes_probe.mjs';

const OUT = process.argv[2] || path.join(ROOT, 'build', 'coll_contact.json');
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const PAD_A = 0x80;
const ENTRY_NAMES = ['g_3F', 'g_43', 'g_44', 'g_4C', 'g_4D', 'g_53', 'g_54', 'g_00', 'g_32', 'g_21', 'g_2D', 'g_2E',
    '_rs_dst', 'g_9F58', '_pc_wy', '_pc_r172', 'g_69', 'g_5F', 'g_11', 'g_15', 'g_17', 'g_6D', 'ZP_7B', 'g_BDB6', 'g_1F'];
const EXIT_NAMES = ['_coll_0F', '_coll_10', 'g_5F', 'g_1F', 'g_69', 'g_15', 'g_11', 'g_BDB6', 'g_02'];
const MAIL_IN = 0x0700, MAIL_OUT = 0x0720, MAIL_SEQ = 0x0730, MAIL_CYC = 0x0744;
const MAX_FRAMES = 2400, AFTER = 200, MAX_POKES = 60;
const DX = [0, 1, -1, 2, -2, 3, -3, 4, -4, 6, -6];          // car x minus the band object x, cycled per poke

const addrOf = n => (n === 'ZP_7B' ? 0x7B : S(n));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const statusFrame = async () => { const m = /frame=(\d+)/.exec(await callTool('mesen_get_status')); return m ? +m[1] : -1; };
async function hardResetPaused() {
    const f0 = await statusFrame();
    await callTool('mesen_reset', { type: 'hard' });
    const t0 = Date.now();
    let f = await statusFrame();
    while (!(f >= 0 && f < f0) && Date.now() - t0 < 5000) { await sleep(50); f = await statusFrame(); }
    if (!(f >= 0 && f < f0)) throw new Error(`hard reset: frame counter did not restart (${f0} -> ${f})`);
    for (let k = 0; k < 20; k++) {
        await callTool('mesen_playback', { action: 'pause' });
        const a = await statusFrame(); await sleep(200); const b = await statusFrame();
        if (a === b) return;
    }
    throw new Error('hard reset: Mesen does not stay paused');
}
async function step(n) {
    while (n > 0) {
        const c = Math.min(n, 60);
        await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' });
        n -= c;
    }
}

function probeLua() {
    const e = ENTRY_NAMES.map(addrOf), x = EXIT_NAMES.map(addrOf);
    const entryAddr = S('_coll_call'), exitAddr = entryAddr + 11;
    return `
local function rd(a) return emu.read(a, emu.memType.nesMemory) end
local function wr(a, v) emu.write(a, v, emu.memType.nesMemory) end
local IN = {${e.join(',')}}
local OUT = {${x.join(',')}}
local seq = 0
local c0 = 0
emu.addMemoryCallback(function()
  seq = (seq + 1) & 0xFF
  c0 = emu.getState()["cpu.cycleCount"]
  for i = 1, ${e.length} do wr(${MAIL_IN} + i - 1, rd(IN[i])) end
  wr(${MAIL_SEQ}, seq)
end, emu.callbackType.exec, ${entryAddr})
emu.addMemoryCallback(function()
  local d = emu.getState()["cpu.cycleCount"] - c0           -- cycles of _coll_call up to its return site (trampoline incl.)
  wr(${MAIL_CYC}, d & 0xFF); wr(${MAIL_CYC} + 1, (d >> 8) & 0xFF)
  for i = 1, ${x.length} do wr(${MAIL_OUT} + i - 1, rd(OUT[i])) end
  wr(${MAIL_SEQ} + 1, seq)
end, emu.callbackType.exec, ${exitAddr})
emu.log("coll probe armed")
`;
}

async function readRecord() {
    const all = await readBytes(MAIL_IN, MAIL_CYC + 2 - MAIL_IN, 'NesMemory');   // $0700-$0745
    const ent = Array.from(all.slice(0, ENTRY_NAMES.length));
    const ext = Array.from(all.slice(MAIL_OUT - MAIL_IN, MAIL_OUT - MAIL_IN + EXIT_NAMES.length));
    const cyc = all[MAIL_CYC - MAIL_IN] | (all[MAIL_CYC - MAIL_IN + 1] << 8);
    return { ent, ext, cyc, seqIn: all[MAIL_SEQ - MAIL_IN], seqOut: all[MAIL_SEQ - MAIL_IN + 1] };
}

const BANDS = [{ base: 0x29, len: 21, k: 0 }, { base: 0x5B, len: 18, k: 1 }];
function bandWindow(e) {
    const idx = n => ENTRY_NAMES.indexOf(n);
    for (const b of BANDS) {
        const g53 = e[idx(b.k ? 'g_54' : 'g_53')], g43 = e[idx(b.k ? 'g_44' : 'g_43')];
        if (g43 === 0) continue;
        if (((g53 - b.base) & 0xFF) < b.len) return { k: b.k, x: g43 };
    }
    return null;
}

async function main() {
    const frames = [];
    const pokes = [];
    let contactAt = -1;
    let noContact = false;
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await step(90);                    // the ROM boots into the attract demo
        await exitAttract(S);              // -> map pending
        await startLeg(S);                 // -> driving: _coll_call runs on the logic frames (the demo never calls it)
        // arm the collision probe, then drive (A held = throttle) and look for a contact
        const log = await callTool('mesen_run_lua_script', { code: probeLua(), waitMs: 500, persistent: true });
        if (!/coll probe armed/.test(log)) throw new Error(`collision probe did not arm: ${String(log).slice(0, 300)}`);
        await writeBytes(S('_rd_test_pad'), [PAD_A]);
        await writeBytes(S('_rd_test_ctl'), [1]);
        await step(1);
        let last = -1;
        for (let n = 0; n < MAX_FRAMES; n++) {
            await step(1);
            const r = await readRecord();
            if (r.seqIn === last && n > 0) throw new Error(`frame ${n}: no new entry record`);
            last = r.seqIn;
            const e = Object.fromEntries(ENTRY_NAMES.map((k, i) => [k, r.ent[i]]));
            frames.push({ n, seq: r.seqIn, seqOut: r.seqOut, cyc: r.cyc, ent: r.ent, ext: r.ext });
            if (r.seqIn !== r.seqOut) throw new Error(`frame ${n}: entry seq ${r.seqIn} != exit seq ${r.seqOut}`);
            // a contact in the record of this frame = the frame after the last poke saw the overlap
            if (contactAt < 0 && r.ext[0] !== 0) contactAt = n;
            if (contactAt < 0 && pokes.length < MAX_POKES && e.g_69 === 0 && e.g_11 === 0 && !(e.g_17 & 0x80)) {
                const w = bandWindow(e);
                if (w) {
                    // poke the car x for the NEXT logic frame: car x = band object x + dx (dx cycles through small offsets)
                    const dx = DX[pokes.length % DX.length];
                    const x3f = (w.x - dx) & 0xFF;
                    await writeBytes(S('g_3F'), [x3f]);
                    pokes.push({ n, band: w.k, bandX: w.x, car: x3f, dx });
                }
            }
            if (contactAt >= 0 && n >= contactAt + AFTER) break;
        }
        if (contactAt < 0) noContact = true;
    } finally {
        await writeBytes(S('_rd_test_ctl'), [0]).catch(() => {});
        stopMesen();
    }
    fs.mkdirSync(path.dirname(OUT), { recursive: true });
    fs.writeFileSync(OUT, JSON.stringify({ names: { entry: ENTRY_NAMES, exit: EXIT_NAMES }, pokes, frames }, null, 1));
    const hits = frames.filter(f => f.ext[0] !== 0).length;
    const cyc = frames.map(f => f.cyc);
    const cycMax = Math.max(...cyc), cycHit = frames.filter(f => f.ext[0] !== 0).map(f => f.cyc);
    console.log(`coll cycles (Mesen, _coll_call entry -> return site): max ${cycMax}, on the contact frame(s) ${cycHit.join(',')}, ` +
        `min ${Math.min(...cyc)}`);
    console.log(`coll contact: ${frames.length} frames, contact pokes ${pokes.length} (first at frame ${contactAt}), ` +
        `frames with $0F != 0: ${hits}, output ${OUT}`);
    if (noContact) console.log(`no contact opportunity in ${frames.length} frames (see the output file)`);
}

main().catch(e => { console.error('FAIL', e.message); process.exitCode = 1; });
