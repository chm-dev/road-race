# Game Boy / Game Boy Color port plan (phase 2)

Living plan, started 2026-12-20 on branch `gb-port`. **Phase 1 (NES) is accepted and frozen**; `build.ps1`
and `src/nes/` are not edited (guard: NES ROM hash unchanged). Current state and next step: `HANDOFF.md`.

Labels used below: **[measured]** = computed by the planning scripts from the recorded traces
(`build/gb_plan/{rows,ranges2,tiles,tiles2,horizon_cover,sky_mesa_cover}.py`, git-ignored) or taken from a
cited doc; **[estimate]** = arithmetic / expectation, to be replaced by the Stage 0-style spike.

## 1. Decisions not to reopen

- **Phase 1 NES accepted** (2026-12-11): route view on START release, D-series choices, dropped sound/palette
  comparisons. NES ROM, tests and `build.ps1` stay byte-identical unless a shared file is changed on purpose
  (then rebuild NES and compare the hash; `src/platform.h` is the only shared gateway).
- **Accepted GB look (user, 2026-12-20; `docs/GB_GAMEPLAY_MOCKUPS.md`):** native 160x144; 160-px mode-E width at
  1:1; 10 horizon rows (top 3 of the 13 Atari horizon lines cropped) + 102 road rows + 32 squeezed (2:1)
  dashboard rows; dashboard extracted from the Atari hi-res art (not redrawn); messages as a temporary overlay
  of the top 8 rows. GBC 8 BG palettes x 4 colours (RGB555); DMG 4 green shades with explicit shade maps.
- **One dual-mode ROM** (`$0143 = $80`), MBC5, GBC double speed on GBC (`_cpu == CGB_TYPE`), single speed on
  DMG. No saving (D23): no game uses cartridge RAM; standings live for one game and RAM = the current
  route's table. The scaffold currently links the River Raid header (MBC5+RAM+BATTERY `$1B`, 8 KB SRAM,
  unused by the game); switching to a RAM-less MBC5 `$19` header is cosmetic and left to the user.
  No mapper change.
- **Gameplay first**, then map/standings/name entry, attract, options, sound (user order).
- **Logic in C first** (host-checked against the validated Python models); hot loops may become hand-written
  sm83 asm later, each in its own function, C kept as the reference. No graphics in logic modules.
- **The user runs playtests**; agent-run emulator checks are rendering/timing/correctness harnesses only.
  No commits/adds/pushes. Archiving plan in section 14.
- **This run (2026-12-20): approval prompts are disabled** and the user's instruction is to finish the game
  and prepare the GBC/GB ports. The G-GB1/G-GB2/G-GB3 "acceptance gates" of section 12 are therefore
  **internal review + hosted mockups**, not stops to ask the user; the final handover is a playtest checklist.
  The accepted gameplay look (section 2) is still fixed and must not be reopened.

## 2. Accepted look reference (target for every check)

- Geometry: GB screen line 0 = Atari beam line 73 (horizon), 10 = beam 83 (road), 112 = dashboard row 0
  (Atari hi-res dashboard squeezed 2:1 horizontally by nearest columns, 32 rows). Total 10 + 102 + 32 = 144.
- Source width: the GB shows Atari wide-playfield pixels p = 16..175 (mode-E clocks `$30-$CF`; the Atari
  screenshot is x = 8 + 2p for p = 0..159). Atari picture rule: wide pixel p = linear bitmap pixel
  `pix0 + p` (`road_model.source`, spec 7a), so **GB x = 0 shows linear source pixel `pix0 + 16`**.
- Palettes/shades: `docs/GB_GAMEPLAY_MOCKUPS.md` tables (`DAY_SHADE` / `NIGHT_SHADE`, 8 GBC BG palettes
  listed there with RGB555 values, day 16/360 tiles snap, night 8/360). The mockups are one day and one night
  frame; weather (fog/snow), dusk and every city skyline are not mocked yet — they follow the same rules
  (Atari colour tables in `docs/ATARI_RE_SPEC.md` 5c/5j, palette map `tests/data/palette_map.json`).
- `shots/gb_mockups/mockup_report.json` is the machine-readable layout/palette record.

## 3. Hardware mapping and dual-ROM/build strategy

| Atari / NES | GB/GBC |
|---|---|
| 6502 @1.79 MHz, 2 KB RAM, 8 KB CHR-RAM + 2 nametables, 8x8 sprites | SM83 @4.19 MHz (GBC 8.39 MHz), 8 KB WRAM (GBC 32 KB) + 127 B HRAM, 8 KB VRAM bank (GBC 2 banks), 8x8/8x16 sprites, 40 OAM, 10/line |
| NES per-scanline kernel (X+Y, timed PPU writes, sprite-0 split) | **BG map as a static source picture + STAT/HBlank ISR writing SCX and SCY per line** (section 4); no sprite-0 split |
| NES CHR banks / palette RAM | DMG: 256 BG tiles + sprites in 384 tile slots, 1 BG palette (BGP), 2 OBP; GBC: 512 BG tiles in 2 VRAM banks, per-tile attributes (bank 1), 8 BG + 8 sprite palettes |
| 2A03 APU | GB APU: 2 pulse, 1 wave (32 x 4-bit), 1 noise; new converter (section 9) |
| NES `.noi`/`.map` build checks | same checks adapted in `build_gbc.ps1` (header `$80`, MBC5 `$19` without RAM, size = banks x 16 KB, `.map` every area in its window, `.noi` symbols, free WRAM print, tile/row budget check) |

**Build (already in the tree, parallel agent 2026-12-20):** root `build_gbc.ps1` (adapted from River Raid;
`lcc -msm83:gb -Isrc`, link `-Wl-j -Wl-m -Wl-yt0x1B -Wl-ya1 -Wl-yo<Banks>`; default sources
`src/gb/main.c` + `src/gb/proto_data.c` (the rendering prototype), default 4 banks = 64 KB, `-Banks 8` =
128 KB; object dir `build/gb_scaffold/obj`; `-Dmg` / `-GbcOnly` variants as River Raid). The game logic
modules in `src/gb/game/` and generated `src/gb/gen/*.c` are added to the default `-Sources` as they land.
Target ROM `roms/road_race.gb` (+ `.noi`, `.map`). `CPU speed`: call `cpu_fast()` only when
`_cpu == CGB_TYPE` (check `gb_cgb`); on DMG nothing changes. `build_gbc.ps1 -Gen` runs the generators
(section 10) and the budget checks; `build.ps1` (NES) is untouched. Keep the tree **one repo, two platform
trees**: NES code in `src/nes/`, GB code in `src/gb/`. No existing shared C file is changed for the GB, so
the NES build stays identical; if `src/platform.h` or `src/config.h` must change, rebuild NES and compare
`roms/road_race.nes` hash.

**Frame structure (GB):**
- VBlank ISR (or `vsync` path of our own small runtime): OAM DMA from a WRAM shadow page, then queued VRAM
  uploads (tile rows, map rows, attributes, message tiles), palette updates, SCX/SCY defaults.
