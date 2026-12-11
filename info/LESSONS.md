# LESSONS — detailed rules and recipes (read on demand)

Read the section you need, not the whole file. `AGENTS.md` keeps the rules whose violation fails silently.
Carried over from the River Raid port (`C:\dev\AI\!ATARI_PORTS\river-raid-port`, NES lessons in `archive/nes/LESSONS.md`).
Lines marked **(River Raid example)** describe that game: its addresses and names do not apply here, only the method.
Add Road Race lessons as they are learned, numbered, with the date.

| Read this section when you are... | Section |
|---|---|
| Tracing or probing the Atari (AltirraBridge, breakpoints, captures) | "Reverse Engineering Tools" |
| Driving Mesen from a script or the MCP | "Mesen testing rules" |
| Driving Gearboy from a script or the MCP | "Gearboy testing rules" |
| Profiling, optimising, hot loops, banking, geometry | "Performance and build lessons" |
| Writing or testing sound | "Sound" |

## Reverse Engineering Tools

### 1. REA / Ghidra (static analysis)
- Load each code segment of the XEX at its load address (6502). River Raid was one 8 KiB cart slice at `$A000`; Road Race (40 KB XEX) will have its own segment map, so split it first.
- Atari hardware register ranges: GTIA `$D000-$D01F`, POKEY `$D200-$D20F`, PIA `$D300-$D303`, ANTIC `$D400-$D40F`. OS shadows worth mapping: `VDSLST $0200`, `VVBLKI $0222`, `VVBLKD $0224`, `SDLSTL $0230`, `COLOR0-4 $02C4-$02C8`, `CHBAS $02F4`, `STICK0 $0278`, `STRIG0 $0284`.

### 2. AltirraBridge (dynamic analysis)
Full reference: `info/ALTIRRA_BRIDGE_NOTES.md`.
- **Server:** `F:\Emu\Atari800\Altirra\AlitrraBridge\AltirraBridgeServer.exe` (note spelling: `AlitrraBridge`).
- **Python SDK:** `F:\Emu\Atari800\Altirra\AlitrraBridge\sdk\python` (`from altirra_bridge import AltirraBridge`).
- **Critical rules:**
  - Always redirect `stdout` and `stderr` to files when starting the server. An un-drained `stderr=PIPE` hangs it.
  - Connect via `AltirraBridge.from_token_file(token_path)` from `%TEMP%\altirra-bridge-<pid>.token`. Stale tokens from a server that called `quit()` fail with `WinError 10061`; prefer the token of the live PID.
  - `a.boot(xex)` only arms the loader, and `a.frame(n)` is a **gate** that blocks on the next command. Step `a.frame(240)`-`a.frame(300)` after `boot()` before reading state. A multi-stage loader may need more.
  - Default video mode is `pal`; switch with `a.config("video", "ntsc")` for 60 Hz timing (NES NTSC reference).
  - Use `a.peek()` / `a.memdump()` for side-effect-free reads, and `with a.checkpoint():` for non-destructive RAM experiments.
  - Clean up server processes (`a.quit()` or `Stop-Process` on your own PID) and temporary files when done. `a.close()` leaves the server alive.
- **Breakpoints:**
  - Altirra expression syntax differs from C: equality is `=`, boolean AND is `&`, memory deref is `db($addr)`. `db(0x...)`, `==` and `&&` are rejected.
  - A conditional breakpoint is the reliable way to stop on a rare event; keep the condition simple, e.g. `(db($5d)=3)&(db($60)=2)`.
  - **Frame gates coalesce breakpoint hits.** If one frame hits twice, `a.frame(1)` may stop once and skip the other. For per-event capture use `a.cycles(2000)` + `a.clock()` and check `regs()["PC"]`.
  - After a hit, clear the breakpoint before stepping off the same PC, otherwise the step retriggers. Re-set it after the step.
  - With `frame()`, arm the gate **before** `resume()`.
  - `regs()` returns uppercase keys (`PC`, `A`, `X`, `Y`) with `$`-prefixed hex strings.
