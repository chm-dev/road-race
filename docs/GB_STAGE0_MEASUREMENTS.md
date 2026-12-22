# GB stage 0: driving-screen renderer measurements and limits

Scope: the real static driving screen (256-row Atari source picture -> GB tile map, 144-entry
per-line scroll table, HBlank STAT ISR, VBlank palette/BGP/window handler), the message window,
the double-buffered table builder (C, banked), the dynamic dashboard update path and a small
demo driving loop. This is the "stage 0" milestone: attract/map/standings screens, the full
race loop, sprites/OAM, sound and dials are integrated in the follow-up main-loop task.

Sources: `src/gb/main.c`, `src/gb/render.c`, `src/gb/render_build.c` (bank 7),
`src/gb/gb_platform.c`, generated data in `src/gb/gen/`; host reference `tools/gb_render_ref.py`,
generator `tools/gb_render_gen.py`, host check `tests/host_gb_render.ps1` +
`tools/gb_host_render.py` + `tests/host_gb/host_render.c`, Gearboy check
`tests/gb/driving_check.mjs`.

## What is verified in Gearboy (Gearboy 7795, `roms/road_race.gb`, dual ROM)

`.\tests\gb\run_emu.ps1 tests\gb\driving_check.mjs -Machine gbc` and `-Machine dmg`:

| check | GBC | DMG |
|---|---|---|
| cases (day/night x no-message/message) | 4 | 4 |
| 144-entry `{SCX, SCY}` table equals the Python reference | 4 x 144/144 | 4 x 144/144 |
| screenshot equals the sprite-less expected frame (RGB555 codes on GBC, 4 shade ranks on DMG) | 0 px differ, 4/4 | 0 px differ, 4/4 |
| vs accepted mockup, day | 203 px = 54 outside sprites + 149 sprite px | 149 px = 0 + 149 |
| vs accepted mockup, day + message | 149 = top 8 rows 0 + 95 sprite + 54 non-PMG below | 95 = 0 + 95 + 0 + 0 |
| vs accepted mockup, night | 139 = 4 outside + 135 sprite | 253 = 0 + 253 |
| vs accepted mockup, night + message | (no mockup) 0 px vs expected | (no mockup) 0 px vs expected |

