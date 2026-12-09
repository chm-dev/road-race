# Stage 5 step 5: RE spec for fuel, police rest, tod and leg arrival

Spec only (2026-12-08). Nothing here is modelled or ported yet. Order follows the task: (a) fuel/pump, (b) police
rest, (c) hour/tod, (d) arrival. Section 6 lists the proposed order, section 7 the questions for the user.

**Tags.** **[S]** static, from the listing `docs/atari_disasm_a000_bfff.txt` (and `_8000_9fff` for tables).
**[L]** live-verified: the trace file is named. Files in `build/state_trace_scratch/` are local (git-ignored). Where
an [L] comes from an earlier spec and was not re-read for this doc, the spec section is named "(per 5x)".
**[?]** unknown or not checked. **NES:** `N` not ported, `Ph` placeholder, `P` ported (file given).
Cycle figures are instruction counts times the 6502 timing of the listing, not measured: marked [?].

## 0. Corrections and new facts

- **`$32` writer (task 1, live-verified).** Not the leg start. It is `$B8D8 STA road_hazard` in `map_select_dest`
  ($B8A7): every map frame in which the stick matches a direction, `$32 = (leg row byte at ($B3),Y) >> 5`, where `$B3`
  = `city_leg_row[city_from]` and `Y` = the matched direction index (0-7). Leg start (`map_start_drive`, $B9B8) only
  uses the stored value. Trace: `build/state_trace_scratch/re32_writer.json` (one write breakpoint on `$32`, `$B8D8`
  and `$B9B8`). Construction leg Phoenix -> El Paso: `Y = 4` (down), row byte `$93`, `$32 = 4`, first write at frame
  25 (`frame_ctr`), rewritten each frame the stick stays down, no other writer in the run (watch hits only at `$B8DA`),
  leg start `$B9B8` at `frame_ctr` 92 with `$32 = 4`, and no write during 240 driving frames. [S][L]
  - `$3C`/`$B3` were poked to city `$12` and row `$90`. `$B3 = $90` equals `city_leg_row[$12]` in the live table, so the
    pointer is the natural one; only the origin city was poked. [L]
- **NES:** `$32` is never written in `src/nes/` (grep: only reads and the `g_32` definition). The leg row table is not
  ported; `_rd_leg_state` (`src/nes/city.s` ~341) is a placeholder that picks the next city and terrain only. The hazard
  legs can only be reached by writing `g_32` by hand (test helpers; not checked file by file). This is missing game
  logic, not just a test gap. [S] `N`
- **Pump entry `$B3CA`** is labelled "not reached live yet" in `docs/atari_labels.json`. It was reached: see 2.6. [L]
- **Hour/tod** is spec 5c in `docs/ATARI_RE_SPEC.md` (5j is the dashboard). 
- **BUGS&FEATS "fuel drains while stopped (not on Atari)"**: the user's play check agrees with the note; the listing and the
  idle trace (2.4) burn at standstill. Open (7.1).
- **"120-140 mph" is not a threshold** of the Atari code (3.7). [S]

## 1. Shared state and cadence

| item | address | role (source) |
|---|---|---|
| frame counter | `$02` `frame_ctr` | incremented by the VBI; every `/N` gate below uses it [S] |
| player game | `$5C` bit7 | `$FF` game, `$00` attract/game over; fuel burn and tod use it [S] |
| tune | `$5D` `tune_step` | 0 none; arrival sets 1; the tune counts up to `$60` (player), then 0 [S] |
| speed | `$5F` | mph = 2 x `$5F` (dash mph digits; `$45` = 138 mph, per 5f) [S][L] |
| gear / car state | `$1F` / `$1B` | `$1B` bit6 dead and coasting, bit7 stopped and pushing [S] |
| fuel | `$23` (`$2A` full) / `$1D` sub-counter | [S] |
| pump / station flags | `$20` | bit7 GAS sign due, bit6 at the pump, bit5 filled here, bit0 side [S] |
| radar | `$17` | bit7 radar on, bit6 police car on screen, bit0 no more radar this leg [S] |
| police stop | `$15` | bit7 pulled over, bit6 contact (`$C0`), `$80` alongside [S] |
| radar timer | `$16` | police-car countdown, and the hold counter while pulled over [S] |
| police slot 1 | `$63` | road-object slot 1 (`$62-$68` array), not a timer; non-zero while the police object is in slot 1; hold needs it [S] (corrected 2026-12-09, see `STAGE5_POLICE_REST.md`) |
| over-rev | `$19` | bit7 engine blown [S] |
| tod | `$75`, `$74` `tod_sub`, `$18` `tod_div4`, hour `$79` | section 4 [S] |
| miles to go | `$3A:$39` BCD x10; `$6C` sub-tenth | section 5 [S] |
| ET clock | `$38:$37` dashboard timer | 1 game minute per 32 frames (5b) [S] |

