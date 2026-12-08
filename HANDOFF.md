# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-08 (session 7 end) · **Branch:** `main` · **Phase:** 1 (NES).
**M2b PLAYTEST PASSED (user, 2026-12-08; no per-item notes): `roms/road_race.nes` = sprites incl. roadside (D44-D46).
Copy: `roms/road_race_m2b_passed.nes` (+ .noi, .map). NEXT = collisions. Session prompt: `NEXT_SESSION_PROMPT.md`.**

Still not in the ROM (not bugs): collisions (traffic is cosmetic), crash/skid art, police pull-over at 120-140 mph and
fuel draining while stopped (postponed), `hour_update`/`tod`, arrival at the end of a leg (the world stops when miles
to go reach 0).

## Next steps (session prompt: `NEXT_SESSION_PROMPT.md`)

1. **Step 4 collisions** (`docs/STAGE5_ORDER.md`): RE + model validated on Altirra, spec + reference, asm. Bank 4 has
   1,289 B and the design wanted ~1.5 KB there: use bank 5. Then crash / skid (step 5).
2. **Before crash/skid/police art: find tile room.** Normal terrain sets are 118 / 117 of 118 pairs. Bring options.
3. Then fuel / pump / police rest, `hour_update`/`tod`, leg arrival.
4. **Explain or fix `pal_late_odd`** (528 of ~5,670 odd frames, 530 before M2b): by design (D32) or a sprite palette
   shown a frame late? Not examined.
5. **Sound = Stage 7** (POKEY captures in real play). Optional Altirra-only capture task while a ROM waits.

Rain / construction legs cannot be reached in play (nothing sets `$32`): only the host differential covers their
sprites; consider a test helper. Line-179 stray pixels: open in `BUGS&FEATS.md` (playtest passed with no remark).

## Where we are

- **`roms/road_race.nes`** = `.\build.ps1 -Gen` (default `-ChrBank 1`), mapper 30, 32 KiB CHR-RAM, NES 2.0.
  `roms/road_race_chrbank0.nes` = `-ChrBank 0` (no sprites; revert path), rebuilt.
- **M2b:** `src/nes/roadside.s` (bank 5): placement `_rs_place` inside the even logic, builder `_oam_roadside` in window A,
  OAM 31-36. Tables `gen/spr_rs.s`. Roadside colour = first palette demand of the odd pass. Cloud tiles = pixel value 3.
  Spec + as built: `docs/STAGE5_M2B_FORMAT.md` (section 13). Reference `tools/nes_oam_ref.py` (`check`, `place`).
- **M2 (D41):** `src/nes/oam_traffic.s` (bank 4): traffic OAM 15-30 (window B), clouds 37-42. OAM 7-14 = clip dummies
  (Y 179), 43-63 hidden. `docs/STAGE5_M2_FORMAT.md`.
- Budgets (ChrBank 1): fixed bank **132 B**; `_FIXHI` 197; bank 0 99; bank 4 **1,289**; bank 5 **13,829**; bank 6 empty;
  RAM **408**; ZP **19**. Odd build host max **3,827** cycles (bound 3,900), clouds 833, roadside 478, placement 208.
- Timing (Mesen, 11,336 frames): `pal_late_even` 0; `pal_late_odd` 528 (passed ROM 530: older than M2b); even-frame
  spare before the line-59 hit 2,443 cycles min (was 2,968).
- `-ChrBank 0` writes `roms/road_race.nes`: copy it to `road_race_chrbank0.*`, then rebuild the default.
- Placeholders: start = day trace frame 0, boot leg 834 miles. Test helpers: SELECT+left/right hour, SELECT+up message,
  SELECT+down fuel -4, SELECT+B radar/police, SELECT+A next city/leg, START drift end, SELECT+START pump.

## Tests (2026-12-08, final ROM)

- Re-run by the orchestrator: smoke **80/80**, `nes_oam_m1`, `nes_oam_m2_dummies`, `nes_oam_dash <rom1> <rom0>`
  (ABSOLUTE paths), `tests/host_oam_build.ps1` (293,800 values, 0 mismatches), `nes_zp_check`; `nes_oam_m2` **1 FAIL**
  (known line-179 spill).
- Run by the building agent only: host_oam_car/skyline/speed/traffic, car_x, layout, nmi_worst (2,211), curve_repro.
- Not run: `nes_oam_chrbank`, measure with `OAM_APPROACH=1`, smoke on chrbank0.
- Gaps: Mesen never saw more than 6 sprites on a line (D36 case untested there); no direct check of the `_rs_dst` clear;
  the m2 drive finishes its poked 120-mile leg early, so later checkpoints repeat one scene.
- Use `hardResetPaused()` (nes_probe.mjs). Probes read variables by `.noi` symbol (`g_2D`), not by Atari address.
  Pad OFF while suites run.
- Leg route from boot for playtests: SELECT+A x2 = $0B, x3 = $0C, x12 = snow, x17 = $09, x21 = fog; SELECT+Right x7 = night.

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 NES, phase 2 GBC+DMG; one shared tree behind `src/platform.h`. G0 = go: hot logic as 6502 asm (D8).
- D14 own NMI/crt0 · D15 x rule · D16/D34 LFSR · D17 pad · D19 road = prototype A · D20 skyline A · D21 needles 15 Hz ·
  D22 cars fixed priority · D25 L1 · D26 dashboard M1 · D27-D31 colours · D32 OAM 1 frame late · D33 geometry once per
  pair · D35/D40 CHR bank 1, snap all normal legs · D36 9th sprite = hardware drop, roadside last · D37 4 sprite
  palettes · D38 roadside in front · D39 `*sym` must be `_ZP` · D41 M2 split · D42 grey day road, darker cars · D43 white
  road borders by day · D44 recode clouds only · D45 roadside tables A in bank 5 · D46 roadside darkened by day.
- User colour rule (G3): black only for night, except D42 black car detail. **The user runs the playtests. No commits.
  Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, logic `$A272`, VBI `$BD24`. NES line = beam - 7 (OAM Y = beam - 8).
- `*sym` = zero-page operand, low byte only. Builder temps that tests trap must be global (`::`).
- mapper 30 register: CHR bits 5-6 share the PRG write, so any PRG write < 32 selects CHR bank 0.
- Altirra: one trace at a time. Mesen: port 9100 (main), 9101 (spikes); never two suites at once; stop only your PID.
- Orchestration worked as: Python reference + spec agent first, then one building agent, then own re-runs.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md`; Stage 5: `docs/STAGE5_*_RE.md`, `STAGE5_ORDER.md` |
| OAM design, formats | `docs/STAGE5_OAM_DESIGN.md`, `STAGE5_M2_FORMAT.md`, `STAGE5_M2B_FORMAT.md` |
| Disassembly, labels | `docs/atari_disasm_*.txt`, `docs/atari_labels.json` |
| Layout, RAM, measurements | `docs/NES_SCREEN_LAYOUT.md`, `docs/NES_RAM_MAP.md`, `docs/FEASIBILITY.md` |
| Plan, decisions D1-D46 | `PORTING_PLAN.md` |
| Bugs / features | `BUGS&FEATS.md` |
| Rules, emulators, tools | `AGENTS.md`; `info/LESSONS.md`, `info/MESEN_MCP_NOTES.md`; `tools/README.md` |

## End of session

1. Rewrite and trim this file (`(Get-Content HANDOFF.md).Count`, target ~100).
2. Append one `PROGRESS.md` entry without reading it (`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`, closing `'@` at column 0).
3. Do not edit `AGENTS.md` for status.
