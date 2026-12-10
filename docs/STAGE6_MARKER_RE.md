# Stage 6: destination marker on the Atari map (RE, 2026-12-09)

**Corrected 2026-12-10 (`docs/STAGE6_MAP_FLASH_RE.md`):** the "per city" COLPM2 `$1C`/`$10` below is a flash over time, and
the ring around the start city is player 3, not picture colour.

Scope: subsystem 2 of `docs/STAGE6_MAP_RE.md` (destination marker, `race_end_check $B99F`). Atari live traces only
(AltirraBridge, NTSC, `xex/Great American Cross Country Road Race, The (1985).xex`). No code or other doc edited.
Playtests waived (2026-12-09): evidence is the trace, per-scanline register sampling and screenshots.

## Answer

- **The destination marker is a Player 2 (P2) player-missile graphic**, not a picture or text change.
- **`$0E00` is not a displayed DL line.** No LMS in the live map DL points into `$0E00-$0EFF`. The page is displayed
  through player DMA: `PMBASE = $08`, single-line resolution, `DMACTL = $3F`, so P2 data lives at `$0800 + $600 = $0E00`.
- **The 5-byte pattern** `0F 07 07 0D 18` is P2 graphics: one byte per scanline, 5 scanlines, 4 colour clocks wide.
- **Pointer:** `($CB) = tab_9516[city_to]`, `$CC = $0E`. Address = `$0E00 + lo`. The pattern is at `$0E[lo]`.
- **Vertical:** top scanline = `lo + 1`; screen row (336x224 raw frame) = `lo - 16`.
- **Horizontal:** `HPOSP2` (set per city, source not found); screen x ~ `2 * HPOSP2 - 82`.

## Formula (verified on 4 cities)

| city_to | name in map text | tab_9516 lo (`$CB`) | P2 top scanline | raw screen top row | HPOSP2 | raw x (bbox) | raw y (bbox) |
|---|---|---|---|---|---|---|---|
| 14 | Albuquerque (route "to") | `$93` | 148 | 131 | `$66` | 122-131 | 131-135 |
| 6 | San Francisco (stick, live) | `$81` | 130 | 113 | `$4A` | 66-75 | 113-117 |
| 3 | (poke) | `$75` | 118 | 101 | `$8A` | 194-203 | 101-105 |
| 15 | (poke) | `$9B` | 156 | 139 | `$7A` | 162-171 | 139-143 |

- y: `raw_y_top = tab_9516[city_to] - 16` (fits all 4: `$93-16=131`, `$81-16=113`, `$75-16=101`, `$9B-16=139`).
  The raw frame has 1 row per scanline with a 17-scanline offset (picture and text positions agree).
- x: `raw_x_left = 2 * HPOSP2 - 82`. Width 10 px (bounding box). Each colour clock is 2 raw px.
- The table `tab_9516` (16 bytes, `$9516`): `5F 6A 6D 75 73 68 81 7D 7F 81 7C 73 94 8B 93 9B`. Cities 6 and 9 share `$81`.

**Unresolved:** the source of `HPOSP2` per city (`$66 / $4A / $8A / $7A` for 14 / 6 / 3 / 15). It is not `tab_9516`.
The only `STA HPOSP2` writes in the disassembly are the traffic-band DLI (`$8E8A`, `$8F0C`, `$8F7D`, driving only).
The map's writer was not found; next step is a write watch on `$D002` during a map frame.

## Evidence

Traces (all NTSC, boot, `wait:400`, START held 5 frames, `wait:420` = map at frame 825 from boot; this is the
`map_drive` timing of `tools/atari_state_trace.py`):

1. `drive1.py` / `probe2.py`: state at the map (`city_from 12`, `city_to 14`, `$CB 93`, `$CC 0E`, `$5C FF`, `$6C 90`).
   Full DL walked (ANTIC `DLIST $0700`; `SDLST $0230` still reads `$0618` and is stale). Stick probe (up/down/left/right):
   `city_to` 14 -> 6 (up) -> 18 (down) -> 18 (left) -> 14 (right). Fire starts the leg (not used in probes).
