> **Superseded (2026-12-10):** the map is now 2x1 with 1:1 centred text. See `STAGE6_MAP_2X1_BUILD.md` and `STAGE6_MAP_TEXT_CENTRED.md`. Kept for history.

# Stage 6 step 3b: map text tiles at 1.0x

Builder output for `HANDOFF.md` decision "Map text = 1.0x (picture stays 1.5x)" (user, 2026-12-09).
Generator `tools/nes_map_text_1x.py`, test `tests/host_map_text.ps1`, outputs `assets/nes/map_text/` and the new generated
`src/nes/gen/map_text_tab.s`. Host only (dumps, screenshots, OS font). No emulator, no playtest (waived 2026-12-09).
Not touched: `src/` except the new file, `build.ps1`, the picture tiles (`assets/nes/map/`, `src/nes/gen/map_tiles_*.s`).

## 1. Commands and results (run 2026-12-09)

| Command | Exit | Result |
|---|---|---|
| `python -I -B tools/nes_map_text_1x.py` (gen + check + shot) | 0 | files written; 0 reconstruction mismatches; screenshot 32256/32256 |
| `python -I -B tools/nes_map_text_1x.py gen` | 0 | `$0000` 141 / 256 |
| `python -I -B tools/nes_map_text_1x.py check` | 0 | 9 dumps, 7676 text pixels, 0 mismatches |
| `python -I -B tools/nes_map_text_1x.py shot` | 0 | 8 PNGs, 1.0000 glyph match, colour purity 1.0000 per (line, slot) |
| `python -I -B tools/nes_map_text_1x.py neg` | 0 | budget 110 -> `FAIL` (exit 1), no file written |
| `powershell -File tests/host_map_text.ps1` | 0 | PASS (gen, check, shot, neg) |
| `.\gbdk\bin\lcc.exe -mmos6502:nes -Isrc -c -o <scratch>\map_text_tab.o src\nes\gen\map_text_tab.s` (the same call as `build.ps1` line 134) | 0 | the new `.s` assembles (object written to the scratchpad, `roms/` not touched) |

## 2. Geometry (measured on the dumps, `nes_map_tiles.dl_walk`)

- Mode-6 lines: `$0900` at DL line 29, `$0918` (blank in all 9 dumps) at 37, `$0930` at 45, `$0948` at 54 (each 8 scan lines).
  The mode-2 status line is at DL 69, the picture at DL 81-169 (NES 82-170).
