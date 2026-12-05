# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-05 (end of session 2) · **Branch:** `main` · **Phase:** 1 (NES). **Stage 5 step 2 (traffic
objects, projection, spawn, D33 geometry once per pair, D34 LFSR) built, host-checked exact and playtest passed (2026-12-05; needles at full load accepted as is). Next: Stage 5 step 3
(OAM build / sprites, D32 scheme (b)), then the postponed bugs (police pull-over check, fuel drain when stopped).**

## Where we are

- **Main ROM `roms/road_race.nes`** (`.\build.ps1 -Gen` = generate + layout check + build): **131,088 B (128 KB)**, mapper 30, vertical.
  - Road: prototype A kernel (13,540 cycles const) + Atari road logic as asm (`road_live.s`, `atari_road.s`); L1, D26
    dashboard, D27 sky ladder, D20 skylines (`city.s`, `sky_up.s`, banks 1-3), D28-D31 colours: all accepted.
  - **Step 1** (`speed.s`): speed / gears / off road / car x. Accepted in play.
  - **Step 2** (`src/nes/traffic.s`, bank 0 + `_FIXHI`): police_hold `$AC77`, object count `$ACE3`, `$AD21-$AED0` (band
    shift, police_alongside, spawn, hazard tables, traffic speed `$76`, radar_trigger), projection `$B07F-$B170` (hooked
    at `$B02A`), roadside `$B280-$B30E` + pick (even, after the accumulate), `$B55B` hazard attrs (odd), leg-start part in
    `_tr_leg` (`_rd_speed_leg` jumps there). Frame order `_rd_road_step`: rd_curve -> odd geometry + projection (reads
    `($09)` before the `DEC`) -> car x -> odd `DEC $09` -> rd_colours.
  - **D33** `_rd_even_geo`: even reuses the odd slopes when `$5E/$60` equal the stored guard (`_rd_geo_*`), else a full
    pass; `$7C = ((A1:A0) >> 2) + $6D + $59`. D20 `$7C` now = Atari on 952/952 straight-road odd frames.
  - **D34** one 16-bit Galois LFSR (feedback `$39`, seed `$ACE1`), 8 bits per byte, 165 cycles; `$5A/$5B` untouched.
  - Pad (D17): A = fire, B = stick down, Up = stick up. Colours D29 fog grey, D30 night emphasis, D31 day ground ladder.
  - Budgets: fixed bank **374 B** free below `_ROADTAB`; new area `_FIXHI` `$FB00` 430 used, **844** free; bank 0
    **107** (nearly full: step 3 code goes to `_FIXHI` or a switched bank); bank 1 240 / bank 2 16 / bank 3 14,096,
    banks 4-6 empty; RAM **459 B** (test probe at `$0580-$05FF`); ZP **31**; `$0000` CHR 1 free slot.
  - Cycles (Mesen smoke; **runs differ**: the "deterministic start" is not, 3 runs gave different probes): even logic
    **6.4-7.5k** (was 8.1-9.0k), odd **6.7-11.1k** (peaks 9,753 / 10,609 / 11,104; was 3.6-6.8k), NMI 880-2,094 (host
    worst 2,205, 0 past line 260). Odd frames end in window A by line **10 / 18 / 22**, even by line 0; deadline =
    sprite-0 hit line 59. Design-worst odd (7 objects + spawn) not re-derived: measured worst already line 22, so
    expect ~line 30-40 [E]. `docs/FEASIBILITY.md` "Stage 5 step 2" holds the builder's run only (9,753 / line 10).
    `_rd_overruns` now counts most frames (NMI inside the logic on every odd frame): no frames lost (`nmis` =
    `frames_band`); the logic-end check is the guard now. Dashboard packets skipped (queue busy) 31-37 per run (was 0):
    ~1 % of needle updates at a 6-frame gap instead of 4.
  - Placeholders left: start = day trace frame 0, boot leg 834 miles, no sprites at all (traffic invisible), `hour_update`
    / `tod` not ported (`g_75` stays `$3C`, so the `$AE3C` gate never fires). Test helpers: SELECT+left/right hour,
    SELECT+up message, SELECT+down fuel -4, **SELECT+B radar (now starts a real police sequence: radar, police car,
    pulled over); radar/police also start by themselves in normal driving (invisible police car until step 3)**, SELECT+A next city/leg (12x = snow Billings, 21x = fog Cincinnati), START drift end, SELECT+START pump.
