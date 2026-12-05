;
; atari_road.s - road_geometry $AF85 and road_accumulate $B1E6 carried over from the Atari
; (PORTING_PLAN D8: same CPU, line by line; docs/atari_disasm_a000_bfff.txt).  From prototype A
; (tests/spike_a/atari_road.s, kept there as the reference); the only change is that $BB is loaded
; from ($09) here as on the Atari (the spike's trace stream preloaded it).  Checked against
; tools/road_model.py (validated on the Altirra traces): tests/nes_smoke.mjs captures NES states and
; `python -I tools/nes_road_gen.py check` reruns the model on their inputs (jk, $26, $28).
;
; Zero page: the Atari's work area $78-$E5 is used AT THE SAME ADDRESSES (build.ps1 checks that the
; linker's _ZP ends below $78).  Atari $5E/$60/$6D/$26/$28/$09 are remapped to g_5E.. (gen/road_state.s;
; the NES runtime owns $00-$5x).  Tables are copies in gen/road_data.s (_T0800 ...).
;
; Stage 5 step 2 (D33): the pass runs on ODD frames (with the road-object projection $B07F-$B170 in traffic.s,
; reached from $B02A BIT odd_frame) and on even frames only when $5E/$60 differ from the odd pass's (road_live.s
; _rd_even_geo; else traffic.s _rd_top_x recomputes $7C).  car_x_from_lateral after $B175: speed.s _rd_car_x.
; Not carried over (Atari display only): $B1EA-$B1F8 (HSCROL table $750C/D, DL $0A1E); the NES
; replacement of road_dl_build $B5F9 is _rd_jk_build (gen/road_kernel.s).
;
        .module atari_road
        .globl  _atari_geometry, _atari_accumulate
        .globl  g_5E, g_60, g_6D, g_26, g_28, g_09, g_2F, _tr_project, _ag_B032, _ag_B173
        .globl  _T0800, _T9377, _T10B9, _T1400, _T9072

; seg_end_tab $9378 = _T9377+1, curve_inc_tab $9380 = _T9377+9

        .area _CODE

; ==== road_geometry $AF85 (both parities).  In: $5E $60 $6D, ($09), $2F; odd: object arrays (traffic.s)
; Out: $7D-$96 segment slopes, $7C top pair x.
_atari_geometry::
        lda     *g_5E       ; AF85 LDA road_curve
        and     #0x07
        sta     *0xC3
        ldy     #0x00
        sty     *0xC4
        lda     [*g_09],y       ; AF8F LDA (band_tab_ptr),Y
        sta     *0xBB           ; AF91
        lsr     a
        lsr     a
        sta     *0xC0
        ldx     #0x00
        stx     *0x78
        stx     *0x99
        stx     *0x97
        stx     *0x98
        stx     *0xA0
        stx     *0xA1
        txa
        tay
L_AFA7: lda     *g_5E
        cpy     *0xC3
        bcc     L_B000
        bne     L_AFFE
        cpy     #0x00
        beq     L_AFFE
        lsr     a
        and     #0x78
        tay
        lda     _T1400+0x63,y   ; curve_entry_tab $1463
        cmp     #0x20
        beq     L_AFFA
        sta     *0xA8
        lda     #0x04
        sta     *0x78
        lda     #0x00
        sta     *0xA9
        lda     *g_60       ; curve_dist
        eor     #0xFF
        lsr     a
        clc
        sbc     *g_60
        rol     *0xA9
        asl     a
        rol     *0xA9
        bit     *0xA8
        bvc     L_AFDC
        asl     a
        rol     *0xA9
L_AFDC: asl     a
        rol     *0x99
        asl     a
        rol     *0x99
        bit     *0xA8
        bmi     L_AFED
        lda     *0x97
        adc     *0xA9
        jmp     L_AFF8
L_AFED: lda     #0x01
        sbc     *0x99
        sta     *0x99
        lda     *0x97
        sec
        sbc     *0xA9
L_AFF8: sta     *0x97
L_AFFA: ldy     *0x98
        lda     *g_5E
L_AFFE: asl     a
        asl     a
L_B000: sta     *0xC1
        lda     _T9377+1,y        ; seg_end_tab
        sta     *0xBE
        sec
        sbc     _T9377,y
        tay
        lda     _T10B9,y
        tay
        lda     *0x97