**Frame gates (all [S]).** Fuel burn: `frame_ctr & $1F == 0`. Timer tick (sub_844D): same. Police countdown
(`$ACCD`): every driving frame. `$AC77` police hold: `$15` bit7 and `$63 != 0`; then `$16` +1 when `frame_ctr & 3 == 0`
(`$C0`) or `& 1 == 0` (`$80`). Car dead / skid tail (`$A580`): `frame_ctr & 7`. Tod: every 4 frames by `$18`.
Hour: every driving frame. Distance: every driving frame with `speed != 0` and player game. None of these tests the
odd/even parity of the road geometry, so they are per frame, not per road parity.

**Per-frame order (listing, driving frame):** steer `$AADC-$AC74` -> police hold `$AC77-$ACDB` (includes the radar
countdown and release) -> `$ACDD` object count -> `$ACED` hour_update -> `$ACF9` curve gate (returns if `$5D != 0`) ->
`$AD21` objects. The distance step is `$AA04-$AA55`, inside the city/arrival block `$A9D7-$AAD9`.

**Cycle estimates [?]** (instructions counted from the listing, not measured): fuel burn `$A92D-$A95D` about 25 instructions
(about 90 cycles) every 32 frames; distance `$AA04-$AA55` about 45 instructions (about 180 cycles) on driving frames with
speed != 0; tod tick `$A5BF` about 10 instructions per frame (more on each 4th frame); hour_update about 8 instructions;
police hold about 15 instructions per frame while held. All are far below the odd-frame peak in the OAM memo, so the
cadence matters more than the cost.

## 2. (a) Fuel, engine, pushing and gas station

### 2.1 Fuel burn `fuel_burn $A92D` [S]
Every 32 frames: skip if at the pump (`$20` bit6, `BVS`) or pushing (`$1B` bit7, `BMI`). `$AC` (rpm, shared scratch)
is capped at `$40` (`CMP #$41`), then `$AC = $54 - $AC`, and `$1D -= $AC`. On borrow (`BCS` not taken), `$23 -= 1`
unless `$23 = 0` or `$17` bit6 is set (police car on screen). `$1D` keeps falling while the police car is shown.
- The listing at `$A92D` has **no** `$5C` (player game) test. The 5a spec and `src/nes/dash.s:150` both add one.
  This makes no difference in play but must be decided when porting. [S][?]
- NES: `P` (`src/nes/dash.s:149-178`, the same gates; `$17` bit6 at dash.s:175).

### 2.2 Gauge and low fuel `$A95F` [S]
Low-fuel glyph flashes below 8 (`frame_ctr & 8`), LOW FUEL message below 9 (`$BF5F`, the message table is in 5a).
NES: the gauge is a sprite marker (D26); the low-fuel glyph is not drawn (`_ds_v_lowfuel` kept, dash.s:90). `P` for
the marker, `N` for the glyph (accepted by the user in D26).

### 2.3 Over-rev, engine blown, dead car `$A8CA`, `$A580` [S]
- `overrev_check $A8CA`: `$19 += 1` per frame while rpm high (`$AC` < `#$1B` immediate), trigger down and gear < 3,
  else `$19 = 0`; at `$80` the engine is blown (beep `$8F`). NES: `P` (dash.s:98).
- `car_dead_check $A580`: `fuel == 0` or `$19` bit7: while moving `$1B |= $40` and speed -1 every 16 frames; at 0 mph
  `gear = 0`, `$1B = ($1B & ~$40) | $80` (push state). NES: `P` (`src/nes/speed.s:9`, `:67-80`).
- Live: `blown_pump.json` [L]: `$19` rises 1 per frame after the blow (10 per 10-frame sample, 5 -> 75), then the repair path.

### 2.4 Pushing `push_car $7B50` [S]
Pushing (`$1B` bit7): speed -1 when `frame_ctr & $1F == 0`; each new trigger press edge (`$1C`) gives speed +1 below
`#$10`; release clears `$1C` and sets gear 0. Live: `oog_push.json` [L] (per 5a: 4-frame taps +1 each, cap `$10`).
NES: push state not checked for this doc [?].

