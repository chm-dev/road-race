;
; xa.s - hand-written 6502 versions of the Stage 4 extras (tests/spike_extras/, NOT the game).
; Reference = the C in xc.c (same inputs, outputs compared every frame by main_x.c).
;
;   _oam_a   objects -> shadow OAM (8x16, D15 x rule, slot rotation, hide the rest)
;   _coll_a  Atari collisions in software: P1 vs P2|P3 (traffic), M0/M3 vs P0 (roadside object)
;   _dash_a  dashboard stripes -> transfer buffer $0100 (format of src/nes/crt0.s ProcessDrawList)
;   _zone_a  runtime zone band colours (ZoneColours rule) -> palette shadow 5/8/11
;   _x_mark  empty probe hook (Lua reads _x_id)
;
        .module xa
        .globl  _oam_a, _coll_a, _dash_a, _zone_a, _dash_commit, _x_mark
        .globl  _ob_n, _ob_x, _ob_y, _ob_w, _ob_h, _ob_t, _ob_a, _oam_start, _oam_used
        .globl  _pl_x, _p0rows, _cb_n, _cb_r0, _cb_T, _cb_dbl, _cb_p2lo, _cb_p2hi, _cb_p3lo, _cb_p3hi
        .globl  _rs_r0, _rs_r1, _rs_plo, _rs_phi, _rs_hm0, _rs_hm3, _rs_dbl, _co_p1, _co_m
        .globl  _dh_tlo, _dh_thi, _dh_speed, _dh_dlo, _dh_dhi, _dh_frac, _dh_rpm, _dh_mph, _dh_parts, _xa_len
        .globl  _zn_end, _zn_col, _zn_ground, _zn_road, _zn_cur, _zn_cand, _zn_age
        .globl  _xd_pm1_hi, _xd_pm1_lo, _xd_exp_hi, _xd_exp_lo, _xd_bit_hi, _xd_bit_lo
        .globl  _xd_needle, _xd_digits, _xd_a2n, _xd_bcd2, _xd_roll, _xd_xn_lo, _xd_xn_hi, _xd_pk1, _xd_pk2, _xd_midx
        .globl  __crt0_paletteShadow, __vram_transfer_buffer_valid

OAM     = 0x0200
BUF     = 0x0100
DIG0    = 0x10
COLON   = 0x1A
NT_TIMER = 0x2368
NT_MPH  = 0x2394
CHR_ODO_HI = 0x1E
CHR_ODO_LO = 0x00
CHR_RPM = 0x1E40
CHR_MPHN = 0x1EA0

        .area _ZP
xa_t0:  .ds 1
xa_t1:  .ds 1
xa_t2:  .ds 1
xa_t3:  .ds 1
xa_xl:  .ds 1
xa_xh:  .ds 1
xa_y0:  .ds 1
xa_yc:  .ds 1
xa_tc:  .ds 1
xa_tt:  .ds 1
xa_at:  .ds 1
xa_cw:  .ds 1
xa_rs:  .ds 1
xa_h:   .ds 1
xa_n:   .ds 1
xa_i:   .ds 1
xa_b:   .ds 1
xa_end: .ds 1
xa_res: .ds 1
xa_w:   .ds 1
xa_ah:  .ds 1
xa_al:  .ds 1
xa_d0:  .ds 1
xa_k:   .ds 1
xa_g:   .ds 1
xa_rd:  .ds 1
xa_c:   .ds 1
xa_v:   .ds 1
xa_wh:  .ds 2
xa_wl:  .ds 2
xa_p2:  .ds 2
xa_p3:  .ds 2
xa_s:   .ds 2
xa_na:  .ds 2

        .area _BSS
_xa_pk::
xa_pk:  .ds 4
xa_ck:  .ds 16

        .area _CODE

_x_mark::
        rts

; =====================================================================================================
; (a) objects -> OAM.  Objects in rotated order (start = oam_start mod n: the flicker/cycling policy),
; slots linear from 1 (slot 0 = sprite-0 hit).  x_nes from the D15 table xd_xn (signed 16 bit).
; Fast path (w = 2 or 3, all columns on screen): one row = 2-3 sprites written with shared loads.
; Slow path (clipped or other widths): per sprite x check.  Then the unused slots are hidden by an
; unrolled store run entered at the first free slot.  Row-major order in both paths.
_oam_a::
        ldx     #4
        lda     _ob_n
        bne     0$
        jmp     oa_hide
