# Stage 5 step 2: traffic objects, spawn, odd geometry pass and projection (RE + Python model)

Written 2026-12-05 for `docs/STAGE5_ORDER.md` section 3 step 2. RE and a Python model only: no NES code changed.
**[M]** = measured on live Altirra data (existing traces, no new capture), **[S]** = static (listing, or the
original bytes run in the host 6502 interpreter: exact instruction cycles without DMA), **[E]** = estimate.

Model: `tools/atari_traffic_model.py` (hand transcription + a small NMOS 6502 interpreter that runs the original
code from the load image). One command reproduces every number below (~2 min):

```powershell
python -I tools/atari_traffic_model.py --search 20000 --fuzz 40000
```

Data used: the 7 road traces `tests/data/road_trace_{day,night,snow,fog,city,city_skyline,steering}.json.gz`
(4,938 frames, both parities; zero page at `$AF85` = `zg`, zero page at the DLI after that frame's logic = `zd`,
the 8 band-table bytes at `($09)`). They already hold `$7D-$96`, `$43-$49`, `$53-$59`, `$62-$68`, `$4C-$52`, `$61`,
`$76`, `$C2`, `$F5-$FB` per frame, so **no capture was needed for the key question**. `re_credits_*.json` hold only
per-frame cycle summaries (used for the cost cross-check). Proposed labels: `docs/stage5_traffic_labels.json`.

## 1. Verdict: can the odd geometry pass be dropped by reusing the previous even frame's slopes?

**No: inexact [M].** Projection outputs computed with the previous even frame's slopes instead of the odd pass's
own, on every odd frame that follows a traced even frame:

| | frames | frames with >= 1 object wrong | objects | objects wrong |
|---|---|---|---|---|
| all | 2,461 (2,324 with objects) | **72 (2.9 %)** | 4,229 | **101 (2.4 %)** |
| no curve transition, `$5E` unchanged | 1,962 | 0 | 3,338 | 0 |
| no transition, `$5E` stepped this frame | 198 | 8 | 415 | 16 |
| transition active (`$5E&7 != 0`, `curve_entry_tab != $20`) | 242 | 43 | 370 | 57 |
| transition + `$5E` stepped | 59 | 21 | 106 | 28 |