- Screenshot: y = DL - 8, x = 2 (clock - $2C). NES: y = DL + 1 (the picture's `Y0` = 82 = DL 81 + 1).
- Cell k of a text row = colour clock `$20 + 8k`. **1.0x horizontal: NES x = clock** (the identity rule of the 1:1 option
  in `tools/dash_square.py`, M2 at x0 = 44 for clock $2C). Cell k lands at x = 32 + 8k = tile column 4 + k, i.e. the
  picture's columns (picture x 32-223). Every cell is one 8x8 tile.
- Vertical: each row is snapped to the nearest tile row (a tile can only start on the 8-line grid):

| Row | DL | exact NES y | snapped NES y | tile row | offset |
|---|---|---|---|---|---|
| ET/MPH `$0900` | 29 | 30 | 32 | 4 | +2 |
| FROM `$0930` | 45 | 46 | 48 | 6 | +2 |
| TO `$0948` | 54 | 55 | 56 | 7 | +1 |

  The three rows cannot all sit on the grid with their Atari spacing (46 and 55 are 9 apart; the grid is 8). The TO row
  is therefore 1 line higher than the Atari spacing and the blank DL line between FROM and TO is absorbed (open item 4).
- Status line (NES 70-77, tile rows 8-9) and the picture (NES 80+) do not collide with the text rows (rows 4, 6, 7).

## 3. Char byte, colour and palette (evidence: screenshot colour per line and slot, 100 % purity)

- Mode 6: bits 0-5 = glyph (OS font index, no inverse); bits 6-7 = colour register. The dumps only use bits 6-7 = 00,
  10, 11 (no `$40-$7F` code, so PF1 is unused). The labels are NOT inverse video (the earlier reading was wrong; the
  screenshot shows the normal glyph in a colour).
- Colour is set **per text line** (not per register): on the screenshot the PF0 cells are green on the ET/MPH line and
  light grey on the FROM/TO lines. So a tile value is a slot, not a register: slot 1 = PF0 (digits, city fields),
  slot 2 = label colour (pink on ET/MPH for PF2, blue on FROM/TO for PF3). One BG palette per line:
  palette 1 = ET/MPH, palette 2 = FROM and TO (same 16-px attribute row).
- Atari colours measured (dominant RGB, all 8 PNGs, 100 % share): ET slot 1 `#61E69A`, ET slot 2 `#FFAABF`,
  FROM/TO slot 1 `#CDC6D2`, FROM/TO slot 2 `#B9C2FF`. NES colours for the palettes: nearest Mesen 2C02 entry (placeholder
  until the colour rule of G3 is applied by the user; night colours not measured). See `layout.json` `palettes`.

## 4. Tiles and budget

- Codes: 48 distinct char bytes (every text cell of the 9 dumps, the digits 0-9 as a superset of the ET/MPH digits,
  and the 27 city fields read from the ROM table `city_name_lo` / `$88xx`, cut at 12 cells as in `nes_map_text.py`).
- Distinct tiles: **44 new** (a tile is a (glyph, slot) pair; `$9A`/`$DA` ':', `$ED`/`$AD` and `$F4`/`$B4` share a tile).
  The earlier ~47/48 estimate (`STAGE6_MAP_TEXT.md` 3d) counted the status strings and the place line, which are mode-2
  status-line content (not in this set), and used an inverse-video key (bit 7 = inverse) that the screenshot does not
  support. Neither changes the mode-6 set here.
- `$0000` table (`assets/nes/map_text/map_0000_text.chr`): picture rows 0-5 (`map_0000.chr`, 97 tiles, byte for byte)
  + text 97-140 = **141 / 256, 115 free**. Index 0 = blank (shared).
- Source of the index: `_map_text_idx[256]` in `src/nes/gen/map_text_tab.s` (bank 5, next to `map_tab.s`). `build.ps1`
  compiles every `src/nes/gen/*.s` (lcc, line 124) and `-Clean` removes only `build/obj` and the ROM; the generator
  `nes_road_gen.py` does not delete gen files. So the file goes into the next ROM. HANDOFF lists bank 5 at 7,238 B (used
  or free is not stated there): this adds 256 B; the `.map` check of the next build is the proof. The file assembles
  (section 1). The fixed bank is not touched.

## 5. Verification

1. **Reconstruction (`check`).** For each of the 9 dumps: the written `$0000` table and `map_text_nt.bin` (3 rows x 24
   cells) re-compose the text layer, compared with the expected layer computed straight from the dump bytes (font bits,
   slot, clock). 0 mismatches. Also: the table starts with the picture file byte for byte; `_map_text_idx` gives the
   right pattern for every char byte used; NT indices are in range. Per dump: cl_map 866, cond_constr 830,
   cond_condemned 894, cond_fog 898, cond_rain 947, cond_snow 851, cond_steer 867, tourfin_map 729, tourfin_map0 794
   text pixels, all 0 mismatches.
2. **Screenshot (`shot`).** The model at the Atari geometry (x = 2(clock - $2C), y = DL - 8) vs the 8 map PNGs
   (cl_map, cond_constr, cond_condemned, cond_fog, cond_rain, cond_snow, cond_steer, tourfin_map0). 32256 / 32256
   pixels = 1.0000; per row 1.0000; per slot 1.0000; colour purity 1.0000 per (line, slot).
   **`tourfin_map` is excluded**: its PNG shows the Tour standings screen, not the map (STAGE6_MAP_TEXT.md section 2).
   The check covers the labels as well as digits and fields (the earlier geometry check did only digits and fields).
   Visible window: clocks `$2C`-`$D3`; cells beyond it are blank in every dump.
3. **Negative test (`neg`).** Budget 110 < 141 -> `FAIL` exit 1, nothing written.

## 6. Layout for step 4

- `$0000` index 0 = blank, 1-96 = picture (`map_0000.chr`, rows 0-5, phase yo 2), 97-140 = text.
- Nametable per dump: `map_text_nt.bin`, 72 B = row ET/MPH (tile row 4), row FROM (6), row TO (7), 24 cells each,
  cell k at tile column 4 + k. Attributes: tile row 4 -> palette 1; tile rows 6-7 -> palette 2.
- Text bytes change per dump (FROM/TO fields, digits): the nametable rows are rewritten per change (not per frame).
- Phase: the picture's worst vertical phase needs 98 `$0000` tiles (`map_tiles.py phases`), which moves the text base to
  98. Regenerate this table if the picture phase changes (the generator reads `map_0000.chr`).

## 7. Open items

1. **Status line** (mode 2, DL 69 -> NES 70-77): NOT counted here (decision). It needs its scroll strip (STAGE6_MAP_TEXT.md
   section 4) and the place line (status 4 with rank) belongs to it. Its tile set is not mode-6 and is not in the 44.
2. **Text band background.** The 8 PNGs show the text band background as `#161517` (grey, `$02`-like), not the picture's
   BAK `#001463` (`$80`). NES has one universal background colour per frame, so the text band and the picture (NES 80+)
   conflict. Options, not decided: (a) a palette write at a split line between the text band and the picture (the map
   already has a split at NES 128 for CHR; a second split is new work); (b) no split: carry the grey as palette index 3
   in every text tile (both text palettes use only 1 and 2, so 3 is free) and add one solid-3 tile for the blank cells of
   the band. Option (b) changes the tile bytes and adds about +1 tile (45 new, `$0000` 142); the CHR would be regenerated.
   The palette file `map_text_pal.bin` uses the picture's `$01` as its index-0 placeholder.
3. **Vertical snap:** ET/FROM +2 lines, TO +1 line, the blank DL line between FROM and TO is removed. An exact 1.0x
   vertical needs a fine-Y split (costs a split; not decided). The screenshot score is at the exact Atari geometry.
4. **Colours:** nearest NES colour per text colour (placeholder under G3). Night colours not measured (no night map dump).
5. **MPH digits:** all digits 0-9 are built (10 digit tiles). The reachable MPH range was not measured, so the count does not
   shrink; no count is affected by the decision.
6. **City names:** long names cut at 12 cells (SAN FRANCISCO shows as SAN FRANCISC); the copy routine `$80B3` is still not read.
7. **Font:** OS ROM font (`altirraos-xl`, `$E000`, CHBASE `$E0` assumed for mode 6). Every text cell on the 8 PNGs matches
   the glyph (1.0000). Codes that never appear on a screenshot (some city-name letters) are not checked against a screen;
   they use the same font table.
8. **Build:** the generated `.s` is not assembled or linked here. The next `build.ps1` run picks it up through the glob.
