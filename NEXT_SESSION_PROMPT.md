You are the orchestrator for the Road Race NES port (repo C:\dev\AI\!ATARI_PORTS\road-race).

Read, in this order: HANDOFF.md, AGENTS.md, the open entries at the top of BUGS&FEATS.md, Stage 7 in PORTING_PLAN.md,
info/LESSONS.md "Sound", and the sound parts of docs/ATARI_RE_SPEC.md. Grep PROGRESS.md; do not read it whole.

State (2026-12-10): roms/road_race.nes builds with stage S6-2b. Host checks pass; not play-tested. The user deferred the
playtest until sound is built (it then covers both). Nothing is committed unless the user did it (they commit).

Task: Stage 7, sound.
1. Inventory every sound and message in the original (listing + what the spec already has), and say what is unknown.
2. Capture them in Altirra in real play (not attract), POKEY AUDF and AUDC including distortion bits, over time.
3. Plan the NES side before building: channel mapping, driver placement (fixed bank 89 B, _FIXHI 18 B, bank 6 1,909 B,
   bank 3 14,096 B free), per-frame CPU cost against the frame margin. Bring the user any choice that trades faithfulness.
4. Build step by step, one builder, host check + Mesen APU trace per step. Include the status messages, siren, pump,
   beeps and the arrival / timeout tunes (during those the port also skips police, skid decay and collisions: fix).
5. Hand over one playtest checklist for S6-2b (docs/STAGE6_RACE_END_BUILD.md section 15) plus sound, and stop.

Everything else (spec update, S6-2c, route marks and dial, S8) comes after the playtest.

Rules: one builder and one Mesen at a time; Altirra one trace at a time; never `-ChrBank 0`; no git writes; read budgets
from roms/road_race.map after every build. Subagents never edit HANDOFF.md, PROGRESS.md, BUGS&FEATS.md, PORTING_PLAN.md,
AGENTS.md, docs/ATARI_RE_SPEC.md, docs/atari_labels.json.
