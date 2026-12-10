> **Superseded (2026-12-10):** the map is now 2x1 with 1:1 centred text. See `STAGE6_MAP_2X1_BUILD.md` and `STAGE6_MAP_TEXT_CENTRED.md`. Kept for history.

# Stage 6 step 3: map dashboard glyphs and map text tile count (open items 1-2)

Builder output for `docs/STAGE6_MAP_TILES.md` section 6, items 1 (dashboard on the map) and 2 (text not counted).
Tool `tools/nes_map_text.py`. No src/, build, assets or tile files were changed; the picture tiles
(`tools/nes_map_tiles.py`, `assets/nes/map/`) and `runtime.json` are only read. Host only (dumps and screenshots); no emulator,
no playtest.

## 1. Commands and results (run 2026-12-09)

| Command | Result |
|---|---|
| `python -I -B tools/nes_map_text.py dash` | exit 0. Map dashboard: 0 codes outside the driving union and the runtime units (section 2) |
| `python -I -B tools/nes_map_text.py text` | exit 1, by design: the 1.5x mode-6 text needs 337 `$0000` entries (budget 256). No table split fits. The 1.0x alternative fits (144 / 256) |
| `python -I -B tools/nes_map_text.py` | both of the above; exit 1 (the budget guard) |

## 2. Task 1: dashboard on the map

Method. The map dumps (9 states) hold the same 4 x 48 byte mode-2 dashboard at `$751A` (CHBASE `$70`). Each code is checked
against the union of 107 driving dumps (`DA.is_drive_dump` over `shots/atari`, `build/coverage_scratch`,
`build/state_trace_scratch`) and against the glyph bytes at `$7000`. A code outside that static set is classified by the runtime
units of `assets/nes/dashboard/M1_user/runtime.json`.

- Map codes: 113 distinct. Driving union: 116 distinct. **Map codes outside the driving union: none.**
- Glyphs `$67`-`$6A` differ between the map font and `cl_a`. Over the 107 driving dumps they take 10, 15, 45 and 45 different byte
  patterns: the odometer digits are rewritten in the font as the miles roll.
- Runtime units: odometer `odo0-3` at NES cells (3,15)-(3,18), tiles 103-106; timer units `timer0-3` at NES (1,14), (1,15),
  (1,17), (1,18); digit codes `$21-$24, $2B, $2C, $2E, $2F, $35, $36` (`digit_codes`). The map's odometer cells are dashboard
  line 3, cols 23-26; its timer cells line 1, cols 22-23 and 25-26 (offset +8 between Atari dashboard column and NES cell,
  inferred from the matching cells: open item 4).
- **Static gaps not covered by any unit: 0.** The 36 cell occurrences (4 cells x 9 dumps) with codes `$67`, `$68`, `$69`, `$EA`
  (inverse `$6A`) are covered by the odometer units. Check: each map dump's glyph `$67`-`$6A` (its own `$7000` bytes) is an
  8-byte window of the matching odometer table at some offset 0..80: **36 of 36 found**. So the odometer units cover them by
  content, not by inference.
- Pixel check (`tools/dash_atari.py` render vs screenshot): 8 of 9 map dumps 0 px differ. `tourfin_map` differs in 10,533 px
  (98% of the dashboard area). Its PNG shows the Tour standings screen ("U.S. TOUR", the standings table), not the map, so the PNG
  and the dump are from different moments. This dump cannot be checked against a map screenshot. Not a render error.

Limit: the glyph check is a proxy. `dash.chr` is made of composed cell tiles (user layout, gauges and sprites), so this says the
map's codes are the driving codes or runtime units, not that the pixels are identical in every cell.

No tiles were added to the ROM.

## 3. Task 2: text tile count

### 3a. What can appear

| Field | Dump cells | Strings |
|---|---|---|
| ET label `$0902-$0903` (inverse "ET") | 2 | constant |
| ET digits `$0904` (blank, forced by `sub_7A14`), `$0905-$0907`, `$0908` ':', `$0909-$090A` | 7 | BCD digits 0-9 (superset) |
| MPH label `$090F-$0911` (inverse), `$0912` blank, digits `$0913-$0915` | 6 | digits 0-9 (superset) |
| FROM label `$0933-$0937` (inverse "FROM:") | 5 | constant |
| FROM field `$0938-$0943` | 12 | 27 city fields (25 cities, U.S., TOUR) |
| TO label `$094C-$094F` (inverse "TO" + ':') | 4 | constant |
| TO field `$0950-$095B` | 12 | the same 27 fields |

- City fields are decoded from the ROM table `city_name_lo` (`$95AD`, pointers `$88xx`): indent in bits 6-7 of the first byte,
  terminator bit 7 on the last char. All 12 distinct FROM/TO values on the 9 dumps match a decoded field.
- Status strings: `tab_92AD/tab_92BB`. Index 7 points at `$1000` (no string), so 13 real strings. Every `$0980` value of the dumps
  is one of them. Place line: status 4 with the rank replacing `11TH`; the screen form (`$09A3` of cl_map) is reproduced exactly.
- Geometry from the DL (`tab_95EA`, wide playfield): mode-6 lines at `$0900`, `$0918`, `$0930`, `$0948` (stride 24, the DL's
  `46 06 06 00 06`). Cell clock = `$20 + 8 x (addr - line base)`: ET label clock 48, FROM label 56, FROM field 96, TO label 64,
  TO field 96. `$0918` is blank in all 9 dumps (checked). Glyph match with `cl_map.png` is exact (1.0) for the ET digits, the
  MPH digits and the FROM/TO fields.
