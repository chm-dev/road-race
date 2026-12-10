> **Superseded (2026-12-10):** the map is now 2x1 with 1:1 centred text. See `STAGE6_MAP_2X1_BUILD.md` and `STAGE6_MAP_TEXT_CENTRED.md`. Kept for history.

# Stage 6 step 3: map picture tiles (G5 option A, D15 1.5x)

Builder output for `PORTING_PLAN.md` Stage 6 step 3. Generator `tools/nes_map_tiles.py`, test `tests/host_map_tiles.ps1`,
binary output `assets/nes/map/`. No src/ or build change in this step. Verification is host only (no emulator, no playtest).

## 1. Commands and results (run 2026-12-09)

| Command | Result |
|---|---|
| `python -I -B tools/nes_map_tiles.py` (gen) | exit 0: `$0000` 97 / 256 used; `$1000` extent 230 / 256 (content 188) |
| `python -I -B tools/nes_map_tiles.py check` | exit 0: 0 mismatches on 9 dump states (17,088 picture px each), read back from the written files; stride-32 purity 0.9916; dash.chr block byte-exact at `$1000` index 121 |
| `python -I -B tools/nes_map_tiles.py phases` | exit 0: worst phase `$0000` 98, `$1000` extent 230 (all 8 phases fit) |
| `powershell -File tests/host_map_tiles.ps1` | PASS (gen, check, phases) |
| negative test: `m.BUDGET = 50; gen()` (in-process) | exit 1 `FAIL: table over 50` (no files written) |

Dumps used (all in `build/state_trace_scratch/`, all with the same map display list structure): `cl_map` (start picture),
`cond_constr_map`, `cond_condemned_map`, `cond_fog_map`, `cond_rain_map`, `cond_snow_map`, `cond_steer_map`
(route marks), `tourfin_map`, `tourfin_map0` (Tour marks). Every state's tile set goes into the tables, so the budget is the
worst case over the dumps.

## 2. Geometry (measured, corrects the 40-byte assumption in STAGE6_MAP_RE.md section 3)

- Active display list at `$0700`: mode 2 line LMS `$09A3` (text pointer, changes with the text), **mode E: 89 lines, LMS
  `$14E0`, first mode-E line at DL line 81** (screenshot y = DL line - 8 = 73), then 4 mode-2 dashboard lines at `$751A`,
  JVB `$0700`. Total 209 scanlines. Checked by `dl_walk` / `dl_signature` for every dump.
- **Line stride is 32 bytes (128 px), narrow playfield, not 40 bytes.** Evidence: colour purity of the screenshot
  `build/state_trace_scratch/cl_map.png` against the decoded bitmap, sampled at x = 40 + 2p, y = 73 + p:
  stride 32 gives 0.9916 (the remaining 0.8 % are sprite overlays: city dots, snow, flag, dial); stride 40 gives at best
  0.64 over an offset search (scratch measurement, not in the repo). The bitmap therefore ends at `$14E0 + 89*32 = $2000`
  exactly; it does not reach the road bitmap at `$2000`.
- Picture 128 x 89 at colour clocks `$40-$BF`. Visible window `$2C-$D3` (168 clocks, D15): 20 clocks of index 0 (BAK) on each
  side, `resample15.resample_rows(margin=2)`, so NES x 32..223 = tile columns 4..27 (192 px = 24 tiles, tile aligned).
  Vertical 1:1. The 1.5x rule is the existing `tools/resample15.py` function, unchanged.
- Canvas: 24 x 12 tiles (192 x 96 px), origin canvas tile row 10 = NES lines 80-87. Picture line p at NES line `Y0 + p` with
  `Y0 = 82` (NES = beam - 7, beam = shot y + 16), so the picture sits at canvas line yo = 2 (`Y0 % 8`).
- **Per-row table assignment** (`layout.json` `row_table`): canvas rows 0-5 = NES lines 80-127 use `$0000`; rows 6-11 =
  NES lines 128-175 use `$1000`. **Split line = NES 128.** Text rows above the picture (mode 6 / mode 2 lines) also read
  `$0000` (their budget is not counted yet, section 4).
- Colours (constant over the picture: the screenshot purity shows one colour per index): index 0 = BAK `$80`, 1 = PF0
  `$0E`, 2 = PF1 `$02`, 3 = PF2 `$D6`.

## 3. Colour rule (chosen here; G3 and D27/D42 applied)

