# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-04 (end of session) · **Branch:** `main` · **Phase:** 1 (NES). **Stage 4 mostly done: live road, layout L1, D26 dashboard and message line in the main ROM, all play-tested (passed). Decisions D20-D26 taken.**

## Where we are

- **Main ROM `roms/road_race.nes`** (`.\build.ps1 -Gen` = generate + layout check + build): 32,784 B, mapper 30, vertical.
  - Road: prototype A kernel (13,540 cycles const) + Atari road logic carried over as asm (`src/nes/road_live.s`,
    `atari_road.s`: `$A566`..`$B412`, `$7B19`), driven live; runtime zone colours; D15 geometry from `src/config.h`.
  - Layout L1 (`docs/NES_SCREEN_LAYOUT.md`): double-duty NT1 cells (ground copies in `$0000`, art in `$1000`);
    sprite-0 hit line 59 with message-colour restore (line 60 blank); dashboard palettes written on blank line 178.
  - Dashboard **D26** (`src/nes/dash.s`, `assets/nes/dashboard/M1_user/`, `tools/dash_relayout.py --runtime`): user's
    layout, 1 hi-res px = 1 NES px; Atari logic `$A8CA-$AA55`, `$BA5A-$BBF8` carried over (BCD without decimal mode);
    needles 15 Hz; fuel marker + radar light sprites; marker red at fuel <= 10 of `$2A`; on odd frames (`DS_PARITY`).
  - Message line in the sky, lines 30-37, frame-counter colour; message change = CHR rewrite spread over frames.
  - Budgets: fixed bank **823 B free** below `_ROADTAB` (+1,530 after); bank 0 2,598 free; RAM 537 B free
    (`$0300-$05FF`; queue `$0600-$06EF`, test mailbox `$0700-$07FF`); ZP 43; **`$0000` CHR: 2 free tiles (31, 255)**.
  - Cycles: free at peak ~7.1k; even logic 7.4-8.2k, odd 2.9-5.9k; NMI 0.87-2.08k. ~232 of 3,023 frames overrun into the next (guarded, none lost).
  - Placeholders (Stage 5 replaces): speed ramp from A/B, rpm/gear from speed, traffic speed `$76=$45`, start state =
    day trace frame 0; test helpers SELECT+left/right hour, SELECT+up message, SELECT+down fuel -4, SELECT+B radar.
  - Checks: `node tests/nes_smoke.mjs` ALL PASS; `python -I tools/nes_layout_check.py` PASS;
    `python -I tools/dash_relayout.py --runtime` (574 states x 128 cells, 0 differ) and `--check-target` (user images, 0 px after quantisation).
- **Budget outlook** (`docs/FEASIBILITY.md` sections "extras budget", "Atari odd/even credits (measured)", "dashboard + L1", "M1 dashboard (D26)"):
  measured Atari credits even 3.5-3.7k / odd 5.8-6.0k. After porting + extras the odd frame is projected ~2k short in
  the worst case: recover in Stage 5 (fewer message stripes per build, smaller queue). Odd logic will cross the NMI:
  **256 B OAM double buffer likely** (or sprites one frame late). OAM, collisions, dashboard must be asm (C 4-7x slower).
- **City skylines** (D20 option A, `docs/CITY_SKYLINES_PER_CITY.md`, `tools/atari_skyline.py`): 22 per-city skylines
  copied by `horizon_blit $80FC` at leg start; worst 21 rows / 90 tiles; L1 fits all untrimmed. **Not built yet.**

## Next steps

1. **Build the city approach / skyline (D20, L1)**: per-line `YTAB` Y in the horizon kernel lines, skyline mode for
   road lines 83-88, per-leg skyline + mesa upload while the band is blank, per-city day/night/fog colours (spec 5c).
   Watch the `$0000` CHR budget (2 free) and the fixed bank (823 B): new code goes to bank 0.
2. **Live Altirra captures** listed in `docs/CITY_SKYLINES_PER_CITY.md` section 5 (17 static-only cities, night/fog
   colours, skyline pan range with steering, rise completion). Poke recipes are there.
3. **G3 colour review** with the user (screenshots: day/night/fog/snow, zone colours, timer box/mph needle clash in `docs/DASHBOARD_G4.md` section 6).
4. Fold the 4 credit facts into `docs/ATARI_RE_SPEC.md` (`dash_digits` on the dl_build frame; odd-frame `$AF85`
   geometry + `$B07F` projection; shape copy `$B55B` constant 3.2k; `$B508-$B553` every frame).
