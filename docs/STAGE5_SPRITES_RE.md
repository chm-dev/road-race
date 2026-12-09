# Stage 5 step 3: sprites (PMG): shape copy, DLI writes, player car, roadside, police (RE + Python model)

Written 2026-12-05. RE, live captures and a validated model only; no NES code changed. **[M]** measured live (Altirra,
NTSC, real play), **[S]** static (listing, or the original bytes run in the host 6502 interpreter), **[E]** estimate.

```powershell
python -I tools/atari_sprite_model.py check            # all layers vs interpreter vs live (exit 1 on a mismatch)
python -I tools/atari_sprite_model.py render           # model picture vs 113 Altirra screenshots (needs build/scratch/sprite_shots)
python -I tools/atari_sprite_model.py stats --json tests/data/re_sprites_stats.json    # decision evidence (section 6)
python -I tools/atari_sprite_model.py shapes --json tests/data/re_sprites_shapes.json  # shapes per band/type/leg (section 3)
python -I tools/atari_sprite_extract.py                # art + tables -> assets/atari/extracted/sprites/
python -I tools/atari_sprite_chr.py                    # distinct 8x16 tiles per leg class (section 3), reads the index
```

## 1. Captures (`tools/atari_sprite_capture.py`, 9 runs, 11,300 logic frames, `tests/data/re_sprites_*.json.gz`)

Per logic frame: ZP at `$B55B` (odd, shape-copy input), ZP + PMG `$0B00-$0FFF` + `$9B5A-$9B60` + `$9F58/59` at `$B5EF`
(all PMG writes of the logic done), ZP + PMG + GTIA at the next DLI `$8D34` (what is displayed), the DLI kernel
register writes from the CPU history every 10th frame (+ shot frames), and every 100 frames full RAM + screenshot of
that display (`build/scratch/sprite_shots/`, git-ignored). Autopilot = `atari_re_drive.py` rules.

| capture | setup (after `wait:400,start:5,wait:420`) | frames | what it covers |
|---|---|---|---|
| `dense7` | `fire,poke:3D:C,75:2A,74:2,3A:12` (by poke, cap 7), vmax `$78`, avoid 16 | 2000 | up to 7 objects, dusk start (lights types), 3 day shape pages |
| `police` | default leg, vmax `$58` | 1800 | radar, police car `$1E/$1F` (260 band-1 frames), stop |
| `night` | OPTION x8 (hour 7), vmax `$58` | 1500 | night pages `$91/$93/$95`, lights `$56/$57`, COLPM0 2 |
| `fog` | leg 9->16 by map poke | 1200 | fog: night pages, bands 5-6 hidden, COLPM3 4 |
| `construction` | leg 18->19 (`$32=4`) | 1200 | hazard pages `$9D/$9C`, COLPM2 `$0A`, COLPM3 `$28` |
| `rain` | leg 20->21 (`$32=2`) | 1000 | hazard pages `$9F/$9E`, COLPM2 `tab_10C6`, COLPM3 `$86` |
| `snow_night` | leg 1->8 + `75:14` | 1000 | snow, night pages, snow-night colours |
| `terrain9` / `terrain0C` | legs 0->1 / 2->3 | 800 each | roadside types 3 (random colour) and 6 |

## 2. Code map (all checked, section 5)

PMBASE `$08`, single line [M]: missiles `$0B00`, P0 `$0C00`, P1 `$0D00`, P2 `$0E00`, P3 `$0F00`; **PMG byte offset =
beam line** (render-checked). NES line = beam - 7 (`NES_SCREEN_LAYOUT.md`: beam 70 = NES 63, 184 = 177), 1:1 vertically.

