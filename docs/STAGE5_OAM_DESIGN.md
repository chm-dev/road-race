# Stage 5 step 3 - OAM build: design, measurements, milestone 1 as built (section 7)

2026-12-05 (6 Mesen runs of the current ROM). Prep for the OAM build (HANDOFF next step 1). **No `src/` change, ROM unchanged (131,088 B).** Two user
decisions are still open (8-sprites-per-line policy beyond D22, sprite palette mapping) and the real shapes come from
the RE side (`docs/STAGE5_SPRITES_RE.md`, not read here). **[M]** = measured in Mesen on the current ROM, **[S]** =
static (from the source), **[E]** = estimate / arithmetic.

Measurement: `node tests/nes_oam_measure.mjs [out.json]` (new, own Mesen on :9100, stops it; mailbox RAM `$0700`;
writes nothing under `tests/data` or `shots`). Hard reset + 90 frames as the smoke, then the smoke's main drive
(throttle, both ways, brake, night, radar/police twice) and, from run 3 on, a **dense-traffic segment by poke**
(capture D of `docs/STAGE5_TRAFFIC_LIVE.md`: `$3D=$0C`, `$79=$0A`, 120 miles to go -> density cap 7; 5,800 frames;
reaches 7 objects); with `$env:OAM_APPROACH='1'` also START (drift end) + 2,500 frames of city approach (rise,
skyline set upload in the NMI, arrival). Runs 7-8 also time the palette writes. Results of the runs are not kept in
the tree (temp JSON); rerun to reproduce.
Hooks: NMI vector, `_nmi_exit`, `_rd_frame_begin/_end` (parity = `g_2F` bit 7 at the end), `_rd_steer_end ->
_rd_pal_end` (= `_rd_road_step`), `_ds_dash_begin/_end`, `_rd_kernel`, `_rdk_hit`, `_rdk_done`, `_atari_geometry`
inside an even frame (D33 full pass), CPU writes to `$0200-$02FF`. All logic spans are net of NMI time.

## 0. Summary

- **Recommendation: window B, with a build budget of ~4.0k.** The full OAM build runs at the **start of window B
  (right after `rd_kernel` returns, line ~178), before the even logic**, from the state the odd logic left. It starts
  at a fixed time (the kernel is constant, 13,540 cycles), window B is 7,069-7,081 cycles [M] and no NMI can fall in
  it, so the build always ends before the NMI that DMAs it. **The binding deadline is not the OAM but the even
  frame's palette**: the even logic must still write the palette shadow / `_rd_mask_top` before that NMI (the NMI
  uploads them). Today its last palette write is at most **2,936** cycles after `_rdk_done` [M, 2 runs, incl. a city
  approach; 0 late], so build + call overhead <= 7,069 - 2,936 - ~50 = **~4.0k**. Design build 3.5k -> **~0.5k
  margin**; observed scene 2.2-2.6k -> ~1.5k. The even logic end moves from ~line 0 to ~line 29-33 [E] (deadline 59;
  idle after the even logic today >= 6.9-7.1k [M, 7 runs]). If the real shapes push the build past ~4.0k, the non-car
  part (roadside, horizon objects) moves to window A after the odd logic (same display frame, 1.4).
- **Window A alone fails at design worst.** After the odd logic 4.2-5.5k cycles are left today [M] (lowest 4,151, smoke
  run whose odd logic ended on line 22), but the design-worst odd frame (band shift + spawn + 7-object projection,
  dashboard frame, a 2.2k NMI inside) ends at ~line 45 [E], leaving ~1.6k against a 2.2-3.5k build. Every later
  odd-frame port (collisions, crash, police) makes A worse; B leaves the odd frame's window-A slack to those.
- **Existing condition found on the way (step 2, not changed here):** on ~3-4 % of odd frames (215-223 of ~5,650-6,900
  [M]) the odd logic writes the palette shadow after the NMI (`rd_colours` runs after the ~6.5k geometry pass), so that
  frame's band / message colours and mask are uploaded one frame late. Option B does not touch the odd logic (the even
  patch goes after the even logic, 1.4); option A would not either.
- **Latency is the same in both** (D32: sprites one frame behind the road). Both read `$43-$49 $53-$59 $62-$68
  $4C-$52` after the odd logic and before the next frame's `_rd_curve` (which can rewrite `$62-$68/$4C-$52` on any
  frame, see 1.4).
- **Placement:** bank 4 (with a 1-byte fix in `_sky_copy`, 2.2) or `_FIXHI` (builder ~0.6 KB of 844 B, but then
  collisions (step 4, ~0.4 KB + 1 KB table) cannot follow). Recommended: bank 4 for the builder, its tables and step 4.
- **Slot map:** 0 sprite-0 hit, 1-3 `dash.s`, **4-63 the builder** (60 slots). Disjoint bytes, both on the main thread:
  no race between them. (A DMA can catch `dash.s` half way through its 3 entries: existing, 5-120 frames per run [M].)
- **CHR:** 8x16 sprites from `$1000` (odd tile numbers): **41 free aligned pairs** (40/41 .. 120/121), nothing usable in
  `$0000`. Per-leg upload with the display off fits the existing leg-start path.

## 1. Where the OAM build runs

### 1.1 Frame timeline now (one frame = 29,780.7 cycles, one line = 113.67 cycles)

| point | scanline | cycles | source |
|---|---|---|---|
| NMI entry (OAM DMA first, then palette, stripes, sky upload, scroll) | 241 | 0 | [S] `nmi.s` |
| NMI end | 248-260 | 880-2,094 [M] (host worst 2,205, `nes_nmi_worst.py`) | |
| window A: NMI end -> `_rdk_hit` | ... 59 | 9,093 from NMI entry to the hit (80 lines); 6.9-8.2k for main | [M] `freeA` max 8,266 |
| kernel `rd_kernel` (hit poll, band 63-177, palettes line 178) | 59 -> ~178.2 | 13,540 constant | [S]/[M] |
| window B: `_rdk_done` -> NMI | 178.2 -> 241 | **7,069-7,081** [M] (62.2 lines) | `win_b` |

