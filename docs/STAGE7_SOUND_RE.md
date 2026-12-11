# Stage 7: the original's sound and driving message line (RE)

Reference model: `tools/atari_sound_model.py` (`check` replays the captures; `tables` prints the data below from the
load image). Captures: `tools/atari_sound_capture.py` -> `tests/data/re_snd_*.json`;
`tools/atari_sound_tuneframes.py` -> `tests/data/re_snd_tuneframes.json`. Where this file and spec section 6a
disagree, this file is right (list in section 11).

Tags used below: **[live]** seen in a capture and reproduced by the model; **[live, poke]** same, state reached by
poke; **[static]** read from the disassembly only.

## 1. Inventory: every POKEY write

Listing search over all four `atari_disasm_*.txt` (direct, indexed): these are the only stores into `$D200-$D2FF`.
No indirect pointer in the game is aimed at page `$D2` (the generic clear `sub_7B8B` is called from `warm_start`
only, for pages `$07-$0F`, `$00` and `$20-$3F`). No shadow variables: the game writes the hardware directly. The OS VBI is replaced
(`VVBLKI=$BD24`, exit `XITVBV`), so the OS adds no sound.

| PC | Write | Routine | Context | Tag |
|---|---|---|---|---|
| `$A032` | `0 -> $D200,Y`, Y = 0..255 (all registers and mirrors) | `warm_start` | init, NMI off | live (boot, "reset" event) |
| `$A042` | `3 -> SKCTL` | `warm_start` | init | live |
| `$A62E/$A634/$A63A` | `AUDF4/3/2` | `tune_play` | main | live |
| `$A647` | `AUDF1` | `tune_play` | main | live |
| `$A652/$A659/$A660/$A663` | `AUDC1/2/3/4` | `tune_play` | main | live |
| `$A722/$A727` | `AUDC2/AUDF2` | `drive_frame` | main | live |
| `$A754/$A75E` | `AUDF1/AUDC1` | skid | main | live (poke and natural) |
| `$A77C` | `AUDF1` | engine pitch | main | live |
| `$A792` | `AUDF1` | lug pitch | main | live (poke) |
| `$A7EE` | `AUDF1 = $13` | stick up + fire | main | live |
| `$A8AE` | `AUDF1` | brake / off road / push noise | main | live |
| `$A8BF` | `AUDC1` | volume + distortion | main | live |
| `$B7E4/$B7F5` | `AUDF1/AUDC1` | `map_frame` | main | live |
| `$BDDE/$BDE3` | `AUDC4/AUDF4` | noise-beep ramp | VBI | live |
| `$BDEC` | `AUDF4` | tone beep, siren | VBI | live |
| `$BDF5` | `AUDC4` | tone beep, siren, silence | VBI | live |
| `$7A5D-$7A66` | `AUDC1..4 = 0` (`sub_7A5B`) | callers `$800B` (`sub_8000`), `$A439` (SELECT), `$BE10` (pause), `$BFA7` (idle blank) | both | `$800B`, `$BE10` live; `$A439`, `$BFA7` static |

`AUDCTL` is written only by the init clear: always `$00` in the game (all channels 8-bit, 64 kHz base; no high-pass,
no join). `STIMER`, `IRQEN` stay 0. Not sound: `SKCTL` reads (keyboard), `RANDOM` reads.
Disk save (`$83E4/$82FB/$83D7`, SIO) makes POKEY noise through the OS; never run, dropped by the port.

## 2. Frame order (what the virtual POKEY must keep)

One video frame, in order:
1. **Main logic** (`$A272`, released by the DLI at beam ~186): sound for channels 1-3 (and 4 during tunes) is written
   early in the frame. Uses `frame_ctr $02` = F and `$78 = F & 1` (set at `$A56C`, driving frames only).
2. **VBI** (beam 248): channel 4 (`$BDA7-$BDF5`), optional silence (`$BE10`), message (`$BED4-$BF72`),
   `COLPF0 = F` (`$BF75`), then `INC $02` (`$BF87`), optional silence (`$BFA7`).

So main and VBI of one frame see the same F. Convert the 8 shadow bytes **once per frame, after the VBI part**.

**The VBI interrupts the logic.** A driving frame's logic runs from beam ~189 to about line 51 of the next frame
(`tests/data/atari_profile_drive.json`: `y_start`, `y_end`), and the VBI fires in the middle (line 248). The sound
writes of channels 1-3 are done before it (verified: the registers at VBI entry equal the model). The VBI, however,
reads `$17 $15 $76 $5D $5F $20 $3A` while later logic (traffic, police, distance, pump entry) may not have run yet.
A port that does the VBI part after the whole logic is therefore at most **one frame earlier** than the original on a
transition of the siren or the message; nothing else differs. Code after the VBI also sees `F+1`; no sound code does.

A register keeps its value until rewritten: many paths below write only some registers, and that is part of the sound
(for example `AUDF4` keeps `$10`/`$40`/siren pitch while `AUDC4` is 0).
Within one main-loop frame `AUDF1` can be written twice (`$A77C` then `$A7EE/$A8AE`) a few hundred cycles apart;
only the last value counts.

Which main-loop code writes, per frame:

| Frame type | ch1 | ch2 | ch3 | ch4 |
|---|---|---|---|---|
| driving (`$5D = 0`) | `$A72A-$A8BF` | `$A6D2-$A727` | none | VBI |
| tune (`$5D != 0`) | `tune_play` | `tune_play` | `tune_play` | `tune_play`, VBI may overwrite (section 5) |
| map (`$3E` bit7) | `map_frame` | none | none | VBI |
| the frame `timer_out` runs (`$A5E4`) | none | none | none | VBI |
| standings / name entry | none | none | none | VBI |

## 3. Channel 2: road, traffic pass, snow, last-hour beep (`$A6D2-$A727`) [live]

Runs first in `drive_frame`, before the engine.