**Fuel while stopped: trace result (2026-12-08), conflict still open.** Controlled trace
`build/state_trace_scratch/idle_standstill.json` (1,300 frames: leg start, then no input; `$5F` = 0, `$1B` = 0,
`$20` = 0, `$17` = 0, `$5C` = `$FF`, gear 0 throughout). `$1D` falls on exactly the 32-frame grid (41 events, all with
`frame_ctr & $1F = 0`, none off it), 20 per event (`$54 - $40`), and `$23` goes 41 -> 38. So the Atari burns fuel at
standstill in this state. The listing agrees: no test removes the burn for speed 0; the only gates are `$5C` bit7
(`$A929`), `$20` bit6, `$1B` bit7 (pushing) and the 32-frame grid. `$AC` is not a standstill-specific value: the code
overwrites it with `$54 - $AC` on every burn, so it does not stop the burn. The earlier `fuel_survey.json` drain
(`$1D` -20 per sample, speed 0) is the same effect and is not wrong. The user's play check (no drain while stopped)
therefore does not match this state. The state the user stopped in is not yet identified (7.1, 9.3). [S][L]

**Braked stop (second trace, `build/state_trace_scratch/brake_stop.json`, 2026-12-08).** Throttle with up-shifts for
300 frames, then stick down (trigger up) until `$5F` = 0, then no input for 1,100 frames. Caveat: the car only reached
`$5F` = 17 (34 mph), not the 60-80 mph asked for. The stop result below holds for this speed, not for 60-80 mph.
Speed 0 at frame_ctr 74 (row 317; `$5F` 13 -> 5 -> 0 in about 17 frames, gear 0 at the stop). The first `$1D` event
after the stop is at frame_ctr 96 (22 frames later, on the 32-frame grid): `$1D` 62 -> 42, `$23` 40. Then 34 fuel
sub-counter events while stopped, `$23` 40 -> 37 by the end. So **`$1D` does fall after a braked stop**, the same as
the idle trace. The bytes `$1B` (0), `$1F` (0), `$19` (0), `$1C` (0), `$69` (0), `$11` (0) are the same after the stop as
in the idle trace; `$AC` is a scratch value in both (it differs between samples, as before). Nothing in these bytes
explains a difference, so the drain on a braked stop is the same mechanism (`fuel_burn $A92D`, gates in 2.1). [S][L]

### 2.5 Gas station: due, spawn, entry, pump, fill
| step | routine | listing | NES |
|---|---|---|---|
| gas sign due: `$20` bit7 when the tens digit of `$3A` changes; or 3 units changes while pushing (`$1A`) | `gas_due_check $AA56-$AA7A` | [S] | `P` (`src/nes/city.s` `gas_due_check`; hi nibble of `$3A` = every 100 miles, see `docs/STAGE5_GAS_PORT.md`) |
| station spawn: next roadside object becomes `$21 = 2`, side flipped (`$20` bit0 -> `$7B` bit7) | `$B280-$B2EC` (roadside_pick) | [S] | `P` (`src/nes/traffic.s:546-579`) |
| station entry: speed < `$15`, `$25` bit7, side test, `$49` range: speed/gear/`$1B`/`$1A` = 0, `$20 |= $40` | `pump_entry $B3CA` | [S] | `Y` `src/nes/pump.s` (mode 1, after the placement; `road_live.s`) |
| pump fill: every 8 frames; blown engine repaired first (beep `$FF`); fuel +1 per beep end up to `$29`; then `$20 = ($20 & ~$40) | $20`, `$19 = 0` | `pump_fill $A992` | [S] | `Y` `src/nes/pump.s` (mode 0, with the beep count `$BDCD`; `road_live.s` after `_ds_every`) |
| SELECT+START placeholder: `$19 = 0`, `$1B = 0`, refill to `$29` only when fuel is 0 | - | - | removed (Stage 5 step 5 part 2: the faithful input is the entry; `docs/STAGE5_PUMP_PORT.md`) |

### 2.6 Live evidence for the pump
`pump_right2.json` [L], Atari trace, the car driven into the station:
- f3464: `$20 = $41` (bit6 set, bit0 side), `$5F = 0`, `$1B = $80` (pushing), `$23 = 0`.
- f3468: `$1B = 0`, `$23 = 1`. Entry cleared the push state, as `pump_entry` says.
- f3468 -> f3794: `$23` 1 -> 41 (`$29`), +1 roughly every 8 frames (samples 8-10 frames apart). At f3794 `$20 = $21`
  (bit6 cleared, bit5 set): the fill end. Fire then drives off. [L]
- `blown_pump.json` [L]: blown engine, pump repair, `$19` drops to 0 in the fill.

**Pump input.** The Atari uses the trigger while pushing (`$1C` edge) for push, and entering the station is automatic
(`pump_entry`). Nothing in the listing needs a separate pump button. The SELECT+START placeholder is therefore a test
helper, not the faithful input (section 7). [S]