Main loop (`src/main.c`): `rd_kernel` -> `rd_frame` (logic of the next frame, starts at `_rdk_done`, may cross the
NMI into window A; must end before the hit) -> `rd_wait`. Odd = `g_2F` bit 7 set after the toggle. The odd logic
holds geometry + projection + the dashboard frame (`DS_PARITY = $80`), so it is the heavy one.

### 1.2 Measured (current ROM; at least 2 runs; the start is not deterministic)

| run | drive | frames | even logic | odd logic | odd end in window A: max line / frames | even end | idle after even, min | idle after odd, min |
|---|---|---|---|---|---|---|---|---|
| 2 | main drive | 5,536 | 6,387-7,422 | 6,478-9,865 | 11 / 349 | before line 259 (B / vblank) | **7,086** | **5,436** |
| 3 | main + dense | 11,336 | 6,398-7,461 | 6,096-9,750 | 15 / 590 | <= 259 | 6,656-7,167 (bucket) | 4,608-5,119 (bucket) |
| 4 | main + dense | 11,336 | 6,4xx-7,483 | 6,1xx-9,819 | 11 / 837 | <= 259 | 6,656-7,167 (bucket) | 5,120-5,631 (bucket) |
| 5 | main + dense | 11,336 | 6,386-7,470 | 6,1xx-9,851 | 11 / 777 | <= 259 | 6,656-7,167 (bucket) | **5,450** |
| 6 | main + dense | 11,336 | 6,388-7,511 | 6,123-9,741 | 17 / 844 | <= 260 | **6,934** | **4,764** |
| 7 | main + dense | 11,336 | 6,388-7,515 | 6,113-10,054 | 13 / 1,151 | <= 260 | **7,011** | **5,247** |
| 8 | main + dense + city approach (`OAM_APPROACH=1`: START, rise, skyline upload, arrival) | 13,840 | 6,387-7,488 | 6,121-**10,504** | 17 / 952 | <= 258 | **7,144** | **4,799** |
| smoke x3 (orchestrator, `FEASIBILITY.md`) | smoke | ~6,600 | 6.4-7.5k | 6.7-11.1k | 10 / 18 / 22 | <= 260 | - | **4,151** (`kpoll.min` of the line-22 run) |

**Ranges over the runs:** window B (`_rdk_done` -> NMI) **7,069-7,081** in every run; NMI 880-2,094; idle after the
even logic >= **6.9-7.1k**; idle after the odd logic >= **4.2-5.5k** (4,151 is the lowest seen, smoke); odd logic
ends in window A by line **11-22**; the even logic never ends in window A (it ends by line 260, i.e. just after the
NMI, in vblank). Idle = cycles main waits from the logic end to the sprite-0 hit, NMI time excluded = the most a
build placed after that logic can take (for the odd logic this equals "hit - max(logic end, NMI end)" on the worst
frames: `freeA` = idle in every run). Run 1 = run 2's drive without the warm-up guard (first-frame artefacts only).
"Bucket": runs 3-4 (and the even column of run 5) had 1-5 probe artefacts (time going backwards between two hooks,
the kernel hooks missing on ~20-50 of 11,336 stepped frames, no display-off: a Mesen stepping effect, not the ROM;
run 6 captured one: hit cycle < logic-end cycle); there only the 512-cycle histogram gives the minimum. Runs 6-8
drop them (`anom` counter: 4-8 per run).

**Palette deadline (runs 7-8)** [M]: wall cycles from `_rdk_done` to the last CPU write of the logic to the palette
shadow (`__crt0_paletteShadow`, 25 B) or `_rd_mask_top` before the NMI: **even 1,024-2,936** (0 even frames wrote it
after the NMI), odd 3,306-7,071 (**215 / 223 odd frames wrote it after the NMI**, ~3-4 %: an existing step-2
condition, the odd palette then shows one frame late).

Parts (odd frames): `_rd_road_step` 3,437-**6,544** (dense; 4,316-5,600 main drive; host fuzz said 6,285), dashboard
frame part 365-2,693 (`FEASIBILITY.md` D26 peak 3,599), odd logic minus both 1,334-**2,190**. Odd logic max by objects
on screen (`$62-$68` non-zero; the dense segment reaches **7**): 0: 8.8-9.2k, 1: 9.2-9.6k, 2: 9.4-9.7k, 3: 9.1k,
4: 9.4-9.6k, 5: 9.4-9.6k, 6: 9.5-9.8k, 7: 9.6-9.9k. Even `_rd_road_step` 1,147-1,597. D33 full geometry pass on an
even frame: **0** in all runs (only boot, leg start, pokes).

### 1.3 Design worst [E]

**Odd frame.** Parts measured separately (max each, so the sum is an upper bound): odd logic minus road step minus
dashboard <= 2,190 [M], dashboard frame <= 3,599 (`FEASIBILITY.md` D26 peak; 2,693 in these runs), `_rd_road_step`
<= 6,544 [M dense] (host fuzz 6,285): **~12.3k**. It starts at `_rdk_done`; with an NMI of 2,205 inside it ends
12.3 + 2.2 - 7.07 = 7.5k after the NMI entry = **line ~45**. (The measured worst, 11,104, ended at line 22 because its
NMI was short; a skyline-upload or 12-stripe NMI inside a peak odd frame is the coincidence that reaches ~45.)

**Option A** (build after the odd logic, after the NMI, before the hit): free = (59 - 45) x 113.7 - ~20 (kernel
pre-poll) = **~1.6k** vs a build of 2.2-2.6k observed / 3.5k design (`FEASIBILITY.md` "extras budget") -> **does not
fit**; today's measured minimum (4.2-5.5k) fits only the observed scene. Collisions (~0.15k typical, ~2k contact) and
the step 5-6 odd work would also have to share this slack.

**Option B** (build at window B start, before the even logic):
- Build: starts line ~178.2 (fixed), ends at 178.2 + X / 113.7. Bound on X with the spike's cost model (~135 per object
  + ~30 for the inline x conversion, ~37 per sprite fast / ~70 clipped, ~4 per hidden slot): design scene (11 objects,
  31 sprites) **~3.5k -> line ~209**; every one of the 60 slots on the slow path with 11 objects: ~6.3k -> line ~234.
  Both before the NMI at 241. **Proof: nothing runs between `_rdk_done` and the build, the kernel is constant, and the
  build has no data-dependent loop longer than its 60 slots**, so it always finishes before the next NMI.
