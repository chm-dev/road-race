# S6-2b design: race end, standings, name entry, U.S. Tour

Saved 2026-12-10 from a read-only planning agent. **Not reviewed, nothing built.** The orchestrator has not re-checked
the disassembly claims: verify each address before porting it. Estimates are estimates.

## Corrections to older notes (verify first)

1. `$070D` is not a sound wait: it is the low byte of the map status line's scrolling LMS address (DL template `$95EA`;
   map DLI `$8FD1-$8FED`: += 2 every 8 frames, wraps `$D4` to `$5D`; reset to `$5D` by `sub_8000 $8066` and a changed pick
   `$B8C6`). The `>= $7A` wait at `$B7FD` = the RACE COMPLETED text has scrolled in (about 120 frames; `finish.json`).
   Port it exactly with 1 RAM byte.
2. The Atari auto-picks a destination at every leg end (`$A6CD`: `LDA #$07 / JMP map_select_dest`), then falls into
   `race_end_check`. The port does not (`map_btn` clears `g_map_pick`).
3. A standings table does not fit in RAM (1,000 B all routes, 250 B one route; 228 B free). Use ROM rows plus the
   player's row substituted at the rank.
4. The port has no real leg end: `city.s` sets `$5D = 1` on arrival and nothing advances it. Only SELECT+A ends a leg.

## Update 2026-12-10 (docs/STAGE6_MAP_TEXT_CENTRED.md)

- Correction 2 / the default pick of S1 is **built** (`map_btn` ends with `map_boot`). The rest of S1 (tune counter,
  real leg end, A gated on `g_5C` bit 7) is not.
