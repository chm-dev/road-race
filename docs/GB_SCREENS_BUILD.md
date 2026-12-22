# GB/GBC non-gameplay screens — build and verification notes

Map, final standings, name entry and route view for the Game Boy / Game Boy Color port.
Design and accepted previews: `docs/GB_SCREENS_DESIGN.md`, `shots/gb_screens/`.

This file covers the generated data, the tile/bank budget, the target API and integrated call
path, the host and Gearboy checks, and what is not done.  Code:

| File | What it is |
|---|---|
| `tools/gb_screen_data_gen.py` | the only source of the screen data; writes `screen_data.c/h`, `screen_pat.c`, `screen_dash_data.c/h` and the test-ROM record header; extracts the Atari marker tables/patterns and NES marker colour data |
| `src/gb/gen/screen_data.c/h` | base tables, bank `GB_SCREEN_BANK` (default 2): glyphs, row maps, palettes, map picture tiles GBC+DMG, text tables, map-marker sprite tile bytes |
| `src/gb/gen/screen_dash_data.c/h` | live dashboard model + marker position/colour tables, bank `GB_SCREEN_DASH_BANK` (default 8): 554 GBC tile+palette slots (day/night base cells + every used variable variant), 39 records, 1,355 value entries, masks/shade maps, marker tables |
| `src/gb/gen/screen_pat.c` | precomposed static text tile patterns + per-route/mode load tables, bank `GB_SCREEN_PAT_BANK` (default 7) |
| `src/gb/screens.c/h` | portable composition (no SDK headers): pair tiles, fixed/dynamic cells, prompt rows, static/dynamic screen builders, host snapshot; host-only builders and snapshot are inside `#ifndef __SDCC`; target-facing API declarations |
| `src/gb/screen_dash.c/h` | bank-8 helpers used with the screen data banks mapped: `gb_scr_dash_cell()` (80-cell live dashboard composition for GBC or DMG, day/night) and `gb_scr_markers_build()` (pure marker state -> OAM/palette); no `SWITCH_ROM` |
| `src/gb/screen_plat.c` | GBDK-only target part, bank 0: display-off upload, live dashboard upload, VRAM/palette writes, dirty tracking, queues, VBlank drain, 8x16 OAM/OBJ map markers and flash palettes, leave/restore, caller-bank save/restore |
| `tests/host_gb/host_screens.c`, `tests/host_gb_screens.ps1` | host differential check (tile bytes, map, attributes, marker OAM/palette/OBP0/tile bytes); 86 vectors |
| `tests/gb_screens/` | standalone Gearboy test ROM sources + own runner/client/probe/png (`test_main.c`, `test_stubs.c`, `build_rom.ps1`, `run_emu.ps1`, `screens_check.mjs`); 16-bank MBC5 test ROM |
| `tools/gb_host_screens.py` | independent Python reference composer/pixel renderer, live-dashboard reference from the renderer model, independent marker model, mockup comparison, reference vectors and PNGs |
| `shots/gb_screens/impl/` | 48 Gearboy captures (`gbc_*.png`, `dmg_*.png`) of every tested screen/stage, including the live-dashboard and marker states |
| `build/gb_screens_impl/` | scratch: test ROM/`.noi`/`.map`, vectors, reference PNGs, test cases, reports |

## Layout and data

40 squeezed 4x8 glyph columns, 18 rows of 8 px; one BG tile shows two squeezed cells (a pair).
The glyphs are the 46 flow glyphs (space, A-Z, 0-9, `. - : / ! ? = m d`) plus `,` and `'`
(48 glyphs, 8 bytes each = 384 B).  GBC tiles use colour index 1 = foreground / 0 = background;
inverse cells (name-entry cursor) use 0 = glyph / fill; DMG uses foreground shade on background
shade 3, inverse cells use 3 = glyph / 0 = fill, and the header rule is DIM shade 1 on its bottom
pixel row.  Colours are documented in `src/gb/gen/screen_data.h` (`GB_SCR_COL_*`, `GB_SCR_PAL_*`,
`GB_SCR_MAP_PAL_*`).

