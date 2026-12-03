# PROGRESS — append-only history

History and rationale log. `HANDOFF.md` is the current state. Do not rewrite or reorder entries; append new ones at the end
(recipe in `HANDOFF.md` → "End of session"). Once this file is long, find an entry with
`Select-String -Path PROGRESS.md -Pattern '<title fragment>' -SimpleMatch` and read only that entry. Titles are stable; line numbers drift.

## Session log

### 2026-12-03 - Workspace prepared from the River Raid port (branch `main`)

- Mirrored the workflow and rules of `C:\dev\AI\!ATARI_PORTS\river-raid-port`: `AGENTS.md` (stable rules; `CLAUDE.md` imports it), `HANDOFF.md`, `PROGRESS.md`, `BUGS&FEATS.md`, `README.md`, `.gitignore`, `.claude/settings.local.json`.
- `info/LESSONS.md` rewritten as general lessons (AltirraBridge, Mesen, Gearboy, GBDK/SDCC, performance); River Raid specifics kept only as labelled examples. `info/MESEN_MCP_NOTES.md` copied from `river-raid-port/archive/nes/`. `info/ALTIRRA_BRIDGE_NOTES.md` was already present.
- `tools/README.md` lists reusable River Raid scripts to adapt; none copied yet.
- `git init -b main`; nothing staged or committed (user commits).
- No game analysis, no plan. Next: planning session for phase 1 (NES).

### 2026-12-03 - Phase 1 porting plan written (branch `main`)

- Wrote `PORTING_PLAN.md` (phase 1, NES): decisions D1-D7, recon facts, Atari->NES hardware mapping, Stages 1-8 (survey, scaffolding, road spike, display, driving core, map/game flow, sound, attract/polish), decision gates G1-G7, verification strategy, risks.
- User decisions: road renderer chosen after a spike (per-scanline kernel vs tiles); 1.5x horizontal scale (TV-accurate) with logic in Atari coordinates; one shared NES+GB tree, NES-only builds in phase 1; GBDK default mapper unless the user approves a change; NTSC capture reference; RE as whole-game survey first, then deep RE per subsystem.
- Recon (AltirraBridge, NTSC, attract): XEX has 5 segments (`$0600-$0695` + INIT, `$4000-$BFFF`, `$2450-$4000` + INIT `$2450`, no RUNAD, segments overlap at `$4000`). Driving screen DL `$0A00`: 13 mode-E horizon lines + 102 mode-E road lines with per-line-pair LMS offsets, DLI `$8D34` is a per-scanline WSYNC kernel (COLBK, HPOSP/M, HITCLR), 4 mode-2 dashboard lines. Map screen (START from attract) DL `$0700` with an 89-line mode-E US map. VBI `$BD24`. Screenshots in `shots/recon/` (git-ignored). Recon scripts were throwaway (scratchpad), not added to `tools/`.
- No code, no build, no tests.

### 2026-12-03 - Feasibility assessment, Stage 0 added (branch `main`)

- User asked whether a GBDK port is realistic. Evidence: GBDK NES `crt0` fixes the vectors at `$FFFA` and fakes `add_LCD` by spinning in the NMI (`.delay_to_lcd_scanline`), so it cannot drive a road split at line ~75; `lcc -no-crt` allows an own runtime. Atari attract profile (300 frames, NTSC): DLI kernel `$8D34-$8EAB` >= 37% of the frame (`$8E43` = `STA WSYNC`), polling loop `$A26E` ~5%. Conclusion: realistic, but a mostly-C port at full rate probably does not fit the CPU.
- User approved: carry Atari 6502 routines over as NES asm where needed (D8, also in `AGENTS.md`); own `crt0` allowed (D9); MMC3 not pre-approved, a sub-project only after measurements (D10); Stage 0 feasibility check first (D11); per-line colours become per-tile (D12). `PORTING_PLAN.md` updated (Stage 0, gate G0, risks, mapping table).
- No code, no build, no tests.

### 2026-12-03 - Stage 0 feasibility measured, gate G0 brought to the user (branch `main`)