5. **Stage 5 (driving core)** per subsystem: RE -> Python model on Altirra trace -> asm port -> host check -> Mesen -> playtest.
   Decide the odd-frame work order (OAM double buffer) first.

## Open questions

- `road_validate.py`: `r_curve_step` 298/299 on the steering trace (frame 18, 1 byte, pre-existing); every other layer
  on all 7 traces byte-exact. Likely the sample-after-frame-gate caveat; unexplained.
- 8x16 sprites assumed (traffic cars <= 16 lines tall): Stage 5 must confirm.
- Collision rules from the listing only (player outline vs traffic, missiles 0/3 vs body, 13 player rows): verify live.
- Steering model gaps: left curve with `$5E` bit7 clear, speeds > `$58`. Unknown: police-stop sounds, place-line maths, PMG multiplexing.
- Mid-frame rendering off/on (lines 59-60, 177-178) and kernel dot timing are verified in Mesen only, not on hardware.
- 1-line colour streak on line 178 (palette write) accepted by the user in the D25/D26 playtests.
- `tests/nes_measure.mjs` and `frameProbeLua` in `tests/nes_probe.mjs` are obsolete (smoke uses only `startMesen`/`loadRom`).

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 = NES, phase 2 = GBC + DMG. One shared NES+GB tree behind `src/platform.h`.
- G0 = go: hot logic as carried-over 6502 asm (D8), checked against Python models; no 30 Hz logic.
- **D14** own NMI/`crt0`. **D15** 168 Atari px -> 252 NES px, `x_nes = (((clock-$2C)*3)>>1)+2` (play area).
  **D16** software LFSR with the Atari's odds. **D17** pad map. **D19** road = prototype A.
- **D20** city skyline option A (gap artefact accepted). **D21** needles 15 Hz. **D22** cars fixed sprite priority,
  everything else may flicker. **D23 no saving** (supersedes D18): standings one game only, current route (250 B).
  **D25** L1, dashboard 1 line lower. **D26** dashboard = M1 square pixels in the user's layout (supersedes D24):
  no labels, vertical fuel gauge, radar light only, no low-fuel glyph, marker red at fuel <= 10.
- User rules: skyline trimming (if ever) only from the **bottom**; the message line lives in the sky.
- Default mapper 30; MMC3 is a sub-project. NTSC for all Atari captures. RE per subsystem before porting it.
- **The user runs the playtests.** **No commits** by the agent. **Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, main waits `$A26E` on `$0E`, logic `$A272`, VBI `$BD24`. Beam line = DL line + 8.
- Atari band pointer high byte `$14` lands in NES mirrored RAM: point it at the NES copy of page `$1400` (`rd_reset`).
- Atari fuel tank max `$2A` (`$A25E`), pump refills to `$29` (`$A9B1`). The Atari "fuel bar" is a sliding marker (missile 1).
- Rain "slippery" = longer skid only (`$69`, 17-24 frames).
- Random: software `$5A/$5B` drives road curves (bit-exact); POKEY `RANDOM` drives traffic/scenery.
- Original bug: road markings write past the bitmap to `$4024-$40B4` (avg-mph table).
- Altirra: tools start their own server on `--port` and kill it; one trace at a time; pipe long traces to a file.
- Mesen: port 9100 (main ROM), 9101 (spikes). **Never run two smoke tests at once**: they share `shots/stage4/` and
  give large false pixel failures.
- Orchestrated sessions: subagents get disjoint file ownership and separate emulator ports; the orchestrator rebuilds
  and re-runs checks before reporting, and checks any "user request" a worker cites against what the user actually said.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md` (5 code map, 5a-5k subsystems, 6 inventory, 7 road rendering) |
| Disassembly, hand labels | `docs/atari_disasm_*.txt`, `docs/atari_disasm_index.txt`; names in `docs/atari_labels.json` |
| Measurements, budgets | `docs/FEASIBILITY.md` |
| Screen layout (nametables, CHR, palettes) | `docs/NES_SCREEN_LAYOUT.md` |
| Dashboard | `docs/DASHBOARD_SQUARE.md` (D26, as built); `docs/DASHBOARD_G4.md` (extraction, G3 findings) |
| City skylines | `docs/CITY_SKYLINE.md` (layout options), `docs/CITY_SKYLINES_PER_CITY.md` (per city, captures needed) |
| NES RAM map | `docs/NES_RAM_MAP.md` |
| Plan, decisions D1-D26, gates | `PORTING_PLAN.md` |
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