* **Map** (`g_flow_screen == 0`): rows 0-2 text (`ET hhh:mm  MPH nnn`, `FROM: ...`, `TO:   ...`),
  row 3 the rank/status line, rows 4-13 the 128x80 Atari map picture at columns 2-17, rows 14-17
  the accepted 32-row squeezed dashboard at columns 0-19.  All background cells are 8x8 BG tiles;
  the destination arrow, start ring and visited-city crosses are dynamic 8x16 OAM sprites (below).
  * Map picture: 160 cells -> **108 unique tiles** (GBC patterns from the design picture, DMG
    patterns precomputed with the design shade map sea 2 / land 1 / road 3 / crosses 0).
  * **Dashboard (live, 80 dedicated cells, ids 109..188)**: the renderer's dashboard model is
    copied/generated into `screen_dash_data` (bank 8): **554 unique GBC tile+palette slots**
    (day/night base cells plus every used variable variant), **39 variable records**, **1,355
    value->slot entries**, **48 mask bytes** and **3 multi-variable cells (29, 35, 70)**; cell 24
    has no variable record and stays at its theme base cell.  The item at the map entry is
    composed from `g_dash_vals` (the 19 `GB_DASH_*` bytes, in renderer order) and
    `g_render_theme` (day/night): no record -> theme base cell; one record -> the value's
    variant tile + palette (value clamped to count-1); multi-variable cell -> theme base cell
    with each variable's masked variant pixels overlaid, keeping the base palette.  The renderer's
    night fallback for cell 70 (no base pattern id in the variant bank) is preserved.  DMG tiles
    are derived at map enter from the GBC tile + one of the three palette shade maps.  Output GBC
    palettes are the renderer dashboard palette indices 0..2 mapped to map palettes 3..5.
    The values are those of the last driving frame; the map screen does not refresh the dashboard
    while it is up (see "Not done / open items").
  * Static text/fixed tiles are numbers 189..233 in map order: row 0 pairs 0..8 (9),
    row 1 pairs 0..9 (10), row 2 pairs 0..9 (10), row 3 pairs 2..17 (16) = 45 text pair tiles.
    Ids: blank 0, picture 1..108, dashboard 109..188, text 189..233 (**max BG id 233 <= 255**).
    The 45 text tiles are recomposed from the flow state at upload and refreshed incrementally
    (`g_flow_tx_dirty`).
  * **Dynamic map markers** (GB OAM slots 0..39; the NES 33..57/60/62 slots do not exist on the
    GB): visited-city crosses are OAM 0..24 (city 0..24), the destination arrow is OAM 25 and the
    start ring is OAM 26; all other OAM entries are hidden (all zero; OAM Y=0 is above the screen).
    They are drawn as three 8x16 OBJ objects (top tile 234 = arrow, 236 = ring, 238 = cross; OAM
    byte = top tile, bit 0 ignored by 8x16 mode) whose six 8x8 tiles live at GB tile slots
    234..239, the free slots above the screen's maximum BG id 233.  On GBC they are in VRAM bank 0
    with OAM attr 0 (attr bit 3 = 0 selects bank 0; OBJ palette 0), on DMG the same tile bytes are
    at `$8000` hardware slots 234..239 and attr 0 selects OBP0.  **DMG overlap:** hardware slots
    234..239 overlap the driving shared sprite slot range 182..235 at slots 234 and 235 (236..239
    are above it).  The renderer re-uploads its driving sprite set at leg start after leaving the
    map, restoring those shared slots; it also re-uploads its GBC OBJ palettes / DMG OBP0 if
    needed.  `screen_plat.c` sets `LCDC.OBJON|OBJ16` when it turns the display on, and
    `markers_apply()` writes the 40-entry GBDK `shadow_OAM` plus GBC OBJ palette 0 / DMG OBP0
    during the per-frame map function; it hides all 40 entries on the standings screens and in
    `gb_screen_leave()`.  The marker builder and its position/colour tables live with the
    dashboard in bank `GB_SCREEN_DASH_BANK`; `markers_apply()` switches to that bank and restores
    the caller's bank afterwards.
    * **Integrated-build OAM note (tree state at this doc update):** the integrated game boot sets
      GBDK's OAM DMA source to `g_spr_oam` ($CE00), while the screen code still writes
      `shadow_OAM` ($C000) and the screen VBlank path does not change the DMA base.  The standalone
      test ROM uses GBDK's default `shadow_OAM` DMA.  For map markers to be visible in the
      integrated game, the renderer integration must point OAM DMA at the screen OAM shadow while
      a screen is active (or the screen code must write the active source); that is an integration
      item outside this frozen screens code.
    * **Bank-safety note:** the integrated game loop runs in bank 14.  The screen public entries
      save/restore `CURRENT_BANK` around their `SWITCH_ROM` calls (the nested upload helper has its
      own saved bank), so they return with the caller's bank still mapped.  The integrated game
      main reaches the fixed-bank screen code through the banked `gb_plat_scr_*` wrappers in
      `gb_platform.c`; the standalone test main calls the screen APIs directly.
    * **Positions** are the Atari PMG geometry at 1:1 pixels, not the NES 2:1 horizontal scaling:
      destination arrow pattern tab_9328 (5 rows), start-ring pattern tab_91B0 (7 rows), city
      page table tab_9516 and city HPOS table tab_94AD.  For city c: source picture cross centre
      `px = HPOS[c] - 56`, `py = tab_9516[c] - 90` (the map picture is 128x89 at picture origin
      x=16, y=32).  The squeezed picture shows source row `sy = min(88, (dy*89)//80)` at
      destination row `dy` (nearest-row 0.9 scaling); the marker vertical position uses the exact
      destination row whose sampled source row is `py` when that row is sampled, otherwise the
      nearest row `(py*80 + 44) // 89`.  Then OAM X/Y (`screen = OAM - 8`, `screen = OAM - 16`)
      are:
      arrow `(HPOS-40, 49+dy)`, ring `(HPOS-36, 45+dy)`, cross `(HPOS-33, 47+dy)`.  The arrow is
      the 5-row pattern at picture left `px-8`, top `dy+1`; the ring is the 7-row pattern at left
      `px-4`, top `dy-3`; the visited cross is the 3x3 plus at left `px-1`, top `dy-1` (the same
      pixel rows as the Atari markers; vertical position follows the squeezed picture row, marker
      shapes stay 1:1).  A bottom-most destination may overhang the dashboard by one pixel row.
      Invalid/unpositioned cities (city 26; `dto`/`dfrom` outside 0..26) are hidden.  The
      destination arrow is also hidden when `g_flow_status_idx == 6` (race completed, NES `$C6 =
      $FF`); the ring and visited crosses remain.  The marker builder is a pure function of
      `g_flow_dfrom_city`, `g_flow_dto_city`, `g_flow_visited[]`, `g_flow_status_idx` and
      `ZP(0x02)` and is called every map frame, so any flow change is picked up even without
      `g_flow_tx_dirty` (the dirty flag still restarts the text tile refresh).
    * **Baked crosses**: the NES 2x1 colour picture has the cl_map visited crosses (Los Angeles
      city 12 and Albuquerque city 14) baked in ROAD grey.  The generator masks those nine pixels
      to the ordinary white-cross palette index in the 128x80 map picture; the runtime visited
      crosses are the dynamic sprites, so every route/leg shows the correct FROM/TO/visited
      markers.  The accepted static mockup comparison previews with the dynamic markers disabled
      and these nine pixels un-masked (the mockups predate the dynamic markers) — the runtime
      reference included in the Gearboy checks uses the masked base plus sprites.
    * **Flash/cross colours**: the NES `map_flash` phases are driven by the platform frame counter
      `ZP(0x02)`: arrow lit when `(frame & 4) == 0` (4 frames lit / 4 dim, period 8), ring lit when
      `(frame & 8) == 0` (8/8, period 16; the two lock into a 16-frame cycle like the NES), and
      the visited-cross colour index `(frame >> 1) & 0x7F` from the 128-entry NES `map_cross_tab`
      (2 frames per step, 256-frame period).  GBC OBJ palette 0 entry 1/2/3 = arrow/ring/cross
      colours; the arrow/ring lit/dim words and the 128 cross words are the NES mapscreen marker
      colours (`MAP_ARROW_LIT` $28, `MAP_ARROW_DIM` $08, `MAP_RING_LIT` $35, `MAP_RING_DIM` $07;
      `map_cross_tab` entries) converted from the NES palette RGB (`tests/data/palette_map.json`)
      to RGB555.  DMG uses OBP0 with index 1/2/3 = arrow/ring/cross, each phase mapped from the NES
      RGB to the nearest accepted DMG shade (0 lightest .. 3 darkest); lit arrow/ring map to shade
      0, their dim phases to shade 3, and the cross cycle steps through shades.  The GBC/DMG
      palettes are rewritten in the per-frame map function.
