# GB/GBC integration - final state (renderer, 2026-12-20)

The complete Road Race game is wired into `src/gb/main.c` / `build_gbc.ps1` as a 16-bank dual
GBC+DMG ROM (`roms/road_race.gb`, 262,144 B).  It boots to the attract demo, plays the demo
(leg start, driving, sprites, sound machine), leaves the demo with START to the map screen,
starts a leg with A and drives it with sound/sprites/dashboard, pauses with START
(PAUSE / RESUME / EXIT menu), and the EXIT entry soft-resets to the attract boot state.
Verified in Gearboy on GBC and DMG (see Tests).

## FINAL STATE (23:55, fast builder wired)

- ROM: `roms/road_race.gb` (dual GBC+DMG, 16 banks) built 23:21 from the tree: render_fast.c in
  the build (render_build.c C reference no longer linked; host checks use it), render.h has both
  prototypes, gb_game_main.c calls `gb_render_build_frame_fast()` (5 sites).
- Layout now: bank 0 15,514 B used, **358 B free** ($3E9A-$3FFF); bank 9 15,951 B (perf-logic's
  fast byte-op C `gb_coll_latches` default; `GB_COLL_ASM` NOT wired), **433 B free**; bank 14
  14,212 B (gb_render_data + render_fast + main/vblank/platform_vbl/boot_state), **2,172 B free**;
  WRAM `_DATA` $C0A0-$CBED + `_INITIALIZED` 12 B -> top $CBF9 (new: GBDK `_map_tile_offset`
  $CBF9, `render_fast` buffers $CB..); GBC object/attr helpers, OAM $CE00, render banks
  $D000-$D7FF, stack from $E000; SRAM records $A000.
