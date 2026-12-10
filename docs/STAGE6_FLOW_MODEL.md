# Stage 6 step 1: flow logic model (host, 2026-12-09)

Builder output for the Stage 6 flow (`docs/STAGE6_MAP_RE.md` section 6, step 1). Model: `tools/nes_flow_model.py`.
Harness: `tools/nes_flow_host.py` (vectors and executor hook; the port check is step 2). Wrapper: `tests/host_flow.ps1`
(prints `NO NES FLOW CODE YET` and exits 0 until `src/nes/flow.s` exists). No NES code, no emulator, no git writes.

## 1. What the model covers

Each function mutates a RAM image exactly as the 6502 does. The Atari runs with D set: `dec_adc`/`dec_sbc` are the NMOS
decimal rules (self-tested on every valid BCD pair). The NES has no decimal mode: the port reproduces these bytes with
binary arithmetic plus BCD fix-up. The model is the ground truth, not the NES.

| Routine (Atari) | Model function | Notes |
|---|---|---|
| `leg_end $A66D` | `leg_end` | carry `$A2:$A3` = timer `$37:$38` (a copy; the timer is not reset); `$6E-$70` += `$F3:$F4` (BCD); player: `$3C = $3D`, `$B7` bit7, `$3E` ROR; then `avg_mph` on a copy `$A7-$AC`, MPH digits |
| `avg_mph $848F` | `avg_mph` | BCD repeated subtraction; quotient `$BD:$BE`; the wrapped remainder bytes of the last failed subtraction are kept |
| `race_end_check $B945` | `race_end_check` | route race over when `city_from == $36`; Tour over when `$36 >= $33` (`X = $1A`); destination test `tab_94AD[city_to] == 0` is also a game over; game over -> `game_over_status` (`$C6` = `$FF` from the status copy); writes `$B1`, `$CB`, TO name (`$0950`, 13 B), marker (5 B at `$CC:$CB`) |
| `game_over_status $8145` | `game_over_status` | `$5C = 0`, status 6 |
| `timer_out $A5E4` | `timer_out` | `$5C = 0`, `$5D = 1`, `$38 = 1`, `tab_7564 = $36`, status 5; the `hour_update` jump is outside |
| `sub_844D` (countdown) | `timer_tick` | one minute down (BCD), borrow to hours; the caller gates it (drive frames, `frame_ctr & $1F == 0`) |
| `set_status_line $7B76` | `set_status_line` | copies the 32-byte text of index X to `$0980`; `Y` ends `$FF` |
| `final_standings_check $B7FD` | `final_standings_check` | `$070D < $7A` -> wait (input). `$0980 == 'R'` -> copy `$0905-$090A` to `$786B`, `standings_select_route`, rank -> `$AE`, `$077E` bit7. `$0982 == 'I'` -> `standings_select_route`, copy `tab_8CF0` (12 B) to `$786B`, `$AE = 10`, `$077E` bit7 |
| rank loop `$B834-$B84C` | `standings_rank` | first row whose record ET is strictly greater than yours; equal records are passed; 10 = not in the table |
| `standings_insert_render $81BD` (shift and record) | `standings_insert` | rows `AE..8` move down one 25-byte record in one block copy (`tab_96AD[AE]` bytes); row 9 lost; record: bytes 0-18 `$80`, 19-24 = `$6E-$73` |
| `map_select_dest` leg load `$B8E7-$B92B` | `leg_miles_for`, `leg_timer_load` | miles `F3:F4` from `tab_86E1/tab_87C8[X]`; timer = `tab_87E8[X] + $A2` (minutes, BCD, wrap at 60 into the hours) and `tab_87D8[X] + $A3 (+1)` |

Not modelled (inputs or other subsystems, section 4): `sub_8000`, `field_place_tbd`, `map_select_dest` (apart from the
leg load), `map_mark_leg` (its Tour `$36` increments are a hook), `sub_83AD` (marker erase), `sub_81B3` (DL pointers),
the fire tail of `race_end_check`, the 10-row standings text render, the name entry, `hour_update`.