* **Standings / name entry / route view** (`g_flow_screen` 1 and 2): the NES layout-B rows at
  the same 18-row layout, squeezed to 40 columns/pairs.  Structure: title (row 0), field line
  `FIELD 0    YOUR TIME - hhh:mm` (row 1; ET pair tiles ids 1..3), route name (row 2), header
  `NAME`/`MPH`/`TIME` (row 3 with the rule on the title row), ten record rows (rows 4-13),
  date row (row 14, entry/final when `$AE < 10`), prompt rows 15..17.  Rows 15/16 are
  `PRESS START TO EXIT` / `CONGRATULATIONS` / `TYPE IN NAME AND DATE` / hints or the route-view
  `RACE 1`/`RACE 2` prompts depending on the state; row 17 is the ANY prompt.
  * Tile ids: blank 0; **22 fixed dynamic pair tiles** ids 1..22 (0..2 field ET, 3..18 player
    row, 19..21 date field); **static text tiles** ids 23..23+count-1.  Counts:
    GBC route 1..4 = 164, 162, 163, 156; DMG = 178, 175, 179, 169.  Max count 179 ->
    ids 23..201 (**<= 255**).  The count/ids are local to the shown route/mode; the static
    patterns come from the per-mode deduplicated union (GBC 216 patterns, DMG 241) through
    `gb_scr_stat_load[route-1][mode][i]`.
  * `gb_scr_shared_rows` / `gb_scr_route_rows` are 20-byte pair rows of 1-based local static tile
    indices (0 = blank), so target/upload code does no runtime key search.  The 22 fixed tiles
    are recomposed when the flow changes the picker/cursor/date/player row.

### Tile / RAM / bank budget

| Item | Count | Notes |
|---|---|---|
| Glyph source | 48 x 8 B = 384 B | 0x40-nibble squeezed glyphs; not loaded as tiles |
| Map picture tiles | 108 (GBC+DMG) | 108 x 16 B each mode in the base bank |
| Dashboard output cells | 80 dedicated tile ids | ids 109..188; composed once at map enter from the renderer model, not a static tile list |
| Dashboard model data | 554 GBC tile+palette slots | day/night base cells + every used variant; 8,864 B GBC tiles + 554 B palette bytes; DMG derived at map enter from 3 shade maps; bank 8 with the dashboard/marker code |
| Dashboard records | 39 records, 1,355 value entries, 48 mask bytes | 3 multi-variable cells (29/35/70); cell 24 has no record and stays base; base-slot, record-start, count/offset, mask and shade tables in bank 8 |
| Marker model tables | 546 B | six 27-entry position tables + 128-entry RGB555 and DMG cross colour tables; in bank 8 with the marker builder |
| Standings static tiles | max 179 | precomposed patterns: 216 GBC + 241 DMG, 3456 + 3856 B |
| Static load tables | 4 routes x 2 modes x 179 B | 1432 B, in `screen_pat.c` |
| Map screen BG tile ids | 0..233 | 234 of 256 BG tiles |
| Map marker sprite tiles | 234..239 | 6 tiles (3 x 8x16: top ids arrow 234 / ring 236 / cross 238); free above max BG id 233; DMG slots 234/235 overlap driving shared sprite slots 182..235 |
| Standings tile ids | 0..201 | 202 of 256 BG tiles |
| Sprites/OAM | **27 OAM entries** (0..24 crosses, 25 arrow, 26 ring) | other 13 entries hidden; 0 OAM entries before the marker work |

ROM data, final linked layout at the freeze (integrated 16-bank dual MBC5+RAM scratch link and the
standalone 16-bank test ROM):

* `screen_data.c` -> `_CODE_2`: **8,490 bytes** in the final test map (base data; the dashboard
  model and marker position/colour tables moved to bank 8).  The integrated build uses bank 2
  11,178 B, **5,206 B free** (the renderer's bank-2 data plus screen_data).
* `screen_pat.c` -> `_CODE_7`: **8,744 bytes**.  Integrated bank 7 uses 11,775 B, **4,609 B free**.
* `screen_dash_data.c` + `screen_dash.c` -> `_CODE_8`: **15,420 bytes**, **964 B free** (generated
  dashboard/marker model + banked composition and marker code).
* Bank 0 final: **15,412 B used, 460 B free** in the 16-bank integrated scratch link.  The screens'
  own target code is **`screens.c` 7,822 B (`_CODE` 0x1E8E)** + **`screen_plat.c` 3,304 B (`_CODE`
  0x0CE8)** = **11,126 B**, 506 B smaller than the pre-dashboard 8,687 + 2,945 baseline.  The
  host-only `gb_screen_build_static()` and snapshot code in `screens.c` is compiled out on the
  target (`#ifndef __SDCC`).  The bank-0 margin is thin; the screens code is frozen.
* The standalone test ROM and the integrated build are 16 banks (256 KiB, MBC5+RAM, dual header
  `$80`).  Generator bank constants: `SCREEN_BANK = 2`, `SCREEN_PAT_BANK = 7`,
  `SCREEN_DASH_BANK = 8`; `#pragma bank` takes literals (`src/gb/screen_dash.c` also has literal 8)
  and must stay in sync with the `GB_SCREEN_*_BANK` macros when moved.
* BG usage is map `$9800`, tiles in the renderer's layout (`$8000` unsigned on GBC, signed
  `$9000/$8800` on DMG), no window (`WX=7`).  Attributes (GBC) are written in VRAM bank 1
  (`VBK_REG`).  The map screen additionally uses 8x16 OBJ (`LCDC.OBJON|OBJ16`) with marker tiles at
  GBC VRAM bank 0 slots 234..239 / DMG `$8000` hardware slots 234..239 (OAM attr bit 3 = 0, OBJ
  palette 0 / OBP0); standings screens enable the same OBJ mode with all 40 entries hidden.

