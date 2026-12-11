> **Superseded (2026-12-10):** the map is now 2x1 with 1:1 centred text. See `STAGE6_MAP_2X1_BUILD.md` and `STAGE6_MAP_TEXT_CENTRED.md`. Kept for history.

# Stage 6 step 4: map screen (builder output, 2026-12-09)

Playtests waived (user, 2026-12-09). Verified by the host byte check and a Mesen trace with a screenshot compare
(section 4). Built work is `[~]`, not `[x]`.

## 1. What is on screen (pending frames)

- **Picture:** the map picture at x 32-223, y 80-175 (1.5x, `assets/nes/map`, state cl_map), in NT0 cols 4-27,
  rows 10-21. Rows 0-5 read `$0000`, rows 6-11 read `$1000` (split at NES line 128).
- **Not built:** the ET/MPH/FROM/TO text (sections 3), the status line (NES 70-77, scroller), the place line, the
  dashboard (rows 22+: blank, universal colour), the dial, route marks, the destination marker (section 3), the
  flags of the map's own sprites.

## 2. Mechanism

| Piece | Where | Note |
|---|---|---|
| Dispatch: pending -> map frame, else `rd_kernel` | `_map_or_rd_kernel` (`mapscreen.s`, `_FIXHI`); `main.c` calls it | same position in the loop |
| Map frame kernel (mode 4) | `map_split` (`mapscreen.s`, bank 5) | waits for the previous frame's sprite-0 hit to clear, then for the hit on line 127; PPUCTRL `$B8` (BG `$1000`) |
| Sprite-0 hit | OAM 0 = tile 33, row 5, x 232, y 121 | the hit cell NT0 (15,29) = tile 122 (ground copy in `$0000`, untouched) with palette 3 colour 1 = universal (invisible) |
| OAM builders | `main.c` calls `map_or_oam_kernel/wait`: skipped on pending | the car and traffic sprites are not drawn on the map |
| Upload (mode 5) | `map_upload_entry`: display off, `map_upload`, display on | on boot and on each leg end (`_map_req`) |
| Restore (mode 6) | `map_restore_entry`: display off, `map_restore`, display on, then `road_leg_start` | road NT0 (1024 B), scroll 16/10, PPUCTRL `$B9`, OAM 0 = road hit (y 53) |
| Road palette | `rd_colours` (road_live.s) returns at once on pending | the map palette (`map_pal`) stays in the shadow |

Bank placement (CHR bank 0, the mapper-30 register): the map's `$0000` tiles 0-96 and `$1000` tiles 0 and 44-121 (tile n
to n+43, `tools/nes_map_screen.py`). The road never shows bank 0 `$0000` (the band is bank 1 `$0000`); `$1000` 32-43
(sprite-0 hit, fuel marker) and 122-254 (dashboard) are not written. So the road restore is NT0 only.

## 3. Text and the Atari ET source (verified, decision (d))

- **ET digits:** the Atari reads `$71-$73` (the ET clock) in `sub_7A14` (`docs/atari_disasm_4000_7fff.txt` line 1167,
  `LDA $0071,Y` in a loop, output to `$0904-$0909`). It does NOT read the leg timer `$37/$38`. The NES port has no ET clock
  (no `g_71`, no `clock_update`), so ET cannot be built from RAM yet: the ET cells are blank.
- **MPH:** `avg_mph` is not ported: blank.
- **FROM/TO:** the city names (`city_name_lo`, `$80B3`) are not generated on the NES: not built.
- **Destination marker (required by the brief, NOT built):** `race_end_check` `$B99F` writes `tab_9328` (5 B) at
  `tab_9516[city_to]` (`docs/atari_disasm_8000_9fff.txt` lines 1598, 1688). The NES needs the city coordinates from that
  table and a sprite or NT update: the next step.

## 4. Verification (run 2026-12-09)

| Command | Result |
|---|---|
| `python -I -B tools/nes_map_screen.py` | PASS: `map_screen_data.s` byte-exact (map_nt 1024, map_chr0 1552, map_chr1 1264, map_pal 4, map_rd_nt0 1024) |
| `.\build.ps1` (default `-ChrBank 1`) | OK, 131,088 B, mapper 30 |
| `node tools/nes_map_screen_trace.mjs` | 347 frames, one Mesen (`:9100`, stopped after) |
| `python -I -B tools/nes_map_screen_check.py build/map_scratch/mesen_map.json` | see below |