- **Palette deadline (binding):** the NMI that DMAs the OAM also uploads the palette shadow and `_rd_mask_top`, which
  the even logic writes in `rd_colours` / `rd_night_mask` / `_ds_msgcol` (all before `_rd_pal_end`, ~1.0-2.9k into
  the even logic; the D33 full pass and the rest come after). With the build first, that write lands at
  X + ~50 + <= 2,936 after `_rdk_done`, which must stay below 7,069: **X <= ~4.0k**. Design scene 3.5k: ~0.5k margin;
  the 60-slot bound above does **not** hold against this deadline, so the builder needs a designed maximum (the scene
  is bounded: player 3 + traffic 7 objects (2 double) + roadside 6 + horizon 6 sprites; near cars of 2 sprite rows
  would add ~6 sprites, ~0.4k). A miss shows the even band's palette one frame late (no tearing: the shadow is
  complete either way, and the message colour line would show it). Remedies if the real build is > ~4.0k: move the
  non-car objects (roadside, horizon) to window A right after the odd logic (they then reach the same DMA, so the
  same display frame; ~1.0k there vs ~1.6k design-worst free), or move `rd_colours` earlier in the even logic.
- Even logic, delayed by X: available from `_rdk_done` to the hit = 7,075 + 9,093 - NMI (<= 2,205) = **13,963**.
  Need: even logic <= 7,511 [M] (+0.07k host fuzz on `_rd_road_step` even) + 3.5k = **~11.1k -> ends ~line 33**. With
  the D33 full pass (+~2.4k, only at boot / leg start / poke: objects are reset then, so the build is ~0.3k): ~10.3k.
  Measured idle after even >= 6.9-7.1k, so at 3.5k the even logic ends with >= 3.4k (30 lines) to spare.
- State reads: `$43-$49`, `$53-$59` are written only by the odd projection (`_tr_project`) and `_tr_leg`; `$62-$68`
  and `$4C-$52` also by `_tr_objects` (band shift / spawn, **every frame**, inside `_rd_curve`) and `$4C-$52` by
  `_tr_hazard_attr` (odd). The build runs after the odd logic and before the even `_rd_curve`: consistent snapshot.

### 1.4 Frame order with option B

```
loop:  rd_kernel                       ; band of the logic that just ended
       if g_2F bit7 (last logic odd):  ; window B start, fixed time, before the NMI
           oam_build                   ;   player, traffic (D22 fixed order), roadside, horizon objects
       rd_frame                        ; next logic (crosses the NMI)
       rd_wait
       if g_2F bit7 clear (it was even):
           oam_patch                   ; window A after the even logic: player x ($3F) [+ roadside if it moves on
                                       ; even frames, RE question]; DMA'd by the next NMI
```

Logic L whose road the kernel shows in frame N is shown as sprites in frame N+1, on both parities (D32): odd L ends
in window A of N, built in window B of N, DMA'd at the end of N; even L ends at the start of window A of N+1 (by
line 0 today, ~33 with the build), patched right after, DMA'd at the end of N+1. The patch does not delay the odd
logic (whose palette is already late on ~3-4 % of frames) and has >= 3.4k of window A for itself. After
`road_leg_start` the loop goes through `rd_kernel` first: no special case; the display-off NMI does no DMA.
A split variant (cars in window B, the rest in window A after the odd logic) reaches the same DMA and the same
display frame; it is the fallback for the palette deadline.

## 2. Placement, bank safety, CHR

### 2.1 Size [S/E]

`xa.s` `_oam_a` in `roms/spike_extras.map`: **603 B** (`$C2B3-$C50D`) incl. the 63-store hide run (190 B), plus the
512-B D15 x table `xd_xn_lo/hi`. The real builder: start at slot 4 (`X = 16`), hide from slot 4 (60 stores, 181 B,
or a loop of ~12 B at ~8 cycles per slot used last frame), D22 order (player, traffic in band order, then the rest
rotated: simpler than `_oam_a`'s rotation of everything), sources from the Atari bytes (band -> y, shape -> tiles,
`$43,X` -> x), x inline: `d = clock - $2C` (16-bit, signed), `x = d + (d >> 1) + 2` (= `((d*3)>>1)+2` for d >= 0;
clip when x < 0 or > 255), ~20-30 cycles per object instead of the 512-B table.
Estimate **~0.6-0.75 KB code + ~0.1-0.2 KB tables** (shape descriptors ~4 B x up to ~32 shapes, band/size tables).
Step 4 collisions (`_coll_a` 380 B + 1 KB window table `xd_pm1` + masks) will need another ~1.5 KB.

### 2.2 Bank safety [S]

- Mapper 30: one register at `$C000-$FFFF`, written through the `.identity` table (`crt0.s`, value = address low byte,
  no bus conflict); bits 0-4 PRG bank at `$8000`, bits 5-6 CHR-RAM bank (0 kept: all values < 32).
- **Who switches:** reset (bank 0) and `_sky_copy` only (`sky_up.s`): it maps `sky_bank`, copies, and ends with
  `lda #0 / sta .identity` = **bank 0 forced**. `_sky_copy` runs in the NMI during a skyline upload (city approach,
  mid-play) and from the main thread with the display off (boot, leg start). `__current_bank` (ZP, crt0) is set to 0
  at reset and **never maintained**. The NMI itself is fixed-bank code (`nmi.s`, `_ds_drain` in `_CODE`, RAM queue) and
  reads no bank-0 data, so it does not care which bank is mapped on entry; only the forced bank 0 on exit matters.
- **Consequence today:** main-thread code in banks 4-6 is unsafe if an NMI with a skyline upload can land in it (the
  return goes into bank 0). Under option B the build runs in lines ~178-234, where no NMI can occur, so a bank-4
  builder would be safe even unchanged; but anything later (collisions in the logic, which crosses the NMI) is not.
