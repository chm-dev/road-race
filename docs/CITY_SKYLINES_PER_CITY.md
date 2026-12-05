# Per-city skylines (follow-up to `docs/CITY_SKYLINE.md`, decision D20 = option A)

2026-12-04. Static RE from the listing and the entry image, then checked against the bitmaps of all 7 recorded road
traces (live Altirra data already in `tests/data/`). Tool: `tools/atari_skyline.py`. **Later the same day: live
Altirra captures of every destination, night/fog colours, pan range and rise completion (sections 4-5,
`tools/atari_skyline_capture.py`, `tests/data/re_skyline_*.json*`): all static facts confirmed, no discrepancy.**

```powershell
python -I tools/atari_skyline.py      # ~20 s: rebuild check, assets, budget, sweep -> tests/data/city_skylines_per_city.json
```

## Answer

**Yes. Each destination city has its own skyline.** There are 22 different skyline images in the game (21 that a
leg can end at, plus Seattle). Only Billings, El Paso and Charlotte have no art of their own. They reuse
Albuquerque's picture, but each of them still gets its own colours. The skyline is not a fixed block of the horizon
bitmap. At every leg start the game copies it into the bitmap from a per-city pair of source pointers, indexed by
`city_to $3D`. The art is clearly city-specific: the St. Louis arch, "SKI" and mountains for Denver, the Capitol and
Monument for Washington, the Golden Gate for San Francisco, the Space Needle for Seattle. See
`shots/city/per_city/skylines_all_cities.png`.

**Option A as specified does not hold for most cities.** The traced Albuquerque skyline is one of the two *lowest*
pictures: 9 art rows, 12 circle rows. The other cities need up to 18 art rows, which is **21 circle rows (3 tile
rows)**, up to **90 CHR tiles** and up to **1,616 B** per swap.

## 1. Where the skyline comes from (static, confirmed byte for byte on the trace bitmaps)

- `sub_80FC $80FC` is called at `warm_start $A132` and at the leg start (`map_start_drive`, `$BA0F`). It does 10
  block copies, Y = 9..0: source `tab_9543/tab_9443[Y]` (hi/lo), destination `tab_9343/tab_9243[Y]`, row width - 1
  `tab_9143[Y]`, byte count `tab_9043[Y]`. It reads the source from its last byte downward and fills each row right
  to left, top row first (dest += `$30`). So **the source blocks are stored bottom row first.**
  - Y 0-7: the **mesa strip**: 8 copies of one 6-byte x 13-row block (24 px) at `$2266 + 6Y`. This is the 24-px
    periodic horizon of spec 7a.
  - Y 8 and 9: the **skyline halves**: 14 bytes x 18 rows each, at `$27B2` and `$27C0`. Together that is bitmap rows
    41-58, bytes 2-29, px 8-119.
- `map_start_drive $B9E4-$BA0D` patches the sources before the call:
  - left half = `tab_6F81[city_to]:tab_6F9A[city_to]`, right half = `tab_6FB3[city_to]:tab_6FCC[city_to]`.
  - mesa = `tab_6FE4[Y]:tab_6FEA[Y]` with Y = `$A8 >> 4` = the leg terrain (terrain `$30` = Y + 8).
  - Then `$24D6-$24E6` = `tab_973A[terrain]` (ground strip, `$BA12-$BA1D`).
- Nothing else writes rows 41-58. The only bitmap writes while driving are the markings (spec 7b). The source blocks
  (`$4628-$6F80`, Miami `$75D8-$77CF`) are not in the live-written ranges of `tests/data/atari_ram_use.json`.
- **Check:** I took the `day` bitmap, applied the copies for each trace's (`$30`, `$3D`), and compared with that
  trace's own live bitmap (markings cleared). The result was **0 bytes different on all 7 traces**. They cover 4
  destinations (Albuquerque, Denver, Nashville, Houston) and terrains `$0A`, `$0B`, `$0D`, `$0E`.
