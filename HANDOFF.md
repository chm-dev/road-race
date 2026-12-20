# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it).

**Last updated:** 2026-12-20 · **Branch:** `gb-port` (phase 2 work branch; new sessions run here) · **Phase 1 NES accepted; phase 2 (GBC + DMG) gameplay look accepted, port docs next session.**

## Current state

**NES:** play-tested and accepted. Regression suite green against the fresh build (`host 13/13`, `Mesen 16/16`;
runners `build\regression\run_host.ps1`, `run_mesen.ps1`). The only `src` changes newer than the ROM are
byte-identical gen regenerations. Do not reopen NES decisions (route view on START release; dropped sound/palette
comparisons; no game-code behaviour edits for tests). Removed tests and why: see `PROGRESS.md` 2026-12-11 entries.

**GB/GBC gameplay mockups: done and accepted by the user 2026-12-20 (no changes requested).**
`docs/GB_GAMEPLAY_MOCKUPS.md`, `tools/gb_mockups.py`, images in `shots/gb_mockups/` (sheet + raw 160x144 + 4x):
- Driving screen only, GBC and DMG, day and night; not built/tested. Map, standings and name entry not mocked yet.
- **Accepted look (do not reopen):** native 160-px mode-E width at 1:1; 10 horizon rows (top 3 of 13 cropped) +
  102 road + 32 dashboard = 144; Atari hi-res dashboard squeezed 2:1 horizontally (nearest columns), all labels,
  dials and digits kept; messages as a temporary top-8-row overlay (`GAS ON RIGHT` examples).
- GBC: 8 RGB555 palettes x 4 colours, per-tile quantisation (day 61 px / night 128 px snapped); DMG: 4 greens,
  explicit per-colour shade maps. Exact counts/palettes in `shots/gb_mockups/mockup_report.json`.

## Next steps, in this order

1. **Prepare the port docs (`GB_PORT_PLAN.md`) in the next session** — Game Boy (DMG) + Game Boy Color,
   gameplay-first, docs only (no src/build changes yet). Start from the accepted look in
   `docs/GB_GAMEPLAY_MOCKUPS.md`, the NES `PORTING_PLAN.md` / RE docs / tools and the River Raid GB/GBC lessons.
   It must cover the driving screen architecture and budgets (road rendering/update, tiles/CHR/VRAM, CPU, RAM,
   sprites, sound reuse, GBC vs DMG modes), measurements/tests needed before building, and the stages/milestones.
   Other screens (map, standings, name entry) are planned after gameplay.
2. **Docs cleanup, after the port docs:** move the NES docs into `archive/nes/`, fresh root files.
3. (Optional, later) re-derive the removed NES tests' models/probes and re-add them to the runners.

## Decisions not to reopen

- NES: route view opens on **START release** (code is the truth; old SELECT notes superseded). SEL+A stays (map
  leg start via `map_frame` A edge, driving leg-end shortcut). Sound/palette comparisons against the Atari source
  stay dropped. No game-code behaviour edits for test purposes (2026-12-11).
- GB/GBC accepted look (user, 2026-12-20): native 160x144 layout, 10-row horizon crop, 2:1-squeezed dashboard,
  top-8-row message overlay; see `docs/GB_GAMEPLAY_MOCKUPS.md`. Focus gameplay first.

## Where to look

| Topic | File |
|---|---|
| Accepted GB/GBC gameplay look, layout, palettes | `docs/GB_GAMEPLAY_MOCKUPS.md`, `tools/gb_mockups.py`, `shots/gb_mockups/` |
| Phase 1 plan / Atari RE spec / feasibility numbers | `PORTING_PLAN.md`, `docs/ATARI_RE_SPEC.md`, `docs/FEASIBILITY.md` |
| NES boot/attract/map/input flow, test hooks, radar light, night mask | `info/LESSONS.md` RR8/RR9 |
| NES RAM layout, smoke probe, OAM order, ChrBank-0 ROMs | `docs/NES_RAM_MAP.md` "Current layout" |
| NES regression runners + per-test logs | `build\regression\run_host.ps1`, `run_mesen.ps1`, `build\regression\{host,mesen}\` |

## End of session

Rewrite this file (short), append one `PROGRESS.md` entry without reading it
(`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`), do not edit `AGENTS.md` for status.