## 3. (b) Police rest timing

### 3.1 Radar and countdown `radar_trigger $AE2D`, `$ACCD-$ACDB` [S]
- Radar starts in the spawn code (`$AE2D`): `$17 |= $81`, `$16 = $FF`, when `$32 = 0`, no radar yet, `$30 < $0D`,
  fuel >= 5, speed >= `$76`, no other road object (`$C2 = 0`). NES: `P` (traffic.s `_tr_objects`; `$32` is the NES
  input, section 0).
- Countdown `$16` -1 per driving frame while the radar is on (`$17` bit7). It runs only when player game, `$5D = 0`,
  fuel != 0 and `$1B = 0`. Otherwise `$17 &= $3F` (police car off). [S]
- At `$16 = 0` with `$17` bit7: `$17 |= $40`, the police car object (`$62 = $1E/$1F`) is drawn. [S]
- Live: 5f "`$16` `$FF -> 0` in ~255 frames" [L] (per 5f; not re-read here).
- NES: `P` (the `$AC77-$ACDB` block is in traffic.s, header line 10).

### 3.2 Police alongside (the pull-over) `police_alongside $AD51` [S]
Conditions, in order: `$1B` bit6 and bit7 clear (not dead, not pushing); speed in `[$23, $77]`, i.e. `$23 <= $5F < $78`;
radar `$17 & $FE` non-zero (bit7 or bit6). Then `$15 |= $80`, the VBI police lights patch `$BDB6 = $B8`. Otherwise
`$17 = 1` (chase over, no more radar this leg). If speed >= `$78` or < `$23` the chase ends the same way. [S]
- Live: `re_traffic_police.json.gz` [L] per BUGS&FEATS: radar f728, stop f1032, speed 0 ~f1120 (brake), release f1665.
- NES: `P` (`police_alongside` in traffic.s).

### 3.3 Contact `$A353` [S]
`$15 |= $C0`, `$A9 = $10`, VBI patch `$B8`, "OK, WISE GUY!!" message. Live: `police.json` [L] `$15 = $C0` at f2373 with
`$17 = $C1`, `$16 = 2`. NES: `P` (`$A340-$A3A4` in traffic.s, per the header).

### 3.4 Hold `police_hold $AC77` [S]
While `$15` bit7 and `$63 != 0`: `speed = gear = traffic_speed = 0`; `$16` +1 every 4 frames with `$C0` (contact), or
every 2 frames with `$80` (alongside). Live: `police.json` [L]: `$16` 2 -> 239 in 950 frames (3323 - 2373), i.e. 1 per 4
frames. The `$80` case: 509 frames from the first increment to release (verified, `STAGE5_POLICE_REST.md`). The BUGS&FEATS note for `re_traffic_police.json.gz` gives speed 0 at ~f1120 (brake) and
release at f1665 (525 frames), close to the 510 predicted [L per BUGS&FEATS].

### 3.5 Release `$ACA1-$ACB1` [S]
At the frame `$16 = $FF` (checked before the increment): `$16 = 0`, `$15 = 0`, `$17 = 1` (no more radar this leg),
`$11 = 5` (input held 5 frames), `$76 = $3A`. From the first increment to release: 254 x 4 + 1 = 1,017 frames (`$C0`, verified)
or 510 frames (`$80`), plus one frame. Live release seen in `re_traffic_police.json.gz` [L] (per BUGS); no full
`$C0` hold is in the local traces ([?]). NES: `P` (traffic.s header: the whole `$AC77-$ACDB` block, byte-exact on host).

### 3.6 Fuel during the hold [S]
The burn runs (not pushing, not at the pump), `$1D` falls; `$23` does not fall while `$17` bit6 is set (police car
shown, `$A959`). NES: `P` (`dash.s:175`).

### 3.7 The "120-140 mph" pull-over [S]
No threshold at 120-140 mph exists. The alongside window is speed `$23`-`$77`, i.e. 35-119 units = 70-238 mph (mph = 2 x
`$5F`). 120-140 mph is inside it, so a pull-over there is the normal case once the police car comes alongside. The
symptoms in BUGS&FEATS (brakes, no shifting, recovery later) are the hold (`speed = gear = 0` every frame, 3.4).
The police car is drawn in play (user check; the NES sets its attribute at `src/nes/traffic.s:325`), so the pull-over is
not a sprite question. The hold and the pull-over match the listing (3.4, 3.5).

## 4. (c) hour_update and tod

