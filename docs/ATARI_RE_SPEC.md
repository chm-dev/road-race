# Road Race - Atari RE spec (Stage 1, in progress)

Ground truth for the port. Every fact here is derived from the file bytes or a live AltirraBridge capture (NTSC);
the tool and data that show it are named. Open questions are at the end. Started 2026-12-03 (Stage 1 steps 1-3).

## 1. Load chain and entry (verified)

Tool: `tools/dump_xex.py` (images + `assets/atari/extracted/road_race_segments.json`), checked live by
`tools/check_load.py` (`tests/data/atari_load_check.json`): **0 differing bytes** at INIT `$2450` (40,008 covered
bytes) and at the game entry `$A010` (46,946 covered bytes).

| Order | Event | Notes |
|---|---|---|
| 1 | load `$0600-$0695` | loader title screen, not game code |
| 2 | load INITAD, **JSR `$0600`** | sets `SDLSTL=$0618` (DL in the same segment), `COLOR0/2/4`, `RTS`. Shows "THE GREAT AMERICAN / CROSS COUNTRY / ROAD RACE" and a "File version by ..." credit: added by whoever converted the disk to a file. Not ported. Does not touch PORTB or the loader |
| 3 | load `$4000-$BFFF` | main block |
| 4 | load `$2450-$4000` | its `$4000` byte overlaps the main block: **both are `$00`**, so the order does not matter |
| 5 | load INITAD, **JSR `$2450`** | copies pages `$24-$3F` -> `$04-$1F` (`$2400-$3FFF` -> `$0400-$1FFF`, 7 KB), then **`JMP $A010`**: never returns to DOS, which is why there is no RUNAD |

- Runtime image at entry: `assets/atari/extracted/road_race_entry_0000_bfff.bin` (+ `.mask`). `$0400-$044F` comes
  from the unloaded `$2400-$244F` and is zero live.
- `$249E-$24FF` (runtime `$049E+`) holds SIO disk-read code (PORTB, `DCOMND='R'`, `JSR $04EF`): a remnant of the
  disk version, which runs at `$04xx`. It is unused in the file version (TBD: confirm it is never called).
- Entry `$A010`: `$9FFC=$7E`; `NMIEN`/`IRQEN`/`GRACTL`/`DMACTL` = 0; clears GTIA/ANTIC/POKEY/PIA; `SKCTL=3`;
  `JSR $7B8B`; saves the OS `VVBLKI` to `$09FE/$09FF`; `JSR $83D7` ... (continued in section 5).
- **`IRQEN=$00`** at entry and in all 22 snapshots (attract, map, driving, standings, engine blown). Cooked
  `key()` is ignored; `key_raw()` works, so the keys are read from the matrix (exact register TBD in step 3).

## 2. Screens (snapshots, `tools/atari_snapshot.py`)

Images under `shots/atari/<scenario>/` (git-ignored; regenerate with the command). Summaries in
`tests/data/atari_screens_*.json` (decoded display lists, vectors, regs). `VDSLST=$8D34` on every screen.

| Screen | Reached by | Display list | Notes |
|---|---|---|---|
| Attract demo (driving) | boot, ~120 frames | `$0A00`, 209 lines, 54 LMS | the computer drives. After the standings screen (N, Y = Los Angeles -> New York, the default route) the demo showed black ground and different mountains (`shots/atari/standings_NY/NY_540.png`): per the user that is a **night** drive (section 3a); why the demo switched to night there is TBD (in-game time?) |
| Map | START from attract (5 + 420 frames) | `$0700`, 209 lines, 4 LMS | `ET`, `MPH`, `FROM:`/`TO:` (leg Los Angeles -> Albuquerque), US map, weather icons, clock, dashboard; timer 08:20 |
| Map, **SELECT STARTING TIME** | OPTION from attract (5 + 120 frames) | `$0700` | banner `SELECT STARTING TIME`; leg Los Angeles -> **Las Vegas**; timer 07:00; further OPTION presses kept the same picture (`shots/atari/option/`). Not yet: how the time is chosen, how to start |
| Driving | fire on the map (5 + 240 frames) | `$0A00` | messages seen: `"START" ENGINE`, `GAS ON RIGHT`, `PUSH TO PUMP`, `ENGINE BLOWN!` |
| Engine blown | full throttle in gear 0 for ~300 frames (rpm 9800) | `$0A00` | `ENGINE BLOWN!` (`shots/atari/survey` first run, `shots/atari/blown/engine_blown.png`), then `PUSH TO PUMP` at 0 mph; a 5-frame fire press does not leave it; 1,200 frames later still 0 mph, miles unchanged, timer running (`blown_fire.png`, `blown_1500.png`) |
| **Final standings / route select** | SELECT from attract | `$1394`, 206 lines, 5 LMS | 10-entry table (name, date, MPH or MILES, time) per route; title colour cycles. Prompts: `LOAD OPPOSING FIELD FROM DISK? Y or N` -> N -> `DO YOU WANT TO RACE THIS ROUTE? Y or N`; N = next route, Y = accept and back to attract |

Routes (cycle order with N): **Los Angeles -> New York**, **Seattle -> Miami**, **San Francisco -> Washington**,
**U.S. Tour** (table column MILES instead of MPH: a different scoring mode, TBD). Seattle -> Miami starts with the
leg Seattle -> Billings on the map (`shots/atari/routes/map_after_route.png`).

Scenario commands (each starts its own server):
`--scenario survey | consol | blown`; standings/routes/OPTION use `--timeline` with `rawkey:N:5` / `rawkey:Y:5` /
`option:5` (timelines in `tests/data/atari_screens_standings.json`, `atari_screens_routes.json`, `atari_screens_option.json`).

## 3. Controls known so far

| Input | Effect | Source |
|---|---|---|
| Fire | throttle | Stage 0, `$A7DE` |
| Stick up, fire released | shift up (gear `$1F` 0-3, 42-frame lock `$12`) | Stage 0 |
| Stick left/right | steering: +-step into lateral `$29`, step from speed, halved on snow, none at 0 mph (section 5e, static) | RE |
| Stick down | **brake**, only with fire released: speed -1 per frame (2 mph/frame) + auto gear (section 5e, live). With fire held the stick-down is ignored. On the NES it goes on the second button (user, G6 input, section 3b) | user, RE |
| START | attract -> map (timer 08:20) | snapshots |
| SELECT | attract -> standings / route select | snapshots |
| OPTION | attract -> map with `SELECT STARTING TIME`: each press (repeat every 48 frames while held) moves the clock dial ~1.5 h later; START then starts the race at that hour (section 5c). On the standings screen it did nothing while a Y/N prompt waited | snapshots, RE |
| Keys Y / N | standings prompts (disk field load, route choice) | snapshots |

## 3a. Gameplay facts from the user (2026-12-03; confirm each in RE before porting it)

The user knows the game; these steer the RE but values and rules must still come from the disassembly/traces.

