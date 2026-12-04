# BUGS & FEATS

Status: `[ ]` open · `[~]` fixed, waiting for the user's playtest · `[x]` confirmed in play by the user · `[-]` stale: not being pursued, kept for reference.
Each entry: who reported it and when, what happens, the cause once known, and what changed (files/functions).

# BUGS

- [x] **Dashboard with square, integer pixels instead of the 1.5x Atari look** (user, 2026-12-04). Mockups first
  (`docs/DASHBOARD_SQUARE.md`, `shots/dashboard/square/`), implement only after the user picks one.
  User picked M1 (1 hi-res px = 1 NES px) with a re-layout: no "fuel"/"radar" labels, vertical fuel gauge, radar
  light only. User then supplied the target layout (`shots/dashboard/square/relayout/manual_relayout*.png`) and
  dropped the low-fuel glyph: fuel marker turns red in the bottom 1/4 of the tank (D26). Built
  2026-12-04 (`assets/nes/dashboard/M1_user/`, `tools/dash_relayout.py`, `src/nes/dash.s`); red at fuel <= 10 of `$2A`
  (NES `$06`); dashboard lines match the user's images 0 px after NES quantisation (10 off-palette pixels in
  `manual_relayout.png` treated as editor slips, crop `d26_off_palette_px_8x.png`). Playtest passed (user, 2026-12-04).

- [x] **Stage 4: layout L1 + dashboard + message line** (agent, 2026-12-04, `roms/road_race.nes`; playtest passed, user 2026-12-04). D24 rule B glyphs,
  D25 dashboard from line 179 (line 178 blank, palette write), needles redrawn at 15 Hz (D21), fuel bar + radar as
  sprites, rpm-box blink as CHR rewrite, message line at lines 30-37 with frame-counter colour; hit moved to line 59.
  Atari dashboard logic `$A8CA-$AA55`, `$BA5A-$BBF8` carried over (BCD without decimal mode). Files: `src/nes/dash.s`,
  `gen/dash_gen.s`, `nmi.s`, `road_live.s`, `tools/nes_road_gen.py`, `tools/dash_g4.py`. Known: 1-line colour streak
  on line 178; test helpers SELECT+up/down/B (message, fuel, radar).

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
