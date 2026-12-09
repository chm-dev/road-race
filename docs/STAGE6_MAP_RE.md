# Stage 6: map screen and game flow (RE spec, 2026-12-09)

Scope: the Stage 6 subsystems of `PORTING_PLAN.md` (map screen, route select, leg end, results, game over, U.S. Tour,
start screens). Spec only: no code, no existing doc edited. Tags: **[S]** = fully derivable from the disassembly plus the
stored RAM dumps (a host model can check it); **[L]** = needs a live trace (timing or transitions). Atari addresses are
6502. Disassembly: `docs/atari_disasm_a000_bfff.txt`, `docs/atari_disasm_8000_9fff.txt`, `docs/atari_disasm_4000_7fff.txt`.
Spec sections cited as "RE 5b" etc. are `docs/ATARI_RE_SPEC.md`.

## 0. What was run (evidence)

- **No new Altirra trace was run in this pass.** Evidence is the static disassembly, the existing RAM dumps and the
  traces already recorded in `docs/ATARI_RE_SPEC.md` (5b, 5c, 5g, 5k) and `docs/STAGE5_TOD_RE.md`.
- RAM dumps (single snapshots, 49,152 bytes each, `$0000-$BFFF`) in `build/state_trace_scratch/`: `cl_map_ram.bin`
  (map after START), `cond_snow_map_ram.bin` (same screen, snow leg; the other `cond_*_map_ram.bin` have the same picture),
  `tourfin_map_ram.bin` and `tourfin_map0_ram.bin` (map after a Tour leg, by poke). Frame counts are not recorded in the
  dump names; the cited traces are `tests/data/re_tour_finish.json` and `build/state_trace_scratch/finish.json`,
  `timerout.json`, `arrive.json` (RE 5b).
- Host scripts (scratchpad, not in the repo): DL decode, 1.5x tile count, split search, picture diff. Results in
  section 3 and 4.
- Picture diff over `$14E0-$22C7` (3,560 B): `cl_map` vs `tourfin` differ in 44 bytes (map lines 3, 4, 12, 13, 45-47,
  86-88: marks and the blit); `cl_map` vs `cond_snow` in 35 bytes (lines 45, 46, 86-88); `tourfin` vs `tourfin0` in 3
  bytes (lines 12-13). The picture is not rebuilt between legs.

## 1. Subsystem table

