# Stage 5 step 3 milestone 2b (track A): roadside sprites, OAM 31-36 - reference, tables, builder spec

2026-12-06. Python only (no build, no emulator). **[V]** = checked by `python -I tools/nes_oam_ref.py check` against the 11,300 captured
displays (11,291 after the 9 before the first odd pass); **[S]** static; **[E]** estimate. Nothing in `src/` was changed.

```powershell
python -I tools/nes_sprite_chr.py rs [--snap-all] [--out DIR] [--sets-out DIR]   # tests/data/nes_roadside_tables[_snapall].s/.json (+ sets)
python -I tools/nes_oam_ref.py check [--rs-tables f] [--no-rs] [--json f]        # whole check, roadside included
python -I tools/nes_oam_ref.py pf                                                # front-priority test on the 113 shot displays
python -I tools/atari_sprite_model.py check                                      # placement hand + interpreter vs live
python -I tools/host_oam_build.py --rs-dryrun                                    # harness plumbing without a ROM
```

## 1. Results

| check | result |
|---|---|
| `atari_sprite_model.py check` (placement `$B30F-$B3C8`, hand model AND original code in the interpreter, vs live missile lines 0-184, `$2D`, `$2E`) | **all checks N/N in all 9 captures** (e.g. `roadside_hand=598/598 roadside_emu=598/598` per capture, `frame_all_hand` all), exit 0 |
| `nes_oam_ref.py check` default (traffic, clouds, roadside) | **bugs 0**: traffic/cloud counts identical to before (px_both 2,360,155) |
| `nes_oam_ref.py check --no-rs` | bugs 0 (unchanged M1/M2 behaviour) |
| roadside pixels: built OAM 31-33 + 8-per-line rule + palettes vs the model's missile object (`rs_*` counts) | truth 438,618 px, NES 441,972 px, **equal 432,537 (position AND colour), BUG value/colour/missing/extra = 0** |
| allowed buckets (all explained) | left-column cull 4,678 px; 9th-sprite drop 1,238 px (1,123 sprite lines); palette fallback colour 32,691 px (7.5 %); stale demand colour 136 px; occlusion difference (traffic/car over roadside, snap) 165 px; **spill on NES lines 178-179: 9,270 px in 810 displays (7.2 %)** |
| `check --rs-tables ..._snapall.s` | bugs 0 as well (snap-all variant) |
| `host_oam_build.py` selftest / `--rs-dryrun` / default differential vs the current ROM (`--rs off`) | PASS / 11,300 records, 0 disagreements, 10,764 with roadside sprites / 0 violations, 209,050 values compared |
| front priority `nes_oam_ref.py pf` (shots with RAM) | **0 of 2,676** roadside clock pixels (101 displays) are hidden behind the playfield on the Atari. The 11,300 captures hold no playfield RAM, so this is not measurable on them |

## 2. What the roadside object is (derived, [V])

* State: `$21` type (0-8), `$2E` approach `app` (= row >> 4), `$2D` x (HPOSM3; M2/M1/M0 at +1x/+2x/+3x the spacing), `$22` colour (COLPF3). Row =
  `tab_145C[(($2C>>1)&$78)|($6B&7)]`; shape = 17 bytes at `tab_86F1[type]:tab_87F8[app]`, missile line of its row 0 `dst = $B4 - row`.
  The 8 bits of a row are 8 clocks wide x `mult`: mult 2 for approach 0-1 of types whose `tab_10F6` is `$55` (0, 3, 4, 5, 6, 8), else 1. `$2D` already includes
  the `-4` of the double size.
* **Approach 6 exists** (row `$60`, 1,620 of 11,300 displays): a 1-2 pixel far dot. The M1 sets (apps 0-5) do **not** hold its tiles (86 of 108 tile
  references missing). Rows > `$60` (apps 7-12) never occur in the captures (treated as hidden).
* **Persistence [V]:** the Atari keeps the missile lines in memory. `row == 0` (250 displays, object passed the car): nothing is placed, the old
  object stays (190 displays) with unchanged `$2D/$2E`; a new object (`$B29E`, `$6B` falls by 2) clears lines 156-184 = the stale object disappears;
  fog and row `>= $54`: `$2D = 0`, hidden. Everything else equals a stateless build from (type, app, x, row) (10,666 of 10,856 displays; the
  190 others are the row-0 persistence). So the NES builder is **a function of persistent variables**, not of the frame: `rs_dst` is the only new state.
* Types `>= 3` exist only in the set of terrain `type + 6`; a leg change can leave a stale object of another terrain (54 displays), but it was never
  visible on those displays (0 displays reached `type_not_in_set` in the build). The builder still needs the guard (below).
* Not shown by the NES builder vs the Atari: pixels the Atari draws on lines >= 185 are the dashboard anyway; the NES sprite of a near object
  extends below beam 184 and draws on NES lines 178-179 (spill, above). Lines >= 180 are removed by the 8 clip dummies (Y 179).

