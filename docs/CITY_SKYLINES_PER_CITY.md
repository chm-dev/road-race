# Per-city skylines (follow-up to `docs/CITY_SKYLINE.md`, decision D20 = option A)

2026-12-04. Static RE from the listing and the entry image, then checked against the bitmaps of all 7 recorded road
traces (live Altirra data already in `tests/data/`). No new Altirra or Mesen run. Tool: `tools/atari_skyline.py`.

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
| 1 | BILLINGS | `c14_albuquerque` (shared) | `$5FC1`/`$60BD` | 50-58 (9) | 12 | 2 | 70 | 1248 | yes | yes | $14 $02 $12 | $04 $00 $08 | static (ABQ pointers) |
| 2 | MINNEAPOLIS | `c02_minneapolis` | `$4820`/`$491C` | 41-58 (18) | 20 | 3 | 81 | 1488 | **no** | **no** | $00 $04 $08 | $04 $00 $0C | static |
| 3 | CHICAGO | `c03_chicago` | `$4A18`/`$4B14` | 41-58 (18) | **21** | 3 | 68 | 1264 | **no** | **no** | $00 $F2 $7C | $04 $00 $08 | static |
| 4 | DETROIT | `c04_detroit` | `$4C10`/`$4D0D` | 42-58 (17) | 19 | 3 | 80 | 1456 | **no** | **no** | $00 $F2 $08 | $04 $00 $0C | static |
| 5 | PORTLAND | `c05_portland` | `$4E09`/`$4F05` | 41-58 (18) | 20 | 3 | 88 | 1584 | **no** | **no** | $20 $42 $1A | $04 $00 $08 | static |
| 6 | SAN FRANCISCO | `c06_san_francisco` | `$5001`/`$50FD` | 43-58 (16) | 19 | 3 | 79 | 1456 | **no** | **no** | $60 $62 $7A | $04 $00 $0C | static |
| 7 | SALT LAKE | `c07_salt_lake` | `$51F9`/`$52F5` | 44-58 (15) | 18 | 3 | 56 | 1088 | **no** | **no** | $02 $E4 $EA | $04 $00 $08 | static |
| 8 | DENVER | `c08_denver` | `$53F1`/`$54ED` | 42-58 (17) | 20 | 3 | 77 | 1424 | **no** | **no** | $02 $80 $88 | $04 $00 $08 | live bmp (`snow`) |
| 9 | ST. LOUIS | `c09_st_louis` | `$55E9`/`$56E5` | 44-58 (15) | 17 | 3 | 52 | 1008 | **no** | **no** | $00 $72 $7C | $0C $00 $0C | static |
| 10 | CINCINNATI | `c10_cincinnati` | `$57E1`/`$58DD` | 41-58 (18) | **21** | 3 | 72 | 1328 | **no** | **no** | $00 $92 $7C | $04 $00 $08 | static |
| 11 | NEW YORK | `c11_new_york` | `$59D9`/`$5AD5` | 41-58 (18) | **21** | 3 | 84 | 1520 | **no** | **no** | $72 $02 $7A | $0C $00 $0C | static |
| 12 | LOS ANGELES | `c12_los_angeles` | `$5BD1`/`$5CCD` | 43-58 (16) | 18 | 3 | 55 | 1072 | **no** | **no** | $60 $F2 $1C | $04 $00 $08 | static |
| 13 | LAS VEGAS | `c13_las_vegas` | `$5DC9`/`$5EC5` | 50-58 (9) | 12 | 2 | 68 | 1216 | yes | yes | $10 $42 $7C | $04 $00 $0C | static |
| 14 | ALBUQUERQUE | `c14_albuquerque` | `$5FC1`/`$60BD` | 50-58 (9) | 12 | 2 | 70 | 1248 | yes | yes | $32 $E4 $EA | $04 $00 $08 | **live screen** (`city`, `city_skyline`) |
| 15 | DALLAS | `c15_dallas` | `$61B9`/`$62B5` | 43-58 (16) | 19 | 3 | 80 | 1472 | **no** | **no** | $00 $42 $7A | $04 $00 $0C | static |
| 16 | NASHVILLE | `c16_nashville` | `$63B1`/`$64AD` | 45-58 (14) | 17 | 3 | 58 | 1104 | **no** | **no** | $10 $42 $08 | $04 $00 $08 | live bmp (`fog`) |
| 17 | WASHINGTON | `c17_washington` | `$65A9`/`$66A5` | 41-58 (18) | **21** | 3 | 72 | 1328 | **no** | **no** | $00 $04 $7A | $04 $00 $0C | static |
| 18 | PHOENIX | `c18_phoenix` | `$67A1`/`$689D` | 46-58 (13) | 16 | 2 | 63 | 1136 | **no** | yes | $32 $E4 $EA | $04 $00 $08 | static |
| 19 | EL PASO | `c14_albuquerque` (shared) | `$5FC1`/`$60BD` | 50-58 (9) | 12 | 2 | 70 | 1248 | yes | yes | $32 $12 $E4 | $04 $00 $0C | static (ABQ pointers) |
| 20 | HOUSTON | `c20_houston` | `$6999`/`$6A95` | 42-58 (17) | 19 | 3 | 75 | 1376 | **no** | **no** | $00 $42 $28 | $04 $00 $08 | live bmp (`steering`) |
| 21 | NEW ORLEANS | `c21_new_orleans` | `$6B91`/`$6C8D` | 47-58 (12) | 15 | 2 | 71 | 1248 | **no** | yes | $00 $42 $28 | $04 $00 $0C | static |
| 22 | ATLANTA | `c22_atlanta` | `$6D89`/`$6E85` | 43-58 (16) | 19 | 3 | **90** | **1616** | **no** | **no** | $30 $F2 $1C | $04 $00 $08 | static |
| 23 | CHARLOTTE | `c14_albuquerque` (shared) | `$5FC1`/`$60BD` | 50-58 (9) | 12 | 2 | 70 | 1248 | yes | yes | $32 $10 $20 | $04 $00 $0C | static (ABQ pointers) |
| 24 | MIAMI | `c24_miami` | `$75D8`/`$76D4` | 42-58 (17) | 20 | 3 | 79 | 1440 | **no** | **no** | $04 $70 $88 | $04 $00 $08 | static |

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
| layout error (all w0 the skyline phase can reach, 19 lines) | max 107 px, gap only | max **326 px**/frame (Denver), always only in the gap d 174-191, 0 errors outside it | all |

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

