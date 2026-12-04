# City approach / skyline on prototype A (HANDOFF next step 3)

2026-12-04. Design study plus a host mock. Nothing here is built into a ROM. Ground truth: `tools/road_model.py`
(validated, spec 7d) on `tests/data/road_trace_city.json.gz` and `road_trace_city_skyline.json.gz`, plus the Altirra
screenshots recorded with those traces (`build/scratch/road_shots/city*_00x00.png`). Tool: `tools/city_skyline.py`.

```powershell
python -I tools/city_skyline.py stats --json tests/data/city_stats.json   # phases, drift speed, content extents
python -I tools/city_skyline.py sweep --json tests/data/city_sweep.json   # every drift / pan position, per option
python -I tools/city_skyline.py tiles --json tests/data/city_tiles.json   # rows, CHR tiles, swap VRAM bytes
python -I tools/city_skyline.py mock                                      # shots/city/*.png + tests/data/city_mock.json
```

## 1. What the Atari does (measured on the traces)

All horizon lines read one LMS with a 48-byte stride. Line j's window (visible p = 12..179) therefore starts at
`w_j = w_0 + 192 j`, with `w_0 = 4*(LMS-$2000) - fine + 12`. Every horizon line shows the same column x = w mod 192.

| phase (`tests/data/city_stats.json`) | frames | LMS | what is shown | horizontal motion |
|---|---|---|---|---|
| normal (`$34` bit7 clear) | 313 | `$2267-$226B` | mesa strip, w_0 2465-2488 (spec range 2449-2488) | steering only |
| drift (`$34` bit7, LMS < `$2400`) | 207 | `$226B` -> `$2015` | the mesas **sink** (1 line per 192 px of drift) and scroll right, then empty sky | **-1.5 (city) / -2.25 (city_skyline) Atari px per frame**, steps 0/-1/-2/-3, continuous through all 192 columns (148 distinct x) |
| sky drift (LMS `$2536` -> `$2518`, `$33` = 8) | 64 | skyline rows, but rows 27-40 | **blank** (0 non-blank line-frames) | -2 px/frame |
| skyline rise (`$33` 8 -> 6 -> 4 -> 2) | 564 | `$2539` + `$30` per step -> `$2779` | skyline art rises 1 row per step; 13 -> 15 -> 17 -> 19 horizon lines (top road lines continue the horizon rows) | **none in the trace** (x fixed at 169, `$6D` constant: auto-drive, no steering) |

Content (traced bitmap, plains leg): mesas at linear 3227-5019 (rows 16-26), skyline at linear 9642-11254
(rows 50-58, art only in columns 8-118 of each row, the rest blank).

**Why A cannot show it as built.** Every non-blank horizon line crosses a 192-px row boundary (the data lines of the
horizon strip are linear, spec 7a): line j needs `[w_j, w_j + 168)` of a linear stream. In the drift x runs through all
192 columns, so one NES row per line would have to hold 192 + 168 = 360 Atari px (FEASIBILITY: 378 with HSCROL slack
and padding). A 512-px nametable row (vertical mirroring) holds 342 Atari px at 1.5x. A cylindrical row (wrap
inside the row) is no workaround: it differs from the Atari on every non-blank horizon line, in normal play too.

**Steering in the skyline phase (static only).** `view_scroll $AB9C` still moves the LMS by 2 bytes per 8 px with no
wrap. At `$AB5D`/`$AB8E` the move is cancelled when LMS hi >= `$24` and `road_edge_flags $28` bit 6/7 is set
(road far left/right). So the skyline pans with steering, but the pan range in real play is **not captured**. It may
ratchet when the player hits the road edge. The mock therefore sweeps all 192 pan columns.

## 2. Layout model: "circle rows"

A nametable pixel row = a 512-px circle = linear `[s, s + 342)`. The window of line j is exact on that row iff
`0 <= d = w_j - s <= 173`. Rows are indexed by linear position: `s_k = S0 + 192 k`. So per frame `k0 = (w_0 - S0) div 192`
and `d = (w_0 - S0) mod 192` are computed **once**. Line j uses row `YTAB[k0 + j]` (a blank row outside the content)
with one shared scroll X = `(3d >> 1) - 2`. Columns d = 174..191 (18 of 192, 9.4 %) are the **gap**: there the right
edge (<= 18 Atari / 27 NES px) wraps.

- Mesas: S0 = 2447 = A's own alignment (normal windows at d 2..41). The circles k = 3..13 are A's horizon rows
  widened from 316 to 512 px: 11 rows + blank = **12 rows, fewer than A's 13**. Normal play is unchanged (exact).