- **Colours** come from VBI `$BE83-$BECB`, which runs once `$33 != 8`, i.e. from the first rise step:

  | conditions | COLPF0 (`$13`, value 1) | COLPF1 (value 2) | COLPF2 (value 3) |
  |---|---|---|---|
  | day | `tab_4592[city_to]` | `tab_45AB` | `tab_45C4` |
  | night (`ground_colour $42` = 0 or 6) | `tab_45DD` | `tab_45F6` | `tab_460F` |
  | fog (terrain `$0E`, `$BE78`) | `$04` | `$04` | `$04` |

  `tab_45F6` is all 0. At night, value-2 pixels are therefore black, the same as the sky.

## 2. Per city (`tests/data/city_skylines_per_city.json`)

**Column key:**
- **A rows / tile rows / tiles:** option A circle rows (`city_skyline.Circles`, S0 = 83 as in the study, plus 1 blank
  row), the nametable tile rows they need, and unique CHR tiles. Unique tiles over S0 = 0..188 range from 47 to 114:
  the alignment matters by up to about ±15.
- **swap B:** the worst VRAM upload at the switch over the leg terrains that end at this city: skyline tiles not
  already in that terrain's mesa set × 16, plus the nametable bytes.
- **Status:**
  - *live bmp* = bytes checked in a live trace bitmap but never seen on screen.
  - *live screen* = also render-checked (spec 7d) with day colours.