- **Tests (all PASS 2026-12-05):** smoke (79; its "deterministic start" is not: probes differ run to run), layout, `host_skyline`, `host_speed`,
  **`host_traffic`** (ROM routines vs original Atari bytes with the same RANDOM; 7 traces + 5 live captures + fuzz:
  0 mismatches on 12 checks), `nes_nmi_worst`. Night shots use `tests/data/mesen_emphasis_rgb.json`
  (`tests/nes_emphasis_cal.mjs`; rerun if Mesen or `palette_map.json` changes).
- **RE:** step 1 `docs/STAGE5_SPEED_RE.md`; step 2 `docs/STAGE5_TRAFFIC_RE.md` + live `docs/STAGE5_TRAFFIC_LIVE.md`
  (`tools/atari_traffic_capture.py`, 5 captures `tests/data/re_traffic_*.json.gz`: far spawns, police full sequence,
  construction, 5-6 objects; 0 mismatches). Only 7 objects is static-only.

## Waiting for the user

1. **Pad faithfulness** (never answered): shift only with A released, Up+A blows the engine in gears 0-2, B with A held
   does nothing, diagonals don't shift, Up held re-shifts.
2. **Rest of G3**: timer box vs mph needle attribute conflict (`docs/DASHBOARD_G4.md` §6), zone contrast rule on/off.

**Postponed by the user until sprites/gameplay are testable** (`BUGS&FEATS.md`, Bugs): (a) car brakes and shifting
stops at 120-140 mph, recovers later: most likely the faithful police pull-over with the police car invisible
(`$15` bit7 -> brake path `$A7B2`, gears drop, Atari brakes to 0 and holds ~9 s), but the user saw recovery "at some
lower speed": verify after step 3 (radar light? full stop? SELECT+B repro?). (b) fuel drains while stopped (user item).

## Next steps

1. Step 3 OAM build (user go given 2026-12-05) (asm; spike `xa.s` as base): player car sprite (same 1-frame delay as traffic, D32), traffic from
   `$43-$49`/`$53-$59`/`$62-$68`/`$4C-$52`, D22 priority, `$BDB6` lights, confirm 8x16. Where it runs: window A after
   the odd logic (~line 18-30) or window B before the even logic (even is now ~7.5k, crossing the NMI is allowed for
   logic but the OAM must be done by the NMI). Roadside placement `$B30F-$B3C8`, missile-row clear `$B29E` too.
2. Then collisions (read `$11`), crash/skid, fuel/pump/police rest, `hour_update`/`tod` (`docs/STAGE5_ORDER.md` §3).

## Open questions

- Projection outputs `$43-$49 $53-$59 $62-$68` are written only by the odd projection / object step / `_tr_leg` (and
  `$4C-$52` by `_tr_hazard_attr`): step 3 must read them before the next odd frame.
- `atari_traffic_model.run_all` takes `$15` from the output frame (should be previous; only matters on police release;
  `host_traffic` and the capture checker handle it).
- Labels proposed in `docs/stage5_traffic_labels.json` (+ `$B55B` overwrite, `$AA56` gas-due rule) not merged.
- `road_validate.py`: `r_curve_step` 298/299 on the steering trace (pre-existing). Steering / `$6D` pan above `$58` unverified live.
- Emphasis darkness differs between PPU revisions / emulators (NTSC, Mesen-tuned). Kernel timing verified in Mesen only.

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 = NES, phase 2 = GBC + DMG. One shared NES+GB tree behind `src/platform.h`.
- G0 = go: hot logic as carried-over 6502 asm (D8), checked against Python models; no 30 Hz logic.
- **D14** own NMI/`crt0`. **D15** `x_nes = (((clock-$2C)*3)>>1)+2`. **D16** software LFSR with the Atari's odds.
  **D17** pad map. **D19** road = prototype A. **D20** skyline option A. **D21** needles 15 Hz. **D22** cars fixed
  sprite priority. **D23 no saving**. **D25** L1. **D26** dashboard M1. **D27** sky grey ladder. **D28** `SKY_UNITS` 8.
  **D29** fog grey. **D30** night emphasis. **D31** day ground ladder. **D32** OAM (b) sprites 1 frame late.
  **D33** geometry once per frame pair. **D34** one shared LFSR stream.
