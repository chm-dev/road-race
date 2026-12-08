# Stage 5: tile room for crash / skid / police art (study, 2026-12-08)

Study only: nothing in `src/` changed, no build, no emulator. **[V]** = computed by script over the generated data or the
Atari captures; **[S]** = read in the source / listing; **[E]** = estimate; **[U]** = unverified.

```powershell
python -I -B tools/nes_tile_room.py            # all NES numbers below (read only; checks itself against spr_gen.json)
python -I -B tools/nes_tile_room.py captures   # skid / police frames of the 9 sprite captures
```
`nes_sprite_chr.py gen --out <scratch>` reproduces `src/nes/gen/spr_data.s, spr_tab.s, spr_m2.s, spr_rs.s` byte for byte
(run once for this study), so the numbers describe the current data.

## 0. Verdict

**No new tile room is needed for crash, skid or police art: the Atari has no such art.** The sets already hold every
shape those states show. Nothing blocks step 4/5. Three normal sets have 0 spare pairs, so a cheap, lossless +8 is
described in 3a in case later work needs it.

## 1. What the Atari draws for skid, crash and police

| state | pictures used | extra NES pairs | evidence |
|---|---|---|---|
| skid, all causes (`$69 != 0`) | the normal player car (P0/P1, `$8CCC/$8CD9`); wheel rows frozen at pattern 0 | **0** | [V] + [S] |
| traffic crash (speed = 1, `$69 = $8x/$9x`) | the same car; the road view is pushed sideways | **0** | [V] + [S] |
| roadside-object crash (`$69 = $8F/$9F`) | the same | **0** | [S] only, see gaps |
| police car, day | the traffic shapes: page `$9B` (near spawn) or `sub_83EF`'s `$97/$99/$9B`; colour byte = type `$1E/$1F` | **0** (resident) | [V] + [S] |
| police car, night | night traffic pages; the type is `$56` there (`$AD47-$AD4F`) | **0** (resident) | [S] |
| radar / pull-over | dashboard radar light, message lines, siren (`$BDB6` = sound only) | **0** sprite pairs | [S] |

For reference, in the same conversion: one page over all 7 bands is 9-13 pairs (`$9B` 12, `$95` 12), all six normal pages
together 62; the car is 7. All are in the sets now [V].

- **Readers of `$69` [S]** (grep of the disassembly): `$A31F`, `$A349` (collision gating), `$A5B3-$A5BD` (countdown),
  `$A743` (sound), `$AAFE`, `$AB1E` (steering push), `$B3CA` (pump), `$B51E` (wheel pattern 0). `$AD78 LDA $69,X` runs with
  X = `$FA..$FF` (object shift, not a skid read). `$8024` initialises it. No reader selects art outside the existing 6 car
  frames (`$B51E` only freezes the wheels on one of them) and none writes a width or colour.
  `$0F` / `$10` (collision latches) are read only at `$A340` / `$A319`.
- **Captures [V]:** 999 skid frames in 7 of the 9 captures (hazard `$50` 192, traffic or other `$8x` 438, `$9x` 365,
  `$40` 4). Car rows were the normal car with wheel pattern 0 in 999 / 999. In the 397 skid frames with traced DLI writes,
  COLPM1, SIZEP0/1 and PRIOR had the same values as other frames, COLPM0 followed the ground colour as usual, and
  HPOSP0 = `$3F`. The 4 `$40` frames (terrain9) follow a missile contact with roadside type 0 (`$A327` path).
- **Police [V]:** 574 frames with a `$1E/$1F` object in `$62-$68` (not necessarily visible; the night type `$56` is not
  counted), 1,132 frames held. All of them are inside the 11,300 displays
  where the PMG model matches (`atari_sprite_model.py check`, re-run: all N/N) and the M2 reference reports 0 bugs
  (`STAGE5_M2B_FORMAT.md` section 1, not re-run here).
- **Gaps [U]:** no condemned (`$32=1`) or steering-test (`$32=3`) contact captured (same code path as construction and
  rain). No frame identified as a solid roadside-object crash with PMG recorded. No full-night (`$42=0`) skid among the
  traced-register frames. If the collision work (another agent) finds a write to PMG on contact, reopen this.
- Side note: `ATARI_RE_SPEC.md` 5c says "`$42 = 0/6`: other car sprite tables (VBI `$BE87`)". The code at `$BE83-$BEA1`
  picks the **skyline colour** tables. Not edited here.

## 2. Where the pairs go now

### 2.1 The 118 limit [S, V]

Bank 1 `$1000` = 256 tiles = 128 pairs. `nes_sprite_chr.reserved_pairs()` keeps 10 blank:
- **0-7:** every tile index in nametable rows 8 and 9 (all 64 columns). Lines 61-62 show rows 71 / 72 with BG `$1000`
  after the line-60 bank switch.