0$:     sta     *xa_n                   ; objects left
        lda     _oam_start
1$:     cmp     _ob_n
        bcc     2$
        sbc     _ob_n
        bcs     1$
2$:     sta     *xa_i
oa_obj:
        ldy     *xa_i
        lda     _ob_y,y
        sec
        sbc     #1
        sta     *xa_y0
        lda     _ob_t,y
        sta     *xa_tc
        lda     _ob_a,y
        sta     *xa_at
        lda     _ob_h,y
        sta     *xa_h
        lda     _ob_w,y
        sta     *xa_cw
        asl     a
        sta     *xa_rs                  ; tile step per row = 2w
        lda     _ob_x,y
        tay
        lda     _xd_xn_lo,y
        sta     *xa_xl
        lda     _xd_xn_hi,y
        sta     *xa_xh
        bne     oa_slow
        lda     *xa_cw
        cmp     #3
        bne     3$
        lda     *xa_xl
        cmp     #233                    ; x + 16 <= 248: all 3 columns on screen
        bcs     oa_slow
        jmp     oa_f3
3$:     cmp     #2
        bne     oa_slow
        lda     *xa_xl
        cmp     #241                    ; x + 8 <= 248
        bcs     oa_slow
        jmp     oa_f2

; ---- slow path: per sprite visibility
oa_slow:
oa_srow:
        lda     *xa_xl
        sta     *xa_t0
        lda     *xa_xh
        sta     *xa_t1
        lda     *xa_tc
        sta     *xa_tt
        lda     *xa_cw
        sta     *xa_k
oa_scol:
        lda     *xa_t1
        bne     4$                      ; off screen
        cpx     #0                      ; X wrapped = OAM full
        bne     12$
        jmp     oa_full
12$:
        lda     *xa_y0
        sta     OAM,x
        lda     *xa_tt
        sta     OAM+1,x
        lda     *xa_at
        sta     OAM+2,x
        lda     *xa_t0
        sta     OAM+3,x
        inx
        inx
        inx
        inx
4$:     lda     *xa_t0
        clc
        adc     #8
        sta     *xa_t0
        bcc     5$
        inc     *xa_t1
5$:     inc     *xa_tt
        inc     *xa_tt
        dec     *xa_k
        bne     oa_scol
        lda     *xa_y0
        clc
        adc     #16
        sta     *xa_y0
        lda     *xa_tc
        clc
        adc     *xa_rs
        sta     *xa_tc
        dec     *xa_h
        bne     oa_srow
        jmp     oa_next

; ---- fast path, 3 columns
oa_f3:
        cpx     #(256-12+1)
        bcc     11$
        jmp     oa_full
11$:
        lda     *xa_y0
        sta     OAM,x
        sta     OAM+4,x
        sta     OAM+8,x
        lda     *xa_at
        sta     OAM+2,x
        sta     OAM+6,x
        sta     OAM+10,x
        lda     *xa_tc
        sta     OAM+1,x
        clc
        adc     #2
        sta     OAM+5,x
        clc
        adc     #2
        sta     OAM+9,x
        clc
        adc     #2
        sta     *xa_tc                  ; next row: tile + 2w
        lda     *xa_xl
        sta     OAM+3,x
        clc
        adc     #8
        sta     OAM+7,x
        adc     #8
        sta     OAM+11,x
        txa
        clc
        adc     #12
        tax
        dec     *xa_h
        beq     oa_next
        lda     *xa_y0
        clc
        adc     #16
        sta     *xa_y0
        jmp     oa_f3

; ---- fast path, 2 columns
oa_f2:
        cpx     #(256-8+1)
        bcs     oa_full
        lda     *xa_y0
        sta     OAM,x
        sta     OAM+4,x
        lda     *xa_at
        sta     OAM+2,x
        sta     OAM+6,x
        lda     *xa_tc
        sta     OAM+1,x
        clc
        adc     #2
        sta     OAM+5,x
        clc
        adc     #2
        sta     *xa_tc
        lda     *xa_xl
        sta     OAM+3,x
        clc
        adc     #8
        sta     OAM+7,x
        txa
        clc
        adc     #8
        tax
        dec     *xa_h
        beq     oa_next
        lda     *xa_y0
        clc
        adc     #16
        sta     *xa_y0
        jmp     oa_f2