- Atari (AltirraBridge, NTSC, real play): new `tools/atari_profile.py` (own server, input replay, per-frame breakpoint events + callgraph profile + DMA-free cycles from history `ucycle`) and `tools/profile_report.py`. 3,000 frames (drive weave 900, drive straight 1,500 incl. crash/recovery, attract 300, map 300): logic runs every frame, no overrun; released by the DLI (`$8EB3 sty APPMHI`, line 186), not the VBI; logic peak 11,877 DMA-free cycles, ~12,500 with VBI + DLI tail; map ~2.7k.
- Found on the way: fire = throttle, stick up with fire released = shift up (`$A7DE`, `$1F` gear 0-3), `$5F` raw speed; road LMS stride `$60`.
- `tools/atari_screen_writes.py` (400 frames): road bitmap gets up to 59 single-pixel byte changes per frame (probably centre dashes), PMG up to 60, horizon 0.
- NES test ROM `tests/feasibility/` (kernel_test.c, kernel.s, gen_tables.py, build.ps1, measure.mjs, check_image.py, dump_nmi.mjs); `tests/mcp_client.mjs` copied from River Raid. Built `build/feasibility/kernel_test.nes` (32,784 bytes, test only, _CODE C000-C786, kernel F400). Mesen, 300 frames per mode: X+Y hblank kernel pixel-exact (0 diff), writes at dots 259-296, band 11,687, free 9.8k + 7.2k; X-only `$2005` kernel glitches (fine X mid-line, 1,207 px). GBDK NMI disassembled: OAM DMA only while main is in `vsync()`.
- Results and G0 question: `docs/FEASIBILITY.md`. Data in `tests/data/`. Lessons RR1-RR7 added to `info/LESSONS.md`.

### 2026-12-03 - Gate G0 decided: go (branch `main`)

- User decision G0 = go on the Stage 0 evidence. Recorded as D13 in `PORTING_PLAN.md` (conditions: hot logic as carried-over asm, X+Y hblank kernel if per-scanline road, frame structure in Stage 2, NES-only extras + road markings measured in Stage 3, default mapper). Plan Stages 1-3 and risks updated with the Stage 0 consequences; `docs/FEASIBILITY.md` section 4 marked decided; `HANDOFF.md` points the next session at Stage 1. No code or ROM changes.

### 2026-12-03 - Stage 1 steps 1-2: load chain, entry, screen survey (branch `main`)

- `tools/dump_xex.py` (rewritten for Road Race): 5 segments, load events, overlaps; `$4000` overlap is `$00` in both segments. INIT `$0600` = loader title screen from the file conversion (DL `$0618`, RTS). INIT `$2450` copies `$2400-$3FFF` -> `$0400-$1FFF` then `JMP $A010` (game entry; explains no RUNAD). Images `road_race_mem_*` / `road_race_entry_*` + masks in `assets/atari/extracted/`.
- `tools/check_load.py`: live Altirra diff at `$2450` (40,008 bytes) and `$A010` (46,946 bytes): 0 mismatches (`tests/data/atari_load_check.json`).
- `tools/disasm6502.py`: linear disassembler with Atari labels (py65 not installed).
- `tools/atari_snapshot.py`: timeline-driven snapshots (PNG, RAM, decoded DL, vectors). Found: SELECT -> final standings/route select (DL `$1394`, keyboard Y/N via `key_raw`, IRQEN=0), 4 routes incl. U.S. Tour (MILES column); route choice carries to the map (Seattle -> Billings). Gear 0 at full throttle ~300 frames -> ENGINE BLOWN!; cruising at 118 mph then stopping with PUSH TO PUMP after ~1,800 frames (cause TBD).
- `docs/ATARI_RE_SPEC.md` started. No NES build this session; no ROMs rebuilt.
- Same session, review fixes: OPTION from attract -> map with SELECT STARTING TIME (timer 07:00, leg Los Angeles -> Las Vegas); IRQEN=$00 in all 22 snapshots; stick down untested (car was at 0 mph); darker attract demo after the standings screen is unexplained (not the route). Step 2 is partial: end of leg, game over, starting-time flow outstanding.
- User gameplay facts recorded (spec section 3a, to confirm in RE): PUSH TO PUMP = out of gas (keep pressing the trigger to push, speed capped, reach a pump to refuel); stick down = brake, mapped to the NES second button (user decision, G6 input); driving conditions day / night (dark) / snow (white), at least three, depending on in-game time. The dark attract demo after the standings screen is a night drive.

