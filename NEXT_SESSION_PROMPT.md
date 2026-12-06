# Next-session prompt (paste into a fresh Claude Code session; replace the PLAYTEST RESULTS block first)

You are the orchestrator for the Road Race NES port. Read HANDOFF.md first, then AGENTS.md, then BUGS&FEATS.md (top
entries), then docs/STAGE5_OAM_DESIGN.md (sec 7), docs/STAGE5_M2_FORMAT.md and PORTING_PLAN.md (D35-D41) as needed.

State: Stage 5 step 3 milestone 2 is built and was verified on the host and in Mesen (traffic, police, clouds as
sprites; OAM map 4-6 car, 7-14 clip dummies, 15-30 traffic, 31-36 roadside RESERVED, 37-42 clouds). roms/road_race.nes
(-ChrBank 1) and roms/road_race_chrbank0.nes are current. NOT play-tested until the user reports.

PLAYTEST RESULTS (user fills in): <traffic look day/night/fog/hazard; palette fallback colour acceptable?; clouds
colour; line 178 / 179 glitches; even-frame palette flicker; leg start; car look; anything else>

Work for this session:
1. Triage the playtest results: fix regressions first (reproduce with a test, then fix; add a guard test; never
   "fix" by skipping code under NOCAR). Mark BUGS&FEATS entries [~] until the user confirms.
2. M2b roadside: port the Atari placement $B30F-$B3C8 (state $2D $2E $21 $22; tab_86F1/tab_87F8/tab_145C/tab_10AA;
   missile rows as one 8-wide object; fog and row >= $54 hidden; gas-station x formula) after _tr_roadside in
   src/nes/traffic.s (validated host model first: tools/atari_sprite_model.py has the hand model and the interpreter
   check; captures tests/data/re_sprites_*.json.gz), then build it into OAM 31-36 in window A after the even logic
   (after _oam_car), roadside LAST (D36 hardware drop on 9 sprites, front priority D38). Extend tools/nes_oam_ref.py
   (rs= palette demand, currently None) and the byte-exact differential (tests/host_oam_build.ps1); expect more palette
   fallbacks: report the rate. Rule D39: every ZP temp in .area _ZP, global (::) so the store-trap sees it; do not
   touch $A0:$A1, $7C, $7D-$E5. Budgets: window-A cost, even palette deadline (Mesen pal_late_even must stay 0), bank 4
   1,663 B free, ZP 19, RAM 421.
3. If the user bothers with palette pressure: recode cloud + roadside tiles to pixel value 3 (simulated: fallbacks
   31 % -> ~2 %) - ask first, bring the evidence.
4. Then (in order, own plan per step in docs/STAGE5_ORDER.md): collisions (read $11), crash/skid, fuel/pump/police rest,
   hour_update/tod; the postponed bugs (police pull-over at 120-140 mph, fuel drains while stopped) get fixed with
   those. Produce a playtest ROM and an exact checklist when a step is visible.
5. Sound is Stage 7. Optional while the ROM waits on the user: ONE Altirra agent captures POKEY in real play (not
   attract) for every effect and the engine, incl. distortion bits (info/LESSONS.md Reverse Engineering Tools +
   info/ALTIRRA_BRIDGE_NOTES.md first); writes only tests/data/atari_sound_*.json.gz, tools/atari_sound_*.py and a
   docs/STAGE7_SOUND_RE.md draft. No NES code.

Ask the user (recommend one, bring evidence) only for: palette pressure recode, roadside colour policy, anything
visual that the Atari does not decide.

Orchestration rules (worked in session 5):
- Disjoint file ownership per subagent. Python-only agents (models, tables, references, docs) run in parallel with the
  building agent; exactly ONE agent runs .\build.ps1 (-Gen rewrites src/nes/gen/*) and uses Mesen (9100; 9101 spikes);
  Altirra one agent at a time; stop only the emulator PID you started. Subagents never edit HANDOFF.md, PROGRESS.md,
  BUGS&FEATS.md, PORTING_PLAN.md, AGENTS.md, docs/ATARI_RE_SPEC.md, docs/atari_labels.json. No commits/add/push; work on main.
- Pattern that worked: spec + byte-exact Python reference first (validated against the Atari model/captures), then the
  asm written to it and checked by a differential run in the host 6502 harness (tools/host_oam_build.py: store trap,
  cycle bound, 11,300 displays), then Mesen checks (nes_oam_m2.mjs etc.), then timing (nes_oam_measure.mjs).
- Treat subagent reports as claims: re-run the key checks yourself (zp check, host differential, smoke 80/80,
  nes_oam_m1/m2/dash with ABSOLUTE rom paths) before reporting. Report failures with output, skipped steps as skipped.
- Tests: use hardResetPaused() (tests/nes_probe.mjs) for a deterministic start; RR_ROM=<rom> runs a suite on another
  build; ask the user to keep the game pad off while Mesen suites run; run the playtest-ROM smoke LAST (it rewrites
  tests/data/nes_stage4_*.json and nes_mesa_shots.json).
- Pause only for the user's decisions or a ROM ready to play. At session end: rewrite HANDOFF.md (~100 lines), append
  one PROGRESS.md entry (Add-Content, do not read it), update BUGS&FEATS.md and PORTING_PLAN.md, say which ROMs were rebuilt.
