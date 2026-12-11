# Stage 7 - sound: as built

NES side of `docs/STAGE7_SOUND_DESIGN.md`; Atari behaviour from `docs/STAGE7_SOUND_RE.md` (it wins where they differ).

## Step a (2026-12-11): virtual POKEY, driver, converter, APU, engine, message writer to bank 3

Built, not play-tested.  `.\build.ps1` -> `roms/road_race.nes`.  Steps b-e are not built.

### 1. What you hear in this step

| State | Sound |
|---|---|
| map, game running | engine idle (AUDF `$52`, volume 8) |
| driving | engine: pitch by rpm / lug / `$13`, volume 15 throttle, 7 coasting / at the cap / stopped, halved on snow, 0 at the pump, dead engine, between push bursts |
| brake, off road, push scrape | **placeholder:** the engine at the volume of the Atari's VOL entry (step b) |
| skid | **placeholder:** the last engine registers are held (step b) |
| leg end frame, standings, name entry, route view, game over | silent |
| arrival / timeout tune | **silent** (step d) |

No road / traffic sound, beeps, siren or messages yet.

### 2. Files

| File | Change |
|---|---|
| `src/nes/snd.s` (new) | `_snd_call` trampoline (fixed bank, restores the caller's bank); bank 3: APU init (mode 0), per-frame dispatch + converter + APU writes (mode 2), message-line writer moved from `dash.s` (mode 3) |
| `src/nes/speed.s` | engine stores into `_snd_pk+0/+1` at the Atari's points (`$A77C`, `$A792`, `$A7EE`, `$A8B3-$A8BF`); label `_rd_eng` (`$A72A`) |
| `src/nes/road_live.s` | `_snd_call` mode 0 in `_rd_reset`, mode 2 at the end of `_rd_frame` |
| `src/nes/dash.s` | `ds_msg_units` -> `ds_msg_stub` (calls mode 3 only while there is something to write); scratch ZP exported |
| `tools/nes_road_gen.py` | message tiles / rows -> `gen/snd_msg.s` (`_CODE_3`) instead of `dash_gen.s` |
| `tools/nes_sound_gen.py` (new) | `gen/snd_tab.s`: engine, buzz and noise tables, 256 entries each, from the reference model |
| `tools/nes_sound_render.py` | reference model `convert()`: three corrections (section 3) |
| `build.ps1` | `snd.s` linked after `gen/*.s`; check that banks 1-3 start with `gen/sky_data.s` byte for byte; `snd_entry` in bank 3, `_snd_call` in the fixed bank; sound generator |
| `tools/host_sound.py`, `tests/host_sound.ps1`, `tests/nes_sound.mjs`, `tests/nes_sound_margin.mjs` (new) | checks |
| `tools/README.md` | four rows |

### 3. Deviations from the design

1. **Engine registers are written in `speed.s` at the Atari's own store points**, not rebuilt in mode 2 from `_ds_ac`.
   `$A7` is reused and `$77` (snow) is rewritten later in the frame, and the attract and skid paths skip the halving.
2. `convert()` and the asm treat **AUDC bit 4 as silent** (D1) and enter WELCOME only on AUDC3, or on a *pure* audible
   AUDC4 (D2).
3. `convert()` gave brake / skid **25 % duty**; design sections 2.4 and 3 choose 12.5 %.  Model and asm use 12.5 %.
4. **D9:** every map frame zeroes AUDC2-4 (not only map entry): it covers new game and every shortcut.  The first map
   frame is also silent on channel 1, so the display-off upload holds silence.
5. The frame whose A press starts the leg counts as a map frame (the Atari writes no driving sound then; without this the
   upload would hold an engine note from the previous leg's speed).
6. Tables are 256 entries (engine period, buzz period, noise index) instead of an 83-entry engine table and noise
   thresholds: the asm equals the model for every byte.
7. `_snd_call` mode numbers: 0 init, 2 end of frame, 3 message stripes (1 unused).
8. The converter implements the **default mapping only** (`SND_ENGINE_TRI`, noise road, arpeggio: not built;
   `engine_k`, duty and the road noise index are generator constants).
9. **The `timer_out` frame is silent** (AUDC1-4 = 0).  Per D3 the original writes nothing on it, so the engine registers
   stay for one more frame.  To fix with the tune writer in step d.
10. The reference model `tools/nes_sound_render.py` (written with the design) was **edited**: items 2 and 3.  Brake / skid
    renders and the brake rows of `metrics` made before this step do not match it; re-run `render` / `metrics` if needed.

### 4. Hooks for the later steps

| Step | Where |
|---|---|
| b road | `snd.s` `sf_road`; snapshot at `speed.s` `tk_done` / `_rd_eng` |
| b skid / brake / noise | `speed.s` at `L_A741` (skid), `L_A8A1` (brake), the four "noise burst: step b" comments; `snd_vol` ORs `#$20`, step b needs the distortion in `$A7` |
| c beeps, siren | `snd.s` `sf_vbi` (runs on every frame type, standings included: D10) |
| d tunes | `snd.s` `sf_drive`, the `_rd_frz` branch (latched at the dispatch, D3). The `timer_out` frame is silent now; the original leaves the registers |
| e messages | `snd.s` `sf_vbi`; `dash.s` `_ds_msgcol` |

### 5. Budgets (`roms/road_race.map`)

| Area | Free before | Free after |
|---|---|---|
| fixed `_CODE` (below `_ROADTAB`) | 89 | 217 |
| `_FIXHI` | 18 | 18 |
| bank 0 `_ROADINIT` | 33 | 1,143 |
| bank 3 | 14,096 | 10,610 |
| bank 5 / bank 6 | 3,702 / 1,909 | 3,702 / 1,909 |
| RAM | 147 | 118 |
| ZP | 19 | 19 |

ROM 131,088 B, mapper 30, unchanged.  Skyline records: bank 1 16,144 B, bank 2 16,368 B, bank 3 2,288 B, all at the
start of their banks (build check; a wrong link order was tried once and the check threw).

### 6. CPU

`tests/nes_sound_margin.mjs`: kernel idle = `rd_kernel` entry -> sprite-0 hit, dense traffic by poke with a city
approach, leg end, map and restart; 5,504 video frames.  The three ROMs were aligned on the logic-frame counter and fed
the same pad sequence: end state identical (`_rd_nend` 5570, RNG, `$02`, miles, speed) and 4,987 road-kernel frames each
(+ 498 map + 10 display-off frames), so **sound cost no frame**.

| ROM | min idle | frames < 1536 | < 2048 | < 2560 | < 3072 | < 1024 |
|---|---|---|---|---|---|---|
| before (`road_race_s62b.nes`) | **1,498** | 1 | 15 | 140 | 473 | 0 |
| new ROM, per-frame call patched to NOPs | 1,449 | 1 | 16 | 158 | 511 | 0 |
| after step a (`road_race.nes`) | **1,036** | 13 | 120 | 429 | 961 | 0 |

(The design measured 1,855 before, on a different drive.)

| `_snd_call(2)`, trampoline included | cycles |
|---|---|
| step a on a driving frame (Mesen, NMI time subtracted) | 374-468 |
| host, engine only | 421 |
| host, worst **driving** state of the finished sound (brake + last-hour beep + siren) | 859 |
| host, every state (tune states: frozen, light frames) | 887 |

**Verdict.** Step a is above the design's 400-cycle line: no fallback used.  **The complete Stage 7 does not fit that
line as designed:** 1,498 - 859 (converter, worst driving state) - about 380 (the design's estimate for the unbuilt
rules and the snapshot) = **about 260 cycles** left in the worst frame.  It is a coincidence of the densest frame with
the rarest sound state, not a measured frame, and still above 0.

For steps b-c:
- **The design's NMI-tail fallback would not help.**  The logic already runs past the NMI on every driving frame, so
  NMI + logic + window A are one budget up to the sprite-0 hit; moving the converter into the NMI moves cycles inside it
  (and adds the published copy).
- The lever is the converter's cost: a 256-entry pure-tone period table instead of `sn_pure` / `sn_tri` (siren,
  beeps), an unrolled volume loop, and road / beep rules written straight into the virtual POKEY.  Re-measure after b.


### 7. Verification

| Check | Result |
|---|---|
| `tests/host_sound.ps1`: converter = `convert()` on 34,619 capture frames (1,330 distinct states), 3,840 class-sweep and 20,000 random states; `$4003/$4007/$400B` written only on a high-bits change; init values | PASS |
| same: engine AUDF1 / AUDC1 against the Atari's own registers on 18,857 captured engine frames (`re_snd_*.json`) | 0 differences |
| same: 20,444 capture states and 20,000 random states against `engine_sound()`; 20,000 dispatch cases | PASS |
| `node tests/nes_sound.mjs` (Mesen, 2A03 state): idle, throttle through the gears, coast, leg end, route view, game over; message CHR and screen lines 28-39 identical to `road_race_s62b.nes` on all 16 lines | ALL PASS |
| `host_speed`, `host_flow`, `host_map_screen`, `host_map_text`, `host_pump`, `host_collision`, `host_traffic`, `host_standings`, `host_map_tiles`, `host_oam_car`, `host_skyline` | PASS |
| `host_oam_build` | exit 1 with **the same report on `road_race_s62b.nes`** (roadside reference differences, `_oam_car` store to `$57`): older than this step |

Not run: `nes_smoke.mjs` (open item 7) and the other Mesen traces.

Seen in Mesen: from boot the new ROM runs **one logic frame behind** the pre-sound ROM (the display-off init is longer
and crosses one frame boundary); the offset stays 1 during play (`_rd_nend` at video frames 90 / 300 / 900 / 2764).

## Step b (2026-12-11): converter cost, then road / traffic, brake, off road, push, skid

Built, not play-tested.  `.\build.ps1` -> `roms/road_race.nes`.  The step-a ROM is kept as `roms/road_race_s7a.nes`.

### 8. Converter, rebuilt for speed (output unchanged)

| Change | Why |
|---|---|
| decided per APU channel and written at once: no work variables | no init / copy pass |
| `snd_kind[AUDC]` (256 B) | replaces the volume loop and the distortion tests |
| pure-tone and triangle period tables (4 x 256 B) | replaces the `7F` arithmetic |
| `_snd_frame_call`, a second trampoline used only at the end of `_rd_frame` | bank 0 caller keeping no registers: no save / restore.  `_snd_call` now has modes 0 and 3 only |
| "skip channels that did not change": **not done** | the compare costs about 80 cycles on exactly the worst frames, more than a channel costs to convert |

Host cycles, same states and priming on both ROMs (`python -I tools/host_sound.py --bench [--rom ...]`):

| states | `snd_convert` max, before -> after | whole per-frame call max, before -> after |
|---|---|---|
| engine only | 315 -> 156 | 421 -> 217 |
| engine + road | 401 -> 218 | 507 -> 279 |
| every driving combination | **758 -> 246** | **864 -> 307** |
| every captured state | 673 -> 226 | 779 -> 287 |
| every state (tunes included) | 763 -> 249 | 869 -> 310 |

The output equals `convert()` on all 70,419 states of the host check, which now includes every AUDC byte on every channel
and every combination of the classes.  Because the call is cheaper, the one-frame boot offset of step a is gone
(`$02` = the pre-sound ROM's again).

### 9. Sounds added (all in `speed.s`, at the Atari's own points)

| Sound | Atari | NES |
|---|---|---|
| road / traffic pass (volume 6 / 3 by slots `$62` / `$63`) | `$A6D2-$A727` | pulse 2, 87 Hz, 12.5 % |
| snow road | same | noise, period 160, volume 4 |
| last-hour beep | same | pulse 2, 50 %, 4 frames of 32 |
| brake | `$A8A1` | pulse 1, periods 288 / 104 by frame parity, volume 8 |
| off road, push scrape (one-frame bursts) | `$A891` | noise, period 1016 |
| skid: hazard hit / fade / rain buzz | `$A743-$A761` | pulse 1 / noise / pulse 1 |

Snow halves the volume nibble except in skids (D5).  `$A7` holds the distortion bits as on the Atari.  Difference: the
leftover-X value of channel 2 (hazard leg, car stopped) is written as `$00` (D1; the Atari's `$FF` is silent too).  All 79
captured quirk frames had X = 0; the `$FF` case is static only.

Deviation from design 6.2: no road-input snapshot.  The rule runs where the snapshot would have been taken (about the
same cycles before `rd_colours`, fewer in total, and the original order).

### 10. CPU

`tests/nes_sound_margin.mjs`, drive extended with brake, off road, skids, last hour and a snow section in dense traffic:
9,404 video frames, one recorded pad / poke sequence replayed on each ROM.

| ROM | min idle | frames < 1024 | < 1536 | < 2048 | < 3072 | palette late | sound call |
|---|---|---|---|---|---|---|---|
| pre-sound `s62b` | **1,036** | 0 | 4 | 53 | 1,086 | 1,001 | - |
| step a `s7a` | 581 | 3 | 45 | 231 | 2,375 | 1,078 | 374-468 |
| step b | **679** | 3 | 35 | 169 | 2,079 | **1,328** | 197-287 |

- Step b and the pre-sound ROM end in the identical state with the same 9,207 road-kernel frames: **no frame lost**, no
  idle below 512.  (The step-a run ended one logic frame behind; read its row as approximate.)
- `_rd_speed` host maximum (collisions stubbed): 358 pre-sound, 401 step a, 503 step b.
- Minimum idle by script section (step b): dense traffic **679**, brake / off road 1,435, last hour 2,065, skids 1,477,
  snow (with brake, off road, skids) 1,302, city approach 1,680.  The worst frame is plain dense traffic.
- **Deviation from a design rule (open decision): late palettes.**  The design said nothing may be added before
  `rd_colours`; the channel 1 and 2 rules are there, where the original computes them.  Logic frames whose palette
  shadow is ready only after the NMI (colours one frame later): 1,001 pre-sound -> 1,328.  Measured with channel 2
  patched out (`jmp _rd_eng` at `_rd_road_snd`, same drive): 1,157.  So channel 2 is 171 of the 327 and channel 1 the
  other 156.  Option: run the channel 2 rule at the end of the frame on the state just finished (about one frame earlier
  than the original) - about 170 fewer late frames.  Channel 1 stays: its stores must be at the Atari's points.
- **The message-line writer is the next problem (step e).**  It was idle in every measurement above (the line never
  changed during play).  One build of 8 stripes costs **2,051-2,313 cycles** (353 per stripe; the writer moved from
  `dash.s` in step a, its loop unchanged).  With the line poked to a new text every 40 frames (`MSG=1`):

  | ROM | min idle | frames < 400 | < 1024 | road-kernel hits / NMIs |
  |---|---|---|---|---|
  | pre-sound `s62b` | 371 | 1 | 8 | 8,582 + 803 map + 10 off / 9,403 |
  | step b | 518 | 0 | 12 | 9,403 / 9,403 (none lost) |

  These two drives are **not identical** (long builds move the point at which a pad change is read), so compare them
  loosely.  Projection for the finished sound with messages: 518 - about 90 (step c) - about 130 (`msg_select`) =
  **about 300 cycles, below the design's 400 line**.  Before step e, make the writer cheaper: pre-expand every line into
  its 48 stripes in bank 3 (16 x 48 x 8 = 6,144 B of the 9,501 free) so a stripe is a straight 8-byte copy, and / or
  write 4 stripes per build instead of 8 (a new line then takes 24 frames).

### 11. Budgets after step b

Fixed `_CODE` 199 B free, `_FIXHI` 18, bank 0 940, bank 3 9,501, banks 5 / 6 unchanged, RAM 134, ZP 19.

### 12. Verification (step b ROM)

| Check | Result |
|---|---|
| `tests/host_sound.ps1`: AUDF1 AUDC1 AUDF2 AUDC2 against the Atari's registers on 20,444 captured driving frames | 0 differences |
| same: 20,000 random states through `_rd_speed` against `road_sound()` + `engine_sound()`; converter; dispatch | PASS |
| `node tests/nes_sound.mjs`: step-a checks, plus traffic, brake, off road, skid, last hour, snow, push with APU = `convert(_snd_pk)` on every logged logic frame; message line | ALL PASS |
| `host_speed`, `host_flow`, `host_map_screen`, `host_map_text`, `host_pump`, `host_collision`, `host_traffic`, `host_standings`, `host_map_tiles`, `host_oam_car`, `host_skyline` | PASS |

`host_oam_build` was not re-run (older failure, section 7).  The skid values in the Mesen scenarios and snow, last hour
and out of fuel are reached by poke.

## Step c (2026-12-11): message writer, channel 2 to the end of the frame, channel 4

Built, not play-tested.  `.\build.ps1` -> `roms/road_race.nes`.  The step-b ROM is kept as `roms/road_race_s7b.nes`.

### 13. Message writer pre-expanded (orchestrator decision 2)

`gen/snd_msg.s` now holds every line as 24 x 8 bytes (3,072 B in bank 3; both bitplanes of a slot are equal, so half the
6,144 B quoted in section 10).  A slot's 8 bytes fill its two queue entries; its own trampoline `_snd_msg_call`.  One
8-stripe build: 2,313 -> **1,067 cycles** at most (host).  Worst idle with the line changing is above 400 (section 16),
so the 4-stripe split was **not** made.  Bank 3 has 7,366 B free (tune tables: about 420).

### 14. Channel 2 at the end of the frame (decision 1)

`snd_road_rule` runs after the conversion, with the frame counter + 1, into `snd_f2n / snd_c2n`; the next driving frame
converts that pair.  So the sound comes out on the same frame as before, and nothing of channel 2 is before
`rd_colours`.  Its inputs are final at the end of a frame except for what a collision or the dead-car check changes
before `$A6D2` in the next one.
- Same routine, same values: 0 differences from the Atari's AUDF2 / AUDC2 on the 20,444 captured driving states (host).
- Timing of the inputs (Mesen: the rule on live RAM at the old `$A6D2` point against what that frame plays): **3 of
  12,272** driving frames differ (4 of 11,175 with messages, 3 audibly).  The first driving frame of a leg is silent on
  channel 2 (nothing held), where the Atari writes volume 0.

### 15. Channel 4: siren, beeps, noise ramp

`snd_vbi` = `$BDA7-$BDF5`, run once per frame after the main-loop sound; it counts `$03` (`_pump_beep`), so `pump.s` no
longer does and `road_live.s` calls the pump only at the pump.

| `$03` setter | Atari | NES |
|---|---|---|
| START, new game (2) | `$A3C4` | `race.s` `race_new_game` (boot included) |
| engine blown (`$8F`) | `$A8F4` | `dash.s` `_ds_every` |
| pump repair (`$FF`), fuel click (1) | `$A9A1`, `$A9AB` | `pump.s` (unchanged) |
| map: new destination (2) | `$B8CD` | `map.s` `map_select` |
| name entry key (2) | `$BC4B` | `stctl.s`: A (accept), B (delete), START (end of field); not Up / Down |
| OPTION (2) | `$A510` | **not built** (OPTION is S6-2c) |

Siren: chase `AUDF4 $20-$27` (8 frames), after the catch `$20-$3F` (256 frames), `$03` stands still (D6); the road moves
to short-mode noise.  D10: the standings and name-entry loops run the same call.

NES-side choices:
- A frame after which the display goes off (`_map_req`: boot, leg end, standings, route view) and the leg-restart frame
  are silent on all channels and do not count `$03`.  The beep then plays its full length after the upload instead of
  hanging through it.  This replaces step a's "first map frame" rule.
- No siren while the map is pending: the Atari clears `$17` at the leg end, the NES at the next leg start.
- Tune frames: AUDC1-4 silent as before (the VBI part runs, so a running ramp still sounds, as on the Atari).  The siren
  state is not cleared by `police_hold` there yet (step d, open item 1); AUDC4 is gated by `$5D`, so it is not heard.

### 16. CPU

`tests/nes_sound_margin.mjs`, drive extended with siren (both shapes), hazard leg, out of fuel, push and pump sections:
12,454 video frames, same pads / pokes on every ROM, identical end state and road-kernel frame count (**no frame lost**).

| ROM | min idle | frames < 512 | < 1024 | < 1536 | < 2048 | palette late | sound call |
|---|---|---|---|---|---|---|---|
| pre-sound `s62b` | 1,036 | 0 | 0 | 4 | 56 | 1,121 | - |
| step b `s7b` | 679 | 0 | 3 | 36 | 190 | 1,489 | 183-287 |
| step c | **595** | 0 | 3 | 48 | 248 | **1,275** | 262-473 |
| pre-sound, message changing | 371 | 1 | 5 | 56 | 329 | 1,276 | - |
| step c, message changing | **609** | 0 | 12 | 148 | 560 | 1,471 | 193-472 |

Minimum by section (step c): dense traffic 595, brake / off road 1,344, last hour 1,981, skids 1,393, snow 1,218, siren
2,618, hazard / fuel / push / pump 2,030, city approach 1,281.  With messages: city approach 609 (the lowest), dense
756, snow 819.

Host `_snd_frame_call` maximum over every driving state: 500 cycles (includes the VBI part and the road rule).
Projection with step e (`msg_select`, design estimate about 130): 595 - 130 = **about 465**, above 400.

### 17. Budgets and verification

Free: fixed `_CODE` 181 B, `_FIXHI` 18, bank 0 1,036, bank 3 7,366, bank 5 3,692, bank 6 1,909, RAM 133, ZP 21.

| Check | Result |
|---|---|
| `tests/host_sound.ps1`: channels 1-2 (section 14); channel 4 against the Atari's AUDF4 / AUDC4 on 23,291 captured frames and against `vbi_ch4()` (registers and `$03`) on captures and 20,000 random states; blown-engine setter; message queue for all 16 lines; dispatch | PASS |
| `tests/host_pump.ps1` (count removed from the model call) | PASS |
| `node tests/nes_sound.mjs`: steps a and b, map-pick beep, siren chase / caught, blown ramp, repair and clicks, name-entry clicks, message line identical to `s62b` | ALL PASS |
| `node tools/nes_standings_trace.mjs` | 43 / 0 |
| `host_speed`, `host_flow`, `host_map_screen`, `host_map_text`, `host_collision`, `host_traffic`, `host_standings`, `host_map_tiles`, `host_oam_car`, `host_skyline` | PASS |
| `node tools/nes_pump_trace.mjs` + `nes_pump_trace_check.py` | **FAILS, as on `s62b`**: 1 frame (`$1B`) in scenario A, 148 (`$19`, `$1B`) in B, same counts on the pre-sound ROM with the committed checker; no `$03` mismatch.  Its RAM window ended below `g_17` (already so before sound): widened to `$0600`; the checker now counts `$03` after the fill |

`host_oam_build` not re-run (older failure, section 7).

Late colours on this drive: pre-sound 1,121, step b 1,489, step c **1,275** (so +154 over pre-sound remains, the channel 1
stores).


## Step d and user tuning (2026-12-11, session 13)

No tests run (low-token mode).  Confirmed by the user in play: engine, passing cars, WELCOME tune.

### 18. Tunes, engine, tune voices
- `snd_tune` (`snd.s`) = the register writes of `tune_play $A60A`, step `$5D` from `race.s`.  Tables `snd_t_*` in
  `gen/snd_tab.s`, generated from the load image.  The siren is masked on tune frames.  The `timer_out` frame plays
  SORRY step 1 (the original writes nothing).
- **Engine (user's choice, changes the design):** pulse 1 as before **plus** the triangle with the same period table =
  one octave below (`ENG_PULSE = 1`; 0 = triangle only).  A last-hour beep displaced by the siren takes the triangle.
  The pulse alone cannot go an octave down (11-bit period, about 55 Hz floor).
- **WELCOME voice 2 (changes design item 5):** when `AUDF2 - 2 AUDF4` is 1 or 2, pulse 1 plays voice 2 at 25 % duty,
  volume 15, so both octaves sound.  Otherwise voice 2 is dropped as before.
- Fixed: `snd_tune` had first been placed in the fall-through `sf_road` -> `snd_road_rule`, which silenced channel 2.
- Not updated: the render model has no engine triangle, so `host_sound.py` / `nes_sound.mjs` will report differences.
