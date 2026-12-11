# Stage 7 - sound: NES design

2026-12-10. Design only; no `src/` or `build.ps1` change. Inputs: spec 6a, `docs/atari_disasm_a000_bfff.txt`, the four
POKEY captures in `tests/data/`, the built `roms/road_race.nes` (Mesen, free-running), River Raid's `src/sound.c`.
Exact original rules are `docs/STAGE7_SOUND_RE.md` (written in parallel). **Where the two differ about the Atari,
the RE document wins**; this document decides the NES side.

Tool: `python -I tools/nes_sound_render.py render | metrics | stats | vectors` -> `build/sound_samples/`
(git-ignored; re-run to recreate). Its `convert()` function is the **reference model of the converter**.

## 0. Decisions

1. The game writes 8 virtual POKEY bytes (`snd_pk`: AUDF1, AUDC1 .. AUDF4, AUDC4); a converter turns them into 2A03
   writes once per logic frame, from the main loop (not the NMI).
2. Engine (5-bit poly) = **pulse 1, 12.5 % duty, at 5 x f0**, f0 = 63920 / (62 x (AUDF1 + 1)): 62 Hz idle, 430 Hz at
   AUDF `$0B`. POKEY volume = APU volume.
3. Road / traffic (4-bit poly) = **pulse 2, 12.5 %, 87 Hz** (its true period). While the siren holds pulse 2 it moves
   to the noise channel (short mode).
4. Siren, beeps, last-hour beep = pulse 2, 50 %. Noise = off road, snow, skid fade, engine blown, repair.
5. WELCOME = triangle (voice 1, bass) + pulse 1 (voice 4) + pulse 2 (voice 3); voice 2 is dropped. SORRY = pulse 1.
6. No DPCM. No mapper change. Code and tables in PRG bank 3; trampoline in the fixed bank. The message-line data and
   writer move from bank 0 to bank 3 to make room.
7. The message line already exists on screen; only `msg_select` and a black-substitute colour are new.

## 1. Reuse from River Raid

`river-raid-port/src/sound.c` is a **C event driver** (shot, explosion, ... as countdowns); it does not convert
registers, so its structure is not reused. It has no table generator: periods were hand-computed constants. Reused:

| Item | Use here |
|---|---|
| `f = 63920 / (2 (AUDF+1))`, pulse `t = 111861 / f - 1` | pure tones: exact integer form `t = (7F+5) >> 1`; triangle `(7F+3) >> 2` (no table) |
| poly sounds -> noise at the divider rate | only for the 17-bit and 5+17 poly sounds (`LFSR step = 28 (F+1)` cycles) |
| halt + constant volume (`$30`), one length load per channel, `$4003/7` only on change | same |
| per-channel "still holds a tone" silence rule | not needed: every channel is written every frame from `snd_pk` |
| `tests/nes_sound.mjs`: end-frame Lua copying `emu.getState()` APU fields to memory | template for `tests/nes_sound.mjs` here (use RAM `$0700`, not CHR-RAM `$1F80`: our CHR is in use) |

River Raid wrote `$4001/$4005 = 0`. **That would mute our engine**: with negate clear, the sweep unit silences any
pulse period above `$3FF` even with sweep disabled, and the engine uses up to `$708`. Write `$08`.

## 2. Measurements

### 2.1 POKEY facts that decide the mapping (model: `pokey_render`)

AUDCTL = 0: a channel underflows every 28 x (AUDF+1) machine cycles; the polys run at the machine clock.

- **Engine** (`$2x`, 5-bit poly gating a toggle): period 62 underflows, so f0 = 63920 / (62 (F+1)) = 12.4 Hz at `$52`,
  86 Hz at `$0B`. The spectrum is a flat comb of **odd** harmonics of f0 up to about 63920/(F+1) Hz.
- At AUDF `$1E` and `$3D` the poly sample degenerates (plain tone). The captures hold 58 distinct engine values,
  `$16-$52`, and **neither occurs**: the original rpm table avoids them, which supports the poly model.
- **Road** (`$C0/$C3/$C6`, AUDF `$30`, 4-bit poly): a pitched buzz of period 15 underflows = **87 Hz**, not noise.
- **Brake / rain skid** (`$C8/$C5`, AUDF `$0A/$0B` by frame parity): tones of 387 Hz and 1065 Hz.

