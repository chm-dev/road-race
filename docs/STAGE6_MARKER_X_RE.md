# Stage 6: destination marker x (HPOSP2 source) on the Atari map (RE, 2026-12-09)

Scope: the x position of the destination marker (P2 sprite) on the Atari map, which `docs/STAGE6_MARKER_RE.md` left open.
Atari live traces only (AltirraBridge, NTSC, `xex/Great American Cross Country Road Race, The (1985).xex`). No code or other
doc edited. Playtests waived (2026-12-09). All bridge servers started by these traces were stopped by their own `quit()`.

## Answer

- **HPOSP2 on the map is written by the map DLI (`dli_map`, `$8F30`) at `$8F7D`:** `STA HPOSP2` with `A = $C6` loaded by `LDA $C6` at `$8F7B`.
  The DLI runs once per map frame, so the P2 destination marker's HPOSP2 is `$C6` on every map frame.
- **`$C6` is written by `race_end_check` at `$B968`:** `STY $C6` with `Y = tab_94AD[city_to]` (loaded at `$B960`, `LDY tab_94AD,X`,
  `BNE L_B968`). It runs once per map frame (2412 writer hits in trace T2 across 2412 map frames).
- **Formula:** `HPOSP2 = tab_94AD[city_to]`, ROM table at `$94AD` (`X = city_to`, 27 valid entries; `[27] = $00` is the game-over case).
  Screen x from the previous spec (`2 * HPOSP2 - 82`) is unchanged here; this trace did not re-measure the screen geometry.
- **Verified for every city 0-26** (table below). The stick reaches 6, 13, 14, 18 from city 12. 16 and 17 are not reachable from 12;
  they are reachable from other cities by the neighbour rule (see "Stick reach").
- **Bonus (static + SMC note in disasm):** the FROM marker (P3) uses the same table: `$808A` writes `tab_94AD[city_from] + 4` into the
  immediate of `LDA #$56` at `$8F80`, and `$8F82` stores it to HPOSP3 (`$8F80` is an SMC site). The live disassembly shows `#$56`
  = `tab_94AD[12] + 4` = `$52 + 4`, consistent with `city_from = 12`. Not separately traced.

## Writers of HPOSP2 on the map (trace T1)

| PC | Instruction | Value (A) | Source | Per |
|---|---|---|---|---|
| `$8F0C` | `STA HPOSP2` (map setup code ending `JMP XITVBV` at `$8F2D`, not a DLI) | `$6C` | immediate, timer box | every map frame |
| `$8F7D` | `STA HPOSP2` (in `dli_map`, `$8F30`) | `$C6` | `LDA $C6` at `$8F7B` | every map frame |

The traffic-band writer `$8E8A` is the drive DLI and is not on the map. The earlier note "the only STA HPOSP2 writes are the
traffic-band DLI" was wrong for `$8F0C`/`$8F7D`: `$8F0C` is the map timer-box write and `$8F7D` is the map destination write.

## Per-city values (trace T2 + T3)

Each row: `city_to`, the table value `tab_94AD[city_to]` (ROM), the `$C6`/DLI value measured at `$8F7D` after the city was set,
and how the city was set. The DLI value always equals the table value.

| city | tab_94AD | DLI `$8F7D` A (= HPOSP2) | how set |
|---|---|---|---|
| 0 | `$52` | `$52` | poke |
| 1 | `$66` | `$66` | poke |
| 2 | `$82` | `$82` | poke |
| 3 | `$8A` | `$8A` | poke |
| 4 | `$92` | `$92` | poke |
| 5 | `$A6` | `$A6` | poke |
| 6 | `$4A` | `$4A` | **stick (up from 14)** and poke (T2, T3 both) |
| 7 | `$5E` | `$5E` | poke |
| 8 | `$6A` | `$6A` | poke |
| 9 | `$86` | `$86` | poke |
| 10 | `$92` | `$92` | poke |
| 11 | `$A2` | `$A2` | poke |
| 12 | `$52` | `$52` | start city (`city_from`) and poke |
| 13 | `$56` | `$56` | **stick (up-right from 12)** |
| 14 | `$66` | `$66` | **stick (right from 12)** and start (`city_to` at map entry) |
| 15 | `$7A` | `$7A` | poke |
| 16 | `$8E` | `$8E` | poke |
| 17 | `$9E` | `$9E` | poke |
| 18 | `$5A` | `$5A` | **stick (down from 12 or 6)** |
| 19 | `$6E` | `$6E` | poke |
| 20 | `$7E` | `$7E` | poke |
| 21 | `$8E` | `$8E` | poke |
| 22 | `$92` | `$92` | poke |
| 23 | `$9E` | `$9E` | poke |
| 24 | `$9E` | `$9E` | poke |
| 25 | `$52` | `$52` | poke |
| 26 | `$01` | `$01` | poke |

The `$C6` value at `$B968` (the `STY`) equalled the table value for all 27 cities too (the `writer` hits in T2).

