# HANDOFF — read this first

Short, current, rewritten every session. Rules are in `AGENTS.md`; history is `PROGRESS.md` (append-only; once it is long, grep it, do not read it whole).

**Last updated:** 2026-12-03 · **Branch:** `main` · **Phase:** 1 (NES). **Stage 1 survey: steps 1-4 done, 5-6 partial (gate inputs written). Stage 2 scaffolding ROM built, waiting for the user's review.**

## Where we are

- **Stage 2 done (not yet reviewed by the user):** `roms/road_race.nes` = test pattern, **own crt0/NMI** (user decision 3a, 2026-12-03).
  - `.\build.ps1 [-Clean]`: `lcc -mmos6502:nes -no-crt -Wl-j -Wl-m -Wl-b_KTRAM=0x069A -Wl-b_KERNEL=0xFF00`, crt0 linked first.
    32,784 B, mapper 30, CHR-RAM, single-screen; fixed bank 5,122 B used (11,159 free below the kernel page `$FF00`);
    ZP 164 free; RAM 818 free below the kernel tables + 52 at `$07CC-$07FF`. Script fails on overflow, header, page crossing.
  - `src/platform.h`, `src/config.h`, `src/main.c`; `src/nes/` = `crt0.s` (adapted from GBDK 4.5.0 crt0 source: no fake-LCD/
    deferred ISR/TIM; own NMI ZP temps), `nmi.s`, `kernel.s`, `frame.c`, `testpat.c`, `nes_frame.h`. RAM map: `docs/NES_RAM_MAP.md`.
  - Kernel tables `kt_x $069A`, `kt_y $0700`, `kt_lo $0766` (packed, no page crossing). **Kernel timing changed vs Stage 0:**
    +3 cycles before the first line and padded restore, so every `$2005` X write lands at dot >= 260 (Stage 0's hit dot 254).
  - Measured (`tests/nes_measure.mjs`, `docs/FEASIBILITY.md` section 5): NMI ~875 idle (~980 with 5 queued VRAM bytes),
    window A ~10.0k, band 11,681, window B ~7.18k fully free -> **~17.2k free/frame** (GBDK runtime: ~17.0k).
  - `node tests/nes_smoke.mjs` (starts/stops its own Mesen on 9100): **ALL PASS** (re-run by the orchestrator).
- **Stage 1 step 4 done** (spec sections 5a-5h): fuel/engine/pump, endings, clock + day/night (tod `$75` -1 per 1024 frames,
  skips 8-6, day 14.8 min, night 3.4 min), road conditions from a static leg table (`tools/atari_legs.py`), speed model
  (brake -1 speed/frame with fire up, no coast drag, auto downshift `tab_9283`), police (traffic speed `$76` = limit),
  SELECT STARTING TIME, U.S. Tour (end at `$36 >= #$33`, probably all 25 cities). Natural arrival and empty tank reached
  without pokes (`tools/atari_autodrive.py`). Coverage 4,875 / 5,278 instructions.
- **Stage 1 steps 5-6 partial** (spec section 6): live POKEY sound table (6a), random sources (6b), live RAM map (6c),
  pad inputs (6d), PMG summary (6e).
- Earlier: Stage 0 + G0 go (`docs/FEASIBILITY.md`); disassembly/labels pipeline (`tools/disasm_trace.py` <- `docs/atari_labels.json`).

## Next steps

1. **User:** review the Stage 2 ROM (checklist in the session summary: title text, FRAME counter, steady curved striped
   band lines 76-177, 4+3 moving diamond sprites, no glitch at x 254-255).
2. **Gates G1, G6, G7 with the user** (evidence in spec 6b-6d). Do not decide them.
3. **Stage 3:** road deep RE (LMS/HSCROL per line, road markings, horizon, DLI colours, traffic-car PMG multiplexing),
   `tools/road_model.py` validated on an Altirra trace, then prototypes A (kernel) and B (tiles) -> gate G2.
4. Stage 1 leftovers (cheap, when convenient): rain slipperiness, dial drawing, U.S. Tour details, standings size,
   engine-blown/pump beeps live.

## Open questions

- **OAM tearing:** NMI DMA every frame while logic spans windows B+A can copy a half-updated shadow OAM; double buffer = 256 B RAM (G1).
- **Overrun guard:** if window A runs past line 75 the kernel polls `$2002` through vblank and eats the NMI; the game loop needs a guard.
- **No decimal mode on the 2A03:** carried-over BCD routines (`SED`: timer, ET, miles) need rewriting, not copying (D8).
- Mirroring stays single-screen until G2. Kernel dot timing is Mesen-measured only (real hardware unknown).
- `$34` driving flags only partly known; steering semantics static only (`$AADC-$AC75`). Full list: spec section 4.

## Decisions not to reopen

- **Phase 1 = NES, phase 2 = GBC + DMG** (user, 2026-12-03).
- **Brake on the NES second button** (user, 2026-12-03). Rest of the pad map is G6.
- **G0 = go** (user, 2026-12-03): hot logic as carried-over asm; per-scanline road = X+Y hblank kernel (X-only ruled out); default mapper; no 30 Hz logic.
- **Frame structure 3a = own NMI/`crt0`** (user, 2026-12-03): NMI does OAM DMA + VRAM buffer + scroll every frame; `vsync()` not used.
- **Road renderer is chosen by the user after the Stage 3 spike** (kernel vs tiles). Do not pick one.
- **1.5x horizontal scale** (160 Atari px -> 240 NES px); logic in Atari coordinates, only the draw layer scales.
- **One shared NES+GB tree** behind `src/platform.h`; only the NES is built in phase 1.
- **GBDK default NES mapper** (mapper 30, CHR-RAM); **MMC3 is a sub-project**, only with the user.
- **Atari routines may be carried over as NES asm** where speed/exactness needs it, checked against the Python model.
- **Per-line Atari colours become per-tile colours**; the per-region compromise is gate G3.
- **NTSC** for all Atari captures. **RE order:** survey first, deep RE per subsystem before porting it.
- **The user runs the playtests.** **No commits** by the agent. **Work on `main`.**

## Facts worth remembering

- Game entry `$A010`; runtime `$0400-$1FFF` is the relocated `$2400-$3FFF`. Read INIT code from the file image.
- Coverage / state: `python -I tools/atari_coverage.py` (~5 min, all runs), `python -I tools/atari_state_trace.py --timeline ... --addrs 3E,5C --every 10` (`poke:ADDR:VAL` tokens).
- Altirra tools each start their own server on `--port` and kill it; one trace at a time. Pipe long traces to a file (`*> log`), never through `Select-Object -First`.
- Frame: DLI `$8D34` at beam line 69, main waits at `$A26E` on `$0E`, logic from `$A272`, VBI `$BD24`.
- Controls: fire = throttle; stick up with fire released = shift up (42-frame lock); stick down with fire released = brake.
- Random: software `$5A/$5B` drives road curves (bit-exact portable); POKEY `RANDOM` drives traffic/scenery (G7).
- Mesen: `tests/nes_probe.mjs` = shared launcher + Lua probe; `MESEN_ATTACH=1` reuses a running Mesen; restart Mesen between Lua runs.
- GBDK `set_1bpp_colors` does not link on NES (undefined symbol).

## Where to look

| Topic | Where |
|---|---|
| Atari RE spec | `docs/ATARI_RE_SPEC.md` (5 code map, 5a-5h subsystems, 6 inventory/gate inputs) |
| Disassembly, hand labels | `docs/atari_disasm_*.txt`, `docs/atari_disasm_index.txt`; names in `docs/atari_labels.json` |
| Stage 0 + Stage 2 measurements | `docs/FEASIBILITY.md` |
| NES RAM map | `docs/NES_RAM_MAP.md` |
| Plan, decisions, gates | `PORTING_PLAN.md` |
| Rules, toolchain, emulators | `AGENTS.md` |
| AltirraBridge, Mesen, Gearboy rules | `info/LESSONS.md`, `info/ALTIRRA_BRIDGE_NOTES.md`, `info/MESEN_MCP_NOTES.md` |
| Tools | `tools/README.md` |
| Reference project | `C:\dev\AI\!ATARI_PORTS\river-raid-port` (`archive/nes/` for the NES phase) |

## End of session (keep this cheap)

1. **Rewrite and trim this file.** Update the date, move finished items out, correct the budgets. Delete what is no longer true. Check the size first: `(Get-Content HANDOFF.md).Count` (target ~100; past ~150 trim before adding).
2. **Append one entry to `PROGRESS.md` without reading it.** The closing `'@` must stay at column 0:

```powershell
Add-Content -Path PROGRESS.md -Encoding utf8 -Value @'

### YYYY-MM-DD - Short title (branch `name`)

- What changed and why; ground truth used; build line (ROM size, RAM free); tests run and results.
'@
```

3. Do not edit `AGENTS.md` for status; it holds stable rules only.
