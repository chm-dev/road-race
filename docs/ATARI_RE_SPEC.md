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
- **Answered 2026-12-04 (sections 5c, 5g, 5i-5k, 6a):** steering (exact per-frame model, live), rain = longer contact
  skid, `$34` flags, dashboard dials/digits (live), map clock dial drawing, standings format (1,000 bytes), U.S. Tour
  ranking/MILES column (live by poke) and route mode `$35`, engine-blown and pump beeps (live).
- Still open: the place line (`$84CE`, static), the Tour `#$34` branch (believed unreachable), a left curve (`$5E` bit7 clear) in the steering check, police-stop sounds, random source (G7), PMG
  multiplexing. Note for old observations: a value read right after a frame gate can mix two logic frames (section 5i),
  which may explain the gear 1 seen while pushing (above).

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
(`$A566`: time of day, tune, `drive_frame $A6D2`, ... `drive_tail $B7CD`, then `dash_digits $BA5A` on the
`road_dl_build` frame only: `$2F` bit7 clear, see "Frame parity" below).
Map: `map_select_dest $B8A7` matches the stick against 8 directions (`$910E`) to pick the next city (`$3D`)
and sets the leg timer `$38:$37` = carried-over time `$A3:$A2` + the leg allowance (`$87D8`/`$87E8`, BCD hours:minutes, minutes wrap at 60); fire -> `map_start_drive $B9B8` (leg setup, `CLC/ROR $3E`).
VBI `$BD24`: standings -> DL `$1394` and title colour cycling; otherwise `DLISTH` = `$07` (map) or `$0A` (road), sound clicks from `$03`.