### Upload (display off)

Every screen entry first waits for VBlank (`wait_vbl_done`), turns the display off with
`gb_plat_set_lcdc(cgb, 0)`, disables STAT mode 0 and sets interrupts to VBL only, then:

1. clears the visible 18x20 BG map cells and (GBC) attributes to 0 (the builders report only
   non-blank cells);
2. copies static tiles directly to VRAM with byte copies — the map picture (GBC or DMG) and the
   six marker sprite tiles (slots 234..239), or the route/mode static standings tiles from the
   pattern bank via the load table.  There is no static dashboard copy;
3. **map dashboard**: switches to `GB_SCREEN_DASH_BANK` and, for each of the 80 cells, calls
   `gb_scr_dash_cell(cgb, g_render_theme & 1, g_dash_vals.v, cell, pat, &pal)` (bank-8 composition
   from the generated renderer model), writes the 16-byte tile to VRAM tile slot `109 + cell`,
   and writes the BG cell + GBC attribute (screen palette `3 + pal`; 0 on DMG) into rows 14..17;
   switches back to the base bank.  This is done only at `gb_screen_map_enter()`; values are the
   last driving-frame values;
4. calls `gb_screen_build()` for the dynamic part (blank tile, fixed/ET/player/date tiles, the 45
   map text tiles and the BG map cells for rows 0..13 with GBC attributes; the standings builder);
5. loads the 7 map or 6 standings GBC palettes (DMG sets `BGP = 0xE4`); for the map,
   `markers_apply()` switches to bank 8, calls `gb_scr_markers_build()`, restores the caller bank,
   and writes the GBC OBJ palette 0 / DMG OBP0 and `shadow_OAM` (for the standings it hides all 40
   OAM entries); clears `g_flow_map_req`/`g_flow_tx_dirty` (map) or
   `g_stand_dirty`/`g_flow_map_req` (stand), turns the display back on (`SCX=SCY=0`, `WX=7`,
   `LCDC |= OBJON|OBJ16`), VBL only.

The map picture, marker sprite tiles and text are screen-only sets; the live dashboard is a
snapshot of the renderer-derived model at map enter, not a copy of the renderer's current VRAM and
not a static accepted tile list.  No screen tile set changes while a screen is up except the small
dynamic text/prompt queues below.  On return to driving `gb_screen_leave()` calls
`gb_plat_boot(cgb, g_render_theme & 1)` to restore the driving tiles/map/attributes/palettes.

## Target API and call order

Declarations are in `src/gb/screens.h`; the implementation is `src/gb/screen_plat.c`.

```c
gb_screen_map_enter();     // upload map screen, wait VBlank, display off -> on
gb_screen_map_frame();     // every main-loop frame while the map is shown
gb_screen_stand_enter();   // upload final standings / name entry / route view
gb_screen_stand_frame();   // every main-loop frame while g_flow_screen is 1 or 2
gb_screen_vblank();        // from the VBlank ISR while gb_screen_active()
gb_screen_leave();         // restore the driving screen through the renderer platform API
gb_screen_active();        // 1 = a non-driving screen owns the display
```

* `gb_screen_map_enter()`: saves the caller's `CURRENT_BANK`, sets the active flag, resets the
  tile/prompt queues, turns display off (after waiting VBlank), uploads the map screen (picture,
  live dashboard composed from `g_dash_vals` + `g_render_theme`, 45 text tiles, marker tiles),
  loads the map palettes, builds the initial marker OAM + OBJ palette/OBP0 (via the bank-8 marker
  builder), clears `g_flow_map_req` and `g_flow_tx_dirty`, marks the map text refresh complete
  (the upload built all 45 tiles), turns display on with OBJ enabled and restores the caller's
  bank.  It is safe to call while another screen is active (map -> standings/route view): it
  re-enters the same display-off path.  The dashboard is composed **once here**; its values are
  the last driving-frame values and are not refreshed by the map frames.
* `gb_screen_map_frame()`: saves/restores `CURRENT_BANK`; first re-asserts
  `LCDC.OBJON|OBJ16` every frame because the integrated map path calls `gb_plat_obj(0)` before the
  screen frame (the display-on path alone would be turned off again).  Then rebuilds all 40
  `shadow_OAM` entries and the marker colours (GBC OBJ palette 0 words / DMG OBP0) from the current
  flow state and `ZP(0x02)` through the bank-8 marker builder; this is independent of
  `g_flow_tx_dirty`.  If `g_flow_tx_dirty` is set, it clears it and restarts the 45-tile text
  refresh (3 tiles per frame, composed with the base bank mapped; VBlank writes them).  Marker
  positions/crosses/arrow refresh on the next frame even if the text refresh is still in progress.
  The map frames do no dashboard work and add no dashboard VBlank path.  (In the Gearboy DMG
  standalone test at single speed, the full 45-text-tile refresh took more than 30 frames after a
  change; the remaining diff at 30 frames was the status-line text row, while the marker state was
  already correct.  The marker stages therefore use 90 frames.)
* `gb_screen_stand_enter()`: uploads (static tiles copied from the pattern bank, dynamic part via
  `gb_screen_build`), loads the standings palettes, clears `g_stand_dirty` and `g_flow_map_req`,
  snapshots the phase/cursor/glyph/blink and the current prompt variants (rows 15..17), turns
  display on.