### 2.2 Concurrency in the captures (`stats`)

| capture | frames | 2 poly channels at once | 3+ |
|---|---|---|---|
| drive | 3,495 | 1,500 (43 %) | 0 |
| tunes | 2,763 | 183 | 0 |
| blown | 620 | 84 | 0 |
| pump | 3,178 | 438 | 0 |

The usual pair is engine + road. So an engine on noise would collide with the road on every driving frame. Under the
chosen mapping **no captured frame has two claimants for the noise channel**. Road sound over the 3,585 captured road
frames: 2,540 on pulse 2, 1,025 on noise (siren on; the drive capture forced police for a long stretch), 20 not heard
(a pump click or similar takes pulse 2 for one frame).

### 2.3 Engine candidates (`metrics`; LSD = 1/3-octave spectral distance to the POKEY render, 12 rpm values)

| candidate | LSD dB | centroid vs POKEY | distinct pitches over AUDF `$0B-$52` (72) | largest step, cents |
|---|---|---|---|---|
| **pulse 5 f0, 12.5 % (default)** | 11.0 | 0.77 | **72** | 141 |
| pulse 5 f0, 25 % | 11.2 | 0.51 | 72 | 141 |
| pulse 6 f0, 12.5 % | 12.1 | 0.88 | 72 | 138 |
| pulse 7 f0, 12.5 % | 12.4 | 0.99 | 72 | 143 |
| pulse 8 f0, 12.5 % | 13.1 | 1.11 | 72 | 133 |
| pulse 5 f0 + triangle an octave below | **9.3** | 0.33 | 72 | 141 |
| triangle only | 12.7 | 0.11 | 72 | 141 |
| noise, long mode | 8.2 | 0.95 | **5** (3 of the live 58) | **1202** |
| noise, short mode | 8.0 | 1.75 | **7** (5 of the live 58) | **1202** |

POKEY's own largest step is 138 cents (`$0B` -> `$0C`).

- The `$0B-$52` range collapses to **5 noise periods** (long) or 7 (short). Noise has the closer spectrum but jumps in
  octaves: rejected.
- 5 f0 is the lowest multiple that stays above the pulse floor (54.6 Hz) over the whole range, and an odd harmonic that
  exists in the original. It is not the original's lowest periodicity (12-86 Hz), which no 2A03 channel can play with
  volume control.
- The triangle layer is closer spectrally but has no volume: throttle on/off (`$2F/$27`) changes the level by -6.6 dB
  on POKEY, -5.9 dB with the pulse alone and only **-1.2 dB** with the triangle. Default off; flag `SND_ENGINE_TRI`.

### 2.4 Other sounds

| sound | candidates (LSD dB) | chosen |
|---|---|---|
| road `$C6/$30` | **pulse 87 Hz 12.5 %: 3.8**; pulse 25 %: 7.3; short noise 202: 8.5; long noise 508: 10.6; long 1016: 12.2 | pulse 2; short noise as fallback |
| brake `$C8/$0A-$0B` | **pulse 12.5 %: 5.7**; noise 254: 5.7; pulse 25 %: 6.8 | pulse 1 (keeps the two-pitch warble) |

Levels need no correction: POKEY road(6)/engine(15) rms = 0.40, equal to the APU volume ratio 6/15 on two pulses.

### 2.5 Listening samples (`build/sound_samples/<name>__atari.wav` / `__nes.wav`)

`engine_idle_to_top`, `engine_sweep_all_rpm`, `engine_traffic`, `siren`, `pump_clicks`, `pump_repair`, `blown`,
`tune_welcome`, `tune_sorry`, `synth_brake_offroad_skid_snow_lasthour` (synthetic from spec values: **not captured**).
Alternatives: `__nes_alt_k8_d12`, `_alt_k5_d25`, `_alt_pulse_tri`, `_alt_noise_long`, `_alt_noise_short`,
`_alt_road_noise`, `_alt_arpeggio`. The renders have no console output filter (a front-loader's 440 Hz high pass would
thin the engine); nobody has listened to them yet - the choices rest on the numbers above.

## 3. Channel mapping and priority (converter)