**Frame parity (driving; listing + measured 2026-12-04, `docs/FEASIBILITY.md` "Stage 4: Atari odd/even credits
(measured)": Altirra NTSC, 3,160 frames, DMA-free cycles, `tools/atari_credits.py` -> `tests/data/re_credits_*.json`).**
`$2F` (`odd_frame`) bit7 toggles every driving frame. Despite the label name, three tests split the work. Bit7 set
(**odd**): `$B554 BMI` -> shape copy `$B55B`. Bit7 clear (**even**): `$B5EF BPL road_dl_build` and
`$B7D0 BMI frame_end`, else `JMP dash_digits`.
- even (`road_dl_build $B5F9` frame): geometry + accumulate + DL build, **and `dash_digits $BA5A`** (5j).
- odd: markings (7b), a full `road_geometry` pass feeding the object projection (7a) and the P2/P3 shape copy (7c).
- both: `$B508-$B553` (below) and `skyline_rows $7AF8`.

`$B508-$B553` (static read, purpose not checked): it is reached from both paths, via `JMP` at `$B40F` and `$B416` and
by fall-through after `road_markings`. Then `$B554` branches on parity. While `speed != 0` and `skid $69 = 0`, it
cycles `$7A` 0-2 at the frames where `tab_912B[gear] & frame_ctr = 0` and stores `$3C`/`$BD` to `$0CAC`. Then it
always copies 3 bytes from `$9400 + tab_9626[Y]` to `$0CB4-$0CB6`, which is P0 memory. Y is `$7A`, or 0 when
stopped, skidding or gated. Attract mode adds a
`TRIG0`/`PORTA` gate at `$B50A-$B518`. Measured cost: mean 100 / max 141 cycles (even-frame column; FEASIBILITY also
lists it among the odd frame's largest items).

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
| **Station spawn:** the GAS ON sign flag `$20` bit7 is set when the hi nibble of `$3A` changes (every 100 miles to go; `AND #$F0` / `CMP $A8` at `$AA56`) (`$AA72`; while pushing, `$1B` bit7, also after 3 changes of the units digit, counted in `$1A`). The next roadside object (spawned at `$B29C` when the `$6B` step counter, driven by distance `$2C -= speed*2`, wraps its low 3 bits) is then the station: `$21 = 2`, side `$20` bit0 flipped, copied to `$7B` bit7. Otherwise `$21` is random scenery (POKEY `RANDOM` `$B2D5`, odds by city: G7 input) | `$B280-$B2EC` | `$20=$80` then `$21=2`, `$7B=$83` at frame 3363; pump drawn on the right |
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
| **dial** | map clock dial (bottom left): `$79=$0E` hand at 12, `$0B` ~4, `8` ~9 (three screenshots), i.e. **~1.5 h per hour step, decreasing `$79` = later**, 16 steps = 24 h. **Drawing (2026-12-04):** `sub_83F9`, called only from `sub_8000` (START, OPTION, every leg start), copies a whole 8x9-pixel dial picture (2 mode-E bytes x 9 rows, stored bottom row first) for `$79` into the map bitmap at `$1DA3 + $20*row`; pointers `tab_443A` (hi) / `tab_444A` (lo), 8 pictures (`$79` and `$79+8` share one, 45 degrees per step). So the map dial does not move while driving; it shows the hour of the last leg start | `sub_83F9`, `sub_8000` | `opt_*.png`; live RAM diff over 3 OPTION presses: only `$1DA4-$1E04` (+ icon blink) changed |
| **cycle** | while driving tod visits `$3F..$24` and `$17..$00`: 52 steps = **53,248 frames (14.8 min) per day**. Hours 8, 7, 6 (tod `$23-$18`) are skipped: reachable only as a starting hour via OPTION, then time runs down through them | - | - |
| **night** | `$79` 3-8 (sky `$03/$04`, ground `$42 = 0` = black, dim car colours). Natural night (`$79` 5..3, tod `$17-$0C`) lasts 12 steps = **12,288 frames (3.4 min)** | `scene_colours $AF4B` | by poke: black ground, white road edges (`clk_night17.png`) |
| **sky** `$00` (COLBK via VBI) | `tab_9211[$79]`: 0-1 `$86`, 2 `$84` (dawn), 3 `$04`, 4-8 `$03`, 9 `$40`, 10 `$84`, 11-15 `$86`; VBI override for tod `$2A..$24` (sunset ramp `tab_90F2`): `$84 $84 $74 $64 $54 $44 $34` (not in fog) | `$AF7F`, VBI `$BE13-$BE3B` | `$00` = `$86/$84/$40/$03` seen; sunset purple `clk_sunset28.png` |
| **ground** `$42` | day (`tab_90FE[$79] != 0`): terrain colour `tab_90FE[$30]` (`$30` 9 `$E0`, `$0A` `$14`, `$0B` `$E2`, `$0C` `$C0`, `$0D` snow `$0E`, `$0E` fog `$02`); night: 0; fog: always `$02`; **snow at night: `$42=6`**; `$77 = $42*8` (bit6 = snow) | `scene_colours` | `$42`: `$14` day, 0 night, `$0E` snow, `$02` fog |
| **skyline colours** (2026-12-04, static; `docs/CITY_SKYLINES_PER_CITY.md`) | VBI `$BE78-$BECB`, only once `skyline_rows $33 != 8` (from the first rise step): fog (terrain `$0E`): COLPF0 (`$13`)/COLPF1/COLPF2 all `$04`; else per `city_to $3D`: day `skyline_colpf0/1/2_day` (`tab_4592/45AB/45C4`), night (`$42` = 0 or 6) `skyline_colpf0/1/2_night` (`tab_45DD/45F6/460F`; `tab_45F6` is all 0, so value-2 pixels are black like the sky). While `$33 = 8` the horizon colours `tab_91E1/9201/91F1` apply (7c) | VBI `$BE83-$BEA6` | Albuquerque day only (render check, 7d); night/fog/other cities static |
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
| RAIN (`$32=2`) | Houston-New Orleans, New Orleans-Atlanta | as above; collision value `$92/$82`. **Slippery = a longer skid on contact (live, section 5i):** 17-24 frames of forced sideways push with the stick ignored, vs <= 8 frames on the other hazard legs. No other grip/steering change found |
| STEERING TEST (`$32=3`) | Detroit-Cincinnati, Dallas-Houston | as above; object table switch `$ADA8` (`$5E=0` away from the city) |
| ROAD CONSTRUCTION (`$32=4`) | Minneapolis-Denver, Phoenix-El Paso | as above; live: yellow barricades on the road |

**Hazard collisions** (`$A344-$A392`): P1PL contact with `$32 != 0` -> speed -4 per contact frame when `>= $10`, `$69 =
tab_1066/106B[$32]` (`$50/$40`, rain `$92/$82`), auto gear. Live (by poke on the map: `$3C`, `$B3` = row, stick, fire;
no steering input): condemned/steering/construction hits set `$0F=4/8/C`, `$69=$50`, speed `$11 -> $0F`, gear 0; the held
throttle in gear 0 then blew the engine. With `$32 = 0` the same contact is a traffic crash: speed = 1 (or the police stop, section 5f).
Hazard (`$32`) and terrain are independent (Minneapolis-Denver is plains + construction). Coverage runs `leg_snow`, `leg_fog`, `leg_condemned`, `leg_rain`, `leg_steering`, `leg_construction`.

## 5e. Speed model: throttle, coast, brake, off road, crashes (Stage 1 step 4, 2026-12-03)

> **Superseded in detail by `docs/STAGE5_SPEED_RE.md` (Stage 5 step 1, 2026-12-05; model `tools/atari_speed_model.py`,
> 0 mismatches on 13 bytes over `tests/data/re_speed_*.json.gz`).** Corrections to the table below: auto gear does **not**
> run "whenever the speed fell": it runs on brake (with the speed *before* the -1), on every `offroad_gate` call, after a
> collision (`$A39C`) and on the attract creep, never on coast / dead-car slowdown / push decay. While skidding (`$69 != 0`)
> throttle, brake, shift and lock countdown are skipped. Stick up with fire held (lock 0) forces rpm `$AC = #$13`
> (over-rev in gears 0-2, ENGINE BLOWN after 128 frames). Shift = exactly up (no diagonals), lock set even in gear 3,
> holding up re-shifts every 43 frames. Off-road floor `#$12`/`#$13` depends on the **speed's** parity, not the frame's.
> Gear 0 never lugs; gear 3's cap `$7F` is unreachable (absolute cap `#$78` first). No `$2F` parity gate in the speed code.
> Leg start `sub_8000` also zeroes car lateral `$29` (`$801C`; found by the builder, static). Car x `$3F` / mask `$27`
> (`$B177-$B1D8`) run every frame on both parities after the geometry pass: 0 mismatches on 4,930 live frame pairs +
> 32,768 exhaustive cases against the original bytes (`tools/host_car_x.py`).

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
| **Steering** (exact per-frame model, section 5i): step from speed (capped `$58`) with a 16-frame dither, halved on snow, fixed while skidding, none at 0 mph; added to lateral `$29` and view `$6D`; curve push from `$5E`; car x `$3F` = f(`$29`), clamped `$38-$B8` | `steer_input $AADC`, `$AB1C-$AC75`, `car_x_from_lateral $B173` | **live: 0 mismatches in 3,591 frames** (`tools/atari_steer_model.py`) |

**Survey slowdown: live-verified** (replay of the `survey` input, every 5 frames, scratch `survey_slow.json`): the
90-frame `joyfire:left` put the car off road (`$25=$FF` at frame 3558, x `$62`), speed `$3C -> $1A` with auto gear 3 -> 2 -> 1;
back on the road the throttle stayed down in **gear 1 (no automatic upshift)**, rpm high -> over-rev `$19` -> `$80` at frame
3873 (ENGINE BLOWN), then -1 per 16 frames to 0 mph (frame 4388). No crash involved. The player must shift up again after
any slowdown.

## 5f. Police (Stage 1 step 4, 2026-12-03)

> **Traffic objects, spawn, geometry pass and projection: `docs/STAGE5_TRAFFIC_RE.md`** (Stage 5 step 2 groundwork,
> 2026-12-05; model `tools/atari_traffic_model.py`). Projection outputs 0 mismatches on 2,469 live odd frames; POKEY
> RANDOM call sites `$AD83`, `sub_83EF`, `$B2D5`, `$B2F7` with their odds; up to 7 objects reachable (projection worst
> 1.95k). Correction to the hazard table above: Road Condemned and Rain (`$32` = 1/2) use the normal type rule with
> `$76 = 0` and a density cap of 1/0; only Steering (`$32 = 3`) and Construction (`$32 = 4`) use hazard tables.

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
(no increment when the element is already marked). The race-end branch `$B954` ran.

**Tour details (2026-12-04, static + one live finish by poke):**
- **`$35` = route mode** (set at `warm_start $A208` and START `$A400`): `$04` on routes 1-3, `0` on the U.S. Tour after
  START, `$80` on route 4 before START (attract/standings; live). The map ORs it into the stick nibble (`$B8A9`): bit2 set
  = "left released", so on **routes 1-3 the west directions are folded away** (stick codes `tab_910E` = E A B 9 D 5 7 6:
  up-left -> up, left -> nothing, down-left -> down); the Tour allows all 8 directions. `$35` bit7 also selects COLPF3
  `$02` (else `$8C`) in the map DLI (`$8F68`). `$35<<1 == 0` = Tour rules in `race_end_check` and `sub_8000`.
- **The `#$34` branch** (`sub_8000 $80A4`, every leg start on the Tour): `$36 >= $34` -> `ROR $35` (= `$80`) and the FROM
  line shows the start city. With one count per city (`$1A` + 25 = `$33`) and the race ending on the map at `$33`, it
  is not reachable in normal play (static; probably a leftover).
- **Live finish** (`tests/data/re_tour_finish.json`, timeline in the file; route 4 by N x3 + Y, START, one leg, **by poke**
  `$36=$32` + distance `0:03`): arrival -> `$36 = $33` -> `$5C = 0` (RACE COMPLETED) -> final standings with
  `YOUR TIME 000:19`, rank 1, the row shows **MILES = total miles `$6E-$70` (00834)** and the 10th row dropped. So the
  Tour is ranked by ET like the other routes (section 5k); MILES is only displayed.
- **Place line** (status line 4, `field_place_tbd $84CE` at each leg end, static): routes 1-3 compare your average speed
  with each record at this city (checkpoint tables `tab_8D17/8D1A`); the Tour compares (cities x2)/ET with each record.
  Not traced live.

## 5h. Natural runs (no poke, 2026-12-03)

`tools/atari_autodrive.py` (closed-loop: steer toward `$26`, shift at the gear caps, coast above `--vmax`; coast holds speed).
- **Natural arrival:** LA -> Albuquerque at 10:30 start, cruise `$40` (128 mph): arrival tune at frame 11,938 after the
  leg start, fuel `$29 -> $0C` (~410 frames per unit at `$40` in gear 3), timer 8:12 -> ~2:00, tod `$3C -> $31`. No radar
  (traffic speed `$45`). Data `build/state_trace_scratch/autodrive1.json`.
- **Natural empty tank:** same start, `--vmax $3C` (the autopilot then stays in gear 2 at `$3C`, coasting most of the time):
  fuel `$29 -> 0` in ~6,100 frames (~150 frames per unit in gear 2 vs ~410 in gear 3 at about the same speed: rpm-driven
  burn, section 5a), 426 miles still to go; then `$1B = $40` (OUT OF GAS, coasting dead), speed `$3C -> $2D` in 240 frames
  (-1 per 16, section 5a). Data `autodrive2.json`. So at ~`$3C` in gear 2 (the autopilot never shifted to 3 because `--vmax $3C` is below its shift point `$3E`) a full tank does not last the 834-mile leg; at `$40` in gear 3 it does (run above).

## 5i. Steering, contact skid and rain (2026-12-04, live)

Traces by `tools/atari_re_drive.py` (one frame per step, NTSC): `tests/data/re_steer.json` (default leg, scripted
left/right/diagonals with throttle, coast and brake), `re_steer_snow.json` (snow leg Billings -> Denver by poke on the
map, autopilot with weave, roadside crashes), `re_rain_drive.json` (rain leg Houston -> New Orleans by poke, autopilot
with weave, 20 hazard contacts, POKEY). **Sampling note:** the frame logic straddles the emulator's frame gate, so a
sample taken after frame N holds some values of frame N's logic and some of frame N-1 (the dial check needs the
previous sample's inputs, the steering check the current one; both exact).

**Steering model (`steer_input $AADC`, `sub_93AD`; exact):** `s = min(speed,$58)`, `a = s>>1`, `a >>= 1` on snow
(`$77` bit6), `a = $0C` while skidding (`$69 != 0`), `a = max(a,8)`; dither `D = tab_9273[frame_ctr & 15]` (bit-reversed
0..15); step `$A8 = ((a>>1)+D)>>4`, curve push `$AB = ((a>>3)+D)>>4`. Per frame: **stick left `$29 += $A8`, right
`-= $A8`** (diagonals count; up/down and the trigger do not matter), nothing at speed 0; near curve (`$5E` bit6):
`+$AB` if `$5E` bit7 else `-$AB`. `+$29` = car moves left (car x `$3F` falls). The `$27` mask is `$FF` in a player game
(0 in the attract demo; it changes at the x clamps `$38/$B8`, frames there not modelled). **Live: `tools/atari_steer_model.py`
0 mismatches over 1,092 (`re_steer`) + 2,499 (`re_steer_snow`, snow halving and 449 skid frames) frames.** Not covered:
a curve with `$5E` bit7 clear (only `$C0` curves occurred), speeds above `$58`. Average step: ~speed/64 per frame (min 1/4).

**Contact skid `$69` (renamed `skid`):** set by a collision, then **the stick is ignored and the car is pushed sideways
at the fixed `a = $0C` step** (`$69` bit4 set: `+$A8`, i.e. left; clear: right) plus the curve push. The low nibble
counts down every 8 frames (`$A5B3`, `frame_ctr & 7 == 0`); at 0 the byte is cleared. Bit7 only picks the sound.
| Cause | `$69` | Duration | Speed |
|---|---|---|---|
| hazard contact (P1PL, `$32 != 0`), **rain** | `$92` (view `$6D` >= 0) / `$82` | low nibble 2: **17-24 frames** after the last contact frame (each contact frame reloads it; live 17-29) | -4 per contact frame while >= `$10`, then `auto_gear` |
| hazard contact, condemned / steering test / construction | `$50` / `$40` | low nibble 0: cleared at the next 8-frame tick, **1-8 frames** (static; earlier live runs saw `$69=$50`) | same |
| traffic car (`$32 = 0`, no radar) | `$80`/`$90` ORed with `tab_9320[speed>>4]` (`$0B-$0F`) | 11-15 ticks, ~90-128 frames (static) | speed = 1 |
| roadside object (M0/M3) | `$8F` / `$9F` (`$7B` side) | ~120 frames (live snow run: `$8D` counting down) | speed = 1 |

**Rain, live:** every contact gave `$69=$82/$92`, `$0F = $04/$0C`, speed -4 per contact frame (`$30 -> $20` typical),
a 17-29-frame slide of 6-14 lateral units away from the road centre whichever way the stick was held, sound AUDC1 `$C5`
(4-bit poly, volume 5) with AUDF1 `$0A/$0B` (frame parity) while bit7 is set. **That longer skid is the whole "wet,
slippery road" effect** found: the steering code reads `$77` bit6 (snow) but nothing reads the hazard type except the
collision (`tab_1066/106B`), the object pick (`$AD87`), the band colours (`tab_1046/104B`, DLI `tab_1056/105B`) and the
road sound (`$A6EC`). Hazard (`$32 != 0`) legs also have no traffic cars and no radar (section 5d/5f).

**`$34` city_near (live, `road_trace_city*`):** bit7 set every frame while `$3A < $13` (`$A9DD`); once the skyline is up
`curve_step` RORs a 1 in from the top each step (`$80 -> $C0 -> $E0 ... $FF`). Only bit7 (horizon wrap off, traffic class
+1, far curve forced) and `!= 0` (`$ADA8`: steering-test legs keep their curves only near the city; elsewhere `$5E = 0`) are
read. Cleared by `sub_8000` (leg start) and START/OPTION.

## 5j. Dashboard: dials, digits, odometer (2026-12-04, live)

All in `dash_digits $BA5A`, run at 30 Hz on the **`road_dl_build` (even) driving frame only**: `drive_tail`
`$B7D0 BIT $2F / BMI frame_end` (bit7 clear), the same test as `$B5EF BPL road_dl_build`. This was corrected
2026-12-04 from "odd" by the measured credits (section 5 "Frame parity"). The `dash_digits` work the NES does not
redo costs **1,229 / 1,238 / 1,262** cycles (min/mean/max): timer, odometer glyphs, needle shape copies and mph
digits. The needle steps `$BB21-$BB4D` and `$BB5C-$BBA9` + tail cost 71 / 78 / 131 and the NES keeps them. Live trace
`tests/data/re_dials_drive.json` (default leg, accelerate to `$40`, cruise, brake to 0), checked by
`python -I tools/atari_dials.py --check tests/data/re_dials_drive.json`: **0 mismatches** in 849 update frames
(154 needle moves, all on one frame parity; HPOS SMC values checked every update). Needle shapes:
`python -I tools/atari_dials.py` -> `tests/data/atari_dial_needles.json`.

| Item | Rule | Where |
|---|---|---|
| **Needle shapes** | 44 shapes x 21 rows (one player byte per row), pointers `tab_43E2` (hi) / `tab_440E` (lo); index 0 = up, 11 = right, 22 = down, 33 = left (clockwise, 360/44 degrees). Pivot row 10: shapes 0-21 pivot in the left pixel column, 22-43 in the right one, so the player moves 7 colour clocks between the halves | data `$4100-$43E1` |
| **mph needle** | player 1, 21 bytes -> `$0DBE-$0DD2` (single-line PMG, beam 190-210), COLPM1 `$1C`, HPOSP1 (SMC `$8F29`) `$98` if pos < `$16` else `$91`. Position (SMC `$BBAB`, 0..`$2B`) moves **one step per update** toward `target = (speed>>2) + $1A mod $2C` (speed 0 -> `$1A`, down-left; `$40` -> `$2A`; 240 mph -> `$0C`): target > pos -> +1 unless target >= `$16` > pos (then -1); target < pos -> -1 unless target < `$16` <= pos (then +1); wrap `$2B` <-> 0 | `$BB5C-$BBC7`, DLI `$8F28` |
| **rpm needle** | player 0 -> `$0CBE-$0CD2`, COLPM0 `$4C`, shape = pos + 4, HPOSP0 (SMC `$8F24`) `$6C` if pos < `$12` else `$65`. Position (SMC `$BB4F`) +-1 per update toward `target = $BB22 >> 1`, `$BB22 = $54 - $AC` (rpm byte, written every frame at `$A906`; 0 while pushing, `$1B` bit7); drawn clamped to `$24` (shape `$28`) | `$BB21-$BB59`, `$A8FB-$A906` |
| **rpm digits** | `$7556/$7557` = BCD of `2 x min($54-$AC, $31)` via `tab_8C26` + the fixed "00": idle `$AC=$52` -> 0400, `$AC=$0B` -> 9800 (every frame, `$A90F`) | `$A90F-$A926` |
| **mph digits** | `$756B-$756D`: hundreds = speed div `$32`, then `tab_8C26` (x2 in BCD) | `$BBC9-$BBF8` |
| **timer** | `$7560/61` hours, `$7563/64` minutes (BCD via `digit_chars $1036`); player game only | `$BA60-$BA8D` |
| **odometer** | miles to go: hundreds/tens/units/tenths as redefined characters `$7338/$7340/$7348/$7350` (charset `$7000`, CHBASE `$70` in the dashboard; the thousands '0' is fixed text), 8 glyph rows copied from a vertical digit strip at `$7400 + digit*8 + roll`. Roll: tenths `tab_8C58[dist_frac>>4]` (7..0); units `tab_8C62[tenths]` (0..7) always; tens the same but only while units = 9; hundreds only while tens = units = 9; on the map (`$3E` bit7) tens/hundreds do not roll. **Strip order** (`odo_digit_strip`, load image and RAM): digits 0-9 at `$7400 + 8d`, then a second 0 at `$7450` (rows 1-6 drawn, rows 0 and 7 blank), so the 9 -> 0 roll reads on into a 0 | `$BA90-$BB1F` |
| **rpm digit box (P3)** | P3, quad width, colour `$80` (data `$0F`, rows 192-199: study render, unverified here). HPOSP3 (SMC `$8F10`) = `$40` (shown) normally and after a blow-up, **blinking 0/`$40` (frame bit1) while over-revving** in gear 0-2 with the trigger down: the "rev warning" is the rpm box itself blinking (`docs/DASHBOARD_G4.md`, 0-px render of 52 dumps) | `overrev_check $A8F8`, DLI `$8F0F` |
| **timer box / mph box** | timer box = P2 quad, HPOSP2 `$6C`, colour `$80`; mph box = M2 + M3 quad (HPOS `$AB`, `$A3`), colour COLPM2/3 = `$80` (SIZEP2/3 `$FF`, SIZEM `$F1`). Digits in the boxes: GTIA hi-res rule, COLPF1 `$0A` luminance with the box hue = `$8A` (study) | DLI `$8EDA-$8F20` |
| **fuel gauge** | missile 1, normal width, colour COLPM1 `$1C`, at HPOSM1 = `fuel/2 + $34` (fuel 0..`$2A`; rows 190-199 per study); gauge chars `$3A/$3B` at `$757E/$757F` flash with frame bit 3 below 8 units | DLI `$8F01`, `$A95F` |
| **radar light** | missile 0, double width, colour COLPM0 `$4C` (rows 194-199 per study): HPOSM0 (SMC `$8F15`) `$C2`/0 by frame bit1 (2 frames on, 2 off) while `$17` bit7 | `$A97D-$A98B`, DLI `$8F14` |
| **message line** | mode 6 (beam 37-44), narrow playfield (VBI `DMACTL=$31`, `$BF92`): 16 chars from colour clock `$40`; font = OS ROM (CHBASE `$E0` set in the VBI `$BD25`; the DLI switches to `$70` for the road). All text is PF0 and **COLPF0 = `frame_ctr $02` every frame** (`$BF75`), so the line cycles through every colour value. The 27 glyphs used are identical in AltirraOS and the XL OS ROM (study: 36 screenshots, 0 px) | VBI `$BF72-$BF77`, `msg_select $BEEA` |

Needle positions live in code (SMC) and are not reset at a leg start: port them as two variables. The needles lag
the target by one step per 2 frames (e.g. 0 -> 128 mph takes the mph needle 16 steps = 32 frames at least).

## 5k. Standings tables (2026-12-04, static + live)

`python -I tools/atari_standings.py` decodes the default field from the entry image (`--ram` for a RAM dump) ->
`tests/data/atari_standings.json`.

- **One 256-byte page per route:** `$7C00` LA -> New York, `$7D00` Seattle -> Miami, `$7E00` SF -> Washington, `$7F00`
  U.S. Tour (`standings_select_route $846D`: page = `$7B + route`). The `$7C00-$7FFF` "buffer" of section 6c is this.
- **10 records of 25 bytes** at offsets `tab_96B6` = 0, `$19`, ... `$E1`; bytes `$FA-$FF` unused. Record: **name 17 bytes**
  (Atari internal screen code with bit7 set, `$80` = blank), **date 2 bytes BCD** (month, day), **total miles 3 bytes BCD**
  (copy of `$6E-$70`), **ET 3 bytes BCD** (`$71-$73`: hour hundreds, hours, minutes). 250 bytes per route, **1,000 bytes for
  all four** (session RAM for the port unless saved, D18).
- **Rank:** `final_standings_check $B7FD` compares your ET (`$71-$73`) with each record's ET from the top (`tab_96C0`+5);
  first row with a larger ET = your row (ties go below). Same on all four routes (the default fields are sorted by ET;
  route 4 included). DISQUALIFIED: `$AE = $0A` (no row).
- **Insert** (`standings_insert_render $81BD`): rows `$AE..8` move down one record (row 10 is lost), your miles + ET go
  into bytes `$13-$18`, name/date are blanked and then typed in by `name_entry` (17 + 4 digits). Then the 10 rows are
  rendered to the screen text (MPH = miles / ET computed for display on routes 1-3, MILES on the Tour). With `$AE >= $0A`
  the routine only renders.
- **Default field** (from the file; the date column of every record is in April): route 1 2,799 miles, ET 019:18 (ALL
  AMERICAN AL) to 027:59; route 2 3,412 miles, 022:44-032:30; route 3 3,072 miles, 021:11-030:43; Tour 11,021 miles,
  076:00-110:13. "LOAD OPPOSING FIELD FROM DISK" (Y) would overwrite a page by SIO (never run).

## 5l. Map screen: markers, flashing, next destination (2026-12-10)

Details and captures: `docs/STAGE6_MAP_FLASH_RE.md`. Rates, phase and Los Angeles / San Francisco ring positions verified
live; other cities and the race-over state from the listing only.

- Destination arrow = player 2: COLPM2 `$1C` / `$10`, 4 frames each (`$B85D-$B867`, DLI `$8F73`).
- Start ring = player 3 around the current city, shape `1C 22 41 41 41 22 1C`: COLPM3 `$4C` / `$40`, 8 frames each
  (`$B869-$B873`, DLI `$8F78`). City pixel position: `px = tab_94AD[c] - 56`, `py = tab_9516[c] - 90`.
- Picture pixels of value 2 (visited cities) take COLPF1 = `frame_ctr` (`$8FFF`).
- At leg end the game picks the next destination itself (stick right: `$A6CD`, `LDA #$07 / JMP map_select_dest`); on a
  timeout no pick is made.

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
| Clicks / beeps | 4 | `beep_timer $03` (VBI, after its DEC): bit7 clear and non-zero -> AUDC4 `$AF`, AUDF4 `$40` (one frame per count); bit7 set -> AUDC4 = `$03 & $8F`, AUDF4 `$10`; 0 / `$80` -> AUDC4 = `$03` (silent). START `$AF`/AUDF4 `$40`; map destination change `$03=2` (2 frames) | pure / 17-bit noise | VBI `$BDCD-$BDF5` |
| **Engine blown** (live, natural, `tests/data/re_blown_beep.json`) | 4 | `$03=$8F` at `$A8F2`: AUDC4 `$8E, $8D ... $80` (one step per frame, 15 frames), AUDF4 `$10`; AUDC1 drops to `$20` (engine silent) at the same frame | 17-bit noise, volume 14 -> 0 | `overrev_check $A8F2` |
| **Pump: engine repair** (live; blown state at the pump **by poke** `$19=$80`, `tests/data/re_pump_beeps.json`) | 4 | `$03=$FF` at `$A9A1`: 127 frames, AUDC4 sawtooth `$8E..$80, $8F..$80` x8 (volume ramps 15 -> 0 every 16 frames), AUDF4 `$10`; refuelling waits until it ends | 17-bit noise | `pump_fill $A99F` |
| **Pump: fuel click** (live, real play after an empty tank by poke) | 4 | `$03=1` every 8 frames per fuel unit: **one frame** of AUDC4 `$AF`, AUDF4 `$40`, then AUDC4 0; one click per unit up to `$29`. Engine AUDC1 `$20` at the pump | pure, volume 15 | `pump_fill $A9A9` |
| **Contact skid** (live, rain) | 1 | while `$69` bit7: low nibble >= 9: AUDC1 `$0x` (vol = nibble), AUDF1 `nibble^$0F` (static); else AUDC1 `$C5`, AUDF1 `$0A`/`$0B` by frame parity (live). `$69` bit7 clear (other hazards): AUDC1 `$2F`, AUDF1 `$1A`/`$1B` (static) | 4-bit poly vol 5; 5-bit poly | `$A743-$A776` |
| WELCOME tune (arrival) | 1-4 | AUDC `$A9 $AB $AD $AD`, AUDF from `tab_893C/88DC/899C/13C3`, `$60` steps of 3 frames | pure | `tune_play $A60A` |
| SORRY tune (game over) | 1 (+2) | AUDC1 `$AF`, AUDF1 `tab_990E`, `$22` steps of 8 frames | pure | `tune_play` |

Not captured live: police-stop sounds beyond the siren. Captures from 2026-12-04 (above) by `tools/atari_re_drive.py --pokey` (POKEY read after every frame; the VBI writes the beep registers, so a value lasts exactly one frame). Data:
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
| `$7C00-$7FFF` | 172 | **standings pages, one per route** (section 5k; the disk "opposing field" load also lands here) |
| `$8000-$BFFF` | 39 | SMC sites (section 5) |

Non-display state is about **224 + 198 + 188 = ~610 bytes**, an upper bound in one way and incomplete in another:
the zero-page 224 includes OS/boot leftovers (bytes the XEX never loaded are compared with 0; the static write-target
count is 170 zero-page bytes), and the runs did not include pump, night, hazard legs, name entry or U.S. Tour.
**Standings (answered, section 5k):** stored compactly at `$7C00-$7FFF`, 4 routes x 10 records x 25 bytes = **1,000 bytes**
(name 17, date 2 BCD, miles 3 BCD, ET 3 BCD); the screen text in `$7300-$78FF` (DL pointers `tab_793E`/`tab_7942`) is only
rendered from them and need not be kept. **Zero-page pressure:** the game uses 170-224 zero-page bytes; GBDK's runtime and the Stage 0 kernel also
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
multiplexing of the traffic cars: **section 7c** (Stage 3).

## 7. Road rendering (Stage 3 deep RE, 2026-12-03)

Code read first, then checked live on every driving frame of five Altirra traces (`tools/atari_road_trace.py`,
`tests/data/road_trace_{day,night,snow,fog,city}.json.gz`) by the hand-transcribed model `tools/road_model.py`
(`tools/road_validate.py`, results in 7d). **Beam line** = Altirra `beam_y` = DL line + 8: DLI at 69,
horizon 70-82 (13 lines), road 83-184 (102 lines = 51 line pairs), dashboard from 185. "Live" = checked on the traces,
"static" = from the code only. Names in `docs/atari_labels.json`.

### 7a. Display list `$0A00`, the road shape and the horizon

**DL** (all lines wide playfield, `DMACTL=$3F`: 48 bytes = 192 px per mode-E line; live): 29 blank, message
line (mode 6, LMS `$0A05`), 25 blank, DLI on the blank line 61 (beam 69), 13 horizon lines (mode E + HSCROL,
one LMS `$0A0E`), 51 road pairs (mode E + HSCROL, LMS on the first line, the second line continues at LMS+48),
4 dashboard lines (mode 2, LMS `$751A`), JVB. Mode E pixel = 1 colour clock; colours 0 COLBK, 1 COLPF0,
2 COLPF1, 3 COLPF2.

**Picture rule (live, render check 7d).** Displayed wide-playfield pixel p (0..191, p=0 at hpos `$20`) of a line
shows the bitmap's **linear** pixel `4*(A-$2000) + p - HSCROL`, A = the line's fetch address (LMS or LMS+48).
The bitmap is therefore a 48-byte-stride picture (192 px rows) read through a sliding window; the window always
straddles two 192-px rows (7e). Altirra's 336-px screenshot shows p = 12..179 (x = 2p-24), rows = beam-16.

**Road position bytes (live).** One byte p_k per pair k = 0..50 (beam 83+2k, 84+2k), zp `$E5-2k` (odd
addresses `$E5..$81`; the even bytes between hold the per-line slopes and are scratch on odd frames).
`road_dl_build $B5F9` (even frames only) writes LMS lo = `T_k[15-(p>>4)] + base_k` (`tab_1000` columns 1-5,
stride 16: 4 bytes per step) and HSCROL = `p & 15` (stored as `p^$F0` twice per pair in `hscrol_tab $74A6-$750D`,
`$750D` = beam 83 ... `$74A8` = beam 184). Net effect: **window start = C_k - p_k**, one pixel per unit, monotonic.
LMS hi is fixed except pairs 4, 12, 20, 28, 36, 44 (hi = H or H-1 by the sign of `tab_1002`). Pair 0 lo comes
from `tab_0FF4+16n` (no base; for p >= `$F0` that reads PMG P3 memory, not seen live). Pair 9 (beam 101-102,
DL `$0A41`) points into a copy of the rows that would cross the 4 KB boundary at `$3000` (`$2C37`/`$2C67` <- `$3027`,
kept current by the marking code): it shows exactly the natural rows' pixels (live, 7e), so a port can ignore it.

**Pair positions (`road_accumulate $B1E6`, even frames, live).** p_0 = `$7C`; the 26 segment slopes `$7D+s`
(each covers 4 lines from the bottom, 2 for s=0) are expanded per line with a carried fraction
`v = (v_prev & $0F) + slope_s`, and the pair positions are summed upward: two lines per pair, each adding
`pos_delta_tab $0800[v] = -(v>>4)` (8 -> +8). Straight road: slope 8 -> -1 per pair. `$26 = p_50 + $50`
(road reference for off-road/station tests), `$28` = `$40` if p_50 < `$11`, `$80` if >= `$3C`.

**Geometry (`road_geometry $AF85`, live).** 26 slopes from 8 perspective segments (ends `seg_end_tab $9378`: 6,11,15,19,
22,24,25,26 entries); slope = `$BF + 8` with `$BF` = the running curve offset `$97`, which in a curve segment changes
by `curve_inc_tab $9380` per entry (sign by the curve direction) plus `$99` every 4 entries; the segment where the
far curve begins (`$5E & 7`) gets a transition from `$60` and `curve_entry_tab $1463`. Result
`$7C = (sum of $BF >> 2) + view_x $6D + $59`. On odd frames the same loop also projects the road objects
(`$B07F`, traffic x `$43,X`), not part of the road model. **Measured (section 5 "Frame parity"):** the odd frame runs a
full `road_geometry` pass (`$AF85-$B07E`, 2.2-2.5k cycles) feeding the projection `$B07F-$B170` (0.54-1.10k). The road
model and the NES road use the even-frame pass only, so both are odd-frame work still to port (Stage 5).

**Random road (`curve_step`, `$ACFF` + `$AEE0-$AF49`, live).** Odd frames: `$60 -= 2*speed`; each borrow is one
step (even frames: `SEC` at `$ACF7`, no step; also none while a tune plays: `$ACFA` skips to `drive_tail`, the whole
road freezes). `$5E`: bits 6-7 near curve, 4-5 far curve (0 straight, **1 = left, 3 = right** on screen (live: mean curvature of the
line positions -28.7 / +22.4 on `day`); 2 is mapped to 0),
bits 0-2 the segment (7..1) where the far curve starts: it moves one segment toward the car per step, at 1 the far
curve becomes the near one. Otherwise `$6A` counts down; at 0 a new far curve `rng_lo & $30` (P = 1/2 straight,
1/4 each direction) and `$6A = rng_hi`. Near a city (`$34` bit7) the far curve is forced to 1 with a transition at 7.
Deterministic from `$5A/$5B` (spec 6b) on normal legs. **Exception:** on STEERING TEST legs (`$32=3`) each new road
object spawned while `$34=0` sets `$5E=0` (`$ADA8-$ADAE`, POKEY-random object spawn, before the curve step): not in
`curve_step`; see 7d.

**Horizon (decode live; the scroll rule static, its result `$0A0F`/`$07` is a model input).** 13 lines from LMS
`$0A0F:$0A10` (`$2267` at the leg start), HSCROL = `horizon_fine $07` written by the VBI (`$BE5A`; the DLI writes no
HSCROL before beam 83). `view_scroll $AB9C` (steering): view delta -> `$6D`; `$07 = ($07 + delta) & 7`, on its
carry/borrow LMS lo +-2 bytes, wrapping `>= $6D -> $67` and `< $62 -> $67`: lo stays in `$63-$6B` (live) and the
mesas repeat every 24 px, so normally the horizon is a 24-px periodic strip at window `4*lo - $07` (5 coarse x 8 fine
positions). Exception: each 192-px data line ends with a 4-px non-periodic tail (cols 188-191) that enters the window
at lo `$63`/`$6B` (85 % of horizon line-frames are exactly periodic). Horizon objects P0/P1 at `$31`/`$31+$70`.

**City approach (live, trace `city_skyline`; reached by poking the distance to 135.0 miles, then natural driving).**
Below 130 miles `$34` bit7: the horizon LMS no longer wraps and drifts through memory with the (forced) curve
(`$2267` -> `$2040` in ~1,300 frames, the horizon shows other bitmap rows); at lo < `$16` with hi `$20` (`$A9E3`) it
switches to the city skyline at `$2536` (here at 52.5 miles). Then per mile (units digit change, near road straight,
`$AA7C`) `$33` 8 -> 6 -> 4 -> 2: `skyline_rows $7AF8` (even and odd frames) points the top (8-`$33`)/2 road pairs at
skyline rows (horizon LMS + `tab_1009/1014`), and the DLI skips HSCROL/ground/road colours for the first 8-`$33`
road lines (`CPX $33`, SMC `$8E26`); after that the skyline LMS rises `+$30` (one row) per mile up to `$2756`. The VBI then
takes the horizon colours per destination city (`skyline_colpf2/1/0_day` `tab_45C4/45AB/4592`, night `skyline_colpf2/1/0_night` `tab_460F/45F6/45DD`, fog 4), and
`curve_step` keeps the far curve straight (`$5E |= 7`).

### 7b. Road bitmap `$2000-$3FFF` and the centre-line markings

**Static content** (built at `warm_start` `$A13A-$A1B9` via `sub_81A3`, horizon ground strip `$24D6` per terrain at
`$BA19`; extracted live by `tools/road_bitmap.py` -> `assets/atari/extracted/road_bitmap_2000_3fff.bin/.png`, markings
cleared): rows of 48 bytes. Rows ~12-21 = the horizon strip (13 displayed lines from `$2267`, 24-px periodic mesas;
colours 1-3 = horizon COLPF0/1/2), rows 64-168 = the road: a right-angled triangle (left edge vertical, right edge
one pixel wider per row) whose perspective and curves come entirely from the per-line window (7a). Edges and centre
line use colour 1/2 (band colours, 7c), surface colour 3 (COLPF2 = road colour), outside colour 0 (COLBK = ground).
Terrain changes only the horizon art (`$2269-$2AFD`: snow 768 bytes, fog 599 bytes differ from plains; extracted as
`road_bitmap_2000_3fff_terrain0D/0E.*`).

**Horizon art per leg (`horizon_blit $80FC`, 2026-12-04; `docs/CITY_SKYLINES_PER_CITY.md`, `tools/atari_skyline.py`).**
Called at `warm_start $A132` and at every leg start (`map_start_drive $BA0F`). 10 block copies Y = 9..0 from
`blit_src_hi/lo` (`tab_9543/9443`) to `blit_dst_lo/hi` (`tab_9243/9343`), `blit_count` (`tab_9043`) bytes in rows of
`blit_width_m1`+1 (`tab_9143`); the source is read from its last byte down and rows are filled right to left, top row
first (dest += `$30`), so **source blocks are stored bottom row first**.
- Y 0-7: the **mesa strip**, 8 copies of one 6-byte x 13-row block at `$2266 + 6Y` (the 24-px periodic horizon, 7a).
  Source per terrain (`map_start_drive $B9FE-$BA0D`, Y = terrain - 8): `mesa_src_hi/lo` (`tab_6FE4/6FEA`): 9 and `$0D`
  `$44A8`, `$0A` `$445A`, `$0B` `$44F6`, `$0C` and `$0E` `$4544` (`$0E` reads one past the 6-entry tables and lands on
  `$4544`). Then the ground strip `$24D6-$24E6` = `ground_strip_tab $973A[terrain]` (`$BA12`).
- Y 8-9: the **destination city's skyline**, two halves of 14 bytes x 18 rows at `$27B2`/`$27C0` = **rows 41-58, bytes
  2-29 (px 8-119)**. Sources per `city_to $3D` (`$B9E4-$B9FB`): `skyline_left_hi/lo` (`tab_6F81/6F9A`),
  `skyline_right_hi/lo` (`tab_6FB3/6FCC`), in city order at `$4628 + 504*city`; **22 different skylines** (21 leg ends +
  Seattle, which no leg reaches); Billings, El Paso and Charlotte reuse Albuquerque's pointers (`$5FC1/$60BD`) with
  their own colours; Miami lies outside the run (`$75D8/$76D4`). Art is bottom-aligned at row 58, 9-18 art rows.
- Nothing else writes rows 41-58 (the markings are the only bitmap writes while driving). Check (study): applying the
  copies to the `day` bitmap reproduces all 7 trace bitmaps byte for byte (4 destinations, terrains `$0A/$0B/$0D/$0E`).
  Colours: 5c "skyline colours". Extracted: `assets/atari/extracted/skyline_c*.bin/.png` (per city),
  `skyline_mesa_src*.bin/.png` (13 rows x 6 bytes, top row first).

**Markings = the 59-byte writes of Stage 0 (live: every bitmap change while driving is one of these).**
`road_markings $B412`, **odd frames only** (30 Hz), skipped while a tune plays: `mark_phase $2B -= min(2*speed, $74)`;
phase = `$2B >> 4` (0-15) selects table `$94EA` (0-7) or `$92F4` (8-15) and bit `tab_93EA[phase]`. 47 steps s:
byte at `$2F37 + $60*s + 2 + (s+1)/4` and the same column one row down get `$DF/$F7/$FD/$7F` (pixel (s+1)%4 =
colour 1) when the table bit is set, else `$FF`: a diagonal centre line from row 81 col 9 to row 173 col 20 (2 rows
per step). Then `$2F39 = $DF`, `$2C39 = $2C69 = ($2FF9)` (the pair-9 copy). The last 2 steps are outside the
bitmap: they write `$4024`, `$4054`, `$4084`, `$40B4`; **`$40B4` = `tab_40A6[14]`, the avg-mph minutes table
(spec 5b) entry for 14 minutes**, which therefore holds `$FD`/`$FF` (the file ships with `$FD`). Steps 44-46 read
table bytes past the 44-entry tables. 16 phases -> marking variants: see 7f. At speed 0 the phase does not move.

### 7c. DLI kernel colours and the traffic bands (live: every kernel write of every traced frame)

Writes take effect on the line where they land; a store at machine cycle >= 104 counts for the next line. Lines
advance at each `STA WSYNC` plus two measured crossings where the code runs past a line end under the horizon DMA
(`$8D74` -> beam 71, `$8E1A` -> beam 81). Band-start stores land mid-line (x 21-91): that line is split.

| Beam | Register(s) | Value |
|---|---|---|
| 70-82 (VBI) | COLBK, COLPF1, COLPF2, HSCROL, COLPM0/1, SIZEP0/1, HPOSP0/1 | sky `$00` (incl. the sunset ramp `$BE1D`), horizon `tab_9201`/`tab_91E1` by terrain (day) or `$79` (night), snow at night `6`/`8`; `$07`; P0/P1 horizon objects `2`(fog)/`$0D`(day)/`9`(night), x `$31`, `$31+$70` |
| 70 | COLPF0, COLPF3 | `$13` (VBI: `tab_91F1[...]`, horizon colour 1), `$22` (roadside object colour, fifth player) |
| 70-71 | SIZEM, HPOSM3..0 | `tab_9F58[$2E]`; `$2D` + k*`tab_9F54[SIZEM&3]` (the roadside object, 4 missiles) |
| 73-78 | COLBK | dusk only: `tab_90F1[$01]`, `$01` -1 every 2 lines (`$01` bit7 = off) |
| 79 | HPOSP0/1, COLPM1 | player car x `$3F`, `$86` |
| 80-81 | PRIOR `$11`, SIZEP0/1 `$11`, COLPM3 (line 81 on the fog / snow-day branches: more cycles), COLPM0 | COLPM3 = fog 4 / snow-night 4 / `tab_105B[$32]` (day) / `tab_1056[$32]` (night); COLPM0 = 0 day, 2 night |
| 83-90 | HSCROL, COLBK, COLPF2 | `hscrol_tab`; ground `$42`; road colour = SMC `$8E2D` = `tab_90E1[$30]` (day) / `[$79]` (night), 2 for snow at night. Only for X < `$33` (all 8 lines unless the skyline grows). COLPF0/1 there still hold the horizon colours `$13`/VBI |
| 91-184 | per line HSCROL; per band COLPF0+COLPF1, COLPM2, SIZEP2/3, HPOSP2/3 | 7 bands X=6..0 (top to bottom): `band_colpf $C1,X` (`tab_9218[terrain]`+(6-X) by day, 2+(6-X) at night and snow-night), `$BA,X`, `band_size_tab $9B5A,X`, `band_car_x $43,X`; band X ends when the line counter Y = `band_end $F5,X` (from `($09)`, 7c) |
| 185- | COLPF2 `0`, COLPF1 `$0A`, PRIOR 8, COLBK `0` | dashboard |

COLBK stays the ground colour `$42` and COLPF2 the road colour over the whole road: **per frame the road has 4
playfield colours per band** (COLBK, COLPF2 fixed; COLPF0 = COLPF1 per band, stepping +1 per band = luminance +2
every 2 bands). Edges and the centre line share the band colour.

**Traffic-car multiplexing.** P2+P3 are one traffic car per band (same HPOS and size, COLPM2 per band, COLPM3 per
frame), 7 bands -> up to 7 cars on screen, at most one per line. Band boundaries: `band_tab_ptr $09` (hi `$14`)
= `(($61>>1)&$78) + $5C` on odd frames, then -1; `band_tables $7B19` copies 7 line counters to `$F5-$FB` every frame,
so the bands slide toward the car as `$61` advances. Car shapes are copied into P2/P3 memory per band on odd frames:
`$B55B-$B5EE` (+ `sub_9227`, band loop `$B593`). The cost is **constant**, because the copy writes every line whether
a car is there or not: **3,201 / 3,205 / 3,236** cycles (min/mean/max, measured, section 5 "Frame parity"). Sizes `$9B5A` = `$55` (double) for the two nearest bands when occupied, else normal. M0-M3 = one roadside
object (4 missiles side by side, fifth-player colour COLPF3 = `$22`), P0+P1 = the player car (double width) from
beam 79, the horizon objects above.

### 7d. Model and validation (`tools/road_model.py`, `tools/road_validate.py`)

Layers (hand transcription, carry-exact): `curve_step` (r), `geometry` (d), `accumulate` (c), `dl_build` (b, + `sub_7af8`),
`markings` (m), `vbi_state` + `decode` (a: the DLI kernel at line level, with the measured line crossings), `source`/
`nes_lines` (per line: fetch address, `pix0`, row, x, HSCROL, COLBK/COLPF0-2, marking phase). `frame()` = the logic of one frame from
the RAM at `$AF85` (after `curve_step`, which runs earlier in the frame and is checked against the previous frame): odd frames
`markings` + `sub_7af8`, even frames `geometry` + `accumulate` + `dl_build` (+ `sub_7af8`). `decode` needs the zero page at
DLI entry (traffic x, band tables and colours are set later in the frame). Exception to "deterministic": see `$ADAE` below.
**Inputs actually read** (read tracker): road state `$5E $60 $6A $6D $2B $2F $34 $5D $5F` (+ `$5A/$5B` for a new curve),
`$09/$0A` + `($09)`, `$33`, horizon `$0A0F/$0A10` and `$07`; colours/objects `$00 $01 $13 $22 $2D $2E $30-$32 $3D $3F $42 $43-$49
$79 $BA-$C7 $F5-$FB`, `tab_9B5A-9B60`, `tab_9F58/59` (written at run time by `$B309`); static tables `$0800` (built at
warm_start), `$1000-$10FF`, `$1463+8k`, `$9072`, `$90AD-$90CA`, `$90E1`, `$90F1`, `$91E1-$9220`, `$92F4`, `$93EA`, `$94EA`,
`$9377-$938A`, `$45xx/$46xx` (skyline colours). The horizon scroll (`$AB9C`) is not modelled: `$0A0F`/`$07` are inputs.

**Traces** (NTSC, `tests/data/road_trace_*.json.gz`, every driving frame; natural input unless noted): `day` 1,990 frames
(LA -> Albuquerque: straights, curves both ways, cruise, brake to 0 and restart, off-road weaves), `night` 600 (OPTION x8,
start hour 7; dusk ramp by poke of tod), `snow` 600 (Billings -> Denver by poke of the map leg; snow at night by poke of
tod), `fog` 300 (St. Louis -> Nashville by poke), `city` 388 (CITY LIMITS and arrival, distance by poke), `city_skyline`
760 (see 7a), `steering` 300 (STEERING TEST leg Dallas -> Houston by poke: hazard `$32=3` colour tables). Leg names
from the traces' `$3C`/`$3D` (fog 9 -> 16, steering 15 -> 20; corrected 2026-12-04).
Run times 3-10 min each (`--lite` ~0.4 s/frame). **Result: 4,938 frames, every layer byte-exact on every frame except
one `curve_step` frame on `steering`** (live `$5E=0` from the `$ADAE` object-spawn reset, model `$37`) (geometry and accumulate 995/995 and DL build
995/995 on `day`, where those intermediate stops were recorded; the other traces check them end to end), every kernel
register write of every frame (value and effective line), all bitmap changes, curve state; **render check: 40
screenshots of the published traces, every playfield pixel identical** (horizon + road, beam 70-184; pixels covered
by a player/missile are masked, so object positions/shapes are not render-verified).
Explained, not hidden: (1) `tab_9F58/59` were not recorded in `day` (545 frames take them from the live SIZEM write);
(2) the DL bytes `$0A05/$0A06` (message line, VBI) and `$0A0F/$0A10` (horizon, steering) are outside the road layers;
(3) one gap in `city_skyline` (untraced fast-forward) skips the cross-frame checks for one frame; (4) frames while a
tune plays are not recorded (no driving logic runs).

### 7e. NES-relevant numbers (normal driving, 3,878 frames; `tools/road_stats.py` -> `tests/data/road_stats.json`)

- **30 Hz road:** DL/HSCROL change on even frames only, markings on odd frames only; at speed 0 nothing moves but the view.
- **Rows:** road lines use bitmap rows 65-168 (about one row per beam line, 104 rows), horizon rows 13-25;
  116 rows in all. Each line's window covers parts of 2 rows (linear read). A cylindrical per-row picture (wrap inside the
  row) gives the same pixels on beam 95-184 always and on beam 83-94 in 72-78 % of frames (else 1-4 px differ, up to 19 px
  on beam 83). The pair-9 jump-back always equals the natural rows (7,756/7,756).
- **X offsets:** per line the window start moves over at most 124 px (beam 83) down to 46 px (beam 184); 124 distinct
  shifts; **50 % of line-frames start on an odd Atari pixel** (half NES pixel at 1.5x); HSCROL uses all 16 values.
  Visible width in Altirra: 168 of the 192 wide-playfield pixels (p 12-179).
- **Horizon:** 24-px periodic strip, 40 window positions; near a city it drifts through memory and becomes the skyline (7a).
- **Colours:** per line COLBK = ground, COLPF2 = road (fixed per frame), COLPF0 = COLPF1 = band colour (7 bands, +1 per
  band); beam 83-90 use the horizon COLPF0/1. Sky ramp only at dusk (beam 73-78).
- **Markings:** 16 phases, 16 distinct variants, 47 steps (2 rows each, rows 81-173), updated at 30 Hz; phase speed
  `min(2*speed, $74)`/16 per odd frame.
- **Objects per scanline:** by design at most 3 objects per road line: the player car (P0+P1 overlaid, double width,
  16 colour clocks), one traffic car (P2+P3 overlaid, one per band, 8 or 16 cc) and one roadside object (4 missiles,
  8 or 16 cc wide since SIZEM is `$00`/`$55`); above beam 79 the two horizon objects. Worst case at 1.5x: 3 x 3 = **9 NES
  sprites on one line** (> 8). Observed in 42 screenshots: at most 2 objects / 6 NES sprites per line.

### 7f. Open questions (Stage 3)

- The horizon scroll `$AB9C` (steering delta -> `$07`/`$0A0F`/`$31`) is static only; steering itself is Stage 5.
- **Answered 2026-12-04 (7b):** the horizon art of every terrain (4 mesa sources: 9/`$0D`, `$0A`, `$0B`, `$0C`/`$0E`)
  and all 22 city skylines are extracted from the load image (`horizon_blit`). Live-confirmed in bitmaps: mesas via
  `$0A/$0B/$0D/$0E`, skylines Albuquerque, Denver, Nashville, Houston; on screen only Albuquerque by day. Still static:
  terrains 9 and `$0C` (9 = same bytes as `$0D`), the other 17 skylines, night/fog skyline colours, the skyline pan
  range and whether every art row shows in play (captures listed in `docs/CITY_SKYLINES_PER_CITY.md` section 5).
- The left edge for HSCROL > 12 (p < HSCROL reads the previous byte) is outside Altirra's visible window; real TV overscan
  not checked. P/M hpos to screenshot mapping (x = 2*(hpos-`$2C`)) is derived from the playfield calibration only.
- `$40B4` (`tab_40A6[14]`, avg-mph minutes) is overwritten by the markings: effect on the 14-minute avg mph not checked live.
- Traffic-car shapes, positions `$43,X` and the odd-frame object projection (`$B07F`) are Stage 5 (only their band
  multiplexing is covered here).
