# Stage 5 step 3 milestone 2, track A: traffic + cloud OAM tables and the builder algorithm

**Revised 2026-12-08 for M2b** (`docs/STAGE5_M2B_FORMAT.md`): cloud tiles use pixel value 3 and take no entry-1 palette slot, the
roadside colour is the first demand. Sections 2, 5 and 8 are updated; the counts of sections 1, 6, 7 are those of the M2 build as
first written (current fallback numbers: M2b section 1). The asm in `src/` still implements the old rule until M2b is built.

2026-12-06. Python only (no build, no emulator). **[V]** = checked by `python -I tools/nes_oam_ref.py check` against the 11,300
captured Atari displays (`tests/data/re_sprites_*.json.gz`, validated model `tools/atari_sprite_model.py`); **[S]** static /
by construction; **[E]** estimate. Nothing here changes `src/`; the generated files are in `build/scratch/m2/` for the
orchestrator to integrate.

```powershell
python -I tools/nes_sprite_chr.py gen --out build/scratch/m2    # sprite sets, spr_m2.s/json, spr_rs.s/json (bank 5)
python -I tools/nes_sprite_chr.py m2  --out build/scratch/m2    # only spr_m2.s / spr_m2.json
python -I tools/nes_oam_ref.py check [--tables DIR] [--json f] [--state zi|zo] [--fb hue|nearest|prev] [--clouds-even-only] [captures...]
```
`tools/nes_oam_ref.py` parses `spr_m2.s` itself (a mini assembler for `.db` with `<label` / `>label`), so the reference reads the
bytes the 6502 will read. `Builder.odd_pass` / `Builder.even_pass` are the byte-exact spec of the 6502 builder.

## 1. Result in one table

| item | value |
|---|---|
| new data (bank 4, `_CODE_4`, `spr_m2.s`) | **1,877 B**: descriptors 756 (63 distinct x 12), shape pointers 256, cloud pointers 6, `hg` 8, COLPM3 day / night 16, hazard COLPM2 64, cloud colours 3, hue distance 256, D15 x table 512. Bank 4 free ~5.3 KB -> ~3.4 KB left for code. Optional cuts: the x table (-512 B, inline formula of section 4), the hue table (-256 B with fallback `prev`) |
| pixel check, all 11,291 displays after the first odd one (9 skipped) | **2,360,155 px both, 0 BUG** (value / colour / missing / extra), 2 displays excluded (known half-done frames, section 7) |
| allowed buckets (section 7) | snap, whole-column left cull (clouds only), palette fallback: counts below |
| sprites per NES line (traffic + clouds + car + 8 dummies) | max **6** (hist 3: 4,192, 4: 687, 5: 1,073, 6: 5,339); plus the model's roadside: max **9** on 167 displays, only `car + roadside + traffic2x` (1,100 lines) |
| cost model (80 + 225/object + 37/sprite + 33/clipped + 4/hidden) | odd pass max **2,820** (9 objects = 7 traffic + 2 clouds, 19 sprites); with 130 per palette fallback **3,600** (6 fallbacks); even pass (clouds) max **712**. Static worst case **~3.7-3.9k**: section 6 |

## 2. OAM regions and ownership

| slots | owner |
|---|---|
| 0 / 1-3 / 4-6 / 7-14 | sprite 0 / dash / player car (M1) / 8 clip dummies at Y 179 (not mine) |
| **15-30** (16) | **traffic**: fixed slots per band, band 0 15-17, 1 18-20, 2 21-22, 3 23-24, 4 25-26, 5 27-28, 6 29-30 (caps 3 3 2 2 2 2 2, asserted by the generator). OAM bytes `$3C-$7B` |
| 31-36 (6) | roadside, **not built here** (reserved; after all cars = hardware drop on a 9th sprite, D36) |
| **37-42** (6) | **clouds**: object 0 (P0) slots 37-39, object 1 (P1) 40-42. OAM bytes `$94-$AB` |
| 43-63 | hide once at init (Y `$F0`) |