* `gb_screen_stand_frame()`: compares `g_stand_dirty`, `g_stand_phase`, `g_stand_cur`,
  `g_stand_ch` and the cursor blink bit `(ZP(0x02) & 8) == 0`; marks the fixed tiles that changed
  (all 22 on dirty/phase change, the affected player/date pair on cursor/glyph/blink change) and
  clears `g_stand_dirty`.  It then runs the prompt handshake: while `g_flow_screen == 1` and
  `ZP(0xAE) < 10`:
    - phase 1: queue row 17 = `PRESS START TO EXIT` (ANY) and call `gb_stand_prompt_drawn()`
      (flow advances 1 -> 2);
    - phase 2: queue rows 15/16 = `CONGRATULATIONS` / `TYPE IN NAME AND DATE` and call
      `gb_stand_prompt_drawn()` again (flow advances 2 -> 3).
    The row jobs are staged one at a time into a 20-cell RAM row while the tile queue is idle and
    written by `gb_screen_vblank()`; the handshake callbacks happen after the jobs are queued, so
    the rows become visible over the following frames.  `gb_scr_prompt_row()` produces the 20
    map ids and GBC palette attributes from the generated shared row maps (no key lookups).
* `gb_screen_vblank()`: drains up to 3 queued tile patterns, then writes a staged prompt row
  (20 map bytes and, on GBC, 20 attributes via `VBK_REG`).  It does **not** touch OAM; the OAM
  transfer is GBDK's VBlank DMA from whatever source the integration has configured (standalone
  test ROM: default `shadow_OAM`; integrated boot: `g_spr_oam` — see the integration note above).
  It only touches VRAM; no banked function calls.  Call it from the VBlank handler while
  `gb_screen_active()` and return without running the driving-ISR actions.
* `gb_screen_leave()`: waits VBlank, display off, clears STAT mode 0, deactivates/resets queues,
  hides all 40 `shadow_OAM` entries, calls the renderer platform API `gb_plat_boot(cgb,
  g_render_theme & 1)` to restore the driving tiles/map/attributes/palettes, restores `SCX/SCY`
  from `gb_render_bank(g_active_bank)`, turns the display back on with `LCDC |= OBJON|OBJ16`
  (the driving sprite mode), re-arms `STAT_REG = STATF_MODE00` and `set_interrupts(VBL_IFLAG |
  LCD_IFLAG)`.  Renderer API needed and used: `gb_plat_set_lcdc`, `gb_plat_boot`, `gb_render_bank`,
  `g_active_bank`, `g_render_theme`, `g_render_cgb` (all already exported by the renderer
  platform) plus the flow callback `gb_stand_prompt_drawn()`.  The driving sprites builder rewrites
  all 40 OAM entries when the leg resumes; the renderer also re-uploads the driving sprite tiles at
  leg start (restoring the DMG shared slots 234/235 used by the marker tiles) and re-uploads its
  GBC OBJ palettes / DMG OBP0 if they are not written every driving VBlank.

### Integration contract (implemented in the frozen tree; renderer/flow-owned)

The integrated build reaches the screen API through the banked wrappers in `src/gb/gb_platform.c`
(`gb_plat_scr_map_enter`, `gb_plat_scr_map_frame`, `gb_plat_scr_stand_enter`,
`gb_plat_scr_stand_frame`, `gb_plat_scr_leave`, `gb_plat_scr_active`, `gb_plat_scr_vblank`; all
`GB_BANKED`, fixed bank 0).  `gb_game_main.c` (bank 14) calls these wrappers on the map path; the
VBlank work in `gb_vblank.c` (bank 14, `gb_vbl_work()`) calls `gb_plat_scr_active()` and, while a
screen is active, calls `gb_plat_scr_vblank()` and returns before the driving bank-publish,
window/scroll/STAT, GBC-event, dashboard-drain and sprite-palette VBlank actions.  The standalone
test ROM bypasses the wrappers and calls the public screen API directly from its fixed-bank test
main; its stubs mirror the banked prototypes (`gb_plat_set_lcdc`, `gb_plat_boot` and
`gb_stand_prompt_drawn` are `GB_BANKED` in `tests/gb_screens/test_stubs.c`).

* **Bank safety:** fixed-bank `screen_plat.c` switches banks frequently.  Public entries save and
  restore `CURRENT_BANK`; `screen_upload()` has its own saved-bank slot for its nested switches;
  `markers_apply()` saves/restores around the bank-8 marker builder.  This keeps the caller's bank
  mapped on return, including when the banked game code calls through the fixed-bank wrappers, and
  keeps every `SWITCH_ROM` user in bank 0.
* **Main loop:** on `g_flow_map_req` the game main calls `gb_plat_scr_map_enter()` (map,
  `g_flow_screen == 0`) or `gb_plat_scr_stand_enter()`; every pending map frame it calls
  `gb_plat_scr_map_frame()` / `gb_plat_scr_stand_frame()` while active; when `g_map_pend` falls it
  calls `gb_plat_scr_leave()` before the driving path.  The map path calls `gb_plat_obj(0)` before
  the screen frame, which is why `gb_screen_map_frame()` re-asserts `LCDC.OBJON|OBJ16` every frame.
  `g_flow_map_req`, `g_flow_tx_dirty`, `g_stand_dirty` and the leg/reset flags retain their flow
  meanings; the enter/frame functions still clear the flags they consume.
* **OAM/OBJ:** markers are 8x16 OBJ objects in OAM slots 0..24 (visited crosses), 25 (arrow) and 26
  (ring), with the other 13 entries zero.  `screen_plat.c` writes GBDK's `shadow_OAM` and GBC OBJ
  palette 0 / DMG OBP0.  The standalone test ROM uses the default GBDK DMA source (`shadow_OAM`);
  the integrated boot points OAM DMA at `g_spr_oam` ($CE00) and the current screen VBlank path does
  not switch the source back — see the OAM note above (integration item).  Marker tile data is
  copied from the base bank to GBC VRAM bank 0 slots 234..239 / DMG `$8000` hardware slots 234..239;
  DMG slots 234/235 overlap the driving shared sprite range 182..235, and the renderer's leg-start
  sprite upload after `gb_screen_leave()` restores them.  The renderer re-uploads its GBC OBJ
  palettes / DMG OBP0 as needed.