| # | Subsystem | Atari code and state | What the player sees | NES gap | Tag | Verify |
|---|---|---|---|---|---|---|
| 1 | Map screen layout: DL, picture, text rows | `warm_start` copies `tab_95EA` to DL `$0700` (19 B). DL: 3 blank 8-line runs, mode 6 text LMS `$0900` (lines 29-33), mode 2 line LMS `$09A3` (line 41), **mode E bitmap LMS `$14E0`, 89 lines x 40 B** (lines 46-134), mode 2 dashboard LMS `$751A` (4 lines), JVB `$0700`. 209 scanlines | US map picture, FROM/TO, ET/MPH, status line, dashboard, dial | no map screen; picture needs G5 tiles | [S] | host tile model vs `cl_map_ram.bin`; screenshot `shots/atari/survey/map.png` in Mesen |
| 2 | Route marks and destination marker in the picture | `map_mark_leg $8155` ORs leg marks into the bitmap (`tab_93FA/tab_9415` pointers, masks `tab_1086/1089/1096`), called at leg end and START/OPTION (`$A40E/$A416/$A508/$A695`). Dial: `map_clock_dial $83F9`, written at `$1DA3 + $20*row` (only from `sub_8000`, RE 5c). Destination marker: race_end_check writes `tab_9328` (5 B) at `($CB)` = `tab_9516[city_to]` (`$B99F`) | marks accumulate across legs; the dial shows the hour of the last leg start | marks change the tile set per leg (section 3: +10 tiles); no marks | [S] data, [L] per-leg change | picture diff over legs (the existing dumps show it, section 4); a live multi-leg trace |
| 3 | Map rows 86-88 overwritten at leg start | the mesa/skyline blit `horizon_blit $80FC` writes at `$2266+` (road bitmap) at `map_start_drive` (`$BA0F`). The map bitmap's last 3 lines lie at `$2266-$22C7`, so they change at each leg start (`cond_snow` vs `cl_map`: bytes `$2269`, `$226A` differ) | a glitch band at the bottom of the map after a leg (to confirm) | the port must reproduce the bytes, not redraw the picture | [L] | a live trace: map screenshot before and after one leg start; compare rows 86-88 |
| 4 | ET, MPH, FROM, TO text | ET `$71-$73` -> digits `$0904-$0909` by `sub_7A14` (`$7A14`, `tab_9904`, `tab_91AD`, called from `map_frame $B7DA`). MPH digits `$0913-$0915` from `avg_mph` (`$848F`, `leg_end` `$A6A7-$A6B9`). FROM `$0938` and TO `$0950`: city name strings via `city_name_lo` (`sub_8000 $80B3-$80E3`; race_end_check `$B968-$B9A1`). Cell codes are Atari internal (A = `$21`) | "ET 000:00", "MPH 000", "FROM: LOS ANGELES / TO: ALBUQUERQUE" | no text | [S] | host digit and string check vs `cl_map_ram.bin` (`$0904-$0915`, `$0938`, `$0950`) |
| 5 | Status line `$0980` (32 B) | `set_status_line $7B76` copies one of 14 strings (`tab_92AD/tab_92BB`) to `$0980`. Index from `map_select_dest $B92C-$B93E`: `$A9 != 0` -> index `$A9` (hazard + 9); else terrain `(A8>>4)` if >= 5 gives 8 (snow) or 9 (fog), else 0. Other callers: OPTION (3), game over (6), tour lines | "NORMAL ROAD CONDITIONS AHEAD" and the 13 other lines | index logic already in `map.s` (`g_A9`); no display, no text | [S] | index table vs legs (`tests/data/atari_legs.json`); string check vs `cl_map` (`$0980` = "  NORMAL ROAD CONDITIONS AHEAD  ") |
| 6 | Destination pick: `sub_83AD` and erase/draw | `sub_83AD $83AD` (called `$B942`, right after `set_status_line`) clears 5 B at `($CB),0..4`. `$CB` is still the previous destination's pointer; race_end_check then sets `$CB` for `city_to` and draws the marker (`$B99F`). Reading: erase old marker, draw new | the destination marker moves when the stick picks a new city | not ported (`map.s` stops at `$B929`) | [L] | live: bitmap diff after one pick (marker bytes at `tab_9516[city_to]`); the reading is static |
| 7 | Race end and game over | `race_end_check $B945`: route_mode `$35<<1 != 0` -> over when `city_from == route_goal` (`$36`); `$35<<1 == 0` (Tour) -> over when `$36 >= $33` (`$B954-$B956`). Over -> `game_over_status $8145`: `$5C = 0`, status 6 "RACE COMPLETED: CONGRATULATIONS!", `$8145` also from OPTION (`$A4E7`) | "RACE COMPLETED" line; then standings (subsystem 10) | not ported | [S] (non-Tour live by poke: RE 5b, frame ~1793; Tour static + one poke finish) | host model of `race_end_check` vs `finish_*_ram.bin` and `tourfin_*_ram.bin` |
| 8 | Leg end and miles | `leg_end $A66D`: timer `$38:$37` -> carry-over `$A3:$A2`; leg miles `$F3:$F4` added to total `$6E-$70` (BCD, also after a timeout); player game: `city_from = city_to`, `map_mark_leg`; `sub_8000` resets the map; `avg_mph`; `map_select_dest` (`$A6CD`) | miles total on the dashboard; MPH on the map | "leg end" is a SELECT+A stand-in (`map.s`); no miles total, no carry | [S] math, [L] transitions | host model vs `arrive.json` and `finish_*_ram.bin` (carry 08:01, total 0 08 34 in RE 5b) |
| 9 | Arrival | `arrival $AAD1`: `$6C = $90`, tune `$5D = 1` (WELCOME, `$5C` stays `$FF`), `$60` steps of 3 frames (about 290 frames), then `leg_end` | WELCOME message and tune, then the map | stand-in only (SELECT+A); tune needs Stage 7 | [L] | live: `arrive.json` timing; tune frames in the Stage 5 step D check |
| 10 | Timer out (game over by time) | `timer_out $A5E4`: when `$38:$37 = 0` (`$A576`) or the ET cap: `$5C = 0`, SORRY tune (`$22` steps of 8 frames, `$5D = 1`), `$38 = 1`, status 5 "DISQUALIFIED: TIME HAS RUN OUT", map `$3E = $A0`, then standings. The timer runs down in `sub_844D $844D` (one minute per 32 frames, BCD) | SORRY tune, status 5, standings "DISQUALIFIED" | timer countdown not confirmed on NES (not in `map.s`) | [L] | by poke `$38:$37 = 0:03` (RE 5b, frame ~1913); live: timer countdown per 32 frames |
| 11 | Final standings and rank | `final_standings_check $B7FD`: waits for `tab_070D >= $7A` (the **message timer**, Stage 7), then reads the status text: "completed" test `$0980 = $32` ('R'), "disqualified" test `$0982 = $29` ('I') (RE 5b). Completed: your ET is compared with the record ETs from the top (`tab_96C0+5`, `$AE` = rank); disqualified: `$AE = $0A`. Then `$077E` bit7 shows DL `$1394`. `avg_mph $848F` for the MPH/MILES column. `standings_insert_render $81BD` shifts rows `$AE..8` down one record | "YOUR TIME", rank row, 10-row table | all of it | [S] logic; [L] the wait on `$070D` | host model vs `tests/data/atari_standings.json` and `finish_*_ram.bin`. **Check:** the offsets `$0980`/`$0982` in the spec do not match the string layout (the NORMAL line starts at `$0982`); read `tab_92AD` index 5-6 before porting the test |
| 12 | Standings screen | DL `$1394` (206 lines, 5 LMS, `$1394` text); pages `$7C00-$7FFF` (4 routes x 10 records x 25 B = 1,000 B: name 17, date 2 BCD, miles 3 BCD, ET 3 BCD; RE 5k); `standings_select_route $846D` sets the text pointers `tab_793E/7942` and `$AE = $AF = 0`; title colour cycles in VBI | 10-row table, title colour cycling, "PRESS ANY KEY TO RACE AGAIN!" | new text screen; 1,000 B of data (ROM, from the XEX) | [S] | host check of the rendered rows vs the RAM text; screenshot |
| 13 | Name entry and disk prompts | `name_entry` (`docs/atari_disasm_a000_bfff.txt` line 4117): 17-char name, date entry. `sub_7BCC`: "SAVE TO ROAD RACE DISK? Y OR N"; Y = SIO write (`$83E4`, never run live). "LOAD OPPOSING FIELD FROM DISK? Y or N" at route select | name entry, Y/N prompts | needs a letter picker (pad) and a decision on disk (no disk on NES) | [L] + user | live: name entry timeline `build/state_trace_scratch/name.json` (letters, backspace, date) |
| 14 | Route select and U.S. Tour | route select: standings loop (`standings_loop`, line 643): N = next route (`$7519` 1-4), Y = accept (`route_accept $BCF5` -> `warm_start`). Tour = route 4: `$35 = $80` before START, `$35 = 0` after START (`$A400`), `$35 = $04` on routes 1-3. `$36 = route_goal` (Tour `$1A`, +1 per newly marked element in `map_mark_leg`, `$B8A7` path). `sub_8000 $80A4`: `$36 >= $34` -> `ROR $35` (static). Routes 1-3 fold the W directions (`$910E` table), Tour allows all 8 | route name, cycle with N, Tour shows MILES | route select absent; `$35` fixed at 4 (Tour not modelled) | [S] tables, [L] Tour count | live: `tests/data/atari_screens_routes.json` (route cycle); `tour` run and `re_tour_finish.json` (`$35 = 0`, `$36` 1A -> 1B -> 1C; finish `$36 = $33`) |
| 15 | Start, OPTION, SELECT, console keys | `console_keys $A39F`: START -> `start_pressed $A3BE` (R7: `tod = $79*4`, `$74 = $FF`, map shown, `$5C = $FF`, first leg); OPTION -> `option_pressed $A4D0` (R10/R11, 49-frame repeat); SELECT -> `select_pressed $A430` (standings, blocking loop) | attract -> map (START) or map with "SELECT STARTING TIME" (OPTION) -> standings (SELECT) | START is the pump placeholder; no OPTION/SELECT; pad mapping (G6) | [S] + [L] (in `STAGE5_TOD_RE.md`) | `STAGE5_TOD_RE.md` section 6 traces (`opt_debounce`, `tune_tod`, `clock1`, `opt1`) |
| 16 | Map input and freeze | `map_frame $B7DA`: `$3E` bit7 set = map; car frozen on the map (`$3C`/speed not advanced); stick picks a city (`map_select_dest`); fire starts the leg (`map_start_drive $B9B8`, `$5C` bit7 decides). `$5C = 0` (game over or OPTION): stick and fire ignored | the car stands still on the map | NES keeps driving on the map (`STAGE5_MAP_PORT.md` section 2): needs a freeze | [L] | live: `$3C`/`$5F` unchanged over map frames (the `opt_debounce` trace has `$3E`, `$3D`) |
| 17 | Map sound (engine on the map, START and map clicks) | `map_frame`: AUDF1 `$52`, AUDC1 `$20/$28`; map click `$03 = 2` | engine hum on the map | Stage 7 | out of scope | Stage 7 |

