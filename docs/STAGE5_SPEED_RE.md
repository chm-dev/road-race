# Stage 5 step 1 - speed, throttle, coast, brake, gears, off road, over-rev (Atari RE + validated model)

2026-12-05. Ground truth: listing (`docs/atari_disasm_*.txt`) + live Altirra captures (NTSC, real play).
Model: `tools/atari_speed_model.py` (`check`, `dials`, `tables`). Captures: `tests/data/re_speed_*.json.gz`.
Proposed labels: `docs/stage5_speed_labels.json`. **Static** = read from the listing; **measured** = seen in a capture.
Notation: `$xx` = address, `#$xx` = immediate value. Name clashes to keep apart:

| Number | As an address | As a value |
|---|---|---|
| `$12` / `$13` | `$12` shift lock (frames left) | `#$12`/`#$13` off-road speed floor (`$A80F/$A813`) |
| `$29` | `$29` car_lateral (steering) | `#$29` off-road distance threshold (`$A30B`) |
| `$2A` | `$2A` offroad_frac (`offroad_gate` pacing) | `#$2A` = 42, shift lock reload (`$A7F5`); also the full-tank value (5a) |
| `$78` | `$78` frame parity `$02&1` (sound only) | `#$78` absolute speed cap (`$A820`) |

## 1. Call order (static; `$02` timing measured)

The driving frame is inline code joined by `JMP`; the speed logic is **not** one subroutine. Order inside one
logic frame (player game, standings off):

1. `$A272` frame_logic -> `$A280` `stick_bits $CA = PORTA << 4` (bit4 up, bit5 down, bit6 left, bit7 right, 0 = pressed), `$11` input_hold.
2. `$A2E7` speed_update: `$AA = $A9 = speed`; `$A2F8` rng; **`$A306` off-road test** (`$25`, clears `$CA` bit5);
   `$A319-$A392` collisions (out of scope, notes in section 6); `$A396` speed = `$A9`; `$A39C` auto_gear if it fell.
3. `$A39F` console keys -> `$A51B` ET clock -> `$A566` `$2F ^= $80`, `$78 = $02 & 1` -> `$A572` timer 0 -> timer_out.
4. **`$A578-$A5AB` car_dead_check** (tune off, player game).
5. `$A5AD` skid tick (`$69` low nibble -1 every 8 frames, 0 -> `$69 = 0`), `$A5BF` tod_tick, `$A603` tune check.
6. `$A6D2` drive_frame: road sound (AUDC2/AUDF2), **`$A72A` rpm `$AC`**, `$A743` skid branch, `$A77A` lug rpm + engine
   sound, **`$A797-$A8C8` speed control**, **`$A8CA` overrev_check**, `$A8F8` SMC `$8F10`, `$A8FB` `$BB22` + rpm digits,
   `$A92D` fuel_burn, `$A95F` low-fuel glyphs, `$A97D` radar light, `$A992` pump_fill, `$A9C1` timer tick.
7. `$A9D7` city / distance (`$AA16` reads the new speed), then `$AADC` steer_input (reads the new speed).

JSRs used by the speed code: `auto_gear $83A0`, `offroad_gate $8435`, `sub_7B50` (push), `sub_8463` (car-road distance).
**Frame gates:** none on `$2F` parity. `$02` gates only: `&$0F` lug step and dead-car decel, `&$03` accel step,
`&$1F` push decay, `&$02` rpm-box blink, `&$01` parity `$78` (sound). **Measured:** the speed code runs at beam
lines 197-207, the VBI (`$02 += 1`) at 248, so one logic frame sees one `$02` (5 captures, 4,681 samples, beam
201-207, `$02` +1 every sample, no overrun).

