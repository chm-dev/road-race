;
; coll.s - Stage 5 step 4: collisions, PRG bank 5 (area _CODE_5, shared with gen/spr_rs.s and gen/coll_tab.s).
; Spec: docs/STAGE5_COLLISION_FORMAT.md (sections 2-5); evidence: docs/STAGE5_COLLISION_RE.md; byte-exact reference:
; tools/nes_coll_ref.py (hit_car, hit_roadside, coll_step); tables: tools/nes_coll_gen.py -> gen/coll_tab.s.
;
; _coll is the Atari's $A319-$A39E: the two overlap tests (car P1 against the traffic cars of bands 0 / 1 = $0F; the
; roadside object's outer missiles against P0 = $10 bit 0) and the decision that sets speed $5F, gear $1F, skid $69,
; police $15, input_hold $11 and the siren byte $BDB6.  The decision is carried over line by line from
; docs/atari_disasm_a000_bfff.txt ($A319-$A39C); the Atari's $A9 / $AA scratch bytes are the statics cl_a9 / cl_aa;
; LDA $10 = _coll_10, LDA $0F = _coll_0F.
; Deviation from the spec (no behaviour change, tools/host_collision.py): the roadside shape is read from _coll_rs_sh,
; the shape shifted by every dy in advance (spec 4.2 shifts it per column; those loops were ~800 cycles of the worst case).
; Entered ONLY through _coll_call (_FIXHI trampoline, below), called from speed.s L_A317 once per logic frame, both
; parities, before anything of that frame changes the inputs.
; Reads fixed-bank RAM and bank 5 only; never bank 0 / 4 code (auto_gear is copied here: gear table below).
;
; Known: _coll_0F is computed every frame (no $11 gate needed for the result); _coll_10 only while $69 = 0.
;
        .module coll

        .globl  _coll, _coll_call, _coll_0F, _coll_10
        .globl  __current_bank, .identity
        .globl  _coll_tr0_lo, _coll_tr0_w, _coll_tr1_lo, _coll_tr1_w, _coll_tr0_g, _coll_tr1_g
        .globl  _coll_hg, _coll_car_col, _coll_rs_sh
        .globl  g_00, g_11, g_15, g_17, g_21, g_2D, g_2E, g_32, g_3F, g_43, g_44, g_4C, g_4D, g_53, g_54
        .globl  g_5F, g_69, g_6D, g_1F, g_BDB6, g_9F58, _rs_dst, _pc_wy, _pc_r172

COLL_BANK = 5

        .area   _BSS
_coll_0F::      .ds 1                   ; test output: P1 car body overlaps a traffic car ($0F != 0)
_coll_10::      .ds 1                   ; test output: roadside outer missiles overlap P0 ($10 bit 0; 0 while skidding)
cl_a9::         .ds 1                   ; Atari $A9: the new speed
cl_aa::         .ds 1                   ; Atari $AA: the old speed
cl_y::          .ds 1                   ; Atari Y of the decision: 0 traffic, 1 type 0 / roadside, else road_hazard
cl_k::          .ds 1                   ; band 0 / 1
cl_i::          .ds 1                   ; band: $53+k - base
cl_j::          .ds 1                   ; band: record index
cl_w::          .ds 1                   ; band: w byte
cl_wm::         .ds 1                   ; band: w & $7F
cl_dx::         .ds 1                   ; band: car-relative x of the band object
cl_t::          .ds 1                   ; scratch
cl_u::          .ds 1                   ; scratch
cl_m::          .ds 1                   ; roadside: colour clocks per missile bit (1 / 2)
cl_base::       .ds 1                   ; roadside: g_2D - g_3F
cl_v::          .ds 1                   ; roadside: (wheel pattern * 2 + line-172 variant) * 16
cl_dyo::        .ds 1                   ; roadside: _rs_dst - 155 (0..24)
cl_pb::         .ds 2                   ; roadside: _coll_rs_sh block of cl_dyo (16 bit)
cl_rec::        .ds 1                   ; roadside: (type * 2 + approach) * 8 (byte offset of the first column)
cl_c::          .ds 1                   ; roadside: column 0-3
cl_h::          .ds 1                   ; roadside: colour clock of the column
cl_d::          .ds 1                   ; roadside: 0..m-1
cl_rows::       .ds 2                   ; roadside: car rows (bit r = line 170 + r) under the column

        .area   _CODE_5

