/*
 * gbc_timing_check.mjs - GBC STAT raster schedule deadline validation (Gearboy, headless).
 *
 * Reads the OAM shadow (g_spr_oam) and the active render bank's EV page / event records
 * (g_tab_base<<8: EV at +$200, records at +$300) each sampled frame and checks every scheduled
 * STAT event against a CONSERVATIVE mode-3 model (real hardware mode 3 can reach ~289 dots; the
 * 6 dots/sprite approximation is not used):
 *
 *   M3max(L) = 173 + 6*window(L) + 11*min(S(L),10)   (window = L < 8: message window rows 0..7)
 *   budget   = 456 - M3max(L)      (ISR runs in HBlank of line L = e-1; deadline = line L+1 mode 3)
 *   need     = handler cost + 22u  (22u > worst pre-emption 12u at double speed)
 *
 * Frame alignment (verified with g_bank_ready=1 at every pause): at the post-step boundary the
 * active render bank was built with the OAM sampled one step EARLIER (g_spr_oam already holds the
 * next frame's OAM, built together with g_bank_ready).  Each frame's events are therefore
 * evaluated against the previous sampled OAM (exact: that is also the OAM displayed with that
 * bank).  Set GBC_TIMING_ALIGN=max to evaluate with the max of previous/current/next frames
 * instead (over-conservative; can flag clean-at-build lines).
 *
 * Handler costs (profiler units = 4.194MHz T-cycles; measured via tests/gb build/gb_render/isr_bench.mjs
 * against the new ISR, handler entry..reti): base scroll path 98 (SCX/SCY written by ~62u -> always
 * safe), single-colour palette 0x00 = 142, window-off 0x83 = 142, full palette 0x04 = 234, band
 * colours 1&2 0x01 = 202, 0x82 = 176, DMG 0x02 = 168.  Worst-case budget 167u: 0x00/0x83 =
 * 142+22=164 fit ANY line; 0x04/0x01 need S=0 (budget >=277 with window on: 256/224 fit).
 * Legacy scheme (before the 2026-12-22 flicker fix): EV = record index, old opcodes 0x00 full
 *   palette (234), 0x01 band (186), 0x02 BGP (168), 0x82 (176), 0x83 (166).
 * Env: GBC_TIMING_SCHEME=legacy|new (default new), GBC_TIMING_N (frames, default 300),
 *      GBC_TIMING_MODE=attract|drive|stress (default attract).
 *      stress: holds driving logic (g_test_ctl=1), pokes the recorded gbc_day reference state and a
 *      synthetic worst-case OAM (10 visible 8x16 sprites covering display rows 96..111 only), then
 *      checks the schedule rebuilt for that OAM: every band/road event on rows 96..111 has a
 *      deadline line with S=10 -> only 0x00/0x83 events may appear there (0x01/0x04 must not).
 * PASS: no budget failures; in the new scheme type-1/type-4 events (0x01 band, 0x04 full palette)
 * must be on a fully sprite-free deadline line (strict policy: never on a line with ANY sprite,
 * regardless of the budget); they may only run on thin clean lines (budget >= 277 with window on
 * >= need 256/224).  All palette/band changes on traffic-bearing lines use 0x00 single-colour
 * split events (need 164) which fit ANY line (worst budget 167).  0x83 window-off (need 164)
 * fits any line as well.
 * Exit 1 on any violation.
 */