L_B012: sta     *0xBF
        clc
        adc     *0xA0
        sta     *0xA0
        lda     *0xBF
        bpl     L_B021
        bcs     L_B025
        dec     *0xA1
L_B021: bcc     L_B025
        inc     *0xA1
L_B025: clc
        adc     #0x08
        sta     *0x7D,x
        bit     *g_2F           ; B02A BIT odd_frame
        bpl     L_B032
        cpx     *0xC0
        bne     L_B032
        jmp     _tr_project     ; B030 BEQ L_B07F: object $C4 in segment X (traffic.s, odd frames)
_ag_B032::
L_B032: inx
        cpx     *0xBE
        beq     L_B066
        lda     _T9377+9,y        ; curve_inc_tab
        bit     *0xC1
        bvc     L_B059
        bpl     L_B043
        clc
        bcc     L_B046
L_B043: eor     #0xFF
        sec
L_B046: adc     *0x97
        iny
L_B049: dec     *0x78
        bne     L_B012
        clc
        adc     *0x99
        pha
        lda     #0x04
        sta     *0x78
        pla
        jmp     L_B012
L_B059: lda     *0x97
        bvc     L_B049
L_B05D: lda     *0xA1
        sta     *0xA9
        lda     *0xA0
        jmp     L_B0FE
L_B066: inc     *0x98
        ldy     *0x98
        cpy     #0x08
        bcs     L_B05D
        lda     #0x03
        bit     *0xC1
        bvc     L_B07C
        bmi     L_B078
        lda     #0xFD
L_B078: adc     *0x97
        sta     *0x97
L_B07C: jmp     L_AFA7
L_B0FE: lsr     *0xA9
        ror     a
        lsr     *0xA9
        ror     a
        clc
        adc     *g_6D       ; view_x
        cpx     #0x19           ; B107: X = $1A at the end of the pass -> C = 1, BCS car_x_from_lateral
        bcs     L_B173
        brk                     ; (not reached: the projection's own copy of $B0FE-$B10B is in traffic.s)
_ag_B173::
L_B173: adc     #0x58
        sta     *0x7C           ; road_top_x
        rts

; ==== road_accumulate $B1E6 (even frames).  In: $7C, $7D-$96.  Out: $7E-$E5 (pair positions at the
; odd addresses $E5..$81), $28 road_edge_flags, $26 road_x_ref.
_atari_accumulate::
        lda     *0x7C           ; B1E6 LDA road_top_x
        sta     *0xE5
        ; B1EA-B1F8: HSCROL table / DL $0A1E (Atari display only, replaced by _spk_jk_build)
        lda     #0x00
        ldy     #0x19
        ldx     #0x61
        bne     L_B218
L_B203: ldx     _T9072,y        ; seg_line_tab
        and     #0x0F
        clc
        adc     0x007D,y
        sta     *0x82,x
        and     #0x0F
        clc
        adc     0x007D,y
        sta     *0x81,x
        and     #0x0F
L_B218: clc
        adc     0x007D,y
        sta     *0x80,x
        and     #0x0F
        clc
        adc     0x007D,y
        sta     *0x7F,x
        dey
        bne     L_B203
        and     #0x0F
        clc
        adc     *0x7D
        sta     *0x7F
        and     #0x0F
        clc
        adc     *0x7D
        sta     *0x7E
        ldx     #0x64
        lda     *0x81,x
L_B23B: ldy     *0x7D,x
        clc
        adc     _T0800,y        ; pos_delta_tab
        dex
        ldy     *0x7D,x
        clc
        adc     _T0800,y
        sta     *0x80,x
        dex
        ldy     *0x7D,x
        clc
        adc     _T0800,y
        dex
        ldy     *0x7D,x
        clc
        adc     _T0800,y
        sta     *0x80,x
        dex
        bne     L_B23B
        ldx     *0x81
        cpx     #0x11
        bcs     L_B267
        lda     #0x40
        bne     L_B271
L_B267: cpx     #0x3C
        bcc     L_B26F
        lda     #0x80
        bne     L_B271
L_B26F: lda     #0x00
L_B271: sta     *g_28       ; road_edge_flags
        txa
        clc
        adc     #0x50
        sta     *g_26       ; road_x_ref
        rts
