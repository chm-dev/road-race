# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it, do not read it whole).

**Last updated:** 2026-12-10 (end of session 10) · **Branch:** `main` · **Phase:** 1 (NES).
**Uncommitted:** everything since the user's commit `f49984f` (the user commits). No agent has committed anything.
**Playtests:** on 2026-12-09 the user waived them ("finish the project on your own") but still plays and reports; their
reports count as playtests. Built work is `[~]` until the user confirms it, then `[x]`. The waiver does NOT lift: no git
writes, no mapper change without approval, the decisions below, the `-ChrBank 0` ban.

## Where we are

- **`roms/road_race.nes`** = `.\build.ps1` (default `-ChrBank 1`), mapper 30, 131,088 B. **The user approved the current
  build in play** (2026-12-10: map, markers, text, default pick).
- **Budgets** (`roms/road_race.map`): fixed bank **39 B** free below `_ROADTAB` (tight); `_FIXHI` **18 B**; bank 0
  `_ROADINIT` **33 B** (no new code); bank 5 **4,671 B**; bank 6 **5,219 B**; RAM **228 B** (`$0300-$05FF`); ZP 19 B.
- **Map screen:** picture 256 x 89 at lines 82-170, table split at line 136; `$0000` 171 tiles, `$1000` slots 1, 10-31,
  44-90 (4-9 stay blank); text 1:1 centred on lines 16-63; dashboard 176-207; arrow OAM 60-61, start ring OAM 62-63,
  flashing by palette. Docs `STAGE6_MAP_2X1_BUILD.md` + `STAGE6_MAP_TEXT_CENTRED.md`.
- **Code:** `src/nes/mapscreen.s` (bank 6), `src/nes/map.s` (bank 5 dispatcher), `src/nes/flow.s` (leg end, timer, MPH,
  place). Data `assets/nes/map2x1/`, `src/nes/gen/map_screen_data.s`.
- **Flow:** the map freezes the car; a plain A press starts the picked leg; leg end by SELECT+A while driving (stand-in
  for arrival), then the Atari's default pick (`$A6CD`); timer zero -> `flow_timer_out` (no pick, status 5).
- **Deviation:** the map is a display-off upload of 6,880 B at entry and again on restore (project rule 7).

## Decisions (user; do not reopen)

- **Map picture:** 2x horizontal, 1x vertical, with the dashboard. Chosen knowing it is about 1.33x wider than on a TV:
  do not "fix" the aspect. No uneven resampling (it looked jagged). The road keeps 1.5x (D15).
