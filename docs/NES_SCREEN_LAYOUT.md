# NES screen layout for the main ROM: nametables, CHR and palettes

## D29 (2026-12-05, user G3 option 1): fog road area grey

In fog only (terrain `$30 = $0E`) the road area colours (ground COLBK `$42`, road COLPF2, zone band colours) go
through the D27 sky grey ladder `_rd_a2n_sky` (Atari `$00 $02 $04 $06 $08` -> NES `$0F $2D $10 $20 $20`, index =
colour >> 1, `$0A-$0E` as palette_map) instead of palette_map: fog ground/road `$02` -> `$2D` (grey), not `$0F`;
black stays for night. Contrast in fog: `$0F -> $2D` as before plus `$2D -> $00` (never fires on the traced fog
colours). `rd_road_n` / `rd_contrast` in `src/nes/road_live.s`; model `spike_a_layout.road_a2n`, `CONTRAST_FOG`,
`ZoneColours(fog=)`, `nes_road_gen.py check`. Outside fog nothing changes.

## As built, D20 update (2026-12-04): city approach / skyline (section 6)

`tools/nes_skyline_gen.py gen` (build.ps1 -Gen) -> `src/nes/gen/sky_data.s` (banks 1-3), `sky_tab.s`; logic in
`src/nes/city.s` (bank 0), upload `src/nes/sky_up.s`; numbers in `docs/FEASIBILITY.md` "city approach / skyline".

