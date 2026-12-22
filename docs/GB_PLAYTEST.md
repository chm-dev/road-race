# GB/GBC playtest checklist — GBC-only performance milestone (2026-12-22)

**Current playtest ROM: `roms/road_race_gbconly.gb`** (GBC-only, 262,144 B, SHA-256
`8FEF5890F2F54959C91FD891845A75C1A7BBF29A967F16FFADD1586BAFD7EA84`, built 15:54:51 — supersedes the
15:43 ROM `7487F570…` already handed out). Play it on a GBC (hardware/flash cart or an emulator in
GBC mode). DMG is parked; the dual/DMG ROM is not the current target and does not contain these
performance/timing fixes.

## Measured on this exact ROM

- **600 native frames = 600/600 game frames = 1.000 native/game (59.73 fps).**
- 1200 native frames = 1199/1200 game frames (1.001, 59.68 fps); 240-native profile = 240/240,
  average busy ~30.8k M-cycles/game frame vs the 35,112 budget (~4.3k margin; HALT 4,347/f).
- driving_check 11/11, game_flow_check 34/34, game_full_check 64/64, host_gb_* 14/14.
- `gbc_timing_check` PASS: 300 frames, 2362 events (type-1 2062 + 0x83 300), max real sprites/line
  (0..111) = 6, minimum event-line budget 248u vs type-1 ≤200u, 0 violations. (No type-0 events were
  sampled in that 300-frame window — the skyline/L-present case; the check flags a type-0 violation
  when it occurs.)

## What changed since your last playtest

- **Performance 30 → 60 fps** (1.00 native frame per game frame): collision heavy path in sm83 asm
  (worst-case `gb_coll_latches` 10,028→7,273 M/call, now with a dual path: mult==1 fast loop,
  mult>1 interval path), road asm, GBC-only builder, perf's row-build trim (`gb_rf_rows_asm`
  1,790→1,630 M/f), sound/OAM/VBlank trims, final timing-safe raster schedule (the flicker fix,
  ~320 M/f), banked-call cuts.
- **Flicker fix**: the GBC freezes/overruns were the per-line palette events exceeding the HBlank window
  (type-1 212u / type-0 260u vs 204u HBlank; Gearboy doesn't model the mode-3 lockout). The ISR is
  reordered (type-1 ≤200u, type-0 ≤246u) and the schedule places the type-0 full-palette event on a
  sprite-free deadline line (mesa frames emit no per-line type-0 at all); band type-1 events fit with
  the measured max 6 sprites/line.
- **Traffic sprites fixed**: `sprites.c` (bank 11) was reading `gb_T1400` across banks (returned
  $FF), so **all traffic was invisible**; the table is now in bank 11 and traffic slots draw.
- **Steering at 60 fps**: the "very slow" steering was largely the half-speed 30 fps loop; verify now.
- **Steer host fix** (host_gb_drive 216,423/0), sound/OAM trims.
- **Still deferred**: ignition/brake (your report), steering feel (verify), the rare no-slack type-0
  residual (see below), DMG.

## Controls

- **Attract:** any of A/B/SELECT/START leaves to the map.
- **Map:** D-pad picks the next city; **A** starts the leg; **SELECT+Left/Right** sets the starting
  hour (first leg only); **START** opens the route view.
- **Route view:** DOWN next view, UP take it (new game on that route), B back.
- **Driving:** **A** = throttle, **B** = brake, **Left/Right** = steer, **Up** (with A released) =
  shift up, **START** = pause; pad Down is not the driving stick. (NES SELECT+A / SELECT+START test
  helpers are not ported.)
- **Pause:** START opens PAUSE/RESUME/EXIT; DOWN selects EXIT; START activates.
- **Name entry:** UP/DOWN letter, A next, B delete, START moves on; after the date, START finishes;
  the final prompt then START soft-resets to attract.

## Checklist (GBC)

1. **Boot/attract:** 60 fps, attract demo drives, traffic visible, sound, no crash.
2. **Drive performance:** hold A / steer / brake — the loop should stay at 60 fps even with dense
   traffic (no periodic halving to 30). Check the speed/timer run at the expected real-time rate.
3. **Flicker:** watch the road edges and horizon for jagged rows/jumps. It should be stable; a rare
   no-slack frame with a traffic-covered type-0 at the road start may still glitch (documented).
   Report exactly where/when if seen.
4. **Traffic:** now drawn — confirm traffic cars appear, move, and collide/skid/police as expected.
5. **Ignition/brake** (you reported both not working): try A (hold) from the start, then shift with Up
   while releasing A, and B for brake; if still wrong, give the exact button sequence, gear shown,
   speed, and whether the message line changes. In the emulator harness A does raise speed
   (gb_flow_check), so this needs your exact repro.
6. **Steering:** at 60 fps the car should respond normally; report if still sluggish.
7. **Pump/fuel, messages, dashboard, pause/RESUME/EXIT**, roadside/traffic/police.
8. **Leg end:** arrival prompt/WELCOME tune → map → next leg; timer-out → DISQUALIFIED prompt.
9. **Final flow:** RACE COMPLETED → final standings → name entry/date → SRAM record → prompt →
   soft reset; route view → route 2 new game.
10. **Sound:** engine/road/brake/skid/push/siren/beeps/tunes (host-verified only — listen).
11. **Edge:** soft reset from pause EXIT/final prompt; records are session-only (SRAM not loaded at
    boot, same as NES).

## Known issues / notes

- **Ignition/brake** (user report) — open and deferred until after this performance milestone; exact
  repro needed. The host/emulator harness shows A throttle raising speed; B maps to the Atari stick
  down (brake); Up = shift up with A released.
- **Flicker** — the timing fix is in this ROM. Residual: rare blocked-window/no-slack frames (e.g.
  L=rf-1) keep the type-0 at the road start; there is no safe VBlank fallback without corrupting the
  palette-1 horizon row. The type-0/L-present (skyline) case was not sampled in the 300-frame timing
  check; `gbc_timing_check` will flag a deadline violation if it occurs.
- **1200-native still had 1 over-budget frame** (1199/1200) on the 8FEF5890 ROM even after the
  collision dual path (600-native was 600/600); the dual path already adds ~0.8k average margin
  and the remaining margin is documented above. If a dense-traffic moment drops a frame, note
  where (traffic count/turn) so it can be targeted.
- DMG is parked; the dual/DMG ROM does not include these fixes. Sound is host-verified only; real
  hardware timing is yours (Gearboy does not model the mode-3 VRAM lockout); `gb_avg_mph` has a
  test-poke-only latency edge.

## After the playtest

Mark results in `BUGS&FEATS.md` (`[~]` awaiting playtest → `[x]` confirmed). If accepted, this
performance milestone is complete; DMG and the deferred control bugs come later.
