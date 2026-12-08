You are the orchestrator for the Road Race NES port. Read HANDOFF.md first, then AGENTS.md, then BUGS&FEATS.md (top
entries), then docs/STAGE5_COLLISION_FORMAT.md (sec 3 and the consequences list) and docs/STAGE5_SPEED_RE.md (sec 6) as
needed. Grep docs/ATARI_RE_SPEC.md (5a fuel/pump, 5f police, 5g tour, 5i skid, 5j) and do not read it whole.

State (2026-12-08, session 8 end): `roms/road_race.nes` = collisions (D47), PLAYTEST PASSED by the user (no per-item
notes). Copy: `roms/road_race_coll_passed.nes/.noi/.map`. Do not overwrite it, nor `roms/road_race_m2b_passed.*`.
Session 8 work is uncommitted (the user commits). `roms/road_race_chrbank0.*` is stale (no collisions).

USER DECISIONS / PLAYTEST NOTES (user may add): <anything seen in the collision playtest>

Work for this session, in this order:

1. **Smoke back to 80/80.** `tests/nes_smoke.mjs` is 74/80: four scripted-drive expectations (speed cap, brake cap,
   off-road floor, rule coverage) fail because the drive now crashes into traffic; two speed-model frames (seg0 #557,
   seg3 #369) have a same-frame contact the model does not include; one palette-at-line-63 frame is undiagnosed.
   ASK THE USER FIRST: keep collisions in the smoke drive and update its expectations, or keep traffic off the road in
   that script? Then fix the suite on the user's answer. Do not weaken checks to pass.
2. **`pal_late_odd`.** Was 528 (counted palette writes, not frames); 1,217 of 5,669 odd frames since collisions. Find the
   frames and the writer (PC/address log in Mesen: `tests/nes_oam_measure.mjs` callback). Decide whether it is a colour
   lag the user would see on odd frames (ask them to look at the collision playtest notes). Fix only with numbers.
3. **Stage 5 step 5 rest, in RE order:** fuel / engine / pump / gas station (5a: `$23` fuel, `$1D`, `$20` station flags,
   `$2E`, the pump at `$20` bit6, SELECT+START pump is a placeholder); police rest timing (5f: `$16` countdown, release
   `$ACA1`, already ported; check the pull-over at 120-140 mph and fuel drain while stopped, both postponed in
   BUGS&FEATS.md); `hour_update`/`tod` (`$79` placeholder now); leg arrival (world stops at miles to go = 0). Use
   the existing pattern: RE doc, validated Python model on an Altirra trace (one trace at a time), port in asm where
   hot, host check, Mesen, then the user's playtest. Spec first, then one building agent.
4. **Test helper for rain / construction** (nothing sets `$32`, so hazard collisions cannot be played). Propose it to the
   user with the Atari address written to by the leg setup; do not change game logic to make the helper work.
5. Messages, siren, sound: Stage 7. Do not start them here.

Pre-existing numbers to respect: budgets after collisions: fixed bank 124 B, `_FIXHI` 178, bank 0 71, bank 4 1,289,
bank 5 8,444, bank 6 empty (16,384), RAM 383, ZP 17 real (script prints 19). Even-frame line-59 spare 1,330 cycles
measured (worst collision call 1,854 host): any new even-frame work must be measured against this.

Notes: `build.ps1 -ChrBank 0` overwrites roms/road_race.nes (copy to road_race_chrbank0.*, rebuild the default);
nes_oam_m1/m2 take an output dir, not a ROM; nes_oam_dash needs ABSOLUTE rom paths; nes_oam_m2 has a known FAIL at line
179 that sometimes does not appear; smoke takes > 10 min (background, last; it rewrites tests/data/nes_stage4_*.json);
probes read variables by `.noi` symbol (`g_2D`), not Atari address; the user keeps the game pad off while Mesen suites
run. Altirra: one trace at a time, stop only the PID you started.

Orchestration rules (worked in sessions 5-8):
- Disjoint file ownership per subagent. Python/spec agent first, then exactly ONE agent runs .\build.ps1 and uses Mesen
  (9100; 9101 spikes). Subagents never edit HANDOFF.md, PROGRESS.md, BUGS&FEATS.md, PORTING_PLAN.md, AGENTS.md,
  docs/ATARI_RE_SPEC.md, docs/atari_labels.json. No commits/add/push; work on main.
- Treat subagent reports as claims: re-run the key checks yourself (build.ps1, zp check, host differentials) before
  reporting. Report failures with output, skipped steps as skipped.
- Verify budget claims from `roms/road_race.map` before asking the user to choose.
- Pause only for the user's decisions or a ROM ready to play. At session end: rewrite HANDOFF.md (~100 lines), append
  one PROGRESS.md entry (Add-Content, do not read it), update BUGS&FEATS.md and PORTING_PLAN.md, say which ROMs were
  rebuilt.