`pure` = distortion `$A0/$E0`; `p5` = `$20/$60`; `p4` = `$C0`; `noise` = `$80/$00/$40`. A channel with volume 0 claims
nothing.

**Tune mode** = AUDC1 pure with volume (only the tunes do that). WELCOME (AUDC3 or AUDC4 audible): voice 1 -> triangle,
voice 4 -> pulse 1, voice 3 -> pulse 2, voice 2 dropped (all 246 captured voice-2 frames are an exact octave of voice 3
or 4). SORRY: voice 1 -> pulse 1. Pure AUDF < 2 = rest.

**Otherwise:**

| source | goes to |
|---|---|
| ch1 `p5` (engine, non-rain contact `$2F/$1A`) | pulse 1, 12.5 %, `snd_engper[AUDF1]` (+ triangle if the flag) |
| ch1 `p4` (brake, rain skid) | pulse 1, 12.5 %, AUDF `$0A` -> `t=288`, `$0B` -> `t=104` |
| ch1 `noise` (off road, skid fade) | noise |
| ch2 `p4` (road) | pulse 2, 12.5 %, `t=1285`; fallback noise (index 8, short) |
| ch2 `noise` (snow `$04/$05`) | noise |
| ch2 `pure` (last-hour beep) | pulse 2, 50 % |
| ch4 `pure` (siren, click, beeps) | pulse 2, 50 % |
| ch4 `noise` (blown, repair) | noise |

Priority on **pulse 2**: ch4 pure > ch2 pure > ch2 road. Displaced: last-hour beep -> triangle; road -> noise **only
while the siren** (`AUDC4 = $A8`) holds pulse 2 (a one-frame click just mutes the road, so it does not add a noise
tick). Priority on **noise**: ch4 (event) > ch1 (off road / skid: replaces the engine, so it must be heard) > ch2 snow >
displaced road. **Pulse 1** has one owner (channel 1 or the tune).

Noise index: the 2A03 period nearest (log) to 28 (F+1) cycles; generate thresholds on F so asm = model.

## 4. DPCM: not used

1. **No room.** DMC samples must be at `$C000-$FFFF`; the fixed bank has 89 B free. `$8000-$BFFF` is bank-switched
   (banks 0-6, also from the NMI), so a sample there would play whatever bank is mapped.
2. **DMA vs raster.** The DMC steals 1-4 cycles at unpredictable points; the road kernel is cycle exact with `$2006/$2005`
   writes placed in hblank (LESSONS RR5). A steal can push a write out of hblank on any of 115 band lines.
3. **Controller.** DMC DMA during a `$4016` read can drop a pad bit; `rd_pad_read` reads each bit once and would need a
   re-read loop (more fixed-bank bytes).

## 5. Placement

### 5.1 Bank 3, and a link-order trap

`gen/sky_tab.s` holds **absolute** addresses of the skyline records in banks 1-3. `build.ps1` links `src/nes/*.s`
before `gen/*.s`, so a new `src/nes/snd.s` with `.area _CODE_3` would push the records up and corrupt the skylines
**without any build error**. The builder must link `snd.s` after `gen/sky_data.s` (explicit entry in `$sources`) and add a
check that the first `_CODE_3` byte still belongs to the sky data (export a label there, require `0x38000`).
`gen/snd_tab.s` sorts after `sky_*` and is safe.

`_sky_copy` (NMI) maps bank 1-3 and restores `__current_bank`, so the trampoline must set `__current_bank` **before**
mapping, as `_map_call` does.

### 5.2 Trampoline (fixed `_CODE`, 30 B)

```
_snd_call::                     ; A = mode: 0 init, 2 end of frame, 3 message stripes.  X, Y preserved.
        sta     snd_mode        ; as _map_call / _b6_call
        txa
        pha
        tya
        pha
        lda     *__current_bank
        pha                     ; restore the caller's bank, as _b6_call (callers: bank 0 and fixed)
        lda     #3
        sta     *__current_bank
        tax
        sta     .identity,x
        jsr     snd_entry       ; bank 3, dispatches on snd_mode
        pla
        sta     *__current_bank
        tax
        sta     .identity,x
        pla
        tay
        pla
        tax
        rts
```

Not in `_FIXHI` (18 B free). Nothing in bank 5 or 6 needs to call it: other banks only write RAM (`_pump_beep`).