- **Sets.** Mesa per leg terrain `$09-$0E` (circles kmin..kmin+15, S0 2447 = prototype A's horizon alignment, KH 9)
  in rows Y 96-111 (T12-T13); skyline per city (circles 39-58, S0 83) in Y 96-111 + **224-227** (T28; 20 rows, the
  blank row is separate). A set = its non-blank tiles in the `$0000` pool slots 32.. (mesa <= 62, skyline <= 88;
  blank cells use the road sky tile 16) + its nametable rows. Road tiles are 0-31 now (the boot horizon rows are gone).
- **Blank row Y 88 (T11)**, sky tile in all 64 cells, never rewritten: every circle outside the set, and every
  horizon line while a set uploads.
- **Kernel lines 0-12:** Y = `_sky_YT[hx + j]`, coarse-Y bits `_sky_YC[hx + j]` (`_SKYTAB` page `$FA00`: mesa region
  0-53, skyline region 54-112); lines 13-18 (road lines 83-88): Y from ZP `_rd_ly`, bits `_rd_lc` (road rows, or the
  skyline rows of the Atari `skyline_rows $7AF8` pairs, with jk[pair] = jh). Same cycles and write dots per line.
- **Per frame** (`_rd_sky`): w0 = 4 (LMS - $2000) - fine + 12, q = w0 >> 6, q div 3 / mod 3 by table -> k0, d;
  jh = d (TX/TC/TN as before), hx = clamp(k0 - kmin + 19) + region.
- **Upload:** mesa at boot / leg start with the display off; skyline at the switch (LMS hi >= $24) by the NMI.
- **Colours:** BG0 slots 1-3 = the city's COLPF0-2 while `$33 != 8` (day / night / fog, static tables).

## As built, D26 update (2026-12-04): M1 dashboard in the user's layout

Supersedes the CHR and sprite lines of the D24 list below (`docs/DASHBOARD_SQUARE.md` "As built in the main ROM"):

- **CHR:** `$0000` ground copies **122-254** (dashboard 108 tiles at 122-229, message slots 230-253, hit 254); free
  `$0000` slots: **31, 255** (was 9). `$1000`: dashboard art 122-229 (index 121 + k), message 230-253, hit tile 254.
- **Sprites** in the `$1000` pool indices (never shown by the top/bottom windows): sprite 0 = 32/33 (OAM tile 33),
  fuel marker 34-37 (OAM 35, 37), radar light 38/39 (OAM 39). OAM entries 1-2 marker, 3 light.
- **Nametable swaps:** the rpm-box blink writes 8 NT cells of rows T14/T15 (x 4-11 and 6-13 of NT1) per blink edge
  instead of CHR planes; every tile those cells can hold is a ground copy (checked by `nes_layout_check.py`).
- Dashboard palettes (BG1-BG3) `$01 $10 $22`, `$35 $10 $26`, `$10 $28 $28`; `python -I tools/nes_layout_check.py` PASS.

## As built (2026-12-04, D24 + D25)

Layout L1 is in the main ROM (`tools/nes_road_gen.py gen` -> `src/nes/gen/*`, `src/nes/dash.s`; measurements in
`docs/FEASIBILITY.md` "Stage 4: dashboard + L1 (as built)"). Differences from the plan below:

- **Dashboard one line lower (D25):** line 178 blank, dashboard row 0 on **line 179** (`v` = `$05C0`: T14 row 0 of
  NT1, fine Y 0, X 256), all 32 rows kept; it ends on line 210, lines 211-239 show road variant rows (blank, black).
- **Glyph rule B keep34 (D24)**: `assets/nes/dashboard/B_keep34/` (the plan counted with C_or34; same counts).
- **CHR as built:** `$0000` road/horizon 0-53 (pool reserved to 121), solid-ground copies of tile 0 in **122-248**
  (written at boot); `$1000` dashboard tile k at 121 + k (122-222; blank dashboard cells use index 0), message slots
  223-246, hit tile 248 (pixel row 5, column 0), **8x16 sprites**: sprite 0 = 248/249 (OAM tile 249), fuel bar
  250/251, radar light 252/253.
- **Fuel bar and radar light are sprites** (sprite palette 0 = `$28 $35 $26`), not CHR rewrites; their dashboard
  cells hold the frame without them. rpm-box blink = CHR rewrite of plane 0 of its 6 cells.
- **Message text = colour 3** of BG2 (both planes written: 48 stripes / 384 B per message, 8 stripes per build);
  while a new line is written the message colour is the sky (no half-drawn text).
- **Palette writes as built** (generated into `gen/road_kernel.s`): line 59: rendering off 8 cycles after the hit
  (dots 263-282), `$3F0B` = road colour, `v` -> `$3F0C` (sky copy), scroll for line 61, on at dots 276-295 of line
  60 (118 cycles later). Lines 177/178: PPUCTRL (BG `$1000`, NT1) at cycle 47 of the 116th line block, off at dots
  288-307, `$3F00-$3F0F` written in sequence (black, BG0 dummies, the 3 dashboard palettes on BG1-BG3; `v` ends on
  `$3F10` = black), `v` = `$05C0`, fine X 0, on at dots 280-299 of line 178 (111 cycles after off). Kernel
  13,540 cycles (was 13,160: +269 head, +111 tail).
- **Line 178 shows a streak** of the colours being written (x ~0-200, the palette hack while `v` walks
  `$3F05-$3F0F`), as risk 4 predicted; line 60 shows the sky; the hit pixel (x 232, line 59, ground colour) is
  visible as today's was. `tools/nes_layout_check.py` now checks the as-built data (overlay cells where the plan
  derives them, their replaced road tiles and their `$0000` copies ground on every band row, dashboard attributes =
  D24 palettes on BG1-3, `$1000` art only in overlay cells) and the D25 bottom mapping.

---

2026-12-04. This is a plan; nothing in `src/` is changed. It covers what must share screen memory once the city
skyline (D20 option A), the dashboard (`docs/DASHBOARD_G4.md`) and the message line are added to the prototype A
road (D19). Inputs (all read only): the as-built nametables, CHR and attributes in `src/nes/gen/road_init.s`, the
row rules of `tools/spike_a_layout.py`, the kernel `src/nes/gen/road_kernel.s`, the dashboard candidate
`assets/nes/dashboard/C_or34/` (all four G4 rules have the same counts), and `tests/data/city_skylines_per_city.json`.
All cycle numbers below are **estimates** from instruction counts. Nothing was measured in Mesen.

```powershell
python -I tools/nes_layout_check.py          # checks layout L1 against the real generated data; exit 1 on failure
                                             # (build.ps1 -Gen runs it after every regeneration)
python -I tools/nes_layout_check.py strict   # pair count of the layouts without double-duty cells
python -I tools/nes_layout_check.py trim     # fallback only: per-city bottom trim to 16 skyline rows (~20 s)
```