import { readFileSync } from 'fs';
import * as c from './gearboy_client.mjs';
const txt = r => r.map(x => x.text || '').join('');
const hex = v => v.toString(16).toUpperCase();
const noi = readFileSync(process.env.GB_NOI, 'utf8');
const sym = n => { const m = new RegExp(`DEF ${n} 0x([0-9A-Fa-f]+)`).exec(noi); return m ? parseInt(m[1], 16) : null; };
const scheme = process.env.GBC_TIMING_SCHEME || 'new';
const N = Number(process.env.GBC_TIMING_N || 300);
const mode = process.env.GBC_TIMING_MODE || 'attract';
const align = process.env.GBC_TIMING_ALIGN || 'prev';
const mapTaps = Number(process.env.GBC_TIMING_MAP || 0);
const LAT = 22;
await c.init();
await c.call('debug_pause');
const step = async n => { while (n > 0) { const k = Math.min(n, 100); await c.call('debug_step_frame', { frames: k, mode: 'sync' }); n -= k; } };
const readW = async (addr, size) => { const o = JSON.parse(txt(await c.call('read_memory', { area: 6, offset: hex(addr - 0xC000), size }))); return o.data.trim().split(/\s+/).map(h => parseInt(h, 16)); };
const u8 = async a => (await readW(a, 1))[0];
const btn = async (b, act) => { await c.call('controller_button', { action: act, button: b, player: 1 }); };
const S = { oam: sym('_g_spr_oam'), tab: sym('_g_tab_base'), frame: sym('_gb_frame_counter'),
            demo: sym('_g_flow_demo'), mapPend: sym('_g_map_pend'), zp: sym('_g_zp'),
            testCtl: sym('_g_test_ctl'), testFrames: sym('_g_test_frames'), hzlo: sym('_g_hzlo'), hzhi: sym('_g_hzhi'),
            theme: sym('_g_render_theme'), msgIdx: sym('_g_msg_index') };
if (!S.oam || !S.tab || !S.frame) { console.log('FAIL: missing symbols in .noi'); process.exit(1); }
for (let i = 0; i < 300; i++) { await step(4); await c.call('debug_pause'); if ((await u8(S.frame)) >= 5) break; }
if (mode === 'drive') {
    for (let i = 0; i < 200; i++) { await btn('start', 'press'); await step(2); await btn('start', 'release'); await step(2); await c.call('debug_pause'); if ((await u8(S.demo)) === 0) break; }
    await step(8);
    for (let m = 0; m < mapTaps; m++) { await btn('down', 'press'); await step(2); await btn('down', 'release'); await step(2); }
    for (let i = 0; i < 400; i++) { await btn('a', 'press'); await step(2); await btn('a', 'release'); await step(2); await c.call('debug_pause'); if ((await u8(S.mapPend)) === 0) break; }
    await btn('a', 'press');
}
let stressPerLine = null;
if (mode === 'stress') {
    const refs = JSON.parse(readFileSync('build/gb_render/refs/frames.json', 'utf8'));
    const cs = refs.cases.find(x => x.name === 'gbc_day');
    const wr = async (addr, arr) => { await c.call('write_memory', { area: 6, offset: hex(addr - 0xC000), bytes: [...arr].map(b => (b & 255).toString(16).padStart(2, '0')).join(' ') }); };
    for (let i = 0; i < 100; i++) { await step(2); await c.call('debug_pause'); const fb = await readW(S.frame, 2); if ((fb[0] | (fb[1] << 8)) >= 3) break; }
    await wr(S.testCtl, [1]);
    const tf0 = (await readW(S.testFrames, 1))[0];
    for (let i = 0; i < 300; i++) { await step(2); await c.call('debug_pause'); const tf = (await readW(S.testFrames, 1))[0]; if (((tf - tf0) & 0xFF) >= 2) break; }
    await wr(S.zp, Buffer.from(cs.state.zp, 'hex'));
    await wr(S.hzlo, [cs.state.lms & 0xFF, (cs.state.lms >> 8) & 0xFF]);
    await wr(S.theme, [cs.theme]);
    await wr(S.msgIdx, [255]);
    for (let attempt = 0; attempt < 40; attempt++) {
      await step(3); await c.call('debug_pause');
      const b = (await u8(S.tab)); if (b !== 0xD0 && b !== 0xD4) continue;
      const sx = await readW((b << 8), 144), sy = await readW((b << 8) + 0x100, 144);
      let bad = 0; for (let i = 0; i < 144; i++) if (sx[i] !== cs.table[i][1] || sy[i] !== cs.table[i][0]) bad++;
      if (bad === 0) break;
    }
    /* synthetic worst-case OAM: slots 10..19 all cover display rows 96..111 (Y=112), X!=0; others hidden */
    const syn = new Array(160).fill(0);
    for (let i = 0; i < 10; i++) { syn[(10 + i) * 4] = 112; syn[(10 + i) * 4 + 1] = 16 + 8 * i; }
    await wr(S.oam, syn);
    stressPerLine = new Array(144).fill(0);
    for (let l = 96; l <= 111; l++) stressPerLine[l] = 10;
    for (let i = 0; i < 8; i++) { await step(1); await c.call('debug_pause'); }
}
const HC = scheme === 'legacy'
    ? { 0x00: 234, 0x01: 186, 0x02: 150, 0x82: 178, 0x83: 166 }
    : { 0x00: 142, 0x01: 202, 0x02: 168, 0x04: 234, 0x82: 176, 0x83: 142 };
