# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it, do not read it whole).

**Last updated:** 2026-12-10 (end of session 11) · **Branch:** `main` · **Phase:** 1 (NES).
**Uncommitted:** this session's S6-2b work (the user commits). No agent has committed anything.
**Playtests:** on 2026-12-09 the user waived them ("finish the project on your own") but still plays and reports; their
reports count as playtests. Built work is `[~]` until the user confirms it, then `[x]`. The waiver does NOT lift: no git
writes, no mapper change without approval, the decisions below, the `-ChrBank 0` ban.
**Order (user, 2026-12-10):** **sound (S7) is next**; the playtest is deferred until sound is built and then covers
S6-2b + sound together; all other work comes after.

## Where we are

- **`roms/road_race.nes`** = `.\build.ps1` (default `-ChrBank 1`), mapper 30, 131,088 B. S6-2b built, not play-tested
  (checklist: `docs/STAGE6_RACE_END_BUILD.md` section 15). The map build before it was approved in play. Copy of the
  S6-2b build before sound: `roms/road_race_s62b.nes` (+ `.noi`, `.map`).
- **Budgets** (`roms/road_race.map`): fixed bank **89 B** free below `_ROADTAB`; `_FIXHI` **18 B**; bank 0 `_ROADINIT`
  **33 B** (no new code); bank 5 **3,702 B**; bank 6 **1,909 B (tight)**; bank 3 14,096 B; RAM **147 B**; ZP 19 B.
- **New:** real leg end by arrival tune counter (silent), timeout, race end on all routes and the U.S. Tour, standings
  (`src/nes/standings.s` b6), name entry and route view (`stctl.s` b5), new-game reset (`race.s`).
- **Flow:** map freezes the car; a new A press starts the pick. SELECT (release) on the map = route view (Up race it,
  Down next route, B cancel). Boot is route 1. Debug, driving only: START = jump near the city, SELECT+A = end the leg.
- **Map screen:** picture 256 x 89 at lines 82-170, split at line 136; docs `STAGE6_MAP_2X1_BUILD.md`,
  `STAGE6_MAP_TEXT_CENTRED.md`. The map is a display-off upload of 6,880 B at entry and restore (deviation, rule 7).

## Decisions (user; do not reopen)

- **Race end screens** (2026-12-10, full list in `docs/STAGE6_RACE_END_DESIGN.md`): layout B (one line, no date column);
  in-place picker, A-Z 0-9 space . -; entry kept one game only; SELECT map only with B cancel; Tour without route marks.
  **What follows "press any key" is deferred to attract (S8)**; interim (agent) = new game on the same route.
- **Map picture:** 2x horizontal, 1x vertical, with the dashboard; do not "fix" the aspect, no uneven resampling.
- **Map text:** 1:1 glyphs, centred; rank only; rank and conditions on two rows; conditions in yellow.
- **Markers:** arrow in the Atari position; arrow and start ring flash, dim phases dark olive / brown.
- **Start:** plain A (new press) on the map; pad Down and B both move the pick down.
- START = Atari OPTION (map only, S6-2c), SELECT = menu, Y/N = D-pad Up/Down; disk prompts dropped.
- **Police car** as the spec says. **Pump input** faithful. **Fuel:** no burn at speed 0 (user's rule, not the Atari's).
- Beeps, messages and the tunes wait for Stage 7 (sound).

## Known open items

1. Tune frames (arrival / timeout) skip police handling, skid decay and collisions; the Atari runs them.
2. START conflicts later: it is the driving debug jump and (S6-2c) OPTION on the map. Map-only vs driving-only keeps them apart.
3. Spec and labels not yet updated with the facts in `STAGE6_RACE_END_BUILD.md` section 8 and later (`$14`, `$070D`,
   `$0938`/`$0950`, `$C6`, `$36`, `sub_79DF`; `warm_start` clears zero page).
4. Map text is written only on frames with no stripe/skyline upload. `src/nes/gen/map_text_tab.s` (256 B, b5) has no reader.
5. Visited-city crosses: only the boot start city cycles until route marks are ported.
6. Map split re-enables rendering 2 dots before the next fetch (Mesen only); night emphasis on the map unchecked.
7. **Smoke** (`tests/nes_smoke.mjs`): last run 2026-12-09, before the map: 72 PASS / 7 FAIL. Expectations need updating,
   also for the Atari new-game boot state and the removed SELECT helpers (now RAM pokes, only syntax-checked).
8. `nes_oam_m2` NOCAR cloud gap; line-179 stray pixels from a near car. `$1A` gas-sign reset not verified.
9. `_rd_overruns` rises every driving frame in Mesen single-step runs (also on the previous commit; not investigated).
10. "RACE COMPLETED: CONGRATULATIONS!" and the Tour table use all 32 columns: a TV that crops the sides clips them.

## Remaining work (Phase 1, in order)

