# tests/gb - Gearboy test harness + Road Race GB raster prototype checks

Build first (GBDK-2020 `./gbdk`): `.\build_gbc.ps1` produces `roms/road_race.gb` + `road_race_gb.noi` +
`road_race_gb.map` (dual GBC/DMG by default; the NES side files are never touched).  `-Dmg` (no CGB
flag), `-GbcOnly` (header `$C0`), `-Name`, `-Banks`, `-Sources a.c,b.c`, `-Define X,Y`,
`-RequireSymbols s1,s2`, `-ProfExport` are available.  The default source list is at the top of
`build_gbc.ps1` (the stage 0 renderer: `src/gb/main.c`, `render.c`, `render_build.c`,
`gb_platform.c`, `game/{road,speed,state,tables_road}.c`, `gen/gb_render_data.c` + `b1..b7.c`;
add the new modules there or pass `-Sources`).

## Stage 0 driving renderer tests (current ROM)

```powershell
# static driving screen, GBC and DMG: 4 cases each (day/night x no-message/message)
$env:GB_SAVE_SHOTS='1'
.\tests\gb\run_emu.ps1 tests/gb/driving_check.mjs -Machine gbc
.\tests\gb\run_emu.ps1 tests/gb/driving_check.mjs -Machine dmg
Remove-Item Env:GB_SAVE_SHOTS

# host check of the per-line table + colour schedule (zig cc, all traced frames + random states)
.\tests\host_gb_render.ps1

# regenerate expected frames / reference tables from assets/gb (only after asset data changes)
python -I -B tools/gb_render_gen.py --refs-only
```

`driving_check.mjs` boots to the main loop, holds the driving logic (`g_test_ctl` bit 0, waiting
for the ZP bytes to stop changing because a DMG iteration spans more than one frame), pokes the
recorded frame state (`g_zp`, `g_hzlo/g_hzhi`, `g_render_theme`, `g_msg_index`), waits until the
published render bank matches the reference 144-entry table (planar pages: SCX at +0x000, SCY at
+0x100, EV at +0x200, msg flag at +0x1C0, events at +0x300; bank base in `g_tab_base`) and its
msg flag, then compares the screenshot with `build/gb_render/refs/expected_<case>.png` and the
accepted mockup stats in `frames.json`.  `GB_SAVE_SHOTS=1` writes `shots/gb/<case>.png`;
`GB_FREEZE=1` also freezes the builder; `GB_SHOT_B=1` takes a second screenshot a frame later.
GBC is compared in RGB555 codes (the emulator expands 5-bit with bit replication), DMG by the 4
shade ranks (the emulator uses its own green LCD palette).  Current result: PASS 11 checks on
each machine (all 4 cases exact, 144/144 table entries, mockup stats as recorded).  The
measurements and the tile/VRAM map are in `docs/GB_STAGE0_MEASUREMENTS.md`.

## Commands

```powershell
# one node test against a fresh emulator; -Machine picks how a dual ROM boots
.\tests\gb\run_emu.ps1 tests/gb/driving_shot.mjs -ScriptArgs gbc_day,120 -Machine gbc
.\tests\gb\run_emu.ps1 tests/gb/driving_shot.mjs -ScriptArgs dmg_day,120 -Machine dmg
.\tests\gb\run_emu.ps1 tests/gb/profile_play.mjs -ScriptArgs 30,120 -Machine gbc
.\tests\gb\run_emu.ps1 tests/gb/profile_play.mjs -ScriptArgs 30,120 -Machine dmg -Rom roms/road_race_base

# prototype: all 32 phases, pixel-exact against the live {SCX,SCY} table, plus accepted mockup at
# the straight phases; GB_SAVE_SHOTS=1 also writes shots/gb/proto_<mode>_phaseNN.png
$env:GB_SAVE_SHOTS='1'; .\tests\gb\run_emu.ps1 tests/gb/proto_check.mjs -Machine gbc
$env:GB_SAVE_SHOTS='1'; .\tests\gb\run_emu.ps1 tests/gb/proto_check.mjs -Machine dmg
Remove-Item Env:GB_SAVE_SHOTS

# profiling baseline (same ROM without the raster ISR) and ISR test build
.\build_gbc.ps1 -Name road_race_base -Define PROTO_NO_RASTER
.\build_gbc.ps1 -Name road_race_chk  -Define PROTO_ISR_COUNT,PROTO_ISR_CHECK
.\build_gbc.ps1 -Name road_race_dmg1x -Define PROTO_NO_FAST       # GBC at single speed
```

