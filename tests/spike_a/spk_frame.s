;
; spk_frame.s - prototype A frame logic (window B, after the band, like the Atari): one recorded trace
; frame per NES frame.  The palette shadow written here is uploaded by the next NMI, i.e. before the band
; that shows this state (run in window A it would lag the band by one frame).
;
; Stream format: tools/spike_a_gen.py (gen/spk_stream.s).  Even frames run the carried-over
; road_geometry + road_accumulate (atari_road.s) on the traced inputs, check the model checksum, then
; build jk[51] (the stable per-pair a0 the kernel reads; the Atari pair bytes are scratch on odd frames).
; Odd frames only point vp at the marking-variant row of the phase ($2B >> 4): the kernel picks the
; "marking on" nametable row per line from it (0 VRAM bytes).
;
; Probe hooks (tests/spike_a/measure_a.mjs): _spk_logic_begin/_end, _spk_geo_begin, _spk_acc_end,
; _spk_jk_begin, _spk_jk_end, _spk_odd_begin, _spk_odd_end, _spk_hz_begin/_end (horizon a0),
; _spk_pal_begin (palette until _spk_logic_end).
;
        .module spk_frame
        .globl  _spk_frame_logic, _spk_stream_reset
        .globl  _spk_stream, _spk_var, _spk_jk_build, _atari_geometry, _atari_accumulate
        .globl  __crt0_paletteShadow
        .globl  _spk_logic_begin, _spk_logic_end, _spk_geo_begin, _spk_acc_end, _spk_jk_begin, _spk_jk_end
        .globl  _spk_odd_begin, _spk_odd_end, _spk_hz_begin, _spk_hz_end, _spk_pal_begin

KH = 9                                  ; horizon a0 = 4*(lo-$63) - fine + KH (spike_a_layout: lay.KH)

        .area _ZP
_spk_sp::       .ds 2                   ; stream pointer
_spk_vp::       .ds 2                   ; VAR row of the current marking phase
_spk_ytmp::     .ds 1                   ; kernel temp
_spk_dummy::    .ds 1                   ; kernel `bit` target (3-cycle pad)
_spk_flags::    .ds 1
_spk_z5E::      .ds 1                   ; Atari $5E road_curve
_spk_z60::      .ds 1                   ; Atari $60 curve_dist
_spk_z6D::      .ds 1                   ; Atari $6D view_x
_spk_z26::      .ds 1                   ; Atari $26 road_x_ref (out)
_spk_z28::      .ds 1                   ; Atari $28 road_edge_flags (out)
_spk_z2B::      .ds 1                   ; Atari $2B mark_phase

        .area _BSS
_spk_jk::       .ds 51                  ; a0 per road pair (kernel: ldy _spk_jk+k)
_spk_jh::       .ds 1                   ; a0 of the horizon
_spk_ck::       .ds 1
_spk_err::      .ds 1                   ; model checksum mismatches
_spk_nframe::   .ds 2                   ; stream frame number of the state on screen
_spk_hold::     .ds 1                   ; tests: != 0 -> keep the frame
_spk_step::     .ds 1                   ; tests: frames to advance while held
_spk_ground::   .ds 1
_spk_road::     .ds 1

        .area _CODE

_spk_stream_reset::
        lda     #<_spk_stream
        sta     *_spk_sp
        lda     #>_spk_stream
        sta     *_spk_sp+1
        lda     #0xFF                   ; first frame read -> 0
        sta     _spk_nframe
        sta     _spk_nframe+1
        rts

; sp += A
spk_adv:
        clc
        adc     *_spk_sp
        sta     *_spk_sp
        bcc     1$
        inc     *_spk_sp+1
1$:     rts

_spk_frame_logic::
        lda     _spk_hold
        beq     _spk_logic_begin
        lda     _spk_step
        bne     0$
        rts
