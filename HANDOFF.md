# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-05 (end of session) · **Branch:** `main` · **Phase:** 1 (NES). **Stage 5 step 1 (speed / gears /
off road) and the G3 colour work D28-D31 passed the user's playtest. Step 2 RE + model done (no NES code). Next: test
debt, then the step 2 port once the user has decided the open questions below.**

## Where we are

- **Main ROM `roms/road_race.nes`** (`.\build.ps1 -Gen` = generate + layout check + build): **131,088 B (128 KB)**, mapper 30, vertical.
  - Road: prototype A kernel (13,540 cycles const) + Atari road logic as asm (`road_live.s`, `atari_road.s`); L1, D26
    dashboard, D27 sky ladder, D20 skylines (`city.s`, `sky_up.s`, banks 1-3): all accepted.
  - **Step 1** (`src/nes/speed.s`, bank 0, 653 B): `$A306` off road, `$A578` dead check, `$A72A-$A8C8`, `auto_gear $83A0`,
    `offroad_gate $8435`, push `$7B50`, car x `$B177-$B1D8` (every frame, after `rd_curve`). `_rd_speed` runs after the rng
    step, before `_rd_city`; over-rev / `$BB22` / fuel burn stay in `_ds_every`. Leg start `_rd_speed_leg`.
  - Pad (D17): A = fire, B = stick down, Up = stick up (Up+B: B wins), pad Down unmapped. Atari semantics kept.
  - **Colours (G3, user 2026-12-05):** D29 fog: road area through the grey ladder (`rd_road_n`); D30 night: PPUMASK
    emphasis R+G+B above the dashboard (`_rd_mask_top` ZP `$47`, `rd_night_mask`; the NMI, the line-59 off write and the
    line-60 on write use it, the line-178 dashboard write stays plain); D31 day ground ladder (`rd_ground_n`:
    `$14`->`$18`, `$E2`->`$19`, `$C0`->`$0A`, `$E0`->`$07`). D28 `SKY_UNITS` 8 (worst NMI 2,208 host, 0 past line 260).
  - Budgets: fixed bank **510 B** free below `_ROADTAB` (+1,274 after `_SKYTAB`); bank 0 **1,049**; bank 1 240 /
    bank 2 16 / bank 3 14,096, banks 4-6 empty; RAM **505 B**; ZP **31**; `$0000` CHR 1 free slot.
  - Cycles (last measured run, D29 build; D30/D31 add ~40 more): even logic 8.0-8.9k, odd 3.6-6.8k, NMI 880-2,179 (ends
    by line 260; margin ~30-60 cycles); logic ends by window-A line 11 (hit 59). Every even frame runs past the NMI by design.
  - Placeholders left: traffic speed `$76=$45`, start = day trace frame 0, boot leg 834 miles, no player car sprite.
    Test helpers: SELECT+left/right hour, SELECT+up message, SELECT+down fuel -4, SELECT+B radar, SELECT+A next city/leg
    (12x from boot = snow Billings, 21x = fog Cincinnati), START drift end, SELECT+START "pump" repair.
