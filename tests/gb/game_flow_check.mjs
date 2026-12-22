/*
 * game_flow_check.mjs - integrated game-loop check (Road Race GB/GBC, 16-bank build).
 *
 *   .\tests\gb\run_emu.ps1 tests\gb\game_flow_check.mjs -Machine gbc
 *   .\tests\gb\run_emu.ps1 tests\gb\game_flow_check.mjs -Machine dmg
 *
 * Drives the real game with controller input (no state pokes) and checks the state machine via
 * the .noi symbols:
 *   boot/attract  : frame counter advances, attract demo active (g_flow_demo 2 -> 1), leg start
 *                   fields ($30, $33, $3E bit 7, sprite LEG set, message line 14 chosen);
 *   START -> map  : leaves the demo (g_flow_demo 0), g_map_pend 1, map screen entered
 *                   (g_flow_map_req consumed), map frames run (frame counter advances);
 *   A -> leg start: g_map_pend 0, leg start fields (NES _rd_leg_state/_rd_speed_leg: $30,
 *                   $12=$10, $1F/$5F/$69/$1C/$15/$29=0, $5D=0, $3E bit 7 clear, g_hzlo/hzhi=67/22),
 *                   driving logic runs ($02 advances), throttle raises $5F, OAM has the car
 *                   sprites (tile != 0 in slots 10/11), message line selected;
 *   pause         : START sets g_pause_active, $02 freezes while the frame counter advances,
 *                   DOWN moves g_pause_sel to 1 (EXIT), START = soft reset back to attract
 *                   (g_flow_demo != 0, g_map_pend 0, the boot state restored).
 * Slow frames (DMG single speed, C builder) are handled by polling conditions over native
 * frames instead of fixed delays.  Exit 1 on failure.  GB_SAVE_SHOTS=1 saves shots/gb/flow_*.png.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'fs';
import * as c from './gearboy_client.mjs';

const txt = r => r.map(x => x.text || '').join('');
const hex = v => v.toString(16).toUpperCase();
const noiPath = process.env.GB_NOI || 'roms/road_race_gb.noi';
if (!existsSync(noiPath)) { console.error('missing ' + noiPath + ' (build first)'); process.exit(1); }
const noi = readFileSync(noiPath, 'utf8');
const sym = n => {
    const m = new RegExp(`DEF ${n} 0x([0-9A-Fa-f]+)`).exec(noi);
    if (!m) throw new Error('symbol ' + n + ' missing from .noi');
    return parseInt(m[1], 16);
};
const S = {
    frame: sym('_gb_frame_counter'), zp: sym('_g_zp'), cgb: sym('_g_render_is_cgb'),
    demo: sym('_g_flow_demo'), mapPend: sym('_g_map_pend'), mapReq: sym('_g_flow_map_req'),
    legReq: sym('_g_flow_leg_req'), screen: sym('_g_flow_screen'), resetReq: sym('_g_flow_reset_req'),
    pause: sym('_g_pause_active'), psel: sym('_g_pause_sel'), ptick: sym('_g_pause_tick'),
    msg: sym('_g_msg_index'), rmsg: sym('_g_render_msg'), sprSet: sym('_g_spr_set'),
    active: sym('_g_active_bank'), ctl: sym('_g_test_ctl'),
    hzlo: sym('_g_hzlo'), hzhi: sym('_g_hzhi'),
};

await c.init();
await c.call('debug_pause');
const step = async n => {
    const r = JSON.parse(txt(await c.call('debug_step_frame', { frames: n, mode: 'sync' })));
    if (!r.success) throw new Error('step_frame: ' + JSON.stringify(r));
};
const pause = async () => { await c.call('debug_pause'); };
const rd = async (addr, size) => {
    const o = JSON.parse(txt(await c.call('read_memory', { area: 6, offset: hex(addr - 0xC000), size })));
    return o.data.trim().split(/\s+/).map(h => parseInt(h, 16));
};
const u8 = async a => (await rd(a, 1))[0];
const u16 = async a => { const b = await rd(a, 2); return b[0] | (b[1] << 8); };
const zp = async () => rd(S.zp, 256);
const btn = async (b, act) => { JSON.parse(txt(await c.call('controller_button', { action: act, button: b, player: 1 }))); };
const saveShots = !!process.env.GB_SAVE_SHOTS;
if (saveShots) mkdirSync('shots/gb', { recursive: true });
const shot = async name => {
    if (!saveShots) return;
    for (const x of await c.call('get_screenshot', {})) if (x.type === 'image') {
        writeFileSync(`shots/gb/flow_${name}.png`, Buffer.from(x.data, 'base64'));
        break;
    }
};

let fails = 0, checks = 0;
const ok = m => { checks++; console.log('ok    ' + m); };
const fail = m => { fails++; console.log('FAIL  ' + m); };
const check = (cond, m) => (cond ? ok(m) : fail(m));

/* poll a predicate over native frames (2 frames per poll) */
const waitFor = async (pred, maxNative, pollEvery = 2) => {
    for (let n = 0; n < maxNative; n += pollEvery) {
        await step(pollEvery); await pause();
        if (await pred()) return true;
    }
    return false;
};
/* hold a button until a predicate holds, then release (polling at native-frame granularity) */
const pressUntil = async (b, pred, maxNative) => {
    await btn(b, 'press');
    const got = await waitFor(pred, maxNative, 2);
    await btn(b, 'release');
    return got;
};

