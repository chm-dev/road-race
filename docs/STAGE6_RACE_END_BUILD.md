# S6-2b build, steps S1-S4: tune, new game, race end, rank (2026-12-10)

Design: `docs/STAGE6_RACE_END_DESIGN.md`. Verified by host checks, live Altirra captures and Mesen state traces; **not
play-tested**. S5-S7 (standings screen, name entry, SELECT route view) are not built.

## 1. What was built

| Step | Content | Code |
|---|---|---|
| S1 | Tune counter `$A60A-$A668` (no sound): arrival and timeout tunes end the leg by themselves; the car is frozen during a tune; A on the map needs `$5C` bit 7; debug helpers removed, START inert on the map and during a tune | `race.s race_tune`, `flow.s`, `map.s map_leg_end`, `road_live.s` (`_rd_frz`) |
| S2 | Model: `map_mark_leg`, `visited_cities`, `map_scroll`, `tune_step`, `new_game`, `sub_8000_state`, `from_city`, `city_text`, `name_save` | `tools/nes_flow_model.py` |
| S3 | Route tables, new game (also the boot), Tour visited mask | `race.s race_new_game`, `race_mark` |
| S4 | `race_end_check`, game-over map, `$070D`, standings wait and rank | `race.s race_end`, `race_map_frame` |

All new code is in bank 5 except 3 loads in bank 6 (`mapscreen.s`) and the freeze flag in the fixed bank.

`_rd_frz = g_map_pend | g_5D` is taken after mode 3 and before the drive logic, so the arrival frame still runs in full.
It gates speed (with collisions and fuel burn), city, steering, dashboard inputs, roadside step and the player wheels.
This also closes the "fuel burns during a tune" item of `STAGE6_FLOW_PORT.md`.

## 2. S5 hand-over

