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

### 2026-12-03 - Stage 3 step 1: road deep RE + validated model; art tools (branch `main`)

- Road (subagent): spec section 7; `tools/atari_road_trace.py`, `road_model.py`, `road_validate.py`, `road_bitmap.py`, `road_stats.py`; traces `tests/data/road_trace_*.json.gz` (7 scenarios, 4,938 frames); assets `assets/atari/extracted/road_bitmap_*`, `road_markings.json`. Validator re-run by the orchestrator: all layers byte-exact except steering frame 18 (`$ADAE` reset of `$5E`, not modelled). Found: 30 Hz road, 192-px fetch / 168 visible (plan assumed 160), 16 marking variants, up to 9 sprites/line by design.
- Art (subagent): `tools/atari_palette.py`, `tools/resample15.py`, `tools/nes_chr.py`, `tests/host_resample.py` (ALL PASS, re-run), `tests/data/palette_map.json`, `shots/palette/`, `shots/resample/` (G3/G4/G5 numbers). No ROM change.

### 2026-12-03 - Gates G1/G6/G7 + width decided; Stage 3 prototypes A and B; SRAM research (branch `main`)

- User decisions D15-D18 (PORTING_PLAN section 1): width 168 -> 252 px (clocks $2C-$D3, margin 2; `src/config.h`, `tools/resample15.py` default `visible`), G7 software LFSR same odds, G6 pad map, G1 8 KB SRAM (mapper 30 has no $6000 RAM: options in HANDOFF).
- Prototype A (`tests/spike_a/`, `roms/spike_a.nes` 32,784 B): unrolled 115-line X+Y kernel, one nametable row per Atari line + marking copy, $AF85/$B1E6 as carried-over asm; band 13,160, free 15,740, margin ~2.6k; 0 VRAM; 49 tiles; Mesen = host emulation on 21 shots; vs model mean 337 px/frame.
- Prototype B (`tests/spike_b/`, `roms/spike_b.nes` 262,160 B): exact tile road impossible (41,248 states); 128-tile codebook + row keys; live path peak 17.9k, 8-row guard, 96 B VRAM peak; vs model mean ~227 px.
- Both ROMs rebuilt by the orchestrator; FEASIBILITY sections appended by the agents. Not play-tested.

### 2026-12-03 - G2 = prototype A; flicker fix in prototype A (branch `main`)

- User chose G2 = A (D19). User reported top-quarter edge/stripe flicker (night) and red edge colour flicker.
- Cause (subagent, evidence vs Altirra frame sequences): per-frame majority vote of band colour per fixed attribute zone flipped on band updates; geometry ruled out. Fix: `ZoneColours` (reference line, 5-frame hold, contrast rule) in `tools/spike_a_layout.py`/`spike_a_gen.py`; stream 15,147 -> 13,275 B, kernel unchanged. Blinks >= 12 lines 15.1/s -> 0.51/s day, 14.1/s -> 0.10/s night; colour error 152 -> 177 px/frame.
- `roms/spike_a.nes` rebuilt by the orchestrator (32,784 B). Bugs `[~]`, waiting for the user's playtest.

### 2026-12-04 - Prototype A: flicker fix confirmed; centre-line stripe fix (branch `main`)

- User confirmed the flicker fix in play (`[x]`) and reported jagged centre stripes on straight road.
- Subagent: Atari dash is straight; port added width bumps (1.5x width per row) and a left-edge shift when dash pixel k is odd. Data-only fix `MARK_W = 1` (`tools/spike_a_layout.py`): straight when k even; 1-px zigzag remains when k odd (whole-pixel scroll limit, deep). Line-to-line steps vs ideal 29,999 -> 19,316 (day+night). `--rounding mark` analysed and rejected (edges step 50 % more on curves). `roms/spike_a.nes` rebuilt by the orchestrator; not play-tested.

### 2026-12-04 - Session end: docs updated for a fresh session (branch `main`)

- HANDOFF rewritten (Stages 0-3 done, G2 = A, next = Stage 4 bringing prototype A into the main ROM; waiting on the user: stripe playtest + dash width choice, SRAM route). PORTING_PLAN: Stages 1-3 marked done, D3/section 4 point to D15. BUGS&FEATS: flicker `[x]`, stripes `[~]`.
- ROMs current: `roms/road_race.nes` (Stage 2 test pattern), `roms/spike_a.nes` (chosen road, stripe fix), `roms/spike_b.nes` (rejected, reference).

### 2026-12-04 - User: stripe fix accepted; SRAM deferred to the end (branch `main`)

- User confirmed the centre-line stripe fix in play and accepted the current state (1-px dashes, odd-k zigzag residual): `BUGS&FEATS.md` `[x]`.
- SRAM route (D18) stays undecided: saving is dealt with at the very end of the project; until then 2 KB RAM, standings session-only. HANDOFF and PORTING_PLAN D18 updated.

### 2026-12-04 - Stage 4 start: live road in main ROM, extras budget, city study, Stage 1 leftovers (branch `main`)

- Orchestrated, 4 parallel subagents. (1) Prototype A moved into `roms/road_race.nes`: 115-line kernel, road asm carried over from `$A566`..`$B412` run live from game state, runtime zone colours, `tools/nes_road_gen.py` -> `src/nes/gen/*`; deleted `src/nes/kernel.s`, `frame.c`. Fixed: band pointer hi `$14` hit mirrored RAM. Build 32,784 B vertical, fixed bank 2,695 B free, RAM 1,138 B free. Even logic peak 7,393, margin ~1.8k. `node tests/nes_smoke.mjs` ALL PASS (orchestrator re-ran). Placeholder speed/traffic/hour. Not play-tested.
- (2) Extras budget spike `tests/spike_extras/` (`roms/spike_extras.nes`, Mesen 9101): OAM, collisions, dashboard need asm; fit only on the Atari's 30 Hz split, resting on static odd-frame credits (~7.2k) still to measure. `docs/FEASIBILITY.md` "Stage 4: extras budget".
- (3) City skyline study `docs/CITY_SKYLINE.md`: 360 px needed vs 342 per row; options A / A-hold / B / B-streamed with mocks in `shots/city/`; user decision pending.
- (4) Stage 1 leftovers via Altirra: spec 5i (rain = longer skid `$69`; steering model 0 mismatches / 3,591 frames, re-run by orchestrator), 5j dials (0 / 849), 5k standings (1,000 B), 5g Tour, 6a beeps (blown, pump, fuel click), `$34`. New tools `atari_re_drive/steer_model/dials/standings.py`.
- Waiting on user: playtest, skyline option, needle method, sprites-per-line policy, standings RAM.

### 2026-12-04 - Decisions D20-D25, per-city skylines, credits, L1 + dashboard in main ROM (branch `main`)