- Skyline: S0 = 83 (the traced skyline column in the middle of the exact range). Circles k = 48..58: 11 + blank =
  12 rows. The mesa rows and the skyline rows are never needed at the same time: the band is blank from the end of the
  drift until the first skyline row rises in (>= 64 frames in the trace). So the skyline rows **replace** the mesa rows
  in the same horizon area (y 96-111, 2 tile rows), uploaded once per leg.

Mocked variants: **A** = one set, the gap wraps. **A-hold** = one set, in the gap the scroll is clamped to d = 173
(the picture stalls, then jumps up to 18 px). **B** = a second set at `s_k + 96`: exact everywhere.

## 3. Results (`tests/data/city_sweep.json`, `city_tiles.json`, `city_mock.json`)

Layout error = pixels that differ from an unlimited-width row with the same 1.5x rounding (the half-pixel rounding
of A is separate and unchanged). A frame = 13 x 252 px (drift) or up to 19 x 252 px (skyline).

| | A one set | A-hold | B two sets |
|---|---|---|---|
| mesa drift, all 2,394 window positions (w_0 2488 -> 95) | 127 positions wrong (5.3 %), max **123 px**/frame, only in the gap | 162 wrong, max 1,193 px (whole strip displaced) | **0** |
| skyline, 15 rise states x 192 pan columns (2,880) | 191 wrong (6.6 %), max **107 px**, only in the gap | 202 wrong, max 539 px | **0** |
| traced frames (city 292-388 drift) | wrong on frames 310-318 only (9 frames per 192-px drift cycle, ~85-128 frames) | same frames | 0 |
| traced skyline frames | 0 (x 169 is in the exact range) | 0 | 0 |
| nametable pixel rows | mesa 12, skyline 12 (both in A's 16-row horizon area) | same | mesa 23, skyline 22 = **3 tile rows (+1 tile row = 8 px rows beyond A)** |
| CHR tiles (horizon area) | A today 23; mesa **58** (+35); skyline 70 | same | mesa 104 (+81); skyline 134 |
| VRAM per frame during drift / pan | **0** (scroll only) | 0 | 0 |
| swap to skyline (once per leg, band blank) | 70 tiles x 16 + 128 NT = **1,248 B** (~6-9 frames at ~150-200 B/vblank) | same | 2,336 B (~12-16 frames) |
| kernel (estimate, not built) | horizon lines: Y from `YTAB[k0+j]` + variable coarse-Y bits instead of immediates: ~+6-10 cycles per line inside the existing ~54-62 cycle slack, **0 band cycles**. Lines 83-88 need a skyline mode (horizon X + YTAB Y instead of jk): per-line X/Y bytes in RAM or a second unrolled copy of those lines (~0.3-0.9 KB ROM). Per frame ~100-200 cycles (k0, d, X bytes; 6 extension lines) | same | same + set choice (one compare) |
| RAM (estimate) | ~4-8 B (k0, d, X bytes, mode); +up to 18 B if lines 83-88 take per-line X/Y from RAM | same | same |

CHR context (FEASIBILITY Stage 3 A): table `$0000` has 201 free tiles, dashboard estimate 110-120. A leaves ~45-55 after
the +35. B leaves ~0-10 and needs one more tile row, against the ~5 free pixel rows left after message line + dashboard
(FEASIBILITY finding 1). **B does not fit the current row budget** unless the dashboard packs tighter, or with
four-screen nametables (mapper 30 support unverified).

## 4. Option table (no recommendation)

| option | how | pros | cons | cost (cycles / VRAM / tiles / rows) | faithfulness |
|---|---|---|---|---|---|
| **A: one circle set + skyline swap** (mocked) | A's horizon rows widened to 512 px, per-line Y by linear row; skyline rows uploaded into the same area at the switch | no new rows; drift is pure scroll; normal play unchanged | in 9.4 % of drift time (and pan columns d 174-191) the right <= 27 NES px show wrapped mesa/skyline content | ~0 band cycles, ~0.1-0.2k/frame, 0 B/frame, 1,248 B once per leg, +35 tiles (mesa), 12+12 rows in place | exact except the gap (max 123 px/frame), seam step and sinking exact |
| **A-hold** (mocked) | as A, scroll clamped in the gap | no wrong content, only a stall | horizon stalls up to 8 frames then jumps up to 18 Atari px every drift cycle; worse pixel error | as A | timing error instead of content error (max 1,193 px displaced) |
| **B: two circle sets** (mocked) | second set of rows offset 96 px | exact everywhere (drift, any pan) | +11 rows and +46-64 tiles: over the row budget with the dashboard | as A + 1 compare; 2,336 B swap; 104/134 tiles; 23/22 rows | exact (only A's normal half-pixel rounding) |
| **B in time:** A + a second set streamed only when the gap is near | keep one set resident and re-upload the 11 rows shifted 96 px before the drift reaches the gap | exact without extra rows | the mesa set swaps every ~42-64 frames during the drift: ~900+ B per swap, over several vblanks, racing the drift; complex | ~150-200 B/frame continuously during the drift; tiles as A | exact if the stream keeps up (not modelled) |
| **Mid-line X split** | second `$2006` write mid-line at the seam column | one row per source row | seam position is per frame (variable cycle delay); PPU takes coarse X with a 2-tile fetch lag: the seam moves in 8-px steps and the split tile can glitch; real hardware timing risky | ~+30-60 cycles per horizon line (slack is there), 0 VRAM | seam within +-4 NES px, not exact; not built |
| **Skyline/mesas as sprites** | draw the art with OAM | none for the art | skyline = 113 Atari px = ~170 NES px = 22 sprites per line (limit 8); mesas fill the whole width | n/a | rejected by numbers |
| **CHR streaming (pre-shifted tiles)** | redraw horizon tiles per frame instead of scrolling | any content | visible horizon = 2-3 tile rows x 33 tiles = 66-99 tiles x 16 B = 1-1.6 KB per frame, vs ~150-250 B per vblank | 5-10x over the vblank budget | rejected by numbers |
| **CHR bank for the horizon** (mapper 30, 32 KB CHR-RAM) | mapper write at line 70 / 83 selects a CHR bank holding the city tiles | swap without upload; also frees tiles for B | needs a 32 KB CHR-RAM board config; horizon sprites (P0/P1 cloud) need copies in that bank; mapper writes in the kernel (bus conflicts); does not add nametable rows, so B is still row-limited | 2 writes per frame; 0 upload | as A or B |
| **Coarser drift** | move the horizon only in steps (e.g. 8 px) | fewer positions | does not remove the gap or the seam; changes the timing the user sees | as A | worse than A |
| **Horizontal mirroring** | 256 x 480 nametable | twice the rows | rows only 256 px wide: A's road rows need 445 px, so the whole A layout breaks | n/a | incompatible with A |
| **Four-screen** (mapper 30 option from memory, UNVERIFIED) | 512 x 480 | B fits (and half-pixel parity rows, FEASIBILITY finding 1) | needs extra VRAM on the cartridge; emulator/board support unverified; a G2/mapper question | as B | exact |

## 5. Mock PNGs (`shots/city/`)

Each PNG shows, left to right: the Atari screenshot (only where the trace recorded one; real Atari colours; car and
traffic sprites included), the model at 1.5x in NES colours, then A, A-hold and B. Layout errors are magenta. Beam
lines 70-184; the option only changes the horizon lines (the road is the model render). Palette is not part of this
study (G3).

| PNG | what it shows |
|---|---|
| `city_city_00300.png` | drift start (CITY LIMITS), d 18, all exact; with Atari shot |
| `city_city_00314.png` | **gap frame** d 184: A 81 px wrong at the right edge, A-hold 978 px (stalled strip), B 0 |
| `city_city_00340.png`, `city_city_00372.png` | mesas sinking, seam mid-screen, all exact (372: 144 px half-pixel rounding, as in A) |
| `city_city_skyline_00300/00500/00700.png` | skyline rising (15 -> 19 lines), all exact; with Atari shots |
| `city_city_skyline_00700_pan+95.png` | **SYNTHETIC** pan of +95 px (steering not traced) into the gap: A 58 px, A-hold 502, B 0 |

## 6. Open points / decisions for the user

- **User decision needed:** A (gap artefact on 9.4 % of drift columns, no extra rows) vs A-hold (stall instead of
  wrong pixels) vs B (exact, but over the nametable row budget unless the dashboard shrinks or four-screen/CHR-bank
  routes are taken) vs B streamed in time (exact, complex).
- Skyline pan range in real play (`$AB5D`/`$AB8E` gating) needs a live Altirra capture **with steering** below 52 miles.
  If the pan never leaves the exact range (window column x 83-191 or 0-64, i.e. d 0-173 for S0 = 83; traced x = 169), A is exact for the skyline.
- Skyline art was extracted from one leg only (plains, colours per destination city via `tab_45xx`). Whether the art
  differs per city or terrain is not checked. Mesa art for snow/fog is not checked either: widened rows add tiles per terrain.
- Kernel and RAM numbers in section 3 are estimates. Nothing was built or run in Mesen.
