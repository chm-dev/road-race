# Next-session prompt (paste into a fresh Claude Code session; fill in the USER DECISIONS block first)

You are the orchestrator for the Road Race NES port. Read HANDOFF.md first, then AGENTS.md, then BUGS&FEATS.md (top
entries), then docs/STAGE5_OAM_DESIGN.md (sec 7), docs/STAGE5_M2_FORMAT.md and PORTING_PLAN.md (D35-D43) as needed.

State (2026-12-08): `roms/road_race.nes` = M2 sprites + D42/D43 colours, PLAYTEST PASSED by the user. Baseline copy with old
colours: `roms/road_race_m2_unplayed.nes`. The M2b roadside Python reference is DONE and verified (docs/STAGE5_M2B_FORMAT.md,
tools/nes_oam_ref.py, tools/host_oam_build.py --rs, tests/data/nes_roadside_tables*); do not redo it. The asm is not written.

USER DECISIONS (ask first if blank): <recode cloud + roadside tiles to pixel value 3: yes/no (recommended yes, fallback
displays 32 % -> 2 %)>  <roadside table variant: B without the parity bit is the only one that fits bank 4 (1,490 B free)>
PLAYTEST NOTES (user may add): <anything seen in play>

Work for this session:
1. Get the two decisions above (recommend, bring the numbers), then M2b roadside asm to docs/STAGE5_M2B_FORMAT.md:
   persistent `rs_dst`, tile sets regenerated with RS_APPS = 7, odd-pass palette patch of OAM 31-36, `_rs_dst`,
   `_spr_rs_pal`, `_oam_roadside_call`. Roadside LAST in OAM (D36), in front (D38); roadside colour is not darkened by D42
   (decide). Budgets: odd build 3,884 of 3,900 cycles (16 left; demand + patch ~100-170: move the patch out of window B
   or raise the bound with a Mesen pal_late / overrun measurement), even window A deadline (Mesen pal_late_even must stay 0),
   bank 4 1,490 B, fixed bank 135 B, ZP 19, RAM 420. ZP temps in .area _ZP and global (::); do not touch $A0:$A1, $7C,
   $7D-$E5. Extend the host differential to OAM 31-36 (host_oam_build.py --rs build) with 0 mismatches.
2. Open check: nes_oam_m2.mjs line-179 FAIL (12 px, cp01): compare state $43-$59 + OAM 15-30 across builds.
3. When M2b is built, produce a playtest ROM and an exact checklist; the user runs it. Then collisions (read $11),
   crash/skid, fuel/pump/police rest (postponed bugs: police pull-over at 120-140 mph, fuel drains while stopped),
   hour_update/tod (docs/STAGE5_ORDER.md). Sound is Stage 7 (optional: one Altirra agent captures POKEY in real play,
   Python/docs only).
Notes: `nes_oam_ref.py check` needs `--tables src/nes/gen`; `build.ps1 -ChrBank 0` overwrites roms/road_race.nes (copy it
to road_race_chrbank0.*, then rebuild the default); nes_oam_m1/m2 take an output dir, not a ROM; smoke takes > 10 min
(run it in the background, last); the user keeps the game pad off while Mesen suites run.

Orchestration rules (worked in sessions 5-6):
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
