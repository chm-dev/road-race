;
; speed.s - Stage 5 step 1: speed / throttle / coast / brake / gears / off road / over-rev input side.
; Code in bank 0 (_ROADINIT: mapped at all times in the main thread), called from _rd_frame (road_live.s) after the
; rng step and before _rd_city, in the Atari's order (docs/STAGE5_SPEED_RE.md section 1).
;
; Carried over from the Atari almost line by line (PORTING_PLAN D8; docs/atari_disasm_a000_bfff.txt, _8000_9fff,
; _4000_7fff), checked against tools/atari_speed_model.py by tests/host_speed.ps1 (host 6502 run of the built ROM):
;   $A306-$A317  off-road test (sub_8463 |$3F-$26| >= #$29 -> $25 = $FF, stick_bits $CA bit5 cleared)
;   $A578-$A5AB  car_dead_check (fuel 0 or $19 bit7: dead coast, decel per 16 frames, then push state)
;   $A72A-$A795  rpm $AC (-> _ds_ac) + lug override
;   $A797-$A8C8  attract creep / police / pump / dead coast / push (sub_7B50 + offroad_gate) / shift lock / manual
;                upshift / throttle / coast / brake / off road / clamp
;   $83A0 auto_gear, $8435 offroad_gate, $7B50 push
; $A8CA overrev_check, $BB22 and the rpm digits stay in dash.s _ds_every (later in the frame: nothing in between
; writes their inputs _ds_ac, TRIG0, $1F, $02, $19, $1B).
; NES deviations (no behaviour change): PORTA = _rd_porta, TRIG0 = pad A (_rd_pad bit7: pressed = 1, the Atari's 0),
; the SMC rpm lookup LDA $14xx,Y = _T1400 + tab_10A6[gear] + (speed & tab_9373[gear]) (max $62, no carry).
; Stage 7: the driving sound of channel 1 is stored at the Atari's own points into the virtual POKEY of snd.s
; (_snd_pk+0, +1 = AUDF1, AUDC1): $A743-$A761 skid,
; $A77C / $A792 / $A7EE engine pitch, $A891 off-road / push noise, $A8A1 brake, $A8B3-$A8BF VOL (snow halving, $5C).
; $A7 holds the distortion bits as on the Atari.  Channel 2 ($A6D2) is computed at the end of the frame by snd.s.
; $A8F4 beep $03 = #$8F is dash.s _ds_every.  Checked against tools/atari_sound_model.py and the re_snd_* captures by
; tools/host_sound.py.
; Stage 5 step 4: collisions $A319-$A39E (coll.s, called from L_A317) and the skid tick $A5AD (at L_A5AD).
; NOT carried over (later steps): $A572 timer-0:00 gate (timer_out), $03 beep.  Car x $3F / steering mask $27: _rd_car_x
; below ($B177-$B1D8).
;
        .module speed

        .globl  _rd_speed, _rd_speed_end, _rd_speed_leg, _rd_car_x
        .globl  _rd_pad, _rd_porta, _ds_ac, _T1400, _tr_leg
        .globl  g_02, g_3F, g_26, g_5F, g_1F, g_19, g_1B, g_20, g_23, g_5C, g_5D, g_69, g_29, g_27, g_5E
        .globl  g_1E, g_12, g_25, g_2A, g_1C, g_15
        .globl  _coll_call, g_02
        .globl  _snd_pk, g_77, _rd_a6d2, _rd_eng

        .area _ROADINIT

; =====================================================================================================
; leg start (boot = rd_reset, PLACEHOLDER SELECT+A leg = city.s _rd_leg_state): sub_8000 $8014/$8022 zeroes
; $1F $5F $69 $1C $15 $29 (and $16 $17: not here, radar is the police stage; $34 $5D: city.s), map_start_drive $BA3D: $12 = #$10
; ($11 too: collisions, step 2).  rpm byte = the speed-0 value (#$52) so the boot dashboard shows idle.
_rd_speed_leg::
        lda     #0
        sta     g_1F
        sta     *g_5F
        sta     g_69
        sta     g_1C
        sta     g_15
        sta     g_29                    ; $801C car_lateral: the car starts centred ($3F follows next frame)
        lda     #0x10
        sta     g_12
        lda     #0x52
        sta     _ds_ac
        jmp     _tr_leg                 ; objects / radar / hazard table / input_hold (traffic.s, step 2)

; =====================================================================================================
_rd_speed::
        lda     g_3F                    ; A306 JSR sub_8463: |car x - road x ref| (one's complement if negative)
        sec
        sbc     *g_26
        bcs     1$
        eor     #0xFF
1$:     ldx     #0x00                   ; A309
        cmp     #0x29
        bcc     L_A317
        ldx     #0xFF
        lda     *0xCA                   ; A311 off road: stick "down" for coast_or_brake
        and     #0xDF
        sta     *0xCA
L_A317: stx     g_25
        jsr     _coll_call              ; A319-A39E collisions (coll.s, PRG bank 5 through the _FIXHI trampoline)
        ; ---- A578 car_dead_check: tune off, player game
        lda     g_5D
        bne     L_A5AD
        bit     g_5C
        bpl     L_A5AD
        lda     g_19                    ; A580
        bmi     L_A588
        lda     g_23
        bne     L_A5AD
L_A588: lda     *g_5F
        beq     L_A5A1
        bit     g_1B
        bmi     L_A5A1
        lda     g_1B                    ; moving: dead coast, -1 every 16 frames
        ora     #0x40
        sta     g_1B
        lda     g_02
        and     #0x0F
        bne     L_A5AD
        dec     *g_5F
        jmp     L_A5AD
L_A5A1: lda     #0x00                   ; stopped (or pushing): gear 0, push state
        sta     g_1F
        lda     g_1B
        and     #0xBF
        ora     #0x80
        sta     g_1B
L_A5AD:
        ; A5AD skid tick (every 8 frames; every path of car_dead_check arrives here): $69 low nibble counts down, then the
        ; skid ends.  A5BF tod, A603 tune: not carried over
        lda     g_02                    ; frame_ctr & 7
        and     #0x07
        bne     tk_done
        lda     g_69
        and     #0x0F
        bne     tk_dec
        sta     g_69                    ; A = 0: skid over
        beq     tk_done
tk_dec: dec     g_69
tk_done:
_rd_a6d2::                              ; $A6D2: where the Atari computes channel 2 (snd.s snd_road_rule; tests)
_rd_eng::                               ; $A72A
        ; ---- A72A rpm $AC
        ldx     g_1F
        lda     *g_5F
        bne     L_A734
        lda     #0x52
        bne     L_A741
L_A734: and     sp_9373,x               ; A734 / A737-A73E SMC: LDA $1400 + tab_10A6[gear],Y
        clc
        adc     sp_10A6,x
        tay
        lda     _T1400,y
L_A741: sta     _ds_ac
        lda     g_69                    ; A743 skid: rpm without the lug override, nothing else runs
        beq     L_A77A
        bmi     1$                      ; A747-A761 skid sound: Y = volume, X = pitch, A = distortion
        ldy     #0x0F                   ; hazard hit
        ldx     #0x1A
        lda     #0x20
        bne     3$
1$:     and     #0x0F
        cmp     #0x09
        bcc     2$
        tay                             ; fade: volume n, pitch n ^ $0F
        eor     #0x0F
        tax
        lda     #0x00
        beq     3$
2$:     ldy     #0x05
        ldx     #0x0A
        lda     #0xC0
3$:     sta     *0xA7
        stx     _snd_pk+0
        lda     g_02                    ; $78 = frame parity
        and     #0x01
        ora     _snd_pk+0
        sta     _snd_pk+0               ; A754
        tya                             ; not halved on snow
        and     g_5C
        and     #0x0F
        ora     *0xA7
        sta     _snd_pk+1               ; A75E
        jmp     L_A8C2
L_A77A: lda     #0x20                   ; A77F distortion of the engine
        sta     *0xA7
        lda     _ds_ac                  ; A77A AUDF1 = rpm
        sta     _snd_pk+0
        txa                             ; A785
        beq     L_A797
        lda     *g_5F
        cmp     sp_1098,x
        bcs     L_A797
        lda     sp_10B5,x               ; A78F lug rpm
        sta     _ds_ac
        sta     _snd_pk+0               ; A792
L_A797: bit     g_5C                    ; A797 attract: creep to #$46
        bmi     L_A7B2
        lda     #0x46
        cmp     *g_5F
        bcs     L_A7A4
L_A7A1: lda     #0x20                   ; A8B9 with $5C = 0: AUDC1 = $20
        sta     _snd_pk+1
        jmp     L_A8C2
L_A7A4: lda     g_02
        and     #0x07
        bne     L_A7A1
        inc     *g_5F
        jsr     sp_auto_gear
        jmp     L_A7A1
L_A7B2: bit     g_15                    ; police stop -> brake / off-road path
        bpl     L_A7B9
        jmp     L_A86D
L_A7B9: bit     g_20                    ; at the pump: nothing
        bvs     L_A7D1
        bit     g_1B                    ; dead and coasting
        bvc     L_A7C4
        jmp     coast_or_brake
L_A7C4: bpl     L_A7D5                  ; pushing
        jsr     sp_7B50
        jsr     sp_offroad_gate         ; A7C9
        bcs     L_A7D1
        jmp     snd_noise               ; A7CE
L_A7D1: jmp     snd_v0                  ; A7D1: volume 0 (pump, push, dead engine)
L_A7D5: lda     g_12                    ; shift lock
        beq     L_A7DE
        dec     g_12
        jmp     throttle
L_A7DE: lda     _rd_porta               ; A7DE PORTA: exactly up
        and     #0x0F
        cmp     #0x0E
        bne     throttle
        bit     _rd_pad                 ; A7E7 TRIG0
        bpl     L_A7F5
        lda     #0x13                   ; A7EC fire held: no shift, rpm forced high
        sta     _ds_ac
        sta     _snd_pk+0               ; A7EE
        bne     throttle
L_A7F5: lda     #0x2A                   ; fire released: lock 42 frames, gear +1 below 3
        sta     g_12
        lda     g_1F
        cmp     #0x03
        bcs     throttle
        inc     g_1F
throttle:                               ; A801
        bit     _rd_pad
        bmi     L_A809
        jmp     coast_or_brake
L_A809: lda     *g_5F
        bit     g_25
        bpl     L_A820
        cmp     #0x12                   ; off road: hold at #$12 / #$13
        beq     L_A817
        cmp     #0x13
        bne     L_A81E
L_A817: jsr     sp_offroad_gate
        bcc     1$
        jmp     snd_v7                  ; A81A
1$:     jmp     snd_noise               ; A81C
L_A81E: bcs     coast_or_brake          ; above #$13: off-road slow
L_A820: cmp     #0x78                   ; absolute cap
        bcc     L_A827
        jmp     snd_v7                  ; A824: at the cap the engine is quieter
L_A827: lda     *g_5F                   ; A827
        ldy     #0x0F                  ; A829 accelerating: full volume
        ldx     g_1F
        beq     L_A834
        cmp     sp_109B,x
        bcc     L_A856                  ; lugging
L_A834: lda     g_02                    ; every 4 frames below the gear's cap
        and     #0x03
        bne     L_A853
        lda     *g_5F
        cmp     sp_109C,x
        bcs     L_A853
        adc     sp_108C,x               ; A841 (C = 0)  -> $AB
        clc                             ; A846-A851: $1E += $AB, carry -> speed + 1
        adc     g_1E
        sta     g_1E
        bcc     L_A853
        inc     *g_5F
L_A853: jmp     snd_vol                 ; A8B3 (Y = $0F from $A829)
L_A856: lda     g_02                    ; lugging: +1 every 16 frames
        and     #0x0F
        bne     L_A853
        inc     *g_5F
        bne     L_A853
coast_or_brake:                         ; A860
        lda     *0xCA
        and     #0x20
        beq     L_A86D
        bit     g_1B                    ; A866 coast; a dead engine is silent
        bvs     snd_v0
        bvc     snd_v7
L_A86D: bit     g_25
        bmi     L_A877
        lda     *g_5F
        beq     snd_v7
        bne     L_A8A1
L_A877: jsr     sp_offroad_gate         ; off road
        ldy     #0x07                   ; A87A-A87E: volume 0 if $1B != 0 (C kept)
        lda     g_1B
        beq     1$
        ldy     #0x00
1$:     bcs     snd_vol
        lda     *g_5F
        cmp     #0x14
        bcs     L_A88D
        bit     _rd_pad                 ; A888 TRIG0: fire held below #$14 -> no loss
        bmi     snd_noise
L_A88D: dec     *g_5F
        dec     *g_5F
snd_noise:                              ; A891 off road / push scrape: pitch from the speed (after the -2)
        lda     *g_5F
        lsr     a
        lsr     a
        lsr     a
        eor     #0x0F
        clc
        adc     #0x1F
        sta     _snd_pk+0
        lda     #0x80
        sta     *0xA7
        ldy     #0x0F
        bne     snd_vol
L_A8A1: jsr     sp_auto_gear            ; brake: gear from the speed before the -1
        dec     *g_5F
        lda     g_02                    ; A8A6 AUDF1 = $0A | $78
        and     #0x01
        ora     #0x0A
        sta     _snd_pk+0
        lda     #0xC0
        sta     *0xA7
        ldy     #0x08
        bne     snd_vol
snd_v0: ldy     #0x00
        beq     snd_vol
snd_v7: ldy     #0x07
snd_vol:                                ; A8B3 VOL: Y = POKEY volume
        tya
        bit     g_77                    ; snow: half the volume (the previous frame's $77, as the Atari)
        bvc     1$
        lsr     a
1$:     and     g_5C
        and     #0x0F
        ora     *0xA7                   ; A8BD distortion
        sta     _snd_pk+1
L_A8C2: lda     *g_5F                   ; A8C2 clamp
        bpl     _rd_speed_end
        lda     #0x00
        sta     *g_5F
_rd_speed_end::
        rts

; =====================================================================================================
; $B177-$B1D8 car_x_from_lateral: car x $3F from the lateral position $29, clamped $38..$B8; $27 = steering mask
; ($FF; 0 in attract; 0 at a clamp while the stick pushes further out, unless the curve pushes back).  On the Atari it
; runs every frame (both parities) at the end of the geometry pass ($AF85 -> $B109 -> $B173), after scene_colours and
; before $B1D9; a playing tune ($5D, $ACFC JMP drive_tail) skips it.  NES: from _rd_frame after rd_curve, before the
; $B1D9 band pointer step.  Read next frame by $A306 (off road), steer_input ($AB30 $3F, $AB4B.. $27).
; ($B173 ADC #$58 / STA $7C belongs to the geometry: atari_road.s.)  Validated by tools/host_car_x.py (live traces).
_rd_car_x::
        lda     g_5D
        bne     L_B1D8
        clc                             ; B177
        lda     g_29
        adc     #0x81
        lsr     a                       ; JSR lsr4
        lsr     a
        lsr     a
        lsr     a
        sta     *0xA8
        lda     g_29
        clc
        adc     #0x80
        lsr     a
        clc
        adc     *0xA8
        eor     #0xFF
        adc     #0x5D
        clc
        adc     #0x5F
        tax
        lda     _rd_porta               ; B192 PORTA
        sta     *0xAB
        ldy     #0xFF
        bit     g_5C
        bmi     L_B19E
        iny
L_B19E: cpx     #0x38
        bcs     L_B1B7
        ldx     #0x38                   ; left clamp
        and     #0x08
        beq     L_B1CD
        iny
        lda     *0xAB
        and     #0x04
        beq     L_B1CD
        bit     *g_5E
        bmi     L_B1CD
        bvc     L_B1CD
        bvs     L_B1CC
L_B1B7: cpx     #0xB8
        bcc     L_B1CD
        ldx     #0xB8                   ; right clamp
        and     #0x04
        beq     L_B1CD
        iny
        lda     *0xAB
        and     #0x08
        beq     L_B1CD
        bit     *g_5E
        bpl     L_B1CD
L_B1CC: dey
L_B1CD: stx     g_3F
        sty     g_27
        lda     #0x00
        sta     *0xAB
        ldy     #0x06
        sty     *0xC4
L_B1D8: rts

; ---- $83A0 auto_gear: gear = gear_by_speed[speed >> 4]
sp_auto_gear:
        lda     *g_5F
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tax
        lda     sp_9283,x
        sta     g_1F
        rts

; ---- $8435 offroad_gate: auto_gear, $2A -= (speed ? speed + $10 : 0); C = no borrow
sp_offroad_gate:
        jsr     sp_auto_gear
        lda     *g_5F
        beq     1$
        clc
        adc     #0x10
1$:     sta     *0xA8
        lda     g_2A
        sec
        sbc     *0xA8
        sta     g_2A
        rts

; ---- $7B50 push: -1 every 32 frames; trigger press edge -> +1 below #$10; released -> latch off, gear 0
sp_7B50:
        lda     g_02
        and     #0x1F
        bne     1$
        dec     *g_5F
1$:     bit     _rd_pad                 ; 7B58 TRIG0
        bpl     3$
        bit     g_1C
        bmi     4$
        lda     *g_5F
        cmp     #0x10
        bcs     2$
        inc     *g_5F
2$:     lda     #0x80
        sta     g_1C
        bne     4$
3$:     lda     #0x00
        sta     g_1C
        sta     g_1F
4$:     rts

; ---- tables (Atari ROM image; tools/atari_speed_model.py `tables` checks them against the image)
sp_1098:                                ; $1098-$109F: tab_1098 (lug rpm below), tab_109B (lug band top) = +3,
        .db     0xF3, 0x10, 0x20        ;   tab_109C (per-gear cap) = +4, overlapping as on the Atari
sp_109B:
        .db     0x40
sp_109C:
        .db     0x0F, 0x1F, 0x3F, 0x7F
sp_108C:        .db     0xE0, 0xC0, 0x80, 0x60          ; accel add
sp_10A6:        .db     0x4C, 0x4A, 0x38, 0x23          ; rpm table offset in page $14
sp_10B5:        .db     0x46, 0x2A, 0x3C, 0x52          ; lug rpm
sp_9373:        .db     0x0F, 0x0F, 0x1F, 0x3F          ; speed mask for the rpm index
sp_9283:        .db     0, 1, 2, 2, 3, 3, 3, 3, 0, 0, 0, 0, 0, 0, 0, 0   ; gear_by_speed (16: speed $FF while pushing)