### 4.1 Tod tick `tod_tick $A5BF-$A601` [S]
Every driving frame (the `$A5AD` tail; the skid part only runs on `frame_ctr & 7 == 0`). `$18` (tod_div4) counts 3..0, so
`tod_sub $74` drops by 1 every 4 frames. When `tod_sub` wraps (256 steps = 1,024 frames), `tod $75` drops by 1. If
`tod & $3F == 0` it becomes `$3F`; if `tod & $3F == $24` it jumps down by `$0C` (skips `$23-$18`). Live: `clock1.json` [L]:
`$75` 60 -> 59 at f1902 and 59 -> 58 at f2926, exactly 1,024 frames apart; `$74` returns to 243 after 256 steps.
NES: `N` (no `$74`/`$18` code in `src/nes/`; `$75` is read as a fixed value at `src/nes/traffic.s:264`).

### 4.2 Hour `hour_update $ACED` [S]
Every driving frame: `$79 = (tod >> 2) & $0F`, then `$C2 = number of active road objects` (the `$ACE3` loop is in
rd_curve). Also reached from `timer_out` (`$A5F6`). Live: `clock1.json` [L]: `$75` 60 -> 59 gives `$79` 15 -> 14.
NES: `Ph`: `$79` is set by SELECT+left/right (`src/nes/road_live.s:266-288`), and hour_update is not carried over
(`road_live.s:593`).

Consumers of `$79` [S] (5c, 5f): sky `tab_9211[$79]`, ground `tab_90FE[$79]` (`$42`), night when `$79` 3-8, traffic speed
(`tab_967B[$79]`), roadside (no type 0 at night). The NES uses `$79` for the colours already (road_live.s:722), so the
only missing part is the value.

### 4.3 Start, OPTION and the cycle [per 5c]
START: `tod = $79 * 4`, `$74 = $FF` (only START writes tod). OPTION: `$79 = ($79 - 1) & $0F`, leg reset. A full day of
driving is 52 steps x 1,024 = 53,248 frames (14.8 min). Hours 8, 7, 6 are reachable only as a start hour. (per 5c, the
numbers are consistent with `clock1.json`.)

### 4.4 Open for tod [?]
- Whether tod ticks on tune frames and on the attract demo. The listing says yes (the tick is before the `$5D` gate);
  5c says "also the attract demo". [S][?]
- The dashboard clock on the map does not move; the dial shows the hour of the last leg start (5c). [S][L per 5c]

## 5. (d) Leg arrival

### 5.1 Distance step `$AA04-$AA55` [S]
Driving frames with `speed != 0` and player game: `$6C` (sub-tenth, BCD) gets `tab_9173[idx]` added, where
`idx = (speed - $60 if speed >= $60, else speed) >> 2` and `Y = 1` for speed >= `$60`. A carry from `$6C` adds one more to
`Y`, and `$3A:$39 -= Y` (BCD; floor at 0). Table `$9173` starts `02 06 10 13 16 21 26 31 35 39 44 47 53 58 63 67` [S]. NES:
`P` (`src/nes/dash.s:279-312`, `_ds_distance`; the NES port is the reference).
- **Check before porting:** `arrive.json` [L] shows `$3A:$39` 146 -> 137 -> 135 over 10-frame samples at `$5F` = 25-26.
  My reading of the index gives about 0.26 tenths per frame at that speed, which does not match. Either the index or the
  unit of `$6C` is misread. Resolve against the NES port and the trace; not settled here. [?]

### 5.2 Arrival `$A9FB-$AAD9` [S]
Each frame `$3A:$39 == 0` -> `JMP arrival` (`$AA01`): `$6C = $90`, `$5D = 1` (tune), `skyline_rows`. Live: `arrive.json`
[L]: f1433 `$39 = 0`, `$3A = 0`, `$6C = $90` (144), `$5D = 1`, at speed 27.
NES: `P` (`src/nes/city.s:73-77`: `$6C = $90`, tune 1; the tune itself is not played).

### 5.3 The world stops during the tune [S][L]
- **Road:** the curve gate `$ACF9`: `LDA $5D; BEQ curve_dist_step; RTS`. While `$5D != 0` the curve step, `$60`, `$61` and
  the band/spawn code after it (`$AD21`) do not run. NES: `P` (`road_live.s` rd_curve "returns while `$5D != 0`"; city.s:76-77).
- **Police path:** the tune's own tail is `JMP police_hold` (`$A666`), so the hold code runs while the tune plays
  (static, no speed change because `police_stop` is 0). [S]