- **Out of gas -> `PUSH TO PUMP`.** With the tank empty the player keeps pressing the trigger to keep moving
  ("pushing" the car); top speed is heavily limited; the car must reach a gas pump to refuel. So the survey run
  (cruise after `GAS ON RIGHT`, missed the station, stopped at frame ~5013) most likely ran out of fuel. To trace:
  fuel variable, consumption rule, push speed cap and how the trigger is counted, the pump/station and refuel.
  **Confirmed in RE (section 5a)**, except that the survey run had actually blown its engine (same `PUSH TO PUMP` state).
- **Stick down = brake.**
- **Driving conditions:** at least three: regular (day), **night** (dark road / black ground) and **snow** (white).
  They depend on the passing in-game time (the game has a clock; the map shows a clock dial and weather icons),
  possibly also on location/weather. To trace: clock variable and rate, the condition selector, what each condition
  changes (colours, visibility, traffic, grip/speed?). The user can test and report details when RE reaches it.

## 3b. Port-side decisions from these facts

- **Brake on the NES second button** (Atari has one button, so it is the stick down there). The stick-down brake may
  stay as well; the full pad map is gate G6.

## 4. Open questions (Stage 1 steps 4-5)

- **Answered (section 5b):** timer out = game over (DISQUALIFIED), arrival, race end, final standings, name entry.
  Still open there: the U.S. Tour race-end path (`$35<<1 == 0`, static only), the DISQUALIFIED standings row, the
  opposing field ("YOU ARE NOW IN ..TH PLACE", status line 4), the `SAVE TO DISK` write (never run: SIO).
- **Answered (section 5a):** fuel `$23`; the survey stop was a blown engine; `PUSH TO PUMP` is one shared state for an
  empty tank and a blown engine, and the pump repairs/refuels both. **The unexplained slowdown is answered (section 5e, live replay):** the left steer put the car off road, the speed fell
  and the auto gear dropped to 1; with the throttle held in gear 1 the engine over-revved and blew. Still open there: the exact
  rpm (`$AC` at `$A937`) per gear/speed; leaving the pump; what the station costs besides time. A natural empty tank
  (no poke) is still to be run once. While pushing at the `$10` cap the gear read 1 although `$A5A1` and `sub_7B50` force 0
  (something later in the frame sets it). `$7B` bit7 = right rests on the code plus one observation; a left-side station
  has not been seen. Fuel is **not** refilled between legs (live: `$20` kept into leg 2); `screen_enter` refills only at a new game.
- **Answered (sections 5c-5f):** clock and day/night, road conditions per leg, brake, the speed model, SELECT STARTING
  TIME, police sequence, U.S. Tour end rule (static). Open there: see the "Open" lines at the end of each section.
- Code reached only statically: disk save, parts of the police/hazard object code. Coverage runs `night`, `leg_*`, `tour` (by poke) added.
- "FIELD 0" / opposing field from disk (the port has no disk: candidate for gate G6/G1 decisions).
- Steering model in depth (Stage 3/5); random source (G7); RAM use; PMG multiplexing.

## 5. Code map and state machine (Stage 1 step 3, 2026-12-03)

**Listing:** `docs/atari_disasm_0400_1fff.txt`, `_4000_7fff`, `_8000_9fff`, `_a000_bfff` + `docs/atari_disasm_index.txt`
(subroutines and callers, coverage phases, hardware accesses, SMC sites, overlaps). Generated by
`python -I tools/disasm_trace.py` (recursive descent over `road_race_entry_0000_bfff.bin`) from the roots `$A010`/`$8D34`/`$BD24`
plus every PC executed in `tests/data/atari_coverage.json` (`python tools/atari_coverage.py`: instruction
profiler per phase; runs `drive` (attract, map, drive, steer, brake to 0 mph, throttle, idle), `police` (radar warning, police stop), `blown`, `consol` (standings, Y/N keys, OPTION), `pump` (empty tank by poke, coast, push, gas station, refuel, drive off; section 5a), `timeout` and `finish` (section 5b, by poke). Phases are named after their input; the end-of-phase screenshots `build/coverage_scratch/cov_*.png` and the zero page in the JSON show what happened. `night`, `leg_snow`/`leg_fog`/`leg_condemned`/`leg_rain`/`leg_steering`/`leg_construction`, `tour` (section 5c-5g, by poke). **Not covered yet:** disk save, U.S. Tour finish).
Hand names and comments go in **`docs/atari_labels.json`**, never in the generated listings.
Decoder spot check against Altirra's own `disasm()` on live memory: 360 instructions, 0 mismatches.

**Code layout** (bytes reached as code / data): `$A000-$BFFF` 8,157 / 35 (game logic, VBI, map, standings);
`$8000-$9FFF` 2,237 / 5,955 (helpers, DLI kernel `$8D34-$8FFF`, tables); `$4000-$7FFF` 526 / 15,858 (helpers
`$79DF-$7BCC` incl. keyboard/console, the rest graphics/screen data); `$0400-$1FFF` **no code** (data, display lists,
PMG at `$0800` (PMBASE `$08`); the SIO remnant at `$049E` is never run). 5,278 instructions found, 4,875 of them seen executing (after the step-4 runs `night`, `leg_*`, `tour`).
The logic is mostly **inline code joined by `JMP`**: only 44 `JSR` targets exist.

**Frame structure.** `cold_start $A010` -> `warm_start $A015` (hardware clear, display lists, road LMS table,
`VDSLST=$8D34`, `VVBLKI=$BD24`, `NMIEN=$40`) -> `screen_enter $A250` -> main loop: `frame_wait $A26E` spins on `$0E`
until the DLI stores 0 there (`$8EB3`), then `frame_logic $A272` runs once and every path ends with `JMP $A26E`.
The DLI also latches collisions into `$0F` (P1PL) and `$10` (M0PL|M3PL) before `HITCLR`.

**Mode variables** (live: `tools/atari_state_trace.py`, plus the writers in the listing):

| Byte | Values | Writers |
|---|---|---|
| `$3E` mode | `$00` attract demo; bit7 = map shown; map -> drive is `CLC/ROR` (`$80` -> `$40`). START/OPTION do `SEC/ROR`: START `$80`; OPTION `$80`, `$C0`, then START `$E0` and drive `$70` | `$A3EF` START, `$A4FE` OPTION, `$BA4F` map -> drive, `$A699` back to the map |
| `$5C` player_game | `$FF` player game, `$00` attract demo (6,000 attract frames: stays `$00`, `$3E=$00`) **or game over** (timer out, race end; section 5b) | `$A3D1` START, `$814A`, `$A5E4` |
| `$077E` standings_flag | bit7 = standings / route-select screen | `$A436` SELECT, `$B857` |
| `$5D` tune_step | 0 = off; tune sequencer | `$8020`, `$A4F1`, `$A5E8`, `$AAD7` |

