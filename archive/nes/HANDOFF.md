# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it).

**Last updated:** 2026-12-11 (end of session 16) · **Branch:** `main` · **Phase:** 1 (NES).
**Uncommitted:** session 14 work and possibly earlier S7 files (the user commits; check `git status`).

## LOW-TOKEN MODE (user, 2026-12-11; overrides older habits)

- **All tests are off**: no host checks, no Mesen suites or traces. Build (`.\build.ps1`), check its output, hand a short
  checklist to the user, stop. The user's playtest is the confirmation.
- No advisor. No subagents unless clearly cheaper. Read only what the task needs. Short reports.

## Do next

1. User playtest of the last two colour fixes (`[~]` in `BUGS&FEATS.md`): oil slick on a normal leg by day (roadside
   type 0, now `$2D`); barriers on STEERING TEST / CONSTRUCTION legs (now `$10`). If the user wants the slick to look
   like the WET leg patches, that is a change from the Atari (they said "I might"; not decided).
2. Playtest attract mode (S15, `map.s` `demo_*`, flag `_rd_demo`; boot only, A/B/SELECT/START -> map). Open: "SELECT"
   FIELD and what follows the final standings (S8).

## Where we are

- `roms/road_race.nes` = `.\build.ps1` (build checks pass), mapper 30, 131,088 B. NES game is playable end to end.
- Confirmed in play (session 14): driving messages, starting time with the animated map dial, black sea at night, pause,
  map after a real arrival, still cars during the tune, visited-city and start-city flashing crosses.
- Not reported: SORRY (timeout) tune and some other sounds, so S7 a-c and S6-2b stay `[~]`.
- **Budgets:** fixed bank **425 B** free, `_FIXHI` 18, bank 0 1,024, bank 3 6,225, bank 4 1,276, bank 5 3,144,
  bank 6 1,697, RAM 122, ZP 21. Put new code in banks 5 / 3, not the fixed bank.

## Controls (NES)

- Map: stick picks a city, A starts the leg; **SELECT** = starting time (first leg of a game only); **START** = route
  screen (START/Down next route, Up take it, B back).
- Driving: **START** = pause menu RESUME / EXIT (EXIT = soft reset to attract). Test helpers: **SELECT+START** jump near the city, **SELECT+A** end the leg.

## Traps

- `race.s`: `race_new_game` **falls through** into `race_mark`. Never insert code between them (it cost the start-city
  mark and the Tour count).
- `snd.s`: `sf_road` falls through into `snd_road_rule`. `mapscreen.s`: `map_flash` falls through into `map_dial`.
- `snd.s` must link after the generated files (`build.ps1` checks the skylines did not move).
- `gen/map_screen_data.s` comes from `python tools/nes_map_screen_2x1.py` (the build does not run it).
- Map OAM: 0 split sprite, 33-57 visited crosses, 58-59 dial, 60-63 arrow and ring. `$1000` pairs 92-113 = dial, cross.
- Day colours: NES `$00` is the road's own grey; a dark object mapped to it disappears.

## Known open items (none blocks play)

- Tune frames skip police handling, skid decay and collisions; the Atari runs them.
- The `timer_out` frame already plays SORRY step 1 (the Atari writes nothing on it).
- Tests are stale after session 14 and earlier: `host_sound` / `tests/nes_sound.mjs`, `host_oam_build`, `nes_pump_trace`,
  smoke; `host_traffic` runs `_rd_road_step`, which now skips on tune frames.
- Spec and labels not updated with `STAGE6_RACE_END_BUILD.md` section 8+.

## Decisions (do not reopen)

- Sound mapping: `docs/STAGE7_SOUND_DESIGN.md`, changed by `_BUILD.md` section 18.
- Race end screens: `docs/STAGE6_RACE_END_DESIGN.md`. Map picture 2x horizontal, 1x vertical; map text 1:1, centred.
- Map buttons as above (user, 2026-12-11). Y/N = D-pad Up/Down; disk prompts dropped. Pause is a NES addition.
- Night map = black sea. Dial keeps the Atari's 1.5 h per step (user told; not asked to change).
- Police car as the spec says. Pump input faithful. No fuel burn at speed 0 (user's rule).
- `PORTING_PLAN.md` section 1 (D1-D47). Black only for night. No mapper change without approval, never `-ChrBank 0`,
  no git writes. Mapper 30: switch banks through `.identity,x`.

## Where to look

| Topic | Where |
|---|---|
| Sound, messages | `docs/STAGE7_SOUND_RE.md`, `_DESIGN.md`, `_BUILD.md` |
| Atari RE spec, disassembly | `docs/ATARI_RE_SPEC.md`, `docs/STAGE5_*_RE.md`, `docs/atari_disasm_*.txt` |
| Race end, map, flow | `docs/STAGE6_RACE_END_BUILD.md`, `STAGE6_MAP_2X1_BUILD.md`, `STAGE6_FLOW_PORT.md` |
| Plan / bugs / tools | `PORTING_PLAN.md`, `BUGS&FEATS.md`, `tools/README.md`, `info/LESSONS.md` |

## End of session

Rewrite this file (short), append one `PROGRESS.md` entry without reading it
(`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`), do not edit `AGENTS.md` for status.