A **hidden slot** is written with Y = `$F0` only (the other 3 bytes keep whatever they had); the reference keeps the 256-B shadow
and starts it all hidden. Hardware priority = slot order = band order (near first), so on a 9th sprite the roadside goes first.

**Sprite palettes.** Palette 2 = player car (M1, shadow +19..+21, untouched; the reference only reads its entry 1). The builder
owns palettes 1, 3, 0 = shadow +16..18, +22..24, +13..15, handed out in that order. Palette 0 is restored by the kernel tail at
line 178 for the dashboard (D37). All three get entry 2 = COLPM3 (NES), entry 1 = the allocated colour (`$0F` if unused); entry 3 =
COLPM3 in palettes 3 and 0 and **the cloud colour in palette 1** (shadow +18). The odd pass writes all 9 bytes every time; the even
pass writes none.

## 3. Inputs (zero page of the Atari port, state after the odd logic = at window B start)

`$00` (night pages when `< 4`), `$02` (blink), `$30` (terrain: `$0E` fog, `$0D` snow), `$32` (hazard leg 0-4), `$42` (ground colour:
0 = night colours, else day), `$43-$49` (traffic x = HPOSP2, 0 = empty), `$4C-$52` (page attribute `$97 $99 $9B`, hazard legs
unused: `hg[$32]` decides), `$53-$59` (shape offset), `$62-$68` (COLPM2 on normal legs), `$22` / `$2D` (roadside colour / x, only for the
palette demand), `$31` (horizon objects). All are written only by the odd logic except `$31`, `$22`, `$2D`.
**Snapshot rule [V]:** feed the odd pass with the ZP **after the odd logic** and the even pass with the ZP after the even logic. In
the captures the two Atari snapshots (`$B55B` input of the shape copy, `$B5EF` end of the PMG writes) give identical results
(`--state zi` = `--state zo`: 0 BUG, identical counts), so the exact point does not matter, but `$02` must be the value the odd logic
used (blink rule below) and `$31` the value the Atari VBI had left (both are what the NES logic holds after it ran).

## 4. Table formats (`spr_m2.s`, labels exported `_spr_*`)

**Shape group G** (0-7): 0 `$97`, 1 `$99`, 2 `$9B` (day pages, normal leg), 3-5 = the same attributes at night (pages `$91 $93 $95`),
6 = `$9D` (steering / construction), 7 = `$9F` (rain / condemned). `_spr_hg[$32]` (8 B) = 6 / 7 for a hazard leg, `$FF` for a
normal leg. Normal leg: `G = ((attr - $97) >> 1) + (night ? 3 : 0)`, `night = ($32 == 0 && $00 < 4)`. Hazard legs always use the
day pages (the Atari sets `$A7` bit 7 for them).

**`_spr_shp_lo/_hi[128]`**: pointer to a descriptor, index `G*16 + parity*8 + band` (band 0-6; **band 7 = the `$993A` blink-on variant of
G 1 band 0**, other band-7 entries point to the empty descriptor), parity = `x & 1` of the Atari clock. Normal groups (0-5) carry the
**same descriptor for both parities** (D35 snap, single-width shapes are drawn with the even-clock tile pattern); groups 6-7 are exact (parity
picks the tile pattern of bands 2-6; bands 0-1 are double width = parity invariant).

**Descriptor, 12 bytes** (63 distinct, shared):
```
+0 n      sprites 0-3 (0 = nothing: rain band 6 / empty shapes)
+1 ycal   OAM Y = (ofs $53+k + ycal) & $FF   (ycal = 177 - slice top row address + leading blank rows)
+2 xmask  $FE = snapped (clock & $FE) / $FF exact
+3 dx0, +4 tile0, +5 flip0     sprite i at x = x16 + dx_i; tile = OAM tile (2 * pair + 1, bank-1 $1000 set slot); flip = $40 H / $80 V
+6.. dx1, tile1, flip1 / +9.. dx2, tile2, flip2   (unused: 0)
```
The tile bytes are final OAM tile numbers (`2 * _spr_pairs[slot] + 1`); the slot of a traffic / cloud tile is **identical in every
terrain set of its class** (asserted by the generator), so the descriptors need no per-set map. V-flipped tiles need **no Y change**: the canonical tile is
chosen so that the flip reproduces the top-aligned strip exactly (asserted). Attribute byte of a sprite = `flip | palette(0-3) | priority`
(priority bit `$20` for clouds, 0 for traffic).

