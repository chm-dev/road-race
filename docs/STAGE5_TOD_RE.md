# Stage 5 step 5 part C: time of day, hour and SELECT STARTING TIME (RE spec, 2026-12-09)

Scope: tod tick, hour update, OPTION (SELECT STARTING TIME) and START as the start of the race, plus the NES state.
Tags: [S] static (disassembly `docs/atari_disasm_a000_bfff.txt`), [L] live (Altirra trace, NTSC, 60 frames = 1 s),
[S][L] both. Atari addresses are the 6502 ones. Timings are frames.

Naming: `$3C` in the Atari code is **city_from** (`STY city_from` at `$A4E2`). The tod value `$75 = $3C` (60) is the
hour-15 start value. Where this doc says "tod" it means `$75`; `$79` is the hour (`start_time`).

## 1. Rules

| # | Rule | Atari code | Tag |
|---|---|---|---|
| R1 | **tod ticks once per driving frame.** Every frame that reaches `tod_tick` runs it: the driving path (`$3E` bit7 clear, `$A561`), attract demo included, arrival tune included (`$A578 BNE L_A5AD` skips only the player-game/car block `$A57C-$A5AB`). Not on the map (`$3E` bit7 set, `JMP map_frame`), and not on the frame where the timer is 0 (`$A576 BEQ timer_out`, which jumps to `hour_update`). | `tod_tick $A5BF`, called via `$A5AD` (the `$A5AD-$A5B1` skid branch always falls to `tod_tick`) | [S][L] |
| R2 | **sub-counter:** `$18` (tod_div4) counts 3,2,1,0 and wraps to 3. On each wrap (every 4 frames) `tod_sub $74` drops by 1. | `$A5BF-$A5C9` | [S][L] (`$74` -16 per 64 frames, clock1; 255 -> 164 in 364 attract frames, tune trace) |
| R3 | **tod step:** when `$74` is 0 on a wrap, it becomes `$FF` and `tod $75` steps. Period 256 x 4 = **1,024 frames** per step. | `$A5D0`, `$A5D2` | [S][L] (`$75` 60 -> 59 at frame 1902, 59 -> 58 at 2926, clock1) |
| R4 | **tod step rule** (decrement, then the two specials): `tod & $3F == 0` -> `$3F` (from `$00` or `$40` only); `tod & $3F == $24` -> `tod - $0C - 1` = `$17` for `$24`; else `tod - 1`. | `$A5D4-$A5E2`, `$A5F9-$A601` | [S][L] (`$25 -> $24 -> $17` and `$00 -> $3F` by poke, clock1 3270-3526) |
| R5 | **the cycle:** tod runs `$3F..$24` (28 values) then `$17..$00` (24 values): **52 steps = 53,248 frames = 14.8 min** at 60 Hz. `$18-$23` (hours 6,7,8) are never reached by ticking. | derived from R4 | [S][L] (poke check above) |
| R6 | **hour:** `$79 = (tod >> 2) & $0F` once per driving frame, before the tune gate. `$79` is `start_time`. Hour 15 = tod `$3C-$3F`, hour 8 = `$20-$23`. | `hour_update $ACED-$ACF3` (`$ACED-$ACF3` runs before `$ACF8` tune test) | [S][L] (`$79` 15 -> 14 as `$75` 60 -> 59; `$79` 9 after tod 36; 15 with tod 63, attract) |
| R7 | **START** (`start_pressed $A3BE`): clears `$5F-$73` (speed block, ET), `$74 = $FF` (`$A3E1`), `$75 = $79 * 4` (`$A3E3-$A3E7`), map shown (`SEC/ROR $3E`), `$5C = $FF`, starts the race on the route's first leg. `$18` is **not** reset (phase carried). | `$A3BE-$A3EF` | [S][L] (opt1: `$79` 8 -> tod `$20`, `$74` 255; opt_debounce and tune trace: tod 60 with `$79` 15 at START) |
| R8 | **first step after START:** the clock starts only on the first driving frame (R1). Wraps of `$18` are counted from there, so the first tod step comes **1,021-1,024 frames** after the first driving frame (phase of `$18`), then every 1,024. | derived | [S] + [L] (map frames hold `$74` constant, see R9) |
| R9 | **map does not tick:** while `$3E` bit7 is set (OPTION map, START map, arrival map) `$74` and `$75` do not move. | `$A561` | [L] (opt_debounce 405-775: `$74` = 164 throughout; tune trace after arrival: `$74` = 33 from frame 1723 to 3123) |
| R10 | **OPTION** (`option_pressed $A4D0`, only on the map from attract, `$3E` bit7 set): `$79 = ($79 - 1) & $0F` (`$A4D4-$A4DA`, so 0 -> 15 wraps); leg reset to the route's first city and the next (route 1: LA -> Las Vegas, `$A4DC-$A4E5`); `$5D = 0`; ET `$71-$73 = 0`; `game_over_status` (`$5C = 0`, so stick and fire on the map are ignored); status line 3; `$3E` shifted (`SEC/ROR`, `$A4FE`); `map_mark_leg`, `sub_8000` (dial picture, not the clock); `console_debounce = $30`; `screen_enter`. | `$A4D0-$A516` | [S][L] (opt1: `$79` 15 -> 14 -> 13 -> 12 -> 11 -> 8; `$3E` 0 -> 128 -> 192 -> 224 -> 240 -> 254; `fire` on the map ignored, `$5C` 0; opt_debounce: `$3D` 11 -> 13 at first press) |
| R11 | **OPTION repeat:** the debounce byte `$4A` (`console_debounce`) is decremented once per held frame. A press acts when it goes negative; the action reloads it to `$30` (48). So with OPTION held the action repeats every **49 frames** (48 reloads, the 49th frame acts). Releasing sets `$4A` to 0, so the next press acts at once. | `$A4D0-$A4D2`, `$A512-$A514`, release path (`console_keys $A39F`, `LDY #0` then `STY $4A`; the exact release branch not traced) | [S] + [L]: press 5 frames -> `$4A` 44 (one action + 4 decrements); 120-frame hold -> 3 actions (`$79` 12 -> 9) and `$4A` 27 = 48 - 21 after the third action at frame 99 (49-frame period confirmed). `$4A` 44 -> 0 on release frame. **Doc 5c and the spec note "48 frames" are off by one: use 49.** |
| R12 | **OPTION hour, not the clock:** OPTION changes only the start hour `$79`. It does not change `$74`/`$75` (opt_debounce: `$75` 63 and `$74` 164 unchanged over 4 presses). | `$A4D4` | [L] |
| R13 | **the dial** (map clock picture) is drawn only by `sub_83F9` from `sub_8000` (START, OPTION, leg start). It does not move while driving. | `$8000`, `$83F9` | [S] (5c) |

