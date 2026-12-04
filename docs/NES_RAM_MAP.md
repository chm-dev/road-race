# NES RAM map (2 KB internal RAM)

Stage 4 layout (2026-12-04): own crt0/NMI (`src/nes/crt0.s`, `src/nes/nmi.s`) + prototype A road driven live
(`src/nes/road_live.s`, `src/nes/atari_road.s`, generated `src/nes/gen/*`). Addresses of linker-placed variables
move with every build: tests read them from `roms/road_race.noi`. `build.ps1` checks every boundary below and
prints the free bytes. Numbers are from the Stage 4 build.

| Range | Size | Owner | Contents |
|---|---|---|---|
| `$0000-$000F` | 16 | `OSEG` (linker) | SDCC overlay locals / helper parameters (4 used) |
| `$0010-$001F` | 16 | `GBDKOVR` (linker) | GBDK library parameter overlay |
| `$0020-$002E` | 15 | crt0 `_ZP` | runtime: `__shadow_OAM_base`, `__current_bank`, `_sys_time` (16-bit, +1 per NMI), `_shadow_PPUCTRL/MASK`, `_bkg_scroll_x/y`, attribute dirty flags, `__oam_valid_display_on`, `__SYSTEM`, NMI temps `nmi_dl_addr`/`nmi_dl_sp` |
| `$002F-$0032` | 4 | `road_live.s` `_ZP` | kernel: `_rd_vp` (2, marking-variant row pointer, `lda [vp],y`), `_rd_ytmp`, `_rd_dummy` |
| `$0033-$003B` | 9 | `gen/road_state.s` `_ZP` | Atari state in zero page (remapped): `g_5E` road_curve, `g_60` curve_dist, `g_6D` view_x, `g_26`, `g_28`, `g_5F` speed, `g_2F` odd_frame, `g_09/g_0A` band_tab_ptr (hi = page of `_T1400`, not `$14`) |
| `$003C-$0051` | 22 | `_ZP` (linker) | VRAM transfer-buffer state, SDCC `DPTR`/`REGTEMP`/`___SDCC_m6502_ret0-7` |
| `$0052-$0077` | 38 | free | zero page (the build fails if `_ZP` reaches `$78`) |
| `$0078-$00E5` | 110 | Atari work area | used **at the Atari's own addresses** by the carried-over code: geometry temps (`$78`, `$97-$99`, `$A0/$A1`, `$A4`, `$A7-$AB`, `$BB-$C4`), segment slopes `$7D-$96`, `$7C`, pair positions `$E5..$81` (odd), per-line slopes (even, scratch), `$CA` stick_bits (overwritten by accumulate later in the frame, as on the Atari) |
| `$00E6-$00F4` | 15 | free | zero page |
| `$00F5-$00FB` | 7 | `road_live.s` | band ends `$F5-$FB` at their own addresses (band_tables, read by the zone colour rule) |
| `$00FC-$00FF` | 4 | free | zero page (Atari `$FC` is remapped to `g_FC`) |
| `$0100-$017F` | 128 | NMI + library | VRAM transfer buffer (drained by the NMI through the stack pointer); unused by the road |
| `$0180-$0187` | 8 | - | unused gap (stack page) |
| `$0188-$01C7` | 64 | library | attribute shadow (`NES_LOMEM`) |
| `$01C8-$01FF` | 56 | CPU | hardware stack |
| `$0200-$02FF` | 256 | main loop / NMI | shadow OAM (sprite 0 = hit sprite), copied by OAM DMA in **every** NMI |
| `$0300` | 1 | `_DATA` | library |
| `$0301-$031A` | 26 | crt0 `_BSS` | `__crt0_paletteShadow` (25: backdrop + 8 x 3, uploaded by every NMI), `.mode` |
| `$031B-$036C` | 82 | `road_live.s` `_BSS` | `_rd_jk[51]` (a0 per road pair), `_rd_jh`, pad + test hooks (`_rd_test_ctl`: bit 0 pad override, bit 1 freeze), overrun counter, frame counters, band colour base, ground/road colours, zone colour state (wanted/shown/candidate/age x 3) |
| `$036D-$0386` | 26 | `gen/road_state.s` `_BSS` | Atari state (remapped): `$00 $02 $07 $0B $27 $29 $2B $30 $31 $32 $34 $3F $42 $5A $5B $5C $5D $61 $69 $6A $76 $77 $79 $FC`, horizon LMS `$0A0F/$0A10` |
| `$0387-$038D` | 7 | linker `_BSS` | C / library |
| `$038E-$07FF` | 1,138 | free | game state (Stage 5). `$0700-$07FF` is used by `tests/nes_smoke.mjs` as the Lua probe mailbox |

The Stage 2 per-line kernel tables (`_KTRAM` `$069A-$07CB`, 306 bytes) are gone: the prototype A kernel reads
`_rd_jk`/`_rd_jh`/`_rd_vp` and does its table lookups in ROM (`_ROADTAB`).

## Fixed bank and bank 0

- `$C000-$FFF9` (fixed): `_CODE` from `$C000` (crt0 first: `.identity` table in page `$C000`, the transfer-buffer
  copy loop in page `$C100`), road logic, the unrolled kernel (4,807 bytes; its hit-poll loops must stay in one
  page, checked), `_HOME` (NMI, library), `_RODATA` (small Atari tables, colour LUT, start state); `_ROADTAB` at
  `$F000` (page-aligned: `TX TC TN` scroll tables, `VAR` marking rows, Atari pages `$0800` / `$1400` / `$9377`);
  vectors at `$FFFA`. The build fails if code reaches `$F000` or `_ROADTAB` reaches `$FFFA`.
- Bank 0 (`$8000`, selected at reset, never switched yet): `_ROADINIT` = road CHR, label font, both nametables
  (used once at boot). The build fails on any other area in bank 0.

## Not reserved yet

- A second shadow-OAM page (256 bytes) for double buffering: the game logic now runs across the NMI on even
  frames (window B + window A), so the NMI can copy a half-updated shadow OAM once the logic writes sprites.
