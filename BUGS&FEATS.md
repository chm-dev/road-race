# BUGS & FEATS

Status: `[ ]` open · `[~]` fixed, waiting for the user's playtest · `[x]` confirmed in play by the user · `[-]` stale: not being pursued, kept for reference.
Each entry: who reported it and when, what happens, the cause once known, and what changed (files/functions).

# BUGS

- [x] **Stage 4: live road in the main ROM** (agent, 2026-12-04, `roms/road_race.nes`; playtest passed, user 2026-12-04). Prototype A kernel + road
  logic carried over from `$A566`..`$B412` run live (no trace); runtime zone colours; placeholder speed from A/B,
  hour via SELECT+left/right. Fixed on the way: band pointer high byte `$14` hit mirrored RAM (`rd_reset` now points
  at the NES copy of page `$1400`). Files: `src/nes/road_live.s`, `atari_road.s`, `road.c`, `gen/*`, `src/main.c`,
  `build.ps1`, `tools/nes_road_gen.py`. Known: label text invisible at night (uses horizon colour 3).

- [x] **Prototype A: upper quarter of the road edges and centre stripes flicker** (user, 2026-12-03, `roms/spike_a.nes`).
  Most visible at night. Cause: each of the 3 fixed attribute zones took the band colour by a per-frame pixel-majority
  vote, which flipped on almost every band update; at night the top zone flipped to `$0F` (= ground/road colour), so
  the edges vanished. Geometry (row wrap, half pixels) ruled out: 0.03-0.31 px/frame added flicker.
  Fix: `ZoneColours` in `tools/spike_a_layout.py` (used by `tools/spike_a_gen.py`): reference line per zone (beam
  102/137/172), 5-frame hold, contrast rule (`$2D` instead of `$0F` when the Atari colours differ). Evidence:
  `shots/spike_a_flicker/sheet_night_10-17.png`; FEASIBILITY "Stage 3: prototype A flicker fixes".
- [x] **Prototype A: road edge colour flickers between two shades of red** (user, 2026-12-03, `roms/spike_a.nes`).
  Same cause and fix as above (day zones flipped `$07`/`$06` and `$06`/`$17`; Atari `$34` -> `$06` but `$36` -> `$17`).
  The original has a thin 15 Hz band strobe (~12-line runs); the port's zone vote made it 25-48 lines. Blinks >= 12
  lines: 15.1/s -> 0.51/s (day), 14.1/s -> 0.10/s (night).

- [x] **Prototype A: centre-line stripes look jagged, mainly on a straight road** (user, 2026-12-04, `roms/spike_a.nes`).
  The Atari dash is a straight 1-px column. Port causes: (b) marking rows drew the dash at its natural 1.5x width
  (1,1,2,2 NES px), (c) scroll round-down shifts the left edge every 2 lines when dash pixel k is odd.
  Fix (data only): `MARK_W = 1` in `tools/spike_a_layout.py`: straight dash when k is even (centred car, 1,185 of
  1,271 straight frames). Residual: 1-px zigzag when k is odd (car steered off centre) = whole-pixel scroll limit;
  options (parity row variants: 88 rows/four-screen; kernel parity select: band cycles; sprites) not built.
  Confirmed by the user 2026-12-04; 1-px dashes and the residual accepted. Costs unchanged (CHR 49 -> 48). Shots `shots/spike_a_stripes/`; FEASIBILITY "centre-line stripes".

# FEATURES