## Verdict

**Yes. The worst-case skyline (21 rows, Chicago, Cincinnati, New York, Washington) fits untrimmed, together with
the dashboard (4 tile rows, phase 0) and the message line.** It needs no new nametable rows and no kernel change
beyond the per-line skyline Y (`YTAB`) that option A needs anyway. Two things make it fit:

1. **The label rows are dropped** (debug only). Tile row T28 then holds skyline rows 17-21.
2. **"Double-duty" cells.** In the right half (NT1) of some road rows, every cell is solid ground in the band.
   The dashboard, the message line and the sprite-0 hit tile sit in those cells. Each such cell's tile index points
   to a solid-ground copy in `$0000`, so the band (which reads `$0000`) still shows ground. In `$1000` the same index
   holds the dashboard, message or hit art, and the top and bottom regions read `$1000`. The attribute bits still
   work: ground is colour 1 in all three road palettes BG1-BG3, so the dashboard maps its 3 palettes to BG1-BG3.
   The cost is CHR, not rows: 126 `$0000` slots become ground copies.

**Without double duty it does not fit.** The dashboard has to be 4 consecutive tile rows in one half with its own
attribute quadrants. After dropping the labels there is one free quadrant pair, plus two tile rows that are forced
to palette 3. Needed (`strict`):

| layout without double duty | pairs needed (15 exist) |
|---|---|
| as built, 21-row skyline, dashboard contiguous | 17: **short by 2 pairs (4 tile rows)** |
| as built, 16-row skyline, dashboard contiguous | 16: short by 1 pair, even with every skyline trimmed |
| M3 (kernel tweak below) + 16-row skyline + contiguous dashboard | 15: fits, 18 of 22 skyline images trimmed |
| M3 + 21-row skyline + dashboard split at line 194 | 15: fits, but ~1.76k cycles/frame busy-wait |

FEASIBILITY finding 1 ("fits, just") counted pixel rows. It left out the attribute pairing and the fact that the
dashboard must be vertically contiguous.

## 1. Constraints

- **Per-line Y (kernel).** Each band line writes `$2006` (the NT bit, from `TN`), then `$2005` = full Y (fine Y +
  coarse Y), then `$2005` = X, then `$2006` low = `TC | ((Y >> 3) & 7) << 5`. So the coarse-Y low bits are written
  twice: the low byte is an immediate per line. So **any pixel row can be shown on any line**, and the rows are
  non-contiguous at pixel granularity. The marking-on variant is `Y | $80` (`lda [vp],y` + `ora #Y`). It needs off
  rows at Y <= 111 and the variant at Y + 128, which keeps both `$2006` bytes the same.
- **Tile-row granularity.** Different contents in the 8 pixel rows of one tile row need their own tiles. In practice,
  each tile row belongs to one content, or its cells are duplicated.
- **Attributes.** A 16x16 quadrant spans 2 tile rows (an aligned pair) and 2 columns. Each half has its own
  attribute table. The road zones are BG1 (lines 83-112), BG2 (113-160) and BG3 (161-184). The horizon and skyline
  use BG0. The 88 marked lines are 5.5 pairs, so the zone-3 remainder (lines 177-184) leaves one palette-3-only
  tile row in the off region (T11) and one in the variant region (T27).
- **Pattern tables.** The band reads BG `$0000` (`$2000 = $88` at line 63). The top region (lines 0-62) and the
  bottom region (178-239) read `$1000`, where every road tile index must be blank. Those two regions show
  **consecutive** rows, because the PPU increments Y, unless a timed write moves `v`. Any row they show must
  therefore be blank in `$1000`, or be their own content.

## 2. Row map L1 (both nametables; Y = pixel row; checked by `nes_layout_check.py`)