; =====================================================================================================
; _coll: $A319-$A39E.  Called with the state of the previous logic frame in place.
_coll::
        lda     *g_5F                   ; $A9 = $AA = speed (set before the block; scratch in the original)
        sta     cl_a9
        sta     cl_aa
        jsr     cl_hit_car
        sta     _coll_0F                ; LDA $0F
        lda     g_69
        bne     cl_skid10               ; skidding: $10 is not looked at (the Atari skips it: $A31F)
        jsr     cl_hit_rs
        sta     _coll_10
        jmp     cl_x10
cl_skid10:
        lda     #0
        sta     _coll_10
cl_x10:
        lda     _coll_10                ; $A319 LDA $10 / AND #$01 / BEQ $A337
        beq     cl_337
        lda     g_21                    ; $A323-$A327
        bne     cl_rtype
        lda     #1                      ; roadside type 0: Y = 1, the hazard tail (no $11 gate, no $0F)
        sta     cl_y
        jmp     cl_36a
cl_rtype:                               ; $A329-$A333: $A9 = 1, $69 = $8F / $9F by obj_side ($7B bit 7)
        lda     #1
        sta     cl_a9
        lda     #0x8F
        bit     *0x7B
        bpl     cl_s8f
        lda     #0x9F
cl_s8f: sta     g_69
cl_337: lda     g_11                    ; $A337 input_hold: counted down by the contact test
        beq     cl_340
        dec     g_11                    ; $A33B
        jmp     cl_done
cl_340: lda     _coll_0F                ; $A340 LDA $0F / BEQ DONE
        beq     cl_done
        lda     g_32                    ; $A344 LDY road_hazard
        sta     cl_y
cl_346: lda     cl_y                    ; $A346 TYA / BNE $A36A
        bne     cl_36a
        lda     g_69                    ; $A349 traffic: skid -> DONE
        bne     cl_done
        lda     #1                      ; $A34D
        bit     g_17                    ; radar
        bpl     cl_373
        lda     #0
        bit     g_15                    ; $A355 police_stop bit 6: already stopping -> speed 0
        bvs     cl_store
        lda     g_15                    ; $A359: police stop
        ora     #0xC0
        sta     g_15
        lda     #0x10
        sta     cl_a9
        lda     #0xB8
        sta     g_BDB6                  ; $A365 ($BDB6 is the VBI police-light byte)
        jmp     cl_done
cl_373: sta     cl_a9                   ; $A373 (A = 1)
        jmp     cl_375
cl_36a: lda     cl_a9                   ; $A36A hazard contact: speed -4 per frame while >= $10
        cmp     #0x10
        bcc     cl_375
        sec
        sbc     #4
        sta     cl_a9
cl_375: ldy     cl_y                    ; $A375 t = tab_1066[Y]; BIT view_x; $A37C tab_106B
        lda     cl_t1066,y
        bit     g_6D
        bpl     cl_375a
        lda     cl_t106b,y
cl_375a:
        ldy     cl_y                    ; $A37F CPY #0
        bne     cl_392
        and     #0xF0                   ; traffic: $69 = t & $F0 | tab_9320[old speed >> 4]
        sta     g_69
        lda     *g_5F                   ; $A387 LDA speed (still the old value)
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tax
        lda     cl_t9320,x
        ora     g_69
cl_392: sta     g_69                    ; $A392
cl_done: lda    cl_a9                   ; $A394 DONE
cl_store:                               ; $A396 STORE
        sta     *g_5F
        cmp     cl_aa                   ; $A398: auto_gear only when the speed fell
        bcs     cl_ret
        lda     *g_5F                   ; $83A0 auto_gear: gear = gear_by_speed[speed >> 4]
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tax
        lda     cl_gear,x
        sta     g_1F
cl_ret: rts

; =====================================================================================================
; trampoline (fixed bank): __current_bank is written BEFORE the map (an NMI skyline upload maps it back).
; Copy of _rs_place_call (roadside.s).
        .area   _FIXHI

_coll_call::
        lda     #COLL_BANK
        sta     *__current_bank
        tax
        sta     .identity,x
        jsr     _coll
        lda     #0x00
        sta     *__current_bank
        sta     .identity
        rts

        .area   _CODE_5

; =====================================================================================================
; hit_car: P1 (car body) against the traffic cars of bands k = 0, 1 (spec 4.1).  Returns A = 1 / 0.
cl_hit_car:
        lda     #0
        sta     cl_k