- Banked-call overhead reduced: plain (non-banked) same-bank calls for gb_plat_obj,
  gb_plat_msg_vblank, gb_plat_apply_gbc_event, gb_plat_dash_vblank, gb_plat_dash_busy (bank 14);
  gb_plat_set_lcdc_local for bank-14 callers (gb_plat_set_lcdc stays GB_BANKED for bank 0);
  gb_snd_vbi plain (3 same-bank bcalls/frame removed from gb_snd_frame); gb_attract_active plain
  + gb_attract_active_b banked wrapper (gb_game_main uses `_b`; race.c's call is plain);
  g_scr_active shadow replaces gb_plat_scr_active() in the main loop and VBlank handler (bank-0
  wrapper removed); gb_plat_dash_shadow_reset plain. `.call_hl` calls per game frame: GBC 57.9
  -> 24.5..30.8, DMG 101 -> 37..57 (window dependent); excl GBC 15.3k -> 10.5k M, DMG 38.6k ->
  12.9k M (corrected /4 value 19.3k -> 12.9k). `gb_render_build_frame` left GB_BANKED.
- Transition uploads (gb_platform.c, gb_spr_upload.c): `set_bkg_data`/`set_bkg_tiles` (GBDK
  assembly) replace the per-tile bank-switching copy loops for fixed tiles, glyphs, init map/attr,
  pool tiles/map, dashboard base tiles; the dashboard attr loop walks rows/cols instead of
  i/20,i%20 (160 divu8 calls removed per set_theme); `gb_plat_dash_shadow_reset` copies each
  block with one bank switch and pointer loops (~130k -> ~25k M per call); sprite upload loop
  uses pointer increments. Results (measured, same test): leg-start frame GBC **39 -> 17 native
  frames, LCD off 31 -> 11 (~0.18 s)**; DMG **63-65 -> 29 native frames, LCD off 47 -> 19
  (~0.32 s)**; START->map: GBC +13 native frames (screens' own upload; unchanged), DMG +75
  (screens code frozen, still the biggest transition on DMG).
- Integrated performance (Gearboy profiler, final tree):
  | machine | attract/driving loop | long-window rate | test mode (services+fast builder+VBlank) |
  |---|---|---|---|
  | GBC double | 48 game / 120 native = 2.50 native/game (~23.9 fps), ~87.8k M/frame | 477/1200 = 2.516 native/game (~23.74 fps) | 120/120 = 1.00 native/game (59.7 fps, <=35k M/frame) |
  | DMG single | 36 game / 240 native = 6.67 native/game (~9.0 fps), ~117.0k M/frame | 187/1200 = 6.417 native/game (~9.31 fps) | 240/240 = 1.00 native/game (59.7 fps, <=17.5k M/frame) |
  Frame budgets: GBC: bank 0 50.3% (44.1k M: per-line STAT ISR 19.2k = 144 lines x 2.5 native x
  ~53 M, .call_hl 10.5k, runtime/misc ~13k), bank 9 drive logic 36.2% (31.8k: coll_latches 10.4k,
  road_accumulate 9.6k, geometry ~7k, curve 1.3k), bank 14 9.4% (8.2k: fast builder ~3.7k + main/
  vblank), sound 2.7k (3.1%), sprites 0.8k. DMG: bank 0 61.1% (71.6k: STAT ISR 49.7k = 42% of the
  frame at 6.4 native/game, .call_hl 12.9k), bank 9 28.8% (33.7k), bank 14 7.0% (8.2k), sound
  2.9k, sprites 0.6k. Remaining hotspots for perf-logic2: gb_road_accumulate (~9.6-9.9k),
  gb_coll_latches (~10.4-11.3k), road geometry (~7k), the STAT ISR per line (~53 M/line), and the
  remaining banked-call/runtime overhead.
- Verification on the final ROM (all green): game_full_check GBC **64/64**, DMG **64/64**
  (leg arrival -> WELCOME tune -> leg end -> map -> leg 2; timeout -> DISQUALIFIED final
  standings prompt -> soft reset; RACE COMPLETED -> final standings name entry -> commit ->
  SRAM record -> soft reset; route view select/back/new game on route 2); game_flow_check
  GBC/DMG 34/34; driving_check GBC/DMG 11/11; host suites collision, drive, flow, frame, pump,
  render, render_fast, road, screens, sound_state, sound, speed, sprites, traffic all exit 0;
  generator --check all up to date. Screenshots: shots/gb/full_*.png (GBC run overwritten by the
  DMG run for the same names; both machines shown in the earlier runs), shots/gb/sp_*.png.
  NOTE for the game_full_check timeout section: it pokes ET ($71..73 = 01/23/45) before forcing
  the timer to zero, because `gb_avg_mph()` at leg end divides the odometer BCD by the ET BCD in
  a decimal subtraction loop; a tiny ET (the few elapsed frames) makes that loop take hundreds of
  native frames (a real latency edge, not a hang).

## Build and layout

`.\build_gbc.ps1` (default: dual ROM, 16 banks).  `-Dmg` and `-GbcOnly` also link (bank 0 has
456 B / 404 B free).  `build_gbc.ps1` checks every SDCC area window, the WRAM/SRAM/OAM
addresses and the required `.noi` symbols.

Final bank map (used bytes per bank, from the build):

| bank | contents | used |
|---|---|---|
| 0  | `main.c`, `render.c`, `gb_platform.c`, `screens.c`, `screen_plat.c`, `screen_dash.c`; _CODE $0200-$3DC7, _HOME 147 B, _INITIALIZER/_GSINIT/_GSFINAL 24 B | 15,475 B, **397 B free** |
| 1  | fixed tiles, 28 glyph tiles + 19 msg rows, init map/attrs, `gb_dyn_*` | 9,840 |
| 2  | `screen_data.c` | 11,178 |
| 3–6 | render data b3..b6 | 7,008 / 7,408 / 9,588 / 9,024 |
| 7  | `screen_pat.c` + render data b7 | 11,775 |
| 8  | screens dashboard (`screen_dash.c`, `screen_dash_data.c`) | 15,420 |
| 9  | drive cluster (road/speed/city/steer/traffic/dials/pump/collision/collide/roadside_place/drive_frame/state/tables_road/tables_drive) + `spr_coll.c` | 14,993 |
| 10 | flow/race/map/standings/tables_flow/input/message | 13,711 |
| 11 | `sprites.c` + `spr_gfx.c` | 9,978 |
| 12 | `gbsound.c`, `sound.c`, `sound_state.c`, `sound_tables_state.c` | 6,126 |
| 13 | `spr_pool.c` + `gb_spr_upload.c` | 6,902 |
| 14 | `gb_render_data.c` (fixed tables + `gb_pool_desc`), `render_build.c` (C builder, reference), `gb_game_main.c`, `gb_vblank.c`, `gb_platform_vbl.c`, `gb_boot_state.c` | 9,799 |
| 15 | free | 0 |

WRAM: `_DATA` $C0A0-$CBA2 (2,819 B) + `_INITIALIZED` 11 B -> top $CBAD; `g_spr_oam[160]` at
`$CE00` (OAM DMA page); render banks $D000-$D7FF; stack grows down from $E000; HRAM 19 B
($FF80-$FF92, incl. GBDK `__shadow_OAM_base`); SRAM `g_stand_records[4][250]` at `$A000`
(`ENABLE_RAM` at boot).

Generators emit the bank pragmas: `gb_tables_gen` (9), `gb_drive_tables_gen` (9),
`gb_flow_tables_gen` (10), `gb_sound_state_gen` (12), `gb_boot_state_gen` (14 + `GB_BANKED`),
`gb_render_gen` (`gb_render_data.c` bank 14, `GB_RENDER_DATA_BANK 14u`).  All `--check` pass.

## Rules that the integrated ROM depends on

- **Banked calls restore the caller's bank** (`___sdcc_bcall_ehl` saves/restores `_current_bank`
  and rROMB0).  A bank-0 function that uses `SWITCH_ROM_MBC5` must therefore be declared
  `GB_BANKED` when it can be called from code in another bank: `gb_plat_boot`, `gb_plat_set_theme`,
  `gb_plat_load_pool`, `gb_plat_msg_prepare(_row)`, `gb_plat_dash_shadow_reset`, `gb_plat_dash_poll`
  (all bank 0, GB_BANKED in `gb_platform.h`).  The screens API (`screen_plat.c`, bank 0, switches
  banks internally) is reached through bank-0 `GB_BANKED` wrappers in `gb_platform.c`
  (`gb_plat_scr_map_enter/frame`, `gb_plat_scr_stand_enter/frame`, `gb_plat_scr_leave`,
  `gb_plat_scr_active`, `gb_plat_scr_vblank`); `screen_plat.c` is not edited.
- **Data in a bank other than the caller's**: `gb_pool_desc` lives in `gb_render_data.c`
  (bank 14); `gb_plat_load_pool` reads it with `SWITCH_ROM_MBC5(GB_RENDER_DATA_BANK)` mapped and
  copies count/bank/tiles/map to locals before switching to the set's bank.  All other fixed
  render data is read only by bank-14 code (`render_build.c`); `render.c` has no table reads.
- **OAM DMA source**: the main loop sets `SET_SHADOW_OAM_ADDRESS(shadow_OAM)` ($C000) after a frame
  while a screen is active (`gb_plat_scr_active()`), else `g_spr_oam` ($CE00).  The screens draw
  their map markers into GBDK's `shadow_OAM`; driving uses the platform OAM.  The leg-start
  sprite re-upload restores the driving sprite tiles after the map (DMG slots overlap at
  234/236/238).
- **`g_render_win_off`** is defined in `render.c` (default 8) so the host render check links;
  `gb_game_main.c` sets it to 8 (driving/message) or 24 (pause menu).

## Fixes found while integrating (all in the final ROM)

1. **Boot crash (RST $38 at ~20 frames, user-visible "crashes after start")**: `gb_plat_boot`
   (bank 0, ends with bank 0 mapped) was a plain call from banked `gb_game_run`; the return
   executed wrong-bank bytes.  Fixed by the `GB_BANKED` annotations + screen wrappers above.
2. **Garbage screen / `g_pool_desc` read from the wrong bank**: `gb_pool_desc` moved to
   `gb_render_data.c` (bank 14) while `gb_plat_load_pool` (bank 0) read it directly (horizon map
   rows 29..31 / pool tiles loaded garbage).  Fixed with the descriptor bank switch.
3. **Window off-row**: `s_wrow = win_off_row()` was placed in `win_off_row()` itself (self
   recursion, never called) -> `s_wrow` stayed 0, so the 3-row window was never switched off
   (noisy window over the scene).  Fixed: `s_wrow = win_off_row()` at the start of
   `build_schedule_events()`; `host_gb_render` passes (7,938 vectors, 0 mismatches).
4. **Map markers not DMA'd**: see OAM DMA source rule.
5. **Generators stale**: generated table files got `#pragma bank` lines; generators updated
   (see above) so `--check` and `host_gb_*` are green.

## Message window / pause menu

- Message rows 0..13 Atari lines, 14 `"START" ENGINE`, 15 `"SELECT" FIELD`, 16 `PAUSE`,
  17 `RESUME`, 18 `EXIT`; `GB_MSG_COUNT 16`, `GB_MSG_ROW_COUNT 19`.
- The 27 extracted glyphs contain no X; the generator adds a 28th glyph tile (X, 8x8, colour 1;
  `GB_TILE_GLYPH + 27` = tile 181, a free BG id) so the pause exit entry reads **EXIT** (the
  earlier STOP fallback is gone).
- Window = 3 map rows ($9C00/$9C20/$9C40, 16 cells at 2..17), `g_msg_cells[3][16]` staged in
  WRAM; VBlank copies dirty rows; LCDC.5 from the render bank's message byte.  Stop row = 8
  normally, 24 while paused; `win_off_row()` searches upward if the row collides with a road
  start / band start / 112; DMG suppresses road/band/112 BGP events below a tall window.
- Pause: `PAUSE` row 0, rows 1/2 = RESUME/EXIT by `g_pause_sel`, selected entry blinks
  (`g_pause_tick & 8`), `gb_plat_obj(0)`, `g_render_msg = 1`, `g_render_win_off = 24`.

## Tests (final tree, final ROM)

- Host: `host_gb_collision/drive/flow/frame/pump/render/road/screens/sound_state/sound/speed/sprites/traffic`
  all exit 0 (`host_gb_render`: 7,938 vectors, 0 mismatches).  `host_gb_render_fast.ps1` is the
  perf agent's isolated suite and is not part of this tree's checks.
- `tests/gb/driving_check.mjs` (test mode, state poked, screenshot/table vs references):
  **GBC 11/11 PASS, DMG 11/11 PASS**.  It now waits for two test-mode frames via
  `g_test_frames` (new byte in `gb_game_main.c`) before poking, because a DMG game frame spans
  many native frames and the previous game frame could still overwrite pokes; the msg-count
  expectation is `msg < 16`; the OAM check polls across a frame (OAM is built late in a frame).
- `tests/gb/game_flow_check.mjs` (real input, no pokes): **GBC 34/34 PASS, DMG 34/34 PASS**.
  Covers: boot/attract (demo, leg-start fields, LEG sprite set, message line 14), START -> map
  (screen enter consumed, map frames run), A -> leg start ($3E bit 7 clear, $30=$0A, $33=8,
  $34=0, $5D=0, $6C=0, $20 bits 6/5 clear, hzlo/hzhi $67/$22, LEG set 21), driving ($02
  advances, $5D=0, A raises $5F, OAM car at slots 10/11 Y=113 tiles 4,4, DMG OBP1 attr 24,
  GBC palette shadow 8 B, message line sane), pause (START opens, $02 frozen while blink tick
  moves, DOWN -> sel 1, START -> soft reset to attract with boot state restored, demo runs).
- Screens standalone Gearboy tests (screens agent): GBC 29/29, DMG 19/19.  Screens host 86/86.
- `tests/gb/proto_check.mjs` is for the old raster prototype (`_proto_*` symbols,
  `src/gb/proto_data.c`); it does not apply to the integrated ROM.
- Visual: shots in `shots/gb/` (`flow_map.png`, `flow_driving.png`, `flow_pause.png`) - map with
  markers and live dashboard, DMG driving with car sprites, pause menu PAUSE/EXIT.

## Performance (pre-fast-builder measurement; superseded by FINAL STATE above)

### Gearboy profiler, C builder; units 70,224/native frame, M = units/2 GBC, units/4 DMG)

| machine | attract/driving loop | test mode (services+C builder+ISR+VBlank) | implied logic+sound+OAM |
|---|---|---|---|
| GBC double | 26 game / 120 native = **4.62 native/game (~12.9 fps)**, ~162k M/frame | 60/120 = **2.00 native/game (~30 fps)** | ~92k M/frame (57%) |
| DMG single | 9 game / 120 native = **13.33 native/game (~4.5 fps)**, ~234k M/frame | 30/120 = **4.00 native/game (~14.9 fps)** | ~164k M/frame incl. extra ISR |

Per-game-frame budget (exclusive cycles summed by bank):
- GBC: bank 9 drive logic 59.4k M (36.6%), bank 14 builder+main+vbl 31.9k M (19.7%; the C
  builder's hot static `render_build.c` fn alone ~24k), bank 0 67.2k M (41.5%: per-line STAT
  ISR 35.5k M/frame = 144 lines x ~52 M = ~7.5k M per **native** frame, banked-call/div runtime
  ~20k, VBlank/joypad), sound 2.7k (1.7%), sprites 0.75k (0.5%).
- DMG: bank 9 68.4k M (29%), bank 14 31.6k M (13.5%), bank 0 130.6k M (56%: STAT ISR 99.4k M
  per game frame = 42% of the frame because a game frame spans 13.3 native frames, plus
  banked-call/runtime ~25k), sound 2.9k, sprites 0.5k.
- Dominant single items: `gb_coll_latches` (~40k M/frame inclusive), `gb_road_accumulate` /
  geometry (~15k), the the speed/input loop (~18k), the C builder (~24k), the per-line STAT ISR
  (~7.5k M per native frame), SDCC banked-call/RST-20 overhead (~58-101 calls per game frame).
- Fast builder alone: ~24k -> ~4k M/frame would take GBC ~162k->~142k (≈4.1 native/frame, still
  vsync-quantised to 4-5) and DMG ~234k->214k (≈12.2 native/frame): it does **not** fix the
  dominant logic / STAT-ISR / banked-call costs.  Reaching 60 fps GBC (<=35k M/frame) needs
  logic ~59k -> <15k, builder -> ~4k, ISR and bcall overhead cut; DMG (17.5k M/native frame) is
  half as fast again before those cuts.

Transitions: boot runs with the LCD off until the first game frame (~30 native frames, not
profiled precisely).  START -> map: screen entered after +13 native frames.  Map A -> leg start:
the leg-start frame (LCD-off upload of theme 80 tiles + pool 37 tiles/96 map + sprite set 2,912 B
through C byte loops, then the first driving frame) takes **~39 native frames (~0.65 s) on GBC
with the LCD off ~31-33 of them**, and **~63 native frames (~1.05 s) on DMG with the LCD off
~47 of them** - a 0.5-0.8 s black gap at every leg start in the integrated build (this is why a
screenshot 30 frames after leg start was blank).  Map frames are fast (~1.0-1.4 native/frame).

## What is not verified end-to-end in Gearboy

- A full leg to arrival/tune -> leg end -> final standings -> name entry -> route view was not
  driven in the emulator (would need a long simulated leg or pokes).  The flow/race/standings
  state machine is covered by `host_gb_flow` / host tables; the screens were rendered and
  verified standalone by the screens agent (GBC 29/29, DMG 19/19) and the map screen is verified
  in the integrated ROM (markers + live dashboard).
- Sound: wired and called every frame (`gb_snd_boot`/`gb_snd_plat_boot`/`gb_snd_frame`/
  `gb_snd_plat_frame`/`gb_snd_silence`), logic covered by `host_gb_sound` / `host_gb_sound_state`;
  no APU-register/audible check was made in the integrated ROM.
- Title / name-entry / route / final standings screens were not reached from the integrated loop
  in this pass.

## Tests/scripts owned

- `tests/gb/game_flow_check.mjs` - end-to-end game loop check (34 checks, both machines).
- `tests/gb/game_measure.mjs` - frame-budget / transition measurement probe.
- `tests/gb/driving_check.mjs` - static driving-screen verification (test mode).

## POST-FINAL (orchestrator, 2026-12-21): road asm applied — final ROM

- Applied `perf-logic2`'s validated sm83 asm for `gb_road_accumulate`, `gb_road_geometry`,
  `gb_road_geometry_odd` inside `src/gb/game/road.c` (C reference kept under `GB_ROAD_C_REF`; no
  header/build change). Host guards green (road 26,712/0, frame 1,364/0, collision, sprites
  108,859/0, drive, flow, speed, traffic); Gearboy C-vs-asm 9,000 GBC + 600 DMG states, 0
  mismatches (`docs/GB_PERF_LOGIC.md`).
- Final ROM rebuilt: dual `roms/road_race.gb` SHA-256
  `81D0D0AF753692A4E83BA8D1867EB58EEA71E9C4A09EFDAAAC7D7BCBF6972DD4`; `-Dmg`/`-GbcOnly` variants
  rebuilt too. Bank 9 now 15,228 B (1,156 free); bank 0 15,514/358; bank 14 14,212/2,172; WRAM top
  `$CBFA`.
- Final verification on this ROM: `game_full_check` 64/64 GBC+DMG; `game_flow_check` 34/34
  GBC+DMG; `driving_check` 11/11 GBC+DMG (pixel-exact); host suites 14/14; `-Dmg`/`-GbcOnly`
  variants flow 34/34 each; NES hash identical + NES host regression 13/13 (Mesen not rerun).
- Performance: GBC **29.9 fps** (2.00 native/game; long window 29.72), DMG **11.7 fps** (5.11
  native/game; long 11.60); test mode 59.7 fps both; leg-start GBC 16 native frames (LCD off 11),
  DMG 29 (19); driving after leg start GBC 29.9, DMG 11.0. Remaining hot spots: `coll_latches`
  ~10.4k M/frame, STAT ISR 15.4k/game frame GBC (49.7k DMG = 42 %), `.call_hl` ~10.3k,
  builder/main/sprites ~4.6k; DMG START→map upload (~75 native frames).
- The fast-builder generator is preserved in `tools/gb_render_fast/` and reproduces
  `src/gb/render_fast.c` byte-identically. The renderer's FINAL STATE numbers above are pre-road-asm
  and are superseded by this section.

## GBC PERFORMANCE MILESTONE (renderer, 2026-12-22)

GBC-only playtest ROM: `roms/road_race_gbconly.gb` (built with `.\build_gbc.ps1 -GbcOnly -Name
road_race_gbconly`; `-GbcOnly` now also defines `PLATFORM_GBC_ONLY`). DMG is deferred.

**Result**: the GBC-only loop now runs at **1.00 native frame per game frame (59.7 fps)**:
- final ROM `roms/road_race_gbconly.gb` SHA-256 `8FEF5890F2F54959C91FD891845A75C1A7BBF29A967F16FFADD1586BAFD7EA84`
  (collide dual path + perf's final row-trim render_fast `8356404C…` + renderer trims):
  **600-native window = 600/600 game frames (1.000 native/game, 59.73 fps)**; 1200-native =
  1199/1200 (1.001, 59.68 fps); 240-native profile = 240/240 with average busy **~30.8k**
  M-cycles/game frame vs the 35,112 budget (~4.3k margin; HALT 4,347/f); bank0 12,130, bank9
  9,959, bank14 4,818, bank12 2,032, bank11 1,712, bank10 59.
- previous-ROM 15:43 (SHA `7487F570…`, handed for first playtest): 600-native 600/600, 1200-native
  1199/1200, average busy 31,257. It was 2.00 native/game (29.9 fps, ~53-61k M/gf) before this pass.
- remaining variance: perf-logic2's `coll_latches` heavy path (dual path now v2 fast loop for
  mult==1, interval path for mult>1; worst-case heavy call 10,028→7,273 M, average row 1,321→
  1,157) and road-geometry/accumulate (~+0.5k on some frames); one frame in 1200 still crossed
  the budget line on the 15:43 ROM; the 8FEF5890 ROM is the extra-margin build handed next.

**Raster/ISR flicker fix** (real-hardware HBlank overrun; Gearboy does not model mode-3 lockout):
- STAT ISR (`src/gb/main.c` `gb_raster_isr`) dispatch reordered: common prefix (push af/hl, read
  LY, SCX/SCY, EV) unchanged; type-1 (band colours 1&2) first, type-0 (full palette) next, then
  0x82/0x83 window events, DMG type-2 last. `g_tab_base` shadow in HRAM (`h_tab_base` at $FF93,
  read with `ldh`) saves 1 M/line. Measured worst cases (Gearboy STAT_HANDLER,
  profiler cycles; 1 M = 2 units at double speed): base **50 M (100 u)**, type-1 **94 M (188 u)**,
  type-0 **117 M (234 u)**, 0x82 ~89 M (178 u), 0x83 ~85 M (170 u), type-2 (DMG only) ~80 M;
  interrupt entry latency <= 6 M = 12 u. HBlank = 204 - 6*sprites - (6 if window row) units;
  deadline for EV[e] (ISR on LY=e-1, entry e) = **284 - 6*S(e-1) - win** units (SCX/SCY are
  written at ~27-33 M so they always land in HBlank; palette writes are the tail).
- Perf's timing-safe schedule (`tools/gb_render_fast`, `docs/GB_RENDER_FAST.md`): VBlank record1 =
  palette-1 road palette (no per-line type-0) when no horizon row < rf uses palette1; otherwise
  type-0 on the latest sprite-safe row in [last_palette1_horizon_row+1, rf]; band events are type-1
  at their exact rows; window-off is 0x83 at the message row. Type-1 is safe up to ~13 sprites on
  its deadline line; type-0 needs <=6 sprites (perf places it on lines with no traffic/roadside
  sprites; clouds <= 4 entries -> budget >= 260 u > 246 u). Residual: blocked-window/no-slack
  frames (e.g. L=rf-1) keep type-0 at rf - no VBlank fallback without corrupting palette-1
  horizon rows; **flag for playtest**.
- Validation tool: `tests/gb/gbc_timing_check.mjs` (reads OAM + active bank EV/records per frame
  and checks every event's deadline budget; PASS on the final ROM: 300 frames / 2362 events,
  types type-1 + 0x83 only in the window, max 6 sprites on lines 0..111, min event budget 248 u,
  0 violations; type-0 residual frames are covered by the <=4-sprite rule). Re-run after any
  renderer/schedule change. Profile scripts: `tests/gb/gbc_profile.mjs` (per-function/bank
  breakdown; writes `build/gb_render/prof_gbc.json`), `tests/gb/gbc_probe.mjs` (g_probe_ctl
  hold-piece differential measurement).
- Profiler attribution artifact: Gearboy folds a **tail-called (`jp`) function** under the
  calling wrapper's address. In the profile the row `_gb_rf_rec1_gbc_asm+43` (bank 14, 1,630-1,790
  M/f) is the static `rf_rows()` wrapper that sets `rf_bk_g` and tail-jumps to `gb_rf_rows_asm`
  (the per-build row generator), NOT the VBlank palette-1 record copy. `gb_rf_rec1_gbc_asm` itself
  is 107 M/f and `gb_rf_plan_gbc_asm` 213 M/f (perf's timing fix totals ~320 M/f, ~2.07k saved vs
  the old 2,393 M/f timing pass). Symbol-less static helpers in generated C show up as
  `<previous symbol>+offset` (e.g. `_gb_rf_covtab+4a` rows are code near data, not data).

