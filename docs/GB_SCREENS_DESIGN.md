# GB/GBC non-gameplay screens - design (map, standings, name entry, route view)

Design previews for the screens the accepted gameplay mockup (`docs/GB_GAMEPLAY_MOCKUPS.md`) did not cover.
Built by `python -I tools/gb_screens_mockups.py`; images in `shots/gb_screens/` (`gb_screens_sheet.png` is
the 2-up sheet; raw 160x144 PNGs and 4x copies beside it). **These are GB port design choices, not a look the
user has accepted yet**: the user gets them in the playtest handoff. Approval prompts are disabled in this
run, so the design was decided here; the gameplay look is the only accepted one and is not touched.

![GB screen previews](../shots/gb_screens/gb_screens_sheet.png)

## Text: squeezed Atari OS font

All four screens use the Atari OS 8x8 font (AltirraOS XL `$2000`, the same glyphs as the NES standings) squeezed
2:1 horizontally by nearest columns (columns 1,3,5,7), exactly the technique already accepted for the driving
dashboard. A glyph is 4x8 px, so a 160-px line holds **40 columns** and the 144-px screen holds **18 rows**
(8-px rows). This keeps the NES layout-B standings strings and the Atari map text on the screen without a
redesign: a 17-character name plus rank, figure and time fits in 32 columns (128 px).

The NES layout-B strings/default records are the source (`tools/nes_standings_gen.py`,
`tools/nes_flow_model.py`; strings: FINAL STANDINGS, FIELD 0 YOUR TIME -, LOS ANGELES TO NEW YORK, NAME/MPH/TIME,
DATE, CONGRATULATIONS!!, TYPE IN NAME AND DATE., PRESS START TO EXIT, DO YOU WANT TO RACE THIS ROUTE?,
UP = YES     DOWN = NO, UP/DOWN LETTER   A NEXT, B DELETE      START DONE).

## Map screen (4 text rows + 128x80 picture + dashboard)

| rows (8-px) | content |
|---|---|
| 0 | `ET 000:21  MPH 302` (ET/MPH labels and digits from flow state; the Atari ET/MPH line) |
| 1 | `FROM: LOS ANGELES` (city name from the flow state/city table) |
| 2 | `TO:   ST. LOUIS` |
| 3 | status/rank line centred, e.g. `YOU ARE NOW IN 1ST PLACE` (or the road-condition text) |
| 32..111 | Atari map picture 1:1 horizontally, 128 px wide at x=16 with 16-px margins; source is the 128x89 Atari picture (`shots/map_flash/pic_first_map.bin`, the same picture the NES 2x1 screen doubles horizontally), shown 128x80 by nearest-row vertical scaling (0.9) to fit |
| 112..143 | the **live dashboard**: 80 dedicated cells (BG ids 109..188) composed at map enter from the renderer dashboard model, using `g_dash_vals` (last driving-frame values) and `g_render_theme` (day/night); the accepted day/night value sets reproduce the design mockup |

The Atari/NES 32-column text is reflowed into the 40 squeezed columns; FROM/TO share one label+name row. The
map picture's destination arrow, start ring and visited-city crosses are dynamic 8x16 OBJ markers (OAM slots
0..24 crosses, 25 arrow, 26 ring) placed from the Atari 1:1 geometry, not baked pixels; the map picture is
BG ids 1..108 and the marker sprite tiles are ids 234..239 (max BG id 233).  On DMG those marker tile slots
overlap driving shared sprite slots 234/235, so the driving sprite re-upload at leg start restores them.
The NES 2:1 factor is not used on the GB because the GB shows Atari pixels 1:1.
Colours (GBC): the accepted day palette entries for the text (dark blue background, light-blue/white/yellow);
the map uses its own 16-colour set quantised from the NES map mockup (sea, land, roads, white/pink crosses);
DMG uses explicit shade maps (sea shade 2, land shade 1, roads shade 3, crosses shade 0; text on shade 3).

## Standings (18 rows, no dashboard)

