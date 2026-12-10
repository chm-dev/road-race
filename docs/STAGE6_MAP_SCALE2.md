# Stage 6: map scale, second round (integer scales only), 2026-12-10

User report on the built O7 map: "scaling looks absolutely ugly, pixels jagged and out of place; maybe try 1:1" and
"marker/arrow is jagged and ugly". This is a host-side mockup study. No source, build or asset file changed; no build or
emulator run. Nothing here is built or play-tested.

Script: `tools/nes_map_mockups.py` (`python -I -B tools/nes_map_mockups.py`), output `shots/map_scale2/`.

## 1. Diagnosis of the O7 picture

Measured on the real Mesen shot `shots/map_screen/pending_a.png`:

- **Horizontal is pure 2x.** The shot differs from `np.repeat(2)` + the vertical map in 42 px only, all inside the arrow
  box (x 87-96, lines 159-165). The text is pure 2x too (`halves()`).
- **Vertical 4/3 is the cause.** 30 of the 89 source lines are drawn twice, the rest once (source lines 1, 4, 7, ...,
  43, 45, 48, ..., 87). Diagonals step unevenly and horizontal strokes are 1 or 2 lines thick by position. All 26 city
  crosses have unequal arm and centre heights.
- **Arrow:** 5 player rows on 7 lines (rows 1 and 3 doubled); its X is odd for all 26 visible cities (half a source clock
  off the picture grid); it is white like the city crosses and overlaps the cross by one line, so both merge into a blob.
- What stays at any integer scale: the Atari art itself has 1-clock staircase roads and a crude 5 x 5 arrow.
- Not checked: the user's display settings. A non-integer window scale or a nearest-neighbour 8:7 stretch makes columns
  uneven in every option.

Crop: `shots/map_scale2/diag_o7_vs_integer.png`.

## 2. Mockups

State `cl_map` (FROM Albuquerque, TO St. Louis), compared with `build/state_trace_scratch/cl_map.png`. At 2 x 1 the
modelled picture and players match that screenshot except 130 of 22,784 px (the two flag players, not modelled).
Colours are the port's (`$01 $20 $2D $19`). The dashboard band is the real one from `pending_a.png`, so it shows boot
values. The two flags are not drawn (the port does not draw them either).

| | A: 1 x 1 | B: 2 x 1 | C: 2 x 2 |
|---|---|---|---|
| File | `A_1x1(_3x).png` | `B_2x1(_3x).png` | `C_2x2(_3x).png` and two leg-end variants |
| Picture | 128 x 89, x 64, lines 82-170 | 256 x 89, lines 82-170 | 256 x 178, lines 56-233 |
| Aspect on TV (1.00 = Atari on TV) | 0.67 (narrow) | 1.33 (wide) | 0.67 (tall) |
| Aspect with square pixels, same reference | 0.58 | 1.17 | 0.58 |
| Against the Altirra screenshot (square) | half width | same pixels | same width, double height |
| Text | Atari layout, 24 cells, 1:1 | 2x wide, reflowed (as built) | 2x wide, reflowed |
| Dashboard | yes (line 176) | yes (line 176) | no |
| `$0000` tiles used / 256 | 200 | 241 | 201 |
| `$1000` picture tiles | 0 | 70 (95 slots) | 179 (needs slots the road owns) |
| Mid-picture CHR split | none | line 136 | line 104 |
| Sprite tiles; sprites (arrow + ring); max per line | 4; 2; 2 | 8; 4; 4 | 8; 4; 2 here (4 if arrow and ring share lines) |
| Upload, used tiles only (today's O7 about 6.7 KB on this basis) | 4.3 KB | 6.1 KB | 7.2 KB |

As built, O7 copies the whole 4 KB `$0000` table (7.0 KB total); done the same way, A would be about 5.2 KB.
Add the sprite-0 hit sprite to the per-line count where it shares lines; all are far below 8. `$0000` counts include the
full text set (44 tiles at 1x, 78 at 2x), 39 status glyphs, blank and hit tile, not only the glyphs on screen.

- **No integer pair is TV-correct.** TV-correct needs horizontal = 1.5 x vertical; the first integer pair is 3 x 2 =
  384 px wide. So no further variant is offered.
- **A:** cheapest and keeps the Atari text layout, but the map is small and squeezed. The status line (32 chars x 8 px)
  is twice the picture width.
- **B:** every picture, player and text pixel has the Atari screenshot's shape. FROM/TO need two rows each, because one
  row at 16 px per char does not fit 256 px.
- **C, fit:** pre-leg screen = 5 text rows + status + 178 lines = 226 of 240; the picture ends at line 233, past the
  usual NTSC safe area (231). With both place rows the status row must go, the first place row lands on line 0 (hidden on
  a CRT); the picture stays at 56-233 (`C_2x2_legend_worst`). With 1x text everything including the status fits, picture
  56-233 (`C_2x2_smalltext_legend`), but the text is then small against the picture.
- **C, other cost:** about 80 `$1000` slots beyond today's 110 (road tiles, 32-43 and 122-254). The restore set and the
  picture data each grow by about 1.3 KB; bank 6 has 4,320 B free.
- A and B move the dashboard from line 200 to 176, and both A and B need the split timing re-tuned.

Sheets: `contact_sheet.png` (square pixels, with the Atari and the current O7), `contact_sheet_tv.png` (approximate TV
pixel shapes, smoothed).

## 3. Start point and arrow

- **Start point is Player 3**, a ring `1C 22 41 41 41 22 1C`, top at page offset `tab_9516[from] - 4`, HPOSP3 =
  `tab_94AD[from] + 4`; matches `cl_map.png` on 16 of 16 lit pixels. This corrects `STAGE6_MARKER_RE.md` ("the ring is
  picture colour"). The port does not draw it. Mockups use NES `$35` (Atari `$4C`).
- **Arrow:** P2 bytes `0F 07 07 0D 18`, bit 7 leftmost, 1 source row = `sy` lines, 1 clock = `sx` px, no resampling.
- **Mockups follow the standing rule** (centred under the dot): shift of exactly 3 clocks, top one line below the cross
  (the build overlaps by one line).
- **Both markers blink on the Atari** (`$B85D-$B873`, every map frame): arrow colour `$B0` = `$1C` yellow while
  `frame_ctr & 4` = 0, else `$10` (near black); ring colour `$C5` = `$4C` pink while `frame_ctr & 8` = 0, else `$40`
  (dark). This is why the RE saw "a colour per city" and why the arrow is dark in `map.png`. The port draws a steady
  white arrow and no ring. Read from the disassembly; not traced over frames. Mockups show the steady states.
- **`arrow_variants.png`:** the Atari places the arrow lower left of the city, its tip touching the cross. Atari place in
  yellow (NES `$28`) reads as an arrow; centred in white reads as a blob under the cross.

## 4. Recommendation and questions

1. **B (2 x 1) with the dashboard.** No resampling, same pixel shapes as the Atari screenshot, keeps the dashboard, fits
   the current table and slot layout. Its cost is the 1.33x TV width. A is the choice if narrow and small is preferred.
2. **Arrow: Atari position and Atari colour blink (yellow / dark, 4 frames each), plus the blinking start ring.** The
   position changes the user's earlier "centred under the dot" rule, so it needs the user's yes.
3. Side effects of A or B: the integer vertical scale ends the arrow's per-city 0-1 line offset (HANDOFF open item 6),
   and the dashboard sits at line 176, about 3 lines from the road's (about 179); it could be put exactly there (open
   item 5). The two place rows still fit above the text (lines 8-23), as built. B's distortion (1.33x wide) is smaller
   than A's (1.5x narrow).