**Traffic sprites were silently missing (bug fixed)**: `src/gb/game/sprites.c` (bank 11) read
`gb_T1400` from bank 9 directly; in the banked ROM that address returned $FF, so every traffic
band failed the `y > 111` test and dropped out. The 256-byte table is now copied into bank 11
(`spr_T1400`, identical data; host/sprites check verifies against the reference) and traffic OAM
slots 12..20 now appear with palettes 1..7. Host builds (flat address space) could never see this.

**Renderer-side cuts in this pass** (per game frame, before -> after):
- OAM builder (`sprites.c`): traffic bands unrolled (constant k folds ZP/table offsets/slots),
  car/cloud/roadside loops unrolled, `oam_put` asm helper (OAM page-aligned at $CE00; 7.3 calls/f x
  ~118 M), `pal_alloc_traffic` asm with packed key bytes (1,140 -> ~490 M/f; first-fit semantics
  identical, host C reference kept), resets unrolled and after the first frame only the 88 active
  OAM bytes are cleared (slots 0..9 dummies / 32..39 stay), palette-0 state written directly, dead
  `pl_pal` copies removed; `g_spr_pal_n` counts roadside-only palette 1 (rs_pal sets it). OAM total
  ~6.6k -> ~3.3k. `oam_finish` is a no-op on GBC (VBlank flushes from `g_spr_pal`; the 64-byte
  palette shadow copy and old compare pass removed).