**Dispatch in `frame_logic`:** input (`$A280`, skipped while `$077E` bit7) -> speed/random/collision (`$A2E7`) ->
`console_keys $A39F`: START -> `start_pressed $A3BE` (new player game, map); SELECT -> `select_pressed $A430`
(standings: a **blocking loop**, not per frame, until Y -> `route_accept $BCF5` -> `warm_start`); OPTION ->
`option_pressed $A4D0` (starting time) -> `clock_update $A51B` -> `$3E` bit7 ? `map_frame $B7DA` : driving
(`$A566`: time of day, tune, `drive_frame $A6D2`, ... `drive_tail $B7CD`, odd frames `dash_digits $BA5A`).
Map: `map_select_dest $B8A7` matches the stick against 8 directions (`$910E`) to pick the next city (`$3D`)
and sets the leg timer `$38:$37` = carried-over time `$A3:$A2` + the leg allowance (`$87D8`/`$87E8`, BCD hours:minutes, minutes wrap at 60); fire -> `map_start_drive $B9B8` (leg setup, `CLC/ROR $3E`).
VBI `$BD24`: standings -> DL `$1394` and title colour cycling; otherwise `DLISTH` = `$07` (map) or `$0A` (road), sound clicks from `$03`.

**State variables named so far** (all in `docs/atari_labels.json`): `$02` frame counter (VBI), `$1F` gear, `$5F` speed,
`$71:$72:$73` elapsed time ET, BCD hours:hours:minutes (+1 minute every 32 frames, minutes 00-59; shown `ET 000:19`), `$74/$75` time of day (sub-counter -1 every 4 frames;
`$75 = $79*4` at START), `$79` starting-time index (OPTION decrements, default `$0F`), `$7519` route 1-4, `$3C/$3D`
city from/to, `$5A/$5B` software random, **`$38:$37` dashboard timer** (BCD **hours:minutes**, same 32-frame game minute as ET; counts down also when stopped:
the screenshot shows `timer 07:32` while RAM holds `$38=$07 $37=$32`; when it reaches 0, `timer_out $A5E4`: game over, section 5b), **police**: `$17` bit7 with `RADAR WARNING` (`$81`, from ~156 mph), `$C1` + `$15=$C0` when stopped (`OK, WISE GUY!!`,
speed/gear forced to 0 by `$AC77`); seen at full throttle in gear 3 from the leg start (`shots/atari/police/`, coverage run `police`).
`$5F` x 2 = mph on the dashboard (66 -> 132 mph). Units and rules of the clock are step 4.

**Randomness (G7 input):** a software 16-bit shift generator in `$5A/$5B` (`$A2F8`, every driving frame) **and**
POKEY `RANDOM` reads at `$83EF`, `$AD83`, `$B2D5`, `$B2F7`. What each one drives is step 4/5.

**Self-modifying code: 38 instructions** (index section "SMC total"): every absolute write into code found statically,
29 of them also seen changed live (after the step-4 runs); no indexed stores into code. DLI immediates `$8E25`/`$8E2C`/`$8F0F`/`$8F14`/`$8F23`/`$8F28`/`$8F80`/
`$9007`/`$900C`, map icons `$7A47-$7A54`, `$81CD`, `$8317-$8330`, `$A492`, `$A73E`, `$ADD2`, `$B46F-$B4CF`, standings text
`$BAAD-$BBC0`, `$BEE3`, and two patched `JMP`s used as switches: `$BDB5` (`$C2` normal / `$B8` from `$A365` and `$AD6F`: the VBI
then runs `vbi_patched_path $BDB8`; that VBI code is gated by `$5C` and `$17` bit7, so probably the radar/police colour effect, TBD) and `$BC98` (one-shot, patched to `$BCAF`).
Two `BIT abs` skip tricks (`$ADDE`, `$BC32`) give second entry points. When porting, these must be translated as
variables, not copied as constant code.

## 5a. Fuel, engine, pushing and gas stations (Stage 1 step 4, 2026-12-03)

Static RE of the code below plus live traces (`tools/atari_state_trace.py`, data in git-ignored `build/state_trace_scratch/`).
**"By poke"** = the state was reached by writing one byte (`poke:` timeline token) and then the original code ran unmodified.

**Variables:** `$23` fuel (units; `$2A` at `screen_enter`), `$1D` fuel sub-counter, `$19` over-rev counter (bit7 = engine
blown), `$1B` car state (bit6 dead and coasting, bit7 stopped and pushing), `$1C` trigger edge latch, `$20` station flags
(bit7 sign due, bit6 at the pump, bit5 filled at this station, bit0 side), `$21` roadside object type (2 = gas station),
`$2E` object approach counter (6 -> 0), `$25` bit7 car off the road edge, `$3F` car x (`$6E` centre; `$25` sets at ~`$62` /
~`$89`), `$26` road/station x reference, `$7B` bit7 station on the right.

**Driving messages** (VBI `msg_select $BEEA`, one text line whose LMS is `$0A05`; table `$8CFC`/`$8D0A`): 0 blank, 1 WELCOME,
2 LOW FUEL, 3 RADAR WARNING, 4 ENGINE BLOWN!, 5 OUT OF GAS, 6 PUSH TO PUMP, 7 WHERE'S THE FIRE, 8 GAS ON LEFT, 9 SORRY,
10 OK, WISE GUY!!, 11 FILL'ER UP?, 12 GAS ON RIGHT, 13 CITY LIMITS. With `$5C=0` (demo or game over) `$BED4` shows SORRY while a tune plays, else the fixed attract line (LMS `$8A0C`, immediate patched by SMC at `$A4BA`/`$BCF2`). With `$5C=$FF`, priority (first match, `$BEEA-$BF67`): tune playing (WELCOME),
police stopped at 0 mph (7 / 10), at the pump (11), GAS ON sign (8 / 12: `$1A >= 2`, or `$3A` tens digit non-zero and units digit < 2), dead car (`$1B` bit6: OUT OF GAS if `$23=0` else
ENGINE BLOWN; bit7: PUSH TO PUMP), RADAR WARNING, CITY LIMITS (`$3A` = `$12`/`$13`), LOW FUEL (`$23` < 9), blank. Live: the GAS ON sign hides PUSH TO PUMP.