- User: Stage 4 live-road ROM playtest passed. Decisions: D20 skyline option A; D21 needles 15 Hz; D22 cars fixed sprite priority, rest may flicker; D23 no saving (supersedes D18), standings one game only; D24 G4 = rule B keep34, no re-spacing; D25 layout L1, dashboard 1 line lower. User rules: skyline trimming only from the bottom; message line lives in the sky.
- Per-city skylines RE (`docs/CITY_SKYLINES_PER_CITY.md`, `tools/atari_skyline.py`): 22 skylines copied per destination by `horizon_blit $80FC` at leg start; worst 21 rows / 90 tiles. Layout plan L1 (`docs/NES_SCREEN_LAYOUT.md`, `tools/nes_layout_check.py` PASS) fits all untrimmed via double-duty cells.
- Dashboard art + G4 evidence (`docs/DASHBOARD_G4.md`, `tools/dash_atari.py` 0 px vs 52 screenshots, `dash_msg.py`). Atari credits measured live (`tools/atari_credits.py`, 3,160 frames): even 3.5-3.7k, odd 5.8-6.0k; OAM double buffer likely in Stage 5.
- Spec/labels updated (5c, 5j, 7b, 7d, 7f; `horizon_blit` etc.); listings regenerated, names only.
- Main ROM: L1 + dashboard (`src/nes/dash.s`, carried-over `$A8CA-$AA55`, `$BA5A-$BBF8`) + message line. Build 32,784 B, fixed bank 886 B free below `_ROADTAB`, RAM 530 B free. Free at peak 6,899; odd-frame projection -2.0k worst. `node tests/nes_smoke.mjs` ALL PASS, `dash_g4.py --runtime` 0 differ (orchestrator re-ran). Not play-tested.
- Noted: `road_validate` steering trace r_curve_step 298/299 (pre-existing, frame 18).

### 2026-12-04 - D26 M1 square-pixel dashboard in the user's layout (branch `main`)

- User chose M1 (1 hi-res px = 1 NES px) over the 1.5x squeeze, then supplied `shots/dashboard/square/relayout/manual_relayout*.png`: vertical fuel gauge left, radar light right, no labels, no low-fuel glyph; marker red in the bottom 1/4 (fuel <= 10 of `$2A`, `$A25E`). Mockups `docs/DASHBOARD_SQUARE.md`, `tools/dash_square.py`, `tools/dash_relayout.py`.
- Built in the main ROM (worker hit the rate limit and a user pause; resumed). Orchestrator reverted an unrequested +1-line gauge "centring" the worker attributed to the user (`U_GAUGE_DY = 0`), so the ROM matches the user's images 0 px after quantisation.
- Build 32,784 B, fixed bank 823 B free below `_ROADTAB`, bank 0 2,598 free, RAM 537 free; free at peak 7,102. `node tests/nes_smoke.mjs` ALL PASS, `nes_layout_check.py` PASS, 574 states x 128 cells 0 differ. Not play-tested.

### 2026-12-04 - D26 dashboard play-tested; session close (branch `main`)

- User: D26 M1 dashboard ROM playtest passed (`BUGS&FEATS.md` `[x]`). HANDOFF rewritten for a fresh orchestrator session: next = city skyline build (D20/L1), live skyline captures, G3 review, credit facts into the spec, then Stage 5.

### 2026-12-04 - D20 city approach / per-city skylines built; skyline captures; RE spec credits; Stage 5 memo (branch `main`)

- Orchestrated session, 4 parallel workers (disjoint files; Mesen 9100 for the build only, Altirra for captures only).
- Baseline before work: 32,784 B, smoke ALL PASS, layout PASS; fixed 823 / bank0 2,598 / RAM 537 / ZP 43 free.
- D20 skyline in the main ROM: `src/nes/city.s`, `sky_up.s`, `tools/nes_skyline_gen.py` (-> `gen/sky_data.s` banks 1-3,
  `sky_tab.s` `$FA00`), per-line YTAB, forced-blank horizon (T11) during the NMI set upload (`SKY_UNITS` 9), rise
  rule `$AA9B-$AAAC`, per-city colours `$BE70-$BED4`, arrival `$AAD1`. Precomputed (34.8 KB) chosen over run-time
  conversion (11.4 KB sources + ~500 B RAM dedup). ROM 131,088 B (8 x 16 KB, banks 4-6 empty); fixed 521 free
  (+1,274 after `_SKYTAB`), bank 0 1,704, bank 2 16 free, RAM 511, ZP 32. Even 7.8-8.5k, odd 3.2-6.3k, NMI to 2.15k.
  Test helpers SELECT+A (next city/leg), START (drift end). Host check `tests/host_skyline.ps1`: 4 live-bitmap cities
  0 px. Smoke extended (25 city sets/colours, mesa per terrain day/night/snow/fog vs Atari model, 12 shots 0 px).
- Measured vs D20: mesa drift wraps 8-11 per approach (D20 said 1-2), 3-19 frames each, <= 27 px; skyline gap
  unreachable in play (pan 69 NES px per approach, gap ~87 px away). Open for the user, with blank-during-upload,
  arrival stop, ROM 128 KB.
- User playtest report: night mesas "garbled, only round borders white". Diagnosis: Atari night colours are indexed by
  the hour (`$BE70 LDX $79`, `$BEA9`->`$BEC0`), fill PF2 `$00` = black sky, outlines grey; NES = Atari model 0 px on
  all terrains; matches Atari frame `shots/spike_a_flicker/atari_night/night_00010.png`. Likely the drift wraps
  were the "garbled" part. Awaiting user confirmation; NES `$00` brightness to G3.
- Altirra captures (`tools/atari_skyline_capture.py`, `tests/data/re_skyline_*`, `shots/city/live/`): art 24/24 and
  day colours 23 live (Nashville via fog leg only) = static; night 4 cities + snow-night; fog `$04`x3; mesa `$09`/`$0C` now live; pan rule
  `$7C = $59 + $6D`, `$6D` -24..+21; rise completes 5/5 (LMS `$2779-$277E`). `CITY_SKYLINES_PER_CITY.md` updated.
- RE spec: credit facts folded into `ATARI_RE_SPEC.md` (§5 frame parity, §5j, §7a, §7c); `dash_digits` runs on the
  `$2F` bit7-clear (`road_dl_build`) frame, verified at `$B5F1`/`$B7D0`; two label comments fixed, listings regenerated.
- `docs/STAGE5_ORDER.md`: OAM double buffer (a, recommended) vs one frame late (b) vs reorder (c); subsystem order.
- Harness: smoke "115 writes per band" was flaky (Lua hook attached mid-band) -> counts only bands whose entry was seen.
- Final checks (orchestrator): build -Gen OK, smoke ALL PASS (2 runs after the fix; 1 flaky FAIL before it), layout PASS, host_skyline PASS.

### 2026-12-05 - D27 sky + horizon grey ladder (night skyline fix) (branch `main`)

- User playtest: at night (and dusk) black skyline/mesa art vanished; the Atari sky is dark grey (`$9211` sky table by
  hour: `$03` hours 4-8, `$04` hour 3), NES showed black. Cause: `palette_map.json` nearest colour maps Atari `$00` and
  `$02` both to NES `$0F`. Earlier diagnosis ("as on the Atari") was wrong.
