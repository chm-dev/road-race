> **Superseded (2026-12-10):** the map is now 2x1 with 1:1 centred text. See `STAGE6_MAP_2X1_BUILD.md` and `STAGE6_MAP_TEXT_CENTRED.md`. Kept for history.

# Stage 6: map picture scale options (analysis, 2026-12-09)

Analyst output for the user's complaint "the map is very badly scaled; what options do we have?". **Analysis only:**
no source, build or ROM file changed, no git write, no emulator run. Scratch: `C:\Users\chm2\AppData\Local\Temp\claude\s\239866545312\scratchpad\scale_options.py` (reads the 9 map dumps in `build/state_trace_scratch/`, imports `tools/nes_map_tiles.py` with `-I -B`, writes nothing in the repo). Decision rules D3/D15 are NOT changed here; any change needs the user.

## 1. Aspect: what is assumed and where it comes from

- **Colour clock = 12/7 line heights wide; NES pixel = 8/7 line heights wide; scanline = 1 line height on both machines.**
  Source: `docs/DASHBOARD_SQUARE.md` section "Pixel aspect" (Atari colour clock 12/7 = 1.71, NES px 8/7 = 1.14, line height 1).
  The 8/7 NES pixel is the usual published NES pixel aspect and is consistent with that note. The 12/7 value is taken from
  that note; I did not re-derive it from a TV model, and the repo has no other aspect source (`docs/ATARI_RE_SPEC.md` has no
  aspect/PAR text; `PORTING_PLAN.md` D3 says only "TV-accurate").
- **Consequence:** the D15 rule (1.5 NES px per clock) is exactly the TV-correct horizontal scale: (12/7) / (8/7) = 1.5.
  So the TV-correct rule is: **horizontal NES px per clock = 1.5 x vertical scale**. Any other pair distorts the picture.
- **The Altirra screenshots are not TV-correct either.** `build/state_trace_scratch/cl_map.png` and
  `shots/atari/survey/map.png` are 336 x 224: 2 screenshot px per colour clock, 1 per line (`tools/resample15.py` geometry).
  A picture compared with that raw screenshot looks about 25 % narrower than the screenshot at 1.5 x 1 (192 / 256 = 0.75).
  This is the most likely source of the "squashed" impression. The screenshot proportions are the 2 x 1 option (O6 below).
- Picture on the Atari: 128 clocks x 89 lines (mode E, narrow playfield, `docs/STAGE6_MAP_TILES.md` section 2). TV width
  = 128 x 12/7 = 219.4 line heights, height 89: **TV ratio width/height = 2.465**. Table column "aspect" below is
  (NES width px x 8/7) / (NES height px) divided by 2.465: 1.00 = TV-correct.

## 2. Options (picture only; text and dashboard in section 4)

Tile counts: 8x8 tiles, unique over the 9 map dumps, blank included, worst and best over the 8 vertical phases (picture top
Y0 = 80 + yo). Table split chosen per phase to minimise the larger table. T = `$0000` part, B = `$1000` part.
Horizontal: 1.0x = 1 px per clock at x 64 (16 tile columns); 1.5x = `tools/resample15.py` rule (unchanged); 2x = each clock
copied to 2 px, x 0-255. Vertical: 1x = identity; 2x = each line doubled; 4/3 = nearest source line (`floor((q+0.5) x 89 / 119)`),
an analyst choice not yet in any tool. Vertical 4/3 may not be the best mapping: other mappings were not measured.

