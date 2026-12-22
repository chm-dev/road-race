# GB/GBC driving-screen asset data (feasibility, generated 2026-12-20)

Scope: gameplay (driving) screen asset data for the accepted look in `docs/GB_GAMEPLAY_MOCKUPS.md`.
Tool: `tools/gb_assets.py` (+ `tools/gb_assets_core.py`); outputs in `assets/gb/`; check report
`assets/gb/check_report.json`; scratch probes in `build/gb_assets/` (git-ignored). Nothing in `src/` or
`tests/` was changed. Generator runs with `python -I tools/gb_assets.py gen`; check with `... check`;
tile budget print `... tiles`; C array emitter `... emit-c` (writes `assets/gb/c/`, never `src/`).

## Geometry and source map

- Accepted GB window = Atari mode-E wide-playfield pixels **p = 16..175** (colour clocks `$30-$CF`):
  Altirra screenshot column `x = 8 + 2p`; 160 px at 1:1. Display rows: **0..9** horizon (Atari beam
  73..82, top 3 horizon lines 70..72 cropped), **10..111** road (beam 83..184), **112..143** dashboard
  (Atari hi-res rows 0..31 sampled at h=0 per clock, 2:1 squeeze).
- 32x32 BG map = 256 x 256 px source picture. Per display line L the kernel writes
  **SCY = source map row r(L)** (8-bit pixel row) and **SCX = w - base[row]** per line; road is not
  vertically scrolling. Runtime computes the Atari window start `w` from the validated road model
  (`tools/road_model.py` geometry/accumulate/DL build) in 1:1 bitmap-pixel coordinates.
- Source row content = linear bitmap pixels `[base, base+256)` of the cleared Atari road bitmap
  (`assets/atari/extracted/road_bitmap_2000_3fff.bin`, markings cleared) or of the set bitmap
  (skyline/mesa copies rebuilt by `tools/atari_skyline.py`); pixels outside the 32768-px bitmap are
  `0` (ground/sky). Lines 101/102 use their natural rows 85/86 (the Atari jump-back reads rows 64/65,
  whose content equals rows 85/86; same choice as `tools/spike_a_layout.py`).

### Row allocation: exactly 256 source rows (0 spare)

| map rows | count | content |
|---|---:|---|
| 0..31 | 32 | dashboard rows 0..31 (4 tile rows, 20 tiles wide; cols 160..255 unused) |
| 32..119 | 88 | road base rows, lines 97..184 |
| 120..207 | 88 | road marking-on variants, lines 97..184 (one centre-line pixel changed to value 1) |
| 208..235 | 28 | road second-window rows, lines 83..96 x {A,B} (14 lines) |
| 236..255 | 20 | horizon pool: 19 set rows + shared blank (mesa uses slots 4..18/blank 0; skyline slots 0..18/blank 19) |
| **total** | **256** | **256 <= 256** |

Road line totals: 102 base lines = 88 (97..184) + 14 lines x 2 rows (83..96); 88 marking variants;
**204 road source rows**. The 14 two-row lines are 83..96 (window-start spans 98..124 px > 96 = 256-160),
confirmed across all traces. Lines 97..184 span <= 95 px, one row each. Row B bases/thresholds in
`assets/gb/road.json` (`row_b_bases`, `row_b_threshold`); e.g. line 83: A base 12765 covers starts
<=12861, B base 12800 covers >12861. Mark pixel columns and `always_on` (line 97 forced on) are in
`road.json` per line. Every traced road window falls inside one of its rows (asserted by the generator).

## Horizon / skyline sets

1:1 circle-row analogue: a set row k holds linear bitmap `[S0 + 192k, +256)`; for line L,
`k0 = floor((w0-S0)/192)`, `d = (w0-S0) - 192k0`, row `k = k0 + (L-70)`, **SCX = d** (0..191);
`k` outside `kmin..kmax` uses the blank row. Phase: mesa if `$34` bit 7 clear or LMS < `$2400`, else
skyline; with skyline active and `$33 != 8`, lines 83..88 are extension horizon lines (same rule).

- **Alignment:** `S0_MESA = 2451` (= normal minimum w0 2453 - 2; d = 2..41 in normal play);
  `S0_SKY = 5304` (= 192*27 + 120; chosen for <=19-row pool and traced skyline d = 53..55).
- **Non-blank rows per set** (`horizon.json`; all fit the 20-row pool, swapped per leg/city):
  - mesa by terrain `$09..$0E`: **15, 11, 12, 10, 15, 10** (worst 15; + blank = 16 <= 20).
  - skyline per city id 0..24: **16, 9, 18, 18, 17, 18, 16, 15, 17, 15, 18, 18, 16, 9, 9, 16, 14, 18,
    13, 9, 17, 12, 16, 9, 17** (worst 18; + blank = 19 <= 20). (City ids follow `atari_legs.json`.)
  These are 1:1 rows of the rebuilt set bitmaps, not the NES 1.5x 512-px circle counts (NES max 21).