1. **S7 sound (next):** engine and effects (POKEY -> APU), status messages (`msg_select $BEEA`), beeps, siren, pump,
   arrival / timeout tunes (and open item 1). Needs fresh Altirra captures in real play. Plan placement first: fixed bank
   89 B and `_FIXHI` 18 B (the per-frame sound call), bank 6 1,909 B; bank 3 has 14,096 B free; also the frame's CPU margin.
2. **User playtest** of S6-2b + sound.
3. Playtest fixes; fold `STAGE6_RACE_END_BUILD.md` section 8+ into the spec and labels.
4. **S6-2c:** OPTION start hour, `tod_tick`, hour colours (`docs/STAGE5_TOD_RE.md`).
5. **S6-4 leftovers:** route marks (`map_mark_leg` drawing; needs a re-tile), the dial (`map_clock_dial`, needs the hour).
6. **S8:** attract/demo, what follows "press any key", menus, OPTION at boot, full regression; the smoke gate.
- Phase 2 (GB/GBC) starts only when the NES suites pass: archive phase-1 docs, write `GB_PORT_PLAN.md`.

## Tests and tools

- Host (2026-12-10 on the current ROM, all PASS): `tests/host_flow.ps1` (includes `host_race`), `host_map_screen.ps1`,
  `host_map_text.ps1`, `host_pump.ps1`, `python -I -B tools/host_standings.py`.
- Mesen traces (one emulator at a time; each stops its own PID): `node tools/nes_race_trace.mjs`,
  `nes_standings_trace.mjs`, `nes_map_screen_trace.mjs`, `nes_flow_trace.mjs`, `nes_pump_trace.mjs` (`tools/README.md`).
- Use `hardResetPaused()` (`tests/nes_probe.mjs`). Pad OFF while Mesen suites run. Enable the test hook after boot.

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 NES, phase 2 GBC+DMG; one shared tree behind `src/platform.h`. G0 = go: hot logic as 6502 asm (D8).
- D14 own NMI/crt0 · D15 x rule (road 1.5x; map 2x1) · D16/D34 LFSR · D17 pad · D19 road = prototype A · D20 skyline A ·
  D21 needles 15 Hz · D22 cars fixed priority · D25 L1 · D26 dashboard M1 · D27-D31 colours · D32 OAM 1 frame late ·
  D33 geometry once per pair · D35/D40 CHR bank 1 · D36 9th sprite = hardware drop · D37 4 sprite palettes · D38 roadside
  in front · D39 `*sym` must be `_ZP` · D41 M2 split · D42 grey day road · D43 white borders by day · D44 recode clouds only
  · D45 roadside tables A in bank 5 · D46 roadside darkened by day · D47 collisions in software, asm, bank 5.
- User colour rule (G3): black only for night, except D42 black car detail. Work on `main`.

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, logic `$A272`, VBI `$BD24`. NES line = beam - 7 (OAM Y = beam - 8).
- The 2A03 has NO decimal mode: every BCD op is binary + fix-up.
- Map picture (`$14E0`) is mode E, 32-byte stride, 128 px x 89 lines. Use a first-map dump (`cond_snow_map_ram.bin`).
- Destination arrow = P2, start ring = P3; position from `tab_94AD` / `tab_9516`; MSB = leftmost.
- Mapper 30: switch banks through `.identity,x` (`tax` first), never `sta .identity`. `_b6_call` (restores the caller's
  bank) for bank 6, `_map_call` for bank 5 (returns to bank 0: never call it from bank 6). CHR banks 2-3 are unused.
- The map upload overwrites road bank-0 tiles: any new screen upload must be covered by the restore set.
- Gas sign: the Atari test is on the hi nibble of `$3A`, so the flag is due every 100 miles.
- Altirra: one trace at a time. Mesen: port 9100 (main), 9101 (spikes); never two suites at once.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md` (5b/5k = race end, standings; 5l = map); `docs/STAGE5_*_RE.md` |
| Race end, standings | `docs/STAGE6_RACE_END_BUILD.md`, `STAGE6_RACE_END_DESIGN.md`, `tools/nes_standings_mockups.py` |
| Map, current | `docs/STAGE6_MAP_2X1_BUILD.md`, `STAGE6_MAP_TEXT_CENTRED.md`, `STAGE6_MAP_FLASH_RE.md`, `STAGE6_MAP_RE.md` |
| Map, superseded | `STAGE6_MAP_SCALE*.md`, `STAGE6_MAP_TEXT*.md` (except CENTRED), `STAGE6_MAP_TILES.md`, `STAGE6_MAP_SCREEN.md` |
| Flow model | `docs/STAGE6_FLOW_MODEL.md`, `STAGE6_FLOW_PORT.md`, `tools/nes_flow_model.py` |
| Disassembly, labels | `docs/atari_disasm_*.txt`, `docs/atari_labels.json` |
| Plan / bugs / rules | `PORTING_PLAN.md`, `BUGS&FEATS.md`, `AGENTS.md`, `info/LESSONS.md`, `tools/README.md` |

## End of session

1. Rewrite and trim this file (target ~120 lines).
2. Append one `PROGRESS.md` entry without reading it (`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`, closing `'@` at column 0).
3. Do not edit `AGENTS.md` for status.
