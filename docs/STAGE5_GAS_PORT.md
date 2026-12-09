# Stage 5 step 5, part 1: gas sign due and station spawn (2026-12-09)

Scope: `gas_due_check $AA56-$AA7A` (ported) and the station spawn consumer `$B280-$B2EC` (already ported before
this step; checked against the listing, no change). Not in scope, not ported: pump entry `$B3CA`, pump fill `$A992`,
the GAS ON driving message (8 / 12) selection. Spec: `docs/STAGE5_STEP5_RE.md` section 2.5.

## What was ported

| Atari | NES symbol / file | Notes |
|---|---|---|
| `$AA04-$AA0E` snapshot `$A8` (tens), `$A9` (units) | `L_AA04` in `src/nes/city.s` (unchanged) | `*0xA8`, `*0xA9`, written before the step |
| `$AA56-$AA5C` `LDA $3A; AND #$F0; CMP $A8; BNE L_AA72` | `gas_due_check` (city.s) | `g_3A`, `*0xA8` |
| `$AA5E` `BIT $1B; BPL L_AA7C` (pushing only) | `gas_due_check` | `g_1B` bit7 |
| `$AA66` units `$3A & $0F` vs `$A9`, `BEQ` skip | `gas_due_check` | `*0xA9` |
| `$AA6A-$AA70` `INC $1A; CMP #3; BCC L_AA7C` | `gas_due_check`, `g_1A` (new byte in city.s `_BSS`, `$032A`) | `$1A` = `gas_sign_tbd` |
| `$AA72-$AA7A` `$1A = 0; $20 \|= $80` | `gd_set` in `gas_due_check` | `g_20` bit7 = GAS sign due |
| `$B2AE-$B2BF` station consumer: bit7 of `$20` -> `$21 = 2`, `$20` bit0 flipped, `$7B` bit7 | `_tr_roadside` in `src/nes/traffic.s` (already ported) | `bit g_20; bpl roadside_pick`; `AND #1; EOR #1` clears bit7 as on the Atari |

Call order: `_rd_city` calls `gas_due_check` after `_ds_distance` and before the skyline rise (`$AA7C`), as on the
Atari. The `speed & player_game = 0` exit (`L_AA1C`) returns before it, as on the Atari. `_ds_distance` does not
touch `*0xA8`/`*0xA9`: its temporaries `ds_t0..ds_t3` are in `_ZP` (linker range `$20-$77`), so the snapshot survives.

### Cadence (confirmed by the listing and by the live checker)

The listing tests `$3A & $F0` (`$AA58`). `$3A` is miles to go / 10 in BCD (CITY LIMITS at `$13`/`$12` = 139.9-120.0
miles), so the flag is due every **100 miles** to go (the hi nibble changes), not every 10 miles. The units path (3
changes of `$3A & $0F`, one per 10 miles) applies only while pushing.

The live checker `tools/atari_traffic_capture.py` line 180 accepts the flag rise only when `($3A ^ old) & 0xF0` changed,
so the 4 live sightings in `STAGE5_TRAFFIC_LIVE.md` finding 2 are hi-nibble events. The "every 10 miles" wording in
that finding (its comment at capture line 181), in `docs/atari_labels.json` (`AA56`, `20`) and in
`ATARI_RE_SPEC.md` 5a is a prose slip. Those files were not edited here.

## What is not ported

- Pump entry `$B3CA` (`pump_entry_tbd`), pump fill `$A992`, the `$1A` reset in the entry at `$B401`: step 3.
- Game start reset `$A3C8-$A3DB` (`$1A = 0`, `$20 = 0`): no NES equivalent. The leg start (`_rd_leg_state`,
  `_tr_leg`) does not clear `$1A` or `$20` either. The spec gives no leg-start reset, so none was invented: a sign set on
  one leg can carry into the next until the game restarts. `$1A` is zero from the RAM clear at boot.
- `g_1A` is a plain `_BSS` byte in `city.s`, not in the generated `gen/road_state.s` next to the other Atari mirrors
  (`g_1B`, `g_20`). The generator does not write it.
- GAS ON message (8 / 12): not drawn by the game state. Facts: `msg_select $BEEA` is not ported (the Atari's
  priority list is in `ATARI_RE_SPEC.md` 5a). The dashboard message line exists (`_ds_msg_want`, `dash.s`; text art for
  message 8 "GAS ON LEFT" and 12 "GAS ON RIGHT" is in `assets/nes/dashboard/msg/layout.json`). Only the placeholder
  SELECT+up in `road_live.s` (~line 292) sets `_ds_msg_want`. Nothing sets it from `$20` or `$1A`, on purpose: setting it
  from the gas state alone would guess the priority order (GAS sign vs. police, pump, dead car, radar...).
