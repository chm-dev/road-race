# Stage 6 step 4g: map status line, place line and MPH (NES)

Status: built, **playtest waived (user, 2026-12-09)**: verified by host mirrors and Mesen VRAM/RAM traces. Not `[x]`.
Builder: `.\build.ps1` (default `-ChrBank 1`). Decisions used as given (user, 2026-12-09): status 1:1 and static per pick
and leg start; place = status 4 with the rank; MPH = Atari avg_mph in bank 5 with a 32-bit restoring divide.

## 1. What was built

| Item | Built | Where |
|---|---|---|
| MPH digits (ET row cells 19-21) | yes, at every leg end (player and non-player games) | `src/nes/flow.s` `flow_mph`, `fdiv`, `fdiv_fast`, `bcd_bin`; drawn by `mapscreen.s` `tx_build` |
| Status line (row 9, 32 cells) | yes: index rule at the pick, text from the 14 Atari strings, static | `map.s` (pick), `mapscreen.s` `txw_status`, `map_upload` (glyph upload) |
| Place lines (rows 1-2) | yes (2026-12-09, user decision): rank 1-11 at the player's leg end; row 1 = `YOU ARE NOW IN <N>ST..`, row 2 = `BEHIND <name>` for ranks 2-11 | `src/nes/flow.s` `flow_place`; `mapscreen.s` `txw_place` / `tp_cells` (part B) |

Not built: the Atari scroller (static by decision); the standings insert and RAM standings (S6-2b); route select (the
NES stays on route 1, see 5.5).

## 2. Status line

- **Index (Atari B92C, at each pick, `map.s` end):** `A9 != 0` -> index `A9`; else `t = A8 >> 4`, index `t + 3` when
  `t >= 5`, else 0. Reachable set checked on the ROM tables: hazard `$8600 >> 5` in {0..4}, terrain `$8700 >> 4` in
  {1..6} -> indices {0, 8-13}. Index 7 is unreachable (its ROM pointer is $1000, so the table holds blanks).
- **Text:** the 14 strings from the Atari image (pointer `tab_92AD/92BB`; `$8A66-$9F04`), copied into bank 6 as
  `map_stat_a` (0-7, string 7 blank) and `map_stat_b` (8-13). Codes are the Atari code (ASCII - $20), all below $40.
- **Glyphs:** the OS font (`altirraos-xl.rom`, `$2000`, the same file as `nes_map_text_1x.py`), codes 0-63 at
  `$0000` tiles **142-205** (`map_stat_chr`, uploaded in `map_upload` at PPU `$08E0`). Tile 141 is the sprite-0 hit,
  so 142+ was free. The road is assumed never to display bank 0 `$0000` (the same assumption as tiles 0-141, see
  `mapscreen.s`); the driving frame after the map (`shots/map_screen/driving.png`) shows the road intact.
  Colour: both planes = the glyph row, i.e. colour 3 of palette 0 (`$19`, green). The Atari text is yellow-green
  (sampled from `build/state_trace_scratch/cl_map.png`, `(190,217,86)`); colour 3 is the closest colour the picture
  palette has, and the ET digits already use it.
- **Row:** tile row 9 (`$2120`, y 72). DL 69 (the mode-2 line) is at NES y 70, snapped to row 9 as the other text rows
  are snapped (+2). Attribute block row 4 (rows 8-9) stays palette 0; rows 10-11 (the picture) are not touched.
- **Transfer:** one extra list entry `[size 1, PPUCTRL 0, $21, $20, 32 cells]` after the three text rows (size 1 = the
  copy loop entry for 32 bytes, `crt0.s` `ProcessDrawList`). Buffer use: 121 of 136 bytes.
- **Update rule:** `g_row`/`g_status` change at the pick (index changes or the row was the place), at the leg end
  (`g_row = 1`), and at timer out (status 5). `_tx_dirty = 1` redraws through the existing tx path (build in
  `map_frame`, write in `tx_write`).

## 3. Place line (field_place_tbd, `$84CE`)

