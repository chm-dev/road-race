# AGENTS.md — Road Race port workspace rules

Stable rules only. Current status, next steps and open questions live in `HANDOFF.md`.
Adapted from the finished River Raid port (`C:\dev\AI\!ATARI_PORTS\river-raid-port`), whose workflow this repo follows.

## Project status
- **Read `HANDOFF.md` first.** It is short and current: phase, next steps, open bugs, budgets, decisions not to reopen, a "where to look" table and the end-of-session steps.
- **`PROGRESS.md` is append-only history.** Once it grows, do not read it whole: grep for a keyword and read only the matching `### date - title` entry. Append with `Add-Content` (recipe at the bottom of `HANDOFF.md`).
- **The plan** (roadmap, once written) is `PORTING_PLAN.md`. Phase 2 gets its own plan (`GB_PORT_PLAN.md`) when it starts.
- **Keep `HANDOFF.md` small** (target ~100 lines, up to ~150 when clearly valuable). On every rewrite remove finished items and anything only historical; detail goes in a `PROGRESS.md` entry or `BUGS&FEATS.md`, with at most a one-line pointer in the handoff.
- When a phase ends, move its `HANDOFF.md`, `PROGRESS.md`, plan and `BUGS&FEATS.md` into `archive/<platform>/` (as River Raid did with `archive/nes/`, `archive/gbc/`, `archive/dmg/`) and start fresh root files.

## Project overview
Port of the Atari 8-bit **The Great American Cross-Country Road Race** (Activision, 1985; `xex/Great American Cross Country Road Race, The (1985).xex`, 40,037 bytes) to Nintendo 8-bit machines in C with **GBDK-2020 v4.5.0** (`./gbdk`).
- **Phase 1: NES.** **Phase 2: Game Boy Color and DMG.** As in River Raid, aim for one shared source tree (NES + GB) with platform code behind `src/platform.h`; confirm this in planning.
- **Goal: as faithful as possible.** Game logic, data and sound are recovered from the Atari binary by reverse engineering (disassembly + live captures). No Atari source code is used. Do not guess behaviour or values; derive them and verify against the running original.
- **Atari ground truth** (once produced): `docs/ATARI_RE_SPEC.md`, `docs/atari_disasm_*.txt`, `assets/atari/extracted/`. Do not redraw original art that can be extracted.
- **Hand-written assembly is allowed where it pays**, in its own function, with the C version kept as the reference for a byte-for-byte check.
- **Atari 6502 routines may be carried over almost line by line as NES asm** (same CPU) where speed or exact behaviour needs it (user, 2026-12-03). Each one lives in its own function and is checked against its validated Python model (host 6502 emulator or Mesen) instead of a C version. Non-critical code stays C.
- **NES runtime and mapper:** an own `crt0` (`lcc -no-crt`) is allowed when GBDK's NMI/split handling is in the way. A mapper change (e.g. MMC3) is a sub-project and needs the user's approval with measurements.

## Toolchain & build (`./gbdk`)
- **NES compile:** `./gbdk/bin/lcc -mmos6502:nes` (SDCC `mos6502`). This GBDK build **rejects** the shorter `-mnes` spelling.
- **GB compile (phase 2):** `./gbdk/bin/lcc -msm83:gb` (SDCC `sm83`); MBC5 banking via `-Wl-yt0x19 -Wl-yo<banks>`.
- **Always link with `-Wl-j -Wl-m`** so the `.noi` symbol file and `.map` are generated; the emulator test scripts read addresses from the `.noi`.
- **Build scripts:** `build.ps1` (NES) and later `build_gbc.ps1` (GB), PowerShell, with checks that fail loudly (ROM size, bank/RAM overflow). A `Makefile` may mirror them.
- **Asset conversion:** `./gbdk/bin/png2asset`, `./gbdk/bin/gbcompress`, plus Python generators in `tools/`.
- **Shared files** pick the SDK header through `src/platform.h` and branch on `__SDCC_sm83`; never include `<nes/nes.h>` or `<gb/gb.h>` directly in shared files. After touching a shared file, build every target.