| Rule | Code | Live check |
|---|---|---|
| **Burn:** every 32 frames (player game, not at the pump) `$1D -= $54 - min(X,$40)` with X = `$AC` at `$A937` (rpm; `$AC` is a shared scratch byte, so sample A at `$A943` for rates). Borrow -> `$23 -= 1`, not below 0, not while `$17` bit6. No burn while pushing (`$1B` bit7) | `fuel_burn $A92D` | idle: `$1D` -`$14` per 32 frames; frozen while pushing |
| **Gauge:** flashes below 8 (`$A95F`); LOW FUEL message below 9 | `$A95F`, `$BF5F` | - |
| **Over-rev:** `$19` +1 per frame while rpm high (`$AC` < immediate `#$1B` at `$A8D2`), trigger down and gear < 3, else `$19 = 0`. Reaching `$80` = engine blown (beep `$8F`) | `overrev_check $A8CA` | survey-like run: gear fell to 0 after an unexplained slowdown, `$19` 2 -> `$80` in ~120 frames |
| **Dead car:** `$23 = 0` or `$19` bit7: while moving `$1B` bit6 set and speed -1 every 16 frames (throttle ignored); at 0 mph gear = 0, `$1B = $80` | `car_dead_check $A580` | empty tank by poke: OUT OF GAS screen, `$1B=$40`, speed `$15` -> 0 in 16-frame steps, then `$80`. Blown (natural and by poke): ENGINE BLOWN!, same path |
| **Push:** only with `$1B` bit7. Each new trigger press (edge via `$1C`) speed +1 up to `$10` (32 mph); speed -1 every 32 frames; release sets gear 0. Holding the trigger does nothing | `sub_7B50` from `$A7C6` | 4-frame taps: +1 per tap, capped `$10`, dashboard 032 mph; decay 1 per ~30 frames |
| **Station spawn:** the GAS ON sign flag `$20` bit7 is set when the distance `$3A` tens digit changes (`$AA72`; while pushing, `$1B` bit7, also after 3 changes of the units digit, counted in `$1A`). The next roadside object (spawned at `$B29C` when the `$6B` step counter, driven by distance `$2C -= speed*2`, wraps its low 3 bits) is then the station: `$21 = 2`, side `$20` bit0 flipped, copied to `$7B` bit7. Otherwise `$21` is random scenery (POKEY `RANDOM` `$B2D5`, odds by city: G7 input) | `$B280-$B2EC` | `$20=$80` then `$21=2`, `$7B=$83` at frame 3363; pump drawn on the right |
| **Station entry:** `$69=0`, `$20` bit5 clear, `$21=2`, `$2E=0`, speed < `$15`, `$25` bit7 (off the road edge), car on the station side of `$26` (`sub_8463` + `$7B`) and within `$49` -> speed/gear/`$1B`/`$1A` = 0, `$20 |= $40` | `pump_entry_tbd $B3CA` | by poke (empty tank), pushing at `$10` with `$3F=$94`: stopped at the pump, FILL'ER UP? |
| **At the pump:** every 8 frames: blown engine repaired first (`$19` bit7 cleared, beep `$FF`, ~128 frames), then fuel +1 per beep end (~8 frames) up to `$29` (not `$2A`); then `$20 = ($20 & ~$40) \| $20`, `$19 = 0`. The dashboard timer keeps running | `pump_fill $A992` | empty: 0 -> `$29` in 326 frames. Blown by poke: ~128-frame repair, then `$26` -> `$29`. Fire then drives off |

**Survey `PUSH TO PUMP` (frame ~5013) was a blown engine, not an empty tank.** Live: fuel was `$21` when the car stopped. Bound
from the code: `$23` is only decremented at `$A95D`, at most once per `$100/$54` x 32 frames (~97 frames), so the ~2,700
driving frames of the survey can burn at most ~28 of 42 units.

**Dashboard timer:** `$38:$37` -1 every 32 frames (`$A9CE` -> `sub_844D`), so one game **minute** is 32 frames (1.875 per real second), the same tick as ET. Check: ~2.1 miles in ~2.2 ticks at ~56 mph; allowances 8:09 for 834 miles and 9:57 for 995 miles are ~100 mph averages.

**Input registers:** stick `PORTA` (`$A280`, `$A7DE`, `$AADC`, `$B192`, `$B511`, `$B8A4`), trigger `TRIG0` (8 sites),
`CONSOL` (`$A298-$A3A6`), keyboard `KBCODE` + `SKSTAT` bit 2 (key down) at `$7BCC-$7BD3` (Y/N), `$BC38-$BC4D` (name entry).

## 5b. End of leg, game over, race end, standings and name entry (Stage 1 step 4, 2026-12-03)

Reached **by poke** (`tools/atari_state_trace.py`, then the original code ran unmodified); data in git-ignored
`build/state_trace_scratch/` (`timerout`, `arrive`, `finish`, `citylim`, `name2`). Coverage runs `timeout` and `finish`.

**Units.** `$3A:$39` = miles to go x10, BCD (`$83:$40` = 834.0 miles at the LA -> Albuquerque start; the dashboard
"miles" shows `0834` plus a rolling tenths digit); `$6C` = sub-tenth accumulator. `$F3:$F4` = leg miles (BCD, 834).
`$6E:$6F:$70` = total miles (BCD). ET `$71:$72:$73` = hours (3 BCD digits) and minutes; one game minute = 32 frames.

| Event | Code | Live |
|---|---|---|
| **CITY LIMITS** message while `$3A` = `$13`/`$12` (139.9 - 120.0 miles to go) and no higher-priority message; `$34` bit7 set when `$3A < $13` (`$A9DD`) | `$BF53`, `$A9D7` | by poke `$3A:$39=$13:$50`: CITY LIMITS shown 20 frames later; `$34=$80` seen with `$12:$05` (60 frames later `$3A=$11`: GAS ON RIGHT, units digit < 2) |
| **Arrival:** `$3A:$39 = 0` -> `$6C=$90`, tune `$5D=1` (`$5C` stays `$FF`: message WELCOME), `$60` steps of 3 frames (~290 frames) | `arrival $AAD1` (from `$AA01`) | by poke: tune, then the map, `city_from = city_to`, new leg `$3A:$39=$99:$50` (995 miles), timer = carry-over + allowance |
| **Leg end** (after either tune): timer `$38:$37` -> carry-over `$A3:$A2`; leg miles `$F3:$F4` added to `$6E-$70` (**also after a timeout**); player game: `city_from = city_to`; `SEC/ROR $3E` (map: `$40` -> `$A0`, next leg drives with `$50`); avg mph to the map; `map_select_dest` | `leg_end $A66D` | arrival: carry-over 08:01, `$6E-$70 = 0 08 34` |
| **Fuel between legs:** not refilled (`$23` `$20` -> `$1F` in leg 2) | - | by poke `$23=$20` |
| **Timer out = game over:** `$38:$37 = 0` (`$A576`) or ET cap 9:99:59 (`$A53B`) -> `$5C=0`, tune `$5D=1` with `$5C=0` (`$22` steps of 8 frames, message **SORRY**), `$38=1`, map status line 5 `DISQUALIFIED: TIME HAS RUN OUT` | `timer_out $A5E4` | by poke `$38:$37=0:03`: SORRY, speed frozen while the tune plays, map (`$3E=$A0`), then standings at frame ~1913 (`$077E=$80`): `YOUR TIME - DISQUALIFIED`, `PRESS ANY KEY TO RACE AGAIN!` |
| **Race end:** on the map after a leg, `$35<<1 != 0` (route 1: `$35=4`) -> over when `city_from == $36` (route 1: `$0B` New York). `$35<<1 == 0` (probably U.S. Tour) -> over when `$36 >= $33`, `$36` counted at `$81A0` (**static only**). Over -> `sub_8145`: `$5C=0`, status line 6 `RACE COMPLETED: CONGRATULATIONS!` | `race_end_check $B945`, `game_over_status $8145` | by poke `$3D=$0B` + distance 0: `$5C=0` at frame ~1793 |
| **Final standings:** map with `$5C=0` waits for `tab_070D >= $7A`, then reads the **status line text** as state: `$0980=$32` ('R', completed) -> your ET into the table, rank by ET compare (`$AE`); `$0982=$29` ('I', disqualified) -> `$AE=$0A` (unranked). Then `$077E` bit7 (DL `$1394`) | `final_standings_check $B7FD` | completed: rank 1 (`$AE=0`), `YOUR TIME 000:19`, MPH 606; disqualified: as above |
| **Avg mph:** `$BD:$BE` = (miles x100) / (hours + minutes as hundredths via `tab_40A6`), BCD repeated subtraction; map/standings show the low 3 digits | `avg_mph $848F` | test vector: 834 miles / 0:19 -> 2606, shown **606** (the poke made the leg 19 minutes) |
| **Name entry** (rank < 10): `CONGRATULATIONS!! TYPE IN NAME AND DATE.`; 17 name characters (letters and digits), then 4 date digits (digits only, `12/31`; no range check; extra digits ignored); KBCODE `$34` (Backspace) deletes, Return does nothing | `name_entry $BC05` | typed live with `rawkey` |
| **After entry:** `SAVE TO "ROAD RACE" DISK? Y OR N` (`sub_7BCC`); **Y = SIO disk write** (`$83E4`/`$82FB`/`$83D7`, never run live); N -> `PRESS ANY KEY TO RACE AGAIN!` -> any key -> `route_accept` -> `warm_start` -> attract (`$3E=0`, `$5C=0`) | `$BC86-$BCF2` | N, then Space: attract demo |