**Port** (`flow.s` `flow_place`, bank 5), listing order from `docs/atari_disasm_8000_9fff.txt` 84CE-85FE:
- Routes 1-3: for each of the 10 standings rows, `diff = record miles (bytes 19-21) - C0:C1` (the route checkpoint
  table at city_from, `tab_8D17/8D1A`, and +25). A borrow passes the row (rank + 1). Else `avg = (diff x 100) / (ET hours
  x 10^4 + ET mid x 100 + tab_40A6[AC])` mod 10000, where **AC is mapped again on every row that reaches avg_mph**
  (the Atari quirk, kept); the row passes when `avg <= tab_7458:7480[tab_8C21[route] + rank - 1]`. No stop in 10
  rows: rank 11.
- Tour (route 4): ET hours hi <> 0 and lo >= $41 -> rank 11. Else R1 = `(ET x 100 / (bcd_double[goal-26] x 100)) mod
  10000`; each row (record ET bytes 22-24): R2 = `(ET x 100 / 5000) mod 10000`; R2 <= R1 passes. No stop: rank 11.
- Display (2026-12-09, decision): two static rows, both free in the map nametable (rows 0-3 and 5 are blank, the
  picture starts at row 10, the status is row 9). **Row 1** (`$2020`, 32 cells) = the template `tab_8AC5` (27 cells)
  with the rank in cells 16-19 (tens `$11` from 10, units `$10 + n%10`, suffix `tab_9E23/9F23`); rank 1: cells 27-31
  = dots (the one-row text, row 2 blank); rank 2-11: cells 27-31 blank. **Row 2** (`$2040`) = `BEHIND ` (`tab_8AE0`,
  7 cells) + the 17-code name of the record ahead (`tab_96B6` record rank-2 of route 1, bytes 0-16 `& $7F`, the Atari
  copy at `$85E8`; table `map_nme` in bank 6, the default records) + blanks. Row 9 is the status line at every leg end
  too (the place is no longer on row 9; the pick's status stays there, a change from the first version).
  Written in two frames (tx buffer 136 B): part A (ET/FROM/TO + row 9, 121 B) with `_tx_dirty` 2 -> 3, part B (rows
  1-2, 73 B) with 3 -> 0. Rows are blank (code 0 = tile 142, glyph 0 is blank) when `g_row` = 0 (the pick).

**Data (bank 5 / bank 6, from the Atari image):** the default standings records (pages `$7C-$7F`, bytes 19-24, 240 B),
the checkpoint tables (3 x 52 B), `tab_7458/7480` (32 each), `tab_8C21`, `bcd_double_tab` + `tab_8C3F` (26 B),
`tab_40A6` (256 B, bank 5), the place template `tab_8AC5` (27 B), `tab_8AE0` (7 B), suffixes (13 B each).

**Arithmetic:** binary (the 2A03 has no decimal mode). Exact for valid BCD. The quirk path was checked: for every valid
minute, the 10-step `tab_40A6` orbit stays valid BCD (largest value $98). The one non-BCD table byte is route 3, city 26
(`$8C23` = `$0A`); 400 directed cases of that city gave 0 mismatches against the literal model (not proven in general).

**Records source:** the Atari standings are RAM and are only written by the race end (S6-2b, not ported). The NES reads
the default records from the image. That is exact until a race finishes on the NES; S6-2b must then switch to the RAM
standings (and RAM for 1000 B does not fit, see 5.3).

**Verification**
- Model: `tools/nes_flow_host.py` `field_place_model`, a literal BCD listing (NMOS decimal via `dec_sbc`). Against the
  dumps where the place was computed at a leg end (route 1): `arrive_b`, `arrive_c`, `cl_map`, `finish_b/c/d`,
  `name_*`, `ne_*` -> rank 1, **match**. Dumps at a leg start show the `11TH` template (`$BA37` copy), not a computed rank,
  and are not evidence; they are excluded.
- Host: `place_mirror` (the flow.s arithmetic) vs the model: 1000 random rows (routes 1-4) and 1500 directed rows
  (ranks 1-10 each at least 7 times; 11 most often): **0 mismatches**.
- Mesen (`nes_map_screen_trace.mjs place`, 11 leg ends, route 1, forced city and ET, ranks 1-11 all reached):
  `g_place` and the row-9 cells = the model rank and its text, **11/11**.
- Not verified against the live Atari for ranks 2-11 (no dump), nor for routes 2-4 (the NES has no route select).

## 4. MPH (avg_mph, `$848F`)

- Atari: the dividend is the 4-byte `$6E:$6F:$70:$AD` (AD = 0, so miles x 100), the divisor `$AA:$AB:$AC =
  $71:$72:tab_40A6[$73]` aligned to the low bytes; `BD:BE = floor(N / D) mod 10000` in BCD; the map shows the low 3
  digits. The 4-byte dividend is needed (the first 3-byte version disagreed with the model on the dumps; the host
  mirror check caught it).
- NES: `flow_mph` = `bcd_bin` (BCD to binary, Horner), `fdiv` (32-step restoring divide, 4-byte dividend), then the
  three digits by `fdiv_fast` (no loop when the value is below the divisor). Digits 0-9 in `g_mph0-2`; the map draws
  them through `map_dig`. Called last in `flow_leg_end` (after `flow_place`, which uses `g_mph` as scratch).
- D = 0 (ET 0:00, `tab_40A6[0] = 0`): the Atari loop never ends. The NES shows `000` (the model returns no digits).
- `tab_40A6[$0E] = $FD` (a non-BCD index) is never a BCD minute, so the overwritten `$40B4` note does not matter here.

**Verification**
- Host: `flow_mph` mirror vs `nes_flow_model.avg_mph`: 205 random/edge cases and 89 RAM-dump states, **0 mismatches**.
- Mesen (`nes_map_screen_trace.mjs mph`, 5 leg ends with forced ET): the RAM digits, the model digits and the VRAM
  cells (`$2097-$2099`) agree, **5/5**. ET 0:19 -> 168, 0:21 -> 451, 0:00 -> 000, 2:30 -> 150, 999:59 -> 003.

## 5. Open items and limits

1. **Transient in one run.** One of the first map-scenario runs (the `place` run, pick 10) read row 9 with
   non-glyph cells (`33,34,38,...` where the status string was expected). The later runs gave exact cells: 3 place runs
   (11/11 each), 1 text run (32/32), 1 mph run (5/5) and the default trace, all on the final tables (the run with the
   transient used a build where `flow_mph` ran before `flow_place`; the order is now reversed). The cause is not found; the RAM of the new variables does not
   overlap (checked in the `.noi`). Watch this in play.
2. **Resolved by the two rows (2026-12-09).** The name is shown in full on row 2 (static, no marquee, no scroll). The
   name is the default record name (the NES has no RAM standings, see 3 Records). Names are codes < `$40` (checked).
3. **Pick transient (open, reproduced).** Mesen `place` run (2026-12-09, after the two-row change): the pick after
   the rank-1 leg end (pick 1 of 11) reads row 9 with 5 raw codes (cells 1, 19, 23, 27, 31 = `33,51,55,59,63`
   instead of tiles). The pick's status is drawn in the NMI drain frame (`_tx_dirty` 3 at that frame); the buffer
   read afterwards holds the correct tiles, so the bad bytes are written in the drain window. Repeated twice with the
   same cells, not seen in the `text` run (status 0-13 forced) nor in the default run. Cause not found; the same
   signature as the earlier transient in section 5.1. Other picks and all 11 leg ends PASS.
3. **Records are the default standings** (image `$7C00-$7FFF`). S6-2b needs RAM standings; 4 x 10 x 25 B does not fit
   in the 94 free RAM bytes. Options for the user: a battery/PRG RAM (mapper 30 has none), or CHR-RAM tricks.
4. **Cost at the leg end (estimate, not measured):** MPH ~ 7k CPU cycles; place ~ 7k per row reaching avg (worst 70k).
   Worst case is about 2-3 frames on the leg-end frame. A state machine over frames is the fix if it shows in play.
5. **Routes:** `g_route = 1`, `g_goal = $0B` (route 1, New York) are set by `map_reset`. Routes 2-4 use the same code but
   were checked only on the host.
6. **Not replicated:** `shift_lock` ($12) side effect (not used on the NES); `standings_row` ($AE) (no standings);
   the Atari `sub_8000` writes (not part of the place inputs; checked: it does not write ET, miles, city or records).
7. Status 6 (RACE COMPLETED) and the standings page are not ported (S6-2b).
8. **Pick transient (5.3) (2026-12-09, debugger pass).** The 5 raw cells (33,51,55,59,63) and the screen corruption on
   the frame after the drain (pick 1 of the place run, f9 screenshot: the map picture and status row garbled) went away
   with item 9 (the CHR restore). Place run 5/5 PASS (11/11 picks and 11/11 leg ends each), default check PASS, text
   check 32/32. The mechanism is not isolated: the boot bank-0 CHR was not restored after a map visit, and the road's
   CHR state after the visit is the likely input. Not proven; watch in play.
9. **Sky after a map visit (fixed, 2026-12-09).** `map_upload` overwrites CHR bank 0 `$0000` tiles 0-205 and `$1000`
   tiles 0-5 and 44-121. `map_restore` now rebuilds them (`mapscreen.s` `map_chr_restore`, from `gen/road_chr0_save.s`
   = `_rd_chr0`, 512 B, `tools/nes_chr0_save.py`): `$0000` 0-31 = rd_chr0, 32-121 = 0, 122-205 = tile 0 (solid ground
   copies), `$1000` 0-5 and 44-121 = 0 (the boot fill). Mesen: after a pick and leg start, the bank-0 CHR equals the
   road_init-only dump byte for byte over the overwritten ranges (0 of 3,296 + 96 + 1,248 bytes differ). Driving
   screenshot after a visit vs the same pick and leg with the boot upload suppressed: upper 80 lines 20,070 / 20,480
   pixels identical (0.980); the only differing rows are 31-36 (the top message line, `$1000` tiles 122-255 that the map
   does not touch).

## 6. Budgets (`roms/road_race.map`, `.\build.ps1` default `-ChrBank 1`)

| Budget | Before (brief) | After | Delta |
|---|---|---|---|
| Fixed bank free below `_ROADTAB` | 44 B | 44 B | 0 (no fixed-bank change) |
| `_FIXHI` free to `$FFFA` | 18 B | 18 B | 0 |
| Bank 0 `_ROADINIT` free | 33 B | 33 B | 0 |
| Bank 5 free (`_CODE_5` 11,673 B of 16,384) | 6,827 B | 4,711 B | -2,116 |
| Bank 6 free (`_CODE_6` 9,454 B of 16,384, 2026-12-09 two-row place) | 9,061 B | 6,930 B | -2,131 |
| RAM free `$0300-$05FF` | 129 B | 94 B | **-35** |
| ZP free | 19 | 19 | 0 |

New RAM (35 B): MPH 15 (`fdm_m` 4, `fdm_r` 4, `fdm_d` 3, `g_mph` 4 = 3 digits + 1 scratch byte); status 3 (`g_status`,
`g_row`, `g_place`); place 17 (`g_route`, `g_goal`, `fp_ac`, `fp_k`, `fp_base`, `fp_cbase`, `fp_idx`, `fp_c0`, `fp_c1`,
`fp_rb` 4, `fp_cb` 4). Bank 6 transfer list: 121 of 136 B.

## 7. Tests and screenshots

Ran (all exit 0 unless noted):
- `.\build.ps1` (ROM built, not play-tested).
- `python -I -B tools\nes_flow_host.py` (mirrors: MPH, place; plus the flow checks), `tests\host_flow.ps1`
  (model strict 0 mismatches), `tests\host_map_screen.ps1` (generator byte-exact).
- Mesen, one at a time: `node tools\nes_map_screen_trace.mjs [mph|text|place]` and the default trace, each with
  `python -I -B tools\nes_map_screen_check.py [mph|text|place]` and the default check (VRAM byte-exact, screenshots 0.9996).
- Screenshots: `shots/map_screen/` - `mph_0.png` .. `mph_4.png`, `place_0.png`, `place_1.png`, `place_10.png`,
  `text_status_8.png`, `text_place_1.png`, `text_place_11.png`, `driving.png` (road intact after the map), `pending_a.png`,
  `pending_b.png`, `pending_pick.png`.
- Generated: `src/nes/gen/map_screen_data.s` (`tools/nes_map_screen.py gen`, byte-exact check PASS).

No smoke or regression suite run. No git commands run.

2026-12-09 (two-row place lines): `python -I -B tools\nes_map_screen.py` (gen + byte-exact, map_nme 170 B, map_nme_off
10 B), `python -I -B tools\nes_flow_host.py` (exit 0), `.\build.ps1` (ROM built, not play-tested), Mesen one at a time:
`default` trace + check PASS (VRAM byte-exact; leg end = rank 11, rows 1-2 exact); `text` trace + check 32/32 rows exact;
`place` trace + check: rank 1 and ranks 2-11 leg ends exact, 10/11 picks exact (pick 1: section 5.3, check exit 1).
