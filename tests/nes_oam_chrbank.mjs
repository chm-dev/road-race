/*
 * nes_oam_chrbank.mjs - Stage 5 step 3 prep (docs/STAGE5_OAM_DESIGN.md section 6.2): does mapper 30 CHR-RAM banking
 * work on roms/road_race.nes in Mesen?  Reports Mesen's ROM header view and the CHR-RAM size, then runs three tiny
 * routines placed in RAM $0700 (test mailbox) from the end of the NMI (vblank, via a Lua exec callback + setState):
 *   1: select CHR bank 1 ($C020 <- $20, through the .identity table), write A5 5A C3 3C to PPU $0000, select bank 0;
 *      expect CHR-RAM $2000-$2003 = A5 5A C3 3C and $0000-$0003 unchanged;
 *   2: select CHR bank 1 and leave it (screenshot: the band / dashboard must change);  3: back to bank 0.
 * Flags at $07F0-$07F2 (the first version kept them at $0710-$0712, inside routine 1: the Lua flag writes patched its
 * code: sta $2007 -> sta $0007 and lda #$5A -> SED + NOP, which lost the 2nd byte; not a PPU effect).
 * Own Mesen on :9100 (stopped at the end).  Screenshots to the path given (default: the job temp dir).
 *
 *   node tests/nes_oam_chrbank.mjs [shotdir]
 */
import fs from 'node:fs';
import path from 'node:path';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { NOI, startMesen, stopMesen, loadRom } from './nes_probe.mjs';

const SHOTS = process.argv[2] || 'C:\\Users\\chm2\\.claude\\jobs\\2fc630bc\\tmp';
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const NX = S('nmi_exit');
const lo = NX & 0xFF, hi = NX >> 8;
const hex = a => Array.from(a, b => b.toString(16).padStart(2, '0')).join(' ');

const R1 = [0xA9, 0x20, 0x8D, 0x20, 0xC0,                 // lda #$20 / sta $C020 (identity[$20]): PRG 0, CHR 1
    0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20,       // PPU address $0000
    0xA9, 0xA5, 0x8D, 0x07, 0x20, 0xA9, 0x5A, 0x8D, 0x07, 0x20,
    0xA9, 0xC3, 0x8D, 0x07, 0x20, 0xA9, 0x3C, 0x8D, 0x07, 0x20,
    0xA9, 0x00, 0x8D, 0x00, 0xC0,                         // lda #0 / sta $C000: CHR 0
    0xA9, 0x01, 0x8D, 0xF0, 0x07, 0x4C, lo, hi];          // done flag, jmp _nmi_exit
const R2 = [0xA9, 0x20, 0x8D, 0x20, 0xC0, 0xA9, 0x02, 0x8D, 0xF0, 0x07, 0x4C, lo, hi];
const R3 = [0xA9, 0x00, 0x8D, 0x00, 0xC0, 0xA9, 0x03, 0x8D, 0xF0, 0x07, 0x4C, lo, hi];

const LUA = `
local NX = ${NX}
local M = emu.memType.nesMemory
emu.addMemoryCallback(function()
  local r = emu.read(0x07F1, M)
  if r == 0 then return end
  local s = emu.getState()
  if s["ppu.scanline"] < 241 or s["ppu.scanline"] > 254 then return end
  emu.write(0x07F1, 0, M)
  emu.write(0x07F2, s["ppu.scanline"], M)
  s["cpu.pc"] = ({0x0700, 0x0740, 0x0760})[r]
  emu.setState(s)
end, emu.callbackType.exec, NX)
emu.log("chrbank armed")
`;

async function step(n) { await callTool('mesen_step', { cpuType: 'Nes', count: n, stepType: 'PpuFrame' }); }
async function run(k) {
    await writeBytes(0x07F0, [0, k, 0]);
    for (let i = 0; i < 10; i++) { await step(1); if ((await readBytes(0x07F0, 1))[0] === k) break; }
    const [f, , sl] = await readBytes(0x07F0, 3);
    return { done: f === k, scanline: sl };
}

async function main() {
    await startMesen();
    const res = {};
    try {
        await loadRom();
        await callTool('mesen_reset', { type: 'hard' });
        await step(90);
        try { res.header = JSON.parse(await callTool('mesen_get_rom_header', {})); } catch (e) { res.header = String(e.message); }
        try { res.rom_info = await callTool('mesen_get_rom_info', {}); } catch (e) { res.rom_info = String(e.message); }
        const size = {};
        for (const a of [0x1FFC, 0x2000, 0x3FFC, 0x4000, 0x7FFC, 0x8000]) {
            try { size[a.toString(16)] = hex(await readBytes(a, 4, 'NesChrRam')); } catch (e) { size[a.toString(16)] = 'ERR ' + e.message.slice(0, 80); }
        }
        res.chr_ram_reads = size;
        await writeBytes(0x0700, R1); await writeBytes(0x0740, R2); await writeBytes(0x0760, R3);
        const log = await callTool('mesen_run_lua_script', { code: LUA, waitMs: 300, persistent: true });
        if (!/chrbank armed/.test(log)) throw new Error('Lua: ' + log.slice(0, 300));
        const b0 = await readBytes(0x0000, 4, 'NesChrRam');
        const b1before = await readBytes(0x2000, 4, 'NesChrRam');
        res.r1 = await run(1);
        res.bank0_0000 = { before: hex(b0), after: hex(await readBytes(0x0000, 4, 'NesChrRam')) };
        res.bank1_2000 = { before: hex(b1before), after: hex(await readBytes(0x2000, 4, 'NesChrRam')) };
        await step(2);
        await callTool('mesen_take_screenshot', { outputFile: path.join(SHOTS, 'chrbank_0.png') });
        res.r2 = await run(2);
        await step(1);
        await callTool('mesen_take_screenshot', { outputFile: path.join(SHOTS, 'chrbank_1.png') });
        res.r3 = await run(3);
        await step(2);
        await callTool('mesen_take_screenshot', { outputFile: path.join(SHOTS, 'chrbank_back.png') });
        console.log(JSON.stringify(res, null, 1));
    } finally {
        stopMesen();
    }
}
main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