- Main loop: run due game logic (the Atari frame logic runs every 60 Hz frame; D33 even/odd schedule carries
  over), build the per-line table for the next frame, play sound update, wait for VBlank if the pass is
  early (never `vsync()` after an overrun — reuse River Raid's elapsed-tick loop).
- Per-line ISR (section 4) only while the driving screen is displayed; other screens use a static map or a
  single split.

## 4. Driving screen: source map, rows, rasters

### 4.1 Fact from the NES phase (ground truth)

The Atari road is **not** a vertically scrolling bitmap: each beam line shows one fixed source row of the
linear bitmap `$2000-$3FFF` (48-byte rows, 192 px, 2 bits/px = Atari colour 0..3), selected by the line's LMS;
only the horizontal window start changes per frame (curves) and the centre-line marking (`markings` 30 Hz)
selects per line whether the dash pixel is on. Road lines 83..184 = 51 pairs; pair k has one position byte
`p_k`; the two lines of a pair share the same window offset relative to their natural rows (verified: same
range per pair). Pair 9's jump-back rows (lines 101/102) show exactly the natural rows 85/86 (spec 7a).

### 4.2 The GB source picture (32x32 BG map = 256x256 px)

- The BG map holds a **picture of 256 source rows**; a 256-px-wide row slot is 32 tiles. A line's 160-px
  window can start at scroll 0..96 within its slot (96 = 256 - 160). The ISR selects the row by SCY and the
  start by SCX. All source pixels are the Atari colour index 0..3 (2bpp), never resampled.
- **Window start** s = `pix0 + 16` (linear bitmap pixel, section 2). Per line define `rel = s - 192*row_nat`,
  `row_nat = L-57` for horizon L and `L-16` for road L. A line needs `ceil((span+1)/97)` slots; span =
  max rel - min rel over all frames. Each slot's content = linear bitmap `[row_nat*192 + base, +255]`,
  scroll = rel - base.

### 4.3 Exact row allocation [measured; scripts in `build/gb_plan/`]

Traces: all 7 `road_trace_*.json.gz` (day 1990, night 600, snow 600, fog 300, city 388, city_skyline 760,
steering 300 frames = 4,938 frames) decoded with `road_model.py`.

| Rows | Count | Window-start facts |
|---|---|---|
| Horizon, 10 visible lines 73..82 (bitmap rows 16..25) | **10** | rel -43..-4 on every line (span 39, one slot each, scroll 0..39) |
| Road base, 102 lines 83..184 (rows 67..168) | **102** | lines 97..184: one slot each (span <= 95); lines 83..96: span 98..124 -> **2 slots** |
| Road second windows, lines 83..96 | **14** | second slot starts at rel_lo + 97 |
| Marking-on variants, lines 97..184 (88 marked lines) | **88** | copy of the line's slot + pixel colour 1 at x = 37 + (L-97)//2 |
| Dashboard (squeezed Atari hi-res, 32 rows) | **32** | fixed SCX = 0, SCY = row (no per-line scroll) |
| **Fixed total** | **236** | |
| Horizon region (shared, 20 rows) | **20** | mesa or skyline, swapped at the city switch (below) |
| **Picture total** | **256** | exact fit; 0 spare rows |

Skyline set [measured + `docs/CITY_SKYLINES_PER_CITY.md`]: window-start rows **40..58 = 19 rows**, base
`192*r + 147`, scroll 0..55 (reachable pan d = 147..202; trace d = 173..175), plus **1 blank** (sky) row
= **20**. Verified: 19 slots at that base cover every content-bearing skyline start in the trace; early-rise
rows 30..39 and rows 41..49 of the short skylines are all zero, so they point at the blank row. City art
rows 41..58 (18 rows, 9..18 used per city) come from the extracted skyline blocks.

Horizon-region / mesa sharing:
- Normal (non-city) horizon lines need the 10 rows above; the rest of the horizon region is free.
- City approach: `$34` bit 7 drifts the horizon LMS (window-start rows 3..24; content-bearing starts
  2914..4796, 1,084 unique). **Exact drift reproduction needs 20 content slots (greedy 97-start cover) + 1
  blank = 21**, one over the 20-row region. Options:
  (a) **10 normal + 9 drift-extra + 1 blank = 20**; 53 of 43,100 non-sky horizon line-frames (0.12%) fall
  outside the cover and are clamped to the nearest slot (recommended; matches the NES-style approximation);
  (b) 10 normal + 10 extras = 20 with no blank: 8 line-frames uncovered, but the 745 all-zero frames need an
  all-zero 160-px window inside some slot (verify in the spike; base 2914 looks promising).
- **Skyline switch:** the 20 horizon-region rows are rewritten (tile data + map cells + attributes) into the
  city's skyline set while the horizon lines point at the blank row; restored at the next leg start with
  the display off (the same pattern as the NES mesa/skyline upload). Mesa sets: 4 distinct (terrain
  `$09/$0D`, `$0A`, `$0B`, `$0C/$0E`), 10 rows + drift extras.
- No other rows are needed: pair-9 jump-back needs no new rows; marking off/on are two row slots per line.

**As built by the asset generator (`docs/GB_ASSETS.md`, `tools/gb_assets.py`):** the 256 rows are
dashboard **0..31**, road base lines 97..184 **32..119**, marking-on variants **120..207**, road second windows
for lines 83..96 x {A,B} **208..235**, horizon pool **236..255** (19 set rows + blank; mesa uses slots 4..18,
skyline 0..18). Measured non-blank rows: mesa by terrain `$09..$0E` = 15,11,12,10,15,10; skyline per city
0..24 = max 18 (19 with blank <= 20). Validation: day/night/snow/fog/steering/city_skyline **0 gap line-frames**;
city mesa drift **385 gap line-frames / 9,737 px** (single-set horizon gap, accepted for now, see §15).
Per-line window start `w` (GB x=0 = Atari linear bitmap pixel `w`, p=16..175) and the row A/B thresholds are
in `assets/gb/road.json` and `assets/gb/proof_{day,night}_lines.json`; `S0_MESA=2451`, `S0_SKY=5304`.

### 4.4 Per-line table and ISR

- Logic output: a **144-entry table** in WRAM, 2 bytes per line: `{SCY, SCX}`. Lines 0..111 from the road
  logic (SCY picks the base or marking-on slot; SCX = rel - base, 0..96), lines 112..143 = dashboard
  (SCY = dashboard row + base, SCX = 0). Double-buffer or rebuild after the logic pass; publish at VBlank.
- ISR (STAT mode 0 HBlank, or LYC chain — see below): read `LY`, load `table[LY]`, write `SCX`, `SCY`,
  return. Also at two lines set the region `BGP` values on DMG (section 6); message overlay uses the Window
  layer (`WY`/`WX`, section 7).
- Access pattern: `LY` ($FF44) -> 8-bit index; table page-aligned so `HL = table + 2*LY` is cheap.
- **Timing risk (must be measured before committing, section 13/15):** HBlank is 87..204 dots = 21.8..51
  M-cycles at single speed (43.5..102 M-cycles at double speed). A full save/restore ISR (push af/hl, LY,
  table load, two writes, pop, reti) is ~35-45 M-cycles [estimate], i.e. fine only in the long-HBlank case
  on DMG and usually fine at double speed. Mode 3 stretches with fine SCX and sprites, shortening HBlank.
  Fallbacks, in order: (1) drop pushes/registers to the minimum in a hand-written ISR; (2) **event-driven
  chain**: only call the ISR on lines where SCX changes (pair starts, 51) and where the marking row changes
  (~20-60), reprogramming LYC to the next change line; the base road rows are consecutive so no SCY write
  is needed where the row is sequential and the base is the same; (3) on DMG, write SCX per pair and SCY
  only on marking changes (same event chain); (4) 30 Hz simplifications only if measured necessary and
  accepted by the user.
- GBC double speed makes the same ISR fit with ~2x headroom; measure both modes.
- **Measured on the scaffold prototype (Gearboy, 2026-12-20; `tests/gb/README.md`):** the raw STAT ISR
  (push af/hl, LY, table load, SCX+SCY, pop, RETI) costs **46 M-cycles average / 53 max** per line, 112 real
  calls/frame with 0 late entries in a counted build over 600+ frames. Full frame CPU: raster **7,791
  M-cycles GBC double (22.2 % of 35,112)** / **7,788 DMG single (44.4 % of 17,556)**; baseline busy 1,010.
  VBlank window left after GBDK's VBL ISR + OAM DMA: **813 M-cycles DMG / 1,953 GBC** (≈116/280 bytes of
  tight VRAM copy). HBlank BG-only is ~69-71 M-cycles single speed; the sprite/window margin is the main risk
  (§15). The prototype's `vsync()` HALTs once per interrupt and wakes on every STAT HBlank (~1.5k M-cycles /
  frame of wake-loop overhead) — replaceable if DMG gets tight.