const samples = [];
let lastFrame = await u8(S.frame);
for (let f = 0; f < N; f++) {
  await step(1); await c.call('debug_pause');
  const fr = await u8(S.frame);
  if (fr === lastFrame) continue;
  lastFrame = fr;
  if (mode === 'drive') {
    if ((f & 15) === 0) { await btn('left', 'press'); await btn('right', 'release'); }
    if ((f & 15) === 8) { await btn('right', 'press'); await btn('left', 'release'); }
  }
  const oam = await readW(S.oam, 160);
  const perLine = new Array(144).fill(0);
  if (stressPerLine) for (let l = 0; l < 144; l++) perLine[l] = stressPerLine[l];
  let traffic = 0;
  if (!stressPerLine) for (let i = 10; i < 40; i++) {
    const y = oam[i * 4], x = oam[i * 4 + 1];
    if (y === 0 || x === 0) continue;
    if (!stressPerLine && i >= 12 && i <= 20) traffic++;
    const top = y - 16, bot = top + 15;
    for (let l = Math.max(0, top); l <= Math.min(143, bot); l++) perLine[l]++;
  }
  const base = (await u8(S.tab)) << 8;
  const evp = await readW(base + 0x200, 144);
  const evrec = await readW(base + 0x300, 256);
  samples.push({ fr, perLine, traffic, evp, evrec, oam });
}
const maxPer = (k, l) => {
  const prev = k > 0 ? samples[k - 1].perLine[l] : samples[k].perLine[l];
  if (align !== 'max') return prev;
  const b = samples[k].perLine[l], c2 = k + 1 < samples.length ? samples[k + 1].perLine[l] : 0;
  return Math.max(prev, b, c2);
};
let evCount = 0, badBudget = 0, badPolicy = 0, maxReal = 0, maxLine = 0, maxTraffic = 0;
const WORST_LINE_BUDGET = 456 - (173 + 6 + 11 * 10);      /* 167u: 10 sprites + window */
const CLEAN_LINE_BUDGET = 456 - (173 + 6);               /* 277u: 0 sprites + window */
if (scheme === 'new') {
  const anyLineOk = HC[0x00] + LAT <= WORST_LINE_BUDGET && HC[0x83] + LAT <= WORST_LINE_BUDGET;
  const cleanLineOk = HC[0x04] + LAT <= CLEAN_LINE_BUDGET && HC[0x01] + LAT <= CLEAN_LINE_BUDGET;
  console.log(`static: worst-line budget ${WORST_LINE_BUDGET}u (0x00/0x83 need ${HC[0x00] + LAT}/${HC[0x83] + LAT} -> ${anyLineOk ? 'safe on any line' : 'UNSAFE'}); clean-line budget ${CLEAN_LINE_BUDGET}u (0x04/0x01 need ${HC[0x04] + LAT}/${HC[0x01] + LAT}, S=0 only -> ${cleanLineOk ? 'safe' : 'UNSAFE'})`);
  if (!anyLineOk || !cleanLineOk) { console.log('FAIL: static schedule invariant violated'); process.exit(1); }
}
const fails = {}, types = {}, sHist = {};
for (let k = 0; k < samples.length; k++) {
  const { fr, evp, evrec, traffic } = samples[k];
  if (traffic > maxTraffic) maxTraffic = traffic;
  for (let l = 0; l < 112; l++) if (samples[k].perLine[l] > maxReal) { maxReal = samples[k].perLine[l]; maxLine = l; }
  for (let e = 0; e < 144; e++) {
    const v = evp[e];
    if (!v) continue;
    evCount++;
    const off = scheme === 'legacy' ? v * 16 : v;
    const type = evrec[off];
    types[type] = (types[type] || 0) + 1;
    const dl = (e + 143) % 144;
    const S_ = maxPer(k, dl);
    sHist[S_] = (sHist[S_] || 0) + 1;
    const win = dl < 8 ? 1 : 0;
    const m3 = 173 + 6 * win + 11 * Math.min(S_, 10);
    const budget = 456 - m3;
    const need = (HC[type] !== undefined ? HC[type] : 999) + LAT;
    if (need > budget) {
      badBudget++;
      const key = `type=0x${type.toString(16)}`;
      const rec = fails[key] || (fails[key] = { count: 0, worst: null });
      rec.count++;
      if (!rec.worst || budget < rec.worst.budget) rec.worst = { frame: fr, entry: e, dl, S: S_, win, budget, need };
      if (badBudget <= 6) console.log(`FAIL budget: frame=${fr} entry=${e} type=0x${type.toString(16)} deadlineLine=${dl} S=${S_} win=${win} M3max=${m3} budget=${budget}u need=${need}u`);
    }
    if (scheme === 'new' && (type === 0x04 || type === 0x01) && S_ > 0) {
      badPolicy++;
      if (badPolicy <= 4) {
        console.log(`FAIL policy: frame=${fr} entry=${e} type=0x${type.toString(16)} deadlineLine=${dl} S=${S_} (must be sprite-free)`);
        if (process.env.GBC_TIMING_DEBUG) {
          for (const [tag, smp] of [['prev', k > 0 ? samples[k - 1] : samples[k]], ['cur', samples[k]]]) {
            for (let i = 0; i < 40; i++) {
              const y = smp.oam[i * 4], x = smp.oam[i * 4 + 1];
              if (x !== 0 && y !== 0 && y < 128 && y - 16 <= dl && y - 1 >= dl) console.log(`  ${tag} oam slot ${i}: y=${y} x=${x} tile=${smp.oam[i * 4 + 2]} attr=0x${smp.oam[i * 4 + 3].toString(16)} rows ${y - 16}..${y - 1}`);
            }
          }
        }
      }
    }
  }
}
const ng = (samples.length ? (N / samples.length) : 0).toFixed(2);
if (samples.length && N / samples.length > 1.05) console.log(`WARN: ${N} native / ${samples.length} game frames = ${ng} native/game: game_frame spans native frames, pause snapshots can be mid-game-frame (OAM/bank alignment unreliable; policy/budget results advisory until 60 fps is restored)`);
console.log(`native=${N} scheme=${scheme} mode=${mode} align=${align} frames=${samples.length} events=${evCount} types=${JSON.stringify(types)} S_on_event_lines=${JSON.stringify(sHist)} maxTrafficSprites=${maxTraffic} maxSpritesOnLine(0..111)=${maxReal}@${maxLine} budgetFailures=${badBudget} policyFailures=${badPolicy}`);
if (Object.keys(fails).length) console.log('worst failures:', JSON.stringify(fails));
if (badBudget || badPolicy) { console.log('FAIL: scheduled events can overrun the worst-case deadline'); process.exit(1); }
console.log('PASS: all scheduled STAT events fit the conservative worst-case deadlines');