- **127:** same rows: index 254 (the sprite-0 hit cell).
- **16:** sprite 0's pair (OAM tile 33); its rows 7-15 are fetched from bank 1.

The reservation is conservative: with the kernel's X = 272 only indices 0, 4-9, 254 are on screen on those lines.

### 2.2 Per group [V]

Normal sets (`$09/$0B/$0D` = 117, `$0A/$0C/$0E` = **118**); "new" counts in table order:

| group | pairs used | new |
|---|---|---|
| car (6 frames, H flip) | 7 | 7 |
| clouds 16 cc (day / night) | 3 | 3 |
| clouds 8 cc (fog) | 4 | 4 |
| traffic day `$97/$99/$9B` | 33 | 33 |
| traffic night `$91/$93/$95` | 30 | 29 |
| roadside type 0 | 12 | 11 |
| roadside type 1 | 10 | 9 |
| roadside type 2 (gas station) | 11 | 11 |
| roadside terrain type (`terrain - 6`) | 11 | 10-11 |
| **total** | | **117 / 118** |

Hazard sets: `$9D` 97-98, `$9F` 99-100 (**18-21 spare**): car 7, clouds 7, traffic 15 / 17, roadside about 69. They use
exact (not snapped) roadside tiles, hence the larger roadside share.

### 2.3 CHR-RAM, 32 KiB [S]

| bank | `$0000` | `$1000` |
|---|---|---|
| 0 (top / bottom of screen) | written at boot, not read by any visible fetch (4 KB) | dashboard, message, hit, dash sprites; free: 44-121, 31, 255 |
| 1 (road band) | road tiles, horizon pool 32-121 (mesa 29-62, skyline 64-88 tiles), ground copies 122-254; free singles 31, 255 | the leg's sprite set (118) + 10 blank pairs |
| 2 | never written | never written |
| 3 | never written | never written |

**Mapper 30:** CHR bank = bits 5-6 of the same register as the PRG bank, and it switches **both** pattern tables (8 KB).
Any PRG write below 32 selects CHR bank 0 (trampolines, `_sky_copy`). The kernel writes `$20` on line 60 and `$00` on
line 177. So free space in banks 0, 2 and 3 is **not** visible to band sprites unless the whole band bank is switched,
and a bank used for the band must also carry the road BG, ground copies and the horizon pool.

## 3. Options

Budgets used (HANDOFF): fixed 132 B, `_FIXHI` 197, bank 4 1,289, bank 5 13,829, bank 6 empty, RAM 408, ZP 19.
`_spr_upload` reads the tile pool from bank 4 only. A new tile costs 32 B in the pool + 2 B for each set that lists it:
68 B if all 18 sets list it, 44 B for the 6 normal sets.

| | option | pairs gained (normal sets) | ROM / RAM | leg start / vblank | fidelity | effort | fit checked |
|---|---|---|---|---|---|---|---|
| 0 | **do nothing** | 0 (none needed) | 0 | 0 | unchanged | none | yes |
| A | **line-61 scroll to the blank row Y 88** | **+8** (spare 8-9; hazard 26-29) | +8 B bank 4 (`_spr_pairs`); 0 fixed, 0 RAM | none until art is added: about 600 cycles per tile, +4.8k for 8 (display off) | identical pixels expected | small | **yes, generator asserts** |
| B | clouds per leg kind, overlaid slots | +3 (+11 with A [E]) | about -6 B per set | slightly less | lossless | small-medium | sizes only |
| D | lossy trims | 1-23 | none | none | worse | small | sizes only |

### 3a. Option A: move the lines 61-62 scroll to tile row 11 (recommended if room is wanted)

- Nametable row 11 (Y 88) is the sky tile 16 in all 64 cells of both nametables and is never rewritten (D20) [V content,
  S never written: the skyline jobs write rows 12 and 28 (`sky_gen.json` `jobs_vram` `$2180/$2580/$2380/$2780`), the
  rpm blink rows 14-15, and no `src` literal addresses row 11]. Lines 61-62 then show rows 88 / 89 = tile 16 only. Reserved pairs become **8** (tiles 16/17) and
  **16** (sprite 0): 126 free instead of 118.
- Change: `tools/nes_road_gen.py` `y61 = 88` (two immediates of the generated kernel: Y `71 -> 88`, `v` low byte
  `$02 -> $62`; same size, same cycles); `reserved_pairs()` takes its rows from the same `y61` (not a second
  hard-coded number, so the two cannot drift apart).
- `-ChrBank 0` gets the same kernel Y; bank 0 `$1000` tile 16 is a blank road index, so no visible change is expected [S].
- **Checked [V]:** with reserved `[8, 16]`, `choose()`, `m2_tables()` and `rs_tables()` run with all their asserts
  (slot identity across terrains, set sizes): 126 free, normal sets 117-118.