oa_next:
        txa
        beq     oa_full
        dec     *xa_n
        beq     oa_hide
        inc     *xa_i
        lda     *xa_i
        cmp     _ob_n
        bcc     6$
        lda     #0
        sta     *xa_i
6$:     jmp     oa_obj

oa_full:
        ldx     #0
oa_hide:
        txa                             ; X = 4 * first free slot (0 = full)
        lsr     a
        lsr     a
        sec
        sbc     #1
        sta     _oam_used               ; sprites emitted
        cpx     #0
        beq     7$
        ; entry = oa_hrun + 3 * (slot - 1)
        sta     *xa_t0
        asl     a
        clc
        adc     *xa_t0
        clc
        adc     #<oa_hrun
        sta     *xa_s
        lda     #>oa_hrun
        adc     #0
        sta     *xa_s+1
        lda     #0xF0
        jmp     [xa_s]
7$:     lda     #63
        sta     _oam_used
        rts
oa_hrun:
k = 1
.rept 63
        sta     OAM+4*k
k = k + 1
.endm
        rts

; =====================================================================================================
; (c) collisions.  Traffic: per band covering the player rows, e = pl_x - T in -15..15 selects the
; precomputed window table PM1[e] (player P1 rows seen in the traffic object's 16 clocks); per row the
; P2|P3 byte (expanded when the band is double width) is ANDed with it.  No early exit: worst case.
_coll_a::
        lda     #0
        sta     *xa_res
        sta     *xa_b
ca_band:
        ldx     *xa_b
        cpx     _cb_n
        bcc     0$
        jmp     ca_tdone
0$:     lda     _pl_x
        sec
        sbc     _cb_T,x
        bcs     1$
        cmp     #0xF1                   ; e < 0: need e >= -15
        bcc     ca_bnext
        bcs     2$
1$:     cmp     #16                     ; e >= 0: need e <= 15
        bcs     ca_bnext
2$:     clc
        adc     #15                     ; e + 15 = 0..30
        sta     *xa_t0
        asl     a
        asl     a
        asl     a
        asl     a
        sta     *xa_wh
        sta     *xa_wl
        lda     *xa_t0
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        clc
        adc     #>_xd_pm1_hi
        sta     *xa_wh+1
        adc     #2                      ; _xd_pm1_lo = _xd_pm1_hi + 512 (checked by the build)
        sta     *xa_wl+1
        lda     _cb_p2lo,x
        sta     *xa_p2
        lda     _cb_p2hi,x
        sta     *xa_p2+1
        lda     _cb_p3lo,x
        sta     *xa_p3
        lda     _cb_p3hi,x
        sta     *xa_p3+1
        lda     _cb_r0+1,x
        sta     *xa_end
        ldy     _cb_r0,x
        lda     _cb_dbl,x
        bne     ca_drow
ca_nrow:
        cpy     *xa_end
        bcs     ca_bnext
        lda     [*xa_p2],y
        ora     [*xa_p3],y
        beq     3$
        and     [*xa_wh],y
        ora     *xa_res
        sta     *xa_res
3$:     iny
        bne     ca_nrow
ca_drow:
        cpy     *xa_end
        bcs     ca_bnext
        lda     [*xa_p2],y
        ora     [*xa_p3],y
        beq     4$
        tax
        lda     _xd_exp_hi,x
        and     [*xa_wh],y
        ora     *xa_res
        sta     *xa_res
        lda     _xd_exp_lo,x
        and     [*xa_wl],y
        ora     *xa_res
        sta     *xa_res
4$:     iny
        bne     ca_drow
ca_bnext:
        inc     *xa_b
        jmp     ca_band
ca_tdone:
        lda     *xa_res
        sta     _co_p1

        ; ---- roadside object: M0 (bits 1-0), M3 (bits 7-6) vs P0 (body, double width).
        ; Per frame: PK[k] = the P0 bits each of the 4 missile bits overlaps (table xd_pk1/2 by clock),
        ; CK[16] = OR of PK over each combination of missile bits.  Per row: CK[midx[m]] & P0 row.
        lda     #0
        sta     *xa_res
        lda     _rs_r0
        cmp     _rs_r1
        bcc     5$
        jmp     ca_mdone
5$:     ldy     #1
        lda     _rs_dbl
        beq     6$
        ldy     #2
6$:     sty     *xa_w
        lda     #<_xd_pk1
        ldx     #>_xd_pk1
        cpy     #1
        beq     7$
        lda     #<_xd_pk2
        ldx     #>_xd_pk2
7$:     sta     *xa_s
        stx     *xa_s+1
        lda     _rs_hm0
        ldx     #0
        jsr     ca_mpair
        lda     _rs_hm3
        ldx     #2
        jsr     ca_mpair
        ; combinations: bit0 = PK0, bit1 = PK1, bit2 = PK2, bit3 = PK3
        lda     #0
        sta     xa_ck+0
        lda     xa_pk+0
        sta     xa_ck+1
        lda     xa_pk+1
        sta     xa_ck+2
        ora     xa_pk+0
        sta     xa_ck+3
        lda     xa_pk+2
        sta     xa_ck+4
        ora     xa_pk+0
        sta     xa_ck+5
        lda     xa_pk+2
        ora     xa_pk+1
        sta     xa_ck+6
        ora     xa_pk+0
        sta     xa_ck+7
        ldx     #7
8$:     lda     xa_ck,x
        ora     xa_pk+3
        sta     xa_ck+8,x
        dex
        bpl     8$
        lda     _rs_plo
        sta     *xa_p2
        lda     _rs_phi
        sta     *xa_p2+1
        ldy     _rs_r0
ca_mrow:
        lda     [*xa_p2],y
        tax
        lda     _xd_midx,x
        beq     ca_mnext
        tax
        lda     xa_ck,x
        and     _p0rows,y
        ora     *xa_res
        sta     *xa_res
ca_mnext:
        iny
        cpy     _rs_r1
        bcc     ca_mrow
ca_mdone:
        lda     *xa_res
        sta     _co_m
        rts

; A = missile hpos, X = PK slot (0: M0, 2: M3): slot X = left bit (clocks c..c+w-1), slot X+1 =
; right bit (c+w..), c = hpos - pl_x; tables indexed c + 16, valid for c in -16..31 (else 0)
ca_mpair:
        sec
        sbc     _pl_x
        sta     *xa_t0
        lda     #0
        sbc     #0
        bne     1$
        lda     *xa_t0
        cmp     #32
        bcs     ca_mfar
        bcc     2$
1$:     lda     *xa_t0
        cmp     #0xF0
        bcc     ca_mfar
2$:     lda     *xa_t0
        clc
        adc     #16
        tay
        lda     [*xa_s],y
        sta     xa_pk,x
        tya
        clc
        adc     *xa_w
        tay
        lda     [*xa_s],y
        sta     xa_pk+1,x
        rts
ca_mfar:
        lda     #0
        sta     xa_pk,x
        sta     xa_pk+1,x
        rts

; =====================================================================================================
; (b) dashboard stripes -> $0100.  Stripe = [1+4*(32-n), 0 (+1 increment), addr hi, addr lo, n bytes].
; parts bit 0: timer (5 NT bytes), mph (3 NT bytes), odometer (4 x 8 CHR plane-0 bytes);
;       bit 1: mph needle, bit 2: rpm needle (6 x 8 CHR plane-0 bytes each).
_dash_a::
        lda     #0
        sta     *__vram_transfer_buffer_valid   ; lock (the NMI skips the buffer)
        ldx     #0
        lda     _dh_parts
        and     #1
        bne     0$
        jmp     da_needles
0$:     lda     #(1+4*(32-5))
        sta     BUF+0
        lda     #0
        sta     BUF+1
        lda     #>NT_TIMER
        sta     BUF+2
        lda     #<NT_TIMER
        sta     BUF+3
        lda     _dh_thi
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        ora     #DIG0
        sta     BUF+4
        lda     _dh_thi
        and     #15
        ora     #DIG0
        sta     BUF+5
        lda     #COLON
        sta     BUF+6
        lda     _dh_tlo
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        ora     #DIG0
        sta     BUF+7
        lda     _dh_tlo
        and     #15
        ora     #DIG0
        sta     BUF+8
        ; mph
        ldy     #0
        lda     _dh_speed
1$:     cmp     #0x32
        bcc     2$
        sbc     #0x32
        iny
        bne     1$
2$:     sta     *xa_t0
        lda     #(1+4*(32-3))
        sta     BUF+9
        lda     #0
        sta     BUF+10
        lda     #>NT_MPH
        sta     BUF+11
        lda     #<NT_MPH
        sta     BUF+12
        tya
        ora     #DIG0
        sta     BUF+13
        ldy     *xa_t0
        lda     _xd_bcd2,y
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        ora     #DIG0
        sta     BUF+14
        lda     _xd_bcd2,y
        and     #15
        ora     #DIG0
        sta     BUF+15
        ldx     #16
        ; odometer digit 0: d0*8 + roll[frac>>4]
        lda     _dh_dlo
        and     #15
        sta     *xa_d0
        asl     a
        asl     a
        asl     a
        sta     *xa_t0
        lda     _dh_frac
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tay
        lda     _xd_roll,y
        clc
        adc     *xa_t0
        tay
        lda     #CHR_ODO_LO
        jsr     da_odo8
        ; digit 1: ((dlo & $F0) >> 1) + roll[d0]
        ldy     *xa_d0
        lda     _xd_roll,y
        sta     *xa_t1                  ; roll[d0], reused below
        lda     _dh_dlo
        and     #0xF0
        lsr     a
        clc
        adc     *xa_t1
        tay
        lda     #CHR_ODO_LO+16
        jsr     da_odo8
        ; digit 2: (dhi & 15)*8 (+ roll[d0] if digit 1 = 9)
        lda     _dh_dhi
        and     #15
        asl     a
        asl     a
        asl     a
        sta     *xa_t0
        lda     _dh_dlo
        and     #0xF0
        cmp     #0x90
        bne     3$
        lda     *xa_t0
        clc
        adc     *xa_t1
        sta     *xa_t0
3$:     ldy     *xa_t0
        lda     #CHR_ODO_LO+32
        jsr     da_odo8
        ; digit 3: (dhi >> 4)*8 (+ roll[d0] if digits 2 and 1 = 9)
        lda     _dh_dhi
        and     #0xF0
        lsr     a
        sta     *xa_t0
        lda     _dh_dhi
        and     #15
        cmp     #9
        bne     4$
        lda     _dh_dlo
        and     #0xF0
        cmp     #0x90
        bne     4$
        lda     *xa_t0
        clc
        adc     *xa_t1
        sta     *xa_t0
4$:     ldy     *xa_t0
        lda     #CHR_ODO_LO+48
        jsr     da_odo8
da_needles:
        lda     _dh_parts
        and     #2
        beq     5$
        lda     #<CHR_MPHN
        sta     *xa_na
        lda     #>CHR_MPHN
        sta     *xa_na+1
        lda     _dh_mph
        jsr     da_needle
5$:     lda     _dh_parts
        and     #4
        beq     6$
        lda     #<CHR_RPM
        sta     *xa_na
        lda     #>CHR_RPM
        sta     *xa_na+1
        lda     _dh_rpm
        jsr     da_needle
6$:     lda     #0
        sta     BUF,x
        stx     _xa_len
        rts

; X = buffer position, Y = digit-strip offset, A = CHR address lo (hi = CHR_ODO_HI); X += 12
da_odo8:
        sta     BUF+3,x
        lda     #(1+4*(32-8))
        sta     BUF+0,x
        lda     #0
        sta     BUF+1,x
        lda     #CHR_ODO_HI
        sta     BUF+2,x
        lda     _xd_digits+0,y
        sta     BUF+4,x
        lda     _xd_digits+1,y
        sta     BUF+5,x
        lda     _xd_digits+2,y
        sta     BUF+6,x
        lda     _xd_digits+3,y
        sta     BUF+7,x
        lda     _xd_digits+4,y
        sta     BUF+8,x
        lda     _xd_digits+5,y
        sta     BUF+9,x
        lda     _xd_digits+6,y
        sta     BUF+10,x
        lda     _xd_digits+7,y
        sta     BUF+11,x
        txa
        clc
        adc     #12
        tax
        rts

; A = needle index (shape = 48 bytes = 6 tiles x 8 plane-0 bytes), xa_na = CHR address; X += 72
da_needle:
        sta     *xa_t0
        lda     #0
        sta     *xa_t1
        asl     *xa_t0
        rol     *xa_t1
        asl     *xa_t0
        rol     *xa_t1
        asl     *xa_t0
        rol     *xa_t1
        asl     *xa_t0
        rol     *xa_t1                  ; 16 i
        lda     *xa_t0
        sta     *xa_s
        lda     *xa_t1
        sta     *xa_s+1
        asl     *xa_t0
        rol     *xa_t1                  ; 32 i
        lda     *xa_s
        clc
        adc     *xa_t0
        sta     *xa_s
        lda     *xa_s+1
        adc     *xa_t1
        sta     *xa_s+1                 ; 48 i
        lda     *xa_s
        clc
        adc     #<_xd_needle
        sta     *xa_s
        lda     *xa_s+1
        adc     #>_xd_needle
        sta     *xa_s+1
        ldy     #0
        lda     #6
        sta     *xa_k
1$:     lda     #(1+4*(32-8))
        sta     BUF+0,x
        lda     #0
        sta     BUF+1,x
        lda     *xa_na+1
        sta     BUF+2,x
        lda     *xa_na
        sta     BUF+3,x
        lda     [*xa_s],y
        sta     BUF+4,x
        iny
        lda     [*xa_s],y
        sta     BUF+5,x
        iny
        lda     [*xa_s],y
        sta     BUF+6,x
        iny
        lda     [*xa_s],y
        sta     BUF+7,x
        iny
        lda     [*xa_s],y
        sta     BUF+8,x
        iny
        lda     [*xa_s],y
        sta     BUF+9,x
        iny
        lda     [*xa_s],y
        sta     BUF+10,x
        iny
        lda     [*xa_s],y
        sta     BUF+11,x
        iny
        lda     *xa_na
        clc
        adc     #16
        sta     *xa_na
        bcc     2$
        inc     *xa_na+1
2$:     txa
        clc
        adc     #12
        tax
        dec     *xa_k
        bne     1$
        rts

; release the buffer to the NMI (not timed: one store)
_dash_commit::
        lda     #0x80
        sta     *__vram_transfer_buffer_valid
        rts

; =====================================================================================================
; zone colours: per zone the band of a reference line (line counter vs band ends $F5-$FB), its
; colour -> NES (a2n), contrast rule, 5-frame persistence; result -> palette shadow 5/8/11
zref:   .db     0x5E-(102-91), 0x5E-(137-91), 0x5E-(172-91)
zpal:   .db     5, 8, 11
_zone_a::
        lda     _zn_ground
        lsr     a
        tay
        lda     _xd_a2n,y
        sta     *xa_g
        lda     _zn_road
        lsr     a
        tay
        lda     _xd_a2n,y
        sta     *xa_rd
        ldx     #0
za_zone:
        stx     *xa_i
        lda     zref,x
        sta     *xa_t0
        ldy     #6
1$:     lda     *xa_t0
        cmp     _zn_end,y
        beq     2$
        bcs     3$                      ; ref > end: inside band Y
2$:     dey
        bne     1$
3$:     lda     _zn_col,y
        sta     *xa_c
        lsr     a
        sta     *xa_t1                  ; colour >> 1
        tay
        lda     _xd_a2n,y
        sta     *xa_v
        cmp     *xa_g
        bne     4$
        lda     _zn_ground
        lsr     a
        cmp     *xa_t1
        bne     5$
4$:     lda     *xa_v
        cmp     *xa_rd
        bne     6$
        lda     _zn_road
        lsr     a
        cmp     *xa_t1
        beq     6$
5$:     lda     *xa_v
        cmp     #0x0F
        bne     6$
        lda     #0x2D
        sta     *xa_v
6$:     ldx     *xa_i
        lda     *xa_v
        cmp     _zn_cur,x
        bne     7$
        lda     #0xFF
        sta     _zn_cand,x
        lda     #0
        sta     _zn_age,x
        beq     9$
7$:     cmp     _zn_cand,x
        beq     8$
        sta     _zn_cand,x
        lda     #1
        sta     _zn_age,x
        bne     85$
8$:     inc     _zn_age,x
85$:    lda     _zn_age,x
        cmp     #5
        bcc     9$
        lda     *xa_v
        sta     _zn_cur,x
        lda     #0xFF
        sta     _zn_cand,x
        lda     #0
        sta     _zn_age,x
9$:     ldy     zpal,x
        lda     _zn_cur,x
        sta     __crt0_paletteShadow,y
        inx
        cpx     #3
        beq     10$
        jmp     za_zone
10$:    rts
