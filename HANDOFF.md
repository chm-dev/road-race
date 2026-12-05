# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-05 (end of session) · **Branch:** `main` · **Phase:** 1 (NES). **Stage 4 complete except the rest of
G3: D20 city approach / per-city skylines and D27 sky grey ladder accepted by the user as built (128 KB ROM). Next: Stage 5.**

## Where we are

- **Main ROM `roms/road_race.nes`** (`.\build.ps1 -Gen` = generate + layout check + build): **131,088 B (128 KB)**, mapper 30, vertical.
  - Road: prototype A kernel (13,540 cycles const) + Atari road logic as asm (`road_live.s`, `atari_road.s`), live.
  - Layout L1 (`docs/NES_SCREEN_LAYOUT.md`), dashboard D26 (`src/nes/dash.s`), message line in the sky (lines 30-37).
  - **D27** sky + horizon grey ladder: Atari `$00 $02 $04 $06 $08` -> NES `$0F $2D $10 $20 $20` for the backdrop and
    horizon PF0-2 only (`_rd_a2n_sky`, `rd_sky_n` in `road_live.s`, `spike_a_layout.SKY_GREYS`); rest = `palette_map.json`.
  - **D20 skyline** (`src/nes/city.s`, `sky_up.s`, `tools/nes_skyline_gen.py` -> `gen/sky_data.s`, `sky_tab.s`):
    22 skylines + 6 mesa sets precomputed in PRG banks 1-3 (34.8 KB; worst Atlanta 88 tiles / 1,600 B), uploaded by the
    NMI into the `$0000` pool 32-121 + rows T12-T13/T28 while the horizon is forced blank (T11); per-line YTAB;
    rise rule `$AA9B-$AAAC` (+`$30`/mile to `$2779`); per-city day/night/fog colours (VBI `$BE70-$BED4`);
    arrival `$AAD1` carried over (road stops at 0 miles). `_sky_copy` is the only bank switch (NMI or display off).
  - Budgets: fixed bank **507 B** free below `_ROADTAB` (+1,274 after `_SKYTAB $FA00`); bank 0 **1,704** free;
    bank 1 240 / **bank 2 16** / bank 3 14,096 free, banks 4-6 empty; RAM **511 B** (`$0401-$05FF`); ZP 32;
    `$0000` CHR: road 0-31, pool 32-121 (leg's set), **1 free slot (255)**.
  - Cycles: even logic 7.8-8.5k, odd 3.2-6.3k; NMI 0.88-2.15k (set upload 1.89-2.15k, ends by scanline 260 = the limit;
    `SKY_UNITS` 9, 11 overran). 152 of 4,398 logic frames overrun into the next (guarded).
  - Placeholders (Stage 5 replaces): speed from A/B, rpm/gear from speed, traffic speed `$76=$45`, start = day trace
    frame 0, boot leg 834 miles. Test helpers: SELECT+left/right hour, SELECT+up message, SELECT+down fuel -4,
    SELECT+B radar, **SELECT+A next city/leg (131.0 miles left)**, **START jump to the drift end (44.0 miles)**.
  - Checks: `node tests/nes_smoke.mjs` ALL PASS (now incl. 25-city sets/colours, per-terrain mesa day/night/snow/fog vs
    Atari model); `python -I tools/nes_layout_check.py` PASS (still reads the study JSON, not the as-built rows);
    `tests/host_skyline.ps1` PASS; `python -I tools/dash_relayout.py --runtime`.
- **Live Altirra captures done** (`docs/CITY_SKYLINES_PER_CITY.md` §4-5, `tools/atari_skyline_capture.py`,
  `tests/data/re_skyline_*`): art 24/24 cities = static, day colours 23 live (Nashville only via fog leg; Seattle static),
  night 4 cities (all table variants),
  snow-night, fog `$04`x3; all 6 mesa terrains live; rise completes 5/5. **Pan:** reachable skyline x spans 84 NES px
  (69 within one approach); with S0 = 83 the skyline stays ~87 NES px from the gap: **skyline wrap unreachable in play**.
- **Stage 5 memo** `docs/STAGE5_ORDER.md`: options (a) 256 B OAM double buffer (recommended), (b) sprites one frame
  late, (c) reorder the odd frame; proposed subsystem order (speed/gear first). Odd-frame shortfall re-estimated
  ~1.5k (D26), not ~2k.

## Waiting for the user

- **Stage 5 OAM scheme** (a/b/c, `docs/STAGE5_ORDER.md` section 4; explained to the user 2026-12-05, recommendation (a),
  not decided). Needed before Stage 5 step 3 (OAM build), not before steps 1-2.
- **Rest of G3**: day/fog/snow colours, road zone colours, timer box vs mph needle (`docs/DASHBOARD_G4.md` section 6).
  Night/dusk greys are settled (D27).

## Next steps

1. **Stage 5 (driving core)** in the memo's order (`docs/STAGE5_ORDER.md` section 3): RE -> Python model on an Altirra
   trace -> asm port -> host check -> Mesen -> playtest. Step 1 = speed / throttle / coast / brake / gear / off road
   (spec 5e, `$A827-$A8A1`, `auto_gear $83A0`; manual upshift = stick up with fire released, 42-frame lock `$12`;
   D17: A throttle, B brake, Up shift). Removes the A/B speed and rpm/gear placeholders.
2. Step 2 = traffic objects + projection `$B07F-$B170` + odd geometry pass + spawn (D16 LFSR): answers whether OAM
   option (c) can fit.
3. Housekeeping: `nes_layout_check.py` should read the as-built D20 rows (224-227, T11 blank), not the study JSON;
   bank 2 has 16 B free (the generator packs banks 1-3); FEASIBILITY "1,138 B free" lines are historical.
## Open questions

- `road_validate.py`: `r_curve_step` 298/299 on the steering trace (frame 18, 1 byte, pre-existing).
- 8x16 sprites assumed (traffic cars <= 16 lines tall): Stage 5 must confirm.
- Collision rules from the listing only: verify live. Steering model gaps: left curve with `$5E` bit7 clear, speeds > `$58`.
- `$6D` road-edge pan bound (-24..+21) measured at vmax <= `$58` only. Seattle colours static only (no leg ends there).
- Map quirks seen by poke: a leg from New York does not start; Seattle -> San Francisco only with stick downleft.
- Mid-frame rendering off/on (lines 59-60, 177-178) and kernel timing verified in Mesen only, not on hardware.
- `tests/nes_measure.mjs` and `frameProbeLua` in `tests/nes_probe.mjs` are obsolete.

## Decisions not to reopen (details: `PORTING_PLAN.md` section 1)

- Phase 1 = NES, phase 2 = GBC + DMG. One shared NES+GB tree behind `src/platform.h`.
- G0 = go: hot logic as carried-over 6502 asm (D8), checked against Python models; no 30 Hz logic.
- **D14** own NMI/`crt0`. **D15** 168 Atari px -> 252 NES px, `x_nes = (((clock-$2C)*3)>>1)+2`.
  **D16** software LFSR with the Atari's odds. **D17** pad map (A throttle, B brake, up shift up). **D19** road = prototype A.
- **D20** city skyline option A, accepted as built 2026-12-05 (mesa wraps 8-11 per approach, blank horizon during
  the set upload, arrival stops the road, ROM 128 KB). **D21** needles 15 Hz.
  **D22** cars fixed sprite priority. **D23 no saving**. **D25** L1. **D26** dashboard M1 square pixels. **D27** sky/horizon grey ladder (`_rd_a2n_sky`, accepted).
- User rules: skyline trimming (if ever) only from the **bottom**; the message line lives in the sky.
- Default mapper 30; MMC3 is a sub-project. NTSC for all Atari captures. RE per subsystem before porting it.
- **The user runs the playtests.** **No commits** by the agent. **Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; frame: DLI `$8D34` at beam 69, main waits `$A26E` on `$0E`, logic `$A272`, VBI `$BD24`. Beam line = DL line + 8.
- `$2F` bit7 clear = the `road_dl_build` frame, which also runs `dash_digits` (`$B5F1`, `$B7D0`); the label name `odd_frame` misleads.
- Horizon colours: night (`$42`=0) indexed by the **hour** `$79` (`$BE70`, `$BEC0`), day by terrain; skyline phase per city.
- Atari band pointer high byte `$14` lands in NES mirrored RAM: point it at the NES copy of page `$1400` (`rd_reset`).
- Fuel max `$2A`, pump refills to `$29`. Rain "slippery" = longer skid only. Road curves: software `$5A/$5B` (bit-exact);
  POKEY `RANDOM` drives traffic/scenery. Original bug: road markings write past the bitmap to `$4024-$40B4`.
- Altirra: tools start their own server on `--port` and kill it; one trace at a time. `tools/atari_skyline.py`
  rewrites the extracted skyline assets: do not run it casually.
- Mesen: port 9100 (main ROM), 9101 (spikes). **Never run two smoke tests at once** (shared `shots/stage4/`).

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md` (5 code map + frame parity, 5a-5k subsystems, 6 inventory, 7 road rendering) |
| Disassembly, hand labels | `docs/atari_disasm_*.txt`, `docs/atari_disasm_index.txt`; names in `docs/atari_labels.json` (`tools/disasm_trace.py`) |
| Measurements, budgets | `docs/FEASIBILITY.md` |
| Screen layout, RAM | `docs/NES_SCREEN_LAYOUT.md` (§6 skyline), `docs/NES_RAM_MAP.md` ("D20 additions") |
| Dashboard | `docs/DASHBOARD_SQUARE.md` (D26), `docs/DASHBOARD_G4.md` |
| City skylines | `docs/CITY_SKYLINE.md`, `docs/CITY_SKYLINES_PER_CITY.md` (per city, live captures) |
| Stage 5 order / OAM options | `docs/STAGE5_ORDER.md` |
| Plan, decisions D1-D26, gates | `PORTING_PLAN.md` |
| Bugs / features | `BUGS&FEATS.md` |
| Rules, toolchain, emulators | `AGENTS.md`; `info/LESSONS.md`, `info/ALTIRRA_BRIDGE_NOTES.md`, `info/MESEN_MCP_NOTES.md` |
| Tools | `tools/README.md` |
| Reference project | `C:\dev\AI\!ATARI_PORTS\river-raid-port` (`archive/nes/` for the NES phase) |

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
