# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-04 (late) · **Branch:** `main` · **Phase:** 1 (NES). **Stage 4 in progress: live road in the main ROM built and play-tested (passed); D20-D23 decided; next: credits measurement, dashboard/G4.**

## Where we are

- **Main ROM `roms/road_race.nes`** (`.\build.ps1`): prototype A kernel (115 lines, hit line 62) + road logic carried over
  as asm (`src/nes/road_live.s`, `atari_road.s`: `$A566`..`$B412`, `$7B19`) driven **live** (no trace), runtime zone
  colours, D15 geometry from `src/config.h`, generated data `src/nes/gen/*` by `tools/nes_road_gen.py`.
  `node tests/nes_smoke.mjs` ALL PASS (incl. model check on 38 frozen states, 0 px). `[x]`: playtest passed (user, 2026-12-04).
  - Build: 32,784 B, vertical; fixed bank 2,695 B free below `_ROADTAB`; RAM 1,138 B free; ZP 57 free.
  - Cycles: even logic peak 7,393, odd 1,913, band 13,160, NMI ~850; **projected margin ~1.8k** (spike A said 2.6k; zone rule costs up to 618).
  - Even frames overrun the NMI on ~18 % of frames (as on the Atari); overrun guard in `rd_wait`, no frame lost.
  - Placeholders: speed ramp from A/B, traffic speed `$76=$45`, hour via SELECT+left/right, start = day trace frame 0. Label text invisible at night.
- **Extras budget** (`docs/FEASIBILITY.md` "Stage 4: extras budget", `tests/spike_extras/`): asm needed (C 4-7x slower).
  OAM 2.2-3.5k, collisions 0.13k typ / 2.0k touching, dashboard 2.0k + 1.24k NMI (odd) / rpm needle 1.13k + 0.68k NMI (even).
  Every frame does **not** fit; fits only on the Atari's 30 Hz split (OAM + dashboard on odd frames), resting on ~7.2k
  odd-frame credits counted statically (`$B412`, `$B593`, dashboard PMG copies) — **measure them in Altirra**.
- **City skyline study** (`docs/CITY_SKYLINE.md`, `tools/city_skyline.py`, `shots/city/`): horizon rows need 360 px vs 342;
  **option A chosen (D20)**, but **per-city RE** (`docs/CITY_SKYLINES_PER_CITY.md`, `tools/atari_skyline.py`, 22 skylines
  in `assets/atari/extracted/skyline_c*`) shows 14 of 21 destinations need up to 21 rows (A sized 12) and 90 tiles: D20 to revisit.
  To apply: spec 7d leg names (fog = St. Louis -> Nashville, steering = Dallas -> Houston), 7b skyline rows 41-58 via
  `sub_80FC`, 7f; proposed labels in that doc section 6. Live captures still needed: its section 5.
- **Stage 1 leftovers done** (spec 5i rain/skid + steering, 5j dials, 5k standings, 5g Tour, 6a beeps, `$34`):
  `tools/atari_steer_model.py` 0 mismatches over 3,591 live frames; `tools/atari_dials.py` 0 over 849.
  Atari standings = 4 routes x 10 x 25 B on disk; NES keeps only the current route for one game (D23).

## Waiting on the user

- Stage 4 live-road ROM **playtest passed** (user, 2026-12-04).
- Running: Altirra measurement of odd/even credits.
- **Screen layout plan L1** (`docs/NES_SCREEN_LAYOUT.md`, `python -I tools/nes_layout_check.py` PASS, orchestrator re-ran): worst
  21-row skyline fits **untrimmed** with dashboard (4 tile rows) + message line, no new rows, via dropped debug labels and
  "double-duty" cells (ground-only NT1 cells hold dashboard/message/hit art in `$1000`, ground copies in `$0000`).
  Costs ~0.45k cycles/frame (message colour restore at line 59, hit moves 62 -> 59; dashboard palettes at line 177/178).
  Risks: `$0000` only 9 tiles free; checker must re-run after every `nes_road_gen.py gen`; mid-frame rendering off (OAM, Mesen-only timing).
  Open user call: dashboard pixel row 0 lost on blank line 178 unless the dashboard moves down 1 line.
- User rules (2026-12-04): skyline trimming, if ever needed, only from the **bottom** of the art; the message line is
  inside the sky (Atari beam 37-44 = NES lines 30-37), not a separate area; debug label rows go away.
- **G4 decided (D24): rule B keep34, no re-spacing** (`docs/DASHBOARD_G4.md`, `assets/nes/dashboard/B_keep34/`;
  dashboard extraction 0 px vs 52 screenshots, orchestrator re-ran). G3 issues found there: dashboard needs own palettes
  (mid-frame palette write at line 177/178), message-line cycling colour slot, timer box/mph needle attribute clash.
- Decided 2026-12-04 (`PORTING_PLAN.md`): **D20** city skyline = option A; **D21** needles at 15 Hz; **D22** cars fixed
  sprite priority, everything else may flicker; **D23 no saving at all** (supersedes D18): standings for one game only, 250 B (current route).

## Next steps (after the playtest)

