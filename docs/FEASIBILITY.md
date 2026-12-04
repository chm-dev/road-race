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