### GBDK / SDCC coding rules (learned on River Raid; they fail silently)
1. **Flat static state.** Globals and fixed-size arrays, not deep call stacks or pointers to stack locals.
2. **ISRs stay short.** NES: mark `add_VBL()`/`add_LCD()`/`add_TIM()` handlers and their callees `NO_OVERLAY_LOCALS` / `#pragma nooverlay`. Never call a `BANKED` function from an ISR. Never replace `vsync()` with a busy-wait (it runs the deferred handlers and arms OAM DMA).
3. **SDCC local aliasing.** Do not keep a block-local value live across a call in a complex function; SDCC can give it the callee's slot and it silently changes. Use a file-scope `static`.
4. **Inline `__asm` goes in its own function.** SDCC keeps values in registers across an asm block and corrupts the surrounding C. Verify with real output (pixels/tiles), not only state tests.
5. **Banks and fixed-bank overflow.** The linker does **not** fail on overflow (NES: fixed bank past `$FFFA` silently makes a bigger ROM; GB: code past its bank window). After every link check the ROM size and the `.map`; treat the `.map` as the source of truth. Keep banked modules in a real bank.
6. **RAM budget.** NES has 2 KB internal RAM; the build script prints free RAM and throws on overflow. Platform-only globals sit inside their `#ifdef`.
7. **VRAM budget.** Never redraw full screens during play; stream small updates per frame. GBDK-NES's VRAM transfer buffer is 136 bytes and `set_bkg_data`/`set_vram_byte` are expensive.
8. **Time-based logic.** Use `sys_time`/elapsed ticks for elapsed frames; profile peaks, not averages; prove an optimisation by diffing output (`info/LESSONS.md`).

## Emulators and tests
- **NES: MesenCE-MCP** (`./MesenCE-MCP/MesenCE-MCP-Windows.exe`). Launch flags:
  `--mcp --mcp-port=9100 --enableStdout --doNotSaveSettings --preferences.pauseWhenInBackground=false --preferences.pauseWhenInMenusAndConfig=false --preferences.disableOsd=true --video.videoFilter=None --nes.region=Ntsc`
  Handshake, Lua and input rules: `info/LESSONS.md` → "Mesen testing rules"; full reference `info/MESEN_MCP_NOTES.md`. Stop the emulator if you started it.
- **GB/GBC: Gearboy** (`./gearboy`): `gearboy/Gearboy.exe --headless --mcp-http --mcp-http-port 7777 rom.gb rom.noi`, endpoint `http://127.0.0.1:7777/mcp`. Starts paused (`debug_continue`); requests after `initialize` need `MCP-Protocol-Version: 2025-11-25`. Details: `info/LESSONS.md` → "Gearboy testing rules". Stop only the emulator PID you started.
- **Test scripts** are Node `.mjs` (in `tests/`, GB ones in `tests/gb/`) plus host checks (`tests/host_*.ps1`, C built with `zig cc` against a Python model in `tools/`). Reusable River Raid clients are listed in `tools/README.md`.
- `gbdk/`, `MesenCE-MCP/`, `gearboy/`, `xex/`, `build/`, `roms/` and `shots/` are git-ignored and local to this machine.

## Atari reverse engineering
- **Static:** REA / Ghidra (6502). Atari registers: GTIA `$D000-$D01F`, POKEY `$D200-$D20F`, PIA `$D300-$D303`, ANTIC `$D400-$D40F`.
- **Dynamic:** AltirraBridge at `F:\Emu\Atari800\Altirra\AlitrraBridge\` (note the spelling), Python SDK in `sdk\python`. Rules: `info/LESSONS.md` → "Reverse Engineering Tools"; API: `info/ALTIRRA_BRIDGE_NOTES.md`. Read both before starting a trace.
- **Verify behaviour over time.** Combine the disassembly with a live trace over many frames (state variables + screenshots); do not conclude from a few static reads. State uncertainty and ask when evidence is ambiguous.
- **Sound values come from live Atari captures in real play** (not attract, which may mute sounds), including POKEY distortion bits, not only AUDF pitch.
- **Validated models:** port tricky generators/logic to a Python model first, validate it against Altirra traces, then check the C port against the model on the host.
- Tool list: `tools/README.md`.

## Workflow
- **The user runs the playtests.** Build the ROM, say it is built but not play-tested, hand over a checklist with exact repro steps, and stop. Do not drive the emulator to confirm gameplay fixes. Existing regression suites are run when relevant or asked.
- **Bugs and features:** root `BUGS&FEATS.md`. Mark a fix `[~]` until the user confirms it in play, then `[x]`.
- **Branches:** work on `main`. Branch only for risky or throwaway experiments (`experiment/...`), never a scratch copy of the tree. A platform phase may get its own working branch when the user asks. Merging is the user's call.
- **No commits.** Do not run `git commit`, `git add`, `git push` or anything that changes git history or the index. Leave changes in the working tree; the user commits.
- **Session end:** rewrite `HANDOFF.md`, append one `PROGRESS.md` entry (without reading it), summarise what changed and which ROMs were rebuilt. Do not edit `AGENTS.md` for status.