### 2026-12-03 - Stage 1 step 3: disassembly, code/data map, state machine (branch `main`)

- New tools: `tools/atari_coverage.py` (instruction profiler per phase over attract/map/drive/brake/cruise/push/blown/standings/keys/OPTION, plus a self-modifying-code check against the entry image; `tests/data/atari_coverage.json`, 4,149 PCs, 4,117 of them in game code), `tools/disasm_trace.py` (recursive descent from `$A010`/`$8D34`/`$BD24` + coverage PCs, hand names from `docs/atari_labels.json`, listings `docs/atari_disasm_*.txt` + index), `tools/atari_state_trace.py` (sample RAM bytes per N frames, print transitions).
- Result: 5,272 instructions; `$0400-$1FFF` holds no code (the `$06xx` boot PCs were the loader title, filtered out). Only 44 JSR targets: logic is inline code joined by JMP. About 20 SMC sites and 2 BIT skip tricks are listed. The local decoder matches Altirra `disasm()` on 360 live instructions.
- State machine labelled (spec section 5): `frame_wait $A26E` / `frame_logic $A272`, `console_keys $A39F`, START `$A3BE`, SELECT standings blocking loop `$A430` -> `route_accept $BCF5` -> `warm_start $A015`, OPTION `$A4D0`, map `$B7DA`/`$B8A7` (stick picks the next city) / `$B9B8` (fire starts the leg), driving `$A566`/`$A6D2`/`$B7CD`. Mode bytes `$3E`, `$5C`, `$077E` confirmed live (6,000 attract frames; START, OPTION and drive transitions).
- Randomness: a software LFSR at `$5A/$5B` plus POKEY RANDOM at 4 sites (G7 input). Open: tune/arrival path `$A5E4` vs `$A66D` and what `$37/$38` count.
- No ROM built (RE only).
- Correction (same session): the first `drive` coverage run did not test brake/cruise/push. The car had already stopped: a police stop at full throttle in gear 3 (`RADAR WARNING` -> `OK, WISE GUY!!`, `$17`/`$15`). The run was rebuilt with input-named phases + screenshots, plus a separate `police` run (4,252 executed instructions). `$38:$37` is the dashboard timer, not miles. A static SMC scan added 11 sites (38 total). Out of gas / pumping is still not covered.

### 2026-12-03 - Stage 1 step 4: fuel, engine, push and gas stations (branch `main`)

- Found the driving message selector (VBI `$BEEA`, DL LMS `$0A05`, 14 messages via `$8CFC`/`$8D0A`); from it: fuel `$23`, car state `$1B`, station flags `$20`. Static RE of burn (`$A92D`), over-rev (`$A8CA`), dead car (`$A580`), push (`sub_7B50`), station spawn (`$B280-$B2EC`), entry (`$B3CA`), pump (`$A992`); spec section 5a.
- Live traces (`atari_state_trace.py`): the survey `PUSH TO PUMP` was a **blown engine** (fuel `$21` left); empty tank by poke -> OUT OF GAS, coast, push (+1 per trigger press, cap `$10` = 32 mph), station reached steering right after the GAS ON sign, FILL'ER UP?, refill 0 -> `$29` in 326 frames; blown engine by poke repaired at the pump (~128 frames). Dashboard timer ticks every 32 frames.
- Tools: `poke:ADDR:VAL` timeline token (`atari_snapshot.py`); `atari_state_trace.py` frame counter fixed (poke values were counted as frames; the pump-run frames were +1); coverage run `pump` (4,300/5,278 instructions executed now); labels added; listings regenerated. No ROM built (RE only).

### 2026-12-03 - Stage 1 step 4: arrival, timer out, race end, standings, name entry (branch `main`)