- **Map text:** 1:1 glyphs, centred: rank (rank only, no BEHIND line), ET/MPH, FROM, TO, one blank row, road conditions in
  yellow (mph needle's `$28`). Rank and conditions are two rows (the Atari shares one). Padding dots trimmed.
- **Markers:** arrow in the Atari position (lower left of the city, tip on the dot); arrow and start ring flash as on the
  Atari, dim phases dark olive / brown instead of near-black.
- **Start:** plain A (new press) on the map; A held at the pick does not start; SELECT+A on the map does nothing. Pad Down
  and B both move the pick down on the map.
- **Later screens:** U.S. Tour in Stage 6; name entry = letter picker; standings in RAM (see the design: only one row fits);
  disk prompts dropped; START = Atari OPTION (map only), SELECT = menu, Y/N = D-pad Up/Down.
- **Taken without a question:** car frozen on the map; routes 1-3 folded; start hour fixed at 15 until Stage 8.
- **Police car** as the spec says. **Pump input** faithful. **Fuel:** no burn at speed 0 (user's rule, not the Atari's).
- Beep, messages and the arrival tune wait for Stage 7 (sound).

## Known open items

1. At the goal city the port still picks a destination and drives on (`race_end_check` not ported).
2. Map text is written only on frames with no stripe/skyline upload (`tx_write`), so it appears a few frames after a pick.
   `src/nes/gen/map_text_tab.s` (256 B, bank 5) has no reader now. Yellow shares BG palette 3 with the mph needle.
3. "RACE COMPLETED: CONGRATULATIONS!" is 32 columns wide: a TV that crops the sides clips it.
4. Visited-city crosses: only the boot start city cycles until route marks are ported.
5. Map split re-enables rendering 2 dots before the next fetch (Mesen only); night emphasis on the map unchecked.
6. **Smoke** (`tests/nes_smoke.mjs`): last run 2026-12-09, before the map: 72 PASS / 7 FAIL. Expectations need updating.
7. `nes_oam_m2` NOCAR cloud gap (test hook); line-179 stray pixels from a near car (`BUGS&FEATS.md`).
8. `$1A` gas-sign reset against the Atari not verified. Map trace `start` / `real` sequences are stale (pre plain-A).

## Remaining work (Phase 1, in order)

- **S6-2b (next):** race end, game over, standings, name entry, U.S. Tour. Design and 7 open user decisions:
  `docs/STAGE6_RACE_END_DESIGN.md` (unreviewed: check each address in the listing; S1's default pick is already built).
- **S6-2c:** OPTION start hour, `tod_tick`, hour colours (`docs/STAGE5_TOD_RE.md`).
- **S6-4 leftovers:** route marks (`map_mark_leg`; needs a re-tile), the dial (`map_clock_dial`, needs the hour).
- **S7:** sound: messages (`msg_select $BEEA`), beeps, siren, pump, tunes (and the world freeze), POKEY -> APU. Needs
  fresh Altirra captures. Note: the design says `$070D` is the status-line scroll pointer, not a beep.
- **S8:** attract/demo, menus, OPTION at boot, full regression; the smoke gate.
- Phase 2 (GB/GBC) starts only when the NES suites pass: archive phase-1 docs, write `GB_PORT_PLAN.md`.

## Tests and tools

- Host: `tests/host_pump.ps1`, `host_flow.ps1`, `host_map_tiles.ps1`, `host_map_text.ps1`, `host_map_screen.ps1`
  (last run 2026-12-10 on the current ROM: all PASS).
- Mesen traces (one emulator at a time; each stops its own PID): `node tools/nes_map_screen_trace.mjs`,
  `nes_flow_trace.mjs`, `nes_pump_trace.mjs`, each with its check script (`tools/README.md`).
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
  bank) for bank 6, `_map_call` for bank 5 (returns to bank 0: never call it from bank 6).
- The map upload overwrites road bank-0 tiles: any new screen upload must be covered by the restore set.
- Gas sign: the Atari test is on the hi nibble of `$3A`, so the flag is due every 100 miles.
- Altirra: one trace at a time. Mesen: port 9100 (main), 9101 (spikes); never two suites at once.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md` (5l = map screen); `docs/STAGE5_*_RE.md` |
| Map, current | `docs/STAGE6_MAP_2X1_BUILD.md`, `STAGE6_MAP_TEXT_CENTRED.md`, `STAGE6_MAP_FLASH_RE.md`, `STAGE6_MAP_RE.md` |
| Map, superseded | `STAGE6_MAP_SCALE*.md`, `STAGE6_MAP_TEXT*.md` (except CENTRED), `STAGE6_MAP_TILES.md`, `STAGE6_MAP_SCREEN.md` |
| Race end and flow | `docs/STAGE6_RACE_END_DESIGN.md`, `STAGE6_FLOW_MODEL.md`, `STAGE6_FLOW_PORT.md`, `tools/nes_flow_model.py` |
| Disassembly, labels | `docs/atari_disasm_*.txt`, `docs/atari_labels.json` |
| Plan / bugs / rules | `PORTING_PLAN.md`, `BUGS&FEATS.md`, `AGENTS.md`, `info/LESSONS.md`, `tools/README.md` |

## End of session

1. Rewrite and trim this file (target ~120 lines).
2. Append one `PROGRESS.md` entry without reading it (`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`, closing `'@` at column 0).
3. Do not edit `AGENTS.md` for status.
