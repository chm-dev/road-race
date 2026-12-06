# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-06 (end of session 5) · **Branch:** `main` · **Phase:** 1 (NES).
**Stage 5 step 3 milestone 2 BUILT, NOT PLAY-TESTED: traffic, police and clouds are sprites now (`roms/road_race.nes`).
NEXT = the user's playtest of that ROM; then M2b roadside (port `$B30F-$B3C8` placement + window-A build).**

## Playtest checklist (`roms/road_race.nes`, ChrBank 1; keep the pad ON only for the play)

1. Start, throttle (A), shift (Up), steer: road still centred, no drift on curves (D39 fix still holds with traffic).
2. Traffic: cars appear in the 7 bands, shapes shrink with distance, near cars double width; day / night (SELECT+right
   to hour 8) tail lights; fog leg (SELECT+A to Cincinnati x21): far bands hidden; construction / rain legs (hazard
   pages). Police car (SELECT+B for radar/police): colour, no pull-over yet (see postponed).
3. Colours: one far car may take a "nearest hue" colour when more than 3 car colours are on screen (~11.5 % of displays
   in the captures): acceptable? Clouds white-ish on the horizon: look right vs the Atari (D27 sky ladder, unchecked)?
4. Glitches to look for: a few px on the line right under the road (line 179) when a near car crosses it; line 178
   streak (see `shots/line178_compare.png`); flicker of palettes on the even frames (deadline margin ~670 cycles);
   leg start (SELECT+A) now 5 NMIs, skyline/horizon one-frame glitch.
5. Not in this ROM (do not report as bugs): roadside objects, collisions (traffic is cosmetic, no crash), crash/skid
   art, police pull-over at 120-140 mph and fuel draining while stopped (postponed bugs, need collisions/police logic),
   `hour_update`/`tod`.
6. Car look (day `$2D`, night, wheels, fuel marker red, radar light) from playtest 1 is still unconfirmed.

## Next steps (session prompt: `NEXT_SESSION_PROMPT.md`)

1. **Playtest results** (above). Decide palette pressure if it bothers: recode cloud and roadside tiles to pixel value 3
   (simulated: fallbacks 31 % -> ~2 % once roadside colour is demanded; changes M1/M2 tiles).
2. **M2b roadside:** port the Atari placement `$B30F-$B3C8` (state `$2D $2E $21 $22`, missile rows via `tab_86F1/87F8`,
   `tab_145C`) after `_tr_roadside` (traffic.s `$B280-$B30E` exists); build it into OAM 31-36 in window A after the
   even logic (after `_oam_car`), roadside LAST (D36, front priority, D38), palette demand into the reference
   (`tools/nes_oam_ref.py` `rs=` currently None) and re-check; expect more palette fallbacks.
3. Then collisions (read `$11`), crash/skid, fuel/pump/police rest, `hour_update`/`tod` (`docs/STAGE5_ORDER.md`).

4. **Sound = Stage 7** (POKEY captures in real play -> 2A03, `info/LESSONS.md` Sound). Optional early Altirra-only capture
   task (one Altirra agent, no NES code) while the ROM waits for the playtest; existing notes: `$BDB6` siren = AUDF4
   sweep, `tests/data/atari_pokey_*.json`, `re_blown_beep`, `re_pump_beeps` (re-capture where unsure; attract mutes).

## Waiting for the user

1. Playtest 2 results (checklist). Line 178 look: judge `shots/line178_compare.png` (ChrBank 0 top, ChrBank 1 bottom).
2. Older: rest of G3 (timer box vs mph needle, zone contrast rule) deferred to this playtest.
   Decided 2026-12-06: D35 = 1-px snap on all normal legs (D40), pad rules stay faithful.

## Where we are

- **`roms/road_race.nes`** = `.\build.ps1 -Gen` (default `-ChrBank 1`), 131,088 B, mapper 30, 32 KiB CHR-RAM, NES 2.0.
  `roms/road_race_chrbank0.nes` = `-ChrBank 0` (no sprites; revert path).
- **M2 (D41):** `src/nes/oam_traffic.s` (bank 4): `_oam_traffic` odd pass -> OAM 15-30 + sprite palettes 1,3,0
  (window B after the odd logic, via `_oam_traffic_call` in `_FIXHI`); `_oam_even` clouds -> OAM 37-42 (window A after
  `rd_wait`, both parities), car (4-6) also there. Tables `gen/spr_m2.s` (1,877 B, from `tools/nes_sprite_chr.py gen`),
  format `docs/STAGE5_M2_FORMAT.md`, byte-exact reference `tools/nes_oam_ref.py`. OAM 7-14 = clip dummies (Y 179),
  31-36 roadside reserved, 43-63 hidden. `_sky_copy` restores `__current_bank`. NOCAR (`rd_test_ctl` bit 2) now hides
  output (`_oam_nocar_mask`, skips dummies) instead of skipping code.
