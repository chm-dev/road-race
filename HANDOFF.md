# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it, do not read it whole).

**Last updated:** 2026-12-09 (run start) · **Branch:** `main` · **Phase:** 1 (NES).
**Uncommitted:** all session 8-9 work (the user commits). No agent has committed anything.
**Playtests passed (user):** collisions (D47); fuel rule; **map destination port (2026-12-09)**.
**Playtest waiver (user, 2026-12-09):** "skip all playtests; finish the project on your own". Work built in this run is
`[~]` with "playtest waived (user, 2026-12-09)", never `[x]` (`[x]` = the user confirmed in play). Verification is by
model, host differential and Mesen state traces (not by eye). Waiver does NOT lift: no git writes, mapper change (needs
user approval), the do-not-reopen list, the `-ChrBank 0` ban.

## Run plan (NES Phase 1, `PORTING_PLAN.md`)

Done: stages 0-4; Stage 5 steps 1-4; map destination port (step 5 part 1); gas sign due + station consumer (step 5 part 2a).

| # | Item | RE / spec | Status |
|---|---|---|---|
| A | Pump: entry `$B3CA`, fill `$A992`, exit; replaces the SELECT+START placeholder | `STAGE5_STEP5_RE.md` 2.5-2.6, `pump_right2.json` | builder running |
| B | Police rest timing (`$16` countdown, release `$ACA1`) | `STAGE5_STEP5_RE.md` 3, `ATARI_RE_SPEC` 5f | spec agent running -> `docs/STAGE5_POLICE_REST.md`, then a port builder |
| C | `tod`/hour + OPTION start (`$3C`, `hour_update $ACED`, `tod_tick`) | `STAGE5_STEP5_RE.md` 4 (4.4 open) | after B |
| D | Leg arrival: distance step, arrival `$A9FB`, world freeze during tune, `leg_end $A66D` | `STAGE5_STEP5_RE.md` 5 | the tune needs sound (F); the freeze and leg end can go before |
| E | Stage 6: map screen, route selection, leg end/results, game over (`race_end_check`), U.S. Tour | `PORTING_PLAN.md` Stage 6; G5 (map tiles > 256) needs a decision | not started |
| F | Stage 7: messages (`msg_select $BEEA`, incl. GAS ON), beep `$070D`, siren, pump beeps, POKEY -> APU | `PORTING_PLAN.md` Stage 7; Lua APU checks | not started |
| G | Stage 8: attract/demo (input RE'd), menus, OPTION, full regression run | `PORTING_PLAN.md` Stage 8 | not started |
| H | Smoke at the END of step 5 (after A-B): diagnose the 4 new failures (D31, D29, D30, D20 mesa), update SELECT+A expectations to the map port, `nes_oam_m1` (mapper writes), `nes_oam_m2` (line 179); restore `tests/data/nes_stage4_*.json` and `nes_mesa_shots.json` from git unless verified | | after A-B |

Gates still open (need the user, `PORTING_PLAN.md` section 6): G5 map tiles technique (Stage 6); G6 console-key mapping if
the Atari menus need more buttons (Stage 8); the `nes_oam_m1`/`nes_oam_m2` expectation calls (step H).
Phase 2 (GB/GBC) starts only when the NES suites pass: archive phase-1 docs, write `GB_PORT_PLAN.md`.

## Where we are

- **`roms/road_race.nes`** = `.\build.ps1` (default `-ChrBank 1`), mapper 30, 32 KiB CHR-RAM, NES 2.0, 131,088 B.
  Contains the map port and the gas sign due (step 2a). Pump not yet ported (SELECT+START placeholder still in).
- **Map port:** `src/nes/map.s` (bank 5), `src/nes/gen/map_tab.s`. Trampoline `_map_call` in `_FIXHI`. Bank switch uses
  `.identity,x`. Playtest passed. Not done: beep, status line, U.S. Tour, leg-end miles.
- **Gas sign due:** `gas_due_check` in `src/nes/city.s`, byte `g_1A`. Station consumer already in `traffic.s` (`_tr_roadside`).
  Checklist `docs/STAGE5_GAS_PORT.md`. Not played; waived.
- **Fuel rule (user's):** `fuel_burn` (`src/nes/dash.s`) skips the burn at speed 0. The Atari traces show a burn while
  stopped; this is the user's rule, not the Atari behaviour (`BUGS&FEATS.md`). Do not change it.
- **Collisions (D47):** `src/nes/coll.s` (bank 5). **Roadside (M2b):** `src/nes/roadside.s` (bank 5). **M2:** `src/nes/oam_traffic.s`.
- **Police car:** drawn and behaves as the spec says (user, 2026-12-08). Do not reopen.
- **Budgets** (`roms/road_race.map`, 2026-12-09 after the gas sign): fixed bank 105 B free below `_ROADTAB`; `_FIXHI`
  147 B free to `$FFFA`; **bank 0 `_ROADINIT` 41 B free** (tightest fixed area: no new code there); bank 4 1,289; bank 5
  7,662; bank 6 empty (16,384); RAM 367 B free (`$0300-$05FF`); ZP 19 linker-free (script; tools/nes_zp_check.py PASS).
- **Trampoline cost:** each `_FIXHI` trampoline is about 25 B. Before Stage 6-7 add, consider one shared dispatcher
  (entry index + bank) for map, coll, pump, police, sound.
- **Timing:** even-frame line-59 spare was about 1,330 cycles before the map port (not re-measured with the map port).
  Any new even-frame work must be measured.

## Tests

- Last smoke run (2026-12-08, before the waiver): 62 PASS / 17 FAIL. The SELECT+A failures are placeholder expectations
  (step H). New, undiagnosed: D31 day ground ladder, D29 fog ground grey, D30 fog night emphasis, D20 mesa horizon lines
  63-75. Known: speed rules, palette at line 63 (1 frame), message colour above line 59.
- Smoke harness note: smoke starts legs with SELECT+A. Pending SELECT+A now does nothing without a stick pick, and terrain
  and hazard come from the map tables. Fix the harness's leg selection (drive the stick, or set the map bytes through
  the test mailbox) before diagnosing D20/D29/D30/D31.
- `nes_oam_m1` FAIL 2 (mapper writes per frame, map trampoline). `nes_oam_m2` FAIL 1 (line-179 stray pixels, known).
- Regression suites run at each stage boundary from now on (this run's gate). Smoke is run at the end of step 5.
- Use `hardResetPaused()` (`tests/nes_probe.mjs`). Pad OFF while Mesen suites run.

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 NES, phase 2 GBC+DMG; one shared tree behind `src/platform.h`. G0 = go: hot logic as 6502 asm (D8).
- D14 own NMI/crt0 · D15 x rule · D16/D34 LFSR · D17 pad · D19 road = prototype A · D20 skyline A · D21 needles 15 Hz ·
  D22 cars fixed priority · D25 L1 · D26 dashboard M1 · D27-D31 colours · D32 OAM 1 frame late · D33 geometry once per
  pair · D35/D40 CHR bank 1 · D36 9th sprite = hardware drop · D37 4 sprite palettes · D38 roadside in front · D39 `*sym`
  must be `_ZP` · D41 M2 split · D42 grey day road · D43 white road borders by day · D44 recode clouds only · D45 roadside
  tables A in bank 5 · D46 roadside darkened by day · D47 collisions in software, asm, bank 5.
- Pump input is faithful: triggered while pushing into the pump (live-verified, `pump_right2.json` f3464-f3794).
- Beep `$070D` and messages wait for Stage 7. `tod`/hour waits for the map/OPTION step.
- User colour rule (G3): black only for night, except D42 black car detail. Work on `main`. No commits.

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, logic `$A272`, VBI `$BD24`. NES line = beam - 7 (OAM Y = beam - 8).
- Map `$32` (road hazard) is written by the map destination code (`$B8D8`) only.
- Bank switching on mapper 30: write the bank through `.identity,x` (`tax` first), never `sta .identity` (bus conflict).
- `*sym` = zero-page operand, low byte only. Builder temps that tests trap must be global (`::`).
- Gas sign: the Atari test is on the hi nibble of `$3A` (`AND #$F0` vs `$A8`), so the flag is due every 100 miles, not 10.
- Altirra: one trace at a time. Mesen: port 9100 (main), 9101 (spikes); never two suites at once; stop only your PID.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md`; Stage 5: `docs/STAGE5_*_RE.md`, `STAGE5_ORDER.md`, step 5 `STAGE5_STEP5_RE.md` |
| Map port | `docs/STAGE5_MAP_PORT.md`, `src/nes/map.s`, `tools/nes_road_gen.py` (`MAP_TABLES`) |
| Gas sign | `docs/STAGE5_GAS_PORT.md`, `src/nes/city.s` (`gas_due_check`) |
| Pump, police (this run) | `docs/STAGE5_PUMP_PORT.md` (when written), `docs/STAGE5_POLICE_REST.md` (when written) |
| Collisions | `docs/STAGE5_COLLISION_RE.md`, `STAGE5_COLLISION_FORMAT.md`; `tools/atari_collision_*.py`, `tools/nes_coll_*.py` |
| OAM design, formats | `docs/STAGE5_OAM_DESIGN.md`, `STAGE5_M2_FORMAT.md`, `STAGE5_M2B_FORMAT.md` |
| Disassembly, labels | `docs/atari_disasm_*.txt`, `docs/atari_labels.json`, `docs/stage5_*_labels.json` |
| Layout, RAM, measurements | `docs/NES_SCREEN_LAYOUT.md`, `docs/NES_RAM_MAP.md`, `docs/FEASIBILITY.md` |
| Plan, decisions D1-D47 | `PORTING_PLAN.md` |
| Bugs / features | `BUGS&FEATS.md` |
| Rules, emulators, tools | `AGENTS.md`; `info/LESSONS.md`, `info/MESEN_MCP_NOTES.md`; `tools/README.md` |

## End of session

1. Rewrite and trim this file (target ~100 lines).
2. Append one `PROGRESS.md` entry without reading it (`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`, closing `'@` at column 0).
3. Do not edit `AGENTS.md` for status.
