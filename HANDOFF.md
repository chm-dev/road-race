# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it).

**Last updated:** 2026-12-11 (end of session 13) · **Branch:** `main` · **Phase:** 1 (NES).
**Uncommitted:** Stage 7 sound steps a-d and the S7 docs (the user commits).

## LOW-TOKEN MODE (user, 2026-12-11; overrides older habits)

The weekly limit is nearly used up. Goal: **playable as soon as possible, with as few tokens as possible.**
- **No tests**: no host checks, no Mesen suites or traces, no CPU measurements. Build (`.\build.ps1`), check its output
  (it fails on overflow), hand a short checklist to the user, stop. The user's playtest is the confirmation.
- **No advisor.** No subagents unless clearly cheaper than doing it inline. Do **not** resume the old S7 agents.
- Read only the sections named below; do not read whole RE, design or build docs. Short reports.

## Do next, in this order

1. **Engine pitch experiment** (tunes confirmed): user picks `road_race.nes` (triangle only, `ENG_PULSE = 0` in `snd.s`),
   `_eng_mix` (triangle + old pulse, = 1) or `_eng_old`. `nes_sound_render.py` and `host_sound` are not updated yet.
2. **Driving messages** (GAS ON LEFT/RIGHT etc.). The line, its writer and all 16 pre-drawn texts are already in
   (`gen/snd_msg.s`); only the selection is missing. Rules: RE section 9 (line 362); hook `snd.s` `sf_vbi`, colour in
   `dash.s` `_ds_msgcol` (black entries of the cycle become a dark step of the same hue: black is only for night).
3. **Starting time before the first race** (S6-2c). **It does not exist yet**: `g_79` is a fixed placeholder hour (15).
   Needs START = Atari OPTION on the map, the hour pick, `tod` tick and `hour_update` (`road_live.s:611`), hour colours.
   Spec: `docs/STAGE5_TOD_RE.md`. START is also the driving debug jump; map-only vs driving-only keeps them apart.
4. **Map garbled after a real arrival** (`BUGS&FEATS.md`; the user asked for it after sound).

## Where we are

- `roms/road_race.nes` = `.\build.ps1` (rebuilt 2026-12-11, session 13, build checks pass), mapper 30, 131,088 B.
  It has S6-2b + sound steps a-c: engine, road/traffic, brake, off road, skid, snow, push, last hour, beeps, siren,
  blown engine, pump, both tunes. Message selection not built.
- Playtest: tunes not heard yet; nothing else confirmed, so S7 and S6-2b stay `[~]`.
- Older ROMs: `road_race_s62b.nes` (before sound), `_s7a`, `_s7b`.
- **Budgets:** fixed `_CODE` 181 B, `_FIXHI` 18, bank 0 1,036, bank 3 6,881, bank 5 3,692, bank 6 1,909, RAM 133, ZP 21.
- CPU: worst idle 595 cycles (last measured at step c); message selection about 130.
- `snd.s` must link after the generated files (skylines in banks 1-3 must not move; `build.ps1` checks it).

## Known open items (none blocks play)

- Tune frames skip police handling, skid decay and collisions; the Atari runs them.
- Older test failures, not from sound: `host_oam_build`, `nes_pump_trace`; smoke (`tests/nes_smoke.mjs`) is out of date.
- Spec and labels not yet updated with `STAGE6_RACE_END_BUILD.md` section 8+.
- Visited-city crosses and the map dial not ported (S6-4); attract and what follows "press any key" are S8.

## Decisions (do not reopen)

- Sound mapping and trade-offs: `docs/STAGE7_SOUND_DESIGN.md` (chosen by the agent, user can change after listening;
  samples in `build/sound_samples/`). Channel 2 is computed at frame end; message texts are pre-expanded in bank 3.
- Race end screens: `docs/STAGE6_RACE_END_DESIGN.md`. Map picture 2x horizontal, 1x vertical; map text 1:1, centred.
- START = Atari OPTION on the map, SELECT = menu, Y/N = D-pad Up/Down; disk prompts dropped.
- Police car as the spec says. Pump input faithful. No fuel burn at speed 0 (user's rule).
- `PORTING_PLAN.md` section 1 (D1-D47). Black only for night. No mapper change without approval, never `-ChrBank 0`,
  no git writes. Mapper 30: switch banks through `.identity,x`.

## Where to look

| Topic | Where |
|---|---|
| Sound | `docs/STAGE7_SOUND_RE.md`, `_DESIGN.md`, `_BUILD.md` (sections 13-17 = current state) |
| Atari RE spec, disassembly | `docs/ATARI_RE_SPEC.md`, `docs/STAGE5_*_RE.md`, `docs/atari_disasm_*.txt` |
| Race end, map, flow | `docs/STAGE6_RACE_END_BUILD.md` (checklist section 15), `STAGE6_MAP_2X1_BUILD.md`, `STAGE6_FLOW_PORT.md` |
| Plan / bugs / tools | `PORTING_PLAN.md`, `BUGS&FEATS.md`, `tools/README.md`, `info/LESSONS.md` |

## End of session

Rewrite this file (short), append one `PROGRESS.md` entry without reading it
(`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`), do not edit `AGENTS.md` for status.
