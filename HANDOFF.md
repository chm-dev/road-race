# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-03 · **Branch:** `main` (no commits yet) · **Phase:** 1 (NES), **Stage 1 (survey): step 1 done, step 2 partial (end of leg, game over, SELECT STARTING TIME flow outstanding); next: steps 3-4**

## Where we are

- **Stage 1 spec started: `docs/ATARI_RE_SPEC.md`** (load chain, screens, controls, open questions).
  - Load chain verified live (0 differing bytes): INIT `$0600` = loader title (not game), INIT `$2450` copies
    `$2400-$3FFF` -> `$0400-$1FFF` and `JMP $A010` (= game entry, never returns; hence no RUNAD). `$4000` overlap: both `$00`.
  - Images: `assets/atari/extracted/road_race_mem_*` (as loaded) and `road_race_entry_*` (at `$A010`), with masks.
  - Screens: attract demo, map (START), **map + SELECT STARTING TIME** (OPTION), driving, engine blown, **final
    standings / route select** (SELECT; keyboard Y/N; 4 routes incl. **U.S. Tour** scored in MILES).
    `IRQEN=$00` in every snapshot: keys need `key_raw()`.
- **Gate G0 decided: go** (user, 2026-12-03; `PORTING_PLAN.md` D13 lists the conditions).
- Stage 0 feasibility measured; results in **`docs/FEASIBILITY.md`**. Headline:
  - Atari game work while driving: **~12.5k CPU cycles/frame peak** (logic ~11.9k DMA-free + VBI ~490 + DLI tail ~176), run **every frame**, released by the DLI at line 186, ending ~line 58-63.
  - NES X+Y per-scanline kernel under GBDK: **pixel-exact, stable**, band 11,687 cycles; free **~17.0k** = window A 9.8k (NMI -> band) + window B 7.2k (band -> NMI). Margin ~4.5k only with the logic as carried-over asm.
  - X-only (`$2005`) kernel **ruled out** (fine X applies mid-line).
  - GBDK's NMI does **OAM DMA only while main is inside `vsync()`** -> own NMI/`crt0` (D9) or a vsync split.
  - Atari rewrites up to **59 road-bitmap pixel bytes/frame** (probably the centre dashes): needs a technique in Stage 3 (G2 input).
- Tools: `tools/atari_profile.py`, `tools/atari_screen_writes.py`, `tools/profile_report.py`; NES test in `tests/feasibility/` (not shipped). Data: `tests/data/atari_profile_*.json`, `atari_screen_writes.json`, `nes_kernel_mode*.json`.

## Next steps

Start here next session: `docs/ATARI_RE_SPEC.md` section 4 (open questions), then `PORTING_PLAN.md` Stage 1 steps 3-6.

1. **Stage 1, step 3:** disassembly into `docs/atari_disasm_*.txt` from `road_race_entry_0000_bfff.bin`. `tools/disasm6502.py` is linear only: add code/data separation (follow JSR/JMP/branches from `$A010`, `$8D34`, `$BD24`, plus Altirra history/profiler PCs as extra code roots). Label the state machine (attract / map / drive / standings).
2. **Stage 1, step 4:** sample zero page/state over many frames in real play (`atari_snapshot.py` RAM dumps are a start). First: why the car stopped with `PUSH TO PUMP` in the survey run (cruise after `GAS ON RIGHT`, then 90 left + 180 right steering; cause unknown); refuelling; steering; stick down (**untested**: those shots were at 0 mph); SELECT STARTING TIME flow. Then push on to end of leg / game over / night / police.
3. Stage 1 steps 5-6: inventory (sounds from live POKEY in play, random source, RAM, PMG), finish the spec, inputs to G1/G6/G7. Keyboard Y/N + disk "opposing field" prompt -> G6.
4. Stage 2 (may overlap): scaffolding + the **frame-structure decision 3a** (own NMI/`crt0` recommended vs `vsync()` split) to bring to the user; reserve 306 bytes of page-aligned RAM for the kernel tables.
5. Stage 3 must measure the NES-only extras (horizon split, table build, metasprites, collisions, dashboard VRAM, road markings) against the ~4.5k margin before G2.