### 4.5 Tile / VRAM / palette budgets

Unique 8x8 tiles [measured on the traced/bitmap content with a representative row order; the final generator
must dedupe and fail the build over budget]:

| Set | Rows | Unique 8x8 tiles |
|---|---|---|
| Road base + second windows | 116 | 66 |
| + marking-on variants | 204 | 87 |
| + mesa horizon (plain terrain `$0A`) | 214 | 99 |
| Mesa horizon 10 rows alone (per terrain) | 10 | 12 (`$0A`, `$09/$0D`, `$0B`), 5-7 (`$0C/$0E`) |
| Skyline 19 rows alone (per city) | 19 | 38 (Albuquerque) .. 44 (Chicago, New York) .. 47 (Atlanta) |
| Dashboard (accepted DMG mockup, day / night) | 32 | 69 / 68 |
| **Whole picture + dashboard, mesa plain, day** | 256 | **173** |
| **Whole picture + dashboard, skyline Chicago / New York / Atlanta, day** | 256 | **205 / 211 / 216** |
| Same, night dashboard | 256 | 204 (Chicago) |

The count depends on which 8 source rows share a tile row (8-row groups); the final row order should group
related slots to keep it low. The worst measured case (Atlanta day + dashboard) leaves **40 of 256 BG tiles**
free on DMG.

VRAM/CHR layout:
- **DMG:** LCDC bit 4 = 0: BG/window tile indices 0..127 -> `$9000-$97FF` (128 BG-only tiles), 128..255 ->
  `$8800-$8FFF` (shared with sprite tiles 128..255). Sprites 0..127 are `$8000-$87FF` (sprite-only).
  So 128 BG-only + 128 shared + 128 sprite-only = 384 tile slots. With 216 BG tiles: 128 BG-only + 88 shared,
  leaving **40 shared tiles** for message glyphs / extras and **128 + 40 = 168** tiles for sprites.
- **GBC:** 2 VRAM banks: BG map bank 0 (`$9800-$9BFF`) + attributes bank 1 (`$9800-$9BFF`), window map
  `$9C00-$9FFF` (message overlay) + its attributes; BG tiles bank 0 and bank 1 (attribute bit 3 selects the
  bank) = 512 BG tiles; sprite tiles in bank 1 (or 0), 8x16 sprites. No tile pressure.
- **Map memory:** 2 maps (BG + Window) = 2 KB of the 8 KB bank; 384 tile entries = 6 KB -> bank 0 is full if
  all 384 slots are used; the layout above leaves the shared area used as budgeted.
- **Palettes (GBC):** 8 BG palettes x 4 colours. Planned: horizon, ground, road/band, marking,
  dashboard text, dashboard yellow, dashboard red, message. The 7-band road colour ladder is **not** a
  static per-tile palette: the band colours move with the road, so the ISR rewrites the few palette-RAM
  entries (via `$FF68/$FF69`) at band boundaries (<= ~21 colour writes/frame [estimate]) and at VBlank for
  the terrain/time tables. Ground/road colours per terrain/time come from the same Atari tables as NES
  (`rd_road_n`, `ZoneColours` logic ported).
- **DMG:** one BGP. Source-index tiles are shared with GBC; **region BGP values** are written by the ISR at
  the horizon/road (line 10) and road/dashboard (line 112) boundaries from day/night/fog/snow tables chosen
  to reproduce the accepted shade maps (e.g. day: horizon index 0 -> shade 1, road index 0 ground -> 2,
  index 1/2 band -> 1, index 3 road -> 3, dashboard shade-encoded tiles with identity BGP). One BGP cannot
  map the same source index to different shades per region (sky vs ground are both index 0), hence the
  region splits; the 7-band ladder collapses to one band shade per time (accepted approximation, listed as
  a playtest question). Dashboard tiles are shade-encoded because the hi-res dashboard has >4 Atari colours.

## 5. GBC vs DMG differences (summary)

| | GBC | DMG |
|---|---|---|
| CPU | double speed (`cpu_fast()`) | single speed |
| BG tiles | 512 (2 banks) | 256 (384 total with sprite-only/shared split) |
| BG palettes | 8 x 4, per-tile attributes | 1 BGP, region changes by ISR; shade-encoded dashboard |
| Sprite palettes | 8 working palettes | 2 OBP; source-index or shade-encoded tiles |
| VRAM | bank 1 attributes; no LCDC bit-4 trick needed | LCDC.4 = 0 tile layout above |
| Maps | BG map + window map | same |
| Frame budget | 35,112 M-cycles/frame (70,224 units / 2) | 17,556 M-cycles/frame (70,224 units / 4) |

Gearboy profiler units: **70,224 per frame at any speed; M-cycles = units/4 (single), units/2 (double)**
(`info/LESSONS.md` "Gearboy testing rules"). `tests/gb/run_emu.ps1 ... -Machine dmg` sets `ForceDMG` with
`--portable`; confirm the mode with `mode_probe.mjs` (boot A `$11` GBC / `$01` DMG).

## 6. Sprites

- 8x16 sprites (LCDC bit 2), 40 OAM, 10 per line. At 1:1 the Atari objects are smaller than on NES:
  player car 16 px wide x 13 tall = **2** 8x16 sprites (16 px); traffic car 8 px wide x 1..11 tall = **1**
  (double-width bands 2); roadside object 8 px wide x 1..16 tall = **1**; clouds 2..7 tall = **1** each.
  Worst line = car 2 + double traffic 2 + roadside 1 + both clouds 2 = **7 <= 10** [measured heights from
  `re_sprites_stats.json`; compile-time check in the OAM builder like NES D22/D36].