## 3. The interface the asm has to implement (names are proposals)

**Placement port** (`$B30F-$B3C8`, not mine; it computes `$2D`, `$2E` as on the Atari) additionally leaves **`rs_dst`** (RAM byte, not ZP). `Builder.rs_port`
is the exact rule, per even logic frame (`tune_step $5D == 0`):

| event | `rs_dst` |
|---|---|
| tune frame | unchanged (nothing ran) |
| new object (the `$B29E` path ran) | 0, then the rules below |
| fog (`$30 == $0E`) and row `>= $54` | 0 |
| row == 0 | unchanged |
| otherwise | `$B4 - row` (8 bit; never 0 for row < `$B4`) |

**Builder** `_oam_roadside` (bank 4, via a `_oam_roadside_call` trampoline like `_oam_even_call`), every even logic frame after the placement port (window A,
after `_oam_car`/clouds). Inputs: `$21 $2D $2E $30 $32`, `rs_dst`, RAM `spr_rs_pal` (palette index chosen by the last odd pass = `Builder.rs_pal`). Output OAM 31-36 (bytes `$7C-$93`):

```
hide 31..36 (Y = $F0 only)
if rs_dst == 0 or $2D == 0 or app >= 7 or type >= 9: done
if type >= 3 and $30 - 6 != type: done                       # tile set of another terrain
c = 0 normal / 1 ($9D) / 2 ($9F) from _spr_hg[$32]  (hg $FF/6/7)   # also _spr_class[$32] / 6
r = _rs_idxC[(type*7 + app)*2 + ($2D & 1)];  n = _rs_f[r] >> 6;  if n == 0: done
Y = (rs_dst - 8 + t0) & $FF, t0 = _rs_a[r] & 15;  if Y >= 177: done   # starts below NES line 177
x16 = xn[$2D & (snapped ? $FE : $FF)]   (16 bit, _spr_xn_lo/hi), snapped = _rs_a[r] bit 7, x0 = (_rs_a[r] >> 4) & 7
sprite i (0..n-1): xs = x16 + x0 + 8*i;  if 0 <= xs <= 255 (hi byte 0):
      OAM[31+i] = (Y, _rs_t_i[r], ((_rs_f[r] >> 2i) & 3) << 6 | spr_rs_pal, xs)      # attr bit 5 = 0: in FRONT (D38)
  else slot 31+i stays hidden (whole-column cull, as for traffic)
slots 34-36 are never used (n <= 3 for every shape); they stay hidden.
```
Priority: slots 31-33 follow all traffic (15-30), so on a 9th sprite the roadside is dropped by the hardware (D36); `Builder`/check model this.

**Odd pass additions (window B, `_oam_traffic`):** (1) roadside colour demand before band 3 (`RS_AT`) when `$2D != 0`: `col = nes($22)` -> `alloc` -> `spr_rs_pal`
(already specified in M2_FORMAT section 5; `Builder.odd_pass` does it, `rs="state"`); (2) **palette patch**: for entries 31-36 with Y != `$F0`, attr = (attr & `$FC`) | `spr_rs_pal`
(`Builder.rs_patch`). Without (2) 9,773 px (2.2 %) have a wrong colour index [V, `NP_BUG_rs_colour`] because the allocation moves between odd passes.

Initialisation: `_oam_dummies_init` already hides 31-36; set `rs_dst = 0` and `spr_rs_pal = 1` at leg start / boot (the reference starts so).

## 4. Tables (`tools/nes_sprite_chr.py rs` -> `tests/data/nes_roadside_tables.s`, labels `_rs_*`, area `_CODE_4`)

* `_rs_idx0/1/2` (126 B each): record number per (type, app 0-6, parity); class 0 normal (snapped), 1 `$9D`, 2 `$9F`.
* Records in 5 parallel arrays (`R` entries, record 0 = empty): `_rs_a` (bits 0-3 t0, 4-6 x0, 7 snapped), `_rs_f` (bits 0-5 three flips `>>6`, bits 6-7 n),
  `_rs_t0/_rs_t1/_rs_t2` (OAM tile `2*pair+1`, 0 = none).
* The tile numbers come from the CHR sets with **approach 6 added** (`RS_APPS = 7`; `rs --sets-out DIR` writes the regenerated `spr_data.s`, `spr_tab.s`,
  `spr_gen.json`, `spr_m2.s/json`). Checked: `spr_m2.s` and `spr_tab.s` of those sets are **byte-identical** to the current ones (traffic/cloud slots unchanged);
  `gen` with the default `RS_APPS = 6` is byte-identical to the current output. Set sizes grow: normal 117/118 (was 116), `$9D` 97-98, `$9F` 99-100 of 118 free pairs.
  The set lists change, so the ROM needs `spr_data.s` regenerated (the pool grows 226 -> 228 tiles, +64 B).