- **Speed:** unchanged during the tune: `arrive.json` `$5F` = 27 on all samples f1433-f1473 (dash mph constant). [L]
- **Tune length:** `$5D` 1 -> 5 -> 8 -> 11 -> 15 per 10-frame sample (about one step per 3.3 frames); ends at about f1713
  (280 samples), matching "about 290 frames" in 5b. [L]
- **Not sampled:** `$60`/`$61` (road position) during the tune. Needed to prove the road is frozen, not only the gate. [?]

### 5.4 Tune end and leg end `leg_end $A66D` [S][L per 5b]
Tune end: `$5D` = 0 when the step counter reaches the limit (`$60` player, `$22` attract) at `$A629`. The next frame goes to
`leg_end`: timer `$38:$37` -> carry `$A3:$A2`; leg miles `$F3:$F4` added to total `$6E-$70` (also after a timeout);
player game: `city_from = city_to`; `SEC/ROR $3E` (map). NES: `N` (the map step; it also needs the map leg row, section 0).
Timeout path `timer_out $A5E4`: `$5C = 0`, tune with SORRY, status line 5, then hour_update: `N`.

## 6. Ported vs placeholder (summary)

| item | status | NES file |
|---|---|---|
| `$32` writer (map leg row) | N | (missing; `city.s` `_rd_leg_state` placeholder) |
| fuel burn, gauge, marker | P | `dash.s:149-178`, `:223-249` |
| gas sign due `$AA56` | N | `city.s:94` |
| station spawn consumer `$B280` | P | `traffic.s:546-579` |
| station entry `$B3CA`, pump fill `$A992` | N | - |
| SELECT+START placeholder | removed (pump ported) | was `road_live.s:317-327` |
| over-rev, car dead | P | `dash.s:98`, `speed.s:9/67` |
| radar trigger, countdown, alongside, contact, hold, release | P | `traffic.s` (header lines 10-12) |
| tod tick `$A5BF` | N | - (`$75` fixed value at `traffic.s:264`) |
| hour_update `$ACED` | Ph | SELECT+left/right, `road_live.s:266-288` |
| distance `$AA20` | P | `dash.s:279-312` |
| arrival (`$6C`, tune flag) | P | `city.s:73-77` (tune not played) |
| tune, WELCOME/SORRY, leg end, timeout | N | - |

## 7. Missing evidence

1. DONE (traces, 2.4): the Atari burns at standstill in gear 0 (idle trace) and after a braked stop from 34 mph (brake_stop). The conflict with your play
   check is open: identify the state you stopped in (7.1 / 9.3). A second trace after braking from speed to 0 would
   test whether a driven stop differs (one trace per session).
2. A full `$C0` hold (1,020 frames) to confirm the release frame (3.5) and whether the radar light `$17` changes on it.
3. The distance index (5.1): one trace at two fixed speeds, sampled every frame.
4. `$60`/`$61` during the arrival tune (5.3).
5. The tod value after OPTION and START on a route other than route 1 (4.3, per 5c only).
6. (Police car drawn in play: no sprite question; see 3.7.)

## 8. Proposed order (RE order, then port order)

1. Resolve the fuel-while-stopped conflict (7.1) and the distance index (7.3): both are small, both affect the existing
   NES port. No new code.
2. Gas station: port `gas_due_check $AA56`, `pump_entry $B3CA` and `pump_fill $A992` (asm or C, cold path), then retire
   the SELECT+START placeholder once the pump input is chosen (question 2). Live reference: `pump_right2.json`.
3. Police rest: the NES matches the listing and the police car is drawn in play. Only the full `$C0` hold (7.2) needs a
   trace.
4. Tod: port `tod_tick $A5BF` and `hour_update $ACED`, then drop the `$79` SELECT placeholder. Needs the `clock1.json`
   checks (already live) and the OPTION/START check (7.5).
5. Arrival: the road freeze is already in the NES. Port the tune and the leg end after the map step (5b, 5g), which is
   its own RE. The `$60`/`$61` sample (7.4) confirms the freeze before that.

## 9. Open questions for the user

1. **Police car sprite.** Resolved by the user's play check: the police car is drawn. No question.
2. **Pump input.** The Atari pumps with the trigger while pushing (`$1C` edge), with no separate button. Use the trigger
   (faithful, no placeholder), or keep SELECT+START for the pump?
3. **Fuel while stopped.** The idle trace (2.4) burns on the Atari; your play check does not. Which state did you stop in
   (after braking from speed? in gear? on the police hold? pump?) Name it and I will trace that state, one trace.
4. **Tune on arrival.** Port the tune (WELCOME, the sound) with step 5, or leave it silent until the sound stage?
5. **Hour before the map.** Keep the SELECT+left/right hour until the map/OPTION step, or port `tod` now and let START
   set it?