| tile row | Y | half L (NT0 `$2000`) | half R (NT1 `$2400`) | attribute (band palette) |
|---|---|---|---|---|
| T0-T1 | 0-15 | road off, lines 97-112 | same | BG1 |
| T2-T4 | 16-39 | road off 113-136 | same | BG2 |
| **T5** | 40-47 | road off 137-144 | same + **message, cols 38-61 (double duty)** | BG2 (the message uses BG2 slot 3) |
| T6-T7 | 48-63 | road off 145-160 | same | BG2 |
| **T8** | 64-71 | road off 161-168 | same + **sprite-0 hit tile, col 63, px row 5** | BG3 |
| T9-T10 | 72-87 | road off 169-184 | same | BG3 |
| T11 | 88-95 | spare (BG3-only partner of T10) | spare | BG3 |
| **T12-T13** | 96-111 | **mesa (<= 16 rows) / skyline rows 1-16** (512-px circle rows) | same | BG0 |
| **T14-T15** | 112-125 | road lines 83-96 (126-127 unused) | same + **dashboard rows d0-d1 (double duty)** | L: BG1; R: dashboard palettes (BG1-3) |
| **T16-T17** | 128-143 | variants 97-112 | same + **dashboard rows d2-d3 (double duty)** | L: BG1; R: dashboard palettes |
| T18-T26 | 144-215 | variants 113-184 | same | BG2 / BG3 as T2-T10 |
| T27 | 216-223 | spare (BG3-only partner of T26) | spare | BG3 |
| **T28** | 224-231 | **skyline rows 17-21** (224-228; 229-231 spare) | same | BG0 |
| T29 | 232-239 | spare (BG0-only partner; former labels) | spare | BG0 |

Spare: T11, T27 and T29 (both halves), rows 229-231 and 126-127, plus any other all-ground cells of the half-R
road rows.

The checker verifies:
- every L1 band row has one owner, and the variant rule holds;
- every double-duty cell is solid ground on every pixel row the band shows (T14-T17 R, T5 cols 38-61, T8 col 63);
- all 480 attribute quadrants are consistent: each dashboard quadrant gets its own palette (BG1-3), and the road
  under it is ground, so any of BG1-3 is correct there;
- the top and bottom windows (section 3);
- the skyline and mesa row counts, and the CHR budget.

Not checked by the tool: the cycle numbers in section 5.

## 3. Top and bottom regions (scroll values)

**Top (lines 0-62, BG `$1000`).** The NMI scroll is X = 272 (NT1 + 16 px) and Y = 10. Line 30 then shows row 40,
and the message cells land on screen x 32-223, which is the Atari's narrow playfield from clock `$40`.

Lines 0-62 show rows 10-72 (T1-T8). They are all road cells, so they are blank in `$1000` and show the sky
(backdrop). The exceptions are the message cells (lines 30-37) and the hit tile: it is in T8 at screen x 232, on
**line 59**, which is 3 lines earlier than today. The hit has to move up because the message colour shares a
palette slot that the band needs back before line 63 (section 5). The checker confirms that no mesa, skyline or
dashboard cell is visible in this window.

**Bottom (lines 178-239, BG `$1000`).** The dashboard palette write turns rendering off during line 178. When it
turns rendering back on, it sets `v` = T14 pixel row 1 at X = 256 (NT1). Lines 179-209 then show the dashboard
(T14-T17 R). Lines 210-239 show T18-T21 R, which are road variant rows, so they are blank and appear black.

Line 178 is blank, so dashboard pixel row 0 is lost: 4 px in the static frame. To keep that row, shift the
dashboard down by one line instead. That is a user choice, listed under the risks. **Decided (D25) and built: the
dashboard is one line lower, row 0 on line 179 (`v` = T14 row 0), lines 179-210.**

## 4. CHR map

