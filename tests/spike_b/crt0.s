;
; crt0.s - Stage 3 prototype B copy of src/nes/crt0.s (the main ROM's file is not changed).
; Differences from src/nes/crt0.s:
;   * transfer-buffer drain without the per-transfer PPUCTRL byte (always +1 increment):
;     stripe = [jump lo = 1 + 4*(32-len)] [addr hi] [addr lo] [len bytes]; 30 cycles per
;     stripe + 8 per byte; written by tests/spike_b/road.s (sb_buf_*), ended by a 0 byte.
;   * the end of the drain clears _sb_buf_ready (the GBDK library's buffer is not used
;     while the display is on).
;
; crt0.s - Road Race NES runtime (own crt0, linked with lcc -no-crt; PORTING_PLAN D9,
; Stage 2 decision 3a = own NMI).
;
; Adapted from GBDK-2020 4.5.0 gbdk-lib/libc/targets/mos6502/nes/crt0.s
; (UNROM-512 / mapper 30, single-screen variant).  Kept from GBDK, with the same
; symbol names because nes.lib links against them:
;   * area order list, zero-page and BSS runtime variables, .identity table
;   * reset: RAM clear, PPU warm-up + system detect, VRAM clear, OAM hide,
;     _XINIT -> _DATA copy, palette shadow, transfer-buffer init
;   * the VRAM transfer-buffer drain (ProcessDrawList, byte for byte: the
;     library's LENGTH_TO_JMPADDR encodes jump targets inside its page)
; Dropped: the fake LCD/hblank ISR emulation (delay loops in the NMI), the
; deferred VBL/LCD handlers, the TIM emulation and the constant-length NMI padding.
; Changed: the NMI (nmi.s) runs OAM DMA, palette, VRAM buffer and scroll EVERY
; frame, whatever main is doing; vsync() is a plain wait on the NMI frame counter.
; The NMI uses its own zero-page temps (GBDK borrowed ___SDCC_m6502_ret4, which
; C code may be using when our NMI fires mid-logic).
;
; RAM map: docs/NES_RAM_MAP.md.
;
        .module crt0
        .include    "global.s"

        .globl  _nmi_handler, _irq_handler
        .globl  .nmi_draw_list
        .globl  _frame_wait

; OAM CPU page
_shadow_OAM             = 0x200

        ;; ****************************************
        ;; Ordering of segments for the linker (this object is linked first)
        .area _CODE
        .area _HOME
        .area _BASE
        .area _LIT
        .area _RODATA
        .area _INITIALIZER
        .area _XINIT
        .area _GSINIT
        .area _GSFINAL
        .area _DATA
        .area _BSS
        .area _INITIALIZED
        .area _HEAP
        .area _HEAP_END

        .area OSEG (PAG, OVR)
        .area GBDKOVR (PAG, OVR)
        .area _ZP (PAG)
__shadow_OAM_base::                     .ds 1   ; OAM DMA page (0 = no DMA)
__current_bank::                        .ds 1
_sys_time::                             .ds 2   ; +1 per NMI = the frame flag main waits on
_shadow_PPUCTRL::                       .ds 1
_shadow_PPUMASK::                       .ds 1
_bkg_scroll_x::                         .ds 1
_bkg_scroll_y::                         .ds 1
_attribute_row_dirty::                  .ds NUM_NT
_attribute_column_dirty::               .ds NUM_NT
__oam_valid_display_on::                .ds 1   ; bit 6 = display off (lib writes the PPU directly)
__SYSTEM::                              .ds 1   ; 0 NTSC, $40 PAL, $80 Dendy (bit form)
; NMI-only temps (never touched by C)
nmi_dl_addr::                           .ds 2   ; ProcessDrawList jump vector
nmi_dl_sp::                             .ds 1   ; ProcessDrawList saved stack pointer
_sb_buf_ready::                         .ds 1   ; spike B: bit 7 = stripe list at $0100 complete

        .area _BSS
.ifdef NES_LOMEM
; LOMEM: attribute shadow in the stack page ($0188-$01C7), 56 bytes of stack left
_attribute_shadow                       = 0x188
.else
_attribute_shadow::                     .ds (64*NUM_NT)
.endif
__crt0_paletteShadow::                  .ds 25
.mode::                                 .ds 1

; global.s declares the fake-LCD tables .globl in every library module, so they
; must resolve.  Only GBDK's deferred_isr/lcd modules (add_LCD/add_VBL) use them,
; and those must never be linked with this runtime: build.ps1 fails if they are.
; Pointing them at an unused address saves their 60 bytes of RAM.
__lcd_isr_PPUCTRL               == 0
__lcd_isr_PPUMASK               == 0
__lcd_isr_scroll_x              == 0
__lcd_isr_scroll_y              == 0
__lcd_isr_delay_num_scanlines   == 0
__lcd_isr_ppuaddr_lo            == 0

        .area _CODE

        ;; ---- page $C000: identity table (bus-conflict-free bank switching)
        .bndry 0x100
.identity::
_identity::
i = 0
.rept 256
        .db i
i = i + 1
.endm

        ;; ---- page $C100: VRAM transfer-buffer drain (GBDK ProcessDrawList)
        ;; Entry offset 1 + 4*k of this page = "copy 32-k bytes"; the library
        ;; writes those low bytes into the buffer, so this layout must not move.
        .bndry 0x100
        nop             ; pad to offset 1 (a zero jump byte ends the list)
ProcessDrawList_UnrolledCopyLoop:
.rept 32
        pla             ; +4
        sta PPUDATA     ; +4
.endm
ProcessDrawList_DoOneTransfer:
        pla                                     ; +4
        beq ProcessDrawList_EndOfList           ; +2/3
        sta *nmi_dl_addr                        ; +3
        pla                                     ; +4
        sta PPUADDR                             ; +4
        pla                                     ; +4
        sta PPUADDR                             ; +4
        jmp [nmi_dl_addr]                       ; +5
        ; 30 cycles per transfer + 8 per byte (PPUCTRL = +1 increment, set by the NMI)

ProcessDrawList_EndOfList:
        ldx *nmi_dl_sp                          ; +3
        txs                                     ; +2
        lda #0                                  ; +2
        sta *_sb_buf_ready                      ; +3
        rts                                     ; +6

; Drain the transfer buffer at $0100 by pulling it through the stack pointer.
; Called from the NMI only, with the buffer unlocked (valid bit 7 set).
.nmi_draw_list::
        lda #>ProcessDrawList_UnrolledCopyLoop  ; +2
        sta *nmi_dl_addr+1                      ; +3
        tsx                                     ; +2
        stx *nmi_dl_sp                          ; +3
        ldx #0xFF                               ; +2
        txs                                     ; +2
        jmp ProcessDrawList_DoOneTransfer       ; +3

        ;; ---- palette shadow defaults (black backdrop: no white flash at boot)
__crt0_setPalette:
        lda #0x0F
        sta __crt0_paletteShadow
        ldx #0x18
1$:
        lda #0x30
        sta __crt0_paletteShadow,x
        dex
        lda #0x10
        sta __crt0_paletteShadow,x
        dex
        lda #0x00
        sta __crt0_paletteShadow,x
        dex
        bne 1$
        rts

;
; PPU warm-up wait (reset only).  Keep the loop inside one page (Dendy note in
; the GBDK original).
;
.macro CRT0_WAIT_PPU ?.loop
.loop:
        lda PPUSTATUS
        bpl .loop
.endm

; Detect system: A = 0 NTSC, 1 PAL, 2 Dendy (cycles to the next vblank flag)
.macro CRT0_WAIT_PPU_AND_DETECT_SYSTEM ?.loop, ?.end_of_loop
        ldx #0
        ldy #0
.loop:
        bit PPUSTATUS
        bmi .end_of_loop
        inx
        bne .loop
        iny
        bne .loop
.end_of_loop:
        tya
        sec
        sbc #10
.endm

.macro CRT0_CLEAR_RAM
        ldx #0x00
        txa
__crt0_clearRAM_loop:
        sta 0x0000,x
        sta 0x0100,x
        sta 0x0200,x
        sta 0x0300,x
        sta 0x0400,x
        sta 0x0500,x
        sta 0x0600,x
        sta 0x0700,x
        inx
        bne __crt0_clearRAM_loop
.endm

__crt0_clearVRAM:
        lda #0x00
        sta PPUADDR
        sta PPUADDR
        ldy #64
        ldx #0
__crt0_clearVRAM_loop:
        sta PPUDATA
        dex
        bne __crt0_clearVRAM_loop
        dey
        bne __crt0_clearVRAM_loop
        rts

;
; Frame wait: returns after the next NMI.  Main never polls $2002 for vblank
; (a read on the flag-set cycle can swallow the NMI).
;
_frame_wait::
        lda *_sys_time
1$:
        cmp *_sys_time
        beq 1$
_frame_wait_exit::              ; probe hook: window A starts here
        rts

;
; GBDK compatibility: vsync()/wait_vbl_done() = flush the attribute shadow, then
; wait for the next NMI.  The game loop uses frame_wait() directly.
;
.wait_vbl_done::
_wait_vbl_done::
_vsync::
        jsr _flush_shadow_attributes
        jmp _frame_wait

;
; display_off(): let one NMI drain the transfer buffer with the display on, then
; set the "off" bit; the next NMI blanks PPUMASK and from then on leaves the PPU
; alone, so the library writes VRAM directly.  shadow_PPUMASK is not changed.
;
.display_off::
_display_off::
        bit *__oam_valid_display_on
        bvs 1$
        jsr _frame_wait
        lda *__oam_valid_display_on
        ora #DISPLAY_OFF_MASK
        sta *__oam_valid_display_on
        jsr _frame_wait
1$:
        rts

;
; display_on(): clear the "off" bit; the next NMI restores palette, scroll,
; PPUCTRL and PPUMASK from the shadows.
;
.display_on::
_display_on::
        bit *__oam_valid_display_on
        bvc 1$
        lda *__oam_valid_display_on
        and #~DISPLAY_OFF_MASK
        sta *__oam_valid_display_on
1$:
        rts

__crt0_RESET:
        sei
        cld
        ldx #0xff
        txs
        ; Select switchable bank 0 (write a ROM byte equal to the value: no bus conflict)
__crt0_RESET_bankSwitchValue:
        lda #0x00
        sta __crt0_RESET_bankSwitchValue+1
        ; NMI and rendering off, APU IRQs off
        sta PPUCTRL
        sta PPUMASK
        sta 0x4010              ; DMC IRQ off
        lda #0x40
        sta 0x4017              ; APU frame IRQ off
        CRT0_CLEAR_RAM
        ; PPU warm-up / system detect
        bit PPUSTATUS
        CRT0_WAIT_PPU
        CRT0_WAIT_PPU_AND_DETECT_SYSTEM
        clc
        ror
        ror
        ror
        sta *__SYSTEM
        jsr __crt0_clearVRAM
        ; Hide all sprites in shadow OAM and copy it once
        ldx #0
        txa
        jsr _hide_sprites_range
        stx OAMADDR
        lda #>_shadow_OAM
        sta OAMDMA

        ; _XINIT -> _DATA
        lda #<s__XINIT
        sta ___memcpy_PARM_2
        lda #>s__XINIT
        sta ___memcpy_PARM_2+1
        lda #<l__XINIT
        sta ___memcpy_PARM_3
        lda #>l__XINIT
        sta ___memcpy_PARM_3+1
        lda #<s__DATA
        ldx #>s__DATA
        jsr ___memcpy

        lda #0x00
        sta *__current_bank
        jsr __crt0_setPalette
        lda #VRAM_DELAY_CYCLES_X8
        sta *__vram_transfer_buffer_num_cycles_x8
        lda #0
        sta *__vram_transfer_buffer_pos_w
        lda #>_shadow_OAM
        sta *__shadow_OAM_base
        lda #(PPUMASK_SHOW_BG | PPUMASK_SHOW_SPR | PPUMASK_SHOW_BG_LC | PPUMASK_SHOW_SPR_LC)
        sta *_shadow_PPUMASK
        lda #OAM_VALID_MASK     ; display "on" (bit 6 clear); bit 7 unused by our NMI
        sta *__oam_valid_display_on
        ; NMI on, sprites from pattern table $1000
        lda #(PPUCTRL_NMI | PPUCTRL_SPR_CHR)
        sta *_shadow_PPUCTRL
        sta PPUCTRL
        jsr _main
__crt0_waitForever:
        jmp __crt0_waitForever

; Interrupt / RESET vector table
        .area VECTORS (ABS)
        .org 0xfffa
        .dw _nmi_handler
        .dw __crt0_RESET
        .dw _irq_handler