- Only `$43,Y` (car x) changes; `$53,Y` and `$62,Y` never depend on the slopes [S] (and never differed [M]).
- x error (reuse - own): -7..+6 colour clocks; in NES px by D15: **-11..+9 px**, mostly +1..+6 [M].
- These rates are **at speed <= `$46`** (the traces' maximum). `$60 -= 2*speed` per odd frame, so at higher speeds
  `$60` moves further and `$5E` steps more often: the high-speed error rate and size are unmeasured and likely
  larger [E].
- Why [S]: the slopes depend only on `$5E`, `$60` and static tables. On odd frames `curve_dist_step $ACFF` does
  `$60 -= 2*speed` and `curve_step` may step `$5E` **before** the odd pass, so the odd pass sees newer inputs than the
  previous even pass. Only segments at or beyond the transition segment use `$60`, so objects nearer than the
  transition (and every object on a steady road) come out equal.
- No interpolation fixes this exactly: `$60` enters through shifts and a 16-bit carry chain (`$AFC8-$AFF8`); the
  Atari's own odd pass is the reference.

**Exact the other way round [M + S]:** the odd pass's slopes equal the **next** even frame's slopes on
**2,469 / 2,469** odd->even pairs. Static reason: `$5E/$60` are written only at `$AD17`, `$ADAE` and `curve_step`;
on even frames `$AD03-$AD17` is skipped, `curve_step` gets C=1 (no step), and the spawn (`$ADAE`) cannot run because
`$A8 = $FC = 0` (`$ACDF`), so `$61` never borrows. So the NES can run **one geometry pass per frame pair, on the odd
frame** (feeding the projection), and let the even frame reuse its slopes; the even frame then only recomputes
`$7C = (sum >> 2) + $6D + $59` from the stored 16-bit sum `$A0:$A1` (because `$6D` changes every frame). That removes
~2.1-2.35k from **even** frames; it does not shorten the odd frame. For option (c) the odd frame still needs
geometry + projection before the OAM build: **2.19-2.46k + 0.54-1.26k [M-equivalent, see 3]**, up to
2.51k + 1.95k with 7 objects [S]. The once-per-pair restructure also needs a full pass wherever `$5E/$60` are set
outside the odd path (leg start / `warm_start` clears), and it fixes the `$7C` item of section 6 for free (the odd
frame then writes `$7C` with its own `$6D`).

**Design input for the (c) arithmetic:** `STAGE5_ORDER.md` used 1.1k for the projection (the observed maximum, 4
objects). **7 objects are reachable [S]:** the density cap X = class (+ hour adjust, + 1 near a city) reaches 6-7 for
city_to 3 Chicago / 6 San Francisco / 11 New York / 12 Los Angeles (class 4) at hours with `hour_limit_adj` +1/+2
(`$79` = 0, 1, 9-12, 15), and a spawn is allowed while X >= `$C2`. So the projection design worst is **1.95k**, not
1.1k (window B itself is the builder's to re-add).

## 2. Code map (all validated, see section 4)

Frame order (driving): ... `police_hold $AC77` -> `obj_count $ACDD` -> `hour_update $ACED` -> `curve_dist_step
$ACFF` -> band scroll / shift / spawn `$AD19-$AED1` -> band pointer `$AED2` (odd) -> `curve_step` -> `scene_colours`
-> `road_geometry $AF85` (+ projection `$B07F` on odd frames) -> car x `$B173` -> odd: `DEC $09`, markings ...;
even: accumulate, `roadside_step $B280`, ...

| range | what | parity |
|---|---|---|
| `$AC77-$ACDB` | police hold / radar timer `$16`, `$17` bits 6-7 | both |
| `$ACDD-$ACEB` | `$FC = $A8 = 0`; `$C2` = count of non-zero `$62-$68` | both |
| `$ACFF-$AD17` | `$A7 = 2*$5F`; `$FC = $5F - $76`; `$A8 = 2*$FC`; `$60 -= $A7` (C -> curve_step via PHP) | odd |
| `$AD19-$AD1F` | `$61 -= $A8` (0 on even frames: nothing happens) | both |
| `$AD21-$AD37` | `$FC < 0` (traffic faster) and `$61` carry: shift bands up (`$62..$67 -> $63..$68`, `$4C..$51 -> $4D..$52`), spawn at band 0 (behind) | odd |
| `$AD39-$AD81` | `$FC >= 0` (player faster) and `$61` borrow: the band-0 object leaves; police car (`$62&$FE = $1E`, or `$56` at night) -> `police_alongside $AD51`; shift down, spawn at band 6 (far) | odd |
| `$AD83-$ADD5` | `R = RANDOM`; hazard legs (`$32`): 1/2 -> `$76 = 0`, cap X = 1/0; 3 -> fixed table `$9748`, `$5E = 0` away from a city; >= 4 -> table switch when `R >= $FC`; tables read at `[$24]` (counts down, reload `$13` steering / 4 construction) | odd |
| `$ADE5-$AE0C` | **traffic speed `$76`**: radar on -> `$1B`; else `$4A - limit_sub[class]`, class = `city_limit_class[$3D]` (+ `hour_limit_adj[$79]` unless bit7, < 0 -> 0) + 1 near a city; X = class | odd, per spawn event |
| `$AE0E-$AE35` | radar_trigger (only when `$C2 = 0`, i.e. no objects, and `$FC >= 0`) | odd, per event |
| `$AE37-$AE4A` | gates: **X < `$C2` -> no object** (density cap = speed class); `rng_hi` bit7 -> none; `tod >= $E0` also needs `rng_hi` bit6; type = `(R & $E1) | $16` | odd, per event |
| `$AE4C-$AE7E` | near spawn (band 0): type bit0 = side (`$26 >= $3F`), `$4C = sub_83EF`; blocked by radar/police states, `$63 != 0` | |
| `$AE81-$AE93` | no object: `$62/$4C` or `$68/$52` = 0/`$9B` | |
| `$AE95-$AED0` | far spawn (band 6): R bit7 and `rng_hi & 3 = 0` -> clear type bit4; radar: police car `$1E/$1F` once no objects remain; `$52 = sub_83EF` if type bit4 or day, else `$9B` | |
| `$AED2-$AEDE` | `$09 = (($61 >> 1) & $78) + $5C` (one of 16 band tables at `$145C`) | odd |
| `$AF85-$B07E` | road_geometry (26 slopes `$7D-$96`); on odd frames at X == `$C0` jumps to the projection | both |
| `$B07F-$B170` | **projection** of object `$C4` in segment X: x = prefix sum `$A0:$A1` + lane offset (type bit4: `(X^$1F)*5 - $25`, sign by type bit0) + fraction `$BB & 3` x (`8`/`$0D`/`3` - slope) + `$0A`, `>> 2`, + `$6D` + `$3C` (- 3 in bands 0-1 unless `$4C = $97`), clamp `$E0 -> 0`, `>= $78 -> $77`, + `$3F` -> `$43,Y`; `$53,Y = tab_911F[Y] - $BB` (hidden: `$97`/`$8E` - `$BB`); `$0B` (sky^3): 0 or (1 and Y < 5) -> lights type `($62 & $11) | $46`, 1 and Y >= 5 (fog) -> hidden; next band entry -> `$BB`, `$C0 = ($BB >> 2) - 1` | odd |
| `$B173-$B1DE` | `$7C` (X >= `$19` path), car x `$3F` from `$29` (clamp `$38..$B8`), `$27` (PORTA), `$C4 = 6`, odd: `DEC $09` | both |
| `$B280-$B30E` | roadside: `$2C -= 2*speed`, per borrow `$6B - 1`; at `($6B & 7) = 7` a new object: gas station (`$20` bit7) or `roadside_pick $B2C1` | even |

Dead paths [S]: the projection's early exit at `$B107` (object in segment >= `$19`) and a projection of an 8th
object (`$C4 = 7` -> `$4A/$5A/$69`) are unreachable with the 16 real band tables (object segments <= 23; entry 7
gives `$C0` 7, 15, 31 or 47, already passed or > 25). The model keeps them.

## 3. Static costs (cycles, DMA-free, comparable with the NES)

| range | traces, emulated per frame [S on M inputs] min / mean / max | measured credits (FEASIBILITY) [M] | search worst [S] |
|---|---|---|---|
| `$AF85-$B176` minus projection, odd ("geometry pass") | **2,185 / 2,292 / 2,461** | 2,185-2,461 (`P_geometry`, odd) | 2,505 |
| same, even | 2,074 / 2,181 / 2,350 | 2,074-2,350 | 2,394 |
| `$B07F-$B170` projection (odd; even = 24) | **536 / 851 / 1,264** | 536-1,102 (`T_obj_proj`) | **1,952** (7 objects) |
| by objects present 0 / 1 / 2 / 3 / 4 | 536 / 701-749 / 856-942 / 1,056-1,136 / 1,252-1,264 | | 5: 1,535, 6: 1,719, 7: 1,952 |
| `$B177-$B1DE` tail (car x, `$C4`, `DEC $09`) | 101-127 | in "other" | 127 |
| `$AC77-$AEDF` object step | even 192-196; odd no event 237-242; odd band shift + spawn 474-555 | (labels `curve_dist_step`, `police_alongside`, `radar_trigger`) | |
| `$B280-$B30E` roadside step | 28-42; new object 408-438 | (`roadside_pick` 60-817 incl. placement `$B30F-$B3C8`) | |

The emulated per-frame costs reproduce the measured min and max of `P_geometry` on both parities exactly, so the
interpreter's cycle rules match Altirra's DMA-free count. Cost model of the projection: 536 with no objects (7
hide paths ~73 each) + ~170-200 per object present. Best / typical / worst for option (c)'s odd work (geometry +
projection + tail): **2.83k / 3.25k / 3.83k on the traces (<= 4 objects), 4.47k design worst (7 objects) [S]**. Window B /
odd peaks: not estimated here (the builder measures them; `STAGE5_ORDER.md` quotes ~7.1k [E]).

## 4. Model validation (per byte, no tolerances)

| check | result |
|---|---|
| odd pass slopes `$7D-$96` (hand model from `zg`) vs live `zd` | **2,469 / 2,469** odd frames [M] |
| projection outputs `$43-$49`, `$53-$59`, `$62-$68` vs live `zd` | **2,469 / 2,469**, 0 byte mismatches on all 21 bytes [M] |
| even pass vs `acc` (`day`) | 994 / 994 [M] (the even pass is `road_model.geometry`, already validated) |
| hand model vs original code (interpreter), whole pass, all trace frames | 4,938 / 4,938 [S] |
| same on 20,000 random inputs x 2 parities (real band tables, 0-7 objects, all type bits) | 0 mismatches [S] (found and fixed one model bug on the way: the bit4-clear path, see below) |
| object step `$AC77-$AEDF`: `$61 $62-$68 $4C-$52 $76 $16 $17 $24 $C2 $FC $79 $09` from the previous frame's `zd` + this frame's early bytes, vs `zg` | **4,930 / 4,930** frames; deterministic bytes exact; on the 476 band-shift frames a RANDOM value exists that reproduces the live result [M] |
| object step hand vs interpreter, same RANDOM values, trace frames / 40,000 random states (all paths: far, near, police car, alongside, radar, hazard 1-5, tune, release) | 4,930 / 4,930 and 0 / 40,000 mismatches [S] |
| roadside step `$B280-$B30E`: `$21 $22 $2C $6B $7B $20` (+ `$9F58/59` where traced) | **2,469 / 2,469** even frames [M]; interpreter 0 mismatches [S]; new objects seen: types 0,1,2,4,5,7,8 |

**Live coverage gaps [M]:** in all 7 traces the player is never faster than the traffic for a band step (autopilot
<= `$46` vs `$76` = `$45`/`$40`/`$3B`): every live spawn is a **near** spawn (behind) or a steering-table spawn; **far
spawns, the bit4-clear type, 5-7 objects, the police car object, alongside, radar_trigger and hazard >= 4 were
checked only against the original code** (interpreter), not live. The bit4-clear projection path had a model bug
(`A = 0` after `STA $A9`) that the traces could not see; the interpreter found it. Live spawn values `$76` at events:
day/night/city `$45`, fog `$40`, snow `$3B`, steering `$00`.

## 5. POKEY RANDOM call sites (input for D16)

The four sites are all the `RANDOM` reads in the listing (`docs/atari_disasm_index.txt`: `LDA@83EF @AD83 @B2D5 @B2F7`). Probabilities assume a uniform byte. Gates by the software generator `$5A/$5B` are listed apart: they stay bit-exact.

| site | parity / when | read | use | outcome probabilities |
|---|---|---|---|---|
| `$AD83` | odd, once per band shift (`$61` borrow/carry: rate = `2*|$5F-$76|/256` per odd frame) | R | `$32 = 0` (and 1, 2): after the gates, type = `(R & $E1) | $16`: **bit0** = lane side (far spawn; near spawn overwrites it with `$26 >= $3F`), **bit7** with `rng_hi & 3 = 0` clears bit4 (non-lane object), **bits 5-7** pass through | bit0: 1/2 each side; bits 5-7: 8 values 1/8 each; far spawn type bit4 clear: 1/2 (R7) x software 1/4 = 1/8 |
| | | | `$32 = 3` (steering): R unused | - |
| | | | `$32 >= 4` (construction): R >= `$FC` switches the hazard table to `$9579/$957C/$9581/$9586` (Y = R&7, 6->2, 7->3) | switch 4/256 = 1/64 per spawn; then each table 1/4 |
| `sub_83EF $83EF` | odd; at `$AE67` (every near spawn) and `$AECD` (far / hazard spawn when type bit4 set or day) | R & 3 | `$4C`/`$52` = `tab_9127` = `$9B $97 $9B $99` (meaning not resolved here: looks like a shape page; `$97` drops the -3 x offset in bands 0-1) | `$9B` 1/2, `$97` 1/4, `$99` 1/4 |
| `$B2D5` roadside_pick | even, per new roadside object (every 7 steps of `$6B`; not when a gas station is due) | R | day (`$00 >= 4`): R >= thr -> type 0; else R < `$10` -> type 1; else type `$30 - 6` (terrain scenery 3..8). Night: no type 0 | thr `$F8` (city_to < 6): type 0 8/256; `$FC` (6..11): 4/256; `$FE` (>= 12): 2/256. Type 1: 16/256. Scenery: the rest (232/236/238 of 256 by day, 240/256 at night) |
| `$B2F7` | even, only for type 3 (terrain `$09`) | R & `$F0` | `$22` colour = `(R & $F0) | 8` (night: 4) | 16 hues x 1/16 |

Software-generator gates on the same paths (bit-exact, not D16): `$AE40` `rng_hi` bit7 = 1 -> no object (and bit6 = 0
-> none when `tod >= $E0`); `$AE98` `rng_hi & 3 = 0` -> clear type bit4 (far spawns with R bit7). Density cap at
`$AE38`: X >= `$C2` needed (X = speed class after the hour/city adjust; 1 on LA -> Albuquerque, so <= 2 cars: matches
the traces' maximum of 2 objects on that leg [M]).

## 6. If the NES restructures the odd frame: outputs the pass must keep

- **Projection outputs** `$43-$49`, `$53-$59`, lights in `$62-$68` (read by the shape copy / OAM build and collisions).
- **`$7C` of the odd pass is read the next frame** by the city rise rule `$AA9B` (D20, `src/nes/city.s` reads
  `*0x7C`). The NES has no odd pass today, so on a frame after an odd frame it reads the even `$7C` instead of the
  odd one: on straight roads (the rule's condition) `$7C >> 2` matched in 944 / 951 odd frames, off by +-1 in 7 [M]
  (one horizon LMS step, once per city approach). Cheap fix if wanted: store `$7C` on odd frames too.
- Tail `$B177-$B1DE`: car x `$3F`, `$27`, `$C4 = 6`, `$AB = 0`, odd `DEC $09` (band_tables reads `($09)`).
- Scratch overlaps: the pass writes `$A8 $A9 $AA $AB $AC $B7 $BB $BD-$C1 $C3 $C4`; `$BA-$C7` are also the per-band
  colour/COLPM2 bytes of the DLI (spec 7c), rewritten later in the frame (Stage 3 kernel checks). `$A8` is reset at
  `$ACE1` before its next use, so the even-frame `$61 -= $A8` is always `-= 0` [S, checked on 4,930 frames].

## 7. Corrections and additions to the spec (proposed; spec not edited)

- 5d: ROAD CONDEMNED (`$32 = 1`) and RAIN (`$32 = 2`) do **not** use a hazard object table: they take the normal
  type rule with `$76 = 0` (static objects) and a density cap X = 1 / 0. Tables only for STEERING (`$32 = 3`, fixed
  table `$9748`, 20 entries cycling) and CONSTRUCTION (`$32 >= 4`, table switched with P = 1/64, 5 entries cycling) [S].
  Their obstacle look must come from the shape/colour code (not in this RE).
- 5f: radar_trigger runs only on band-shift frames of odd frames (inside the spawn path), and with `$C2 = 0` only
  while the player is not slower than the traffic, so the radar can only start from a band shift at the far end [S].
- `$4C-$52` is a per-band attribute table (sub_83EF), `$53-$59` the per-band shape offset, `$61` the band scroll.

## 8. Capture spec (optional: live check of the paths in section 4 "gaps"; not needed for the verdict)

Not run (no Altirra in this task). One run at a time, NTSC, the tool starts its own server.

```powershell
$w = (0..255 | ForEach-Object { '{0:X2}' -f $_ }) -join ','      # the whole zero page
# A (primary far-spawn run): snow leg Billings -> Denver ($76 = $3B, no radar in snow), player faster than traffic
python -I tools/atari_re_drive.py --port 6702 --setup "wait:400,start:5,wait:420,poke:3C:1,poke:B3:8,joy:downright:10,wait:60,fire:5,wait:240" `
  --policy auto --vmax 0x58 --weave 20 --weave-period 90 --frames 3000 --sample-pc AF85 `
  --watch $w --events 62,63,64,65,66,67,68 --out tests/data/re_traffic_fast_snow.json.gz
# A2 (police capture): default leg above $76: radar once $C2 = 0, then $76 = $1B, police car, alongside, stop (~1,000 frames held)
python -I tools/atari_re_drive.py --port 6702 --setup "wait:400,start:5,wait:420,fire:5,wait:240" `
  --policy auto --vmax 0x58 --weave 20 --weave-period 90 --frames 3000 --sample-pc AF85 `
  --watch $w --events 62,63,64,65,66,67,68,17 --out tests/data/re_traffic_police.json.gz
# B: construction leg Phoenix -> El Paso ($32 = 4: hazard table switch), coverage recipe leg_construction
python -I tools/atari_re_drive.py --port 6702 --setup "wait:400,start:5,wait:420,poke:3C:12,poke:B3:90,joy:down:10,wait:60,fire:5,wait:240" `
  --policy auto --vmax 0x30 --frames 1500 --sample-pc AF85 --watch $w --events 62,68,24 `
  --out tests/data/re_traffic_construction.json
```

Sampling at
`$AF85` once per logic frame gives `zg`; the odd frame's projection outputs and slopes are unchanged until the next
frame's `$AF85` (writers listed in section 2), so consecutive samples are input and output. A small loader in
`atari_traffic_model.py` would be needed to read this format (not written yet). Expected: run A reaches radar and
the police stop (~1,000 frames pulled over), so it also covers `police_hold`.

## 9. Open questions

- Meaning of type bits 5-7 and of `$4C` values `$97/$99/$9B` (shape copy `$B55B` and OAM build, Stage 5 step 3).
- `tod >= $E0`: when does the time of day reach it (gate at `$AE3E`)? Not traced.
- Far spawns, hazard >= 4, police car object: static/interpreter only until a capture like section 8 is run.

## 10. Questions for the user (faithfulness)

1. Option (c) only has a chance to fit if the odd frame reuses the previous even frame's slopes, which is inexact
   (2.9 % of odd frames at speed <= `$46`, cars off by up to ~11 NES px on curve transitions; more at higher speed
   [E]). Is that error acceptable for (c), or is (c) ruled out (leaving (a)/(b))?
2. Separate and exact, works with any OAM option: run the geometry pass once per frame pair on the odd frame and
   skip it on even frames (saves ~2.1-2.35k on **even** frames only; plus a full pass at leg start). Build it?
3. D16: reproduce RANDOM per call site with the odds in section 5 (a software LFSR, one byte per read), as decided;
   is one shared LFSR for the 4 sites acceptable (the Atari reads one shared POKEY counter), or separate streams?