### 5.3 Make room first: move the message-line data and writer to bank 3

Bank 0 `_ROADINIT` has 33 B and `speed.s` needs ~70 B of sound code. So, **as the first part of step a**:

- `_ds_msg_chr` (784 B, `$A5DE`) and `_ds_msg_nt` (384 B, `$A8EE`) leave bank 0. Their only reader is `ds_msg_units`
  (no test or tool reads the symbols; `tools/nes_road_gen.py` writes them).
- `tools/nes_road_gen.py` emits them into a new `gen/snd_msg.s` with `.area _CODE_3`. **Not** in `dash_gen.s`: it
  sorts before `sky_data.s` and would shift the skyline records. `snd_msg` sorts after `sky_*`. Add to `$genFiles`.
- `ds_msg_units` (fixed `_CODE`, ~190 B: `_ds_render` to `_ds_drain` is 252 B) moves into `snd.s` (mode 3). A ~18 B
  stub stays: call it only when `_ds_msg_want != _ds_msg_cur` or `_ds_msg_next < 48`. `ds_mrow`, `ds_mptr`, `ds_t*`,
  `ds_qw` become `.globl`.
- Check: a message screenshot before and after must be identical.

### 5.4 Bytes (free space from `roms/road_race.map`; additions estimated)

| area | free now | change | free after |
|---|---|---|---|
| bank 3 | 14,096 | sound code ~1,000 (init 40, road 90, ch1 120, VBI beep/siren 90, tune 70, msg_select 130, converter 420, noise index 40) + tables ~600 (tunes 418, engine periods 166, noise thresholds 16) + message data 1,168 + `ds_msg_units` ~190 = **~2,960** | ~11,100 |
| bank 0 `_ROADINIT` | 33 | **-1,168** (message data); `speed.s`: AUDC1 codes ~38, road-input snapshot ~25, tune early exit ~7 = ~70 | **~1,130** |
| fixed `_CODE` | 89 | **-190** (`ds_msg_units`); + stub 18, trampoline 30, two `lda/jsr` hooks 10, blown beep 5, message black fix 7, tune-frame split ~12 = 82 | **~195** |
| `_FIXHI` | 18 | 0 | 18 |
| bank 5 | 3,702 | map pick beep etc. ~15 | ~3,690 |
| bank 6 | 1,909 | 0 | 1,909 |
| RAM | 147 | `snd_pk` 8, road-input snapshot 5, pulse high-byte shadows 2, tune flag 1, mode 1, temps ~6 = **~23** | ~124 |
| ZP | 19 | `snd_c1` 1, converter temps ~3 = **~4** | ~15 |

## 6. Call site and timing

### 6.1 Measured (Mesen, free-running, current ROM, own instance on :9101)

| scene | loops / NMIs | `_rd_overruns` per loop | kernel idle in window A, min | NMI max cycles / exit line |
|---|---|---|---|---|
| map | 488 / 488 | 0 | - | 884 / 248 |
| drive, speed 0 | 610 / 610 | 1.00 | 3,094 | 1,991 / 258 |
| drive, speed `$40` | 904 / 904 | 1.00 | 3,297 | 1,588 / 255 |
| drive, speed `$70` | 1,211 / 1,211 | 1.00 | 2,464 | 1,587 / 255 |
| night + city approach + leg end | 1,205 / 1,211 | 0.50 | **2,380** | 2,189 / 260 |
| arrival tune | 244 / 244 | 0.50 | - | 1,285 / 252 |
| **dense traffic** (up to 5 objects), speed `$70`, 40 s | 2,407 / 2,407 | 1.00 | **1,855** (6 frames below 2,000) | 2,028 / 258 |
| dense traffic + radar poked, 30 s | 1,815 / 1,815 | 1.00 | 3,262 | 1,891 / 257 |

**`_rd_overruns` rises in free-running play too, and it is not lost frames.** It counts logic that is still running when
the NMI arrives; window B is simply shorter than the logic and the rest runs in window A. The loop still completes once
per NMI (loops = NMIs), so the game and the tunes run at 60 Hz. The 6 missing loops in the approach run are the
display-off map upload. HANDOFF open item 9 can be closed on this.

