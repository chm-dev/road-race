# Stage 6: flashing on the Atari map (RE, 2026-12-10)

Scope: the user's report that the start point and the destination arrow flash on the Atari map while the port draws one
colour. AltirraBridge, NTSC, own server per run (stopped by the script). No code or existing doc edited, no ROM built, no
Mesen run. Scripts: `tools/atari_map_flash.py`, `tools/atari_map_flash_pf1.py`. Captures: `shots/map_flash/`.

## 1. Answer

The report is right. Three separate things change colour on the map, all driven by `frame_ctr` (`$02`, +1 per frame).

| Element | Drawn by | Colour register | Colour sequence | Period (NTSC frames) |
|---|---|---|---|---|
| Destination arrow | **Player 2**, `tab_9328` (5 lines) | COLPM2 from `$B0` | `$1C` 4 frames, `$10` 4 frames | **8** |
| Start ring (current city) | **Player 3**, `tab_91B0` (7 lines) | COLPM3 from `$C5` | `$4C` 8 frames, `$40` 8 frames | **16** |
| City cross inside the ring (and every visited city) | **playfield** mode E pixels of value 2 | COLPF1 = `frame_ctr` | all 128 colours `$00,$02..$FE`, 2 frames each | **256** |

- Arrow and ring are **phase locked but not the same rate**: each ring edge falls on an arrow edge, and both turn bright
  together. One 16-frame cycle, 4 frames per step (ring, arrow): `($4C,$1C) ($4C,$10) ($40,$1C) ($40,$10)`.
- Palette RGB (Altirra NTSC): `$1C` CBD555 (yellow), `$10` 000200 (black), `$4C` FFAABF (pink), `$40` 360000 (very dark
  red). So the arrow blinks yellow/black and the ring pink/dark red.

### Corrections to `docs/STAGE6_MARKER_RE.md`

- Line 74 ("P2 colour changes per city, `$1C`/`$10`") is wrong: it is the 8-frame flash sampled at different frames.
- Lines 63-64 ("lavender/teal ring around ABQ is picture colour") are wrong: that ring is Player 3 around **Los Angeles**
  (the start city), caught in one flash phase.
- Its "teal arrow" and "lavender ring" are most likely `$1C` and `$4C` with red and blue swapped (`rawscreen` bytes are
  B, G, R). The real colours are yellow and pink.

### Evidence

- **Live (pixels or registers):** the three rates and colour sequences (arrow and ring decoded from screen pixels with
  RGB error 0); the arrow/ring phase; `frame_ctr` +1 per frame on the map; COLPM2/3 written at beam 37 and `$80` from
  line 186-187, `PRIOR $11` (line scan); the four map states of section 3; positions for cities 12 and 6 (ring), 14, 6 and
  others (arrow); nothing else inside the picture changing over 256 frames except the four players' boxes; the picture
  diffs of section 5.
- **Listing only:** the race-completed / disqualified path; why the dashboard does not cycle (COLPF1 is rewritten there);
  missiles on COLPF3; ring positions of the other cities.

## 2. Code

| Address | What |
|---|---|
| `$B85D-$B867` | `LDY #$10 / LDA #$04 / AND frame_ctr / BNE / LDY #$1C / STY $B0`: bright when bit 2 is clear |
| `$B869-$B873` | `LDY #$40 / LDA #$08 / AND frame_ctr / BNE / LDY #$4C / STY $C5`: bright when bit 3 is clear |
| `$8F71-$8F78` (`dli_map`) | `$B0` -> COLPM2, `$C5` -> COLPM3, at beam line 37 |
| `$8EF9-$8EFE` | `$80` -> COLPM3 and COLPM2 at beam line 186 (dashboard) |
| `$8FFD-$8FFF` (`dli_map`) | `LDA frame_ctr / STA COLPF1`: from about beam line 90, over the whole picture |
| `$80E3-$80EB` (`sub_8000`) | ring `tab_91B0` -> `$0F00 + tab_9516[city_from] - 4` |
| `$8084-$808A` | ring HPOSP3 = `tab_94AD[city_from] + 4` (patched into `$8F80`) |