- The map no longer shows the `BEHIND <name>` line (user), so the `map_nme` route-names issue (port gaps, and "BEHIND
  names for all routes" in S7) is **moot**: `map_nme` was removed.

## Atari behaviour (addresses)

- Tune `$A60A-$A668`: `$14` reloads 2 (player) or 7 (`$5C = 0`); `$5D` counts to `$60` or `$22`, then `leg_end`.
- `leg_end $A66D`: carry, miles, city copy, `map_mark_leg` (player only), `sub_8000`, `avg_mph`, `field_place_tbd`,
  default pick, `race_end_check`.
- `race_end_check $B945` (also on later map frames `$B89D`): routes 1-3 over when `$3C == $36`; Tour (`$35 << 1 == 0`)
  over when `$36 >= $33`.
- `game_over_status $8145`: `$5C = 0`, status 6, destination marker hidden, TO shows `city_from` (Tour: city `$1A` "TOUR");
  `sub_8000 $809E-$80B2`: FROM shows the route's start city. With `$5C = 0` the stick and fire are ignored (`$B8AD`, `$B9B1`).
- Timeout `$A5E4`: status 5, SORRY tune, `leg_end` (miles added, no city copy).
- Final standings `$B7FD-$B85A`: `$0980 == 'R'` completed, `$0982 == 'I'` disqualified. Rank = first record with a strictly
  greater ET (`$B834`), else 10; disqualified `$AE = 10`. Insert/render `$81BD`.
- Standings screen: DL `$1394`, 40 columns; title colour = `frame_ctr` (`$BD43`); prompt blinks every 16 frames (`$BD77`);
  MPH `sub_7AC2` on routes 1-3, MILES on the Tour.
- Name entry `$BC05`: 17 name characters (all typed), then 4 digits; delete KBCODE `$34`; cursor blinks on `frame & 8`;
  character set `tab_96EA` (letters, digits, space, `. , - / ; + * = < >`); saved after the 4th digit (`$79DF`). Then
  "PRESS ANY KEY TO RACE AGAIN!" (release then press, `$BCD9-$BCEE`).
- SELECT `$A430`, `$A49C-$A4CD`: shows the route's table; N = next route, Y = `warm_start`; no cancel; works during a race.
- Routes: start `tab_1075` = `$0C, $00, $06`; goal `tab_107A` = `$0B, $18, $11, $1A`; `$35 = 4` on routes 1-3. Tour at START:
  `$35 = 0`, `city_from = 0`. `map_mark_leg $8155` / `$8194-$81A0`: a newly visited city does `$36++`; a 25-bit visited
  mask is equivalent.
- New game `$A3BE`, `screen_enter $A250`: clears `$5F-$73`, `$5C = $FF`, clears `$19 $1A $1B $20 $34 $A2 $A3`, `$23 = $2A`.

## Port gaps

`g_route`/`g_goal`/start city hardcoded in `map_reset`; `map_nme` has route 1 names only (BEHIND line wrong on other
routes); `map_frame` starts a leg on A without testing `g_5C`; no new-game reset.

## Steps (no fixed-bank or bank-0 bytes)

Standings and name entry are sub-modes of the pending state (`g_screen`). `map_frame` (b5) runs the controller;
`map_upload` (b6, mode 5) uploads the standings instead of the map; `map_split` (mode 4) must return at once when
`g_screen != 0` (else it hangs on sprite 0). Bank 6 must not call `_map_call` (it returns to bank 0). SELECT is seen as a
release edge in `map_frame`.

| Step | Content | Est. ROM / RAM |
|---|---|---|
| S1 | tune counter -> real leg end (SELECT+A stays as a shortcut); default pick; A gated on `g_5C` bit 7 | b5 90 / 1 |
| S2 | host model: `map_mark_leg`, `$070D`, new-game reset, `sub_79DF` | none |
| S3 | route tables, new-game reset, Tour visited mask | b5 220 / 4 |
| S4 | `race_end_check`, game-over map, `$070D`, rank | b5 200, b6 60 / 2 |
| S5 | standings data and renderer (`standings.s`, b6) | b6 about 2.2 KB / 1 |
| S6 | name entry (letter picker) | b5 280, b6 100 / 23 |
| S7 | SELECT route view; BEHIND names for all routes | b5 100, b6 -100 / 0 |

Totals: bank 5 about 0.9 KB, bank 6 about 2.2 KB, RAM about 32-36 B. The standings screen writes `$0000` tiles 0-127
(inside the `map_chr_restore` set), NT0 and attributes. Verify each step on the host model and with a Mesen trace.

## User decisions (2026-12-10; do not reopen)

Mockups: `tools/nes_standings_mockups.py` -> `shots/standings_mock/` (`layout_b` and the "P1" image are the reference).

1. **Retention:** one game only. Default tables stay in ROM; the player's row shows until the next game starts.
2. **Layout B:** one line per entry, ruled like the Atari, no DATE column (cols: rank 0-1, name 3-19, MPH 21-23, time
   25-30; Tour: MILES 20-24, time 26-31). The date is still typed, on its own line under the table. The Tour uses all 32
   columns (side crop accepted).
3. **Picker:** letter spins in place (Up/Down), A next, B delete, START finishes early (deviation). Set: A-Z, 0-9, space,
   period, hyphen. Date: 4 digits.
4. **SELECT:** map screen only; B cancels back to the map with the race untouched (deviation). Y/N = D-pad Up/Down.
   - **2026-12-11 update (user decision, do not reopen):** the route view opens on **START release** — `st_map_input`
     (`stctl.s`) checks `PAD_START`: hold START to arm (`st_arm`), release while the player game runs (`g_5C` bit 7)
     opens the view. The code is the truth; the SELECT trigger in this line and in S7 above (and the old `sm_sel`
     label / header comment) is superseded. The view's own controls are unchanged: Up = new game on the shown route,
     Down/Start = next route, B = back.
5. **Debug helpers:** keep START (jump near the city) and SELECT+A (end the leg), both while driving only; remove
   SELECT+Left/Right (hour), +Up (message), +Down (fuel), +B (radar). `_rd_skip_state` must not run on pending frames.
6. **Tour without route marks** for now.
7. **What follows "press any key": deferred until attract (S8).** Interim stand-in (orchestrator, not a user decision):
   the Atari's own `route_accept` -> `warm_start` path without the attract demo, i.e. a new game on the same route.

32-column prompts as mocked: "CONGRATULATIONS!!" / "TYPE IN NAME AND DATE."; "DO YOU WANT TO RACE THIS ROUTE?" /
"UP = YES     DOWN = NO". Disk prompts dropped.

## Needs a live Altirra trace

`$14` phase at tune start; a rank above 1 and an ET tie; a real Tour revisit and finish; delete across the name/date
boundary and a non-digit in the date; SELECT during a race.
