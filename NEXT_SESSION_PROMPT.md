You are the orchestrator for the Road Race NES port. Read HANDOFF.md first, then AGENTS.md, then BUGS&FEATS.md (top
entries), then docs/STAGE5_STEP5_RE.md (sections 2, 3, 10) and docs/STAGE5_MAP_PORT.md. Grep docs/ATARI_RE_SPEC.md
(5a fuel/pump/station, 5f police) and do not read it whole.

State (2026-12-09): `roms/road_race.nes` = map destination port + fuel rule (speed 0 = no burn). Built, NOT yet
playtested for the map port (checklist in docs/STAGE5_MAP_PORT.md). The fuel rule passed the user's playtest.
Uncommitted (the user commits). Keep the passed ROMs: `roms/road_race_coll_passed.*`, `roms/road_race_m2b_passed.*`.
Tests: the user's rule is that regression suites run only after a playtest or when asked. DO NOT run smoke until the
end of this step (the user's instruction, 2026-12-09). Builds run after each change.

USER DECISIONS (fixed, do not reopen):
- Pump input is faithful: triggered while pushing into the pump (Atari behaviour, live-verified in pump_right2.json
  f3464-f3794). SELECT+START stays a placeholder until the pump lands, then it goes.
- The map destination port: the whole block $B8A7-$B92D, no map screen, stick every 8th frame, SELECT+A starts the leg.
- Beep ($070D) and messages wait for Stage 7 (sound). The leg-arrival tune waits for the sound stage too.
- `tod`/hour waits for the map/OPTION step (keep the SELECT hour placeholder).
- The police car is drawn and behaves as the spec says (user, 2026-12-08). Do not re-open the sprite question.
- Fuel: the user's rule (no burn at speed 0) is in; it does not match the Atari traces. Do not change it.

WORK, in this order:
1. **Map port playtest result.** Ask the user for the checklist result (steps 1-4 of docs/STAGE5_MAP_PORT.md) before
   more map work. If it fails, diagnose from the user's description and the code; the last bug was a bank-switch
   write (`.identity` vs `.identity,x`, see HANDOFF). Mark the BUGS&FEATS entry `[x]` only on the user's confirmation.
2. **Gas station and gas sign** (5a, `$AA56-$AA7A`, `$B3CA`, `$A992`; `$20` bit6 = at the pump). Spec first
   (STAGE5_STEP5_RE.md sec 2), then one builder agent. Port the sign due and the station consumer in the existing
   city/dash code; do not add a screen.
3. **Pump** (faithful): entry while pushing into the station, the fill (`$23` to full, `$1D`, `$1B`/`$19` clears, as the
   Atari does), exit. Replace the SELECT+START placeholder. Spec: sec 2 and pump_right2.json. Measure any new work on
   even frames against the line-59 spare (1,330 cycles before the map port; re-measure with the map port in).
4. **Police rest timing** (5f): verify the release and the hold counter against the spec (`$16` countdown, release
   `$ACA1`); fuel drain while stopped in police hold is covered by the user's fuel rule (no burn at speed 0).
5. **Smoke at the END of the step only.** Then: the four new failures (D31 day ground ladder, D29 fog ground grey, D30 fog
   night emphasis, D20 mesa horizon lines 63-75) are diagnosed (not weakened); the SELECT+A expectations (placeholders)
   are updated to the map port with the user's answer; `nes_oam_m1` mapper-write expectation updated for the map
   trampoline with the user's answer. Also `nes_oam_m2` (known line-179, decided: fix or accept, ask the user).
   Restore `tests/data/nes_stage4_*.json` and `tests/data/nes_mesa_shots.json` from git after smoke, unless the diff is verified.

Orchestration rules (as in sessions 5-8):
- Disjoint file ownership per subagent. One builder runs `.\build.ps1` and Mesen at a time. Spec agents use Altirra and
  docs only, one trace at a time.
- Subagents never edit HANDOFF.md, PROGRESS.md, BUGS&FEATS.md, PORTING_PLAN.md, AGENTS.md, docs/ATARI_RE_SPEC.md,
  docs/atari_labels.json. No commits/add/push; work on main.
- Treat subagent reports as claims: re-run build.ps1 and the budget lines yourself before reporting. Verify budgets
  from roms/road_race.map.
- Budgets (after the map port): fixed bank 105 B free below _ROADTAB, _FIXHI 147, bank 0 91, bank 4 1,289, bank 5 7,662,
  bank 6 empty (16,384), RAM 368, ZP 17 real (the script prints 19). New fixed-bank code needs a trampoline in _FIXHI;
  bank 5 or 6 for bulk code.
- `build.ps1 -ChrBank 0` overwrites roms/road_race.nes: do not use it.
- Pause only for the user's decisions or a ROM ready to play (then give the checklist and stop).
- Session end: rewrite HANDOFF.md (~100 lines), append one PROGRESS.md entry (Add-Content, do not read it), update
  BUGS&FEATS.md and PORTING_PLAN.md, say which ROMs were rebuilt.
