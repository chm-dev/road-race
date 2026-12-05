# Stage 0 - Feasibility check (gate G0)

Measured 2026-12-03. Atari: AltirraBridge, NTSC, default 800XL, the original XEX. NES: GBDK 4.5.0 test ROM in
MesenCE-MCP (NTSC). All numbers are measured unless marked **estimate**.

Reproduce:

```powershell
python tools/atari_profile.py drive --frames 1500 --out tests/data/atari_profile_drive.json      # ~15 min
python tools/atari_profile.py drive --frames 900 --weave 40 --out tests/data/atari_profile_drive_weave.json
python tools/atari_profile.py map --frames 300 --out tests/data/atari_profile_map.json
python tools/atari_profile.py attract --frames 300 --out tests/data/atari_profile_attract.json
python tools/profile_report.py tests/data/atari_profile_*.json
.\tests\feasibility\build.ps1                         # build/feasibility/kernel_test.nes
node tests/feasibility/measure.mjs 1 300              # Mesen running on :9100; mode 0/1/2/3; restart Mesen per run
python -I tests/feasibility/check_image.py shots/stage0/nes_kernel_mode1.png 1
```

## 1. Atari: how a driving frame is spent

Beam lines below are Altirra `beam_y` (0-261; the display list starts at line 8, so add 8 to the DL line numbers
used in `PORTING_PLAN.md` section 2).

| Beam lines | What runs |
|---|---|
| 69 -> 186 | **DLI kernel** `$8D34` (entered from the OS NMI dispatcher `$C18E`): `WSYNC` loop through the road band, 13,725 machine cycles = 46% of the frame, constant |
| 186 | `$8EB3 sty APPMHI`: **the DLI releases the main loop**, then continues ~176 CPU cycles (reads `P1PL`, `M0PL`/`M3PL` collisions, `HITCLR`, sets up the dashboard PMG) and returns via the OS `RTI` `$C055` |
| 189 | main loop leaves its frame wait (`$A26E lda $0E / bne`), `$A272 dec $0E`: **game logic starts** |
| 248 | VBI `$BD24` preempts the logic (~490 CPU cycles) |
| 50-63 (next frame) | logic ends, back in the `$A26E` wait (~11 lines of slack before the next DLI at 69) |

So the frame sync is the **DLI**, not the vertical blank: the logic runs from the end of the road band to just
before the next one, straddling vblank. The VBI's `sta APPMHI` at `$BD58` is on a path skipped while driving
(`$077E` = 0). The map screen and attract use the same main-loop wait.

**Logic runs every frame.** In 3,000 profiled frames there was no overrun (`$A26E` reached in every frame, frame
length 29,862-29,876 machine cycles, i.e. exactly one NTSC frame), and the DLI never interrupted the logic.

### Cost of the logic (per frame)

`logic_u` = CPU cycles from `$A272` to the first `$A26E`, VBI excluded, **without ANTIC DMA halts** (Altirra's
`ucycle` counter from the CPU history). This is the figure that compares with the NES. The same span in machine
cycles (DMA included) is ~27% larger (14.3k vs 11.3k).

| Scenario (frames) | logic_u p50 | **logic_u max** | logic + VBI + DLI tail, max | latest logic end (line) |
|---|---|---|---|---|
| Drive, weaving across lanes, 0-98 mph, bends + straights + traffic (900) | 11,283 | **11,877** | 12,500 | 63 |
| Drive, straight ahead to raw speed 104, crash into traffic at t=1151, then 349 recovery frames (1,500) | 11,179 | **11,877** | 12,500 | 63 |
| Attract (computer drives, 0-71 raw speed) (300) | 11,195 | 11,714 | 12,290 | 60 |
| Map screen (300) | 2,363 | 2,699 | 2,882 | 229 |

The cost is flat: across speed, crash/recovery and road shape (bends p50 ~11.5k vs straights ~11.2k, see the
`tools/profile_report.py` buckets) the p50 moves by about 3%, and the peak is under 12k. **The NES has to fit about 12.5k cycles of Atari game work per
frame** (logic + VBI + DLI tail), at the Atari's own cycle cost.

Not covered: night and weather (not reached in these runs), end of leg / city arrival, gas station stop, police.
Nothing seen suggests a different main-loop shape there, but they are unmeasured.

### What the logic writes to display memory each frame

`tools/atari_screen_writes.py` (400 driving frames from the start of a leg, bends and straights): bytes changed
per frame in each display region, compared at each logic start.

| Region | p50 | p95 | max | frames with changes |
|---|---|---|---|---|
| Road bitmap `$2C00-$3FFF` | 0 | 47 | **59** | 189 / 400 |
| PMG players + missiles `$0B00-$0FFF` | 19 | 47 | 60 | 388 / 400 |
| Display list `$0A00` (road LMS) | 0 | 2 | 9 | 38 / 400 |
| Dashboard text `$751A` | 0 | 2 | 4 | 32 / 400 |
| Horizon `$2267` (13 lines) | 0 | 0 | 0 | 0 |
| Message line `$978B` | 0 | 0 | 0 | 0 (no message shown in this run) |

The road bitmap changes are **single 2-bit pixels** (`$FF<->$DF/$7F/$FD/$F7`), at the same byte column on two
consecutive 48-byte lines, stepping along diagonal runs (byte columns 9-20 of the line). That fits markings drawn
into the bitmap and moved every few frames, most likely the centre-line dashes; Stage 3 identifies them. The
horizon is never rewritten (it only scrolls), and the curve itself is in the display list, not in the bitmap.

Consequence for the NES: the road is **not** a static picture plus per-line scroll. Up to 59 scattered pixel
changes per frame would mean up to ~120 CHR bytes (2 bit planes) at scattered addresses through GBDK's 136-byte
VRAM buffer, which does not fit alongside everything else. The markings need their own technique, chosen in
Stage 3 (for example pre-drawn row variants picked by the kernel's per-line row select, sprites, or a few
animated CHR tiles). This is an input to gate G2, not a blocker for G0.

### Controls found on the way (for Stage 1)

- Fire = throttle. Stick **up with fire released** = shift up (`$A7DE`: `PORTA&$0F=$0E`, `TRIG0` released ->
  `inc $1F`, max 3, 42-frame lock via `$12`). Holding the throttle in a low gear blows the engine (`ENGINE BLOWN!`,
  then `PUSH TO PUMP`).
- `$1F` = gear 0-3; `$5F` = raw speed, about mph / 2 (dial 98 mph at `$5F`=49).
- Road display list `$0A00`: road LMS stride `$60`; offsets move in 4-byte steps, and one line pair jumps back to
  an earlier bitmap row (`$2C1A` among `$2Fxx`), so rows are selected per line pair (Stage 3).

## 2. NES: per-scanline scroll kernel under GBDK

Test ROM `tests/feasibility/` (`kernel_test.c`, `kernel.s`, tables from `gen_tables.py`): a 102-line band
(Atari road lines 75-176 drawn on NES lines 76-177), started from the **main loop** by a sprite-0 hit on line 75,
with GBDK's normal NMI and `vsync()`. A Lua probe stamps cycle / scanline / dot of every event over 300 frames.

| | X-only kernel (mode 0) | **X+Y kernel (mode 1)** | X+Y + 8 VRAM bytes/frame (mode 3) |
|---|---|---|---|
| Writes per line | `$2005` | `$2006`, `$2005` Y, `$2005` X, `$2006` | same |
| Sprite-0 hit | line 75, every frame | line 75, every frame | line 75 |
| Row-select write (`v <- t`) dots | - | **259-296** on all 103 lines (hblank is 257-320) | 258-300 |
| Picture vs expected (pixel diff) | **1,207 wrong pixels** | **0** | 0 outside the row the VRAM writes change |
| NMI + `vsync` return | 1,073-1,081 | 1,073-1,080 | 1,225-1,229 |
| Window A: `vsync` return -> band | 9,830-9,844 | **9,831-9,838** | 9,681-9,688 |
| Band (kernel) | 11,651 | **11,687** | 11,687 |
| Window B: band end -> NMI | 7,214-7,220 | **7,178-7,184** | 7,178-7,184 |
| Frame (NMI to NMI) | 29,778-29,782 | 29,779-29,783 | 29,778-29,782 |

Findings:

1. **The X+Y kernel works and is stable**: exact 341 cycles per 3 lines (114/114/113), every `v <- t` write in
   hblank, zero pixel errors, no frame lost. It also covers per-line row selection (the Atari LMS jump-backs).
2. **The cheap X-only kernel is not usable.** A `$2005` write sets coarse X in `t` (copied at dot 257) but fine X
   *immediately*, so the rest of the line it lands in is shifted: errors on exactly the lines where the next fine X
   differs, from the write's dot to the line end. Moving the write into hblank instead would apply fine X one line
   before coarse X. Any sub-tile horizontal curve needs the full `$2006/$2005/$2005/$2006` sequence.
3. **Free CPU: ~17,000 cycles per frame, in two blocks**: ~9.8k between the NMI and the band, ~7.2k after it.
   The band costs 11.7k whatever it draws, and nothing else can run during it: it is a cycle-timed loop (any
   interrupt would break the hblank timing), and this mapper has no scanline IRQ. The NMI at line 241 never
   collides with it (the band ends at line 178).
4. **GBDK's NMI** (disassembled from the built ROM, `build/feasibility/nmi_disasm.txt`): uploads all 32 palette
   bytes every frame, writes scroll/`PPUCTRL`/`PPUMASK` from shadows, skips the `add_LCD` spin when no LCD handler
   is set, and does the **OAM DMA only when bit 7 of `$2A` is set, i.e. only while the main loop is waiting inside
   `vsync()`**. 8 queued VRAM bytes add ~150 cycles to the NMI (the main-loop cost of queuing them was not measured
   here; River Raid measured ~250 cycles per `set_vram_byte`).

## 3. Budget: does the Atari game fit?

| | cycles / frame |
|---|---|
| NES frame | 29,780 |
| - road band kernel (102 lines) | 11,687 (measured) |
| - GBDK NMI + `vsync` return | ~1,080 (measured, idle buffer) |
| **= free for everything else** | **~17,000** (9.8k + 7.2k) |
| Atari game work to reproduce (logic + VBI + DLI tail, peak) | **~12,500** (measured, DMA-free) |
| **Margin if the Atari code is carried over as 6502 asm (D8)** | **~4,500 (~27% of the free time)** |

NES-only work that the Atari profile does not contain (**estimates, to be measured in Stage 3/4**):

- Horizon split: the 13 horizon lines (Atari 62-74) have their own scroll; extending the kernel to start there
  costs up to ~1.5k more and shortens window A.
- Converting the road model's per-line values into the kernel's 3 table bytes per line (102 lines). In the real
  port these tables are written every frame, so they move to RAM: 3 x 102 = 306 bytes (15% of the 2 KB), placed
  at fixed page-aligned addresses so `lda table,x` never crosses a page. **Input to gate G1.**
- The road markings (previous section): whatever technique Stage 3 picks has a CPU and/or VRAM cost.
- Cars and objects: the Atari repositions players per line inside the DLI (already in its 13.7k); the NES needs
  metasprites built into shadow OAM in the main loop.
- Software collisions instead of GTIA's (`M0PL`/`P1PL`/`HITCLR`).
- Dashboard digits and needles through the VRAM buffer.
- Sound driver (POKEY -> 2A03); part of the Atari's may already be in its VBI.

These could take a large part of the 4.5k margin. If Stage 3 shows they do not fit, the tile-based road
(prototype B) gives back most of the 11.7k band; that is what gate G2 weighs.