| id | city | skyline (`skyline_*.bin`) | src L / R | art rows (h) | A rows | tile rows | tiles | swap B | <= 12 | <= 16 | day PF0 PF1 PF2 | night PF0 PF1 PF2 | status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | SEATTLE | `c00_seattle` | `$4628`/`$4724` | 43-58 (16) | 19 | 3 | 72 | - | no | no | $20 $52 $1A | $0C $00 $0C | static; **no leg ends here** (atari_legs) |
| 1 | BILLINGS | `c14_albuquerque` (shared) | `$5FC1`/`$60BD` | 50-58 (9) | 12 | 2 | 70 | 1248 | yes | yes | $14 $02 $12 | $04 $00 $08 | **live**: art + day colours; shared c14 art confirmed |
| 2 | MINNEAPOLIS | `c02_minneapolis` | `$4820`/`$491C` | 41-58 (18) | 20 | 3 | 81 | 1488 | **no** | **no** | $00 $04 $08 | $04 $00 $0C | **live**: art + day colours |
| 3 | CHICAGO | `c03_chicago` | `$4A18`/`$4B14` | 41-58 (18) | **21** | 3 | 68 | 1264 | **no** | **no** | $00 $F2 $7C | $04 $00 $08 | **live**: art + day colours; night; natural approach (pan) |
| 4 | DETROIT | `c04_detroit` | `$4C10`/`$4D0D` | 42-58 (17) | 19 | 3 | 80 | 1456 | **no** | **no** | $00 $F2 $08 | $04 $00 $0C | **live**: art + day colours |
| 5 | PORTLAND | `c05_portland` | `$4E09`/`$4F05` | 41-58 (18) | 20 | 3 | 88 | 1584 | **no** | **no** | $20 $42 $1A | $04 $00 $08 | **live**: art + day colours |
| 6 | SAN FRANCISCO | `c06_san_francisco` | `$5001`/`$50FD` | 43-58 (16) | 19 | 3 | 79 | 1456 | **no** | **no** | $60 $62 $7A | $04 $00 $0C | **live**: art + day colours |
| 7 | SALT LAKE | `c07_salt_lake` | `$51F9`/`$52F5` | 44-58 (15) | 18 | 3 | 56 | 1088 | **no** | **no** | $02 $E4 $EA | $04 $00 $08 | **live**: art + day colours |
| 8 | DENVER | `c08_denver` | `$53F1`/`$54ED` | 42-58 (17) | 20 | 3 | 77 | 1424 | **no** | **no** | $02 $80 $88 | $04 $00 $08 | **live**: art + day colours; snow night (`$42`=6); natural approach |
| 9 | ST. LOUIS | `c09_st_louis` | `$55E9`/`$56E5` | 44-58 (15) | 17 | 3 | 52 | 1008 | **no** | **no** | $00 $72 $7C | $0C $00 $0C | **live**: art + day colours |
| 10 | CINCINNATI | `c10_cincinnati` | `$57E1`/`$58DD` | 41-58 (18) | **21** | 3 | 72 | 1328 | **no** | **no** | $00 $92 $7C | $04 $00 $08 | **live**: art + day colours |
| 11 | NEW YORK | `c11_new_york` | `$59D9`/`$5AD5` | 41-58 (18) | **21** | 3 | 84 | 1520 | **no** | **no** | $72 $02 $7A | $0C $00 $0C | **live**: art + day colours; night |
| 12 | LOS ANGELES | `c12_los_angeles` | `$5BD1`/`$5CCD` | 43-58 (16) | 18 | 3 | 55 | 1072 | **no** | **no** | $60 $F2 $1C | $04 $00 $08 | **live**: art + day colours |
| 13 | LAS VEGAS | `c13_las_vegas` | `$5DC9`/`$5EC5` | 50-58 (9) | 12 | 2 | 68 | 1216 | yes | yes | $10 $42 $7C | $04 $00 $0C | **live**: art + day colours; night |
| 14 | ALBUQUERQUE | `c14_albuquerque` | `$5FC1`/`$60BD` | 50-58 (9) | 12 | 2 | 70 | 1248 | yes | yes | $32 $E4 $EA | $04 $00 $08 | **live**: art + day colours; natural approach |
| 15 | DALLAS | `c15_dallas` | `$61B9`/`$62B5` | 43-58 (16) | 19 | 3 | 80 | 1472 | **no** | **no** | $00 $42 $7A | $04 $00 $0C | **live**: art + day colours |
| 16 | NASHVILLE | `c16_nashville` | `$63B1`/`$64AD` | 45-58 (14) | 17 | 3 | 58 | 1104 | **no** | **no** | $10 $42 $08 | $04 $00 $08 | **live**: art + day colours; fog `$04` x3 (by poke and natural approach) |
| 17 | WASHINGTON | `c17_washington` | `$65A9`/`$66A5` | 41-58 (18) | **21** | 3 | 72 | 1328 | **no** | **no** | $00 $04 $7A | $04 $00 $0C | **live**: art + day colours |
| 18 | PHOENIX | `c18_phoenix` | `$67A1`/`$689D` | 46-58 (13) | 16 | 2 | 63 | 1136 | **no** | yes | $32 $E4 $EA | $04 $00 $08 | **live**: art + day colours |
| 19 | EL PASO | `c14_albuquerque` (shared) | `$5FC1`/`$60BD` | 50-58 (9) | 12 | 2 | 70 | 1248 | yes | yes | $32 $12 $E4 | $04 $00 $0C | **live**: art + day colours; shared c14 art confirmed |
| 20 | HOUSTON | `c20_houston` | `$6999`/`$6A95` | 42-58 (17) | 19 | 3 | 75 | 1376 | **no** | **no** | $00 $42 $28 | $04 $00 $08 | **live**: art + day colours |
| 21 | NEW ORLEANS | `c21_new_orleans` | `$6B91`/`$6C8D` | 47-58 (12) | 15 | 2 | 71 | 1248 | **no** | yes | $00 $42 $28 | $04 $00 $0C | **live**: art + day colours |
| 22 | ATLANTA | `c22_atlanta` | `$6D89`/`$6E85` | 43-58 (16) | 19 | 3 | **90** | **1616** | **no** | **no** | $30 $F2 $1C | $04 $00 $08 | **live**: art + day colours |
| 23 | CHARLOTTE | `c14_albuquerque` (shared) | `$5FC1`/`$60BD` | 50-58 (9) | 12 | 2 | 70 | 1248 | yes | yes | $32 $10 $20 | $04 $00 $0C | **live**: art + day colours; shared c14 art confirmed |
| 24 | MIAMI | `c24_miami` | `$75D8`/`$76D4` | 42-58 (17) | 20 | 3 | 79 | 1440 | **no** | **no** | $04 $70 $88 | $04 $00 $08 | **live**: art + day colours |