So every non-sprite pixel of the four static frames equals the reference frame; the only
differences against the accepted mockups are the sprite pixels (drawn by the sprites agent) and
the documented palette-cell quantisation (GBC day 54 px, GBC night 4 px). DMG matches the mockup
pixels outside sprites exactly once the emulator's green LCD palette is mapped to shade ranks
(the ROM's BGP values select the same shades).

Host check (`.\tests\host_gb_render.ps1`): **7,938 vectors** (4,938 traced model frames + 3,000
seeded random states), table mismatches 0, GBC palette mismatches 0, DMG BGP mismatches 0.
Reference-vs-decode coverage: 711,072 display lines, of which colour-checked road lines 503,676
and horizon lines 49,380; 1,790 horizon lines differ only in the COLBK dusk-ramp term, which is
deliberately not ported (all other horizon colour sources match).

## ROM / RAM / tile budget (dual build, 8 banks = 128 KiB)

Header: `$0143` = `$80` (GBC+DMG), `$0147` = `$1B` (MBC5+RAM+BATTERY), `$0148` = `$02`,
`$0149` = `$02` (8 KiB SRAM), `$014D` = `$73`.

| area | size | top | free |
|---|---|---|---|
| bank 0 code (`_CODE` `$0200-$3A2B`) + home/init | 14,545 B used | `$3AD0` | 1,327 B (`$3AD1-$3FFF`) |
| bank 7 (`render_build.c`, banked builder) | 5,723 B | `$565A` | 10,661 B |
| bank 1 data (tiles, fixed map, initial maps, glyphs, msg rows, dash base) | 9,744 B | `$660F` | 6,640 B |
| bank 2 (pool sets mesa 0..5) | 2,688 B | `$4A7F` | 13,696 B |
| bank 3 (pool sets skyline 0..11) | 7,008 B | `$5B5F` | 9,376 B |
| bank 4 (pool sets skyline 12..24) | 7,408 B | `$5CEF` | 8,976 B |
| bank 5 (dynamic dashboard + skyline pool group) | 9,588 B | `$6573` | 6,796 B |
| bank 6 (dashboard dynamic records/patterns/masks + pool) | 9,024 B | `$633F` | 7,360 B |
| WRAM `_DATA` + initialized | 3,230 B (`$C0A0-$CD3D`), top `$CD3D` | reserved render banks `$D000-$D7FF` | 706 B (`$CD3E-$CFFF`) before the banks; stack `$D800-$DFFF` |
| HRAM | 19 B (`$FF80-$FF92`) | | 108 B |

The default build publishes `roms/road_race.gb`, `roms/road_race_gb.noi`, `roms/road_race_gb.map`
(the NES side files are never touched); `-Dmg`, `-GbcOnly`, `-Name`, `-Banks`, `-Sources`,
`-Define`, `-RequireSymbols`, `-ProfExport` are supported.

## Frame cost (Gearboy profiler, 30 frames per mode; M-cycles = units/2 GBC double, units/4 DMG)

Frame budget: 35,112 M-cycles GBC double speed, 17,556 M-cycles DMG single speed. `profile_ctl`
tests the main loop with test-control bits (hold logic / freeze builder):

| mode | GBC double | % | DMG single | % |
|---|---|---|---|---|
| idle (logic held, builder frozen) | 10,711 | 30.5% | 10,761 | 61.3% |
| builder only | 23,628 (15 builds / 30 frames = 2.0 frames/iteration) | 67.3% | 15,902 (8 / 30 = 3.75 frames/iter) | 90.6% |
| logic only (demo driving frame) | 26,230 (30 / 30 = 1.0 frame/iter) | 74.7% | 16,766 (14 / 30 = 2.14 frames/iter) | 95.5% |
| logic + builder (live default) | 27,211 (12 / 30 = 2.5 frames/iter, ~24 fps) | 77.5% | 17,232 (6 / 30 = 5 frames/iter, ~12 fps) | 98.1% |

Component costs per call: HBlank STAT ISR 104 units = 52 M-cycles (GBC) / 205 units = 51.3
M-cycles (DMG), 144 calls per frame -> 7,559 / 7,403 M-cycles per frame (21.5% / 42.2%);
VBlank handler including the GBDK OAM DMA 1,943 units = 971 M-cycles (GBC) / 1,803 = 451
(DMG); table builder (`gb_render_build_frame`): 56,020 units = 28,010 M-cycles per call (GBC),
118,144 units = 29,536 M-cycles per call (DMG) of which `build_table` 23,566 / 25,686, event
schedule 3,268 / 2,620 and schedule 1,008 / 1,052; demo driving frame 33,562 units = 16,781
M-cycles (GBC) / 70,976 = 17,744 (DMG). Earlier GBC numbers in the handoff were measured before
the ISR/builder rework and are superseded by this table.

**Limit / risk:** the C builder (~28-30k M-cycles per build) and the C driving logic
(~17-18k M-cycles per frame) do not fit the DMG frame and take most of the GBC frame, so the
live default runs at ~24 fps (GBC) / ~12 fps (DMG). The plan's 60 fps needs the asm builder and
asm hot logic (M5); the C version (kept as the reference) is the bottleneck here. The ISR is
already ~52 M-cycles per line (asm, in `main.c`).

## STAT ISR timing (measured with Gearboy's LCD trace, DMG single speed)

The per-line work is driven from the mode-0 STAT interrupt at the start of the HBlank of line
LY: entry `n = LY + 1` is loaded from the active render bank (three planar pages: SCX at +0,
SCY at +0x100, EV at +0x200, event records at +0x300) and written to SCX/SCY, then `EV[n]`
selects an event (GBC palette set/band; DMG BGP/window-off). Line 0's pair is written by the
VBlank handler. The table stores **SCY = source_row_id - display_row** (the BG scroll adds the
screen row), so the row id is `(SCY + row) & 0xFF`; the dashboard rows 112..143 repeat the
constant entry SCX=0, SCY=144.

| measured | DMG | notes |
|---|---|---|
| SCX write after the HBlank STAT IRQ | +124..140 T-ticks | HBlank = 204, OAM = 80, mode 3 starts at +284 ticks |
| SCY write | +24 ticks after SCX | |
| DMG BGP event write (type 2, road/band) | +244 ticks | completes in OAM, before mode 3 |
| GBC message row-8 window-off BGP event (0x82) | +264 ticks after reordering the dispatch | was +288 -> 4 px late on row 8; 0 px after |
| STAT calls per frame | 144 | dashboard rows repeat the constant entry (no STAT write; see below) |

The reset value of the mode-0 source is set once at boot; **no STAT write is made during a
frame**. In Gearboy a STAT write with the source enabled raises a spurious STAT interrupt on
DMG; it would run the ISR at LY >= 144 and write the padding entry over line 0's scroll pair.
The ISR therefore has no LY checks and the table pages are zero-padded for entries 144..255
(one-time zeroing at boot); the entry-0 pair is rewritten by the VBlank handler each frame.
There is no user-visible window timing difference between the two machines beyond the row-8
event (the window is enabled/disabled by the VBlank handler/row-8 event as on GBC).

## Tile / VRAM map, palettes

BG tile ids (GBC bank 0 at `$8000`, DMG via LCDC.4=0 addressing):

| ids | count | content |
|---|---|---|
| 0 | 1 | blank |
| 1..36 | 36 | fixed road/marking tile patterns |
| 37..73 | <= 37 per horizon set | horizon pool tiles (set's map rows 29..31 = source rows 232..255) |
| 74..153 | 80 | dashboard base tiles (4 rows x 20 cells) |
| 154..180 | 27 | message glyph tiles |

Init map `$9800`: rows 0..3 dashboard cells `74 + row*20 + col` (cols 0..19); rows 4..28 fixed
road/marking cells; rows 29..31 the loaded horizon set's map (set 1 at boot). Attrs (GBC bank 1):
road rows palette 1, horizon rows palette 0, dashboard cells base palette + 2 (2..4); window
map `$9C00` row 0 cells 2..17 = glyph ids, attr palette 5. Window `WY=0, WX=7`, enabled by
`LCDC.5` only while a message is active (rows 0..7; row 8's event clears it). GBC palette use:
0 horizon, 1 road+band, 2..4 dashboard, 5 message, 6/7 free. DMG: BGP per row from the event
schedule (horizon / road-band / dashboard `$E4`), OBP0/1 free for sprites.

DMG BG tile-slot sharing reserved for sprites (LCDC.4=0 signed addressing): BG ids 0..127 ->
hardware slots 256..383 (`$9000-$97FF`), BG ids 128..180 -> slots 128..180; sprites use tile
index 0..127 exclusively and may share 181..255 (sprites agent mapping, not yet wired in
`gb_platform.c`). GBC sprite tiles go to VRAM bank 1 via OAM attribute bit 3.

## APIs / integration points for the main-loop integration task

- Renderer: `gb_render_build_frame()` (banked, main loop only; builds `g_build_bank = g_active_bank ^ 1`),
  double-buffered banks at `$D000/$D400`, published by `gb_vbl_isr` when `g_bank_ready`;
  `g_tab_base` is the active bank page (0xD0/0xD4). Bank layout/pages in `src/gb/render.h`.
  `gb_render_bank(bank)` returns the 1 KiB bank. Never call the banked builder from an ISR and
  do not switch ROM banks inside banked code.
- Platform (`gb_platform.h/.c`): `gb_plat_boot(cgb, theme)`, `gb_plat_set_theme(theme, cgb)`
  (LCD off/on; dash base tiles + attributes + shadow reset), `gb_plat_load_pool(set)` (LCD
  off/on), `gb_plat_msg_prepare(idx)`, `gb_plat_msg_vblank()`, `gb_plat_apply_gbc_event(ev)`,
  `gb_plat_set_lcdc(cgb, on)` (BG on, $8000 tiles on GBC, window $9C00; no OBJ bits yet),
  dashboard: `gb_plat_dash_shadow_reset`, `gb_plat_dash_poll(&g_dash_vals, cgb, theme)`,
  `gb_plat_dash_vblank(cgb)`, `gb_plat_dash_busy()`, `g_dash_active`, `g_dash_vals`
  (`gb_dash_vals_t`, 19 vars; 37 variable cells, 3 multi-var cells 29/35/70, cell 24 excluded,
  max 4 cells queued per VBlank).
- State globals in `main.c`: `g_zp` (256-byte Atari zero page image), `g_hzlo/g_hzhi` (LMS),
  `g_render_theme` (0 day / 1 night), `g_render_hz_set` (horizon set index), `g_msg_index`
  (0..13, 0xFF none), `g_render_is_cgb`, `g_render_cgb`, `gb_frame_counter`, test hooks
  `g_test_ctl` bit0 = hold logic, bit1 = freeze builder, `g_theme_loaded`, `g_hz_loaded`,
  `g_msg_shown`, `g_bank_ready`, `g_build_bank`, `g_active_bank`.
- The demo loop order is `driving_init()` + `driving_frame()` (Atari order call points marked
  in `main.c`) then `render_services()` (message prepare, theme/pool reloads with the LCD
  off), then the banked build, then the dash poll. `gb_render_build_frame()` must run after the
  logic frame's state is final and `render_services()` must have applied any theme/pool change.
- Sprite hooks still to wire (sprites agent): `gb_spr_leg_init()`, `gb_coll_latches()`,
  `gb_roadside_place()`, `gb_sprites_wheels(porta, fire)`, `gb_oam_build()`,
  `gb_spr_set_for_state()`, `gb_spr_set_leg()`, `gb_spr_select(set)`; VBlank drains
  `g_spr_oam[160]` (OAM DMA / shadow_OAM), `g_spr_pal[8][4]` (GBC BCPS bit 7 = 1 object
  palette increments), `g_spr_obp[2]` (DMG `$FF48/$FF49`); LCDC must gain
  `OBJON|OBJ16` in `gb_plat_set_lcdc` (or the sprite path), and sprite tiles must be uploaded
  to VRAM bank 1 (GBC) / the mapped DMG slots above.
- Screens/sound/drive_frame sources (lead's follow-up task) are not in the stage-0 build;
  the VBlank hook point is the top of `gb_vbl_isr()`.

## Deviations / not done

- The COLBK dusk ramp of the horizon colour rule is not ported (1,790 horizon lines differ only
  in that term; they use the non-ramp colour).
- Sprites/OAM, attract/map/standings screens, sound, dials, traffic/city flow and the full race
  loop are not in this build; only the static driving screen, message rows and the demo logic
  loop. The static checks with polling off are exact; the dynamic dashboard path compiles and
  is host/wired but was not exercised in a Gearboy run here.
- No live pad-driving Gearboy run was written (`live_check.mjs` is still to do); speed/CPU
  numbers above are from `profile_ctl` and the LCD trace.
- Known timing risk: the DMG per-line ISR event writes have only ~20-40 T-ticks of margin
  before mode 3 starts; do not grow the ISR or the event records without re-checking
  `driving_check` on DMG. The spurious DMG STAT-write behaviour above is avoided by design and
  must be kept (no STAT writes in a frame).