What does **not** fit:

- **The game logic in C at 60 Hz.** SDCC 6502 code is several times slower than hand-written 6502 (River Raid);
  2x already exceeds 17k. The hot logic has to be the carried-over Atari code (D8).
- **30 Hz logic** would not be faithful: the original runs its logic every frame (measured, no overruns), so
  halving the rate changes the game's timing.

**Frame structure:** the Atari logic is one contiguous run that straddles vblank, which works there because the
VBI is an interrupt. On the NES the kernel cannot be interrupted, so the loop becomes
`kernel -> logic (through the NMI) -> wait for the sprite-0 hit -> kernel`. With GBDK's runtime that loop gets no
OAM DMA (point 4 above). Two ways:

- (a) **Own NMI/`crt0` (D9)** that does OAM DMA, the VRAM buffer and scroll every frame without `vsync()`; or
- (b) keep GBDK and split each frame's logic into a part that fits window B, then `vsync()`, then a part that
  fits window A (9.8k), which means cutting the Atari main loop at a point where the 12.5k divides that way.
  Window B is less than 7.2k here: `vsync()` does its own work (`$CA90` sprite hiding, `$C95C` attribute and LCD
  table setup) before it waits, and in the test that time is inside the measured 7.2k.

**MMC3 (reasoning, not measured):** its scanline IRQ could replace the sprite-0 wait, but the band would still be
a cycle-timed loop of ~11.7k, so it would not give the logic more cycles. Nothing measured here asks for it.

## 4. Gate G0 - decided: **go** (user, 2026-12-03; `PORTING_PLAN.md` D13)

The evidence supported **go**, with these conditions (accepted with the decision):

1. Hot game logic carried over from the Atari as 6502 asm (D8); C only where it is cold.
2. If the per-scanline road is chosen at G2, it is the X+Y hblank kernel (X-only is ruled out).
3. A frame-structure decision in Stage 2: own NMI/`crt0` (recommended: simplest way to keep the Atari's
   contiguous logic run) or the `vsync()` split.
4. Stage 3 measures the NES-only extras listed in section 3 before G2; if they eat the 4.5k margin, the tile road
   decides it.
5. Stage 3 also picks a technique for the road markings the Atari draws into its bitmap (up to 59 pixel bytes per
   frame); a static road picture with per-line scroll alone is not enough.

No mapper change needed so far (D10).

## 5. Stage 2: own crt0 frame structure

Measured 2026-12-03 on the scaffolding ROM `roms/road_race.nes` (decision 3a: own NMI / `crt0`, D9) in
MesenCE-MCP, NTSC, 300 frames per run, one fresh Mesen process per Lua run. Reproduce:

```powershell
.\build.ps1
node tests/nes_measure.mjs 0 300   # test_mode 0: idle VRAM buffer, sprites still
node tests/nes_measure.mjs 1 300   # 1: 5-digit counter queued through the VRAM buffer
node tests/nes_measure.mjs 3 300   # 3: counter + 7 moving sprites (the ROM default)
node tests/nes_smoke.mjs
```

