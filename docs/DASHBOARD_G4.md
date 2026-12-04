# Dashboard and message line at 1.5x: evidence for gate G4 (and G3 colour findings)

Stage 4, 2026-12-04. Nothing here is integrated into `src/`; candidate data is in `assets/nes/dashboard/`.
No recommendation is made: no candidate is better on every axis (see "What the user decides").

Reproduce (offline, from existing Altirra dumps and screenshots; Altirra itself was not run):

```powershell
python -I tools/dash_atari.py check --all   # renderer vs 52 screenshots -> tests/data/dash_render_check.json
python -I tools/dash_g4.py                  # candidates, counts -> tests/data/dash_g4.json, shots/dashboard/, assets/nes/dashboard/<rule>/
python -I tools/dash_msg.py                 # message line -> tests/data/dash_msg.json, shots/dashboard/msg_lines.png, assets/nes/dashboard/msg/
```

## 1. Ground truth: the dashboard is extracted, not redrawn

`tools/dash_atari.py` renders the dashboard from a 48 KB RAM dump: 4 ANTIC mode-2 lines (DL `$0A00`, LMS `$751A`,
beam 185-216, wide playfield, CHBASE `$70` = charset `$7000`, CHACTL `$02F3`) plus the PMG set up by the DLI tail
`$8EA3-$8F2D` (COLPF2 = COLBK = 0, COLPF1 `$0A`, PRIOR `$08`; GTIA hi-res rule: a set pixel shows COLPF1's
luminance with the hue under it). SMC operands (needle HPOS, radar light, P3) are read from the dump.

**Check: 52 driving dumps, 0 px differ** after allowing for the blink phase (9 dumps differ by 48 px = radar light M0
or 256 px = P3; toggling that object gives 0 px: the dump is read a moment after the screenshot).

RE facts found on the way (static listing + the 0-px render, not separately traced):

| Element | Atari object | NES-relevant |
|---|---|---|
| grey outlines, labels, digits | mode-2 chars, `$0A` on black | 1.5x problem (G4) |
| rpm digit box | **P3** quad, data `$0F` rows 192-199, HPOS `$40`, colour `$80` | spec 5j's "P3 rev warning light" **is the rpm box**: it blinks (HPOS 0/`$40`) while over-revving |
| timer box | P2 quad, data `$1F`, HPOS `$6C`, `$80` | |
| mph box | M2 + M3 quad (`$AB`, `$A3`), `$80` | |
| digits in boxes | GTIA: COLPF1 lum + box hue = `$8A` | |
| rpm / mph needle | P0 `$4C` / P1 `$1C` (spec 5j) | over a set char pixel: `$4A` / `$1A` |
| fuel bar | M1 normal width, rows 190-199, HPOS `fuel/2 + $34` (fuel 0..`$2A`) | |
| radar light | M0 double width, rows 194-199, HPOS `$C2`/0 | |
| low-fuel glyphs | chars `$3A/$3B` at `$757E/$757F` (row 2 cols 4-5), flash with frame bit 3 below 8 units (`$A95F`) | |
| odometer | chars `$67-$6A` (`$6A` shown inverse = tenths), glyph rows copied from the strip `$7400` | **strip order (open in spec 5j) read from RAM: digits 0..9 at `$7400 + 8d`, then a second 0 at `$7450`** (rows 1-6 drawn, 0 and 7 blank) |
| digits 0-9 | char codes `digit_chars $1036` = `36 2B 2C 2E 2F 21 22 23 24 35`; colon `$2D` | |

## 2. Geometry: why only the glyph columns are the problem

D15 maps colour clock c to NES x = `(((c-$2C)*3)>>1)+2`. A mode-2 char is 4 clocks = 8 hi-res px and the wide
playfield starts at clock `$20`, so the visible window (`$2C`) starts on a char boundary: **every char cell is exactly
6 NES px, char n of a line at x = 2 + 6(n-3)**, 42 chars = 252 px. All PMG objects (boxes, needles, fuel bar, radar)
are colour-clock objects and resample with D15 unchanged; their edges fall on char boundaries (box edges at multiples
of 4 clocks). Only the 8 hi-res columns of each glyph have to become 6. The colour of an NES pixel is then decided from
the colour under its NES column (GTIA rule), so no colour bleeds across a box edge in any candidate.

