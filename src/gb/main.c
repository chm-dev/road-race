/*
 * main.c - Road Race Game Boy / Game Boy Color platform entry and interrupt vectors (bank 0).
 *
 * Everything that must live in the fixed bank: the STAT HBlank ISR (raw vector, asm, no banked
 * calls), the VBlank vector (a GB_BANKED call into gb_vbl_work, bank 14), the test/state hooks
 * (in the .noi) and main() (hardware detect + fast mode + the banked game loop gb_game_run).
 * The main loop, the boot sequence and the state machine live in gb_game_main.c (bank 14); the
 * VBlank work in gb_vblank.c (bank 14); the SWITCH_ROM platform code in gb_platform.c (bank 0);
 * the VBlank-safe platform helpers in gb_platform_vbl.c (bank 14).
 *
 * STAT ISR: LY < 143: load SCX/SCY and the event of line LY+1 from the active render bank
 * (planar pages at g_tab_base<<8: SCX 0x000, SCY 0x100, EV 0x200, events 0x300, 16 bytes each).
 * LY == 143: entry 144 is the zero padding -> writes SCX=0/SCY=0 for the next line (transparent).
 * LY >= 144: spurious IRQ -> writes padding (0,0), harmless.  No STAT writes anywhere in the
 * frame: the mode-0 source stays enabled from boot and a STAT write on DMG raises a spurious
 * STAT IRQ (the ISR would then run at LY >= 144 and overwrite the window enable).
 */
#include <gb/gb.h>
#include <gb/cgb.h>
#include <gb/isr.h>
#include <stdint.h>

#include "render.h"
#include "gb_platform.h"
#include "gb_vblank.h"
#include "game/state.h"

/* ---- test / state hooks (non-static: present in the .noi) ---- */
volatile uint16_t gb_frame_counter;
uint8_t g_test_ctl;             /* bit0 hold logic (render-only test mode), bit1 freeze bank build */
uint8_t g_render_is_cgb;        /* 1 = GBC path (palettes / double speed) */
uint8_t g_msg_index = 0xFFu;    /* requested message line 0..GB_MSG_COUNT-1, 0xFF none */
uint8_t g_msg_shown = 0xFFu;
uint8_t g_render_hz_set = 1u;   /* horizon pool set index 0..30 (1 = mesa terrain $0A) */
uint8_t g_hz_loaded = 1u;
uint8_t g_theme_loaded = 0u;
uint8_t g_bank_ready;           /* a completed render bank is waiting to be published at VBlank */
#ifdef __SDCC
__at(0xFF93) uint8_t h_tab_base;  /* SHADOW of g_tab_base in HRAM: the STAT ISR reads it with ldh (1 M/line less) */
#else
uint8_t h_tab_base;
#endif

/* banked entry: gb_game_main.c, ROM bank 14; never returns */
extern void gb_game_run(uint8_t cgb) GB_BANKED;

#if !defined(PLATFORM_DMG) || defined(PLATFORM_DUAL)
static uint8_t s_cgb_detect(void)
{
    return (uint8_t)((_cpu == CGB_TYPE) ? 1u : 0u);
}
#endif

/* ---- STAT HBlank ISR (raw vector; saves AF, HL; no banked calls) ----
 * Raster timing: the ISR triggers at the start of HBlank of line L; a line is 456 units
 * (T-cycles at 4.19 MHz), HBlank is 87..204 units (204 with no sprites, shorter with sprites),
 * and the next line's mode 3 starts 456 units after the line start (deadline = 456 - mode3(L)).
 * Real mode 3 can run from ~172 up to ~289 units (sprites/window); a palette write that lands
 * inside mode 3 corrupts that line (the "green band" flicker).  So the ISR is kept short:
 * measured handler costs (profiler units, plus <=12 units worst pre-emption latency at double
 * speed): base path (EV = 0) ~100, single-colour palette 0x00 ~140, window off 0x83 ~140,
 * full palette 0x04 ~232, band colours 1&2 0x01 ~200, 0x82 ~176, DMG BGP 0x02 ~170.
 * Conservative worst-case mode 3 = 173 + 6*(window) + 11*min(sprites,10) <= 289 -> deadline
 * >= 167 units.  Single-colour and window-off fit ANY line (140 + 22 <= 167) even with 10
 * sprites + window; full palette and band events MUST be scheduled only on deadline lines
 * with zero visible sprites (budget >= 276).
 *
 * Record format (page 3 of the active render bank, base +0x300; EV[L] at base+0x200 is the
 * byte offset of the record from page 3, 0 = none; offsets 0x00..0x1F are the VBlank records):
 *   opcode 0x00  single colour GBC palette: [0x00, BCPS, lo, hi]
 *                BCPS precomputed = 0x80 | (palette << 3) | (colour << 1) (auto-inc), then the
 *                colour's low/high bytes to BCPD.
 *   opcode 0x01  band colours 1 and 2 (GBC): [0x01, palette, 4 bytes] (BCPS = 0x82 | pal << 3)
 *   opcode 0x02  DMG BGP: [0x02, byte]
 *   opcode 0x04  full palette (GBC): [0x04, palette, 8 bytes]
 *   opcode 0x82  DMG BGP + window off: [0x82, byte]
 *   opcode 0x83  window off: [0x83]
 * SCX/SCY are written at ~62 units (always inside HBlank); 0x00 is tested first (cheapest),
 * 0x83 second; both fall through / branch short. */
