# PROGRESS — Road Race GB/GBC port (phase 2)

Append-only history for phase 2 (Game Boy Color + DMG). Phase 1 (NES) history: `archive/nes/PROGRESS.md`.
Append new entries with `Add-Content -Encoding utf8` (see `HANDOFF.md`).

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

### 2026-12-21 - Phase 2 implementation complete: GBC + DMG port, verified, awaiting playtest

- Built the full GB/GBC port from the accepted look: 16-bank dual ROM (MBC5+RAM+BATTERY, 262,144 B),
  driving renderer (per-line raster + fast builder), map/live dashboard/markers, final standings/name
  entry/route view, sound state/APU apply, SRAM records, pause PAUSE/RESUME/EXIT, full game flow.
  NES untouched (rebuilt byte-identical SHA-256 `740B57CA...D7977E00`; NES host regression 13/13;
  Mesen 16/16 not rerun — no NES/shared files changed).
- Subagents: renderer (integration, boot-crash cause/fix, fast-builder wiring, banked-call cut,
  upload speedups, full-flow verification, docs/screenshots); perf (fast builder 7.94x GBC / 5.65x
  DMG, host + Gearboy equivalence, wiring recipe); perf-logic (fast byte-op C collision; failed
  mid-task); perf-logic2 (validated sm83 asm road accumulate/geometry/geometry_odd; GBC 23.9 -> 29.9
  fps, DMG 9.0 -> 11.7 fps); screens (implementation, standalone GBC 29/29 + DMG 19/19, docs); sound;
  driveframe; flow; traffic; sprites; assets; scaffold; planner (earlier sessions). Orchestrator:
  coordination, independent verification, archive/handoff docs.
- Final ROM `roms/road_race.gb` SHA-256
  `81D0D0AF753692A4E83BA8D1867EB58EEA71E9C4A09EFDAAAC7D7BCBF6972DD4`; bank 0 15,514/358, bank 9
  15,228/1,156, bank 14 14,212/2,172; WRAM top `$CBFA`; OAM `$CE00`; SRAM `$A000`.
- Verification on the final ROM: `game_full_check` 64/64 GBC+DMG; `game_flow_check` 34/34 GBC+DMG;
  `driving_check` 11/11 GBC+DMG; host suites 14/14; `-Dmg`/`-GbcOnly` variants flow 34/34 each;
  screens standalone 29/29 GBC + 19/19 DMG. Performance: GBC 29.9 fps (2.00 native/game), DMG 11.7
  (5.11); test mode 59.7 fps both; leg start GBC 16 / DMG 29 native frames (LCD off 11/19);
  START->map +13 GBC / +75 DMG. Remaining: DMG START->map black ~1.25 s, DMG ISR 42 % of the frame,
  sound not audibly checked, `flow.c gb_avg_mph` tiny-ET latency edge (test-only).
- Docs/handoff: `HANDOFF.md` rewritten for phase 2; NES root docs moved to `archive/nes/`
  (`HANDOFF`, `BUGS&FEATS`, `PORTING_PLAN`, `PROGRESS`); fresh GB `PROGRESS.md` (this file) with the
  GB entries; `BUGS&FEATS.md` phase-2 entries; `docs/GB_PLAYTEST.md`; `docs/GB_PERF_LOGIC.md`;
  `docs/GB_RENDER_FAST.md` + generator preserved in `tools/gb_render_fast/`; `docs/GB_INTEGRATION.md`
  post-final note; README status; tools/README rows.
- Next: user playtest (`docs/GB_PLAYTEST.md`); fix reported bugs; decide on further performance
  options (2-line raster performance mode, more sm83 asm, faster DMG screen upload, drop DMG); after
  acceptance archive phase-2 docs to `archive/gbc/`. No commits; work in the working tree.

### 2026-12-22 - GBC-only performance milestone: 60 fps reached (DMG parked)

- User playtest of the 12-21 ROM: performance "absolutely unplayable" (~30 fps), road flickers/jagged,
  traffic missing, ignition/brake not working, steering very slow. Direction: drop DMG for now, address
  performance first, defer all other bugs until after the performance milestone. New goal: GBC-only
  60 fps (1 native frame/game), fix the raster/ISR timing as part of it.
- Campaign: renderer (lead; GBC-only build, profile, OAM/sound/VBlank/ISR reorder, timing-safe event
  schedule with perf, main-loop inlines, HRAM table base, traffic-sprite bank fix, gbc_timing_check /
  gbc_profile / gbc_probe tests, docs), perf (GBC-only builder specialization; timing fix
  rf_gbc_timing 2,393→~320 M/f via asm plan + VBlank record-1 copy; verified 2,048-state semantic
  equivalence, host 31,752 + 100k fuzz, 10 pixel states; row-builder target in progress), perf-logic2
  (collision asm: worst-case gb_coll_latches 10,028→7,273 M/call; road_project 1,252→769; steer
  host fix; dual path pending; road/roadside validated), earlier perf-logic (fast C collision).
