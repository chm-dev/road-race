> Archived 2026-12-11 (end of NES phase 1 work). All entries that were open or awaiting playtest are closed: done or accepted by the user.

# BUGS & FEATS

Status: `[ ]` open · `[~]` fixed, waiting for the user's playtest · `[x]` confirmed in play by the user · `[-]` stale: not being pursued, kept for reference.
Each entry: who reported it and when, what happens, the cause once known, and what changed (files/functions).

# BUGS

- [x] **Road vanishing on right curves with the car on the left** (user, 2026-12-11). Scroll table entries 192-255 (`road_data.s`, `spike_a_gen.py`).
- [-] **Fuel marker partly hidden on MiSTer only** (user, 2026-12-11): the left ~70 % now shows (OAM slots 1/2 swapped, `dash.s`); accepted as is.
- [x] **No sound when a leg is finished** (user, 2026-12-11): tunes built, see the S7 leg-finish entry below.
- [x] **Passing-car, snow and last-hour sound missing** (user, 2026-12-11). Cause: `snd_tune` had been inserted into the fall-through from `snd_frame` to `snd_road_rule` (`snd.s`). Moved; rebuilt.
- [x] **WELCOME ending sounded an octave off** (user, 2026-12-11): voice 2 (C4) was dropped. Now pulse 1 plays it at 25 % duty when it is an octave under voice 4.
- [x] **FEATURE: S7 leg-finish tunes** (2026-12-11): WELCOME on arrival, SORRY on timeout (`snd.s` `snd_tune`). Confirmed by the user.
- [x] **FEATURE: S7 sound steps a-c** (agent, 2026-12-11; `docs/STAGE7_SOUND_BUILD.md`): engine, road/traffic, brake, off
  road, skid, beeps, siren, blown engine, pump. Not confirmed in play.
- [x] (confirmed 2026-12-11, session 14) **FEATURE: driving messages** (GAS ON LEFT/RIGHT etc.) (user, 2026-12-11): second priority.
- [x] (confirmed 2026-12-11, session 14) **FEATURE: select starting time on the map before the first race** (user, 2026-12-11): third priority; not built yet.
- [x] (confirmed 2026-12-11, session 14) **Map screen gets broken after a leg is finished** (user, 2026-12-10). DEFERRED by the user: fix after Stage 7 sound
  is done. Happens after every leg (user): a large centre part of the map looks shifted or replaced with garbage and
  distortions; the screen is still usable. No screenshot. Cause not yet investigated.
  **Repro (user):** race, press START to jump near the city, then drive to the real arrival. The map after SELECT+A
  (debug end of leg) is fine, so suspect the real arrival path (tune frames, then the map), not the map upload alone.
- [x] **FEATURE: S6-2b race end, standings, name entry, route view, U.S. Tour** (agent, 2026-12-10, `roms/road_race.nes`;
  user decisions in `docs/STAGE6_RACE_END_DESIGN.md`, build and checklist in `docs/STAGE6_RACE_END_BUILD.md`). Built, NOT
  play-tested (deferred by the user until sound is built, 2026-12-10). Real arrival now ends a leg; SELECT on the map opens the route view; START and SELECT+A are the only debug
  buttons left. To confirm in play: START finishes only the current field (name, then date); disqualified header starts at
  column 0; YOUR TIME not inverse; entry screen shows the prompt and the picker hints together.
- [x] **Arrival / timeout pause skips police handling, skid decay and collisions** (agent, 2026-12-10): the Atari still
  runs them during the tune frames.
- [x] **Map trace `chr` fails now and then** ("no boot reference (reload started at frame 91)"), passes on a re-run (agent,
  2026-12-10; harness, not the ROM as far as seen).