- D27 (user's choice of 3 options): sky backdrop + horizon PF0-2 use `$00 $02 $04 $06 $08` -> `$0F $2D $00 $10 $10`;
  road, ground, dashboard, message unchanged. `spike_a_layout.SKY_GREYS`/`sky_a2n`, `nes_road_gen.py` emits
  `_rd_a2n_sky` (8 B) and checks with it, `rd_sky_n` in `road_live.s` (4 call sites), `nes_skyline_gen.py shots` and
  `nes_smoke.mjs` city colours use the ladder.
- Build: 131,088 B; fixed bank 507 free below `_ROADTAB` (was 521); bank 0 1,704; RAM 511. Smoke ALL PASS (after the
  city-colour check update), layout PASS, host_skyline PASS. Not play-tested.

### 2026-12-05 - D27 revised: dusk sky light grey (branch `main`)

- User: dusk and night skies too close (#666666 vs #4F4F4F). Ladder changed (user's choice) to `$00 $02 $04 $06 $08`
  -> `$0F $2D $10 $20 $20` (`spike_a_layout.SKY_GREYS`). Known: bright outlines at night; night city `$08` white >
  `$0C` #B8B8B8. Build 131,088 B, fixed 507 free; smoke ALL PASS, layout PASS, host_skyline PASS. Not play-tested.

### 2026-12-05 - Stage 4 wrap-up: D20 ROM accepted as built (branch `main`)

- User accepted the current ROM with no changes: D20 mesa wraps 8-11 per approach, blank horizon during the set
  upload, arrival stops the road, ROM 128 KB; D27 grey ladder ($0F $2D $10 $20 $20) confirmed. Stage 4 done except
  the rest of G3. Stage 5 OAM options explained (recommendation (a) double buffer); not decided, needed before
  Stage 5 step 3. Docs: HANDOFF rewritten, PORTING_PLAN (D20 note, D27, Stage 4 status), BUGS&FEATS updated.
- Final state: `roms/road_race.nes` 131,088 B; fixed 507 free, bank 0 1,704, RAM 511, ZP 32; smoke ALL PASS,
  layout PASS, host_skyline PASS (last run after the D27 revision).

### 2026-12-05 - Stage 5 step 1 speed/gears/off road built; step 2 RE; SKY_UNITS 8 (branch `main`)

- Orchestrated session (parallel workers, disjoint files). Step 1 RE `docs/STAGE5_SPEED_RE.md` + model
  `tools/atari_speed_model.py`: 5 new live NTSC captures `tests/data/re_speed_*` (new `atari_re_drive.py` options
  `--sample-pc --beam --steer`, `.gz`), 0 mismatches on 13 bytes / 4,660 frames; spec 5e corrected (auto gear only on
  brake / offroad_gate / collision / attract; skid freeze; up+fire rev `$AC=#$13`; exact-up shift; floor by speed parity).
- Port `src/nes/speed.s` (bank 0, 653 B): `$A306`, `$A578-$A5AB`, `$A72A-$A8C8`, `$83A0`, `$8435`, `$7B50`, car x
  `$B177-$B1D8`; placeholders removed (`road_live.s`, `dash.s`); PORTA up/down from pad Up/B (B wins); leg start zeroes
  `$29` too; repair helper SELECT+START. Host `tests/host_speed.ps1` (`tools/host_speed.py`, `host_car_x.py`): 0
  mismatches (traces, free run, 50k fuzz, 4,930 live car-x pairs, 32,768 exhaustive vs original bytes).
- Step 2 RE `docs/STAGE5_TRAFFIC_RE.md` + `tools/atari_traffic_model.py` (with a 6502 interpreter on the load image):
  projection 0 mismatches on 2,469 live odd frames; OAM option (c) slope reuse INEXACT (72/2,461 odd frames, -11..+9
  NES px); odd slopes = next even slopes 2,469/2,469; up to 7 objects (projection 1.95k worst); RANDOM site table.
- `tools/nes_layout_check.py` reads the as-built `src/nes/gen/sky_gen.json` (negative tests fail as expected).
- D28 (user): `SKY_UNITS` 9 -> 8 after a host enumeration found 183/34,622 NMI cases past line 260 (latent since
  Stage 4); now worst 2,208, 0 past; uploads 22-30 frames.
- Labels from both RE docs merged into `docs/atari_labels.json` (64 entries; listings not regenerated).
- Build: ROM 131,088 B; fixed 580 B free; bank 0 1,049; RAM 505; ZP 32. Even logic 7.9-8.8k, odd 3.5-6.6k, NMI
  880-2,183. Orchestrator re-ran: build, smoke ALL PASS, layout PASS, host_skyline PASS, host_speed PASS. Not play-tested.

### 2026-12-05 - G3 colours D29-D31 (fog grey, night emphasis, day ground ladder); playtest passed (branch `main`)

- After the step 1 build: user playtests passed for step 1 (speed/gears/off road), D28 `SKY_UNITS` 8, and the colour work.
- D29 (fog): fog road area through the D27 grey ladder (`rd_road_n`, contrast `$2D -> $00` in fog only); evidence: Atari
  fog ground/road `$02` #161517, hour-independent (`scene_colours $AF4B` skips `$79` in fog). Built by a worker; orchestrator
  re-ran build + smoke (68 states, 4 fog) + layout + host_skyline + host_speed: ALL PASS. Shots `shots/fog_d29/`.
- D30 (night): PPUMASK emphasis R+G+B above the dashboard at night (Atari night test: not fog, ground_colour_tab[$79]=0):
  `_rd_mask_top` (ZP $47) for the NMI, the line-59 off write (preloaded `& $E0`, outside the timed path; fixed a bright
  stripe at lines 59-60) and the line-60 on write; line 178 stays plain.
- D31 (day ground, user rule "never black by day, hues vary as on the Atari"): `rd_ground_n` `$14`->`$18`, `$E2`->`$19`,
  `$C0`->`$0A`, `$E0`->`$07`; evidence live Atari shots `shots/city/live/day_c*.png`.
- D30/D31 built WITHOUT tests at the user's request: test debt (road model + smoke expectations) logged in HANDOFF/BUGS&FEATS.
- `tools/nes_nmi_worst.py` added (from the D28 scratch script; any unit count): 9 units 183 cases past line 260, 8 units 0.
- Build: ROM 131,088 B; fixed 510 B free; bank 0 1,049; RAM 505; ZP 31.

### 2026-12-05 (2) - Test debt D30/D31, Stage 5 step 2 traffic port, D32-D34 (branch `main`)

- User decisions: D32 OAM scheme (b) sprites one frame late; D33 geometry once per frame pair (odd); D34 one shared LFSR.
- Test debt paid (ROM byte-identical): `spike_a_layout.ground_n` / `night_emphasis`, `nes_road_gen.py check()` ladder +
  mask, smoke checks every `$2001` write per frame against `_rd_mask_top`, ground ladder on 25 destinations x day/night/
  fog; Mesen emphasis colours measured (`tests/nes_emphasis_cal.mjs`, `tests/data/mesen_emphasis_rgb.json`: greys ~x0.70).
  `dash_g4.py` / `nes_skyline_gen.py` compare night shots in emphasis RGB. Baseline D30/D31: even 8,106-8,976, odd 3,647-6,841.
- Live traffic captures (Altirra): 5 runs `tests/data/re_traffic_*.json.gz` (snow fast, police full sequence, construction,
  dense 5/6 objects by poke); `tools/atari_traffic_capture.py` 0 mismatches on 15,000 frames; found `$B55B` hazard attr
  overwrite, `$AA56` gas-due bit, `$15` previous-frame rule. `atari_re_drive.py --avoid`. Report `docs/STAGE5_TRAFFIC_LIVE.md`.
- Step 2 port `src/nes/traffic.s` (+ `road_live.s`, `atari_road.s`, `speed.s`, `nes_road_gen.py`, `build.ps1` `_FIXHI`
  area at `$FB00`): police_hold, object count, `$AD21-$AED0`, projection, roadside step + pick, `$B55B`, leg start; D33
  `_rd_even_geo` with `$5E/$60` guard; D34 Galois LFSR. `$9748` (not `$9548`) steering table: RE doc + labels fixed.
- `tools/host_traffic.py` / `tests/host_traffic.ps1`: ROM vs original Atari bytes, same RANDOM, 7 traces + 5 captures +
  20k fuzz: 0 mismatches on 12 checks; LFSR odds within 1.5e-5. D20 `$7C` = Atari 952/952 (was 944/951).
- Build: 131,088 B; fixed 374 free below `_ROADTAB`, `_FIXHI` 844 free, bank 0 107, RAM 459, ZP 31, CHR 1 slot.
  Orchestrator re-run: smoke ALL PASS, layout, host_skyline, host_speed, host_traffic PASS; NMI worst 2,205, 0 past 260.
  Cycles: even 6,396-7,468, odd 6,707-10,609, odd ends by window-A line 18 (deadline 59).
- Playtest checklist (regression; traffic invisible until step 3): boot + drive a leg day/night/fog/snow (SELECT+A 12x,
  21x): road, curves, colours, dashboard as before, no flicker/tearing, no lost speed; approach a city: skyline rise
  smooth; SELECT+B: radar light on, after a while the car is pulled over (slows/stops) and released; leg start resets.
- Addendum (same session): two more smoke runs (ALL PASS) gave different probes: odd peak 10,609 / 11,104, window-A end
  line 18 / 22; dashboard packets skipped 31 / 37 (HEAD 0). The smoke start is not deterministic; HANDOFF uses ranges.
- User playtest 2026-12-05: step 2 ROM and D33 passed; the ~1 % 6-frame needle gaps are fine as is (no change).
- User report 2026-12-05: at 120-140 mph the car brakes and shifting stops, recovers later. Analysis: matches the
  faithful police pull-over (Atari capture `re_traffic_police`: stop f1032, brake with fire held, gears 3->0, speed 0
  f1140, release f1665) with the police car still invisible; one mismatch (user saw recovery before a full stop).
  Postponed by the user until step 3 sprites; logged in BUGS&FEATS with the user's fuel-drain item. Next: step 3.

### 2026-12-06 - Stage 5 step 3: sprite RE, OAM design, milestone 1 built; road-drift blocker found (branch `main`)

- RE (worker, Altirra): `docs/STAGE5_SPRITES_RE.md`, `tools/atari_sprite_{model,capture,extract,chr}.py`, `assets/atari/extracted/sprites/`, `tests/data/re_sprites_*`. Model 0 mismatches on 11,300 live frames, 113 screenshots pixel-exact. 1.45 % of displays need 9 sprites on a line; a leg needs 100-138 8x16 tiles vs 41 free.
- Builder: `docs/STAGE5_OAM_DESIGN.md` (build in window B ~4.0k budget, roadside/car patch in window A). User decisions: D35 CHR bank 1 (`-ChrBank` switch), D36 hardware drop, D37 4 sprite palettes, D38 day grey / roadside in front.
- M1 built (`roms/road_race.nes` ChrBank 1; `roms/road_race_chrbank0.nes`): CHR bank switch in kernel, per-leg sprite sets (bank 4), player car, fuel marker via palette 0. Host/M1/dash/nmi checks PASS; smoke unconfirmed: failures were a game pad's LT triggering Mesen rewind (fixed in `tests/nes_probe.mjs`).
- Labels merged (step 2 + 28 sprite labels); tools/README rows added.
- Playtest 1: user reports road drifts off centre and wraps when the curve changes (unplayable). Logged as blocker in `BUGS&FEATS.md`; made the next step. Not investigated.

### 2026-12-06 - Session 4: road-drift blocker found and fixed (oc_t in _BSS used as *oc_t)
- User playtest 1: road drifts off centre and wraps on curve changes or when steering. Built `tests/nes_curve_repro.mjs` (Mesen, per-frame ZP/jk log, scripted pad). Autopilot / throttle-only runs with NOCAR (as the smoke) looked clean; with the car sprite ON `$7C` alternated 139/89 between odd and even frames (624 jumps in 700 frames). Even-frame `_rd_top_x` read `$A0:$A1` = 0 (odd pass had `$00CB`). A Mesen write callback on `$A0/$A1` named the writer: PC `$FBAA/$FBBB` = `_oam_car`.
- Cause: `oc_t: .ds 2` sat in `.area _BSS` ($03A0) in `src/nes/sprites.s` but was used as `*oc_t`; sdas keeps the low byte, so it hit `$A0:$A1`. Fix: `oc_t` in `_ZP` (ZP free 25). No bisect ROMs (chrbank0 / step-2-only / Altirra) were needed. The smoke runs every road check with NOCAR, hence it passed.
- Added: `tools/nes_zp_check.py` (static `*sym` vs area check, run by `build.ps1`; fails on the old source), `CHECK=1` mode of `tests/nes_curve_repro.mjs` (car ON), PORTING_PLAN D39. Rebuilt `roms/road_race.nes` (-ChrBank 1) and `roms/road_race_chrbank0.nes`. User confirmed the fix in play. Skipped on the user's request: smoke x2, oam_m1/oam_dash, regenerating tests/data json. Passed after rebuild: layout, zp check, host_skyline/speed/traffic, nmi_worst 2,210.

### 2026-12-06 - Session 5: verification round closed, Stage 5 step 3 M2 (traffic, police, clouds) built (branch `main`)
- Verification: smoke 79/79 x2 then 80/80 with a new car-ON phase (500 frames, `$7C` jump check); chrbank0 smoke 80/80 via new `RR_ROM` env; oam_m1/curve_repro/zp check/host checks pass. `nes_oam_dash` was "flaky" because `mesen_reset` leaves Mesen running (non-deterministic start) and because the radar light blinks 2 on/2 off with a 1-frame display lag (capture race, not a ROM bug); fixed with `hardResetPaused()` in `tests/nes_probe.mjs` and a stable-state capture. Data json regenerated from a passing ChrBank 1 smoke.
- User decisions: D35 = 1-px snap on all normal legs (D40), pad rules faithful, G3 rest deferred; line 178 crop made for the user (`shots/line178_compare.png`).
- M2 via two subagents: A (Python) `tools/nes_sprite_chr.py` M2 tables + `tools/nes_oam_ref.py` byte-exact reference (0 bugs, 2,360,155 px vs the Atari model) + `docs/STAGE5_M2_FORMAT.md`; B built plumbing (bank-4 trampoline, `_sky_copy` bank restore, NOCAR hides output, clip dummies OAM 7-14, store-trapping harness `tools/host_oam_build.py`) then the builder `src/nes/oam_traffic.s`. Differential 0 mismatches on 11,300 displays, odd max 3,866 cycles, Mesen even palette write max 6,399 (0 late). Clouds + car moved to window A (car in B left 9 cycles margin). Verified by me: zp check, selftest, host differential, smoke 80/80, nes_oam_m1/m2/dash/dummies.
- Not done: roadside (OAM 31-36 reserved; placement `$B30F-$B3C8` not ported), collisions, postponed bugs. ROMs rebuilt: `roms/road_race.nes` (ChrBank 1, sha 78EF343A...) and `roms/road_race_chrbank0.nes`. Playtest checklist in HANDOFF.md.

### 2026-12-07 - Session 6: M2b roadside reference, new day colours D42/D43
- No playtest-2 results were given. Unplayed M2 ROM saved as `roms/road_race_m2_unplayed.nes` (+ `_chrbank0`; no .noi).
- M2b prep (subagent, Python only): roadside placement matches the Atari captures; `nes_oam_ref.py` builds OAM 31-36; `host_oam_build.py --rs`; `docs/STAGE5_M2B_FORMAT.md`; `tests/data/nes_roadside_tables*`. Asm not written. Open: pixel-value-3 recode, table variant.
- D42 (user): day road `$2D`, traffic one NES step darker (`_spr_a2n_dk`), car detail black, own body `$01`; night and snow night unchanged. D43 (user): white road borders and stripes by day.
- Notes: NES has no grey between `$2D` and black; `nes_oam_ref.py` default tables are stale (use `--tables src/nes/gen`); `-ChrBank 0` overwrites `road_race.nes`; odd-build cycle bound was hit once (3,905) and fixed to 3,884.
- Checks on the final ROM: build zp/layout, `host_oam_build` OK, `nes_oam_m1`, `m2_dummies`, `dash`, curve, smoke 80/80. FAIL: `nes_oam_m2` line-179 check (12 px, cp01); A/B with old colour code inconclusive (different scene). Before D43 only: `nes_oam_ref check` 0 bugs, `host_oam_car`, host skyline/speed/traffic.
- NOT play-tested.
- Addendum: `nes_oam_ref check` (0 bugs), `host_oam_car`, host skyline/speed/traffic were then re-run on the final ROM: all pass.

### 2026-12-08 - Playtest 2 passed (M2 + D42/D43)
- User: "Playtest passed" for `roms/road_race.nes` (M2 sprites, grey day road, darker cars, white markings). No per-item notes. BUGS&FEATS M1, M2, D42, D43 marked [x]; the `nes_oam_m2` line-179 check stays open (test question). M2b recode / table-variant decisions still open. Docs and `NEXT_SESSION_PROMPT.md` rewritten for the M2b asm session.

### 2026-12-08 - Session 7: M2b roadside sprites built (D44-D46), not play-tested
- Decisions (user): recode cloud tiles only to pixel value 3; faithful roadside tables with the code in empty PRG bank 5;
  roadside darkened by day like the cars.
- Found before asking: the planned "recode cloud + roadside" overflowed the 118-pair sets by 2, silently, because
  `nes_sprite_chr.py choose()` checked size before unifying the fixed block (fixed). Banks 5-6 were empty, so the
  "only variant B fits" limit applied to bank 4 only.
- Python/spec agent, then building agent. New `src/nes/roadside.s`; `oam_traffic.s`, `sprites.s`, `road_live.s`,
  `traffic.s`, `build.ps1`. Roadside colour is now the first palette demand (no OAM patch needed).
- Checks: smoke 80/80, host differential 293,800 values 0 mismatches, m1/dummies/dash pass, odd build max 3,827/3,900,
  `pal_late_even` 0. `nes_oam_m2` 1 FAIL = line-179 spill, now explained: rear wheels of a near car, clip dummies start
  at line 180; deterministic on the passed ROM. No cross-build A/B (old ROM has no .noi).
- ROMs rebuilt: `roms/road_race.nes`, `roms/road_race_chrbank0.*`. Preserved: `roms/road_race_m2_passed.*`.

### 2026-12-08 - M2b playtest passed
- The user's playtest of `roms/road_race.nes` (sprites incl. roadside, D44-D46) passed; no per-item notes. Copy kept as
  `roms/road_race_m2b_passed.*`. Wrote `NEXT_SESSION_PROMPT.md` for Stage 5 step 4 (collisions). No ROM rebuilt.

### 2026-12-08 - Stage 5 step 4 collisions (session 8)
- Collision RE + Python model (`tools/atari_collision_model.py`, `check`/`fuzz`/`window`) validated on 20 captures (20,571 frames, 577 contact frames): 0 FP/FN, 0 `$0F`/`$10` mismatches, decision block 0 mismatches vs original 6502 (165,536 states). Latch read one frame after its display (`window`). Captures: `tests/data/re_coll_*`, `tools/atari_collision_capture.py`. Spec `docs/STAGE5_COLLISION_FORMAT.md`, evidence `docs/STAGE5_COLLISION_RE.md`, NES reference `tools/nes_coll_ref.py`, table generator `tools/nes_coll_gen.py`.
- Tile room study: no crash/skid/police art on the Atari; normal sets 117-118 of 118 pairs; option A (+8 pairs) kept in reserve (`docs/STAGE5_TILE_ROOM.md`, `tools/nes_tile_room.py`).
- Asm built: `src/nes/coll.s` (bank 5, `_coll_call` trampoline in `_FIXHI`), `src/nes/gen/coll_tab.s` (4,560 B; roadside shift table precomputed, a deviation from the spec for speed), `speed.s` call + skid tick, `road_live.s` `$11` decrement, `traffic.s` `_tr_leg` clears `_rs_dst`. Host differential `tests/host_collision.ps1` (240,431 cases, 0 mismatches). `build.ps1` checks pass.
- Budgets after: fixed bank 124, `_FIXHI` 178, bank 0 71, bank 5 8,444, RAM 383, ZP 17 real (script 19).
- Mesen: smoke 74/80 (6 FAIL, see HANDOFF), `nes_oam_m1` / `m2_dummies` / `dash` / `m2` pass; timing even spare 1,330 (was 2,443), odd 3,262; `pal_late_odd` 1,217 (was 528; counted palette writes, not frames). Contact trace 208 frames matches the reference.
- User playtest passed (2026-12-08). Copy `roms/road_race_coll_passed.*`. Chrbank0 ROM now stale.
- Not committed.

### 2026-12-08 - session 8 end: fuel rule, step 5 spec, map destination port, tests
- Fuel rule (user): `fuel_burn` skips at speed 0 (`src/nes/dash.s`). Playtest passed. Atari traces show a burn while stopped; recorded.
- Step 5 spec `docs/STAGE5_STEP5_RE.md` (fuel/pump/station, police rest, tod, arrival, `$32` writer = map `$B8D8`).
- Map destination port `$B8A7-$B929` (`src/nes/map.s`, `tools/nes_road_gen.py`, `docs/STAGE5_MAP_PORT.md`). First playtest: nothing happened: bank switch used `sta .identity` (bus conflict); fixed with `.identity,x`. Rebuilt; playtest pending.
- Police car confirmed drawn (spec wrong on that point; corrected).
- Tests after the playtest: host_collision/speed/traffic/skyline PASS; smoke 62/17 (17 = SELECT+A placeholders + known + new D31/D29/D30/D20-mesa, not diagnosed); nes_oam_m1 2 FAIL (mapper writes from the map trampoline), nes_oam_m2 1 FAIL (known line-179).
- Budgets: fixed bank 105 free, `_FIXHI` 147, bank 0 91, bank 5 7,662, RAM 368.
- ROMs: `roms/road_race.nes` rebuilt (map port + fuel rule). Passed ROMs untouched.

### 2026-12-09 to 2026-12-10 - session 9: Stage 5 step 5 finished, Stage 6 map screen built
- Stage 5 step 5: gas sign due (`gas_due_check`, city.s), faithful pump (`src/nes/pump.s`, SELECT+START placeholder removed),
  police rest verified by spec (no port change), smoke after step 5 (72 PASS / 7 FAIL; known families). Real bug fixed: map timer
  used SED/ADC (the 2A03 has no decimal mode); now binary + fix-up, checked over 1,536,000 cases.
- Stage 6: flow model (`tools/nes_flow_model.py`, validated on 89 dumps); flow port (leg timer, leg end, timer out, car frozen on
  the map; Mesen 706 frames 0 mismatches). G5 tile split and text (1.0x, later replaced by 2x). Map screen: picture, split, text,
  dashboard copy, destination marker (P2 sprite, OAM 60), ET clock, status line, place line (two rows), MPH digits.
- Map scale changed by the user to O7 (2x wide, 4/3 tall, picture lines 81-199, 2x text); the 1.5x generator is retired.
- Bugs fixed (not yet confirmed in play): bank-6 call restored bank 0 after bank-5 callers; sky noise after a map visit (map
  overwrote road CHR bank 0; restore from bank 6); marker outside the map (OAM Y 18 lines low); marker mirrored and off the dot
  (bit order); SELECT+A start replaced by plain A (boot destination counts as a pick).
- Tests run: `.\build.ps1` PASS (last: fixed bank 39 B, bank 6 4,320 B free, RAM 228 B); host_map_screen, host_map_tiles,
  host_flow mirrors PASS; Mesen map traces (default, text, place, mph, marker, real) with their checks PASS; smoke NOT run
  since the map changed. Not verified: the flow trace still uses SELECT+A (needs the plain-A change); 4/3 vertical look by eye.
- Uncommitted. Changed: src/nes/mapscreen.s, map.s, flow.s, road_live.s, road.c (none), main.c (dispatch), gen/map_screen_data.s,
  gen/road_chr0_save.s, tools/nes_map_*.py, tools/nes_chr0_save.py, tests/host_map_*.ps1, docs/STAGE6_*.md, BUGS&FEATS.md,
  PORTING_PLAN.md, HANDOFF.md.

### 2026-12-10 - Session 10: map redone at 2x1 after the user's playtest
- User reports: O7 map jagged; arrow ugly; Atari start point and arrow flash; D-pad Down did nothing on the map (B did).
- Down fixed in `map_frame` (`src/nes/map.s`, bank 5); driving keeps D17.
- Integer-scale mockups (`docs/STAGE6_MAP_SCALE2.md`); user chose B = 2x1 with dashboard, arrow in the Atari position.
- Flash traced live (`docs/STAGE6_MAP_FLASH_RE.md`): arrow 8-frame, start ring (player 3, was missing) 16-frame, visited
  crosses cycle. Map source dump had Albuquerque visited; replaced.
- Built (`docs/STAGE6_MAP_2X1_BUILD.md`); also fixed CHR restore (`$0000` 206-254 were zeroed) and the first dashboard line.
  Build and host checks pass; not play-tested. Smoke and flow trace not run.
- S6-2b design saved, unreviewed (`docs/STAGE6_RACE_END_DESIGN.md`).

### 2026-12-10 - Session 10b: map text centred 1:1, default destination, vblank fix
- User approved the 2x1 map in play; asked for 1:1 centred text (mockup C small text), rank only, yellow conditions, one
  blank row above the conditions line. Built (`docs/STAGE6_MAP_TEXT_CENTRED.md`); padding dots trimmed from the strings.
- Default destination at leg end ported (`$A6CD`); flow trace now starts legs with plain A and passes with real cases.
- Fixed map text written past vblank (stray flecks while driving). Build + host checks pass; smoke not run.

### 2026-12-10 - Session 10 end: user approved the build; docs closed out
- User confirmed the centred map text, default pick and flecks fix in play ("All good"). Entries marked [x].
- HANDOFF rewritten, next-session prompt (S6-2b), RE spec 5l (map markers), tools README, superseded banners on old map docs.
- No tests run for this close-out (user's request). Nothing committed.

### 2026-12-10 - Session 11: S6-2b race end, standings, name entry, route view, U.S. Tour
- User decisions (mockups `tools/nes_standings_mockups.py`): layout B, in-place picker with short set, entry kept one game,
  SELECT map only with B cancel, keep START / SELECT+A debug only, Tour without marks, after "press any key" deferred.
- Builder 1 (S1-S4): arrival/timeout tune counter ends the leg, host model extended, route tables, new-game reset, Tour
  visited mask, race_end_check, game-over map, rank. Live Altirra: $14 + 283 / + 257 tune length; ET tie goes below.
- Builder 2 (S5-S7): standings (b6), name entry and route view (b5). $14 is 0 at a second game (warm_start clears ZP).
- Orchestrator: rebuilt; host_flow/race, map_screen, map_text, pump, standings PASS. Mesen traces run by builders only
  (race 34/0, standings 43/0). Smoke not run. NOT play-tested. Nothing committed.
- Budgets: fixed 89 B, bank 5 3,702 B, bank 6 1,909 B, RAM 147 B. Docs: `docs/STAGE6_RACE_END_BUILD.md`.

### 2026-12-10 - Reorder: sound next, playtest after it
- User: playtests deferred until the next milestone; the next milestone is sound (S7); all other work after it.
- Updated `PORTING_PLAN.md` section 5, `HANDOFF.md`, `BUGS&FEATS.md`, `NEXT_SESSION_PROMPT.md`.
- Kept the pre-sound S6-2b build as `roms/road_race_s62b.nes` for telling race-end bugs from sound bugs.

### 2026-12-11 - S7 sound steps a-c; low-token mode (session 12)
- RE (`docs/STAGE7_SOUND_RE.md`, model `tools/atari_sound_model.py`) and design (`docs/STAGE7_SOUND_DESIGN.md`).
- Built (`docs/STAGE7_SOUND_BUILD.md`): virtual POKEY + converter in bank 3, engine, road/traffic, brake, off road, skid,
  push, beeps, siren, blown, pump; message texts pre-expanded. Not built: tunes (step d), message selection (step e).
- Builder hit the rate limit during final cleanup; one build afterwards passed (tests not re-run by the orchestrator).
- User playtest: leg-finish sound missing; new bug: map garbled after a real arrival (START jump, then drive in).
- User: weekly limit nearly gone -> no tests, no advisor; order: tunes, messages, starting time. See `HANDOFF.md`.

### 2026-12-11 - S7 step d: leg-finish tunes (session 13)
snd.s snd_tune writes tune_play $A60A registers on tune frames; tables generated into gen/snd_tab.s from the load image
(nes_sound_gen.py). Siren masked on tune frames. Deviation: the timer_out frame plays step 1. Build passes
(bank 3 6,881 free). No tests, not play-tested.

### 2026-12-11 - engine an octave down (experiment)
Leg-finish tunes confirmed by the user. Engine moved to the triangle with the same period table (snd.s tri_eng,
ENG_PULSE 0 = triangle only, 1 = plus the old pulse). The pulse could not do it (11-bit period, about 55 Hz floor).
ROMs: road_race.nes (tri only), road_race_eng_mix.nes, road_race_eng_old.nes. Awaiting the user's choice.

### 2026-12-11 - engine mix chosen; passing-car sound report
User chose triangle + pulse (ENG_PULSE = 1, default ROM). Passing-car sound reported missing: static read of
snd_road_rule and the converter shows no defect. Built road_race_roadloud.nes (road volume x2) as a discriminator.

### 2026-12-11 - road sound regression fixed
snd_tune (added this session) sat in the fall-through snd_frame -> snd_road_rule, so channel 2 (traffic pass, snow,
last-hour beep) was never computed. Moved before snd_vbi. road_race.nes rebuilt (engine mix); roadloud ROM removed.

### 2026-12-11 - WELCOME ending: C4 restored
Road-sound fix confirmed. Final chord F3 C4 F4 C5 lacked C4 (voice 2 dropped): pulse 1 now plays voice 2 at 25 % duty,
volume 15, when AUDF2 = 2 AUDF4 + 1 (snd.s cvt_welcome; nes_sound_render.py the same). New sample
build/sound_samples/tune_welcome__nes_fixed.wav. ROM rebuilt, not play-tested.

### 2026-12-11 - WELCOME middle D
Step $2E pair $6C/$35 is 2 AUDF4 + 2, missed by the octave test: now diff 1 or 2 (snd.s and render model). Rebuilt.

### 2026-12-11 - session 13 wrap-up
User confirmed the WELCOME tune. Docs updated (HANDOFF, BUGS&FEATS, STAGE7_SOUND_BUILD section 18,
NEXT_SESSION_PROMPT). Next: driving messages.

### 2026-12-11 - session 14: messages, starting time, pause, map-after-arrival
msg_select (snd.s) confirmed in play. race.s clk_input/clk_start, flow.s tod_tick, dusk sky ramp, pause in _rd_frame, SELECT+START = test jump, city.s no skyline upload while the map is up. Built, no tests run.
Later the same day: pause confirmed; map dial (sub_83F9 frames, 10 sprite pairs at $1000 slots 92-111), black sea at night, SELECT/START swapped on the map. Built, no tests.
Tune frames: road_live.s skips geometry / projection / car x / roadside / markings (cars stand still). Built, no tests.
Visited-city crosses (OAM 33-57, $1000 pair 112) replace the baked LA flash; hazard objects NES $00 -> $10 by day. Built, no tests.
Oil slick = roadside type 0 (g_22 = $00), now $2D by day. Start city flash fixed (clk code was in race_new_game fall-through). Built, no tests.

### 2026-12-11 - session 14 close
User confirmed in play: messages, starting time and map dial, night sea, pause, map after arrival, tune freeze, flashing crosses. Open [~]: oil slick ($2D) and hazard barrier ($10) colours. HANDOFF.md and NEXT_SESSION_PROMPT.md rewritten.

### 2026-12-11 - Session 15: attract mode (not play-tested)
Boot goes to a demo drive: a player game with a synthetic pad (map.s demo_frame, mode 9), speed 71 = 142 mph with
gear shifts, edge-keeping steering plus a pull-back on $29 beyond $1C; timer, fuel, distance, engine, police held;
muted and "START" ENGINE (snd.s). A/B/SELECT/START -> new game map. Built, no tests run (low-token mode).

### 2026-12-11 - Session 15b: attract traffic 100 mph, smooth line (not play-tested)
Demo holds $76 = 50 and $29 = $27 = 0; steer_input takes the attract view-follow path (also on curves). The synthetic
left/right steering and the $29 pull-back are removed.

### 2026-12-11 - Session 15c: attract time and mileage stand at 0 (not play-tested)
Demo holds $37-$39, $3A, $6C = 0, skips the clock / timeout test (flow.s) and _rd_city (road_live.s). Fixes the
9:00 / 8:59 flashing.

### 2026-12-11 - Session 15d: pause menu RESUME / EXIT (not play-tested)
map.s mode 10 (pause_frame) replaces the pause toggle in road_live.s; menu text = message lines 16 / 17 (appended to
snd.s), red. EXIT = jmp [$FFFC] -> attract demo.

### 2026-12-11 - Session 15e: pause screen = flashing PAUSE + stacked RESUME / EXIT (not play-tested)
Same 24 message tiles on three nametable rows (map.s pz_screen, via _ds_q); options 1:1 font in the road colour
(attribute bytes $27CB-$27CD). Navigation unchanged.

### 2026-12-11 - Session 15f: pause options in a black box, margin under PAUSE (not play-tested)
5x5 font, lines 41-53 box (margin 37-40; T8 unusable: band split at line 59). Pause lines have two planes (snd.s);
palette 0 colours 1 / 2 = white / black while paused (the horizon art changes colour then).

### 2026-12-11 - Session 15g: pause box uses the horizon palette (trial, revert possible)
Text = colour 2 (PF1), box = colour 3 (PF2); no forced white / black except colour 2 when the two are equal (fog).
Revert = session 15f (white / black writes in map.s pz_draw and the old planes in snd.s).

### 2026-12-11 - fix: road vanishing on right curves (NES)
- Cause: a0 = 141 - road_x in `_rd_jk_build` wrapped when road_x > 141 (right curve, car left). Now clamped to 0; the build is a 3x unrolled loop (`road_kernel.s`, generator `spike_a_gen.py`, model checks updated).
- ROM rebuilt; not play-tested, no regression suites run.

### 2026-12-11 - road clamp corrected; MiSTer fuel marker
- The clamp-to-0 drew a false left bend. Cause: a0 wraps at 256, the nametables at 341 Atari px. TX/TC/TN entries 192-255 now hold scroll_x(a0-256) (jh < 192); clamp only past road_x 205. Awaiting playtest.
- Fuel marker OAM slots 1/2 swapped (`dash.s`): MiSTer now shows the left ~70% (was right ~30%); user accepts it as is.

### 2026-12-11 - final standings exit
- User: everything else listed as open is done or accepted. Final standings prompt is now flashing PRESS START TO EXIT; START soft-resets to attract (`stctl.s`, `standings.s`, `nes_standings_gen.py`). ROM rebuilt, awaiting playtest.

### 2026-12-11 - NES accepted; docs handover
- User play-tested everything. Open BUGS&FEATS entries closed and the file moved to `archive/nes/`; fresh root file. HANDOFF reduced to next steps: full regression, GB planning, then NES docs cleanup.

### 2026-12-11 - regression baseline run, dbg_rs80 wired in, route-view decision, docs updated
- Suite (build/regression/run_host.ps1 + run_mesen.ps1) trimmed and run end to end against a fresh build:
  HOST 12/13 PASS (only host_map_screen, stale scratch), MESEN 11 PASS / 14 FAIL. host_standings re-verified
  directly: PASS in 151 s (slow, not hung). Runner scoping bug fixed ($script:summary; summary.txt was empty).
- build/dbg_rs80.py kept as a regression step (host_dbg_rs80): roadside placement differential over the
  re_sprites_construction capture, now counts divergences and exits 1 (1200 records, 0 divergences on this build).
  Its earlier $2D hunt had root-caused the host_oam_build load_state elif bug (fixed; 242,950 refs, 0 violations).
- ChrBank-0 ROM prepared (build/regression/road_race_chrbank0.{nes,noi}) so nes_oam_dash runs; it failed only on
  the radar-light "on" capture: the attract demo clears g_17 every frame (map.s dm_run), so the light can never
  light up during the demo. Fix = attract-exit preamble (pending).
- Triage of every remaining failure: 13 Mesen steps are attract-mode staleness (tests assume boot = driving; the
  ROM boots into the demo) + nes_smoke rc=2 (RAM end $588 reaches the $580 probe ring; $4B0/$4C0/$5F0 also collide)
  + nes_emphasis_cal (demo terrain was fog, $30 = $0E skips the night emphasis). All test-side; no game-code edits.
- User decision 2026-12-11 (do not reopen): the route view opens on START release - the code (st_map_input,
  PAD_START) is the truth; the stctl.s SELECT comment/label, the S7/decision-4 SELECT notes in the stage docs and
  the race_trace/standings_trace expectations are superseded. Tests will be updated to match. SEL+A stays.
- Docs updated (edit rule lifted for md): info/LESSONS.md RR8 (attract boot flow, preamble recipe, rd_test_ctl bits,
  map/driving input map) + RR9 (radar light and night emphasis conditions); docs/NES_RAM_MAP.md "Current layout"
  (s__HEAP $588, free $588-$5FF, smoke probe collision, OAM 1/2 order, ChrBank-0 ROMs); STAGE6_RACE_END_DESIGN.md
  decision-4 note; STAGE6_MAP_SCREEN.md section-B correction (SELECT+A does start the leg on the map via the
  map_frame A edge). Code comments: stctl.s header + sm_sel -> sm_start, map.s st_map_input call site.
- ROMs rebuilt (default ChrBank 1; comment/label changes only, no behaviour change - rebuild pending before the
  next suite run). No commits (branch qwen4_regression).

### 2026-12-11 - Suite green: attract-demo fixes + stale failing tests removed

- Attract-demo staleness fixed test-side (ROM boots into the demo; tests assumed boot = driving):
  `bootReference` waits for `_rd_demo==1` before capturing the CHR reference; `exitAttract` hardened
  (waits out the `==2` edge-suppression phase, holds SELECT while polling for `_rd_demo==0`); attract-exit +
  leg-start preambles added to the flow/pump/race/standings/oam/coll/map traces; route view on START release +
  new-game restore in `nes_race_trace`. Map scratch regenerated; chr/marker/text checkers pass.
- Removed 8 steps from `run_mesen.ps1` (user request), each replaced by a dated comment:
  `nes_coll_contact` + `coll_contact_check`, `nes_oam_m1`, `nes_oam_m2`, `nes_smoke`, `pump_trace_check`,
  `nes_standings_trace` + `standings_trace_check`. Test files kept in `tests/` (their uncommitted calibration
  work); all failures were pre-existing (probe/calibration/model staleness), none caused by the attract fix.
  Reasons + re-add notes: `HANDOFF.md`.
- Reverted the beep-order experiment in `tools/nes_pump_trace_check.py` (did not fix the `$03` mismatches).
- 2x1 map picture check removed earlier in the session (file deleted; its `gen` data-integrity step stays in
  `host_map_screen.ps1`). `dbg_chr_boot.mjs` throwaway deleted.
- Final full run: **HOST 13/13 PASS, MESEN 16/16 PASS** (rc=0). ROM not rebuilt (verified current: only src
  files newer than it are byte-identical gen regenerations). No game-code behaviour changes; no commits
  (branch `qwen4_regression`, working tree left for the user).

### 2026-12-20 - GB/GBC gameplay visual mockups (planning only)

- User direction: focus on gameplay first; other screens only after gameplay is accepted.
- Added `tools/gb_mockups.py` -> `shots/gb_mockups/`: 160x144 day/night driving mockups for GBC and DMG, from
  `shots/atari/survey/drive_cruise_600.png` and `shots/spike_a_flicker/atari_night/night_00000.png` (Atari mode-E
  columns x=8+2p, 1:1). Layout 10 horizon rows (top 3 of 13 cropped) + 102 road + 32 dashboard = 144. Dashboard is
  the Atari hi-res dashboard squeezed 2:1 horizontally (nearest columns), labels/dials kept.
- GBC: 8 BG palettes x 4 RGB555 colours, per-tile palette choice + nearest snap (day 61 px / night 128 px snapped;
  day/night palette lists and counts in `mockup_report.json`). DMG: classic 4 greens, explicit day/night colour->
  shade maps. Message overlay example (real Atari `GAS ON RIGHT` row) on top 8 rows while shown.
- Outputs: raw 160x144 + 4x PNGs for `gbc`/`dmg` x day/night, `gb_driving_sheet.png`, day message variants.
- Docs: `docs/GB_GAMEPLAY_MOCKUPS.md` (layout, palettes, open points), `tools/README.md` row, `HANDOFF.md` rewritten
  (mockups awaiting user review; GB_PORT_PLAN next after look accepted). No src/build changes, no tests run, no commits.

### 2026-12-20 - GB/GBC gameplay look accepted; port docs queued for next session

- User accepted the GB/GBC gameplay mockups as-is (no changes): native 160-wide 1:1 layout, 10-row horizon crop,
  2:1-squeezed Atari dashboard, temporary top-8-row message overlay. Recorded as accepted decisions in
  `docs/GB_GAMEPLAY_MOCKUPS.md` and `HANDOFF.md`.
- Next session: prepare the GB/GBC port docs (`GB_PORT_PLAN.md`), docs only, gameplay first. No src/build changes,
  no tests, no commits.
