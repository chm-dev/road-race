# Game Boy / Game Boy Color gameplay mockups (look accepted 2026-12-20)

Visual mockups for **gameplay (driving) only**, as requested: Game Boy (DMG, 4 shades) and Game Boy Color
(160x144). **User accepted the look on 2026-12-20, no changes requested.** Nothing here is built, measured or
play-tested. The map, standings and name-entry screens are deliberately not covered yet (port docs next).

![Gameplay mockup sheet](../shots/gb_mockups/gb_driving_sheet.png)

Rebuild: `python -I -B tools/gb_mockups.py` (Pillow; reads two extracted Altirra screenshots, writes
`shots/gb_mockups/`). Files:

| File | Contents |
|---|---|
| `gb_gbc_driving_day.png` / `_night.png` | raw 160x144 GBC mockups |
| `gb_dmg_driving_day.png` / `_night.png` | raw 160x144 DMG mockups (4 green shades) |
| `gb_*_4x.png` | 4x nearest viewing copies of each screen |
| `gb_driving_sheet.png` | labeled 2x2 sheet (GBC/DMG x day/night) |
| `gb_gbc_driving_day_message.png`, `gb_dmg_driving_day_message.png` (+ `_4x`) | day screen with the `GAS ON RIGHT` message overlaid |
| `mockup_report.json` | layout, palette RGB555 values, tile/palette counts |

## Source frames and geometry

- **Day:** `shots/atari/survey/drive_cruise_600.png` (Atari NTSC, cruise, 07:45 timer, message `GAS ON RIGHT`).
- **Night:** `shots/spike_a_flicker/atari_night/night_00000.png` (Atari NTSC night driving).
- Atari mode-E pixel `p` is screenshot column `x = 8 + 2p` (screenshot rows are `y = DL line - 8`). The
  160-px width is the actual mode-E playfield clocks `$30-$CF`: **1:1, no horizontal scaling**.
- The Atari driving screen has 13 horizon lines + 102 road lines + 32 dashboard lines = 147 lines, three more
  than 144. The mockups **drop the top 3 horizon lines** (sky/top cloud) and keep the lower 10 horizon rows,
  all 102 road rows and all 32 dashboard rows, each 1:1 vertically: `10 + 102 + 32 = 144`.
- **Dashboard:** the Atari high-resolution dashboard is squeezed **2:1 horizontally by nearest-column
  sampling** (mode-2 chars 8 hi-res px wide become 4 GB px wide), keeping all labels, boxes, dials and digits.
  It is extracted art, not redrawn. The result is legible at 4x; a re-laid-out dashboard with wider glyphs is
  an alternative to decide before building.
- **Messages:** there is no spare 8-row band at this layout. The example overlays the real Atari message row
  (`GAS ON RIGHT`, cut from the day screenshot) on the top 8 rows while it is shown; this temporarily hides the
  top 8 horizon rows. Alternative: let messages cover the top 8 road rows, or redesign the dashboard to free a
  dedicated band.

## Game Boy (DMG)

Classic 4-shade greens: `#9BBC0F` (0 lightest), `#8BAC0F` (1), `#306230` (2), `#0F380F` (3 darkest).
Source colours map by explicit per-colour tables (`DAY_SHADE` / `NIGHT_SHADE` in the tool); every colour in
both frames is mapped (no fallback hit).

- **Day:** sky and blue car body shade 1; cloud/light detail shade 0; ground and orange mountain highlights
  shade 2; dark mountain/road silhouette shade 3; road edges, lane dashes and road grey shade 1 (bright lines
  on the road, like the accepted NES day borders/stripes); dashboard black shade 3, grey outlines shade 1,
  boxes shade 2, digits/yellow/red shade 0.
- **Night:** near-black sky shade 2 so it stays distinct from black road/horizon (shade 3); grey horizon and
  road lines shade 1; road edges/lines shade 1; cars and dashboard colours as above.

The result keeps road, ground, horizon and lane markings readable in both times of day.

## Game Boy Color

8 BG palettes x 4 colours, RGB555 values. The mockup splits the 360 8x8 tiles among these palettes and snaps
non-palette colours in a tile to the nearest palette entry (this models the GBC's 4-colours-per-tile limit).

| Day palette | Colours |
|---|---|
| sky/horizon | `#4860D8 #C8C0D0 #600000 #A85010` |
| ground/horizon | `#304800 #600000 #300000 #A85010` |
| road | `#304800 #000000 #802800 #580000` |
| road/edge | `#000000 #280000 #304800 #A85010` |
| road/traffic | `#000000 #304800 #008060 #4860D8` |
| dash/text | `#000000 #A8A0A8 #001060 #90A0F8` |
| dash/yellow | `#000000 #A8A0A8 #C8D050 #A0B020` |
| dash/red | `#000000 #A8A0A8 #F8A8B8 #F88098` |

| Night palette | Colours |
|---|---|
| sky/horizon | `#101010 #000000 #383838 #606068` |
| horizon-hi | `#101010 #000000 #606068 #807880` |
| road | `#000000 #383838 #606068 #807880` |
| road/car | `#000000 #4860D8 #001060 #A8A0A8` |
| dash/text | `#000000 #A8A0A8 #001060 #90A0F8` |
| dash/yellow | `#000000 #A8A0A8 #C8D050 #A0B020` |
| dash/red | `#000000 #A8A0A8 #F8A8B8 #F88098` |
| dash/magenta | `#000000 #A8A0A8 #B04088 #383838` |

Day tile counts per palette: sky/horizon 20, ground/horizon 155, road 96, road/edge 10, road/traffic 11,
dash/text 60, dash/yellow 6, dash/red 2. 16 of 360 tiles need a colour snapped (61 pixels total).
Night: 8 of 360 tiles need a snap (128 pixels total). The report JSON has the exact RGB555 lists.

This treats the whole frame as BG tiles; in a real build cars/dashboard moving parts can be sprites with
their own palettes, which only makes colour easier. It is **one frame each** (day cruise and night); city
skylines, weather/fog/snow and every palette phase are not covered here.

## Accepted look (user, 2026-12-20) - decisions not to reopen

1. **Native-width layout accepted:** 160-px mode-E width at 1:1; 10 horizon rows (top 3 of 13 cropped) + 102 road
   rows + 32 squeezed dashboard rows = 144.
2. **Dashboard accepted:** Atari hi-res dashboard squeezed 2:1 horizontally (nearest columns), all labels, dials
   and digits kept. No redesigned glyph layout.
3. **Messages accepted:** temporary overlay on the top 8 rows while shown, as in the `GAS ON RIGHT` examples.

## Still to decide/measure in `GB_PORT_PLAN.md`

These mockups only show the accepted look and layout. CPU budget, road rendering and per-tile update cost,
CHR/tile upload, RAM and sprite limits for GBC and DMG still need to be measured/planned. Map, standings and
name entry follow after the gameplay port docs.
