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
| Stick left/right | steering (semantics TBD) | snapshots |
| Stick down | **brake** (user). Seen: 60 frames of stick down from `$5F=$1F` (62 mph, gear 1) -> 0 mph and gear 0 (coverage `drive/brake`, `cov_brake.png`); the deceleration rate is step 4. On the NES it goes on the second button (user, G6 input, section 3b) | user |
| START | attract -> map (timer 08:20) | snapshots |
| SELECT | attract -> standings / route select | snapshots |
| OPTION | attract -> map with `SELECT STARTING TIME` (timer 07:00, different first leg); on the standings screen it did nothing while a Y/N prompt waited | snapshots |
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

- **Timer out / arrival** (section 5): `$A5E4` (dashboard timer `$38:$37` = 0, or ET cap) sets `$5C=0` and starts a
  tune: probably game over. `$A66D` after a tune carries the remaining timer to `$A2/$A3` and returns to the map
  with `city_from = city_to`: probably arrival. Confirm both live (step 4).
- **Answered (section 5a):** fuel `$23`; the survey stop was a blown engine; `PUSH TO PUMP` is one shared state for an
  empty tank and a blown engine, and the pump repairs/refuels both. Still open there: the unexplained slowdown that
  dropped the gear 3 -> 0 between frames ~3943 and 4273 of the survey-like run with no stick down (crash or off-road?
  probe the collision latches `$0F`/`$10` and `$69` with finer sampling when steering/collisions are RE'd); the exact
  rpm (`$AC` at `$A937`) per gear/speed; leaving the pump; what the station costs besides time. A natural empty tank
  (no poke) is still to be run once. While pushing at the `$10` cap the gear read 1 although `$A5A1` and `sub_7B50` force 0
  (something later in the frame sets it). `$7B` bit7 = right rests on the code plus one observation; a left-side station
  has not been seen. `screen_enter` resets fuel to `$2A`: watch `$23` in the arrival probe (full tank each leg?).
- Code reached only statically (~1,150 instructions, no `*` in the listing): police, name entry
  (`$BC05`), night/snow, end of leg. Each gets a live trace when step 4 reaches it. The station/pump/push code is
  covered by the `pump` coverage run (reached by poke).
- End of leg, game over, police: not reached yet (need the state variables from step 4).
- Day/night/snow selection rule and the other conditions (section 3a); clock rate.
- `SELECT STARTING TIME` (OPTION): how the time is chosen and how the race starts from it (probably the start of the
  in-game clock, which drives day/night).
- U.S. Tour rules; "FIELD 0" / opposing field from disk (the port has no disk: candidate for gate G6/G1 decisions).
- Steering model; brake strength; random source (G7); RAM use; PMG multiplexing.

## 5. Code map and state machine (Stage 1 step 3, 2026-12-03)

**Listing:** `docs/atari_disasm_0400_1fff.txt`, `_4000_7fff`, `_8000_9fff`, `_a000_bfff` + `docs/atari_disasm_index.txt`
(subroutines and callers, coverage phases, hardware accesses, SMC sites, overlaps). Generated by
`python -I tools/disasm_trace.py` (recursive descent over `road_race_entry_0000_bfff.bin`) from the roots `$A010`/`$8D34`/`$BD24`
plus every PC executed in `tests/data/atari_coverage.json` (`python tools/atari_coverage.py`: instruction
profiler per phase; runs `drive` (attract, map, drive, steer, brake to 0 mph, throttle, idle), `police` (radar warning, police stop), `blown`, `consol` (standings, Y/N keys, OPTION), `pump` (empty tank by poke, coast, push, gas station, refuel, drive off; section 5a). Phases are named after their input; the end-of-phase screenshots `build/coverage_scratch/cov_*.png` and the zero page in the JSON show what happened. **Not covered yet:** end of leg, game over, night/snow, name entry).
Hand names and comments go in **`docs/atari_labels.json`**, never in the generated listings.
Decoder spot check against Altirra's own `disasm()` on live memory: 360 instructions, 0 mismatches.

**Code layout** (bytes reached as code / data): `$A000-$BFFF` 8,147 / 45 (game logic, VBI, map, standings);
`$8000-$9FFF` 2,237 / 5,955 (helpers, DLI kernel `$8D34-$8FFF`, tables); `$4000-$7FFF` 526 / 15,858 (helpers
`$79DF-$7BCC` incl. keyboard/console, the rest graphics/screen data); `$0400-$1FFF` **no code** (data, display lists,
PMG at `$0800` (PMBASE `$08`); the SIO remnant at `$049E` is never run). 5,278 instructions found, 4,300 of them seen executing.
The logic is mostly **inline code joined by `JMP`**: only 44 `JSR` targets exist.

**Frame structure.** `cold_start $A010` -> `warm_start $A015` (hardware clear, display lists, road LMS table,
`VDSLST=$8D34`, `VVBLKI=$BD24`, `NMIEN=$40`) -> `screen_enter $A250` -> main loop: `frame_wait $A26E` spins on `$0E`
until the DLI stores 0 there (`$8EB3`), then `frame_logic $A272` runs once and every path ends with `JMP $A26E`.
The DLI also latches collisions into `$0F` (P1PL) and `$10` (M0PL|M3PL) before `HITCLR`.

**Mode variables** (live: `tools/atari_state_trace.py`, plus the writers in the listing):

| Byte | Values | Writers |
|---|---|---|
| `$3E` mode | `$00` attract demo; bit7 = map shown; map -> drive is `CLC/ROR` (`$80` -> `$40`). START/OPTION do `SEC/ROR`: START `$80`; OPTION `$80`, `$C0`, then START `$E0` and drive `$70` | `$A3EF` START, `$A4FE` OPTION, `$BA4F` map -> drive, `$A699` back to the map |
| `$5C` player_game | `$FF` player game, `$00` attract demo (6,000 attract frames: stays `$00`, `$3E=$00`) | `$A3D1` START, `$814A`, `$A5E4` |
| `$077E` standings_flag | bit7 = standings / route-select screen | `$A436` SELECT, `$B857` |
| `$5D` tune_step | 0 = off; tune sequencer | `$8020`, `$A4F1`, `$A5E8`, `$AAD7` |

**Dispatch in `frame_logic`:** input (`$A280`, skipped while `$077E` bit7) -> speed/random/collision (`$A2E7`) ->
`console_keys $A39F`: START -> `start_pressed $A3BE` (new player game, map); SELECT -> `select_pressed $A430`
(standings: a **blocking loop**, not per frame, until Y -> `route_accept $BCF5` -> `warm_start`); OPTION ->
`option_pressed $A4D0` (starting time) -> `clock_update $A51B` -> `$3E` bit7 ? `map_frame $B7DA` : driving
(`$A566`: time of day, tune, `drive_frame $A6D2`, ... `drive_tail $B7CD`, odd frames `dash_digits $BA5A`).
Map: `map_select_dest $B8A7` matches the stick against 8 directions (`$910E`) to pick the next city (`$3D`)
and sets the leg timer `$38:$37` = carried-over time `$A3:$A2` + the leg allowance (`$87D8`/`$87E8`, BCD, seconds wrap at 60); fire -> `map_start_drive $B9B8` (leg setup, `CLC/ROR $3E`).
VBI `$BD24`: standings -> DL `$1394` and title colour cycling; otherwise `DLISTH` = `$07` (map) or `$0A` (road), sound clicks from `$03`.

**State variables named so far** (all in `docs/atari_labels.json`): `$02` frame counter (VBI), `$1F` gear, `$5F` speed,
`$71:$72:$73` elapsed time BCD (+1 every 32 frames, sec 00-59), `$74/$75` time of day (sub-counter -1 every 4 frames;
`$75 = $79*4` at START), `$79` starting-time index (OPTION decrements, default `$0F`), `$7519` route 1-4, `$3C/$3D`
city from/to, `$5A/$5B` software random, **`$38:$37` dashboard timer** (BCD mm:ss, counts down also when stopped:
the screenshot shows `timer 07:32` while RAM holds `$38=$07 $37=$32`; when it reaches 0, `timer_out $A5E4` clears `$5C`, probably game over, TBD
live), **police**: `$17` bit7 with `RADAR WARNING` (`$81`, from ~156 mph), `$C1` + `$15=$C0` when stopped (`OK, WISE GUY!!`,
speed/gear forced to 0 by `$AC77`); seen at full throttle in gear 3 from the leg start (`shots/atari/police/`, coverage run `police`).
`$5F` x 2 = mph on the dashboard (66 -> 132 mph). Units and rules of the clock are step 4.

**Randomness (G7 input):** a software 16-bit shift generator in `$5A/$5B` (`$A2F8`, every driving frame) **and**
POKEY `RANDOM` reads at `$83EF`, `$AD83`, `$B2D5`, `$B2F7`. What each one drives is step 4/5.

**Self-modifying code: 38 instructions** (index section "SMC total"): every absolute write into code found statically,
27 of them also seen changed live; no indexed stores into code. DLI immediates `$8E25`/`$8E2C`/`$8F0F`/`$8F14`/`$8F23`/`$8F28`/`$8F80`/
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
10 OK, WISE GUY!!, 11 FILL'ER UP?, 12 GAS ON RIGHT, 13 CITY LIMITS. Priority (first match, `$BEEA-$BF67`): tune playing (WELCOME),
police stopped at 0 mph (7 / 10), at the pump (11), GAS ON sign (8 / 12), dead car (`$1B` bit6: OUT OF GAS if `$23=0` else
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

**Dashboard timer:** `$38:$37` -1 every 32 frames (`$A9CE` -> `sub_844D`), so a dashboard "second" is 32 frames (1.875 per real second).

**Input registers:** stick `PORTA` (`$A280`, `$A7DE`, `$AADC`, `$B192`, `$B511`, `$B8A4`), trigger `TRIG0` (8 sites),
`CONSOL` (`$A298-$A3A6`), keyboard `KBCODE` + `SKSTAT` bit 2 (key down) at `$7BCC-$7BD3` (Y/N), `$BC38-$BC4D` (name entry).