- [x] (user's playtest 2026-12-10: "All good") **Stray dashes / glyph pieces in the sky and road while driving** (agent, 2026-12-10; present in the previous build). Cause: map text
  could be written after vblank ended. Fix: `tx_write` (`src/nes/mapscreen.s`) writes only when no stripes or skyline upload
  compete (old ROM 350 of 26,240 bytes outside vblank, new 0 of 15,360). Text appears a few frames after a pick.
- [x] (user's playtest 2026-12-10: "All good") **FEATURE (user, 2026-12-10): map text 1:1 and centred** (built, `docs/STAGE6_MAP_TEXT_CENTRED.md`; blank row above the conditions line, user) as in the mockup "C small text, worst leg end" (without the BEHIND
  line; rank only), road-conditions line in another colour (try yellow as the speed needle). Map and markers unchanged.
- [x] (user's playtest 2026-12-10: "All good") **Map after a leg has no next destination: TO = FROM and A does nothing until a pick** (agent, 2026-12-10). The Atari
  picks one itself at leg end (listing `$A6CD`; one live capture after a poked arrival). Fixed 2026-12-10: default pick ported (`map_btn`, `src/nes/map.s`); design in
  `docs/STAGE6_RACE_END_DESIGN.md`.
- [x] (user's playtest 2026-12-10: "All looks good now") **Map picture scaling is ugly: jagged pixels, out of place** (user, 2026-12-10, playtest). Reopens the O7 decision; the
  user suggests trying 1:1. Cause (measured): the 4/3 vertical resample draws 30 of 89 lines twice. User picked B =
  2x horizontal, 1x vertical, with dashboard (`docs/STAGE6_MAP_SCALE2.md`). Built 2026-12-10 (`docs/STAGE6_MAP_2X1_BUILD.md`; ring, flash, arrow, first-map picture, CHR restore fix included).
- [x] (user's playtest 2026-12-10: "All looks good now") **Map: start ring around the current city is not drawn** (agent, 2026-12-10; Atari player 3, `docs/STAGE6_MAP_FLASH_RE.md`).
- [x] (user's playtest 2026-12-10: "All looks good now") **Map: Albuquerque shows as visited on the first map** (agent, 2026-12-10). Cause: picture source `cl_map_ram.bin` was
  dumped on a later map (5 pixels differ from a live first map). Fix: picture regenerated from `cond_snow_map_ram.bin`
  (`docs/STAGE6_MAP_2X1_BUILD.md`).
- [x] (user's playtest 2026-12-10: "All looks good now") **Map: pad Down does not move the pick; B does** (user, 2026-12-10). Cause: the map used the driving stick mapping
  (D17: B = stick down) and never read Down. Fix: `map_frame` (`src/nes/map.s`, bank 5) treats Down as stick down on the map;
  B still works there; driving unchanged.
- [x] (user's playtest 2026-12-10: "All looks good now") **Map: destination arrow is jagged and ugly** (user, 2026-12-10). Fix: redrawn from the Atari P2 shape at 2x1 in the Atari
  position, user's choice (`src/nes/mapscreen.s`, `docs/STAGE6_MAP_2X1_BUILD.md`).
- [x] (user's playtest 2026-12-10: "All looks good now") **Map: start point and arrow do not flash** (user, 2026-12-10: they flash on the Atari). Fix: palette flash in
  `src/nes/mapscreen.s`, rates from `docs/STAGE6_MAP_FLASH_RE.md`. Dark-phase colours accepted by the user (2026-12-10).

- [-] (superseded 2026-12-10 by the 2x1 map above) **Map scale: picture too small and squashed on the 256-px screen** (user, 2026-12-09). Decision: O7 "bigger, still
  TV-correct": 2 px per clock horizontally, 4/3 vertically (nearest line), picture lines 81-199, text 2x with reflow, dashboard
  kept on the map (drop after playtest if needed). Changes D15 for the map only. Built (`docs/STAGE6_MAP_SCALE_BUILD.md`):
  aspect 0.9972. Confirm in play; the 4/3 look is not checked by eye yet.
- [x] **Map: bank-6 call restored bank 0 after a bank-5 caller** (review, 2026-12-09). Fixed: `_b6_call` restores the caller's
  bank (`src/nes/mapscreen.s`). Checked by the map trace (text built at boot).
- [x] (user's playtest 2026-12-10: "All looks good now") **Map: race cannot start: A does nothing without a pick; the boot destination was not a pick** (user, 2026-12-09).
  Fix: plain A press (new press) starts the leg when a destination is picked; the boot destination (Albuquerque, arrow on it
  at boot) is a real pick, so A starts Los Angeles -> Albuquerque (834 miles). SELECT+A on the map does nothing; SELECT+A while
  driving is the arrival placeholder. A held at the pick does not start. Confirm in play.
- [-] (superseded 2026-12-10: Atari-position arrow, see above) **Map: destination arrow mirrored and off the city dot** (user, 2026-12-09, screenshot). Fixed: bit order of the P2
  pattern (MSB = leftmost, as the Atari), arrow centred under the dot (user's choice; the Atari arrow sits about 5 px left of the
  dot: Atari-faithful option kept in `docs/STAGE6_MAP_SCALE_BUILD.md`). Confirm in play.
- [-] (superseded by the O7 map build and the arrow entry above; nothing separate to test) **Map: destination marker drawn outside the map** (user, 2026-12-09). Cause: marker OAM Y used NES y = raw y + 26 (18 lines low). Fix: OAM Y = lo - 9, fitted to the Atari frame (about 1 line of uncertainty); `tools/nes_map_screen.py`, `map_mk_oy` regenerated. Check: all 26 visible cities now above line 176. Playtest waived; confirm in play.
- [-] (superseded by the plain-A start above: SELECT+A on the map now does nothing) **Map: race cannot be started** (user, 2026-12-09: route picked with D-pad, no way to start). Cause (one of two): SELECT+A only started the leg when SELECT came second with A released in between; pressing A first and then SELECT did nothing. Fix: a new SELECT press while A is held also starts the leg on the map (`src/nes/road_live.s` rd_placeholder). Driving is unchanged. Still a placeholder chord (the Atari starts the leg with FIRE).
- [x] (user's playtest 2026-12-10: "All looks good now") **Driving sky shows random tiles and noise after a map visit** (user, 2026-12-09 playtest observation). Cause: the map upload overwrote CHR bank 0 road tiles ($0000 0-140, $1000 0 and 44-121) and the restore only put back the name tables. Fix (2026-12-09): `map_chr_restore` copies the boot road tiles back from bank 6 (`src/nes/gen/road_chr0_save.s`, 512 B from `_rd_chr0`; the rest is zero fill). Check: upper 80 lines 0.980 vs a suppressed-upload reference; rows 0-30 and 37-79 identical. **Open:** rows 31-36 (top message line) differ; suspected runtime dashboard/message tiles in $1000 122-255, not checked. Playtest waived; verify in play.
- [x] **Map status row shows raw character codes on one pick (frame after the transfer drain)** (agent, 2026-12-09). Symptom gone after the CHR restore above; the mechanism is not proven (no CPU write explains the raw values). Watch in play.
- [x] **Stage 5 step 5: map destination port (SELECT+A starts the leg)** (agent, 2026-12-08/09, `roms/road_race.nes`; `docs/STAGE5_MAP_PORT.md`). Playtest passed (user, 2026-12-09: all checks as expected). Beep, status line, U.S. Tour and leg-end miles are not ported (sound/display stages).

- [x] **Stage 5 step 5 part 2b: faithful pump (entry, fill, exit; SELECT+START placeholder removed)** (agent, 2026-12-09, `src/nes/pump.s`, `docs/STAGE5_PUMP_PORT.md`). Playtest waived (user, 2026-12-09). Checks: Altirra fit 0 mismatches (pump_right2 43 intervals, blown_pump 16); host differential 120,000 calls 0 mismatches; Mesen state trace 340 + 159 frames 0 mismatches. `$1A` against the Atari not verified (no trace). Leg start: `_rd_leg_state` now does `$20 &= $9F` (listing sub_8000 $8060-$8064); it changes the SELECT+A leg start.
- [x] **Stage 5 step 5 part 2a: gas sign due + station consumer** (agent, 2026-12-09, `roms/road_race.nes`; `gas_due_check` in `src/nes/city.s`, `g_1A`; `docs/STAGE5_GAS_PORT.md`). Playtest waived (user, 2026-12-09); checked by build and listing only. Pump still to come.

- [x] **Smoke: last run 2026-12-09 (after step 5): 72 PASS / 7 FAIL** (speed rules 5; palette line 63; message colour above
  line 59), all in known families; the map and the boot freeze changed what smoke checks, so re-run after the expectations
  are updated (HANDOFF open item 7). Older note (2026-12-08, before the step-5 harness fix): 17 FAIL. Expected from the
  SELECT+A change (test expectations to update with the user): D20 SELECT+A terrain/mesa checks, Stage 5 leg start
  (SELECT+A), D20 approach checks. Not yet diagnosed: D31 day ground ladder, D29 fog leg ground grey, D30 fog at night
  hour 8, D20 mesa horizon lines 63-75. Known from session 8: speed rules (4), palette line 63 (1 frame), message colour (4 frames).
  `nes_oam_m1` FAIL: mapper writes per frame (the map trampoline on pending frames). `nes_oam_m2` FAIL: line-179 stray pixels (known).

- [x] **Stage 5 step 4: collisions (traffic crash, police stop, roadside contact, skid)** (agent, 2026-12-08, `roms/road_race.nes` = `roms/road_race_coll_passed.*`, D47; playtest passed, user 2026-12-08, no per-item notes). Ported: `$A319-$A39C` decision, skid tick `$A5AD`, `$11` decrement, police stop/hold/release (existing). Checks: collision model on 20 captures 0 FP/FN/mismatches (`tools/atari_collision_model.py check`); decision block vs original 6502 0 mismatches (`fuzz`); host differential 240,431 cases 0 mismatches (`tests/host_collision.ps1`); Mesen contact trace 208 frames matches the reference. **Open from this build (not failures seen in play):** smoke 74/80 (6 FAIL: 4 scripted-drive expectations because the drive now crashes into traffic, 2 speed-model frames with a same-frame contact, 1 palette-at-line-63 frame undiagnosed); `pal_late_odd` 528 -> 1,217 of 5,669 odd frames (possible one-frame colour lag on odd frames, not seen in play per the playtest); even-frame line-59 margin ~1,330 cycles measured (worst host call 1,854). Not reached in play: rain/construction hazards (nothing sets `$32`), roadside contact with `$21 != 0`, night skids. Messages, siren and sounds are not ported (Stage 7).
- [x] **Road drifts off centre / wraps when the curve changes or the car is steered** (user, 2026-12-06, playtest 1;
  fix confirmed in play by the user 2026-12-06). Cause: `oc_t` (2-byte temp of `_oam_car`, `src/nes/sprites.s`) was
  declared in `_BSS` ($03A0) but used as `*oc_t` (zero page): the assembler kept the low byte, so every car build
  wrote `$A0:$A1` = the Atari road geometry sum that the D33 even frame (`_rd_top_x`) reads, giving `$7C` = 89 instead
  of 139 on even frames (road top x alternated every frame; more steering/curve = bigger error). Found with Mesen:
  per-frame log (`tests/nes_curve_repro.mjs`; car-ON alternated 139/89, NOCAR did not), then a write callback on
  `$A0/$A1` (PC `$FBAA`/`$FBBB` = `_oam_car`). The smoke ran every road check with NOCAR, so it never saw it.
  Fix: `oc_t` moved to `_ZP` (ZP free 27 -> 25). Guards: `tools/nes_zp_check.py` (in `build.ps1`; fails on the old
  source), `CHECK=1 node tests/nes_curve_repro.mjs <rom> <noi> out.json 700 auto` (car ON, fails on >= 20 jumps of
  `$7C` between frames; old ROM 624 jumps, fixed 0). Not run this session (user skipped): smoke x2, host/NMI checks
  after the rebuild (host + layout + nmi_worst did pass on the rebuilt ROM).
- [x] **Stage 5 step 3 milestone 2: traffic, police, clouds sprites** (agent, 2026-12-06, `roms/road_race.nes`, D40-D41). Playtest passed (user, 2026-12-08, `roms/road_race.nes` = M2 + D42/D43; no per-item notes given). Roadside object NOT built yet (slots 31-36 reserved; the Atari placement `$B30F-$B3C8` and its state `$2D/$2E` are not ported). Checks: host differential vs reference 0 mismatches on 11,300 displays, 0 store violations; smoke 80/80; `nes_oam_m1/m2/dash/m2_dummies` pass. Watch in play: palette fallback (~11.5% of displays use a nearest-hue colour for one car), a few px leaking on line 179 from a car crossing line 178, car ghost on line 180 now absorbed by the dummies, cloud colours (D27 sky ladder, unchecked against the Atari), leg start 5 NMIs.
- [x] **Stage 5 step 3 milestone 1: CHR bank 1 for the road band + player car sprite + fuel marker via palette 0**
  (agent, 2026-12-05, `roms/road_race.nes` = `-ChrBank 1`, `roms/road_race_chrbank0.nes` = switch off; D35-D38).
  Built, NOT play-tested (the road-drift blocker above stopped the playtest). Checks passed: `nes_oam_m1`, `nes_oam_dash`,
  `host_oam_car` (11,291 live + 3,000 fuzz), layout, host_skyline/speed/traffic, `nes_nmi_worst` 2,210. Open for the user:
  line 178 colour streak changed (accept?), leg start ~2.4 frames longer, **1-px snap on ALL normal legs** (a or b, see
  HANDOFF), car look (day grey `$2D`, night). Postponed bugs still waiting for visible police/traffic: (a) pull-over at
  120-140 mph, (b) fuel drains while stopped.
- [x] **D20 set upload: NMI could end past the pre-render line** (agent, 2026-12-05; latent since Stage 4). One smoke
  run hit a 2,288-cycle NMI (2 stripes + a 7-unit upload crossing two job ends) and failed "`$2001` other" / "NMI end
  scanline". Host enumeration: worst 2,307 cycles, 183 of 34,622 cases past line 260. Fix (D28, user): `SKY_UNITS` 9 -> 8
  in `src/nes/nmi.s`: worst 2,208, 0 past line 260; uploads 22-30 frames. Smoke ALL PASS. Playtest: watch the horizon
  and top of screen at each city approach / SELECT+A leg start for a one-frame glitch.

- [x] **Stage 5 step 1: speed / throttle / coast / brake / gears / off road / over-rev** (agent, 2026-12-05,
  `roms/road_race.nes`; playtest passed, user 2026-12-05). Atari `$A306`, `$A578-$A5AB`, `$A72A-$A8C8`, `auto_gear $83A0`,
  `offroad_gate $8435`, push `$7B50` and car x `$B177-$B1D8` carried over in `src/nes/speed.s` (bank 0, 653 B);
  replaces the A/B speed and rpm/gear placeholders (`road_live.s`, `dash.s`). RE `docs/STAGE5_SPEED_RE.md`; model
  `tools/atari_speed_model.py` 0 mismatches on 5 live NTSC captures (`tests/data/re_speed_*`); host `tests/host_speed.ps1`
  0 mismatches (traces, free run, 50k fuzz, car x 4,930 live pairs + 32,768 exhaustive); smoke NES = model on 1,930 frames.
  Pad: A = fire, B = stick down, Up = stick up (B wins over Up). Test repair (PLACEHOLDER until the pump): SELECT+START.
  Not yet: player car sprite (OAM step), collisions, skid, timer-0:00 gate, sounds, ENGINE BLOWN message.

- [x] **Night/dusk: black skyline and mesa art disappears into the sky** (user, 2026-12-05). The Atari night sky is
  dark grey (`$03` #161517, sky table `$9211` by hour; dusk hour 3 `$04`), but nearest-colour mapped Atari `$00` and `$02`
  both to NES `$0F`, so black art (mesa fill PF2 `$00`, city night PF1 `$00`) merged with the sky. My earlier
  "invisible as on the Atari" was wrong. Fix (D27, user's choice): sky + horizon grey ladder `$00 $02 $04 $06 $08` ->
  `$0F $2D $10 $20 $20` (revised for dusk/night contrast; `_rd_a2n_sky` from `tools/nes_road_gen.py`, `rd_sky_n` in `src/nes/road_live.s`; models in
  `spike_a_layout.sky_a2n`, `nes_skyline_gen.py`, `tests/nes_smoke.mjs`). Smoke ALL PASS. Revised ladder confirmed by the user (2026-12-05).

- [-] **Night: some mesa horizons (not city skylines) visible and garbled** (user, 2026-12-04, D20 skyline ROM;
  superseded by the entry above: the real cause was the black/sky merge).
  Only parts of the shapes stay white (round borders/outlines), like a palette problem. **Finding: no colour bug.**
  At night (`ground_colour $42` = 0) the VBI picks horizon colours by the hour, not the terrain (`$BE70 LDX $79`,
  `$BEA9` -> `$BEC0` `tab_91E1/9201/91F1,X`): hour 8 = PF0 `$04`, PF1 `$06`, PF2 `$00`, so the mesa fill is black and
  only the grey outlines show, as on the Atari (`shots/spike_a_flicker/atari_night/night_00010.png`). NES = Atari
  model 0 px on all 6 terrains day/night/snow-night/fog (new smoke check, `tools/nes_skyline_gen.py shots`). The
  "garbled" parts are most likely the D20 drift wraps at the right edge (8-11 per approach, decision open). Waiting
  for the user: confirm, and whether NES `$00` grey for Atari `$06` is too bright (G3 colour review).

- [x] **Stage 4: D20 city approach / per-city skylines** (agent, 2026-12-04, `roms/road_race.nes` 128 KB; accepted
  by the user 2026-12-05 as built: mesa wraps 8-11, blank horizon during upload, arrival stop, 128 KB all kept). 22 skylines + 6 mesa sets precomputed in banks 1-3 (`tools/nes_skyline_gen.py`, `src/nes/city.s`,
  `sky_up.s`); per-line YTAB; upload while the horizon is blank; per-city day/night/fog colours. Test helpers
  SELECT+A (next city/leg), START (jump to the drift end). Open user decisions: mesa wraps 8-11 per approach
  (D20 said 1-2), blank horizon during upload, arrival stops the road, ROM 128 KB. Skyline gap while steering:
  unreachable in play (live Altirra pan 69 NES px per approach, gap ~87 px away).

- [x] **Dashboard with square, integer pixels instead of the 1.5x Atari look** (user, 2026-12-04). Mockups first
  (`docs/DASHBOARD_SQUARE.md`, `shots/dashboard/square/`), implement only after the user picks one.
  User picked M1 (1 hi-res px = 1 NES px) with a re-layout: no "fuel"/"radar" labels, vertical fuel gauge, radar
  light only. User then supplied the target layout (`shots/dashboard/square/relayout/manual_relayout*.png`) and
  dropped the low-fuel glyph: fuel marker turns red in the bottom 1/4 of the tank (D26). Built
  2026-12-04 (`assets/nes/dashboard/M1_user/`, `tools/dash_relayout.py`, `src/nes/dash.s`); red at fuel <= 10 of `$2A`
  (NES `$06`); dashboard lines match the user's images 0 px after NES quantisation (10 off-palette pixels in
  `manual_relayout.png` treated as editor slips, crop `d26_off_palette_px_8x.png`). Playtest passed (user, 2026-12-04).

- [x] **Stage 4: layout L1 + dashboard + message line** (agent, 2026-12-04, `roms/road_race.nes`; playtest passed, user 2026-12-04). D24 rule B glyphs,
  D25 dashboard from line 179 (line 178 blank, palette write), needles redrawn at 15 Hz (D21), fuel bar + radar as
  sprites, rpm-box blink as CHR rewrite, message line at lines 30-37 with frame-counter colour; hit moved to line 59.
  Atari dashboard logic `$A8CA-$AA55`, `$BA5A-$BBF8` carried over (BCD without decimal mode). Files: `src/nes/dash.s`,
  `gen/dash_gen.s`, `nmi.s`, `road_live.s`, `tools/nes_road_gen.py`, `tools/dash_g4.py`. Known: 1-line colour streak
  on line 178; test helpers SELECT+up/down/B (message, fuel, radar).

- [x] **Stage 4: live road in the main ROM** (agent, 2026-12-04, `roms/road_race.nes`; playtest passed, user 2026-12-04). Prototype A kernel + road
  logic carried over from `$A566`..`$B412` run live (no trace); runtime zone colours; placeholder speed from A/B,
  hour via SELECT+left/right. Fixed on the way: band pointer high byte `$14` hit mirrored RAM (`rd_reset` now points
  at the NES copy of page `$1400`). Files: `src/nes/road_live.s`, `atari_road.s`, `road.c`, `gen/*`, `src/main.c`,
  `build.ps1`, `tools/nes_road_gen.py`. Known: label text invisible at night (uses horizon colour 3).

- [x] **Prototype A: upper quarter of the road edges and centre stripes flicker** (user, 2026-12-03, `roms/spike_a.nes`).
  Most visible at night. Cause: each of the 3 fixed attribute zones took the band colour by a per-frame pixel-majority
  vote, which flipped on almost every band update; at night the top zone flipped to `$0F` (= ground/road colour), so
  the edges vanished. Geometry (row wrap, half pixels) ruled out: 0.03-0.31 px/frame added flicker.
  Fix: `ZoneColours` in `tools/spike_a_layout.py` (used by `tools/spike_a_gen.py`): reference line per zone (beam
  102/137/172), 5-frame hold, contrast rule (`$2D` instead of `$0F` when the Atari colours differ). Evidence:
  `shots/spike_a_flicker/sheet_night_10-17.png`; FEASIBILITY "Stage 3: prototype A flicker fixes".
- [x] **Prototype A: road edge colour flickers between two shades of red** (user, 2026-12-03, `roms/spike_a.nes`).
  Same cause and fix as above (day zones flipped `$07`/`$06` and `$06`/`$17`; Atari `$34` -> `$06` but `$36` -> `$17`).
  The original has a thin 15 Hz band strobe (~12-line runs); the port's zone vote made it 25-48 lines. Blinks >= 12
  lines: 15.1/s -> 0.51/s (day), 14.1/s -> 0.10/s (night).

- [x] **Prototype A: centre-line stripes look jagged, mainly on a straight road** (user, 2026-12-04, `roms/spike_a.nes`).
  The Atari dash is a straight 1-px column. Port causes: (b) marking rows drew the dash at its natural 1.5x width
  (1,1,2,2 NES px), (c) scroll round-down shifts the left edge every 2 lines when dash pixel k is odd.
  Fix (data only): `MARK_W = 1` in `tools/spike_a_layout.py`: straight dash when k is even (centred car, 1,185 of
  1,271 straight frames). Residual: 1-px zigzag when k is odd (car steered off centre) = whole-pixel scroll limit;
  options (parity row variants: 88 rows/four-screen; kernel parity select: band cycles; sprites) not built.
  Confirmed by the user 2026-12-04; 1-px dashes and the residual accepted. Costs unchanged (CHR 49 -> 48). Shots `shots/spike_a_stripes/`; FEASIBILITY "centre-line stripes".
- [x] **Fuel is drained even when the car is stopped** (user, earlier; user's rule 2026-12-08; playtest passed, user). Fix (user's direct request, NOT the Atari behaviour): `fuel_burn` in `src/nes/dash.s` skips the 32-frame burn when speed `$5F` = 0. Note: Altirra traces (`build/state_trace_scratch/idle_standstill.json`, `brake_stop.json`) show the Atari DOES burn fuel at standstill (20 units / 32 frames; the user's play check may have been too short to see the slow gauge). Playtest: stop the car, wait ~60 s and check the gauge does not move; then report whether it matches the Atari check you did.
- [x] **At 120-140 mph the car brakes and shifting stops working, recovers later** (user, 2026-12-05). Most likely the
  faithful police pull-over (the police car is drawn since step 3; the user confirmed it acts as the spec describes, 2026-12-08): the radar starts by itself on an empty road when the
  player is faster than traffic; police alongside sets `$15` bit7, the speed code (`$A7B2`) takes the brake path and
  skips shifting, gears drop to 0, hold ~9 s, release (Atari capture `re_traffic_police`: f728 radar, f1032 stop,
  f1140 speed 0, f1665 release). Not matching: user saw recovery "at some lower speed" (Atari brakes to 0). **Postponed
  by the user until sprites (step 3) make it testable**; then check: radar light lit? full stop? reproducible with
  SELECT+B?

# FEATURES

- [x] **Stage 5 map destination port (`$B8A7-$B929`): real hazard, distance, timer, terrain per leg** (agent, 2026-12-08, `roms/road_race.nes`, not play-tested). Files: `src/nes/map.s` (bank 5, `_map_call` trampoline in `_FIXHI`), `src/nes/gen/map_tab.s` (`tools/nes_road_gen.py`), `road_live.s` (SELECT+A edge, map frame call), `city.s` (`_rd_leg_state`). Input: no map screen; pending destination (boot, after arrival stand-in); stick sampled every 8th frame; SELECT+A starts the leg (or arrival stand-in while driving) [changed 2026-12-09: a plain A press starts the leg; SELECT+A on the map does nothing]. Not done: beep, status line, U.S. Tour, leg-end miles, world freeze while pending. Spec `docs/STAGE5_STEP5_RE.md` sec 10, design `docs/STAGE5_MAP_PORT.md`. Checklist: `docs/STAGE5_MAP_PORT.md`. Smoke's old SELECT+A check will fail (not run, not edited). **Playtest 1 (user): nothing happened.** Cause: `_map_call` switched bank 5 with `sta .identity` (absolute), which reads $00 at $C000 and keeps bank 0 mapped, so the map code never ran; fixed with `.identity,x` as coll.s:165-166 (`src/nes/map.s`). Rebuilt, not re-tested.

- [x] **White road borders and stripes by day (D43)** (user, 2026-12-07). `road_live.s` `rd_band_n`, `spike_a_layout.py`. Playtest passed (user, 2026-12-08, `roms/road_race.nes` = M2 + D42/D43; no per-item notes given). The user keeps the `$2D` road (no dimming).
- [x] **Darker cars, dark grey day road (D42)** (user, 2026-12-07: cars darker, own car looks too light, road grey). `road_live.s` (day road `$2D`, zone bands in the road's colour follow it, contrast `$2D`->`$00` on a grey road), `oam_traffic.s` (`_spr_a2n_dk`, `sob_dk`), `sprites.s` `_oam_car`, generator `nes_sprite_chr.py`, models `nes_oam_ref.py` / `spike_a_layout.py` / `nes_road_gen.py` / `host_oam_car.py`. Playtest passed (user, 2026-12-08, `roms/road_race.nes` = M2 + D42/D43; no per-item notes given).
- [x] **Stage 5 step 3 milestone 2b: roadside sprites, OAM 31-36** (agent, 2026-12-08, `roms/road_race.nes`, D44-D46). Playtest passed (user, 2026-12-08; no per-item notes). `src/nes/roadside.s` (bank 5: placement `$B30F-$B3C8` + builder), `oam_traffic.s`, `sprites.s`, `road_live.s`, `traffic.s`, `build.ps1`, generator `nes_sprite_chr.py`, reference `nes_oam_ref.py`; spec `docs/STAGE5_M2B_FORMAT.md`. Cloud tiles now use pixel value 3. Not covered by any check: the 9th-sprite case in Mesen, a direct test of the `_rs_dst` clear at `$B29E`. Tile sets are full or one short of full (118 pairs): crash / skid / police art needs new room.
- [x] **Stray pixels on line 179, below the road band** (agent, 2026-12-07; cause confirmed 2026-12-08). `nes_oam_m2.mjs` fails one check: 12 px at cp01, identical in two runs on the passed ROM, are the rear wheels of a near car (sprites at OAM Y 166, lines 167-182); the clip dummies start at line 180. Not a test flake. Cross-build compare at cp01 (passed ROM vs M2b ROM): traffic state identical, OAM 15-30 positions and tiles identical (only palette bits of entries 23, 24, 29 differ, D44), same 12 px. The roadside can cross line 179 too (834 of 11,300 captured displays in the reference). The 2026-12-08 playtest passed with no remark on it; the user has not said whether to fix or accept.

- [x] **Fog: road and roadside grey, not black** (user, 2026-12-05; D29). Playtest passed.
- [x] **Night: emphasis darkening above the dashboard** (user, 2026-12-05; D30). Playtest passed; tests added 2026-12-05 (smoke checks every `$2001` write per frame).
- [x] **Day roadside never black; hues vary as on the Atari** (user, 2026-12-05: "can't be black... colors should vary
  as on atari", lighter allowed; D31). Ground ladder in `rd_ground_n` (`road_live.s`): `$14` -> `$18` olive, `$E2` ->
  `$19` green, `$C0` -> `$0A` dark green, `$E0` -> `$07` dark brown. Tests added 2026-12-05 (`spike_a_layout.ground_n`,
  `nes_road_gen.py check()`, smoke on all 25 destinations; night shots via `tests/nes_emphasis_cal.mjs`).
- [x] **Night: horizontal line near the top** (user, 2026-12-05; caused by D30): the line-59 rendering-off write
  cleared the emphasis, so lines 59-60 showed the undimmed backdrop. Fix: the kernel preloads `_rd_mask_top & $E0`
  for that write (outside the timed path; `nes_road_gen.py`). Built, not tested.

- [x] **Geometry once per frame pair** (user approved 2026-12-05, D33): odd pass feeds the projection, even reuses its
  slopes and recomputes `$7C` only (guarded by stored `$5E/$60`). Even logic 8.1-9.0k -> 6.4-7.5k; D20 `$7C` now = Atari
  on 952/952 straight-road odd frames (was 944/951). Host-checked exact; playtest passed 2026-12-05.
- [x] **Stage 5 step 2: traffic objects** (`src/nes/traffic.s`): object step `$AC77`/`$ACE3`/`$AD21-$AED0` (spawn, band
  shift, hazard tables, traffic speed `$76`, radar, police alongside/hold), projection `$B07F-$B170`, roadside step
  `$B280-$B30E` + pick, `$B55B`, shared LFSR (D34). `host_traffic` 0 mismatches. **Not visible yet** (no sprites until
  step 3), but traffic speed, radar and police now act on the game: SELECT+B starts a real police sequence.

## 2026-12-11 (session 14)
- [x] Driving messages (user's playtest: all good).
- [x] Starting time: SELECT on the pre-race map steps the hour (map dial); clock, hour and dusk sky ported.
- [x] Pause: START while driving (the test jump near the city is now SELECT+START).
- [x] Map garbled after a real arrival: the next city's skyline was uploaded over the map tiles (`city.s` `_rd_sky`).
- [x] Pause (user's playtest 2026-12-11).
- [x] Map clock dial animated (8 original frames as sprites, OAM 58-59); sea black at night hours; SELECT = starting time, START = route screen (the ET readout is gone).
- [x] Other cars moved erratically during the arrival / timeout tune: tune frames now skip geometry, projection and roadside, as the Atari.
- [x] Map: Los Angeles always flashed, visited cities did not: flashing crosses now drawn from g_visit (S6-4 crosses).
- [x] Oil slicks invisible: day colour of hazard objects was the road's own grey ($32 = 3 / 4).
- [x] Start city did not flash: the starting-time code (session 14) sat in race_new_game's fall-through into race_mark.
- [x] Oil slick on normal legs (roadside type 0) invisible by day: its black was mapped to the road grey; now $2D.
- [x] Final standings: flashing PRESS START TO EXIT, START returns to attract (user, 2026-12-11).