| pattern table | slots | contents |
|---|---|---|
| `$0000` (band) | 0-30 | road tiles (31: off rows, variants, lines 83-96); 0 = solid ground |
| | 32-121 | horizon pool: mesa set (max 62, terrains `$09/$0D`) or skyline set (max 90, Atlanta), swapped once per leg |
| | 122-222 | 101 solid-ground copies (dashboard cells; the dashboard's static blank uses index 0) |
| | 223-246 | 24 solid-ground copies (message cells) |
| | 248 | solid-ground copy (hit cell) |
| | 31, 247, 249-255 | **free: 9** (sprites) |
| `$1000` (top/bottom + sprites) | 0-30 | **blank** (road indices seen in the top and bottom windows) |
| | 32-121 | **free: 90** (the pool indices are never shown in the top or bottom windows), 45 aligned 8x16 pairs |
| | 122-222 | dashboard: 52 static + 50 dynamic cells, minus the static blank (CHR-RAM rewrites per `DASHBOARD_G4.md` §4) |
| | 223-246 | message: 24 slots, rewritten per message (192 B, spread over 2-3 frames) |
| | 248 / 249 | hit tile (1 opaque pixel, row 5) / blank: also sprite 0's 8x16 pair |
| | 31, 247, 250-255 | free |

The used counts come from the checker: `$0000` 247 used, 9 free; `$1000` 157 used, 99 free. **Sprites get about
108 tiles (about 53 8x16 pairs)**, almost all in `$1000`. That is close to FEASIBILITY's earlier estimate (font +
sprites sharing about 80-90 `$1000` slots). The label font is gone.

## 5. Palette timeline per frame

**Two blanking palette writes per frame.** The NMI already uploads 32 bytes (`nmi.s`, backdrop repeated at
`$3F04/$3F08/$3F0C`). These writes add about 0.45k cycles per frame to the ~1.8k projected margin (FEASIBILITY
Stage 4).

| when | what | cycles (estimate) | screen cost |
|---|---|---|---|
| vblank (NMI) | band palettes as today, except `$3F0B` (BG2 slot 3, normally the road colour) = **message colour** (Atari PF0 = frame counter, through the LUT); the road colour is kept in a ZP byte by `rd_colours` | ~10 in `rd_colours` | none |
| lines 30-37 | message glyphs = BG2 index 3 | 0 | none |
| hit on line 59, hblank 59 | rendering off; `$3F0B` = road colour (preloaded regs: `sta $2001`, `stx/sty $2006`, `lda zp`, `sta $2007`). Afterwards `v = $3F0C`, which holds the sky colour, so the palette-hack colour is invisible | **19** (fits the 28-cycle hblank) | line 60 blank = sky (invisible) |
| line 60 / hblank 60 | while rendering is off: scroll writes for line 61 (a road row = blank), then `sta $2001` on | ~30 | no sprites on line 61 (sky) |
| lines 61-62 | blank rows; the kernel starts at line 63 as today (fixed delay counted from the hit, +3 lines) | | |
| **window A cost** | the logic must end by line 59 instead of 62 | **~340** | |
| hblank 177 (dot >= 257) to dot 320 of 178 | rendering off; `$3F00 = $0F` (black backdrop); re-address `$3F05`; 11 writes `$3F05-$3F0F` = dashboard P0/P1/P2 mapped to BG1/BG2/BG3 (`$01 $10 $22`, `$10 $35 $26`, `$10 $28 $28`; dummies `$3F08/$3F0C` = black); `v` for line 179; on | **124 of ~135 available** | **line 178 blank**, with streaks of the colours being written (palette hack); dashboard row 0 lost |
| **window B cost** | the kernel returns about 1 line later than today's restore at line 177/178 | **~110** | |

With the full 16-entry sequential write (`$3F00-$3F0F`), the sequence takes 138 cycles, which is more than the
135-cycle window: that would mean 2 blank lines. If the 124-cycle sequence slips on real hardware, the safe budget
is also 2 blank lines (178-179). Writes timed to fall only in hblanks (about 2-3 entries per hblank, with `v` parked)
would need about 6 lines: not useful.

**Relation to the kernel windows (FEASIBILITY Stage 4).** Window A (NMI exit to hit) shrinks by 3 lines. Window B
starts about 1 line later. Even frames already run into vblank and end by line 250, so neither write collides with
the logic. Both writes are inside the kernel call (the hit poll and its tail).

## 6. Skyline under L1 (D20 option A)

- **Rows.** The skyline uses YTAB rows 96-111 (16) + 224-228 (5) = 21, all in BG0 quadrants. The mesa uses 96-111
  (up to 16, terrains `$09/$0D`). These rows do not need to be contiguous: the kernel writes the full Y every line.
