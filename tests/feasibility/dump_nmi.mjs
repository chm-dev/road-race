/*
 * dump_nmi.mjs - disassemble GBDK's NMI handler and vsync() from the Stage 0 ROM
 * (the crt0 source is not shipped with this GBDK build; only crt0.o).
 * Start Mesen first; writes build/feasibility/nmi_disasm.txt.
 */
import path from 'node:path';
import fs from 'node:fs';
import { init, callTool, readBytes, sleep, symbolsFromNoi, requireSymbol } from '../mcp_client.mjs';

const ROM = path.resolve('build/feasibility/kernel_test.nes');
const SYM = symbolsFromNoi(path.resolve('build/feasibility/kernel_test.noi'));
await init();
await callTool('mesen_load_rom', { filepath: ROM });
await sleep(1500);
await callTool('mesen_playback', { action: 'pause' });
const v = await readBytes(0xFFFA, 6);
const nmi = v[0] | (v[1] << 8), irq = v[4] | (v[5] << 8);
let out = `NMI ${nmi.toString(16)}  RESET ${(v[2] | (v[3] << 8)).toString(16)}  IRQ ${irq.toString(16)}\n`;
const extra = process.argv.slice(2).map(a => [`sub ${a}`, parseInt(a, 16), 40]);
for (const [name, addr, n] of [['NMI', nmi, 160], ['vsync', requireSymbol(SYM, 'vsync'), 30], ['IRQ', irq, 10], ...extra]) {
    const r = await callTool('mesen_disassemble', { address: '0x' + addr.toString(16), lineCount: n, cpuType: 'Nes' });
    out += `\n==== ${name}\n` + (typeof r === 'string' ? r : JSON.stringify(r, null, 1)) + '\n';
}
const sy = Object.entries(SYM).filter(([k, a]) => a < 0x800).map(([k, a]) => `${a.toString(16).padStart(4, '0')} ${k}`).sort().join('\n');
out += '\n==== RAM symbols\n' + sy + '\n';
fs.writeFileSync(path.resolve('build/feasibility/nmi_disasm.txt'), out);
console.log('wrote build/feasibility/nmi_disasm.txt');