- Total OAM [estimate]: car 2, traffic up to 7 bands x 2 = 14, roadside 1, clouds 2, dashboard (2 needles
  as 8x16 pairs/groups, fuel marker, radar light) <= 6 -> **<= 25 of 40**.
- Shapes and colours come from `assets/atari/extracted/sprites/` (`atari_sprite_extract.py`), not redrawn.
  NES sprite sets used 117-118 8x16 tiles at 1.5x with flip dedupe (`src/nes/gen/spr_gen.json`); the GB 1:1
  generator (`tools/gb_sprite_chr.py`) must count: budget DMG **168** sprite tiles (128 exclusive + 40
  shared) / GBC 256+, and fail the build over it. Player car palette, traffic/police, roadside, clouds:
  GBC 8 sprite palettes are enough (NES needed 4); DMG: 2 OBP (encode shade in tiles where needed).
- OAM priority: player + traffic fixed, roadside/clouds drop/flicker if a line exceeds 8 (D22/D36 rules
  carried over); OAM build runs after the logic (one-frame-late scheme D32 may be simplified on GB because
  VBlank/OAM DMA is separate from the line table; decide from measurements).

## 7. Dashboard and messages

- **Dashboard art:** reuse `tools/dash_atari.py`'s Atari renderer (mode-2 chars + PMG, `dash_render_check`
  0 px vs 52 screenshots) and squeeze 2:1 horizontally to 160x32, then quantise to the accepted mockup
  (the mockup already contains this; a generator must produce the same pixels and a host check compares
  it to `shots/gb_mockups/gb_dmg_driving_day.png` / `gb_gbc_driving_day.png` bottom 32 rows).
- **Dynamic units:** digits (timer, mph, miles, fuel/ET) as map-cell/tile updates using a digit tile set or
  sprites; needles at **15 Hz** as sprites (D21; the Atari moves them at 30 Hz); fuel marker and radar light
  as sprites; rpm-box blink as map-cell swap (as NES); low-fuel colours as palette/tile swaps. Values stay
  the carried-over logic (`atari_dials.py`, `dash.s`/M1 units: 3,116 cell planes 0 differ). Budget: the 69
  dashboard tiles in the measured picture include the static frame only; digit/needle tiles are extra
  (sprites preferred; count in M1 against the 40 free DMG tiles).
- **Messages:** the accepted overlay = the **top 8 rows while shown**. On GB this is the **Window layer**:
  window map `$9C00` row 0 = one 20-tile text line (8x8 Atari OS font glyphs, 1bpp -> 2bpp), `WY = 0`,
  `WX = 0` for lines 0..7 and window off below (write `WY = 144` or `LCDC.5 = 0` in the ISR at line 8).
  Glyphs are uploaded per message or kept resident in the 40 free tiles; count unique glyphs in
  `src/nes/gen/snd_msg.s` strings and check the budget (open item). Text/colour: message colour is the
  message palette entry, as in the NES `dash.s` (D29-era rules). Message selection (`msg_select`), beeps
  and message timing come with the logic port (`nes_flow_model.py`, `STAGE7_SOUND_RE.md`).

## 8. Map, standings, name entry, attract, options (after gameplay)

Reuse the NES RE/tools read-only; none of these screens has an accepted GB look yet — each gets host
mockups and a **user acceptance gate** (G-GB1 map, G-GB2 standings/name entry, G-GB3 attract/options).

- **Map screen (M4):** picture = 128x89 at 1:1 (the 2,848 bytes at `$14E0`; same source as
  `tools/nes_map_screen_2x1.py` / `cond_snow_map_ram.bin`), 16-px margins on the 160-px screen; 32-row
  squeezed dashboard as in driving; text/status rows reflowed to 20 columns of the Atari OS font
  (32-column NES texts in `nes_standings_gen.py` / `nes_map_screen.py`); arrow/ring = sprites (Atari player
  bytes `tab_9328`/`tab_91B0`, HPOS `tab_94AD`, top `tab_9516`, 2 px per clock at 1:1); visited crosses and
  flash cycle from `docs/STAGE6_MAP_FLASH_RE.md`, `atari_map_flash*.py`; legs/hazards/miles from
  `tests/data/atari_legs.json` (`atari_legs.py`). Tile count from the 1:1 picture + text (NES used 123 + 78
  + 39 at 2x; GB must count; free DMG tiles are 40 in play, and the map is a separate screen so the road
  sets can be overwritten at screen switch, display off or streamed). Known NES gap not to copy blindly:
  destination-after-leg (Atari `C_after_leg_poke`, one capture only) — resolve from `atari_flow_trace.py`
  or leave as NES.
- **Flow / legs / race end / U.S. Tour / OPTION start hour (M4):** port `nes_flow_model.py` (leg timer,
  arrival, timeout, race end, rank with ET tie, Tour marks, default records) + `atari_flow_trace.py`
  captures + `atari_legs.py`; C module `src/gb/game/flow.c` with the same host-check style
  (`tools/gb_host_flow.py` vs `nes_flow_model.py`). `tod`/start hour (`$75`, `STAGE5_TOD_RE.md`,
  `atari_coverage.py` scenario `tod`?) is the OPTION step; include in M4/M5.
- **Standings + name entry (M4):** records = 4 routes x 10 x 25 bytes (`atari_standings.py`,
  `tests/data/atari_standings.json`), default records from the entry image `$7B00-$7FFF`, rank compare by ET;
  font = Atari OS font (`F:\Emu\Atari800\roms\altirraos-xl.rom` as used by `nes_standings_gen.py`).
  A 17-char name does not fit a 20-column row: new GB layout (two-line records, or 6-px glyphs) -> mockups
  + user gate. Name entry = the NES letter-picker behaviour (`standings.s`/`stctl.s`, `nes_flow_model.py`):
  up/down letter, A next, B delete, START done, date digits; the picker is 20 columns on GB. No saving:
  standings exist for the session (D23).
- **Attract (M5):** the Atari demo/attract gameplay input source from `docs/ATARI_RE_SPEC.md` / the NES
  attract implementation (Stage 8); same logic, same rendering; the attract screen must use the same
  driving screen path (no gameplay-only special case).
- **Options (M5):** starting hour (`SELECT + left/right` on the map per D17), controls mapping (A throttle,
  B brake, up shift, left/right steer, START new game, SELECT standings/route select, A/B yes/no, letter
  picker) — keep D17 exactly; no additional options unless the Atari has them (spec survey).
- **Screens are BG-map/tile-set swaps** of the same 256-row picture: upload the screen's map rows, tiles,
  attributes and palettes at the transition (display off or streamed during VBlank while the dashboard/top
  stays); each screen gets a `tests/gb/*_check.mjs` screenshot/pixel check against its host mockup.

## 9. Game logic port