- Budgets (ChrBank 1): fixed bank **196 B** free; `_FIXHI` 263 free; bank 4 **1,663** free (3: 14,096, 1: 240, 2: 16);
  RAM **421**; ZP linker area **19**; NMI worst 2,214. Odd traffic build host max **3,866** cycles (mean 1,571, bound
  3,900), even clouds 834; Mesen: even palette write max 6,399 after `_rdk_done` (window 7,067-7,079), 0 late even
  frames; odd palette late on 3.5 % (pre-existing). Leg start 5 NMIs, `_spr_upload` 75k cycles.
- Earlier (accepted): road prototype A + Atari road logic asm, L1, D26 dashboard, D27-D31 colours, D20 skylines,
  step 1 `speed.s`, step 2 `traffic.s`, M1 CHR bank 1 + player car + fuel marker.
- Placeholders: start = day trace frame 0, boot leg 834 miles, `hour_update`/`tod` not ported. Test helpers: SELECT+left/
  right hour, SELECT+up message, SELECT+down fuel -4, SELECT+B radar/police, SELECT+A next city/leg, START drift end,
  SELECT+START pump.

## Tests (2026-12-06, final ROM): all PASS

- Mesen: `nes_smoke.mjs` 80/80 (incl. the new car-ON phase; also 80/80 on chrbank0 with `RR_ROM=<rom>`), `nes_oam_m1`,
  `nes_oam_m2` (OAM 15-30/37-42 + palette = reference on live state), `nes_oam_dash <rom1> <rom0>` (ABSOLUTE paths),
  `nes_oam_m2_dummies`, `CHECK=1 nes_curve_repro`. Host: `tests/host_oam_build.ps1` (store-trap selftest, ROM checks,
  differential vs reference, 11,300 displays, 0 mismatches), `host_oam_car`, host_skyline/speed/traffic, layout, nmi_worst.
- Use `hardResetPaused()` (nes_probe.mjs) for a deterministic start; plain `mesen_reset` made the dash suite flaky.
  Smoke ranges identical in 3 runs (do not call that deterministic). Play with the pad OFF while suites run.
- The ROM-vs-reference Mesen check sampled few 7-object scenes (0.6 objects/display); the host check covers them.

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 NES, phase 2 GBC+DMG; one shared tree behind `src/platform.h`. G0 = go: hot logic as 6502 asm (D8).
- D14 own NMI/crt0 · D15 x rule · D16/D34 LFSR · D17 pad · D19 road = prototype A · D20 skyline A · D21 needles 15 Hz ·
  D22 cars fixed priority · D25 L1 · D26 dashboard M1 · D27-D31 colours · D32 OAM (b) 1 frame late · D33 geometry once
  per pair · D35/D40 CHR bank 1, snap all normal legs · D36 9th sprite = hardware drop, roadside last · D37 4 sprite
  palettes in the band · D38 day `$00` car grey, roadside in front · D39 `*sym` must be `_ZP` · D41 M2 split.
- User colour rule (G3): black only for night. **The user runs the playtests. No commits. Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, logic `$A272`, VBI `$BD24`. NES line = beam - 7 (OAM Y = beam - 8).
- `*sym` = zero-page operand, low byte only: the symbol MUST be in `_ZP` (`tools/nes_zp_check.py` in build). Builder temps
  that tests trap must be global (`::`). Mesen write-callback on a ZP byte names the writer (session 4 entry).
- mapper 30 register: CHR bits 5-6 share the PRG write, so any PRG write < 32 selects CHR bank 0.
- Altirra: one trace at a time. Mesen: port 9100 (main), 9101 (spikes); never two suites at once; stop only your PID.
- Orchestration worked as: A (Python tables + reference), B (plumbing + builder, only one that builds), then verify.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md`; Stage 5: `docs/STAGE5_*_RE.md`, `STAGE5_ORDER.md` |
| OAM design, M1 as built | `docs/STAGE5_OAM_DESIGN.md`; M2 format + reference: `docs/STAGE5_M2_FORMAT.md` |
| Disassembly, labels | `docs/atari_disasm_*.txt`, `docs/atari_labels.json` |
| Layout, RAM, measurements | `docs/NES_SCREEN_LAYOUT.md`, `docs/NES_RAM_MAP.md`, `docs/FEASIBILITY.md` |
| Plan, decisions D1-D41 | `PORTING_PLAN.md` |
| Bugs / features | `BUGS&FEATS.md` |
| Rules, emulators, tools | `AGENTS.md`; `info/LESSONS.md`, `info/MESEN_MCP_NOTES.md`; `tools/README.md` |

## End of session

1. Rewrite and trim this file (`(Get-Content HANDOFF.md).Count`, target ~100).
2. Append one `PROGRESS.md` entry without reading it (`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`, closing `'@` at column 0).
3. Do not edit `AGENTS.md` for status.
