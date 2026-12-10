> **Superseded (2026-12-10):** the map is now 2x1 with 1:1 centred text. See `STAGE6_MAP_2X1_BUILD.md` and `STAGE6_MAP_TEXT_CENTRED.md`. Kept for history.

# Stage 6: map scale O7, build and verification (2026-12-09)

Builder report for option O7 of `docs/STAGE6_MAP_SCALE.md` (user decision 2026-12-09: "bigger, still TV-correct"; the
dashboard stays on the map). Rule D15 (1.5 px per clock) is changed **for the map picture only**; the road keeps its
1.5x rules. Playtests waived (user, 2026-12-09): the checks below are host and Mesen only. No git write.

## 1. What changed

| Item | Built as | Source |
|---|---|---|
| Picture | 256 x 119 px at NES lines 81-199; 2 px per clock (x 0-255); vertical 4/3, nearest source line `SRC[q] = floor((q+0.5)*89/119)` (89 of 89 source lines shown; 30 of them twice) | `tools/nes_map_tiles_2x.py` |
| Y0 | **81** (not 82). Y0 82 cannot hold the 2x text (section 2) | `tools/nes_map_tiles_2x.py` |
| Split | picture tile rows 0-7 (NES 80-143) in `$0000`, rows 8-14 (NES 144-199) in `$1000`; split at NES 144 | `mapscreen.s` (split), generator |
| Text | 2x horizontal: each 1x glyph (8 x 8) becomes two 8-px tiles (left = glyph columns 0-3 doubled, right = columns 4-7 doubled), 16 px per char, 8 lines per row (1x vertical) | `tools/nes_map_screen_2x.py` |
| Text rows | NT3 ET/MPH (`ET ddd:dd MPH ddd`, 16 chars), NT4 `FROM:`, NT5 FROM name, NT6 `TO:`, NT7 TO name (label and name on separate rows); NT9 status (1:1); NT1-2 place rows (1:1) | `mapscreen.s` tx_build / tx_write |
| Status and place | 1:1 (8 px per char = 4 clocks x 2 px, the O7 per-clock scale); logic unchanged; only the 39 codes in use are tiles (`map_tst`) | generator, `mapscreen.s` |
| Dashboard | **the road's own NT1 rows 14-17**: `v = $05C0` (NT1 row 14) from the line-199 hblank, the road kernel's line-177 write. Nothing is copied; NT1 is not written by the map | `mapscreen.s` map_split |
| Marker | two 8x16 sprites: OAM 60 (left, tile byte 119 = pair 118/119) and OAM 61 (right, tile byte 121 = pair 120/121), 16 px wide, 7 lines; arrow centre under the dot (the user's rule) | generator `marker_tables`, `mk_update` |
| Sky restore | `$0000` tiles 0-255 and `$1000` slots 0-31 / 44-121 restored from the boot values (`map_chr_restore`) | `mapscreen.s` |
| Hit | sprite 0 at OAM Y 135 (line 143), X 232; BG hit tile in `$0000` 255 on NT row 17 col 29 (blank in every state); palette 3 in that quadrant | `mapscreen.s`, generator |
| Universal | black from the line-199 hblank (was 175) with v = NT1 row 14 | `mapscreen.s` map_split |
| Delay | `MS_DLY_Y = 6`, `MS_DLY_X = 210` (line 143 to line 199); the edge landed on the first try (line 199 picture, line 200 black) | `mapscreen.s` |

## 2. Budget decisions

- **Runtime state only.** The NES uploads the `cl_map` nametable (the 9-state union was the old conservative budget; the
  other dumps are weather/marks that the NES does not show). Counts below are for `cl_map`. If weather or marks are shown
  later, re-measure (`python -I -B tools/nes_map_tiles_2x.py counts`).
- **Y0 81 is the only offset that fits the 2x text.** At Y0 82 the picture alone needs T + B >= 245 tiles against a
  capacity of 242 with 2x text (`$0000` 138 for the picture, `$1000` 104 slots). At Y0 81 the split at row 8 gives
  T 134 + B 100 = 234.
- **`$1000` slots for the picture:** 0 (blank), 1, 8-31, 44-117 (103 slots; B uses 99). Not usable: 2-3 (sprite-0 hit),
  118-121 (marker, 4 slots), 32-43 (road sprites and fuel marker), 122-254 (road dashboard tiles). Boot leaves 6-31 zero
  (road.c `vram_fill`), so the map may use them.
- **Text 2x needs a reflow:** the 1x ET row is 20 chars (320 px at 2x); FROM plus a 13-char name is 18 chars (288 px).
  Each label and name now has its own row.

## 3. Measured numbers

- `$0000` (256 tiles, the whole table copied at upload): picture T **134** (blank incl.), text 2x **78** tiles (44 glyph
  keys, deduplicated), status / place glyphs **39** codes, hit tile at 255. **Used 252 of 256** (4 spare, zero).
- `$1000`: picture B **100** tiles incl. blank (99 non-blank of the 103 slots: 4 spare at 118-121 are the marker),
  marker 4 tiles (118-121), hit pair 2-3.
- Picture reconstruction from the written files: 480 cells, 0 mismatches (`nes_map_tiles_2x.py check`).
- Upload (display off, at map entry and leg end): `$0000` 4096 + `$1000` 1760 + NT 1024 + hit 32 + marker 64 = **6976 B
  (about 7.0 KB)**; the analysis estimated 4.7-5.2 KB (it counted only used tiles). The blank burst is longer; estimate
  about 4 frames at 16 cycles per byte, not measured in cycles.

## 4. Budgets (`roms/road_race.map`, `.\build.ps1` default `-ChrBank 1`)

- Fixed bank: 16321 used, **39 B free** below `_ROADTAB` (unchanged); `_FIXHI` **18 B** free (unchanged).
- Bank 0 `_ROADINIT`: 33 B free (unchanged).
- Bank 5 (`_CODE_5`): 11699 used, **4685 B free** (unchanged).
- Bank 6 (`_CODE_6`): 12064 used, **4320 B free** (was 6295 before O7: the 2x tables and the copy code cost about 1.9 KB).
- RAM: **228 B free** of `$0300-$05FF` (was 94 before O7; `dsh_buf` 144 B is gone, tx_buf 80 B and two text temps added).
- CHR: 32 KiB CHR-RAM, banks 0-1 used (`-ChrBank 1`). `-ChrBank 0` not used.

## 5. Verification

Host (`tests/host_map_tiles.ps1`, `tests/host_map_screen.ps1`, `tools/nes_map_text_2x_check.py`, `tools/nes_map_dot_search.py`):
- `nes_map_tiles_2x.py gen` + `check`: PASS (0 mismatches).
- `nes_map_screen_2x.py gen` + `check`: PASS (the `.s` matches the generator; budgets checked by the generator).
- `nes_map_sky_check.py` (Mesen driving dump after a visit): PASS. `$0000` 256 tiles vs boot: **0 mismatched tiles**;
  `$1000` slots 0-31 and 44-121: 0 mismatches; NT0 rows 0-9 (upper 80 lines) vs boot: **0 of 320 bytes**. NT0 rows 12-13
  differ by 64 bytes: the road's own horizon writes during the drive (tiles 32-65).
- `nes_map_screen_2x_check.py` (Mesen boot map frame, `pending_a.png`): picture 30464 px, **0 mismatches** outside the
  marker box. Aspect (TV width/height = width px x 8/7 / height, vs Atari clocks x 12/7 / lines): NES 2.0744, Atari
  2.0803, **ratio 0.9972** (within 2 %). The pick frame (`pending_pick.png`): 38 mismatches, all in the city-6 marker box.
- Dashboard (Mesen): the map's dashboard (lines 200-231) and the road's on the driving screen (`driving.png`, lines
  179-210): the same palettes and layout; differences only in the live timer and miles digits and the road scenery above
  the dashboard (per-row pixel differences 57 / 21 / 0 / 59 of 2048). Line 199 is picture (blue), line 200 black.
  Lines 232-239 (after the dashboard): **0 of 2048 px non-black** on `pending_a.png` (NT1 row 18, tile 6 blank).
- Text (Mesen `text` mode, `nes_map_text_2x_check.py`): **63 cases, 0 mismatches**: 14 status strings (NT9), 11 place
  ranks (NT1-2), 7 status/place transitions, 27 FROM/TO name pairs (NT5, NT7), 4 clock/MPH digit sets (NT3, NT4, NT6).
  Leg-end scenario (`place` mode, 11 leg ends): status row and place rows **0 mismatches**. MPH scenario (`mph` mode, 5
  leg ends): **0 mismatches**. Text looks right at 3x: `ET 000:00 MPH000`, `FROM:` / `LOS ANGELES`, `TO:` /
  `ALBUQUERQUE`, `NORMAL ROAD CONDITIONS AHEAD`; leg end `YOU ARE NOW IN 11TH PLACE`, `BEHIND KEEP AHEAD KEVIN`.
- Marker, screenshots (Mesen `marker` mode, 27 cities, `nes_map_marker_check.py`): arrow centre vs the grey/white dot
  formula **all 26 visible cities within 0.65 px** (most 0.05 px; city 26 hidden, lo 0, as on the Atari).
- Marker, bitmap (no formula, `nes_map_dot_search.py`): the cross is searched in the cl_map picture within +-3 px of the
  formula. All 26 visible crosses are found with a full shape match, at the formula position within 0.05 px; the arrow
  centre is within 0.05 px of the bitmap dot for every city. Vertically the arrow top sits on the cross's last line for
  20 cities and one line higher for 6 (the 4/3 phase of the picture; the fixed arrow cannot follow it).
  City 6: OAM 60 X 31, arrow top line 134, arrow centre x 36.45, bitmap dot x 36.5 (-0.05 px).
  City 14: OAM 60 X 87, arrow top line 159, arrow centre x 92.45, bitmap dot x 92.5 (-0.05 px); dot's last line 159 = arrow top.
- Flow (`node tools/nes_flow_trace.mjs`, `tools/nes_flow_trace_check.py`): **not a verification of the flow on O7.**
  The trace starts its leg with SELECT+A (`tools/nes_flow_trace.mjs` line 79), which the user's rule has replaced by a
  plain A press with a pick (`tools/nes_map_screen_trace.mjs` header). So the trace never reaches driving: 705 pending
  frames, 0 driving, and the countdown, leg_end, timer_out and timeout_in categories have 0 cases. Its 3 strict
  mismatches are on the frames of its own injected pokes: f406 m6F/m70 = 153/149 = $99/$95 (`poke_miles_00_99_95`) and
  f584 timer = 1 (`poke_timer_0001`); the ROM produced those values, the model did not expect them. Pre-existing and
  outside this ownership: the owner should move the flow trace to the plain-A start (one line) before it counts as
  evidence. The flow on O7 is evidenced by the real-flow scenarios instead: `place` (11 leg ends: place rows and
  status, section 5 text), `mph` (5 leg ends: MPH digits), `real` (plain A with a pick starts the leg at frame 121;
  SELECT+A on the map does nothing), and the default trace (pick, drive, leg end).
- Screens: `shots/map_screen/pending_a.png` (boot map), `pending_pick.png`, `driving.png`, `pending_b.png` (leg end),
  `marker_c00.png` .. `marker_c26.png`, `mph_0..4.png`, `text_*.png`.

## 6. Known deviations and open items (for the user)

1. **Atari arrow offset (for the record).** On the Atari (boot frame, city 14) the arrow centroid is at raw x 127.3 and
   the dot at raw x 132.5, 5.2 px left. The NES places the arrow centre under the dot (the user's rule), so the arrow is
   5 px right of the Atari position on the picture. The faithful Atari placement is NES left x = 2 x HPOSP2 - 122 (one
   constant). Offer it as the alternative if the centred look is not wanted.
2. **Marker shape: fixed 7-line arrow.** The 5 P2 rows are placed on 7 NES lines with `row(t) = floor((t+0.5)*5/7)` (rows
   1 and 3 doubled), not the picture's per-city 4/3 map (27 tile sets would be needed). Look not checked by eye beyond
   the crops. The arrow top is 0-1 lines off the dot's last line by phase (section 5).
3. **Text vertical scale.** Text is 2x horizontal and 1x vertical (8-line rows); the picture is 2x horizontal and 4/3
   vertical. The text therefore reads about 1.33x wider than the picture's vertical scale. Not corrected (16 px cells at
   8 lines is the text's own 2:1 proportion). Status and place rows are 8 px per char: the O7 per-clock scale.
4. **Upload is longer:** about 7.0 KB with the display off; the blank at each map entry is about 4 frames (estimate).
5. **9-state tiles not budgeted** (section 2). Weather and marks on the map are not shown by the NES.
6. **Sky:** the restore is exact for `$0000` and the upper 80 lines. A boot-vs-driving screenshot comparison was not made:
   the boot starts on the map, so there is no road frame before the first visit; the CHR and NT0 byte checks replace it.
7. **Dashboard position:** the map dashboard starts at line 200; on the driving screen the road's dashboard starts at
   about line 179 (best match), so the map's is about 21 lines lower. Line 200 is simply the first line after the
   picture (Y0 81 + 119); the attributes come from the road's NT1, so the start line is free.

## 7. Files

- New: `tools/nes_map_tiles_2x.py`, `tools/nes_map_screen_2x.py`, `tools/nes_map_screen_2x_check.py`,
  `tools/nes_map_marker_check.py`, `tools/nes_map_sky_check.py`, `tools/nes_map_text_2x_check.py`,
  `tools/nes_map_dot_search.py`, `assets/nes/map2x/` (`map_0000.chr`, `map_1000_phys.chr`, `map_nt2x.bin`,
  `layout2x.json`), this document.
- Rewritten: `src/nes/mapscreen.s`, `src/nes/gen/map_screen_data.s` (generated), `tests/host_map_screen.ps1`,
  `tests/host_map_tiles.ps1`, `tools/nes_map_screen_trace.mjs` (marker mode saves OAM 60-61; text mode records rows 3-7;
  mph mode reads the 2x digits).
- Retired: `tools/nes_map_screen.py` (1.5x; refuses to run). `tools/nes_map_tiles.py` (1.5x picture) kept for the record.
  `tools/nes_map_screen_check.py` is for the 1.5x data and no longer runs in the host suite.
- Unchanged: `src/nes/gen/road_chr0_save.s`, `src/nes/gen/map_text_tab.s`, `assets/nes/map_text/` (the 1x key set is the
  source of the 2x text), `assets/nes/map/map_pal.bin`, `map.s`, `flow.s`, the road.