| # | option (H x V) | picture px | lines (Y0 82) | aspect vs TV | single table (min-max) | T + B (best phase) | T + B (worst phase) | CHR + NT upload bytes (best / worst) |
|---|---|---|---|---|---|---|---|---|
| O1 | **1.5 x 1 (current, D15)** | 192 x 89 | 82-170 | **1.00 (TV-correct)** | 169-178 | 174 (T 84, B 90) | 181 | 3808 / 3920 |
| O2 | 1.5 x 2 | 192 x 178 | 82-259 (no) | 0.50 (2x too tall) | 269-297 | 279 (T 143, B 136) | 303 | 5488 / 5872 |
| O3 | 2 x 2 | 256 x 178 | 82-259 (no) | 0.67 (1.5x too tall) | 241-297 | 274 (T 139, B 135) | 317 | 5408 / 6096 |
| O4 | 1.0 x 1 | 128 x 89 | 82-170 | 0.67 (2/3 width) | 121-126 | 123 (T 59, B 64) | 127 | 2992 / 3056 |
| O5 | 1.5 x 4/3 (vertical only) | 192 x 119 | 82-200 | 0.75 (1.34x too tall) | 207-222 | 209 (T 106, B 103) | 227 | 4368 / 4656 |
| O6 | 2 x 1 (= raw Altirra screenshot proportions) | 256 x 89 | 82-170 | 1.33 (1.33x too wide) | 192-203 | 199 (T 94, B 105) | 208 | 4208 / 4352 |
| **O7** | **2 x 4/3 (TV-correct, full width)** | 256 x 119 | 82-200 | **1.00 (TV-correct)** | 226-253 | **229 (T 119, B 110)** | 261 | 4688 / 5200 |

Notes on the numbers:
- O1 reproduces the recorded build: single table 174 at yo 2 (`STAGE6_MAP_TILES.md` section 4). The recorded build uses the
  split at NES 128 (97 + 79); the best split here (NES 120) gives 82 + 95. Both fit.
- Upload: the NT part (1024 B) is fixed per upload; CHR = 16 B per tile. Cost estimate 16 cycles per byte, from the recorded
  upload (3,840 B, about 61,000 cycles, about 2 frames, `STAGE6_MAP_SCREEN.md` section 4). Frames at 29,781 cycles each:
  O1 about 2.0, O4 about 1.6, O6 about 2.3, O7 about 2.5 (best) to 2.8 (worst), O3 up to about 3.3. This is a blank-screen
  cost at boot and leg end only (upload runs with the display off); it is not a per-frame cost.

## 3. Fit against the two tables and the vertical screen

- **Tables.** Text (44 new `$0000` tiles, `STAGE6_MAP_TEXT_1X.md` section 4) needs T <= 212. The dashboard block
  (`dash.chr`, 109 tiles) needs B <= 147 if it stays in `$1000`.
  - All options except O3 fit both constraints at the best phase. O3 (2 x 2) fits only at phases yo 0, 2, 4, 6; at yo 1, 3, 5
    and 7 its `$1000` part is 14-15 tiles over with the dashboard (B 161-162 + 109 = 270-271 vs 256), so its table fit is a phase choice.
  - O3 needs two tables: its single table is 241-297, over 256 at most phases. So the 256-tile limit is **not** what rules
    O2 and O3 out; the vertical screen does (below).
  - **If the map has no dashboard** (the current build: the map dashboard is not built, `STAGE6_MAP_SCREEN.md` section 1),
    every option fits the tables at every phase (largest T 164 + 44; largest B 162).
- **Vertical (the real limit).** Stack above the picture: 3 text rows (24 lines) + status line (8) = 32 lines at minimum;
  below: dashboard 4 mode-2 lines (32). With zero gaps, **the picture may be at most 240 - 64 = 176 lines tall with the
  dashboard, or 208 lines without it.**
  - O2 and O3 (178 lines) are **2 lines too tall with the dashboard** (242 lines needed), and fit only without it.
    With the Atari spacing (text 30-63, status 70-77, picture from 82) the picture ends at line 259 and the dashboard would
    need lines 260-291: far over.
  - O1, O4, O5, O6, O7 all fit with the dashboard: O7 uses 82-200 picture + 201-232 dashboard (8 lines spare).

## 4. What each option costs elsewhere

- **Text (1.0x now).** At 2 x the picture, a mode-6 char (8 clocks) is 16 px, so the 1.0x text (8 px cells) would be half the
  picture's scale. Text at 2x needs a new layout (estimate: each glyph two 8-px tiles wide, 2 x 44 = about 88 `$0000` tiles;
  not measured). At 1.5x the text did not fit (`STAGE6_MAP_TEXT.md` section 3c). For O1, O4, O5, O6 the text is unchanged.
