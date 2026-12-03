# Road Race - Atari RE spec (Stage 1, in progress)

Ground truth for the port. Every fact here is derived from the file bytes or a live AltirraBridge capture (NTSC);
the tool and data that show it are named. Open questions are at the end. Started 2026-12-03 (Stage 1 steps 1-2).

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
  `JSR $7B8B`; saves the OS `VVBLKI` to `$09FE/$09FF`; `JSR $83D7` ... (step 3 continues from here).
- **`IRQEN=$00`** at entry and in all 22 snapshots (attract, map, driving, standings, engine blown). Cooked
  `key()` is ignored; `key_raw()` works, so the keys are read from the matrix (exact register TBD in step 3).

## 2. Screens (snapshots, `tools/atari_snapshot.py`)

Images under `shots/atari/<scenario>/` (git-ignored; regenerate with the command). Summaries in
`tests/data/atari_screens_*.json` (decoded display lists, vectors, regs). `VDSLST=$8D34` on every screen.

| Screen | Reached by | Display list | Notes |
|---|---|---|---|
| Attract demo (driving) | boot, ~120 frames | `$0A00`, 209 lines, 54 LMS | the computer drives. After the standings screen (N, Y = Los Angeles -> New York, the default route) the demo showed black ground and different mountains (`shots/atari/standings_NY/NY_540.png`): cause unknown, not the route |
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
| Stick down | **untested**: `drive_stick_down`/`drive_coast_600` were taken with the car already at 0 mph | - |
| START | attract -> map (timer 08:20) | snapshots |
| SELECT | attract -> standings / route select | snapshots |
| OPTION | attract -> map with `SELECT STARTING TIME` (timer 07:00, different first leg); on the standings screen it did nothing while a Y/N prompt waited | snapshots |
| Keys Y / N | standings prompts (disk field load, route choice) | snapshots |

## 4. Open questions (Stage 1 steps 3-5)

- Survey run: at 118 mph in gear 3, `GAS ON RIGHT` appeared (frame 3543); the run then steered left 90 and right
  180 frames with full throttle, and by frame 5013 the car was at 0 mph with `PUSH TO PUMP`. Cause not known
  (fuel, the gas station, the steering or something else); `PUSH TO PUMP` also follows `ENGINE BLOWN!`. Refuelling flow TBD.
- End of leg, game over, night/weather, police: not reached yet (need the state variables from step 4). The darker
  attract demo after the standings screen is a candidate for night/weather.
- `SELECT STARTING TIME` (OPTION): how the time is chosen and how the race starts from it.
- U.S. Tour rules; "FIELD 0" / opposing field from disk (the port has no disk: candidate for gate G6/G1 decisions).
- Steering model, stick down (braking?); random source (G7); RAM use; PMG multiplexing.