Mesen (VRAM read with `readBytes(..., 'NesPpuMemory')`):
- pending NT0 `$2000` (1024 B) == the map image: 0 mismatches; CHR `$0000` tiles 0-96 == `map_0000.chr`: 0 mismatches;
  CHR `$1000` tile 0 blank and tiles 44-121 == `map_1000.chr` 1-78: 0 mismatches (both boots and the re-upload).
- driving NT0 == `rd_nt0` after the restore, except rows 12-13 (bytes 384-447): those are the leg's mesa set written by
  `road_leg_start` (`sky_load_mesa`) after the restore: 0 mismatches elsewhere.
- Screenshot (`shots/map_screen/pending_a.png`, `pending_b.png`): the whole screen matches the expected render (NT image,
  split at line 128, palette labels): 1.0000 of 61,440 pixels; colour purity 1.0 per label (`#FFFEFF`, `#4F4F4F`,
  `#388700` for the palette 0 colours 1-3, `#002A88` universal). Mismatching lines: none.
- State trace (`build/map_scratch/mesen_map.json`): pending at boot (ctrl `$A8`, scroll 0); pick at f123; leg start at
  f165 (pending 0), restore at f168 (ctrl `$B9`, scroll 16); leg end at f226 (`_map_req` = 1), re-upload done at f230
  (`_map_req` = 0, ctrl `$A8`, scroll 0).

Upload cost: the copies are about 3,840 bytes of `$2007` writes (NT 1024, CHR 1552 + 1264 + 16) in straight-line page loops,
about 16 cycles per byte (estimate from the loop: `lda abs,x` 4, `sta` 4, `inx` 2, `cpx/bne` 5, plus the loop-free
calls), roughly 61,000 cycles = about 2 NTSC frames. Measured: 4 frames from `_map_req` = 1 to 0, including the two
frame waits of `display_off`. Not measured in cycles (no cycle callback was run).

Split: the write lands in the hblank after the line-127 hit. The image check (every screen line matches, rows 127 and
128 included) shows the split is exact at line 128. The write time was not measured in cycles.

## 5. Budgets (`roms/road_race.map`, after this step)

| Area | Before | After | Note |
|---|---|---|---|
| fixed bank free below `_ROADTAB` | 53 B | 36 B | `main.c` calls (17 B); the stubs are in `_FIXHI` |
| `_FIXHI` free to `$FFFA` | 116 B | 63 B | 4 stubs + `map_or_oam_*` + upload/restore entries (53 B) |
| bank 0 `_ROADINIT` free | 33 B | 33 B | unchanged |
| bank 5 free (roadside bank) | 7,238 B | 1,649 B | map data 4,868 B + copy loops + map code (5,589 B) |
| RAM `$0300-$05FF` free | 354 B | 353 B | `_map_req` |
| ZP free | 19 B | 19 B | no zero-page temporaries (the zero page is full) |

## 6. Stand-ins and open items

1. Destination marker, text (ET/MPH/FROM/TO), status line, dial, marks, dashboard on the map: not built (section 1).
2. ET needs the ET clock `$71-$73` (not ported), MPH needs `avg_mph`.
3. The map's NT0 cell (15,29) with palette 3 is a sprite-0 hit device; keep it when the map gets text.
4. Night palette: not measured (the day map palette only).
5. The restore writes NT0 only; NT1 (the road's right half) is never touched by the map.

## 7. User bug reports (2026-12-09): marker position, leg start

**A. Marker outside the map (fixed, playtest waived).** Cause: the marker's NES y used "NES y = raw y + 26" (a picture
top at raw 56), so every marker sat about 18 lines low, in the sea below the coast (Y = lo + 9). Fit of the Atari map
frame (`scratchpad marker/A_map_to14.png`, 336x224 raw) to the NES map frame (`shots/map_screen/marker_c14.png`), land
masks: agreement 0.92 at NES x = 1.75 + 0.75 x raw and NES y = 8.25 + 1.005 y raw, so NES y = raw + 8. The RE's Atari
P2 positions agree: city 6 (raw y 113-117) = NES 121-125, city 14 (raw 131-135) = NES 139-143. Fix: OAM Y = lo - 9
(`tools/nes_map_screen.py` marker_geometry; regenerated `gen/map_screen_data.s`, only `map_mk_oy` changed).
- Before (OAM Y + 1 = top line): city 0 at 105, 14 at 157, 6 at 139, 12 at 158, 18 at 161, 20 at 174 (rows 176-178 in the
  dashboard), 24 at 183 (fully below the picture, which ends at NES line 175).
