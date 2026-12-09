# Stage 5 step 5, part 2: the gas station pump (faithful port)

Scope: `pump_entry $B3CA` (station entry), `pump_fill $A992` (fill, engine repair), the beep count `$BDCD` (VBI, the
count part only). Spec: `docs/STAGE5_STEP5_RE.md` section 2.5-2.6. Part 1 (gas sign due, station spawn): `docs/STAGE5_GAS_PORT.md`.
The SELECT+START placeholder is removed; the input is the car pushed into the station (no button).

## Files

| file | what |
|---|---|
| `src/nes/pump.s` (new, bank 5) | `_pump_run` (dispatch), `pump_tick` (beep count + fill), `pump_entry`; `_pump_call` trampoline (`_FIXHI`) |
| `src/nes/road_live.s` | placeholder removed; `jsr _ds_every` -> pump mode 0 call (early-out: `$20` bit6 or `$03 & $7F`); `jsr _rs_place_call` -> pump mode 1 call (`$5D` = 0) |
| `src/nes/city.s` | `_rd_leg_state`: `$20 &= $9F` (listing `sub_8000` `$8060-$8064`, the leg start) |
| `build.ps1` | `$rsPairs += _pump_run / _pump_call` (bank 5 and `_FIXHI` checks) |
| `tools/atari_pump_model.py` | Python model of the Atari pump states; `check` against the Altirra traces |
| `tools/host_pump.py` | host 6502 differential: bank 5 asm of the built ROM vs the model |
| `tools/nes_pump_trace.mjs`, `tools/nes_pump_trace_check.py` | Mesen per-frame log on the built ROM; check against the model |

## Atari -> NES mapping

| Atari | NES | notes |
|---|---|---|
| `$B3CA-$B3D8` skid `$69`, `$20` bit5, `$21 = 2` | `pump_entry` | |
| `$B3DA` `$2E = 0`, `$B3DE` speed `< $15` | `pump_entry` | |
| `$B3E4` `$25` bit7 (off the road edge) | `pump_entry` | |
| `$B3E8` `sub_8463` + `$7B` side, `$B3F5` `A < $49` | `pump_entry` (inline) | `$3F - $26`; `EOR #$FF` when borrowed; the carry rules `B3EB-B3F3` |
| `$B3F9-$B3FD` gear, speed = 0 | `pump_entry` | `$1F`, `$5F` |
| `$B3FF` `$1B = 0` | `pump_entry` | |
| `$B401` `$1A = 0` (gas sign tbd) | `pump_entry` | in the pump path: ported (step-2 loose end a) |
| `$B403-$B407` `$20 \|= $40` | `pump_entry` | |
| `$B409-$B40D` `$17 &= 1` | `pump_entry` | not in the RE spec row; listed in the Atari code (radar off at the pump) |
| `$A98E-$A990` `BIT $20 / BVC` (fill only at the pump) | `pump_tick` | the caller also calls on a beep (`$03 & $7F`) |
| `$A992` every 8 frames (`$02 & 7`) | `pump_tick` | |
| `$A998-$A9A1` blown: `ROR $19` (C clear), beep `$FF` | `pump_tick` | `ror g_19` after `clc`: `$19 >>= 1` |
| `$A9A3-$A9AB` beep `& $7F` = 0 -> beep 1, `INC fuel` | `pump_tick` | the beep ends the tick |
| `$A9B1` `CMP #$29; BCC` | `pump_tick` | stops at `$29` (not `$2A`) |
| `$A9B5-$A9BB` `AND #$BF / ORA #$20` | `pump_tick` | see the end state below |
| `$A9BD-$A9BF` `$19 = 0` | `pump_tick` | |
| `$BDCD-$BDD6` `DEC $03` while `$03 & $7F != 0` | `pump_tick` (first thing) | VBI part. The sound (`AUDC4/AUDF4`) is not here: Stage 7 |

## Frame order (evidence)

