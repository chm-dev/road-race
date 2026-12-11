# NES RAM map (2 KB internal RAM)

Stage 4 layout L1 (2026-12-04): own crt0/NMI (`src/nes/crt0.s`, `src/nes/nmi.s`) + prototype A road driven live
(`src/nes/road_live.s`, `src/nes/atari_road.s`, generated `src/nes/gen/*`) + dashboard and message line
(`src/nes/dash.s`, generated `src/nes/gen/dash_gen.s`). Addresses of linker-placed variables move with every build:
tests read them from `roms/road_race.noi`. `build.ps1` checks every boundary below and prints the free bytes.
Numbers are from the Stage 4 L1 build.

| Range | Size | Owner | Contents |
|---|---|---|---|
| `$0000-$000F` | 16 | `OSEG` (linker) | SDCC overlay locals / helper parameters (4 used) |
| `$0010-$001F` | 16 | `GBDKOVR` (linker) | GBDK library parameter overlay |
| `$0020-$002E` | 15 | crt0 `_ZP` | runtime: `__shadow_OAM_base`, `__current_bank`, `_sys_time` (16-bit, +1 per NMI), `_shadow_PPUCTRL/MASK`, `_bkg_scroll_x/y`, attribute dirty flags, `__oam_valid_display_on`, `__SYSTEM`, NMI temps `nmi_dl_addr`/`nmi_dl_sp` |
| `$002F-$003A` | 12 | `dash.s` `_ZP` | stripe queue offsets `ds_qw` (build), `_ds_qn` (published end), `_ds_qh` (NMI drain), NMI count, temps, message row / tile pointers |
| `$003B-$003F` | 5 | `road_live.s` `_ZP` | kernel: `_rd_vp` (2, marking-variant row pointer, `lda [vp],y`), `_rd_ytmp`, `_rd_dummy`, `_rd_road_z` (road colour: the kernel restores `$3F0B` to it on line 59) |
| `$0040-$0048` | 9 | `gen/road_state.s` `_ZP` | Atari state in zero page (remapped): `g_5E` road_curve, `g_60` curve_dist, `g_6D` view_x, `g_26`, `g_28`, `g_5F` speed, `g_2F` odd_frame, `g_09/g_0A` band_tab_ptr (hi = page of `_T1400`, not `$14`) |
| `$0049-$005F` | 23 | `_ZP` (linker) | VRAM transfer-buffer state, SDCC `DPTR`/`REGTEMP`/`___SDCC_m6502_ret0-7` |
| `$0060-$0077` | 24 | free | zero page (the build fails if `_ZP` reaches `$78`) |
| `$0078-$00E5` | 110 | Atari work area | used **at the Atari's own addresses** by the carried-over code: geometry temps (`$78`, `$97-$99`, `$A0/$A1`, `$A4`, `$A7-$AB`, `$BB-$C4`), segment slopes `$7D-$96`, `$7C`, pair positions `$E5..$81` (odd), per-line slopes (even, scratch), `$CA` stick_bits (overwritten by accumulate later in the frame, as on the Atari) |
| `$00E6-$00F4` | 15 | free | zero page |
| `$00F5-$00FB` | 7 | `road_live.s` | band ends `$F5-$FB` at their own addresses (band_tables, read by the zone colour rule) |
| `$00FC-$00FF` | 4 | free | zero page (Atari `$FC` is remapped to `g_FC`) |
| `$0100-$017F` | 128 | NMI + library | VRAM transfer buffer (drained by the NMI through the stack pointer); unused by the game |
| `$0180-$0187` | 8 | - | unused gap (stack page) |
| `$0188-$01C7` | 64 | library | attribute shadow (`NES_LOMEM`) |
| `$01C8-$01FF` | 56 | CPU | hardware stack |
| `$0200-$02FF` | 256 | main loop / NMI | shadow OAM, copied by OAM DMA in **every** NMI: entry 0 = sprite-0 hit sprite, 1-2 = fuel marker (left 8 px / right 4 px, palette 0 yellow or 1 red), 3 = radar light (`dash.s`, every frame; D26) |
| `$0300` | 1 | `_DATA` | library |
| `$0301-$031A` | 26 | crt0 `_BSS` | `__crt0_paletteShadow` (25: backdrop + 8 x 3, uploaded by every NMI; +9 = `$3F0B` = message colour, +13..15 sprite palette 0), `.mode` |
| `$031B-$0329` | 15 | `dash.s` `_BSS` | rpm byte `_ds_ac` (Atari `$AC`, from `speed.s` since Stage 5 step 1), P3/M0 HPOS (`_ds_hposp3` blink, `_ds_hposm0` radar), message want/current/next stripe, counters for tests (`_ds_nframes`, `_ds_nbuilds`, `_ds_built`, `_ds_skipped`), needle-step inputs, `_ds_v_lowfuel` (`$A95F` flag, kept, not drawn since D26) |
| `$032A-$037B` | 82 | `road_live.s` `_BSS` | `_rd_jk[51]`, `_rd_jh`, pad + test hooks (`_rd_test_ctl`: bit 0 pad override, bit 1 freeze), overrun counter, frame counters, band colour base, ground/road colours, zone colour state |
| `$037C-$03B5` | 58 | `gen/dash_gen.s` `_BSS` | dashboard values `_ds_v_*` (needle positions, blink, digit x 8, odometer strip offsets), `_ds_drawn[39]` (drawn key per unit, `$FF` = redraw), `_ds_turn` (needle turn), needles last drawn (D26 M1 units) |
| `$03B6-$03DF` | 42 | `gen/road_state.s` `_BSS` | Atari state (remapped): `$00 $02 $07 $0B $27 $29 $2B $30 $31 $32 $34 $3F $42 $5A $5B $5C $5D $61 $69 $6A $76 $77 $79 $FC`, horizon LMS `$0A0F/$0A10`, dashboard inputs `$17 $19 $1B $1D $1F $20 $23 $37 $38 $39 $3A $3E $6C` and the SMC bytes `$BB22` (rpm target), `$BB4F` / `$BBAB` (needle positions) |
| `$03E0-$0400` | 33 | D20 + linker `_BSS` | skyline/city state (see "D20 additions"), C / library. The rows above are D26-build addresses; the D20 build's `_BSS` is `$0301-$0400` (256 B, `.map`), so exact offsets may have shifted |
| `$0401-$05FF` | 511 | free | game state (Stage 5) (D20 build, `.map` `s__BSS $0301` + `l__BSS $100`); Stage 5 step 1 uses 6 (`$0401-$0406` after the shift, see below): 505 free |
| `$0600-$06EF` | 240 | `dash.s` (absolute) | dashboard / message stripe queue `_ds_q`: 24 x (VRAM hi, lo, 8 bytes); the build fails if C/asm RAM reaches `$0600` |
| `$06F0-$06FF` | 16 | free | tests: `$06F0-$06F5` = end of the smoke probe's speed snapshot |
| `$0700-$07FF` | 256 | tests only | `tests/nes_smoke.mjs` Lua probe mailbox (free for the game: move the mailbox if needed) |