## 2. Start time chain

- Attract demo: `$79` = 15 at boot (tod `$3F`, the first tick after boot sets `$3F`, opt_debounce frames 33 on). Attract driving ticks R1-R3 normally (clock1 64-384: `$74` 248 -> 168; tune_tod and opt_debounce: `$74` 254 -> 164 over frames 40-400). So **the default start hour is whatever the attract demo has reached**, which is 15 for the first ~1,024 frames after boot, then 14, and so on (see open item O1).
- OPTION from attract: `$79` steps down, one step per press (R10/R11).
- START: `tod = $79 * 4`, `$74 = $FF`, race starts on the first leg (LA -> Albuquerque in opt1: `$3C` 12, `$3D` 14). On the map, OPTION and fire do nothing after the first OPTION except `$79`.
- The map input must do: OPTION (on the map): R10/R11 (hour down, wraps 0 -> 15, leg reset); fire ignored while `$5C = 0` (opt1: fire at 905 did nothing); START: R7 (`tod`, `$74`, race start on the first leg). The map does not tick (R9).

## 3. NES state (grep `src/nes`, not `gen/`)

| Item | NES location | State |
|---|---|---|
| `g_79` (hour, `start_time`) | `src/nes/gen/road_state.s:44`, init 15 (`road_gen.json:131`) | live: read by colours (`road_live.s:705-812`), `hour_limit_adj` (`traffic.s:223`) |
| `g_75` (tod) | `src/nes/gen/road_state.s:75`, init 60 (`road_gen.json:162`) | **fixed**: `traffic.s:264` `ldx g_75  ; PLACEHOLDER value`, never written |
| `tod_sub` `$74`, `tod_div4` `$18` | none | **missing** (`grep g_74 / tod_div4` empty) |
| `tod_tick` `$A5BF` | none (`speed.s:96` note: not carried over) | **N** |
| `hour_update` `$ACED` | comment only: `road_live.s:607-608` | **Ph**: `$79` written by SELECT + left/right placeholder, `road_live.s:286-308` (`inc/dec g_79`, `and #$0F`) |
| START | `road_live.s:286-288` (START = pump placeholder), `road_live.s:338-341` (START = drift-end jump, debug) | no tod load, no map start |
| OPTION | none (the pad has no OPTION; `ATARI_RE_SPEC.md:558-559`) | **N** |
| map | `src/nes/map.s` (`map_frame` line 129; SELECT+A starts the leg, line 101-124) | ported for the stick and leg; no OPTION or START entry |

## 4. Differences: what the port must change