Not in Stage 6: the beep `$070D`/`$03` and the messages (Stage 7); the tune for the arrival and SORRY (Stage 7);
POKEY to APU. Stage 6 needs only their timing (`$070D` for subsystem 11, tune length for 9 and 10).

## 2. Screen memory and bytes (for the port)

| Item | Atari | Size and note |
|---|---|---|
| Map DL | `$0700` (`tab_95EA`) | 19 B; JVB to `$0700` |
| Driving DL | `$0A00` (`tab_95FD`) | RE 7 |
| Standings DL | `$1394` | 206 lines, 5 LMS |
| Map picture | `$14E0`, mode E, 89 lines x 40 B | 3,560 B; overlaps the road bitmap `$2000-$22C7` (rows 86-88 overwritten at leg start, subsystem 3) |
| Dial | `$1DA3 + $20*row` | 8x9 px picture, 8 pictures (`tab_443A/444A`) |
| Status line | `$0980`, 32 B | `tab_92AD/tab_92BB`, 14 strings |
| FROM / TO | `$0938` / `$0950` | city names, 12 + 12 B |
| ET digits / MPH digits | `$0904-$0909` / `$0913-$0915` | screen codes |
| Total miles | `$6E-$70` (BCD) | leg miles `$F3:$F4`, carry `$A2:$A3` |
| Timer | `$38:$37` (BCD hours : minutes) | counts down per 32 frames (`sub_844D`) |
| Route | `$7519` (1-4), `$35` route_mode, `$36` route_goal | Tour `$36` start `$1A` (26) |
| Standings | `$7C00-$7FFF` (1,000 B) | default field from the XEX |