## 2. Validation (`python -I tools/nes_flow_model.py check`)

Reference data (local, git-ignored): 89 RAM dumps `build/state_trace_scratch/*_ram.bin` (full `$0000-$BFFF`), the live
traces `arrive.json`, `timerout.json`, `finish.json` (10-frame samples, decimal values), `tests/data/atari_standings.json`,
and the ROM image `assets/atari/extracted/road_race_entry_0000_bfff.bin` (tables and default standings pages).

**Strict checks: 0 mismatches.** Each count is a case, and the distinct-state counts (section 3) say how many independent
inputs they cover.

| Check | Cases | Mism. | Distinct inputs |
|---|---|---|---|
| BCD primitives, all valid pairs, carry 0/1 (`selftest`) | 40,000 | 0 | all |
| Tables the model reads == dump RAM (`$40B4`, index `$0E` of `tab_40A6`, excluded: RAM in some dumps) | 1,335 | 0 | 89 dumps |
| `leg_end`: carry, total, city, mode at the two leg-end transitions (arrive f1713->1723, timerout f1753->1763) | 2 | 0 | 1 (both 08:01 carry, 0 total, 834 mi) |
| `avg_mph` at the leg-end snapshots (`arrive_b`, `arrive_c`, `cl_map`): BD:BE and MPH digits | 3 | 0 | 2 |
| `race_end_check` on the 34 map dumps: `$C6`, `$CB`, `$B1`, TO text, marker bytes | 68 | 0 | 13 (route and Tour) |
| status texts: the map dumps' `$0980` line is one of the 14 table texts | 34 | 0 | 34 |
| status test: `'R'` at `$0980` only in text 6, `'I'` at `$0982` only in text 5 | 1 | 0 | table |
| default pages in the image == `atari_standings.json` (routes 1-4) | 4 | 0 | 4 |
| `standings_rank` vs dump `$AE` (dumps with the standings flag) | 17 | 0 | 3 (route 1 rank 0; route 1 disq; route 4 rank 0) |
| `standings_insert` vs dump page, outside the new name/date | 17 | 0 | 2 (routes 1, 4) |
| `$786B` block == `$0905-$090A` (completed) / `tab_8CF0` (disqualified) | 17 + 4 | 0 | as above |
| disqualified runs: page unchanged | 2 | 0 | 1 |
| leg miles: every dump's `$F3:$F4` is one of the 16 table entries (or 0000) | 89 | 0 | 8 values |
| leg timer load at the two pick transitions (arrive 995 mi: 17:58; finish 310 mi: 11:07) | 2 | 0 | 2 |
| `final_standings_check` at the first `finish.json` sample with `$070D >= $7A` and `$0980 = 'R'` (f1913): completed, row 0, trace `$AE` 0 | 1 | 0 | 1 |
| `timer_out` post-state (`$5C`, `$38`, `tab_7564`, status 5) on the 3 timeout dumps (one run) | 3 | 0 | 1 run |
| countdown: minutes lost per sample window vs 32-frame ticks (bounds) | 59 | 0 | 3 traces |

Info rows (not strict, explained):
- `race_end_check` game-over flag vs dump `$5C`: 6 of 34 differ. `opt_*` (4 dumps: OPTION calls `game_over_status`,
  `$A4E7`) and `timerout_b/c` (`$5C = 0` from `timer_out`) end the game without the race test. The other 28 agree.
- `avg_mph` vs dump `$BD:$BE` over all 89 dumps: 85 differ. `$BD:$BE` is the last `avg_mph` of any caller (dashboard
  `$7ADA`, standings `$8599` with other inputs); e.g. `clk_*` dumps keep `2018` with miles 0. Only the leg-end snapshots
  are strict.
- New row name/date: 3 name-entry dumps hold the typed name (input), the model writes `$80`.

