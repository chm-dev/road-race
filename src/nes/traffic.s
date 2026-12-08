;
; traffic.s - Stage 5 step 2: road objects (traffic, police, hazards), their projection, roadside objects, the
; shared RANDOM generator.  Code in bank 0 (_ROADINIT: mapped at all times in the main thread; the NMI maps bank 0
; back before it returns), called from road_live.s / atari_road.s in the Atari's order (docs/STAGE5_TRAFFIC_RE.md
; section 2).
;
; Carried over from the Atari almost line by line (PORTING_PLAN D8; docs/atari_disasm_a000_bfff.txt, _8000_9fff),
; checked against the ORIGINAL Atari bytes run in the host 6502 interpreter on the same inputs and the same RANDOM
; bytes by tests/host_traffic.ps1 (tools/host_traffic.py), byte-exact:
;   $AC77-$ACDB  police_hold (pulled over: speed/gear/traffic 0, radar timer; release)   _tr_police_hold
;   $AD21-$AED0  band shift, police_alongside, spawn ($AD83 RANDOM), hazard tables, traffic speed $76, radar_trigger,
;                near / far / police spawn (sub_83EF)                                        _tr_objects
;   $B07F-$B170  object projection (odd frames, from road_geometry at X == $C0)            _tr_project
;   $B05D-$B0FE + $B173-$B175  even frame: $7C from the odd pass's stored sum $A0:$A1 (D33)  _rd_top_x
;   $B280-$B30E  roadside step + roadside_pick $B2C1 (even frames)                         _tr_roadside
;   $B55B-$B562  hazard legs: $4C-$52 = tab_91C5[$32] (odd frames, sub_9227)               _tr_hazard_attr
;   sub_8000 / $BA1F / $BA3D leg-start part for the objects                                   _tr_leg
; ($ACDD-$ACF5 object count $C2, $ACFF-$AD1F, the band pointer $AED2 and curve_step stay in road_live.s rd_curve.)
;
; NES deviations (no behaviour change, the host check covers them):
;   - Atari zero page $11 $15-$17 $24 $2C $43-$49 $4C-$59 $62-$68 $6B $75 $21 $22 and the SMC bytes $ADD3/$ADD4
;     (hazard table address), $BDB6 (VBI police lights), $9F58/$9F59 (SIZEM table) are g_xx variables
;     (gen/road_state.s); the work area $78-$E5 stays at its own addresses.
;   - $AD78 copies $69,X -> $68,X with X = $FA..$FF (zero-page wrap): here X = 0..5 on the arrays.
;   - $ADD2 LDA abs,Y (SMC operand): steering $9748 = _T9748, construction $9573-$9586 = _T9548 + (lo - $48); the
;     only addresses the code can store (tab_93B7+3 / tab_93BE+3 = $48 / $97, tab_93BB / tab_93C2, tab_93BE / $93C5).
;   - RANDOM ($D20A) = tr_random: one shared 16-bit software LFSR (D16 / D34), one byte per read.
;   - Not carried over: hour_update $ACED-$ACF3 ($79 stays the PLACEHOLDER hour of the SELECT+left/right helper), the
;     missile rows $0B9C-$0BB8 cleared at $B29E (Atari PMG memory: the OAM build, step 3), roadside placement
;     $B30F-$B3C8 (step 3), the even-frame road_markings on tune frames ($B282: no tunes yet).
;
        .module traffic

        .globl  _tr_police_hold, _tr_objects, _tr_project, _rd_top_x, _tr_roadside, _tr_leg, _tr_random
        .globl  _tr_seed, _tr_lfsr, _tr_hazard_attr, _T91C5
        .globl  _ag_B032, _ag_B173
        .globl  _T93B7, _T9548, _T9748, _T9643, _T9673, _T9116, _T10F6
        .globl  g_02, g_00, g_0B, g_09, g_15, g_16, g_17, g_11, g_1B, g_1F, g_5F, g_76, g_5C, g_5D, g_23, g_63
        .globl  g_FC, g_62, g_4C, g_4D, g_43, g_53, g_68, g_52, g_32, g_34, g_5E, g_24, g_ADD3, g_ADD4, g_3D, g_79
        .globl  g_30, g_75, g_5B, g_26, g_3F, g_BDB6, g_6D, g_2C, g_6B, g_20, g_21, g_22, g_9F58
        .globl  _rs_dst

        .area _BSS