Skipped steps: no Python model, no asm port, no NES build, no playtest (as the task asked). The map leg-row RE (`$8600`
table) was only checked as far as `$32` needs; the leg-end and map sections are not specified here.

## 10. Port scope: map destination write ($B8A7-$B8D8)

Decision (user): port the destination write now as real logic, so `$32` is set as the Atari sets it. Spec only here.
Scope note: `$B8D8` alone is not coherent. The same row byte also sets distance, terrain and the leg timer in
`$B8DA-$B92D` (`$3A`, `$39`, `$F3`, `$F4`, `$A8`, `$30`, `$37/$38`). Port `$B8A7-$B92D` together, or the leg starts with a
hazard but the wrong distance. The rest of that block is listed as "(b2)" below.

**(a) Bytes read and written** [S] (listing `docs/atari_disasm_a000_bfff.txt` `$B8A7-$B8D8`, `_8000_9fff` for tables)
- Entry `$B8A7`: `LDY #7`; `A = PORTA` (set at `$B8A4`, the stick nibble, active low); `ORA route_mode ($35)`; `AND #$0F`;
  `AND player_game ($5C)`. The stick match is `CMP map_stick_dirs,Y` (`$910E`, 8 bytes: `0E 0A 0B 09 0D 05 07 06`),
  Y from 7 down to 0. No match -> `JMP race_end_check`. Matched Y = direction index (down = 4 in the live trace).
- Row pointer: `$B4 = $86`, `LDA ($B3),Y` = `city_leg_row[city_from]` (`$86C8`, 25 bytes `00 08 10 ... C0`, i.e. city*8) +
  Y. So the row byte is `table[city_from*8 + Y]` in `$8600-$86C7` (200 bytes, 25 cities x 8 directions).
- `AND #$1F` -> `city_to`; `CMP $AD` (last destination): if different, `tab_070D ($070D) = $5D`, `beep_timer ($03) = 2`
  (side effects: status timer and a beep; defer to the sound/map stage). Then `$AD = city_to`, `$3D = city_to`.
- `$32 = (row >> 5)` via `lsr5` (`$97AD`: five LSRs, RTS) = `road_hazard`. This is the write under study.
- Part (b2), same row, `$B8DA-$B92D`: `$A8 = row`, `$A9 = $32 + 9` if `$32 != 0` (status line index),
  `dist_hi $3A = tab_86E1[city]`, `dist_lo $39 = tab_87C8[city]`, `leg_miles_hi $F3`, `$F4` (from lsr4/asl4), timer
  `$37/$38` = carry (`$A2/$A3`) + `tab_87E8/tab_87D8` (BCD, minutes wrap at 60), `$A7` scratch. Terrain `$30` is set later
  at `$B9E0` from `$A8` (lsr4 + 8). The lookup tables `$86E1`, `$87C8`, `$87D8`, `$87E8` are in the same dump.

NES equivalents [S] (grep `src/nes/`, `NES_RAM_MAP.md`):
| Atari | role | NES now | needed |
|---|---|---|---|
| `$32` | road_hazard | `g_32` (gen/road_state.s) | none (reads already use it) |
| `$3D` | city_to | `g_3D` (written by the SELECT+A placeholder, `city.s` `_rd_leg_state`) | written by the write; the placeholder must go |
| `$3C` | city_from | none | new byte |
| `$AD` | last destination | none | new byte |
| `$35` | route_mode | none | new byte (constant `$04` for routes 1-3 at first) |
| `$5C` | player game | `g_5C` | none |
| `$B3/$B4` | row pointer | not in NES_RAM_MAP | not needed: use `table[city*8+Y]` (absolute indexed) |
| PORTA | stick | `_rd_porta` (`road_live.s:79`, active low, same encoding) | none |
| `$37 $38 $39 $3A` | timer, miles | `g_37 g_38 g_39 g_3A` | none |
| `$A8 $A9 $A7 $F3 $F4 $30` | (b2) temps, leg miles, terrain | `$A8` at its own address; `$F3/$F4` and terrain `$30` not checked | check before (b2) |
| `$070D`, `$03` | status timer, beep | not ported | defer (sound/map stage) |

**(b) The leg row table** [S][L]
- `$8600-$86C7` (200 B): 8 bytes per city, index = city*8, entry Y = direction. Bits 0-4 city_to, bits 5-7 hazard
  (`$32`). Verified: row city 18 (`$8690`) = `0D 0D 0C 0C 93 93 93 0E`; down (Y=4) gives city 19, hazard 4.
