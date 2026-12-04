# Dashboard with square (integer) pixels: mockups

2026-12-04, user request: the dashboard should not be scaled to reproduce the Atari look (D15 1.5x, D24 glyphs 8 -> 6
columns) but use whole NES pixels. **Mockups only; nothing in `src/` changes.** The road and horizon stay at D15;
only the dashboard (NES lines 179-210, 4 tile rows, D25) is redrawn. No recommendation is made: no option is better
on every axis.

```powershell
python -I tools/dash_square.py     # ~1 min -> shots/dashboard/square/*.png + dash_square.json
```

Source: the Atari dashboard render of `tools/dash_atari.py` (0 px vs 52 screenshots), for the dashboard values of the
real NES frame `shots/stage4/s0170.png` (`tests/data/nes_stage4_dash.json`). The road part of every mockup is that
frame (lines 0-178). Check: the B_keep34 mockup differs from the real frame by 5 px (the known timer-box / mph-needle
attribute clash, `DASHBOARD_G4.md` 6.3). Counts use the dash_g4 state set (494 states: needles, digits, odometer
roll, rpm-box blink, low-fuel glyphs), with the fuel bar and radar light as sprites as built.

## Pictures (`shots/dashboard/square/`)

| file | content |
|---|---|
| `full_M1.png`, `full_M1a.png`, `full_M2.png` | whole NES screen 256x240 per option |
| `full_B_keep34.png`, `full_current_rom.png` | current dashboard: mockup render / the real ROM screenshot |
| `sheet_dash_3x.png` | dashboard strips x3: Atari (336 hi-res px), B_keep34, M1, M1a, M2 (same values) |
| `sheet_fullscreens_2x.png` | Atari screenshot (another frame), the ROM now, M1, M1a, M2 |
| `sheet_uncropped_3x.png` | M1 and M1a before the 256-px crop, the screen window marked in red |
| `sheet_tv_aspect.png` | all of them at their physical width on an NTSC TV (see "Pixel aspect") |
| `needles_3x.png` | the 44 needle shapes at D15 (now), M1 (2 px per clock) and M2 (1 px per clock) |

## Geometry

The dashboard has only two kinds of art: **mode-2 characters** (hi-res, 2 px per colour clock: ovals, dial faces and
ticks, labels, digits, odometer) and **PMG** on colour clocks (needles, the 3 digit boxes, fuel bar, radar light).
Both must keep the same scale, or the needles no longer fit their dial faces and the digits no longer fit their boxes.
That leaves two integer mappings:

- **M1 "hi-res 1:1"**: 1 hi-res px = 1 NES px, 1 colour clock = 2 NES px. Glyphs keep their 8 columns. The Atari
  window is 336 px; the dashboard art spans hi-res x 11-321 = **311 px**, 55 px more than the screen.
  - **M1** as is: cropped to 256 with the crop start on a multiple of 8, so every Atari char is exactly one NES tile
    (fine X at line 178 can place it anywhere). Cut: **29 px left, 26 px right**.
  - **M1a** elements moved together (per-row profiles, at least 1 blank px between two elements on every row; art,
    order and rows unchanged). The 5 elements are already almost touching on the Atari:

    | element | Atari hi-res x | width | M1a shift |
    |---|---|---|---|
    | fuel (gauge + label) | 11-61 | 51 | 0 |
    | rpm oval (box, label, dial) | 64-148 | 85 | -1 |
    | timer / miles / odometer | 152-191 | 40 | -3 |
    | mph oval (dial, box, label) | 196-277 | 82 | -6 |
    | radar (light + label) | 282-321 | 40 | -12 |

    The packing gains only 12 px: **299 px, cut 21 left, 22 right**. The chars are no longer tile-aligned.
    With shifts on multiples of 8 (tile-aligned, "M1t") nothing can move: M1t = M1.
  - What is lost in both: the "fu" of "fuel" and the left gauge glyphs, the radar circle (M1) and "dar" of "radar".
    **The radar light (M0 at clock `$C2`) is off-screen in both**, and the fuel bar is off-screen below fuel 24 of 42
    (M1) / 16 of 42 (M1a). The ovals, dials and centre block (215 px) fit with room to spare; fuel + radar
    (91 px + gaps) do not.
- **M2 "colour clock 1:1"**: 1 clock = 1 NES px; the 168-clock window at x 44-211 (clock `$80` = x 128, the D15 road
  centre); dashboard on x 49-204, **156 px**, nothing cut. The two hi-res px of a clock are ORed into one NES px
  (taking the left one only would drop half the strokes, as rule A did): glyphs are 4 px wide, strokes merge, the
  digits and the odometer are hard to read ("1600" -> blocks), the 3:1 oval look turns tall and narrow.
