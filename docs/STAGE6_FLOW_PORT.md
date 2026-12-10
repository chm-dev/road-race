# Stage 6 step 2a: flow port (leg timer, leg end, timer out, pending freeze)

Builder output, 2026-12-09. Model: `tools/nes_flow_model.py` (the ground truth). Spec: `docs/STAGE6_FLOW_MODEL.md`.
Playtests waived (user, 2026-12-09): verified by the host mirror check and the Mesen state trace below. Not `[x]`.

## 1. Atari -> NES mapping

| Atari | NES | Where |
|---|---|---|
| frame_body `$A55F`: `$3E` bit 7 -> map frame, else drive frame | `g_map_pend` (pending) freezes the car | `road_live.s` `_rd_frame_begin`, `_rd_frame`, `_rd_road_step` |
| `$A572-$A576` timer `$37\|$38 = 0` -> `timer_out` (driving frames only) | `flow_timer_check` through `_map_call` mode 3 | `road_live.s` (inline test), `map.s` dispatch, `flow.s` |
| `timer_out $A5E4`: `$5C=0`, `$5D=1`, `$38=1`, status 5 (`tab_7564`, `hour_update` not ported) | `flow_timer_out` | `flow.s` |
| `leg_end $A66D` (carry, miles, city copy, mode) | `flow_leg_end` on SELECT+A while driving (arrival stand-in) | `flow.s`, `map.s` `map_btn` |
| sub_844D countdown (`A9C1`, every 32 frames, borrow to hours) | `_ds_every` countdown, gated on `$5D = 0` (new) | `dash.s` |
| leg timer load at the pick `$B90B-$B929` | unchanged (step 1 port, binary BCD) | `map.s` `map_select` |

Freeze (pending): the render still runs (geometry, colours, sprites, dashboard tail); the state changers are skipped:
`_rd_speed`, `_rd_city`, `steer_input`, `_rd_curve` (in `_rd_road_step`), `_ds_every` (fuel, timer, inputs) and
`_tr_roadside`. The first version skipped the whole render path and hung the boot frame (the kernel never got its
per-frame data): that is why the render tail stays on.

## 2. BCD method

The 2A03 has no decimal mode. The NES routines are binary + fix-up:

- `fl_add` (`flow.s`): `map_b2n` both operands (binary), add, carry in, `CMP #100 / SBC #100` (sum < 200), `map_n2b`.
  Carry out in `fl_c`. Used for `$70 += $F4`, `$6F += $F3 + c`, `$6E += c`.
- `map_b2n` / `map_n2b` (`map.s`, exported): as the step 1 timer fix.
- Countdown (`dash.s` `bcd_dec`): `A - 1`, then `- 6` when the low nibble wrapped (`$x0 -> $x9`); the hour borrow only
  when the minutes are 00 (the caller keeps timer != 0).

## 3. Checks

**Host mirror** (`python -I tools/nes_flow_host.py`, run by `tests/host_flow.ps1`). Python mirrors of the NES arithmetic
(instruction order kept), checked against the model's decimal semantics. These check the algorithm; they do not
execute the 6502 code (no decimal-free executor exists here, the Atari decimal code cannot run in `Cpu`).

| Check | Cases | Mism. |
|---|---|---|
| `fl_add` vs `dec_adc`, all valid pairs, carry 0/1 | 20,000 | 0 |
| leg_end miles chain `$6E-$70` vs model (random, carries) | 20,000 | 0 |
| countdown (dash `bcd_dec`) vs model `timer_tick`, all valid timers (minute borrow included) | 5,999 | 0 |
| timer_out post-state `$5C/$5D/$38` vs model (random RAM) | 20,000 | 0 |
| pick timer (map.s binary) vs model `leg_timer_load` | 20,000 | 0 |
| `python -I tools/nes_flow_model.py check` (validation of the model against the dumps and traces) | strict | 0 |

**Mesen state trace on the built ROM** (`node tools/nes_flow_trace.mjs`, then
`python -I tools/nes_flow_trace_check.py build/flow_scratch/mesen_flow.json`). One process, its own MesenCE-MCP, pads
off except the events. Boot (90 frames), then: pick (stick down 40 frames), SELECT+A start, drive 300 frames, poke
miles `$6E-$70 = 00 99 95`, SELECT+A leg end, pending 120 frames; second pick, start, drive 10 frames, **poke timer
`$37 = $01, $38 = $00` (documented poke, 0:01 left)**, timeout, SELECT+A (tune-end stand-in), pending 60 frames.
706 frames logged every frame (pending 331, driving 372).

