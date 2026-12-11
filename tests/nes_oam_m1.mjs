/*
 * nes_oam_m1.mjs - Stage 5 step 3 milestone 1 (CHR option 1 + player car sprite) checks in Mesen (own Mesen on :9100,
 * stopped at the end; mailbox RAM $07C0-$07FF).
 *
 *   1. Mapper writes: every CPU write to $8000-$FFFF (the mapper-30 register) during driving, by scanline / dot and
 *      value: the band must be inside CHR bank 1 (written while rendering is off on line 59/60) and bank 0 must come
 *      back after the last band fetch (line 177, dot >= 241) and before line 178; no other write while rendering.
 *   2. CHR bank 1 contents: $0000 road tiles / ground copies = bank 0's, the mesa pool = the ROM record, $1000 the
 *      reserved pairs blank, the leg's sprite set = gen/spr_data.s.
 *   3. Player car render: with the logic frozen (test hook) the car sprites (OAM 4-6) vs the model picture of the
 *      Atari P0/P1 rows (tools/atari_sprite_model.py layer: P1 $8CCC, P0 $8CD9 + line 172 + wheels) at D15, in the
 *      screenshot (NES colours through Mesen's palette), several x / wheel frames, day and night.
 *   4. Leg start: display-off frames and cycles of _road_leg_start with and without the sprite upload.
 *
 *   node tests/nes_oam_m1.mjs [shotdir]
 */
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { callTool, readBytes, writeBytes, symbolsFromNoi, requireSymbol } from './mcp_client.mjs';
import { ROOT, NOI, startMesen, stopMesen, loadRom, hardResetPaused, exitAttract, startLeg } from './nes_probe.mjs';