- **Fix (1 byte more in the fixed bank):** `_sky_copy` ends with `ldx *__current_bank / txa / sta .identity,x`
  instead of `lda #0 / sta .identity`; the main thread switches with the shadow first: `lda #4 / sta *__current_bank /
  tax / sta .identity,x` (and the same with 0 on the way back). An NMI between the two stores restores the bank main
  is about to map anyway. Trampoline in `_FIXHI`: ~20 B, ~25 cycles per call. `__current_bank` must be right on
  every path that reaches `_sky_copy`: it is 0 from reset and only the trampoline would change it, so `_sky_load_now`
  (leg start, called from bank 0 with the display off) and the NMI both restore bank 0 there, as today.
- The bank-4 code may call only fixed-bank code (bank 0 holds the rest of the game logic: `_ROADINIT`).
- `build.ps1` today throws on any banked area other than `_CODE_1.._CODE_3` ("Unexpected banked area"): bank 4 needs
  its area added there (`_CODE_4`, `-Wl-b`), as the sky banks are.

**Verdict:** safe with the `_sky_copy` fix; without it, safe only for code that never runs across an NMI (the
option-B build). Recommended: builder + its tables + step 4 in bank 4, fixed trampoline, `_sky_copy` fix in the same
change. Fallback without any bank change: the builder in `_FIXHI` (fits, ~0.6-0.75 of 844 B), step 4 then needs bank 4
anyway.

### 2.3 CHR [S] (`python -I tools/nes_layout_check.py`, PASS on the current data)

- CHR-RAM (iNES 1.0, mapper 30: 32 KB, 4 x 8 KB banks; the game uses bank 0 only). Sprites are **8x16**
  (`RD_CTRL_TOP = $B9`, band `$2000 = $A8`): the tile number's bit 0 picks the table, the pair is (`n & $FE`, `+1`).
- `$0000` (band BG): 254 used, free 31 and 255 = **no aligned pair**.
- `$1000` (top/bottom BG + sprites): used 0-30 (blank: road indices seen by the top/bottom windows), 122-229 dashboard,
  230-253 message, 254 hit tile; the pool indices 32-121 are never shown by the BG; sprites use 32-39 now (sprite 0
  32/33, fuel marker 34-37, radar light 38/39). **Free: 40-121 = 41 aligned pairs (82 tiles)**, plus single tiles 31 and
  255 (no pair).
- Need [E, to be replaced by the RE numbers]: a shape 3 sprites wide x 1 row = 3 pairs, x 2 rows = 6 pairs.
  16 shapes x 3 pairs = **48 pairs > 41**. Ways to fit: (1) **per-leg set** (only the shapes a leg can show: traffic vs
  hazard objects, terrain scenery), uploaded at leg start with the display off (`_road_leg_start` already does
  `_sky_load_mesa` there; source data in bank 3, 14 KB free, or bank 4); 41 pairs x 32 B = 1,312 B, ~12 cycles/B
  with the display off; (2) **H-flip** for left/right-symmetric columns (a 3-wide symmetric shape needs 2 pairs);
  (3) one resample per shape (accept the +-0.5 px of the 1.5x half-pixel phase; two phases would double the tiles).
  Mid-leg uploads go through the NMI and compete with stripes / skyline chunks (NMI worst 2,205 of 2,273 vblank
  cycles): avoid. Not attractive: switching the 8-KB CHR bank (both tables switch; every BG tile and the dashboard
  CHR rewrites would need copies).
- Normal (8 cc = 12 NES px) and double (16 cc = 24 px) widths are different tiles (2 vs 3 sprites per row).

## 3. OAM slot map, sprite 0, `dash.s` entries 1-3

| slot | owner | written | content |
|---|---|---|---|
| 0 | `road.c` `road_init` | boot only (0 runtime writes [M]) | sprite-0 hit: Y 53, tile 33 (`$1000` 32/33), attr `$20` (behind BG), X 232 |
| 1-2 | `dash.s` `_ds_every` | every logic frame, inside the logic | fuel marker (tiles 35, 37), palette 0 / 1 (red) |
| 3 | `dash.s` `_ds_every` | every logic frame | radar light (tile 39, behind BG), Y `$F0` when off |
| **4-63** | **OAM builder** | window B start (option B) | player car first, traffic cars in band order (D22 fixed priority), then roadside / horizon objects (rotated if a line has > 8) |

- Measured [M]: CPU writes to the shadow OAM come only from `dash.s` slots 1-3, at scanlines 196-260 (window B and
  vblank) and, in two runs, 12 / 32 writes on lines 0-1 (odd frames whose `_ds_every` runs just after the NMI);
  0 writes to slot 0 and to slots 4-63.
- **Keeping 0-3 intact:** the builder starts at `X = 16` and its hide run starts at slot 4 (`xa.s` starts at `X = 4`
  and hides from `OAM+4`: it would overwrite the dash slots; must change). It never reads or writes 0-3.
- **Races:** the builder and `dash.s` are both main-thread code, never interleaved, on disjoint bytes. The only race is
  the NMI's DMA catching `_ds_every` between its first and last OAM store (an NMI inside the logic): 5-120 frames per
  run [M] (`oam_torn`); one frame with a half-updated marker entry, already the case today. Optional cleanup: let the
  builder copy 3 dash entries prepared by `dash.s` (~60 cycles), then nothing in OAM is written across an NMI.
- Slots 0-3 are outside the band (sprite 0 lines 54-69 is above the band's first object lines except the horizon
  objects at 63-75; slots 1-3 are on the dashboard lines 179-210), so they do not use the band's 8-per-line budget,
  except sprite 0 vs horizon objects on lines 63-69 (sprite 0 is always evaluated first; it has no visible pixel
  except the hit pixel on line 59).

## 4. Vertical mapping, 8x16 vs 8x8

- **NES line = Atari beam - 7** (`config.h`, horizon beam 70-82 -> 63-75, road beam 83-184 -> 76-177).
  **OAM Y = beam - 8** (OAM Y + 1 = first line drawn). Player car beam 170-182 -> lines 163-175, OAM Y 162.
