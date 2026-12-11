# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it).

**Last updated:** 2026-12-11 (end of session 13) · **Branch:** `main` · **Phase:** 1 (NES).
**Uncommitted:** Stage 7 sound steps a-d and the S7 docs (the user commits).

## LOW-TOKEN MODE (user, 2026-12-11; overrides older habits)

The weekly limit is nearly used up. Goal: **playable as soon as possible, with as few tokens as possible.**
- **All tests are off**: no host checks, no Mesen suites or traces, no CPU measurements. Build (`.\build.ps1`), check its
  output (it fails on overflow), hand a short checklist to the user, stop. The user's playtest is the confirmation.
- **No advisor.** The main agent orchestrates (user, 2026-12-11): delegate to as few subagents as possible, with narrow
  briefs; only the orchestrator builds. Do **not** resume the old S7 agents.
- Read only the sections named below; do not read whole RE, design or build docs. Short reports.

## Do next, in this order

1. **Driving messages** (GAS ON LEFT/RIGHT etc.). The line, its writer and all 16 pre-drawn texts are already in
   (`gen/snd_msg.s`); only the selection is missing. Rules: `docs/STAGE7_SOUND_RE.md` section 9 (line 362); hook
   `snd.s` `sf_vbi` (label as in the design; the call site is `sf_off` / `sf_road` next to `jsr snd_vbi`), colour in
   `dash.s` `_ds_msgcol` (black entries of the cycle become a dark step of the same hue: black is only for night).
2. **Starting time before the first race** (S6-2c). **It does not exist yet**: `g_79` is a fixed placeholder hour (15).
   Needs START = Atari OPTION on the map, the hour pick, `tod` tick and `hour_update` (`road_live.s:611`), hour colours.
   Spec: `docs/STAGE5_TOD_RE.md`. START is also the driving debug jump; map-only vs driving-only keeps them apart.
3. **Map garbled after a real arrival** (`BUGS&FEATS.md`; the user asked for it after sound).

## Where we are

- `roms/road_race.nes` = `.\build.ps1` (build checks pass), mapper 30, 131,088 B.
  S6-2b + all of Stage 7 sound except the message selection.
- User confirmed 2026-12-11: both-octave engine (triangle + pulse), passing-car sound, WELCOME arrival tune.
  Not reported: SORRY (timeout) tune and the other sounds, so S7 a-c and S6-2b stay `[~]`.
- Older ROMs: `road_race_s62b.nes` (before sound), `_s7a`, `_s7b`. `_eng_old` / `_eng_mix` are superseded (road-sound bug).
- **Budgets:** fixed `_CODE` 181 B, `_FIXHI` 18, bank 0 1,036, bank 3 6,802, bank 5 3,692, bank 6 1,909, RAM 133, ZP 21.
- CPU: worst idle 595 cycles (measured at step c, before the engine triangle, about 30 more); messages about 130.
- `snd.s` must link after the generated files (skylines in banks 1-3 must not move; `build.ps1` checks it).
- **`snd.s` trap:** `sf_road` falls through into `snd_road_rule`. Never insert code between them.

## Known open items (none blocks play)

- Tune frames skip police handling, skid decay and collisions; the Atari runs them.
- The `timer_out` frame already plays SORRY step 1 (the Atari writes nothing on it).
- `host_sound` / `tests/nes_sound.mjs` will not match: the render model has no engine triangle (`ENG_PULSE`).
- Older test failures, not from sound: `host_oam_build`, `nes_pump_trace`; smoke (`tests/nes_smoke.mjs`) is out of date.
- Spec and labels not yet updated with `STAGE6_RACE_END_BUILD.md` section 8+.
- Visited-city crosses and the map dial not ported (S6-4); attract and what follows "press any key" are S8.

## Decisions (do not reopen)

- Sound mapping: `docs/STAGE7_SOUND_DESIGN.md`, changed by `_BUILD.md` section 18 (user's choices). Channel 2 is
  computed at frame end; message texts are pre-expanded in bank 3.
- Race end screens: `docs/STAGE6_RACE_END_DESIGN.md`. Map picture 2x horizontal, 1x vertical; map text 1:1, centred.
- START = Atari OPTION on the map, SELECT = menu, Y/N = D-pad Up/Down; disk prompts dropped.
- Police car as the spec says. Pump input faithful. No fuel burn at speed 0 (user's rule).
- `PORTING_PLAN.md` section 1 (D1-D47). Black only for night. No mapper change without approval, never `-ChrBank 0`,
  no git writes. Mapper 30: switch banks through `.identity,x`.

## Where to look

| Topic | Where |
|---|---|
| Sound | `docs/STAGE7_SOUND_RE.md`, `_DESIGN.md`, `_BUILD.md` (sections 13-18 = current state) |
| Atari RE spec, disassembly | `docs/ATARI_RE_SPEC.md`, `docs/STAGE5_*_RE.md`, `docs/atari_disasm_*.txt` |
| Race end, map, flow | `docs/STAGE6_RACE_END_BUILD.md` (checklist section 15), `STAGE6_MAP_2X1_BUILD.md`, `STAGE6_FLOW_PORT.md` |
| Plan / bugs / tools | `PORTING_PLAN.md`, `BUGS&FEATS.md`, `tools/README.md`, `info/LESSONS.md` |

## End of session

Rewrite this file (short), append one `PROGRESS.md` entry without reading it
(`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`), do not edit `AGENTS.md` for status.