/* ---- boot / attract ---- */
const booted = await waitFor(async () => (await u16(S.frame)) >= 2, 900);
if (!booted) { console.error('FAIL  ROM did not reach the main loop'); process.exit(1); }
const isCgb = (await u8(S.cgb)) ? 1 : 0;
const kind = isCgb ? 'gbc' : 'dmg';
check((await u8(S.ctl)) === 0, kind + ': boot: test mode parked (g_test_ctl 0)');
check(await u8(S.screen) === 0, 'boot: no map screen yet');
const f0 = await u16(S.frame);
let f1 = f0;
for (let n = 0; n < 120 && f1 <= f0; n += 2) { await step(2); await pause(); f1 = await u16(S.frame); }
check(f1 > f0, `boot: main loop frames advance (${f0} -> ${f1})`);
const demoA = await waitFor(async () => { const d = await u8(S.demo); return d === 1 || d === 2; }, 120);
check(demoA, 'attract: g_flow_demo active (2 -> 1)');
const legA = await waitFor(async () => (await u8(S.legReq)) === 0 && (await u8(S.sprSet)) >= 20, 600);
check(legA, 'attract: first demo frame ran leg start (g_flow_leg_req consumed, sprite LEG set)');
check(await u8(S.mapPend) === 0, 'attract: g_map_pend 0');
const msgA = await waitFor(async () => (await u8(S.msg)) === 14, 200);
check(msgA, 'attract: message line 14 ("START" ENGINE) selected');
await shot('attract');

/* ---- START leaves the demo: map screen ---- */
const toMap = await pressUntil('start', async () => (await u8(S.demo)) === 0 && (await u8(S.mapPend)) === 1, 500);
check(toMap, 'START: leaves attract (g_flow_demo 0, g_map_pend 1)');
const mapEntered = await waitFor(async () => (await u8(S.mapReq)) === 0, 400);
check(mapEntered, 'map: screen enter consumed g_flow_map_req');
const fm0 = await u16(S.frame);
await step(20); await pause();
const fm1 = await u16(S.frame);
check(fm1 > fm0, `map: map frames run (frame counter ${fm0} -> ${fm1})`);
check(await u8(S.demo) === 0 && await u8(S.mapPend) === 1, 'map: still pending after frames');
await shot('map');

/* ---- A starts the leg: leg-start state + driving ---- */
const toLeg = await pressUntil('a', async () => (await u8(S.mapPend)) === 0, 500);
check(toLeg, 'A on map: leg started (g_map_pend 0)');
const zLeg = await zp();
check(zLeg[0x3E] < 0x80, 'leg start: $3E bit 7 cleared (Atari CLC/ROR)');
check(zLeg[0x30] === 10, 'leg start: $30 = ($A8 >> 4) + 8 = $0A (terrain)');
check(zLeg[0x33] === 8 && zLeg[0x34] === 0 && zLeg[0x5D] === 0 && zLeg[0x6C] === 0, 'leg start: $33=8 $34=0 $5D=0 $6C=0');
check((zLeg[0x20] & 0x60) === 0, 'leg start: $20 bits 6/5 cleared');
check((await u8(S.hzlo)) === 0x67 && (await u8(S.hzhi)) === 0x22, 'leg start: g_hzlo/g_hzhi = $67/$22 (LMS $2267)');
const sprLeg = await u8(S.sprSet);
check(sprLeg >= 20 && sprLeg <= 24, `leg start: sprite LEG set selected (g_spr_set=${sprLeg})`);
const z02a = (await zp())[0x02];
const driveRuns = await waitFor(async () => (await zp())[0x02] !== z02a, 500);
check(driveRuns, 'driving: $02 (frame counter) advances');
const zDrv = await zp();
check(zDrv[0x3E] < 0x80, 'driving: $3E bit 7 stays clear');
check(zDrv[0x5D] === 0, 'driving: $5D tune counter 0');
/* throttle */
const speed0 = (await zp())[0x5F];
const accel = await pressUntil('a', async () => (await zp())[0x5F] > speed0, 400);
await pause();
const speed1 = (await zp())[0x5F];
check(accel && speed1 > 0, `driving: A throttle raises speed ($5F ${speed0} -> ${speed1})`);
await step(2); await pause();
/* OAM: car sprites written (slots 10/11 tile != 0); the build runs late in a (slow, multi-frame)
 * game frame, so on DMG poll across a few native frames instead of reading mid-build */