**What the layout implies:**
- The sources lie in city order, 504 bytes apart (`$4628` + 504 × c). The three shared cities have no slot of their
  own: the blocks are contiguous, and the list ends at `$6F81`, the pointer table itself. Miami is outside the run.
  So the sharing looks deliberate, not a table bug.
- No two of the 44 halves are byte-identical.
- All skylines use the 4 colour values. The art is bottom-aligned at row 58.
- Every picture fills px 8-119 (Chicago and LA start at px 11, Portland ends at px 113).

**Mesa strips (same copy routine, per terrain):** 4 distinct sources, `skyline_mesa_src*.bin` (13 rows x 6 bytes,
top row first).

| source | terrains | ground strip `tab_973A` | A rows (study method, S0 2447) | tiles | live |
|---|---|---|---|---|---|
| `$445A` | `$0A` | `$FF` | 12 | 58 | yes (`day`/`night`/`city*`) |
| `$44A8` | `$09`, `$0D` | `$55` | **16** | 62 | `$0D` yes (`snow`); `$09` = same bytes, not traced |
| `$44F6` | `$0B` | `$00` | **13** | 30 | yes (`steering`) |
| `$4544` | `$0C`, `$0E` | `$FF` / `$00` | 11 | 42 | `$0E` yes (`fog`); `$0C` not traced |

This also answers spec 7f's "terrains 9, `$0B`, `$0C` not extracted". The `$09`/`$0D` mesa is taller than the plains
one: in A's 16-row area it needs 16 rows, not 12.

## 3. Option A budget, all destinations (`optionA` in the JSON)

| | study (ABQ only) | worst over the 21 map destinations | which |
|---|---|---|---|
| circle rows (incl. blank) | 12 | **21** | Chicago, Cincinnati, New York, Washington |
| nametable tile rows | 2 | **3** (+1 tile row = +8 px rows) | 14 of 21 destinations |
| unique CHR tiles | 70 | **90** | Atlanta (Portland 88, New York 84) |
| swap VRAM once per leg | 1,248 B | **1,616 B** (~8-11 vblanks at 150-200 B) | Atlanta |
| layout error (superset: every w0 `$250F`-`$2785`, 19 lines) | max 107 px, gap only | max **326 px**/frame (Denver), always only in the gap d 174-191, 0 errors outside it. Real play reaches only x 143..198 = d 60..115: **0** (section 5) | all |