- `$B85D` is on every `map_frame` path (also `$5C = 0`, through `final_standings_check`), so no input state stops it.
- **Sharing.** COLPM2/COLPM3 carry the flash only between beam 37 and 186. The only players using them there are the arrow
  and the ring. The dashboard's P2/P3 use `$80` and do not flash. Missiles use COLPF3 (`PRIOR = $11`). Over the picture,
  the only value-2 (COLPF1) pixels are the city crosses.

## 3. When it flashes

| State | Result | Evidence |
|---|---|---|
| Attract after boot | no map shown in the first 3,000 frames (`$3E` bit 7 clear at each 60-frame sample) | live |
| First map after START, no pick (arrow already on Albuquerque) | flashes; 128 frames = 8 ring periods, 16 arrow periods | live, pixels |
| After a stick pick (San Francisco) | flashes, same rate; arrow moves | live, pixels, 64 frames |
| Map after a leg (arrival **reached by poke** of `$3A:$39`) | flashes; ring moved to the new `city_from` (6) | live, pixels, 64 frames |
| OPTION map (`$5C = 0`) | flashes | live, pixels, 64 frames |
| Race completed / disqualified, before the standings screen | the registers keep alternating, ring visible; the arrow is probably off screen (`$C6 = $FF`, `STAGE6_MARKER_X_RE.md`) | listing only |

The crosses were sampled for 256 frames on the first map and on the map after a leg: after one leg both Los Angeles and San
Francisco cycle (10 value-2 pixels). A byte diff of the picture before and after the leg is exactly 5 pixels, the San
Francisco cross going from value 1 (white) to 2. So a leg's mark on the map is that cross becoming a cycling one.

## 4. Shape and position

Ring (`tab_91B0` = `1C 22 41 41 41 22 1C`), 7 clocks x 7 lines, 1x player:

```
..###..
.#...#.
#.....#
#.....#
#.....#
.#...#.
..###..
```

**The ring is exactly concentric with the city cross** (live for cities 12 and 6). In picture coordinates (mode E pixel =
1 colour clock, 128 x 89 picture at `$14E0`):

- cross centre `px = tab_94AD[c] - 56`, `py = tab_9516[c] - 90`
- ring: `px-3 .. px+3`, `py-3 .. py+3`
- arrow (same formula with `c = city_to`): `px-5 .. px-1`, `py+1 .. py+5` (below left of the cross, pointing up right)

Raw 336x224 screen: `x = 40 + 2*px`, `y = 73 + py`. For other cities the position follows from the two tables (same code
path as the arrow, which was verified for all cities earlier).

| City | `tab_94AD` | `tab_9516` | Ring HPOSP3 | Ring first PM line | Cross (px, py) | Measured |
|---|---|---|---|---|---|---|
| 12 Los Angeles | `$52` | `$94` | `$56` | 144 | (26, 58) | live |
| 6 San Francisco | `$4A` | `$81` | `$4E` | 125 | (18, 39) | live |

Also animated, not asked: P0 and P1 are the **route start and finish flags** (green `$C4` near Los Angeles, white `$0C` at
New York). They change shape every 4 frames (4 pictures, `map_anim` / `sub_7A45`, tables `tab_8C76/8C9E`), not colour.
The NES draws neither.

## 5. NES side (read from the source; not built, not run)

### What the port has now

- Arrow: OAM 60-61, sprite palette 2 colour 1 = `$20` (white), fixed (`mapscreen.s` map_upload).
- Ring: **not drawn** (it is a player, so it is not in the bitmap).
- Crosses: picture colour 2 = BG palette 0 colour 2 = `$2D`, fixed.
- **Separate bug found: the NES picture marks Albuquerque as visited.** `build/state_trace_scratch/cl_map_ram.bin`, the
  source of the NES map, was dumped on a later map (`city_from = 14`), so it holds value-2 pixels at Los Angeles **and**
  Albuquerque; `map_screen_data.s` shows both crosses in colour 2. The Atari first map has only the Los Angeles one;
  Albuquerque's is white (value 1). Byte diffs against a live first-map picture: `cl_map` differs in exactly those 5
  Albuquerque pixels (1 -> 2); `cond_snow_map_ram.bin` is **identical** over all 89 lines, so it is a clean source (also
  `shots/map_flash/pic_first_map.bin`). Fix this before colour 2 is cycled, or Albuquerque will cycle too.

