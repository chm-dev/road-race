# Stage 5 step 5 part 3: police rest timing (spec)

Spec, 2026-12-09. Listing, NES code, two existing captures and one new Altirra trace. No code changed, no git writes. Tags: [S] static (listing), [L] live (capture), [N] NES code read.

## Traces

| File | Frames | Sampling | Covers |
|---|---|---|---|
| `tests/data/re_traffic_police.json.gz` (decompressed copy in the scratchpad) | 3000 (f1-f3000) | every frame, 261 watched bytes | `$80` path: radar f728 (`$16=$FF`), car shown f984, alongside f1032, hold f1155, release f1665 |
| `build/state_trace_scratch/police.json` | 338 samples, f50-f3323 | every 10 frames, 11 bytes | `$C0` contact f2363-2373; hold to f3323 (`$16=$EF`) |
| `c0_hybrid_trace.py` run, output `scratchpad\police_c0_hybrid.json` (new this session) | 3453 frames | f0-f2352 every 10 frames (same inputs as police.json); f2353-f3453 every frame | `$C0` contact f2364, gate f2367, first increment f2369, `$FF` f3385, release f3386 |

The hybrid run's first 2352 frames match police.json on all 239 shared samples, so the replay is deterministic. After f2352 it has no input (`wait:1` only). The hold does not read input (it forces speed 0 and the release depends only on `$16`), so this does not change the timing. A first attempt with 1-frame `joyfire` chunks from f0 (`scratchpad\police_c0_every1.json`, 3453 frames) never reached the police (speed stayed low, no radar), so it is not used.

## Rules, Atari address, NES location

| # | Rule | Atari | NES | Evidence |
|---|---|---|---|---|
| R1 | Radar start: `$17 \|= $81`, `$16 = $FF`, at object spawn | `$AE2D` | `traffic.s:255-260` | [S][N]; [L] f728 |
| R2 | Countdown: `$16` -1 per driving frame. The path needs player game, `$5D=0`, fuel != 0, `$1B=0`; otherwise `$17 &= $3F` | `$ACB4-$ACDB` | `traffic.s:81-101` | [S][N]; [L] `$FF` f728 -> 0 f984 |
| R3 | At `$16 = 0`: `$17 \|= $40` (car shown) | `$ACCD-$ACD9` | `traffic.s:93-99` | [S][N]; [L] `$17=$C1` f984 |
| R4 | Police object exists only with `$17` bit6 (spawn `BVC` exit). Bit6 is set only at `$16 = 0`, so the hold always starts from `$16 = 0` | `$AEA3-$AEB5` | `traffic.s:317-329` | [S] derived; [L] `$16=0` at both captured contacts |
| R5 | Alongside (`$80`): car in slot 0 (`$62 & $FE = $1E`), speed `$23 <= $5F < $78`, `$17 & $FE` non-zero, `$1B` bits 6/7 clear. Sets `$15 \|= $80`, `$BDB6 = $B8` | `$AD51` | `traffic.s:132-151` | [S][N]; [L] f1032 |
| R6 | Contact (`$C0`): radar bit7, `$15` bit6 clear -> `$15 \|= $C0`, `$A9 = $10`, `$BDB6 = $B8` | `$A353-$A368` | `coll.s:101-114` | [S][N]; [L] f2364 |
| R7 | Hold gate: `$15` bit7 AND `$63 != 0`. Then `gear = speed = $76 = 0` every frame | `$AC77-$AC85` | `traffic.s:52-59` | [S][N]; [L] gate opens when `$63` becomes non-zero |
| R8 | Hold counter: `$16` +1 when `$02 & 3 = 0` (`$C0`) or `$02 & 1 = 0` (`$80`) | `$AC87-$AC9E` | `traffic.s:60-71` | [S][N]; [L] steps every 4 (`$C0`) or 2 (`$80`) frames |
| R9 | Release, checked before the mask: `$16 == $FF` -> `$16=0`, `$15=0`, `$17=1`, `$11=5`, `$76=$3A`. `$63` is NOT cleared | `$ACA1-$ACB1` | `traffic.s:72-80` | [S][N]; [L] release frame: `$16=0 $15=0 $17=1 $11=5 $76=$3A $63=$1F` (gz f1665; hybrid f3386) |
| R10 | Brake while `$15` bit7 and the hold is not active: speed -1 per frame, auto gear down | `$A7B2` -> `$A86D-$A8A6` | `speed.s:141` -> `216-231` | [S][N]; [L] `$5F` $58 at f1032 -> 0 at ~f1120 (1 per frame); gear 3 -> 0 by f1108 |
| R11 | Fuel during the hold: `$23` is not decremented while `$17` bit6 is set. `$1D` keeps falling at speed 0 on the Atari | `$A929-$A95F`, `$A959` | `dash.s:153-179` (user rule at 153-155) | [S]; [L] `$23 = $25` constant f1032-f1665 while `$1D` steps |
| R12 | Frame counter `$02`: +1 per frame in the VBI, before the steer step | `$BD3F` | `road_live.s:148` (steer at :173) | [S][N]; [L] +1 per frame |
| R13 | `$11` input_hold counts down twice per frame | `$A288`, `$A33B` | `road_live.s:159-161`, `coll.s:89-91` | [S][N]; [L] `$11` 05,03,01,00 after release |