- **Capture recipe pattern (River Raid example):** break at the first instruction after the routine that builds the data you want (there `$AB80`, after the river-row renderer), dump zero page, the object arrays and the output buffer, then neutralise anything that would reset the trace (enemies, steering) before the next sample. A 2,600-row trace validated the Python model field by field.
- **Models:** translate a tricky generator into a Python model (`tools/*_model.py`), validate it against a trace (`tools/*_validate.py`), then check the C port against the model on the host. This caught bugs no emulator test saw.

- **Road Race lessons (2026-12-03):**
  - RR1. `history()` entries carry `ucycle`: the CPU's own cycle count without ANTIC halts/WSYNC. Differences give DMA-free cycle costs directly (needs `config("history","true")` before the run; 4,096 entries per call). Profiler cycles include DMA (+~27% on the Road Race logic).
  - RR2. Event logging: `bp_set` on a few PCs + `cycles(N)` + `clock()`; `step_completed: false` means a breakpoint stopped it, `antic()["beam_y"]` gives the line. Clear, `cycles(1)`, re-set to step off.
  - RR3. `memsearch()` takes `bytes`, not a hex string; `disasm()` returns `bytes` as a list.
  - RR4. The callgraph profiler's tree separates main, DLI and VBI contexts (root nodes with `addr $0000`); the first profiled frame after a start can be mis-attributed, so discard a warm-up frame.

### 3. Behaviour claims
- Sample the live game over time (state variables every N frames + screenshots) and see which variable actually moves. A few static reads led to a wrong claim on River Raid (attract "keeps scrolling" when it actually froze).
- Attract mode may mute sounds or skip logic; capture gameplay facts in real play.

## Mesen testing rules
Full reference: `info/MESEN_MCP_NOTES.md`. Executable and launch flags are in `AGENTS.md`.
- **Handshake:** send `initialize` (`protocolVersion: "2024-11-05"`) *without* `Mcp-Session-Id`, capture the `Mcp-Session-Id` response header for all later requests, send `notifications/initialized`, and always include `Accept: application/json, text/event-stream`.
- **Reset window:** wait 900-1200 ms (until `frame=` advances in `mesen_get_status`) after `mesen_load_rom` or `mesen_reset` before breakpoints, save states or debugger tools.
- **Deterministic stepping:** pause and use `mesen_step {cpuType: "Nes", count: 1, stepType: "PpuFrame"}` for frame-exact assertions.
- **Input latching:** `mesen_input_override` latches buttons; always clear with `buttons: ""` in a `finally`.
- **Lua:** use `emu.log(...)`, never `print`. `io`/`os` are disabled and the log only returns at load time: use `persistent:true` and write results to free NES RAM (or CHR-RAM) with `emu.write`, then read them with `mesen_read_memory`. Persistent scripts survive `mesen_load_rom`: **restart MesenCE-MCP between Lua runs** or remove them (`mesen_remove_lua_script`), and call `mesen_resume_execution` after load/reset.
- **Cycle counting:** `emu.getState()["cpu.cycleCount"]` inside `emu.addMemoryCallback(..., emu.callbackType.exec, addr)` on function entries.
- **Addresses move** whenever the RAM layout changes: always read them from the `.noi`. Statics have no `.noi` symbol unless the build exports them (River Raid: `build.ps1 -Profile`).
- **Cleanup:** remove breakpoints/Lua scripts and stop MesenCE-MCP when finished if you started it.
- **A cart that boots into attract** needs a `startGame()` helper in the test client (River Raid: `tests/mcp_client.mjs`).