- **Status line and the picture's left/right margin:** O7 and O6 use the full 256 px width, so the picture has no margin for
  side text. Text is above the picture, so this is free for the current text band.
- **Vertical 4/3 (O5, O7):** a new resample (nearest line, about every third line doubled). Not visually checked.
  Needs a Mesen screenshot before any decision on look.
- **Rules:** D15 (1.5x, `PORTING_PLAN.md` D3/D15) is the horizontal rule for the picture; O6, O7 and O3 change it for the map.
  O7 keeps the D15 ratio exactly (1.5 = 2 / (4/3)), so it changes the rule's vertical part only if the map gets a vertical scale.
  That is a decision for the user (the rule is "TV-accurate", so the change is a new aspect choice, not a fix).

## 5. Recommendation

- **O7 (2 x 4/3, 256 x 119):** the only option that is both bigger than O1 (area x 1.78, linear x 1.33 wide and x 1.34 tall)
  and TV-correct. It fits both tables at every phase (T 112-134, B 110-136 with the dashboard), fits the screen with
  the dashboard (232 lines), and costs about 2.5 frames of blank upload. Costs: a new vertical 4/3 resample (unchecked look),
  a text re-layout at 2x (about 88 `$0000` tiles, not measured), and a change of the map's horizontal rule from D15 1.5x to 2x.
- **If the user wants the screenshot proportions:** O6 (2 x 1, 256 x 89) fits everything with the same tile range. It is 1.33x
  wider than TV-correct. This is the "matches the Altirra screenshot" option, not the "correct" one.
- **Keep O1 if "correct" is the goal:** it is already TV-correct; the picture is small because it is 96 of 240 lines, not
  because of distortion. Reject O2 and O3 (they cannot fit with the dashboard and are distorted). O4 is the squashed one (2/3 width)
  and only saves tiles. O5 (vertical only) makes the aspect worse at 1.34x.
- A vertical-only change can never be TV-correct at 1.5 x: the correct vertical scale for 1.5x horizontal is exactly 1x.

## 6. Open question for the user

1. Which look: (a) O7 TV-correct and bigger, which changes the map's 1.5x rule to 2 x 4/3 (new text layout needed);
   (b) O6 2 x 1, to match the Altirra screenshot proportions (1.33x wider than TV); (c) keep O1 (TV-correct, small).
2. If (a): is the 4/3 vertical nearest-line resample acceptable, or should the picture use another vertical mapping?
3. Is a map dashboard wanted (it changes the table and the vertical fit: with the dashboard O7 fits, without it everything fits)?

## 7. Files read and measurements

Read: `docs/STAGE6_MAP_TILES.md`, `docs/STAGE6_MAP_TEXT_1X.md`, `docs/STAGE6_MAP_SCREEN.md`, `docs/NES_SCREEN_LAYOUT.md`,
`docs/DASHBOARD_SQUARE.md` (lines 40-100), `PORTING_PLAN.md` (grep for D3, D15, aspect), `docs/ATARI_RE_SPEC.md` (grep for aspect:
no aspect text), `tools/nes_map_tiles.py`, `tools/resample15.py`. Image sizes checked: `build/state_trace_scratch/cl_map.png` 336 x 224,
`shots/atari/survey/map.png` 336 x 224, `shots/map_screen/pending_a.png` 256 x 240. Dumps: `build/state_trace_scratch/*_map_ram.bin`
(9 states, 49,152 B each). Not opened: the picture PNGs beyond sizes.

Measured (scratch script): O1 single 169-178, T/B as in the table; the 174 at yo 2 matches the recorded build. Options O2-O7 as the
table. Fit flags per phase: section 3. Upload bytes: 16 x (T + B) + 1024.

Not measured: text at 2x (estimate only), 4/3 look, night palette, any other vertical mapping, emulator screenshots of any option.
