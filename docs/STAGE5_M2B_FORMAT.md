# Stage 5 step 3 milestone 2b: roadside sprites (OAM 31-36), cloud recode - spec for the 6502 builder

Revised 2026-12-08 (Python only: no build, no emulator; **built the same day, see section 13**). **[V]** = checked by the Python tools below against the captured Atari
displays; **[M]** = measured on the current ROM (host 6502 interpreter or earlier Mesen runs); **[S]** = static (read in the
source); **[E]** = estimate. Sections 1-12 are the design as written before the asm existed.

User decisions (2026-12-08, final): (1) cloud tiles only use pixel value 3; (2) roadside tables variant A (faithful, parity bit
kept) in PRG bank 5 with the builder, bank-4 lookups duplicated there; (3) roadside colour darkened by day like the traffic body
(D42), never black by day; roadside after traffic in OAM (D36), in front of the BG (D38).

**Building agent, read section 10 first:** `build.ps1` must be updated before the first `-Gen`, and the new reference does not
match the current ROM.

```powershell
python -I tools/nes_sprite_chr.py gen --out DIR        # DIR = scratch here; build.ps1 -Gen writes src/nes/gen
python -I tools/nes_oam_ref.py check --tables DIR       # must end "bugs": 0 (regenerate DIR first: the check builds tiles live)
python -I tools/nes_oam_ref.py check --tables DIR --rs-at 3 | --no-rs      # the alternative policy / without roadside
python -I tools/nes_oam_ref.py place                    # placement rule vs the live $2D / $2E
python -I tools/nes_oam_ref.py pf                       # front-priority test on the shot displays
python -I tools/host_oam_build.py --rs-dryrun --tables DIR
python -I tools/nes_sprite_chr.py rs                    # tracked copy tests/data/nes_roadside_tables.s/json (= spr_rs.s data)
```
`Builder` in `tools/nes_oam_ref.py` (`odd_pass`, `even_pass`, `rs_place`, `roadside`, `rs_colour`) is the byte-exact reference.

## 1. Results [V]