2. `capture3.py`: `A_map_to14` (frame 825) and `B_after_up` (frame 865, stick up 20 frames) and `B2_settle`
   (frame 925). RAM diff: `$0E81-$0E85` changed `00 -> 0F 07 07 0D 18` (B), `$0E93-$0E97` changed
   `0F 07 07 0D 18 -> 00` (A -> B). No picture RAM (`$14E0+`) changed. Screen diff (raw 336x224, 4 bytes/px) localises
   the moved marker to raw x 66-75, y 113-117 (B) and erases the ABQ marker at 122-131, y 131-135.
3. `poke5.py`: `city_to` poked to 0, 3, 9, 12, 15 (RE shortcut, real bus writes), 3 frames each. `$CB` = `$5F $75 $81 $94 $9B`,
   matching `tab_9516`; `$0E[lo]` holds the pattern each time.
4. `scan7.py`: per city, one frame stepped with `scanlines(1)`, reading `gtia()` and `antic()['beam_y']` each line.
   P2 GRAFP rows with pattern `0F 07 07 0D 18`:
   city 14 at rows 148-152 (HPOSP2 `$66`); city 6 at 130-134 (`$4A`); city 3 at 118-122 (`$8A`); city 15 at 156-160
   (`$7A`) plus a stale copy at 118-122 (city 3's pattern still in `$0E75` from step 3). Stale copies also explain
   the duplicate clusters in step 3's screen diffs.
   The dashboard timer box uses P2 too (HPOSP2 `$6C`, rows 193-208 on every map frame), so P2 is shared.

Screenshots (scratchpad, not committed):
- `C:\Users\chm2\AppData\Local\Temp\claude\s\239866545312\scratchpad\marker\A_map_to14.png` (city 14, frame 825)
- `...\marker\B2_settle.png` (city 6, frame 925)
- zoom crops: `...\marker\crop_A_sw.png` (dark arrow at 122-131 / 131-135 = P2), `...\marker\crop_B_sw.png` (teal arrow at 66-75 / 113-117)
- poke set: `...\marker\P_city00.png`, `P_city03.png`, `P_city09.png`, `P_city12.png`, `P_city15.png`
- scanline data: `...\marker\scan7.json`

The lavender/teal ring around ABQ (screen about 88-99, 129-135) is not the P2 marker; it is picture colour. The P2 marker
is the dark arrow at 122-131 / 131-135 in A and the teal arrow at 66-75 / 113-117 in B (P2 colour changes per city).

## Caveats

- `$3D = 18` was reached by the stick (step 1). `tab_9516` has 16 entries, so `$CB` for cities >= 16 would read past the
  table. Unverified whether the stick can reach 16-18 or whether those values are transient.
- Both `$3D` values 6 and 9 map to `$81` (same pointer, same P2 row), so the x for cities 6 and 9 can differ even though the
  y matches. Not yet measured for city 9 (only the poke screenshot exists).
- The poke test uses direct bus writes (RE shortcut) and does not run the stick path; positions matched the stick path
  for cities 6 and 14.
- Colours: P2 colour changes per city (`COLPM2` `$1C` / `$10` / `$1C` / `$10` for 14 / 6 / 3 / 15).

## Open items

1. Find the writer of `HPOSP2` for the marker (watch `$D002` on a map frame; check `PC`, value and table index).
2. Check city_to > 15 (stick path, 18) and the city count.
3. Confirm city 9 and city 0 x positions with a scanline scan (`$D002`/`$D008-$D00B` per row).
4. The `SDLST` shadow (`$0230`) reads `$0618`, but ANTIC runs `$0700`. Use the ANTIC DLIST or `dlist()` for DL-based work.
