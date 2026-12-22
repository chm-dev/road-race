# GB/GBC drive-logic performance pass (perf-logic2, 2026-12-20..22, GBC-only milestone)

Scope of the final milestone: GBC-only performance (DMG dropped for now). Work was done in the
private scratch tree `build/gb_perf_logic2/` (own Gearboy on port 7816, `build_logic2.ps1`,
`prof_dump.mjs`); no header, bank/ABI, builder, renderer, platform, main or test files were
changed. Files changed in the shared tree (all bodies only, C reference kept and host-checked):

- `src/gb/game/collide.c` — `gb_coll_latches` target SM83 asm (`__SDCC && !GB_COLL_C_REF`), the
  fast byte C reference kept under `GB_COLL_REF`, plus the asm tables/scratch. Predecessor's fast
  C function stays compiled on the host (no `__SDCC`).
- `src/gb/game/road.c` — `road_project_asm` target asm (geometry calls it instead of C
  `road_project`, which is excluded from the target build only), and the `gb_road_accumulate`
  loop-2 transform (`(h ^ 0xF7) + 9` instead of 6 ops) unrolled x2 (25 iterations of 4 reads /
  2 stores). Previous milestone's road geometry/accumulate asm already in the tree; C references
  still under `GB_ROAD_REF`/host.
- `src/gb/game/steer.c` — `steer_step` inlined into `gb_steer_input` (3 calls gone); `view_scroll`
  negative branch uses 8-bit arithmetic (`uint16_t` temporaries removed).
- `src/gb/game/speed.c` — `rpm_of` index computed in 8-bit (`uint8_t i`); `gb_car_x` simplified
  (proved `t + $A8 <= $8E`, so `gb_adc(..., s>>8)` carry-in is always 0: `x = ~(t+h) + $BC`).
- `src/gb/game/traffic.c` — `gb_traffic_object_step` count loop unrolled (7 compares, no loop);
  `gb_sbc`/`gb_adc` calls at $AD19, $ADBE/$AE0E replaced by direct byte arithmetic/carry tests.
- `src/gb/game/roadside_place.c` — `gb_roadside_place` uses 8-bit x + carry instead of `uint16_t`.
- `docs/GB_PERF_LOGIC.md` (this file).

No header, ABI, bank layout (`#pragma bank 9` untouched) or build-script changes. Bank 9 scratch
used by the collision asm is ~145 B WRAM (C0B3.. C1C6 range in the map) and ~446 B of ROM tables.

## Validation (all green)

Host guards (zig cc C path, C reference; `tests/host_gb_*.ps1`):

| check | result |
|---|---|
| `host_gb_collision` | 125,536 vectors, 0 differ |
| `host_gb_sprites` | 108,859 records, 0 mismatches |
| `host_gb_road` | 26,712 vectors, 0 differ |
| `host_gb_speed` | 18,258 vectors, 0 differ |
| `host_gb_traffic` | 69,662 records, 0 differ |
| `host_gb_drive` | 216,423 vectors, 0 differ |
| `host_gb_frame` | 1,364 vectors, 0 mismatching |
| `host_gb_flow` | 25,505 sequences / 74,073 steps, 0 differ |
| `host_gb_pump` | 35,506 vectors, 0 differ |

Gearboy C-vs-asm equivalence ROMs (renamed C reference vs target asm, whole ZP compared):

- Collision (`eq_coll_main.c` + `eq_coll_ref.c`, `run_eq_coll.mjs`): **6,000 GBC states, 0 fails**
  (163 states `$0F` nonzero, 197 `$10` nonzero), and **600 DMG states, 0 fails**. The dual path
  (mult==1 single-clock / mult>1 interval) is exercised by random `sizem`/`g_9F58/9F59`.
  Reference: `eqcoll_v6_big` (6,000 states, latest dual-path asm).
- Road (`eq_road_main.c` + `eq_road_ref.c`, `run_eq_road.mjs`, accumulate + geometry + odd):
  **9,000 GBC states (3,000 each), 0 fails** after the accumulate edit; same 9,000 states on DMG,
  0 fails.
- Worst-case heavy benchmark (`bench_coll_main.c`, `prof_bench.mjs`, crafted state: 11 dense
  shape rows, mult 4 both, car+2 bands in range): see measurements.

## Measurements (GBC double, M-cycles per game frame; 120-native attract windows)

Budget at 60 fps is 35,112 M/game frame (1.00 native/game). Profile units: 70,224/native frame,
M = units/2. `symmap.py` + `an.py` map bank-9 addresses using the `.map` + per-object `.sym`.