`run_emu.ps1`: `-Script` (required, first positional), `-Rom roms/road_race`, `-Machine gbc|dmg`,
`-Port 7795`, `-ScriptArgs a,b`.  It copies Gearboy.exe/SDL3.dll into a **private portable** dir
`build/gb_scaffold/emu/<machine>_<port>/`, writes its own `config.ini` there (`ForceDMG = true|false`,
`ColorCorrection = false`; the shared `gearboy/config.ini` is only read as a template and never
edited), starts Gearboy with `--portable --headless --mcp-http --mcp-http-port <Port> rom.gb rom.noi`,
sets `GEARBOY_MCP_URL` / `GB_NOI`, runs `mode_probe.mjs <machine>` and only then the test, and stops
only the PID it started.  Port 7795 is ours; River Raid uses 7777/7790.

Scripts: `gearboy_client.mjs` (MCP HTTP client; env `GEARBOY_MCP_URL`), `mode_probe.mjs` (boot machine
from A at PC $0100: $11 GBC / $01 DMG), `png.mjs` (minimal PNG decoder), `driving_shot.mjs`
(`<label> [frames]` -> `shots/gb/<label>.png`), `profile_play.mjs`
(`[warmup=30] [frames=120] [count=30]`, `GB_PROF_JSON=<file>` dumps all fields),
`driving_check.mjs` (stage 0 static driving screen: reference table + expected frame + mockup
stats; see above), `proto_check.mjs` (prototype only; needs `proto_data.c` and the prototype
`.noi`; the prototype sources are no longer in the default build).

## Prototype measurements (Gearboy, 120 profiled frames after 30 warm-up frames)

Gearboy profiler units: 70,224/frame at any speed; M-cycles = units/4 single speed, units/2 double.
CPU busy = total - `[HALT]` (idle).  Frame = 17,556 M-cycles DMG / 35,112 GBC double.

| | GBC double speed | DMG single speed |
|---|---|---|
| baseline busy (no raster ISR) | 1,010 M-cycles/frame | 1,010 M-cycles/frame |
| raster build busy | 7,791 M-cycles/frame (22.2%) | 7,788 M-cycles/frame (44.4%) |
| STAT ISR, per line (avg / max) | 46 / 53 M-cycles | 46 / 53 M-cycles |
| STAT ISR total | 5,159 M-cycles/frame (112 calls) | 5,191 M-cycles/frame (113 calls) |
| `_wait_vbl_done` wake loop cost | 1,596 M-cycles/frame (was 28) | 1,538 M-cycles/frame (was 28) |
| VBlank ISR incl. OAM DMA | 327 M-cycles/frame | 327 M-cycles/frame |
| VBlank window / left after VBL ISR | 2,280 / 1,953 M-cycles | 1,140 / 813 M-cycles |
| `proto_animate` table update (avg / peak) | 675 / 1,317 M-cycles | 698 / 1,362 M-cycles |

HBlank (BG only, no sprites/window) is ~277-284 dots = 69-71 M-cycles at DMG single speed, so the
46 M-cycle average / 53 max ISR fits, but with little room for added instrumentation.  At VBlank,
roughly 813 (DMG) / 1,953 (GBC double) M-cycles are left after the GBDK VBlank ISR + OAM DMA; at
~7 M-cycles/byte for a tight VRAM copy loop that is ~116 / ~280 bytes.  GBDK's own `set_bkg_tiles`
will be slower.

`proto_check.mjs` result (clean build, both machines): `PASS: 40 checks, all 32 phases pixel-exact`;
phases 8 and 24 equal the accepted mockup PNG pixel for pixel; natural (unpoked) frames also pass.
`road_race_chk` (`PROTO_ISR_COUNT,PROTO_ISR_CHECK`): 112 real calls/frame and 0 late entries/writes
after 600+ frames on both machines.  `_proto_isr_calls` counts lines 0..111 only; `_proto_isr_bad`
counts mode != 0 at entry or mode 3 after the writes.

## Gotchas learned here

- **GB 2bpp tile byte order is row-interleaved**: for each of the 8 rows, one low-bitplane byte then
  one high-bitplane byte (16 bytes).  It is NOT the NES 8-low + 8-high layout.  `png2asset` confirms
  it (a `00112233` row is `0x33, 0x0F`).  Getting this wrong only corrupts non-uniform tiles (solid
  ground/blank tiles still look right) and is easy to misread as a raster/ISR bug.