```
pitch = $30                                     ; $A8
if timer_hi $38 == 0 and (F & $1C) == 0:        ; last hour: 4 frames of every 32
    pitch = $AF ; vol = $0F ; dist = $A0
else:
    vol = 0 ; dist = X                          ; X = leftover register, see below
    if not (hazard $32 != 0 and (speed $5F == 0 or $1B bit7)):
        dist = $C0 ; vol = 6                    ; object in slot $62 (nearest)
        if $62 == 0: vol = 3 ; if $63 == 0: vol = 0
        if $77 bit6 (snow) and $1B bit7 == 0 and speed != 0:
            pitch = $05 ; dist = $00 ; vol = 4
AUDC2 = (vol & $5C & $0F) | dist                ; $5C = $FF player, 0 demo/game over
AUDF2 = pitch
```

- There is no separate "pass" event: the volume simply follows slots `$62`/`$63`.
- `$77` = `ground_colour * 8`; bit6 is set for snow (`$30 = $0D`), day and night.
- The last-hour beep has priority over everything on this channel, including snow. It does not depend on the minutes.
- **Leftover X quirk** (hazard legs, car stopped or pushing): `AUDC2` = X as left by `speed_update` this frame:
  `$00` on the road, **`$FF` off the road** (`$A309/$A30F`); `$01` for one frame after a roadside crash (`$A329`);
  `new speed >> 4` after a collision / `auto_gear` at `$A39C` (0 or 1 at these speeds).
  `$FF` has bit 4 set = POKEY **volume-only mode**: a constant DC level, no tone. A converter that reads only
  distortion bits 7-5 would play it as a loud pure tone. **Rule for the port: bit 4 of `AUDCx` set = silent**, or write
  `$00` here. [`$00` live with the hazard flag by poke (80 frames); `$FF` and `$01` static]

## 4. Channel 1: engine, shift, skid, brake, off road, push (`$A72A-$A8C2`)

Tables (section 8): `gear_mask $9373`, `pitch_lo $10A6`, pitch bytes `$1423-$145B`, `lug_below $1098`,
`lug_pitch $10B5`. `PORTA` = `$D300 & $0F` (up `$0E`), `TRIG0 = 0` = fire down. All values below are taken **at that
point of the frame** (speed and gear change inside this code).

```
g = gear $1F
rpm = $52 if speed == 0 else byte[$1400 + pitch_lo[g] + (speed & gear_mask[g])]      ; also $AC
par = $78                                                   ; frame parity 0/1

if skid $69 != 0:                                           ; highest priority; nothing below runs
    if skid bit7 == 0:            vol,f,dist = 15, $1A, $20 ; hazard hit ($50/$40)
    elif (skid & $0F) >= 9:       n = skid & $0F ; vol,f,dist = n, n ^ $0F, $00
    else:                         vol,f,dist = 5, $0A, $C0
    AUDF1 = f | par
    AUDC1 = (vol & $5C & $0F) | dist                        ; NOT halved on snow
    done

AUDF1 = rpm                                                 ; $A77C
dist = $20 ; vol = 7
if g != 0 and speed < lug_below[g]:  AUDF1 = rpm = lug_pitch[g]

if $5C == 0 (demo):   (speed <= $46 and F&7 == 0: speed += 1, auto_gear)
                      AUDC1 = $20 ; done
if police_stop $15 bit7:            goto BRAKE_OR_OFFROAD
if at pump $20 bit6:                vol = 0 ; goto VOL
if $1B bit6 (dead, rolling):        goto COAST_OR_BRAKE
if $1B bit7 (pushing):              push_step()                     ; sub_7B50
                                    if offroad_gate() == no borrow: vol = 0 ; goto VOL
                                    goto NOISE

if shift_lock $12 != 0:  $12 -= 1
elif PORTA == $0E:       if fire:  AUDF1 = rpm = $13                ; $A7EC
                         else:     $12 = $2A ; if gear < 3: gear += 1
if not fire:             goto COAST_OR_BRAKE
if offroad $25 bit7:
    if speed in ($12, $13):  if offroad_gate() == no borrow: goto VOL (vol 7)  else goto NOISE
    if speed > $13:          goto COAST_OR_BRAKE
if speed >= $78:             goto VOL (vol 7)                       ; at the cap the engine is quieter
(accelerate)                 vol = 15 ; goto VOL

COAST_OR_BRAKE:                                             ; $A860
    if $CA bit5 == 0 (stick down; forced when off road at $A311):  goto BRAKE_OR_OFFROAD
    if $1B bit6: vol = 0                                    ; dead engine silent
    goto VOL                                                ; coast: $27

BRAKE_OR_OFFROAD:                                           ; $A86D
    if offroad bit7:
        borrow = offroad_gate()
        if $1B != 0: vol = 0
        if not borrow: goto VOL                             ; engine between the noise bursts
        if speed >= $14 or not fire: speed -= 2
        goto NOISE
    if speed == 0: goto VOL
    auto_gear() ; speed -= 1                                ; brake
    AUDF1 = $0A | par ; dist = $C0 ; vol = 8 ; goto VOL

NOISE:                                                      ; $A891
    AUDF1 = (((speed >> 3) ^ $0F) + $1F) & $FF              ; speed after the -2
    dist = $80 ; vol = 15

VOL:                                                        ; $A8B3
    if $77 bit6 (snow): vol >>= 1
    AUDC1 = (vol & $5C & $0F) | dist
```

`offroad_gate` (`$8435`): `auto_gear(); a = (speed + $10) if speed else 0; $2A -= a;` the borrow of that
subtraction is the trigger (never at speed 0). `push_step` (`sub_7B50`): `F&$1F == 0: speed -= 1`; fire down and
`$1C` bit7 clear: `speed += 1` if `speed < $10`, `$1C = $80`; fire up: `$1C = 0`, `gear = 0`.
A negative speed is set to 0 afterwards (`$A8C2`), after the register writes.

Resulting values:

