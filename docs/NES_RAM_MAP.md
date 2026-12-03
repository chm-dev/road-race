# NES RAM map (2 KB internal RAM)

Stage 2 layout, own crt0/NMI (`src/nes/crt0.s`, `src/nes/nmi.s`). Addresses of C and library variables move
with every build: tests read them from `roms/road_race.noi`. `build.ps1` checks every boundary below and prints
the free bytes. Numbers are from the Stage 2 scaffolding build (2026-12-03).

| Range | Size | Owner | Contents |
|---|---|---|---|
| `$0000-$000F` | 16 | `OSEG` (linker) | SDCC overlay locals / helper parameters (4 used) |
| `$0010-$001F` | 16 | `GBDKOVR` (linker) | GBDK library parameter overlay (15 used) |
| `$0020-$002E` | 15 | crt0 `_ZP` | runtime: `__shadow_OAM_base` (OAM DMA page, 0 = none), `__current_bank`, `_sys_time` (16-bit, +1 per NMI = the frame flag), `_shadow_PPUCTRL/MASK`, `_bkg_scroll_x/y`, `_attribute_row/column_dirty`, `__oam_valid_display_on` (bit 6 = display off), `__SYSTEM`, NMI-only temps `nmi_dl_addr`/`nmi_dl_sp` |
| `$002F-$005B` | | `_ZP` (linker) | VRAM transfer-buffer state (`__vram_transfer_buffer_*`), SDCC `DPTR`/`REGTEMP`/`___SDCC_m6502_ret0-7`, other ZP |
| `$005C-$00FF` | 164 | free | zero page |
| `$0100-$017F` | 128 | NMI + library | VRAM transfer buffer (`set_vram_byte`, `set_bkg_*` with the display on); drained by the NMI through the stack pointer |
| `$0180-$0187` | 8 | - | unused gap (stack page) |
| `$0188-$01C7` | 64 | library | attribute shadow (`NES_LOMEM`, single-screen) |
| `$01C8-$01FF` | 56 | CPU | hardware stack (reset sets S = `$FF`) |
| `$0200-$02FF` | 256 | main loop / NMI | shadow OAM, copied by OAM DMA in **every** NMI |
| `$0300-$0367` | 104 | linker `_DATA` + `_BSS` | C and library variables (`__crt0_paletteShadow` 25 bytes, test variables, long-math helper parameters) |
| `$0368-$0699` | 818 | free | for game state (`_BSS` grows up from `$0300`; the build fails if it reaches `$069A`) |
| `$069A-$06FF` | 102 | `_KTRAM` (`kernel.s`) | `kt_x`: per-line X scroll (fine + coarse) |
| `$0700-$0765` | 102 | `_KTRAM` | `kt_y`: per-line source scanline (row select) |
| `$0766-$07CB` | 102 | `_KTRAM` | `kt_lo`: per-line second `$2006` byte, `((y & $F8) << 2) \| (x >> 3)` |
| `$07CC-$07FF` | 52 | free | reserved for future fixed-address buffers |

## Kernel tables (`_KTRAM`, input to gate G1)

3 x 102 = 306 bytes, one block placed by `build.ps1` with `-Wl-b_KTRAM=0x069A`. The timing rule is that
`lda table,x` (x = 0..101) never crosses a page, i.e. `base_lo + 101 <= $FF` for each table: a crossing adds one
cycle on some lines only and breaks the 341-cycles-per-3-lines kernel. Strict `$xx00` alignment of all three
would leave 154 bytes unusable at the end of each page; the packing above meets the same rule with no gap
(`kt_y` is page-aligned, `kt_x` ends exactly at a page end, `kt_lo` sits in the same page as `kt_y`).
`build.ps1` and `tests/nes_smoke.mjs` both check it.

## Fixed bank

`$C000-$FFF9` (UNROM-512, GBDK default mapper 30): `_CODE` from `$C000` (crt0 first: `.identity` table in page
`$C000`, the transfer-buffer copy loop in page `$C100`), `_HOME` (NMI, library), `_XINIT`; the road kernel in its
own page `_KERNEL` at `$FF00`; vectors at `$FFFA`. The build fails if code reaches `$FF00` or the kernel
crosses a page.

## Not reserved yet

- A second shadow-OAM page (256 bytes) for double buffering. With OAM DMA every frame and the game logic later
  running across the NMI (window B + window A), the NMI can copy a half-updated shadow OAM. Double buffering
  via `__shadow_OAM_base` would avoid that at 256 bytes of RAM: a gate G1 question.