0$:     dec     _spk_step
_spk_logic_begin::
        ldy     #0
        lda     [*_spk_sp],y
        cmp     #0x01
        bne     1$
        jsr     _spk_stream_reset       ; end of stream: loop
        ldy     #0
        lda     [*_spk_sp],y
1$:     sta     *_spk_flags
        inc     _spk_nframe
        bne     2$
        inc     _spk_nframe+1
2$:     bit     *_spk_flags
        bpl     3$
        jmp     spk_odd
3$:     ; ---- even frame: $5E $60 $6D $BB ck
        iny
        lda     [*_spk_sp],y
        sta     *_spk_z5E
        iny
        lda     [*_spk_sp],y
        sta     *_spk_z60
        iny
        lda     [*_spk_sp],y
        sta     *_spk_z6D
        iny
        lda     [*_spk_sp],y
        sta     *0xBB
        iny
        lda     [*_spk_sp],y
        sta     _spk_ck
        lda     #6
        jsr     spk_adv
_spk_geo_begin::
        jsr     _atari_geometry
        jsr     _atari_accumulate
_spk_acc_end::
        ; verification only (not part of the port): checksum of $7C + the 51 pair positions
        lda     *0x7C
        ldx     #0x81
4$:     clc
        adc     *0x00,x
        inx
        inx
        cpx     #0xE7
        bne     4$
        cmp     _spk_ck
        beq     _spk_jk_begin
        inc     _spk_err
_spk_jk_begin::
        jsr     _spk_jk_build
_spk_jk_end::
        jmp     spk_tail

spk_odd:
_spk_odd_begin::
        ldy     #1
        lda     [*_spk_sp],y
        sta     *_spk_z2B
        asl     a                       ; vp = VAR + 64 * ($2B >> 4)
        asl     a
        and     #0xC0
        sta     *_spk_vp
        lda     *_spk_z2B
        rol     a
        rol     a
        rol     a
        and     #0x03
        clc
        adc     #>_spk_var
        sta     *_spk_vp+1
        lda     #2
        jsr     spk_adv
_spk_odd_end::

spk_tail:
_spk_hz_begin::
        ; ---- horizon: $0A0F, $07 -> jh
        lda     *_spk_flags
        and     #0x20
        beq     5$
        ldy     #0
        lda     [*_spk_sp],y
        sec
        sbc     #0x63
        asl     a
        asl     a
        sec
        iny
        sbc     [*_spk_sp],y
        clc
        adc     #KH
        sta     _spk_jh
        lda     #2
        jsr     spk_adv
5$:
_spk_hz_end::
_spk_pal_begin::
        ; ---- base palette: backdrop, P0 x3, ground, road
        lda     *_spk_flags
        and     #0x40
        beq     6$
        ldy     #0
        lda     [*_spk_sp],y
        sta     __crt0_paletteShadow+0
        iny
        lda     [*_spk_sp],y
        sta     __crt0_paletteShadow+1
        iny
        lda     [*_spk_sp],y
        sta     __crt0_paletteShadow+2
        iny
        lda     [*_spk_sp],y
        sta     __crt0_paletteShadow+3
        iny
        lda     [*_spk_sp],y
        sta     _spk_ground
        sta     __crt0_paletteShadow+4
        sta     __crt0_paletteShadow+7
        sta     __crt0_paletteShadow+10
        iny
        lda     [*_spk_sp],y
        sta     _spk_road
        sta     __crt0_paletteShadow+6
        sta     __crt0_paletteShadow+9
        sta     __crt0_paletteShadow+12
        lda     #6
        jsr     spk_adv
6$:     ; ---- zone band colours P1-P3 slot 2
        lda     *_spk_flags
        and     #0x10
        beq     7$
        ldy     #0
        lda     [*_spk_sp],y
        sta     __crt0_paletteShadow+5
        iny
        lda     [*_spk_sp],y
        sta     __crt0_paletteShadow+8
        iny
        lda     [*_spk_sp],y
        sta     __crt0_paletteShadow+11
        lda     #3
        jsr     spk_adv
7$:
_spk_logic_end::
        rts