## 3. Coverage (what is really checked)

- **`race_end_check`**: 13 distinct (route_mode, from, to, goal, over) tuples over the 34 map dumps, incl. 2 Tour states
  (goal 27: no race end; goal 51: over). Not exercised: the destination test `tab_94AD == 0` (`tab_94AD[27]` is the only
  zero entry and no dump has that destination).
- **`leg_end`**: one distinct state (the 834-mile leg, both traces). The carry of a non-zero hour (08) is seen; the
  minute-carry into the hours in `leg_end` is not (no total with minutes near 99).
- **`avg_mph`**: 2 leg-end states (834 mi with ET 19 and 21 min). Divisor 0 is not reachable (ET is at least 0:01 at a
  leg end); the model returns `None` there (the 6502 loops forever).
- **Rank and insert**: 3 distinct states (completed route 1 rank 0; completed route 4 rank 0; disqualified route 1).
  No rank above 0 is seen in the data; the tie rule ("equal records are passed") is from the listing only.
- **Countdown**: bounds only, on 10-frame samples. The exact gate (`frame_ctr & $1F == 0`) is not checked. The hour
  borrow (`$37` 00 -> 59 with `$38` - 1) is not seen in any trace.
- **Leg load**: 2 pick transitions (arrive, finish); the table check covers 7 distinct non-zero leg-miles values from the
  dumps (plus 0000) against the 16 entries.

## 4. Settled points

- **Status-test offsets.** `$0980 == $32` ('R', completed) and `$0982 == $29` ('I', disqualified). Text 6 is `RACE
  COMPLETED: CONGRATULATIONS!` at `$0980`. Text 5 is ` DISQUALIFIED: TIME HAS RUN OUT` (one leading space): `D` at
  `$0981`, `I` at `$0982`. Live evidence: `finish.json` after the race end has `$0980` = 50 (`$32`, 'R') and `$0982` = 35
  (`$23`, 'C'); the default map line has `$0982` = 46 (`$2E`, 'N', text 0 with two leading spaces); `timerout_b` has
  `$0981` = `$24` ('D'), `$0982` = `$29` ('I'). Only texts 5 and 6 satisfy the two tests (checked). Port the test as written.
- **Status index 7** points into RAM (`$1000`) and is never selected (the table entry is not text). The port must not
  table it.
- **Does the timer run on the map?** No. `finish.json`: `$37:$38` constant from f1723 (`08:01`) to f1783, then one jump
  to `11:07` at f1783-1793 (the pick), constant to f1953. `arrive.json`: `$37:$38` constant from f1753 (`17:58`) to the
  end of the trace (f3123). The countdown runs only on driving frames.
- **The timer load happens at the pick, not at the leg start.** Pick (map, `$3D` changes): the timer becomes
  `carry + allowance[X]`. Arrive: `08:01 + 9:57 = 17:58` (995 mi, X = 15). Finish: `08:01 + 3:06 = 11:07` (310 mi, X = 2).
  The listing: `map_select_dest` `$B8E7-$B92B` (`STA timer_lo` at `$B922`, `STA timer_hi` at `$B929`), tables
  `tab_87E8` (minutes) and `tab_87D8` (hours) at `$87E8` / `$87D8`, carries `$A2` / `$A3`.
- **Leg end does not reset the timer**: `$A2:$A3` is a copy of `$37:$38` (08:01 at arrival, both traces).
- **Timeout:** `timer_out` sets `$38 = 1`; the timer then reads `0:00` with `$38 = 1` (both traces).
- **Leg 1 start** is `08:20` (`finish.json` f405: `$37` = 32, `$38` = 8), which is table entry X = 12 (`tab_87E8` `$20`,
  `tab_87D8` `$08`). `docs/ATARI_RE_SPEC.md` line 215 says `8:09` for 834 miles: that number is wrong (not edited here).