_tr_lfsr::      .ds 2                   ; D34: shared RANDOM generator state (never 0)
tr_rtmp:        .ds 1

        .area _FIXHI                    ; fixed bank $FB00- (build.ps1; bank 0 is full)

; =====================================================================================================
; police_hold $AC77 (steer_input falls into it; the Atari then continues at $ACDD = rd_curve: here RTS)
_tr_police_hold::
        bit     g_15                    ; AC77 BIT police_stop
        bpl     L_ACB4
        lda     g_63                    ; AC7B LDA $63
        beq     L_ACB4
        lda     #0x00
        sta     g_1F
        sta     *g_5F
        sta     g_76
        ldx     g_16                    ; AC87 radar_timer
        cpx     #0xFF
        beq     L_ACA1
        lda     g_02
        bit     g_15
        bvc     L_AC98
        and     #0x03
        jmp     L_AC9A
L_AC98: and     #0x01
L_AC9A: bne     L_AC9E
        inc     g_16
L_AC9E: rts                             ; AC9E JMP L_ACDD
L_ACA1: sta     g_16                    ; ACA1 (A = 0)
        sta     g_15
        lda     #0x01
        sta     g_17
        lda     #0x05
        sta     g_11
        lda     #0x3A
        sta     g_76
        rts                             ; ACB1 JMP L_ACDD
L_ACB4: bit     g_5C
        bpl     L_ACC4
        lda     g_5D
        bne     L_ACC4
        lda     g_23
        beq     L_ACC4
        lda     g_1B
        beq     L_ACCD
L_ACC4: lda     g_17
        and     #0x3F
        sta     g_17
        rts                             ; ACCA JMP L_ACDD
L_ACCD: lda     g_16
        bne     L_ACDB
        lda     g_17
        bpl     1$
        ora     #0x40
        sta     g_17
1$:     rts
L_ACDB: dec     g_16
        rts

        .area _ROADINIT                 ; bank 0