`_rd_pal_end` (palette shadow written) already falls **after** the NMI start on 230 of 2,407 dense frames (latest line
261), and the latest end of `_rd_frame` is line 30. So nothing may be added **before** `rd_colours`.

### 6.2 Call site: main loop, one call at the end of `_rd_frame`

- **No sound call before `rd_colours`.** The Atari computes the road sound (`$A6D2`) after collisions, the dead check and
  the skid tick, which on the NES are inside `_rd_speed`. At that point (`tk_done` in `speed.s`, after the tune early
  exit) `speed.s` only **snapshots** the inputs that change later in the frame: `g_5F`, `g_1B`, `g_62`, `g_63`, `g_38`
  (no bank switch). The inputs of `road_sound` in the rules model are the check; add to the snapshot if the RE document
  shows another one changing.
- Mode 2 at `rdf_end` (every frame), **in the Atari's order**, main loop first, VBI second (as the check loop of
  `atari_sound_model.py`):
  1. map frame: channel 1 idle (`$B7DA`); else tune frame: tune write, and `silence()` on the frame it ends; else road
     sound from the snapshot, then channel 1 (engine / skid / off road / brake);
  2. VBI: `$BDA7-$BDF8` beep and siren **with the `DEC $03` moved here from `pump.s`** (no count while the siren
     sounds; during a tune AUDF4 is still written, only the AUDC4 store is gated by `$5D`), then `msg_select`;
  3. converter and APU writes.

Why not the NMI: the loop never loses a frame during play, so the NMI buys no tempo; the main loop needs no second
copy of `snd_pk`, no NMI bank switch and no zero-page discipline, and it does not lengthen an NMI that already ends on
line 260 in the worst case. Cost: the APU write time varies inside the frame (not audible).

**Cycles:** estimate ~800 typical, ~1,100 worst (converter ~450, rules ~350, bank switch ~80, noise index ~100,
snapshot 30) against **1,855** measured minimum idle (dense traffic): **~750 cycles left in the worst frame**. This is
the tightest number in the plan. The builder re-measures with the same probe (`kernel idle = _rdk_hit - _rd_kernel`,
dense traffic recipe of `tests/nes_oam_m2.mjs`). Below ~400: optimise the converter, or move converter + APU writes to
the NMI tail with a published copy of `snd_pk`. A missed sprite-0 hit would cost a frame.

Moving `DEC $03` matters: with the count left in `pump.s`, a beep set earlier in the same frame (blown `$8F` in
`dash.s`, map pick `$02` in `map.s`) would be decremented before it is ever heard (one step short; the map beep 1 frame
instead of 2). `tools/atari_pump_model.py` / `host_pump.py` must follow the move.

### 6.3 Long uploads (display off: map ~6 frames, restore, leg start, standings)

Sound is not called: the APU holds its last values (halt flag set, so nothing times out). Accepted, no special code.
One rule keeps it clean: on the frame a tune ends, mode 2 **clears `snd_pk`** before the upload starts - the capture shows
all registers 0 right after both tunes (`AUDC4` then `$80`, silent); the rules model does this as `silence()`
(`sub_7A5B`, the four AUDC) at `leg_end`. Without it the last chord would hang through the upload.

### 6.4 APU rules

- Init (mode 0, from `_rd_reset`): `$4015=$0F` first; `$4001=$4005=$08`; `$4000=$4004=$400C=$30`; `$4008=$80`;
  `$4003=$4007=$400B=$400F=$08` once (length load); `$4010=0`. `$4017=$40` is already written by `crt0.s`.
- Per frame: `$4003/$4007` only when the high 3 period bits change (a write restarts the pulse phase). The engine
  crosses such a boundary 6 times over its range; if the click is audible, the sweep-unit trick can be added later.
- Silence a pulse or noise with `$30`; triangle with `$4008=$80`, on with `$4008=$FF`.
- Noise `$400E` bit 7 = short mode (road fallback only). In short mode 31 of 32,767 LFSR states give a 31-step cycle
  (3x pitch); ignored.
- Reset button: hardware clears `$4015`; init sets it again.

## 7. Message line (already placed)

