# Stage 5 step 5: map destination port (NES)

Status (2026-12-08): built (`.\build.ps1` PASS), **not play-tested, no test suite run**. Spec: `docs/STAGE5_STEP5_RE.md`
section 10. Code: `src/nes/map.s` (bank 5), `src/nes/gen/map_tab.s` (generated), hooks in `src/nes/road_live.s` and
`src/nes/city.s`, link entry in `build.ps1`.

## 1. What is ported (Atari `map_select_dest` $B8A7-$B929)

Line by line, same 6502 and BCD arithmetic (SED/CLD kept), in `map_select` (`map.s`). Bytes written:

| Atari | NES | value |
|---|---|---|
| `$32` road_hazard | `g_32` | row `$8600[city_from*8+Y] >> 5` |
| `$3D` city_to | `g_3D` | row `& $1F` |
| `$AD` last destination | `g_AD` (new) | city_to (beep check: beep deferred) |
| `$3A` / `$39` distance | `g_3A` / `g_39` | `tab_86E1[X]`, `tab_87C8[X]` |
| `$F3` / `$F4` leg miles | `g_F3` / `g_F4` (new) | `>>4` / `(87C8>>4) | (86E1<<4)` |
| `$37` / `$38` leg timer | `g_37` / `g_38` | `tab_87E8[X]` + carry `$A2`, BCD minutes wrap at 60; `tab_87D8[X]` + carry `$A3` |
| `$A8` terrain row | `g_A8` (new) | `$8700[city_from*8+Y]`, index `X = $A8 & $0F` |
| `$A9` status index | `g_A9` (new) | hazard + 9 (display not ported) |

Leg start (`_rd_leg_state`, city.s) sets the terrain as Atari `map_start_drive` $B9D9-$B9E2:
`$30 = (g_A8 >> 4) + 8`. The old placeholders (`g_3D + 1`, `_sky_leg_terr`, distance 131.0) are removed.

**Not ported:** the beep `$070D`/`$03` (sound stage); the status line and `sub_83AD` after `$B92D` (display);
`race_end_check` after a match (game over, later stage); the leg-end miles added to the total and the map marks.

## 2. Input (no map screen, no drawing)

Two states: **pending** (the Atari map) and **driving**. Pending is entered at boot and after an arrival stand-in.

| Input | Pending | Driving |
|---|---|---|
| stick (pad Up/Left/Right, B = down) | every 8th pending frame, `_rd_porta` is matched (`map_select`) and picks the destination; nothing while SELECT is held | steers as before |
| SELECT+A (edge) | a destination was picked since pending was entered: start the leg (`_rd_leg_req`, `road_leg_start`, display off). Otherwise nothing | arrival stand-in: `$3C = $3D`, `$A2/$A3 = $37/$38` (the Atari `leg_end` carry), pending again |
| A | throttle as before | throttle |

Choices made here (not in the Atari):
- The world is **not frozen** while pending: a driving car keeps moving and the stick also steers. The Atari freezes the
  car on the map. Freezing needs a skip in the drive path; not done.
- Arrival is a stand-in (SELECT+A while driving): the NES has no arrival yet (HANDOFF). It also lets a second leg be
  picked in one session.
- `$35` route_mode is fixed at 4 (routes 1-3): bit 2 forces "left released", so NW, W and SW cannot be picked. The U.S.
  Tour (`$35 = $80`) is not modelled.
- The pad mapping is unchanged (D17): pad Down is not mapped; B is the down stick.

## 3. Bytes, tables and placement

New NES bytes (BSS, `map.s`, absolute, no zero page): `g_map_pend`, `g_map_pick`, `g_C9` (Atari `$C9` countdown), `g_3C`
(city_from, boot 12 = LA), `g_35` (4), `g_AD`, `g_A2`, `g_A3`, `g_A7`, `g_A8`, `g_A9`, `g_F3`, `g_F4`, `_map_mode`, `ms_y`.
Total +15 bytes of RAM (`_BSS` 384 -> 399).

Tables, `src/nes/gen/map_tab.s`, written by `tools/nes_road_gen.py` (`generate_map`, called from `gen`) straight from
`assets/atari/extracted/road_race_mem_0000_bfff.bin`:

| label | Atari | bytes |
|---|---|---|
| `_map_leg_rows` | `$8600` leg row (city_to, hazard) | 200 |
| `_map_leg_terr` | `$8700` terrain row | 200 |
| `_map_city_row` | `$86C8` city_leg_row (= city*8) | 25 |
| `_map_stick` | `$910E` map_stick_dirs | 8 |
| `_map_dist_hi` / `_map_dist_lo` | `$86E1` / `$87C8` | 16 / 16 |
| `_map_tim_hr` / `_map_tim_min` | `$87D8` / `$87E8` | 16 / 16 |

**Deviation from the spec table:** the spec lists `$8600` as the only row table. The Atari sets `$B4 = $87` at `$B8E1`,
so `$B8E5 LDA ($B3),Y` reads the terrain row `$8700`, and the 16-entry tables are indexed by its low nibble. Checked
against `tests/data/atari_legs.json` (section 4): `json terrain = $8700 byte >> 4` on all 192 legs.

Placement: bank 5 (`_CODE_5`: `map.s` code, `map_tab.s`). Entry `_map_entry` is reached only through the `_FIXHI`
trampoline `_map_call` (A = mode 0 reset / 1 SELECT+A / 2 map frame; X and Y preserved; bank 5 mapped, then bank 0
restored, as `_coll_call`). `build.ps1` has one new `$rsPairs` entry (`_map_entry` in bank 5, `_map_call` in `_FIXHI`).
Callers: `_rd_reset` (mode 0), `rd_placeholder` SELECT+A edge (mode 1), `rd_placeholder` after the stick (mode 2, only
when `g_map_pend`). Zero page: none added.

## 4. Checks (one-off, not a test suite)

- Spec examples, from the dump: city 18 row `0D 0D 0C 0C 93 93 93 0E`; `$86E0 = C0`; `$8690 = 0D`; `$910E = 0E 0A 0B 09 0D 05 07 06`.
- A Python transliteration of `map_select` (BCD adc/sbc as the 6502 does) against `tests/data/atari_legs.json`
  (192 legs, every (from, dir), route_mode 0): city_to, hazard, terrain (json + 8), miles and allowance all match,
  0 mismatches.
- Phoenix (18) with down (`$0D`): city 19 El Paso, hazard 4 (construction), `$30 = $0A`, leg 426 miles, 4:16 timer.
- The `.asm` itself was **not run** (no emulator by the builder rule). The first real check is the playtest.
- Route start: the spec says route 1 starts at LA (12). The dump has zeros at `$1075` (route_start_city), so this is
  not read from the Atari; `g_3C` is set to 12 by hand.

## 5. Budgets (`roms/road_race.map`, before -> after the build)

| area | before | after | note |
|---|---|---|---|
| fixed bank free below `_ROADTAB` | 124 | **105** | +19 B of callers in `_rd_reset`, `rd_placeholder` (fixed code) |
| `_FIXHI` free to `$FFFA` | 178 | **149** | `_FIXHI` 1,096 -> 1,125 B (trampoline `_map_call`) |
| bank 0 (`_ROADINIT`) free | 71 | **91** | placeholder leg code removed (city.s) |
| bank 4 free | 1,289 | 1,289 | unchanged |
| bank 5 free (`_CODE_5`) | 8,444 | **7,662** | 8,722 used: map code + tables (497 B) |
| bank 6 | 16,384 | 16,384 | empty |
| RAM `$0300-$05FF` free | 383 | **368** | `_BSS` +15 |
| ZP | 17 real (script 19) | 17 real (script 19) | no ZP added |

ROM 131,088 bytes, unchanged size.

## 6. Cycle cost (estimate, not measured)

- Drive frames when not pending: `lda g_map_pend / beq` (5 cycles).
- Pending frame without a pick: trampoline (about 60 cycles) + `map_frame` dec/branch (about 10): about 70-100 cycles.
- Pending frame with a pick (every 8th): up to about 300 cycles (the 8-step stick search plus the hit path).
- SELECT+A: one trampoline call on the press only.
- The even-frame spare (1,330 min) can drop by about 100 cycles while pending. Pending ends at the first leg start, so
  after that only the 5-cycle gate remains. Check on Mesen only if the playtest shows slow frames.

## 7. Deferred / open

- Beep `$070D`/`$03`, status line, `race_end_check`, U.S. Tour (`$35 = $80`), leg-end miles and map marks.
- A real arrival (leg end on the road) would replace the SELECT+A stand-in.
- `tests/nes_smoke.mjs` expects the old SELECT+A placeholder (`g_3D + 1`, no hazard): it will fail. Not edited; not run.
- `_sky_leg_terr` (sky_tab.s) is no longer read; left in place.