| Situation | AUDC1 | AUDF1 |
|---|---|---|
| accelerating | `$2F` (snow `$27`) | rpm |
| coasting, stopped, at the speed cap, between off-road bursts | `$27` (snow `$23`) | rpm (`$52` stopped) |
| brake, speed != 0 | `$C8` (snow `$C4`) | `$0A`/`$0B` by parity |
| off-road burst and push scrape | `$8F` (snow `$87`) | `$1F..$2E` from speed |
| pump, dead engine, demo | `$20` | rpm |
| skid (`$69` bit7 clear: hazard hit) | `$2F` | `$1A`/`$1B` |
| skid `$89..$8F` / `$99..$9F` | `$09..$0F` | `((nibble ^ $0F) | par)` |
| skid `$80..$88` / `$90..$98` | `$C5` | `$0A`/`$0B` |

- **Gear shift** has no sound of its own: only the pitch table changes (and `$13` with fire held).
- **Off road is intermittent**: a one-frame noise burst on each `offroad_gate` borrow, engine otherwise; faster speed
  gives more frequent bursts.
- **Pushing makes the same burst sound** at a rate set by the push speed, on or off the road.
- **Pulled over:** while the car still moves, the brake sound plays; at speed 0, `$27`.

### 4a. Where `$69` comes from and how it decays (`speed_update`, before the sound in the same frame) [static + live]

- Roadside object hit (`$10` bit0, `$21 != 0`, `$69 == 0`): speed = 1, `$69 = $8F` (`$9F` when `$7B` bit7).
- Traffic hit (`$0F != 0`, `$32 = 0`, no radar, `$69 == 0`): speed = 1,
  `$69 = ($8F or $9F by $6D sign) & $F0 | tab_9320[old speed >> 4]` (so `$8B..$8F`: starts in the loud branch).
- Hazard hit (`$32 != 0`, or roadside bit with `$21 = 0`): `$69 = tab_1066[$32]` / `tab_106B[$32]` (`$6D` bit7).
- Decay (`$A5AD`, every driving frame with `F&7 == 0`, tune frames included): low nibble 0 -> `$69 = 0`, else `$69 -= 1`.

## 5. Channel 4: beeps and siren (VBI `$BDA7-$BDF5`) [live]

```
x = 0
if $5C bit7 and radar $17 bit7:                       ; SIREN, highest priority
    if JMP at $BDB5 patched ($BDB6 == $B8):           ; after being caught
        a = F >> 2 ; if a >= $20: a ^= $3F            ; triangle $00..$1F..$00, period 256 frames
    else:                                             ; during the chase
        a = (F & 7) ^ 7                               ; saw $07..$00, period 8 frames
    AUDF4 = $20 + a ; x = $A8
    ; beep_timer $03 is NOT touched (it freezes while the siren sounds)
else:
    x = $03
    if $03 & $7F != 0:
        $03 -= 1
        if $03 bit7:                                  ; NOISE RAMP
            AUDC4 = $03 & $8F ; AUDF4 = $10 ; done    ; ignores the tune test below
        x = $AF ; AUDF4 = $40                         ; TONE BEEP
if tune_step $5D == 0: AUDC4 = x                      ; x = 0 or $80 = silent
```

- `AUDC4` is rewritten every frame outside tunes, `AUDF4` only on beep/siren frames.
- Siren patch: `$BDB6 = $B8` at `$A365` (police contact) and `$AD6F` (alongside); back to `$C2` only by `sub_8000`
  (`$8055`: START, OPTION, leg end). The siren stops when `$17` bit7 clears: `$ACC4` (`$17 &= $3F` on any frame with
  demo, tune, empty tank or `$1B != 0`, unless pulled over), `police_alongside` (`$17 = 1`), release (`$17 = 1`).
- The siren therefore sounds through the whole stop and ends at the release.

### 5a. Every writer of `beep_timer $03`

| PC | Value | When | Heard as | Tag |
|---|---|---|---|---|
| `$A3C4` | `2` | START pressed (new game) | 2 frames `$AF`/`$40` | live |
| `$A510` | `2` | OPTION (every `$30`+1 frames while held) | 2 frames | live |
| `$A8F4` | `$8F` | engine blows (`$19` reaches `$80`) | `$8E,$8D..$80` noise, `AUDF4 $10` | live |
| `$A9A1` | `$FF` | pump: blown engine repair | 127 frames, `$8E..$80` then 7 x `$8F..$80` | live (`re_pump_beeps`, `re_snd_blown`) |
| `$A9AB` | `1` | pump: each fuel unit (needs `$03 & $7F == 0`, tested every 8 frames) | 1 frame `$AF`/`$40` | live |
| `$B8CD` | `2` | map: destination changes (stick, and the default pick when the map opens) | 2 frames | live |
| `$BC4B` | `2` | name entry: key down (once per press; an unmapped key re-arms every frame while held) | 2 frames | live (mapped keys); unmapped static |
| `$83E9` | saved byte | `sub_83E4` copies `$00-$7F` back from `$077F` after disk access (called at `$A481`, `$BCAF`) | - | static; disk path only, never run, dropped by the port |

Also cleared by the zero-page clear in `warm_start`.

## 6. Tunes (`tune_play $A60A`) [live]

```
y = tune_step $5D
$14 -= 1
if $14 went negative:
    $14 = 2 (player) or 7 ($5C = 0)
    y += 1 ; if y == $60 (player) or $22 (game over): y = 0
    $5D = y
AUDF4 = T4[y] ; AUDF3 = T3[y] ; AUDF2 = T2[y]
AUDF1 = T1[y] if player else TSORRY[y]
AUDC1 = $A9 if player else $AF
AUDC2 = $AB & $5C ; AUDC3 = $AD & $5C ; AUDC4 = $AD & $5C
if $5D == 0: leg_end                          ; entry 0 written, then sub_8000 silences everything
```

- Start: `arrival $AAD1` (WELCOME, `$5C = $FF`) or `timer_out $A5E4` (SORRY, `$5C = 0`) sets `$5D = 1`. Neither
  writes a tune register on its own frame; the engine values of the arrival frame stay for that frame.
- **`$14` is not reset when a tune starts.** It is 0 after boot and after OPTION, 2 after a WELCOME tune, 7 after a
  SORRY tune. With `$14 = 0` the first tune frame already advances to step 2 (step 1 is never heard); otherwise step 1
  lasts `$14` frames.