## 3. G5: map tile count (measured on the host, 1.5x per D15)

Method: map picture (mode E, 160 colour clocks x 89 lines) resampled to NES pixels with the D15 rule (1.5 NES px per
colour clock; vertical 1:1). Tiles are 8x8 aligned to the map's top line plus a vertical offset `yo` (0-7 tested). Unique
tiles counted on the 2-bit index pattern (one palette: 4 colours, histogram {0, 1, 2, 3} with 0 and 3 about 98%).

| Measure | Value |
|---|---|
| Tile grid | 30 x 12 = 360 positions (240 x 96 px) |
| Unique 8x8 tiles incl. blank, `cl_map` (start picture) | **261** (yo 0), 259-265 (yo 0-7) |
| Same, with route marks (`cond_snow`, `tourfin`) | **271-275** (yo 0-3) |
| Text codes on the map (FROM/TO, ET/MPH, status, mode 6 and mode 2 lines) | 38 distinct incl. blank (37 glyphs) |
| Dashboard | 108 tiles (driving layout, `NES_SCREEN_LAYOUT.md`); assumed the same art on the map: **to verify** |
| Single table, all map tiles + text | 271-275 + 37 = **308-312 > 256: does not fit** |
| Split by tile row (top rows 0-5 vs bottom rows 6-11), worst variant, yo 3 | top 172 (rows 0-5), bottom 104 (rows 6-11) |
| Table `$0000` for rows 0-5 + text | 172 + 38 = **210** (spare 46) |
| Table `$1000` for rows 6-11 + dashboard | 104 + 108 = **212** (spare 44) |
| Map screen total (both tables) | about 420 of 512 tiles in the 8 KB CHR-RAM window; about 6.7 KB uploaded at map entry (420 x 16 B) |
| Single table at 1.0x (not D15): map tiles | 176-186; with text 214-224 (fits) |

