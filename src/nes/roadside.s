;
; roadside.s - Stage 5 step 3 milestone 2b: the roadside object, PRG bank 5 (area _CODE_5, shared with the generated tables
; gen/spr_rs.s).  Spec: docs/STAGE5_M2B_FORMAT.md; the byte-exact reference is tools/nes_oam_ref.py (Builder.rs_place /
; roadside), checked by tools/host_oam_build.py --rs build.  Entered ONLY through the _FIXHI trampolines below, which set
; __current_bank = 5 before they map the bank.  Rules for code here: fixed bank code / data and bank 5 only (never banks
; 0 / 4), no store outside OAM 31-36 and the symbols below.
;
;   _rs_place      $B30F-$B3C8 without the missile copy, inside the EVEN logic (road_live.s, after _tr_roadside); both
;                  -ChrBank builds.  In: $5D $2C $6B $30 $21 $7B (+ the road pair positions $7B,Y) $9F58.
;                  Out: $2D (x), $2E (approach), _rs_dst (missile line of the shape's row 0; 0 = nothing / hidden)
;   _oam_roadside  window A after an even logic: OAM 31-33 from _rs_dst $2D $2E $21 $30 $32 (34-36 stay hidden); sprite
;                  palette 1 (the odd pass makes the roadside colour its first demand), attr bit 5 = 0: in front (D38)
;
        .module roadside
        .include    "chr_cfg.inc"

        .globl  _rs_place, _oam_roadside, _rs_place_call
.if CHR_BAND_BANK
        .globl  _oam_roadside_call
.endif
        .globl  .identity, __current_bank, _T1400
        .globl  g_21, g_2C, g_30, g_32, g_5D, g_6B, g_9F58
        .globl  _rs_idx0, _rs_idx1, _rs_idx2, _rs_a, _rs_f, _rs_t0, _rs_t1, _rs_t2, _rs_hg, _rs_xn_lo, _rs_xn_hi

OAM     = 0x0200
RS_OAM  = OAM + 4 * 31                  ; entries 31-36
HIDEY   = 0xF0
RS_PAL  = 1                             ; first demand of every odd pass
RS_BANK = 5
ROW_TAB = 0x5C                          ; _T1400 + $5C = Atari tab_145C

        .area   _BSS
g_2D::          .ds 1                   ; Atari $2D: roadside x (HPOSM3), 0 = off
g_2E::          .ds 1                   ; Atari $2E: approach 0-6
_rs_dst::       .ds 1                   ; missile line of the shape's row 0; 0 = nothing placed / hidden
orb_row::       .ds 1                   ; placement: row / builder: record number
orb_push::      .ds 1                   ; placement: (row >> 2) EOR $1F
orb_y::         .ds 1                   ; builder: OAM Y
orb_n::         .ds 1                   ; builder: sprites left
orb_f::         .ds 1                   ; builder: _rs_f of the record
orb_a::         .ds 1                   ; builder: _rs_a of the record
orb_xl::        .ds 1                   ; builder: x16 of the next sprite
orb_xh::        .ds 1

        .area   _CODE_5

; =====================================================================================================
; placement ($B30F-$B3C8).  Called inside the even logic.
_rs_place::
        lda     g_5D                    ; tune frames: nothing runs
        beq     0$
        rts
0$:     lda     g_2C                    ; row = tab_145C[(($2C >> 1) & $78) | ($6B & 7)]
        lsr     a
        and     #0x78
        sta     orb_row
        lda     g_6B
        and     #0x07
        ora     orb_row
        tax
        lda     _T1400+ROW_TAB,x
        ldx     g_30
        cpx     #0x0E
        bne     1$
        cmp     #0x54                   ; fog: far rows hidden
        bcc     1$
        lda     #0
        sta     g_2D
        sta     _rs_dst
        lda     #6
        sta     g_2E
        rts
1$:     cmp     #0                      ; row 0: all three unchanged (the old object stays)
        beq     9$
        sta     orb_row
        lda     #0xB4
        sec
        sbc     orb_row
        sta     _rs_dst
        lda     orb_row
        lsr     a
        lsr     a
        sta     orb_push                ; row >> 2
        lsr     a
        lsr     a
        sta     g_2E                    ; row >> 4
        lda     orb_row
        and     #0xFE
        tay
        lda     g_21
        bne     2$
        tya                             ; $B379: ((Y >> 1) EOR $3F) + $19 (no carry) + $7B,Y
        lsr     a
        eor     #0x3F
        clc
        adc     #0x19
        adc     0x007B,y
        jmp     4$
2$:     bit     *0x7B                   ; obj_side
        bpl     3$
        lda     orb_push                ; $B366
        eor     #0x1F
        sta     orb_push
        lda     #0x60
        sec
        sbc     orb_row
        clc
        adc     #0x30                   ; this carry is discarded
        clc
        adc     orb_push                ; this one goes into the next add
        adc     0x007B,y                ; $B373
        jmp     4$
3$:     lda     orb_push                ; $B35D: push + 4 + $7B,Y
        clc
        adc     #4
        clc
        adc     0x007B,y
4$:     sta     g_2D
        ldx     g_2E                    ; $B3C0: double width (approach 0-1, sizem != 0): x - 4
        cpx     #2
        bcs     9$
        ldx     g_9F58
        beq     9$
        sec
        sbc     #4
        sta     g_2D
9$:     rts

; =====================================================================================================
; builder: OAM 31-36
_oam_roadside::
        lda     #HIDEY
        sta     RS_OAM
        sta     RS_OAM+4
        sta     RS_OAM+8
        sta     RS_OAM+12
        sta     RS_OAM+16
        sta     RS_OAM+20
        lda     _rs_dst
        beq     1$
        lda     g_2D
        beq     1$
        lda     g_2E
        cmp     #7
        bcs     1$
        lda     g_21
        cmp     #9
        bcs     1$
        cmp     #3
        bcc     2$
        lda     g_30                    ; types 3-8 belong to one terrain set: skip a stale object of another one
        sec
        sbc     #0x06
        cmp     g_21
        beq     2$
1$:     rts
2$:     lda     g_21                    ; index = (type * 7 + approach) * 2 + ($2D & 1)
        asl     a
        asl     a
        asl     a
        sec
        sbc     g_21
        clc
        adc     g_2E
        sta     orb_n
        lda     g_2D
        lsr     a                       ; C = parity
        lda     orb_n
        rol     a
        tay
        lda     g_32                    ; class by the hazard group: normal / $9D (6) / $9F (7)
        and     #0x07
        tax
        lda     _rs_hg,x
        cmp     #6
        beq     3$
        cmp     #7
        beq     4$
        ldx     _rs_idx0,y
        jmp     5$
3$:     ldx     _rs_idx1,y
        jmp     5$
4$:     ldx     _rs_idx2,y
5$:     stx     orb_row                 ; record
        lda     _rs_f,x
        sta     orb_f
        rol     a                       ; n = bits 6-7
        rol     a
        rol     a
        and     #0x03
        beq     1$
        sta     orb_n
        lda     _rs_a,x
        sta     orb_a
        and     #0x0F                   ; Y = rs_dst - 8 + t0
        clc
        adc     _rs_dst
        sec
        sbc     #8
        cmp     #177
        bcs     1$
        sta     orb_y
        lda     g_2D                    ; snapped shapes: clock & $FE
        bit     orb_a
        bpl     6$
        and     #0xFE
6$:     tay
        lda     orb_a                   ; x16 = xn[h] + x0
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        and     #0x07
        clc
        adc     _rs_xn_lo,y
        sta     orb_xl
        lda     _rs_xn_hi,y
        adc     #0
        sta     orb_xh
        ; sprite 0
        bne     7$
        lda     orb_y
        sta     RS_OAM
        lda     _rs_t0,x
        sta     RS_OAM+1
        lda     orb_f                   ; flip = bits 0-1 -> attr bits 6-7
        lsr     a
        ror     a
        ror     a
        and     #0xC0
        ora     #RS_PAL
        sta     RS_OAM+2
        lda     orb_xl
        sta     RS_OAM+3
7$:     dec     orb_n
        beq     12$
        lda     orb_xl
        clc
        adc     #8
        sta     orb_xl
        bcc     8$
        inc     orb_xh
8$:     lda     orb_xh                  ; sprite 1
        bne     10$
        ldx     orb_row
        lda     orb_y
        sta     RS_OAM+4
        lda     _rs_t1,x
        sta     RS_OAM+5
        lda     orb_f                   ; bits 2-3
        asl     a
        asl     a
        asl     a
        asl     a
        and     #0xC0
        ora     #RS_PAL
        sta     RS_OAM+6
        lda     orb_xl
        sta     RS_OAM+7
10$:    dec     orb_n
        beq     12$
        lda     orb_xl
        clc
        adc     #8
        sta     orb_xl
        bcc     11$
        inc     orb_xh
11$:    lda     orb_xh                  ; sprite 2
        bne     12$
        ldx     orb_row
        lda     orb_y
        sta     RS_OAM+8
        lda     _rs_t2,x
        sta     RS_OAM+9
        lda     orb_f                   ; bits 4-5
        asl     a
        asl     a
        and     #0xC0
        ora     #RS_PAL
        sta     RS_OAM+10
        lda     orb_xl
        sta     RS_OAM+11
12$:    rts

; =====================================================================================================
; trampolines (fixed bank).  __current_bank is written BEFORE every map: an NMI skyline upload (_sky_copy) maps it back.
        .area   _FIXHI

_rs_place_call::
        lda     #RS_BANK
        sta     *__current_bank
        tax
        sta     .identity,x
        jsr     _rs_place
        lda     #0x00
        sta     *__current_bank
        sta     .identity
        rts

.if CHR_BAND_BANK
_oam_roadside_call::
        lda     #RS_BANK
        sta     *__current_bank
        tax
        sta     .identity,x
        jsr     _oam_roadside
        lda     #0x00
        sta     *__current_bank
        sta     .identity
        rts
.endif