* **Build sources:** the integrated default source list in `build_gbc.ps1` includes
  `src/gb/screens.c`, `src/gb/screen_plat.c`, `src/gb/screen_dash.c`,
  `src/gb/gen/screen_data.c`, `src/gb/gen/screen_pat.c` and
  `src/gb/gen/screen_dash_data.c`; it links 16 banks (MBC5+RAM, dual header `$80`).  The renderer,
  main and build scripts remain renderer/flow-owned; the screens agent did not edit them.

Runtime memory: the screen module's static state is small and fixed (tile queue 3 x 16 B + ids,
staged 20-cell prompt row + 20 GBC attributes, fixed-tile masks, job ring, scalar state — roughly
120 bytes of WRAM); it uses no heap/stack buffers beyond small locals.  The test ROM's `_DATA`
(521 B) includes all flow stubs and test hooks.

## Verification

### 1. Host check (Python reference vs C)

```
python -I -B tools/gb_screen_data_gen.py        # regenerate data + budget stats
.\tests\host_gb_screens.ps1                     # = python -I -B tools/gb_host_screens.py
```

The Python reference composes every tile/map/attribute independently from the generated data and
the flow defaults and renders the full 160x144 pixels.  The live map dashboard is composed by a
separate reference path from the renderer's own dashboard model (`G.dash_render()`: base cells,
39 variable records, 1,355 value entries, multi-variable masks and renderer composition rules),
not from the compact generated `screen_dash_data` tables.  It also models the dynamic map markers
independently of the C/generated marker arrays: it derives the OAM entries/tile ids from the Atari
tables (`tools/nes_map_screen.py`), the arrow/ring/cross patterns, and the marker colours from the
NES palette RGB + `map_cross_tab`.  The C check
(`tests/host_gb/host_screens.c`, built with `zig cc -std=c99 -O2` from `host_screens.c +
screens.c + screen_dash.c + screen_data.c + screen_pat.c + screen_dash_data.c`) compares the
complete 256x16 tile bytes, the 1024-byte BG map and the 1024-byte GBC attribute map plus the
marker state (40 OAM entries, GBC OBJ palette 0 words, DMG OBP0 byte, marker sprite tile bytes)
for **86 flow-defined states** (GBC and DMG): map, standings list/entry, route view,
condition/status lines, rank/place cases, 2/5-digit ET/MPH, tour 5-digit miles,
punctuation/full-name entry, failed-field cases, default tables for all 4 routes, dynamic state
cases, marker states (leg 0, arrow/ring phases 4/8/12, the high cross-cycle phase 254, all 25
cities visited, several visited crosses with new FROM/TO, race-completed arrow hidden, invalid
destination, empty visited mask), and the **7 live-dashboard scenarios × GBC/DMG** (`fuel_low`,
`radar_blink`, `needles`, `digits`, `odo`, `night`, `night_odo`).  The vector state is 128 bytes:
the original flow state plus byte 108 `g_render_theme` and bytes 109..127 `g_dash_vals`.

Result of the final run: **86 vectors, tile 0, map 0, attr 0, OAM 0, OBJ palette 0, OBP0 0,
marker tile 0 mismatches**.

Mockup comparison (same run, reference pixels vs `shots/gb_screens/*.png`):

| Preview case | Pixels differing | Note |
|---|---|---|
| `map_mockup_gbc` | 0 | exact |
| `list_mockup_gbc`, `list_mockup_dmg` | 0 | exact with preview overrides (below) |
| `entry_mockup_gbc`, `entry_rank1_mockup_gbc`, `route_mockup_gbc`, `tour_mockup_gbc` | 0 | exact with preview overrides |
| `map_mockup_dmg` vs mockup | 4200 | only rows 112..143 (dashboard); see below |
| `map_mockup_dmg` dashboard vs `shots/gb_mockups/gb_dmg_driving_day.png` | 0 | runtime uses the accepted DMG dashboard |
| runtime `list` state vs `gb_standings_gbc.png` | 1285 | expected: flow insert shift + row 17 ANY (previews use the overrides) |

Documented preview/semantic differences (all in `build/gb_screens_impl/mockup_compare.json`):

* **Dynamic map markers in the static mockups**: the accepted `gb_map_gbc.png` / `gb_map_dmg.png` mockups predate
  the dynamic marker work.  The mockup comparison therefore renders the map base with the marker
  sprites disabled and restores the nine baked NES cl_map visited-cross pixels (LA and
  Albuquerque, which the runtime data masks to white); the table's zero-diff map mockup case is
  this static-preview comparison.  The runtime reference PNGs used by the Gearboy check include
  the dynamic markers.

* **DMG map mockup dashboard**: the GB screens mockup tool pasted the GBC dashboard and converted
  the whole image with the design `to_dmg()` mapping, which has no entry for most dashboard
  colours and therefore falls back to shade 2.  The runtime composes the live dashboard at map
  enter; with the accepted mockup values (`DASH_DAY_MOCKUP` in `tools/gb_host_screens.py`) it
  reproduces the accepted day dashboard (and the derived DMG form is verified 0 px against
  `shots/gb_mockups/gb_dmg_driving_day.png`, rows 112..143).  The 4200 px are entirely in that
  dashboard band.  The accepted night dashboard is likewise reproduced by the derived
  `DASH_NIGHT_MOCKUP` value set; the Gearboy night cases use it.
* **Standings previews**: the mockup tool replaces the player's row in place (no standings-insert
  shift), hardcodes the field line ET to `020:30` in every mockup (the runtime shows the live ET),
  and omits `PRESS START TO EXIT` on row 17 in the list/tour previews.  The host preview
  overrides (`preview_no_shift`, `preview_field_et`, prompt override) reproduce those mockup
  simplifications exactly; the runtime follows the flow insert shift (`rows > $AE` show record
  `row-1`, tenth default dropped) and shows row 17 when phase 3.  The mockup "entry" composition
  (hints + ANY) is the transient phase-1/2 handshake — the runtime queues ANY then replaces
  hints with CONGRATULATIONS/TYPE IN NAME AND DATE, so the stable preview-equivalent state tested
  is phase 0 (hints, no ANY); the handshake itself is tested in Gearboy (`gbc_prompt_progress`).
