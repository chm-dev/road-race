;
; nmi.s - Road Race NES NMI (vblank) handler, Stage 2 decision 3a.
;
; Runs EVERY frame, independent of what the main loop is doing (main may be in
; the middle of game logic; it never has to sit in vsync()):
;   1. OAM DMA from page __shadow_OAM_base (0 = skip)            ~514 cycles
;   2. palette shadow -> $3F00 (32 bytes)
;   3a. dashboard / message CHR stripes (dash.s _ds_drain, at most 12 per NMI)
;   3. VRAM transfer buffer drain, unless main holds the buffer lock
;   4. scroll, PPUCTRL (NMI forced on), PPUMASK last, from main's shadows
;   5. sys_time += 1 (the frame flag frame_wait() waits on)
; With the display off (__oam_valid_display_on bit 6) it only blanks PPUMASK and
; ticks sys_time: main is then writing the PPU directly and must not be disturbed.
;
; Pure asm, no C callees, no banked calls; the only zero page it writes besides
; the runtime variables is nmi_dl_addr/nmi_dl_sp (crt0.s).
;
        .module nmi
        .include    "global.s"

        .globl  .nmi_draw_list, _ds_drain, _sky_copy, _sky_jobs, _rd_mask_top
        .globl  __vram_transfer_buffer_valid, __vram_transfer_buffer_num_cycles_x8

SKY_UNITS = 8                           ; stripes + 8-byte skyline chunks per NMI while a set uploads.  Host
                                        ; enumeration (every set x 8-byte position x 0-6 stripes, nmi_worst.py,
                                        ; Stage 5 step 1): 9 -> worst NMI 2,307 cycles, 183 of 34,622 cases past
                                        ; line 260 (also on the Stage 4 ROM); 8 -> worst 2,205, none past line 260.
                                        ; (11 ran the NMI past the pre-render line in Mesen, Stage 4)
SKY_MIN   = 3                           ; skyline chunks guaranteed per NMI (24 bytes)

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
        jmp nmi_display_off             ; (out of branch range)
0$:
        ; 1. OAM DMA every frame
        lda *__shadow_OAM_base
        beq 1$
        ldx #0
        stx OAMADDR
        sta OAMDMA
1$:
        ; 2. palette (reading PPUSTATUS clears the vblank flag and the w toggle;
        ;    PPUCTRL with NMI off so re-enabling it below cannot retrigger)
        lda PPUSTATUS
        lda #PPUCTRL_SPR_CHR
        sta PPUCTRL
        WRITE_PALETTE_SHADOW

        ; 3a. dashboard / message CHR stripes (dash.s queue): at most 12, the rest next NMI; while a skyline / mesa
        ;     set uploads (D20) at most SKY_UNITS - SKY_MIN, so the upload gets >= SKY_MIN x 8 bytes per vblank
        lda _sky_jobs
        beq 4$
        lda #SKY_UNITS - SKY_MIN
        jsr _ds_drain
        ; 3b. set upload (sky_up.s): the units the stripes left + SKY_MIN, 8 bytes each (maps its PRG bank and
        ;     maps bank 0 back)
        clc
        adc #SKY_MIN
        jsr _sky_copy
        jmp 5$
4$:     lda #12
        jsr _ds_drain
5$:
        ; 3. transfer buffer (bit 7 clear = locked by main or empty)
        bit *__vram_transfer_buffer_valid
        bpl 2$
        jsr .nmi_draw_list
        lda #VRAM_DELAY_CYCLES_X8
        sta *__vram_transfer_buffer_num_cycles_x8
2$:
        ; 4. scroll and control registers (PPUMASK last)
        lda *_bkg_scroll_x
        sta PPUSCROLL
        lda *_bkg_scroll_y
        sta PPUSCROLL
        lda *_shadow_PPUCTRL
        ora #PPUCTRL_NMI
        sta PPUCTRL
        lda *_rd_mask_top               ; D30: PPUMASK + night emphasis (road_live.s rd_night_mask);
        sta PPUMASK                     ; the dashboard write at line 178 uses the plain _shadow_PPUMASK
        jmp nmi_tick

nmi_display_off:
        lda #0
        sta PPUMASK

nmi_tick:
        ; 5. frame flag
        inc *_sys_time
        bne 3$
        inc *_sys_time+1
3$:
_nmi_exit::                     ; probe hook: NMI cost = vector -> here
        pla
        tay
        pla
        tax
        pla
        rti

_irq_handler::
        rti