### Colours (`_rd_a2n`, `tests/data/palette_map.json`)

| Atari | NES | Note |
|---|---|---|
| `$1C` | `$28` | arrow bright |
| `$10` | `$0F` | arrow dim. It is black on the Atari too, but the user's rule is "black only for night": offer `$08`/`$07` as the choice |
| `$4C` | `$35` | ring bright |
| `$40` | `$07` | ring dim (`$06` is the second match and is redder) |
| cross | `_rd_a2n[ctr >> 1]` | full cycle through the table; some steps are `$0F` |

### Method (independent of the map scale)

1. **Phase source: `_sys_time`** (zero page `$22`, +1 per NMI). Do not use `g_02`: it counts main-loop passes, and whether
   the map loop holds 60 Hz was not measured.
   - arrow: `_sys_time & 4` clear -> `$28`, else `$0F`
   - ring: `_sys_time & 8` clear -> `$35`, else `$07`
   - cross: `_rd_a2n[_sys_time >> 1]` (index = low byte shifted right once)
2. **Write the palette shadow only.** The NMI uploads all 32 bytes every frame (`nmi.s`), so there is no NMI, transfer
   buffer or fixed-bank change. Road frames do not write the shadow while pending (`rd_colours` returns early).
   - `__crt0_paletteShadow+19` (SP2 colour 1): arrow, as today
   - `__crt0_paletteShadow+20` (SP2 colour 2): ring (ring tiles drawn with bit plane 1 only)
   - `__crt0_paletteShadow+2` (BG0 colour 2): crosses
3. **Where:** the end of `map_split` (bank 6, runs once per pending frame), after PPUMASK is back on, so the split timing is
   untouched. `_rd_a2n` is in the fixed bank and readable from bank 6.
4. **Ring sprite:** two OAM entries (any hidden ones, e.g. 58-59), placed with the arrow in `mk_update` from `g_3C`,
   centred on the city cross at whatever scale is chosen (generate the per-city OAM X/Y with the arrow tables). The new
   scale should keep the ring just around the cross; at 2 px per clock it is 14 px wide (two 8-px sprites).

### What shares those entries on the map

- SP2: only OAM 60-61. Colours 2 and 3 are unused on the map. While driving, `_oam_car` rewrites `+19..+21` every frame, so
  nothing needs restoring.
- BG0 colour 2: only the crosses. No text or status tile in the `$0000` table uses colour 2 (checked on the generated
  data), the dashboard rows use BG1-BG3, and the hit cell uses palette 3. Re-check this after the rescale. `rd_colours`
  rewrites `+2` on driving frames, so it needs no restore either.
- Sprites per line: ring 2 + arrow 2 + sprite 0 = 5 at worst, under the limit of 8.

### Cost (estimates)

| Item | ROM (bank 6, 4,320 B free) | RAM |
|---|---|---|
| Arrow + ring flash | about 30 B | 0 |
| Cross cycle | about 10 B | 0 |
| Ring sprite: tiles 64 B, per-city OAM X/Y 54 B, placement and upload code about 40 B | about 160 B | 0 |
| **Total** | **about 200 B** | **0** |

Tiles: with the current O7 layout `$1000` slots 4-7 are free: they are zero in `map_t1a`, the picture does not use them,
and the "marker pairs 4-7" constant and comments in `nes_map_screen_2x.py` / `nes_map_tiles_2x.py` are stale (the marker
is at 118-121). Two 8x16 pairs, enough for a ring up to 16 x 16 px. Re-check after the rescale.

**Not covered:** visited-city crosses after a leg (route marks are not ported, so only baked-in crosses can cycle; the ring
does follow `city_from`), and the two animated flags.