**NES insertion point.** `_rd_frame` in `src/nes/road_live.s` now does: pad read, `inc g_02`, `g_2F ^= $80`,
`rd_placeholder`, `*0xCA` = PORTA<<4, rng step, `jsr _rd_city`, `jsr steer_input`, `rd_curve`, band ptr,
`rd_colours`, `_ds_every` (dash.s: overrev `$A8CA`, `$BB22`/rpm digits, fuel_burn, low fuel, radar, timer tick), geometry
or markings, `_rd_sky`, `_ds_tail`. **The speed routine goes after the rng step (`stx g_5B`) and before
`jsr _rd_city`**: `$A306` off-road test (needs `*0xCA` already built), [collisions: step 2], `$A578` car_dead_check,
[`$A5AD` skid tick], `$A72A-$A8C8`. `_ds_every` may keep `overrev_check`/`$BB22`/fuel_burn later in the frame: nothing
between (city, steer, curve, colours) writes their inputs (`$AC`, TRIG0, `$1F`, `$02`, `$19`, `$1B`). Builder notes:
- The rpm must live in a dedicated byte (dash.s already has `_ds_ac`): NES ZP `$A7-$AB` are steer/geometry scratch.
- Remove the placeholders: `rd_placeholder` speed part (`road_live.s` `6$`-`83$`, incl. the `g_19` "repair" at 0 mph),
  `_ds_every` gear/rpm derivation (`dash.s` lines 94-122: writes `g_1F` and `_ds_ac` from the speed).
- PORTA emulation must add up/down (bit0 up, bit1 down); the overrev and speed code read TRIG0 (= pad A, D17).
- `$A8F4`: reaching `$19 = $80` sets the beep `$03 = #$8F` (sound stage); message ENGINE BLOWN comes from `$1B` (5a).
- Leg start (static): `sub_8000` zeroes `$1F $5F $69 $1C` (and `$15 $16 $17`), `map_start_drive $BA3D` sets
  `$11 = $12 = #$10`. START (`$A3CC`) clears `$5F-$74`, `$1B $1A $19 $20`. `$1E` and `$2A` are never reset (static;
  measured 0 at the first leg after boot).
- The rpm table needs no new ROM: `_T1400` (`gen/road_data.s`) is the whole page and `_T1400+$23..+$62` is
  byte-identical to `$1423-$1462` (checked). The small tables (`tab_108C` ... `tab_9373`, 28 B) are new; `_T9283` exists.

## 2. Rules (static, all **measured** with 0 mismatches unless marked)

Tables (ROM image = `tables` check OK): `tab_108C` `$E0 $C0 $80 $60`; `tab_1098` `$F3 $10 $20 $40`; `tab_109B`
`$40 $0F $1F $3F`; `tab_109C` `$0F $1F $3F $7F`; `tab_10A6` `$4C $4A $38 $23`; `tab_10B5` `$46 $2A $3C $52`; `tab_9373`
`$0F $0F $1F $3F`; `gear_by_speed $9283` `0 1 2 2 3 3 3 3` (+8 zeros); rpm table `$1423-$1462` (64 B, in the model).