One line per entry at 32 of the 40 squeezed columns: rank (2), name (17), figure (4), ET (6):
` 1 ALL AMERICAN AL 145 019:18`.

| row | content |
|---|---|
| 0 | centred `F I N A L   S T A N D I N G S` |
| 1 | centred `FIELD 0    YOUR TIME - 020:30` (or the DISQUALIFIED text) |
| 2 | centred route name |
| 3 | header NAME / MPH (or MILES for the Tour) / TIME; a 1-px rule under it |
| 4..13 | the ten records; the player's row in yellow |
| 14 | `DATE  MM/DD` (name entry) |
| 15..16 | COMPLETED: `CONGRATULATIONS!!` / `TYPE IN NAME AND DATE.`; NAME ENTRY: picker hints `UP/DOWN LETTER   A NEXT` / `B DELETE      START DONE`; ROUTE VIEW: `DO YOU WANT TO RACE THIS ROUTE?` / `UP = YES     DOWN = NO` |
| 17 | `PRESS START TO EXIT` (after the name/date is done, or the route-view page indicator) |

Name entry: the current name cell is shown inverse (yellow cell) and the date digits are entered one at a time;
the picker behaviour (Up/Down letter, A next, B delete, START next field/done) is the flow/standings state
machine, unchanged from the NES. Route view: Up = new game on the shown route, Down/START = next route,
B = back. The U.S. Tour uses route 4 with the MILES header and the mile figure instead of MPH.

## Colour

GBC: dark-blue background (accepted day palette `#001060`), text `#90A0F8`, dim `#A8A0A8`, yellow
`#C8D050`, sky/blue `#4860D8`, white `#C8C0D0`, red `#F8A8B8`, teal `#008060`; the map picture uses its own
RGB555 palette. DMG: explicit shade tables (background shade 3, text 0, dim 1, yellow/red/white 0, teal 2,
sky 1; map sea 2, land 1, roads 3, crosses 0) so the text and map stay distinct.

## Tiles and implementation notes

- **Final implementation** (details, sizes and verification: `docs/GB_SCREENS_BUILD.md`): each screen is a
  BG-map/tile-set upload at the transition; the driving 256-row source map is not shared.  Squeezed text
  uses 48 source glyphs (8 bytes each) and precomposed pair-tile patterns: 45 static map text pair tiles
  (ids 189..233) and per-route/mode standings patterns.  The map picture is 108 unique 8x8 tiles (GBC+DMG;
  ids 1..108).  The map screen's BG tile ids are 0..233 (blank 0, picture 1..108, live dashboard 109..188,
  text 189..233), and the dynamic marker sprites use ids 234..239.  DMG stays within the 256-tile limit.
- **Live dashboard** (not the original static 69-tile plan): 80 dedicated cells composed at map enter from
  the renderer dashboard model: 554 GBC tile+palette slots (day/night base cells + every used variable
  variant), 39 variable records, 1,355 value->slot entries, 3 multi-variable cells (29/35/70), cell 24 base;
  DMG patterns are derived at map enter from three shade maps.  The map screen composes the dashboard once
  from the last driving-frame `g_dash_vals` and `g_render_theme`; there is no per-frame map dashboard
  refresh, the clock dial and route lines are baked in the accepted map picture, and the status line stays
  static as on the NES.
- **Bank placement**: generated base data in bank 2, precomposed static standings patterns in bank 7, live
  dashboard/marker model and its bank-8 compose/marker helpers in bank 8; target code remains in fixed
  bank 0.  The original plan's generic `gb_screen_text` helper/message-window unification was not needed:
  map/standings use the pair composer, while the driving message window keeps its accepted 8-px glyphs and
  is not squeezed.
- The flow agent exports the logical strings/indices (route names, status texts, city names, picker state);
  the screens agent owns this layout and the rendering data. The NES map/standings generators
  (`tools/nes_map_screen_2x1.py`, `nes_map_text_1x.py`, `nes_standings_gen.py`, `nes_standings_mockups.py`)
  are the data references; none of their 2x/1.5x NES scaling is copied.