void gb_raster_isr(void)
{
    __asm
        push    af
        push    hl
        ldh     a, (_LY_REG + 0)
        inc     a               ; n = LY + 1: the table entry for the next display line (1..112)
        ld      l, a
        ldh     a, (_h_tab_base)
        ld      h, a
        ld      a, (hl)         ; SCX[n] (page 0 of the bank)
        ldh     (_SCX_REG + 0), a
        inc     h               ; page 1: SCY[n]
        ld      a, (hl)
        ldh     (_SCY_REG + 0), a
        inc     h               ; page 2: EV[n] = record byte offset in page 3 (0 = none)
        ld      a, (hl)
        or      a, a
        jr      Z, 00090$
        ld      l, a
        inc     h               ; page 3: event records
        ld      a, (hl+)        ; opcode; HL -> record byte 1
        or      a, a
        jr      Z, 00030$       ; 0x00: single-colour palette (BCPS precomputed)
        cp      #0x83
        jr      Z, 00050$       ; 0x83: window off
        cp      #0x04
        jr      Z, 00020$       ; 0x04: full palette (sprite-free deadline lines only)
        cp      #0x01
        jr      Z, 00010$       ; 0x01: band colours 1 and 2
        cp      #0x82
        jr      Z, 00060$       ; 0x82: BGP + window off (DMG)
        cp      #0x02
        jr      Z, 00040$       ; 0x02: BGP (DMG)
        jr      00090$
00040$:
        ; 0x02: BGP = byte1 (DMG)
        ld      a, (hl)
        ldh     (_BGP_REG + 0), a
        jr      00090$
00060$:
        ; 0x82: BGP = byte1, then clear window enable (DMG)
        ld      a, (hl)
        ldh     (_BGP_REG + 0), a
00050$:
        ; 0x83: clear LCDC.5 (window off)
        ldh     a, (_LCDC_REG + 0)
        and     #0xDF
        ldh     (_LCDC_REG + 0), a
        jr      00090$
00010$:
        ; 0x01: band colours 1 and 2: byte1 = palette id, bytes 2..5 = colours 1,2 words
        ld      a, (hl+)
        add     a, a
        add     a, a
        add     a, a
        or      #0x82
        ldh     (_BCPS_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl)
        ldh     (_BCPD_REG + 0), a
        jr      00090$
00020$:
        ; 0x04: full palette: byte1 = palette id, bytes 2..9 = 4 colour words
        ld      a, (hl+)
        add     a, a
        add     a, a
        add     a, a
        or      #0x80
        ldh     (_BCPS_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl)
        ldh     (_BCPD_REG + 0), a
        jr      00090$
00030$:
        ; 0x00: single colour: byte1 = precomputed BCPS, bytes 2..3 = colour low, high
        ld      a, (hl+)
        ldh     (_BCPS_REG + 0), a
        ld      a, (hl+)
        ldh     (_BCPD_REG + 0), a
        ld      a, (hl)
        ldh     (_BCPD_REG + 0), a
00090$:
        pop     hl
        pop     af
        reti
    __endasm;
}
ISR_VECTOR(VECTOR_STAT, gb_raster_isr)

/* ---- VBlank vector (GBDK VBL chain, after OAM DMA): all work in gb_vblank.c (bank 14) ---- */
void gb_vbl_isr(void)
{
    gb_vbl_work();
}

void main(void)
{
    uint8_t cgb;

    DISPLAY_OFF;
#if defined(PLATFORM_DUAL)
    cgb = s_cgb_detect();
#elif defined(PLATFORM_DMG)
    cgb = 0u;
#else
    cgb = 1u;
#endif
    g_render_is_cgb = cgb;
    g_render_cgb = cgb;
#if !defined(PLATFORM_DMG) || defined(PLATFORM_DUAL)
    if (cgb) {
#ifndef GB_NO_FAST
        cpu_fast();
#endif
    }
#endif
    gb_plat_set_lcdc(cgb, 0u);
    add_VBL(gb_vbl_isr);
    gb_game_run(cgb);           /* bank 14; never returns */
    for (;;) {
    }
}
