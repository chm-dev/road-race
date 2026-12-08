You are the orchestrator for the Road Race NES port. Read HANDOFF.md first, then AGENTS.md, then BUGS&FEATS.md (top
entries), then docs/STAGE5_ORDER.md (sec 3), docs/STAGE5_SPEED_RE.md (sec 6) and docs/ATARI_RE_SPEC.md (collision, skid
5i, hazard sections: grep, do not read whole) as needed.

State (2026-12-08): `roms/road_race.nes` = M2b (sprites incl. roadside, D44-D46), PLAYTEST PASSED by the user (no
per-item notes). Copy: `roms/road_race_m2b_passed.nes/.noi/.map`. Do not overwrite it. Check `git status`: session 7 work
may still be uncommitted (the user commits).

USER DECISIONS / PLAYTEST NOTES (user may add): <stray pixels below the road band: fix or accept? anything else seen>

Work for this session: Stage 5 step 4, COLLISIONS (then step 5, crash / skid).
1. RE + Python model first: `$A319-$A39C` and the DLI latches `$0F` (P1PL) / `$10` (M0PL|M3PL), what reads `$11`, hazard
   contact `$A344-$A392`, skid `$69`. The latches come from GTIA pixel overlap on the Atari, so the NES needs a software
   test: P1 outline vs P2/P3, M0/M3 (roadside) vs P0, 13 rows. This was read from the listing only: validate it against
   Altirra traces in real play (contact with traffic, roadside, rain hazard; `re_rain_drive` setup). One trace at a time.
2. Spec + byte-exact Python reference, then asm, then host differential, then Mesen, then timing.
   PLACEMENT: the design put collisions (~0.4 KB code + ~1 KB table) in bank 4, which now has only 1,289 B free. Bank 5
   has 13,829 B, bank 6 is empty. Decide this in the spec. Cycles: ~0.15k typical, ~1-2k on a contact frame
   (estimates from FEASIBILITY); odd build is at 3,827 of 3,900, so collisions must not go into window B.
   Budgets: fixed bank 132 B, _FIXHI 197, ZP 19, RAM 408.
3. Contact has consequences already ported partly (speed rules): list what turns on when collisions go live, including
   the police pull-over at 120-140 mph and fuel drain while stopped (BUGS&FEATS, postponed).
4. BEFORE crash / skid art: normal tile sets are 118 / 117 of 118 pairs. Bring the user options with numbers.
5. Open, take when cheap: explain `pal_late_odd` 528 (530 before M2b); rain / construction legs cannot be reached in
   play (nothing sets `$32`): consider a test helper so they can be play-tested.
6. When built: playtest ROM + exact checklist (take the key presses from the source, only steps that can be done); the
   user runs it. Later: fuel / pump / police rest, `hour_update`/`tod`, leg arrival. Sound is Stage 7.

Notes: `build.ps1 -ChrBank 0` overwrites roms/road_race.nes (copy to road_race_chrbank0.*, rebuild the default);
nes_oam_m1/m2 take an output dir, not a ROM; nes_oam_dash needs ABSOLUTE rom paths; nes_oam_m2 has 1 known FAIL (line
179); smoke takes > 10 min (background, last; it rewrites tests/data/nes_stage4_*.json); probes read variables by `.noi`
symbol (`g_2D`), not Atari address; the user keeps the game pad off while Mesen suites run.

Orchestration rules (worked in sessions 5-7):
- Disjoint file ownership per subagent. Python/spec agent first, then exactly ONE agent runs .\build.ps1 and uses Mesen
  (9100; 9101 spikes); Altirra one agent at a time; stop only the emulator PID you started. Subagents never edit
  HANDOFF.md, PROGRESS.md, BUGS&FEATS.md, PORTING_PLAN.md, AGENTS.md, docs/ATARI_RE_SPEC.md, docs/atari_labels.json.
  No commits/add/push; work on main.
- Treat subagent reports as claims: re-run the key checks yourself (zp check, host differential, smoke 80/80,
  nes_oam_m1/m2/dash) before reporting. Report failures with output, skipped steps as skipped.
- Verify budget claims before asking the user to choose (session 7: one offered option did not fit, a better one was in
  an empty bank).
- Pause only for the user's decisions or a ROM ready to play. At session end: rewrite HANDOFF.md (~100 lines), append
  one PROGRESS.md entry (Add-Content, do not read it), update BUGS&FEATS.md and PORTING_PLAN.md, say which ROMs were
  rebuilt.
