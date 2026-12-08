;
; sprites.s - Stage 5 step 3 milestone 1 (docs/STAGE5_OAM_DESIGN.md sections 1.4, 6; user decision 2026-12-05: CHR
; option 1): CHR-RAM bank 1 for the road band, per-leg sprite set upload, player car wheels ($B508) and the player
; car OAM entries (D32: one frame late, both parities).  Fixed bank (_FIXHI).
;
;   _pc_wheels        $B508-$B553 carried over (wheel step $7A, P0 line-172 byte, the Y used at $B541), every logic
;                     frame after road_markings / roadside (road_live.s rdf_end), as on the Atari
;   _oam_after_kernel window B start (src/main.c, right after rd_kernel): the last logic was odd -> traffic + sprite palettes (bank 4,
;                     oam_traffic.s, through the _oam_traffic_call trampoline)
;   _oam_after_wait   window A after rd_wait, both parities: clouds (bank 4, _oam_even_call) + the player car (M2: the car moved here from
;                     window B so that the even logic's palette write keeps its deadline); M2b: after an even logic also the
;                     roadside (bank 5, roadside.s _oam_roadside_call)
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

        .globl  g_30
        .globl  _pc_wheels, _oam_after_kernel, _oam_after_wait, _oam_car, _spr_upload, _chr_bank1, _chr_bank0
        .globl  _pc_wy, _pc_r172, _oc_f, _oc_x, _oc_hide
.if CHR_BAND_BANK
        .globl  _oam_nocar_mask, _oam_traffic_call, _oam_even_call, _oam_traffic, _oam_even, __current_bank, _spr_cloud_pal, sob_k2
        .globl  _oam_roadside_call, _rs_dst
.endif
        .globl  .identity, __crt0_paletteShadow, _rd_a2n, _rd_pad, _rd_porta, _rd_test_ctl
        .globl  _spr_car_t, _spr_car_a, _spr_class, _spr_set_lo, _spr_set_hi, _spr_set_n, _spr_pairs
        .globl  g_5C, g_5F, g_69, g_1F, g_02, g_3F, g_42, g_2F, g_30, g_32

_spr_chr_band == CHR_BAND_BANK       ; tests: which build (.noi)
OAM        = 0x0200
CAR_SLOT   = 4                          ; OAM entries 4-6 (0 hit, 1-3 dash.s)
DUMMY_SLOT = 7                          ; OAM entries 7-14: 8 clip dummies (design 6.7.3), written once
DUMMIES    = 8
DUMMY_Y    = 179                        ; OAM Y 179 = lines 180-195 (the band's sprite rows past line 177)
DUMMY_TILE = 1                          ; pair 0 of bank 1 $1000 (reserved blank pair, spr_gen.json), OAM tile 2 * pair + 1
BAND_FIRST = DUMMY_SLOT+DUMMIES         ; first entry of the builder regions (traffic, roadside, clouds): 15-63
HIDE_Y     = 0xF0
OAM_BANK   = 4                          ; PRG bank of the sprite builders (_CODE_4: gen/spr_data.s + oam_traffic.s)
CAR_OAMY   = 170 - 8                    ; beam 170 = NES line 163 (beam - 7); OAM Y + 1 = first line
CAR_PAL    = 2                          ; sprite palette 2 ($3F19-$3F1B = shadow +19..+21)
CAR_DAY_00 = 0x2D                       ; day P0 colour Atari $00 -> the darkest grey of the D27 ladder (user 2026-12-05:
                                        ; black only at night); night P0 $02 and P1 $86 go through _rd_a2n
SPR_BANK   = 4                          ; PRG bank of gen/spr_data.s
WHEEL_TAB  = 0x9626                     ; (Atari) lo bytes of the 3-row wheel patterns $947B/$947F/$9483

        .area _ZP
sp_src:         .ds 2                   ; upload: pool tile pointer (bank 4)
sp_set:         .ds 2                   ; upload: set list pointer
oc_t::           .ds 2                   ; _oam_car temp (MUST be _ZP: used as *oc_t; in _BSS the assembler truncated
                                        ; it to $A0:$A1 = the road geometry sum, 2026-12-06 road-drift blocker)

        .area _BSS
_pc_wy::        .ds 1                   ; Y used at $B541 (wheel pattern 0-2)
_pc_r172::      .ds 1                   ; P0 line-172 byte: 0 = $3C, 1 = $BD (Atari tab_0CAC, persists)
_oc_f::         .ds 1                   ; tests: car frame of the last build (2 * wy + r172)
_oc_x::         .ds 2                   ; tests: NES x of the left sprite (16 bit) of the last build
_oc_hide::      .ds 1                   ; tests: non-zero = the last build hid the car (test hook)
sp_n:           .ds 1
sp_k:           .ds 1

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
        bmi     1$
        rts
1$:
.if CHR_BAND_BANK
        jsr     _oam_traffic_call       ; window B (odd logic just ended): traffic + the builder's palettes ONLY.  The even
        jmp     _oam_test_mask          ; logic's palette write (deadline: the NMI) follows, so nothing else runs here
.else
        rts
.endif

; window A, after rd_wait, BOTH parities (the logic that just ended is in the same display frame as the next kernel / DMA):
; clouds (from $30 / $31, palette 1), the player car (M1; its wheels ran inside the logic) and, after an EVEN logic, the
; roadside object (M2b, bank 5; placed by that logic).  The odd logic ends by line 11-22
; (design worst 45): ~1.1k cycles here still end before the hit on line 59.
_oam_after_wait::
.if CHR_BAND_BANK
        jsr     _oam_even_call
        jsr     _oam_car
        bit     g_2F
        bmi     1$
        jsr     _oam_roadside_call
1$:     jmp     _oam_test_mask
.else
        rts
.endif
.if CHR_BAND_BANK
; ---- tests: rd_test_ctl bit 2 = "no sprites" (band / dashboard pixel checks).  The build runs in full (D39 lesson:
;      skipping the car code hid the road-drift bug), then the band's entries are forced to Y $F0.
_oam_test_mask:
        lda     _rd_test_ctl
        and     #0x04
        sta     _oc_hide
        bne     _oam_nocar_mask
        rts

; ---- shared by every build region: hide OAM entries 4-6 (car) and 15-63 (traffic, roadside, clouds).  Entries 7-14
;      are the clip dummies (written once, transparent: they never show), they stay.
_oam_nocar_mask::
        lda     #0xF0
        sta     OAM+4*CAR_SLOT
        sta     OAM+4*CAR_SLOT+4
        sta     OAM+4*CAR_SLOT+8
        ldx     #4*BAND_FIRST
1$:     sta     OAM,x
        inx
        inx
        inx
        inx
        bne     1$
        rts

; ---- bank 4 trampoline: map PRG bank 4 (CHR bank 0: the main thread is outside the band), run _oam_traffic, map
;      bank 0 back.  __current_bank is written BEFORE every map so an NMI skyline upload (_sky_copy ends with
;      .identity[__current_bank]) restores the bank main is in or is about to map.
_oam_traffic_call::
        lda     #OAM_BANK
        sta     *__current_bank
        tax
        sta     .identity,x
        jsr     _oam_traffic
        lda     #0x00
        sta     *__current_bank
        sta     .identity
        rts

_oam_even_call::                         ; same, clouds only (even logic, window A)
        lda     #OAM_BANK
        sta     *__current_bank
        tax
        sta     .identity,x
        jsr     _oam_even
        lda     #0x00
        sta     *__current_bank
        sta     .identity
        rts

; ---- clip dummies (design 6.7.3): OAM entries 7-14 = 8 blank 8x16 sprites at OAM Y 179 (lines 180-195), behind the
;      BG, tile pair 0 (a reserved blank pair of bank 1 $1000).  They fill the 8 sprites per line budget below the
;      band, so a band sprite running past line 177 cannot show there.  Written once (boot, leg start; display off).
_oam_dummies_init::
        lda     #1                      ; the horizon objects' palette until the first odd pass hands one over (always 1)
        sta     _spr_cloud_pal
        lda     #0xFF                   ; invalidate the builder's setup cache (oam_traffic.s)
        sta     sob_k2
        lda     #0x00                   ; no roadside shape (sub_8000 clears the missile page; $2D / $2E stay)
        sta     _rs_dst
        ldx     #4*DUMMY_SLOT
1$:     lda     #DUMMY_Y
        sta     OAM,x
        lda     #DUMMY_TILE
        sta     OAM+1,x
        lda     #0x20
        sta     OAM+2,x
        lda     #0x00
        sta     OAM+3,x
        inx
        inx
        inx
        inx
        cpx     #4*(DUMMY_SLOT+DUMMIES)
        bne     1$
        lda     #HIDE_Y                 ; roadside region 31-36 and the unused 43-63: hidden (34-36 never used)
        ldx     #4*31
2$:     sta     OAM,x
        inx
        inx
        inx
        inx
        cpx     #4*37
        bne     2$
        ldx     #4*43
3$:     sta     OAM,x
        inx
        inx
        inx
        inx
        bne     3$
        rts
.endif

; ---- player car: 3 x 8x16 at OAM Y CAR_OAMY, x = D15 x_nes($3F) + 8 i, tiles / flips by frame
_oam_car::
.if CHR_BAND_BANK
        ; palette 2: P0 = COLPM0 (0 day, 2 night: $42 = 0), P1 = $86.  D42: by day P0 black and P1 one step darker;
        ; the snow night ($42 = 6, $30 = $0D) keeps P0 = CAR_DAY_00 and the plain P1
        ldx     _rd_a2n+(0x86>>1)
        lda     g_42
        beq     72$
        cmp     #6
        bne     71$
        lda     g_30
        cmp     #0x0D
        bne     71$
        lda     #CAR_DAY_00
        bne     73$
71$:     txa
        sec
        sbc     #0x10
        tax
72$:     lda     _rd_a2n+(0x02>>1)
73$:     sta     __crt0_paletteShadow+19
        stx     __crt0_paletteShadow+20
        stx     __crt0_paletteShadow+21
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
        jsr     _oam_dummies_init       ; (entries 7-14 never rewritten by a builder)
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