Vertical: 1:1. Beam 185-216 follows the road (beam 184 = NES line 177 in the kernel), so the natural NES lines are
178-209 (y phase 2 in the 8/16-px grid: 5 tile rows, 3 attribute rows). With the bottom region's scroll write at line
178 setting fine Y so that the dashboard starts on a tile row (phase 0): 4 tile rows, 2 attribute rows.

## 3. Candidates (pictures: `shots/dashboard/`)

Same physical scale in every picture (Atari 336 hi-res px x3 = NES 252 px x4).

- `g4_candidates.png`: whole dashboard, Atari screenshot rows + the 4 rules (reference frame `shots/atari/survey/drive_cruise_600`).
- `g4_zoom_centre.png`, `g4_zoom_left.png`: rpm box .. mph box, and fuel/rpm, at x6/x8.
- `g4_glyphs.png`: the 10 dashboard digits and the 10 odometer strip digits per rule.
- `nes_<rule>_decoded.png`: the static frame decoded from the generated CHR + nametable + attributes + palettes (self-check, 0 px vs the NES image for all 4).

| | A `left` | B `keep34` | C `or34` | D `fit` |
|---|---|---|---|---|
| rule per char (hi-res cols 0-7 -> 6 NES px; `[a,b]` = OR) | `0 2 2 4 6 6` | `0 1 2 4 5 6` | `0 1 [2,3] 4 5 [6,7]` | per glyph: the 6-group partition with fewest mixed merges, ties -> C; digits share one (`0 1 2 [3,4,5] 6 7`), odometer strip another (`0 [1,2] [3,4] 5 6 7`); 95 of 128 codes differ from C |
| origin | `resample15.py --hires-ok` (mode-E rule) | earlier dry run `--hires keep34` | new | new ("6-px glyph resample") |
| set px of the static frame dropped (of 1,811) | **904** | **425** | 0 | 0 |
| mixed column pairs merged (strokes thickened / gaps closed) | 0 | 0 | **314** | **92** |
| look (my reading of the PNGs; the user judges) | strokes on odd columns vanish ("rpm", "mph", dial ticks broken), digits blocky | thin vertical strokes lose their right column (dial outline gaps, 7-seg digits' right side 1 px) | nothing lost, outlines and digits bolder, some gaps closed | dashboard digits narrow and clean (`.##.##`), labels close to C; odometer digits worse than B/C (left stroke 1 px) |
| CHR tiles, phase 0 (static unique + dedicated dynamic cells) | 52 + 50 = **102** | 102 | 102 | 102 |
| CHR tiles, phase 2 (natural line 178) | 43 + 69 = 112 | 44 + 68 = 112 | 112 | 112 |
| nametable rows | 4 tile rows (32 px), phase 2: 5 | same | same | same |
| BG palettes (black = backdrop) | 3 | 3 | 3 | 3 |
| attribute areas over 3 colours | 1 (phase 2: 1) | 1 (phase 2: 2) | 1 (2) | 1 (2) |

The CHR and palette numbers are the same for all rules because they are set by the PMG geometry (needle sweep, boxes),
not by the glyph rule. A 5th variant, **re-spaced digits on 8-px tiles** (nametable-only digit updates, 1 byte per
digit), was measured but not drawn: the boxes are 16 clocks = 24 NES px for 4 rpm digits (needs 32), timer 30 px for
5 chars (needs 40), odometer 30 px (needs 40); the extra width overlaps the dial ovals, i.e. it needs a re-layout of
the extracted art (a redraw), so it is outside "extract, never redraw" unless the user allows it.

Palettes (phase 0, NES): `$0F` backdrop; P0 `$01 $10 $22` (box blue, grey, digit blue); P1 `$10 $35 $26` (grey, rpm
needle, rpm needle over a face pixel; also the radar light); P2 `$10 $28 $28` (grey, mph needle/fuel bar `$1C` and
`$1A` both map to `$28`, so slot 3 duplicates slot 2 to keep needle updates in one plane). P3 is free (see G3 below:
e.g. for the rpm box blink).

Generated data (phase 0, static frame: no needles/fuel bar/radar/low-fuel glyphs; rpm box shown; digits as in the
dump): `assets/nes/dashboard/<rule>/dash.chr` (102 tiles, NES planar), `dash_nt.bin` (4 x 32), `dash_attr.bin`,
`dash_pal.bin`, `layout.json` (palettes, and every dynamic cell with its CHR slot, groups and planes).

## 4. Dynamic parts: CHR-RAM rewrite cost (all rules alike within 1 byte)

Every cell that any dynamic element touches gets its own CHR slot (50 cells at phase 0) and is rewritten in CHR-RAM.
A nametable-swap alternative (precomposed tiles) costs too many tiles: rpm 26, timer 53, mph 38, odometer 429,
needles 75 + 88 (CHR-RAM rewrite needs 2 + 5 + 3 + 4 + 8 + 10 slots instead). Palette slot order is chosen so each
element changes one bitplane per tile where possible (8 B instead of 16 B).

| element (group) | dedicated cells | planes | per update (from all transitions) |
|---|---|---|---|
| rpm needle, 37 positions | 8 | 1 | step 1: max 4 tiles / 32 B, mean 2.0 / 15.8 B; step 2: max 4 / 32 B, mean 2.3 / 18.3 B |
| mph needle, 44 positions | 10 | 1 | step 1: max 4 / 32 B, mean 2.2 / 15.6 B (D: 16.4); step 2: max 4 / 32 B, mean 2.6 / 18.7 B |
| rpm digits (2 dynamic, "00" fixed) | 2 | 1 per change | one digit: max 2 tiles / 16 B |
| timer (4 digits) | 5 | 1 | one digit: max 2 / 16 B; 09:59 -> 10:00 all 5 / 40 B |
| mph (3 digits) | 3 | 1 | one digit: max 2 / 16 B; all 3 / 24 B |
| odometer (4 rolling chars) | 4 | 1 per change | one char roll step: max 2 / 16 B; all rolling (x99.9) 4 / 32 B |
| low-fuel glyphs | 2 | 1 | 16 B on each blink edge (every 8 frames below 8 units) |
| radar light | 2 | 1 | 16 B every 2 frames while radar is on |
| rpm box blink (P3) | 6 | 2 | 96 B per blink edge: use the free 4th palette instead (box palette copy with the blue entries = black/grey), 0 VRAM |
| fuel bar (M1) | 10 | 2 | better as one 8x16 sprite (2 clocks = 3 px x 10 rows): 0 VRAM, 0 CHR cells |

**Per frame under D21** (needles 15 Hz: rpm needle on one odd frame, mph on the next; digits on every odd frame as on
the Atari; stripes cost ~48 cycles + 8 per byte in the NMI; the spike measured 12 stripes / 88 B ending 753 dots
before the end of vblank, i.e. a drain budget of about **1.5k cycles**, `docs/FEASIBILITY.md` extras budget):

| odd frame | stripes / bytes | NMI drain (est.) |
|---|---|---|
| typical: one needle (2-3 tiles) + rpm 1.5 + mph 1.6 + odometer 1.5 tiles | ~7 / ~55 B | ~0.8k |
| worst everything at once: needle 4 + rpm 2 + timer 5 + mph 3 + odometer 4 + low fuel 2 + radar 2 tiles | 22 / 176 B | ~2.5k: **does not fit**; needs a cap (e.g. 12 stripes) with the rest deferred to the next odd frame (timer and low-fuel glyphs are the natural ones to defer) |
| worst with needle + rpm + mph + odometer only | 13 / 104 B | ~1.5k: at the limit |

Compared with the spike's assumption (needles as 6 tiles x 8 B each, odometer 4 x 8 B, timer 5 + mph 3 nametable
bytes): needles are cheaper on average (2-2.6 tiles), but with 6-px digit cells the digits are CHR rewrites (8 B per
tile) instead of 1 nametable byte per digit.