**Rows by threshold:**
- **Fit 12 rows:** Albuquerque (and the 3 cities that share it) and Las Vegas: 5 of 21 destinations.
- **Fit 16 rows** (A's existing 2 tile rows, y 96-111): those plus New Orleans (15) and Phoenix (16): 7 of 21.
- **Need 17-21 rows** (a third tile row): 14 destinations.

The extra rows cannot be avoided by streaming. At the final rise state (LMS `$2756-$2785`, 19 lines), every art row
from 41 to 58 is on screen at once, and each line needs its own row.

**Verdict: option A breaks for 14 of 21 destinations on rows** (16 of 21 beyond the 12 the study assumed). On tiles
it needs up to +20 more than the study (90 vs 70). It still fits CHR if the skyline set reuses the mesa slots: 90 - 58
= +32 more than the mesa set, against the study's ~45-55 free. The row overflow is the same +1 tile row that ruled
out option B under the current dashboard layout (`CITY_SKYLINE.md` §3, FEASIBILITY finding 1).

**Options for the decision** (not decided here):
- (a) find one more 8-px nametable row for the skyline phase only;
- (b) per-line Y (YTAB) makes rows non-contiguous: the ~5 free rows plus the 16 freed mesa rows give exactly 21, but
  only if whole free tile rows exist (unverified);
- (c) clip the top art rows (not faithful);
- (d) a CHR-bank or four-screen route (`CITY_SKYLINE.md` §4).

**Pan:** the first rise step sets LMS lo = `$4E - ($7C >> 2)` (`$AA9B-$AAAC`). Live (section 5, capture 4): at that
step `$7C = $59 + view_x $6D` (signed), so the step cancels the current view offset and the skyline lands at a nearly
fixed column, x ~ 168 - `$6D`. Steering then pans it only between the road edges. The gap is never reached.

## 4. Confidence

- **Live, byte-exact (Altirra, NTSC, real play; section 5):**
  - the copy mechanism, pointer tables and all **24 destination skylines** (incl. the 3 that share Albuquerque's art);
  - all 4 mesa sources on all 6 leg terrains `$09`-`$0E` (`$09` and `$0C` were untraced before);
  - day colours of all 24 destinations, night colours (3 cities + snow night), fog `$04` x3;
  - pan range and rise completion (4 natural approaches).
- **Still static only:** Seattle (no leg ends there). Night colours of the other 20 cities (same `$BE9B` path, 4 of 4
  checked).
- **Two spec text errors** were found from the traces' `$3C`/`$3D` (spec 7d; the scenario comments in
  `tools/atari_road_trace.py` are correct, the misplaced `city` comment is fixed):
  - the `fog` trace is **St. Louis -> Nashville** (not Cincinnati);
  - the `steering` trace is **Dallas -> Houston** (not Detroit -> Cincinnati).

## 5. Live captures (done 2026-12-04, `tools/atari_skyline_capture.py`)

**Method.** One server per run. The title->map path is saved once per palette (day, or night = OPTION x8). Each leg is
chosen **by poke** on the map (`$3C`/`$B3` + stick, `$3D` asserted before fire). Driving uses the `atari_road_trace.py`
autopilot. Events come from PC breakpoints:
- `$8D34`: the displayed state;
- `$BED4`: just after `STX $13`, with A = COLPF1, X = `$13`, Y = COLPF2;
- `$BE78`: Y = the fog test value;
- `$AAAC`: the first rise step.

Map notes:
- A leg **from New York** (the default trip's destination) does not start: fire leaves the map up.
- Seattle -> San Francisco needed stick **downleft** with the poke recipe. The `atari_legs.json` sticks `$A`/`$B` gave
  `$3D` = Billings/Albuquerque. Unexplained, probably a quirk of the poke recipe; not a reason to change `atari_legs.json`.
- The tool tries every candidate stick until `$3D` matches.

| # | capture | data | result |
|---|---|---|---|
| 1 | art + day colours, 24 destinations | `re_skyline_art_day.json`, `shots/city/live/day_*.png` | Bitmap at the leg start = static rebuild: **0 bytes differ, 24/24**. Rows 41-58 = `skyline_c*.bin`: 0 bytes, at the start and after 120 frames at the full rise. VBI colours = `tab_4592/45AB/45C4`: **24/24**, constant over 120 frames. GTIA COLPF0-2 on beam line 77 (horizon) = the same values, so COLPF0 comes from `$13`. Rise: distance 129.0 + `$0A10=$27 $0A0F=$56 $33=2` **by poke**, car braked to 0. |
| 2 | night colours | `re_skyline_art_night.json` (Chicago, New York, Las Vegas, `$42`=0), `re_skyline_art_snow_night.json` (Billings -> Denver, tod poke `75:14;74:2`, `$42`=6) | = `tab_45DD/45F6/460F`, **COLPF1 = `$00`** in all 4; snow night uses the night table (`$04 $00 $08`). With `$33`=8 the snow-night horizon path `$BEB7` gives `$04 $06 $08`. |
| 3 | fog | Nashville row of capture 1 (by poke), `re_skyline_approach_fog_nashville.json.gz` (natural) | `$04 $04 $04` on every skyline-phase frame. At `$BE78`, Y = terrain (`$0E`; `$0B`/`$0C` on other legs). |
| 4 | pan range | `re_skyline_pan_chicago.json.gz` (edge push both sides, 5+5), fog approach (same), Albuquerque/Denver (autopilot) | See below: **the skyline never reaches the option A gap** (0 frames with layout error in 4 approaches). |
| 5 | rise completion | the 4 approaches + `re_skyline_approach_new_york_v58.json.gz` (Detroit -> New York, autopilot vmax `$58`) | **The rise completed in all 5.** Each took 15 steps; 2-4 mile changes were skipped by `$5E & $F8`. LMS reached `$2756+` (final `$2779-$277E`) with **30-34 miles to spare** before arrival. The road RNG starts from the same saved map state, so the runs at vmax `$40` are not independent; the vmax `$58` run is. |

**Pan (capture 4), derived from the logs and checked against every step:**
- At the first rise step, `$7C = $59 + $6D` (signed view_x). This holds on 96 % of skyline frames; the rest are curve frames.
- So the step puts the skyline at column `x = w0 mod 192 = C - $6D`, with `C = 171 + ($7C & 3) - $07` (mod 192).
  `C` is in **164..174**. Observed: 168, 173, 173, 166, 169, all as predicted.
- Afterwards `x + $6D` stays constant: 892-1,423 frames per approach, no exception.
- `$6D` is stopped at the road edges (`$AB5D/$AB8E`, `$28` bit 6/7): **-24..+21** with hard pushes, and no ratchet
  (holding against the edge does not creep).
- Reachable columns: x = 143..198 (mod 192: 143..191, 0..6), **56 Atari px = 84 NES px** in total. One approach spans
  at most 46 Atari px = **69 NES px** (D15 x1.5).
- With the study's skyline S0 = 83: d = 60..115. The gap (d 174-191) is **58-59 columns away on both sides**. Any
  S0 in about 25..143 would also be gap-free.
- `w0 = 4*(LMS-$2000) - $07 + 12` was checked against `city_skyline.py` on 1,148 traced frames: 0 mismatches.

**What this means for D20 (gap exposure).** The skyline phase is gap-free in real play. The option A artefact comes only
from the **mesa drift** before the switch (CITY LIMITS, LMS falling to `$2016`). In the logged approaches (autopilot,
vmax `$40`) it shows **8-11 times per approach**:
- 3-19 frames each, ~85-95 frames apart (a 192-px drift cycle);
- max 119-149 wrong px per frame (`mesa_drift_optionA` in the approach files);
- each time the right <= 27 NES px wrap.

This matches the study's "9 frames per drift cycle", but **not D20's "1-2 times per city approach"**.
- **The count is set by the drift distance, not by the autopilot.** In all 5 runs w0 falls from 2470 to 95: 12.4
  cycles, almost monotonic (+2/+3 px back on 43-51 frames). Each cycle crosses the gap once, and 8-11 of them have mesa
  content there.
- **The duration depends on speed.** In the vmax `$58` run the car dropped to speed `$01` in the gap. The drift slowed
  to ~1 px per 3 frames, and that run lasted **35 frames (0.6 s)**. A full stop at speed 0 was not captured.

## 6. Proposed labels / spec text (not applied; owner: orchestrator)

**Labels:**
- `sub_80FC` -> `horizon_blit`
- `tab_9043` `blit_count`, `tab_9143` `blit_width_m1`, `tab_9243`/`tab_9343` `blit_dst_lo/hi`,
  `tab_9443`/`tab_9543` `blit_src_lo/hi`
- `tab_6F81`/`tab_6F9A` `skyline_left_hi/lo`, `tab_6FB3`/`tab_6FCC` `skyline_right_hi/lo`
- `tab_6FE4`/`tab_6FEA` `mesa_src_hi/lo`
- `tab_973A` `ground_strip_tab`
- `tab_4592`/`tab_45AB`/`tab_45C4` `skyline_colpf0/1/2_day`, `tab_45DD`/`tab_45F6`/`tab_460F` `skyline_colpf0/1/2_night`

**Spec:**
- **7b:** "Rows ~50-57 hold the city skyline" -> "rows 41-58 (px 8-119) hold the destination city's skyline, copied per
  leg by `sub_80FC` (see `CITY_SKYLINES_PER_CITY.md`)".
- **7f:** the terrain 9/`$0B`/`$0C` horizon art is now extracted.
- **7d:** fix the fog and steering trace legs.
