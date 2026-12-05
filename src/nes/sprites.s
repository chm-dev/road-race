;
; sprites.s - Stage 5 step 3 milestone 1 (docs/STAGE5_OAM_DESIGN.md sections 1.4, 6; user decision 2026-12-05: CHR
; option 1): CHR-RAM bank 1 for the road band, per-leg sprite set upload, player car wheels ($B508) and the player
; car OAM entries (D32: one frame late, both parities).  Fixed bank (_FIXHI).
;
;   _pc_wheels        $B508-$B553 carried over (wheel step $7A, P0 line-172 byte, the Y used at $B541), every logic
;                     frame after road_markings / roadside (road_live.s rdf_end), as on the Atari
;   _oam_after_kernel window B start (src/main.c, right after rd_kernel): the last logic was odd -> car build
;   _oam_after_wait   window A after rd_wait: the last logic was even -> car build (the even-frame patch)
;   _oam_car          OAM entries 4-6 = player car (8x16, double width = 24 px = 3 sprites, tiles from the set's
;                     fixed slots, gen/spr_tab.s), sprite palette 2 (P0 colour, P1 $86)
;   _spr_upload       per-leg set (gen/spr_data.s, bank 4) -> CHR-RAM bank 1 $1000 pairs; display off only
;   _chr_bank1 / _chr_bank0   boot (road.c, display off): select the CHR bank for direct PPU writes
;
; Mapper 30: one register; value = PRG bank (bits 0-4) | CHR bank << 5, written through .identity (crt0.s).  The
; main thread runs with PRG bank 0; every routine here that maps another value maps $00 back before it returns.
; CHR_BAND_BANK (build.ps1 -ChrBank, chr_cfg.inc): 0 = the pre-step-3 ROM (no bank 1, no car sprite).
;
        .module sprites
        .include    "global.s"
        .include    "chr_cfg.inc"

        .globl  _pc_wheels, _oam_after_kernel, _oam_after_wait, _oam_car, _spr_upload, _chr_bank1, _chr_bank0
        .globl  _pc_wy, _pc_r172, _oc_f, _oc_x, _oc_hide
        .globl  .identity, __crt0_paletteShadow, _rd_a2n, _rd_pad, _rd_porta, _rd_test_ctl
        .globl  _spr_car_t, _spr_car_a, _spr_class, _spr_set_lo, _spr_set_hi, _spr_set_n, _spr_pairs
        .globl  g_5C, g_5F, g_69, g_1F, g_02, g_3F, g_42, g_2F, g_30, g_32

_spr_chr_band == CHR_BAND_BANK       ; tests: which build (.noi)
OAM        = 0x0200
CAR_SLOT   = 4                          ; OAM entries 4-6 (0 hit, 1-3 dash.s)
CAR_OAMY   = 170 - 8                    ; beam 170 = NES line 163 (beam - 7); OAM Y + 1 = first line
CAR_PAL    = 2                          ; sprite palette 2 ($3F19-$3F1B = shadow +19..+21)
CAR_DAY_00 = 0x2D                       ; day P0 colour Atari $00 -> the darkest grey of the D27 ladder (user 2026-12-05:
                                        ; black only at night); night P0 $02 and P1 $86 go through _rd_a2n
SPR_BANK   = 4                          ; PRG bank of gen/spr_data.s
WHEEL_TAB  = 0x9626                     ; (Atari) lo bytes of the 3-row wheel patterns $947B/$947F/$9483

        .area _ZP
sp_src:         .ds 2                   ; upload: pool tile pointer (bank 4)
sp_set:         .ds 2                   ; upload: set list pointer

        .area _BSS
