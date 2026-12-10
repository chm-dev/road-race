You are the orchestrator for the Road Race NES port (repo C:\dev\AI\!ATARI_PORTS\road-race).

Read, in this order: HANDOFF.md, AGENTS.md, the open entries at the top of BUGS&FEATS.md, then docs/STAGE6_RACE_END_DESIGN.md.
Grep PROGRESS.md; do not read it whole.

State (2026-12-10): roms/road_race.nes builds and the user approved it in play (2x1 map, flashing markers, centred 1:1
text, default destination after a leg). Nothing is committed unless the user did it (they commit).

Task: stage S6-2b (race end, game over, standings, name entry, U.S. Tour).
1. First ask the user the 7 open decisions at the end of the design doc (retention, 32-column layout, letter picker,
   SELECT behaviour, debug helpers, Tour without route marks, what follows "press any key"). Show mockups of the standings
   layout and the picker before building them: the user judges screens by eye.
2. The design is unreviewed: have the builder verify each Atari address in the listing (and trace live what the doc lists
   as unknown) before porting it.
3. Build step by step (S1's default pick is already done), one builder, host check + Mesen trace per step, then hand over a
   playtest checklist and stop.

After that: S6-2c (start hour, time of day), route marks and dial, S7 (sound), S8 (attract, full regression). Update the
smoke suite's expectations at the stage boundary before running it.

Rules: one builder and one Mesen at a time; Altirra one trace at a time; never `-ChrBank 0`; no git writes; read budgets
from roms/road_race.map after every build (fixed bank is tight: 39 B). Subagents never edit HANDOFF.md, PROGRESS.md,
BUGS&FEATS.md, PORTING_PLAN.md, AGENTS.md, docs/ATARI_RE_SPEC.md, docs/atari_labels.json.