- **Hook:** `g_screen` = 1 means "final standings due" (the Atari's `$077E` bit 7). `race.s race_map_frame` sets it once:
  game over (`$5C = 0`) and `g_msg` (`$070D`) >= `$7A`, about 120 map frames after the leg end.
- **Inputs:** `g_AE` row 0-9, or 10 (not in the table, or disqualified); `g_status` 6 = completed, 5 = disqualified;
  `g_route` 1-4; ET `g_71-g_73`; miles `g_6E-g_70`; MPH digits `g_mph0-2`; place `g_place`.
- **Today:** with `g_screen` set, `map_frame` still builds the text but takes no input (`lda g_screen / bne` in `map.s`).
  The map stays up. There is no way on except the console's RESET.
- **S5 must:** set `_map_req` and upload the standings instead of the map when `g_screen != 0`; make `map_split` return
  at once then (else it waits for sprite 0 forever); keep `tx_write` (`_map_or_oam_wait`, `_tx_dirty` 2/3) and
  `mk_update` from writing over it.
- **New game (S6, "press any key"):** set `g_newgame` = 1 (route in `g_route`). The next `map_frame` runs the new game,
  clears `g_screen` and asks for the map upload. `map_frame` does not run while SELECT is held.
- **To capture in S6:** `$14` at the first tune of a *second* game. `route_accept` restores the OS `VVBLKI` before
  `warm_start`, so the clock runs again there. Only power-on followed by START is captured (0). The port keeps `g_14`
  across a new game.
- **Records:** default tables only, from `map_rec` (miles, ET per row, bank 5); no insert in RAM (user decision 1).
- `tools/nes_flow_model.py name_save` = `sub_79DF`: 17 name bytes, then the 4 date digits packed BCD into bytes 17-18.

## 3. Live Atari results (`tools/atari_flow_trace.py` -> `tests/data/atari_flow_s62b.json`)

Arrivals, goal, ET, timeout and route number were set by poke; picks, starts and the game logic were live.

- `$14` is 0 at the first tune after power-on and START, 2 after a player tune. The NES boots `g_14` = 0.
- Tune length from `$14` = d: player `d + 283` logic frames (d = 0..127), timeout `d + 257`.
- Rank: an ET equal to row 1's record gives `$AE` = 2 (equal rows are passed), and the table page equals the model's
  insert at row 2. ET above all rows gives 10 with the completed status.
- U.S. Tour played: 25 legs, one revisit (`$36` unchanged), `$36` = `$1B` at the start and `$33` at the finish. Final map:
  FROM = last city (Miami), TO = `TOUR`, marker hidden, row 0.
- `avg_mph` blocks the game logic for a long time when the ET is tiny (about 1,000 frames for 834 miles at the first
  poked arrival). The map DLI keeps advancing `$070D` meanwhile. The default pick appears only afterwards.

## 4. Checks

| Check | Result |
|---|---|
| `python -I tools/nes_flow_model.py check` | strict mismatches 0 (new: tune 1,963 frames, tune length 7, `$070D` 932, new game 2, race end 11, Tour 25 legs, FROM 10 dumps, marks 2 dumps, name save 3) |
| `python -I tools/host_race.py` (built ROM in the host 6502) | PASS: tune 32,768, new game 400 + 400, race end 2,500, scroll 3,001, rank 2,656 + 40, captures 27 + 4 |
| `node tools/nes_race_trace.mjs` | 33 PASS / 0 FAIL |
| `nes_flow_trace.mjs` + check (unchanged scripts) | 1,014 frames, 0 mismatches |
| `host_flow` (now also runs `host_race`) | PASS |
| `host_map_screen` (traces re-run on the final ROM: map, chr, marker, text, place, mph) | PASS |
| `host_map_text` | PASS (its line `FAIL: $0000 table 141 tiles > budget 110` is the expected negative test) |
| `host_pump` | OK, 0 mismatches of 20,000 |
| `host_speed`, `host_traffic` (extra, `road_live.s` changed) | PASS |

The Mesen trace was run once over S1-S4 together, not after each step.

Changes to older checks, each because the new captures or behaviour exposed an assumption:
- Model check: `cond_*_map` dumps are left out of the FROM rule (city poked after the text was drawn), `tourfin_*` out of
  the mark count (`$36` poked); row 10 counts as disqualified only with the `I` status; a completed row 10 writes no row.
- `nes_map_screen_trace.mjs` (`text`, `marker`): pokes `g_goal` = `$FF` and `g_dfrom` / `g_dto`, else a poked FROM equal
  to the goal ends the race.
- `nes_smoke.mjs`, `nes_oam_measure.mjs`, `nes_pal_odd_probe.mjs`: the removed helpers are RAM pokes now. **Syntax
  checked only, not run.**

Smoke was not run. It was already behind (SELECT+A used to start legs), and the boot state now follows the Atari's new
game: fuel `$2A` (was `$29`), `$76` = `$24`, `$61` = 0, rng low `$78`.

Overruns: in Mesen single-step runs `_rd_overruns` rises on every driving frame, on this ROM and equally on a ROM built
from `HEAD`. Not investigated.

## 5. Budgets (`.\build.ps1`, `-ChrBank 1`)

| Area | Before | After |
|---|---|---|
| Fixed bank free below `_ROADTAB` | 39 B | 89 B |
| `_FIXHI` free | 18 B | 18 B |
| Bank 0 `_ROADINIT` free | 33 B | 33 B |
| Bank 5 free | 4,671 B | 4,148 B |
| Bank 6 free | 5,219 B | 5,212 B |
| RAM free `$0300-$05FF` | 228 B | 215 B |
| ZP free | 19 B | 19 B |

## 6. Corrections to the design doc

- **FROM at game over:** `sub_8000 $8099-$80B2` replaces FROM with the route's start city only on routes 1-3
  (`city_from == $36`). The Tour branch tests `$36 >= $34`, which 25 cities never reach (`$36` ends at `$33`): the Tour's
  FROM stays the last city (live).
- **New-game list is incomplete:** besides the bytes named, `start_pressed` sets `$74` = `$FF`, `$75` = start hour x 4,
  status line 1, `$BA`, calls `sub_7BC1`, unmarks all cities, marks the start city and calls `sub_8000`; `screen_enter`
  sets `$0A`, `$5A` = `$78`, `$76` = `$37` = `$24`, `$23` = `$2A` and makes the default pick.
- **Tables:** `$1075` / `$107A` are indexed by route 1-4 (`$1075` = `$36,$0C,$00,$06,$19`; `$107A` =
  `$19,$0B,$18,$11,$1A`). The Tour's start city 0 comes from `$A3FE`, not the table. `$35` for the Tour is `$80` after
  `warm_start` and 0 after START; only 0 counts marks (`$819C`).
- **The `$070D` wait** is about 120 frames only when `avg_mph` is shorter than that.
- `race_end_check`'s destination test (`tab_94AD[city_to] == 0`) is unreachable: only index 27 is 0 and no leg ends there.
- Confirmed as written: the `$070D` rule, the default pick, the rank rule, marker hidden by `$C6` = `$FF`, TO = city `$1A`
  on the Tour, `game_over_status`.
- Listing comment at `start_pressed`: it clears `$5F-$73`, not `$5F-$74`.

## 7. Deviations and not ported

- Sound: tunes, beeps (`$B8CB`).
- Tune frames: the Atari still runs `police_hold`, the skid decay, `tod_tick` and the collision test; the NES skips them
  (`sub_8000` / the leg start clear the results). `tod` is not run at all yet (S6-2c).
- The NES computes MPH quickly, so the long `avg_mph` pause of a tiny ET does not exist.
- `$070D`, the standings wait and the new-game request pause while SELECT is held on the map.
- SELECT+A in the middle of a tune leaves `$14` mid-count (test shortcut only).
- The destination test of `race_end_check` and the dead Tour FROM rule are not ported.

## 8. Proposed for the spec and labels (not edited)

- `$14` = OS `RTCLOK` low byte, reused as the tune step delay (reload 2 player / 7 otherwise). The OS does not advance
  it while `VVBLKI` = `$BD24` unless `vbi_chain_os` runs (standings with `$077D != 0`, `$BD75`).
- `$070D` = map status line scroll byte: `$5D` at `sub_8000` and at a changed pick, +2 when `frame_ctr & 7 == 0`, wraps
  at `$D4`; final standings wait `>= $7A`.
- `$0938` = FROM name field, `$0950` = TO name field; `$C6` = destination marker HPOS (`$FF` = hidden).
- `$36` on the Tour = `$1A` + visited cities; `$B7` bit 7 = mark / unmark mode of `map_mark_leg`.
- `sub_79DF` = save the typed name and date into the record at `($9D)`.
- `map_start_drive`: the leg starts on a trigger press that follows a released map frame (`trig_latch`).

---

# S6-2b build, steps S5-S7: standings, name entry, route view (2026-12-10)

Built, host- and Mesen-checked, **not play-tested**.

## 9. What was built

| Step | Content | Code |
|---|---|---|
| S5 | Final standings in layout B: default records in ROM, player row inserted at `$AE` (`$81BD`), completed / not ranked / disqualified; title colour = frame counter (`$BD43`); prompt blink every 16 frames (`$BD77`) | `src/nes/standings.s` (bank 6), data `gen/standings_data.s` (`tools/nes_standings_gen.py`) |
| S6 | Letter picker, date digits, "PRESS ANY KEY TO RACE AGAIN!" (release, then press), new game on the same route | `src/nes/stctl.s` (bank 5) |
| S7 | SELECT on the map: route view; Up = new game on that route, Down = next route, B = back | `stctl.s`, `map.s map_frame` |

Hooks: `mapscreen.s` `map_upload` / `map_split` / `tx_write` branch to `st_upload` / `st_colours` / `st_write` when
`g_screen != 0` (`_tx_dirty` = 2 keeps `map_or_oam_wait` calling it). No fixed-bank, `_FIXHI` or bank-0 bytes.
`g_screen`: 0 map, 1 final standings, 2 route view.

- **Screen:** `$0000` tiles 0-230 (five colour copies of 46 OS-font glyphs + the rule), NT0 + attributes, BG palettes,
  all sprites hidden, no split. All of it is rewritten by `map_upload`, so no extra restore code. Route change in the
  view = another display-off upload.
- **Vblank:** only name / date cells, the cursor and the prompt change are written during display (transfer buffer, at
  most 72 B, same gate as the map text). Title and prompt colours go through the palette shadow.
- **Prompt blink:** the Atari flips the non-blank characters between normal and inverse; here the prompt tiles use two
  colours of their own palette, which are swapped. Spaces stay unmarked, as on the Atari.

## 10. Choices to confirm in play

- **START** finishes the current field: name -> date, date -> done. It keeps the shown character if the cell was spun.
- A new name cell starts blank (Up = A, Down = hyphen); a new date cell starts at 0. No auto-repeat on held Up / Down.
- **B** is the Atari's delete (`$BD09`). After START from a short name, B on the first date digit goes to name cell 17,
  not to the end of the typed name.
- The entry screen shows both the Atari prompt (rows 22-23, as layout B) and the picker hints (rows 25-26, as P1).
- Disqualified header: `FIELD 0 YOUR TIME - DISQUALIFIED` from column 0 (the mocked spacing does not fit 32 columns).
- The cursor blinks as `$BC2C` (8 frames marked, 8 not); marked = inverse letter, a blank = solid block.
- SELECT opens the view on its release, only if it went down on the map; not after game over (standings come anyway).
- "Any key" = any pad button; SELECT counts on release.
- One game only: the route view always shows the default tables and an empty YOUR TIME.
- Route at boot: there is no boot menu; boot is route 1, the others are reached with SELECT (as the Atari's SELECT).

## 11. Not ported / deviations

- Key beeps (sound stage), disk prompts (decision), attract after "press any key" (decision 7).
- The Atari highlights the YOUR TIME value (inverse); the approved mockup draws it plain, so does the port.
- Night emphasis (`_rd_mask_top`) would also apply to these screens; not visible while the hour is fixed at 15 (S6-2c).

## 12. `$14` at a second game (open item of S1: closed)

Altirra, three runs with different waits (timeout game, key, attract, START, arrival by poke): `$14` = 0 at the first
tune. `warm_start` clears the zero page (`$A05D-$A061` -> `sub_7B8B`). The port now clears `g_14` in
`race_new_game` (before, it kept 2 or 7).

## 13. Checks

| Check | Covers |
|---|---|
| `python -I -B tools/host_standings.py` | built ROM in the host 6502 against the mockup code pixel for pixel (52 screens), colours, picker rules (300 random sequences), transfer lists, SELECT / view / held buttons |
| `node tools/nes_standings_trace.mjs` | Mesen state: all screens and inputs, map and road VRAM unchanged afterwards, no `$2006/$2007` write with rendering on outside vblank |
| `python -I -B tools/nes_standings_trace_check.py` | the 20 screenshots in `shots/standings/` against the mockup code |

Changed in `tools/nes_race_trace.mjs`, for the new behaviour: its SELECT-held helper test now opens the route view
(checked, then B); the game-over marker is checked on the map before the standings replace it; one sample is taken 2
frames later (the first pending sample landed inside `leg_end`); two check names reworded.

### Results on the final ROM (2026-12-10)

| Check | Result |
|---|---|
| `host_standings.py` | PASS: screens 52, colours 256, picker steps 16,706, entry pictures 2,216, release/press 900, SELECT/view cases, 0 bad |
| `nes_standings_trace.mjs` | 43 PASS / 0 FAIL; 0 of 596,981 PPU writes outside vblank with rendering on |
| `nes_standings_trace_check.py` | 20 screens, 0 differing pixels |
| `nes_race_trace.mjs` | 34 PASS / 0 FAIL |
| `nes_map_screen_trace.mjs` (map, chr, marker, text, place, mph) + `host_map_screen` | PASS |
| `nes_flow_trace.mjs` + check | 1,014 frames, 0 mismatches |
| `host_flow`, `host_map_text`, `host_pump` | PASS |

The `chr` mode of the map trace fails now and then with "no boot reference (reload started at frame 91)": the paused
ROM reload did not restart the frame counter (harness, before any game input). It passes on a re-run.

**Picture lag:** the cursor and the prompt blink appear a few frames after the frame counter changes (palette: next NMI;
cursor: transfer buffer behind the vblank gate, so only on every other frame at best). The periods are exact, the phase is
not the Atari's. The Mesen pixel trace therefore samples well inside each phase.

## 14. Budgets after S5-S7 (`.\build.ps1`, `-ChrBank 1`)

Fixed bank 89 B, `_FIXHI` 18 B, bank 0 33 B (all unchanged), bank 5 **3,702 B** (was 4,148), bank 6 **1,909 B** (was
5,212: tighter than the design's estimate), RAM **147 B** (was 215), ZP unchanged.

## 15. Playtest checklist for S6-2b (`roms/road_race.nes`, 2026-12-10)

1. **Finish route 1:** reset; A on the map, SELECT+A while driving, 4 times without touching the d-pad (Albuquerque,
   St. Louis, Cincinnati, New York). About 2 s after the game-over map the standings appear with you at rank 1 (the MPH
   figure looks odd: the time is tiny; this shortcut only ever gives a top rank).
2. **Name entry:** Up/Down spin, A next, B delete. Type a short name, press START, then 4 digits. Hold A through the 4th
   digit: nothing more happens until you release and press again. You land on a fresh route 1 map.
3. **START twice:** repeat 1, press START, START without typing: the prompt changes to PRESS ANY KEY.
4. **Real arrival:** reset, A, drive, press START to jump near the city, drive until you arrive. The car freezes silently
   for about 5 s, then the map appears with the next city picked; A starts it.
5. **Disqualified:** reset, A, leave the car standing about 4.5 minutes. DISQUALIFIED screen, then press a button.
6. **Route view:** tap SELECT on the map, Down 4 times (routes 2, 3, Tour, 1), then B: same pick and map, A starts.
7. **New route:** SELECT, Down 3 times, Up and keep holding: you are on the Tour from Seattle and the held Up does not
   move the pick. Repeat leaving with B held.
8. **No accidental view:** while driving hold SELECT, press A, keep SELECT held until the map shows, release: no view.
9. **Picture:** after any of these, start a leg and look for stray tiles or wrong colours on map and road. The standings
   title colour cycles from dark to bright, as on the Atari.