hc_band:
        ldx     cl_k
        lda     g_53,x                  ; i = ($53+k - BASE[k]) & $FF; i >= LEN[k]: next
        sec
        sbc     cl_bas,x
        cmp     cl_len,x
        bcs     hc_next
        sta     cl_i
        lda     g_32                    ; hazard group of $32 & 7 (6 / 7), $FF = normal leg
        and     #7
        tay
        lda     _coll_hg,y
        cmp     #0xFF
        bne     hc_gset
        ldx     cl_k                    ; normal: G = ((attr - $97) >> 1) & 3 (+3 at night, $00 < 4)
        lda     g_4C,x
        sec
        sbc     #0x97
        lsr     a
        and     #3
        sta     cl_t
        lda     g_00
        cmp     #4
        lda     cl_t
        bcs     hc_gset                 ; C from CMP: $00 >= 4: day
        clc
        adc     #3
hc_gset: and     #7
        tay                             ; Y = G
        jsr     cl_grec                 ; A = tr_g[k][G]
        clc
        adc     cl_i
        sta     cl_j
        tay                             ; Y = j
        jsr     cl_wof                  ; A = tr_w[k][j]
        cmp     #0xFF
        beq     hc_next
        sta     cl_w
        and     #0x7F
        sta     cl_wm
        ldx     cl_k
        lda     g_43,x                  ; dx = x of the band object - car x ($3F)
        sec
        sbc     g_3F
        sta     cl_dx
        ldy     cl_j
        jsr     cl_lof                  ; A = tr_lo[k][j]
        sta     cl_t
        lda     cl_dx                   ; (dx - lo) & $FF > (w & $7F): next
        sec
        sbc     cl_t
        cmp     cl_wm
        beq     hc_in
        bcc     hc_in
        jmp     hc_next
hc_in:  lda     cl_w                    ; w bit 7: shape with a hole in the middle (dx = 0 misses)
        bpl     hc_hit
        lda     cl_dx
        beq     hc_next
hc_hit: lda     #1
        rts
hc_next:
        inc     cl_k
        lda     cl_k
        cmp     #2
        bcs     hc_none
        jmp     hc_band
hc_none: lda    #0
        rts

cl_bas::  .db   0x29, 0x5B              ; BASE[k] (tr_base)
cl_len::  .db   21, 18                  ; LEN[k] (band entries)

; band table access: Y in, A out (k = cl_k)
cl_grec:
        ldx     cl_k
        bne     1$
        lda     _coll_tr0_g,y
        rts
1$:     lda     _coll_tr1_g,y
        rts
cl_wof:
        ldx     cl_k
        bne     1$
        lda     _coll_tr0_w,y
        rts
1$:     lda     _coll_tr1_w,y
        rts
cl_lof:
        ldx     cl_k
        bne     1$
        lda     _coll_tr0_lo,y
        rts
1$:     lda     _coll_tr1_lo,y
        rts

; =====================================================================================================
; hit_roadside: the roadside object's outer missiles (M3 / M0) against P0 (spec 4.2).  Returns A = 1 / 0.
; Valid for _rs_dst = 0 or 155..179 (the placement gives 97..179 and the routine returns 0 below 155; 179 is the
; largest line of row 1).
cl_hit_rs:
        lda     _rs_dst                 ; far objects (and "nothing") end above the car
        cmp     #155
        bcs     cr_ok1
        jmp     cr_zero
cr_ok1: cmp     #180
        bcc     cr_ok1b
        jmp     cr_zero
cr_ok1b: lda    g_2E
        cmp     #2
        bcc     cr_ok2
        jmp     cr_zero
cr_ok2: lda     g_21
        cmp     #9
        bcc     cr_ok3
        jmp     cr_zero
cr_ok3: lda     #1                      ; m = 2 with SIZEM (g_9F58 != 0)
        ldx     g_9F58
        beq     cr_m1
        lda     #2
cr_m1:  sta     cl_m
        lda     g_2D                    ; cl_base = g_2D - g_3F; exact early reject: t = base + 8m - 1 < 15 + 8m
        sec
        sbc     g_3F
        sta     cl_base
        clc
        adc     #7
        ldx     cl_m
        cpx     #2
        bne     cr_t1
        clc
        adc     #8
cr_t1:  ldx     cl_m
        cpx     #2
        beq     cr_t2
        cmp     #23
        bcc     cr_go
        jmp     cr_zero
cr_t2:  cmp     #31
        bcc     cr_go
        jmp     cr_zero