- `$86C8-$86E0` (25 B) = `city_leg_row`: `00 08 ... C0` (city*8). Not a pointer table, a fixed multiple.
- Source: `assets/atari/extracted/road_race_mem_0000_bfff.bin` (49,152 B, the full `$0000-$BFFF` dump). The bytes check out
  at `$86C8` (`00`), `$86E0` (`C0`), `$8690` and `$910E`. Recommendation: generate it like the other tables
  (`tools/nes_road_gen.py` already emits `_T9173` from `$9173`, line ~150): add `_city_leg_rows` (`$8600`, 200 B),
  `_city_leg_col` (`$86C8`, 25 B, or drop it: the pointer is `city*8`), `_map_stick_dirs` (`$910E`, 8 B). The `$86E1`,
  `$87C8`, `$87D8`, `$87E8` tables go with (b2). Bank: a 225 B table in bank 0 (2,614 B free, per `AGENTS.md`/`HANDOFF`
  notes) or the existing data bank; check the `.map` after the build.

**(c) What triggers it on the NES today, and the minimum input** [S][P]
- Today: no map screen and no stick routine. Only the SELECT+A placeholder (`road_live.s:313-316`) sets `_rd_leg_req`,
  and `_rd_leg_state` (`city.s` ~341) picks `city_to = g_3D + 1` and the terrain of `_sky_leg_terr`. No hazard.
- Atari trigger: the map loop, once every 8 map frames (`$C9` counts 7..0; `$B899` DEC, and `$B8A0` runs the routine
  when it goes negative, then reloads 7). The stick is read at `$B8A4`. The leg starts at `$B9B8` (fire on the map).
- Minimum without the OPTION/map UI: a "destination pending" state in the NES leg code. While it is set, every 8th frame
  run the routine with `_rd_porta` as the stick, with `city_from` set at leg end (city_to becomes city_from). Fire
  (`A` = trigger) starts the leg, as now. `SELECT` keeps the hour/message placeholders. No screen needed; one state byte
  and the 8-frame counter. Route 1-3 mode (`$35 = $04`) removes the west directions, as on the Atari.
- Start state: `city_from` at the first leg (LA = city 12, skyline_c12_los_angeles; the first leg of route 1 is not yet checked).

**(d) Cycle cost and parity** [E] (instruction count, not measured)
- Runs on map frames only, every 8th (`$C9` wrap), not on driving frames. Parity: none; it follows `$C9`, not
  `frame_ctr` odd/even. Live: consecutive writes at frame_ctr 25 and 33 (8 frames apart) [L].
- Hit (matched Y after 8-Y compares): about 100-150 cycles (compare loop about 12 cycles per step, then the write and
  `lsr5`). Miss: about 100 cycles, then `JMP race_end_check`. Amortised over 8 frames: about 15 cycles per map frame.
  (b2) adds about 80 cycles on the same frame. Map frames are not in the driving budget, so the Mesen check is the map
  frame time only. Check with Mesen on the map, not on the road.

**(e) Test and check values**
- Live: `build/state_trace_scratch/re32_writer.json` (copy of the `$32` trace; `re32_trace.json` in the session scratchpad).
  Check values (construction leg, city_from `$12`, row `$90`): first hit `$B8D8` at frame_ctr 25 with A=`$04`, Y=`$04`,
  city_to 19, `$32` before 0; watch hit `$B8DA` with `$32 = 4`; repeat hit at frame_ctr 33 with `$32 = 4`; leg start
  `$B9B8` at frame_ctr 92, `$32 = 4`, city_to 19; no other `$32` write in 240 driving frames. [L]
- Table check (no trace): for each Y 0-7 with city_from 18, expected `$32 = row>>5`, city_to = row&$1F, using the row
  `0D 0D 0C 0C 93 93 93 0E`. Gives all 8 directions, including the no-match path. Host check candidate.
- Regression: `tests/` reads `g_32`/`g_3D`; the placeholder SELECT+A test (`nes_smoke.mjs`) will change: a new check is
  needed (user to decide, tests are not edited here).

**Open questions for the user**
1. Port the whole block `$B8A7-$B92D` (recommended, the distance and terrain come from the same row) or only `$B8A7-$B8D8`?
2. The minimum input: the stick picks the destination every 8 frames, and A starts the leg. Is that acceptable as the
   NES's "map" until the map UI stage, given A is the throttle while driving?
3. Replace the SELECT+A placeholder (`g_3D + 1`) with the row destination? That changes what the placeholder test does.
4. `tab_070D`/beep (`$070D`, `$03`): defer to the sound/map stage (current plan), or port the beep now?