All logic is C in `src/gb/game/` (conventions and module README live there): plain C, no SDK headers or
graphics, flat static state. **State (`state.h`):** the Atari zero page is one flat array `g_zp[0x100]`
(so `mem[0x5E]` -> `ZP(0x5E)`; the work area `$78-$E5`/`$F5-$FB` keeps its addresses); high-RAM bytes the
logic changes are named globals (`g_hzlo`, `g_hzhi`, `g_BB22`, `g_8F10`, `g_BDB6`, ...). Tables are
generated (`tables_road.c/h`, names `gb_T<addr>`, `python -I tools/gb_tables_gen.py`, never hand-edited).
Host tests compile the same C with `zig cc` into a host binary (`tests/host_gb/*.c`), a Python script
(`tools/gb_host_*.py`) writes binary vectors (real traces + seeded random states), runs it and compares
**byte-exact** to the validated Python model; exit 1 on mismatch. The C↔model check is the primary
correctness evidence; emulator checks only confirm the built ROM wires it up.
**Already ported and host-checked (0 differ, 2026-12-20):** `road.c/h` (curve_step, geometry even/full,
accumulate, markings phase -> `tests/host_gb_road.ps1`, 4,178 trace frames x 4 + random), `speed.c/h`
(speed frame + lateral step + car x -> `host_gb_speed.ps1`, 4,676 frames + random), `collision.c/h`
(decision + skid tick, not the overlap latches -> `host_gb_collision.ps1`, 60,000 states + all 65,536 skid
ticks), `pump.c/h` (fill/entry/beep -> `host_gb_pump.ps1`).

| GB module (`src/gb/game/`) | NES / Atari source (RE) | Python model / trace | Host check |
|---|---|---|---|
| `road.c` (curve, geometry, accumulate, DL/source table, markings, skyline rows, D33 even reuse, D34 LFSR, D16 random) | `src/nes/road_live.s`, `road.c`, `gen/road_*.s`; spec 7 | `tools/road_model.py`, `road_validate.py`; `road_trace_*.json.gz` | `tests/host_gb_road.ps1` + `tools/gb_host_road.py` |
| `speed.c` (speed, throttle/brake, gears, offroad, over-rev) | `src/nes/speed.s`; spec 5a | `tools/atari_speed_model.py`; `re_speed_*.json.gz` | `host_gb_speed` |
| `steer` is in `speed.c` (lateral step, dither, snow/skid/curve push, car x `$3F/$27`) | `_rd_car_x` in `speed.s` | `tools/atari_steer_model.py`, `host_car_x.py`; `re_steer*.json` | `host_gb_speed.ps1` (done) |
| `traffic.c` (traffic/police bands, spawn, projection, radar, roadside attrs) | `src/nes/traffic.s`, sprites sets; spec 5d/5e | `tools/atari_traffic_model.py`; `re_traffic_*.json.gz` | `host_gb_traffic` |
| `roadside.c` + `city.c` (roadside objects, city approach state `$33/$34/$3D`) | `roadside.s`, `city.s` | `tools/atari_sprite_model.py`, `atari_skyline.py`; `re_sprites_*.json.gz`, `re_skyline_*.json*` | `host_gb_sprites` |
| `collision.c` (decision, crash/skid `$A319`/`$A5AD`/`$11`; overlap latches still to port) | `src/nes/coll.s`, `gen/coll_tab.s`; D47 | `tools/atari_collision_model.py`, `nes_coll_ref.py`; `re_coll_*.json.gz` | `host_gb_collision` (decision/skid done) |
| `dials.c` (dial needle steps, fuel, timer, mph, odometer, blink) | `src/nes/dash.s`, M1 units | `tools/atari_dials.py`; `re_dials_drive.json` | `host_gb_dials` |
| `pump.c` (gas station beeps, fill, repair, entry) | `src/nes/pump.s` | `tools/atari_pump_model.py`; `re_pump_*.json` | `host_gb_pump` |
| `flow.c` (leg timer, arrival, timeout, race end, rank, Tour, default records, start hour) | `src/nes/flow.s`, `race.s`, `map.s` | `tools/nes_flow_model.py`, `atari_flow_trace.py`, `atari_legs.py` | `host_gb_flow` |
| `standings.c` (defaults, rank, name entry state) | `src/nes/standings.s`, `stctl.s` | `tools/atari_standings.py`, `nes_standings_gen.py` | `host_gb_standings` |
| `sound_state.c` (virtual POKEY bytes `snd_pk` 8 B, tune/engine/beep state, message select) | `src/nes/snd.s`, `gen/snd_tab.s`, `gen/snd_msg.s` | `tools/atari_sound_model.py`; `re_snd_*.json` | `host_gb_sound_state` |
| `input.c` (pad -> stick/triggers/console keys, G6/D17) | `src/nes/*` pad code | `docs/ATARI_RE_SPEC.md` 3, `host_race.py` | in flow test |

- The render preparation (GB-specific, not in the logic modules): `src/gb/render.c` turns the logic state
  into the 144-entry `{SCY, SCX}` table each frame (per-line slot selection, marking phase, skyline row
  selection, dashboard rows) — host-checked against `road_model` per-line source for the traced frames.
- **Port order:** road/speed/collision/pump are done; next traffic (+ city/skyline/hour), collision overlap
  latches at 1:1 geometry, dashboard logic (timer/distance/fuel/needle targets/odometer/blink), flow
  (standing/picker/Tour/attract/OPTION), sound state. Each ends with its host check, then a Gearboy trace
  confirming the ROM state equals the model.
- **Asm policy:** C first everywhere; profile (units per pass) to find hot loops (road geometry/accumulate,
  table build, converter) then move only those to own sm83 asm functions with the C reference kept.
- **CPU budget:** DMG 17,556 M-cycles/frame total (GBC double 35,112). [estimate] if the Atari logic
  (~12.5k 6502 cycles peak) becomes ~7.3k M-cycles as asm-equivalent, the C version will be 2-4x that;
  the measured C cost per subsystem decides how much asm is needed (section 15 risk 1). Time-dependent
  code uses elapsed ticks (`sys_time`), never one-call-one-frame.

## 10. Sound plan (M6)

- The game keeps the NES virtual-POKEY interface: 8 bytes `snd_pk` = AUDF1, AUDC1 .. AUDF4, AUDC4, updated
  by the logic (`sound_state.c`), exactly as `tools/atari_sound_model.py` and `docs/STAGE7_SOUND_RE.md`
  model; tunes/engine/beeps/messages use the same tables (`tools/atari_sound_gen.py` source tables).
- New **GB converter** (reference model `tools/gb_sound_convert.py`, generated tables `tools/gb_sound_gen.py`):
  POKEY -> GB APU: channel 1 pulse (swap/12.5% duty, frequency `x = 2048 - 131072/f`), channel 2 pulse
  (road/brake/siren/beeps), channel 3 wave (WELCOME bass / triangle voices, 32 4-bit samples written to
  wave RAM), channel 4 noise (off-road, snow, skid, blown, repair; GB 15-bit LFSR short/long modes with
  divisor table; map from 2A03 noise thresholds or directly from POKEY poly periods). Priority/displacement
  rules follow the NES design's channel allocation, adjusted to 4 GB channels (no per-channel length
  quirks of 2A03; GB envelopes/hardware length may replace software holds).