- Sound: `gb_sound_apply` inlined (helpers with 10-11 stack args removed; 1,871 -> 1,124 M/f),
  engine/buzz periods tables (kill div/mod lib calls), scalar noise candidates + wave reuses the
  engine's x when timers match in `gb_sound_convert` (845 -> 831), `gb_snd_frames` merges
  `gb_snd_frame`+`gb_snd_plat_frame` into one banked call. Sound total 2,983 -> ~2,020 M/f.
- VBlank/platform: `gb_plat_apply_gbc_event` asm (1,004 -> ~168 M/f), `gb_plat_msg_vblank`
  early-out on dirty==0 + unrolled row copy, `spr_pal_flush` flushes only used palettes per
  palette (OCPS per palette), main-loop inlines of pad/input/porta/fire/msg_select/attract_active
  (6 banked calls removed), HRAM `h_tab_base`.
- `build_gbc.ps1`: `-DPLATFORM_GBC_ONLY` for `-GbcOnly` (my files' DMG-only branches compile out).
- `.call_hl` in profiles is a **bodies bucket** for all bcall-entered functions, not call overhead;
  actual bcall trampoline cost is ~330 M/f (9 calls x ~36 M). Same-bank flattening would save only
  ~300-500 M/f total.

**Verification on the final GBC-only ROM** (8FEF5890…): driving_check 11/11, game_flow_check
34/34, game_full_check 64/64; all host_gb_* suites green (collision, drive, flow, frame, pump,
render_fast, render, road, screens, sound_state, sound, speed, sprites, traffic);
gbc_timing_check PASS; render_fast generator reproduces `src/gb/render_fast.c` byte-identically
(verify by hash before/after `python -I -B tools/gb_render_fast/gen_fast_c.py`; final hash
`8356404C…`). Banks: 0 15,432 B/440 free, 9 15,977/407, 11 12,071/4,313, 12 8,743/7,641,
14 12,922/3,462; WRAM top `$CC5F` (below OAM page `$CE00`); HRAM `h_tab_base` at `$FF93`.
Playtest notes: no-slack type-0 residual (above); traffic sprites now drawn; the user's
control/driving bugs (ignition/brake/steering) remain deferred after this performance milestone.

## GBC-only performance milestone — handover ROM (2026-12-22, orchestrator)

The user's playtest of the 2026-12-21 ROM reported performance "absolutely unplayable", a flickering/
jagged road, ignition/brake not working, steering very slow; direction: drop DMG for now, performance
first, defer other bugs. The milestone ROM is **`roms/road_race_gbconly.gb`** (GBC-only, header $C0,
262,144 B, SHA-256 `8FEF5890F2F54959C91FD891845A75C1A7BBF29A967F16FFADD1586BAFD7EA84`, built 15:54:51; supersedes the 15:43 `7487F570…` ROM).

- **Performance:** 600 native frames = 600/600 game frames = **1.000 native/game (59.73 fps)**;
  1200 native = 1199/1200 (1.001, 59.68 fps); 240-native profile average busy ~30.8k M/game frame vs the
  35,112 budget (~4.3k average margin; HALT 4,347/f). Independently re-measured by the orchestrator with
  `tests/gb/game_measure.mjs` (120-native 120/120, 1200-native 1199/1200, driving-after-leg-start
  1.00).
- **Verified on this exact ROM:** driving_check 11/11, game_flow_check 34/34, game_full_check 64/64,
  all 14 `host_gb_*` suites exit 0, `gbc_timing_check` PASS (300 frames / 2362 events: type-1 2062 +
  0x83 300; max real sprites/line 0..111 = 6; min event budget 248u vs type-1 ≤200u; 0 violations; no
  type-0 events sampled in that window — skyline/L-present not hit), render_fast generator reproduces
  the checked-in file byte-identically.
- **Main cuts:** GBC-only builder + timing-safe event schedule (~320 M/f vs the old rf_gbc_timing
  2,393; type-0 only on a sprite-free deadline row, VBlank palette-1 switch for mesa, band type-1 rows
  fit the reordered ISR); collision target asm with dual path (worst-case gb_coll_latches
  10,028→7,272 M/call; mult==1 fast loop, mult>1 interval); row build 1,790→1,630 M/f; road_project
  1,252→769; OAM build
  6.6k→~1.7k + body; sound 2.98k→2.02k; VBlank apply_gbc_event 1,004→176; main-loop banked calls
  inlined; HRAM table base. ISR worst-cases: base 50 M/100u, type-1 94 M/188u, type-0 117 M/234u vs
  HBlank 204u.
- **Fixed on the way:** traffic sprites were never drawn (sprites.c bank 11 read gb_T1400 from bank 9 →
  $FF; table copied into bank 11); steer host mismatch from the in-progress steer asm (fixed,
  host_gb_drive 216,423/0); the flicker root cause (ISR event overrun on real hardware, Gearboy does
  not model the mode-3 lockout) addressed by the ISR/schedule changes.
- **Residual:** rare no-slack frames keep a traffic-covered type-0 at the road start; 1200-native had
  1 over-budget frame; the user's ignition/brake report is open and deferred; steering feel to be
  rechecked at 60 fps; DMG parked. The dual/DMG ROM is stale relative to these fixes.
