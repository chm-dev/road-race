# Next-session prompt (paste into a fresh Claude Code session; replace the PLAYTEST RESULTS block first)

You are the orchestrator for the Road Race NES port. Read HANDOFF.md first, then AGENTS.md, then BUGS&FEATS.md (top
entries), then docs/STAGE5_OAM_DESIGN.md (sec 7), docs/STAGE5_M2_FORMAT.md and PORTING_PLAN.md (D35-D43) as needed.

State (2026-12-07): `roms/road_race.nes` = M2 sprites + new day colours (D42 grey road, darker cars; D43 white borders
and stripes), NOT play-tested. `roms/road_race_m2_unplayed.nes` = old colours. The M2b roadside Python reference is DONE
(docs/STAGE5_M2B_FORMAT.md, tools/nes_oam_ref.py, host_oam_build.py --rs); do not redo it.

PLAYTEST RESULTS (user fills in): <day road grey, white markings, car colours; snow day borders; fog; night and snow
night unchanged?; traffic, police, clouds; line 178 / 179 glitches; palette flicker; leg start; anything else>
M2b DECISIONS (user fills in): <recode cloud + roadside tiles to pixel value 3, yes/no (recommended yes: 32 % -> 2 %
fallback displays); table variant (only B without the parity bit fits bank 4)>

Work for this session:
1. Triage the playtest results: fix regressions first, add a guard test, mark BUGS&FEATS [~].
2. M2b roadside asm to docs/STAGE5_M2B_FORMAT.md (HANDOFF "Next steps" has the budgets and the cycle problem).
3. Open check: nes_oam_m2.mjs line-179 FAIL (12 px, cp01).
4. Then collisions, crash/skid, fuel/pump/police rest, hour_update/tod (docs/STAGE5_ORDER.md). Sound is Stage 7.
Notes: `nes_oam_ref.py check` needs `--tables src/nes/gen`; `build.ps1 -ChrBank 0` overwrites roms/road_race.nes (copy
it to road_race_chrbank0.*, then rebuild the default); smoke takes > 10 min (run in background).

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