- **M3 (not drawn).** The suggested "glyphs at native 8 px, gauges at 1 px per clock" is not a separate mapping: the
  dial faces, ticks and ovals are characters, so "gauges at 1 px per clock" means M2 for those chars, and 8-px digits
  then do not fit the PMG boxes (rpm box 16 clocks = 16 px for 4 digits = 32 px; timer 30 px for 5 chars = 40 px);
  needles at 1 px per clock inside 8-px-glyph dial faces would be half size. Making it work means re-laying out the
  art (a redraw). Every other integer choice is k px per hi-res px with k >= 2 (wider still) or a non-integer
  column rule (what D24 does). So M1/M1a and M2 are the only integer options.

## Pixel aspect: which "square" each option gives

On an NTSC TV a line is the same height for both machines; widths per pixel (line height = 1):
Atari colour clock **12/7 = 1.71**, Atari hi-res px **6/7 = 0.86**, NES px **8/7 = 1.14** (the NES's known 8:7).

| option | NES px per Atari clock | dashboard width vs the Atari on a TV | shape of one source pixel |
|---|---|---|---|
| B_keep34 (now) | 1.5 (D15) | 1.0 (same as the Atari) | a hi-res px is 0.75 NES px: columns drop (1 in 4) or stay, so strokes are uneven |
| M1 / M1a | 2 | **4/3 wider** (cropped) | each hi-res px = one NES px (8:7): the closest to "square, regular" pixels; the art looks horizontally stretched by 33 % (round dials become wide ovals) |
| M2 | 1 | **2/3 as wide** | each clock = one NES px (8:7) while it was 12:7 on the Atari: shapes squeezed to 2/3, and the hi-res detail is gone |

None of them is truly square (1:1) on a TV: NES pixels are 8:7 in every option. "Square" here means **every source
pixel is the same whole number of NES pixels**. M1 meets that for every pixel at 1:1; M2 meets it only by merging
two hi-res px into one. `sheet_tv_aspect.png` shows the physical widths.

## Counts (`dash_square.json`)

Same method for all rows (fuel bar and radar light as sprites; the B_keep34 row gives 99 where the as-built ROM has
101 because the as-built keeps the fuel/radar cells as dedicated slots). M1/M1a counts are for the cropped 256 px
(the cut fuel glyphs and radar are not counted).

| | B_keep34 (now) | M1 | M1a | M2 |
|---|---|---|---|---|
| width on screen | 234 (x 9-242) | 256 (of 311) | 256 (of 299) | 156 (x 49-204) |
| cut | 0 | 29 + 26 px | 21 + 22 px | 0 |
| nametable tile rows | 4 | 4 | 4 | 4 |
| CHR static (non-blank) + dynamic cells | 61 + 38 = **99** (as built 101) | 68 + 41 = **109** | 60 + 48 = **108** | 40 + 28 = **68** |
| CHR with digits as nametable swaps | 178 | **112** (10 shared digit tiles) | 187 | 129 |
| L1 cells used (of 128 in NT1 T14-T17) | 101 | 114 | 118 | 69 |
| BG palettes | 3 | 3 | 3 | 3 |
| 16x16 areas over 3 colours | 1 (timer box / mph needle) | **0** | **0** | 1 (rpm box / rpm needle: 5 colours) |
| rpm-box blink cells | 6 | 8 | 10 | 4 |

**L1 fit.** All options fit the 32x4 double-duty window (every cell there is solid ground in the band). The limit is
CHR: every `$1000` dashboard tile needs a solid-ground copy at the same index in `$0000`, which has the dashboard's
101 copies plus **9 free** = 110 slots.
- M1 109 (CHR-RAM digits) fits with 1 slot to spare; M1 with nametable-swapped digits 112: **2 short**.
- M1a 108 fits (2 spare); its nametable-swap variant (187) does not.
- M2 68: frees about 33 `$0000` slots.
- More slots could come from: the message ground copies are fixed (24), so it would be the `$0000` sprite/free slots
  (only 9) or the horizon pool (32-121; Atlanta's skyline needs 90, the mesa 62). Not checked with
  `nes_layout_check.py`.

**VRAM per update (bytes, CHR-RAM rewrite; mean / max).**

| | B_keep34 | M1 | M1a | M2 |
|---|---|---|---|---|
| rpm needle, step 1 | 15.8 / 32 | 17.8 / 32 | 20.4 / 32 | 15.6 / 32 |
| mph needle, step 1 | 15.6 / 32 | 18.4 / 32 | 18.4 / 32 | 13.5 / 32 |
| one digit (rpm/timer/mph) | 12.0-13.2 / 16 | **8 / 8** (or 1 nametable byte) | 8-14.4 / 16 | 8 / 8 (or 1 NT byte, 66 tiles) |
| odometer, one char roll step | 12.0 / 16 | **8 / 8** | 16 / 16 | 8 / 8 |

Needles keep the max of 4 tiles per step in every option; at M1 the needle is 16 px wide (8 clocks x 2) and its
sweep covers 10-12 cells instead of 8-10. Fuel bar sprite: 2 px wide in M1 (1 in M2, 1-2 now); radar light 4 px
(2 in M2). M1's tile-aligned chars are the only case where the digits become cheap nametable swaps (10 tiles shared by
all three boxes, because every digit sits on the same box colour), which removes the per-digit CHR rewrites.

## What the user decides

1. **M1 / M1a** (regular 1:1 pixels, sharp 8-px glyphs, no attribute clash, cheap digit updates in M1) at the price
   of a dashboard 4/3 wider than the Atari's: **43-55 px do not fit**; the fuel gauge and radar are cut, the radar
   light and low fuel levels are off-screen. To use it, something must give: allow fuel and radar to be moved or
   re-laid out (a redraw), accept the cut, or keep fuel/radar elsewhere (not drawn here).
2. **M2** (fits easily, 68 tiles, frees `$0000` slots) at the price of 4-px glyphs: unreadable digits, squeezed
   shapes; it also keeps one attribute clash (rpm needle over the rpm box).
3. **Keep B_keep34** (D24): Atari width and proportions, 6-px glyphs with uneven strokes.

## M1 re-layout (user choice)

2026-12-04, user: M1 (1 hi-res px = 1 NES px, 1 colour clock = 2 NES px) with a re-layout: no "fuel" / "radar"
labels, a **vertical** fuel gauge, the radar as its ring + light only. The rpm oval, the centre block and the mph
oval are the M1 art unchanged (hi-res x 64-277, 214 px, chars on the NES tile grid). **Mockups only.**

```powershell
python -I tools/dash_relayout.py   # ~1 min -> shots/dashboard/square/relayout/*.png + dash_relayout.json
```

### The vertical gauge

On the Atari the "fuel bar" is a **moving marker**, not a filled bar: missile 1, 2 clocks (4 hi-res px) x 10 lines
(beam 190-199), at x = fuel/2 + `$34`, sliding over the gauge chars (two cups and three ticks, hi-res x 19-58, 8
lines). Marker travel + art = hi-res x 16-61 = 46 px = 23 clocks.

- **A pixel-exact 90-degree turn at M1 scale is 46 lines: it does not fit the 32 dashboard lines** (the art alone
  is 40). `gauge_rotation_4x.png` shows it against the 32-line limit.
- **Used: "R2"**. Turned 90 degrees counter-clockwise (full = top, empty = bottom), with **1 colour clock = 1 NES
  line** along the gauge and **1 Atari line = 1 NES px** across it. The two hi-res px of a clock are ORed, as in M2.
  The pixels are still integer. The marker moves 1 line per 2 fuel units, exactly as it moves 1 clock on the Atari.
  Size: **23 lines x 10 px**. The cups and ticks are BG (8 px wide); the marker is 10 px x 2 lines, so it overhangs
  the cups by 2 px, as on the Atari, where it hangs 2 lines below them.
  - On a TV the gauge is about half as long, relative to its width, as the Atari's. A redraw could fit 1:1 pieces
    (cups 10 + ticks 2 each, gaps cut to 1 px = 30 lines), but then the marker steps no longer match the Atari's.
    Not drawn.
- **Low-fuel glyphs** `$3A/$3B` (pump + "!", 10 x 8 px) stay upright at M1 scale. They are shown/hidden every 8
  frames (frame bit 3) below 8 units, as a 2-byte nametable swap (2 cells; off = blank tile 0).
- The marker and radar light are drawn **behind BG** in the mockups: the grey art stays visible over them. The Atari
  shows those pixels as `$1A`/`$4A`, which the NES cannot add.
- The **fill-bar alternative** (the last strip of each sheet) is not the Atari's behaviour. It needs 4 sprites
  (2 x 2 8x16) plus masking or tiles for each height. The marker needs 2 sprites (one 8x16 pair, drawn twice 2 px
  apart).

### Variants (all fine X 0, core chars tile-aligned)

| | A | B | C |
|---|---|---|---|
| layout | fuel left (gauge x 8-17 + glyph under it, lines 24-31); core x 24-237; radar ring top-right beside the mph oval (x 236-247, rows 0-7) | core x 8-221; right: ring on top (x 224-235), gauge under it (lines 9-31), glyph beside the gauge's empty end (x 236-245) | fuel left as A; core x 24, **mph oval +8 px**; ring between the centre block and the mph oval (x 154-165, rows 0-7) |
| content on screen | x 8-247 | x 8-245 | x 8-245 |
| in the outer 8 px | 0 px (the gauge starts at x 8, exactly on the edge) | 0 px (the rpm oval starts at x 8) | 0 px (the gauge starts at x 8) |
| CHR static (non-blank) + dynamic | 63 + 43 = **106** | 64 + 43 = **107** | 65 + 43 = **108** |
| CHR, digits as nametable swaps (10 shared digit tiles) | 109 | 110 | 111 |
| `$0000` ground copies (101 + 9 free = 110) | fits, 4 spare (NT digits: 1 spare) | fits, 3 spare (NT digits: 0 spare) | fits, 2 spare (**NT digits: 1 short**) |
| L1 cells used (of 128) | 111 | 112 | 112 |
| BG palettes / 16x16 areas over 3 colours | 3 / 0 | 3 / 0 | 3 / 0 |
| sprites | marker 2 + light 1 = 3 | 3 | 3 |
| max sprites per line (dashboard) | **3** (6 lines where the light and the gauge share lines) | 2 | 3 (6 lines) |
| radar light as BG instead (palette check) | needs a **4th** palette: no | **fits** (3 palettes, +2 cells, 2 NT bytes per blink; CHR 109, NT digits 112: 2 short) | 4 palettes + 1 area over 3: no |
| VRAM per update (mean / max bytes) | rpm needle 17.8 / 32, mph needle 18.4 / 32, digit or odometer step 8 / 8 (or 1 NT byte per digit), glyph 2 NT bytes, marker/light 0 (OAM) | same as A | rpm as A; **mph needle 22.7 / 48** (the +8 px shift moves the oval across the 16x16 attribute grid, which changes palette orders); rest as A |

The dynamic cells are the same as in M1: needles 10 + 12, rpm-box blink 8, digits 2 + 4 + 3, odometer 4. The
low-fuel glyph adds 2. The counts use the same method as above (see the 99 / 101 note): the as-built style of
dedicated fuel/radar cells is not needed here, because both are sprites.

**Sprites per line (D22).** The player car ends at beam `$B6` (about NES line 176) and the band ends at 178, so no
car sprite reaches the dashboard lines 179-210. The dashboard sprites are alone there: at most 3 per line (A, C) or
2 (B), far below 8.

### Pictures (`shots/dashboard/square/relayout/`)

| file | content |
|---|---|
| `full_A.png`, `full_B.png`, `full_C.png` | whole NES screen (road from s0170, the frame's dashboard values, fuel 40, radar off) |
| `sheet_A_3x.png` etc. | x3: Atari (frame values; low fuel + glyph + radar on), the ROM now, M1 cropped, then the variant: frame values / full fuel + radar on / low fuel (4) glyph on + radar on / low fuel glyph off / fill-bar alternative. A ruler under each NES strip marks the outer 8 px in red |
| `overview_2x.png` | the ROM now and A, B, C full screens |
| `gauge_rotation_4x.png` | the Atari gauge, the exact 90-degree turn (46 lines, 32-line limit marked) and R2, at fuel 0 / 21 / 42 |

### What the user decides

1. **Variant:** A (symmetrical, fuel left, radar top-right), B (all instruments together on the right; 2 sprites
   per line; it is the only variant where the radar light could be BG), or C (radar between the dials; the mph oval
   moves one tile, mph needle updates up to 48 B, and nametable digits go 1 slot over budget).
2. **Gauge style:** R2 (drawn, faithful marker motion, about half the Atari's relative length), or a 1:1-piece
   redraw with compressed gaps (not drawn).
3. **Marker or fill:** the Atari marker (2 sprites, drawn) or a fill bar (4 sprites, not the Atari's behaviour).
4. **Edge margin:** every variant puts something at x 8, exactly on the 8-px overscan edge. On a TV that crops more
   than 8 px, those first pixels would be lost.

## As built in the main ROM (D26, 2026-12-04)

The user's own layout (`shots/dashboard/square/relayout/manual_relayout.png`, `manual_relayout_low_fuel.png`, an
edit of variant A) is in `roms/road_race.nes`. Generator: `python -I tools/dash_relayout.py --runtime` ->
`assets/nes/dashboard/M1_user/` -> `tools/nes_road_gen.py gen` (`.\build.ps1 -Gen`). The B_keep34 files stay in
`assets/nes/dashboard/B_keep34/` as reference only (`tools/dash_g4.py` still builds them; nothing in `src/` uses them).

**Differences from variant A** (pixel analysis of the user's images against `full_A.png`, lines 179-210; everything
else, incl. the road above, is identical):

| element | variant A | user layout (built) |
|---|---|---|
| core (rpm oval, centre block, mph oval) | x 24-239, M1 art | unchanged |
| radar | ring + light at x 236-247, rows 0-7 (lines 179-186) | ring at **x 240-251, lines 190-197**; light (Atari M0, 8 x 6 px) inside it, x 243-250, lines 191-196, behind BG |
| fuel gauge | R2 rotation of the Atari chars, x 8-17 | **drawn by the user**: two 8-px bars (x 11-18) + 5 ticks (x 11-13, the middle one x 11-15), Atari grey; built as in the images: bars lines 183-184 and 202-203, ticks 187/190/193/196/199 (a +1-line "centred" variant, `U_GAUGE_DY = 1`, was built once without a request in this session and reverted by the orchestrator; it is one constant if the user wants it) |
| fuel marker | 10 x 2 px, behind BG | **12 x 3 px (x 11-22), in front of BG**; top line = 203 - fuel/2 (1 line per 2 fuel units, the Atari M1 rule); travel lines 182-205 (fuel 42 .. 0) = rows 3-26 |
| low-fuel glyph | pump + "!" under the gauge | **dropped**; the marker turns **red (NES `$06`)** for fuel <= 10 |
| labels | none | none |

Anchors (before the centring shift): the normal image is the frame of `s0170.png` (fuel 40): marker on lines 183-185. The low-fuel image shows the
red marker on lines 198-200 = fuel 10 or 11 by the same rule; red is consistent only with the threshold below at
fuel 10. Fuel 0 and 42 (marker 2 lines below the bottom bar / 1 line above the top bar) are derived, not drawn by the
user: `d26_fuel_marker_4x.png` shows fuel 0 / 10 / 11 / 21 / 42.

**Red threshold.** Tank max `$2A` = 42 (leg start `LDA #$2A / STA fuel` at `$A25E`; the pump stops at `>= $29`, `$A9B1`).
Bottom quarter: fuel x 4 < 42 (and < 41 with the pump's 41) -> **red for fuel <= 10**, yellow (Atari `$1C` -> NES `$28`)
from 11. The red is the user's colour exactly (108, 6, 0) = NES `$06`.

**Off-palette pixels in `manual_relayout.png`** (10 px, `d26_off_palette_px_8x.png`): (145,145,145) at line 194 x 24-25
and line 196 x 38, line 207 x 38; (159,159,159) / (173,172,173) at x 30 lines 203/204; (14,14,14) at x 30 lines
207-210. None is an NES colour; quantised to the nearest NES colour each equals variant A, and the low-fuel image has
variant A's pixels at all 10 positions. Treated as editor slips (built = variant A there); **to be confirmed by the user.**
After quantisation, with the gauge columns (x 0-23) of the images shifted down by the centring line: 0 px differ on
both images (`python -I tools/dash_relayout.py --check-target`).

**Build facts.** 107 dashboard tiles (72 static incl. 6 rpm-box blink nametable tiles, 35 CHR-RAM cells: needles 10 +
12, rpm digits in the box 2, timer 4, mph 3, odometer 4), 3 palettes, 0 areas over 3 colours. 39 update units: 22
needle tables, 4 rpm-digit-in-box tables (key = 10 x blink + digit), 11 XOR digit/odometer units, 2 nametable stripes
(rpm-box blink: 8 cells per stripe, rows 0 and 1). Checked: 574 states (every value of every variable + 41 random
combinations) x 128 cells = the M1 render, 0 differ. Digits as nametable swaps (`--nt-digits`): **109 tiles**
(110 before the centring shift), i.e. 134 of the 134 `$0000` ground-copy slots 122-255 (0 spare; 31 stays free).
Not built: a digit change is one 8-byte stripe either way, so the swap saves no VRAM time, only CHR-RAM writes, and
it would use the last 2 `$0000` slots. Switch it on later only if wanted (open question for the user).
Sprites: 3 (marker 2, light 1; at most 3 per line, when the marker is on lines 191-196), sprite palette 0 =
`$28 $35 $0F`, palette 1 = `$06 $35 $0F`; sprite tiles in the `$1000` pool indices 32-39 (sprite 0 now 32/33).
