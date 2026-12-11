# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; grep it).

**Last updated:** 2026-12-11 · **Branch:** `main` · NES game play-tested and accepted by the user.

## Next steps, in this order

1. **Full NES regression run.** Host checks (`tests/host_*.ps1`) and Mesen suites (`tests/*.mjs`, rules in
   `info/LESSONS.md`) on `.\build.ps1` output. This lifts the "tests off" low-token rule for this step.
   Many tests are stale, so a failure may be the test's fault: the accepted game is the reference.
   Known stale: `host_sound` / `tests/nes_sound.mjs`, `host_oam_build`, `nes_pump_trace`, smoke, `host_traffic`
   (tune frames now skip the road step), `host_standings` (new prompt), and any check of the fuel marker's OAM slots
   (1 and 2 swapped) or the road scroll values (`jk`, scroll table entries 192-255).
   Old traps and decisions: `archive/nes/HANDOFF.md`.
2. **Game Boy (GBC and DMG) port planning session.** Output: `GB_PORT_PLAN.md`.
3. **Docs cleanup, after the planning:** move the NES docs (plan, progress, stage docs) into `archive/nes/` and start
   fresh root files, so they do not get in the way of the GB work.

## End of session

Rewrite this file (short), append one `PROGRESS.md` entry without reading it
(`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`), do not edit `AGENTS.md` for status.