cr_go:  lda     _rs_dst                 ; dyo = missile line of row 0 - 155 -> the shifted-shape block of dy = dyo - 15
        sec
        sbc     #155
        sta     cl_dyo
        asl     a                       ; table of 16-bit block addresses
        tax
        lda     cl_dyb,x
        sta     cl_pb
        lda     cl_dyb+1,x
        sta     cl_pb+1
        lda     _pc_wy                  ; V * 16 = (wheel pattern * 2 + line-172 variant) * 16
        asl     a
        asl     a
        asl     a
        asl     a
        asl     a
        sta     cl_v
        lda     _pc_r172
        asl     a
        asl     a
        asl     a
        asl     a
        clc
        adc     cl_v
        sta     cl_v
        lda     g_21                    ; cl_rec = (type * 2 + approach) * 8 (= byte offset of column 0 in a block)
        asl     a
        clc
        adc     g_2E
        asl     a
        asl     a
        asl     a
        sta     cl_rec
        lda     #0
        sta     cl_c
cr_col:
        ldx     cl_c                    ; h = base + pos * m, pos = 0, 1, 6, 7
        lda     cl_pos,x
        ldx     cl_m
        cpx     #2
        bne     cr_p1
        asl     a
cr_p1:  clc
        adc     cl_base
        sta     cl_h
        lda     #0
        sta     cl_rows
        sta     cl_rows+1
        sta     cl_d
cr_d:   lda     cl_h                    ; cc = (h + d) & $FF; cc < 16: rows |= car_col[V*16 + (cc>>1)*2]
        clc
        adc     cl_d
        cmp     #16
        bcs     cr_dn
        and     #0xFE
        clc
        adc     cl_v
        tay
        lda     _coll_car_col,y
        ora     cl_rows
        sta     cl_rows
        lda     _coll_car_col+1,y
        ora     cl_rows+1
        sta     cl_rows+1
cr_dn:  inc     cl_d
        lda     cl_d
        cmp     cl_m
        bcc     cr_d
        lda     cl_rows
        ora     cl_rows+1
        bne     cr_shape
        jmp     cr_next                 ; no car pixel under this column
cr_shape:                               ; pointer = block(dyo) + (rec + 2c): the 2-byte shifted shape of the column
        lda     cl_c
        asl     a
        clc
        adc     cl_rec
        clc
        adc     cl_pb
        sta     0xFC                    ; zero-page pointer $FC/$FD (spare: build.ps1 zp budget)
        lda     cl_pb+1
        adc     #0
        sta     0xFD
        ldy     #0
        lda     [*0xFC],y
        and     cl_rows
        bne     cr_hit
        ldy     #1
        lda     [*0xFC],y
        and     cl_rows+1
        bne     cr_hit
cr_next:
        inc     cl_c
        lda     cl_c
        cmp     #4
        beq     cr_zero
        jmp     cr_col
cr_hit: lda     #1
        rts
cr_zero: lda    #0
        rts

cl_pos::  .db   0, 1, 6, 7              ; missile-byte pixel positions of the four columns (RS_COLS)

; block addresses of _coll_rs_sh: dyo * 144 (dy = dyo - 15, _rs_dst = 155 + dyo)
cl_dyb::
        .dw     _coll_rs_sh+0, _coll_rs_sh+144, _coll_rs_sh+288, _coll_rs_sh+432, _coll_rs_sh+576
        .dw     _coll_rs_sh+720, _coll_rs_sh+864, _coll_rs_sh+1008, _coll_rs_sh+1152, _coll_rs_sh+1296
        .dw     _coll_rs_sh+1440, _coll_rs_sh+1584, _coll_rs_sh+1728, _coll_rs_sh+1872, _coll_rs_sh+2016
        .dw     _coll_rs_sh+2160, _coll_rs_sh+2304, _coll_rs_sh+2448, _coll_rs_sh+2592, _coll_rs_sh+2736
        .dw     _coll_rs_sh+2880, _coll_rs_sh+3024, _coll_rs_sh+3168, _coll_rs_sh+3312, _coll_rs_sh+3456

; =====================================================================================================
; ROM bytes of the Atari decision (atari_disasm_a000_bfff.txt; checked against the image by tests/host_collision.ps1)
cl_t1066::                              ; tab_1066 (A375)
        .db     0x8F, 0x50, 0x92, 0x50, 0x50
cl_t106b::                              ; tab_106B (A37C)
        .db     0x9F, 0x40, 0x82, 0x40, 0x40
cl_t9320::                              ; tab_9320 (A38D), index = old speed >> 4 (16 entries)
        .db     0x0B, 0x0B, 0x0C, 0x0C, 0x0D, 0x0D, 0x0E, 0x0F
        .db     0x0F, 0x07, 0x07, 0x0D, 0x18, 0x00, 0x00, 0x00
cl_gear::                               ; gear_by_speed $9283 (auto_gear $83A0), index = speed >> 4
        .db     0x00, 0x01, 0x02, 0x02, 0x03, 0x03, 0x03, 0x03
        .db     0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