| range | what | when |
|---|---|---|
| `$B55B-$B5EE` shape copy (+ `sub_9227`) | rebuilds **P2/P3 lines 86-184** (every line, constant cost). Hazard leg: `$4C-$52 = tab_91C5[$32]`. `$A7` bit7 = day pages (`$00 >= 4` or hazard). `$9B5A = $55` unless `$4C = $97`, `$9B5B = $55` unless `$4D = $97` (bands 2-6 stay 0). Band k = 6..0 (top->bottom): P2 byte = `[page_k : $53+k] + Y`, P3 = same with page_k - 1, page_k = `$4C+k` (- 6 at night/fog), Y = band line counter (beam = `$B9 - Y`, Y `$63`..1). After the row with Y = band end (`($09)+k`) 4 zero rows. | odd |
| `$BF7A-$BF87` (VBI) | **`$993A` = `$C3` when frame_ctr bit1 else 0** (shape byte, attr-`$99` band-0 bottom row: a 4-frame blink). The model takes it from `$02` | every VBI |
| `$7B19` band_tables | `$BA-$C0` = COLPM2 per band from pointer `tab_1046/104B[$32]` -> **`$0062`: the object types themselves** (`$32=0`), `tab_10C6` (`$32=1,2`), `tab_91B7` (3,4) | every frame (drive_tail) |
| DLI `$8D5D-$8D84` | COLPF3 = `$22`; SIZEM = `sizem_tab[$2E]`; HPOSM3 = `$2D`, M2/M1/M0 = + k*`tab_9F54[SIZEM&3]` (line 70-71, once per frame) | DLI |
| DLI `$8DC4-$8E1A` | HPOSP0=P1 = `$3F` (line 79), COLPM1 `$86`, PRIOR `$11` + SIZEP0/1 `$11` (line 80), COLPM3 (frame), COLPM0 0 day / 2 night (`$42 = 0`) | DLI |
| DLI `$8E5C-$8E8D` | per band: COLPM2 = `$BA,X`, SIZEP2=3 = `$9B5A,X`, HPOSP2=3 = `$43,X` (mid-line on the band's 2nd/3rd line; P2/P3 are blank there: 60,105/60,105 checks) | DLI |
| `$B508-$B553` player wheels | Y = 0 if (stick down and no fire) or speed 0 or skid, else `$7A`; `$7A` steps 0..2 when `frame_ctr & tab_912B[gear]` = 0 (every 8/4/2/1 frames by gear), then P0 line 172 = `$BD` (step to 1) else `$3C`; **P0 lines 180-182 = `$947B + 4Y`** (`81 FF C3` / `81 3C C3` / `00 FF C3`) | every frame |
| `sub_83B7` (warm start / leg start) | P1 lines 170-182 = `$8CCC`, P0 = `$8CD9` (13 rows); horizon object `$10E6` (9 bytes) -> P0 lines 70-78, P1 lines 71-79 | static |
| `$B29E` | new roadside object: missile lines 156-184 = 0 | even, new object |
| `$B30F-$B3C8` roadside placement | row = `tab_145C[(($2C>>1)&$78) | ($6B&7)]` (a band-table line counter); fog and row >= `$54` -> hidden (`$2D=0, $2E=6`); row 0 -> nothing; `$2E` = row >> 4 (size class 0-5); 17 bytes `tab_86F1[$21]:tab_87F8[$2E]` -> missile lines `$B4-row` .. +16; x `$2D` from road pair byte `$7B + (row & $FE)` (+ side `$7B` bit7, or the gas-station formula), - 4 when SIZEM double; lines from `tab_10AA[$2E]` to the first row cleared; `sub_7A8F` restores the dashboard missile rows 186-199. Hand model raises on the `$B364` BNE fall-through (result 0, stack imbalance; never seen) and uses the interpreter | **even** (every non-tune even frame) |
| VBI `$BE4C-$BE6D` | horizon objects: COLPM0=1=SIZEP0=1 = 2 fog / `$0D` day / 9 night; HPOSP0 = `$31`, P1 = `$31+$70`; `$31` - 1 every 32 frames (+ view scroll `$AB9C`) | VBI |
| `$BDB6` | **sound only**: the patched VBI path `$BDB8` sweeps AUDF4 (X = `$A8` -> AUDC4), the radar/police siren; no GTIA/PMG write [S]; police car pixels never change frame to frame apart from the `$993A` rule [M] | VBI |

Nothing else writes P0-P3 or missile lines 70-184 while driving [M, 11,291 frames]; lines >= 185 are the dashboard
(needles `$BBBD`, fuel/radar missiles), written also after `$B5EF`.

**Priority (render-checked):** lines 70-79 PRIOR 4 (VBI): playfield over players (horizon objects behind the mesas).
From line 80 PRIOR `$11`: **P0 > P1 > P2 > P3 > PF0-2 > missiles (fifth player, COLPF3) > COLBK**: the player car is over
traffic; inside a car P0 over P1 and P2 over P3 (no multicolour bit); the **roadside object is behind the road
surface, edges and markings** and only shows on ground.

## 3. Shapes (answers to the builder's questions 1-4)

**Shape id = (page, band).** The page comes from the attribute `$4C+k` (not from the type): day `$9B`, `$97`, `$99`
(`sub_83EF`: `R&3` -> `$9B $97 $9B $99`, so 1/2, 1/4, 1/4; empty bands `$9B`); night/fog page - 6 (`$95/$91/$93`);
hazard legs one page for all bands (`$9F` condemned/rain, `$9D` steering/construction). P3 = page - 1. **Each band has
its own smaller bitmap** (slices below `tab_911F[k]`), plus SIZEP double for bands 0-1 (`$9B5A`, not for `$97`).
Measured slices (rows = height, P2 source range; P3 identical offsets in page - 1) [M, `assets/.../sprites/index.json`]:

| band | 0 | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|---|
| rows, day/night pages | 11 (`$42..$38`) | 8 (`$71..$6A`; `$93`: 7) | 6 (`$A0..$9B`) | 5 (`$AC..$A8`) | 4 (`$D1..$CE`) | 2 (`$D9..$D8`) | 1 (`$DD`) |
| rows, `$9D` (construction) | 11 | 8 | 6 | 4 | 3 | 2 | 1 |
| rows, `$9F` (rain/condemned) | 9 | 6 | 5 | 3 | 2 | 1 | 0 |
| width (cc) | 16 (`$97`: 8) | 16 (`$97`: 8) | 8 | 8 | 8 | 8 | 8 |

- **Per object type:** normal traffic, bit4-clear traffic and the police car all use the day pages by their attribute
  (police: `$9B` on a near spawn [M 260 frames]; far spawn takes `sub_83EF` [S]). The type only gives the **colour**
  (COLPM2 = type: hue = bits 4-7, `|$16` -> luminance 6; police `$1E` luminance E). Night: `($62 & $11) | $46` -> `$46/$47/$56/$57`
  (red), night pages = tail lights in P2 over a dark body in P3 (COLPM3 2). In fog (sky 2) bands 0-4 the same, bands 5-6
  hidden. The lights type is permanent on that object (seen on day pages at the dusk edge of `dense7`).
- **Position in the band:** the band's first line (the line after the 4 blank rows under band k+1) always shows source
  row `$42/$71/$A0/$AC/$D1/$D9` (bands 0-5), so the shape is **top-aligned to the band**: 8,377 / 8,377 objects; the
  first *visible* row is 1 lower in 208 band-3 cases (`$9D/$9F` pages, whose row `$AC` is blank). Band 6 has no band
  above: its single row lands 8-12 lines below line 86 [M]. So the
  vertical position = the band table (`$09` -> `$F5-$FB`), never a free y. **Clipping:** only band 0 is cut, by the
  road bottom (line 184): heights 1-11 there; bands 1-6 always whole [M].
- **P2 vs P3:** P2 = colour per band (lights, body colour), P3 = second colour per frame (COLPM3: 0 day, 2 night, 4 fog /
  snow-night, `$86` rain, `$28` construction). P2 wins on overlap. 16,351 car-frames show 2 colours, 2,972 one.
- **Distinct shapes:** 55 measured (page, band) slices of 56 possible (`$9F` band 6 reads `$9FDD/$9EDD` = 0: empty [S])
  + the `$993A` blink variant; 104 distinct displayed instances counting band-0 bottom clips [M]. **Per leg one set**
  (by `$32` and sky, a night leg also passes through day at dusk/dawn): day `$97/$99/$9B` (21 slices + blink),
  night/fog/snow-night `$91/$93/$95` (21), construction/steering `$9D` (7), rain/condemned `$9F` (6).
- **CHR per leg (distinct 8x16 tile bitmaps at D15 1.5x, both colour-clock start parities, deduped by content, no
  flipping) [S]:** double-width shapes (2 cc per bit = exactly 3 NES px) are parity-invariant; 1x shapes have two
  pixel patterns. Day leg: traffic 53 + player car 13 (3 wheel x 2 line-172 variants) + roadside 65-66 (4 types x 6
  approaches) + horizon object 7 = **137-138**; night/fog 117-118; `$9D` 100; `$9F` 102. One parity only, traffic
  alone: day 36, night 35, `$9D` 13, `$9F` 12. **A per-leg static set does not fit the ~41 free pairs**; even traffic
  alone (53) does not. Band-0 bottom clips (line 184, the dashboard starts at NES 179) need either clipped tile variants
  or OAM entries that stop above line 178.
- **Beam ranges reached [M]:** traffic 94-184 (rain 99-184), roadside 90-184, player car 170-182 (fixed), horizon objects
  70-77. NES lines 87-177 / 83-177 / 163-175 / 63-70.
- **Even-frame movers (question 5):** roadside `$2D`/rows (even only, 798 changes in `dense7`), car x `$3F` (both
  parities, mostly even), wheels (both), horizon x `$31` (both: view scroll). Traffic x `$43-$49` and shapes: odd only.

## 4. Player car, roadside, horizon objects

- **Player car:** P0 (COLPM0 0 day / 2 night) over P1 (`$86`), double width (16 cc), 13 lines 170-182, x = `$3F`
  (HPOSP0=P1). Only the wheel rows animate (section 2); no change for skid, crash, steering or night lights: lines
  170-182 matched the wheel rule on 11,291 / 11,291 frames (crashes included in `dense7`) [M].
- **Roadside object** (missiles as one 8-wide object, 2 bits per missile): types `$21` 0 (day, R >= `$F8/$FC/$FE`; own
  x formula `$B379`), 1 (R < `$10`), 2 (the object due every 100 miles, `$20` bit7, `$B2B2`; the pump stop `$B3D6` needs
  `$21 = 2`, i.e. the gas station), 3-8 = terrain - 6 (3 random colour `R&$F0|8`); colour COLPF3 = `$22` (`tab_9116`: 00
  0A 48 rnd C0 10 C6 08 06; night 4). Width: approach 0-1 SIZEM `tab_10F6[type]` (`$55` = 16 cc, types 1-2 8 cc),
  approach 2-5 8 cc. Heights 1-16 lines [M]. Seen by colour: types 0-6 by day, 7-8 only at night/fog (colour 4) [M].
- **Horizon objects** (P0 lines 70-76, P1 71-77 visible): one 7-row cloud shape twice, 16 cc (day/night) or 8 cc (fog),
  x `$31` / `$31+$70`, colour `$0C` day / `$08` night / `$02` fog [M], behind the mesas. They are in OAM range of the
  sprite-0 lines (NES 63-70).

## 5. Model validation (per byte / per pixel, no tolerance; all 9 captures)

| check | result |
|---|---|
| shape copy hand vs live P2/P3 pages + ZP + `$9B5A/B` (input ZP at `$B55B` + previous displayed PMG) | **5,650 / 5,650** odd frames (incl. 1,850 night/fog-page and 1,100 hazard frames) |
| shape copy, original code in the interpreter, same check | 5,650 / 5,650 |
| roadside placement hand / interpreter vs live missile lines 0-184 + `$2D $2E` (259 new objects) | **5,632 / 5,632** each |
| player wheel rows (P0/P1 170-182, inputs from the recorded stick/fire) | 11,291 / 11,291 |
| whole frame (layers in original order) vs live lines 0-184 of all 5 PMG pages | **11,282 / 11,282** |
| P0/P1 lines 70-169 never change while driving | 11,291 / 11,291 |
| DLI model (`road_model.decode`) PM registers per drawn line vs live kernel writes | 2,921 / 2,921 traced frames |
| P2/P3 blank on every line with a mid-line HPOSP2/SIZEP2/COLPM2 write | 60,105 / 60,105 |
| PMG displayed at the DLI = PMG at `$B5EF` (lines 0-184) | 11,300 / 11,300 |
| **render: model picture (playfield + PMG, GTIA priority) vs Altirra screenshot**, beam 70-184, hpos `$2C-$D3` | **113 shots, 2,183,160 / 2,183,160 pixels, of which PMG-covered 38,425 / 38,425** |

Found on the way (not model bugs): the VBI blink `$993A`; P2/P3 registers keep the dashboard values (`HPOSP2 $6C`,
HPOSP3 = SMC `$8F10`, size `$FF`) above the first band (no pixels there); 2 / 2,000 `dense7` displays had `$BA-$C0 !=
$62-$68` at the DLI [M] (explanation [E]: the logic overran into the next display, which then used a half-done frame).

## 6. Evidence for the user's decisions (all 11,300 displays; `tests/data/re_sprites_stats.json`)

Counting rules: P2+P3 = one 2-colour layer per band, P0+P1 = one, the 4 missiles = one 1-colour object, each horizon
object one; only visible pixels (hpos `$2C-$D3`); x by D15; an OAM entry counts on all 16 (8) lines of its strip; strips
start at the object's first visible line; widths trimmed to the strip's content (`t16`), untrimmed object width
(`f16`), or 8x8 trimmed (`t8`); **sprite 0 (NES 54-69) adds 1 on beam 70-76**; dashboard entries 1-3 are below line 177
and never overlap.

**a. Sprites per line.** The Atari never shows more than 3 objects on a line (1: 3,734 displays, 2: 7,307, 3: 259).

| max NES sprites on any line of a display | 3 | 4 | 5 | 6 | 7 | 8 | 9 | displays > 8 | lines > 8 |
|---|---|---|---|---|---|---|---|---|---|
| 8x16 trimmed (`t16`) | 413 | 3,120 | 1,243 | 3,529 | 2,293 | 538 | **164** | **164 (1.45 %)** | 1,096 |
| 8x16 full width (`f16`) | 354 | 2,858 | 1,032 | 4,008 | 2,258 | 537 | 253 | 253 (2.2 %) | 1,587 |
| 8x8 trimmed (`t8`) | 484 | 3,761 | 1,229 | 3,217 | 2,419 | 107 | 83 | 83 (0.7 %) | 508 |

- **Only one combination ever exceeds 8: player car (3) + double-width traffic car in band 0/1 (3) + roadside object
  (3) = 9** (all 1,096 `t16` lines). Max is 9 (never 10+). Per capture (`t16` displays > 8): construction 50/1200, dense7
  28/2000, fog 24/1200, rain 16/1000, terrain0C 12/800, terrain9 10/800, snow_night 9/1000, night 8/1500, police 7/1800.
- Sprite 0 + both horizon objects reach 7 on beam 70-76 (fine).

**b. Colours.** Distinct object colours per display: 3-10 (mostly 5-6); NES-mapped (`palette_map.json`) 2-8.
Each traffic car: P2 colour (per band) + P3 colour (per frame, shared by all cars); player car `$00/$02 + $86`;
roadside 1 colour; horizon objects 1 shared colour. Minimal number of 3-colour sprite palettes so every object fits
one palette (exact search): **Atari colours: 1 pal 31, 2 pal 8,280, 3 pal 2,846, 4 pal 143 displays** (4 only in
`dense7` 137 and `terrain0C` 6); NES-mapped: 1: 1,009, 2: 8,737, 3: 1,536, **4: 18**. Sprite palette 0 is taken by the
dashboard (`$28 $35 $26`), so 3 are free: 143 displays (1.3 %, Atari values) / 18 (NES values) need a 4th. Colour
values: traffic day hues `$16 $36 $56 $76 $96 $B6 $D6 $F6` (bit4 set) and `$06 $26 ... $E6` (bit4 clear), police `$1E`,
lights `$46/$56`, hazard `$04 $06 $0A`, COLPM3 `$00 $02 $04 $28 $86`; roadside `$00 $04 $08 $0A $10 $C0 $C6 $48` + type
3 randoms; car `$00/$02 $86`; horizon `$02 $08 $0C`.

**c. Heights.** Every object fits one 8x16 strip except the roadside object (up to 16 rows, one strip if aligned to its
first row): traffic 1-11 rows (band 0 11, band 1 8), player car 13, roadside 1-16, horizon 7. Vertical mapping is 1:1
(NES line = beam - 7), so 8x16 = 16 Atari lines; **8x16 fits every object in one OAM row**.

**Recommendations (for the user's decision; not decided here):**
1. **8x16 sprites** (one row per object; the 8-per-line limit is only hit by car + 2x car + roadside, 1.45 % of
   displays): accept dropping/flickering the **roadside object** on those lines (it is the lowest-priority object on the
   Atari too: behind the road), rather than flicker cars.
2. **Palettes:** palette 1 = player car (`$0F`-ish black/dark + `$86` mapped + one free slot), palettes 2-3 = traffic,
   each holding COLPM3 (shared dark) + 2 band colours; roadside + horizon colour in the free slots. When a 4th set is
   needed (1.3 %), map the farthest car's colour to the nearest one already loaded (G3 rule: variety, not 1:1).
3. **CHR:** a static per-leg set needs 100-138 pairs, so either (a) stream the visible shapes into CHR-RAM (mapper 30
   is CHR-RAM; the dashboard already rewrites CHR at run time): a display shows at most ~25 sprite tiles [E] and the
   shapes change only on band shifts, approach steps, the wheel step and the 4-frame blink, but each 8x16 tile is 32 B
   against the 136-B transfer buffer (~4 tiles/frame) [E]; or (b) shrink the set: snap 1x shapes (bands 2-6, `$97`,
   1x roadside) to even colour clocks (<= 1 NES px error) and keep only the traffic + car set resident (one parity:
   day 36 + 13 = 49, still > 41), roadside streamed. (a) is the faithful option; the builder should measure it.

## 7. Port notes (OAM build, D32 one-frame delay)

- **Read per OAM build:** traffic `$43-$49` (x; 0 = empty/hidden: skip), `$4C-$52` (page; hazard: `tab_91C5[$32]`),
  `$53-$59` + `($09)`/`$F5-$FB` (rows/position), `$62-$68` (COLPM2 on normal legs; else `tab_10C6`/`tab_91B7`), `$00`
  (`< 4` night pages unless `$32`), `$32`, `$9B5A/B` rule, COLPM3 rule (`$30`, `$42`, `$32`); car `$3F`, `$7A` + the
  wheel rule, `$42` (COLPM0); roadside `$2D $2E $21 $22` + its 17 rows (or the missile lines), SIZEM rule; horizon `$31`,
  terrain/night colour; `$02` for the `$993A` blink.
- On the Atari, logic N writes PMG and ZP and the next DLI shows them together (same display). Traffic shapes and x change
  only on odd logic frames, roadside only on even, car x/wheels every frame. The step-2 note holds: `$43/$53/$62` are
  rewritten by the next odd projection / object step, so a 1-frame-late OAM build (D32 b) must copy them (or build)
  before that frame's object step; `$BA-$C7` are projection scratch on odd frames (read `$62` instead).
- Reproducing the shape copy literally is not needed: per occupied band, the slice of section 3 at the band's first line
  (band 6: per `$53+6`), cut at line 184, gives the same pixels (render-checked layer is the copy itself).
- Roadside priority (behind PF0-2) needs the NES sprite "behind background" bit only if the road is non-backdrop BG;
  otherwise it draws over the road edge where the Atari hides it.

## 8. Proposed spec corrections (spec not edited)

- 7c: "`$9B5A` = `$55` for the two nearest bands **when occupied**" -> **unless their attribute is `$97`** (empty bands
  `$9B` are double too, at x 0). COLPM2 per band = **the object type** on normal legs (pointer `$0062`).
- 7c / 6e: priority PRIOR `$11` puts missiles (roadside) **behind** PF0-2; horizon objects use PRIOR 4 (behind PF).
- 6e: P0/P1 at the top are one cloud shape `$10E6` (P1 one line lower), not "objects"; `$BDB6` is the siren sound.
- New: VBI `$993A` blink; wheel animation `$B508`; roadside placement `$B30F` (labels `docs/stage5_sprite_labels.json`).

## 9. Open questions / not verified

- Roadside types 2 (gas-pump stop) and 5 seen static only; far-spawn police attribute static only; 7 objects
  (`dense7` reached 7 traffic objects in some displays, counted) fine; the `$B364` fall-through path never seen.
- Shape art names (car/truck/motorbike) are not given by the code: the three day pages differ in width (`$97` 8 cc) and
  `$99` carries the blinking row; naming them is a visual call.
- Night lights look on the NES (red P2 over dark P3) depends on the D30 emphasis; not checked.
- The tile counts in 3 are [S] (trimmed per slice, no sharing between slices).