- WELCOME: all four channels, pure tones (volumes 9, 11, 13, 13), 3 frames per step. SORRY: **channel 1 only**
  (`$AF`); channels 2-4 get pitches from the same tables but volume 0. `AUDC1` is not masked by `$5C`, so SORRY sounds
  although `$5C = 0`.
- Channel 4 during a tune: the VBI leaves `AUDC4` alone, but it **does** write `AUDF4` for a tone beep or the siren,
  and the noise ramp overwrites both. In practice the siren is off (`$17` masked on the first tune frame) and a beep
  only occurs if `$03` was still running.
- There is no engine, road or traffic sound during a tune.
- **Length** (frames with the tune code running; the arrival / `timer_out` frame comes before them):
  WELCOME **283** with `$14 = 0`, **285** with `$14 = 2`; SORRY **257** with `$14 = 0` [live]. Then `leg_end` and the
  map set-up run with no sound code (all silent: 13-79 VBIs, section 10), then the map.
- `T2 = $13C3`: the four live dumps taken during the tunes (`re_snd_flow.json`, `re_snd_lasthour.json`, key `tables`)
  equal the load image, as do `$88DC/$899C/$893C/$990E`. The neighbouring runtime buffers do not reach it.

## 7. Silence and the other screens

`sub_7A5B` = `AUDC1..4 = 0` (AUDF unchanged).

| Moment | What happens |
|---|---|
| START (`$A419 -> sub_8000`) | all silenced; the same frame's VBI starts the 2-frame beep; map idle from the next frame |
| OPTION (`$A50B`) | all silenced, beep; `$5C = 0` so the map engine is silent too |
| leg end (`$A69B`) | all silenced right after the last tune step; the default destination pick then beeps (2 frames) |
| leg start (fire on the map) | no sound code; driving sound begins next frame (ch2 and ch1) |
| **map, game running** | `AUDF1 = $52`, `AUDC1 = $28` every frame (`$20` while paused or idle-blanked); ch2/3 silent; ch4 = beeps |
| **map, game over / OPTION** | `AUDC1 = 0` |
| **final standings, name entry** | silent except the VBI's channel 4 (name-entry clicks) |
| SELECT standings / route view | `sub_7A5B` once, then a blocking loop; only the VBI's channel 4 can sound [static] |
| "press any key" / Y-N waits | blocking loops, VBI runs: channel 4 only |
| return to attract | `warm_start` zeroes all registers |
| **attract demo** | `$5C = 0`: `AUDC1 = $20`, `AUDC2` volume 0 (`$C0`), pitches still written; no beeps unless `$03` is set; silent |
| **pause** (a keyboard key, no stick/trigger) | `$04` 2-3: VBI silences all each frame; a second key press (or any stick/trigger/console input) resumes. The port has no key for this [live] |
| idle 128 x 256 frames without input (`$4B` bit7) | screen blanked, all silenced [static] |

## 8. Tables (from the load image; `python -I tools/atari_sound_model.py tables`)

```
engine pitch $1423-$145B  ($1423, 57 bytes)
  $1423: 50 4F 4E 4D 4C 4B 4A 49 48 47 46 45 44 43 42 41
  $1433: 40 3F 3E 3C 3B 3A 39 38 37 36 35 34 33 32 31 30
  $1443: 2F 2E 2D 2C 2B 2A 29 28 27 26 25 24 23 22 21 20
  $1453: 1F 1D 1C 1B 1A 19 18 17 16
gear mask  ($9373, 4 bytes)
  $9373: 0F 0F 1F 3F
pitch table low byte  ($10A6, 4 bytes)
  $10A6: 4C 4A 38 23
lug below  ($1098, 4 bytes)
  $1098: F3 10 20 40
lug pitch  ($10B5, 4 bytes)
  $10B5: 46 2A 3C 52
gear by speed>>4  ($9283, 8 bytes)
  $9283: 00 01 02 02 03 03 03 03
traffic skid nibble by speed>>4  ($9320, 8 bytes)
  $9320: 0B 0B 0C 0C 0D 0D 0E 0F
skid value by hazard, view_x >= 0  ($1066, 5 bytes)
  $1066: 8F 50 92 50 50
skid value, view_x < 0  ($106B, 5 bytes)
  $106B: 9F 40 82 40 40
tune AUDF1  ($893C, 96 bytes)
  $893C: 00 B6 B6 B6 B6 B6 B6 B6 B6 C1 C1 C1 C1 C1 C1 C1
  $894C: C1 D9 D9 D9 D9 D9 D9 D9 D9 F3 F3 F3 F3 F3 F3 F3
  $895C: F3 B6 B6 B6 B6 B6 B6 B6 B6 C1 C1 C1 C1 C1 C1 C1
  $896C: C1 F3 F3 F3 F3 F3 F3 F3 F3 C1 C1 C1 C1 C1 C1 C1
  $897C: C1 B6 B6 00 00 F3 00 A2 00 B6 B6 B6 B6 B6 B6 B6
  $898C: B6 B6 B6 B6 B6 B6 B6 B6 B6 B6 B6 B6 B6 B6 B6 B6
tune AUDF2  ($13C3, 96 bytes)
  $13C3: 00 79 79 00 00 79 00 79 00 79 79 79 79 79 79 00
  $13D3: 00 28 28 2F 2F 2F 2D 2D 2D 28 28 28 28 28 28 00
  $13E3: 00 28 28 3C 3C 3C 35 35 35 2F 2F 79 79 79 6C 6C
  $13F3: 6C 28 28 3C 3C 3C 35 35 35 79 79 2F 2F 2F 2D 2D
  $1403: 2D 79 79 00 00 79 00 79 00 79 79 79 79 79 79 79
  $1413: 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79
tune AUDF3  ($899C, 96 bytes)
  $899C: 00 5B 51 00 00 5B 00 51 00 51 51 51 51 51 51 00
  $89AC: 00 51 51 60 60 60 5B 5B 5B 51 51 51 51 51 51 00
  $89BC: 00 51 51 79 79 79 6C 6C 6C 60 60 51 51 51 48 48
  $89CC: 48 51 51 79 79 79 6C 6C 6C 51 51 60 60 60 5B 5B
  $89DC: 5B 51 51 00 00 5B 00 51 00 5B 5B 5B 5B 5B 5B 5B
  $89EC: 5B 5B 5B 5B 5B 5B 5B 5B 5B 5B 5B 5B 5B 5B 5B 5B
tune AUDF4  ($88DC, 96 bytes)
  $88DC: 00 3C 3C 00 00 3C 00 3C 00 3C 3C 3C 3C 3C 3C 00
  $88EC: 00 3C 3C 48 48 48 44 44 44 3C 3C 3C 3C 3C 3C 00
  $88FC: 00 3C 3C 5B 5B 5B 51 51 51 48 48 3C 3C 3C 35 35
  $890C: 35 3C 3C 5B 5B 5B 51 51 51 3C 3C 48 48 48 44 44
  $891C: 44 3C 3C 00 00 3C 00 3C 00 3C 3C 3C 3C 3C 3C 3C
  $892C: 3C 3C 3C 3C 3C 3C 3C 3C 3C 3C 3C 3C 3C 3C 3C 3C
SORRY AUDF1  ($990E, 34 bytes)
  $990E: 00 F3 79 F3 80 F3 88 F3 90 F3 99 F3 A2 F3 79 79
  $991E: A2 A2 F3 D9 F3 F3 F3 F3 F3 F3 F3 F3 00 00 00 00
  $992E: 00 00
```