- Reference values: `tests/data/re_snd_*.json` (captures in real play) and the NES renders
  (`tools/nes_sound_render.py`) for spectral distance; verify the converter in C against the model
  (`tests/host_gb_sound.ps1`, copy of `host_sound.py` style) and check what is audible in Gearboy by
  mirroring the converter's output registers in WRAM (Gearboy test) + user listening.
- Includes: engine rpm, throttle/off, road, brake/skid, siren, police, pump beeps/repair, blown, last-hour
  beep, messages (`msg_select`), arrival/timeout tunes (WELCOME/SORRY), name-entry/pick beeps. The NES
  message-line data (`gen/snd_msg.s`) strings are reused for the GB message window.

## 11. Asset pipeline and file layout

Generators (all read extracted assets or traces; never redraw; `python -I`; each has a `check`/stats mode):
- `tools/gb_road_gen.py`: source rows -> `src/gb/gen/road_rows.c/h` (tile patterns, map cells, attributes,
  palette tables), dedupe + row/tile budget JSON, check against `tests/data/road_stats.json`/traces.
- `tools/gb_skyline_gen.py`: per-terrain mesa + per-city skyline row sets and colour tables.
- `tools/gb_sprite_chr.py`: 1:1 sprite tiles from `assets/atari/extracted/sprites/`; budget check.
- `tools/gb_dash_gen.py`: squeezed dashboard from `dash_atari.py` render -> tiles/map/dynamic units; check
  vs accepted mockups' bottom 32 rows.
- `tools/gb_map_gen.py` + `tools/gb_font_gen.py` + `tools/gb_standings_gen.py`: map picture, text rows
  (20-col), OS font glyphs, standings data.
- `tools/gb_sound_gen.py`: converter tables from `atari_sound_model.py`.
- `tools/gb_layout_check.py`: row allocation, 256-row picture, 256/512 tile budgets, per-line window cover,
  message glyph count; run by `build_gbc.ps1 -Gen` and `tests/host_gb_layout.ps1`.
- `tools/gb_host_*.py` + `tests/host_gb_*.ps1`: C-vs-model host checks (section 9).
- `tests/gb/` (adapt River Raid): `gearboy_client.mjs`, `run_emu.ps1`, `mode_probe.mjs`,
  `profile_play.mjs`, `trace_prof.mjs`, `pass_log.mjs`, `sprite_check.mjs`, `gbc_check.mjs`,
  `dmg_check.mjs`, `collect_shots.mjs`, `montage.mjs`, new `frame_check.mjs` (per-line table -> pixels vs
  mockup/model), `screen_check.mjs` (map/standings/message).

```text
road-race/
  build_gbc.ps1                 exists (MBC5 + 8 KB SRAM, -Dmg/-GbcOnly, object dir build/gb_scaffold/obj)
  src/gb/main.c, proto_data.c   rendering prototype (parallel spike); becomes the platform main + generated data
  src/gb/game/                  state.h/.c, road.c, speed.c, collision.c, pump.c, tables_road.c (generated),
                                + to add: traffic.c, roadside.c, city.c, dials.c, flow.c, standings.c,
                                sound_state.c, input.c; README.md = conventions
  src/gb/                       platform/rendering code to add: render.c, isr.s, vram.c, pal.c, sound.c
  src/gb/gen/                   generated (gb_assets.py / gb_tables_gen.py / later generators)
  tools/gb_assets.py, gb_tables_gen.py, gb_host_{road,speed,collision,pump}.py (exist);
                                to add: gb_road_gen.py, gb_skyline_gen.py, gb_sprite_chr.py, gb_dash_gen.py,
                                gb_map_gen.py, gb_font_gen.py, gb_standings_gen.py, gb_sound_gen.py,
                                gb_layout_check.py, gb_sound_convert.py, gb_host_{traffic,dials,flow,sound,...}.py
  tests/host_gb_*.ps1, tests/host_gb/*.c   (road/speed/collision/pump exist; add per module)
  tests/gb/gearboy_client.mjs, mode_probe.mjs, png.mjs (exist); add run_emu.ps1, profile_play.mjs,
                                trace_prof.mjs, pass_log.mjs, sprite_check.mjs, gbc_check.mjs, dmg_check.mjs,
                                frame_check.mjs, collect_shots.mjs, montage.mjs
  docs/GB_GAMEPLAY_MOCKUPS.md, docs/GB_PORT_PLAN.md, docs/GB_* (measurements/mockups as produced)
```

Commands:
```powershell
.\build_gbc.ps1                  # dual ROM -> roms/road_race.gb/.noi/.map; prints free WRAM, budgets
.\build_gbc.ps1 -Gen             # regenerate src/gb/gen first
.\build.ps1                      # NES; compare roms/road_race.nes hash after any shared-file change
.\tests\gb\run_emu.ps1 tests/gb/profile_play.mjs cruise 24 -Rom roms/road_race -Machine gbc
.\tests\gb\run_emu.ps1 tests/gb/dmg_check.mjs 30 -Rom roms/road_race -Machine dmg
.\tests\host_gb_road.ps1         # and host_gb_speed/steer/traffic/coll/dials/pump/flow/sound/layout
python -I tools/gb_layout_check.py
```

## 12. Milestones

Sizes are rough session counts; each milestone ends with build + budget output + host/Gearboy checks and a
user playtest checklist where it is playable.

| # | Goal | Size | Done when |
|---|---|---|---|
| **M0** | Plan accepted; build skeleton `build_gbc.ps1` (in the tree), boot ROM (header `$80`, MBC5, mode detect, `cpu_fast` on GBC), `src/gb/platform` stub, `tests/gb/run_emu.ps1` + `mode_probe` working, NES hash guard, archive step (section 14) | ~1 | ROM boots in Gearboy as GBC and DMG (mode confirmed), build checks green, NES hash unchanged, plan reviewed by user |
| **M1** | **Rendering spike:** `gb_road_gen.py` source picture + `gb_layout_check.py`; per-line ISR + table; static traced playback (road/horizon/dashboard/messages) from a recorded per-line table; GBC palettes/attributes + DMG region BGP; measure ISR cost, write timing, HBlank/mode-3, tile counts, sprite counts in both modes; compare screenshots to accepted mockups | 1-2 | Budgets match section 4 (256 rows, <=256 DMG BG tiles, budgets printed); placeholder/Gearboy screenshots equal the mockup/model pixels on a traced day/night frame in GBC and DMG; DDR measurements recorded in `docs/GB_STAGE0_MEASUREMENTS.md`; go/no-go on the per-line ISR (fallback chosen if needed) |
| **M2** | **Live road core + basic driving:** C port of road geometry/curve/accumulate/table build + speed + steer + car x + markings; host checks 0 mismatches vs models; user playtest straight/curves/brake/steer | 2-3 | Host checks 0 mismatches on the NES traces + fuzz; Gearboy per-frame table equals the model; user playtest passes; profiler units per frame printed (GBC/DMG) with pass rate |
| **M3** | **Driving complete:** traffic/police, roadside, clouds, collisions, fuel/pump/gas station, dials/needles, messages overlay, day/night/weather palettes, skyline city approach; user playtest full legs | 3-4 | All driving host checks 0; Gearboy states equal models; full leg playable to arrival; CPU peaks measured; user checklist passed (driving feature set) |
| **M4** | **Map + flow + standings/name entry + U.S. Tour + OPTION start hour:** screen mockups approved by user (G-GB1/G-GB2), C flow port, map rendering, legs, race end, default standings, picker, start hour (`tod`) | 3-4 | Host flow/standings checks 0; screen pixel checks vs approved mockups; user plays map->leg->arrival->race end->standings->name entry; NES-equivalent behaviour documented (including the destination-after-leg decision) |
| **M5** | **Attract + options + polish:** attract demo input source, console-key behaviour, remaining options, full non-sound regression, pacing/DMG tuning (asm hot loops if profiles demand), `BUGS&FEATS.md` pass | 2-3 | Full game playable start to finish without sound; regression runners green both modes; user playtest checklist; profile peaks within budget |
| **M6** | **Sound:** GB converter + tables, engine/road/brake/siren/police/pump/blown/beeps/messages/tunes; host check vs `atari_sound_model`, WAV/metrics, Gearboy audible checks; final regression + handover, archive | 1-2 | Converter host check 0; audio state/register trace checks; user listens/tests in play; final build checks and full regression green; handover docs |