* **Date placeholders**: flow glyph codes 44/45 (the date picker placeholders) are displayed as
  uppercase `M`/`D` to match the mockups' `DATE  MM/DD`.
* **Route view player row**: the mockup's highlighted player row is used when the preview fixture
  has `g_flow_final_action == GB_FINAL_COMPLETED`; a normal map-flow route view with
  `GB_FINAL_NONE` shows the plain default records, like the NES.  The C code implements the
  condition; the Gearboy fixture sets the completed action.
* **Records**: the composer does not read `g_stand_records`; it displays the default records for
  the shown route plus the live player row with the flow insert shift (or no player row when
  there is none).  Flow README: records are the defaults plus the current player's inserted row
  until the soft reset (which reloads the defaults), so reachable states are equal.  This is a
  documented limitation/open item if the flow ever allows several player rows in one session.
* **Map text formatting**: the rank line is built as `YOU ARE NOW IN <rank><suffix> PLACE`
  (single space for 1-digit ranks), matching the mockup; the raw 2-cell NES template is not used.

### 2. Gearboy pixel check (standalone test ROM)

`tests/gb_screens/build_rom.ps1` builds a standalone dual-header test ROM (own `main` with an
exported `g_test_case` hook and flow state stubs, `screens.c`, `screen_plat.c`, `screen_dash.c`,
`gen/screen_data.c`, `gen/screen_pat.c`, `gen/screen_dash_data.c`; MBC5, **16 banks** = 256 KiB,
`-Wl-j -Wl-m`; default `-Banks 16`).  The stubs mirror the banked platform prototypes
(`gb_plat_set_lcdc`, `gb_plat_boot`, `gb_stand_prompt_drawn` are `GB_BANKED`).
`tests/gb_screens/run_emu.ps1` uses its own private portable Gearboy copy and MCP port 7796
(renderer tests use 7795), starts `mode_probe.mjs`, runs the node test and stops only its own PID.
The node test reads `build/gb_screens_impl/test_cases.json` (written by the host script), writes
the flow state globals plus `g_render_theme` / `g_dash_vals` (state bytes 108..127) through the
`.noi`, sets `g_test_case`, polls the main-loop active hook, captures 160x144 screenshots
(`shots/gb_screens/impl/<machine>_<case>.png`) and compares them pixel-exactly with the reference
PNGs (`build/gb_screens_impl/refs/`).  Comparison units: GBC RGB555 codes (`pixel >> 3` on both
sides; Gearboy expands 5-bit with bit replication, the references store design RGB), DMG shade
ranks (Gearboy's own green LCD palette vs the reference's accepted shade RGBs), exactly like
`tests/gb/driving_check.mjs`.

```
.\tests\gb_screens\build_rom.ps1
.\tests\gb_screens\run_emu.ps1 tests/gb_screens/screens_check.mjs -ScriptArgs gbc -Machine gbc
.\tests\gb_screens\run_emu.ps1 tests/gb_screens/screens_check.mjs -ScriptArgs dmg -Machine dmg
```

Final results (verified on the final tree after the marker builder/marker tables moved to bank 8
and the `gb_plat_boot` banked-prototype fix in `test_stubs.c`):

* GBC: **29 screens, 0 failed** — the original map/list/entry/route/disqualified/Tour/condition
  screens, the seven live-dashboard cases `gbc_dash_fuel_low`, `gbc_dash_radar_blink`,
  `gbc_dash_needles`, `gbc_dash_digits`, `gbc_dash_odo`, `gbc_dash_night`, `gbc_dash_night_odo`,
  `gbc_mark_leg0` (+ `_after_legs`, `_race_complete` stages), `gbc_mark_after`,
  `gbc_mark_complete`, `gbc_mark_phase4`, `gbc_mark_phase8`, `gbc_mark_invalid_dst`,
  `gbc_mark_empty_visited`, prompt progress + handshake, map update + text-dirty, cursor blink +
  blink-off.
* DMG: **19 screens, 0 failed** — map/list/entry/route/Tour, the seven dashboard cases
  (`dmg_dash_fuel_low`, `dmg_dash_radar_blink`, `dmg_dash_needles`, `dmg_dash_digits`,
  `dmg_dash_odo`, `dmg_dash_night`, `dmg_dash_night_odo`), plus `dmg_mark_leg0` (+
  `_after_legs`, `_race_complete` stages), `dmg_mark_after`, `dmg_mark_complete`,
  `dmg_mark_phase4`, `dmg_mark_phase8`.
* Combined captures: **48 PNGs** in `shots/gb_screens/impl/` (29 GBC + 19 DMG; every case/stage).
* The incremental stages verify: prompt handshake (phase 0 -> write phase 1 -> runtime advances
  through 1/2/3, rows 15/16/17 update, final state equals the phase-3 reference), map text
  refresh from `g_flow_tx_dirty` (ET/MPH/FROM/TO/status change without re-entering), cursor
  blink redraw from `ZP(0x02) & 8`, and dynamic marker refresh without re-entering the screen
  (leg 0 -> several visited crosses with new FROM/TO -> race completed hides the destination
  arrow; full state poke + `g_flow_tx_dirty`, marker OAM/palette/text all compared to reference).
* Report: `build/gb_screens_impl/emu_report.json`; images: `shots/gb_screens/impl/`.
* Test ROM note: the test main enables GBC double speed on GBC (`cpu_fast`) and uses the same
  `gb_plat_set_lcdc`/palette/upload flow as the target.  Its `gb_stand_prompt_drawn()` stub
  mirrors the flow's 1->2->3 phase increment; the real flow provides the real callback.

### 3. Upload time (measured during bring-up)