1. **Add the clock:** `tod_div4` (`$18`), `tod_sub` (`$74`), `tod` (`$75`, currently fixed 60). Tick them once per driving frame, in the driving path only (not the map, not the frame where the timer is 0), with the same tune and attract behaviour (R1-R4). Use a frame counter, not the NES NMI (`info/LESSONS.md`, time-based logic).
2. **Make `$79` derived:** `$79 = (tod >> 2) & 15` every driving frame, before the tune gate (R6). Remove or gate the SELECT + left/right writes at `road_live.s:295-308`, otherwise they fight the clock every frame.
3. **Map input:** OPTION (no NES button; decision needed: a button combo or a menu, as `ATARI_RE_SPEC.md:558-559` already notes) does R10/R11 with the 49-frame repeat. START on the map does R7 and starts the leg. Today START on the NES is the pump placeholder (`road_live.s:286-288`), so the two must be separated by state (map pending or driving).
4. **START sets the clock:** `tod = $79 * 4`, `$74 = $FF`, and the first tick counts from the first driving frame (R7, R8).
5. **Boot value:** NES boot `g_79 = 15`, `g_75 = 60` matches the Atari attract at about frame 33, but the attract clock is not ported. Choose: fixed start hour 15 (simple) or attract clock (O1).
6. **Stick and fire on the OPTION map** must stay ignored while `$5C = 0` (R10, opt1 fire at 905 ignored). Check the NES map keeps the pending state through OPTION.
7. **Dial:** cosmetic and out of scope unless the NES draws a clock (R13).

## 5. Open items

- **O1. Default START hour without OPTION.** The attract clock ticks (R1, [L] to frame 400), so START without OPTION gives `$79` = 15 minus the number of tod steps since boot (one per 1,024 attract frames, mod 16), which is [S] reasoning only past frame 400. Settle with: boot, attract to frame ~2,600 with no input, then START at frame 2,600 and read `$79`/`$75` (two steps expected from the 1,024 cadence, so hour 13; not measured). Trace: `build/state_trace_scratch`-style timeline `wait:2600,start:5,wait:120`. **Not run.**
- **O2. OPTION wrap** `0 -> 15` (`$A4D8 AND #$0F`): [S] only. Settle with 17 OPTION presses from hour 0 (or a poke of `$79 = 0` and one press). **Not run.**
- **O3. Release branch of the debounce** (`$4A` cleared to 0 on release): the effect is [L] (`$4A` 44 -> 0 at the release frame, opt_debounce), the instruction is not traced (`console_keys` branch). Low risk; a read of the `console_keys` branches settles it.
- **O4. `$18` phase at START:** not reset by START (R8). The first step after START is 1,021-1,024 frames after the first driving frame. Settle with a trace sampling `$74` every frame from the first driving frame (not run).
- **O5. `timer_out` frame:** the frame where `$37:$38` is 0 jumps to `hour_update` and skips `tod_tick` [S]. Not traced; effect is one frame.
- **O6. Tune frames:** R1 says tod ticks during the arrival tune [L] (`$74` 54 -> 34 over frames 1633-1713 with `$75` = 60 and `$5D` 68 -> 95; `$74` 33 after the tune). Settled.
- **O7. Night colours by `$79`** (5c, static + poke render check) are not re-verified here.

## 6. Traces run and reused

| Trace | Frames | Status | Used for |
|---|---|---|---|
| `opt_debounce` (new, `atari_state_trace.py --every 1`, addrs `79,4A,3E,3D,75,74`), scratchpad `C:\Users\chm2\AppData\Local\Temp\claude\s\239866545312\scratchpad\opt_debounce.json` | about 775 (644 samples) | new | R9, R10, R11, R12, O3 |
| `tune_tod` (new, arrival timeline from `arrive.json` with `--every 10`, addrs `74,75,79,5D,5F,3E,5C,3D,3C`), scratchpad `...\scratchpad\tune_tod.json` | about 3,123 (last wait sample at 3,123) | new | R1 (tune), R9 (map after arrival), R2 |
| `clock1` (reused, `build/state_trace_scratch/clock1.json`) | sampled to 3,718 (every 64, pokes at 3270-3590) | reused | R2, R3, R4, R5, R6, R7 |
| `opt1` (reused, `build/state_trace_scratch/opt1.json`) | sampled to 1,635 (every 30) | reused | R7, R10, R11 (hour 15 -> 8, START tod `$20`) |
| `arrive` (reused, `build/state_trace_scratch/arrive.json`) | not used for tod (no tod addresses in that trace) | reused | arrival timeline only |

Traces were not played by hand; the timelines are the replayed inputs of `tools/atari_state_trace.py` (the arrival trace forces arrival with pokes at `$3A`/`$39`, the tune itself is the game's).

## 7. Summary

R1-R13 are [S] with live support in the trace list above; the open items are O1 (default start hour from the attract clock; not traced past frame 400), O2 (OPTION wrap), O4 (`$18` phase), and O5 (timer-out frame). The 48-frame OPTION repeat in earlier notes is 49 frames.
