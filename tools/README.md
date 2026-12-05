# Tools

All scripts run from the repository root with the workspace Python (`python -I` for scripts that read untrusted files).
The AltirraBridge SDK lives at `F:\Emu\Atari800\Altirra\AlitrraBridge\sdk\python`.

Add each new tool to the table below with a one-line purpose.

## Road Race tools

| Tool | Purpose |
|---|---|
| `tools/atari_profile.py` | Stage 0: starts its own AltirraBridgeServer, replays an input timeline (attract / map / drive, optional weave) and records per frame the logic start/end and DLI beam lines, a callgraph profile and the DMA-free logic cycles from CPU history (`ucycle`). JSON to `tests/data/` |
| `tools/atari_screen_writes.py` | Stage 0: bytes changed per frame in each Atari display region (road bitmap, horizon, PMG, DL, dashboard, message) while driving |
| `tools/dump_xex.py` | Stage 1: XEX segments, load events (INITs, relocation, entry `$A010`), overlaps, file-order image and runtime-at-entry image (+ coverage masks) in `assets/atari/extracted/`; checks the XEX SHA-256. `python -I` |
| `tools/check_load.py` | Stage 1: boots in Altirra, breaks at `$2450` and `$A010`, diffs live RAM against both images (`tests/data/atari_load_check.json`) |
| `tools/disasm6502.py` | Linear 6502 disassembler with Atari register/OS labels over the extracted image: `python -I tools/disasm6502.py 2450 2477` |
| `tools/atari_snapshot.py` | Stage 1: deterministic boot + timeline (`wait`, `start`/`select`/`option`, `fire`, `joy`/`joyfire`, `rawkey`, `poke:ADDR:VAL` (RE shortcut, report as "by poke"), `shot`) -> PNG, RAM dump, decoded DL, vectors, chip state; scenarios `survey`, `consol`, `blown` |
| `tools/atari_coverage.py` | Stage 1: instruction-profiler coverage per phase (attract, map, drive, brake, police, blown, out of gas / push / gas station / refuel (`pump`), timer out / DISQUALIFIED (`timeout`), arrival / race end / name entry (`finish`), dusk / night / dawn (`night`), per-leg road conditions (`leg_snow`, `leg_fog`, `leg_condemned`, `leg_rain`, `leg_steering`, `leg_construction`), U.S. Tour (`tour`), all by poke; standings, OPTION) + self-modifying-code check against the entry image -> `tests/data/atari_coverage.json`. Pass `--port 65xx` (one port per run, `port+i`) |
| `tools/atari_autodrive.py` | Stage 1: closed-loop autopilot (steer to the road, shift, coast under `--vmax`) for natural runs without pokes: arrival, `--legs N`, natural empty tank |
| `tools/atari_legs.py` | Stage 1: decodes the map leg table (city_to, hazard `$32`, terrain `$30`, miles, allowance, status line) for all 25 cities -> `tests/data/atari_legs.json`. `python -I` |
| `tools/atari_ram_use.py` | Stage 1 step 5 (G1): live RAM-use mask over drive / standings / finish timelines -> live bytes per region, zero-page list, ranges (`tests/data/atari_ram_use.json`) |
| `tools/atari_pokey_capture.py` | Stage 1 step 5: per-frame POKEY AUDF/AUDC/AUDCTL capture along a timeline in real play (sound inventory) |
| `tools/disasm_trace.py` | Stage 1: recursive-descent disassembly with code/data separation from `$A010`/`$8D34`/`$BD24` + coverage PCs; merges hand names from `docs/atari_labels.json` -> `docs/atari_disasm_*.txt` + `docs/atari_disasm_index.txt`. `python -I` |
| `tools/atari_state_trace.py` | Stage 1: samples chosen RAM bytes every N frames along a timeline and prints the transitions (`--addrs 3E,5C --every 10`) |
| `tools/atari_road_trace.py` | Stage 3: per-frame road trace in real play (scenarios `day`, `night`, `snow`, `fog`, `city`, `city_skyline`; autopilot + scripted brake/weave/pokes, untraced `fast` phases; `--lite` skips the `$B1E6`/`$B5F9` stops; keep each run under ~10 min): ZP at `$AF85`, `$7C-$E5` at `$B1E6`/`$B5F9`, DL/HSCROL table/bitmap diff at the DLI, every DLI-kernel register write (CPU history) -> `tests/data/road_trace_*.json.gz`; `--shots N` adds RAM + screenshot for the render check. ~0.65 s/frame (`--lite` ~0.4) |
| `tools/atari_re_drive.py` | Stage 1 leftovers: per-frame trace in real play after a `--setup` timeline: autopilot (`--policy auto`, `--weave`, `--brake-at`) or scripted input (`--policy script`), records any `--watch` addresses (incl. SMC operands) and with `--pokey` AUDF/AUDC/AUDCTL every frame -> `tests/data/re_*.json` (~12 frames/s). Stage 5: `--sample-pc A929` = one sample per logic frame at a breakpoint (the recorded input is the one that frame's logic read; `A929` = right after the speed code), `--beam` (with `--sample-pc`: ANTIC beam line at the stop), `--steer` (script policy: autopilot steering toward `$26` on `fire:`/`wait:` frames), `--out X.json.gz` writes gzip (`tests/data/re_speed_*.json.gz`) |
| `tools/atari_speed_model.py` | Stage 5 step 1 (`docs/STAGE5_SPEED_RE.md`): per-frame model of speed / throttle / coast / brake / gears / off road / over-rev (`$A306`, `$A578-$A5AB`, `$A72A-$A906`, `$83A0`, `$8435`, `$7B50`). `check TRACES` (one-step, 13 bytes, vs `re_speed_*.json.gz`: 0 mismatches; report + coverage `build/speed_scratch/check_report.json`; also used by the smoke test on NES snapshots), `dials` (free data `re_dials_drive.json`), `tables` (vs the ROM image). `python -I` |
| `tools/host_speed.py` | Stage 5 step 1 host check (`tests/host_speed.ps1`): runs `src/nes/speed.s` `_rd_speed` + `dash.s` `_ds_every` from the **built ROM** (bank 0 + fixed bank, `.noi`) in the host 6502 interpreter of `atari_traffic_model.py` and compares 13 bytes with `atari_speed_model.frame()`: one-step and free run over the 5 `re_speed` traces, 50,000 seeded random frames (`--fuzz`, `--seed`), every model rule covered. `python -I` |
| `tools/host_car_x.py` | Stage 5 step 1 host check (also run by `tests/host_speed.ps1`): `speed.s` `_rd_car_x` (`$B177-$B1D8`, car x `$3F` + steering mask `$27`) from the built ROM vs the live `road_trace_*.json.gz` zero page (frame k inputs -> frame k+1, both parities, pairs across a `fast` phase skipped) and exhaustively vs the original Atari bytes run from the load image. `python -I` |
| `tools/atari_steer_model.py` | Spec 5i: exact per-frame steering model (`$AADC`, dither, snow, skid, curve push) checked against an `atari_re_drive.py` trace (`re_steer*.json`: 0 mismatches) |
| `tools/atari_dials.py` | Spec 5j: the 44 dial needle shapes -> `tests/data/atari_dial_needles.json`; `--check` runs the rpm/mph needle step model against a trace (`re_dials_drive.json`: 0 mismatches) |
| `tools/atari_credits.py` | Stage 4: per-frame DMA-free cycles of every logic run rebuilt from the CPU history (stitched snapshots), charged to PC ranges: credits (markings loop, shape copy, dl_build, dashboard copies), already-ported code, still to port; even/odd parity; scenarios of `atari_road_trace.py` + `traffic` -> `tests/data/re_credits_*.json`; `--report` prints tables + NES projection |
| `tools/atari_standings.py` | Spec 5k: decodes the 4 x 10 standings records (25 bytes: name, date, miles, ET) from the entry image or a RAM dump -> `tests/data/atari_standings.json`. `python -I` |
| `tools/road_model.py` | Stage 3: validated hand transcription of the road code: `curve_step`, `geometry`, `accumulate`, `dl_build`, `markings`, `vbi_state`, `decode` (DLI kernel: per beam line source address, HSCROL, colours, P2/P3 bands) and `source()` (linear bitmap pixel of each line). Spec section 7 |
| `tools/road_validate.py` | Stage 3: checks `road_model.py` layer by layer and end to end against the road traces (byte-exact per frame, mismatches listed); `--render DIR` renders the playfield from the model and compares with the Altirra screenshots. `python -I` |
| `tools/road_bitmap.py` | Stage 3: road bitmap `$2000-$3FFF` with markings cleared + PNG + the 47 marking steps and 16 phase variants -> `assets/atari/extracted/road_bitmap_2000_3fff.*`, `road_markings.json`; compares the bitmaps of several traces |
| `tools/road_stats.py` | Stage 3: NES-relevant numbers from the traces (rows used, X offsets/shifts, odd offsets at 1.5x, row wrap, jump-back pair, objects and NES sprites per scanline from the shots) -> `tests/data/road_stats.json` |
| `tools/profile_report.py` | Buckets `atari_profile.py` JSON by speed and road spread, prints peaks |
| `tests/feasibility/build.ps1` | Builds the Stage 0 NES scroll-kernel test ROM (`build/feasibility/kernel_test.nes`) with overlap/alignment checks |
| `tests/feasibility/measure.mjs` | Mesen Lua probe: NMI / windows / band cycles, hit line, hblank write dots over N frames |
| `tests/feasibility/check_image.py` | Pixel diff of a kernel screenshot against the picture expected from the tables |
| `tests/feasibility/dump_nmi.mjs` | Disassembles GBDK's NMI / `vsync` from the built ROM (no crt0 source ships with this GBDK) |
| `tests/mcp_client.mjs` | MesenCE-MCP client (from River Raid; `stepFrames()` replaces `startGame()`) |

## Reusable from River Raid (adapt, do not copy blindly)

Source: `C:\dev\AI\!ATARI_PORTS\river-raid-port`. Each hard-codes River Raid's XEX path, addresses or names; adapt them when copied.

| Script | Purpose | What to change |
|---|---|---|
| `tools/altirra_probe.py` | AltirraBridge CLI: disassemble, capture, dump RAM, profile, search, input | `DEFAULT_XEX`, example ranges |
| `tools/disasm_stats.py` | Summarise a disassembly listing | `$A000-$BFFF` range |
| `tools/render_mode_e.py`, `render_full_frame.py` | Render an Atari frame from RAM dumps (validation) | Display modes used by the game |
| `tools/patch_nes_header.py` | Rewrite iNES header byte 6 (mirroring) after the GBDK link | Mirroring the plan picks |
| `tests/mcp_client.mjs` | MesenCE-MCP client (handshake, `.noi` parsing, `startGame()`) | Client name, start sequence |
| `tests/png.mjs` | Minimal PNG writer/reader for screenshots | none |
| `tests/compare_oam.mjs`, `compare_tile_rows.mjs` | Dump a ROM's OAM/tiles to diff two builds | Symbols |
| `tests/gb/gearboy_client.mjs` | Gearboy MCP client | none |
| `tests/gb/run_emu.ps1`, `mode_probe.mjs` | Start an own Gearboy per test, confirm GBC/DMG mode, stop own PID | ROM name |
| `tests/gb/profile_play.mjs`, `trace_prof.mjs` + `tools/trace_hist.py` | GB profiler / cycle-exact per-function trace | Symbols |
| `tests/gb/collect_shots.mjs`, `montage.mjs` | Screenshot sets and a montage for handovers | States to capture |
| `build.ps1`, `build_gbc.ps1`, `Makefile` | Build scripts with ROM-size / RAM / bank checks | Sources, banks, ROM names |

## Notes

* `AltirraBridge.from_token_file()` fails on stale token files; pass the live server's token path when known.
* `frame(n)` is a gate: the next command waits for `n` emulated frames.
* The bundled GBDK `lcc` needs `-mmos6502:nes` (not `-mnes`) for NES targets.

## Art pipeline (Stage 3/4)

| Tool | Purpose |
|---|---|
| `tools/atari_palette.py` | Altirra NTSC palette (rendered COLBK sweep, `--fetch --port 67xx`) + Mesen 2C02 palette (`MesenCE-MCP/settings.json`), both checked against real screenshots; CIEDE2000 nearest NES colour per Atari byte -> `tests/data/palette_map.json`, swatch `shots/palette/atari_vs_nes.png`. Also measures the screenshot geometry (clock `$30` = x 8, DL line D = y D-8). Offline re-run: no args |
| `tools/resample15.py` | 1.5x horizontal resample (D3): Altirra screenshot (`--png`, `--rows` DL lines, `--window normal/visible`) or raw mode-E bytes -> 256-px PNG; refuses hi-res rows unless `--hires-ok` or `--hires keep34:A:B`. Test: `python -I tests/host_resample.py` |
| `tools/nes_chr.py` | `convert`: PNG -> CHR (gb-interleaved for `set_bkg_data`, or `--format native`), map, packed attributes, palettes as `.c/.h`, decode self-check, `--png2asset-check`. `analyze`: unique tiles, tiles/16x16 areas over 3 colours, palettes needed, per `--region`, `--scan-phases` |
| `tools/nes_road_gen.py` | Stage 4 main-ROM road data: generates `src/nes/gen/*` (kernel, tables, init state) from the spike A generators and `src/config.h` D15 geometry; `check` mode verifies the generated files are current |
| `tools/spike_extras_gen.py`, `tools/spike_extras_needles.py` | Stage 4 extras budget spike (`tests/spike_extras/`): test data for OAM/collision/dashboard micro-benchmarks; needle shape/tile analysis |
| `tools/city_skyline.py` | City approach / skyline study (`docs/CITY_SKYLINE.md`): trace stats, layout options A / A-hold / B, mock PNGs to `shots/city/` |
| `tools/atari_skyline.py` | Per-city skylines + per-terrain mesa strips from the static `sub_80FC` block copies (`docs/CITY_SKYLINES_PER_CITY.md`): rebuild check against every road trace bitmap, `assets/atari/extracted/skyline_*.bin/.png`, option-A rows/tiles/swap per city -> `tests/data/city_skylines_per_city.json`, sheet `shots/city/per_city/`. `python -I`. **Rewrites the extracted assets and JSON**: run only on purpose |
| `tools/atari_skyline_capture.py` | Live Altirra skyline captures: `art --cities 1,2,.. [--night] [--from N] [--tod "75:14;74:2"] --out tests/data/re_skyline_art_*.json` (art vs static rebuild + VBI/GTIA colours at the full rise, by poke; shots/dumps in `shots/city/live/`); `approach --city N [--from N] [--steer auto\|bounce] [--vmax 0x40] --out tests/data/re_skyline_approach_*.json.gz` (natural approach every frame: pan, rise, colours, option A analysis); `analyse --out <file>` (re-run analysis without Altirra). `python -I` |
| `tools/nes_skyline_gen.py` | D20 mesa/skyline sets for the main ROM (run by `build.ps1 -Gen`): `gen` (`src/nes/gen/sky_data.s` banks 1-3, `sky_tab.s`; adopts live colours from `re_skyline_art_*.json`), `check` (vs live trace bitmaps), `gap` (D20 exposure), `model`, `shots` (Atari-model horizon vs Mesen screenshots, used by the smoke test). Host check: `tests/host_skyline.ps1` |
| `tools/dash_atari.py` | Stage 4 / G4: Atari dashboard renderer from a RAM dump (mode-2 chars `$7000`/`$751A` + dashboard PMG from the DLI tail SMC, GTIA hi-res rule); `check --all` = 0 px vs 52 screenshots (blink phase explained) -> `tests/data/dash_render_check.json`. `python -I` |
| `tools/dash_g4.py` | Stage 4 / G4: dashboard candidates A left / B keep34 / C or34 / D per-glyph fit at D15, over 538 dynamic states (needles, digits, odometer roll, fuel, radar, blink): CHR, palettes, attribute conflicts, per-update CHR-RAM bytes -> `tests/data/dash_g4.json`, `shots/dashboard/g4_*.png`, `assets/nes/dashboard/<rule>/` (`docs/DASHBOARD_G4.md`). `--runtime`: B_keep34 runtime update units (`runtime.json`, used by `nes_road_gen.py`) checked vs the Atari render (3,116 cell planes, 0 differ); `--check-shots`: NES screenshots vs Atari render. `python -I` |
| `tools/dash_square.py` | Dashboard mockups with integer pixels (user request 2026-12-04, `docs/DASHBOARD_SQUARE.md`): M1 hi-res 1:1 (cropped / elements packed), M2 colour clock 1:1, vs B_keep34; full-screen mockups on a real NES frame, 3x/TV-aspect/needle sheets, CHR / L1 cells / palettes / VRAM counts -> `shots/dashboard/square/`. `python -I` |
| `tools/dash_relayout.py` | "M1 re-layout" mockups (user choice 2026-12-04, `docs/DASHBOARD_SQUARE.md`): M1 core unchanged, no labels, fuel gauge turned vertical (R2: 1 clock = 1 line), radar ring + light; variants A/B/C with full screens, 3x sheets (full/low fuel, glyph, radar on/off), counts (CHR, L1, palettes, sprites per line, VRAM) -> `shots/dashboard/square/relayout/`. Imports `dash_square.py`. **D26 main ROM:** `--runtime` = the user's layout (`manual_relayout*.png`) -> `assets/nes/dashboard/M1_user/` (CHR, NT, attributes, palettes, `runtime.json` update units + sprites, read by `nes_road_gen.py`), every unit checked on 574 states x 128 cells vs the M1 render (0 differ); `--runtime --nt-digits` counts timer/mph digits as nametable swaps (109 tiles: all 134 ground-copy slots, not built); `--check-target` composed static vs the user's two images + `d26_*.png` sheets; `--check-shots STATES.json` Mesen screenshots vs the M1 render (smoke test). `python -I` |
| `tools/dash_msg.py` | Stage 4: message line (mode 6, OS font, narrow playfield) -> NES 12-px chars; 0 px vs 36 screenshots; tiles -> `assets/nes/dashboard/msg/`, `shots/dashboard/msg_lines.png`, `tests/data/dash_msg.json`. `python -I` |
| `tools/nes_layout_check.py` | Main-ROM screen-memory plan (`docs/NES_SCREEN_LAYOUT.md`): checks layout L1 against `src/nes/gen/road_init.s` (no row overlaps, variant rule, 480 attribute quadrants, double-duty cells = solid ground, top/bottom `$1000` windows, skyline/mesa rows + T11 blank row as built from `src/nes/gen/sky_gen.json`, CHR budget per table, palette-write cycle estimates; exit 1 on failure, `--json`); `strict` = pair count without double duty; `trim` = per-city bottom trim to N skyline rows. `python -I` |
| `tools/nes_nmi_worst.py` | D28: enumerates `_nmi_handler` of a built ROM in the host 6502 interpreter (`host_speed.py`) over every skyline/mesa set, 8-byte position and 0-6 stripes; worst NMI cycles and cases past line 260; optional `units` patches `SKY_UNITS` in the host copy |

png2asset (`-map -pack_mode nes -use_nes_attributes -noflip`) gives the same tile count on a clean image but uses its own RGB->NES table (not Mesen's) and does not share colour 0 across BG palettes; `nes_chr.py` is the reference.