**Map status line** (`set_status_line $7B76`, 32 bytes to `$0980`): 0 NORMAL ROAD CONDITIONS AHEAD, 1 SELECT NEXT CITY,
2 SELECT CROSS COUNTRY ROUTE, 3 SELECT STARTING TIME, 4 YOU ARE NOW IN ..TH PLACE BEHIND (opposing field), 5 DISQUALIFIED,
6 RACE COMPLETED, 8 SNOW WARNING: ICY ROAD, 9 FOG WARNING, 10 ROAD CONDEMNED, 11 RAIN ALERT: WET, SLIPPERY ROAD,
12 STEERING TEST AHEAD, 13 ROAD CONSTRUCTION: LANES CLOSED. Lines 8-13 are the per-leg **road conditions**, chosen in
`map_select_dest` (`$B8D3`/`$B92C`) from the leg table: next RE item with day/night.

**Port notes (G1/G6 inputs).** The status-line text doubles as game state (`$0980`/`$0982`): port it as a variable
(with the SMC list). Name entry and Y/N need a NES pad alternative (letter picker); disk save of the standings becomes
battery SRAM or nothing (G1). Keep the 17 + 4 character limits.

## 5c. In-game clock, day/night and SELECT STARTING TIME (Stage 1 step 4, 2026-12-03)

Code read first, then live (`atari_state_trace.py`, data in git-ignored `build/state_trace_scratch/clock1.json`, `opt1.json` + `clk_*`/`opt_*` shots); tod
states **reached by poke** (`$75`, `$74`). Coverage run `night`.

| Item | Rule | Code | Live |
|---|---|---|---|
| **tod tick** | every driving frame (also the attract demo; not on the map): `$18` 3..0 divides by 4, `tod_sub $74` -1 per 4 frames; on its wrap `tod $75` -1, i.e. **one tod step per 1024 frames**. `tod&$3F = 0` -> `$3F`; **`tod&$3F = $24` -> `$17`** (CMP leaves C=1, `SBC #$0C`, then DEC) | `tod_tick $A5BF-$A601` | natural `$3C -> $3B` after 1024 frames; by poke `$25 -> $24 -> $17`, `$00 -> $3F` |
| **hour** | `$79 = (tod>>2)&$0F` every driving frame (`hour_update $ACED`); only START writes tod (`tod = $79*4`, `$74=$FF`), so the clock carries across legs and the START hour is whatever the attract demo left (`$0F` right after boot) | `$ACED`, `$A3E1` | after OPTION x7 (`$79=8`) START gave tod `$20` |
| **dial** | map clock dial (bottom left): `$79=$0E` hand at 12, `$0B` ~4, `8` ~9 (three screenshots), i.e. **~1.5 h per hour step, decreasing `$79` = later**, 16 steps = 24 h. Inferred from the pictures; the dial drawing code is not located | - | `opt_1/opt_4/opt_hold.png` |
| **cycle** | while driving tod visits `$3F..$24` and `$17..$00`: 52 steps = **53,248 frames (14.8 min) per day**. Hours 8, 7, 6 (tod `$23-$18`) are skipped: reachable only as a starting hour via OPTION, then time runs down through them | - | - |
| **night** | `$79` 3-8 (sky `$03/$04`, ground `$42 = 0` = black, dim car colours). Natural night (`$79` 5..3, tod `$17-$0C`) lasts 12 steps = **12,288 frames (3.4 min)** | `scene_colours $AF4B` | by poke: black ground, white road edges (`clk_night17.png`) |
| **sky** `$00` (COLBK via VBI) | `tab_9211[$79]`: 0-1 `$86`, 2 `$84` (dawn), 3 `$04`, 4-8 `$03`, 9 `$40`, 10 `$84`, 11-15 `$86`; VBI override for tod `$2A..$24` (sunset ramp `tab_90F2`): `$84 $84 $74 $64 $54 $44 $34` (not in fog) | `$AF7F`, VBI `$BE13-$BE3B` | `$00` = `$86/$84/$40/$03` seen; sunset purple `clk_sunset28.png` |
| **ground** `$42` | day (`tab_90FE[$79] != 0`): terrain colour `tab_90FE[$30]` (`$30` 9 `$E0`, `$0A` `$14`, `$0B` `$E2`, `$0C` `$C0`, `$0D` snow `$0E`, `$0E` fog `$02`); night: 0; fog: always `$02`; **snow at night: `$42=6`**; `$77 = $42*8` (bit6 = snow) | `scene_colours` | `$42`: `$14` day, 0 night, `$0E` snow, `$02` fog |
| **what night changes** (static) | colours (above); `$00 < 4` (night or fog): roadside objects are never type 0 (`roadside_pick $B2C1`), traffic variant at `$AEC3`, draw variant `$B568`; `$42 = 0/6`: other car sprite tables (VBI `$BE87`); `$79` also shifts the traffic speed (`hour_limit_adj`, section 5f) | - | - |
| **SELECT STARTING TIME** | OPTION (debounce: repeat every `$30` = 48 frames while held): `$79 = ($79-1)&$0F`, leg reset to the route's first city and the next one (route 1: LA -> Las Vegas), ET cleared, `game_over_status` (`$5C=0`: the map ignores stick/fire), status line 3, `$42 = tab_90FE[$79]` (map background follows the hour). **START** then starts a normal game at that hour (`tod = $79*4`) with the normal first leg (LA -> Albuquerque) | `option_pressed $A4D0`, `start_pressed $A3BE` | x4 presses `$79` F -> B, held 120 frames -> 8, fire ignored, START: tod `$20`, night drive (`opt_drive.png`) |