Per logic frame, as the listing and the traces fit: beep count -> car dead check (`_rd_speed`) -> overrev reset ->
fuel burn (`_ds_every`) -> fill (`pump_tick`) -> placement (`_rs_place_call`) -> pump entry on placement frames.
The placement frames are the `$2F` odd/even logic (`$2F` bit7 clear), not `$02`. In the NES the call order is the same.

## End state of the fill: `$20` 41 -> 21

The code is `$A9B5 LDA $20; $A9B7 AND #$BF (29 BF); $A9B9 ORA #$20 (09 20); $A9BB STA $20`. `09` is `ORA #imm`
(the operand is the constant `$20`, not `$20`'s own value). So the result is `($20 & $BF) | $20`: bit6 off, bit5 on,
the other bits kept (bit0 side). Evidence: `pump_right2.json` f3794 `$20` `$41 -> $21` (bit6 cleared, bit5 set),
`$19 = 0`; the Mesen run (scenario A) `$20` `$41 -> $21`, `$23 = $29`, `$19 = 0`. The spec text "($20 & ~$40) | $20" is the same.

## Exit (fire, drive off)

No code. After the fill bit6 is clear (driving input is no longer ignored: `speed.s` `L_A7B9`), bit5 stops the entry
from firing again, and fuel burn runs again. Traces: `pump_right2` f4129 fire -> `$5F` 0 -> 1; `blown_pump` f4208.
Bit5 is cleared by the next station spawn (`$B2B2` `AND #$01`, already in `traffic.s`).

## Leg start (step-2 loose end b)

Listing `sub_8000` (called from `$A419`, `$A50B`, `$A69B` arrival) `$8060-$8064`: `$20 = $20 & $9F`: bits 6 and 5 are
cleared. Bit7 and `$1A` are not written there, so the evidence says NO bit7 / `$1A` reset at the leg start. Ported
as the bits 5-6 clear in `_rd_leg_state` (`city.s`). `$1A` is not reset at the leg start (no reset invented).

## Step-2 loose end a: `$1A` at `$B401`

In the pump path (`pump_entry`): ported.

## Input

The entry needs no button: the car pushed into the station (`$1B` bit7 push, speed falls below `$15`) with `$2E` = 0 on a
placement frame. Traces: `pump_right2` f3460 -> f3464 (`$2E` 1 -> 0) `$20` `$01 -> $41`, `$5F` 0F -> 00.

## Checks (what was run, numbers)

1. **Python model against the Altirra traces** (`python -I tools/atari_pump_model.py check ...`):
   - `pump_right2.json`: best `$02` phase 7, placement parity 0: 43 in-scope intervals, **0 mismatches** on `$20` bits 6-5,
     `$23`, `$1B`, `$19`, `$03`; the entry fires in the model 43 times; the fill end (`$41 -> $21`) is inside.
     The other 15 phase/parity combinations give 1 to 29 mismatches.
   - `blown_pump.json` (no `$26` `$7B` `$69` traced, so the entry is scripted: applied on its last placement frame, then
     repeated while bit6 is set): best phase 0, parity 1: **0 mismatches** on 16 in-scope intervals (the blown repair
     `$19` `$80 -> 0`, `$03` `$FF`, and the fill to `$29`).
   - `pump_right.json`, `pump_try2.json`, `pump_try3.json`: no station entry, so 0 in-scope intervals (nothing to check).
   - No trace carries `$02` (frame counter): the phase is searched; the best phase is unique per trace. The traces'
     sample frames jitter by one frame, so the phase is per trace, not a fixed fact.
   - `$1A`: the traces with `$1A` (`pump_try2/3`) have no station entry. `$1A` is **not verified against the Atari**.
2. **Host differential** (`python -I tools/host_pump.py --fuzz 20000 --seed 5` and `--fuzz 100000 --seed 11`, or `tests/host_pump.ps1`; built ROM bank 5, the `_pump_call` trampoline): **0 mismatches** over 20,000 and 100,000 random calls (both modes), all 13 branch tags covered.
3. **Mesen on the built ROM** (`node tools/nes_pump_trace.mjs`, then `python -I tools/nes_pump_trace_check.py`):
   scenario A (fuel fill from 0, `$20 = $41`): 339 frames checked, **0 mismatches** vs the model (`$02` phase 0,
   parity 0); fuel +1 every 8 frames (gaps 8/8) from f3 to `$29`; `$20` `$41 -> $21`, `$19 = 0`, `$03 = 0` at the end.
   Scenario B (`$19 = $80`, `$23 = $26`): repair at `$02 = $C0`: `$19` `$80 -> $40 -> $00` (overrev reset), `$03 = $FF`
   counting down 1 per frame, first fuel step 128 frames later (f135), then +1 every 8 frames to `$29`; 159 frames
   checked, 0 mismatches.
   The entry is not poked (the station conditions are not met in this run). Call sites: an exec hook on the trampoline entry counts the calls by mode: mode 1 = 170 in A and 80 in B, exactly the placement frames in the logs ($2F bit7 clear, $5D = 0); mode 0 = 325 and 153 (the frames with $20 bit6, plus one beep-only frame after each fill end). The Mesen log cannot show the entry effect; that is covered by the host run and the Altirra fit.
4. Not run: `tests/nes_smoke.mjs` and any suite (orchestrator rule).

## Budgets (from `roms/road_race.map` and the build output)

- `_FIXHI` 0xFB00-0xFFFA: 1158 used, **116 free** (the trampoline `_pump_call` costs about 31 bytes).
- Fixed bank below `_ROADTAB`: **101 free** (was 105); the `city.s` leg clear added bytes.
- Bank 0 `_ROADINIT`: 16351 used, **33 free** (was 41): the two call sites in `road_live.s` cost more than the placeholder
  they replace saved (net +8).
- Bank 5 `_CODE_5`: 8899 used, **7485 free** (was 7662); `pump.s` is about 177 bytes.
- RAM: **365 free** (was 367): `_pump_mode`, `_pump_beep`.
- ZP: 19 free (unchanged; no new zero page). `tools/nes_zp_check.py` PASS.

## Cycles (worst case, even frame)

Host count (`tools/host_pump.py`, the whole `_pump_call` trampoline plus the routine, 20,000 calls): mode 0 worst 158
(fill end), 141 (fill tick), 134 (repair), 121 (beep count only); mode 1 worst 186 (entry success), 150 (side/range fail).
Call sites in bank 0 (hand count, not measured): the idle early-out about 12 cycles; a mode-0 call about 8 more;
the mode-1 call about 13 more (test, branch, load, JSR).
Worst even frame (fill end and the entry on the same frame): about 12 + 8 + 158 + 13 + 186 = **about 377 cycles**.
The spare on the even line-59 frame was about 1330 cycles. Odd frames: at most one mode-0 call (about 170 cycles) while at the pump.
## Not done / open

- Sound: the beep (`$070D`, `AUDC4/AUDF4`) is not ported (Stage 7). Timing is kept.
- `$1A`: no Atari station-entry trace with `$1A != 0` (unverified).
- `$2E` (approach) can be 6 from the fog exit `$B332`: the entry then fails (correct). The `$B3A4` branch
  (approach >= 6) is never taken by the row table (`tab_145C` max `$5C` -> approach 5), so it is not separate.
- `$03` is also written by the overrev beep `$8F` (`$A8F4`), the map beep (`$B8CD`), the option start (`$A510`,
  `STX beep_timer` = 2) and `$BC4B`. None of these is ported: `_pump_beep` is only the pump's counter, so the NES
  beep count from those writers is absent (Stage 6/7 and sound).
- `tests/nes_smoke.mjs` still drives the removed SELECT+START placeholder (lines 669-673): it will fail there (not run).