| Category (the model replayed per transition) | Cases | Mism. |
|---|---|---|
| freeze: pending, no pick: timer, miles, carry, speed, fuel, city unchanged | 4,251 | 0 |
| pick: `$F3:$F4` = tab_86E1/tab_87C8[X], timer = allowance[X] + carry (X = `$A8 & $0F`) | 4 | 0 |
| countdown: driving, no event, `timer_tick` on `frame & $1F == 0` (11 ticks, incl. the hour borrow not reached) | 338 | 0 |
| tune: `$5D = 1` (timer does not move) | 28 | 0 |
| leg_end (SELECT+A while driving): carry, miles chain, `$5D = 0`, city copy (player only) | 10 | 0 |
| timer_out: `$5C 1 -> 0`, `$5D = 1`, `$38 = 1`, `$37` unchanged, status 5 | 3 | 0 |
| timeout trigger from 0:00 | 1 | 0 |

Numbers from the trace (checked by hand): leg 1 end `$6E-$70` `00 99 95` + `03 74` -> `01 03 69` (carry through both
bytes). Leg 2 end after the timeout `01 03 69` + `04 26` -> `01 07 95`. Pick 1: `$A8 = $23`, `$F3:$F4 = $03 $74`, timer
`08:12` -> `03:44`. Timeout: `$37:$38 = $00:$00` -> `$38 = $01`, status 5, `$5C 255 -> 0`.

Not covered by the trace: the hour borrow of the countdown (`$37 = 00` -> `59`, `$38 - 1`) is covered by the host mirror
only; the arrival (`$3A|$39 = 0`, city.s) is not driven (the leg end is the SELECT+A stand-in); the ET cap.

## 4. Stand-ins and not ported

- **Tunes:** WELCOME and SORRY are stand-ins. The tune state is `$5D = 1`; the SELECT+A press ends it (the stand-in
  for the tune end). The arrival still sets `$5D` in city.s; the SELECT+A while driving runs `flow_leg_end` as before.
- **`$5D` freeze is partial:** the world stops only where the NES already gated on `$5D` (rd_curve, car x, pump entry,
  roadside, police). The full tune freeze of the Atari (drive_frame skipped) is step D.
- **Fuel burn while `$5D = 1`:** not gated (the Atari skips it in tune_play). Only the timer is gated on `$5D`.
- **After timer_out:** the NES sits pending or in the tune state with `$5C = 0`; `map_select` masks the stick with
  `$5C`, so no pick is possible. The race end (`race_end_check`, final standings) is step 2b.
- **Not ported:** `avg_mph` and the MPH digits (map screen, and a 6502 loop of up to 83,400 steps), `map_mark_leg`
  (Tour `$36`), `sub_8000`, the mode bit 7 (`$3E`: NES `g_3E` is not written; the pending flag is `g_map_pend`), `tab_7564`
  (`$36`), the status text at `$0980` (the 14 texts are not in the NES image; status 5 is `g_flow_status`), the ET clock
  `$71-$73` and its 9:99:59 cap (`clock_update`), `hour_update` (`$ACED`, step 2c).
- **OPTION / START:** still the placeholder (step 2c).

## 5. Budgets (`.\build.ps1`, default `-ChrBank 1`, read from the build's map summary)

| Area | Before step 2a | After | Note |
|---|---|---|---|
| fixed bank free below `_ROADTAB` | 101 B | 53 B | road_live.s skips and the timer test, dash.s 4 B |
| `_FIXHI` free to `$FFFA` | 116 B | 116 B | `_map_call` reused (mode 3): no new trampoline |
| bank 0 `_ROADINIT` free | 33 B | 33 B | unchanged |
| bank 5 free (roadside bank) | 7,387 B | 7,238 B | `flow.s` (149 B with the map.s changes) |
| RAM free `$0300-$05FF` | 362 B | 354 B | 8 B: `g_6E`, `g_6F`, `g_70`, `g_flow_status`, `fl_a/b/c/t` |

ROM 131,088 B, mapper 30, unchanged size.

## 6. Files

- New: `src/nes/flow.s`, `docs/STAGE6_FLOW_PORT.md`, `tools/nes_flow_trace.mjs`, `tools/nes_flow_trace_check.py`.
- Changed: `src/nes/map.s` (mode 3 dispatch, `map_btn` driving = `flow_leg_end`, exports), `src/nes/road_live.s`
  (freeze skips, timer test), `src/nes/dash.s` (countdown gated on `$5D`), `tools/nes_flow_host.py` (mirror checks,
  `port_check`).
- Not touched: `build.ps1` (flow.s is picked up by the existing `src/nes/*.s` glob; the bank-5 entry is `_map_call`).

## 7. Open

- The fuel burn during a tune (`$5D = 1`) is not gated (the Atari skips it).
- ET clock and cap, `hour_update`, `race_end_check` (2b), the avg MPH (map screen).
- The arrival is still the SELECT+A stand-in for the tune end; the real arrival (`$3A|$39 = 0`) is in city.s.