- Sprites cannot show on **line 61** (rendering off in hblank 59/60, no sprite evaluation for 61) nor on **line 179**
  (off in 177/178); lines 59-60 and 178 are blank anyway. Any object reaching beam >= 185 (NES 178+) would draw over the
  dashboard: the builder must clip rows to <= line 177 (with 8x16 that means a shorter tile or Y such that the 16 rows
  end by 177; RE question: lowest beam an object reaches).
- Horizontal: D15 `x = ((clock - $2C) * 3 >> 1) + 2`, same for HPOS; clip columns outside 0-255.
- **8x16 (recommended, already the PPU mode):** one OAM entry per 16 lines per column. Design scene 31 entries.
  Short objects (far bands, a few lines) still occupy 16 lines of sprite evaluation: two far bands' cars can then
  share lines where the Atari has one car per line, so the per-line count must be checked with the real heights (RE).
  Each column costs a tile pair even if the shape is <= 8 lines (the other half blank).
- **8x8:** a 16-line column = 2 entries: the design scene grows to ~55-62 entries (60 free), no per-line gain for tall
  objects, only for short ones; all sprites from one table and the kernel's `$2000 = $A8` writes would change. No.
- Real-hardware risk (not blocking): turning rendering off mid-frame (lines 59 and 177) can corrupt an OAM row on 2C02s
  (Mesen does not emulate it by default). OAM is re-DMA'd every frame, so it lasts one frame at most; sprites 1-3
  (dashboard lines) would be the visible victims.

## 6. Follow-up with the RE results (`docs/STAGE5_SPRITES_RE.md`), 2026-12-05

Tools (new, mine): `python -I tools/nes_oam_scene.py chr | scene [--json f] | overlap` (imports the RE worker's validated
`tools/atari_sprite_model.py` read only; the `chr` code is a copy of `tools/atari_sprite_chr.py` with flip / snap
switches, its "as is" output equals the RE numbers); `node tests/nes_oam_chrbank.mjs` (Mesen, CHR banking);
`tests/nes_oam_measure.mjs` now also times the NMI per parity (runs 9-10). "Tile" below = one 8x16 sprite pattern =
one aligned tile pair.

### 6.1 CHR tile counts per leg class [S, `nes_oam_scene.py chr`]

(a) as is (both colour-clock parities, RE method) / (b) H, V, HV flip dedupe (8x16 V-flip flips the pair; the OAM Y
absorbs the vertical offset) / (c) single-width shapes snapped to even colour clocks (one pixel pattern) / (d) both.
Columns: traffic / player car / roadside / clouds = total (traffic + car).

| leg class | (a) as is | (b) flip | (c) snap | (d) both |
|---|---|---|---|---|
| day, terrain 09/0B/0C | 53 / 13 / 66 / 7 = **138** (66) | 50 / 7 / 65 / 7 = 128 (57) | 36 / 13 / 42 / 5 = 95 (49) | 33 / 7 / 41 / 5 = **85 (40)** |
| day, terrain 0A | 53 / 13 / 65 / 7 = 137 (66) | 128 (57) | 94 (49) | 85 (40) |
| night/fog, terrain 0E | 48 / 13 / 50 / 7 = 118 (61) | 110 (53) | 79 (45) | 71 (37) |
| night/fog, terrain 0D/0A | 48 / 13 / 49 / 7 = 117 (61) | 109 (53) | 79 (45) | 71 (37) |
| construction / steering `$9D` | 16 / 13 / 65 / 7 = 100 (29) | 93 (22) | 71 (26) | 64 (19) |
| rain / condemned `$9F` | 17 / 13 / 66 / 7 = 102 (30) | 95 (24) | 71 (25) | 64 (19) |
| day + night union (a leg through dusk / dawn) | 197 (111) | 185 (100) | 136 (80) | **124 (69)** |

- Flips help the car (13 -> 7: symmetric), little elsewhere (traffic 53 -> 50, roadside 66 -> 65).
- **Snap error:** an object at an odd colour clock is drawn with the even-clock pattern at x - 1: position error
  **<= 1 NES px** (left), and each pixel edge inside the shape moves by <= 1 px (the 2-1-2-1 vs 1-2-1-2 widths of the
  1.5x resample). Double-width shapes (car, bands 0-1 of `$99/$9B/$9D/$9F`, roadside approach 0-1) are exact anyway.
- **Clouds (beam 70-77 = NES 63-70) must be sprites.** They are PMG (`$10E6`), not playfield: the mesa / skyline BG
  sets do not contain them, and they move on their own (`$31` -1 every 32 frames + the view scroll) against the
  horizon rows, so BG tiles would need per-frame rewrites. 5-7 tiles, 2 objects x 3 sprites; with sprite 0 = 7
  sprites on lines 63-69. Behind-BG priority is exact for them (sky = colour 0 there, 6.5).
- Without CHR banking only 41 pairs exist: even (d) "traffic + car" resident (40 day) leaves 1 pair for roadside +
  clouds. With CHR banking (6.2): 127-128 pairs, so every per-leg set fits as is except day (a); (b) fits day by one
  pair (see the sprite-0 note in 6.2); a leg crossing dusk needs (d) (124).

### 6.2 Mapper 30 CHR-RAM banking [M, `tests/nes_oam_chrbank.mjs`]

- **Our header:** iNES 1.0 (`4E 45 53 1A 08 00 E1 10 ...`, byte 7 bits 2-3 = 0), CHR-ROM 0 = CHR-RAM, **no CHR-RAM size
  field** (iNES 1.0 has none). Mesen's header view: `iNes`, mapper 30, PRG 131,072, CHR-ROM 0, vertical.
- **Mesen gives 32 KB CHR-RAM** [M]: `NesChrRam` reads work up to `$7FFF`, `$8000` is out of range.
- **Banking works in Mesen** [M]: a routine run from the end of the NMI (scanline 248, vblank) wrote `$20` to
  `.identity+$20` (PRG bank 0, CHR bank 1), wrote 4 bytes to PPU `$0000`, and mapped bank 0 back: the bytes landed at
  **CHR-RAM `$2000`** (bank 1); bank 0 `$0000` unchanged. Leaving CHR bank 1 mapped for a frame changed **27,191 of the
  band's and 8,192 of the dashboard's** screenshot pixels (bank 1 is empty); mapping bank 0 back restored both
  exactly (0 differences). So the PPU fetches follow the register. (Odd detail: 3 of the 4 bytes arrived, A5 C3 3C;
  the 2nd write was lost in Mesen. Not chased; irrelevant to the banking verdict but worth a look if uploads ever
  use back-to-back `sta $2007` right after `_nmi_exit`.)
