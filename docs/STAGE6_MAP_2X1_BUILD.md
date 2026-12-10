# Stage 6: map 2 x 1, arrow, start ring, flashing (build 2026-12-10)

User decisions built here: option B of `STAGE6_MAP_SCALE2.md` (2x horizontal, 1x vertical, with the dashboard), the
arrow in the Atari place, start ring and flashing as on the Atari (`STAGE6_MAP_FLASH_RE.md`). No vertical resampling.
Built and checked on the host and in Mesen; **not play-tested**.

## 1. Layout

| Item | Built as |
|---|---|
| Picture source | the 2848 bytes at `$14E0` of `cond_snow_map_ram.bin`, identical to `shots/map_flash/pic_first_map.bin` (`cl_map` had Albuquerque marked visited) |
| Picture | 256 x 89 at NES lines 82-170; NT0 rows 10-21 (lines 80-175). Altirra screenshot (x, y) = NES (x - 40, y + 9) |
| Split | `$0000` lines 80-135, `$1000` lines 136-175; sprite 0 hits on line 135 (OAM Y 127), hit cell NT0 row 16 col 29 |
| Text, status, place rows | unchanged from O7 |
| Dashboard | NT1 rows 14-17 at lines 176-207 (as the mockup, 3 lines above the road's 179); lines 208-239 black |
| `$0000` | 241 of 256 tiles used (picture 123 incl. blank, text 78, status glyphs 39, hit tile 255) |
| `$1000` | picture 70 tiles in slots 1, 10-31, 44-90; 2-3 hit pair; **4-9 must stay blank** (NT1 rows 18-21 below the dashboard use them); ring 114-117; arrow 118-121 |
| Arrow | player 2 bytes `0F 07 07 0D 18`, bit 7 leftmost, 2 px per clock; OAM 60-61 |
| Ring | player 3 bytes `1C 22 41 41 41 22 1C`, 14 x 7 px; OAM 62-63; sprites per line at most 5 |
| Upload | 6,880 B display off (NT 1024, `$0000` 4096, `$1000` 1760); the restore is the same size. `_map_req` stays set 5 frames at a leg end (project rule 7 deviation, as before) |

## 2. Flashing (`map_flash`, `mapscreen.s`; phase from `_sys_time`)

| Element | Palette entry | Colours | Period |
|---|---|---|---|
| Arrow | shadow +19 | `MAP_ARROW_LIT` $28 / `MAP_ARROW_DIM` $08, 4 frames each | 8 |
| Ring | shadow +20 | `MAP_RING_LIT` $35 / `MAP_RING_DIM` $07, 8 frames each | 16 |
| Visited crosses (picture value 2) | shadow +2 | `map_cross_tab[(t & 255) >> 1]` | 256 |

- `map_cross_tab` (bank 6, 128 B) is `_rd_a2n` with its 10 `$0F` entries replaced (user rule: black only for night).
  The replacements are `CROSS_DARK` in `tools/nes_map_screen_2x1.py` (per Atari hue: 0 -> $2D, 1/B/C/D/E -> $09,
  2/F -> $07, A -> $01).
- Writers of the palette shadow (25 bytes: +2 and the sprite entries +13..+24): `rd_colours` returns early while
  pending, `_oam_car` and `oam_traffic` are skipped (`map_or_oam_*`), `_ds_boot` runs before the first upload. On the
  road, `rd_colours`, `_oam_car` (+19, +20) and `oam_traffic` (+22) take their entries back.
- No text or status tile uses BG palette 0 colour 2 (the generator fails if one does); NT1 rows 14-23 use palettes 1-3.

## 3. Fixes found on the way

- **CHR restore:** `map_chr_restore` wrote zeros to `$0000` tiles 206-254; `road_init` puts ground copies there
  (122-254). The old sky check assumed the same wrong range. Now `MAPD_GROUND_N` comes from `road_gen.h`.
- **First dashboard line:** the split re-enabled rendering at dot 43-62 of the first dashboard line, so that line was
  mostly missing (O7 too; the mockup copied it). Rendering now goes off inside line 175 (plain sea), the `$2007` write
  lands at line 175 dot 255-274 and rendering is on at dot 300-319. `MS_DLY_Y/X` = 4 / 224. Line 175 measured in 35
  screenshots (31 marker shots and 4 map shots): all sea. On paper, a write at the earliest dot could tint the last 2 px
  (`$3F01`, white, is shown for a moment while rendering is off); not seen. Not verified: rendering is on at dot 319 at
  the latest and the first fetch for the next line is at dot 321, a 2-dot margin measured in Mesen only.

## 4. Checks (final ROM, Mesen NTSC)

| Check | Result |
|---|---|
| `tests/host_map_tiles.ps1` | picture rebuilt from the written files: 24,576 px, 0 differ |
| `nes_map_screen_2x1_check.py` | upload: 0 tiles / bytes differ; picture 3 screenshots x 22,784 px: 0 differ (sprites excluded); dashboard vs VRAM 0 px differ; lines 208-239 black |
| flash (same tool) | 560 pending frames of PPU palette $02/$19/$1A: 0 mismatches against `sys_time - 1`; OAM visible = 0, 60-63 |
| `nes_map_chr_check.py` | boot dump taken before the first upload. After restore 1: 0 of 512 bank-0 tiles differ; restore 2 and driving: 3-7, all the dashboard's own tiles; bank 1 unchanged on the map; NT0 equal (rows 12-13 = mesa set while driving) |
| `nes_map_marker_2x1_check.py` | 4 (to, from) pairs vs Altirra screenshots (14/12, 6/12, 7/6, 9/14): arrow 30 px and ring 32 px, 0 missing, 0 extra; 26 arrows touch a cross, 26 rings centred on one; city 26 hidden |
| `nes_map_text_2x_check.py` | 63 text cases, 11 leg ends, 5 MPH cases: 0 mismatches |
| `host_map_text`, `host_flow`, `host_pump` | PASS |

`tests/host_map_screen.ps1` runs the generator check and the four tools above on the JSON files of the trace
(`node tools/nes_map_screen_trace.mjs`, `... chr | marker | text | place | mph`). One `chr` trace run failed with a
script error that was not captured; the next four runs passed. Smoke suite and flow trace: not run.

Budgets (`roms/road_race.map`): fixed bank 39 B free, `_FIXHI` 18 B, bank 0 33 B, bank 5 4,667 B, bank 6 4,258 B,
RAM 228 B, ZP 19 B.

## 5. Against the mockup `shots/map_scale2/B_2x1.png`

Same text rows, picture lines and dashboard position. Differences: arrow in the Atari place (mockup: centred); the
mockup shows another state (Albuquerque to St. Louis); the Albuquerque cross is white; the dashboard's first line (21 px)
is now correct.

## 6. Deviations and open points

1. Route marks are not ported: only the Los Angeles cross (part of the picture) cycles. After a leg the ring moves to
   the new city, but its cross stays white (on the Atari it starts cycling).
2. **Main fidelity gap found (flow, `map.s`; not changed here):** after a leg the Atari already has a next destination.
   `shots/map_flash/map_flash.json` `C_after_leg_poke`: `city_from` 6, `city_to` 7, screen "FROM: SAN FRANCISCO / TO:
   SALT LAKE", with no stick input after the arrival (arrival reached by poke). The NES shows TO = FROM with the arrow on
   the ring city and waits for a pick (A does nothing, user rule). One capture only; the Atari rule that chooses the
   city was not traced.
3. The dim arrow ($08) is hard to see on the green land; the Atari's is near black.
4. HANDOFF open item 4 (message line differs after a visit): the message tiles equal boot right after the restore, so
   the map does not damage them. The likely cause is the message colour cycling with the frame counter (not tested).
5. The coloured dashes on road line 178 are not from the map: a Stage 4 screenshot (`shots/stage4/`) has them too.
6. Night emphasis on the map and real hardware: not checked.

## 7. Files

- New: `tools/nes_map_tiles_2x1.py`, `tools/nes_map_screen_2x1.py`, `tools/nes_map_screen_2x1_check.py`,
  `tools/nes_map_marker_2x1_check.py`, `tools/nes_map_chr_check.py`, `assets/nes/map2x1/`, this document.
- Changed: `src/nes/mapscreen.s`, `src/nes/gen/map_screen_data.s` (generated), `tools/nes_map_screen_trace.mjs`
  (`chr` mode, flash sampling, ring), `tools/nes_map_text_2x_check.py` (new generator), `tests/host_map_screen.ps1`,
  `tests/host_map_tiles.ps1`.
- Kept for reference, no longer run: the O7 tools (`nes_map_tiles_2x.py`; `nes_map_screen_2x.py` now refuses to write;
  `nes_map_screen_2x_check.py`, `nes_map_marker_check.py`, `nes_map_dot_search.py`, `nes_map_sky_check.py`),
  `assets/nes/map2x/`.