Notes: the split line must sit on a tile-row boundary (NES y = 8k). The per-table numbers hold for every `yo` from 0 to 7
(each table 170-210 map+text tiles plus the dashboard). The route marks add about 10 tiles, so the budget must hold for
the worst variant (275). The count is for the start picture and two marked variants only; a full check needs the marks
of every leg of a route.

## 4. G5 options (decision for the user, PORTING_PLAN gate G5)

| Option | Technique | Numbers | Cost and risk | Verdict |
|---|---|---|---|---|
| **A** | Pattern-table split: map tile rows 0-5 read `$0000`, rows 6-11 and the dashboard read `$1000`; PPUCTRL bit 4 switched at the split line by a timed write (same kind of split the road uses at lines 63 and 178) | tables 210/256 and 212/256 (section 3) | one timed write per frame on the map screen (small); CHR-RAM upload at map entry about 6.7 KB, in vblank pieces (about 25-30 frames at about 250 B/frame, estimate, to measure in Mesen); no new hardware, no mapper change, D15 kept | **recommended** |
| B | Single table, map at 1.0x horizontal (160 NES px instead of 240) | 176-186 map + 37 text = 214-224 (fits) | breaks the D15 1.5x rule: the map is 2/3 as wide as the rest of the picture; needs a user decision on the look | fallback if A fails |
| C | MMC3 (or other mapper) with CHR banks switched per scanline by IRQ | no limit in practice | mapper change: sub-project, needs the user's approval (AGENTS.md, G1/G2 rules) | not now |
| D | Route marks as sprites over a base picture | not counted (the mark pixel colours are not yet separated) | sprite limit per line, marks change per leg | not recommended before A |
| E | Merge near-identical tiles to fit 256 | lossy | changes pixels; not faithful | rejected |

**Recommendation: A.** It fits both tables with about 45 tiles of margin each, uses the split the road already runs, and
keeps the 1.5x rule. Before the build, verify the dashboard tile count on the map and the worst case over every leg.

## 5. User questions (only the user can answer)

1. **G5:** option A (recommended), B (map 2/3 width), or C (mapper sub-project)?
2. **Pad mapping (G6):** which buttons carry OPTION (start hour), SELECT (standings / route select), the Y/N answers, name
   entry letters, and START (now the pump placeholder)? Proposal needed.
3. **Disk:** drop the disk prompts (LOAD OPPOSING FIELD, SAVE TO ROAD RACE DISK) and keep only the default field? The
   standings then reset at power-off (no battery on mapper 30).