| check | result |
|---|---|
| `nes_oam_ref.py check` (roadside on) | **bugs 0**; traffic + cloud pixels 2,360,155 equal; roadside `NP_*` (no palette patch) has no BUG bucket |
| `check --no-rs`, `check --rs-at 3` | bugs 0 |
| `place` (rule of section 5 vs live `$2D`, `$2E`) | 5,641 even frames, **0 mismatches** |
| `atari_sprite_model.py check`; `pf` | exit 0 (all N/N); 0 of 2,676 roadside clock pixels behind the playfield (101 shot displays) |
| roadside pixels (built OAM + 8-per-line rule + palettes vs the model's missile object) | truth 438,618, NES 441,972, present in both 432,537 (colour differs only on the 132 stale pixels below) |
| allowed buckets | left-column cull 4,678; 9th-sprite drop 1,238 px (1,123 sprite lines); palette fallback colour **0**; stale demand colour 132 (`$22` or day / night changed after the last odd pass); occlusion difference 165; spill on NES lines 178-179 9,270 px in 810 displays |
| **black by day** (user rule) | **0 pixels** (`BUG_rs_black_by_day`, `rs_px_black_by_day_stale_demand`). This needs the demand on every odd pass (section 3.2): demanding only when `$2D != 0` gave 66 px on 3 fog displays |
| host harness `--rs build` plumbing | run against a mock ROM (the reference reading emulated memory): 11,300 records, 293,800 values, 0 violations; an injected bug is reported. **Not run against real asm** |
| `host_oam_build.py --selftest`, `--rom-checks`, `--rs-dryrun`; `host_oam_car.py` | PASS on the current ROM; 11,300 records / 0 disagreements; 0 mismatches |

### Palette fallback (odd passes with a fallback, of 5,650) [V]

| design | with the roadside demand | without | displays with one |
|---|---|---|---|
| before (cloud takes an entry-1 slot) | 1,824 (32.3 %) | 647 (11.5 %) | 3,645 of 11,291 |
| **now (cloud in entry 3)** | **425 (7.5 %)** | **111 (2.0 %)** | 850 |

Wrong-colour pixels: traffic 8,154, roadside 0, cloud 0. The count of passes does not depend on `RS_AT` (a fallback happens when
more than 3 distinct entry-1 colours are demanded); only which object gets the wrong colour does.

## 2. Palette layout

| palette | shadow bytes | entry 1 | entry 2 | entry 3 |
|---|---|---|---|---|
| **1** | +16 +17 +18 | first demand (the roadside when `$2D != 0`) | COLPM3 | **cloud colour** |
| 3 | +22 +23 +24 | allocated | COLPM3 | COLPM3 |
| 0 | +13 +14 +15 | allocated | COLPM3 | COLPM3 |
| 2 | +19 +20 +21 | car (M1, `_oam_car`), unchanged | | |

Entry 1 of an unused palette stays `$0F`. Cloud colour = `_spr_cloud_col[$30 == $0E ? 2 : ($42 != 0 ? 0 : 1)]`.

Why palette 1 entry 3 breaks nothing in the band:
- Car and traffic tiles use pixel values 1-2, roadside tiles value 1, cloud tiles value 3 only: asserted by
  `check_pixel_values` in the generator for every set [V].
- Sprite 0 (`road.c`: attr `$20`) and the 8 clip dummies (attr `$20`, blank tile) use **palette 0** [S].
- Fuel marker and radar light use palette 0 (`dash.s`, `CHR_BAND_BANK`); the kernel tail restores palette 0 on line 178 (D37).
  Nothing below line 178 uses palette 1 [S].
- `dash.s` writes +13..+18 once at boot / leg start (display off): before the first odd pass the clouds show `DSC_SPR_PAL13`
  (before this change they showed `DSC_SPR_PAL11` there).
- `-ChrBank 0` (marker red = palette 1) runs no builder, so is not affected.

## 3. Window B: where the work runs

### 3.1 A palette patch in window A is impossible (frame order) [S]

`src/main.c`: `rd_kernel -> oam_after_kernel -> rd_frame -> rd_wait -> oam_after_wait`. One display frame `n`, odd logic:

1. `rd_frame` runs the **odd** logic (starts in window B of frame `n-1`).
2. NMI `n-1` (during the logic, or after it while `rd_wait` waits; odd logic is 6.1-10.5k cycles against a 7.07k window B [M]).
3. `oam_after_wait` (**window A of frame n**): clouds, car.
4. `rd_kernel` (band of frame n).
5. `oam_after_kernel` (**window B of frame n**): `_oam_traffic`, which makes the palette allocation of this odd logic.
6. `rd_frame` (even logic).
7. **NMI n: OAM DMA + palette upload.**

Steps 3 and 5 reach the same DMA, but **3 runs before 5**: in window A the allocation of this odd pass does not exist yet. A
patch there would write the previous pass's palette index (`check --rs-at 3` counts that case as `NP_BUG_rs_colour`: 15,685 px).
A patch after the following even logic would reach NMI `n+1`, one frame after the palette bytes.

### 3.2 Specified solution: the roadside is the first demand (`RS_AT = 0`), on every odd pass, no patch

With the cloud demand gone, the roadside takes the first demand: it always gets **palette 1**, so OAM 31-33 always carry palette
1 and the odd pass never touches them. `_spr_rs_pal` is **not needed** (constant 1). [V: `rs_demand_not_palette_1` = 0, no `NP` bug.]
The demand is made **whether or not `$2D` is non-zero** (192 of 5,650 odd passes have no object): an object that appears on the
next even frame then never meets an unused (`$0F`) or car-coloured entry. Fallback passes stay at 425.

| policy | odd-build max, predicted [E on M] | mean | wrong-colour px traffic / roadside |
|---|---|---|---|
| current ROM (cloud + traffic) | 3,884 [M] | 1,574 | |
| **`RS_AT = 0`, no patch (specified)** | **3,832** | 1,544 | 8,154 / 0 |
| `RS_AT = 3` + patch of 31-33 in window B (works, not specified) | 3,870 | 1,647 | 6,480 / 1,597 |

Method: per odd record, measured cycles of the current ROM (`host_oam_build.py --cycles-out`) minus the old demand-0
instructions plus the new ones, alloc paths counted from `ob_alloc`. Prediction, not a measurement: the harness bound 3,900 must
confirm it on the real asm. Under it `pal_late_even` is unaffected (window B total not larger than today).

### 3.3 Window A and the even logic

- **Odd parity: nothing new** (clouds <= 835, car <= 361 [M]). Design worst already ends near line 56 [E] (odd logic to ~45).
- **Even parity:** the even logic gains the placement (trampoline ~45 + ~130), window A gains the builder (trampoline ~45 +
  <= 390) **[E]**. Design worst: 13,957 cycles from `_rdk_done` to the hit - 3,900 (window B) - 7,581 (even logic) - 175 - 835 -
  361 - 440 - ~60 = **~600 cycles (~5.3 lines) spare [E]**.
- Not measured. The building agent should probe the last scanline at the end of `_oam_after_wait` (must be < 59) and keep
  `pal_late_even` = 0 (`tests/nes_oam_measure.mjs`). The even palette is written before `_tr_roadside` (`_rd_pal_end`), so the
  placement does not move that deadline.

## 4. Odd pass changes (`src/nes/oam_traffic.s`, bank 4)

**(a) Replace demand 0** (the horizon colour block before `BANDM 0`, including `sta _spr_cloud_pal`) by the roadside demand
(after `ob_setup`; `sob_cl = 0` stays):

```
        lda     g_22                    ; on EVERY odd pass (no test of $2D)
        jsr     ob_nes                  ; the traffic body rule (D42 / D38)
        cmp     #0x0F
        bne     8$
        ldx     sob_dk
        beq     8$                      ; night / snow night: black allowed
        lda     #0x00                   ; day greys $00-$08
        ldx     g_22
        cpx     #0x10
        bcc     8$
        lda     #0x09                   ; day $10, $C0
8$:     sta     ob_S                    ; first demand = slot 0 = palette 1
        jsr     ob_hue
        sta     ob_Sh
```
(~65 cycles, ~85 on the black path [E].) Add `.globl g_22`. No `sob_one` needed: a first demand never falls back.

**(b) Cloud colour** to shadow +18. Compute it in `ob_setfull` into a new global `sob_ccol` (its inputs `$42`, `$30` are in the
setup cache key) and in `bend` replace `sta __crt0_paletteShadow+18` (of `c3n`) by `lda sob_ccol / sta __crt0_paletteShadow+18`
(after the `c3n` stores, which share one `lda`).

**(c)** The even pass is unchanged: `_spr_cloud_pal` keeps the value 1 from `_oam_dummies_init`; cloud OAM bytes are unchanged
(`flip | $20 | 1`). `spr_m2.s` is byte-identical to the current one [V]; only the cloud tile **pixels** change (`spr_data.s`).

### Roadside colour by day [V]

Rule: `v = nes(a)` as the traffic body; if the D42 condition holds (day, not the snow night) and `v = $0F`: `$00` for `a < $10`,
else `$09`. This is the first non-black `_spr_a2n_dk` entry going up in luminance within the same hue (asserted by
`check_rs_colours` for every reachable `$22`). Night and snow night are untouched.

Every reachable `$22` (`tab_9116[type]`, type 3 = `(R & $F0) | 8`, night spawn `$04`; `$B2EC-$B304`):

| `$22` | source | `_spr_a2n_dk` | **day roadside** |
|---|---|---|---|
| `$00` | type 0 | `$0F` | **`$00`** |
| `$04` | night spawn (shows by "day" in fog and at dawn) | `$0F` | **`$00`** |
| `$06` / `$08` | type 8 / type 7, type 3 hue 0 | `$0F` | **`$00`** |
| `$10` | type 5 | `$0F` | **`$09`** |
| `$C0` | type 4 | `$0F` | **`$09`** |
| `$0A` | type 1 | `$00` | `$00` |
| `$48` | type 2 | `$16` | `$16` |
| `$C6` | type 6 | `$0B` | `$0B` |
| `$18 $28 $38 $48 $58 $68 $78 $88 $98 $A8 $B8 $C8 $D8 $E8 $F8` | type 3 | `$08 $17 $07 $16 $15 $13 $13 $12 $11 $0C $0B $0B $0A $09 $08` | same |

So six values would have been black. Greys land on `$00`, not on the D38 `$2D`: `_spr_a2n_dk` never produces `$2D` (D42 day road),
and fog ground is `$2D`, where a `$2D` object would be invisible. **For the user to judge (G3).** Before this change `$10` / `$C0`
were `$0F` by day even without D42.

**Roadside colour = ground colour** (static: every terrain, day / night ground `$42` through the D31 / D29 ladder, every `$22`
reachable there: types 0-2, type `terrain - 6`, night spawn `$04`) [V]:

| state | invisible `$22` |
|---|---|
| day, terrain `$09` (ground `$07`) | **`$38`** (type 3, 1 of 16 random colours; 72 captured records) |
| day `$0A`-`$0D`, fog `$0E` | none |
| night (ground `$0F`), only an object spawned by day that is still there | `$00` (type 0; `$09`-`$0C`), `$C0` (type 4, `$0A`), `$10` (type 5, `$0B`) |
| snow night (ground `$00`) | `$08` (type 7, if spawned while `$00 >= 4`) |

The roadside is never on the road (front-priority test), and by day it never produces `$2D` (the road colour).

## 5. Placement port `_rs_place` ($B30F-$B3C8 without the missile copy), bank 5, inside the even logic

**Where:** in `road_live.s` (fixed `_CODE`), even path: `jsr _tr_roadside / jsr _rs_place_call / jmp rdf_end`. `_rs_place_call`
is a `_FIXHI` trampoline for bank 5 (same `__current_bank` protocol as `_oam_even_call`; `_sky_copy` restores it if the NMI
lands inside). Not in window A: on the Atari `pump_entry` `$B3CA` follows in the same frame and reads `$2E` / `$21`
(not ported yet). Do not call it from `_tr_roadside` itself: `tools/host_traffic.py` runs that routine without banking.
Not gated by `CHR_BAND_BANK`. `_rs_place` starts with `lda g_5D / bne` -> rts (tune frames: nothing runs).

State: `g_2D`, `g_2E` (new, `_BSS`, global; Atari `$2D` x, `$2E` approach) and `_rs_dst` (new, `_BSS`, global; missile line of
the shape's row 0, 0 = nothing / hidden). `$21`, `$22` already exist (`_tr_roadside`).

```
row = _T1400[$5C + (((g_2C >> 1) & $78) | (g_6B & 7))]        ; = Atari tab_145C, equal in the ROM [V]
if g_30 == $0E and row >= $54:  g_2D = 0, g_2E = 6, rs_dst = 0, done
if row == 0:                    done (all three unchanged)
rs_dst = $B4 - row
g_2E   = row >> 4
Y = row & $FE ;  push = row >> 2
if g_21 == 0:         A = ((Y >> 1) EOR $3F) + $19 (CLC);   A = A + $007B,Y (no carry arises)            ; $B379
else if $7B bit 7:    A = ($60 - row) + $30 (C=0);          carry of this add is DISCARDED               ; $B366
                      A = A + (push EOR $1F)   (CLC first);  its carry goes INTO the next add
                      A = A + $007B,Y + that carry                                                        ; $B373
else:                 A = push + 4 (C=0);                   A = A + $007B,Y (CLC first)                  ; $B35D
g_2D = A
if g_2E < 2 and g_9F58 != 0:  g_2D = g_2D - 4                 ; $B3C0 (sizem_tab[2..5] = 0, approach 6 skips)
```
- `$007B,Y` is `adc 0x007B,y` (absolute indexed): `$7B` = object side byte and the road pair positions at the Atari addresses.
- The Atari's temps `$0C`, `$0D` are **not** free zero page on the NES: use own temps (`orb_*`, global).
- `row <= $60` for every reachable index (`$6B & 7` is never 7) [S], so `g_2E <= 6`.
- `$B35D` result 0 would fall into `$B366` with an unbalanced stack; never reached (reference asserts). Store the 0.
- `Builder.rs_place` is the reference [V: 0 mismatches on 5,641 even frames].

Other required hooks:
- `_tr_roadside` (`traffic.s`, bank 0, 104 B free): after the `dec g_6B` at `$B29C` add `lda #0 / sta _rs_dst` (new object:
  `$B29E` cleared the missile lines). 5 bytes. `_rs_dst` must exist also in `-ChrBank 0`.
- `_oam_dummies_init` (boot, leg start): set **`_rs_dst = 0` only** (as `sub_8000` clears the missile page). `sub_8000` does not
  write `$2D` / `$2E`, so they are not touched; at reset they are 0 from the crt0 RAM clear [S]. 31-36 are already hidden there.

## 6. Roadside builder `_oam_roadside` (bank 5, `_CODE_5`)

Called through `_oam_roadside_call` (`_FIXHI` trampoline like `_oam_even_call`, bank 5: write `__current_bank`, then map) from
`_oam_after_wait` **only when `g_2F` bit 7 is clear**, after the car, before `_oam_test_mask`; `.if CHR_BAND_BANK`. It only
builds (also on tune frames); the placement has already run in the logic.

```
hide 31..36 (Y = $F0 only)
if rs_dst == 0 or g_2D == 0 or g_2E >= 7 or g_21 >= 9: done
if g_21 >= 3 and g_30 - 6 != g_21: done                       ; tile set of another terrain
c = _rs_hg[g_32 & 7]: $FF -> 0, 6 -> 1, 7 -> 2
r = (_rs_idx0 + 126 * c)[(g_21 * 7 + g_2E) * 2 + (g_2D & 1)]
n = _rs_f[r] >> 6 ;  if n == 0: done
Y = (rs_dst - 8 + (_rs_a[r] & 15)) & $FF ;  if Y >= 177: done
h = g_2D & (_rs_a[r] bit 7 ? $FE : $FF) ;  x16 = _rs_xn_hi[h]:_rs_xn_lo[h] (signed)
x0 = (_rs_a[r] >> 4) & 7
for i in 0..n-1:  xs = x16 + x0 + 8*i (16 bit)
     if hi(xs) == 0:  OAM[31+i] = (Y, _rs_t{i}[r], (((_rs_f[r] >> 2i) & 3) << 6) | 1, xs)     ; attr bit 5 = 0: in front (D38)
     else slot 31+i stays hidden
```
Slots 34-36 are never used (`n <= 3`). Slot order = after all traffic, so a 9th sprite drops the roadside (D36).

## 7. Tables: `spr_rs.s` (generated by `nes_sprite_chr.py gen`, `.module spr_rs`, `_CODE_5`, all labels global)

| label | bytes | content |
|---|---|---|
| `_rs_idx0/1/2` | 126 each, contiguous | record number per (type 0-8, approach 0-6, parity); class 0 normal, 1 `$9D`, 2 `$9F` |
| `_rs_a` | 229 | bits 0-3 t0, 4-6 x0, 7 snapped |
| `_rs_f` | 229 | bits 0-5 = 3 flips (`attr >> 6`), bits 6-7 = n |
| `_rs_t0/_rs_t1/_rs_t2` | 229 each | OAM tile `2 * pair + 1`, 0 = none |
| `_rs_hg` | 8 | copy of `_spr_hg` |
| `_rs_xn_lo/_rs_xn_hi` | 256 each | copy of `_spr_xn_lo/hi` |

**2,043 B** in bank 5 (378 + 1,145 + 520). The check asserts the copies equal bank 4's. Record 0 = empty. Tile numbers are equal
in every terrain set that holds a shape (asserted), so the index is by class. `_spr_a2n_dk` is read only by the bank-4 odd pass.
The old `tests/data/nes_roadside_tables_snapall.*` (variant B) are removed.

## 8. Tile sets (bank 1 $1000, 118 free pairs) and bank budgets [V]

| sets | tiles (before -> now) |
|---|---|
| normal terrains `$09 $0B $0D` | 116 -> **117** |
| normal terrains `$0A $0C $0E` | 116 -> **118 (full)** |
| `$9D` | -> 97-98 |
| `$9F` | -> 99-100 |

- Sets carry roadside approaches 0-6 (`RS_APPS = 7`). **No pair is left on three normal sets**: crash / skid or police art will
  need another solution there.
- `choose()` now checks the size after the fixed block is unified (it used to pass an overflow silently).
- `spr_tab.s`, `spr_m2.s`, `spr_m2.json` are byte-identical to `src/nes/gen`; `spr_data.s` and `spr_gen.json` change.
- Bank 4: pool 226 -> 228 tiles, `spr_data.s` 11,060 -> 11,238 B (**+178**). `_CODE_4` today 14,894 B (1,490 free) [M map];
  with the data 15,072, plus ~35 B of odd-pass code [E] -> **~1,275 B free**.
- Bank 5: 2,043 B tables + ~350-450 B code [E] of 16,384.
- `_FIXHI` (248 free): two trampolines, parity test + call, init ~55 B [E]. Fixed `_CODE` (135 free): 3 B in `road_live.s`.
  Bank 0: 5 of 104 B. RAM: `_rs_dst`, `g_2D`, `g_2E`, `sob_ccol` = 4 B plus any temps.

## 9. RAM, zero page, symbols

- Global symbols the tests need: `_rs_dst`, `g_2D`, `g_2E`, `_rs_place`, `_rs_place_call`, `_oam_roadside`,
  `_oam_roadside_call`, `sob_ccol`. **`_spr_rs_pal` is not used.**
- Zero page: no new bytes needed. The **builder** (window A; not the placement, which runs mid-logic and uses `orb_*`) may reuse `ob_d ob_y ob_pa ob_n ob_xl` (ZP) and `ob_k ob_o ob_end ob_xc ob_t`
  (`_BSS`): window A, after the clouds, nothing live. It must **not** write the cached setup bytes (`sob_*`) or `_spr_cloud_pal`.
  Own temps, if any: prefix `orb_`, global (`::`). `*sym` only on `_ZP` symbols. Never write `$78-$E5`.

## 10. What the building agent has to change outside the builders

**Order matters.** `gen` now writes `spr_rs.s` (area `_CODE_5`) into `src/nes/gen`, and today's `build.ps1` throws
"Unexpected banked area" on it. **Change `build.ps1` first**, then run `build.ps1 -Gen`.

**Until the new ROM exists:** the new reference differs from `roms/road_race.nes` on purpose, so `tests/host_oam_build.ps1` and
`tests/nes_oam_m2.mjs` fail against it, and `nes_oam_ref.py check` / `nes_oam_refstate.py` without a tables argument stop
because `src/nes/gen/spr_rs.s` does not exist yet. The old tools are in git (`HEAD`).

**`build.ps1`:** add `spr_rs.s`, `spr_rs.json` to `$genFiles`; allow area `_CODE_5` in bank 5; check `_oam_roadside` and
`_rs_place` are in bank 5 and both trampolines in `_FIXHI`; update the "banks 5-6 empty" report line.

**`tests/host_oam_build.ps1`**, differential line:
```
--pass both --rs build --oam-allow 15-42 --allow __current_bank --allow _rs_dst --allow g_2D --allow g_2E
--own ob_ --own sob_ --own orb_ --own _spr_cloud_pal --ref tools\nes_oam_ref.py --max-cycles 3900 --max-cycles-even 1500
--max-cycles-rs 600 --max-cycles-place 300
```
In this mode the harness calls, per even record, `_rs_place_call`, `_oam_even_call`, `_oam_roadside_call`; it keeps `g_2D`,
`g_2E`, `_rs_dst` as the ROM left them, emulates the `$B29E` clear, and compares them and OAM 31-36 with the reference.
`--rom-checks` adds the roadside checks by itself when `_oam_roadside_call` exists (`orb_` temps).

**`tools/host_traffic.py`:** no change needed: it does not trap stores, so the new `sta _rs_dst` in `_tr_roadside` passes [S];
not run against new asm.

**`tests/nes_oam_m1.mjs`:** the mapper Lua accepts values 0 and 4 only: add **5** (the two bank-5 trampolines; they can run on
visible lines 0-58, else they count as "other write"); expected trampoline writes become **5 per frame** (traffic 2 per odd
frame, clouds 2 per frame, placement 2 and roadside build 2 per even frame).

**`tests/nes_oam_m2.mjs`:**
- add `g_22` (Atari 34) to the state sent to `nes_oam_refstate.py`, else every checkpoint reports palette mismatches. To compare
  OAM 31-36 also send `g_21` (33), `g_2D` (45), `g_2E` (46) and top-level `"rs_dst": <_rs_dst>`.
- the "<= 8 sprites on every line" check will fail by design (D36) when car + double-width car + roadside share lines: 9 sprites
  on 172 of 11,240 captured displays. Count entries 31-36 separately there.
- palette +18 is now the cloud colour (the reference gives it); the "nothing below line 177" check should still hold (dummies).

Not affected, by reading them: `nes_oam_dash`, `nes_oam_m2_dummies`, `host_oam_car` (car tiles and slots unchanged). The
Mesen suites have not been run against any new ROM.

## 11. What the roadside object is (derived earlier, [V])

* `$21` type (0-8), `$2E` approach (= row >> 4), `$2D` x (HPOSM3), `$22` colour (COLPF3). Shape = 17 bytes at
  `tab_86F1[type]:tab_87F8[app]`; the 8 bits of a row are 8 clocks wide x mult (2 for approach 0-1 of the types whose
  `tab_10F6` is `$55`: 0, 3-8; else 1). `$2D` already includes the `-4` of the double size.
* Approach 6 (row `$60`, 1,620 of 11,300 displays) is a 1-2 pixel far dot.
* The Atari keeps the missile lines in memory: row 0 leaves the old object, a new object clears lines 156-184, fog hides far
  rows. Hence the builder is a function of persistent variables and `rs_dst` is the only state beyond the Atari's own.
* A leg change can leave a stale object of another terrain: hence the type / terrain guard.

## 12. Open / not verified

1. All 6502 sizes and cycles for the new code are estimates; the window B figure is a prediction from measured current cycles.
2. The 9,270 px spill on NES lines 178-179 (810 displays): line 178 is blanked by the kernel and line 179 has no sprites by the
   OAM design (`STAGE5_OAM_DESIGN.md` section 4) [S]; the check counts them as drawn. Not looked at in Mesen.
3. One display after the roadside colour or day / night changes, the object has the previous colour (132 px, section 1). Before
   the first odd pass after a leg start, palette 1 holds `dash.s`'s start values.
4. Colour choices of section 4 (greys `$00`, `$38` = ground on terrain `$09`) have not been seen by the user.
5. The front-priority test uses the 113 shot displays only. Rows before the first placement of each capture (51) are not compared.

## 13. As built (2026-12-08, building agent)

- `src/nes/roadside.s` (new): `_rs_place`, `_oam_roadside` in `_CODE_5`; `_rs_place_call` (both builds) and `_oam_roadside_call`
  (`-ChrBank 1`) in `_FIXHI`; `g_2D`, `g_2E`, `_rs_dst`, `orb_row/push/y/n/f/a/xl/xh` in `_BSS`. No zero page added.
- Bank 5: 2,555 B (13,829 free). Bank 4: 15,095 (1,289 free). `_FIXHI` 197 B free, fixed bank 132 B, bank 0 99 B, RAM 408 B.
- Host (`tests/host_oam_build.ps1`, 11,300 displays, 293,800 values): 0 mismatches. Max cycles incl. trampoline: odd 3,827
  (bound 3,900; section 3.2 predicted 3,832), clouds 833, placement 208, roadside build 478 (section 3.3 estimated ~175 / ~435).
- A scratch random-state run (199,701 placement + build cases against the reference): 0 mismatches.
- Section 12 item 2 ("line 179 has no sprites by the OAM design") does not hold in Mesen: a band sprite crossing line 178 can
  show a few pixels on line 179 (`BUGS&FEATS.md`, near car's rear wheels). In the reference over the 11,300 displays a
  roadside sprite crosses line 179 (OAM Y 163-176) in 834 of them (traffic: 1,732; roadside without traffic: 761). The
  `nes_oam_m2` checkpoints showed 0 roadside pixels there. The dummy design is unchanged.
- Mesen `nes_oam_m2` never saw more than 6 sprites on a line, so the D36 9th-sprite assertion passed without being exercised.
- Mesen timing (`tests/nes_oam_measure.mjs`, 11,336 frames, deterministic start, same drive on `road_race_m2_passed.nes`):
  `pal_late_even` 0 / 0; `pal_late_odd` 528 (passed 530); overruns even 5,669 / 5,669, odd 3,891 / 3,891 (unchanged: the logic
  spans the NMI by design). Even frames, window A: worst `rd_kernel` entry line 38 (passed 33), minimum 2,443 cycles from there
  to the sprite-0 hit on line 59 (passed 2,968). These are the maxima of this drive, not the design worst of section 3.3.