- **TEST DEBT (do first):** D30/D31 were built without tests (user's request). `tools/nes_road_gen.py check()` /
  `spike_a_layout.road_a2n` and `tests/nes_smoke.mjs` still expect the nearest-colour day ground and no emphasis:
  update the models (ground ladder, `_rd_mask_top` values incl. the line-59 preload) and re-run all checks.
  Last full pass (D29 build): smoke ALL PASS, layout PASS, `host_skyline` PASS, `host_speed` PASS.
- **Step 1 RE** `docs/STAGE5_SPEED_RE.md`, model `tools/atari_speed_model.py` (0 mismatches, 13 bytes, `tests/data/re_speed_*`).
- **Step 2 RE** `docs/STAGE5_TRAFFIC_RE.md`, model `tools/atari_traffic_model.py` (+ 6502 interpreter on the original
  bytes): projection 0 mismatches on 2,469 live odd frames; slope reuse for OAM (c) **inexact** (72/2,461 odd frames,
  car x -11..+9 NES px); odd slopes = next even slopes 2,469/2,469; up to 7 objects (projection worst 1.95k); RANDOM
  sites `$AD83`, `sub_83EF`, `$B2D5`, `$B2F7`. Fog hides far roadside objects (`$B322`); sky `$00 < 4` = night-style objects.

## Waiting for the user

1. **Stage 5 OAM scheme** (a/b/c; (c) now means accepting the inexact slope reuse; recommendation (a)). Before step 3.
2. **Geometry once per frame pair** (exact; even -2.1-2.35k; fixes the D20 rise `$7C` 1-step error; touches D20).
3. **D16 LFSR**: one shared stream for the 4 RANDOM sites (as the Atari) or separate streams.
4. **Pad faithfulness** (playtest passed with the Atari behaviour; questions never answered): shift only with A
   released, Up+A blows the engine in gears 0-2, B with A held does nothing, diagonals don't shift, Up held re-shifts.
5. **Rest of G3**: timer box vs mph needle attribute conflict (`docs/DASHBOARD_G4.md` §6, `shots/stage4/s0805.png`),
   zone contrast rule on/off. Fog/night/day ground colours are settled (D29-D31).

## Next steps

1. Pay the test debt (above); confirm budgets and cycle peaks with the D30/D31 build.
2. Step 2 port: traffic objects, projection, spawn (D16 LFSR), traffic speed `$76`, as asm, per the open decisions.
   Optional live captures for paths seen only statically (far spawns, police, construction): spec in
   `STAGE5_TRAFFIC_RE.md` §8.
3. Step 3 OAM build (player car sprite), then collisions, crash/skid, fuel/pump/police (`docs/STAGE5_ORDER.md` §3).

## Open questions

- `road_validate.py`: `r_curve_step` 298/299 on the steering trace (frame 18, 1 byte, pre-existing).
- 8x16 sprites assumed (traffic cars <= 16 lines tall): step 3 must confirm.
- Steering and the `$6D` pan bound above speed `$58`: unverified live (the car now reaches `#$78`).
- Emphasis darkness differs between PPU revisions / emulators (tuned in Mesen, NTSC only).
- Collision rules from the listing only. Seattle colours static only. Map quirks by poke (New York leg, Seattle -> SF).
- Mid-frame rendering off/on and kernel timing verified in Mesen only, not on hardware.
- `tests/nes_measure.mjs`, `frameProbeLua` in `tests/nes_probe.mjs` obsolete. Disasm listings not regenerated after the label merge.

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 = NES, phase 2 = GBC + DMG. One shared NES+GB tree behind `src/platform.h`.
- G0 = go: hot logic as carried-over 6502 asm (D8), checked against Python models; no 30 Hz logic.
- **D14** own NMI/`crt0`. **D15** `x_nes = (((clock-$2C)*3)>>1)+2`. **D16** software LFSR with the Atari's odds.
  **D17** pad map. **D19** road = prototype A. **D20** skyline option A. **D21** needles 15 Hz. **D22** cars fixed
  sprite priority. **D23 no saving**. **D25** L1. **D26** dashboard M1. **D27** sky grey ladder. **D28** `SKY_UNITS` 8.
  **D29** fog grey. **D30** night emphasis. **D31** day ground ladder.
- User colour rule (G3): black only for night; colours need not be 1:1 but must vary as on the Atari.
- User rules: skyline trimming (if ever) only from the **bottom**; the message line lives in the sky.
- Default mapper 30; MMC3 is a sub-project. NTSC for all Atari captures. RE per subsystem before porting it.
- **The user runs the playtests.** **No commits** by the agent. **Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, main waits `$A26E` on `$0E`, logic `$A272`, VBI `$BD24`. Beam line = DL line + 8.
- `$2F` bit7 clear = the `road_dl_build` frame (also `dash_digits`); the label name `odd_frame` misleads.
- Speed code: no `$2F` gate, only `$02` gates; runs at beam 197-207, VBI `$02` increment at 248.
- `$12`/`#$12`, `$29`/`#$29`, `$2A`/`#$2A`, `$78`/`#$78`: address vs value clashes; name which one.
- `$AC` is scratch after `$A943`; NES rpm lives in `_ds_ac`. NES ZP `$A7-$AB` is scratch.
- Fog (`$30=$0E`) skips every hour lookup (`scene_colours $AF4B`, VBI `$BE15`): same look at every hour.
- Altirra: tools start their own server on `--port` and kill it; one trace at a time. `atari_re_drive.py` has
  `--sample-pc`, `--beam`, `--steer`, `.gz`. `tools/atari_skyline.py` rewrites assets: do not run casually.
- Mesen: port 9100 (main ROM), 9101 (spikes). **Never run two smoke tests at once** (shared `shots/stage4/`).
- Host checks: `tools/host_speed.py` / `host_car_x.py` run the built ROM in the 6502 interpreter from
  `atari_traffic_model.py`; NMI worst case by enumeration: `python -I tools/nes_nmi_worst.py roms/road_race.nes [units]`
  (now 2,206 cycles, 0 cases past line 260).

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md` (5 code map, 5a-5k, 6 inventory, 7 road rendering) |
| Stage 5 RE | `docs/STAGE5_SPEED_RE.md` (step 1), `docs/STAGE5_TRAFFIC_RE.md` (step 2), `docs/STAGE5_ORDER.md` (OAM options) |
| Disassembly, labels | `docs/atari_disasm_*.txt`, `docs/atari_disasm_index.txt`, `docs/atari_labels.json` (`tools/disasm_trace.py`) |
| Measurements, budgets | `docs/FEASIBILITY.md` ("Stage 5 step 1", "D29") |
| Screen layout, RAM | `docs/NES_SCREEN_LAYOUT.md`, `docs/NES_RAM_MAP.md` ("Stage 5 step 1 additions") |
| Dashboard / skylines | `docs/DASHBOARD_SQUARE.md`, `docs/DASHBOARD_G4.md`, `docs/CITY_SKYLINE.md`, `docs/CITY_SKYLINES_PER_CITY.md` |
| Live Atari day shots per destination | `shots/city/live/day_c*.png` (terrain per shot in `tests/data/re_skyline_art_day.json`) |
| Plan, decisions D1-D31, gates | `PORTING_PLAN.md` |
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