- Static RE of `$A566-$A6D2`, `$A9C8-$AAD9`, `msg_select`, `map_frame $B7FD`, `map_select_dest $B8A7-$B968`, `name_entry $BC05`, `sub_7B76`, `sub_8145`, `sub_848F`; then live by poke with `tools/atari_state_trace.py` (logs/shots in `build/state_trace_scratch/`: timerout, arrive, finish, citylim, name, name2).
- Arrival (`$AAD1`, distance `$3A:$39` = miles x10 BCD reaching 0) -> WELCOME tune -> `leg_end $A66D` -> map, carry-over timer, total miles. Fuel not refilled between legs.
- Timer out (`$A5E4`) = game over: `$5C=0`, SORRY tune, status line DISQUALIFIED, unranked standings. Leg miles are still added.
- Race end (`$B945`, route 1 at city `$36`=$0B New York) -> RACE COMPLETED -> standings ranked by ET -> name entry (17 + 4 chars, Backspace deletes) -> SAVE TO DISK? (answered N only) -> PRESS ANY KEY -> warm_start/attract. Status-line text `$0980/$0982` is read as state.
- ET is hours:minutes; avg mph formula checked against the live 606 (834 mi / 0:19 = 2606, low 3 digits).
- Map status line table decoded (14 lines incl. 6 road conditions: snow, fog, condemned, rain, steering test, construction).
- `docs/atari_labels.json` updated (timer_out, arrival, leg_end, race_end_check, final_standings_check, game_over_status, set_status_line, avg_mph, name_entry; zp dist/miles/ET/carry names); listing regenerated. Coverage runs `timeout` and `finish` added to `tools/atari_coverage.py` and run: 4,677 of 5,278 instructions seen executing. Spec section 5b added; sections 4, 5, 5a corrected (SORRY vs WELCOME rule, GAS ON condition, ET units). No ROM built (RE only).
- Correction (same session): the dashboard timer `$38:$37` is **hours:minutes** (one 32-frame tick = one game minute, like ET), not mm:ss; labels/spec 5 and 5a fixed. CITY LIMITS confirmed on screen by poke (`$3A:$39=$13:$50`). `$35` relabelled `stick_block_tbd` (ORed into the map stick read).

### 2026-12-03 - Stage 1 step 4 finished, Stage 2 own-crt0 scaffolding ROM (branch `main`)

- Orchestrated session: two subagents in parallel (Atari RE; NES scaffolding). User chose decision 3a = own NMI/crt0.
- RE: spec sections 5c-5h + 6 (clock/day-night, road conditions via leg table `tools/atari_legs.py`, speed/brake model, police, SELECT STARTING TIME, U.S. Tour end, natural arrival/empty tank via `tools/atari_autodrive.py`; live POKEY table `tools/atari_pokey_capture.py`, random sources, live RAM map `tools/atari_ram_use.py`, pad inputs, PMG summary). New coverage runs night, leg_* x6, tour; 4,875/5,278 instructions seen. `hour_update $ACED` renamed from `timer_out_tail`.
- Stage 2: `src/platform.h`, `src/config.h`, `src/main.c`, `src/nes/{crt0.s,nmi.s,kernel.s,frame.c,testpat.c,nes_frame.h}`, `build.ps1`, `docs/NES_RAM_MAP.md`, `tests/nes_smoke.mjs`, `tests/nes_measure.mjs`, `tests/nes_probe.mjs`, `tests/png.mjs`, `tests/data/nes_stage2_mode*.json`, FEASIBILITY section 5. crt0 adapted from GBDK 4.5.0 source (fake-LCD/deferred ISR/TIM dropped). Kernel X-write timing moved to dot >= 260 (Stage 0 hit dot 254, pixel 254-255 glitch).
- Build: 32,784 B, mapper 30, fixed bank 5,122 B used, ZP 164 free, RAM 818 + 52 free. Free CPU ~17.2k/frame (NMI ~875, A ~10.0k, band 11,681, B ~7.18k). `node tests/nes_smoke.mjs` ALL PASS (re-run by orchestrator). Not yet reviewed by the user.