## D20 additions (city approach / skyline, 2026-12-04; addresses of that build)

- Zero page: `_rd_hx` `$2F` (YTAB index of the frame, kernel), `_rd_ly[6]` `$30-$35` (Y of road lines 83-88,
  kernel), `sky_up.s` copier pointer / counters; linker `_ZP` `$20-$6A`, 32 ZP bytes free.
- BSS: `_rd_lc[6]` (coarse-Y bits of lines 83-88), `_rd_skyp` (upload pending as `_rd_sky` saw it), `city.s` temps,
  `_sky_jobs` (jobs left; 0 = idle), `_sky_cur` (set id in VRAM: 0-5 mesa terrain `$09-$0E`, 6-30 skyline city 0-24),
  copier state, `_rd_leg_req` (PLACEHOLDER SELECT+A); state `g_33` (`$33`), `g_3D` (`$3D`) appended to
  `gen/road_state.s`. C/asm RAM ends `$0401`: **511 bytes free**.
- PRG: 8 banks (128 KB). Bank 0 `_ROADINIT` also holds `city.s` and the set table (1,704 B free). Banks 1-3
  `_CODE_1.._CODE_3` = `gen/sky_data.s` (16,144 / 16,368 / 2,288 B), mapped only inside `_sky_copy` (NMI, or the main
  thread with the display off), which maps bank 0 back before it returns. Banks 4-6 empty. Fixed bank 7: the kernel
  now follows crt0 (its hit-poll loops at a fixed address), `_SKYTAB` page `$FA00` (YT / YC); 521 B free below
  `_ROADTAB`, 1,274 B after `_SKYTAB`.

## Stage 5 step 1 additions (speed / gears / engine, 2026-12-05; addresses of that build)