| # | Rule | Code |
|---|---|---|
| R1 | **Off-road test:** `d = $3F - $26` (one's complement if negative); `d >= #$29` -> `$25 = $FF` and `$CA &= $DF` (stick "down"), else `$25 = 0`. `$3F/$26` are the previous frame's | `$A306-$A317`, `sub_8463` |
| R2 | **Dead car** (`$19` bit7, or fuel `$23 = 0` (static here; live in spec 5a); tune off, player game): moving and `$1B` bit7 clear -> `$1B \|= $40`, speed -1 when `$02&$0F = 0`; speed 0 or `$1B` bit7 -> gear 0, `$1B = ($1B & $BF) \| $80` | `$A578-$A5AB` |
| R3 | **rpm `$AC`:** speed 0 -> `#$52`; else `[$1400 + tab_10A6[g] + (speed & tab_9373[g])]`. Then, only if `$69 = 0`: gear 1-3 and speed < `tab_1098[g]` -> `tab_10B5[g]` (lug). Over-rev zone (`$AC < #$1B`, `$69 = 0`): gear 0 speed >= `$0B`; gear 1 `$1D-$1F`; gear 2 `$3F` only; gear 3 never counted. While skidding (no lug override; static) also gear 1 `$0D-$0F` and gear 2 `$1F` | `$A72A-$A795` |
| R4 | **Skid** (`$69 != 0`): `JMP $A8C2`: no throttle, coast, brake, shift test or lock count; rpm without the lug override | `$A743-$A761` |
| R5 | **Branch order** (`$69 = 0`): `$5C` bit7 clear -> attract creep (R14, static); `$15` bit7 (police) -> `$A86D` brake/off-road path (static); `$20` bit6 (at the pump) -> nothing (static); `$1B` bit6 -> coast_or_brake; `$1B` bit7 -> push (R12); else R6 | `$A797-$A7C4` |
| R6 | **Shift:** `$12 != 0` -> `$12 -= 1`, go to throttle (up ignored). `$12 = 0` and `PORTA & $0F == #$0E` (exactly up; diagonals do not shift): fire held -> `$AC = #$13` (no shift, rpm forced high); fire released -> `$12 = #$2A`, gear < 3 -> gear +1 (lock also set in gear 3). Up held: re-shifts every 43 frames (no edge detect; measured in gear 3 only, gears 1-2 static). Lock `#$10` at a leg start (static, `$BA41`) | `$A7D5-$A7FF` |
| R7 | **Throttle** (fire held): off road and speed `#$12/#$13` -> `offroad_gate`, speed held; off road and speed > `#$13` -> R10 off-road path; else (on road, or off road below `#$12`): speed >= `#$78` -> nothing; gear 1-3 below `tab_109B[g]` -> +1 when `$02&$0F = 0` (lugging); else when `$02&3 = 0` and speed < `tab_109C[g]`: `$1E += (speed + tab_108C[g]) & $FF`, carry -> speed +1. Stick down with fire held is ignored on road | `$A801-$A85E` |
| R8 | **Coast** (fire released, `$CA` bit5 set = no down, on road): speed held, no drag (also for a dead car) | `$A860-$A86A` |
| R9 | **Brake** (fire released + stick down incl. diagonals, on road): speed 0 -> nothing; else `auto_gear` with the speed **before** the -1, then speed -1 (gear lags a frame). Also brakes a dead coasting car | `$A86D-$A875`, `$A8A1` |
| R10 | **Off-road slow:** `offroad_gate` (auto_gear; `$2A -= speed + $10`, 0 at speed 0); no borrow -> nothing; borrow -> speed -2 if speed >= `#$14` or fire released (dead car off road with fire below `$14`: no loss). Fire released: down to 0 (measured `$12 -> 0`; an odd speed reaches `$01 -> $FF` -> clamp R11: static). Floor with fire held = speed parity on arrival (even -> `#$12`, odd -> `#$13`; measured 44 / 155 frames), not frame parity. Stick down adds nothing off road | `$A877-$A88F`, `$8435` |
| R11 | **Clamp:** speed bit7 -> 0 | `$A8C2` |
| R12 | **Push** (`$1B` bit7): speed -1 when `$02&$1F = 0`; trigger press edge (`$1C`) -> speed +1 below `#$10`, `$1C = $80`; trigger up -> `$1C = 0`, gear 0; then `offroad_gate` every frame (auto_gear: **gear 1 at speed `$10`**, answers spec section 4) | `sub_7B50`, `$A7C9` |
| R13 | **Over-rev:** `$19` bit7 -> skip. Else `$AC < #$1B` and fire held and gear < 3 -> `$19 += 1` (`$80` = blown, beep `$03 = #$8F`, beep static: `$03` not watched); otherwise `$19 = 0`. `$8F10` (rpm box HPOS) = 0 when counting and `$02&2 = 0`, else `$40`. `$BB22 = $54 - $AC`, 0 while `$1B` bit7. 128 frames of over-rev = ENGINE BLOWN, then R2 | `$A8CA-$A906` |
| R14 | Attract creep (`$5C = 0`): speed <= `$46` and `$02&7 = 0` -> +1, auto_gear. **Static only** (modelled, not captured) | `$A797-$A7AF` |

**Differences from spec 5e:** (1) auto gear is not "whenever the speed fell": only brake (before the DEC), every
`offroad_gate` call (off road, every pushing frame), `$A39C` after a collision, attract creep; never on coast, dead-car
decel (`$A59C`) or push decay. (2) Skidding (`$69 != 0`) freezes throttle/brake/shift/lock (R4). (3) Up with fire held
forces rpm `#$13` and over-revs in gears 0-2 (R6; these bytes had never run in coverage). (4) Shift needs exactly up;
the lock is set in gear 3 too; held up re-shifts after 43 frames; lock = `#$10` at a leg start (static); the lock
counts only on the normal path. (5) Off road the stick-down brake does nothing extra; fire released = -2 per gate borrow to 0. (6) Gear 0
never lugs; gear 3's cap `$7F` is unreachable (absolute `#$78` first). (7) A dead car coasts with the trigger held and
brakes with the stick down. (8) Pushing shows gear 1 at `$10` (offroad_gate).

## 3. RAM

| Byte | Role | R/W | NES now |
|---|---|---|---|
| `$5F` speed | | RW | `g_5F` (ZP) |
| `$1F` gear | | RW | `g_1F` |
| `$1E` accel_frac | | RW | **new** |
| `$12` shift_lock | | RW | **new** (leg start `#$10`) |
| `$19` overrev | | RW | `g_19` |
| `$25` off-road flag | | W (R `$A80B/$A86D`, pump entry `$B3CA`) | **new** |
| `$2A` offroad_frac | | RW | **new** |
| `$1B` car_state | | RW | `g_1B` |
| `$1C` trig_latch | push edge | RW | **new** |
| `$CA` stick_bits | | RW | NES ZP `*0xCA` (built in `_rd_frame`) |
| `$AC` rpm | scratch | W | `_ds_ac` (dash.s; do not use ZP `$AC`) |
| `$BB22`, `$8F10` | SMC: rpm target, rpm box HPOS | W | `g_BB22`, `_ds_hposp3` |
| `$03` beep_timer | `#$8F` on blow-up | W | **new** (sound stage) |
| `$02`, `$3F`, `$26`, `$23`, `$5C`, `$5D`, `$20`, `$69` | inputs | R | `g_02 g_3F g_26 g_23 g_5C g_5D g_20 g_69` |
| `$15` police_stop | branch input | R | **new** (police stage; 0 until then) |
| `$11` input_hold, `$0F`, `$10` | collisions (step 2) | RW / R | **new** |
| `$77`, `$78`, `$A7`, `$A8`, `$AB` | sound / scratch only | | - |

Other writers (out of scope): `$5F`/`$1F`: police_hold `$AC81/$AC83`, pump entry `$B3FB/$B3FD`, leg start `$8014/$8022`,
push `$7B56-$7B73`; `$12`: `$BA41`, map loop `$84D0/$85A7`; `$19`: pump `$A99D/$A9BF`; `$AC`: fuel_burn `$A943/$A94A`,
`$B0A0`, `$B0E5`, `$BABA`, `$8247-$852C`.

## 4. Validation

Captures: `tools/atari_re_drive.py --policy script --steer --sample-pc A929 --beam` (new options: one sample per
logic frame at `$A929`, right after the speed code; the recorded input is what that frame's speed code read; steering
on `fire:`/`wait:` frames only). Watch `02,5F,1E,1F,12,19,25,2A,AC,1B,1C,CA,3F,26,0F,10,69,15,17,20,23,5C,5D,3E,11,BB22,8F10`.
Check = one-step prediction (bytes of sample k-1 + inputs of sample k -> 13 output bytes of sample k). Excluded: frames
with a P1PL/M0M3 contact (`$0F`/`$10`, collisions not modelled), police, pump, map, tune (counted).

| Trace (`tests/data/`) | Setup / content | Checked | Excluded | Mismatches (13 bytes each) |
|---|---|---|---|---|
| `re_speed_gears.json.gz` | default leg: gears 0-3, lugging 1-3, lock + up/up-fire in lock, up-fire rev, re-shift, coast, brake, down+fire | 817 | 0 | **0** |
| `re_speed_fog_cap_offroad.json.gz` | fog leg (by poke on the map): caps 0-2, `#$78`, off road fire held/released, blow-up | 1,686 | 4 contact | **0** |
| `re_speed_blown_push.json.gz` | default leg: blow in gear 0, dead coast + brake, push taps/decay | 943 | 0 | **0** |
| `re_speed_diag_offroad.json.gz` | default leg: up-diagonals, off-road floor, roadside crash (skid) | 715 | 6 contact | **0** |
| `re_speed_dead_offroad_poke.json.gz` | fog leg, **`$19 = $80` by poke** at the floor: dead car off road | 499 | 6 contact | **0** |

Free data: `re_dials_drive.json` (frame-gate samples, `$AC` column contaminated by later scratch use): `$BB22` vs
rpm(`$5F`,`$1F`) of the **previous** sample 0 mismatches / 1,699 frames (128 with the same sample: the straddle of 5i).

**Coverage (frames per model branch, all traces):** lug gear 1/2/3: 361/167/150; accel step gear 0-3: 116/63/55/79;
cap gear 0/1/2: 68/23/6 (gear 3 `$7F` unreachable); absolute cap `#$78`: 89; coast: 249; brake: 72 (+62 at 0);
stick down with fire held ignored: 30; auto gear down: 7 frames with a lower gear; shifts 0->1 x4, 1->2 x2, 2->3 x2,
up in gear 3 x2 (re-shift after 43 frames held); lock frames 420 (up held in lock 53, up+fire in lock 10); up-diagonal no
shift 6; up+fire rev 38; over-rev counting 566, gear-3 immune 113, reset 4; ENGINE BLOWN 2 (+1 by poke); dead moving 385
(decel steps 24, brake while dead 4); dead stopped / pushing 684 / 590 (taps 22, decay 18); off road 853: fire held
above floor 237, at floor `$12/$13` 196, below floor accelerating 80, -2 steps with fire 63, fire released -2 steps 9,
gate skips 356, dead with fire below `$14` 6 (by poke); skid freeze 329; clamp to 0: 6.

## 5. Open questions / not covered

- Police (`$15` bit7 -> R10 path) and pump (`$20` bit6) branches: static only (excluded). police_hold `$AC77` zeroes
  speed/gear between frames.
- Collisions (`$A319-$A39C`): notes only (section 6); 16 contact frames excluded.
- Attract creep R14: static. Out of gas (`$23 = 0`) uses the same R2 code as a blown engine (validated with `$19` only).
- Gear 3 per-gear cap unreachable; the "dead car off road with fire" rule (6 frames) reached only by poke.

## 6. Hazard / collision speed rules (notes, static, not modelled)

`$A319`: M0/M3 contact (`$10` bit0), `$69 = 0`: roadside object (`$21 != 0`) -> `$A9 = 1`, `$69 = #$8F/#$9F` (`$7B` side);
`$21 = 0` -> Y = 1 -> hazard path below. `$A337`: `$11 != 0` -> `$11 -= 1`, skip. `$A340`: P1PL `$0F != 0`: `$32 = 0`
(traffic): `$69 != 0` -> nothing; radar off -> `$A9 = 1`, `$69 = ($80|$90 by view) & $F0 | tab_9320[speed>>4]`; radar on:
police stop (`$15 |= $C0`, `$A9 = #$10`, VBI patch `$BDB6 = #$B8`) unless already stopping. `$32 != 0` (hazard): `$A9 -= 4`
while >= `#$10`, `$69 = tab_1066/106B[$32]`. `$A396`: speed = `$A9`; lower than before -> auto_gear.

## 7. Faithfulness questions for the user (D17: A throttle, B brake, Up shift up)

1. **Shift needs the throttle released.** Up while A is held does not shift: it forces the rpm high and, in gears 0-2,
   **blows the engine after 128 frames (2.1 s)**. Keep it (faithful), or let Up shift while A is held?
2. **B while A is held does nothing** (Atari: stick down only brakes with the trigger up). Keep, or B overrides A?
3. **Up-left / up-right do not shift** (exact up only); on a D-pad it is easy to hold a diagonal while steering.
4. **Held Up re-shifts every 43 frames** (no edge detection); there is no downshift (gears drop only by brake,
   off road, collisions).
5. If B is mapped to "stick down", B also brakes a dead coasting car and does nothing extra off road (as the Atari).