Engine pitch table bases: gear 0 `$144C`, gear 1 `$144A`, gear 2 `$1438`, gear 3 `$1423` (index `speed & gear_mask`,
so gear 0 reads `$144C-$145B`, gear 1 `$144A-$1459`, gear 2 `$1438-$1457`, gear 3 `$1423-$1462`). The last seven
gear-3 indices (`$39..$3F`) run past the pitch bytes into `tab_145C` (`00 1A 2F 3F 4B 56 5C`). For sound this is
hidden: in gear 3 speeds below `$40` use the lug pitch, and speed never reaches `$79` (cap `$78`). The value still
reaches `$AC` (rpm: needle, fuel burn) in the skid case, so keep the 64 bytes `$1423-$1462` as one table.

## 9. Message line [live]

**When:** computed every frame in the VBI (`$BED4-$BF74`), also on the map (where the line is not displayed), not on
the standings screen. It writes only the display-list pointer `$0A05/$0A06`.

```
if $5C bit7 == 0:                         ; demo or game over
    if tune_step != 0: msg 9 (SORRY)
    else:              attract line at $8A00 + byte[$BEE4]    ; $0C or $1B
else, first match:
    tune_step != 0                                              -> 1  WELCOME
    $17 bit7 and bit6 and speed == 0 and $76 == 0               -> 10 if $15 bit6 else 7
    $20 bit6                                                    -> 11 FILL'ER UP?
    dist_hi $3A != 0 and ($1A >= 2 or
        (($3A & $F0) != 0 and ($3A & $0F) < 2))                 -> 8 if $20 bit0 else 12  (GAS ON LEFT/RIGHT)
    $1B bit6                                                    -> 5 if fuel $23 == 0 else 4
    $1B bit7                                                    -> 6  PUSH TO PUMP
    $17 bit7                                                    -> 3  RADAR WARNING
    $3A == $13 or $12                                           -> 13 CITY LIMITS
    $23 < 9                                                     -> 2  LOW FUEL
    else                                                        -> 0  blank
```

- 7 WHERE'S THE FIRE needs `$15` bit6 clear (caught alongside), 10 OK, WISE GUY!! bit6 set (collision).
- `$3A = 0` (under 10 miles to go) suppresses the gas sign even when `$1A >= 2`.
- The attract line: `$8A0C` as loaded and after the route screen's "N" (`$A4BA`); `$8A1B` after a finished game's
  "press any key" (`$BCF2`). The byte survives `warm_start` (it is in code).

**Text bytes** (16 screen codes per line; code `& $3F` = glyph, ASCII = code + `$20`; bits 7-6 = 0 = colour PF0):

```
    0 $978B 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00  |                |
    1 $8A56 00 01 01 01 00 37 25 2C 23 2F 2D 25 00 01 01 01  | !!! WELCOME !!!|
    2 $914D 00 00 00 00 2C 2F 37 00 26 35 25 2C 00 00 00 00  |    LOW FUEL    |
    3 $954D 00 00 32 21 24 21 32 00 37 21 32 2E 29 2E 27 00  |  RADAR WARNING |
    4 $934D 00 25 2E 27 29 2E 25 00 22 2C 2F 37 2E 01 00 00  | ENGINE BLOWN!  |
    5 $924D 00 00 00 2F 35 34 00 2F 26 00 27 21 33 00 00 00  |   OUT OF GAS   |
    6 $944D 00 00 30 35 33 28 00 34 2F 00 30 35 2D 30 00 00  |  PUSH TO PUMP  |
    7 $89FC 37 28 25 32 25 07 33 00 34 28 25 00 26 29 32 25  |WHERE'S THE FIRE|
    8 $8A38 00 00 00 27 21 33 00 2F 2E 00 2C 25 26 34 00 00  |   GAS ON LEFT  |
    9 $9C22 00 00 00 00 00 00 33 2F 32 32 39 00 00 00 00 00  |      SORRY     |
   10 $8A47 00 2F 2B 0C 00 37 29 33 25 00 27 35 39 01 01 00  | OK, WISE GUY!! |
   11 $904D 00 00 00 26 29 2C 2C 07 25 32 00 35 30 1F 00 00  |   FILL'ER UP?  |
   12 $8A2A 00 00 27 21 33 00 2F 2E 00 32 29 27 28 34 00 00  |  GAS ON RIGHT  |
   13 $9773 00 00 23 29 34 39 00 2C 29 2D 29 34 33 00 00 00  |  CITY LIMITS   |
  att $8A0C 00 02 33 34 21 32 34 02 00 25 2E 27 29 2E 25 00  | "START" ENGINE |
  att $8A1B 00 02 33 25 2C 25 23 34 02 00 26 29 25 2C 24 00  | "SELECT" FIELD |
```