## Open questions

- Night/weather, police, gas station, end of leg: not profiled (not reached).
- `$5F` is raw speed (~mph/2); `$1F` gear 0-3. Steering semantics not yet RE'd.

## Decisions not to reopen

- **Phase 1 = NES, phase 2 = GBC + DMG** (user, 2026-12-03).
- **G0 = go** (user, 2026-12-03): hot logic as carried-over asm; per-scanline road = X+Y hblank kernel (X-only ruled out); default mapper; no 30 Hz logic (original runs every frame).
- **Road renderer is chosen by the user after the Stage 3 spike** (per-scanline kernel vs tiles). Do not pick one.
- **1.5x horizontal scale** (160 Atari px -> 240 NES px); game logic stays in Atari coordinates, only the draw layer scales.
- **One shared NES+GB tree** behind `src/platform.h`; only the NES is built in phase 1.
- **GBDK default NES mapper** (mapper 30 header, CHR-RAM); own `crt0` allowed; **MMC3 is a sub-project**, only with the user.
- **Atari routines may be carried over as NES asm** where speed/exactness needs it, checked against the Python model; non-critical code stays C.
- **Per-line Atari colours become per-tile colours**; the per-region compromise is gate G3.
- **NTSC** for all Atari captures. **RE order:** survey first, deep RE per subsystem before porting it.
- **The user runs the playtests.** **No commits** by the agent. **Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; runtime `$0400-$1FFF` is the relocated `$2400-$3FFF`. Read INIT code from the file image (overwritten at run time).
- Snapshots: `python tools/atari_snapshot.py --scenario survey|consol|blown` or `--timeline "..."`; each run starts its own server on `--port`; gear 0 held at full throttle ~300 frames blows the engine, so shift up (t=30/90/150).
- Frame: DLI `$8D34` at beam line 69 (Altirra `beam_y` = DL line + 8), `$8EB3 sty APPMHI` releases main, OS RTI `$C055`; main waits at `$A26E` on `$0E`, logic from `$A272`; VBI `$BD24`.
- Controls: fire = throttle; stick up with fire released = shift up (`$A7DE`, 42-frame lock via `$12`).
- Driving DL `$0A00`: road LMS stride `$60`, 4-byte offset steps, per-line-pair row jump-backs.
- AltirraBridge: `ucycle` in `history()` = CPU cycles without DMA halts; `cycles(n)`+`clock()` reports breakpoint stops; `memsearch` needs bytes. Each tool starts its own server on its own port and kills it.
- Mesen: Lua probe pattern in `tests/feasibility/measure.mjs`; restart Mesen between Lua runs.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec (Stage 1) | `docs/ATARI_RE_SPEC.md` |
| Stage 0 results, G0 | `docs/FEASIBILITY.md` |
| Plan, decisions, gates | `PORTING_PLAN.md` |
| Rules, toolchain, emulators | `AGENTS.md` |
| AltirraBridge, Mesen, Gearboy rules and perf lessons | `info/LESSONS.md` (read the section you need), `info/ALTIRRA_BRIDGE_NOTES.md`, `info/MESEN_MCP_NOTES.md` |
| Tools | `tools/README.md` |
| Reference project | `C:\dev\AI\!ATARI_PORTS\river-raid-port` (`archive/nes/` for the NES phase) |

## End of session (keep this cheap)

1. **Rewrite and trim this file.** Update the date, move finished items out, correct the budgets. Delete what is no longer true instead of annotating it. Check the size first: `(Get-Content HANDOFF.md).Count` (target ~100; past ~150 trim before adding).
2. **Append one entry to `PROGRESS.md` without reading it.** The closing `'@` must stay at column 0:

```powershell
Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'

### YYYY-MM-DD - Short title (branch `name`)

- What changed and why; ground truth used; build line (ROM size, RAM free); tests run and results.
'@
```

3. Do not edit `AGENTS.md` for status; it holds stable rules only.