- **Kernel.** The horizon lines (and lines 83-88 in skyline mode) take Y = `YTAB[k0 + j]`. The low byte's coarse-Y
  bits become `(Y & $38) << 2` (`and #$38`, `asl`, `asl`) instead of the per-line `ora #imm`. That adds ~10-12
  cycles per line, inside the 54-62-cycle delay sleds, so the band cost is 0. Row 224-228 → `ora #$80` equivalent;
  rows 96-111 → `$80/$A0`.
- **Swap.** Once per leg, the skyline tiles (max 90) go into the pool slots and the 21 rows into T12-T13 + T28.
  That is 1,616 B in the worst case, while the band is blank (`CITY_SKYLINES_PER_CITY.md`). In normal play, T28
  is unused.

## 7. Fallbacks (only if double duty is rejected)

- **M3 (kernel tweak).** Put the variant of lines 177-184 in the same pair as their off rows: VAR byte `$08` for
  steps 40-43, plus `OR $20` into the low `$2006` byte. That is about +10 cycles on 8 lines, inside the sleds. It
  frees one pair (the two BG3-only tile rows).
- **Dashboard split at line 194.** d0-d1 in half L and d2-d3 in half R of one pair, with a second timed scroll write
  at line 194. That costs about 15.5 lines of busy-wait, ~1.76k cycles per frame, which uses up the whole margin.
  A DMC-IRQ timer could make it cheap, but that is unverified.
- **Bottom trim to 16 rows** (user rule: trim the bottom, never the top), for M3 + contiguous dashboard.
  `trim` gives the trimmed art rows per skyline image. The skyline tile counts in brackets drop a lot, because the
  bottom rows hold the densest art:

| trim | cities (circle rows) |
|---|---|
| 0 | Albuquerque, Billings, El Paso, Charlotte (12), Las Vegas (12), New Orleans (15), Phoenix (16) |
| 1 | St. Louis (17; 52 -> 52 tiles), Nashville (17; 58 -> 58) |
| 2 | Salt Lake (18; 56 -> 49), Los Angeles (18; 55 -> 48) |
| 3 | Seattle (no leg ends there), Detroit, San Francisco, Dallas, Houston, Atlanta (19; Atlanta 90 -> 61) |
| 4 | Minneapolis, Portland, Denver, Miami (20) |
| 5 | Chicago (68 -> 27), Cincinnati, New York, Washington (21): art rows 54-58 removed |

## 8. Risks and open points

1. **Double duty depends on the generated road layout.** If D, the spans or the traces change, the all-ground right
   halves can shrink. Re-run the checker after every `nes_road_gen.py gen`. The generator would also have to write
   the dashboard, message and hit indices into those cells and emit the `$0000` ground copies.
2. **`$0000` is nearly full** (9 free). Sprite tiles live mostly in `$1000` (~99). The sprite need is Stage 5
   (traffic shapes per band); if it is over ~100 tiles, a per-leg/phase CHR swap or fewer pool tiles is needed.
3. **Mid-frame rendering off/on (lines 59-60 and 177-178).** On real 2C02s, switching rendering off mid-frame can
   corrupt OAM. It should happen in hblank, and that is unverified here (Mesen only, like the kernel's dot timing).
   Sprites are missing on lines 61 and 179.
4. **Line 178 streak.** While the palette is written, the blank line shows the colours being written. Measure on
   Mesen (port 9101) before committing. Alternatives: accept it, or shift the dashboard down 1-2 lines.
5. **The rpm-box blink has no 4th palette.** BG0 is not ground-compatible, so the dashboard cannot use it. Use the
   CHR rewrite of the 6 box cells (96 B per blink edge) or a sprite (`DASHBOARD_G4.md` §4).
6. **The hit pixel is a visible 1-px dot** at x 232, line 59, in the T8 palette, as today's hit pixel is. It could be
   hidden with a sprite-0 colour equal to the sky (1 sprite palette entry).
7. **The message colour shares BG2 slot 3 with the road colour.** If the line-59 restore is ever skipped (for
   example in a lag frame), the road shows the message colour for one frame. The restore therefore runs inside
   `rd_kernel`, every frame.
8. The cycle numbers are estimates. The palette writes, the hit move and the YTAB lines need a Mesen measurement
   when they are built.