- Result on the handover ROM `roms/road_race_gbconly.gb` (SHA-256
  `7487F57043C168E24E88B1AA16E948B4BE4F1762A09585E1997631B8628934A2`, 15:43): 600 native = 600/600 game
  frames = 1.000 native/game (59.73 fps); 1200 native = 1199/1200 (59.68 fps); 240-profile busy 31,257
  M/game frame vs 35,112 (~3.86k margin); driven loop 1.00 after leg start. Checks on this ROM:
  driving_check 11/11, game_flow_check 34/34, game_full_check 64/64, host_gb_* 14/14, gbc_timing_check
  PASS (300 frames, 2362 events, max 6 sprites/line, min deadline 248u, type-1 ≤200u, 0 violations; no
  type-0 sampled), generator byte-identical. Orchestrator re-measured 120/120 and 1199/1200
  independently.
- Bugs found/fixed on the way: traffic sprites invisible (sprites.c bank 11 read gb_T1400 across banks
  → $FF; table copied into bank 11), steer host mismatch (fixed, host_gb_drive 216,423/0), flicker root
  cause (HBlank ISR palette events overrun; Gearboy doesn't model mode-3 lockout) fixed by ISR
  reorder + timing-safe schedule; residual no-slack type-0 for the hardware playtest.
- Docs: HANDOFF.md rewritten for the milestone; docs/GB_PLAYTEST.md updated (GBC-only ROM, 60 fps,
  known issues: ignition/brake open+deferred, steering recheck, no-slack type-0, type-0/L-present not
  sampled, DMG parked); BUGS&FEATS.md entries; docs/GB_INTEGRATION.md "GBC PERFORMANCE MILESTONE" +
  handover note; docs/GB_RENDER_FAST.md/GB_PERF_LOGIC.md updated by the agents; PROGRESS (this entry).
- Next: user playtest of the GBC-only ROM; collision dual-path rebuild (extra margin); then the
  ignition/brake/steering bugs; DMG later. NES untouched. No commits.

### 2026-12-22 - Final GBC-only ROM: collision dual path + row trim (8FEF5890)

- Final ROM `roms/road_race_gbconly.gb` SHA-256
  `8FEF5890F2F54959C91FD891845A75C1A7BBF29A967F16FFADD1586BAFD7EA84`, built 15:54:51; supersedes the
  15:43 `7487F570…` ROM. Includes perf-logic2's collision **dual path** (mult==1 single-clock fast loop,
  mult>1 interval path; worst-case `gb_coll_latches` 10,028→7,272 M/call, bank 9 15,977/407 free;
  collision 6,000 GBC + 600 DMG C-vs-asm states 0 fails; host guards all green), perf's **row-build
  trim** (`gb_rf_rows_asm` 1,790→1,630 M/call; render_fast SHA `8356404C…`; generator reproduces
  byte-identically; host 31,752 + 100k fuzz, GBC target 2,048 states 0 fails), plus the renderer's
  sprites/sound/OAM/VBlank/timing-schedule cuts.
- Measurements on the final ROM: 600 native = 600/600 game frames = **1.000 native/game (59.73 fps)**;
  1200 native = 1199/1200 (1.001, 59.68 fps); 240-profile average busy ~30.8k M/game frame vs 35,112
  (~4.3k average margin; HALT 4,347/f). Orchestrator independently re-measured 120-native 120/120 and
  1200-native 1199/1200. Checks: driving 11/11, flow 34/34, full 64/64, host_gb_* 14/14,
  gbc_timing_check PASS (300 frames, 2362 events, max 6 sprites/line, min deadline 248u vs type-1
  ≤200u, 0 violations; no type-0 sampled). Layout: bank 0 15,432/440 free, 9 15,977/407, 11
  12,071/4,313, 12 8,743/7,641, 14 12,922/3,462; WRAM top $CC5F.
- Residual/open: 1 over-budget frame in the 1200-native window (worst crafted heavy state still ~1.3k
  over one-frame budget); rare no-slack type-0 at the road start; the user's ignition/brake report is
  open and deferred; steering feel to be rechecked at 60 fps; DMG parked. Docs updated to the final
  SHA (HANDOFF, BUGS&FEATS, docs/GB_PLAYTEST.md, docs/GB_INTEGRATION.md, docs/GB_PERF_LOGIC.md,
  docs/GB_RENDER_FAST.md). Next: user playtest of the final GBC-only ROM; then the deferred control
  bugs; DMG later. NES untouched; no commits.