**Pan:** the first rise step sets LMS lo = `$4E - ($7C >> 2)` (`$AA9B-$AAAC`). The skyline's x therefore depends on
the road position at that moment: start LMS `$250F-$254E` is 256 px of possible offset. That makes the gap exposure
depend on play for every city, not only on steering.

## 4. Confidence

- **Static and confirmed live (bitmap bytes):**
  - the copy mechanism and pointer tables;
  - the Albuquerque, Denver, Nashville and Houston skylines;
  - the 4 mesa sources (via `$0A`, `$0B`, `$0D`, `$0E`).
- **Live on screen:** Albuquerque only, day colours (spec 7d render check).
- **Static only:**
  - the other 17 skyline images (same routine and table, so high confidence);
  - all night and fog skyline colours;
  - the colours of every city except Albuquerque by day;
  - whether every art row really shows in play (rise to LMS >= `$2756` seen once, `city_skyline` trace: `$2779`);
  - the pan range.
- **Two spec text errors** were found from the traces' `$3C`/`$3D` (spec 7d and the scenario comments in
  `tools/atari_road_trace.py`):
  - the `fog` trace is **St. Louis -> Nashville** (not Cincinnati);
  - the `steering` trace is **Dallas -> Houston** (not Detroit -> Cincinnati).

