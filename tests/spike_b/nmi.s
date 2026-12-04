;
; nmi.s - Stage 3 prototype B NMI (from src/nes/nmi.s).
;
;   1. OAM DMA                                  (same as the main ROM)
;   2. palette shadow -> $3F00 (32 bytes)        (same)
;   3. road stripe list at $0100 (crt0 drain, 30 cycles/stripe + 8/byte) when _sb_buf_ready bit 7
;   4. scroll for the TOP region: X = 0, Y = TOP_Y, nametable 1 (message/label rows), BG table 0;
;      the horizon and road scrolls are written mid-frame by split.s
;   5. sys_time += 1
; Probe hooks: _nmi_exit (after the last PPU write), _nmi_vram_done (after the stripe list).
;
        .module nmi
        .include    "global.s"

        .globl  .nmi_draw_list
        .globl  _sb_buf_ready

TOP_Y = 34

.macro WRITE_PALETTE_SHADOW
        lda #>0x3F00
        sta PPUADDR
        lda #<0x3F00
        sta PPUADDR
        ldx __crt0_paletteShadow
        i = 0
.rept 8
        stx PPUDATA
        lda (__crt0_paletteShadow+1+3*i+0)
        sta PPUDATA
        lda (__crt0_paletteShadow+1+3*i+1)
        sta PPUDATA
        lda (__crt0_paletteShadow+1+3*i+2)
        sta PPUDATA
        i = i + 1
.endm
.endm

        .area _HOME

_nmi_handler::
        pha
        txa
        pha
        tya
        pha

        bit *__oam_valid_display_on
        bvc 0$
        jmp nmi_display_off
0$:
        lda *__shadow_OAM_base
        beq 1$
        ldx #0
        stx OAMADDR
        sta OAMDMA
1$:
        lda PPUSTATUS
        lda #0                          ; NMI off, +1 increment while writing
        sta PPUCTRL
        WRITE_PALETTE_SHADOW

        bit *_sb_buf_ready
        bpl 2$
        jsr .nmi_draw_list
2$:
_nmi_vram_done::
        ; top region scroll: nametable 1, X = 0, Y = TOP_Y
        lda #0
        sta PPUSCROLL
        lda #TOP_Y
        sta PPUSCROLL
        lda *_shadow_PPUCTRL
        ora #(PPUCTRL_NMI | 1)
        sta PPUCTRL
        lda *_shadow_PPUMASK
        sta PPUMASK
_nmi_exit::
        jmp nmi_tick

nmi_display_off:
        lda #0
        sta PPUMASK

nmi_tick:
        inc *_sys_time
        bne 3$
        inc *_sys_time+1
3$:
        pla
        tay
        pla
        tax
        pla
        rti

_irq_handler::
        rti
