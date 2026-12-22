# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (phase 2;
phase 1 history is `archive/nes/PROGRESS.md`).

**Last updated:** 2026-12-22 · **Branch:** `gb-port` · **Phase 1 (NES): accepted, frozen, docs in
`archive/nes/`.** **Phase 2: DMG parked; GBC-only performance milestone reached (60 fps) — waiting for the
user's playtest of the GBC-only ROM (`docs/GB_PLAYTEST.md`).**

## Current state (GBC-only performance milestone)

**Playtest ROM: `roms/road_race_gbconly.gb`** — GBC-only (header `$C0`), 262,144 B, SHA-256
`8FEF5890F2F54959C91FD891845A75C1A7BBF29A967F16FFADD1586BAFD7EA84`, built 15:54:51 (supersedes the
15:43 `7487F570…` ROM). **The dual/DMG ROM is
not the current target and does not contain these fixes.** (Stage-0 64 KiB GB artifacts in `roms/` are
obsolete scaffolding; NES `roms/road_race.nes` untouched, hash `740B57CA…D7977E00`.)

**Performance on this ROM:** 600 native frames = **600/600 game frames = 1.000 native/game (59.73 fps)**;
1200 native = 1199/1200 (1.001, 59.68 fps); 240-native busy **~30.8k M/game frame** vs the 35,112 budget
(~4.3k average margin; HALT 4,347/f). Leg start ~16 native frames (LCD off 11). Map/standings ~60 fps.

**Verified on this exact ROM:** driving_check 11/11, game_flow_check 34/34, game_full_check 64/64,
all 14 `host_gb_*` suites exit 0 (incl. `host_gb_drive` 216,423/0), `gbc_timing_check` PASS (300 frames,
2362 events: type-1 2062 + 0x83 300; max 6 sprites/line; min event budget 248u vs type-1 ≤200u; 0
violations; **no type-0 events sampled in that window** — skyline/L-present case not hit).
`render_fast` generator reproduces the checked-in file byte-identically.

**What got it from 30 to 60 fps / stable:** GBC-only builder + timing-safe event schedule (~320 M/f;
type-0 only on a sprite-free deadline row, VBlank palette-1 switch for mesa; type-1 band rows fit the
reordered ISR), collision heavy path + road asm (worst-case `gb_coll_latches` 10,028→7,273 M/call,
`road_project` 1,252→769), OAM build 6.6k→~1.7k+body, sound trims, VBlank/event trim, main-loop inline
of 6 banked calls, HRAM table base. ISR worst-cases: base 50 M/100u, type-1 94 M/188u, type-0 117 M/234u
vs HBlank 204u.

**Bugs fixed on the way:** traffic sprites were never drawn (`sprites.c` bank 11 read `gb_T1400` from
bank 9 → $FF; table now copied into bank 11); steer host mismatch from the in-progress steer asm
(fixed, host green); the user's flicker (ISR event overrun on real hardware, Gearboy doesn't model
mode-3 lockout) addressed by the schedule/ISR changes.

**Still open / deferred (user's playtest report, 2026-12-22):** ignition and brake not working; steering
felt very slow (likely caused by the half-speed 30 fps loop — recheck at 60 fps); rare no-slack type-0
residual (blocked-window frames keep type-0 at the road start; no safe VBlank fallback); DMG parked.
The 1200-native run had one over-budget frame; the collision dual path (mult=1 fast loop) and perf's
row-build trim (1,790→1,630 M/call) landed in this final ROM as extra average margin (~4.3k budget margin).

## Next steps

1. **User playtest** of `roms/road_race_gbconly.gb` with `docs/GB_PLAYTEST.md` (performance, flicker,
   traffic, steering, ignition/brake exact repro); mark `BUGS&FEATS.md`.
2. **Final ROM delivered (8FEF5890)**: collision dual path + row trim are in; the renderer's final
   verification passed (host 14/14, driving 11/11, flow 34/34, full 64/64, gbc_timing_check PASS).
   The user should playtest this final ROM; the earlier 15:43 `7487F570…` ROM is superseded.
3. Fix the reported control bugs (ignition/brake first) after the performance milestone; verify steering
   at 60 fps.
4. DMG is parked; when it comes back it needs the same performance/timing work (its STAT ISR is 42 % of
   a frame) or a different renderer approach.
5. If the GBC milestone is accepted, update/archive docs and decide the DMG scope.

## Where to look

| Topic | File |
|---|---|
| GBC performance milestone: profile, timing model, cuts, tests | `docs/GB_INTEGRATION.md` (section "GBC PERFORMANCE MILESTONE") |
| Playtest checklist + controls + known issues | `docs/GB_PLAYTEST.md` |
| Drive-logic optimization (collision, road asm, numbers) | `docs/GB_PERF_LOGIC.md` |
| Fast builder + timing-safe schedule (design, equivalence, generator) | `docs/GB_RENDER_FAST.md`, `tools/gb_render_fast/` |
| Screens/dashboard/markers | `docs/GB_SCREENS_BUILD.md`, `docs/GB_SCREENS_DESIGN.md` |
| Sound, assets, accepted look, stage-0 measurements | `docs/GB_SOUND_BUILD.md`, `docs/GB_ASSETS.md`, `docs/GB_GAMEPLAY_MOCKUPS.md`, `docs/GB_STAGE0_MEASUREMENTS.md` |
| Phase-2 plan | `GB_PORT_PLAN.md` |
| Module logic notes | `src/gb/game/README.md` |
| GBC tests | `tests/gb/{driving_check,game_flow_check,game_full_check,gbc_timing_check,gbc_profile,gbc_probe,game_measure}.mjs`, `tests/host_gb_*.ps1` |
| NES phase | `archive/nes/` |

## Decisions / constraints

- The accepted look (160×144, 1:1, 10+102+32, squeezed dashboard, message window) is unchanged; the
  timing schedule is internal. Don't reopen the look without the user.
- GBC-only is the current target; DMG is parked (user decision 2026-12-22). The dual/DMG ROM is stale
  relative to the performance work.
- Performance milestone takes priority over the reported control/visual bugs; those are deferred, not
  dropped.
- Build: `.\build_gbc.ps1 -GbcOnly -Name road_race_gbconly`; the build script checks bank windows/WRAM/
  header/symbols; `render_build.c` stays the host C reference, `render_fast.c` is built; the generator
  is in `tools/gb_render_fast/`. No commits (user commits); no NES/shared-file changes.

## End of session

Rewrite this file (short), append one `PROGRESS.md` entry without reading it
(`Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'...'@`), do not edit `AGENTS.md` for status.