* Tile numbers are the same in every terrain set that holds the shape (asserted by the generator), so the tables are indexed by class, not terrain.

| variant | index | records | total | notes |
|---|---|---|---|---|
| **A faithful** (`nes_roadside_tables.s`; hazard legs exact) | 378 | 229 x 5 = 1,145 | **1,523 B** | does not fit with the code in 1,663 B |
| **B snap-all** (`..._snapall.s`; single-width roadside on `$9D/$9F` legs snapped too) | 378 (189 if the parity bit is dropped: 63 per class) | 155 x 5 = 775 | **1,153 B** (**964 B** with 189 index) | max 1 px error on odd-clock single-width roadside of hazard legs; check: bugs 0 |
| A with packed records (n-dependent length 2+n bytes) | 285 (parity collapsed) | 818 | ~1,100 B | needs variable-length decode (not generated) |

Snap effect on placement (vs the exact model): A: 64,502 px in 3,612 of 6,762 snapped displays; B: 79,496 px in 4,524 of 8,578. A decision for the user (G3/fidelity)
together with the budget: with variant B and the ~400 B of code below, bank 4 (1,663 B) is used to ~1,550-1,560 B (964 + 400 = 1,364 with the 189-B index).

## 5. Resources

* **RAM:** 2 bytes (`rs_dst`, `spr_rs_pal`; the latter is already in the M2 hand-off plan). **Bank 4 code:** `_oam_roadside` ~250-300 B, odd-pass demand + patch ~80-100 B [E]. 
* **ZP:** the builder needs 4 temps (x16 lo/hi, flips byte, t0/x0 byte). It runs in window A, never at the same time as the odd builder, so it may **reuse the `ob_`/`sob_`
  temps (0 new ZP bytes)**; if it gets its own: **4 of the 19 free**. Must not touch `$A0:$A1`, `$7C`, `$7D-$E5`. Every temp the harness traps must be global (`::`).
* **Cycles per display [E, model 40 + 225 + 37 n + 33 clipped + 4 per hidden slot; the same cost model as traffic]:** even build 40-60 hidden (192 builds) .. 300-349
  (3,503) .. 350-388 (1,925); **max 388** (n = 3; n histogram over the even builds: 0: 238, 1: 3,599, 2: 1,215, 3: 568 of displays with state known). Odd pass: roadside
  alloc ~60 cycles (+130 per fallback, already in the 6-fallback worst case 3,600) and patch ~12 per visible sprite (<= 40). **Warning:** the measured odd-build host max is 3,866 of the
  3,900 bound (window B): adding the demand + patch (~100-170 cycles) exceeds it; the even-pass roadside (<= ~390) is in window A (>= 3.4k free, but clouds ~830 + car ~360 are there too).

## 6. Palette fallback numbers (roadside demand included) [V]

Over the 11,291 displays after the first odd pass (5,650 odd passes); fallback = any demand of the last odd pass fell back to the nearest loaded hue:

| policy | displays with a fallback | odd passes with a fallback |
|---|---|---|
| traffic + cloud demand only (no roadside) | 1,294 (11.5 %) | 647 (11.5 %) |
| **with the roadside demand (RS_AT = 3)** | **3,505 (31.0 %)** | **1,754 (31.0 %)** |
| SIMULATION: cloud + roadside tiles recoded to pixel value 3 (no entry-1 demand) | 222 (2.0 %) | 111 (2.0 %) |

Roadside demands: 5,458, of which 390 fell back (7.1 %); no fallback ever chose palette 2.

## 7. Unresolved / for the user or the orchestrator

1. Table budget: variant A does not fit; variant B (or packed records) does. Needs the user's call (fidelity of odd-clock roadside on rain / construction legs).
2. Line 178-179 spill (810 displays, 9,270 px): the clip dummies start at line 180. Options: dummies at Y 177 (conflicts with the line-178 design), or accept.
3. Window B headroom (above) for the demand + patch; the pixel-value-3 recode would also remove the roadside/cloud demand from the odd pass (saves ~100-200 cycles and 29 % of the fallbacks).
4. App 6 tiles require regenerating the sets (and `spr_data.s`) with `RS_APPS = 7`; normal sets are then 1 pair from full.
5. `$B364` fall-through and rows > `$60` never occur in the captures; not modelled beyond "hidden". The first `rs_state_unknown` displays of every capture (51) are not compared.
6. The PF-hidden test uses the 113 shot displays only (no playfield RAM in the captures).
7. `host_oam_build.py --rs build` is untested against a ROM (no asm yet): only `--rs-dryrun` (reference vs reference) ran; the ROM symbols it expects are `_rs_dst`, `_spr_rs_pal`, `_oam_roadside_call`.