Gates at M0 (plan), M1 (ISR/colour feasibility), M3 (driving accepted), M4 (screen looks), M6 (sound) are
**internal review gates in this run** (approval prompts disabled, section 1): record evidence in docs and the
handoff playtest checklist instead of stopping to ask the user.

**Progress (2026-12-20, evening):** M0/M1 done: dual GBC+DMG ROM, raster machine, real-data driving renderer
verified pixel-exact on both machines (day/night x message: 4/4 cases each; `docs/GB_STAGE0_MEASUREMENTS.md`).
All game logic is ported to C and host-checked against the validated models/NES asm/Atari captures (0 mismatches):
road, speed (+engine sound), collision decision/skid, pump, traffic/RNG, city/skyline/horizon, steer/view,
dials/distance, message select, sprites at 1:1 (OAM builder, roadside placement, collision latches, wheel state),
flow/race/map/standings/name entry/input, sound state machine + APU apply, and the composite driving frame
(`drive_frame.c`, NES `_rd_frame` order). Non-gameplay screens (map, standings, name entry, route view) are
implemented with the squeezed 4x8 font and verified in Gearboy (GBC 13/13, DMG 5/5) + host checks; dynamic map
markers in progress. Remaining: main-loop integration (state machine, leg start, banks, WRAM, pause overlay,
sprites/sound/screens wiring — `renderer` agent), fast render builder (`perf` agent), Gearboy end-to-end checks,
then final verification/handoff. Performance limit: C builder ~28-30k M-cycles/build + logic ~17k → 24 fps GBC /
12 fps DMG in the demo; plan M5 asm/optimized builder is the priority after integration. Host suites:
`tests/host_gb_*.ps1` (all green; `host_gb_frame` 1,364 vectors 0 mismatches). A WRAM budget issue is flagged:
current `_DATA` 3,224 B of 3,936 B in WRAM_0; flow records (1,000 B) + sprites/sound/etc. need SRAM/WRAM planning.

## 13. Verification strategy

- **Host, C vs Python models:** every logic module on the same traces as the NES host checks
  (`road_trace_*`, `re_speed_*`, `re_steer*`, `re_traffic_*`, `re_sprites_*`, `re_coll_*`, `re_dials*`,
  `re_pump_*`, `re_snd_*`, `atari_flow_s62b`, `atari_standings`) plus seeded random frames; 0 mismatches is
  the acceptance; the NES host scripts (`tools/host_*.py`) show the comparison style and the byte sets
  (e.g. speed 13 bytes, road state/zero page).
- **Host layout checks:** `tools/gb_layout_check.py` checks row allocation, window cover per line over all
  traces, 256-row budget, tile counts vs 256/512, message glyph count, per-frame displayed tiles, sprite
  per-line worst case (compile-time asserts as in NES).
- **Gearboy checks (`tests/gb/`):** `run_emu.ps1` starts its own Gearboy on its own port; `mode_probe.mjs`
  confirms GBC/DMG; `profile_play.mjs`/`trace_prof.mjs`/`pass_log.mjs` for units/peaks (peaks, not
  averages); `frame_check.mjs` compares a scripted trace's per-line table + VRAM/OAM/screenshot pixels with
  the host model/mockup; `sprite_check.mjs` reads OAM vs logic positions; `gbc_check.mjs`/`dmg_check.mjs`
  compare palette/shade/pixel maps with the accepted mockups; `collect_shots.mjs` + `montage.mjs` for
  handover screenshots. Negative controls (wrong tile/row/palette must fail) as in River Raid.
- **Gearboy limits:** it does not model the mode-3 VRAM write lockout/timing exactly; timing conclusions
  (ISR write landing, HBlank fit) are measured there and reasoned for hardware, and real-hardware play is
  the user's; record this in every timing doc.
- **User playtests:** the only gameplay acceptance; `BUGS&FEATS.md` `[~]` until confirmed. Agent emulator
  runs are harnesses, never "gameplay confirmed".
- **Baseline guard:** NES ROM hash, NES regression (host 13/13, Mesen 16/16) rerun after any shared-file or
  `src/platform.h` change; `.\build_gbc.ps1` must fail loudly on ROM size, bank overflow, header, missing
  `.noi`/`.map`, free WRAM, and tile/row budget overflow (read `.map`, the linker does not fail reliably).

## 14. Session end and archive plan

- **When the plan is accepted / GB phase starts:** create `archive/nes/` and move the NES-phase root files
  there (`HANDOFF.md`, `PROGRESS.md`, `PORTING_PLAN.md`, `BUGS&FEATS.md`) and NES-specific docs (e.g.
  `docs/NES_*.md`, `docs/STAGE*.md` as agreed; keep shared ground truth `ATARI_RE_SPEC.md`,
  `atari_disasm_*`, `atari_labels.json`, `docs/GB_GAMEPLAY_MOCKUPS.md`, tools and traces in place), as
  River Raid did with `archive/nes/`. Start fresh root files for the GB phase (`HANDOFF.md` GB state,
  new append-only `PROGRESS.md`, this plan, new `BUGS&FEATS.md` with the `[~]`/`[x]` rules).
- **Every session:** rewrite `HANDOFF.md` (short, current, next step), append one `PROGRESS.md` entry
  without reading the file, do not edit `AGENTS.md` for status. When a phase/screen is finished its
  details move to docs/archive.
- This plan is living: replace [estimate] labels with measured numbers from the spike and each milestone,
  and record decisions in `HANDOFF.md`.

## 15. Risks, measurements needed, open questions

**Results so far (2026-12-20):**
- **Spike (Gearboy):** ISR 46/53 M-cycles avg/max, 112 calls, 0 late; frame CPU 22.2 % GBC double / 44.4 % DMG
  single; VBlank window 813 M-cycles DMG / 1,953 GBC; prototype screenshots pixel-exact in both modes
  (`tests/gb/README.md`). Window/sprites and the real data's VBlank uploads still to measure (renderer).
