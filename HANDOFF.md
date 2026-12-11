# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it).

**Last updated:** 2026-12-11 · **Branch:** `qwen4_regression` (no commits) · NES game play-tested and accepted; this
phase changes **tests/tools/docs only** (game code: comment/label fixes for the route-view decision, no behaviour).

## Current state: NES regression suite — green (host 13/13, Mesen 16/16)

The suite runs from `build\regression\run_host.ps1` (13 steps) and `run_mesen.ps1` (16 steps) against a fresh
`.\build.ps1` output (ROM current: the only src files newer than it are byte-identical gen regenerations).
Logs: `build\regression\{host,mesen}\summary.txt`.

**Attract-demo staleness fixed (was the main Mesen failure):** the ROM boots into the attract demo (~40 frames
after reset, passing `_rd_demo==2` where `dm_prev=$FF` suppresses button edges, into `==1` driving). Test-side
fixes only (LESSONS RR8 pattern): `bootReference` (`tools/nes_map_screen_trace.mjs`) waits for `_rd_demo==1`
before capturing the CHR reference; `exitAttract` (`tests/nes_probe.mjs`) waits out `==2` then holds SELECT
while polling for `_rd_demo==0`; attract-exit + leg-start preambles added to the flow/pump/race/standings/oam/
coll/map traces; route view opens on START release + new-game restore in `nes_race_trace`. Map scratch
regenerated; chr/marker/text checkers pass. `nes_smoke` probe ring moved to `$06F0` (unverified; test removed).

**Removed from the suite 2026-12-11 (user request); test files kept in `tests/` with their uncommitted
calibration work — re-derive models/probes before re-adding:**
- `nes_coll_contact` + `coll_contact_check` — probe records one entry then stops (`_coll_call` never runs again).
- `nes_oam_m1` — mapper/CHR-bank-switch write-count calibration stale.
- `nes_oam_m2` — byte-exact OAM reference stale (roadside entries 31-33); `nes_oam_m2_dummies` stays and passes.
- `nes_smoke` — snapshot-ring probe records no frames (hook/arming issue).
- `pump_trace_check` — `$03` beep byte mismatches the model (fuel logic changed, model not re-derived; a
  beep-order experiment in the checker was reverted). `nes_pump_trace` itself stays and passes.
- `nes_standings_trace` + `standings_trace_check` — new-game-after-standings flow stale; the checker only has
  meaning with a fresh trace, so both go together.
All pre-existing; none caused by the attract fix.

**Earlier this phase:** suite pruning (sound checks + Atari-derived palette comparisons dropped — playtested;
NES-internal palette checks stay); `host_oam_build` `$2D` harness bug fixed; `dbg_rs80.py` wired as
`host_dbg_rs80`; ChrBank-0 ROM prepared (`build/regression/road_race_chrbank0.{nes,noi}`) so `nes_oam_dash`
runs; 2x1 map picture check removed (file deleted, its `gen` data-integrity step kept).

**Decisions not to reopen (2026-12-11):** route view opens on **START release** (code is the truth; the
stctl.s comment/`sm_sel` label and the old SELECT notes were wrong — docs updated). SEL+A stays (map leg start
via the `map_frame` A edge, driving leg-end shortcut). Sound/palette comparisons against the Atari source stay
dropped. No game-code behaviour edits for test purposes.

## Next steps, in this order

1. **Game Boy (GBC and DMG) port planning session.** Output: `GB_PORT_PLAN.md`.
2. **Docs cleanup, after the planning:** move the NES docs into `archive/nes/`, fresh root files.
3. (Optional, later) re-derive the removed tests' models/probes and re-add them to the runners.

## Where to look

| Topic | File |
|---|---|
| Boot / attract / map / input flow, test hooks, radar light, night mask | `info/LESSONS.md` RR8/RR9 |
| RAM layout, smoke probe, OAM order, ChrBank-0 ROMs | `docs/NES_RAM_MAP.md` "Current layout" |
| Route-view trigger (START release) | `docs/STAGE6_RACE_END_DESIGN.md` decision 4 note |
| Suite runners + per-test logs | `build\regression\run_host.ps1`, `run_mesen.ps1`, `build\regression\{host,mesen}\` |
| Roadside differential harness | `build\dbg_rs80.py` (step `host_dbg_rs80`) |

## End of session

Rewrite this file (short), append one `PROGRESS.md` entry without reading it
(`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`), do not edit `AGENTS.md` for status.