- `sky_up.s` "banks < 32 keep CHR bank 0": the register's bits 5-6 are the CHR bank, so every write of a PRG bank
  number < 32 also selects CHR bank 0. Any CHR-bank scheme must OR `$20` (bank 1) into those writes where needed.
- **Usable split [E, to be measured when built]:** band in CHR bank 1, top / bottom in bank 0.
  - Kernel: `lda #$20 / sta $C020` (6 cycles) while rendering is off on line 60 (no visual effect: any time between the
    hblank-59 off and the hblank-60 on), and `lda #0 / sta $C000` back at the 177/178 tail. The tail is tight: today
    rendering goes on at dot 280-299 of line 178, the fetch for line 179 starts at dot 321, so ~7 cycles of slack; the
    bank write needs 6 (and the 6.4 palette change +2): it must be cycle-counted (or saved elsewhere in the tail) and
    checked in Mesen (smoke: line-178/179 pixels and dots).
  - Bank 1 `$0000` = the band BG (road tiles 0-30, the mesa/skyline pool 32-121, the 133 ground copies), bank 1 `$1000`
    = **256 tiles = 128 pairs for band sprites** (+ clouds: the switch is before line 61, the first line with sprites).
    Sprite 0 (rows on lines 54-69) is fetched from bank 1 from line 61 on: its pair 32/33 in bank 1 must be blank on
    rows 6-15, i.e. hold nothing or a shape <= 6 rows (bands 2-6 slices are 1-6 rows): **127-128 pairs**.
  - NMI: the dashboard stripes stay in bank 0 (`$1000`, shown in the bottom region; CHR bank is 0 at NMI entry because
    the tail maps it back); `_sky_copy` writes the pool into bank 1 (`sky_bank | $20`) and maps `$00` back; boot / leg
    start upload bank 1 with the display off. Bank 0 `$0000` is then unused (nothing reads it).
  - Recommend writing an **NES 2.0 header** with CHR-RAM 32 KB (byte 7 `$18`, byte 11 `$09`) so other emulators and
    flash carts do not have to guess (iNES 1.0 mapper 30 = 32 KB is a Mesen / UNROM-512 convention).
- **Freeing tiles by moving BG [S, `nes_layout_check.py`]:** BG uses `$0000` 254 (road 31, pool 90, ground copies 133:
  108 dashboard + 24 message + 1 hit cells, needed because the band and the windows share nametable cells) and `$1000`
  164 (31 blank road indices, dashboard 108, message 24, hit 1). Nothing can move without banking: the `$1000` blanks and
  the double-duty copies are structural; the pool indices 32-121 of `$1000` are already the sprite space (82 tiles, 8
  used). With the split above, all of bank 1 `$1000` is free instead.

**Recommendation (6.1 + 6.2):** CHR bank 1 for the band, per-leg sprite sets resident (as is, or (b) for day, (d) for
legs that cross dusk / dawn), uploaded with the display off at leg start (1 tile = 32 B; 128 x 32 = 4 KB at ~12
cycles/B: ~50 k cycles, ~2 frames, inside the existing display-off leg start). No streaming during play.

### 6.3 Streaming budget [M NMI, runs 9-10; S scene, all 9 captures]

NMI cycles by the parity of the logic it interrupts (the needle / digits packet of the odd dashboard frame is drained
by the NMI inside the following **even** logic):

| NMI | run 9 (city approach) | run 10 | stripes |
|---|---|---|---|
| inside even logic (needle packet) | 880-2,093 | 880-2,093 | 0-12 |
| inside odd logic | 880-1,184 | 880-1,083 | 0-3 |
| with a skyline upload | 1,464-2,180 | 1,754-2,059 | (SKY_UNITS fills the vblank by design) |
| ends on scanline | 248-260 | 248-259 | |

vblank = 20 lines = 2,273 cycles from the NMI. Free for extra PPU writes ~ 2,273 - NMI: **even ~180 cycles (0 tiles)**,
**odd ~1,090 (3 tiles of 32 B at ~304 cycles each: 48 + 8/B)**, skyline upload 0. The traffic build (window B) is DMA'd
by the even NMI, so its tiles would have to be in CHR by then, and that NMI has no room while the needle packet is
present. **Streaming the traffic tiles does not fit without changing the needle packets** (user rule: they stay).

Tiles the scene needs (`nes_oam_scene.py scene`, 11,291 displays after the first of each capture; raw tiles, both
parities, no flip, band-0 clips included):

| per display | max | p99.9 | p99 | mean |
|---|---|---|---|---|
| distinct tiles shown | 23 | 21 | 17 | 10.7 |
| tiles not shown on the previous display | 14 | 11 | 7 | 2.2 (flip-deduped 1.7) |
| uploads with an LRU cache of 41 pairs | 10 | 8 | 5 | 0.74 (63 % of displays need none) |
| ... 64 pairs | 9 | 7 | 4 | 0.51 |
| ... 127 pairs | 6 | 5 | 3 | 0.22 |