**`_spr_cloud_dl[6]`**: lo[3] then hi[3] pointers: kind 0 = 16 cc (day / night, parity invariant), 1 = 8 cc fog even clock, 2 = 8 cc fog
odd clock; `ycal` = 62 for object 0 (P0 line 70 = NES 63 = OAM Y 62), object 1 uses `ycal + 1`; clouds are **exact** (no snap: the fixed
block of every set holds both parities), `xmask = $FF`.

**Colour tables.** `_spr_c3_day[8]` / `_spr_c3_night[8]` = Atari COLPM3 by `$32` (day `00 00 86 28 28`, night `02 02 82 28 28`;
fog `$30 = $0E` and snow-night `$30 = $0D && $42 = 6` give 4). `_spr_c2[$32*8 + band]` = Atari COLPM2 on hazard legs (`$32` 1-2:
`06 06 04 04 04 04 00`, 3-4: `0A` x 7; row 0 unused: normal legs use the type byte `$62+k`). `_spr_cloud_col[3]` = NES colour of the horizon
objects (day `$3D`, night `$20`, fog `$2D`) through the **D27 sky ladder** (`_rd_a2n_sky[$0C/$08/$02 >> 1]`); *decision for the user, section 8*.
NES colour of an Atari colour byte `a`: `a & $FE == 0 && day ? $2D : _rd_a2n[a >> 1]` (D38; `day = ($42 != 0)`).

**`_spr_fb[256]`** = palette-fallback distance, index `(hue of loaded colour) * 16 + (hue of wanted colour)`, hue = NES colour low nibble: hues
1-12 on a circle (`min(|d|, 12-|d|) * 4`), hues 0 and 13-15 = "none" (none vs none 0, none vs hue 24).
**`_spr_xn_lo/_hi[256]`** = D15 x of colour clock h, signed 16 bit: `(((h - $2C) * 3) >> 1) + 2` (floor; h = 0 -> -64, h = 255 -> 318). Inline form: `d = h - $2C` (16 bit),
`x = d + (d >> 1) + 2` with an arithmetic shift (as `_oam_car`).

## 5. The builder algorithm (6502-friendly steps; `Builder.odd_pass` is the exact version)