## 5. Live captures still needed (when Altirra is free)

**Leg by poke on the map** (the `snow`/`fog` recipe of `tools/atari_road_trace.py`):
`start:5,wait:420,poke:3C:<from>,poke:B3:<8*from>,joy:<dir>:10,wait:60,fire:5,wait:240`.
Check `$3D` before fire. Stick: `$E` up, `$D` down, `$B` left, `$7` right, `$5` downright, `$9` downleft, `$6` upright,
`$A` upleft.

| to | from (`$3C`, `$B3`) | dir | to | from | dir |
|---|---|---|---|---|---|
| 2 MINNEAPOLIS | 3 (`$18`) | up | 13 LAS VEGAS | 7 (`$38`) | downleft |
| 3 CHICAGO | 2 (`$10`) | downright | 15 DALLAS | 9 (`$48`) | down |
| 4 DETROIT | 3 (`$18`) | right | 17 WASHINGTON | 11 (`$58`) | downleft |
| 5 PORTLAND | 4 (`$20`) | up | 18 PHOENIX | 12 (`$60`) | down |
| 6 SAN FRANCISCO | 0 (`$00`) | upleft | 19 EL PASO | 14 (`$70`) | down |
| 7 SALT LAKE | 0 (`$00`) | downright | 21 NEW ORLEANS | 20 (`$A0`) | down |
| 9 ST. LOUIS | 3 (`$18`) | downleft | 22 ATLANTA | 16 (`$80`) | down |
| 10 CINCINNATI | 4 (`$20`) | downleft | 23 CHARLOTTE | 17 (`$88`) | down |
| 11 NEW YORK | 4 (`$20`) | downright | 24 MIAMI | 21 (`$A8`) | down |
| 12 LOS ANGELES | 6 (`$30`) | downleft | 1 BILLINGS | 0 (`$00`) | up |

**Fast route to the skyline:**
- **Natural:** poke `3A:13;39:50` (135.0 miles), then autopilot ~2,000-3,000 frames until `$0A10` = `$27` and lo >=
  `$56`. This is the `city_skyline` recipe.
- **Quick, for art and colour only:** after the distance poke and once `$34` bit 7 is set, poke `$0A10=$27`,
  `$0A0F=$56`, `$33=2` (the final rise state; label it "by poke").

**Captures:**
1. **Art + day colours per city (priority: all 17 static-only destinations).** At the full rise, take a screenshot and
   dump `$2000-$3FFF`, plus `$30 $33 $34 $3C $3D $7C $07 $0A0F $0A10` and the VBI COLPF0-2 / `$13` writes. Compare
   rows 41-58 with `skyline_c*.bin` and the colours with the table. At minimum: Chicago, New York, Washington,
   Cincinnati (21 rows), Atlanta (90 tiles), Miami (out-of-run source), and Billings or El Paso or Charlotte (shared
   art, own colours).
2. **Night colours:** one or two cities at night (OPTION x8 = start hour 7, or poke tod `$75`). Confirms
   `tab_45DD/45F6/460F`, including COLPF1 = 0. Also one snow-night leg to Denver (`ground_colour` 6 path).
3. **Fog:** the `fog` leg (St. Louis -> Nashville) with the distance poke, to confirm skyline colour `$04` on all three
   registers.
4. **Pan range (natural driving, no LMS poke, steering in the skyline phase below 52 miles):** log `$7C` at the
   `$33` 8 -> 6 step, and every frame `$0A0F $0A10 $07 $6D $28`. This gives the real reachable window columns,
   which set the gap exposure. One tall city (Chicago or New York) is enough: the code is per-city independent.
5. **Completion:** log `$33`/`$0A0F`/`$0A10` up to the arrival on 2-3 curvy legs. This confirms the rise always
   reaches LMS >= `$2756`, so all art rows show; each step needs `$5E & $F8 = 0` at a mile change.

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