- After: tops 87 (cities 0, 25) to 165 (city 24, the lowest); all above line 176; city 26 hidden (Y $F0, tab_94AD = 1 is
  off the map).
  Screenshots `shots/map_screen/marker_c00.png` .. `marker_c26.png` (the after set; the before set was overwritten).
- Still unverified: the 1-line uncertainty of the fit (the sprite top is lo - 8 +/- 1) and the city names (no name
  check of the arrows against the cities).

**B. Leg start (2026-12-09, user's rule: throttle A).** On the map the leg starts on a plain A press (new edge: A down
this frame, up the previous frame) while a destination is picked (`g_map_pick`): `map_frame` (map.s) clears `g_map_pend`
and sets `_rd_leg_req`. Without a pick, A does nothing. SELECT+A on the map does nothing. A held through the pick does not
start by itself; a fresh A edge after the pick is needed (the RE does not say whether the Atari FIRE is level or edge).
SELECT+A while driving is still the arrival stand-in (placeholder): it ends the leg; A alone is the throttle. Pad bits
(road_live.s): A $80, B $40, SELECT $20, START $10, UP $08, DOWN $04, LEFT $02, RIGHT $01 (read through $4016).
Earlier attempt (SELECT+A start, plus a SELECT-while-A-held chord) was removed. Checks (Mesen, one run each):
`node tools/nes_map_screen_trace.mjs start {pick_then_a|selA_map|a_held_pick|drive_sel_a_held}`, `... real`, the default
trace (leg start by A) and `tests/host_map_screen.ps1` (PASS).
- **2026-12-11 correction (code is the truth, `rd_placeholder` / `map_frame`):** on the map a held SELECT runs a normal
  map frame (`rd_placeholder` falls through to the stick/map-frame path, "on the map SELECT is the starting time"), so
  **SELECT+A does start the leg** — through `map_frame`'s A-bit edge. "SELECT+A on the map does nothing" applies to the
  mode-1 leg-end handler (`map_btn`) only; SELECT+A while driving remains the leg-end shortcut. Also: START release on
  the map opens the route view (`st_map_input`, `PAD_START`, user decision 2026-12-11 — not SELECT).

**A2. Marker shape and dot (2026-12-09, user decision).** The arrow must sit directly under the city dot with the Atari
shape. The Atari P2 bytes (0F 07 07 0D 18) are MSB = leftmost colour clock: clock c at raw x = 116 + 2c, which gives the
Atari runs exactly. The old NES tile was LSB = leftmost (flipped). Now NES pixel j = clock 3 + floor(2j/3), lit when bit
(7 - clock) is set (tile rows 3F 1F 1F 3B E0). The dot is the white cross of the city: raw centre x = 2 * HPOSP2 - 71.5
(cities 6 and 14, the same offset from the arrow: 5.2 raw px). x = round(dot - centroid), NES dot = 1.75 + 0.75 raw,
centroid = 4.25 px of the tile. Result: city 14 OAM X 94 -> 97 (arrow centroid 96.75 -> 101.25, dot 101.1); city 6 OAM X
52 -> 55 (55.55 -> 59.24, dot 59.1). Residual +0.13 / +0.12 px. Y unchanged. Comparison: shots\map_screen\marker_c14.png,
marker_c06.png; scratchpad x_dot_compare.png (Atari crop next to NES crop).
Note: in the Atari frame the arrow itself sits 5.2 raw px (about 3.9 NES px) left of the dot centre, so the "under the dot"
placement is the user's reference, not a copy of the Atari arrow position.

**B2. Boot pick (2026-12-09, user).** At boot the arrow is on city 14 and that is a real pick: `_rd_reset` calls map.s mode 8
(`map_boot`, after `_rd_state_init`) = map_select with the stick RIGHT nibble $07 from city 12, so `g_map_pick` = 1 and the
leg data are map_select's own (F3/F4 = 0834, timer 37/38 = 20/08). A plain A press starts the boot leg LA -> Albuquerque
(Mesen: pend 1 -> 0 at frame 120, road control $B9 by 125). After a leg end the pick is 0: A does nothing until a stick
pick; Albuquerque cannot be re-picked from Albuquerque (neighbour rule), so the re-pick test uses city 8 (UP).
