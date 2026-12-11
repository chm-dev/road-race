# Atari 8-bit *The Great American Cross-Country Road Race* to NES - Porting Plan

> Roadmap for **phase 1 (NES)**. Current state and next step: `HANDOFF.md`. History: `PROGRESS.md`.
> Phase 2 (GBC + DMG) gets its own `GB_PORT_PLAN.md` when it starts.
> Rule for this plan: nothing about the game is assumed. Facts come from the binary or live Altirra captures;
> anything not yet known is marked **TBD (survey)** and resolved in Stage 1. Choices that are the user's
> are **decision gates (G#)**; at a gate the agent stops and brings evidence, it does not pick.

## 1. Decisions taken (user, 2026-12-03)

| # | Decision | Consequence |
|---|---|---|
| D1 | Phase 1 = NES, phase 2 = GBC + DMG | as `AGENTS.md` |
| D2 | **Road rendering: spike first, then the user decides** (gate G2) | Stage 3 builds two prototypes after the road code is reverse engineered |
| D3 | **Horizontal scale 1.5x (TV-accurate)**: 160 Atari mode-E px -> 240 NES px (**width amended by D15: 168 -> 252**) | fixed, deterministic resample of art and X coordinates (section 4) |
| D4 | **One shared NES + GB source tree** behind `src/platform.h`; only the NES is built in phase 1 | shared files never include `<nes/nes.h>`; GB build added in phase 2 |
| D5 | **GBDK's default NES mapper** (UNROM-style banking, CHR-RAM, 2 KB RAM); if RAM or the road proves it insufficient, stop and ask (gates G0/G1) | no mapper change without the user |
| D6 | **NTSC** is the timing and colour reference for every Atari capture | `a.config("video", "ntsc")` in every capture tool; PAL only if the code branches on it |
| D7 | **RE order: whole-game survey first, then deep RE + validated model per subsystem just before it is ported** | Stage 1 is breadth, Stages 3-8 each start with their own deep RE |
| D8 | **Atari 6502 routines may be carried over almost line by line as NES asm** where speed or exact behaviour needs it (same CPU) | each in its own function, checked against its validated Python model on the host; non-critical code stays C (`AGENTS.md`) |
| D9 | **A custom NES runtime (`lcc -no-crt`, own `crt0`) is allowed** if GBDK's NMI/split handling is in the way | GBDK's `add_LCD` split spins in the NMI and cannot drive a road starting at line ~75 |
| D10 | **MMC3 is not pre-approved.** It would be a sub-project of its own (new mapper glue, banking, IRQ); considered only if Stage 0/3 measurements show the default mapper cannot work, and only with the user | gate G0/G2 |
| D11 | **Stage 0 feasibility check comes first** (Atari CPU budget in real play + a minimal per-scanline scroll test ROM in GBDK) | turns "realistic" into measured numbers before the survey |
| D12 | **Per-line Atari colours become per-tile NES colours** (hardware limit); the compromise per region is still gate G3 | |
| D14 | **Frame structure (Stage 2 decision 3a) = own NMI/`crt0`** (user, 2026-12-03) | NMI does OAM DMA + VRAM buffer + scroll every frame; `vsync()` unused; measured in `docs/FEASIBILITY.md` section 5 |
| D15 | **Visible width 168 Atari px -> 252 NES px** (user, 2026-12-03; amends D3's 160 -> 240). Road RE found a wide playfield (192-px fetch, 168 shown) | window = colour clocks `$2C-$D3` (wide-playfield p 12..179, p=0 at HPOS `$20`); `x_nes = (((clock - $2C) * 3) >> 1) + 2`, same rule for bitmap pixels and PMG HPOS; `src/config.h`, `tools/resample15.py --window visible` (now default). Section 4's 160/+8 text is superseded |
| D16 | **G7 = software LFSR with the Atari's per-call-site odds** (user, 2026-12-03) for every POKEY `RANDOM` read; road curves keep `$5A/$5B` bit-exact | traffic/scenery sequence differs from the Atari, the probabilities do not |
| D17 | **G6 = pad map** (user, 2026-12-03): A throttle, B brake, up shift up, left/right steer, START new game, SELECT standings/route select, SELECT+left/right on the map = starting hour (OPTION), A/B = Yes/No, letter picker for name entry | refined in Stages 6/8 |
| D18 | **(superseded by D23: no saving)** G1 = add 8 KB battery SRAM (user, 2026-12-03) for standings (replaces disk save) and RAM headroom | mapper 30 has no `$6000` PRG-RAM (researched 2026-12-03, options in `HANDOFF.md`); **route deferred by the user to the end of the project**: saving is done last, until then the port stays within 2 KB and keeps standings for the session only |
| D19 | **G2 = prototype A, the per-scanline X+Y kernel road** (user, 2026-12-03), on the Stage 3 numbers in `docs/FEASIBILITY.md` (A margin ~+2.6k at peak vs B ~-4.6k) | vertical mirroring; one nametable row per Atari line; open: city approach/skyline, flicker bugs in `BUGS&FEATS.md`, sprites + dashboard + collisions to be measured early against the thin margin |
| D20 | **City skyline = option A** (user, 2026-12-04; `docs/CITY_SKYLINE.md`): one set of 512-px "circle" horizon rows, skyline rows uploaded into the mesa rows once per leg while the band is blank | accepted artefact: in the 9.4 % "gap" columns the right <= 27 NES px wrap (about 0.15 s, 1-2 times per city approach; skyline only if steering pans into the gap). **As built, accepted by the user 2026-12-05 (no changes):** skyline wrap unreachable in play (live pan 69 NES px vs gap ~87 px away); the mesa drift before the switch wraps **8-11 times** per approach (3-19 frames, <= 27 px), see `docs/CITY_SKYLINES_PER_CITY.md` §5 |
| D21 | **Dial needles at 15 Hz** (user, 2026-12-04: simplest and cheapest) | needle VRAM redraw spread so neither frame overruns vblank; the Atari moves them at 30 Hz (spec 5j), so needles step half as often |
| D22 | **Sprites per line: cars have fixed priority, everything else may flicker** (user, 2026-12-04) | player + traffic cars always drawn; other objects (scenery, signs, dashboard sprites if any) rotate when a line exceeds 8 |
| D23 | **No saving at all** (user, 2026-12-04; **supersedes D18**) | standings live for one game only and are not retained; no SRAM, no mapper change for saving; RAM = the current route's table (10 x 25 B = 250 B) reset to the Atari's default field at power-on/new game |
| D24 | **(superseded by D26: M1 square pixels)** G4 = rule B "keep34" (user, 2026-12-04, from `shots/dashboard/nes_B_keep34_decoded.png`): every dashboard hi-res character keeps 6 of its 8 columns (drops 1 in 4), on the 6-px D15 character grid; **no re-spacing** | `assets/nes/dashboard/B_keep34/`, `tools/dash_g4.py`; dashboard layout stays as extracted; message line (not hi-res) uses D15 directly |
| D25 | **Screen layout L1** (`docs/NES_SCREEN_LAYOUT.md`) with the **dashboard moved down 1 NES line** (user, 2026-12-04) | line 178 blank (dashboard palette write); dashboard keeps all pixel rows, 1 line lower than the Atari; all skylines untrimmed (D20 holds); `tools/nes_layout_check.py` must PASS after every road-data regeneration |
| D26 | **Dashboard = M1 square pixels, user's manual layout** (user, 2026-12-04; **supersedes D24's glyph squeeze**): 1 Atari hi-res px = 1 NES px; target images `shots/dashboard/square/relayout/manual_relayout.png` + `manual_relayout_low_fuel.png` (fuel gauge vertical at the left, radar light only at the right, no "fuel"/"radar" labels); **low-fuel glyph dropped**, instead the fuel marker turns **red in the bottom 1/4 of the tank** | deliberate departure from the Atari dashboard layout; dashboard logic/values stay as carried over (spec 5j); D25 line placement kept |
| D27 | **Sky + horizon grey ladder** (user, 2026-12-05, night skyline review): the sky backdrop and horizon PF0-2 map Atari greys `$00 $02 $04 $06 $08` to NES `$0F $2D $10 $20 $20` (revised 2026-12-05: dusk sky #ADADAD vs night #4F4F4F) (`_rd_a2n_sky`, `spike_a_layout.SKY_GREYS`); everything else keeps the nearest-colour `palette_map.json` | nearest-colour sent Atari `$00` and `$02` both to `$0F`, so black art (mesa fill, city night PF1) vanished into the dark-grey night sky; the ladder keeps black < sky < outline < outline. Outlines are light grey/white, much brighter than the Atari's; day city skylines with `$04`/`$08` greys are brighter too; night city `$08` (white) is brighter than `$0C` (#B8B8B8, off-ladder) |
| D28 | **D20 NMI: `SKY_UNITS` 9 -> 8** (user, 2026-12-05) | host enumeration of `_nmi_handler` over every set / 8-byte position / 0-6 stripes (34,622 cases): with 9 the worst NMI was 2,307 cycles and 183 cases ran past line 260 (also on the Stage 4 baseline ROM); with 8 worst 2,208, 0 past line 260 (Mesen 880-2,183). Cost: set uploads 19-27 -> 22-30 frames (horizon blank 2-4 frames longer) |
| D29 | **G3 fog: lower screen grey** (user, 2026-12-05; "fog looks good") | in fog (`$30 = $0E`) ground, road and zone band colours use the D27 grey ladder (`rd_road_n`): Atari `$02` (#161517) -> `$2D` instead of black; contrast `$2D -> $00` in fog only. Black stays for night. Fog mid/near bands `$06`/`$08` both -> `$20`. ~+100 cycles/frame on every terrain |
| D30 | **Night emphasis** (user, 2026-12-05; playtest passed) | at night (Atari test: not fog, `ground_colour_tab[$79] = 0`) the NMI and line-60 PPUMASK writes set emphasis R+G+B (`_rd_mask_top`, `rd_night_mask`); the line-178 dashboard write stays plain. NTSC only; brightness differs between PPU revisions/emulators |
| D31 | **G3 day roadside ladder** (user, 2026-12-05: never black by day, hues vary as on the Atari, need not be 1:1) | day ground `$14` -> `$18` olive (terrain `$0A`), `$E2` -> `$19` green (`$0B`), `$C0` -> `$0A` dark green (`$0C`), `$E0` -> `$07` dark brown (9, `$0F`); NES brighter than the Atari, order roughly kept (`$0B` slightly brighter than `$0A` on the NES) |
| D32 | **Stage 5 OAM scheme (b): one shadow OAM, sprites always one frame late** (user, 2026-12-05; chosen over the recommended (a) double buffer) | the OAM build runs after the NMI (window A), from the state the odd logic left, and must end before the next NMI. No extra RAM. Cars/police/roadside sprites show 1 frame behind the road and steering (constant, no judder); the player car x patch must use the same delay. Collisions stay in software on logic positions (`docs/STAGE5_ORDER.md` (b)). Rules out (c) (slope reuse inexact: 72/2,461 odd frames, up to ~11 px) |
| D33 | **Road geometry once per frame pair, on the odd frame** (user, 2026-12-05) | the odd pass `$AF85` feeds the projection `$B07F`; the even frame reuses its slopes (exact: 2,469/2,469 odd->even pairs, `docs/STAGE5_TRAFFIC_RE.md` section 1) and only recomputes `$7C` from the stored sum `$A0:$A1` + `$6D` + `$59`. A full pass wherever `$5E/$60` are set outside the odd path (leg start, warm start, test helpers). Saves ~2.1-2.35k on even frames; fixes the D20 rise `$7C` 1-step error. **Built 2026-12-05** (`_rd_even_geo`, guard `_rd_geo_*`; `host_traffic` exact; even logic 6.4-7.5k) |
| D34 | **D16: one shared LFSR stream** for the 4 RANDOM sites `$AD83`, `sub_83EF`, `$B2D5`, `$B2F7` (user, 2026-12-05; as the Atari's single POKEY counter) | one byte per read; must not touch the software generator `$5A/$5B` (bit-exact); odds per site as `STAGE5_TRAFFIC_RE.md` section 5. **Built 2026-12-05**: 16-bit Galois LFSR (feedback `$39`, period 65,535), 8 bits per byte, 165 cycles/read; odds within 1.5e-5 over the period, back-to-back reads uncorrelated. (Steering hazard table is `$9748`, not `$9548`: corrected in the RE doc and labels) |
| D35 | **Sprite CHR: CHR-RAM bank 1 for the road band** (user, 2026-12-05; chosen over snap+flips without banking (roadside/gas station lost) and in-play streaming (shapes 1-4 frames late, needle conflict); "try it, playtest early, revert if needed") | a leg's shapes need 100-138 8x16 tiles vs 41 free (`docs/STAGE5_SPRITES_RE.md`, `docs/STAGE5_OAM_DESIGN.md` section 6). Kernel switches to CHR bank 1 for the band and back in the 177/178 tail; bank 1 = band BG copy + ~127 free sprite tiles; per-leg sets uploaded at leg start with the display off; flip dedupe, plus 1-px snap of single-width shapes: as built on ALL normal legs (any normal leg can cross dusk); user choice (a) keep / (b) exact shapes + ~2.4-frame blank reload at dusk/dawn still open; NES 2.0 header (32 KB CHR-RAM). **Behind one build switch** (`-ChrBank 0/1`) so it can be reverted |
| D36 | **9th sprite on a line: hardware drop** (user, 2026-12-05) | 1.45 % of displays (player car + double-width band 0-1 car + roadside object): the roadside object goes after all cars in OAM and loses its last 8-px column on those lines; no flicker. Complements D22 |
| D37 | **All 4 sprite palettes for the road band** (user, 2026-12-05) | fuel marker red moves to sprite palette 0 colour 3 (same look); the line-177/178 tail restores sprite palette 0 for the dashboard. All 11,300 sampled displays fit in 4 palettes (2 free would fail 13.8 %) |
| D38 | **G3 for sprites: day `$00` car detail -> darkest D27 grey** (user, 2026-12-05) | player car detail and the shared traffic P3 colour; black only at night. Roadside object drawn in front of BG (NES behind-BG would hide it on all ground; 0 of 2,368 Atari roadside pixels fall on road/edges/markings) |
| D39 | **Rule: `*sym` operands must be zero-page symbols** (agent, 2026-12-06; road-drift blocker) | `*sym` keeps only the low byte, so a `_BSS` symbol used as `*sym` silently hits another ZP byte. `tools/nes_zp_check.py` runs in `build.ps1` and fails the build. Tests that use NOCAR (`rd_test_ctl` bit 2) skip the car code: run a car-ON check too (`CHECK=1 node tests/nes_curve_repro.mjs`) |
| D40 | **D35 decided: 1-px snap of single-width shapes on ALL normal legs** (user, 2026-12-06) | no mid-leg reload; hazard legs exact. Also: pad rules stay faithful (D17), rest of G3 deferred to the playtest |
| D41 | **Stage 5 M2 split: traffic in window B, clouds + car in window A** (agent, 2026-12-06) | traffic/police build (bank 4, `src/nes/oam_traffic.s`, tables `gen/spr_m2.s`, spec `docs/STAGE5_M2_FORMAT.md`, byte-exact reference `tools/nes_oam_ref.py`) runs after the odd logic (host max 3,866 cycles, Mesen palette-write max 6,399 of ~7,070); clouds (OAM 37-42) and car after `rd_wait` on both parities (the car in window B left 9 cycles of palette margin). Slots: 4-6 car, 7-14 clip dummies, 15-30 traffic, 31-36 roadside (reserved, not built), 37-42 clouds. NOCAR hides output instead of skipping code |
| D42 | **Day colours: road dark grey `$2D`, cars darker, car detail black** (user, 2026-12-07, `shots/road_car_scenarios.png` panel D) | road that mapped to `$0F` shows `$2D` by day; traffic body / COLPM3 through `_spr_a2n_dk` (one NES step darker); player car P0 `$0F`, body `$01`; supersedes the D38 day-detail grey. Night and snow night unchanged. Roadside object colour not touched |
| D43 | **White road borders and stripes by day** (user, 2026-12-07; user also keeps the `$2D` road over the dimmed mock-up) | zone band colour `$20` by day instead of the Atari's per-band hues; a band in the road's own Atari colour stays road colour; night and snow night unchanged (`rd_band_n`, `ZoneColours`) |
| D44 | **Only the cloud tiles are recoded to pixel value 3** (user, 2026-12-08) | recoding the roadside tiles too overflows the 118-pair sets by 2. Cloud colour = entry 3 of a builder palette, no cloud demand; the roadside colour is the first demand of every odd pass (always palette 1, no OAM patch; agent). Fallback: 1,824 -> 425 of 5,650 odd passes in the reference |
| D45 | **Faithful roadside tables (variant A) with the roadside code in PRG bank 5** (user, 2026-12-08) | banks 5-6 were empty; keeps D40 "hazard legs exact"; no mapper change |
| D46 | **Roadside colour darkened by day like the cars** (user, 2026-12-08) | `_spr_a2n_dk`; where that gives black by day, the first non-black step of the same hue (`$00`; dark green `$09` for `$10`/`$C0`) (agent; playtest passed, user 2026-12-08, no per-item notes) |
| D47 | **Stage 5 step 4 collisions in software, asm, bank 5** (agent, 2026-12-08; playtest passed, user 2026-12-08) | Overlap test reproduces GTIA `$0F`/`$10` from the display inputs (validated on 20 captures, 0 mismatches; latch is read one frame after its display, `window` evidence). Decision block `$A319-$A39C` + skid tick `$A5AD` + `$11` decrement ported. Tables 4,560 B in bank 5 (`src/nes/coll.s`, `gen/coll_tab.s`; the roadside shift table `_coll_rs_sh` is a precomputed 3.6 KB table instead of per-column loops: same behaviour, +~3 KB ROM). Trampoline `_coll_call` in `_FIXHI`. Crash and skid have no Atari art: no tile room needed (`docs/STAGE5_TILE_ROOM.md`). Spec `docs/STAGE5_COLLISION_FORMAT.md`, evidence `docs/STAGE5_COLLISION_RE.md` |
| D13 | **Gate G0 = go** (user, 2026-12-03), on the Stage 0 evidence in `docs/FEASIBILITY.md` | conditions: hot game logic carried over as 6502 asm (D8), C only where cold; a per-scanline road uses the X+Y hblank kernel (X-only `$2005` ruled out); frame structure (own NMI/`crt0` vs `vsync()` split) settled in Stage 2; NES-only extras and road markings measured in Stage 3 before G2; default mapper kept |

Standing rules (from `AGENTS.md`): the user runs playtests; no commits; work on `main`; extract art, never redraw it.

## 2. What is already known (recon, 2026-12-03)

Source: `xex/Great American Cross Country Road Race, The (1985).xex`, 40,037 bytes,
SHA-256 `be5dccdb4b55d6943f2c8ff90f73f0897892c924c82743b97601b3c017c3b6ed`.
Captured with AltirraBridge, NTSC, default 800XL, attract mode at frames 300-2400 after `boot()`.

**XEX segments** (header parse):

| # | Range | Bytes | Notes |
|---|---|---|---|
| 0 | `$0600-$0695` | 150 | followed by INITAD -> `$0600` (runs during load; role TBD (survey)) |
| 1 | `$02E2-$02E3` | 2 | INITAD = `$0600` |
| 2 | `$4000-$BFFF` | 32,768 | main block |
| 3 | `$2450-$4000` | 7,089 | **overlaps the first byte of segment 2** (`$4000`); which byte wins is TBD |
| 4 | `$02E2-$02E3` | 2 | INITAD = `$2450` |

No RUNAD segment; how control reaches the game after the second INIT is TBD (survey). Both INIT regions are overwritten at run time (screen/work RAM), so they must be read from the file, not from live memory.

**Runtime vectors (attract):** `VDSLST=$8D34` (DLI), `VVBLKI=$BD24` (immediate VBI), `VVBLKD=$C050` (OS default), `NMIEN=$C0`, `PMBASE=$08` (PMG at `$0800`), `GRACTL=$03` (players + missiles on), `PRIOR=$08`.

**Driving screen** (display list at `$0A00`, 209 scanlines, screenshot `shots/recon/attract_*.png`):

| Scanlines | ANTIC content |
|---|---|
| 0-28 | blank |
| 29-36 | one mode-6 text line (message, e.g. `"START" ENGINE`), font at `$7000` |
| 37-61 | blank; **DLI at line 58** (handler `$8D34`) |
| 62-74 | 13 mode-E lines (mountains/horizon), one LMS block, 48-byte stride, HSCROL on |
| 75-176 | **102 mode-E road lines, LMS on every second line**; the LMS offsets differ per line pair (this is how the curves are drawn), HSCROL on |
| 177-208 | 4 mode-2 text lines (dashboard: fuel, rpm dial, timer, miles, mph dial, radar), font at `$3800`, 48-byte stride |

The DLI handler at `$8D34` is a **per-scanline kernel**: it sets `GRACTL`, `DMACTL`, `CHBASE`, `COLPF0/3`, `SIZEM`, `HPOSM0-3`, then runs `WSYNC` loops that write `COLBK`, `HPOSP0/1` and `HITCLR` line by line (continues past the 70 instructions read so far). Hardware collisions are therefore likely used (TBD).

**Route/map screen** (reached by START from attract; display list at `$0700`): mode-6 text lines (elapsed time, MPH, `FROM:`/`TO:` city names), one mode-2 line with HSCROL, **89 mode-E lines** of a US map bitmap (`$14E0`/`$1500`) with cities, roads, weather icons and a clock dial, and the same 4-line dashboard at the bottom.

**Atari CPU load (attract, 300 frames, profiler, 8.99M cycles ~ 29.9k/frame):** the DLI kernel `$8D34-$8EAB`
takes **at least 37%** (top-40 entries only; its hottest instruction `$8E43` is a `STA WSYNC`, i.e. waiting for
line ends); a 2-instruction polling loop at `$A26E` (probably the frame wait, unconfirmed) takes ~5%; the rest is
game logic, VBI and ANTIC DMA. Attract only: real play is measured in Stage 0.

**GBDK 4.5.0 NES runtime:** NMI/RESET/IRQ vectors are fixed in `crt0` (`VECTORS0` at `$FFFA`); the `add_LCD`
split is emulated by spinning in the NMI (`.delay_to_lcd_scanline`, max 4 calls/frame), so a split at line ~75
would burn ~95 lines of CPU per frame. `lcc -no-crt` allows our own runtime.

**Not known yet:** game state machine, controls (fire, console keys, keyboard), speed/rpm/gear model, road geometry source, traffic and police, fuel, weather/night, time and scoring rules, sound, randomness source, RAM layout. All are Stage 1 items.

## 3. Hardware mapping: Atari to NES

| Subsystem | Atari (observed) | NES approach |
|---|---|---|
| ROM / mapper | 40 KB XEX into 48 KB RAM | GBDK default (UNROM-style, CHR-RAM), own `crt0` allowed (D9), MMC3 only via G0/G2 (D10); banked modules in real banks; `build.ps1` checks ROM size, `_XINIT` below `$FFFA`, free RAM (D5) |
| Road | mode-E bitmap; curves by per-line-pair LMS offsets + HSCROL; the LMS also jumps back to earlier bitmap rows (per-line row selection?); per-line colours from the DLI kernel | **gate G2** after the Stage 3 spike: (a) timed per-scanline scroll kernel in 6502 asm (X only, or X+Y via the `$2006/$2005` sequence if rows are selected per line), started from the main loop (sprite-0 hit) rather than GBDK's `add_LCD`, or (b) pre-built road tiles per curve state |
| Horizon / mountains | 13 mode-E lines scrolled with HSCROL | background band with its own X scroll (a split above the road), handled by the same mechanism as the road, not by `add_LCD` |
| Game logic | hand-written 6502, CPU nearly saturated in attract | C by default; hot or timing-critical routines carried over from the Atari code as NES asm (D8) |
| Per-line colours (`COLBK`, `COLPFn` via DLI) | changed every scanline | the NES cannot rewrite palettes mid-frame without artifacts; colours become tile palettes (4 BG palettes x 3 + backdrop, 16x16 attribute areas). Where the Atari needs more: **gate G3** |
| Dashboard | 4 mode-2 hi-res text lines + PMG/missiles (needles?) | exact CHR tiles cut from the resampled dashboard, sprites for moving parts; digits updated as small VRAM writes. Hi-res text does not resample cleanly at 1.5x: **gate G4** |
| Messages | mode-6 text | resampled font tiles |
| Map screen | 89-line mode-E bitmap + text | nametable of exact tiles; if unique tiles exceed the 256-tile BG table, **gate G5** (options: BG pattern-table switch at a scanline, overlays as sprites) |
| Cars and objects | PMG players/missiles, multiplexed per line by the DLI | metasprites; 8-sprites-per-line limit checked against the real object counts (TBD) |
| Collisions | GTIA hardware (`HITCLR` in the DLI) | deterministic C collision reproducing the Atari outcome; method TBD in Stage 1 |
| Sound | POKEY 4 channels | 2A03 per the River Raid method (`info/LESSONS.md` "Sound"); values from live captures in real play |
| Input | joystick + fire + console keys + keyboard Y/N (standings screen, read from the matrix, IRQs off) | NES pad mapping: **gate G6**; brake on the second button (user) |
| Randomness | TBD (POKEY `RANDOM` or software) | if POKEY `RANDOM` is used, its exact sequence depends on cycle timing: **gate G7** |
| RAM | ~48 KB, large bitmaps | 2 KB; bitmaps become CHR/nametables, tables live in ROM. Budget after the survey: **gate G1** |

## 4. Coordinate and scaling rules (D3, D4)

- **Game logic keeps Atari coordinates** (mode-E X 0..159, Atari scanlines). Only the NES draw layer scales.
  This also serves phase 2: the GB screen is 160 px wide, so it maps 1:1.
- X scale (**superseded by D15**): visible window colour clocks `$2C-$D3` (168 px), `x_nes = (((clock - $2C) * 3) >> 1) + 2` (252 NES px), defined once in `src/config.h`, same rule in `tools/resample15.py`.
  Art is resampled with the same rule (every second Atari pixel doubled), by a tool in `tools/`, never by hand.
- Y: one Atari scanline = one NES scanline. The used picture is lines 29-208 (180 lines), which fits the
  NES's 224 visible NTSC lines; the exact vertical placement is fixed in Stage 4.
- Odd Atari offsets give half NES pixels (road curve offsets, scrolling horizon). The rounding rule is chosen in the
  Stage 3 spike and checked for visible jitter in the user's playtest.

## 5. Stages of phase 1

Each stage ends with: build, budgets printed, tests run, `HANDOFF.md`/`PROGRESS.md` updated, and a playtest
checklist for the user whenever something is playable.

**From 2026-12-11 (user): low-token mode** — no tests, no advisor, playable first; order: arrival/timeout tunes,
driving messages, starting time (S6-2c), map-after-arrival bug. Details in `HANDOFF.md`. This replaces the order below.

**Order from 2026-12-10 (user; stage numbers unchanged):** (1) **Stage 7 sound** (next milestone); (2) the user's
playtest, covering S6-2b and sound together; then everything else: playtest fixes, S6-2c (start hour, `tod`), route
marks and dial, Stage 8.

### Stage 0 - Feasibility check (gate G0) - DONE 2026-12-03, G0 = go (D13)
Results: `docs/FEASIBILITY.md`. Summary: Atari game work ~12.5k DMA-free cycles/frame peak, every frame, released
by the DLI at line 186; NES X+Y kernel band 11,687 cycles, free ~17.0k (9.8k before the band + 7.2k after);
GBDK's NMI does OAM DMA only inside `vsync()`; the Atari rewrites up to 59 road-bitmap pixel bytes per frame.
The steps below are kept as the record of what was done.

Goal: measured numbers, not estimates, before the survey starts.
1. **Atari CPU budget in real play** (NTSC, not attract): profile several hundred frames each of straight road,
   curves, traffic, and the map screen. Split the time into DLI kernel / frame wait / everything else; confirm
   what the `$A26E` loop waits for; find out whether the game logic runs every frame or less often.
2. **NES test ROM in GBDK** (`tests/feasibility/`, not shipped): a timed asm routine started from the main loop
   (sprite-0 hit) that changes the scroll on every line of a ~102-line band, first X only, then X+Y via the
   `$2006/$2005` sequence, alongside GBDK's normal NMI (OAM DMA, VRAM transfer buffer). Measure in Mesen: the
   line timing is stable, no glitches, and the CPU cycles left per frame for logic.
3. If GBDK's NMI or `vsync()` interferes with the timing, try our own `crt0` (`-no-crt`, D9) in the same test.
4. **Deliverable:** `docs/FEASIBILITY.md` with the numbers, Mesen screenshots, and the CPU budget compared
   between Atari logic and the NES time left. **Gate G0:** go / adjust (e.g. 30 Hz logic if the original allows it,
   more asm, or whether an MMC3 sub-project is worth considering, D10).

### Stage 1 - Whole-game survey (RE breadth) - DONE 2026-12-03 (leftovers in HANDOFF)
1. `tools/dump_xex.py` adapted to Road Race: all segments, the `$4000` overlap rule, a JSON map, digests,
   and a 48 KB memory image as loaded (`assets/atari/extracted/`).
2. `tools/altirra_probe.py` + `tools/atari_snapshot.py` adapted (NTSC, `DEFAULT_XEX`): deterministic boot,
   scripted input timelines (reuse `start_server`, `boot`, `to_map`, `to_drive`, `drive_input` from
   `tools/atari_profile.py`, which already reach the map and driving deterministically), snapshots of every screen reachable (attract, map, options, driving,
   end of leg, game over, any others found).
3. Disassembly of the code segments (REA/Ghidra + Altirra `disasm`) into `docs/atari_disasm_*.txt`;
   label the hardware and OS registers; find the main loop, the VBI (`$BD24`), the DLI kernel (`$8D34`),
   and the game state machine.
4. Live sampling over many frames in real play (not only attract) to name the state variables: speed, rpm,
   gear (if any), road position/curvature, distance, time, fuel, city/leg, traffic, weather/night.
5. Inventory: controls, every screen and its display list, every sound effect (live POKEY captures in play),
   random-number source, RAM use, PMG use and multiplexing.
6. **Deliverable:** `docs/ATARI_RE_SPEC.md` (memory map, state machine, subsystem list with entry points,
   open questions) and the input to gates **G1, G6, G7**.

### Stage 2 - Scaffolding and build - DONE 2026-12-03 (own crt0/NMI, D14; `docs/FEASIBILITY.md` section 5)
1. Shared tree: `src/platform.h` (picks the SDK header, branches on `__SDCC_sm83`), `src/config.h`
   (geometry, scale), `src/nes/` for NES-only code. Module names follow the subsystems found in Stage 1.
2. `build.ps1` adapted from River Raid: `lcc -mmos6502:nes ... -Wl-j -Wl-m`, ROM size check, `_XINIT` below
   `$FFFA`, free RAM print + throw on overflow, banked-module lists, `tools/patch_nes_header.py` if the
   mirroring needs it (chosen with the road approach).
3. `tests/mcp_client.mjs` (already copied and adapted in Stage 0), `tests/png.mjs` adapted; `tests/nes_smoke.mjs`
   (boot, CHR, RAM sanity).
3a. **Frame structure (from Stage 0, bring to the user):** the Atari logic is one contiguous ~12.5k run that
   straddles vblank; on the NES the road band cannot be interrupted, and GBDK's NMI skips OAM DMA unless main
   waits in `vsync()`. Choose (a) own NMI/`crt0` (D9) doing OAM DMA + VRAM buffer + scroll every frame
   (recommended in `docs/FEASIBILITY.md`), or (b) GBDK with the logic split into a part before `vsync()` (window B,
   under 7.2k) and a part after it (window A, 9.8k). Prototype the choice in the scaffolding ROM.
3b. Kernel tables in RAM: 3 x 102 = 306 bytes at fixed page-aligned addresses (no page crossing in `lda tab,x`);
   reserve them in the RAM layout (input to G1).
4. **Deliverable:** a ROM that boots in MesenCE-MCP with the smoke test passing.

### Stage 3 - Road deep RE and rendering spike (gate G2) - DONE 2026-12-04, G2 = prototype A (D19)
1. Deep RE of the road: how the LMS offsets and HSCROL values are computed per line, the road bitmap
   contents, the horizon scroll, the DLI colour table, where the cars are drawn. Python model
   (`tools/road_model.py`) validated against an Altirra trace of the per-line values over many frames.
   Include the **road markings**: Stage 0 saw up to 59 single-pixel byte changes per frame in the road bitmap
   (`$2C00-$3FFF`, byte columns 9-20, probably the centre dashes); identify them and pick a NES technique
   (pre-drawn row variants chosen by the kernel's row select, sprites, or animated CHR tiles).
2. Prototype A: the Stage 0 X+Y hblank kernel (`tests/feasibility/kernel.s`, 6502 asm in its own function)
   showing the real road from the model's per-line values, with the horizon split.
3. Prototype B: tile-based road (pre-built tiles/nametables per curve state) from the same model.
4. Measure both in Mesen, including the NES-only extras listed in `docs/FEASIBILITY.md` section 3 (horizon
   split, per-line table build, car metasprites, software collisions, dashboard VRAM, markings) against the
   ~4.5k margin: CPU per frame (peak, not average), free CPU left for game logic, VRAM bandwidth,
   CHR tiles used, visual fidelity against Altirra screenshots side by side at the same model state.
5. **Gate G2:** present the numbers and screenshots; the user picks. Record the decision in `HANDOFF.md`.

### Stage 4 - Display framework
**Status (2026-12-05):** done and accepted by the user (live road, L1, D26 dashboard, message line, D20 skylines, D27 sky greys), except the rest of gate G3 (day/fog/snow, zones, timer box).
1. The chosen road renderer, horizon band and splits, the message line.
2. Palette: nearest NES colours computed from the Altirra NTSC palette by a tool, then shown to the user as
   screenshots; any region needing more colours than the NES allows goes to **gate G3**.
3. Dashboard tiles extracted and resampled; **gate G4** for the hi-res text approach. Digits, dial needles and
   gauges as small per-frame updates.
4. Tests: split stability, road lines against the model, dashboard digits.

### Stage 5 - Driving core
Each subsystem: deep RE -> Python model validated on an Altirra trace -> C port -> host check against the model
(`tests/host_*.ps1`, `zig cc`) -> Mesen test -> user playtest. Subsystems as found in Stage 1; candidates seen on
screen so far: speed/rpm and engine, steering and road position, distance/miles, timer, fuel and refuelling,
other traffic, radar (police?), weather and night. Frame loop shape (60 Hz render vs 30 Hz logic) decided from
measured costs, as on River Raid.

**Status (2026-12-10, session 9 end):** steps 1-4 playtested (speed, traffic/police, roadside, collisions). Step 5:
fuel-while-stopped rule (user's, playtest passed); map destination port (playtest passed 2026-12-09); gas sign due and
station consumer (built, waived); faithful pump (built, waived; SELECT+START placeholder removed); police rest timing
verified by spec (no change needed). Deferred: `tod`/hour (with the OPTION step, Stage 6), leg arrival tune (sound, Stage 7),
beep (sound). Spec: `docs/STAGE5_STEP5_RE.md`; map port: `docs/STAGE5_MAP_PORT.md`.

### Stage 6 - Map screen and game flow
Map screen (tiles, gate G5 if needed), route/city selection, leg start and end, results, game over, the
transitions between screens, any options/difficulty found in Stage 1.

**Status (2026-12-10, session 10):** map screen built (2x horizontal, 1x vertical, user decision 2026-12-10, replacing the
jagged O7 scale: picture lines 82-170; dashboard kept on the map; flashing arrow and start ring; plain-A start). Flow port built (leg timer,
leg end, timer out, car frozen on the map, MPH digits, rank row without the BEHIND line). Still open: race end and standings (S6-2b, design in `docs/STAGE6_RACE_END_DESIGN.md`),
name entry (letter picker), U.S. Tour, OPTION start hour and `tod` (S6-2c), route marks (re-tile decision), dial (needs 2c).
Approved in play by the user (2026-12-10), with 1:1 centred text and the default destination after a leg. Details: `HANDOFF.md`, `docs/STAGE6_MAP_2X1_BUILD.md`, `docs/STAGE6_FLOW_PORT.md`.

### Stage 7 - Sound (NEXT, before the rest of Stage 6; user, 2026-12-10)
**Status 2026-12-11:** sounds and both tunes built (`docs/STAGE7_SOUND_BUILD.md`). Open: message selection, world state
during tunes.
Includes what was deferred to sound: status messages (`msg_select $BEEA`), beeps (name entry, pick, pump), siren, the
arrival and timeout tunes with the world state during them. Plan code and data placement first (fixed bank and bank 6
are tight).
POKEY captures in real play for every effect and the engine; 2A03 conversion per `info/LESSONS.md` "Sound";
Lua APU checks for what is audible.

### Stage 8 - Attract, menus, polish, regression
Attract/demo mode (the attract drives the car on its own: its input source is RE'd, not imitated),
console-key functions mapped per G6, full Mesen regression run, side-by-side visual and timing comparison
with Altirra, handover of the full checklist.

## 6. Decision gates (the agent stops and asks)

| Gate | When | Question |
|---|---|---|
| G0 | end of Stage 0 | Is the port feasible as planned? Go, or adjust (30 Hz logic, more asm, own `crt0`, or an MMC3 sub-project) |
| G1 | end of Stage 1, or any time RAM runs short | Does the game fit 2 KB RAM + default mapper? If not: what to cut/recompute, or approve a mapper change |
| G2 | end of Stage 3 | Road renderer: per-scanline kernel or tile-based (with numbers and screenshots) |
| G3 | Stage 4 | Where per-line Atari colours exceed NES palette/attribute limits: which compromise per region |
| G4 | Stage 4 | Hi-res dashboard/text at 1.5x: approach (e.g. 6-px resample, redesign of spacing) |
| G5 | Stage 4/6 | Map screen above 256 unique BG tiles: technique |
| G6 | end of Stage 1 | Mapping of fire, console keys and any keyboard functions onto the NES pad. Already fixed: brake (Atari stick down) on the second button (user, 2026-12-03). Known so far: fire = throttle, stick up = shift up, START/SELECT/OPTION, keyboard Y/N on the standings screen (`docs/ATARI_RE_SPEC.md` section 3) |
| G7 | end of Stage 1 | If POKEY `RANDOM` drives gameplay: how exact the port must be (emulate the poly counter vs equivalent LFSR) |
| - | any time | Anything where evidence is ambiguous or faithfulness must be traded |

## 7. Verification strategy

- **Atari side:** AltirraBridge captures over many frames in real play (NTSC), saved as golden JSON in
  `tests/data/`; screenshots of every state.
- **Models:** Python models in `tools/` validated against those traces before any C is written for a tricky
  subsystem; C checked against the model on the host. Routines carried over as asm (D8) are checked against the
  same model, on the host in a 6502 emulator (tool chosen in Stage 2) or in Mesen.
- **NES side:** Node `.mjs` suites on MesenCE-MCP reading addresses from the `.noi`; ROM-diff scripts for any
  optimisation; profiling peaks per frame.
- **Gameplay:** the user's playtests with checklists; `BUGS&FEATS.md` `[~]` until confirmed.

## 8. Risks known now

- **CPU (measured in Stage 0):** kernel band 11,687 + NMI ~1,080 leaves ~17.0k; Atari game work peaks at ~12.5k
  DMA-free, so the margin is ~4.5k with the logic as carried-over asm (D8), and the NES-only extras are still
  unmeasured (Stage 3). C logic at 60 Hz does not fit; 30 Hz is not faithful (the original runs every frame).
- **Frame structure:** the kernel runs from the main loop (sprite-0 hit, proven in Stage 0); GBDK's OAM DMA is tied
  to `vsync()` (Stage 2 decision 3a).
- **Road markings** drawn into the Atari bitmap every few frames (Stage 3 technique).
- **MMC3:** if the measurements point to it, it is a sub-project (mapper glue, banking, IRQ handling under SDCC),
  not a switch (D10).
- **RAM:** River Raid ended with 4 bytes free; Road Race's state size is unknown until Stage 1 (G1).
- **Program size:** ~40 KB of Atari code and data versus River Raid's 8 KB; the survey must keep moving and
  defer depth to each subsystem's stage (D7).
- **1.5x scale:** half-pixel offsets on curves and the scrolling horizon may jitter (Stage 3 decides rounding).

## 9. Workspace layout (target)

```text
road-race/
  PORTING_PLAN.md  HANDOFF.md  PROGRESS.md  BUGS&FEATS.md  AGENTS.md
  build.ps1
  docs/            FEASIBILITY.md, ATARI_RE_SPEC.md, atari_disasm_*.txt
  assets/atari/    extracted/ (segments, memory image, fonts, bitmaps, tables)
  tools/           dump_xex.py, altirra_probe.py, atari_snapshot.py, *_model.py, *_validate.py, resample/palette tools
  src/             platform.h, config.h, shared game modules; nes/ for NES-only code
  tests/           mcp_client.mjs, nes_*.mjs, host_*.ps1, data/ (golden traces), feasibility/ (Stage 0 test ROM)
  roms/  build/  shots/   (git-ignored)
```