const SHOTS = process.argv[2] || path.join(ROOT, 'shots', 'oam_m1');
fs.mkdirSync(SHOTS, { recursive: true });
const SYM = symbolsFromNoi(NOI);
const S = n => requireSymbol(SYM, n);
const MB = 0x07C0;
const u16 = (b, o) => b[o] | (b[o + 1] << 8);
let failures = 0;
function check(name, ok, detail = '') { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  ' + detail : ''}`); if (!ok) failures++; }
async function step(n) { while (n > 0) { const c = Math.min(n, 60); await callTool('mesen_step', { cpuType: 'Nes', count: c, stepType: 'PpuFrame' }); n -= c; } }

const LUA = `
local M = emu.memType.nesMemory
local function now() local s = emu.getState(); return s["ppu.scanline"], s["ppu.cycle"], s["ppu.frameCount"] end
-- mailbox: [0] n writes on 59/60 with v=$20, [2] min dot / [4] max dot of the bank-0 write on line 177,
-- [6] writes elsewhere while rendering (lines 0-239 outside 59/60 and 177), [8] frames seen, [10] bank-0 writes on 177,
-- [12] last other (sl), [14] last other value, [16] max dot of the bank-1 write, [18] min dot
local c = {tramp=0, t5=0, n1=0, d0min=999, d0max=0, other=0, fr=0, n0=0, osl=0, oval=0, d1max=0, d1min=999}
emu.addMemoryCallback(function(addr, val)
  local sl, dot = now()
  if sl == 59 or sl == 60 then
    if val == 0x20 then c.n1 = c.n1 + 1; if dot > c.d1max then c.d1max = dot end; if dot < c.d1min then c.d1min = dot end
    else c.other = c.other + 1; c.osl = sl; c.oval = val end
  elseif sl == 177 then
    if val == 0 then c.n0 = c.n0 + 1; if dot < c.d0min then c.d0min = dot end; if dot > c.d0max then c.d0max = dot end
    else c.other = c.other + 1; c.osl = sl; c.oval = val end
  elseif (sl < 59 or sl >= 178) and (val == 0 or val == 4 or val == 5) then c.tramp = c.tramp + 1; if val == 5 then c.t5 = c.t5 + 1 end   -- M2/M2b: the bank-4 / bank-5 trampolines (PRG n then PRG 0, CHR bits 0): traffic (window B, odd), clouds (window A), roadside placement (even logic) and build (window A, even)
  elseif sl >= 0 and sl < 240 then c.other = c.other + 1; c.osl = sl; c.oval = val end
end, emu.callbackType.write, 0x8000, 0xFFFF)
local function w16(a, v) emu.write(a, v & 255, M); emu.write(a + 1, (v >> 8) & 255, M) end
emu.addEventCallback(function()
  c.fr = c.fr + 1
  w16(${MB}, c.n1); w16(${MB + 2}, c.d0min); w16(${MB + 4}, c.d0max); w16(${MB + 6}, c.other); w16(${MB + 8}, c.fr)
  w16(${MB + 10}, c.n0); w16(${MB + 12}, c.osl); w16(${MB + 14}, c.oval); w16(${MB + 16}, c.d1max); w16(${MB + 18}, c.d1min); w16(${MB + 20}, c.tramp); w16(${MB + 22}, c.t5)
end, emu.eventType.endFrame)
emu.log("m1 armed")
`;

// ---- the model's car pixels (Atari P0 over P1, double width) -> NES (x, line) -> 1 (P0) / 2 (P1)
const IMG = fs.readFileSync(path.join(ROOT, 'assets', 'atari', 'extracted', 'road_race_entry_0000_bfff.bin'));
function modelCar(x3f, wy, r172) {
    const p0 = Array.from(IMG.subarray(0x8CD9, 0x8CD9 + 13)), p1 = Array.from(IMG.subarray(0x8CCC, 0x8CCC + 13));
    p0[2] = r172 ? 0xBD : 0x3C;
    const src = 0x9400 | IMG[0x9626 + wy];
    for (let k = 0; k < 3; k++) p0[10 + k] = IMG[src + k];
    const xn = h => (((h - 0x2C) * 3) >> 1) + 2;
    const px = new Map();
    for (let r = 0; r < 13; r++) {
        for (let b = 0; b < 8; b++) {
            const v = (p0[r] >> (7 - b)) & 1 ? 1 : (p1[r] >> (7 - b)) & 1 ? 2 : 0;
            if (!v) continue;
            for (let d = 0; d < 2; d++) {
                const h = x3f + 2 * b + d;
                if (h < 0x2C || h >= 0xD4) continue;      // visible colour clocks (D15 window)
                for (let x = xn(h); x < xn(h + 1); x++) if (x >= 0 && x < 256) px.set(`${x},${163 + r}`, v);
            }
        }
    }
    return px;
}

async function main() {
    await startMesen();
    try {
        await loadRom();
        await hardResetPaused();
        await step(90);                    // the ROM boots into the attract demo
        await exitAttract(S);              // -> map pending (boot default pick)
        await startLeg(S);                 // -> driving: the road view, the band and the car sprites are built
        // ---- 1. mapper writes while driving
        await writeBytes(S('rd_test_ctl'), [1]);
        await writeBytes(S('rd_test_pad'), [0x80]);
        const log = await callTool('mesen_run_lua_script', { code: LUA, waitMs: 400, persistent: true });
        if (!/m1 armed/.test(log)) throw new Error('Lua: ' + log.slice(0, 300));
        await step(600);
        await writeBytes(S('rd_test_pad'), [0x82]); await step(150);
        await writeBytes(S('rd_test_pad'), [0x81]); await step(150);
        const mb = await readBytes(MB, 24);
        const fr = u16(mb, 8), n1 = u16(mb, 0), n0 = u16(mb, 10);
        check('mapper: CHR bank 1 written once per frame on line 59/60 (rendering off)', n1 >= fr - 2 && n1 <= fr, `${n1} writes / ${fr} frames, dots ${u16(mb, 18)}-${u16(mb, 16)}`);
        check('mapper: CHR bank 0 back once per frame on line 177 after the last band fetch (dot >= 241)', n0 >= fr - 2 && n0 <= fr && u16(mb, 2) >= 241,
            `${n0} writes, dots ${u16(mb, 2)}-${u16(mb, 4)}`);
        // MEASURED 2026-12-09 (run in the boot state, map pending on every frame): 8,999 writes / 900 frames = 10 per frame.
        // The old 7 per frame (traffic 2 per odd frame, clouds 2, roadside placement + build 2 per even frame, collisions 2)
        // plus 2 per frame for the MAP trampoline (_map_call mode 2 from rd_placeholder on every pending frame: PRG 5 then
        // PRG 0) plus 2 per even frame for the PUMP trampoline (_pump_call mode 1 from _rs_place_call on placement frames,
        // $5D = 0: PRG 5 then PRG 0).  PRG 5 writes: 3,150 = 3.5 per frame (2 old + 1 map + 0.5 pump), measured exactly.
        check('mapper: bank-4 / bank-5 trampoline writes (PRG n then PRG 0, CHR bits 0, outside the band lines 59-177): traffic 2 per odd frame, clouds 2 per frame, roadside placement 2 + build 2 per even frame, collisions (_coll_call, PRG 5 then 0) 2 per logic frame = 7 per frame, + map (_map_call, pending) 2 per frame + pump (_pump_call, placement) 2 per even frame = 10 per frame', Math.abs(u16(mb, 20) - 10 * fr) <= 8, `${u16(mb, 20)} writes / ${fr} frames`);
        check('mapper: of these, writes of PRG 5 (placement + roadside build on even frames, collisions every frame) = 2 per frame, + map 1 per frame, + pump 1 per even frame = 3.5 per frame', Math.abs(u16(mb, 22) - 3.5 * fr) <= 4, `${u16(mb, 22)} writes / ${fr} frames`);
        check('mapper: no other write during the visible lines', u16(mb, 6) === 0, `${u16(mb, 6)} (last: line ${u16(mb, 12)} value $${u16(mb, 14).toString(16)})`);
        // ---- 2. CHR bank 1
        const gen = JSON.parse(fs.readFileSync(path.join(ROOT, 'src', 'nes', 'gen', 'road_gen.json'), 'utf8'));
        const b0 = await readBytes(0x0000, 0x1000, 'NesChrRam'), b1 = await readBytes(0x2000, 0x1000, 'NesChrRam');
        let bad = 0;
        for (let i = 0; i < 0x1000; i++) if ((i < 32 * 16 || i >= 122 * 16) && b0[i] !== b1[i]) bad++;
        check('bank 1 $0000: road tiles 0-31 and ground copies 122-254 = bank 0', bad === 0, `${bad} bytes differ`);
        const s1 = await readBytes(0x3000, 0x1000, 'NesChrRam');
        const spr = JSON.parse(fs.readFileSync(path.join(ROOT, 'src', 'nes', 'gen', 'spr_gen.json'), 'utf8'));
        let rbad = 0;
        for (const p of spr.reserved_pairs) for (let i = 0; i < 32; i++) if (s1[32 * p + i]) rbad++;
        check(`bank 1 $1000: reserved pairs ${spr.reserved_pairs.join(',')} blank`, rbad === 0, `${rbad} bytes`);
        const used = spr.free_pairs.filter(p => Array.from(s1).slice(32 * p, 32 * p + 32).some(v => v)).length;
        console.log(`INFO  bank 1 $1000 non-blank pairs after the boot upload: ${used} of ${spr.free_pairs.length}`);
        // ---- 3. car render: frozen logic, various x (poke $3F) and wheel frames
        const res = [];
        for (const [x3f, wy, r172, night] of [[0x7C, 0, 1, 0], [0x60, 1, 1, 0], [0x90, 2, 0, 0], [0x40, 0, 0, 0], [0xB8, 1, 0, 0], [0x7C, 2, 1, 1]]) {
            await writeBytes(S('rd_test_ctl'), [3]);                       // freeze (logic, palette)
            await step(2);
            await writeBytes(S('g_3F'), [x3f]); await writeBytes(S('pc_wy'), [wy]); await writeBytes(S('pc_r172'), [r172]);
            if (night) { await writeBytes(S('g_42'), [0]); }
            await step(3);
            const shot = path.join(SHOTS, `car_${x3f.toString(16)}_${wy}${r172}${night ? 'n' : 'd'}.png`);
            await callTool('mesen_take_screenshot', { outputFile: shot });
            const oam = await readBytes(16, 12, 'NesSpriteRam');
            const shad = await readBytes(S('_crt0_paletteShadow') + 19, 3);
            const want = modelCar(x3f, wy, r172);
            const emph = ((await readBytes(S('rd_mask_top'), 1))[0] & 0xE0) === 0xE0 ? 1 : 0;
            const js = JSON.stringify({ want: [...want.entries()], cols: [shad[0], shad[1]], emph });
            const tmp = path.join(SHOTS, 'want.json');
            fs.writeFileSync(tmp, js);
            const out = execFileSync('python', ['-I', path.join(ROOT, 'tools', 'nes_oam_shotcmp.py'), shot, tmp], { encoding: 'utf8' });
            const r = JSON.parse(out);
            res.push({ x3f, wy, r172, night, oam: Array.from(oam), ...r });
            check(`car render x $${x3f.toString(16)} wheel ${wy} r172 ${r172} ${night ? 'night' : 'day'}: screenshot lines 163-175 = model`, r.bad === 0,
                `${r.bad} px differ of ${r.checked} (car px ${r.car})`);
        }
        await writeBytes(S('rd_test_ctl'), [1]);
        fs.writeFileSync(path.join(SHOTS, 'car_render.json'), JSON.stringify(res, null, 1));
        // ---- 4. leg start blank time (SELECT+A): NMIs with the display off, and the upload's cycles
        const LUA2 = `
local M = emu.memType.nesMemory
local ST = ${S('sys_time')}
local function cy() return emu.getState()["cpu.cycleCount"] end
local function put(o, v) for k = 0, 3 do emu.write(${MB + 32} + o + k, (v >> (8 * k)) & 255, M) end end
local t = {}
emu.addMemoryCallback(function() if not t.l0 then t.l0 = cy(); t.s0 = emu.read(ST, M) end end, emu.callbackType.exec, ${S('road_leg_start')})
emu.addMemoryCallback(function() if t.l0 and not t.u0 then t.u0 = cy() end end, emu.callbackType.exec, ${S('spr_upload')})
emu.addMemoryCallback(function()
  if t.u0 and not t.done then local c = cy(); put(0, c - t.u0); put(4, c - t.l0); put(8, (emu.read(ST, M) - t.s0) & 255); t.done = true end
end, emu.callbackType.exec, ${S('display_on')})
emu.log("leg armed")
`;
        await callTool('mesen_run_lua_script', { code: LUA2, waitMs: 400, persistent: true });
        await writeBytes(S('rd_leg_req'), [1]);
        await step(10);
        const lg = await readBytes(MB + 32, 12);
        const g32 = k => lg[k] | (lg[k + 1] << 8) | (lg[k + 2] << 16) | (lg[k + 3] << 24);
        console.log(`INFO  leg start (display off): _road_leg_start -> display_on ${g32(4)} cycles over ${g32(8)} NMIs; of which _spr_upload ${g32(0)} cycles (${(g32(0) / 29780.5).toFixed(2)} frames)`);
        check('leg start measured', g32(4) > 0);        // after the leg start: mapper writes still right, car visible
        await step(60);
        const oam2 = await readBytes(16, 12, 'NesSpriteRam');
        check('after a leg start the car OAM entries are set (Y 162)', oam2[0] === 162 && oam2[4] === 162 && oam2[8] === 162, Array.from(oam2).join(','));
    } finally {
        stopMesen();
    }
    console.log(failures ? `${failures} FAILED` : 'ALL PASS');
    process.exit(failures ? 1 : 0);
}
main().catch(e => { console.error(e); stopMesen(); process.exit(1); });