- **Assets:** exact 256-row source map; accepted-frame unique tiles GBC day **138**, DMG day **167**, GBC/DMG
  night **187** (+ **27** message glyph tiles); horizon raw patterns 17..25 (mesa) / 21..37 (skyline) per set;
  dashboard accepted frames 68/67 tiles but the full variant bank is **564** -> dynamic cells must be rewritten
  in VRAM (or sprites), not kept resident; 37 variable cells (3 two-variable, 1 three-variable = odometer 6,400
  combinations); sprite inventory: 55 traffic slices (GB tiles day/night 23/23, `$9D` 9, `$9F` 8), player car 6,
  cloud 3, roadside 57; reconstruction vs mockups: non-PMG pixels 0 diff, PMG pixels are the remaining diff;
  GBC palette-cell quantisation vs the mockup 72 px day / 4 px night, DMG exact (`docs/GB_ASSETS.md`).
- **Open:** DMG CPU with live logic + sprites + window; message glyphs vs tile budget (27 glyphs fit); skyline
  swap upload cost; city mesa drift gap; GBC band colour palette writes; sprite OAM/colour implementation;
  map/standings/name-entry layouts (internal mockups, user playtest); sound register/apply and sound-state port.

**Measurements the parallel build/rendering spike must provide** (fill in `docs/GB_STAGE0_MEASUREMENTS.md`,
then update this plan):
1. CPU units/frame (Gearboy) in GBC double speed and DMG single speed for: (a) empty loop, (b) VBlank OAM
   DMA + palette, (c) the **full per-line ISR** (SCX+SCY, 112 lines + dashboard) with the table in WRAM,
   (d) the event-driven chain fallback, (e) the C road table build. Report peaks and pass counts.
2. Per-line ISR timing: cycles from HBlank start to the SCX/SCY writes; measured STAT interrupt latency;
   resulting mode-3 lengths/HBlank windows per line with our sprite/fine-SCX load; evidence where a write
   lands (same line vs next line) — glitch screenshots; both modes.
3. Whether SCX/SCY written in mode 2 (LYC trigger) or at the end of HBlank applies to the same or next
   line on hardware/Gearboy; ISR cost vs the 80-dot mode 2.
4. VRAM upload cost: `set_bkg_data` vs direct WRAM-to-VRAM copy for a skyline/mesa swap (~20 rows) and a
   message line; attribute/map row write costs; palette write costs (`$FF68/$FF69`) at band boundaries.
5. Tile counts from the real generator (dedupe, chosen row order) vs the 173/205/211/216 planning numbers,
   and the message-glyph count from `snd_msg` strings vs the 40 free DMG tiles.
6. Sprite tiles/shape counts at 1:1 and worst sprites per line (compile-time check).
7. WRAM map and free bytes; ROM banks used; `.map` window checks; NES hash unchanged.
8. DMG region BGP/colour check against the accepted DMG mockup (pixel comparison) and GBC per-tile
   palette/attribute check against the GBC mockup; what the mockup pixels require that the source-index
   design cannot do (band ladder, 5-colour dashboard).

**Risks / open questions:**
1. **DMG CPU is the main risk.** 17,556 M-cycles/frame total; the per-line ISR (even event-driven) plus
   C logic plus VBlank work may exceed single speed. Mitigations measured in order: tighter asm ISR, event
   chain, more logic in asm, fewer per-line writes (SCX per pair, SCY only on marking changes). 30 Hz
   simplification only if the original allows it and the user accepts (not yet shown). GBC double speed is
   the primary target; DMG support must be proven by measurement, not assumed.
2. **Mode-3/HBlank timing** on real DMG hardware vs Gearboy (Gearboy does not model VRAM lockout; real
   HBlank may be shorter with sprites) — real hardware play is the user's.
3. **Tile budget margin:** worst city 216 of 256 BG tiles (Atlanta day) + dashboard-only-static; message
   glyphs and dynamic dashboard/digit tiles share the remaining 40 on DMG. If the final row order or
   message glyphs exceed it: reduce the message font (subset/re-upload per message), encode dashboard
   digits as sprites, or drop/re-optimise tile groups (no art redraw). GBC has ample tiles (512).
4. **Colour:** DMG one BGP cannot reproduce the mockup's arbitrary per-pixel shade map; region BGP splits
   + shade-encoded dashboard are the proposed approximation, band ladder collapses on DMG. GBC band
   colours need timed palette-RAM writes. User playtest to confirm both.
5. **Drift approximation:** 0.12% of horizon line-frames clamped with 20 horizon rows (option (a)); exact
   drift needs 21 rows (one over). Check in the spike whether option (b) works or the clamp is invisible.
6. **Zero spare picture rows:** the 256-row map is exactly full in the skyline state; any extra row need
   needs a row removed elsewhere (or dynamic content).
7. **No accepted look yet for map/standings/name entry/attract/options** — 20-column reflow decisions and
   user gates M4/M5; the NES map's destination-after-leg gap and un-RE'd pieces may need a trace.
8. **Sound timbre** differs from POKEY/2A03 (GB pulse/noise/wave); converter tables + metrics are
   approximations, user listening decides; tunes with 3 voices + bass must fit 3-4 GB channels.
9. **C performance / SDCC code shape:** keep hot routines simple, check profiler peaks, move only proven
   hot loops to asm (rule: own function + C reference). SDCC local aliasing and ISR rules (`AGENTS.md`)
   apply.
10. **Build/placement:** MBC5 no-RAM header vs cartridge DB; 8 banks first; if >128 KB grows to 16 banks
    (header size code update, still MBC5). Bank 0 fixed code must stay in its window; check `.map` every
    link.
11. **Homebrew hardware:** no real-hardware run in the repo; GB/GBC mode detection (`_cpu`) and double
    speed must be checked on a real GBC and DMG by the user.

## 16. Sources read for this plan

`HANDOFF.md`, `PORTING_PLAN.md`, `docs/GB_GAMEPLAY_MOCKUPS.md`, `docs/ATARI_RE_SPEC.md` (section 7),
`docs/NES_SCREEN_LAYOUT.md`, `docs/NES_RAM_MAP.md`, `docs/CITY_SKYLINES_PER_CITY.md`, `docs/STAGE7_SOUND_DESIGN.md`,
`docs/STAGE6_MAP_2X1_BUILD.md`, `tools/README.md`, `tools/road_model.py`, `tools/spike_a_layout.py`,
`tools/city_skyline.py`, `tools/atari_skyline.py`, `tools/gb_mockups.py`, `tools/nes_map_screen_2x1.py`,
`tools/nes_standings_gen.py`, `tools/atari_standings.py`, `info/LESSONS.md` (Gearboy/performance rules),
River Raid: `build_gbc.ps1`, `AGENTS.md`, `archive/gbc/{GBC_PORT_PLAN,HANDOFF}.md`, `archive/dmg/PLAN_DMG.md`,
`archive/dmg/HANDOFF.md`, `src/gbc/main.c`, `tests/gb/*`; traces in `tests/data/`; assets in
`assets/atari/extracted/` and `shots/gb_mockups/`.