- **Gearboy starts paused.** Use `debug_step_frame {frames, mode:'sync'}` for deterministic frames
  (chunk at 1000; it also works while paused).  A screenshot taken right after `debug_step_frame`
  can be one table update behind WRAM: `proto_check.mjs` freezes `proto_freeze`, steps 2 frames and
  only then reads the table + screenshot.  Do not use `sleep` for frame-exact tests.
- **MCP `write_memory` byte format**: more than one byte must be space-separated hex
  (`"11 22 33"`), a plain `"112233"` is rejected with an error object (the client does not throw on
  tool-level errors, so check `success` if it matters).  Single-byte writes like `'01'` work.
- **ForceDMG is only read with `--portable`** and lives in the config next to the exe.  Do not edit
  the shared `gearboy/config.ini`: `run_emu.ps1` uses a private copy.  `get_media_info.is_cgb` is
  the header flag; confirm the running mode with `mode_probe.mjs`.
- **Profiler**: needs the `.noi` (link `-Wl-j`); global functions are named, static functions show
  as `SUB_`/addresses (River Raid's `-DPROF_EXPORT_STATICS` convention is not implemented in this
  build script yet).  A raw STAT vector appears as `STAT_HANDLER`, the GBDK VBlank as
  `VBLANK_HANDLER`; `[HALT]` is idle time.  Gearboy's profiler is per-function; our script subtracts
  HALT for CPU busy.
- **STAT HBlank setup**: raw vector via `ISR_VECTOR(VECTOR_STAT, proto_raster_isr)` (no `add_LCD()`),
  GBDK's normal VBlank chain via `add_VBL(proto_vbl_isr)`, `set_interrupts(VBL_IFLAG | LCD_IFLAG)`.
  Do not use `stdio.h` in a ROM with a raw STAT vector (it installs its own vector at $0048).
  The VBlank handler writes line 0's pair and re-arms `STATF_MODE00`; the ISR disables the source at
  line 111 HBlank.  `vsync()` must keep being used (it runs GBDK's VBlank handling/OAM DMA).
- **ISR size matters most on DMG.** The C `__critical __interrupt` version pushes af/bc/de/hl and
  was not measured as final; the asm version saves only af/hl.  Instrumentation is expensive: the
  check build is slower and, before the `LY > 111` guard, produced extra STAT IRQs at LY 112/147 at
  single speed (a pending/spurious IRQ writing outside the table).  The final ISR ignores LY > 111
  and the guard removed the late/bad entries.  Keep the ISR lean and re-run `proto_check.mjs` on the
  default build and on the `-Define PROTO_ISR_COUNT,PROTO_ISR_CHECK` build after any change.
- **GBDK's `vsync()` HALTs once per interrupt**: every STAT HBlank wakes HALT and loops in
  `_wait_vbl_done`; that is ~1.5k M-cycles/frame (table above).  A custom wait loop could recover
  it, but would have to replace GBDK's vsync/_vbl_done handling carefully.
- **Table**: `proto_raster_tab` is `{SCX, SCY}` pairs, index = line*2, at $C800 (page aligned; the
  ISR's `ld h, #>_proto_raster_tab` keeps it tied to the symbol).  Lines 0..111 are raster driven
  (line 0 set in VBlank, line y+1 loaded in line y's HBlank); entry 112 is the dashboard {0, 32}
  and the ISR turns mode 0 off there.  It is an `__at` buffer, so it is **not** a `.map` area and
  the build's WRAM usage/free report does not include it; reserve/check it by hand.
- **PowerShell**: do not splat switches as an array (`& .\build_gbc.ps1 @args` binds positionally);
  call with named parameters.  Use `*>&1` when capturing `Write-Host` output from `run_emu.ps1`.
- `src/gb/proto_data.c` is generated by `python -I build/gb_scaffold/gen_proto.py` (throwaway
  generator; reads the accepted day mockups + `tools/gb_mockups.py`).  The layout is in
  `src/gb/proto_data.h`; the prototype's design notes are at the top of `src/gb/main.c`.
- Screenshots live in `shots/gb/` (gitignored): `proto_gbc_phaseNN.png` / `proto_dmg_phaseNN.png`
  (all 32), `proto_gbc_phase08_4x.png`, `proto_sheet.png` (GBC/DMG straight vs curve), plus the
  `driving_shot.mjs` captures.