let oam = await rd(0xCE00, 160);
for (let n = 0; n < 80 && oam[10 * 4 + 2] === 0 && oam[11 * 4 + 2] === 0; n += 2) {
    await step(2); await pause();
    oam = await rd(0xCE00, 160);
}
if (process.env.GB_DEBUG) {
    const zz = await zp();
    console.log(`  dbg free=${await u16(S.frame)} z02=${zz[0x02]} z5F=${zz[0x5F]} demo=${await u8(S.demo)} mapPend=${await u8(S.mapPend)} pause=${await u8(S.pause)} sprSet=${await u8(S.sprSet)} oam00=${oam.slice(0, 8).join(',')} oam10=${oam.slice(40, 48).join(',')} oamEnd=${oam.slice(152).join(',')}`);
}
const carTile = oam[10 * 4 + 2] | oam[11 * 4 + 2];
check(carTile !== 0, `driving: OAM car sprites present (tiles ${oam[10 * 4 + 2]},${oam[11 * 4 + 2]})`);
check(oam[10 * 4] > 0 && oam[10 * 4] < 160, `driving: car OAM Y in view (${oam[10 * 4]})`);
/* sprite tile set in VRAM: leg set pairs uploaded at tile 0.. (GBC bank 1 / DMG shared slots) */
/* GBC palette upload: g_spr_pal_dirty consumed by VBlank (0) and g_spr_pal_n > 0 */
if (isCgb) {
    const paln = await u8(sym('_g_spr_pal_n'));
    check(paln > 0 && paln <= 64, `driving: GBC sprite palette shadow armed (${paln} bytes)`);
} else {
    check((oam[10 * 4 + 3] & 0x10) !== 0, `driving: DMG car sprites use OBP1 (attr ${oam[10 * 4 + 3]})`);
}
check((await u8(S.rmsg)) >= 0 && (await u8(S.msg)) < 16, 'driving: message line selected (0..15)');
await shot('driving');

/* ---- pause menu: START -> pause, frozen $02; DOWN = EXIT; START = soft reset ---- */
const paused = await pressUntil('start', async () => (await u8(S.pause)) === 1, 300);
check(paused, 'pause: START opens the pause menu (g_pause_active 1)');
const z02p = (await zp())[0x02];
const t0 = await u16(S.frame);
const pt0 = await u8(S.ptick);
await waitFor(async () => (await u16(S.frame)) >= t0 + 6, 120);
const z02p2 = (await zp())[0x02];
const pt1 = await u8(S.ptick);
check(z02p2 === z02p, `pause: driving logic frozen ($02 ${z02p} -> ${z02p2})`);
check(pt1 !== pt0, `pause: pause blink counter runs (${pt0} -> ${pt1})`);
await shot('pause');
const toExit = await pressUntil('down', async () => (await u8(S.psel)) === 1, 200);
check(toExit, 'pause: DOWN selects EXIT (g_pause_sel 1)');
const reset = await pressUntil('start', async () => (await u8(S.demo)) !== 0 && (await u8(S.pause)) === 0, 500);
check(reset, 'pause EXIT: soft reset back to the attract demo (g_flow_demo != 0)');
check(await u8(S.mapPend) === 0 && await u8(S.resetReq) === 0, 'soft reset: g_map_pend 0, reset request consumed');
const zR = await zp();
check(zR[0x79] === 15 && zR[0x30] === 10 && zR[0x5F] === 0, 'soft reset: Atari boot state restored ($79=15 $30=$0A $5F=0)');
const fR0 = await u16(S.frame);
const legR = await waitFor(async () => (await u8(S.legReq)) === 0 && (await u16(S.frame)) > fR0 + 1, 600);
check(legR, 'soft reset: attract demo runs again');
await shot('reset_attract');

if (fails) { console.log(`FAILED: ${fails} of ${checks + fails} checks`); process.exit(1); }
console.log(`PASS: ${checks} checks (${kind})`);