The `07:00` timer on the OPTION map is not refreshed there (cause TBD; RAM holds `$38:$37 = 00:24`). **ET and the dial are
independent clocks**: ET = 1 minute per 32 frames, the dial = 1.5 h per 4096 frames (ET runs ~1.4x faster).

## 5d. Road conditions per leg (Stage 1 step 4, 2026-12-03)

**Leg table** (static, `tools/atari_legs.py` -> `tests/data/atari_legs.json`; all 25 cities via `city_leg_row $86C8`; 192 legs, 49 city pairs): for city_from, row bytes at
`$8600+row+dir` (bits 0-4 city_to, bits 5-7 hazard `$32`) and `$8700+row+dir` (bits 4-7 terrain, bits 0-3 distance
index: miles `tab_86E1:87C8`, allowance `tab_87D8:87E8`). Status line (`map_select_dest $B92C`): `$32 != 0` -> line `$32+9`;
else terrain 5 -> 8 SNOW, 6 -> 9 FOG, else 0 NORMAL. `$30` = terrain + 8 is set at fire (`map_start_drive $B9E2`).
Cities: 0 Seattle, 1 Billings, 2 Minneapolis, 3 Chicago, 4 Detroit, 5 Portland, 6 San Francisco, 7 Salt Lake, 8 Denver,
9 St. Louis, 10 Cincinnati, 11 New York, 12 Los Angeles, 13 Las Vegas, 14 Albuquerque, 15 Dallas, 16 Nashville,
17 Washington, 18 Phoenix, 19 El Paso, 20 Houston, 21 New Orleans, 22 Atlanta, 23 Charlotte, 24 Miami (25 "U.S.", 26 "TOUR" = route 4 name).
Data quirk: Charlotte -> Washington is 238 miles by stick up-left but 426 by the other stick directions.

| Condition | Legs (static) | Effects (static unless "live") |
|---|---|---|
| SNOW (terrain 5, `$30=$0D`) | Billings-Denver, Billings-Minneapolis, Salt Lake-Denver | white ground `$0E` (live), grey at night (`$42=6`, DLI colour patch `$8DFC`); **steering step halved** (`$77` bit6, `$AAF9`); snow road sound (AUDC2 `$04`, AUDF2 `$05`, `$A706`); **no radar/police** (`$AE15`); scenery type 7 |
| FOG (terrain 6, `$30=$0E`) | St. Louis-Cincinnati/Nashville, Cincinnati-Nashville, Nashville-Washington | ground and sky `$02` (live: grey screen), no day/night colours, no sunset ramp; far roadside objects (`tab_145C >= $54`) not drawn (`$B320`); no radar/police; DLI path `$8DE0` |
| ROAD CONDEMNED (`$32=1`) | Washington-Charlotte | hazard obstacles instead of normal traffic (object pick `$AD87`, `$76 = 0`: static objects); no radar |
| RAIN (`$32=2`) | Houston-New Orleans, New Orleans-Atlanta | as above; collision value `$92/$82`. **How rain makes the road slippery is not found (Open)** |
| STEERING TEST (`$32=3`) | Detroit-Cincinnati, Dallas-Houston | as above; object table switch `$ADA8` (`$5E=0` away from the city) |
| ROAD CONSTRUCTION (`$32=4`) | Minneapolis-Denver, Phoenix-El Paso | as above; live: yellow barricades on the road |

**Hazard collisions** (`$A344-$A392`): P1PL contact with `$32 != 0` -> speed -4 per contact frame when `>= $10`, `$69 =
tab_1066/106B[$32]` (`$50/$40`, rain `$92/$82`), auto gear. Live (by poke on the map: `$3C`, `$B3` = row, stick, fire;
no steering input): condemned/steering/construction hits set `$0F=4/8/C`, `$69=$50`, speed `$11 -> $0F`, gear 0; the held
throttle in gear 0 then blew the engine. With `$32 = 0` the same contact is a traffic crash: speed = 1 (or the police stop, section 5f).
Hazard (`$32`) and terrain are independent (Minneapolis-Denver is plains + construction). Coverage runs `leg_snow`, `leg_fog`, `leg_condemned`, `leg_rain`, `leg_steering`, `leg_construction`.

## 5e. Speed model: throttle, coast, brake, off road, crashes (Stage 1 step 4, 2026-12-03)

Live: `brake` trace (coast + brake) and the `cond_*` traces; code `throttle $A801`, `coast_or_brake $A860`.

| Rule | Code | Live |
|---|---|---|
| **Accelerate** (fire down, on road): gear X; below the gear's band `tab_109B` (gear 1-3: `$0F/$1F/$3F`) +1 per 16 frames (lugging); else every 4 frames, while speed < cap `tab_109C` (`$0F/$1F/$3F/$7F`), `$1E += (speed + tab_108C[X]) & $FF` (`$E0/$C0/$80/$60`), carry -> +1. Absolute cap `$78` (240 mph) | `$A827-$A85E` | gear 2 at `$10-$17`: ~+1 per 20 frames |
| **Coast** (fire up, stick not down): **speed held, no drag** | `$A866` | `$17` held 300 frames |
| **Brake** (fire up + stick down): **-1 per frame** (2 mph), engine sound, then `auto_gear` | `$A8A1` | `$13 -> 0` in 20 frames; stick down with fire held: ignored (accelerates) |
| **Auto gear** whenever the speed fell this frame: gear = `tab_9283[speed>>4]` = 0,1,2,2,3,3,3,3 | `auto_gear $83A0`, `$A39C` | gear 3 -> 1 at `$1A`, -> 0 below `$10` |
| **Off road** (`$25 = $FF` when |car x - road x| >= `$29`): speed -2 per `offroad_gate` borrow (`$2A -= speed+$10`); with fire held it stops at `$12`/`$13` (36-38 mph, parity), with fire up it falls to 0. Below `$12` the car accelerates normally | `$A306`, `$A809`, `$A877`, `offroad_gate $8435` | snow/fog/rain runs: `$22/$20/$15 -> $12/$13`, gear 1 |
| **Roadside object crash** (M0/M3 vs player, `$10` bit0, object `$21 != 0`): speed = 1, `$69 = $8F/$9F` (side), counts down | `$A319-$A335` | snow run: drifted to x `$57`, speed 1, `$69=$8C` |
| **Traffic crash** (P1PL, `$32 = 0`, no radar): speed = 1, `$69 = $80/$90 | tab_9320[speed>>4]` | `$A34D-$A392` | not isolated live |
| **Steering** (static, deep RE in Stage 3/5): `$A8` step = f(speed capped `$58`) via `sub_93AD` (16-frame dither), min 8, halved on snow, `$0C` while crashed, none at 0 mph; added to lateral `$29` and view `$6D`; curve push `$A9` from `$5E` (road curve); car x `$3F` = f(`$29`), clamped `$38-$B8` | `steer_input $AADC`, `$AB1C-$AC75`, `car_x_from_lateral $B173` | stick centred: car x drifts ~1 unit / 30 frames in a curve |