## 5. Message line (`tools/dash_msg.py`, `shots/dashboard/msg_lines.png`)

Mode 6, beam 37-44 (NES lines 30-37), **narrow playfield** (VBI `DMACTL=$31`): 16 chars from clock `$40`, so
NES x 32-223 (12 px per char: 2 chars = 3 tiles, 24 tiles per line). Not hi-res: D15 applies directly, no G4 issue.
Font = OS ROM (CHBASE `$E0`; the DLI switches to `$70` only at beam 69). The 27 chars used by the 16 lines
(14 `msg_select` lines + attract `"START" ENGINE` / `"SELECT" FIELD`) are **identical in AltirraOS and the Atari XL OS
ROM**; glyph masks checked against **36 screenshots: 0 px differ**. All text is PF0, and PF0 = the frame counter
(`$BF75`): the line cycles through every colour value each frame.

| | count |
|---|---|
| unique tiles if all 16 lines are precomposed | 98 (too many next to the dashboard) |
| per message change as a CHR-RAM rewrite of 24 fixed slots (plane 0) | 24 tiles, 192 B (messages change rarely: spread over 2-3 frames) |
| nametable rows | 1 tile row (8 px), top region |
| colour | 1 palette entry rewritten every frame (Atari byte -> NES LUT), 0 VRAM beyond the palette upload |