- **Validation vs live traces:** every traced horizon/extension line-frame checked against the
  selected source row:
  - day/night/snow/fog/steering/city_skyline: **0 gap line-frames, 0 diffs**.
  - city (mesa drift): **385 gap line-frames, 9737 px diff** (of 3490 non-blank content line-frames,
    11.0 %); single set, right edge wraps for `d > 96` (up to 95 px). This is the 1:1 single-set gap
    (the NES 512-px rows at 1.5x had 18/192 = 9.4 % gap columns; here 96/192 = 50 % of all pan columns,
    but only the traced drift positions above are measured).
  - The traced skyline phase never hits the gap (0 diff); its pan range in real steering play is not
    captured at 1:1 (NES live capture saw no gap in real play; unverified for GB).
  - Exact full-sweep 2-set horizon (rows offset 96, as NES option B) needs 2x rows (mesa worst 30,
    skyline worst 38 content rows) -> **does not fit** with both sets fixed in the 256-row map; only
    single-set option A fits (20-row pool). Options: accept the drift gap, runtime-swap a second
    horizon set into the pool near the gap, or use mid-line X splits; see `horizon.json`.

## GBC and DMG tiles

GBC: 8 BG palettes x 4 RGB555 colours (day/night lists in `assets/gb/palettes.json`, identical to
`shots/gb_mockups/mockup_report.json`); palette selection per 8x8 **source-map cell** (attribute
array 1024 B). DMG: 4 shades; tile bytes carry shade index 0..3 directly (one BG palette maps 0..3);
explicit day/night colour shade maps in `palettes.json` (identical to `tools/gb_mockups.py`).
A source-map tile is 8 consecutive source rows x 8 px, which is **not** the same partition as the
mockup's displayed 8x8 screen tiles when rows are non-contiguous/horizontally scrolled.

Unique 8x8 tile patterns for the two accepted frames (generated source map, all 32x32 cells;
`report.json`):

| frame | unique tiles | limit | regions (dashboard / road base / marking / split / mixed row 29 / horizon) |
|---|---:|---:|---|
| GBC day | **138** | 512 | 69 / 25 / 23 / 8 / 3 / 10 |
| DMG day | **167** | 256 | 69 / 42 / 25 / 15 / 6 / 10 |
| GBC night | **187** | 512 | 68 / 62 / 40 / 4 / 3 / 10 |
| DMG night | **187** | 256 | 68 / 62 / 40 / 4 / 3 / 10 |

Message glyphs add **27** shared 8x8 2bpp tiles (DMG: 167+27 = **194 <= 256**; 187+27 = **214 <= 256**).
Horizon sets swapped at runtime: raw 8x8 bitmap patterns over the pool's 3 tile rows (rows 232..255,
incl. the 4 fixed split-road rows in tile row 29) are **17..25 (mesa)** and **21..37 (skyline)**
(`horizon_tiles.json`; palette/shade-encoded counts per non-day palette set not measured yet).
DMG shared VRAM: 384 8x8 tiles total (256 BG index space + sprites): BG 167/187 + messages 27 +
non-resident sprite set ~89 (all sprite shapes; per-leg subset less) = ~283/303 <= 384; the
dashboard's full variant bank is the pressure (see below).

## Dashboard (squeezed Atari hi-res, 32 rows x 160 px = 4x20 tiles)

- Built from Atari mode-2 chars (`$7000`/`$751A`) + PMG by `tools/dash_atari.py` (`render_parts`),
  sampled `x = 8+2p` (h=0 per clock). Raw render vs day/night screenshots: **0 px**.
- All single-element `dash_g4.Atari` sweep states rendered (needles 37 rpm / 44 mph, fuel 0..42,
  radar, blink, low fuel, 9 digit cells x 10, odometer 4 x 80 strip offsets): **564** distinct raw
  8x8 cell patterns, 80 cells, 43 cells static, 37 cells affected by variables (33 one variable,
  3 two variables, 1 three variables). The full pattern bank needs **564** unique tiles per mode
  (over DMG 256 by **308**, over GBC 512 by 52) if all variants are resident -> **do not keep all
  resident**. The accepted day/night frames need only **68 / 67** unique dashboard tiles (80 cells).
- Four multi-variable cells cannot be enumerated cheaply: cell 24 (blink + rpm0 + rpm1, product 200),
  cell 29 (timer0+timer1, 100), cell 35 (mph1+mph2, 100), cell 70 (odo1+odo2, **6400**) because an
  8-px GB tile holds two 4-px squeezed characters. Options: rewrite the affected 8x8 tiles in CHR-RAM
  on change (the source data gives per-variable variants + the squeezed 4-px glyphs/codes), use
  sprites for needle/fuel/radar/blink, or re-lay out the dashboard (not the accepted look).