**Survey slowdown: live-verified** (replay of the `survey` input, every 5 frames, scratch `survey_slow.json`): the
90-frame `joyfire:left` put the car off road (`$25=$FF` at frame 3558, x `$62`), speed `$3C -> $1A` with auto gear 3 -> 2 -> 1;
back on the road the throttle stayed down in **gear 1 (no automatic upshift)**, rpm high -> over-rev `$19` -> `$80` at frame
3873 (ENGINE BLOWN), then -1 per 16 frames to 0 mph (frame 4388). No crash involved. The player must shift up again after
any slowdown.

## 5f. Police (Stage 1 step 4, 2026-12-03)

Live: `police` trace (full throttle in gear 3 on LA -> Albuquerque at 10:30, every 10 frames, `build/state_trace_scratch`).

| Step | Rule | Code | Live |
|---|---|---|---|
| Traffic speed | `$76 = $4A - limit_sub[class]`, class = `tab_9643[city_to]` (+ `tab_967B[$79]` unless bit7) (+1 in the last 130 miles, `$34` bit7); `limit_sub` = 0 5 10 15 20 25 30 32. `$76` is the speed of the road objects and acts as the speed limit. 0 on hazard legs | `$ADED-$AE0C` | `$45` (138 mph) on LA -> Albuquerque |
| RADAR WARNING | checked in the object spawn code when a new object is picked: no radar yet this leg (bit0/bit7 clear), `$30 < $0D` (not snow/fog), fuel >= 5, `$32 = 0`, speed >= `$76`, no other road objects (`$C2 = 0`) -> `$17 |= $81`, `$16 = $FF`, `$76 = $1B` | `radar_trigger $AE2D` | `$76 = $45` but radar at speed `$4E` (~50 frames later: traffic still on the road) |
| Police car | `$16` -1 per frame; at 0 -> `$17 |= $40` (`$C1`): police car object `$62 = $1E/$1F` | `$ACCD-$ACDB` | `$16` `$FF -> 0` in ~255 frames, `$C1`, `$62=$1E` |
| Caught | contact with the police car (P1PL, radar on) -> `$15 |= $C0` OK, WISE GUY!! (speed/gear 0); or alongside at speed `$23-$77` -> `$15 |= $80` WHERE'S THE FIRE; alongside while dead or `< $23` or `>= $78` -> `$17 = 1` (chase over, static) | `$A353`, `police_alongside $AD51` | contact at speed `$78`: `$15=$C0`, `$63=$1E` |
| Held | speed/gear forced 0; `$16` +1 every 4 frames (`$C0`) or 2 frames (`$80`): ~1,020 / ~510 frames pulled over (= ~32 / ~16 game minutes off the timer) | `police_hold $AC77` | `$16` 2 -> `$EF` in 950 frames (1 per 4) |
| Released | `$16 = $FF` -> `$15 = 0`, `$17 = 1` (**bit0 blocks any further radar this leg**; cleared by `sub_8000` at the leg start), `$76 = $3A`, input held 5 frames | `$ACA1-$ACB1` | static (trace ended at `$EF`) |

No radar in snow, fog, or on hazard legs. The VBI colour effect switch (`$BDB5` -> `vbi_patched_path`) is set at both
catches (`$A365`, `$AD6F`).

## 5g. U.S. Tour (route 4) race end (2026-12-03)

START with route 4 (`$7519=4`): city_from = 0 (Seattle), `$35 = 0`, `$36 = route_end[4] = $1A` (26; `tab_107A`, the same
index that names the route "TOUR"). After each leg `map_mark_leg $8155` marks the leg's road elements on the map; on U.S. Tour
each newly marked element (byte & `$0C` = 4) does `$36 += 1` (`$81A0`). On the map `race_end_check`: `$35<<1 = 0` ->
race over when `$36 >= #$33` (51) -> `X=$1A`, `game_over_status`, RACE COMPLETED. A second threshold at leg start
(`$80A4`: `$36 >= #$34` -> `ROR $35`) is not understood. **Live (coverage run `tour`, route chosen with N x4 + Y, one
leg Seattle -> Billings, arrival by poke):** `$35 = 0`, `$36` `$1A -> $1B` at START (Seattle marked) and `-> $1C` after the
arrival at Billings. So most likely **visit all 25 cities** (`$1A + 25 = $33`); whether a revisit counts is static only
(no increment when the element is already marked). The race-end branch `$B954` ran (no finish yet). **Open:** the
standings column MILES for this route (total miles `$6E-$70`?) and the `#$34` branch.

## 5h. Natural runs (no poke, 2026-12-03)

`tools/atari_autodrive.py` (closed-loop: steer toward `$26`, shift at the gear caps, coast above `--vmax`; coast holds speed).
- **Natural arrival:** LA -> Albuquerque at 10:30 start, cruise `$40` (128 mph): arrival tune at frame 11,938 after the
  leg start, fuel `$29 -> $0C` (~410 frames per unit at `$40` in gear 3), timer 8:12 -> ~2:00, tod `$3C -> $31`. No radar
  (traffic speed `$45`). Data `build/state_trace_scratch/autodrive1.json`.
- **Natural empty tank:** same start, `--vmax $3C` (the autopilot then stays in gear 2 at `$3C`, coasting most of the time):
  fuel `$29 -> 0` in ~6,100 frames (~150 frames per unit in gear 2 vs ~410 in gear 3 at about the same speed: rpm-driven
  burn, section 5a), 426 miles still to go; then `$1B = $40` (OUT OF GAS, coasting dead), speed `$3C -> $2D` in 240 frames
  (-1 per 16, section 5a). Data `autodrive2.json`. So at ~`$3C` in gear 2 (the autopilot never shifted to 3 because `--vmax $3C` is below its shift point `$3E`) a full tank does not last the 834-mile leg; at `$40` in gear 3 it does (run above).

## 6. Inventory and gate inputs (Stage 1 steps 5-6, partial, 2026-12-03)

### 6a. Sound (live POKEY in real play, `tools/atari_pokey_capture.py`, NTSC, read after every frame)

`AUDCTL = $00` in every game frame (the `$28` seen during boot is the loader/OS): all four channels are 8-bit, 64 kHz base.
Values below are the register bytes (AUDC = distortion bits 7-5 + volume 3-0). Distortion key (bits 7-5): 000 5+17-bit
poly, 001/011 5-bit poly, 010 5+4-bit poly, 100 17-bit poly (noise), 101/111 pure tone, 110 4-bit poly (buzz).