- User colour rule (G3): black only for night; colours need not be 1:1 but must vary as on the Atari.
- User rules: skyline trimming (if ever) only from the **bottom**; the message line lives in the sky.
- Default mapper 30; MMC3 is a sub-project. NTSC for all Atari captures. RE per subsystem before porting it.
- **The user runs the playtests.** **No commits** by the agent. **Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, main waits `$A26E` on `$0E`, logic `$A272`, VBI `$BD24`. Beam line = DL line + 8.
- `$2F` bit7 clear = the `road_dl_build` frame; the label name `odd_frame` misleads.
- `$12`/`#$12`, `$29`/`#$29`, `$2A`/`#$2A`, `$78`/`#$78`: address vs value clashes; name which one.
- Steering hazard table `$9748` (pointer `$93BA`/`$93C1`). On hazard legs `$B55B` rewrites `$4C-$52` every odd frame.
- Fog (`$30=$0E`) skips every hour lookup: same look at every hour, never night emphasis.
- Altirra: tools start their own server on `--port` and kill it; one trace at a time. `atari_re_drive.py` has
  `--sample-pc`, `--beam`, `--steer`, `--avoid`, `.gz`. `tools/atari_skyline.py` rewrites assets: do not run casually.
- Mesen: port 9100 (main ROM), 9101 (spikes). **Never run two smoke tests at once** (shared `shots/stage4/`).
- Host checks run the built ROM in the 6502 interpreter from `atari_traffic_model.py` (`host_speed`, `host_car_x`,
  `host_traffic`); NMI worst case: `python -I tools/nes_nmi_worst.py roms/road_race.nes [units]`.

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md` (5 code map, 5a-5k, 6 inventory, 7 road rendering) |
| Stage 5 RE | `docs/STAGE5_SPEED_RE.md`, `docs/STAGE5_TRAFFIC_RE.md`, `docs/STAGE5_TRAFFIC_LIVE.md`, `docs/STAGE5_ORDER.md` |
| Disassembly, labels | `docs/atari_disasm_*.txt`, `docs/atari_disasm_index.txt`, `docs/atari_labels.json` |
| Measurements, budgets | `docs/FEASIBILITY.md` ("Stage 5 step 2", "D30 / D31", "Stage 5 step 1") |
| Screen layout, RAM | `docs/NES_SCREEN_LAYOUT.md`, `docs/NES_RAM_MAP.md` (step 1 + step 2 additions) |
| Dashboard / skylines | `docs/DASHBOARD_SQUARE.md`, `docs/DASHBOARD_G4.md`, `docs/CITY_SKYLINE.md`, `docs/CITY_SKYLINES_PER_CITY.md` |
| Plan, decisions D1-D34, gates | `PORTING_PLAN.md` |
| Bugs / features | `BUGS&FEATS.md` |
| Rules, emulators | `AGENTS.md`; `info/LESSONS.md`, `info/ALTIRRA_BRIDGE_NOTES.md`, `info/MESEN_MCP_NOTES.md` |
| Tools | `tools/README.md` |

## End of session (keep this cheap)

1. **Rewrite and trim this file.** Update the date, move finished items out, correct the budgets. Check the size first: `(Get-Content HANDOFF.md).Count` (target ~100; past ~150 trim before adding).
2. **Append one entry to `PROGRESS.md` without reading it.** The closing `'@` must stay at column 0:

```powershell
Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'

### YYYY-MM-DD - Short title (branch `name`)

- What changed and why; ground truth used; build line (ROM size, RAM free); tests run and results.
'@
```

3. Do not edit `AGENTS.md` for status; it holds stable rules only.