- **Race end (route):** `city_from == $36` at a leg end (route 1 goal `$0B`, New York, `finish_b`).
- **Standings:** rank 0 for ET `0:19` on route 1 and route 4 (`finish_b`, `tourfin_standings`), insert shifts 9 rows,
  row 9 lost, `$786B` gets the completed block (6 B from `$0905`).

## 5. Inputs the NES port must supply

1. `$37:$38` timer (the pick load, section 4); `$A2:$A3` carry at the leg end.
2. `$F3:$F4` leg miles of the leg being driven (from the pick, table `X`).
3. `$71:$73` elapsed time (BCD), `$6E:$70` total miles (BCD).
4. `$35` route_mode, `$36` route_goal (Tour: the count of newly marked map elements from `map_mark_leg`, a hook),
   `$3C`/`$3D` city_from/city_to, `$3E` bit7 (map), `$5C` player flag.
5. `$B2` = `$88` and `$CC` = `$0E` on the map (constant in all 34 map dumps; the name and marker pointers).
6. `$070D` message timer (Stage 7; the final standings wait is `>= $7A`).
7. Route `$7519` = 1-4.
8. `frame_ctr` (`$02`) for the countdown gate and the drive/map split.
9. Standings default pages (ROM, 1,000 B) and the name/date typed for the new row (name entry).
10. ROM tables: `tab_94AD`, `tab_9516`, `city_name_lo`, `tab_9328`, `tab_92AD/92BB`, `tab_86E1`, `tab_87C8`,
    `tab_87D8`, `tab_87E8`, `tab_8CF0`, `tab_40A6`, `tab_96AD`, `standings_date_ofs`.

## 6. Open items

- **Timer allowance, the call site.** The load is in `map_select_dest` (section 4). Still to read: which destination
  index `X` the stick/route code produces (the `AND #$0F` at `$B8E9` takes `$A8`). Not needed for the model (X is the input).
- **`$BD:$BE` from other callers** (section 2 info row). The formula is strict only at the leg end.
- **Countdown phase and hour borrow**: checked by bounds only (section 3).
- **Rank and flag timing.** `finish.json` shows `$AE = 0` at f1913 and `$077E` bit7 only at f1953. The model sets both in
  one call; 10-frame sampling may hide the gap. The port should set both together.
- **Untested branches**: `tab_94AD == 0`, the hour borrow, rank > 0 and the tie rule, `avg_mph` divisor 0.
- **Tour `$36`**: `map_mark_leg` increments it (static); the two Tour dumps match the over rule, the count is a hook.
- **`sub_8000`, `field_place_tbd`, `map_select_dest`** (except the leg load): not modelled; the traces show no other
  change to `$3C`, `$3D`, `$36` at the leg end, so they are assumed quiet for these inputs.

## 7. Harness status (step 2 prerequisite)

`tools/nes_flow_host.py` generates seeded valid-BCD vectors for the nine routines (`ROUTINES`, Atari entry points) and runs
the model on them (300 vectors each with `--fuzz 300`). The executor hook is not implemented: the 6502 interpreter in
`tools/atari_traffic_model.py` (`Cpu`) asserts D clear, so the Atari decimal code cannot run there. Until an executor
with decimal mode exists, every routine is **model-only**: its ground truth is the dumps and traces above, not the 6502
code. Step 2 needs either decimal mode in an executor (change in a shared tool, to ask first) or a port diff against the
model on the dumps. The NES port check looks up its symbols in `roms/road_race.noi` (`noi_symbols`).

## 8. Next steps (step 2)

Port `leg_end`, `race_end_check` (with the game-over paths), `timer_out`, the countdown and `final_standings_check` /
`standings_insert` as NES code in `src/nes/flow.s` (own function per routine; `avg_mph` and the BCD carries as binary +
fix-up). Then `tools/nes_flow_host.py` runs the port against this model routine by routine (once an executor exists), and
`tools/nes_flow_model.py check` is run again.