| Sound | Ch | Live values | Distortion | Code |
|---|---|---|---|---|
| Engine | 1 | AUDC1 `$2F` throttle on, `$27` throttle off / stopped / coasting, `$28` on the map, `$20` with `$5C=0`; AUDF1 = rpm byte `$AC` (`$52` idle, `$3E-$52` in gear, down to `$0B` at top speed; `$13` when shifting with the throttle up) | 5-bit poly | `$A72A-$A8C2`, map `$B7E4/$B7F5` |
| Brake / off road / crash | 1 | brake AUDC1 `$C8`, AUDF1 `$0A`/`$0B` alternating (ORA frame parity `$78`); off road AUDC1 `$8F`, AUDF1 `$1F + ((speed>>3) ^ $0F)`; crash paths `$A743-$A776`; volume halved on snow (`$A8B4`). Static (the live brake sample was at 0 mph) | brake 4-bit poly, off road 17-bit noise | `$A891`, `$A8A1` |
| Traffic / road | 2 | AUDC2 `$C0/$C3/$C6` (vol 0/3/6), AUDF2 `$30`. Static: snow road AUDC2 `$04`, AUDF2 `$05`; **last hour of the timer** (`$38 = 0`): AUDC2/AUDF2 `$AF` on 4 of every 32 frames (live: AUDF2 up to `$AF` before the timeout) | 4-bit poly; snow 5+17 poly; last-hour beep pure | `$A6D2-$A727` |
| Radar / siren | 4 | AUDC4 `$A8`, AUDF4 sweeping `$20-$3F` from RADAR WARNING through the stop | pure | VBI `$BDDE-$BDF5` |
| Clicks / beeps | 4 | `beep_timer $03`: START `$AF`/AUDF4 `$40`; others `$80-$8F` | pure / 17-bit noise | VBI |
| WELCOME tune (arrival) | 1-4 | AUDC `$A9 $AB $AD $AD`, AUDF from `tab_893C/88DC/899C/13C3`, `$60` steps of 3 frames | pure | `tune_play $A60A` |
| SORRY tune (game over) | 1 (+2) | AUDC1 `$AF`, AUDF1 `tab_990E`, `$22` steps of 8 frames | pure | `tune_play` |

Not captured live: the engine-blown beep, pump beeps (`pump_fill`), police-stop sounds beyond the siren. Data:
`tests/data/atari_pokey_drive.json`, `tests/data/atari_pokey_tunes.json` (one record per frame, `mark` = segment).

### 6b. Random sources (static, G7 input)

- **Software generator `$5A/$5B`** (`$A2F8`, every non-map frame): `lo' = (lo<<1 | hi>>7) ^ hi`, `hi' = lo`. Seed: `rng_lo = $78` at
  `screen_enter`; `rng_hi` is **not** reset (carries over from the attract demo); `INC rng_lo` at `$AB71` in player frames
  depending on the stick bits. Uses: **road curves** (`$5E` curve bits and `$6A` duration, `$AF1B-$AF3F`), traffic decisions
  (`$AE40`, `$AE98`). Deterministic, so it can be ported bit-exactly.
- **POKEY `RANDOM`** (17-bit poly, its value depends on the CPU cycle of the read): `$AD83` (road-object spawn: lane/type,
  hazard object pick), `sub_83EF` (`tab_9127[R&3]`, traffic attribute; called from `$AE67`, `$AECD`), `$B2D5`
  (roadside scenery type, thresholds `$F8/$FC/$FE`, `< $10`), `$B2F7` (scenery type-3 attribute).
- **G7 options** (decision is the user's): (a) a software LFSR with the same value distribution per call site (the
  thresholds above give exact probabilities); (b) model the 17-bit poly advanced by an estimated cycle count per frame
  (not exact either: the Atari read cycle varies with DMA and branches); (c) reuse `$5A/$5B`. Exact reproduction of
  RANDOM is not realistic on the NES; the road layout (software generator) is unaffected.

### 6c. RAM use (live, `tools/atari_ram_use.py` -> `tests/data/atari_ram_use.json`; G1 input)

Bytes that ever changed over three runs (drive 2,000 attract + ~4,500 driving frames; standings + OPTION + START; arrival
and race end by poke). Pages 1-6 are OS/stack (not ported).

| Region | Live bytes | Content |
|---|---|---|
| Zero page | 224 | game state (almost all of `$00-$FE`) |
| `$0700-$07FF` | 198 | game tables/variables (`$070D`, `$077E` standings flag, ...) |
| `$0800-$0AFF` | 675 | text lines (`$0938` FROM, `$0950` TO, `$0980` status), display lists (`$0A00`) |
| `$0B00-$0FFF` | 408 | PMG (PMBASE `$08`, single-line: missiles `$0B00`, P0-P3 `$0C00-$0F00`) |
| `$1000-$13FF` | 276 | map/standings text and DL `$1394` |
| `$1400-$1FFF` | 16 | map bitmap marks (driven road) |
| `$2000-$3FFF` | 5,350 | road bitmap (driving screen) |
| `$7300-$78FF` | 188 | standings tables, dashboard digits `$7556-$7564`, route `$7519` |
| `$7C00-$7FFF` | 172 | buffer filled from `$2000-$23FF` by the disk code at `$8381` (opposing field?) |
| `$8000-$BFFF` | 39 | SMC sites (section 5) |

Non-display state is about **224 + 198 + 188 = ~610 bytes**, an upper bound in one way and incomplete in another:
the zero-page 224 includes OS/boot leftovers (bytes the XEX never loaded are compared with 0; the static write-target
count is 170 zero-page bytes), and the runs did not include pump, night, hazard legs, name entry or U.S. Tour.
**Biggest unknown: the standings.** They are kept as screen text in about `$7300-$78FF` (DL pointers per route
`tab_793E`/`tab_7942`: `$77F1`, `$782C`, `$77D0`, `$7810`); only 188 bytes changed live, but all 4 route tables must stay
writable for a session: up to ~1.5 KB as text, ~1 KB if stored compactly (10 rows x 4 routes x ~26 bytes: name 17, date 4,
time/score). **Zero-page pressure:** the game uses 170-224 zero-page bytes; GBDK's runtime and the Stage 0 kernel also
need zero page, and carried-over asm prefers zero-page addressing. Plus what the port needs for the map marks and its
own NES buffers. Display memory (road bitmap, PMG, text, DLs) becomes
VRAM/OAM/tables on the NES, so it does not count against the 2 KB CPU RAM in the same way; the Stage 0 kernel tables
(306 bytes) do. Options for G1 (user's decision): fits with care in 2 KB if the standings stay small; else SRAM (also for the disk save).

### 6d. Pad mapping inputs (G6)

Inputs found: fire = throttle; stick up with fire up = shift up; stick down with fire up = brake (port: second button,
user); left/right = steer; START (new game), SELECT (standings / route select), OPTION (starting hour, repeat every 48
frames); keyboard Y/N on the standings (disk field, race this route), Y/N SAVE TO DISK, any key to race again, name entry
(17 characters A-Z 0-9 + 4 date digits, Backspace). The NES pad has no third console key: SELECT STARTING TIME and the
route select need a menu or a button combination; name entry needs a letter picker.

### 6e. PMG (static summary; deep RE in Stage 3)

PMBASE `$08`, single-line. The DLI kernel repositions the missiles (`HPOSM0-3` at `$8D72-$8D84`, roadside object pieces,
spacing `tab_9F54`) and the players per road band; the VBI sets `HPOSP0/P1 = $31 / $31+$70` (horizon objects, moved every
32 frames) and `COLPM0/1` by `$42`. Collisions are latched by the DLI (`$0F` P1PL, `$10` M0PL|M3PL). The per-band
multiplexing of the traffic cars is not yet traced.