The changes come from band shifts (shapes per band), roadside approach steps, wheel steps and the `$993A` blink.
**Recommendation:** no streaming (6.2). If banking is rejected, streaming could only serve the roadside / clouds (the
even patch is DMA'd by the odd NMI: 3 tiles there) with traffic + car resident in (d) (40 of 41 pairs on day legs).

### 6.4 Sprite palettes [S kernel count; stats from `tests/data/re_sprites_stats.json`]

- Today `dash.s` uses sprite palette 0 (radar light, marker yellow) **and 1** (marker red). The line-178 kernel write
  covers `$3F00-$3F0F` only (BG; `v` ends on `$3F10`), not the sprite palettes.
- **Restore at line 178 [E, cycle count of `gen/road_kernel.s` `_rdk_tail`]:** start the sequence at `$3F05` instead of
  `$3F00` (drops the 5 writes `$3F00-$3F04`: -20 cycles; `$3F01-$3F04` are never shown below line 178), write
  `$3F05-$3F0F` as today, then `$3F10 = $0F` (the backdrop through its mirror) and `$3F11-$3F13` = sprite palette 0
  (`$28 $35 $26`; `$28` is already in Y): +22 cycles. **Net +2 cycles**: rendering on at dot ~286-305 of line 178,
  before 321. Only palette 0 fits; so the fuel marker must show red with palette 0 (`$26` is its colour 3: 2 extra
  marker tiles, or one pair with both colours) instead of palette 1. Then **the band owns sprite palettes 0-3** (the
  NMI uploads the band's, the tail restores 0 for the dashboard; sprite 0 is behind BG and invisible). Must be checked
  in Mesen (`pal179_bad`, the line-178/179 dots) together with the 6.2 bank write.
- **Palettes needed per display** (RE stats method: per object the colours it actually shows, P2 over P3, P0 over P1,
  roadside `$22` one colour, each cloud one colour; NES-mapped through `palette_map.json`; exact minimal partition into
  3-colour palettes; 11,300 displays): 1: 1,009, 2: 8,737, 3: 1,536, 4: 18.
  - band has 4 palettes (restore above): **11,300 / 11,300 fit**;
  - 3 (dash on palette 0 only, no restore): 18 displays (0.16 %) need the RE's "nearest loaded colour" fallback;
  - 2 (today: dash on 0 and 1, no restore): **1,554 displays (13.8 %)** short.
- **Recommendation:** marker red through palette 0 + the 2-cycle-net palette-0 restore at line 178; band uses 4 palettes.

### 6.5 Roadside behind the road [S ROM data + M model, 113 shot displays]

- In the band every road tile has **no colour-0 pixel** (tiles 0-15, 17-19, 26-30: 0 of 64; tiles 20-25: 16 px, the
  off/horizon rows; tile 16 = sky, all colour 0). Ground = colour 1 of BG1-BG3 (palette shadow +4/+7/+10), road =
  colour 3, band colour = 2, in every terrain; fog / night / snow change only the palette values, not the indices. So
  an NES behind-BG sprite would show **nowhere on the ground**: behind priority cannot reproduce PRIOR `$11` for the
  roadside object.
- **How often the Atari actually hides roadside pixels** (`nes_oam_scene.py overlap`: model render of the 113 RE shot
  displays with full RAM, roadside pixels not under a player, against PF0-2): **0 of 2,368** roadside pixels fall on
  the road / edges / markings (99 displays with a roadside object). The placement (`x` from the road pair byte + a side
  offset) keeps it on the ground.
- **Fallback = front priority (attr bit 5 clear)**: pixel-identical on all 113 shots. If a rare overlap exists (not
  seen), it would draw over the road edge; masking it would need per-frame clipped tiles. Clouds keep behind priority
  (sky = colour 0 on the horizon lines, mesas non-zero: exact PRIOR 4).

### 6.6 OAM build cost with the real shapes [S/E, `nes_oam_scene.py scene`]

Cost model per display: 80 fixed + 225 per object (spike 135 + 30 inline x + 60 shape/palette/CHR lookup) + 37 per
sprite + 33 per clipped sprite + 4 per hidden slot (52 band slots, 6.7). Over the 11,300 displays: objects max 11
(p99 9), sprites max 24 (p99 18, mean 11.3), **full build max 3,686 / p99 2.9k / mean 1.8k** (worst: `dense7`, 11
objects, 24 sprites: 12 traffic, 3 car, 3 roadside, 6 clouds).

**Split by the Atari's write parity** (RE section 3: traffic only odd, roadside only even, car x / wheels / cloud x both):
- **Window B, after the odd logic:** car + traffic + clouds. Design worst (7 traffic: 2 double = 6 + 5 x 2 = 16
  sprites, car 3, clouds 6; 10 objects, 25 sprites, 6 clipped): 80 + 2,250 + 925 + 198 + 108 = **~3.56k** vs the ~4.0k
  budget (1.3): ~0.45k margin. Observed (the captures minus the roadside): <= ~3.35k.
- **Window A, after the even logic (the even patch of 1.4):** roadside + car + clouds: 4 objects, <= 12 sprites,
  **~1.5k** vs >= 3.4k free there (even logic idle >= 6.9k minus the 3.5k build). This is the "window-A roadside"
  placement, and it is also the Atari's own timing for the roadside object, so the split is the faithful order, not
  only a fallback.
- Fixed slot regions (car, traffic, roadside, clouds) so each pass rewrites only its own; each region hides its unused
  entries itself.

### 6.7 Other trade-offs

1. **9th sprite (1.45 % of displays, 1,096 lines: car 3 + double-width band-0/1 car 3 + roadside 3).** With the D22
   order (car, traffic, then roadside), the hardware drops the roadside's last OAM entry on those lines: a missing
   8-px column of an object the Atari draws behind everything. Alternative: rotate the roadside's 3 entries per frame
   (flicker instead of a fixed gap). Recommendation: the fixed drop (no flicker), roadside after all cars.
2. **D22 consequences:** roadside after all cars is also the Atari priority (players over missiles); car before traffic
   = P0 over P2. Clouds last (they never share lines with cars: NES 63-70 vs >= 83).
3. **Band-0 bottom clip without CHR variants:** 8 transparent 8x16 sprites at OAM Y 179 in slots 4-11 (after the dash
   slots 1-3) fill the 8-per-line budget on lines 180-195, so any band sprite row running past line 177 is not drawn
   (line 178 is off, 179 has no sprites). Costs 8 OAM entries (band gets 52), no CHR, no per-frame work; dash sprites
   in slots 1-3 come first and still show. [S, standard PPU behaviour; check in Mesen with the sprite limit on.]
4. **Snap (6.1 c/d):** <= 1 px error on single-width objects, only needed for dusk-crossing legs under banking.
5. **Sprite 0 vs clouds:** lines 63-69 hold sprite 0 + 6 cloud sprites = 7 (fine); a third object there would drop.

## 7. Milestone 1 as built (2026-12-05): CHR bank 1 for the band, per-leg sprite sets, player car

User decisions applied: CHR option 1; all 4 sprite palettes for the band (fuel marker red = palette 0 colour 3,
palette 0 restored on line 178); day `$00` car detail = `$2D` (darkest D27 grey), black only at night; 9th sprite =
hardware drop with the roadside last (M2). Switch: **`.\build.ps1 -Gen -ChrBank 1|0`** (default 1) ->
`build/cfg/chr_cfg.inc` (`CHR_BAND_BANK`, asm `.include`) and `-DCHR_BAND_BANK` (C). `-ChrBank 0` = the pre-step-3
picture: no bank writes (the kernel reads the same addresses: identical cycles), old tail, sky copy to bank 0, no
set upload, no car sprite, marker red through palette 1. Both 131,088 B.

- **Kernel** (generator `tools/nes_road_gen.py`): `lda #$20 / sta $C020` (CHR bank 1, PRG 0) on line 60 while
  rendering is off (measured dot 58-77 of line 60); `lda #0 / sta $C000` at cycle 41 of the line-177 block, before the
  off write (measured **dot 247-266 of line 177**, after the last visible-pixel fetch at dot 240); both cycle-neutral
  (sleds shortened). Tail (-ChrBank 1): `v = $3F05`, `$3F05-$3F0F` as before, `$3F10 = $0F` (backdrop through the
  mirror), `$3F11-$3F13 = $28 $35 $06`; rendering on at cycle 168 (was 166): **dot 287-306 of line 178** [M smoke],
  fetch of line 179 at dot 321 = ~5 cycles slack. Line 178 (blank line) shows a different palette-write streak than
  -ChrBank 0 (175-227 px differ); lines 179-239 equal.
- **Bank 1:** `$0000` = road tiles + ground copies (boot, `road.c`) + the mesa / skyline pool (`sky_up.s` maps
  `sky_bank | $20`); `$1000` = blank pairs 0-7, 16, 127 (lines 61-62 show T8/T9 with BG `$1000`; sprite 0 rows) + the
  leg's sprite set (118 free pairs). Cleared at boot (power-on CHR-RAM is undefined).
- **Sets** (`tools/nes_sprite_chr.py`, 18 = 6 terrains x normal / `$9D` / `$9F`; 226-tile pool, bank 4, 11,060 B):
  normal legs day+night pages with flip + snap: 116 tiles; hazard legs flip only: 93-96. Car (7 tiles, H flip only) +
  clouds at fixed slots. Upload `_spr_upload` at boot / `_road_leg_start` (display off): **70,370 cycles = 2.36
  frames** [M]; whole leg start 143,485 cycles over 4 NMIs.
- **Player car** (`src/nes/sprites.s`): `_pc_wheels` = `$B508-$B553` (every logic frame after markings / roadside);
  `_oam_car`: OAM 4-6, Y 162, x = D15 of `$3F` (16 bit, hidden per column off screen), frame = 2 x wheel Y + line-172
  byte, palette 2 = (day `$2D` / night a2n[`$02`], a2n[`$86`]). D32 hooks in `src/main.c`: after `rd_kernel` when the
  last logic was odd, after `rd_wait` when it was even. Host check (`tools/host_oam_car.py`): **11,291 live frames +
  3,000 fuzz, 0 mismatches** (`$7A`, P0 rows, OAM pixels, Y / attr, palette); wheels <= 70 cycles, car <= 361.
- **Mesen** (`tests/nes_oam_m1.mjs`, `tests/nes_oam_dash.mjs`): mapper writes exactly 2 per frame on the lines above,
  none elsewhere (900 frames); bank 1 `$0000` = bank 0 road / ground tiles; reserved pairs blank; car render = model on
  6 frozen states (x `$40-$B8`, all wheel frames, day / night: 0 px of 270-288); dashboard sprites (marker full / low,
  light on / off) = -ChrBank 0 pixels, and unchanged with junk in the band's sprite palette 0.
- Banking test byte loss explained: the test's flag bytes `$0711/$0712` lay inside its own routine (Lua patched
  `sta $2007` into `sta $0007`); fixed, 4 of 4 bytes now.
- Edge: a car column whose x is < 0 is hidden whole (sprites cannot start left of 0); never seen in the captures.

## 5. Questions for the RE side (per object, from the model)

1. **Traffic (P2+P3):** full shape set; shape id per band (and per object type: car, truck, police, hazard objects
   per `$32`); whether shapes change with distance (band) or only size (`$9B5A` normal/double).
2. Per shape: height in lines; first beam line relative to the band (`$F5,X` line counter -> beam); whether rows are
   clipped at the band end; P2 vs P3 bytes per row and the overlap rule (PRIOR multicolour?).
3. `$53-$59` (shape offset) and `$4C-$52` (attribute, `tab_9127` `$9B $97 $9B $99`): exact meaning (shape page? x
   offset?); the `-3` x offset in bands 0-1.
4. Colours: COLPM2 per band (`$BA,X`?), COLPM3 per frame; how many distinct colours on screen at once (NES: 4 sprite
   palettes, 0-1 used by the dash sprites; no palette writes during the band).
5. **Police lights `$BDB6`:** colour flash or shape swap, period, which rows.
6. **Roadside object (M0-M3):** missile rows (`$B397` copy, 17 rows?), SIZEM, beam lines, which frame parity moves it
   (`$B280-$B30E` even, placement `$B30F-$B3C8`, row clear `$B29E`), types per terrain (scenery 3-8, 0, 1, 2, 4, 7).
7. **Horizon objects P0/P1 (beam < 79):** shapes, x (`$31`, `$31+$70`), when they move.
8. **Player car (P0+P1, 13 lines):** frames for skid / crash `$69`, steering, colours; double width confirmed.
9. Which shapes can occur on which leg / terrain (sizes the per-leg CHR set) and the total distinct count.
10. Lowest beam line any object can reach (dashboard overlap) and the highest (horizon / line 61 gap).
11. Do any object positions change on **even** frames besides the player car `$3F` (roadside, police alongside)?
12. Max objects per line in the Atari for the 8-per-line count: confirm "one traffic car per line" with real heights.