Data: `assets/nes/dashboard/msg/msg.chr` (98 precomposed tiles), `msg_nt.bin` (16 lines x 24), `layout.json`.

## 6. G3 colour findings (for the user)

1. **No BG palette is free for the dashboard.** The main ROM uses BG0 for the horizon and BG1-3 for the three road
   zones, and the backdrop is the sky colour (`road_live.s rd_colours`). The dashboard needs black + 3 palettes
   (black as a normal entry instead of the backdrop: 12 attribute areas over 3 colours, i.e. not drawable). So the
   dashboard requires a palette rewrite between the road band (line 177) and the dashboard (178+): rendering off for
   a few lines there (they show as backdrop/black), or the dashboard moved down by that many lines. Not measured.
2. **Message line colour**: 1 extra entry (cycling PF0) in the top region, where BG0 holds the horizon colours: same
   issue on a smaller scale (a palette write in the plain-sky lines between NES line 38 and 62, or a slot taken from
   the horizon palette).
3. **One attribute conflict** (phase 0; 2 at phase 2): area x 144-159, y 0-15 holds the timer box's right edge (blue,
   digit blue, grey) and the mph needle's left half (yellow) for mph needle positions `$20-$29` (speed byte 24-60,
   about 48-120 mph: common): 1-5 needle pixels per frame would show in a box colour. Options: those pixels grey, the
   needle part in that area as a sprite, or accept.
4. Two Atari colours collapse in the NES map: `$1C`/`$1A` -> `$28` (mph needle over a face pixel looks the same as on
   black); `$4C`/`$4A` stay distinct (`$35`/`$26`).

## 7. What the user decides for G4

- **The glyph rule**: A (mode-E rule, loses half the strokes), B `keep34` (drops 1 column in 4: thin right strokes
  vanish), C `or34` (keeps every stroke, bolder, closes some gaps), D `fit` (per glyph; cleanest dashboard digits,
  weaker odometer digits). Mixing is possible (e.g. D for digits, C or B for the rest, B for the odometer strip):
  the tools take the rule per char code. Compare `shots/dashboard/g4_zoom_centre.png` and `g4_glyphs.png`.
- Whether re-spacing the digit fields onto 8-px tiles (a re-layout, not an extraction) is acceptable: it would trade
  CHR-RAM digit rewrites for nametable bytes.
- With G3: how to give the dashboard its own palettes (mid-frame palette write after line 177) and the y phase
  (phase 0 = 4 tile rows / 102 CHR, needs fine Y set at line 178; phase 2 = 5 rows / 112 CHR).

Budget context: 102 dashboard tiles + 24 message slots = 126 of the 201 free slots of the bottom/top pattern table
`$1000` (`docs/FEASIBILITY.md` prototype A: font, sprite tiles and hit tiles share that table), leaving ~75.