_pc_wy::        .ds 1                   ; Y used at $B541 (wheel pattern 0-2)
_pc_r172::      .ds 1                   ; P0 line-172 byte: 0 = $3C, 1 = $BD (Atari tab_0CAC, persists)
_oc_f::         .ds 1                   ; tests: car frame of the last build (2 * wy + r172)
_oc_x::         .ds 2                   ; tests: NES x of the left sprite (16 bit) of the last build
_oc_hide::      .ds 1                   ; tests: non-zero = the last build hid the car (test hook)
sp_n:           .ds 1
sp_k:           .ds 1
oc_t:           .ds 2

        .area _FIXHI

; tab_912B: wheel step mask by gear (Atari $912B-$912E)
T912B:  .db     0x07, 0x03, 0x01, 0x00

; =====================================================================================================
; $B508-$B553 player wheels.  TRIG0 = pad A (_rd_pad bit 7 = pressed, the Atari's 0), PORTA = _rd_porta.
_pc_wheels::
        ldy     #0x00                   ; B508
        lda     g_5C                    ; B50A LDA TRIG0 / ORA $5C / BEQ: pressed and no player game -> B51A
        bne     L_B51A                  ;   ($5C != 0: both tests fail -> B51A)
        bit     _rd_pad
        bmi     L_B51A
        lda     _rd_porta               ; B511 PORTA & 2 (stick down = 0) / ORA $5C / BEQ L_B541
        and     #0x02
        beq     L_B541
L_B51A: lda     g_5F                    ; B51A speed
        beq     L_B541
        lda     g_69                    ; B51E skid
        bne     L_B541
        ldx     g_1F                    ; B522 gear
        ldy     *0x7A                   ; B524
        lda     T912B,x
        and     g_02                    ; frame_ctr
        bne     L_B541
        iny                             ; B52D
        cpy     #0x03
        bcc     1$
        ldy     #0x00
1$:     sty     *0x7A                   ; B534
        lda     #0x00                   ; B536 $3C, $BD when Y = 1 -> tab_0CAC (P0 line 172)
        cpy     #0x01
        bne     2$
        lda     #0x01
2$:     sta     _pc_r172
L_B541: sty     _pc_wy                  ; B541 Y -> the wheel rows (P0 lines 180-182)
        rts

; leg start / boot (sub_83B7: P0 lines 170-182 from $8CD9, line 172 = $BD)
pc_init:
        lda     #0x01
        sta     _pc_r172
        lda     #0x00
        sta     _pc_wy
        rts

; =====================================================================================================
; D32 hooks (src/main.c).  g_2F bit 7 set = the logic that just ran was odd.
_oam_after_kernel::
        bit     g_2F
        bmi     _oam_car
        rts

_oam_after_wait::
        bit     g_2F
        bpl     _oam_car
        rts

; ---- player car: 3 x 8x16 at OAM Y CAR_OAMY, x = D15 x_nes($3F) + 8 i, tiles / flips by frame
_oam_car::
.if CHR_BAND_BANK
        lda     _rd_test_ctl            ; tests: bit 2 = no car sprite (band / dashboard pixel checks)
        and     #0x04
        sta     _oc_hide
        beq     0$
        lda     #0xF0
        sta     OAM+4*CAR_SLOT
        sta     OAM+4*CAR_SLOT+4
        sta     OAM+4*CAR_SLOT+8
        rts
0$:     ; palette 2: P0 = COLPM0 (0 day, 2 night: $42 = 0), P1 = $86
        lda     g_42
        bne     1$
        lda     _rd_a2n+(0x02>>1)
        jmp     2$
1$:     lda     #CAR_DAY_00
2$:     sta     __crt0_paletteShadow+19
        lda     _rd_a2n+(0x86>>1)
        sta     __crt0_paletteShadow+20
        sta     __crt0_paletteShadow+21
        ; frame f = 2 * wy + r172 -> table index 3 f
        lda     _pc_wy
        asl     a
        ora     _pc_r172
        sta     _oc_f
        sta     *oc_t
        asl     a
        adc     *oc_t                   ; (C clear: f <= 5)
        tay
        ; x = d + (d >> 1) + 2, d = $3F - $2C (16 bit, signed): D15
        lda     g_3F
        sec
        sbc     #0x2C
        sta     *oc_t
        lda     #0x00
        sbc     #0x00
        sta     *oc_t+1                 ; d
        cmp     #0x80                   ; C = sign
        ror     a
        tax                             ; hi of d >> 1
        lda     *oc_t
        ror     a                       ; lo of d >> 1
        clc
        adc     *oc_t
        sta     *oc_t
        txa
        adc     *oc_t+1
        sta     *oc_t+1
        lda     *oc_t
        clc
        adc     #0x02
        sta     *oc_t
        sta     _oc_x
        bcc     3$
        inc     *oc_t+1
3$:     lda     *oc_t+1
        sta     _oc_x+1
        ldx     #4*CAR_SLOT
4$:     lda     *oc_t+1
        bne     5$                      ; off screen (x < 0 or > 255): hidden
        lda     #CAR_OAMY
        sta     OAM,x
        lda     _spr_car_t,y
        sta     OAM+1,x
        lda     _spr_car_a,y
        ora     #CAR_PAL
        sta     OAM+2,x
        lda     *oc_t
        sta     OAM+3,x
        jmp     6$
5$:     lda     #0xF0
        sta     OAM,x
6$:     lda     *oc_t                   ; next column: x + 8
        clc
        adc     #8
        sta     *oc_t
        bcc     7$
        inc     *oc_t+1
7$:     iny
        inx
        inx
        inx
        inx
        cpx     #4*CAR_SLOT+12
        bne     4$
.endif
        rts

; =====================================================================================================
; boot (road.c, display off): CHR bank for direct PPU writes (PRG bank 0 stays mapped)
_chr_bank1::
        lda     #0x20
        sta     .identity+0x20
        rts
_chr_bank0::
        lda     #0x00
        sta     .identity
        rts

; ---- per-leg sprite set -> CHR-RAM bank 1 $1000 (display off only: boot, leg start).  Set = class($32) * 6 +
;      terrain $30 - 9.  Maps PRG bank 4 + CHR bank 1, maps $00 back.  Also resets the wheel state (sub_83B7).
_spr_upload::
        jsr     pc_init
.if CHR_BAND_BANK
        ldx     g_32
        cpx     #8
        bcc     0$
        ldx     #0
0$:     lda     g_30
        sec
        sbc     #0x09
        cmp     #6
        bcc     1$
        lda     #0                      ; (unknown terrain: the $09 set)
1$:     clc
        adc     _spr_class,x
        tay                             ; set index
        lda     #(SPR_BANK | 0x20)
        sta     .identity+(SPR_BANK | 0x20)
        lda     _spr_set_lo,y
        sta     *sp_set
        lda     _spr_set_hi,y
        sta     *sp_set+1
        lda     _spr_set_n,y
        sta     sp_n
        lda     #0
        sta     sp_k
2$:     ldy     #0                      ; pool tile address
        lda     [*sp_set],y
        sta     *sp_src
        iny
        lda     [*sp_set],y
        sta     *sp_src+1
        lda     *sp_set
        clc
        adc     #2
        sta     *sp_set
        bcc     3$
        inc     *sp_set+1
3$:     ldx     sp_k                    ; PPU $1000 + 32 * pair
        lda     _spr_pairs,x
        lsr     a
        lsr     a
        lsr     a
        ora     #0x10
        sta     PPUADDR
        lda     _spr_pairs,x
        asl     a
        asl     a
        asl     a
        asl     a
        asl     a
        sta     PPUADDR
        ldy     #0
4$:     lda     [*sp_src],y
        sta     PPUDATA
        iny
        cpy     #32
        bne     4$
        inc     sp_k
        lda     sp_k
        cmp     sp_n
        bne     2$
        lda     #0x00
        sta     .identity               ; PRG 0, CHR 0
.endif
        rts