; =====================================================================================================
; $AD21-$AED0 (rd_curve: JSR right after $AD1F STA $61, C = the $61 borrow; RTS = the Atari's JMP L_AED2)
_tr_objects::
        bit     g_FC                    ; AD21
        bpl     L_AD39
        bcs     L_AD2A
        rts                             ; AD27 JMP L_AED2
L_AD2A: ldx     #0x06                   ; traffic faster: objects one band away, new one at band 0 (behind)
1$:     lda     g_62-1,x                ; AD2C LDA $61,X
        sta     g_62,x
        lda     g_4C-1,x                ; AD30 LDA $4B,X
        sta     g_4C,x
        dex
        bne     1$
        bcs     L_AD83                  ; AD37
L_AD39: bcc     L_AD3B                  ; AD39 BCS L_AD27
        rts
L_AD3B: lda     g_62                    ; AD3B (AD3D BEQ L_AD3F: no-op)
        ldx     #0x00                   ; AD3F LDX #$FA (wrapping index: 0 here, see the header)
        and     #0xFE
        cmp     #0x1E
        beq     police_alongside
        ldy     g_00
        cpy     #0x04
        bcs     L_AD78
        cmp     #0x56
        bne     L_AD78
police_alongside:
        bit     g_1B                    ; AD51
        bvs     L_AD74
        bmi     L_AD74
        lda     *g_5F
        cmp     #0x23
        bcc     L_AD74
        cmp     #0x78
        bcs     L_AD74
        lda     g_17
        and     #0xFE
        beq     L_AD78
        lda     g_15
        ora     #0x80
        sta     g_15
        lda     #0xB8
        sta     g_BDB6                  ; AD6F STA $BDB6 (SMC: VBI police lights)
        bne     L_AD78
L_AD74: lda     #0x01
        sta     g_17
L_AD78: lda     g_62+1,x                ; AD78 player faster: objects one band closer ($69,X -> $68,X), new at 6
        sta     g_62,x
        lda     g_4C+1,x                ; AD7C LDA $53,X / STA $52,X
        sta     g_4C,x
        inx
        cpx     #0x06
        bne     L_AD78
L_AD83: jsr     _tr_random              ; AD83 LDA RANDOM
        pha
        ldx     g_32                    ; road_hazard
        beq     L_ADE5
        cpx     #0x03
        bcc     L_ADD8
        beq     L_ADA8
        cmp     #0xFC                   ; construction: table switch when R >= $FC
        bcc     L_ADBE
        and     #0x07
        cmp     #0x06
        bcc     L_AD9D
        sbc     #0x04
L_AD9D: tay
        lda     _T93B7+4,y              ; AD9E tab_93BB,Y
        pha
        lda     _T93B7+0x0B,y           ; ADA2 tab_93C2,Y
        jmp     L_ADB7
L_ADA8: lda     g_34                    ; steering test
        bne     L_ADB0
        lda     #0x00
        sta     *g_5E                   ; ADAE STA road_curve
L_ADB0: lda     _T93B7,x                ; ADB0 LDA $93B7,X
        pha
        lda     _T93B7+7,x              ; ADB4 LDA tab_93BE,X
L_ADB7: sta     g_ADD4                  ; ADB7 STA $ADD4 (SMC)
        pla
        sta     g_ADD3                  ; ADBB STA $ADD3 (SMC)
L_ADBE: ldy     g_24
        dey
        bpl     L_ADCB
        ldy     #0x13
        cpx     #0x03
        beq     L_ADCB
        ldy     #0x04
L_ADCB: sty     g_24
        pla
        lda     #0x00
        sta     g_76
        tya                             ; ADD2 LDA abs,Y with the SMC address g_ADD4:g_ADD3: $9748 (steering)
        clc                             ; or $9573-$9586 (construction)
        adc     g_ADD3
        sec
        sbc     #0x48
        tax
        lda     g_ADD4
        cmp     #0x97
        bne     1$
        lda     _T9748,x                ; steering table $9748
        jmp     L_AEA3                  ; ADD5
1$:     lda     _T9548,x                ; construction tables
        jmp     L_AEA3
L_ADD8: cpx     #0x01
        bne     L_ADDF
        ldx     #0x01                   ; ADDC (ADDE BIT $00A2 skips the LDX #$00 at $ADDF)
        bne     L_ADE1
L_ADDF: ldx     #0x00
L_ADE1: lda     #0x00
        beq     L_AE0C
L_ADE5: bit     g_17                    ; traffic speed $76
        bpl     L_ADED
        lda     #0x1B                   ; radar on
        bne     L_AE0C
L_ADED: ldy     g_3D
        ldx     g_79
        lda     _T9643,y                ; city_limit_class
        bmi     L_ADFE
        clc
        adc     _T9673+8,x              ; hour_limit_adj $967B
        bpl     L_ADFE
        lda     #0x00
L_ADFE: and     #0x7F
        tax
        bit     g_34
        bpl     L_AE06
        inx
L_AE06: lda     #0x4A
        sec
        sbc     _T9673,x                ; limit_sub
L_AE0C: sta     g_76
        lda     g_17
        bmi     L_AE37
        lsr     a
        bcs     L_AE37
        lda     g_30
        cmp     #0x0D
        bcs     L_AE37
        lda     g_23
        cmp     #0x05
        bcc     L_AE37
        lda     g_32
        bne     L_AE37
        lda     g_FC
        bmi     L_AE37
        lda     *0xC2
        bne     L_AE37
radar_trigger:
        lda     #0xFF                   ; AE2D
        sta     g_16
        lda     g_17
        ora     #0x81
        sta     g_17
L_AE37: pla
        cpx     *0xC2                   ; density cap: X >= $C2
        bcc     L_AE81
        ldx     g_75                    ; AE3C LDX tod (PLACEHOLDER value)
        cpx     #0xE0
        bit     g_5B
        bcc     L_AE46
        bvc     L_AE81
L_AE46: bmi     L_AE81
        and     #0xE1
        ora     #0x16
        bit     g_FC
        bpl     L_AE95
        bit     g_15                    ; near spawn (band 0)
        bmi     L_AE5A
        bit     g_17
        bvs     L_AE81
        bmi     L_AE81
L_AE5A: ldx     g_63
        bne     L_AE81
        lsr     a
        sta     g_62
        lda     *g_26
        cmp     g_3F
        rol     g_62
        jsr     tr_83EF                 ; AE67
        bit     g_15
        bpl     L_AE7C
        ldx     *g_5F
        bne     L_AE81
        lda     g_62
        and     #0x01
        ora     #0x1E
        sta     g_62
        lda     #0x9B
L_AE7C: sta     g_4C
        rts                             ; AE7E JMP L_AED2
L_AE81: ldy     #0x9B                   ; no object
        lda     #0x00
        bit     g_FC
        bpl     L_AE8F
        sta     g_62
        sty     g_4C
        rts
L_AE8F: sta     g_68
        sty     g_52
        rts
L_AE95: tay                             ; far spawn (band 6)
        bpl     L_AEA3
        lda     g_5B
        and     #0x03
        php
        tya
        plp
        bne     L_AEA3
        and     #0xEF
L_AEA3: bit     g_15
        bmi     L_AE81
        bit     g_17
        bpl     L_AEBD
        bvc     L_AE81
        ldy     *0xC2
        bne     1$                      ; AEAF BNE L_AED2
        and     #0x01
        ora     #0x1E                   ; police car
        sta     g_68
        lda     #0x9B
        sta     g_52
1$:     rts
L_AEBD: sta     g_68
        and     #0x10
        bne     L_AECD
        lda     g_00
        cmp     #0x04
        bcs     L_AECD
        lda     #0x9B
        bne     L_AED0
L_AECD: jsr     tr_83EF
L_AED0: sta     g_52
        rts

; sub_83EF: A = tab_9127[RANDOM & 3] (X = RANDOM & 3)
tr_83EF:
        jsr     _tr_random              ; 83EF LDA RANDOM
        and     #0x03
        tax
        lda     _T9116+0x11,x           ; tab_9127
        rts

        .area _FIXHI

; =====================================================================================================
; projection $B07F-$B170: road_geometry (atari_road.s) jumps here on odd frames at X == $C0 (object $C4 in segment X)
; and continues at $B032 (_ag_B032).  Out: $43,Y car x, $53,Y shape offset, $62,Y lights type.
_tr_project::
        sty     *0xBD                   ; B07F
        ldy     *0xC4
        lda     g_62,y
        bne     L_B08B
        jmp     L_B14D
L_B08B: lsr     a
        and     #0x08
        php
        bne     L_B095
        lda     #0x08
        bne     L_B09B
L_B095: lda     #0x0D
        bcs     L_B09B
        lda     #0x03
L_B09B: ror     *0xAB
        sec
        sbc     *0x7D,x
        sta     *0xAC
        lda     #0x00
        sta     *0xA9
        plp
        beq     L_B0BD
        txa                             ; lane offset (X ^ $1F) * 5 - $25, mirrored by side
        eor     #0x1F
        sta     *0xAA
        asl     a
        asl     a
        clc
        adc     *0xAA
        sbc     #0x24
        bit     *0xAB
        bmi     L_B0BD
        eor     #0xFF
        dec     *0xA9
L_B0BD: clc
        adc     *0xA0
        sta     *0xA8
        lda     *0xA1
        adc     *0xA9
        sta     *0xA9
        lda     *0xBB
        and     #0x03
        beq     L_B0DF
        lsr     a
        beq     L_B0DA
        lda     #0x00
        bcc     L_B0E2
        sbc     *0xAC
        jmp     L_B0E2
L_B0DA: lda     *0xAC
        jmp     L_B0E2
L_B0DF: lda     *0xAC
        asl     a
L_B0E2: clc
        adc     #0x0A
        sta     *0xAC
        lsr     a
        lsr     a
        clc
        bit     *0xAC
        bpl     L_B0F8
        ora     #0xC0
        adc     *0xA8
        bcs     L_B0FE
        dec     *0xA9
        bcc     L_B0FE
L_B0F8: adc     *0xA8
        bcc     L_B0FE
        inc     *0xA9
L_B0FE: lsr     *0xA9
        ror     a
        lsr     *0xA9
        ror     a
        clc
        adc     *g_6D                   ; view_x
        cpx     #0x19
        bcc     L_B10B
        jmp     _ag_B173                ; B109 BCS car_x_from_lateral (unreachable with the 16 band tables)
L_B10B: adc     #0x3C
        ldy     *0xC4
        cpy     #0x02
        bcs     L_B120
        stx     *0xB7
        ldx     g_4C,y
        cpx     #0x97
        beq     L_B11E
        sec
        sbc     #0x03
L_B11E: ldx     *0xB7
L_B120: cmp     #0xE0
        bcc     L_B126
        lda     #0x00
L_B126: cmp     #0x78
        bcc     L_B12C
        lda     #0x77
L_B12C: clc
        adc     #0x3F
        sta     g_43,y
        lda     g_0B                    ; sky ^ 3: 0 lights, 1 lights in bands 0-4 (fog: hidden beyond), else none
        beq     L_B13D
        lsr     a
        bne     L_B147
        cpy     #0x05
        bcs     L_B14D
L_B13D: lda     g_62,y
        and     #0x11
        ora     #0x46
        sta     g_62,y
L_B147: lda     _T9116+9,y              ; tab_911F
        jmp     L_B15A
L_B14D: lda     #0x00                   ; hidden
        sta     g_43,y
        lda     #0x97
        cpy     #0x06
        bcc     L_B15A
        lda     #0x8E
L_B15A: sec
        sbc     *0xBB
        sta     g_53,y
        inc     *0xC4
        ldy     *0xC4
        lda     [*g_09],y               ; next band entry
        sta     *0xBB
        lsr     a
        lsr     a
        sta     *0xC0
        dec     *0xC0
        ldy     *0xBD
        jmp     _ag_B032                ; B170 JMP L_B032

; =====================================================================================================
; D33 even frame: the slopes $7D-$96 and the sum $A0:$A1 are the odd pass's (exact: $5E/$60 unchanged, road_live.s
; checks it); only $7C is recomputed with this frame's $6D: the pass's end $B05D -> $B0FE -> $B107 (X = $1A: C = 1)
; -> $B173.  $7C = (($A1:$A0) >> 2) + $6D + $59.
_rd_top_x::
        lda     *0xA1                   ; B05D
        sta     *0xA9
        lda     *0xA0
        lsr     *0xA9                   ; B0FE
        ror     a
        lsr     *0xA9
        ror     a
        clc
        adc     *g_6D
        sec                             ; B107 CPX #$19 (X = $1A): C = 1, BCS
        adc     #0x58                   ; B173
        sta     *0x7C
        rts

        .area _ROADINIT