**Alignment:** ANTIC mode 6 (DL byte `$46`, no HSCROL), narrow playfield (`DMACTL = $31`): 16 characters of 8 colour
clocks, character i at colour clock `$40 + 8i`, i.e. the 16 bytes fill the narrow line exactly; centring is in the
data. Beam lines 37-44, OS ROM font (CHBASE `$E0`). Pixel rules and NES tiles are already in `tools/dash_msg.py`.

**Colour:** `$BF75`: `COLPF0 = frame_ctr` (value before this VBI's `INC`), every frame, for every message including
blank and attract lines. GTIA ignores bit 0, so the colour byte changes every 2 frames: luminance steps through
8 values every 16 frames, hue changes every 16 frames, the whole palette in 256 frames. On the standings screen
`COLPF3` gets the same treatment (`$BD41`), a different line.

## 10. Tune frames (dispatch `$A566`, `tune_play`) [live: instruction profile over 60 frames]

On a frame with `tune_step != 0`:

| Runs | Skipped |
|---|---|
| input (`$A280`), `speed_update` (`$A2E7`: LFSR, off-road flag, **collisions**, skid start, auto gear) | ET clock (`$A53E`) |
| console keys, `odd_frame` toggle, `$78`, **timer-zero check** (`timer_out` can still fire) | `car_dead_check` |
| **skid decay** (`$A5AD`), `tod_tick` | `drive_frame`: ch1/ch2 sound, throttle/brake/shift, over-rev |
| `tune_play` | fuel burn, fuel gauge blink, radar lamp, `pump_fill`, leg timer, distance, arrival test |
| **`police_hold` and the radar timer code `$AC77-$ACDB`** | steering, view scroll, curve push |
| object count + `hour_update` (`$ACDD-$ACFF`) | curve step, traffic move/spawn, `police_alongside`, geometry, roadside, markings, player car rows, road DL |
| `drive_tail` (`band_tables`, then `dash_digits` + `skyline_rows` on even frames) | |

**Exact path of a tune frame, in order:**

1. `$A280` input; `$A2E7` `speed_update`; `$A39F` console keys; `$A51B` `clock_update` (leaves at `$A525`).
2. `$A566`: `$2F ^= $80`, `$78 = F & 1`; if the timer `$38:$37` is 0 -> `timer_out`.
3. `$A578`: `tune_step != 0` jumps to `$A5AD`, so the player-game dead-car check is skipped.
4. `$A5AD` skid decay; `$A5BF` `tod_tick`; `$A603` -> `$A60A` `tune_play`.
5. `$A66A JMP $AC77` `police_hold`; `$ACDD` object count; `$ACED` `hour_update`; `$ACFA JMP $B7CD`.
6. `$B7CD` `drive_tail` (`band_tables`); on frames with `$2F` bit7 clear also `$BA5A` `dash_digits` (needles still
   step, digits, odometer) and its `skyline_rows` call; `$BC02` -> `frame_wait`.

The VBI and the DLI keep running as on any driving frame.

Notes:

- `police_hold` on a tune frame: if pulled over (`$15` bit7 and `$63 != 0`) speed/gear stay 0 and `$16` keeps counting
  (release can happen during the tune); otherwise `$ACB4` sees `tune_step != 0` and does `$17 &= $3F`: the radar
  warning, police car state and siren end on the first tune frame.
- `speed_update` runs completely: collision latches are still collected by the DLI each frame, so a contact that is
  frozen on screen can start a skid (and set speed) during the tune.
- If the arrival and the timer reaching 0 fall on the same frame, the next frame takes `timer_out` instead: `$5D`
  restarts at 1 with `$5C = 0` (SORRY).
- The arrival frame itself is a **normal driving frame for sound** (engine written, `$5D` set later in that frame);
  the tune writer first runs on the next frame. Same for `timer_out`, which writes no sound at all that frame.
- The frame on which `timer_out` fires skips car_dead_check, skid decay, tod and `police_hold`, and goes
  `$ACED -> drive_tail`.

**The pass on which the tune ends** runs steps 1-4 only (no `police_hold`, no `drive_tail`), then, in this one long
main-loop pass without returning to `frame_wait`:

1. `leg_end $A66D`: carry-over timer, total miles; player game: `city_from = city_to`, `map_mark_leg $8155`.
2. `$A699`: `SEC/ROR $3E` (map mode) **before** the map is built.
3. `sub_8000`: silence, police / speed / skid / tune state cleared, PMG pages cleared, siren patch and DLI patches
   reset, clock dial, city names and markers.
4. `avg_mph` and its three digits; player game: `field_place_tbd $84CE`.
5. `map_select_dest` (A = 7: default destination, timer, status line, beep) -> `race_end_check` -> with the trigger
   up it falls through `$BA57` into `dash_digits` -> `frame_end`.

[live] `$3E` bit7 is already set at the first VBI of that pass (the tune's last frame), so the VBI shows the map
display list while the main loop is still building the map. The pass lasts 13 VBIs after a timeout and 35-79 after an
arrival (`re_snd_lasthour`, `re_snd_flow`, `re_snd_finish`); that the difference is `field_place_tbd` (player game
only) is **inferred**, not profiled. The VBI runs normally throughout; the first `map_frame` comes after it.

Instructions executed over 60 frames (`re_snd_tuneframes.json`; states by poke):

| Routine | driving | WELCOME | SORRY | SORRY, pulled over | WELCOME, radar + skid |
|---|---|---|---|---|---|
| drive_input $A280 | 1380 | 1380 | 1380 | 1380 | 1380 |
| speed_update: rng/offroad/collisions $A2E7 | 1860 | 1860 | 1860 | 1860 | 1860 |
| console_keys $A39F | 420 | 420 | 420 | 420 | 420 |
| clock_update ET $A53E | 208 | 0 | 0 | 0 | 0 |
| frame_body/timer check $A55F | 660 | 660 | 660 | 660 | 660 |
| car_dead_check $A580 | 240 | 0 | 0 | 0 | 0 |
| skid decay $A5AD | 215 | 220 | 220 | 220 | 212 |
| tod_tick $A5BF | 255 | 255 | 255 | 255 | 255 |
| tune_play $A60A | 0 | 1800 | 1792 | 1792 | 1800 |
| drive_frame sound ch2 $A6D2 | 1350 | 0 | 0 | 0 | 0 |
| engine/throttle $A72A | 3180 | 0 | 0 | 0 | 0 |
| overrev_check $A8CA | 2100 | 0 | 0 | 0 | 0 |
| fuel burn / gauge / radar lamp $A92D | 1230 | 0 | 0 | 0 | 0 |
| pump_fill $A992 | 0 | 0 | 0 | 0 | 0 |
| timer countdown / distance $A9C1 | 2824 | 0 | 0 | 0 | 0 |
| steer_input / view scroll $AADC | 2913 | 0 | 0 | 0 | 0 |
| police_hold + radar timer $AC77 | 840 | 600 | 480 | 1095 | 600 |
| object count + hour_update $ACDD | 2554 | 2640 | 2640 | 2700 | 2640 |
| curve / police_alongside / spawn $ACFF | 2000 | 0 | 0 | 0 | 0 |
| curve_step / geometry / traffic $AED2 | 87592 | 0 | 0 | 0 | 0 |
| roadside / pump entry / markings $B280 | 30951 | 0 | 0 | 0 | 0 |
| player car rows $B508 | 2170 | 0 | 0 | 0 | 0 |
| shape copy / road DL build $B554 | 48527 | 0 | 0 | 0 | 0 |
| drive_tail $B7CD | 240 | 240 | 240 | 240 | 240 |
| map_frame $B7DA | 0 | 0 | 0 | 0 | 0 |
| dash_digits $BA5A | 11760 | 11790 | 11040 | 11054 | 11790 |

POKEY write trace over 10 frames: 50 writes driving (`AUDC2, AUDF2, AUDF1, AUDC1` + the VBI's `AUDC4`), 80 in a tune (the eight registers; the VBI writes nothing). (`police_hold` range: 8-10 instructions per frame is the `$ACB4 -> $ACC4` radar mask; 18 when pulled over, where `$16` was seen counting `$21 -> $33`.)

## 11. Differences from spec 6a and surprises

1. **Siren has two shapes.** Chase: `AUDF4 $27 -> $20` sawtooth every 8 frames. The `$20-$3F` slow triangle
   (256 frames) starts only after being caught (`$BDB6 = $B8`). 6a describes one sweep.
2. **`beep_timer` freezes while the siren sounds** (the VBI skips it). A pump click requested then would never end.
3. **Off road is not a steady noise:** one-frame bursts on `offroad_gate` borrows, the engine in between.
4. **Pushing makes those noise bursts too** (`$8F`), on or off the road; 6a only mentions `$20` at the pump.
5. **Engine volume drops to 7 at the speed cap `$78`** with the throttle down, and at the off-road floor.
6. **Skid fade values include parity:** `AUDF1 = (nibble ^ $0F) | par`; skid is never halved on snow.
7. **Channel 2 leftover-X quirk** on hazard legs when stopped; can give `AUDC2 = $FF` (volume-only, silent on POKEY).
8. **Brake sound also plays while being pulled over** (until the car is stopped).
9. **The tune counter `$14` carries over between tunes**, so tune length varies (283 / 285 frames), and step 1 is not
   heard on the first tune after boot.
10. **Noise-ramp beeps ignore the tune gate** and would overwrite channel 4 of a tune (a pump repair still running at a
    timeout is the realistic case).
11. **The map has its own engine idle** (`$52`, `$28`) and every new map gets a 2-frame beep from the default pick.
12. **The VBI interrupts the driving logic** (section 2).
13. 6a "brake ... AUDF1 `$0A/$0B`", "road `$C0/$C3/$C6`", the beep table and the tune volumes are confirmed.

### 11a. Where `docs/STAGE7_SOUND_DESIGN.md` differs from the original (for the builder)

| # | Design says | Original |
|---|---|---|
| D1 | `pure` = distortion `$A0/$E0` (section 3) | `AUDC2` can be `$FF` (bit 4 = volume-only, silent). Treat bit 4 as silent, or write `$00` in the quirk case; otherwise a loud tone on hazard legs when stopped off road |
| D2 | Tune mode = AUDC1 pure; WELCOME when AUDC3 **or AUDC4** audible | SORRY with a noise-ramp beep running has `AUDC4 = $8x` audible. Test AUDC3, or AUDC4 *pure* |
| D3 | 6.2 order decides "tune frame" at the end of `_rd_frame` | The tune writer runs only if `$5D != 0` **at the start** of the frame (`$A603`). The arrival frame plays the engine; the `timer_out` frame writes nothing. Latch a flag at the dispatch; do not test `$5D` at `rdf_end` for this. The VBI part does read `$5D` at the end (so `AUDC4` is already left alone on the arrival frame) |
| D4 | 6.2 snapshot `g_5F g_1B g_62 g_63 g_38` | Sufficient for channel 2: `$02`, `$32`, `$5C` do not change later in the frame (`$77` is rewritten later by `scene_colours`; channels 1 and 2 use the previous value); the quirk also needs X (use `offroad ? $FF : $00`, silent either way, see D1). `F` for sound, siren, `msg` and `$78` must be the same value the logic used (no increment between) |
| D5 | Step a: "`$27` at `L_A77A`, `$2F` accelerate" + "snow halving" | Halve the **volume nibble only** (`$2F -> $27`, `$C8 -> $C4`, `$8F -> $87`); never halve the skid values; `$2F` is not set at speed `>= $78` or at the off-road floor without a borrow |
| D6 | Step c Mesen check "siren sweep `$20-$3F`" | Chase is `$20-$27`; `$20-$3F` only after the catch |
| D7 | Step d "arrival ... 288 frames" | 283 (`$14 = 0`) or 285 (`$14 = 2`) tune frames, then silent frames until the map |
| D8 | Step d "still runs `_rd_speed` up to the skid tick" | `car_dead_check` is **inside** that range and is skipped on tune frames, as is the ET clock. See the exact path in section 10 (police_hold, object count / hour, drive_tail + dashboard on even frames also run) |
| D9 | 6.3 "on the frame a tune ends clear `snd_pk`" | Right, and not enough: `sub_7A5B` runs at **every** new map / game (`sub_8000`: START, OPTION, leg end). Map frames write only channel 1, so `AUDC2/3/4` must be zeroed on every map entry, debug shortcuts included (design open point 3: yes, clear) |
| D10 | Mode 2 is called from `_rd_frame`; standings are listed under "sound not called" | The Atari's channel 4 keeps running on the standings and name-entry screens (clicks). The VBI part (and converter) must run in those loops, or the screens must at least silence channels 1-3 and run `beep_timer` |
| D11 | 6.2 assumes the VBI part sees end-of-frame state | The original VBI sees mid-logic state: siren / message transitions can be one frame earlier in the port. Accepted difference |

## 12. Validation

`python -I tools/atari_sound_model.py check`: **24039 frames** in 13 captures, real play
(pokes listed per frame in each file). **Mismatches: 1.** Every frame is compared from the
registers observed on the previous frame (no cascading); `state $xx` rows check the variables the sound code updates.

```
24039 frames
  re_snd_blown.json                  1736 frames     0 mismatches  tables ok
  re_snd_consol.json                  678 frames     0 mismatches  tables ok
  re_snd_crash.json                  4350 frames     0 mismatches  tables ok
  re_snd_drive.json                  1320 frames     0 mismatches  tables ok
  re_snd_empty.json                  1090 frames     0 mismatches  tables ok
  re_snd_finish.json                 1557 frames     1 mismatches  tables ok
  re_snd_flow.json                   2101 frames     0 mismatches  tables ok
  re_snd_hazard.json                 2002 frames     0 mismatches  tables ok
  re_snd_lasthour.json               1425 frames     0 mismatches  tables ok
  re_snd_offroad.json                2170 frames     0 mismatches  tables ok
  re_snd_police.json                 3910 frames     0 mismatches  tables ok
  re_snd_police_contact.json          610 frames     0 mismatches  tables ok
  re_snd_snow.json                   1090 frames     0 mismatches  tables ok

category                  compared  mismatched
  VBI beep noise ramp           157        0
  VBI beep tone                 115        0
  VBI ch4 idle                21338        0
  VBI pause silence             748        0
  VBI siren caught             1098        0
  VBI siren chase               570        0
  attract/demo                  108        0
  brake                         132        0
  dead rolling                  631        0
  engine                      15043        0
  map idle                      947        1
  message                     23522        0
  no main sound code           1527        0
  off road                      660        0
  police stop                  1080        0
  pump                          405        0
  pushing                      1340        0
  skid                         1045        0
  state $03 after VBI         24026        0
  state $12 after main        20444        0
  state $14 after main         1108        0
  state $2A after main        20444        0
  state $5D after main         1108        0
  tune SORRY                    257        0
  tune WELCOME                  851        0
```

The one mismatch (`re_snd_finish` frame 664) is interrupt timing, not a rule: on the first map frame after the long
`leg_end` work, the VBI arrived between `$B7DA` and the `AUDF1` store, so the write is seen one frame later.

All 14 message indices and the attract line occur in the captures. Several messages were forced with pokes.

What the model takes as input rather than computes: the state at `$A603` / `$B7DA` / `$BDA7` (including the X register
for the channel 2 quirk), and the calls of `sub_7A5B` (recorded as events; only the `leg_end` and pause ones change
what is compared). The "off road" / "brake" counts are driving-sound frames in that situation; the snow variants are
inside them (about 1,100 frames with `$77` bit6, by poke of `$30`).

Captures: `drive` (gears, brake, lug, `$13`, speed cap), `offroad`, `snow`, `crash` (skid values by poke, then natural
hits; also a natural police chase and stop), `hazard` (rain by poke), `lasthour` (timer by poke, SORRY, game-over
standings, attract), `flow` (attract, START, map picks, two arrivals), `finish` (race completed, name entry typed),
`consol` (OPTION held, START, keyboard pause), `blown` (natural over-rev, push, pump by poke, repair), `empty`
(out of gas, signs, city limits), `police` (natural radar, alongside), `police_contact` (contact stop by poke,
release). Older data (`atari_pokey_*.json`, `re_blown_beep`, `re_pump_beeps`) has no game state and is not replayed.

## 13. Open points

Not captured live (rules from the listing only):
- `AUDC2 = $FF` / `$01` quirk values (hazard leg, stopped off the road).
- SELECT's `sub_7A5B` call and channel 4 behind the route screen; the idle blanking (`$4B` bit7).
- The lug-pitch / gear-3 table overrun in the skid case (not audible).
- Repeated clicking while an unmapped key is held in name entry.
- Pump entry itself was reached by poke (`$20` bit6), not by driving into a station; the contact police stop in
  `police_contact` by poke (a natural contact stop was not forced; `crash` and `police` have natural stops).
- Snow, rain, race end, last hour and the timeout were reached by poke.

For S8 (attract), not sound: after "PRESS ANY KEY TO RACE AGAIN" the key is still down when the restarted game
first reads the keyboard, so `$04` becomes pause: in `re_snd_lasthour` and `re_snd_finish` every `attract_after` frame
has `$04 = 2` (demo frozen and silent) until stick, trigger, console or another key press. The captures held the key 6
frames.

Unknown / not examined:
- How POKEY's distortion timbres sound on hardware (the design document's subject).
- Disk-save sounds (SIO), dropped by the port.
- Port questions, not Atari ones: which NES action stands for a keyboard key in name entry (one click per accepted
  character or delete), and whether the port wants the keyboard pause at all.
