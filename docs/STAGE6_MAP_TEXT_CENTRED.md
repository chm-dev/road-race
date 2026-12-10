# Stage 6: map text 1:1 centred, and the default destination at the leg end (build 2026-12-10)

User requests: text as mockup `shots/map_scale2/C_2x2_smalltext_legend.png` without its BEHIND row, rank only, road
conditions in another colour (yellow, as the speed needle), and one blank text row before the conditions row. Plus the
known gap S1 (default destination only). Built, checked on the host and in Mesen; **not play-tested**.

## 1. Text layout

| NT row | Screen lines | Content | Columns | Colour |
|---|---|---|---|---|
| 2 | 16-23 | rank `YOU ARE NOW IN nTH PLACE`; blank until the first leg end | Atari template (27 cells) from column 2: `Y` at x 24 | green |
| 3 | 24-31 | `ET 000:00    MPH 000` | the Atari's 24 cells, columns 4-27 | labels white, digits green |
| 4 | 32-39 | `FROM: <city>` | same | same |
| 5 | 40-47 | `TO : <city>` | same | same |
| 6 | 48-55 | blank (the user's margin) | | |
| 7 | 56-63 | road conditions / status (all indices, incl. 5 and 6) | trimmed and centred (section 1b) | yellow |

- Glyphs: the OS font, 1:1, the mockup's own. ET, FROM, TO and conditions are on the mockup's lines (24-47; conditions
  48 -> 56 because of the margin). The rank moved from line 8 to line 16 (BEHIND's place). Lines 64-79 are plain sea.
- Yellow: the mph needle is NES `$28` (`assets/nes/dashboard/M1_user/dash_pal.bin`). `MAP_COND_COL` in
  `tools/nes_map_screen_2x1.py`. Palette 0 has no free index (2 = the flashing crosses), so NT rows 6-7 use BG
  palette 3 (attributes `$23C8-$23CF` = `$F0`), which already holds `$10 $28 $28` for the dashboard. The glyph tiles are
  the green ones (colour 3): no extra tiles. Because the entry is shared with the dashboard, another colour for the row
  would need another solution than changing the constant.
- Writers of BG palette shadow +0..+15 on map frames: only `mapscreen.s` (upload, and `map_flash` on +2). `_ds_msgcol`
  (+9) is called only from `rd_colours`, which returns on pending frames. Mesen: `$3F0B`, `$3F0D-$3F0F` constant
  (`$26 $10 $28 $28`) on 560 pending frames.
- `$0000`: 171 of 256 tiles (was 241): picture 123, glyphs 38, white labels 9, hit tile.
- Transfer: two lists (rank, ET, FROM = 109 B; TO, conditions = 73 B) instead of three, gated (section 1a).
- Rank and conditions are independent (`g_row` is gone). `g_place`: 0 = blank (`map_reset`), 11 at every leg start (the
  Atari's `$BA32-$BA3B` writes the 11TH template back), computed at the leg end of a player game.

## 1a. Fixed: text lists drained past vblank (stray cells on the road after a map visit)

Present in the previous build too. The NMI has no room for a text list next to dashboard stripes or a skyline upload; the
drain then ran into the pre-render line and scanline 0, where `$2007` writes go to wrong addresses (NT1). Stray dashes
and glyph pieces stayed in the sky, over the message line and on the road while driving.

- Fix (`tx_write`, bank 6): a part is written only when the logic frame just done was the dashboard frame (`g_2F` bit
  7), the stripe queue is empty and no skyline upload runs. The text appears a few frames later.
- Mesen stress run (10 leg ends with constant re-picking, Lua callback on `$2007` writes from the drain): previous ROM
  350 of 26,240 writes outside vblank; new ROM 0 of 15,360, the latest on line 256 (vblank ends after line 260).
- `nes_map_chr_check.py` now also requires NT1 on the map and after both restores to equal boot.

## 1b. Status strings: scroll padding trimmed (user, 2026-12-10)

The Atari strings are padded with spaces and dots for its scroller. The generator (`centre_status`) strips both ends and
centres the rest; wording and sentence punctuation are unchanged. All fit in 32 columns. An odd length sits half a
column (4 px) left of centre.

| Index | Atari (32 cells) | NES text | Chars | Column |
|---|---|---|---|---|
| 0 | `  NORMAL ROAD CONDITIONS AHEAD  ` | `NORMAL ROAD CONDITIONS AHEAD` | 28 | 2 |
| 1 | `......  SELECT NEXT CITY  ......` | `SELECT NEXT CITY` | 16 | 8 |
| 2 | `   SELECT CROSS COUNTRY ROUTE   ` | `SELECT CROSS COUNTRY ROUTE` | 26 | 3 |
| 3 | `..... SELECT STARTING TIME .....` | `SELECT STARTING TIME` | 20 | 6 |
| 4 | ` YOU ARE NOW IN 11TH PLACE BEHIN` | `YOU ARE NOW IN 11TH PLACE BEHIN` | 31 | 0 |
| 5 | ` DISQUALIFIED: TIME HAS RUN OUT ` | `DISQUALIFIED: TIME HAS RUN OUT` | 30 | 1 |
| 6 | `RACE COMPLETED: CONGRATULATIONS!` | unchanged | 32 | 0 |
| 7 | blank | blank | 0 | |
| 8 | `  SNOW WARNING: ICY ROAD AHEAD  ` | `SNOW WARNING: ICY ROAD AHEAD` | 28 | 2 |
| 9 | `FOG WARNING: LIMITED VISIBILITY ` | `FOG WARNING: LIMITED VISIBILITY` | 31 | 0 |
| 10 | `. WARNING: THIS ROAD CONDEMNED! ` | `WARNING: THIS ROAD CONDEMNED!` | 29 | 1 |
| 11 | ` RAIN ALERT: WET,SLIPPERY ROAD! ` | `RAIN ALERT: WET,SLIPPERY ROAD!` | 30 | 1 |
| 12 | `. WARNING: STEERING TEST AHEAD .` | `WARNING: STEERING TEST AHEAD` | 28 | 2 |
| 13 | `.ROAD CONSTRUCTION: LANES CLOSED` | `ROAD CONSTRUCTION: LANES CLOSED` | 31 | 0 |

The NES can reach 0, 5 and 8-13; 6 needs the race end (not ported); 4 is the start of the Atari's place text (its cut
word is in the original table) and is never shown. Check: `nes_map_text_2x_check.py` trims the ROM strings on its own
and compares 14 table rows and the VRAM rows. Screenshots: `shots/map_text_centred/status_6_longest.png`,
`status_13_trimmed.png` (index forced in Mesen).

## 2. Default destination at the leg end

- Listing: `leg_end` ends `$A6CD LDA #$07 / JMP map_select_dest` (all paths). Port: `map_btn` ends `jmp map_boot`
  (the same code as the boot pick), after `flow_leg_end`; it also clears `g_C9` (`sub_8000 $8025`).
- Player game: `($07 | 4) & $0F & $FF` = 7 always matches a direction, and all 25 cities have an entry for it, none to
  itself. "Right not available" does not happen.
- Timeout (`$5C = 0`): the AND gives 0, no direction: no pick. `$3D` stays the unreached city (arrow and TO show it, as
  `race_end_check` draws them), status 5 stays, A does nothing. The rank row shows `11TH PLACE`, which is what the
  Atari's status scroller holds after a timeout (dumps `timerout_b/c`).
- Model: `map_select_dest` and `status_index` in `tools/nes_flow_model.py`. Against the Atari dumps: `arrive_b`,
  `arrive_c`, `cl_map` (14 -> 9: `$3D`, `$A8`, `$3A/$39`, `$F3/$F4`, `$37/$38`, status line) and `timerout_b/c` (no
  pick): 5 cases, 0 mismatches.
- A second, independent Atari case: `shots/map_flash/map_flash.json` `C_after_leg_poke` shows 6 -> 7 (San Francisco ->
  Salt Lake) with no stick input. The NES default trace reaches the same leg end: `$3C` 6, `$3D` 7.

## 3. Checks (final ROM, Mesen NTSC)

| Check | Result |
|---|---|
| `tests/host_map_text.ps1` | 1.0x model checks; Atari RAM rows 88, generator tiles for 27 cities, 5 rows against the mockup image: 0 mismatches. 56 dump name fields belong to a city other than `$3C/$3D` (poked dumps); the drawn city is used |
| `text` trace | 67 cases (before 63: added boot, rank 0, one status reset and the mockup state), 0 mismatches, NT rows 0-9 and attributes |
| `place` trace | 11 leg ends (ranks 1-11, against `field_place_model`) and 11 picks, 0 mismatches |
| `mph` trace | 5 leg ends, 0 mismatches |
| screenshot `text_mockup_state.png` | lines 0-79 equal the expected pixels and colours (80/80 lines) |
| `nes_map_screen_2x1_check.py`, marker, `nes_map_chr_check.py` | PASS; bank 0 after the first restore 0 of 512 differ; NT1 at `map1`, `restored1`, `restored2`: 0 bytes differ from boot |
| `nes_flow_trace.mjs` + check | legs start with a plain A; 577 driving frames, 16 timer ticks, leg_end 15, default 23, start 3, no_start 62 (A held through a leg end; A after a timeout), timer_out 3: 0 mismatches; a category with 0 cases fails |
| `host_flow.ps1`, `host_map_tiles.ps1` | PASS |

**Unchanged picture, sprites, dashboard:** `pending_a`, `flash_dim`, `pending_pick` and the 31 marker shots against the
pre-change shots (`shots/map_text_centred/before/`): 0 differing pixels from line 80 down, on the final ROM. `pending_b`
differs by design (the default pick): 60 px in x 26-75, y 118-126 (arrow) and 106 px in x 113-151, y 184-206 (dashboard
timer / miles); its picture check (sprites masked from OAM) gives 0 px differing.

**Driving shots:** `driving` and `road_after_map_1` differ from the pre-change shots on line 178 only (the road's
palette-write line, the known timing-dependent dashes, `STAGE6_MAP_2X1_BUILD.md` 6.5). The old ROM reproduces its own
shots exactly, so the difference comes from the build; the cause is not isolated (the one measured difference before the
first leg is `_rd_overruns`, 1 old vs 0 new from boot). `road_after_map_2` also has other traffic and message-colour
phase, presumably from the changed leg-end flow. The map's dashboard (lines 176-207) is unaffected.

`tools/nes_map_screen_trace.mjs start boot_repick` (A after a leg starts the default destination: 14 -> 9) ran as
expected. The `real` and the other `start` sequences were not run.

## 4. Budgets (`roms/road_race.map`)

Fixed bank 39 B free, `_FIXHI` 18 B, bank 0 33 B (all unchanged); bank 5 4,671 B (was 4,667); bank 6 5,219 B (was 4,258); RAM 228 B; ZP 19 B.
RAM layout is unchanged on purpose: the freed bytes are kept as spares in `map.s` / `mapscreen.s`, so no later variable
moves (11 B can be reclaimed).

## 5. Deviations and open points

1. The Atari shows status and place in one scrolling line; here two static rows (user).
2. No BEHIND name (user). The dots after `1ST PLACE` are scroller filler and are dropped.
3. Ranks 1-9 keep the Atari template's double space (`IN  1ST`), so they are not exactly centred.
4. `race_end_check` is not ported: at the goal city the NES gets a default pick and can drive on, where the Atari shows
   RACE COMPLETED (step S4 of `STAGE6_RACE_END_DESIGN.md`).
5. A leg end takes 2 frames (place and MPH) before the map is pending.
6. The smoke suite was not run. `tools/nes_map_text_2x_check.py` keeps its old name but checks the new layout.
7. `src/nes/gen/map_text_tab.s` (`_map_text_idx`, 256 B in bank 5) has no reader left in `src/`; it is still built and
   regenerated by `host_map_text.ps1`. It can be removed together with that step.