Frame loop (`src/main.c`, `src/nes/`): `frame_wait()` (returns after the NMI's `sys_time` tick; main never polls
`$2002` for vblank) -> **window A** -> `kernel_xy` (tables in RAM at `$069A/$0700/$0766`, code in page `$FF00`)
-> **window B** -> `frame_wait()`. The NMI (`src/nes/nmi.s`) does OAM DMA, the palette, the VRAM transfer buffer
and scroll/`PPUCTRL`/`PPUMASK` **every frame**; `vsync()` is never called. It is GBDK's `crt0` without the
fake-LCD delay loops, the deferred ISRs, the TIM emulation and the constant-length padding, and with its own
zero-page temps (GBDK's NMI borrows `___SDCC_m6502_ret4`, unsafe once the NMI can interrupt C code).

Probe hooks: NMI vector, `_nmi_exit`, `_frame_wait`, `_frame_wait_exit`, `_kxy_hit`, `_kxy_done`, `_vsync`; write
callbacks on `$2005`, `$2006`, `$4014` (`tests/nes_probe.mjs`). CPU cycles, min-max over the run; data in
`tests/data/nes_stage2_mode{0,1,3}.json`.

| | GBDK runtime (Stage 0, mode 1; mode 3 = 8 VRAM bytes) | **own crt0, idle** (mode 0) | own crt0, counter (mode 1) | own crt0, counter + sprites (mode 3) |
|---|---|---|---|---|
| NMI vector -> `_nmi_exit` (add 7 + 22 for entry and `rti`) | - | **844-849** | 977-982 | 977-981 |
| NMI + return to main (vector -> window A start) | 1,073-1,080 (1,225-1,229) | **871-879** | 1,004-1,012 | 1,004-1,011 |
| Window A: frame wait exit -> sprite-0 hit | 9,831-9,838 (9,681-9,688) | **10,032-10,046** | 9,906-9,913 | 9,906-9,913 |
| Band (hit -> `_kxy_done`) | 11,687 (to a C marker after it) | 11,681 | 11,681 | 11,681 |
| Window B: band end -> NMI | 7,178-7,184 | **7,182-7,188** | 7,183-7,189 | 7,182-7,189 |
| of which test work in window B | - | 56-61 (loop only) | 1,191-1,423 | 2,328-2,560 |
| Frame (NMI to NMI) | 29,779-29,783 | 29,778-29,783 | 29,778-29,783 | 29,779-29,782 |
| OAM DMA (`$4014` writes) per frame | only while main waits in `vsync()` | **1 every frame** | 1 | 1 |
| `vsync()` calls | every frame | **0** | 0 | 0 |
| Band-line `$2005` X write dots (fine X applies at once) | ~256-272 (not measured; from the 24-dot X..`v<-t` span) | 263-285 | 263-285 | 263-285 |
| Band-line row-select write (`v <- t`) dots | 259-296 (restore included) | 287-309 | 287-309 | 287-309 |
| Restore write dots (X / `v <- t`) | in the 259-296 above | 260-280 / 284-304 | same | same |
| Band pixels vs expected (end-of-run screenshot) | 0 | 0 | 0 | 0 |

Findings:

1. **Free CPU, idle: ~17.21k per frame** (window A 10.03k + window B 7.18k), about **200 cycles more** than with
   GBDK's runtime (17.01k): the NMI is ~200 cycles shorter (no constant-length padding). Window B is also really
   free now: with GBDK, `vsync()`'s own pre-wait work was inside its 7.2k. The band costs 9 cycles more than in
   Stage 0 because of the phase fix (point 5).
2. **OAM DMA, palette, VRAM buffer and scroll run every frame** with main never in `vsync()`: one `$4014` write
   per frame over 300 frames, PPU OAM follows the moving sprites frame by frame, the frame counter reaches the
   nametable through the transfer buffer, no frame lost (main-loop count = NMI count = frames stepped).
3. **Band stable:** sprite-0 hit on line 75 in every frame (poll jitter: hit seen at dots 24-44), 103 row-select
   writes per frame (102 + the restore), every `$2005` X write after dot 256 and every `v <- t` write at dots
   284-309 (hblank 257-320), constant band length; `tests/nes_smoke.mjs` also compares 6 screenshots spread
   over 300 frames with the expected picture: 0 wrong pixels.
4. **VRAM buffer cost:** 5 queued bytes (one stripe) add ~133 cycles to the NMI and ~230-270 main-loop cycles
   per byte through `set_vram_byte` (the BCD counter + 5 calls: 1,135-1,365). Moving 7 sprites in plain C costs
   ~1,140 cycles: metasprite code for the cars will need care (Stage 3 extras).
5. **Kernel phase fix (Stage 0 kernel was marginal).** The 3rd write of each line, `$2005` X, sets fine X at
   once; with the Stage 0 phase it fell at dots 254-276 on band lines and 239-259 in the restore sequence after
   line 177 (immediate loads, 5 cycles early). On the earliest hit-poll phase Mesen then shows pixels 254-255
   wrong on lines where fine X changes (13 pixels in one end-of-run screenshot), and a negative control
   (`kt_x[101]` = 49) showed the restore glitch on line 177. The Stage 0 single screenshot did not hit that phase,
   and the test pattern's `kt_x[101]` = 48 (fine X 0) hides the restore case. Fix in `src/nes/kernel.s`: 3 cycles
   more before the first line, restore padded to band-line timing (1 cycle earlier). After it every X write is
   at dots 260-285 and the negative control is clean. `tests/feasibility/kernel.s` is unchanged.
6. **OAM tearing risk:** DMA every frame means that once the game logic runs across window B + window A, the
   NMI can copy a half-updated shadow OAM. Options: update sprites only in one window, or double-buffer via
   `__shadow_OAM_base` (+256 bytes RAM, gate G1). Not decided here.
7. **Overrun hazard:** if window A overruns past line 75, the kernel misses the hit and polls `$2002` through the
   next vblank; a `$2002` read on the vblank-set cycle can swallow that NMI. The game loop will need a guard.

## Stage 3: prototype A (per-scanline X+Y hblank kernel road)

Measured 2026-12-03 on `roms/spike_a.nes` (`tests/spike_a/`, NOT the game ROM) in MesenCE-MCP NTSC, 2,650 frames
of trace playback (stream = day 1,989 + night 599 frames of `tests/data/road_trace_*.json.gz`, one trace frame per NES frame).
Reproduce:

```powershell
.\tests\spike_a\spike_a.ps1                                   # gen (tools/spike_a_layout.py gen) + build + checks
node tests/spike_a/measure_a.mjs probe 2650                   # -> tests/data/spike_a_probe.json
node tests/spike_a/measure_a.mjs shots 10,300,500,900,1300,1700,2050,2300,2501
node tests/spike_a/measure_a.mjs seq 430:12                   # 12 consecutive FREE-RUNNING frames, road moving
python -I tests/spike_a/compare_shots.py                      # -> tests/data/spike_a_shots.json, shots/spike_a/cmp_f*.png
python -I tools/spike_a_layout.py stats|compare|jitter --traces day,night   # host layout, CHR, all-frame compare
```

**Design (derived from the model, not chosen by eye).** One nametable pixel row per Atari beam line (13 horizon + 102
road), holding that line's linear source span (all window starts seen in the traces + 2 px), row-aligned and
resampled 1.5x with the D15 rule. Per line the window start in row coordinates is `a0 = D_k - p_k` (road pair k,
`p_k` from `road_accumulate`; `pix0 + p_k` is constant per line on every traced frame, D_k = 141 for all pairs) or
`4*($0A0F-$63) - $07 + 9` (horizon); scroll X = `(3*a0 >> 1) - 2` from 3 page-aligned 256-byte tables. Markings:
each road line 97-184 shows exactly one centre-line pixel (step `(L-97)/2`, x = 37+s; checked on all frames), so a
second "marking on" row sits at Y+128 (same second `$2006` byte) and the kernel picks it per line from a 16x44 ROM
table `VAR[phase]` via a ZP pointer set on odd frames. The kernel is unrolled (115 lines, no branches, 114/114/113
cycles) and does the table lookups itself in the line's dead time, so no per-line RAM tables exist: RAM = jk[51] +
jh + vp(2) + 2 temps = 56 B (Stage 2 tables: 306 B). Top (0-62) and bottom (178-239) regions render through BG table
`$1000`, where the road tile indices are blank, so road rows scrolled into view there show nothing (2 extra `$2000`
writes in hblank). `road_geometry $AF85` and `road_accumulate $B1E6` run as carried-over 6502 (`atari_road.s`,
Atari ZP `$78-$E5` at its own addresses) on the traced inputs; a per-frame checksum of the model's `$7C` + 51 pair
bytes is checked in the ROM (8-bit additive, every even frame). Frame loop: NMI -> window A (idle) -> kernel ->
window B: the frame's road logic (as on the Atari: logic after the band); its palette shadow is then uploaded by
the next NMI, before the band that shows it (running it in window A would show every palette change one frame late).

| metric | prototype A (measured unless marked) |
|---|---|
| band (hit -> done), 115 lines incl. horizon | **13,160** constant (Stage 2, 102 lines: 11,681; +1,479 for the 13 horizon lines) |
| NMI | 844-849 (+~29 entry/rti) |
| free: window A (NMI exit -> hit) + window B (band end -> NMI) | 8,559-8,566 + 7,181-7,189 = **15,740** (Stage 2: 17,210) |
| even-frame road work, Atari code carried over (geometry + accumulate) | 4,944-5,203 (already part of the Atari's ~12.5k) |
| even-frame NES-only road work: jk build (replaces `$B5F9`) + horizon a0 | **573 + 8-69 = 642 peak** |
| odd-frame NES-only road work: marking pointer (replaces the 47-step bitmap loop) + horizon a0 | 62-67 + 8-69 |
| peak even frame, everything road (band + Atari road code + NES extras), all 1,326 even frames | 13,160 + 5,203 + 642; whole test logic incl. stream reading 5,650-6,066 in window B (ends by line 238; >= 325 left before the NMI) |
| margin vs FEASIBILITY ~4.5k | 15,740 - 12,500 - 642 = **~2.6k** (A uses ~2.1k of it: 1,479 band + 642 extras); not credited: the Atari's own `$B5F9`/`$B412` cost inside the 12.5k (not measured) |
| VRAM bytes per frame (road, horizon, markings) | **0** (palette changes go through the NMI's fixed 32-byte upload) |
| CHR tiles (road + horizon), displayed | **49** (55 in the whole nametable, indices 0-54 of table `$0000`); 104 if all three horizon terrains (plains/snow/fog) stay loaded. Table `$0000`: 201 free (dashboard estimate 110-120, `shots/resample/report_*.json`: fits). Table `$1000` must be blank at 0-54 (top/bottom trick), so font + sprite tiles + hit tiles share its 201 slots; a dashboard drawn in the bottom region would also come from `$1000` (or needs a third `$2000` write at line ~210) |
| nametable | **512 px wide = VERTICAL mirroring** (road rows need 445 px, horizon 316); 203 of 240 rows + 16 label rows |
| RAM | 56 B renderer (+ 110 B Atari ZP work area, game state) |
| ROM | kernel 4,806 B unrolled + jk build ~0.4 KB + tables 1.8 KB (TX/TC/TN 768, VAR 1,024) |
| kernel timing (2,650 frames) | hit line 62 dot 24-43; 116 X writes per frame at dots 263-284; v<-t 275-296; `$2000` 288-312 |
| live table build vs model | 0 checksum errors in 2,650 frames (8-bit sum of `$7C` + 51 pairs); jk[51]/jh read back == model on the 9 held screenshots |
| pixels vs model (host, all 2,590 frames, x 2-253, lines 63-177 = 28,980 px) | mean **337/frame** (1.2 %): half-pixel rounding 186 (only lines with odd a0, 0 on even), palette 152; max 1,737 (night, dusk sky ramp) |
| Mesen screenshot vs host emulation of the kernel | **0 px** on 21 screenshots (9 held, 12 free-running consecutive 429-440 with the road moving; whole 256 px, palette included) |

Findings:

1. **Mirroring is a G2 item:** the kernel needs two nametables side by side (vertical mirroring; the spike patches
   its own header, `build.ps1` and `roms/road_race.nes` stay single-screen). Rows: 203 used + labels; the real
   message line + dashboard (~40 rows, packable into 32 using both 256-px halves) would leave ~5 rows: it fits, just.
   Exact half pixels (two parity variants per row) would need ~2 x 203 rows, i.e. four-screen nametables; that
   mapper 30 offers four-screen (with 32 KB CHR-RAM) is from memory, UNVERIFIED, and the tile count of that
   layout was NOT measured: not built.
2. **Half pixels:** 49 % of line-frames have an odd a0. Floor rounding puts an edge 0 px (78 %) or +1 px (22 %)
   from the ideal 1.5x render, never more; moving edges then step 2/1 where the ideal steps 1/2 (155k of 500k
   edge moves in the traces): a 1-px temporal wobble that does not accumulate. Free-running sequence
   `shots/spike_a/f429-f440.png` (road moving, rounding class 279-289 px/frame): visibility is for the user's eye.
3. **Palette class** (G3, not a kernel limit): one backdrop (sky) so the dusk COLBK ramp on beam 73-81 is lost
   (worst frames); the 7 band colours are approximated by 3 road palettes on fixed attribute zones (beam 83-112 /
   113-160 / 161-184, best split over the traces), zone colour = majority per frame.
4. **No tearing possible:** the per-line inputs (jk, jh, vp) are written by window-B code and read by the kernel on
   the same CPU, so a band can never show a half-built table (logic ended by line 238, before the NMI). No double
   buffer needed (0 B). Rules for the real loop: accumulate + jk build must not be split by the kernel call, and
   palette writes must land before the NMI that precedes the band using them (the B part of the split logic run).
5. **Sprites:** the kernel leaves no CPU during lines 63-177, so no mid-band OAM rewrites: all objects come from one
   OAM per frame (64 sprites, 8 per line). Up to 3 objects/line = 9 sprites at 1.5x (spec 7e); 8 if the roadside
   object is narrow (SIZEM `$00`, 12 px). Options for the 9th: per-frame OAM order cycling (flicker at 30 Hz on those
   lines) or a fixed priority (drop/clip the roadside object); not chosen. Sprite 0 is reserved for the hit (line 62).
6. **Not covered by the prototype:** city approach (horizon LMS drifts, window starts -218..-8, span 378 px > 341:
   more rows or a different horizon scheme), skyline rows, traffic/player sprites, the Atari's dl_build/markings
   cost credit, real hardware timing (Mesen only; X writes keep >= 7 dots after dot 256).

## Stage 3: prototype A flicker fixes

2026-12-03, user report: (1) the upper quarter of the road edges/stripes flickers, worst at night; (2) the edge colour
flickers between two reds. Both have one cause: **the zone band-colour vote** (`frame_palette`, majority of band pixels
per fixed attribute zone `[7,0] [1,2,3] [4,5]`). Evidence (scratch scripts `build/scratch/spike_a_flicker/`):

- **Geometry is not it (H2a-c rejected).** Shape-only (palette removed) port-only pixel toggles: top quarter 0.31 px/frame
  day, 0.03 night (all trace frames); Atari-ideal vs NES toggles 2.6 vs 2.3 (day). Cylindrical wrap and half pixels give a
  static offset that does not alternate.
- **The original alternates bands too, in thin strips.** Live Altirra capture `night` frames 0-71 (port 6810, `zg`
  identical to the stored trace on 72/72 frames): `$09` alternates `$8C/$CC` every 2 frames (frames 10-35), so band
  boundaries jump ~5 lines back and forth at 15 Hz; e.g. beam 103-106 alternate `$02`/`$04`. Measured on the Altirra
  screenshots (beam 83-184): 2.4 top lines/frame change band colour (12.7 whole road), largest contiguous run 12 lines.
- **The port turned that into whole-zone blinks.** The vote sits near 50/50 and flips with every band update; the
  zone (30-48 lines) changes colour. Mesen free-running, same frames: top 4.9 lines/frame, runs mean 25 / max 48 lines.
  At night zone 0 flips `$0F`/`$2D`, and `$0F` (Atari band `$02`/`$03`) equals the `$0F` ground and road: **the top-quarter
  edges vanish every other band update** (`shots/spike_a_flicker/sheet_night_10-17.png`). By day zones flip `$07`/`$06`
  (top) and `$06`/`$17` (bottom; Atari `$34`->`$06` vs `$36`->`$17`, the map also changes hue). All traces: blinks of
  >= 12 lines 15.1/s day, 14.1/s night.
- **Fix (`tools/spike_a_layout.py` `ZoneColours`, used by `compare` and `spike_a_gen.generate`):** zone colour = the band
  colour of one reference line (beam 102 / 137 / 172, min. colour error over day+night), taken only after it has been
  wanted for 5 frames (3 band updates), and a contrast rule: a band colour that maps onto the ground/road NES colour while
  the Atari colours differ uses `$2D` instead of `$0F`. Old rule: `--rule majority`; no contrast: `--no-contrast`.
- **After:** Mesen night 2-65: 0 band-colour changes (before 4.9 top lines/frame); day 380-443: unchanged legit slides
  (4 changes, 0 blinks, before and after). All traces: >= 12-line blinks 0.51/s day, 0.10/s night. Mesen == host render
  0 px on all 256 sequence shots (before and after). Palette-class mismatch vs the model 152 -> 177 px/frame (lag + contrast).
- **Cost:** spike kernel, CHR (49), RAM (56 B), rows, CPU unchanged (only the stream content changed: 15,147 -> 13,275 B).
  The real game must compute the rule at runtime from `$F5-$FB`/`$C1,X`: 3 band lookups + a persistence counter on odd
  frames, estimated ~0.2-0.3k cycles + 6 B RAM (not built). The pixel vote was not portable anyway.
- **G3 choices left to the user:** (a) contrast rule on (night top band `$2D`, brighter than the Atari's near-black `$02`
  but visible) vs off (`$0F`, edges invisible on the top quarter at night); (b) the filter drops the original's thin
  15 Hz band strobe instead of copying it at zone size; (c) finer colour steps need attribute rewrites per 16-line area
  (host estimate: 8 area changes/s day with persistence, 16-32 attribute bytes each; not built).

## Stage 3: prototype B (tile-based road, no per-line kernel)

Measured 2026-12-03, MesenCE-MCP (port 9101), NTSC. ROM `roms/spike_b.nes` (NOT the game: replays the recorded
`day` 1,990 + `night` 600 trace frames in a loop). Reproduce:

```powershell
python -I tools/spike_b_road.py extract (Get-ChildItem tests/data/road_trace_*.json.gz).FullName
python -I tools/spike_b_road.py shapes                  # full shape space from the validated model
python -I tools/spike_b_gen.py --n 128                  # codebook + tests/spike_b/gen/*.c (ROM data)
.\tests\spike_b\spike_b.ps1                             # roms/spike_b.nes
node tests/spike_b/measure.mjs                          # -> tests/data/spike_b_measure.json, shots/spike_b/
python -I tools/spike_b_compare.py                      # -> tests/data/spike_b_compare.json, shots/spike_b/cmp_*.png
python -I tools/spike_b_fullspace.py --phases 0,4,8,12  # -> tests/data/spike_b_fullspace.json
```

**How many road states / tiles (exact).** The road is fully determined by the 51 pair positions p_k + the marking
phase. p_k = p_0 + rel_k, where rel_k depends only on (`$5E`, `$60`): **367 distinct shapes** over all 36,864 codes;
p_0 (`$7C`, steering/view) moves the whole road while it stays in the shape's valid range (75-144 values; outside it
the Atari window wraps or the LMS-hi step breaks the picture). Every normal-driving trace frame (4,178) matched
`shape + p_0` exactly (city skyline frames not covered). Exact states: **41,248** (shape x p_0), **659,968** with the 16
marking phases. One state as a road nametable = 13 x 32 = **416 bytes** (all states stored whole: ~17 MB); a full band
rewrite is ~4x what one vblank carried here. Exact unique 8x8 tiles (NES classes ground/line/road): traces 1,850 (X = 0
layout), full space **>= 3,642** (4 of 16 phases rendered); with a global X scroll for p_0 (512-px nametable) 2,437
without / 4,378 with markings over all 734 shape images. A frame needs 54-63 distinct tiles, but streaming exact tiles
from a 128-slot CHR cache needs p95 38 new tiles = 608 CHR bytes + 64 nametable bytes per frame: **exact is impossible**.

**Built: best approximation.** Road at X scroll 0 with p_0 baked into the nametable (a global-scroll road would need a
second split ~102 lines after the first = ~11.6k busy cycles on mapper 30). 128 road tiles = weighted k-medoids
codebook of the exact tiles of the 6 normal traces (budget: 256 - dashboard 110-120 in the same pattern table). Per tile
row (13) the key (p of its 4 pairs + its marking bits) selects a row pattern; the live path (6502 asm,
`tests/spike_b/road.s`) looks the key up and writes only the union of the old/new feature-slot spans (left edge, centre,
right edge, boundary moves; exact for all 390,831 pattern pairs) through an own NMI stripe drain (30 cycles per stripe
+ 8 per byte). VRAM cost cap 1,300 cycles/frame; rows over the cap or over the CPU guard (changed rows per frame) wait
one frame (round robin). Horizon: exact, two parity copies in a 512-px strip (vertical mirroring), one split.
Measured = this implementation; the live path covers p_k + phase -> stripes only (palette set, band groups and horizon
scroll come precomputed through the replay, ~0.3k for the palette staging measured separately).

| | prototype B (measured, full stream pass, 2,654 frames, guard 8 rows) |
|---|---|
| Splits | sprite-0 hit line 62 -> horizon (X write dots 263-283, v<-t 287-307); 13-line cycle-counted wait -> road + BG table 1 (X 261-281, v<-t 273-293, PPUCTRL 285-305). Busy: **1,570** |
| NMI (vector -> exit) | 831 idle - **2,035** max (ends by line 258; last `$2007` by line 258) |
| VRAM per frame | nametable **96 bytes** max (even 71, odd 96: markings + rows deferred from the even frame); attributes 0 (fixed palette groups) |
| Live path (p_k + phase -> stripes) | even frames mean **8,087**, max **17,932**; odd mean 11,786, max 17,737 |
| Per tile row | key check ~120 on every row; a changed row: lookup ~270, spans ~630, emit ~490 |
| CPU guard trade-off | none: max 21.8k, 15 % frames lost; 9 rows: 18.9k, 9 lost; **8 rows: 17.9k, 0 lost, rows deferred in 48 % of frames (4,230 rows, longest lag 1 frame)**. With game logic in the same window the guard must drop further (more lag) |
| Free per frame | 29,780 - NMI - split - live - palette staging (319): **~7.9k at peak**, ~17k mean |
| Pixels vs model (27 shots, 252 x 115 px) | tile quantisation mean 122 (max 307); colour mean 83 (max 1,478: dusk sky ramp; band colours on 3 attribute groups); not-yet-updated rows mean 22 (max 260, 16 motion shots; 0 on held frames) |
| Codebook error, full state space (164,992 images) | mean 199, p95 268, max 334 px/frame (in-sample traces: mean 117) |
| CHR | table 1: 128 road + 1 blank (127 left for dashboard); table 0: 3 + 48 font + 88 horizon (117 left for sprites) |
| ROM | file 256 KB (replay stream inside); switchable banks hold 116 KB; road data = **96 KB key/pattern tables (day+night keys only) + 2 KB CHR**. Full space: 177,564 row keys (4-byte entries alone ~710 KB): this lookup does not scale; a parametric runtime would be needed (not built). Main ROM default: 32 KB |
| RAM | 236 B BSS + ~50 B zero page + stripe list in the stack page (<= 168 B); no 306-B kernel tables |

Findings: (1) B's mandatory busy time is small (split 1.6k), its live path is not: markings are in the row key, so
every moving frame changes 8-13 tile rows. Not tried: markings outside the row key, skipping rows the VRAM cap rolls
back, one-byte slot compare. (2) Timing: stripes must be queued before the NMI, so the live path and the geometry +
accumulate code that produce p_k must finish between line 75 and line 241 of the frame before, or the road is a frame
late. (3) Peak VRAM fills the NTSC vblank (NMI ends at line 258); extended blanking of the empty top lines (~3.2k more
cycles) is an option, not built. (4) Half pixels are baked into the tiles: no scroll jitter; the codebook drops or moves
marking pixels in curves (red in `shots/spike_b/cmp_*.png`). (5) Sprites: OAM cannot be rewritten mid-frame; the
9-sprite worst case needs OAM order cycling (flicker) or a priority/drop rule; not built.
## Stage 3: prototype A centre-line stripes

2026-12-04, user report: the centre-line dashes look jagged, mainly on a straight road. Scratch scripts
`build/scratch/spike_a_stripes/` (host kernel emulation; Mesen free-running == emulation, 0 edge px on 42 shots).

- **Cause (b)+(c), not the original.** On a straight road the Atari dash is a perfectly vertical 1-px column: visible
  pixel `k = am - a0` is constant on all marked lines (k = 82 in the home position; 1,185 of 1,271 straight frames in
  day/night/snow/city), `am = 37 + s - rmin` = the dash's row index (+1 every 2 lines). The marking-on rows drew it with
  the natural 1.5x width of `am` (1,1,2,2,... NES px), so the straight 1-px stripe got a 1-px width bump every 2 lines
  (b); with k odd the floor scroll rounding on odd-a0 lines also moves its left edge by 1 px every 2 lines (c).
  Day+night, 108,602 dash line-frames: left edge exact 83 % / +1 17 %; width wrong 48 %; line-to-line steps that the
  ideal does not have: 29,999 of 90,152.
- **Fix (data only): `MARK_W = 1`** in `tools/spike_a_layout.py` (marking-on rows draw the dash 1 NES px wide).
  Straight road, k even: a straight 1-px stripe == ideal. Spurious steps 29,999 -> 19,316; left edge unchanged; width
  error now only on k-odd lines (ideal 2 px). Cost: kernel, cycles, RAM, rows, stream (13,275 B), VRAM unchanged;
  CHR 49 -> 48 displayed (55 -> 54 in the nametable); road edges identical. Old rows: `gen --mark-w 0`.
- **Residual = hardware (DEEP).** With k odd (car steered an odd number of Atari pixels off home) the stripe zigzags by
  1 px every 2 lines (before: a 1-px left-edge bump). Proof: for fixed rows and one global scroll table a straight
  stripe at every k needs a whole-pixel scale; at 1.5x one parity of k always keeps the 1-px step. Tried and rejected:
  ceil rounding on lines with even `am` (`--rounding mark`; free: table index a0+1 + rows stored 1 px right): dash left
  edge exact for both parities, but road-edge line-to-line step errors 148k -> 222k (curves). Real options: two parity
  variants per marked row (+88 rows, needs four-screen/other mapper; or kernel picks Y by a0 parity, +cycles), or
  sprites for the dash (no sprite budget per spec 7e).

## Stage 4: main ROM integration

Measured 2026-12-04 on the main ROM `roms/road_race.nes` (prototype A brought in; `tests/spike_a` unchanged and still
builds) in MesenCE-MCP NTSC, 2,547 stepped frames of a scripted pad (idle, throttle to top speed, steer left/right,
brake, 7 x SELECT+right to hour 8 = night, throttle at night). Reproduce:

```powershell
.\build.ps1 [-Gen]                 # -Gen: python -I tools/nes_road_gen.py gen -> src/nes/gen/*
node tests/nes_smoke.mjs           # -> tests/data/nes_stage4_probe.json, nes_stage4_states.json, shots/stage4/
```

**What runs.** No trace stream: each frame `_rd_frame` (`src/nes/road_live.s`) runs the Atari road logic on RAM state,
carried over line by line where it exists: `$A566` odd-frame toggle, `$A280` stick bits, `$A2F8` rng step, `$AADC-$AC74`
steer_input + view_scroll (horizon `$07`/`$0A0F`, view `$6D`), `$ACDD/$ACF7-$AD1F` curve_dist_step, `$AED2-$AF49` band
pointer + curve_step, `$AF4B` scene_colours, `$B1D9` band pointer -1, even frames `$AF85`/`$B1E6` geometry + accumulate
(`src/nes/atari_road.s`, from the spike; `$BB` now loaded from `($09)` as on the Atari), odd frames the `$B412` phase,
`$7B19` band ends + band colour base; horizon/road colours as the VBI/DLI take them. NES-only: jk build, marking pointer,
horizon a0, palette (Atari -> NES LUT), zone colours (reference line per zone + 5-frame hold + contrast rule). The
band at a zone's reference line is found from `$F5-$FB` by "walk X = 6 down while `$F5,X >= T`": T = 84 / 49 / 14 for
beam 102 / 137 / 172, fitted by `tools/nes_road_gen.py` and exact on all 4,178 frames of day, night, snow, fog, city,
steering against the DLI model. Placeholders (Stage 5): speed (A +1 / 4 frames to 70, B -1 / 2 frames, coast -1 / 16),
hour `$79` (SELECT+left/right), traffic speed `$76` = `$45`, no road objects, no off-road, no tunes, no city approach,
no dusk ramp. Start state = day trace frame 0. Band `$09` hi byte points at the NES copy of page `$1400`.

Frame loop (`src/main.c`): `rd_kernel` (window A idle -> hit on line 62 -> band 63-177) -> `rd_frame` -> `rd_wait`.
Even frames run past the NMI into window A (as the Atari's logic spans both windows; the palette is written before
geometry, so before the NMI); `rd_wait` is the overrun guard: if `sys_time` already moved since the logic started it
returns at once instead of losing a frame.

| metric (2,547 frames, 1,274 even / 1,273 odd) | Stage 4 |
|---|---|
| band (hit -> done), NMI, frame | 13,160 constant; 845-850; 29,778-29,783 |
| **logic, even frame** (NMI cycles excluded) | **7,031-7,393** (mean 7,257) |
| of which geometry + accumulate (Atari code) | 5,082-5,250 |
| jk build (NES, replaces `$B5F9`) | 573 |
| steering + view_scroll (Atari code) | 189-520 |
| curve step + scene colours + band ends + palette + zone colours | 941-1,119, of which the zone rule **468-618** (spike estimate was 0.2-0.3k) |
| logic, odd frame | 1,487-1,913 |
| logic end scanline | 191-250: 228 frames (even, peak) end after the NMI in window A; never later than line 250 |
| **free at peak** (rd_wait idle + kernel poll, minimum per frame) | **8,281** |
| VRAM bytes per frame | 0 (palette through the NMI's fixed upload) |
| kernel timing | hit line 62 (dot 24-43); 116 X writes per frame at dots 263-284; v<-t 275-296; `$2000` 288-312 |
| NMI per band / OAM DMA per frame / lost frames | 2,623 / 2,623; 1; 0 |
| model check (`tools/nes_road_gen.py check`, 38 frozen states) | 0 errors: jk/`$26`/`$28` vs geometry+accumulate (19 even states), band ends, base palette vs the DLI/VBI model, zone wanted colour vs `ZoneColours.band`, 38 screenshots vs a host emulation of the kernel: 0 px |
| ROM | 32,784 B; fixed bank 12,153 B used, 2,695 free below `_ROADTAB` + 1,530 after it; bank 0 3,936 used (12,448 free) |
| RAM | 1,138 B free (`$038E-$07FF`); ZP 57 B free; Atari work area `$78-$E5` + `$F5-$FB` at their own addresses |

Findings:

1. **Margin.** Free at peak 8,281 cycles/frame. The carried-over Atari code at peak is ~6.0k (geometry/accumulate
   5.25k, steering 0.52k, curve/scene/band ends/rng ~0.25k), so ~6.5k of the Atari's ~12.5k peak is not ported yet;
   **projected margin ~1.8k** (spike A: ~2.6k). The difference is NES-only work: ~1.4k at peak (jk 573, zone rule
   up to 618, palette conversion, pad, horizon) vs 642 in the spike (no zone rule, palette from the stream).
2. **Cheap win if needed:** the band ends `$09` change on odd frames only and odd frames have ~5.4k spare; zone colours
   + palette (~0.75k) could move to odd frames, but the 5-frame hold then counts differently (not done: the user
   confirmed the rule as is). The zone loop itself could also drop ~0.2k with unrolling.
3. Logic crossing the NMI is now the normal case on even frames; OAM double buffering (G1) becomes necessary once
   the logic writes sprites (cars) across that boundary.
4. Not credited, not measured: the Atari's own `$B5F9` dl_build and `$B412` 47-step marking loop inside its 12.5k.

## Stage 4: extras budget

Measured 2026-12-04 on `roms/spike_extras.nes` (`tests/spike_extras/`, NOT the game: no road kernel; `src/nes/crt0.s`
and `nmi.s` unchanged) in MesenCE-MCP NTSC (port 9101), 1,200 frames per mode. Each extra exists in C (`xc.c`) and
hand-written 6502 (`xa.s`) on the same inputs; outputs compared every frame: **0 mismatches** (OAM bytes, collision
hit/no-hit, stripe bytes, zone state) in all runs. Cycles = between two probe marks minus the 18-cycle mark
overhead; spans with an NMI inside are dropped. Reproduce:

```powershell
.\tests\spike_extras\spike_extras.ps1                  # gen (tools/spike_extras_gen.py) + build + checks
node tests/spike_extras/measure_x.mjs 0 1200           # 0 worst case, split dashboard; 1 whole dashboard per frame;
node tests/spike_extras/measure_x.mjs 3 1200           # 2 no stripes; 3 observed scene, no contact -> tests/data/spike_extras_mode<n>.json
python -I tools/spike_extras_needles.py                # needle shapes as tiles -> tests/data/spike_extras_needles.json
```

**Inputs (worst case by design, spec 7c/7e, from the listing).** Sprites 8x16, x by the D15 rule (256-entry table).
Scene max: player car (P0+P1, 13 lines `$AA-$B6`, 16 cc = 3 sprites), 7 traffic cars (one per band; the 2 nearest
double = 3 sprites, others 2; assumed <= 16 lines, Stage 5 to confirm), roadside object (17 rows copied at `$B397`, 16 cc
= 3 x 2 sprites), 2 horizon objects (3 sprites each): 11 objects, 31 sprites, x over the whole hpos range (clipping).
Observed (mode 3): 4 traffic cars (max in the 7 traces), all on screen: 8 objects, 25 sprites. Flicker policy cost
included (object order rotated per frame; slots linear from 1, unused slots hidden by an unrolled store run).
**Collisions = GTIA semantics in software**: the DLI latches `P1PL` (`$0F`: P1 = player outline vs P2/P3 = traffic;
P0/P1 rows are disjoint, checked) and `M0PL|M3PL` (`$10`, bit 0 = roadside missiles 0/3 vs P0 = player body), with
`HITCLR` at beam 79, so only the 13 player rows (beam 170-182) can collide. Asm: traffic rows via a precomputed
player-window table (31 offsets x 13 rows, 1 KB), missiles via per-frame masks of the P0 bits each missile bit
covers. Worst case: 2 double-width bands over all 13 rows + the roadside object on all 13 rows, no early exit.
**Dashboard** (`dash_digits $BA5A`, odd frames on the Atari): timer 5 + mph 3 nametable bytes, rolling odometer
4 tiles x 8 CHR bytes (plane 0), 2 needles x 6 tiles x 8 bytes (needles are P0/P1 shapes, 21 lines x 8 cc -> 12 x 24
px, rewritten in CHR-RAM), queued as stripes in the existing `$0100` transfer buffer (48 cycles/stripe + 8/byte in
the NMI); every item changes every frame (worst).

| extra | C (measured) | **asm (measured)** | runs where | frames |
|---|---|---|---|---|
| (a) OAM build, design max (11 objects / 31 sprites, clipping) | 14,959-18,681 | **2,794-3,464** | logic, before the NMI that DMAs it | every (see 1) |
| (a) OAM build, observed (8 objects / 25 sprites) | 15,808-15,850 | **2,158-2,565** | | |
| (c) collisions, contact worst (2 bands + roadside, 13 rows) | 6,179-8,666 | **1,059-1,968** | logic, any window | every |
| (c) collisions, nothing within 16 clocks (typical) | 291-363 | **134-145** | | |
| (b) dashboard stripes, odd: timer + mph + odometer + mph needle (12 stripes, 88 B) | 11,729 max | **2,004** | logic, before the NMI | odd |
| (b) NMI drain of that packet (NMI 2,086 vs 844 idle) | - | **+1,242**; last `$2007` at dot 6,067 of 6,820 (vblank ends), `PPUMASK` 6,250 | vblank | odd |
| (b) dashboard, even: rpm needle (6 stripes, 48 B) + NMI drain | 6,670 | **1,128 + 678** (NMI 1,522; last write 4,384) | | even |
| (b) whole dashboard in one frame (18 stripes, 136 B, 209 B buffer) | 18,320 | 3,082 + **1,862**: last `$2007` at 7,935 > 6,820 = **past vblank, does not fit** | | - |
| zone colours (reference band + hold + contrast) | 1,074-1,261 | **521-572** (main ROM: 468-618, already inside its margin) | logic, before the NMI | every |

Cost model (asm): OAM ~135 per object + ~37 per sprite (fast path; ~70 when clipped) + 4 per hidden slot;
traffic collision ~54 per double-width row; missiles ~35 per row + ~0.3k per frame for the masks.
**C is 4-7x slower** (OAM ~16k): all three extras must be asm (D8), not C.

Frame budget (peak frames, asm; Atari per-parity peaks from `tests/data/atari_profile_drive*.json`: logic + VBI + DLI
tail max **12,500 on even frames, 12,398 on odd**, t parity; the 12.5k is not one parity's cost):

| | even frame (road geometry) | odd frame (markings, objects, dashboard on the Atari) |
|---|---|---|
| margin before the extras | **~1.8k** (main ROM projection above, zone rule included); spike A said ~2.6k | ~1.8k + the odd-frame Atari work the NES does not run |
| Atari work the NES replaces, **static cycle counts from the listing, NOT measured** | `$B5F9` dl_build ~50/pair x 51 = **~2.5k** (jk build 573 already counted) | `$B412` markings ~48 x 47 = **~2.3k**; `$B593` P2/P3 shape copy ~32 x ~94 lines + bands = **~3.4k**; `dash_digits` PMG/char copies **~1.5k** |
| extras, design worst (all every frame, split dashboard) | OAM 3.46 + collisions 1.97 + rpm needle 1.81 = **7.2k: does not fit** (-5.4k; -2.9k with the credit) | OAM 3.46 + coll 1.97 + dashboard 2.00 + NMI 1.24 = **8.7k**: fits only with the credits (~+0.4k of ~9.1k) |
| extras, observed scene, no contact | OAM 2.57 + coll 0.15 + rpm needle 1.81 = 4.5k: -2.7k (-0.2k with credit) | 2.57 + 0.15 + 2.00 + 1.24 = 6.0k: fits with the credits |

Findings:

1. **Verdict: the extras do not fit "every frame" on the even (road) frame**, even at the observed scene; they fit
   with frame-parity scheduling, which follows the Atari: traffic projection (`$B07F`), car shapes (`$B593`), band
   ends (`$09`) and the dashboard all change on odd frames only. Proposed: **full OAM build + dashboard on odd frames**;
   on even frames only patch what moves every frame (player car x `$3F` from steering: 3 bytes, ~0.05k; which other
   objects move on even frames is Stage 5 RE) + collisions. Even frames then carry ~0.2k typical / ~2.0k at contact
   vs ~1.8k (+2.5k dl_build credit if it holds). Odd frames carry ~6-9k vs ~1.8k + ~7.2k credits.
2. **The credits decide it and are static estimates.** The Atari's even/odd work that the NES replaces (dl_build,
   markings, shape copies, PMG dashboard copies) adds up to ~2.5k / ~7.2k by instruction counts from the listing;
   measuring them (Altirra profile with those routines excluded) is the next check before committing to the plan.
3. **Vblank, not CPU, limits the dashboard.** Odd-frame packet (12 stripes) ends 570 dots before the pre-render line;
   the whole dashboard in one frame overruns vblank by ~1,100 dots. Options: (a) as measured, rpm needle on even
   frames (costs the even frame 1.8k); (b) **needles as sprites from fixed tiles**: both dials use the same 44 shapes,
   **87 distinct 8x8 cells (80 with H/V flip), <= 4 non-blank cells = 4 sprites per needle**
   (`tests/data/spike_extras_needles.json`), 0 VRAM and ~0.3k of OAM work, but 87 CHR tiles; (c) extended blanking of
   the sky lines above the message line (~28 lines, ~3.2k more VRAM time; needs a mid-frame scroll restore, not built);
   (d) needles on alternate odd frames (15 Hz each: skips needle steps, less faithful).
4. **Collisions are cheap unless cars touch** (134-145 typical, ~2k at full contact); an early exit on the first hit
   and a bounding-box reject keep the peak to contact frames. GTIA semantics reproduced in software (pixel-exact in
   colour clocks: P1 outline vs P2|P3, missiles 0/3 vs P0); the reading of the semantics is from the listing, not yet
   checked against an Atari capture.
5. **Zone colours** measured 521-572 in asm (the 0.2-0.3k estimate was low; the main ROM measures 468-618 and already
   counts it). Moving it to odd frames saves ~0.5k on even frames (finding 2 of the integration section).
6. **OAM timing:** the OAM must be complete before the NMI that DMAs it, or the sprites show half-updated or lag the
   road by a frame. Building it on odd frames, whose logic ends before the NMI today (only even frames cross it), avoids
   the 256-B double buffer; if the full odd logic later crosses the NMI too, the OAM build goes first in it or a
   double buffer is needed (G1).
7. Not covered: real traffic shapes/heights (dummy all-non-zero rows here), objects on even frames (Stage 5), sound,
   the real CHR layout (G4/G5), real hardware.

## Stage 4: Atari odd/even credits (measured)

Measured 2026-12-04 live in Altirra (NTSC, the original XEX, real play with the `atari_road_trace.py` autopilot, no
pokes during traced frames except the scenario setups): **3,160 consecutive driving frames** in 4 runs, `traffic` (day
leg, lane changes into traffic, 0-78 raw speed, 1,200), `night` (hour 7, brake to a stop and restart, 600), `city`
(distance poked to the CITY LIMITS and to 2.0 miles, through the arrival tune, 600), `city_skyline` (poked to
135.0 miles, untraced autopilot until the skyline grows, then 760 traced). For every frame the whole logic run
(`$A272` -> first `$A26E` poll) is rebuilt from the CPU history (snapshots at 8 breakpoints stitched on the machine
cycle; 0 gaps, 0 incomplete frames) and each instruction's **DMA-free** cost (`ucycle`, comparable with the NES) is
charged to its PC range, or to the innermost JSR site's range (so `sub_9227` called from the shape copy counts as shape
copy). Reproduce (each run 10-20 min; one at a time):

```powershell
python tools/atari_credits.py --scenario traffic --out tests/data/re_credits_traffic.json     # night, city, city_skyline likewise
python tools/atari_credits.py --report tests/data/re_credits_*.json                           # tables + NES projection
```

**Parity (measured, corrects the extras table above).** "Even" = the frame that runs `road_dl_build $B5F9` (NES even
frame: geometry + accumulate). `dash_digits $BA5A` runs on **that same frame** (`$B7D0 BIT $2F / BMI frame_end`, the
same test as `$B5EF BPL road_dl_build`), not with the markings and shape copy: the static table put the dashboard
credit on the wrong parity. On odd frames the Atari also runs a full pass of `road_geometry` (`$AF85-$B07E`, 2.2-2.5k)
feeding the road-object projection `$B07F-$B170`; the NES runs geometry on even frames only, so both are odd-frame
Stage 5 work, not "free".

| credit (Atari work the NES never runs) | static estimate | **measured min / mean / max** | frame |
|---|---|---|---|
| `$B42B-$B507` markings: 47-step bitmap loop + fixed pixels (NES: pointer `vp`, in its odd 1,913) | ~2.3k | **2,627 / 2,636 / 2,650** | odd |
| (`$B412-$B42A` markings phase: carried over, NOT a credit) | - | 30 / 31 / 38 | odd |
| `$B55B-$B5EE` P2/P3 shape copy (+ `sub_9227`); constant: copies every line whether a car is there or not | ~3.4k | **3,201 / 3,205 / 3,236** | odd |
| `$B5F9-$B7CC` dl_build (NES: jk build 573, already counted) | ~2.5k | **2,257 / 2,257 / 2,259** | even |
| `$B1EA-$B1FA` accumulate's DL/HSCROL stores | - | 23 | even |
| `$7AF8` skyline_rows (both frames; 15 outside the skyline growth; NES skyline option A has its own cost) | - | 15 / 40 / **147** | both |
| `dash_digits` credit: timer 78, odometer glyph copies 573-596, needle shape pointer 18 + copy 502-518 (21 x 2 B), mph digits 58-66 | ~1.5k (as odd) | **1,229 / 1,238 / 1,262** | **even** |
| (`dash_digits` needle steps `$BB21-$BB4D`, `$BB5C-$BBA9` + tail: NOT a credit, NES must step the needles) | - | 71 / 78 / 131 | even |
| **sum of credits per frame** | 2.5k even / 7.2k odd | **even 3,524-3,679; odd 5,843-5,993** | |

Context, Atari per frame (all runs; logic = `$A272` to the wait, interrupts excluded):

| | even frame | odd frame |
|---|---|---|
| logic min / mean / max | 10,654 / 11,405 / **11,955** | 10,623 / 11,114 / **11,865** |
| VBI (inside the logic window) + DLI tail | 456-512 + 182 | 456-510 + 182 |
| already carried over to the NES (Atari cost) | 5,801-6,621 (geometry 2.1-2.35k, accumulate 3.0-3.3k, steer/view, curve, band tables) | 816-1,165 (steer/view, curve, band tables, markings phase) |
| credits | 3,524-3,679 | 5,843-5,993 |
| **still to port** (logic - carried over - credits) | 1,181-2,299 (mean 1,881) | 3,892-4,930 (mean 4,306): odd geometry pass 2.2-2.5k + object projection 0.54-1.10k + rest |
| still to port + VBI + DLI tail | **1,849-2,938** (mean 2,547) | **4,561-5,603** (mean 4,972) |
| biggest "rest" items (mean/max) | `roadside_pick` 416/817, `drive_frame` 123/195, city skyline `$A9D7` 85/206, `$B508` block 100/141, overrev 67/123 | `drive_frame`, `$A9D7` 85/214, `$B508` block, police alongside 10/217, overrev, fuel, car_x |
| arrival tune frames (212, neither parity) | logic 874-2,241 (dash_digits every other frame) | |

**Revised extras verdict** (NES numbers from the two sections above; Atari work still to port taken at the Atari's
own cycle cost, i.e. carried over as asm per D8; D21 needles at 15 Hz = the odd stripe packet is timer + mph +
odometer + **one** needle, as measured: 2,004 + 1,242 NMI drain; peaks added as if they coincide):

| | even frame | odd frame |
|---|---|---|
| free now (main ROM, at peak) | 8,281 | ~13,760 (= 8,281 + 7,393 - 1,913) |
| Atari still to port + VBI + DLI tail, peak (mean) | 2,938 (2,547) | 5,603 (4,972) |
| extras, design worst | collisions 1,968 + player x patch ~50 = 2,018 | OAM 3,464 + dashboard 2,004 + NMI drain 1,242 = 6,710 |
| **left, worst** | **+3.3k** (mean +3.7k) | **+1.4k** (mean +2.1k) |
| extras, observed scene | 145 + 50 = 195 -> **+5.1k** | OAM 2,565 + 2,004 + 1,242 = 5,811 -> **+2.3k** |

Findings:

1. **The plan fits on CPU, both parities, with ~1.4k (odd) and ~3.3k (even) left at the design worst case.** The
   measured odd credits are lower than the static count (5.85-5.99k vs ~7.2k: the dashboard ~1.2k is on the even
   frame) but the direct budget does not need them as "credits": the margins above come from measured Atari work still
   to port, not from the earlier 1.8k projection. Even frames are the comfortable side now.
2. **Static estimates vs live:** markings loop +14 % (2.64k vs 2.3k), shape copy -6 % (3.21k vs 3.4k), dl_build -10 %
   (2.26k vs 2.5k), dashboard credit -18 % (1.24k vs 1.5k) and on the other parity. All four are flat (spread < 3 %)
   across day/night/traffic/city: they do not depend on the scene (the shape copy writes every line, cars or not).
3. **Odd-frame NMI deadline is the real risk, not CPU.** Odd logic grows from 1.9k to ~12-14k with everything ported, so it crosses the NMI
   like the even logic does. Before the NMI there are only ~7.1k cycles (band end ~line 178 to the NMI at 241,
   estimate). An OAM built in the same odd frame needs, in order, NES odd logic (1.9k) + odd geometry pass (2.5k) +
   object projection (1.1k) + OAM (3.5k) = **~8.9k worst / ~7.4k at the means: past the NMI**. So either the 256-B OAM
   double buffer (G1; RAM has 1,138 B free) is needed, or sprites lag the projection by a frame. The dashboard packet
   built after the NMI is drained by the next (even-frame) NMI instead: that moves 1,242 to the even frame (+2.1k left
   there instead of +3.3k). Decide with Stage 5 ordering.
4. **Not free on odd frames:** the Atari's odd geometry pass (2.2-2.5k) exists only to feed the object projection
   (0.54-1.10k). Reusing the even frame's segment slopes for the projection (if the projection only needs them) would
   save ~2.3k on odd frames; Stage 5 RE to check, because `$5E/$60/$6D` change every frame.
5. Caveats: still-to-port is costed at the Atari's cycles (C would be 4-7x, see the extras section); the 2A03 has no
   decimal mode, so the BCD code in that set (timer, clock, odometer, fuel) gets dearer when rewritten; the city skyline
   NES code (D20 option A) and sound are not in the extras; the odd window ~7.1k is from the band geometry, not
   probed. Not covered live: police stop, gas station, snow/fog legs (their routines appear in the "rest" only when
   triggered: police alongside up to 217 seen).

## Stage 4: dashboard + L1 (as built)

Measured 2026-12-04 on `roms/road_race.nes` (layout L1, D24 rule B, D25 dashboard on line 179) in MesenCE-MCP NTSC,
3,031 stepped frames of the scripted pad (the Stage 4 drive + 9 x SELECT+down to low fuel, radar on/off, 3 message
lines). Reproduce:

```powershell
python -I tools/dash_g4.py --runtime     # dashboard update units + sprites, checked vs the Atari renderer
.\build.ps1 -Gen                        # nes_road_gen.py gen (L1 nametables/CHR, kernel head/tail, gen/dash_gen.s)
                                        #   + tools/nes_layout_check.py (must PASS)
node tests/nes_smoke.mjs                # -> tests/data/nes_stage4_probe.json, nes_stage4_dash.json, shots/stage4/
```

**What runs.** Every frame (`src/nes/dash.s _ds_every`, carried over from the listing, BCD rewritten without decimal
mode): overrev check `$A8CA` (rpm-box blink), `$A8FB` rpm target `$BB22` + rpm digits, fuel burn `$A929`, low-fuel
glyphs `$A95F`, radar light `$A97D`, timer `$A9C1` (`sub_844D`), distance `$AA04-$AA55` (gas sign / arrival / city
parts: Stage 5), fuel bar + radar light as 8x16 sprites, message colour (COLPF0 = frame counter). On the dashboard
frame (one switch, `DS_PARITY` in `dash.s`: **odd = the markings frame**, chosen for the budget below; the Atari runs
`dash_digits` on the even/geometry frame): `$BA5A-$BBF8` timer digits, odometer strip offsets, rpm needle step,
mph needle step (short way), mph digits, then one queue build: 39 generated update units (`gen/dash_gen.s`, bank 0;
one bitplane of one dynamic cell each: needle cells as deduplicated rows per position, digits/odometer as base ^ per-
char tables; `tools/dash_g4.py --runtime` checks every unit on every single-variable state and on 41 random
combinations of all variables against the Atari renderer: 3,116 cell planes, 0 differ), needle units of one needle
per build (D21: each needle redrawn every 4 frames, positions still step at 30 Hz), then up to 8 message stripes.
Queue: 24 stripes x 10 B at `$0600`; a build starts only on an empty queue and publishes its end offset last, so a
build that ends after the NMI is drained by the following NMI. The NMI drains at most 12 stripes (`_ds_drain`,
~102 cycles per stripe). Placeholders (Stage 5): rpm byte `$AC` and gear `$1F` from the speed, trigger = A, message
line (SELECT+up; start "START" ENGINE), SELECT+down fuel -4, SELECT+B radar, `$19` cleared at 0 mph.

| metric (3,031 frames, 1,515 even / 1,516 odd) | Stage 4 road only | **L1 + dashboard** |
|---|---|---|
| kernel (hit -> done) | 13,160 | **13,540** constant (+269 head: hit 3 lines earlier; +111 tail: dashboard palette) |
| hit line / dots | 62 / 24-43 | **59** / 240-259 (x 232) |
| rendering off / on (dots) | - | line 59 off 263-282, line 60 on 276-295; line 177 off 288-307, line 178 on 280-299 |
| logic, even frame | 7,031-7,393 | **7,413-8,131** (mean 7,797): + `_ds_every` 331-684 |
| logic, odd frame | 1,487-1,913 | **2,876-7,151** (mean 4,077): + `_ds_every` + dashboard frame 997-4,065 |
| dashboard frame (`_ds_dash`: values + build) | - | 997 (nothing dirty) .. 4,065 (17 stripes: needle + digits + 8 message stripes) |
| NMI | 845-850 | 870 idle (+ the drain call), **up to 2,084 with 12 stripes** (+1,214) |
| NMI end | - | scanline 248-259 (vblank ends at 261: ~2 lines left at 12 stripes) |
| stripes per NMI / per build | - | 0-12 / 0-17 (queue limit 24); 0 builds skipped |
| **free at peak** (rd_wait idle + kernel poll, minimum per frame) | 8,281 | **6,899** (-1.38k: window A -341, kernel +380, `_ds_every` up to 684) |
| logic end scanline / overruns | 191-250 / 228 of 2,547 | 204-260 / 238 of 3,031 (odd frames up to 7.15k now cross the NMI by a little; their packet goes to the next NMI) |
| VRAM per dashboard frame | 0 | typical 3-7 stripes (24-56 B), worst built 17 (136 B) over 2 NMIs; a new message 48 stripes (384 B) over 6 builds |
| ROM | 32,784 B | 32,784 B; fixed bank 886 B free below `_ROADTAB` + 1,530 after it; **bank 0 14,554 B (1,830 free)** |
| RAM | 1,138 B free | 530 B free below `$0600` (+16 at `$06F0`); queue `$0600-$06EF`; ZP 43 free |

The other parity (`DS_PARITY = $00`, the Atari's frame) measured on the same script: even logic **8,415-13,098**
(mean 9,525), odd 1,878-2,545, even frames ending in window A up to line 40 (hit at 59). Odd was kept.

Checks (`tests/nes_smoke.mjs`, ALL PASS): 4 mid-frame `$2001` writes per frame, all in hblank; PPU palette at the
line-179 resume = dashboard palettes and at line 63 = the band shadow with `$3F0B` restored, every frame; message
colour = `a2n[frame_ctr >> 1]` every frame (52 NES colours seen); 1,516 needle updates = the `$BB21`/`$BB5C` rules
(0 differ), needles drawn every 4 logic frames, rpm-box blink only in frame-bit-1-clear frames; dashboard values of
54 frozen states = the spec 5j formulas (JS model); screenshots: lines 179-210 = the Atari dashboard renderer on the
NES values (54 captures, 0 px), message line = its tiles, lines 0-62 sky except the hit pixel, road lines 63-177 =
kernel emulation (0 px).

Findings:

1. **CPU.** Against the credits section's projection (left worst: even +3.3k, odd +1.4k with dashboard 2.0k + NMI
   1.24k on odd): even loses ~1.4k (window A 0.34k, kernel 0.38k, `_ds_every` 0.68k) -> **~+1.9k**; odd loses the
   same plus the dashboard peak over the budgeted 2.0k (4.07k when a message rewrite and a needle redraw coincide)
   -> **~-2.0k worst** (a typical dashboard frame of ~1-1.5k instead: ~+0.5k). Knobs if Stage 5 needs them: message stripes per
   build (8 -> 4, -0.6k), queue limit per build (24 -> 12: needle + digits still fit, ~-1.5k at peak), `_ds_every`
   parts that the Atari runs only every 32 frames (timer/fuel are already gated).
2. **Vblank** is the tight side of the dashboard: 12 stripes end at scanline 259 of 261. Keep the cap at 12.
3. **Line 178 streak:** the palette hack shows the colours written to `$3F05-$3F0F` across ~x 0-200 of line 178
   (one line, every frame). Alternatives: accept, or a second blank line (dashboard one more line down).
4. Even overruns are unchanged (~8 %); the window-A deadline moved 3 lines earlier (hit 59): no frame came near it.
5. Not covered: real hardware (mid-frame rendering off/on and OAM corruption; Mesen-only dot timing), the real rpm and
   gear (placeholders), ENGINE BLOWN / OUT OF GAS consequences, the message selection rules (`msg_select $BEEA`).

## Stage 4: M1 dashboard (D26, as built)

Measured 2026-12-04 on `roms/road_race.nes` with the D26 dashboard (M1 square pixels, the user's layout,
`docs/DASHBOARD_SQUARE.md` "As built in the main ROM") in MesenCE-MCP NTSC, `node tests/nes_smoke.mjs` (ALL PASS),
3,023 stepped frames (1,512 even / 1,511 odd). The script now presses SELECT+down 7 times (fuel 33 -> 5, so the
red marker is captured; it was 9 presses, which wrapped back to full), so it is 8 frames shorter than the D24 run.

```powershell
python -I tools/dash_relayout.py --runtime       # assets/nes/dashboard/M1_user/ (574 states x 128 cells, 0 differ)
.\build.ps1 -Gen                                 # gen + tools/nes_layout_check.py (PASS)
node tests/nes_smoke.mjs
python -I tools/dash_relayout.py --check-target  # vs the user's images: 0 px after NES quantisation (10 off-palette px)
```

| metric | D24 B_keep34 (as built) | **D26 M1 user layout** |
|---|---|---|
| logic, even frame | 7,413-8,131 (mean 7,797) | **7,446-8,165** |
| logic, odd frame | 2,876-7,151 (mean 4,077) | **2,864-5,934** |
| `_ds_every` | 331-684 | 356-709 (3 sprites + palette select) |
| dashboard frame (`_ds_dash`) | 997-4,065 | **952-3,599** |
| NMI (idle / with stripes) | 870 / up to 2,084 (12 stripes) | 871 / up to 2,079 (12 stripes); end scanline 248-259 |
| stripes per build | 0-17 | 0-12 |
| **free at peak** | 6,899 | **7,102** (+203; a run before the gauge centring gave 7,214: the peak varies by ~0.1k between runs) |
| kernel | 13,540 | 13,540 (unchanged) |
| ROM | 32,784; fixed 886 free below `_ROADTAB`; bank 0 1,830 free | 32,784; **fixed 823 free** below `_ROADTAB` (+1,530 after); **bank 0 2,614 free** |
| RAM | 530 B free | **537 B** free below `$0600`; ZP 43 free |
| CHR | `$0000` 9 free | `$0000` **2 free** (31, 255), 108 dashboard tiles (gauge as in the user's images, `U_GAUGE_DY = 0`); `$1000` 92 free incl. pool indices, 8 of them sprite tiles |

Why the odd peak dropped: a digit is one 8-px tile per char now (one plane, 8 bytes; B_keep34 needed up to 2 tiles x 2
planes per digit), the rpm-box blink is 2 nametable stripes instead of 8 CHR planes. Digits as nametable swaps were
measured (`--nt-digits`): 109 tiles = all 134 `$0000` ground-copy slots (110 before the gauge centring); not built
(same stripe count per digit change, would use the last `$0000` slots).

Findings: no new risk. The `$0000` table is now nearly full (3 free): Stage 5 sprite tiles go to the `$1000` pool
indices (32-121, 82 free after the 8 dashboard sprite tiles). Up to 3 dashboard sprites per line (lines 191-196 when the
marker is there): no car reaches these lines (D22).

## Stage 4: city approach / skyline (D20 option A, as built)

2026-12-04. Measured in Mesen (`node tests/nes_smoke.mjs`, port 9100) on the main ROM; data and gap numbers from
`python -I tools/nes_skyline_gen.py check` / `gap` (`tests/data/nes_skyline_gap.json`).

**PRG storage.** The 22 skyline images + 5 mesa sets precomputed as NES tiles + nametable rows are 34.8 KB (27
records, worst Atlanta 88 tiles / 1,600 B). The Atari sources (22 x 504 B + mesa) are 11.4 KB: they do not fit bank 0
(2,598 B free) either, and converting them at run time needs a tile dedup into the 90-slot pool with ~500 B RAM free,
so both options need a new bank; precomputed data costs no conversion cycles. ROM 32 KB -> **128 KB** (mapper 30,
8 banks: bank 0, sets in banks 1-3 (16,144 + 16,368 + 2,288 B), banks 4-6 empty, fixed bank 7). Only the NMI copier
(`src/nes/sky_up.s` `_sky_copy`, fixed bank) maps a data bank and maps bank 0 back before it returns.

| | before (D26) | after (D20) |
|---|---|---|
| fixed bank free below `_ROADTAB` | 823 B | 521 B (`_SKYTAB` YT/YC page at `$FA00`: 1,530 -> 1,274 B after the tables) |
| bank 0 free | 2,598 B | 1,704 B (`city.s`, set table, colours, q div 3 table, `_sky_start`) |
| RAM free (`$0300-$05FF`) | 537 B | 511 B |
| zero page free | 43 | 32 (`_rd_hx`, `_rd_ly[6]`, copier pointer/counters) |
| `$0000` CHR | road+horizon 0-53, 2 free (31, 255) | road 0-31, pool 32-121 = per-leg set (mesa <= 62, skyline <= 88), 255 free |
| even logic peak | 7.4-8.2k | 7.78-8.53k |
| odd logic peak | 2.9-5.9k | 3.23-6.32k |
| NMI | 0.87-2.08k | 0.88-2.15k; with a set upload 1.89-2.15k (of 2,273), ends by scanline 260 |
| kernel | 13,540 cycles const | 13,540 const (lines 0-18: YTAB / RAM Y, same cycles and write dots) |

**Upload.** While a set uploads the NMI drains at most 6 dashboard stripes and copies (9 - stripes) x 8 bytes
(>= 24 B, typ. 72 B per vblank; 11 units ran the NMI past the pre-render line). Measured after the switch: upload done 19-27
frames (all 25 cities), first rise step 38-53 frames (START helper) / 35-55 (natural approach, Albuquerque), 70 mph
placeholder speed, no steering: no frame with art hidden by the blanking. Every horizon line shows the blank row (T11) while
the set uploads; the rise needs a mile change on a straight road (live `city_skyline` trace: 14 frames per mile).

**Gap exposure in D20's terms** (S0 2447 mesa / 83 skyline; strip <= 18 Atari px = 27 NES px at the right edge,
only in window columns d 174-191, 0 px elsewhere):
- **Mesa drift (every approach): 8-11 gap crossings with visible wrap per approach** (terrain $09/$0D 11, $0A 9,
  $0B 11, $0C/$0E 8), each 18 Atari px of drift = 8-12 frames (0.13-0.2 s) at the traced 1.5-2.25 px/frame, max
  119-155 px per frame. The drift from LMS $2267 to $2015 is ~2,380 px = ~12 cycles of 192 px. **D20 states 1-2
  times per approach: measured 8-11.**
- **Skyline:** the rise start is d = 70-101 for every `$7C` seen on a straight road in the 7 traces (79-103); without
  steering d does not move during the rise (LMS +$30 = one row). The gap needs a steering pan of >= 73 Atari px (window start w0 + 73 ; or `$7C` <= 3 / >= 172 at the first rise step, never traced); then it lasts as long as the pan stays there.
  Worst frame: Denver 372 px over 19 lines (Houston 304, Portland 282; Albuquerque 153).

## Stage 5 step 1: speed / gears / engine (as built)

2026-12-05. `src/nes/speed.s` (`$A306`, `$A578-$A5AB`, `$A72A-$A8C8`, `$83A0`, `$8435`, `$7B50` carried over, bank 0)
called from `_rd_frame` after the rng step, before `_rd_city`; the placeholder speed / rpm / gear code is gone.
Measured in Mesen with `node tests/nes_smoke.mjs` (same probe as Stage 4). **The scenario differs from the baseline**:
the drive now shifts with real inputs and runs at `#$78` (240 mph) for 2,214 logic frames, a 1,770-frame speed-rules
segment was added, the per-city loop coasts at 70 mph by poke. Baseline = the Stage 4 ROM run the same day.

| | before (Stage 4, baseline run) | after (step 1) |
|---|---|---|
| ROM | 131,088 B | 131,088 B |
| fixed bank free below `_ROADTAB` | 507 B | 583 B (placeholder speed code removed, stick table added) |
| bank 0 free | 1,704 B | 1,162 B (`speed.s` 540 B incl. 40 B of tables) |
| RAM free | 511 B | 505 B (`g_1E g_12 g_25 g_2A g_1C g_15`) |
| zero page free / `$0000` CHR | 32 / 1 slot | 32 / 1 slot |
| even logic peak (mean) | 7,851-8,596 (8,270) | 7,809-8,653 (8,311); at `#$78` only: 8,127-8,620 |
| odd logic peak (mean) | 3,295-6,386 (4,149) | 3,379-6,454 (4,304); at `#$78` only: 4,008-6,454 |
| `_rd_speed` | - | 152-298 cycles (Mesen); host worst 325 (`tests/host_speed.ps1`, police / pump / push branches) |
| logic end in window A | scanline <= 8 | scanline <= 9 (hit line 59) |
| NMI | 880-2,153 | 880-2,152 (one earlier run: 2,288, see below) |
| frames running past the NMI | every even frame (2,226 of 4,453) | every even frame (3,031 of 6,063) |

`rd_overruns` is one byte and wraps: the "152 / 179 overruns" of Stage 4 were 2,226 mod 256 + 1. By design every
even frame runs past the NMI into window A (Stage 4); what matters is the end scanline (<= 9, the kernel needs the hit
at 59). The probe now counts these frames itself (`overrun_n`).

**Speeds above `$46`** (new: absolute cap `#$78`): steering clamps the speed to `$58` (`$AAF0`), the markings to
`$74` (`$B412-$B429`), the distance step handles `>= $60` (`$AA20`), the needle / digits `$78` = 240 mph. Road model + kernel
emulation checks pass on 43 frozen states at `$78` (23 even); kernel 13,540 const.

**D20 upload worst case (latent, not from this step).** One smoke run (before the capture points were realigned)
had an NMI of 2,288 cycles ending on the pre-render line: 2 stripes + a 7-unit upload across two job ends (jobs 3 -> 1).
Host enumeration of `_nmi_handler` (every set, every 8-byte position, 0-6 stripes; host about 8-30 cycles below Mesen, calibrated on the idle NMI): worst
**2,307** cycles on the Stage 4 ROM and 2,306 on this one, 183 of 34,622 cases past the end of line 260 (~2,270).
`SKY_UNITS` 8: worst 2,205, none past line 260; 7: worst 2,104, none above 2,153.

**Follow-up (same day): car x + `SKY_UNITS` 8.** `_rd_car_x` (`$B177-$B1D8`: car x `$3F` from `$29`, clamp `$38-$B8`,
steering mask `$27`) runs every frame after `rd_curve`, before `$B1D9`, as on the Atari (end of the `$AF85` geometry pass,
both parities; skipped while a tune plays). The car now leaves the road by steering. The leg start also zeroes `$29`
(sub_8000 `$801C`). Host: `tools/host_car_x.py` 4,930 live frame pairs (2,469 odd, 2,461 even), 0 mismatches on `$3F`/`$27`; exhaustive vs the original
bytes, 32,768 cases, 0. `nmi.s` `SKY_UNITS` 9 -> 8 (user-approved): host worst NMI 2,208 cycles on this ROM, 0 cases past line 260.
The smoke drive now uses an autopilot (steer toward `$26`, dead zone 3), and its LEFT/RIGHT segments really leave the road,
so only 597 logic frames run at `#$78`.

| | step 1 (above) | + car x + `SKY_UNITS` 8 |
|---|---|---|
| fixed bank free / bank 0 free / RAM free | 583 / 1,162 / 505 | 580 / 1,049 / 505 |
| even logic peak (mean) | 7,809-8,653 (8,311) | 7,918-8,813 (8,462); at `#$78`: 8,239-8,739 |
| odd logic peak (mean) | 3,379-6,454 (4,304) | 3,484-6,646 (4,495); at `#$78`: 4,128-4,954 |
| NMI (Mesen) | 880-2,152 (one run 2,288) | 880-2,183; with a set upload 1,472-2,183; ends by scanline 248-260 |
| upload after the switch | 19-26 frames per city, 20 on the approach | 22-30 per city, 23 on the approach |
| logic end in window A | <= 9 | <= 10 |

## D29: fog road area grey (as built, 2026-12-05)

In fog only (terrain `$30 = $0E`), `rd_colours` maps ground COLBK, road COLPF2 and the zone band colours through the D27
sky ladder (`rd_road_n` in `road_live.s`, model `spike_a_layout.road_a2n` / `CONTRAST_FOG`). Fog ground/road `$02` ->
NES `$2D`; zones (ref lines 102/137/172, Atari `$03|$04` / `$06|$05` / `$08|$07`) -> `$2D` / `$20` / `$20` (old map
`$0F` / `$00` / `$00`). Smoke now captures 4 frozen fog states (hour `$0F` and 8, both parities) for the road model check.

| | before | after D29 |
|---|---|---|
| fixed bank free below `_ROADTAB` | 580 B | 562 B (`rd_road_n` + fog contrast) |
| bank 0 / RAM / ZP free | 1,049 / 505 / 32 | unchanged |
| even logic peak (mean) | 7,918-8,813 (8,462) | 8,040-8,928 (8,583) |
| odd logic peak (mean) | 3,484-6,646 (4,495) | 3,581-6,754 (4,599) |
| NMI (Mesen) | 880-2,183 | 880-2,179 |
| logic end in window A | <= 10 | <= 11 (hit 59) |

Cost: 5 calls per frame (ground, road, 3 zones), about +21 cycles each (jsr/rts + the terrain test).

## D30 / D31: night emphasis, day ground ladder (measured 2026-12-05, test debt paid)

`rd_night_mask` (D30, every frame after `rd_colours`: `_rd_mask_top` = `_shadow_PPUMASK` | `$E0` at night) and
`rd_ground_n` (D31, 4-entry ladder before `rd_road_n`). Same probe and scenario as the D29 row (`node tests/nes_smoke.mjs`;
the new D30/D31 checks run after `readProbe()`, so they add no frames to the measured drive). Two runs on the same ROM
(before and after the test changes) gave identical numbers.

| | D29 | D30 + D31 |
|---|---|---|
| fixed bank free below `_ROADTAB` | 562 B | 510 B |
| bank 0 / RAM / ZP free / `$0000` CHR | 1,049 / 505 / 32 / 1 | 1,049 / 505 / 31 (`_rd_mask_top` `$47`) / 1 |
| even logic peak (mean) | 8,040-8,928 (8,583) | 8,106-8,976 (8,645); at `#$78`: 8,429-8,932 |
| odd logic peak (mean) | 3,581-6,754 (4,599) | 3,647-6,841 (4,681); at `#$78`: 4,323-5,148 |
| NMI (Mesen) | 880-2,179 | 881-2,181; with stripes 982-2,094, with a set upload 1,473-2,181; ends by scanline 248-260 |
| NMI host worst (`nes_nmi_worst.py`) | 2,206 | 2,206, 0 cases past line 260 |
| logic end in window A | <= 11 | <= 12 (hit 59); window B ends 211-260 |

Cost: about +62-87 cycles per frame on both parities (the night test with its table lookup, the ladder search before
`rd_road_n`). Mesen renders the emphasis colours from its own table (greys about x0.70, not a simple scale of the
64-colour palette): measured by `tests/nes_emphasis_cal.mjs` into `tests/data/mesen_emphasis_rgb.json` and used by the
night screenshot checks.

## Stage 5 step 2: road objects / traffic, D33 / D34 (as built, 2026-12-05)

`src/nes/traffic.s`: police_hold `$AC77`, objects `$AD21-$AED0` (band shift, police_alongside, spawn, hazard tables,
traffic speed `$76`, radar_trigger), projection `$B07F-$B170`, even `$7C` (`_rd_top_x`), roadside `$B280-$B30E`,
hazard attributes `$B55B-$B562`, leg-start part, RANDOM (D34: one 16-bit Galois LFSR, 8 steps per byte, 165 cycles per
read). `road_live.s`: object count `$C2`, `_rd_road_step` in the Atari order (odd: geometry + projection before the
`DEC $09`), D33 `_rd_even_geo` (guard on `$5E/$60`). Host check `tests/host_traffic.ps1`: 0 mismatches vs the original
bytes (traces, live captures `re_traffic_*`, 20,000 fuzz). Placement: bank 0 `traffic.s` 0.7 KB + 207 B tables, fixed
`_FIXHI` `$FB00` (new area after `_SKYTAB`; bank 0 overflowed by 258 B otherwise) 430 B.

Measured with `node tests/nes_smoke.mjs` (same probe). **The scenario differs from the baseline:** radar and police are
live (the main drive gets pulled over), 831 instead of 597 logic frames at `#$78`; the speed rules segment pokes the
police off. The smoke now starts deterministically (hard reset while paused + 90 frames; the free-running load window
of 83-84 frames used to vary), two runs give the same numbers. Probe labels: `colours` now spans `_rd_road_step` (incl. the odd geometry + projection), `geo` = the even
`$7C` + accumulate.

| | D30/D31 build | step 2 |
|---|---|---|
| ROM / RAM free / ZP free / `$0000` CHR | 131,088 / 505 / 31 / 1 | 131,088 / 459 / 31 / 1 |
| fixed free below `_ROADTAB` / after `_SKYTAB` | 510 / 1,274 | 374 / 844 (`_FIXHI` 430 used) |
| bank 0 free | 1,049 | 107 |
| even logic min-max (mean) | 8,106-8,976 (8,645) | 6,392-7,506 (6,926); at `#$78` 6,828-7,506 |
| odd logic min-max (mean) | 3,647-6,841 (4,681) | 6,831-9,753 (8,155); at `#$78` 7,604-9,120 |
| logic end | even: window A (after the NMI); odd: window B | even: by line 259 (1 frame in window A, line 0); odd: by line 260 or in window A by line 10 (844 of 3,049) |
| frames with the NMI inside the logic (`overrun_n`) | 3,028 of 6,057 (every even) | 3,553 of 6,099 (every odd + 504 even) |
| NMI (Mesen) / host worst | 880-2,181 / 2,206 | 880-2,094 / 2,205, 0 cases past line 260 |

Host cycles (NES routines in the interpreter): odd geometry + projection 2,783-3,665 on the traces (Atari 2,736-3,610),
fuzz max 4,464 (7 objects); `_rd_road_step` odd 4,287-5,617 (fuzz max 6,285: band shift + spawn + 7 objects); object
step 155-581 (fuzz 636); `_rd_road_step` even 1,425-1,581 (fuzz 1,663). **Design-worst odd frame** [E]: measured odd max
9,753 contains `_rd_road_step` >= 4,287, so the rest is <= 5,466; + 6,285 = ~11,750 cycles, ~2,000 (~18 lines) beyond
the measured worst end (window A line 10): about line 28-31 against the sprite-0 hit at 59, ~28 lines (~3.2k cycles)
left in window A. The roadside new object is even-frame only. Under D32 (b) the step 3 OAM build must fit in that window A
remainder at design worst.

D33 even reuse: 2,469 / 2,469 trace pairs and 10,509 fuzz cases took the `$7C`-only path, 1,985 fuzz cases the full pass;
all exact. D20 `$7C`: the NES odd pass equals the live odd frame on 2,469 / 2,469 (straight road 952 / 952 by `>> 2`);
before (even `$7C` read after an odd frame) 944 / 951.

**Step 2 cycles, orchestrator re-runs (2026-12-05):** the smoke start is not deterministic (probes differ run to run).
Three runs on the same ROM: odd logic max 9,753 / 10,609 / 11,104, odd logic end in window A by line 10 / 18 / 22
(deadline 59), even 6.4-7.5k, dashboard packets skipped 0 (HEAD) -> 31 / 37. Use the range, not the single run above.