| build / tree state | game frames / 120 native | native/game | total M/gf | bank 9 M/gf |
|---|---|---|---|---|
| baseline (`gbase_prof_gbc.json`, start of milestone) | 60 | 2.00 | 70,224 | 20,112 |
| + collision asm + road project (gcoll/gcoll2; renderer WIP at 14:15-14:28) | 116-60 | 1.03-2.00 | 36,323-70,224 | 11,893-11,488 |
| final (`gcoll8_prof_gbc.json`, dual path + all edits) | **120** | **1.00** | **35,112** | **10,181** |

Lead's integrated gate on the renderer's tree (15:43 ROM with the v4 batch): **600/600 game
frames at 1.000 native/game (59.73 fps)** and **1199/1200 at 1.001 (59.68 fps)** over 1200
native frames. The v5 dual path in the tree adds margin on average without giving back the heavy
win (below). The renderer's per-frame deltas identified the only remaining over-budget frames as
heavy traffic frames, attributed to `coll_missile_proc` (`coll_latches+592`, bank 9 `0x655A`).

Bank 9 top functions, baseline vs final (M/game frame, exclusive unless noted):

| function | baseline | final (gcoll8) | note |
|---|---|---|---|
| `gb_coll_latches` family (latches + missile + band setup + band proc) | 10,385 (+helpers 1,000) | 1,946 (499 + 1,011 + 391 + 45) | 5.6x cut; missile part 1,011 average |
| `gb_road_geometry_odd` (incl. project) | 1,777 (incl 3,089) | 1,730 (incl 2,503) | |
| `gb_road_geometry` | 1,678 | 1,638 | |
| `gb_road_accumulate` | 1,519 | 1,365 | loop-2 transform/unroll |
| `road_project` / `_road_project_asm` | 1,225 | 773 | 3.5 calls/gf, 358→220 M/call, asm |
| `gb_traffic_object_step` | 499 | 386 | C: unroll + direct arithmetic |
| `gb_car_x` | 387 | 190 | C: 8-bit path, no gb_adc |
| `gb_dials_every` + `gb_dials_tail` | 242 + 203 | 239 + 198 | |
| `gb_speed_body` (incl children 653) | 320 (653) | 313 (554) | `rpm_of` 150→57, `throttle` 155→105 |
| `steer_input`+`steer_step`+`view_scroll` | 248+288+221 = 757 | 346+169 = 515 | `steer_step` inlined, view_scroll 8-bit |
| `gb_drive_scene_colours` | 153 | 153 | |
| `gb_coll_decision` | 121 | 120 | |
| `gb_roadside_place` | 115 | 100 | 8-bit v |
| `gb_random` | 78 | 58 | |
| `gb_road_curve_step` | 44 | 43 | |
| `band_byte` (C road_project helper) | 86 | 0 | not built in target |

Bank 9 overall: **20,112 → 10,181 M/game frame (−49.4%)**; total loop 70,224 → 35,112 (the
remainder of the total cut is the renderer/perf work: builder, OAM, sound, event schedule).

### Collision asm design and heavy-path work

`gb_coll_latches` target asm (source and C reference in `src/gb/game/collide.c`):

1. Setup: copy p0/p1 rows into interleaved `coll_pr[26]`; row 2 = `r172 ? $BD : $3C`; wheels
   `wheel_y % 3`; unrolled 13-row P1&P0 bit0 OR; `night = (ZP(32)==0 && ZP(00)<4) ? 3 : 0`.
2. Two band calls (`coll_band_setup` + `coll_band_proc`): G from `gb_spr_hg_coll` or
   `((ZP(4C+k)-$97)>>1 + night)&7`; `sh = G∉{0,3}`; `k2=2G+k`; top `$BE - gb_T1400[ZP(09)+1+k]`;
   row range from `gb_spr_coll_h[k2]`; `d = bx-carx`, case table (A1/A2 31x6, 30 cases: 0-15
   left, 16-30 right) for the fast path (`x+w<=256`) or 16-bit shift/mask/collapse for clipped
   x; P1-vs-P2/P3 row OR tests; blink override p2 row 8 = `$C3` in band 0 when `G==1`; all
   stored in a `coll_binfo[16]` per-band block used by the missile pass.
3. Missile part (`coll_missile_proc`, asm): mask precompute + row loop over the
   13-row shape range, with `m_on = dst && ZP(2D) && ZP(2E)<7 && ZP(21)<9`. Heavy-path version
   (in the tree):
   - **mask precompute**: for `mult==1` (common attract/new-object frames) the **single-clock
     fast block** tests the clock directly against car/band ranges using a 16-entry `coll_bits`
     table (0.8x cycles); for `mult>1` it uses **interval arithmetic**: each (mi,part) clock run
     `[start, start+mult)` is intersected with the target interval and converted to a bit mask
     with `rmask[d0]^rmask[d1+1]` (`coll_rangemask`), so mult 1/2/4 clocks cost the same
     (no per-clock loop over 16 clocks).
   - per-mi mask-zero flags (`coll_mcarmon`, `coll_mtmon`) skip car/tm blocks when their masks
     are all zero; per-row `bact` skips inactive band rows; `mcaron==0 && bact==0` skips rows.
   - band row bases pre-adjusted (`mp2b/mp3b += 170 - top`), blink row index precomputed,
     invalid rows store zeros only on the invalid path, mi0/mi1 unrolled, row range
     `[dst-170, dst-153)` intersect 0..12 iterated (no per-row `ri>16` check).
   - `coll_rangemask` handles clock-run wrap (split at 255) and target ranges clamped at 255.