4. **Name entry:** keep a letter picker (17 characters, date) or use a fixed name?
5. **U.S. Tour (route 4):** include in Stage 6, or defer?
6. **Freeze on the map:** the Atari freezes the car on the map. Confirm the freeze (recommended, faithful).
7. **Routes 1-3 stick folding:** the Atari cannot pick NW, W or SW on routes 1-3. Keep (recommended, faithful)?
8. **Start hour without OPTION:** fixed hour 15 or the attract clock (`STAGE5_TOD_RE.md` O1)?

## 6. Suggested build order (each step ends with a host or Mesen check; no playtest)

1. **Model the flow logic on the host first** (race_end_check, leg_end miles and carry, timer_out, final_standings_check,
   standings rank, avg_mph): Python model checked against `finish_*_ram.bin`, `tourfin_*_ram.bin`, `timerout_*_ram.bin`,
   `atari_standings.json`, `arrive.json`. *Reason:* pure byte logic, no pixels, no G5 dependency, the Atari RAM is the
   reference; it also settles the status-test offsets (subsystem 11 check).
2. **Port the flow in C/asm:** real leg end (replacing the SELECT+A stand-in), race end, timer out with the SORRY and
   DISQUALIFIED states, car freeze on the map, a stand-in for the tune length until Stage 7. *Reason:* it depends on
   step 1, and it changes game state, not the picture; the tune and `$070D` stay stand-ins until Stage 7.
3. **G5 decision, then the map tile generator** (`tools/`, 1.5x resample, split by tile row, tile budget check per table,
   host reconstruction against `cl_map_ram.bin`). *Reason:* the table placement depends on the answer; the generator
   must fail loudly if a table goes over 256.
4. **Map screen:** DL `$0700` equivalent, CHR upload at map entry (in vblank pieces), the split write, ET/MPH/FROM/TO
   text, dial in the picture. Check the screen against the picture model and the RAM text (Mesen, not by eye). *Reason:*
   largest visual change; it needs step 3.
5. **Marks and destination marker:** port `map_mark_leg` and the `sub_83AD` erase/draw as small VRAM updates at leg end and
   at a pick (never per frame). Check the bitmap diff against the Atari dumps. *Reason:* needs the map tiles of step 4,
   the mark variants (up to 275 tiles) and the per-leg diff.
6. **Status line and the horizon-overwrite rows:** status text from `map.s` indices (14 strings, 38 glyphs), rows 86-88
   bytes from the blit at leg start (subsystem 3, live check). *Reason:* text tiles already counted; subsystem 3 needs a live
   before and after screenshot.
7. **Standings screen, name entry, disk prompts removed:** DL-like text screen, 10 rows, colour cycling, 1,000 B of data in
   ROM. *Reason:* needs the pad mapping (question 2) and the name and disk answers (questions 3-4).
8. **Route select and U.S. Tour:** route cycle, `$35`/`$36` rules, 8-direction stick for the Tour. *Reason:* last, because
   it needs the pad mapping (2) and the Tour decision (5); its rules are checked by the poke finish (`re_tour_finish.json`).

Stage 7 items the plan depends on: the message timer `$070D` (final standings wait for `>= $7A`), the WELCOME and SORRY
tunes (arrival and game over), the map sounds.

## 7. Open RE items (static, to close before the port of each step)

- Status test offsets in `final_standings_check` (`$0980`/`$0982`) against the 32-byte strings (subsystem 11).
- The destination marker erase: the `$CB` value at `$B942` (subsystem 6), one live bitmap diff.
- Whether the timer counts on the map (`$38:$37` on the OPTION map is not refreshed, RE 5c, cause TBD).
- Dashboard tile count and art on the map screen (G5 input).
- `field_place_tbd $84CE` (place line, status 4): static only (routes 1-3 compare averages, the Tour compares
  cities x 2 / ET).
- Where the map picture comes from at boot: the dumps show the picture persists across legs (section 0 diffs: only marks
  and rows 86-88 change), so no rebuild from source is assumed. Confirm with one live leg.