- The station is drawn with the existing type-2 record in `roadside.s` / `spr_rs.s`. Its art was not checked against the
  Atari shape.

## Budgets (`roms/road_race.map`, `.\build.ps1` default `-ChrBank 1`)

| item | before | after |
|---|---|---|
| `_ROADINIT` (bank 0) | 16,293 B (91 free) | 16,343 B (**41 free**), +50 B (`gas_due_check` 47 B + `jsr` 3 B) |
| fixed bank below `_ROADTAB` | 105 B free | 105 B free (unchanged; bank 0 is separate) |
| `_FIXHI` | 147 B free to `$FFFA` | 147 B free (unchanged; no code added there) |
| bank 4 | 1,289 B free | 1,289 B free (unchanged) |
| bank 5 | 7,662 B free | 7,662 B free (unchanged) |
| bank 6 | empty | empty |
| RAM `$0300-$05FF` | 368 B free | **367 B free** (`g_1A` at `$032A`) |
| ZP | 17 real | unchanged (no new zero page; `nes_zp_check` PASS) |
| ROM | 131,088 B | 131,088 B |

Bank 0 is now the tightest fixed bank. Step 3 (pump entry and fill) should go in bank 5 with a `_FIXHI` trampoline,
not in bank 0. Inlining `gas_due_check` at its one call site would save 4 B if it is ever needed.

Timing (estimate, not measured): `_rd_city` is called from `_rd_frame` (`road_live.s:171`) on **every driving frame,
both parities**, before the odd/even branch. `gas_due_check` costs about 30 cycles on the common path (no digit change,
jsr/rts included) and about 70 cycles in the worst case (pushing, units change, flag set). It is main-thread logic, not
an ISR, and it runs on both parities. Not measured against the even-frame line-59 spare (about 1,330 cycles before the
map port).

## Playtest checklist (the user runs it)

The NES cannot yet be driven to a station on demand. The gas flag is set only when the miles-to-go hundreds digit
changes, and the station appears only as the next roadside object after that. The sign is not drawn in game. What can
be seen is the station object. The START helper (44.0 miles, `_rd_skip_state`) never shows one: below 100 miles the
hundreds digit is 0 and never changes.

Leg (from the table, not a guess): boot city is LA (12). The pad Right pick (`_map_stick[6] = $07`, PORTA bit 3 low)
gives leg row 6 of city 12: terrain low nibble `C` -> distance `$3A:$39 = $83:$40` = **834.0 miles**; destination
city index 14 (`_map_leg_rows[$66] & $1F`). The 834 boundary is passed after 34 miles of driving.

1. Boot `roms/road_race.nes` (mapper 30, 131,088 B). The map is pending at boot (no map screen).
2. Hold pad **Right** for about 1 second (at least 8 frames; the stick picks every 8th pending frame). Release.
3. Press **SELECT+A** to start the leg. Expect the dashboard miles to read about 0834.
4. Drive with a steady throttle. Watch the dashboard miles count down. At the hundreds boundary (**0800 -> 0799**),
   the flag is set. This takes about 34 miles of driving, so use the dashboard count, not a time estimate.
5. Keep driving. **The next roadside object after 0799 should be a gas station** (the station shape, on one side of the
   road). Ordinary scenery comes back after it. Report: did a station appear, about how many objects after 0799, and on
   which side?
6. Optional: at the next boundary (**0700 -> 0699**, about 134 miles after the start) a station should appear again,
   not on every object.
7. Expected, not yet working: no GAS ON text, no pump stop, no fill. Driving into the station crashes the car like other
   roadside objects (`docs/STAGE5_COLLISION_FORMAT.md`, pump not ported).
8. Optional, the pushing path (long; only if you want it): SELECT+DOWN (placeholder, fuel -4 per press) until fuel is 0,
   stop, then push with the trigger (A). Three changes of the tens-of-miles digit while pushing (30 miles of pushing,
   about 32 mph cap) set the flag. This is slow to play; report whether it is worth testing.
9. Optional, text art only: SELECT+up cycles the dashboard message line (placeholder). Message 8 "GAS ON LEFT" and
   message 12 "GAS ON RIGHT" should show as text in the message line. This shows the art only, not the game state.

Report any station seen without a boundary crossed, or a boundary crossed with no station after it.

## Open (spec unclear or not decided)

- Leg-start reset of `$20` bit7 and `$1A`: the spec gives only the game-start reset (`$A3C8`). Not ported.
- Station art: the type-2 record is not checked against the Atari shape.
- The 10-mile wording in the labels and in `STAGE5_TRAFFIC_LIVE.md` finding 2 should be corrected to 100 miles by whoever
  owns those files (not edited here).