Stick path, T2 (`mx_src.py`): start `city_to 14` (`$C6 = $66`), up -> 6 (`$4A`), down -> 18 (`$5A`), left -> 18 (no change), right -> 14 (`$66`).
All of these match the table at the DLI.

## Stick reach

- The destination is **not** a free choice of city. `map_select_dest` (`$B8A7`) compares the stick nibble with `map_stick_dirs`
  (`$910E`, 8 entries: `0E 0A 0B 09 0D 05 07 06`) and reads the neighbour list of **`city_from`**:
  `LDA city_leg_row,X` (`$807F`, table `$86C8`) gives a pointer low byte; `$B4 = $86` and `($B3),Y` for `Y = 0..7`, `AND #$1F` = city.
- Neighbour rows were decoded offline from the RAM dump `m0_ram.bin` (a previous map trace, `city_from 12`). For `city_from 12`:
  `[6, 6, 6, 6, 18, 18, 14, 13]`.
- Observed from `city_from 12` (trace T3, `mx_dirs.py`, each probe 20 frames pushed + 10 settle, `$3D` reset to 12 between probes):
  up -> 6, up-left -> 6, down -> 18, down-right -> 18, right -> 14, up-right -> 13, down-left -> 18, left -> no change.
  Down-left and left do not match the table's direction order as I read it (down-left should give 6, left should give 6).
  The reachable set (6, 13, 14, 18) matches; the direction-to-entry mapping for left and down-left is not resolved.
- Random cardinal walk, T2 (120 pushes of 12 frames, cardinal only): reached only `{6, 14, 18}`. Diagonals were not in this walk.
- **Cities 16 and 17** are neighbours of other cities (e.g. 16 from 9 or 15; 17 from 11, 16 or 23 in the decoded rows), so the
  stick reaches them only after `city_from` is one of those cities (a leg is needed). From `city_from 12` they are not reachable.
- City 0 is a neighbour of 6 and 7 (decoded rows). City 9 is a neighbour of 3 and 8.

## Trace log (all NTSC, `boot`, `wait:400`, START held 5 frames, `wait:420` = map, the `map_drive` timing)

| trace | script (scratchpad `...\marker\`) | output JSON | frames / steps | result |
|---|---|---|---|---|
| T1 | `mx_watch.py` | `mx_watch.json` | 90 idle map frames, stick up 20 + 60 frames | `$D002` writers: `$8F0C` (`$6C`), `$8F7D` (`$66` at city 14, `$4A` at city 6). The `$A26E-$A272` halts are the frame-wait loop, not writes (sampler artifact). |
| T2 | `mx_src.py full 120` | `mx_src_full.json` | 40 idle; stick up/down/left/right (20 push + 15 settle each); 120 random cardinal pushes (12 + 6); 3 frames per poke for 0-26 minus `{6, 14, 18}` | writer `$B968` (`STY $C6`) and DLI `$8F7D` (`A = $C6`). Table equals DLI for all cities. Stick reached `{6, 14, 18}`. |
| T3 | `mx_dirs.py` | `mx_dirs.json` | 8 directions from `city_from 12`, 20-frame push + 10 settle each | up 6, up-left 6, down 18, down-right 18, right 14, up-right 13, down-left 18, left none. |

Breakpoints used: `bp_set $8F7D` (exec, DLI before `STA HPOSP2`, `A = $C6`), `watch_set $C6 w`, `watch_set $D002 w`.
Halts were detected by a tick delta less than one NTSC frame (29868 cycles).

Screenshots from the previous trace (`A_map_to14.png`, `B2_settle.png`) were not re-taken in this trace.

## Caveats

- Poke tests set `$3D` directly (RE shortcut, real bus writes). Cities 0, 9, 16, 17 were poked, not stick-reached. The DLI
  value for each is the ROM table value, which is what the formula needs.
- City 27 (`tab_94AD = $00`, game-over path) was not tested.
- The stick direction-to-entry mapping for left and down-left is not resolved (see Stick reach).
- `tab_9516` (y pointer, `$CB`) is read for cities 16-26 in these traces, beyond the 16-byte table the disassembly lists.
  The values are plausible (`$88`, `$7D`, `$9F`, `$A0`, ...) but the table length is not verified in this trace.

## Open items

1. Verify the FROM marker (P3 `= tab_94AD[city_from] + 4`) with a DLI hit on `$8F82`'s `A` after a leg start (not traced).
2. Resolve the left and down-left stick entries (exact nibble of the bridge `joy` diagonal vs `map_stick_dirs`), or read `PORTA` at the `map_select_dest` call.
3. Test the stick from a second `city_from` (after a leg, or by poke of `$36`/`$3C`) to confirm the neighbour rule and reach 16 and 17.
4. Measure screen x for HPOSP2 values (re-check `2 * HPOSP2 - 82`) with a scanline scan for the new values 13, 18, 0, 9.
5. City 27 (`tab_94AD = $00`) and the game-over path that writes `$C6 = $FF` (`game_over_status`).