; =====================================================================================================
; $B55B-$B562 (odd frames, in the Atari's shape code after the projection; road_live.s calls it after rd_markings):
; on hazard legs every object attribute $4C-$52 = tab_91C5[$32] (sub_9227: STA $004C,Y for Y = 6..0), so the
; projection's "-3 unless $4C = $97" test always applies there (docs/STAGE5_TRAFFIC_LIVE.md, live captures).
_tr_hazard_attr::
        ldx     g_32                    ; B55B LDX road_hazard
        beq     2$
        lda     _T91C5,x                ; B55F
        ldy     #0x06                   ; 9227
1$:     sta     g_4C,y
        dey
        bpl     1$
2$:     rts

; =====================================================================================================
; roadside step $B280-$B30E (even frames, after road_accumulate)
L_B30Fn: rts                            ; (= L_B30F, in branch range)
_tr_roadside::
        lda     g_5D                    ; B280 (tune: the Atari runs road_markings, not carried over)
        bne     L_B30Fn
        lda     *g_5F
        asl     a
        sta     *0xA4
        lda     g_2C
        sec
        sbc     *0xA4
        sta     g_2C
        bcs     L_B30Fn
        dec     g_6B
        lda     g_6B
        and     #0x07
        cmp     #0x07
        bne     L_B30Fn
        dec     g_6B
        lda     #0x00                   ; B29E-B2A6: missile rows $0B9C-$0BB8 cleared = no shape on screen until the
        sta     _rs_dst                 ;   placement writes one (roadside.s)
        lda     *0x7B                   ; obj_side ($7B: work area, own address)
        eor     #0xFF
        sta     *0x7B
        bit     g_20
        bpl     roadside_pick
        lda     g_20                    ; gas station due
        and     #0x01
        eor     #0x01
        sta     g_20
        ror     a
        ror     *0x7B
        ldy     #0x02
        bne     L_B2EC
roadside_pick:
        ldy     #0x00                   ; B2C1
        ldx     g_3D
        lda     #0xF8
        cpx     #0x06
        bcc     L_B2D3
        lda     #0xFC
        cpx     #0x0C
        bcc     L_B2D3
        lda     #0xFE
L_B2D3: sta     *0xA8
        jsr     _tr_random              ; B2D5 LDA RANDOM
        ldx     g_00
        cpx     #0x04
        bcc     L_B2E2
        cmp     *0xA8
        bcs     L_B2EC
L_B2E2: iny
        cmp     #0x10
        bcc     L_B2EC
        lda     g_30
        sbc     #0x06
        tay
L_B2EC: sty     g_21
        ldx     g_00
        lda     _T9116,y
        cpy     #0x03
        bne     L_B2FE
        jsr     _tr_random              ; B2F7 LDA RANDOM
        and     #0xF0
        ora     #0x08
L_B2FE: cpx     #0x04
        bcs     L_B304
        lda     #0x04
L_B304: sta     g_22
        lda     _T10F6,y
        sta     g_9F58                  ; B309/B30C STA $9F59 / $9F58
L_B30F: rts                             ; B30F placement: roadside.s _rs_place

; =====================================================================================================
; leg start, object part: sub_8000 $800E-$801A / $803E-$8043 / $8053-$8055, map_start_drive $BA1F-$BA28, $BA3D
_tr_leg::
        lda     #0x00
        sta     g_16                    ; radar_timer
        sta     g_17                    ; radar
        sta     g_6B
        sta     g_2C
        sta     _rs_dst                 ; the roadside object of the last leg is gone (coll.s / roadside.s)
        sta     g_24
        ldx     #0x06
1$:     sta     g_62,x
        dex
        bpl     1$
        lda     #0xC2
        sta     g_BDB6
        lda     _T93B7+7                ; BA1F LDA tab_93BE
        sta     g_ADD3
        lda     _T93B7+0x0E             ; BA25 LDA tab_93C5
        sta     g_ADD4
        lda     #0x10
        sta     g_11                    ; BA3F input_hold
        rts

        .area _FIXHI

; =====================================================================================================
; D16 / D34: RANDOM.  One 16-bit Galois LFSR (feedback $39, period 65,535), advanced 8 bits per byte read, shared by
; the 4 sites ($AD83, sub_83EF, $B2D5, $B2F7) as the Atari shares POKEY's counter.  Like LDA RANDOM: A = the byte,
; N/Z from it; X, Y, C, V kept.  Never touches the software generator $5A/$5B.
_tr_random::
        php
        sty     tr_rtmp
        ldy     #8
        lda     _tr_lfsr
1$:     asl     a
        rol     _tr_lfsr+1
        bcc     2$
        eor     #0x39
2$:     dey
        bne     1$
        sta     _tr_lfsr
        ldy     tr_rtmp
        plp
        ora     #0x00
        rts

; reset: seed the generator (any non-zero value; 0 would stick)
_tr_seed::
        lda     #0xE1
        sta     _tr_lfsr
        lda     #0xAC
        sta     _tr_lfsr+1
        rts