- State appended to `gen/road_state.s` (`tools/nes_road_gen.py` STATE, after `g_3D`): `g_1E` (`$1E` accel_frac,
  `$03FA`), `g_12` (`$12` shift lock, `$03FB`; start `#$10`), `g_25` (`$25` off-road flag), `g_2A` (`$2A` offroad_frac),
  `g_1C` (`$1C` push trigger latch), `g_15` (`$15` police_stop, 0 until the police stage). `_BSS` `$0301-$0406`:
  C/asm RAM ends `$0407`, **505 bytes free**. No new zero page.
- `_ds_ac` (`dash.s`) is now the real Atari rpm byte `$AC`, written by `speed.s` (`$A72A`); `_rd_porta` (`road_live.s`)
  gets up (bit 0, pad Up) and down (bit 1, pad B). Atari ZP `$CA` (stick_bits) and `$A8` (offroad_gate scratch) are
  used at their own addresses, as on the Atari. The Atari's `$AC`, `$03` (beep), `$11` (input_hold) are not kept.
- Tests only: the smoke probe writes one speed snapshot per logic frame to `$07EC-$07FF` + `$06F0-$06F5`.
- Code: `src/nes/speed.s` in bank 0 `_ROADINIT` (`_rd_speed_leg`, `_rd_speed`, `_rd_car_x`, auto_gear /
  offroad_gate / push, 40 B of tables): 653 B; bank 0 1,049 B free. Fixed bank 580 B free below `_ROADTAB`.
- `_rd_car_x` (`$B177-$B1D8`, every frame after `rd_curve`, before `$B1D9`) now writes `g_3F` (car x, `$38-$B8`) and
  `g_27` (steering mask read by `steer_input`), plus Atari ZP scratch `$A8`, `$AB` and `$C4` (= 6) at their own
  addresses. The leg start also zeroes `g_29` (car_lateral, sub_8000 `$801C`).

## Fixed bank and bank 0

- `$C000-$FFF9` (fixed): `_CODE` from `$C000` (crt0 first: `.identity` table in page `$C000`, the transfer-buffer
  copy loop in page `$C100`), road logic, `dash.s` (logic, queue build, NMI drain), the unrolled kernel (4,931 bytes;
  its hit-poll loops must stay in one page, checked), `_HOME` (NMI, library), `_RODATA` (small Atari tables, colour
  LUT, start state); `_ROADTAB` at `$F000` (page-aligned: `TX TC TN` scroll tables, `VAR` marking rows, Atari pages
  `$0800` / `$1400` / `$9377`); vectors at `$FFFA`. The build fails if code reaches `$F000` or `_ROADTAB` reaches
  `$FFFA`. **823 bytes free below `_ROADTAB`** (D26 build) + 1,530 after it.
- Bank 0 (`$8000`, selected at reset, never switched, so mapped at all times): `_ROADINIT` = road CHR, the `$1000`
  table from tile 122 (dashboard, message slots, hit), the sprite tiles `_rd_spr1` (`$1000` 32-39), both nametables (used once at boot), **plus the dashboard update units
  (code) and their tables, the message tiles and line table** (`gen/dash_gen.s`): 13,770 bytes, 2,614 free (D26 build). The build
  fails on any other area in bank 0. A future bank switch must keep bank 0 mapped while the dashboard code runs.

## Not reserved yet

- A second shadow-OAM page (256 bytes) for double buffering: the game logic runs across the NMI on even frames
  (and now on some odd frames: window B + window A), so the NMI can copy a half-updated shadow OAM once the logic
  writes many sprites.

## Stage 5 step 2 additions (road objects / traffic, 2026-12-05; addresses of that build)

- `gen/road_state.s` BSS, appended to the state block (tools/nes_road_gen.py STATE, start values = day trace frame 0,
  object part reset by `_tr_leg` at every leg start): `g_11` input_hold `$0406`, `g_16` radar_timer, `g_24` hazard
  index, `g_75` tod (PLACEHOLDER: never advanced; only the `$AE3C` gate reads it), `g_2C` / `g_6B` roadside distance /
  counter, `g_21` / `g_22` roadside type / colour, SMC bytes `g_BDB6` (VBI police lights), `g_ADD3`/`g_ADD4` (hazard
  table address, Atari value), `g_9F58` (SIZEM of the roadside object; `$9F58 = $9F59`), then the per-band arrays,
  contiguous: `g_43-g_49` `$0412-$0418` (car x), `g_4C-g_52` `$0419-$041F` (attribute), `g_53-g_59` `$0420-$0426`
  (shape offset), `g_62-g_68` `$0427-$042D` (type). 40 bytes.
