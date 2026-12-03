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