BG palette 0 = nearest NES colour from `tests/data/palette_map.json` ('map' table, CIEDE2000):
`$80 -> $01`, `$0E -> $20`, `$D6 -> $19`, and `$02 -> $2D` (the nearest is `$0F` black; black is night-only, so the grey takes
the map's second choice, the D27 grey ladder). Map palette file `map_pal.bin` = `01 20 2D 19`. Tiles store the 2-bit index
(0-3) only, so colour choice does not change the tile counts. The map uses BG palette 0 for every cell; attributes are a
step 4 decision. The Atari bytes were identified by exact RGB match of the screenshot colours (`$80` = #001463 blue,
`$D6` = #008300 green, `$0E` = #F3EBF8, `$02` = #161517). No NES screenshot exists yet. **Night: no map dump or
screenshot exists**, so the palette is from one daytime map (`cl_map`); the night colours are open (tile counts do not
depend on colour).

## 4. Tile budget

| Table | Content | Used / 256 | Free |
|---|---|---|---|
| `$0000` | map canvas rows 0-5 (all states, incl. blank) | **97** | 159 |
| `$1000` | map rows 6-11 at indices 0-78 (79 incl. blank); indices 79-120 blank pad (42, free for text); `dash.chr` (109 tiles, unmodified, byte for byte) at **index 121-229** | content **188**; extent **230** | 26 after the dashboard, 42 pad before it |

- The dashboard block sits at index 121 = `IDX_DASH` of `tools/nes_road_gen.py`, the driving screen's slot, so the
  dashboard runtime units (`runtime.json`, `dash_gen.s`) keep their slots. Dashboard tiles are not deduplicated against
  map tiles (the advisor's rule: runtime-rewritten cells must keep their own CHR).
- Single table, for the record (all 9 states, no split): map picture tiles 169-178 over the 8 phases (174 at yo 2);
  map + dashboard 272-281 (does not fit). The split is needed while the dashboard shares the table.
- Worst of 8 vertical phases (yo 0-7): `$0000` 98, `$1000` extent 230 (the pad slots move with the phase). All phases fit.
- Option for the caller (not built): one table for the picture plus text would leave 78-87 entries for text (256 minus the
  169-178 picture tiles). That is only possible if the dashboard moves to `$1000`, switched at the dashboard top (the driving
  screen already switches tables there). Whether text fits is open (section 6).
- **Text is NOT counted.** The 38 codes in STAGE6_MAP_RE.md are Atari char codes, not NES tiles. At 1.5x a mode-6 char is
  12 px wide (`tools/dash_msg.py`: char i at NES x 32 + 12 i, 2 chars = 3 tiles), so the 8-px tile grid cuts glyphs
  across tiles and the tile count depends on which chars sit next to each other. Open item (section 6). Room for text:
  `$0000` 159 free entries; `$1000` 42 pad slots (79-120) and 26 after the dashboard.
- Nametable (`map_nt_states.bin`): 288 bytes per dump state (12 x 24 cells, row-major), index into `$0000` for rows 0-5 and
  into `$1000` for rows 6-11.

## 5. Files

- `assets/nes/map/map_0000.chr` (97 x 16 B), `map_1000.chr` (230 x 16 B: map tiles 0-78, blank pad 79-120, `dash.chr`
  121-229 unmodified), `map_nt_states.bin` (9 x 288 B, in `layout.json` order `nt_order`), `map_pal.bin` (4 B),
  `layout.json` (geometry, `row_table`, `row_nes_lines`, colours, counts, per-dump DL check, budget, `dash_base`).
- NES 2bpp planar tiles (plane 0 rows 0-7, plane 1 rows 0-7, MSB = left pixel), the same format as the dashboard `.chr`.

## 6. Dashboard, assumptions, open items

- **Dashboard on the map (STAGE6_MAP_RE item 6): NOT verified; assumption kept, with evidence against it being exact.**
  The map DL has the same 4-line mode-2 dashboard at `$751A` (`dl_walk`). Compared with the driving dump `cl_a` (4 x 48
  bytes at `$751A`): 110 distinct codes on each side, map-only `$2B`, driving-only `$35`. The CHBASE `$70` font
  (`$7000-$73FF`) differs in 26 bytes, all in glyph codes 103-106 (103-105 are used on both dashboards). So the dashboard
  glyphs are state-dependent and the map state is not one of the driving states the dashboard tiles were built from.
  Open: render the map dashboard (`tools/dash_atari.py`) and check that `dash.chr` covers it, before step 4 relies on it.
- The NES dashboard tiles (`dash.chr`, 109) are the M1_user set; the STAGE6 document's 108 is the older count.
- Text (open): the map text rows (mode 6 at `$0900`, mode 2 at `$09A3`) and the status line need a NES text layout (12-px
  glyphs at 1.5x, G4-style rule). Count the tiles per string set (city names, digits, FROM/TO, ET/MPH, the 14 status
  strings) with the `dash_msg` rule before the step 4 budget.
- Marks: the 9 dumps cover marked and unmarked states; the worst case over the dumps is in the budget. A full per-leg check
  needs the marks of every leg (not in the dumps).
- Bitmap bytes `$14E0-$1FFF` over the 9 dumps (vs `cl_map`): the picture lines that change are 4-6, 15-17 (marks) and
  56-58 (3 bytes in each of the other dumps; `tourfin` also 59, 12 and 9 bytes). Nothing is written past the picture's last
  line (`$2000`). Lines 56-58 also change on the snow / fog / rain dumps, so the change is not only the Tour or leg marks. Their cause (the
  horizon or message blit of STAGE6 subsystem 3, or a leg-start write) is not identified. The STAGE6 "rows 86-88" claim
  does not appear in these dumps at stride 32.
- Vertical phase: `Y0 = 82` follows the NES = beam - 7 rule of the road; step 4 may move it. The budget holds for all 8
  phases.
- Consequence for STAGE6_MAP_RE.md (not edited, outside this builder's ownership): section 3 counts (261, 271-275, 172/104
  split) were measured on the 40-byte stride and are invalid. Subsystem 3 ("rows 86-88 overwritten at leg start", overlap with
  the road bitmap) is also based on the 40-byte stride; with stride 32 the map ends at `$2000`, so the overlap claim must be
  re-checked on the dumps. The split here (rows 0-5 / 6-11) uses the new numbers.
- Not done in this step: no src/ change, no build.ps1 change, no emulator run.