## Timing from police stop to release

**Counting convention.** The gate is the set of frames where the hold branch runs (the release frame passes the gate, then branches to `$ACA1`). t0 is the first increment frame. P is the period (2 for `$80`, 4 for `$C0`).
- Gate frames = first gate frame .. release frame, inclusive.
- First increment to release: R - t0 = 254 x P + 1 (`$80`: 509; `$C0`: 1017).

**Radar:** spawn to police car is ~255 frames (`$16` FF -> 0), not speed dependent [L].

**`$80` path (alongside), [L] gz f1032 -> f1665.** The speed and the hold start come from separate phases:
1. Brake phase: speed `$58` (88 units) falls 1 per frame, so it lasts as many frames as the speed at the alongside. 0 at f1120. This is R10, not the hold.
2. Wait for a new police object: the car left slot 0 at f1032 (the shift at `$AD78` copies the empty slot 1 over it). The near spawn at speed 0 (`$AE6A` path) puts a `$1F` object in slot 0 at f1146.
3. Shift into slot 1: f1154 (`$63 = $1F`). Gate opens f1155 (gate 1155-1665 = 511 frames). Increments from t0 = f1156 (`$16` 0 -> `$FF` at f1664), release f1665.
4. Totals: alongside -> gate 123 frames (brake 88 + wait 26 + shift 8 + 1). Gate 511. Alongside -> release 633.
- The total depends on the speed at the alongside (phase 1) and on the spawn timing (phase 2).

**`$C0` path (contact), [L] hybrid run f2364 -> f3386.** Contact zeroes the speed almost at once:
1. f2363 -> f2364: contact (`$15 = $C0`), speed `$78` -> `$0F` in one frame (mechanism not traced here; see O2). Speed 0 by f2367.
2. Car in slot 0 until f2366, slot 1 at f2367 (`$63 = $1E`): gate opens f2367.
3. t0 = f2369 (first frame with `$02 & 3 = 0` inside the gate); 255 increments every 4 frames; `$16 = $FF` at f3385; release f3386.
4. Totals: contact -> gate 3 frames. Gate f2367-f3386 = 1020 frames. t0 -> release 1017 = 254 x 4 + 1 (matches R = t0 + 254P + 1 exactly). Contact -> release 1022.

## Differences the port must change

R1-R13 were compared line by line against the NES code. The hold, counter, release, countdown, alongside, contact, object shift, brake and speed-restore code are the same in both (the restore is `$ADE5-$AE0C` = `traffic.s:218-238`, see D4). **No port code change is needed for police rest timing.** Remaining items:

- **D1 (user rule, kept, flagged only).** `dash.s:153-155` skips the whole fuel step at speed 0. On the Atari, `$1D` keeps falling during the hold (R11); the NES does not. Effect: the `$1D` phase after the release differs, so the first fuel unit after the release can come at a different time than on the Atari. Not changed, per the user's rule. If exact Atari phase is wanted later, the rule would skip only the `$23` decrement.

Doc-only notes (no port change):
- **D2 (name).** `$63` is not a timer. It is road-object slot 1 (the `$62-$68` array; written as `$62+X` at `$AD2C`, `$AD78`, `$8040`). The gate means "a police object is in slot 1". NES `g_62..g_68` are contiguous (`src/nes/gen/road_state.s:105-111`). Fix the name "stop timer" in `docs/STAGE5_STEP5_RE.md` line 47 and 3.4; the disasm label `stop_timer_tbd` (`docs/atari_disasm_a000_bfff.txt` lines 998, 1830, 2123) is misleading.
- **D3 (counts).** `docs/STAGE5_STEP5_RE.md` 3.4-3.5 says "speed 0 at f1140 is the hold" (wrong: the brake gives speed 0 at ~f1120, the gate opens f1155) and "255 increments = 510 frames plus one" (wrong: first increment to release is 509 for `$80`, 1017 for `$C0`). `docs/STAGE5_TRAFFIC_LIVE.md` line 84 "511 frames" is correct under the gate-frame convention above.
- **D4 (resolved).** `$76 = $3A` after release is replaced by `$45` five frames later (f1670 gz, f3391 hybrid), in both runs, on the first object spawn into slot 0 (the speed formula at `$ADE5-$AE0C`, same code on the NES). Not a difference.

## Open items

- **O1 (`$C0` release): closed.** Measured release f3386 (t0 = f2369) in the hybrid run. The earlier prediction (3385 or 3386) is confirmed.
- **O2 (port check, `$80` lag and contact speed drop).** The NES runs the same code, so the gate should open at the same frame as the Atari. Check with a paired run (Atari and NES, same inputs, logging the first frame with `$15` bit7 and `$63 != 0`) and the speed at f2363-f2367 for `$C0` (the one-frame drop `$78 -> $0F` is not traced to its code path).
- **O3 (D1 size).** Trace `$1D` and `$23` through the first two fuel units after the release on the Atari. Not blocking.
- **O4 (hold always starts at `$16 = 0`).** Derived from R4 (static) and seen in all three captures. Settle with a longer capture that looks for `$15` bit7 with `$16 != 0`. None found.

Not run this session: host tests, builds, playtests (not requested).