- Mode 6 cell = 8 colour clocks = 12 NES px at 1.5x (D15, `dash_msg` x_nes rule); text rows on the NES 8-line grid.

### 3b. Tile counts (1.5x, 8x8 tiles, 0/1 patterns, blank included)

| Line | Distinct tiles | New beyond `map_0000.chr` |
|---|---|---|
| `$0900` ET / MPH | 139 | 138 |
| `$0930` FROM | 110 | 110 |
| `$0948` TO | 107 | 107 |
| **Union of the three mode-6 lines** | **241** | **240** (blank is shared) |

Per-field touch counts: ET 134, MPH 125, FROM 110, TO 107. These do not add up to the row totals on purpose: ET and MPH digits
sit at the same phase (NES x 44 and 212, both 4 mod 8), so the same digit pairs give the same tiles, and FROM and TO use the same
27 strings at the same phase. The union (241) is the distinct count.

### 3c. Verdict: 1.5x does not fit

- One table: `$0000` = 97 (picture) + 240 (text) = 337 / 256. Free for text in `$0000`: 159.
- Split: `$1000` has 68 free for text (42 pad + 26 after the dashboard). A text row is one 8-line tile row and cannot switch
  pattern table mid-row, so each row goes wholly to one table.
  - ET/MPH row (138 new) in `$0000` with the picture: 235 / 256. Then FROM + TO (112 new) need `$1000`: 112 > 68. Does not fit.
  - FROM + TO (112) in `$0000`: 209 / 256. Then the ET/MPH row (138) needs `$1000`: 138 > 68. Does not fit.
  - With the full 0-9 digit ranges (the largest case) the MPH cells alone give 124 new tiles (> 68) and ET alone 133. The
  reachable digit values are a subset, so a fit would need the reachable MPH digits to give at most 68 tiles. Not measured
  (open item 1).
- Why it is large: a 12-px glyph straddles two 8-px tiles, so each tile is a pair of neighbouring chars. The 38 codes of
  STAGE6_MAP_RE.md section 3 are char codes, not tiles.

### 3d. Layout that fits (not built; needs the user's decision)

- **Text at 1.0x** (8 px per char, the tile grid, the picture stays at 1.5x): 50 char codes over all strings -> 48 tiles,
  47 new. `$0000` = picture 0-96 + text 97-143: 144 / 256, 112 free. Fits. Cost: a 12-char field is 96 px, not 144 px (2/3 width).
  Same kind of decision as G5 option B.
- The status line at 1.0x also needs its scroll split (section 4).
- Rejected: text as sprites (24 sprites per 12-char row, above the 8-per-line limit); a third table (the PPU has two).

## 4. Status line: a scroller (open, not counted)

- The mode-2 line's LMS is in the DL at `$070D/$070E` (template `$0998`). Per dump it is not fixed:
  cl_map `$09A3`, the six cond_* states `$096D`, tourfin_map `$097B`, tourfin_map0 `$09C7`.
- The visible text is a window onto memory: `$096D..` holds dots followed by the `$0980` status (cond_snow shows dots then
  "SNOW WARNING: I", cut at the right edge). `$09A3` holds the place text (cl_map).
- So the line is a horizontal scroll over a buffer strip, and its tile count is the set of tiles of that strip over all window
  positions, not 33 static strings on a fixed grid. The earlier static figure (233) was built on a fixed 6-px grid and is
  withdrawn. The 0.89 screenshot match is consistent with a sub-char `HSCROLL` offset.
- To count it: the strip bytes (`$0960-$09E0`) per state and the `HSCROLL` value per frame. Not yet measured.

## 5. Method and limits

- Dumps: `build/state_trace_scratch/*_ram.bin` (9 map dumps; the 107 driving dumps for the union), screenshots `*.png`.
- The tool fails loudly on a city field or status string outside the ROM tables, on a non-blank `$0918`, on a screen form that
  does not match the dump, and on a text total over the budget.
- Digit fields are 0-9 (superset of BCD). A tile counts as shared only when its 0/1 pattern is equal (lower bound).
- Not checked: the cut of long city names at 12 cells (`SAN FRANCISCO` shows as `SAN FRANCISC`; the copy routine `$80B3`
  was read only in part).

## 6. Open items

1. **Text layout decision:** 1.0x text (fits, 144 / 256) or another route. With the full 0-9 digit ranges the 1.5x text does not
   fit any table split (337 / 256 in `$0000`; section 3c). Only the reachable MPH digit set could change that (measure it).
2. **Status line:** count the scroll strip (section 4): the bytes `$0960-$09E0` per state and the `HSCROLL` per frame.
3. **Dashboard, odometer:** the odometer windows are verified (36 of 36); the timer cells are covered by the statically matched
   digit codes and the timer units, not by a per-value table check.
4. **Dashboard column offset:** confirm the +8 column offset between the Atari dashboard and the runtime cell grid (inferred from
   the matching odometer cells).
5. **Long city names:** confirm the 12-cell cut (copy routine `$80B3`).
6. **For the RE owner (not edited):** `STAGE6_MAP_RE.md` subsystem 11 reads `tab_070D >= $7A` as the message timer. `$070D/$070E`
   is the status line's LMS (section 4), so that wait is on the scroll position. Check before Stage 7.