Exists since Stage 4: NT1 row T5, NES lines 30-37, x 32-223 (the Atari's narrow playfield), 98 glyph tiles in CHR
bank 0 `$1000` (slots 230-253; the top region always reads bank 0, so `-ChrBank 1` is unaffected), updated through the
dashboard stripe queue (48 stripes, 8 per build, ~12 frames; the line is sky-coloured while being written), colour =
BG2 slot 3 = `_rd_a2n[frame_ctr >> 1]` (`_ds_msgcol`). No new CHR, VRAM budget or palette is needed.
Mockups: `build/sound_samples/msgline_mockup.png`, `msgline_colour_cycle.png` (top raw, bottom fixed).

New work:

1. **`msg_select $BEEA`** (bank 3, in mode 2) -> `_ds_msg_want` 0-13 (same order as `_ds_msg_nt`), only while not
   map-pending. Includes WELCOME (1) / SORRY (9) on tune frames.
2. **Colour:** 10 of the 128 table entries are black `$0F` (Atari colours `$00,$02,$10,$20,$A0,$B0,$C0,$D0,$E0,$F0`),
   about 8 % of frames - day and night. Per the user's "black only for night" rule, and because black text on the night
   sky is invisible anyway: `cmp #$0F / bne / lda _rd_a2n+3,x` (same hue, mid-dark step: `$00 $00 $18 $17 $1C $1B $1B
   $19 $19 $18`), 7 B in `dash.s`.
3. Two entries match the day sky (`$86`, `$96`): text invisible for 2 frames each cycle, as on the Atari. Kept.

## 8. Build plan (one builder)

Common: the rules model is `tools/atari_sound_model.py` (state -> 8 POKEY bytes and the message index; written by the RE
work in parallel with this design - read `docs/STAGE7_SOUND_RE.md` first, it may add write points). Host check `tools/host_sound.py` runs the built bank-3 code in the existing host 6502
interpreter, trapping `$4000-$4017`: converter = `convert()` on all `convert_vectors.json` vectors (618) + all 128
AUDF values per class + random 8-byte fuzz; rules = rules model on fuzzed game state. Mesen `tests/nes_sound.mjs`:
end-frame Lua copies `emu.getState()` `apu.*` (period, volume, length counter, noise mode; list the key names once with a
dump) to `$0700`; assert what is audible. After each step: build, check bank 0 / fixed free and the kernel idle probe (dense traffic).

| step | files and hooks | host check | Mesen check |
|---|---|---|---|
| **a. driver, converter, init, engine** | **first the message-data move of 5.3**; new `src/nes/snd.s` (`_CODE_3` + `_snd_call` in `_CODE`), `tools/nes_sound_gen.py` -> `gen/snd_tab.s`; `build.ps1` link order + bank-3 check + genFiles; `road_live.s`: `_rd_reset` (mode 0), `rdf_end` (2); `speed.s`: Y carries AUDC1 as on the Atari (`$27` at `L_A77A`, `$2F` accelerate, `$20` / `$8F` / `$C8` on the branches now marked "sound only"), one `sty *snd_c1` at `L_A8C2`; mode 2 adds snow halving, `AND $5C`, AUDF1 from `_ds_ac`; map frames write `$52` / `$28` (`$B7E2-$B7F5`) | converter vectors; ch1 = model; `tests/host_speed.ps1` still 0 mismatches | message screenshot unchanged; idle: pulse 1 period 1800, vol 7; throttle vol 15; period falls with speed; map vol 8; length counters non-zero |
| **b. road, brake, off road, skid** | `speed.s` `tk_done` snapshot; mode 2 road sound `$A6D2-$A727`, skid block `$A743-$A776` (from `g_69`; `$78` = `g_02 & 1`), off-road AUDF `$1F + ((speed>>3) ^ $0F)`, brake `$0A/$0B` | model fuzz incl. snow, hazard legs, last hour | pulse 2 = 1285 vol 3/6 near traffic; brake alternates 288/104; off road noise period 1016; snow noise |
| **c. beeps, siren, blown, pump** | mode 2 VBI part (`$BDA7-$BDF8`, `g_17`, `g_02`, `g_BDB6`, `_pump_beep`); remove the `DEC` from `pump.s`; `dash.s` `_ds_every` `$A8F4` (`_pump_beep = $8F`); `map.s` `$B8CB` (`= 2`); the other `STA $03` sites (`$A3C4`, `$A510`, `$BC4B`) per the RE document | replay `re_blown_beep` / `re_pump_beeps` counters; `tests/host_pump.ps1` updated | blown: noise vol 14 -> 0 in 14 frames; click 1 frame every 8; siren sweep `$20-$3F`; road moves to noise during siren |
| **d. tunes, tune-frame world state** | mode 2 tune write (before the VBI part) from `$5D` / `$5C` (tables in `snd_tab.s`), clear `snd_pk` when it ends; open item 1: split `_rd_frz` so a tune frame (not a map frame) still runs `_rd_speed` up to the skid tick (collisions; `lda g_5D / bne _rd_speed_end` before `$A72A`) and `police_hold` (`$AC77`), exactly as the listing `$A603-$ACFA` | all 96 + 34 steps vs `atari_pokey_tunes.json`; `host_flow.ps1`, `host_collision.ps1` | arrival: triangle + 2 pulses, 288 frames; SORRY: pulse 1 only; registers silent on the map |
| **e. message line** | `snd.s` `msg_select`; `dash.s` `_ds_msgcol` black fix; remove the boot placeholder only if the model says so | `msg_select` vs model over fuzzed state | `_ds_msg_want` per scenario (radar, low fuel, out of gas, push, pump, city limits, welcome); screenshot; colour never `$0F` |

Playtest checklist to hand over: engine audible and smooth through 3 gears; throttle off quieter; traffic pass; brake;
off road; radar + police; run out of fuel -> push -> pump clicks; over-rev to blown; repair; arrival and timeout tunes;
map beep; message texts and colour.

## 9. Trade-offs (all defaults chosen; switches are build flags or generator constants)

| # | trade-off | default | alternative / switch | cost of the default |
|---|---|---|---|---|
| 1 | engine channel | pulse 1 | noise (`_alt_noise_*`), no switch planned | not POKEY's rattle; cleaner buzz |
| 2 | engine pitch multiple | 5 f0 | any k >= 5: `SND_ENGINE_K` in the generator | sounds higher than the original's periodicity |
| 3 | engine duty | 12.5 % | `SND_ENGINE_DUTY` | - |
| 4 | triangle sub-octave | off | `SND_ENGINE_TRI` | less low body (LSD 11.0 vs 9.3); keeps throttle dynamics |
| 5 | road sound | pulse 2 | noise: `SND_ROAD_NOISE` | timbre changes while the siren runs |
| 6 | siren vs road | siren takes pulse 2 | siren on triangle (not built) | road becomes short-mode noise |
| 7 | WELCOME 4th voice | dropped (octave double) | 30 Hz arpeggio with voice 3 (`SND_TUNE_ARP`) | slightly thinner chord |
| 8 | off road vs traffic noise sources | off road / event wins | - | snow hiss masked briefly |
| 9 | DPCM | none | - | poly timbres only approximated |
| 10 | call site | main loop | NMI (needs a published copy) | sound frozen ~6 frames during uploads |
| 11 | message colour black | same-hue dark step | raw table (remove 7 B) | not 1:1 with the Atari on 8 % of frames |
| 12 | message update | ~12 frames via the stripe queue | - | Atari switches at once |
| 13 | tempo | 60.10 Hz (NES) vs 59.92 Hz | - | tunes 0.3 % faster |

## 10. Open points for the builder / RE agent

1. Off road, brake while moving, skid, snow, last-hour beep were never captured live; their samples are synthetic.
2. All `sub_7A5B` (silence) callers that the NES flow reaches, and the START / `$BC4B` beeps: take them from the RE
   document. The Atari's pause / idle blanking (`$04` / `$4B`) has no NES counterpart yet.
3. Whether `AUDC2` should hold or be cleared across map entry after a SELECT+A shortcut leg end (debug only).
4. `emu.getState()` key names for noise mode and triangle (confirm by dump).
5. `docs/STAGE7_SOUND_RE.md` did not exist yet when this was written; the rules here come from spec 6a, the listing
   and `tools/atari_sound_model.py` as it stood then. Re-check section 6.2 against it.
6. Listening: the user is the judge; the WAV pairs exist so trade-offs 2-5 can be changed before or after step a.