- `$7B` (roadside side flags) is in the Atari work area: used at its own zero-page address (as `$78-$E5`); the
  projection / object step use Atari ZP `$A0 $A1 $A8-$AC $B7 $BB $BD-$C4` at their own addresses (`$C2` object count,
  `$C4` object index).
- `road_live.s` BSS: `_rd_geo_ok` / `_rd_geo_5E` / `_rd_geo_60` (`$038C-$038E`, D33 guard: the slopes `$7D-$96` and the
  sum `$A0:$A1` of the last odd pass belong to these `$5E`/`$60`). `traffic.s` BSS: `_tr_lfsr` (2, `$0397`, D34
  generator, never 0) + 1 scratch byte. RAM free 505 -> 459 B.
- **Must survive odd -> even (D33):** `$7D-$96` and `$A0:$A1` from the odd pass until `_rd_even_geo` (even frame, before
  `_atari_accumulate`, which overwrites them). Writers in between: none (checked: NMI, `dash.s`, `city.s`, `speed.s`,
  `sky_up.s` use `$A4 $A7-$AB $C4 $CA` only; the kernel / `_rd_jk_build` read the accumulate output after it). The
  guard compares `$5E/$60`, so any other writer only forces a full pass.
- **Projection outputs for the step 3 OAM build (D32):** `g_43-g_49`, `g_53-g_59`, `g_62-g_68` are written by the odd
  projection and the odd object step (band shift / spawn) only (even frames: `$A8 = $FC = 0`, no shift), and by
  `_tr_leg` (leg start: `g_62-g_68 = 0`). Nothing else writes them.
- Code: `src/nes/traffic.s` bank 0 `_ROADINIT` (`_tr_objects`, `_tr_roadside`, `_tr_leg`, sub_83EF) + 201 B of Atari tables
  (`gen/road_data.s`); fixed bank `_FIXHI` `$FB00-` (police_hold, projection, `_rd_top_x`, `_tr_random`): 430 B.
- `_tr_hazard_attr` (`$B55B-$B562`, odd frames after `rd_markings`): on hazard legs all of `g_4C-g_52` = `tab_91C5[$32]`
  (`_T91C5`, bank 0); a third writer of the attribute array (found by the live captures, `docs/STAGE5_TRAFFIC_LIVE.md`).
- Tests only (`tests/nes_smoke.mjs`): `$0580-$05E8` snapshot ring (4 logic frames, D33 timing), `$05F0-$05FF` logic-end
  lines per parity. The smoke test fails if the C/asm RAM end reaches `$0580`.

## Current layout (2026-12-11 regression work; numbers from the 2026-12-11 build, `.map`/`build.ps1` output)

- **C/asm RAM end `s__HEAP` = `$0588`** (the Stage 6/7 state grew: standings/name-entry state, flow, map screen).
  Free: **`$0588-$05FF`, 120 bytes** (the build prints this). Dashboard stripe queue `$0600-$06EF` unchanged;
  `$06F0-$06FF` + mailbox `$0700-$07FF` still tests-only (smoke `SNAP_DEST` uses `$07EC-$07FF` and `$06F0-$06FF`).
- **The smoke probe regions now collide with game RAM** (`nes_smoke` rc=2 "RAM end $0588 reaches the snapshot ring
  $0580"): `XRING $04C0` (4 x 8 B), `RING $0580` (4 x SNAP + count), `ENDBOX $05F0` (16 B) and the pal63 diagnostic
  `$04B0-$04B1` (which writes into game BSS) are all at or below `$0588`. The 120 free bytes above `$0588` are not
  enough for all of them: move the probe regions (e.g. into the mailbox page, keeping `SNAP_DEST` clear) before
  running smoke.
- **OAM entry order (current `dash.s`):** 0 = sprite-0 hit sprite, **1 = fuel marker right 4 px, 2 = fuel marker
  left 8 px (`OAM_MARK_L = OAM + 8`)**, 3 = radar light. The table row above ("1-2 = fuel marker (left 8 px /
  right 4 px)") is from an older build; HANDOFF lists the 1/2 swap as a known stale trap.
- **Cross-build ROMs:** `build.ps1 -ChrBank 0` (CHR band bank 0: no sprite set upload, no car sprite) -> copy
  `roms/road_race.{nes,noi}` to `build/regression/road_race_chrbank0.{nes,noi}` -> `build.ps1` to restore the default
  (ChrBank 1). `tests/nes_oam_dash.mjs` compares the two builds' dashboard sprites.
