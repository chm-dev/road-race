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