1. Measure the odd-frame credits (`$B412`, `$B593`, dashboard PMG) live in Altirra; confirms the 30 Hz split budget.
2. Stage 4 continued: dashboard tiles + G4 (hi-res rule), message line, G3 colour review with screenshots.
3. Decide zone colours/palette on odd frames (saves ~0.75k on even frames; changes the 5-frame hold count) if margin is needed.
4. OAM double buffer (256 B) only if odd-frame logic crosses the NMI; else build OAM first on odd frames.
5. Route 1-3 map west-direction block (`$35`) is original behaviour: keep (faithfulness) unless the user says otherwise.

## Open questions

- 8x16 sprites assumed (traffic cars <= 16 lines tall): Stage 5 must confirm.
- Collision rules ported from the listing only (player outline vs traffic, missiles 0/3 vs body, 13 player rows): verify live.
- Steering model gaps: left curve with `$5E` bit7 clear, speeds > `$58`. Unknown: police-stop sounds, place-line maths, odometer strip order, PMG multiplexing.
- No decimal mode on the 2A03: carried-over BCD routines (`SED`) need rewriting.
- Kernel dot timing is Mesen-only (7-dot margin after dot 256); real hardware unverified.
- `tests/nes_measure.mjs` and `frameProbeLua` in `tests/nes_probe.mjs` target the Stage 2 ROM: obsolete (smoke uses only `startMesen`/`loadRom`).

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 = NES, phase 2 = GBC + DMG. One shared NES+GB tree behind `src/platform.h`.
- G0 = go: hot logic as carried-over 6502 asm (D8), checked against Python models; no 30 Hz logic.
- **D14** own NMI/`crt0`, `vsync()` unused. **D15** 168 Atari px (colour clocks `$2C-$D3`) -> 252 NES px,
  `x_nes = (((clock-$2C)*3)>>1)+2` for bitmap and PMG. **D16** G7 = software LFSR with the Atari's per-site odds.
  **D17** G6 pad: A throttle, B brake, up shift, START new game, SELECT standings/route, SELECT+left/right starting hour,
  A/B = Y/N, letter picker. **D19** G2 = prototype A. **D20-D23** above (skyline A, needles 15 Hz, car sprite priority, no saving).
- Default mapper 30 unless the user approves otherwise; MMC3 is a sub-project. Per-line Atari colours -> per-tile (G3).
- NTSC for all Atari captures. RE per subsystem before porting it.
- **The user runs the playtests.** **No commits** by the agent. **Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, main waits `$A26E` on `$0E`, logic `$A272`, VBI `$BD24`. Beam line = DL line + 8.
- Atari band pointer high byte `$14` lands in NES mirrored RAM: point it at the NES copy of page `$1400` (`rd_reset`).
- Rain "slippery" = longer skid only (`$69` skid, 17-24 frames); no other grip change.
- Altirra tools start their own server on `--port` and kill it; one trace at a time; pipe long traces to a file (`*> log`).
- Mesen: port 9100 (main), 9101 (spikes); restart Mesen between Lua runs.
- Random: software `$5A/$5B` drives road curves (bit-exact); POKEY `RANDOM` drives traffic/scenery.
- Original bug: road markings write past the bitmap to `$4024-$40B4` (avg-mph table).
- GBDK `set_1bpp_colors` does not link on NES; `png2asset` mishandles shared BG colour 0 on NES (use `tools/nes_chr.py`).
- Orchestrated sessions: subagents get disjoint file ownership and separate emulator ports; the orchestrator rebuilds and re-runs checks before reporting.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md` (5 code map, 5a-5k subsystems, 6 inventory, **7 road rendering**) |
| Disassembly, hand labels | `docs/atari_disasm_*.txt`, `docs/atari_disasm_index.txt`; names in `docs/atari_labels.json` |
| Measurements (Stages 0-4, extras budget) | `docs/FEASIBILITY.md` |
| City skyline options | `docs/CITY_SKYLINE.md` |
| NES RAM map | `docs/NES_RAM_MAP.md` |
| Plan, decisions D1-D19, gates | `PORTING_PLAN.md` |
| Bugs / features | `BUGS&FEATS.md` |
| Rules, toolchain, emulators | `AGENTS.md`; `info/LESSONS.md`, `info/ALTIRRA_BRIDGE_NOTES.md`, `info/MESEN_MCP_NOTES.md` |
| Tools | `tools/README.md` |
| Reference project | `C:\dev\AI\!ATARI_PORTS\river-raid-port` (`archive/nes/` for the NES phase) |

## End of session (keep this cheap)

1. **Rewrite and trim this file.** Update the date, move finished items out, correct the budgets. Delete what is no longer true. Check the size first: `(Get-Content HANDOFF.md).Count` (target ~100; past ~150 trim before adding).
2. **Append one entry to `PROGRESS.md` without reading it.** The closing `'@` must stay at column 0:

```powershell
Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'

### YYYY-MM-DD - Short title (branch `name`)

- What changed and why; ground truth used; build line (ROM size, RAM free); tests run and results.
'@
```

3. Do not edit `AGENTS.md` for status; it holds stable rules only.