- **Road Race (2026-12-03):** RR5. A mid-line `$2005` write changes fine X at once (coarse X only at dot 257): per-line X scrolling needs the `$2006/$2005/$2005/$2006` sequence with the last two writes in hblank (dots 257-320), cycle-exact 114/114/113. RR6. GBDK's NMI does OAM DMA only while main waits inside `vsync()` (bit 7 of `$2A`); see `docs/FEASIBILITY.md`. RR7. Probe timing with exec/write memory callbacks reading `emu.getState()` `cpu.cycleCount`, `ppu.scanline`, `ppu.cycle` (`tests/feasibility/measure.mjs`); a hook label placed on a loop target fires every iteration.
- **Road Race (2026-12-11) — RR8: the ROM boots into the attract demo, not gameplay.** Every test that wants the driving
  state must first exit the demo. Code-truth flow (src/nes, 2026-12-11):
  - **Attract demo** (`map.s` `demo_boot`/`demo_frame`): `_rd_demo` 2 = boot, 1 = driving; `dm_prev` starts `$FF`.
    A NEW press edge of A/B/SELECT/START ends it (`g_newgame = 1`, `g_map_pend = 1`, `st_lock = 1`, hour restored
    from `dm_hour`). While running it drives a normal player game (`$5C = $FF`) with a synthetic pad: `dm_run` clears
    `g_15 g_17 g_19 g_1B g_37 g_38 g_39 g_3A g_6C g_27 g_29` every frame (no police/radar, engine never dies, time and
    distance stand still), holds fuel, moves speed (`DEMO_SPEED = 71`, `DEMO_TRAFFIC = 50`), is muted.
  - **Preamble recipe** (works for every driving test): write `_rd_test_ctl = 1` + `_rd_test_pad = 0`, then tap
    SELECT (down ~2 frames, up ~4) — any button edge ends the demo; SELECT avoids the START-release route-view trap
    (`st_map_input` arms on START) and the A/B stick-down-on-map issue. Release, then press A (edge) to start the leg:
    `map_frame` starts on the A-bit edge + `g_map_pick` (boot default pick = RIGHT, city 14) + `g_5C` bit 7.
    Do NOT use PAD.B for the exit: B is stick-down on the map.
  - **Map / driving input (code is the truth):** pad A $80, B $40, SELECT $20, START $10, UP $08, DOWN $04, LEFT $02,
    RIGHT $01. On the map a held SELECT runs a normal map frame (`rd_placeholder`), so SELECT+A starts the leg through
    `map_frame`'s A edge; B is stick-down on the map (`mf_go`); START release opens the route view (`st_map_input`,
    `PAD_START`, user decision 2026-12-11 — the old SELECT comment/label were wrong). While driving: SELECT+A = leg-end
    shortcut (`map_btn`), SELECT+START = test jump (`_rd_skip_state`), B = brake. Route view: Up = new game on the shown
    route, Down/Start = next route, B = back. Standings exit: "PRESS START TO EXIT" — START = soft reset (`st_screen_frame`
    `sf_press`).
  - **`rd_test_ctl`** (`road_live.s`): bit 0 = the pad reads `_rd_test_pad`; bit 1 = freeze (state, palette, jk
    unchanged — the logic and the dashboard queue build stop, only the drain/render runs, so poke-based captures need
    the logic running: use bit 0, not bit 1); bit 2 = no sprites (`sprites.s`). `_rd_test_pad` forces the pad only
    while bit 0 is set.
- **Road Race (2026-12-11) — RR9: two state machines defeat naive pokes.** (a) **Radar light** (`dash.s` A97D): shown
  (`$C2`) only while `g_17` bit 7 and `g_02` bit 1 (blinks every 4 frames). `g_17` bit 7 is cleared every frame by the
  traffic radar machine (`traffic.s` AC87-AECD) unless player game + not tuning + fuel > 0 + `g_1B == 0`; the demo
  clears `g_17` outright — so a radar-light test must run outside the demo and outside a police state. (b) **Night
  emphasis** (`road_live.s` `rd_night_mask`): `g_30 != $0E` (not fog) AND `ground_colour_tab[g_79] == 0` (hours 3-8,
  incl. snow nights) adds `$E0` to `_rd_mask_top`; the demo drives a random terrain, so force `g_30`/`g_79` before
  measuring.