- `assets/gb/dashboard.json`: per-cell base pattern + variable variant lists; `dashboard_patterns.bin`
  raw 64-byte patterns; `dash_<mode>_tiles.bin` + `_palid.bin` mode banks; `dash_frame_<time>_<kind>_tiles.bin`
  the 80 cell tiles of the accepted frame. Dashboard tiles generated from data match the accepted
  mockup dashboard rows: **0 px** (all four day/night GBC/DMG).

## Messages

- OS-font (AltirraOS XL `$E0` glyphs) 16-char lines from day RAM `$8CFC/$8D0A`; 14 messages + 2
  attract lines. Used characters **27** -> **27** 8x8 2bpp glyph tiles
  (`message_glyphs.bin`); text at GB x = **16..143** (clock `$40` char start), rows **0..7**.
- `GAS ON RIGHT` glyph mask vs the Atari day message row: **0 px**. Overlay reconstruction matches the
  mockup top 8 rows: **GBC 0 px, DMG 0 px** (colours bg `#4c62da` / text `#005b3c`, Atari bytes
  `$86` / `$B4`; the GBC mockup pastes the raw strip, the DMG mockup its shade map).

## Sprites (inventory only; binary 8x16 tile data / OAM build deferred - second priority)

From `assets/atari/extracted/sprites/` (`shape_page_90..9F`, 55 measured traffic slices, player car,
wheels, cloud, 9x6 roadside shapes): GB 8x16 sprite patterns counted (2bpp, 0 transparent, 1/2 the
two Atari colours; double-width shapes need two OAM sprites): traffic **23 / 23 / 9 / 8** tiles for
day pages `$97/$99/$9B`, night `$91/$93/$95`, `$9D`, `$9F`; player car **6** (2 sprites per car);
cloud **3** (2 or 1 sprite); roadside all types/approaches **57** (54 shapes). `sprites.json`.
Not generated yet: sprite tile binaries, per-state placement/OAM, sprite palettes (GBC 8 sprite
palettes; DMG only 2 sprite palettes x 4 shades, colour 0 transparent). The accepted frames'
remaining full-frame pixel differences are exactly these PMG/sprite pixels (below).

## Reconstruction check (`python -I tools/gb_assets.py check`)

Frame states: day = `shots/atari/survey/drive_cruise_600_ram.bin` (snapshot RAM; per-line **window
table** from its DL/HSCROL/zero page; the snapshot is mid-logic, so 76 lines' band colour registers
were recovered by majority-matching the generated source-row values against the Atari screenshot;
source rows/windows unaffected). Night = `tests/data/road_trace_night.json.gz` frame `night_00000`
(DLI-entry zero page). `proof_{day,night}_lines.json` records each of the 144 lines' source row/SCX.

| check | day | night |
|---|---:|---:|
| playfield vs Atari screenshot, non-PMG pixels (of 17920) | **0** | **0** |
| dashboard raw Atari render vs screenshot (5120 px) | **0** | **0** |
| dashboard generated tiles vs mockup dashboard (all 4 modes) | **0** | **0** |
| mockup quantiser applied to our source RGB (no sprites), non-PMG mismatch GBC / DMG | 8 / 0 | 4 / 0 |
| hardware tile model (source map + SCX/SCY), non-PMG mismatch GBC / DMG | **72** / **0** | **4** / **0** |
| full-frame mismatch vs mockup GBC / DMG (at PMG-covered pixels) | 149 / 149 | 135 / 253 |
| PMG-covered pixels in the model state | 261 | 259 |
| message overlay top 8 rows, GBC / DMG | **0** / **0** | - |

Interpretation: the generated source data reproduces the Atari playfield and squeezed dashboard
exactly; DMG hardware tile rendering is exact outside sprites; GBC hardware rendering differs by
64 px (day) / 0 px (night) beyond the mockup's own quantiser on non-sprite pixels because the mockup
chooses a palette per displayed 8x8 tile while hardware ties palette to 8x8 source-map cells
(horizontal scroll/non-contiguous rows make the partitions differ). The 8/4 non-PMG pixels in the
mockup-quantiser row are tiles that contain sprites (sprite pixels affect the screen-tile palette
choice). The remaining full-frame differences are the sprites not yet rendered from GB sprite data.

## How to run

```
python -I tools/gb_assets.py gen     # ~16 s: assets/gb/*.json, *.bin, manifest.json, report.json
python -I tools/gb_assets.py check   # ~10 s: pixel checks -> assets/gb/check_report.json
python -I tools/gb_assets.py tiles   # budget table
python -I tools/gb_assets.py emit-c  # C arrays -> assets/gb/c/
```

Not done / open: binary GB sprite tiles + OAM placement/palettes; palette/shade-encoded horizon
tile counts for every terrain/city/time; all trace frames' raw tile counts (only the accepted
day/night frames are encoded); full 2-set horizon (does not fit 256 rows); dashboard all-variant
resident bank (does not fit DMG 256). Map/standings/name-entry screens are outside this task.