Display-off enter time, measured during bring-up by polling the active hook in the test ROM frame
by frame: map ~10 frames GBC (double speed) / ~20 frames DMG (single speed), standings ~14 frames
GBC / ~28 frames DMG.  The live dashboard now adds 80-cell composition at map enter (including
DMG derivation), so these bring-up numbers were not re-measured for the final tree; the Gearboy
check polls up to 200 frames for screen enter and all cases passed.  Standings entry is unchanged.
The remaining cost is the SDCC-compiled pointer/array composer and the per-cell upload; the
precomposed static patterns/load tables already removed the 170-tile runtime composition from
standings entries.  Further speed-up options are in the open items; no timing limit was specified
for the design.

## Not done / open items

* **Map marker/clock/route**: the destination arrow, start ring and visited-city crosses are
  implemented (see "Dynamic map markers").  The map picture's clock dial and route lines are still
  the accepted first-map pixels; the dial is not live/animated and per-route route lines are not
  redrawn (the NES/Atari map picture itself only has the accepted map image data here).
* **Status line**: stays the static centred rank/status line from the accepted mockup (only
  `gb_flow_status_line` changes trigger a redraw), matching the NES: `txw_status` in
  `src/nes/mapscreen.s` always copies a complete fixed 32-tile status string; `$070D` is a
  timer/progress counter in `race_map_frame` (`MSG_START`/`MSG_WAIT`), not a marquee position.
* **Dashboard refresh while the map is up**: the live dashboard is composed once at
  `gb_screen_map_enter()`.  The renderer fills `g_dash_vals` in driving frames only, so the map
  values are the last driving-frame values; there is no per-frame dashboard refresh, dirty flag,
  or dashboard VBlank path on the map screen.  If the integrated flow ever changes dashboard
  values while the map is up (e.g., a prerace timer or start-hour selection), the screens would
  need a dirty/VBlank-safe refresh path added; that is the remaining live-dashboard item.
* **Colour cycling / blinking**: the NES cycles the standings title colour and uses prompt
  palette effects; the GB screen uses static design colours (title white, prompts design
  colours).  Not implemented.  The map markers do implement the NES arrow/ring/map_flash and
  visited-cross colour cycle.
* **Performance**: enter upload was ~10-28 frames display-off during bring-up (see above); the
  live dashboard adds 80-cell composition at map enter and was not re-timed in the final tree.
  Map text refresh uses the generic composer (3 tiles/frame); the map marker OAM/palette rebuild
  runs every map frame and is independent of text refresh.  The Gearboy DMG standalone check
  showed the 45-text-tile refresh still incomplete at 30 frames after a change (marker state was
  already correct; the stages use 90 frames).  A future direct-cell upload path or more
  precomposed dynamic tiles would cut this.
* **Bank placement (final)**: bank 2 holds `screen_data` (8,490 B in the final test map;
  integrated bank 2 used 11,178 B / 5,206 B free), bank 7 holds `screen_pat` (8,744 B; integrated
  bank 7 used 11,775 B / 4,609 B free), and **bank 8** holds the live dashboard/marker model and
  `screen_dash.c` (15,420 B used / 964 B free).  Bank 0 is frozen at **15,412 B used / 460 B
  free** (screens target code 7,822 + 3,304 B).  Changing any bank means editing
  `SCREEN_BANK`/`SCREEN_PAT_BANK`/`SCREEN_DASH_BANK` in `tools/gb_screen_data_gen.py`, the literal
  `#pragma bank 8` in `src/gb/screen_dash.c`, and the `GB_SCREEN_*_BANK` macros used by target
  code, then regenerating and re-checking the 16-bank integrated link.  The standalone test ROM is
  16 banks (256 KiB); the integrated build must link all six screen sources listed above.
* **`g_stand_records`**: only default records + the live player row are rendered (see above).
* **Integration ownership/caveats**: the integrated build now has the wrappers, VBlank hook and
  main-loop calls described in "Integration contract"; the screens agent did not edit
  `src/gb/main.c`, `src/gb/render*`, `src/gb/gb_platform*`, `src/gb/gen/gb_render_*`,
  `build_gbc.ps1` or `src/gb/game/**`.  Two integration items remain outside the frozen screen
  files: (1) the OAM DMA source (`g_spr_oam` at boot vs the screen marker writes to `shadow_OAM`,
  described above); (2) the renderer's leg-start sprite re-upload must restore the DMG shared
  sprite slots 234/235 overwritten by marker tiles 234..239 (the renderer reports it re-uploads at
  leg start).  The `test_stubs.c` banked-prototype fix (`gb_plat_boot` `GB_BANKED`) was applied
  by the lead and the final test ROM was rebuilt and re-run.

## Tools / commands

* `python -I -B tools/gb_screen_data_gen.py` — regenerate `src/gb/gen/screen_data.c/h`,
  `src/gb/gen/screen_pat.c` and `src/gb/gen/screen_dash_data.c/h` (live dashboard/marker model);
  `--stats` prints the budget (554 dashboard slots, 39 records, 1,355 value entries).
* `python -I -B tools/gb_host_screens.py` (or `.\tests\host_gb_screens.ps1`) — regenerate the host
  vectors/reference PNGs/test cases (86 vectors, dashboard reference from the renderer model),
  build and run the host C check, compare with the mockups, write
  `build/gb_screens_impl/{screens_vectors.bin,test_cases.json,refs/,mockup_compare.json}`.
  `--no-build` / `--no-mockups` skip phases.
* `.\tests\gb_screens\build_rom.ps1` — build the standalone 16-bank test ROM
  `build/gb_screens_impl/screens_test.gb/.noi/.map` (sources `screen_dash.c` and
  `gen/screen_dash_data.c` included).
* `.\tests\gb_screens\run_emu.ps1 tests/gb_screens/screens_check.mjs -ScriptArgs gbc -Machine gbc`
  and `... -ScriptArgs dmg -Machine dmg` — run the Gearboy pixel check (final: GBC 29/29, DMG
  19/19, 48 captures); writes `shots/gb_screens/impl/` and
  `build/gb_screens_impl/emu_report.json`.