Worst-case crafted heavy state (11 dense rows, `sizem=$C3`, both mults 4, car + both bands
active; same state run through v2 and v4/v5 asm in the bench ROM):

| build | `coll_missile_proc` | `coll_rangemask` | whole `gb_coll_latches` call |
|---|---|---|---|
| v2 (per-clock mask loop, no flags) | 8,421 | 0 | 10,028 |
| v5 dual path (heavy state → interval) | 4,844 | 943 | 7,272 |

-31% worst-case per call (−2,755 M). Average per game frame: v2 `coll_missile_proc` 812 M/gf;
v5 dual path 1,011 M/gf +0 (no `coll_rangemask` in the average window); v4 without the dual
path 1,184 + 400 = 1,584. Deltas: bank 9 9,977 (v2) → 10,181 (v5, +204 M/gf); v4 10,757
(+780). The dual path recovers ~580 M/gf of the v4 average regression while keeping the heavy
win.

### Road edits

- `road_project_asm` (B = x, C = y, returns flag): target-only asm, C reference `road_project`
  guarded out in target; 9,000-state GBC + DMG road equivalence 0 fails; host_gb_road 0/26,712.
  Cost 358 → 220 M/call (1,225 → 773 M/gf).
- `gb_road_accumulate` loop-2: transform `gb_T0800[v] = ((h ^ 0xF7) + 9) & 0xFF` (h = high
  nibble), unrolled to 25 iterations of 4 reads / 2 stores: 1,519 → 1,365 M/gf; 9,000-state
  GBC + DMG road equivalence 0 fails.

## Scratch commands (`build/gb_perf_logic2/`)

- Build own GBC-only ROM: `.\build\gb_perf_logic2\build_logic2.ps1 -Name gcoll8 -GbcOnly`.
- Profile 120 native attract frames: `run_logic2.ps1 -Script build/gb_perf_logic2/prof_dump.mjs
  -Rom build/gb_perf_logic2/out/gcoll8 -Machine gbc -Port 7816 -ScriptArgs .../gcoll8_prof_gbc.json`,
  then `symmap.py` + `an.py`.
- Collision equivalence: `build_logic2.ps1 -Name eqcoll_v6_big -Sources
  build/gb_perf_logic2/eq_coll_main.c,build/gb_perf_logic2/eq_coll_ref.c,src/gb/game/collide.c,src/gb/game/state.c,src/gb/game/tables_road.c,src/gb/gen/spr_coll.c
  -RequireSymbols _main -Define EQ_DEFAULT_TOTAL=6000`; run `run_logic2.ps1 -Script
  build/gb_perf_logic2/run_eq_coll.mjs -Rom ... -Machine gbc|dmg -Port 7816`.
- Road equivalence: `eqroad_v2` (9,000 states; `-Swap @{'src/gb/game/road.c'='build/gb_perf_logic2/road_try2.c'}`),
  `run_eq_road.mjs`.
- Heavy-state bench: `build_logic2.ps1 -Name benchcoll5 -Sources build/gb_perf_logic2/bench_coll_main.c,
  src/gb/game/collide.c,src/gb/game/state.c,src/gb/game/tables_road.c,src/gb/gen/spr_coll.c
  -RequireSymbols _main` (use `-Swap @{'src/gb/game/collide.c'='build/gb_perf_logic2/collide_v2.c'}`
  for the v2 comparison), `run_logic2.ps1 -Script build/gb_perf_logic2/prof_bench.mjs ...`.
- Scratch artifacts kept: `gbase_prof_gbc.json` (baseline), `gcoll*_prof_gbc.json` / `gcoll*_syms.json`
  (intermediate), `gcoll8_*` (final), `bench_v2.json` / `bench_v4.json` / `bench_v5.json`,
  `eqcoll_v6_big` (6,000-state v5), `collide_v2.c` (comparison v2), `collide_validated_v1.c`
  (first validated collision asm), generator scripts `mk_missile_v4.py` / `mk_missile_v5.py`,
  `mk_coll_try.py`, `mk_road_try2.py`, `road_pj_asm.txt`, `coll_*.txt`.
- Bank 9 free space with the final tree: **407 B** (15,977 used of 16,384; free 407).