## Gearboy testing rules
- **Launch:** `gearboy/Gearboy.exe --headless --mcp-http --mcp-http-port 7777 rom.gb rom.noi`; endpoint `http://127.0.0.1:7777/mcp`. `--help` prints nothing. It starts paused: call `debug_continue`.
- **Protocol:** requests after `initialize` need `MCP-Protocol-Version: 2025-11-25`, or the notification gets HTTP 400. No session id.
- **Memory:** `read_memory` area 6 is WRAM, offsets from `$C000`.
- **Profiler:** `set_profiler` + `get_profiler_data`; units are 70,224 per frame at any CPU speed. M-cycles = units / 4 in single speed, units / 2 in double speed. Statics appear only with an exporting build (River Raid: `-DPROF_EXPORT_STATICS`). Banked calls are charged to `.call_hl`; a cycle-exact trace sees inside them.
- **Speed:** fast-forward does not speed up headless runs; keep benchmarks short.
- **DMG mode:** `ForceDMG = true` in `gearboy/config.ini` is read only with `--portable`; `get_media_info.is_cgb` is the header flag, not the running mode. Confirm the mode from the boot registers.
- **Own process only:** start a fresh Gearboy per test on its own port and stop only its PID; other agents may run theirs. Never stop `Gearboy` by name. (River Raid wrapper: `tests/gb/run_emu.ps1`.)
- Gearboy does not model the mode-3 VRAM write lockout, so VRAM timing is reasoning, not measurement, until real hardware.

## Performance and build lessons
1. **Inline `__asm` must live in its own function.** SDCC keeps values in registers across an asm block; an asm fill in the middle of C corrupted data while state tests still passed. Verify with real output (tile pixels, OAM), diffing two ROMs.
2. **Frame loop shape (River Raid example):** scrolling + sound at 60 Hz, game logic at 30 Hz in two groups on alternate frames so their costs never land on the same frame. All time-dependent code uses elapsed ticks (`sys_time`), never "one call = one frame".
3. **NES frame budget:** 29,780 CPU cycles per NTSC frame; GBDK's faked split (`add_LCD`) spins ~5.4k of them in the NMI. A pass that misses the frame costs a duplicate frame.
4. **Profile peaks, not averages.** Measure the late passes first (what they contain), then per frame, then per function. Samplers are approximate (~10-15% low): check a hot spot in more than one view.
5. **SDCC code shape:** count `setupDPTR` and `jsr __mul` per function in `lcc ... -S` output before blaming the compiler. Hand-written 6502/sm83 in its own function is the fix for hot loops; hard-coded constants get a compile-time `typedef char x[(A == 88u) ? 1 : -1];` assert, and a C fallback under `#ifndef __SDCC` keeps the host harnesses building.
6. **Prove an optimisation by diffing output**, not only with a test. Dump what the old and new builds produce (OAM, tiles) and compare byte for byte. The reference must be independent of the change: a C rewrite that copied the NES OAM byte order made every GBC enemy invisible, and the asm written from it matched it perfectly. Before a handover, also look at a screenshot.
7. **Fixed-bank / RAM overflow is silent.** NES: the fixed bank past `$FFFA` silently doubles the ROM. The build script must print the ROM size and free RAM and throw on overflow; also read `_XINIT`/`_CODE_n` in the `.map`.
8. **Geometry constants in one place** (`config.h`); any literal copy in asm gets a compile-time assert.
9. **Caches keyed by a signature** must be invalidated by every writer of the underlying buffer (River Raid repeat-row skip, lesson 16 in `archive/nes/LESSONS.md`).
10. **Scripting traps (PowerShell):** do not pass build switches as `@array` to a build script (they bind positionally); a `Write-Host` "Built" line is not captured by `>`, use `*>&1` and check the file time; a failed check does not stop later commands on the same line. Source files may be CRLF: edit with the Edit tool.

## Sound
- `emu.getState()` exposes the live NES APU (`apu.square1.realPeriod`, `apu.noise.envelope.volume`, each channel's `envelope.lengthCounter.counter`): test what is audible, not register writes.
- A **zero length counter silences a channel even with the halt flag set**: write `$4003/$4007/$400F` with a length load at least once.
- Keep a per-channel "still holds a tone" shadow and silence from it, or a channel can hang at its last volume.
- POKEY to 2A03 (River Raid): `f = 63920/(2*(AUDF+1))`, pulse `p = 111861/f - 1`; `AUDC` low nibble = volume, bits 7-5 = distortion. Poly/noise distortions go to the noise channel at the same bit rate; only pure tones (`$A0`) go to a pulse channel.
- Capture with `a.audio_state()` per frame in real play, not attract.