- Art that then fits: 8 tiles in every set = 544 B of bank 4 (1,281 left after the table), 352 B if only normal sets.
- Follow-ups and risks:
  - [U] no kernel build or Mesen run; check lines 61-62 pixels, `nes_smoke`, `nes_layout_check.py`, `nes_oam_m1`
    (it reads the reserved list from `spr_gen.json`).
  - The clip dummies use tile 1 (pair 0). By the fetch timing they are read with CHR bank 0 mapped (lines 179+), so
    bank-1 pair 0 does not matter [S]; `nes_oam_m2_dummies` asserts OAM tile 1 but not that bank-1 pair 0 is blank (only
    its comments mention it). Moving `DUMMY_TILE` to 17 is an optional precaution and would need that assert updated.
  - Tile numbers change, so what the known line-179 spill shows (bank 0's tile of the same number) changes too.
    Putting the new pairs at the end of `_spr_pairs` (pair 0 in the slot that pair 8 leaves) keeps nearly all numbers.
- Variant without a kernel change (keep Y 71, reserve by visible cells): pairs 1, 5, 6, 7 are never shown (+4), and a
  matching finds fixed-block tiles that fit pairs 0, 2, 3, 4, 127 (+5). It depends on tile contents and road data and
  was **not** run through the generator; A is simpler and does not depend on the art.
- Pair 16 as well: no tile of the fixed block, as stored, is blank on rows 7-15, so +0 without extra work.

### 3b. Option B: only the cloud tiles the leg can show

Fog (terrain `$0E`) draws only the 8 cc clouds (4 tiles), every other terrain only the 16 cc clouds (3). Putting both in
the same 4 slots shrinks the fixed block from 14 to 11 [V]. The descriptors can stay (kinds never mix within a leg), but
the generator's "same tile in every terrain of the class" assert and the fixed-block unification must be changed.
Not prototyped.

The same idea on traffic helps fog legs only: they always use the night pages [V: fog capture, 600/600 odd frames] and
never roadside type 0, about 42 tiles of the `$0E` set [E]. It gives the other five terrains nothing.

### 3c. Option D: lossy trims [V]

| trim (normal sets) | pairs saved |
|---|---|
| lossless shift dedupe, upper bound (needs per-sprite y offsets: new descriptor format) | 1-2 |
| drop roadside approach 6 (the far dot added in M2b) | 1-2 |
| merge tiles differing in <= 1 / 2 / 4 pixels | 2-4 / 11-13 / 19-23 |

### 3d. Examined and not offered

- **Mirroring / dedupe:** already applied across all groups (without flips a normal set would be 129). Cross-group
  sharing is only 1-2 tiles.
- **Per-leg upload over unused tiles:** sets are already per terrain and hazard class. Hazard legs have 18-21 spare,
  but police and traffic crashes happen on normal legs. The horizon pool in bank 1 `$0000` has only 2 slots spare on the
  largest skyline (88 of 90), so it is no guaranteed space.
- **Streaming tiles during a crash:** `STAGE5_OAM_DESIGN.md` 6.3: about 3 tiles in an odd NMI, 0 in an even NMI or during
  a skyline upload, and traffic stays on screen, so any victim tile may be in use. Not re-measured.
- **Tile pool in bank 6:** gives ROM room, not pairs; `_spr_upload` maps one bank.
- **Day set in CHR bank 1, night set in bank 2:** pages are chosen for all cars at once (`$00 < 4`), so a day-only
  normal set would be 88-89 pairs and a night-only one 86-87 [V sizes]. **Not offered: not shown to fit.** Blockers:
  - it changes the sets decided in D35/D40 (day and night pages resident together), which `HANDOFF.md` does not reopen;
  - bank 2 `$0000` must copy the band BG, so the mid-play skyline upload goes into two banks; that NMI has no spare
    vblank time, so the upload would take about twice as many frames;
  - the code (variable bank in the cycle-counted line-60 write, two uploads, boot copy) was never sized against the
    132 B fixed bank / 197 B `_FIXHI`. The extra set lists alone are about 700 B of bank 4 [E].

## 4. Recommendation

1. **Do not make room for crash / skid / police art. Port them with the existing car and traffic shapes** (state,
   motion, colour byte, messages, radar light, sound). Cost in CHR: 0.
2. If a later step turns up new art, or the user wants slack because three normal sets are full, do **option A** (+8,
   lossless, 8 bytes), with a Mesen check of lines 61-62. Add B for +3 more only if 8 is not enough.
3. A need of more than about 11 pairs would need new study (the CHR-bank split of 3d is the large candidate, with the
   blockers listed there). Avoid D.

Open: the gaps listed in section 1; option A is not built or seen on screen; B and D are not prototyped.