**Per odd logic frame, at window B start** (order of demands and slots fixed):
1. Frame setup (once): `day = $42 != 0`; `night = ($32 == 0 && $00 < 4)`; `hg = _spr_hg[$32]`; `blink = (($02 - 1) & 2) != 0`;
   COLPM3 Atari byte `c3` = 4 if `$30 == $0E` or (`$30 == $0D` and `$42 == 6`), else `(day ? c3_day : c3_night)[$32]`; `c3n = nes(c3)`;
   car colour `carcol = day ? $2D : _rd_a2n[1]` (M1's palette-2 entry 1). Three palette slots `S[0..2] = free` (palettes 1, 3, 0).
2. **First demand = the roadside colour** (before band 0, `RS_AT = 0`), on every odd pass: `col` = the roadside colour rule of M2b
   section 4 applied to `$22`; it is the first demand, so it is always palette 1. No cloud demand: the cloud colour
   `fog ? cloud_col[2] : cloud_col[day ? 0 : 1]` goes to entry 3 of palette 1 (step 4); `spr_cloud_pal` is the constant 1.
3. For band k = 0..6 (slots `15 + {0,3,6,8,10,12,14}[k]`, cap `{3,3,2,2,2,2,2}[k]`):
   - `x = $43+k`; `x == 0` -> hide the cap slots, next band. (**This alone hides fog bands 5-6** [V]: on all 600 fog odd passes `$43+5` and `$43+6` are 0
     while their type bytes are non-zero in 335 of them; no fog test is needed for traffic.)
   - `G = hg != $FF ? hg : (((attr - $97) >> 1) + (night ? 3 : 0)) & 7` with `attr = $4C+k`; `band = (k == 0 && G == 1 && blink) ? 7 : k`;
     `idx = G*16 + (x & 1)*8 + band`; `d = descriptor(shp[idx])`.
   - `y = ($53+k + d.ycal) & $FF`; `d.n == 0` or `y >= 177` -> hide, next band (nothing of the object is above NES line 177; **this is the band-0 bottom
     clip**: a band-0 object whose first row is below line 177, e.g. `y` 182, is dropped; one that starts above is clipped by the 8 dummy sprites,
     not by the builder). The 8-bit add never wraps in practice [V]: observed `$53` and true Y per band (min/max, all displays):
     band 0 `$53` 47-71, Y 158-182 (skipped when >= 177); 1: 73-92, 137-156; 2: 102-118, 119-135; 3: 102-114, 107-120; 4: 129-139, 97-107; 5: 131-136, 91-96;
     6: 130-134, 86-90; 0 wraps in 11,291 displays. A wrap needs `$53 + ycal >= 256` (band 0: `$53 >= 145`, never seen: `$53` follows the band start). Optional
     guard if wanted: also skip `y < 62` (4 cycles).
   - `xe = x & d.xmask`; `x16 = xn[xe]` (16 bit). Sprite i (< n): `xs = x16 + d.dx_i` (16 bit); **emit iff `xs` is 0..255** (hi byte 0), else it is a
     "clipped" sprite: hidden, no slot used (whole-column cull, the same rule as the car). If no sprite of the object is emitted: no palette demand.
   - Else: `c1 = $32 == 0 ? $62+k : c2[$32*8 + k]`; `col = nes(c1)`; `p = alloc(col)`; for each emitted sprite write
     `OAM = (y, d.tile_i, d.flip_i | p, xs)`; hide the remaining cap slots (Y only).
4. Palettes: for slot i (palette `PAL = 1, 3, 0`): shadow `+13+3*PAL` = `S[i]` (or `$0F`), `+1` = `c3n`, `+2` = `c3n`, except
   palette 1 whose `+2` (shadow +18) = the cloud colour.
5. **Clouds** (also run by the even pass): `fog = $30 == $0E`; for object k = 0, 1: `h = ($31 + 0x70*k) & $FF`; kind = fog ? 1 + (h & 1) : 0; `y = d.ycal + k`;
   `x16 = xn[h]`; up to 3 sprites at slots `37 + 3k + i`, attribute `flip | $20 | spr_cloud_pal` (= 1), same emit rule (clipped -> hide).
   The cloud tiles hold pixel value 3.

**`alloc(col)`**: if `col == S[i]` for some i -> that palette; else first free slot (`S[i] = col`); else **fallback**: the loaded colour of smallest `_spr_fb` hue distance
(ties to the earlier slot of the order 1, 3, 0); a **one-colour** object (the roadside, pixel value 1 only) may also pick the car palette 2
(entry 1 = `carcol`, hue-distance with the same table, 4th candidate); a traffic car must not (its body pixel is value 2 = the car's `$86`).
Worst case 3 (traffic) or 4 (one-colour) table look-ups.

**Even pass (window A after the even logic):** only step 5, using the saved `spr_cloud_pal`. Roadside is the other builder's job.

## 6. Cycle model and budget [E]

Counted as `80 + 225 * objects + 37 * sprites + 33 * clipped + 4 * hidden` (objects = traffic objects reaching the descriptor lookup + 2 clouds):
odd pass max 2,820 (`dense7` 1055: 9 objects, 19 sprites, 3 hidden slots), histogram mostly 800-1,900; even pass 600-700 (max 712).
**Palette fallback surcharge**: table form = per candidate `lda cand / asl x4 / ora wanted / tax / lda spr_fb,x` (21) + compare / keep best (12) = 33; 3 candidates ~100 +
overhead ~30 = **~130 per fallback** (165 with the car palette candidate). Over the captures fallbacks per odd pass reach 6
(`dense7`): worst observed total **3,600** (2,820 -> 3,600 with 6 x 130 on the displays that have them). **Static bound** (not observed):
80 + 9 x 225 + 22 sprites x 37 + 6 fallbacks x 130 = **3,699**; each *clipped* sprite adds up to 33 more (an object with all columns culled does not
demand a palette; at most ~6 clipped sprites can coexist with 6 fallbacks) -> **<= ~3.9k**. That is at the edge of the ~3.9k budget of the design
doc. Levers if it does not fit: (1) fallback rule `prev` (palette of the previous traffic object, ~15 cycles, measured worse: mean hue distance 16.8 vs 10.2) saves ~650;
(2) drop the roadside demand from the odd pass (roadside builder allocates later: saves one alloc, changes fit); (3) x conversion by the 512-B table already counted (the inline
form costs ~+25 per object); (4) clouds only in the even pass would save ~670 but is **not exact**: odd displays then show the previous cloud position,
145,099 px differ in the check (`--clouds-even-only`), rejected.

## 7. Validation (all numbers from `check`; default policy, `--state zi`; `build/scratch/m2/check.json`)

Per display the check feeds the builders with the real ZP (traffic: the last odd record's, clouds: the display's), decodes the OAM through the real set tiles
(bank-1 slots, flips), applies the 8-sprites-per-line rule with car + 8 dummies (+ the model's roadside as sprite entries after the traffic), and compares per pixel
(NES x 0..255, **no visible-window filter**, as `host_oam_car.py`) and per colour with the model's P2/P3 + P0/P1 horizon layers at D15. Expectation for normal-leg
single-width traffic = the model object moved to the even clock (snap).

| bucket | value | status |
|---|---|---|
| pixels equal (value 1 / 2 = P2 / P3 / cloud, position) | 2,360,155 | exact |
| **BUG** value / colour / missing / extra | **0 / 0 / 0 / 0** | |
| model pixels (traffic + clouds) total / not drawn | 2,387,178 / 27,023 (25,805 cull + the 2 excluded displays) | |
| snap (D35): pixels whose placement differs from the *exact* model | 112,428 px in 4,193 of 11,291 displays (of 2,387,460 px = 4.7 %) | allowed, by decision |
| whole-column cull on the left edge (cloud sprites with x16 < 0; never traffic) | 25,805 px | allowed (same rule as the car) |
| palette fallback, traffic cars wrong colour | 11,840 px (0.5 %); 1,294 displays (11.5 %) with a fallback, **3,505 (31.0 %) with the roadside demand** | allowed; section 8 |
| excluded displays (`$BA-$C0 != $62-$68` at the DLI, RE doc 5: logic overran into the display) | 2 (the first is `dense7` display 1055) | known |
| descriptor entries used | 112 of 112 non-empty (all 8 groups x parities x bands incl. blink) | |
| Y wrap, band-0 clip, fog bands 5-6 | 0 wraps; band-0 rows below 177 dropped (Y 182 etc.); fog: x = 0 | |

Palette pressure is **not** the RE estimate (18 displays need a 4th palette) because that estimate let any 3-colour partition share a palette;
the sprite tiles fix **P2 = value 1 = entry 1 and P3 = value 2 = entry 2** (COLPM3 is common to all cars), and entry 3 is never used, so three palettes
carry only **three distinct entry-1 colours** while a display demands cars (up to 7) + the roadside + the clouds (distinct demands per odd pass with the roadside: 1: 64,
2: 1,271, 3: 2,592, 4: 1,140, 5: 479, 6: 76, 7: 28). Policy `CLOUD_AT = 0, RS_AT = 3` was chosen on these same captures (pixel-weighted wrong colour: cloud first =
clouds always right; roadside after band 2; cloud demand tried before every band 0-7, roadside before bands 0-3 and 7, scratch experiment on the odd passes). Fallbacks to palette 2: **0** (the hue table never prefers the car's dark grey).
*Simulation only, not built:* if the cloud and roadside tiles were recoded to **pixel value 3** (entry 3, free, a different palette each), they would not need an entry-1 slot: fallback passes
fall from 1,754 / 5,650 odd passes (31 %, with roadside) / 647 (11.5 %, traffic + cloud) to **111 (2.0 %)** (wrong-colour px 33,834 -> 643, weighted clock px). That changes M1's
fixed cloud tiles and the roadside tiles (set sizes unchanged: they are not shared with traffic tiles in the car/cloud fixed block; roadside tiles may share with traffic: unverified).

Roadside palette demand **from game state** (`$2D != 0`, `$22`) vs the model's visible roadside (11,291 displays, 10,746 with a roadside): over-demand (state says
present, model none) 192, missed demand 31, colour differs 48; `$22 / $2D` now differ from the values used at the odd pass on 110 displays (a roadside object that changes on
the even frame shows with the previous odd pass's palette for one display: unmeasured at pixel level, the check does not compare roadside pixels).

## 8. Open questions / decisions for the user

(1 and 3 are settled by M2b, 2026-12-08: cloud tiles only recoded to value 3; the roadside demand is first, palette 1, no hand-off byte.)

1. **Palette pressure (31 % of displays with a fallback when the roadside is counted).** Options: accept (far cars get the nearest loaded hue); recode cloud + roadside tiles to value 3
   (-> 2 % [simulation]); or dedicate palette 2's entry 3 / more palettes (no). Needs the user (G3 variety rule); the fallback rule (`hue`) is my proposal.
2. **Cloud colours through the D27 sky ladder** (day `$3D`, night `$20` = white, fog `$2D`) instead of `_rd_a2n` (`$3D`, `$00`, `$0F`). The model has no NES reference; not visually checked.
3. **Roadside timing**: the roadside object is rebuilt on even frames, the demand is allocated on odd passes (state of the last even logic): one display of a changed object may
   use a stale palette. Hand-off: RAM bytes `spr_rs_pal` (+ the colour it holds); the roadside builder should compare `$22` with it and fall back to `spr_rs_pal` anyway.
4. **Whole-column left cull**: a cloud (or car) column with x < 0 vanishes whole (25,805 px = 1.1 % of the cloud/traffic pixels, clouds only). A sprite cannot start left of 0.
5. **Snap error**: 112,428 px (4.7 %) of the traffic pixels differ in placement by up to 1 px vs the exact model (D35).
6. The reference assumes the 8 clip dummies (Y 179) and the car (M1) exactly as in the design doc; **not** checked against a ROM (no build here).
7. `spr_m2.s` was not assembled (no sdas run); it uses only the directives of `spr_data.s` (`.module .globl .area .db <label >label`).

## 9. For the builder author

- Follow `Builder.odd_pass` / `even_pass`; compare your memory image with `Result.oam` (traffic slots 15-30, clouds 37-42; the other bytes of hidden slots are
  don't-care) and `Result.pal` (9 shadow bytes) for the same ZP; `python -I tools/nes_oam_ref.py check` shows how to drive it.
- Hide only writes Y; **hide slots 43-63 once at init** and keep the dummies in 7-14.
- 16-bit `x16 + dx` is needed (x16 reaches -64 / 318); the emit test is `hi == 0`.
- `$02`: use the value the odd logic saw (`blink = (($02 - 1) & 2) != 0`, i.e. `$993A = $C3` on the Atari). `$00 < 4` and `$32` decide night / hazard.
- Hazard legs never snap and never use the type byte for colour; bands 0-1 on `$97` (night `$91`) are single width, all other band-0/1 shapes double width (already inside the descriptors).
- Parity: the tile pattern depends on the *Atari* clock parity `x & 1` only for groups 6-7, bands 2-6; for groups 0-5 mask the clock with `d.xmask` before the table look-up.
