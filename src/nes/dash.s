;
; dash.s - Stage 4 layout L1: dashboard + message line (docs/NES_SCREEN_LAYOUT.md, docs/DASHBOARD_G4.md).
;
; Logic carried over from the Atari (PORTING_PLAN D8; docs/atari_disasm_a000_bfff.txt, spec 5a/5j), BCD rewritten
; without decimal mode (the 2A03 has none):
;   every frame (_ds_every):  $A8CA-$A8F8 overrev_check (rpm box blink, P3 HPOS), $A8FB-$A926 rpm needle target
;     $BB22 + rpm digits, $A929-$A95D fuel_burn, $A95F-$A97A low-fuel glyphs, $A97D-$A98B radar light,
;     $A9C1-$A9D4 timer tick (sub_844D), the fuel marker (M1 rule) and radar light (M0) as sprites, the message colour
;     (COLPF0 = frame_ctr, VBI $BF75).
;   _ds_distance: $AA20-$AA55 distance (miles to go + dist_frac), called by city.s _rd_city in the Atari's order
;     (D20; the gas sign is Stage 5).
;   dashboard frames (_ds_tail, parity DS_PARITY): $BA5A-$BBF8 dash_digits: timer digits, odometer rolling strip
;     offsets, rpm needle step ($BB21), mph needle step the short way ($BB5C), mph digits ($BBC9).
; Inputs: the rpm byte $AC (_ds_ac) and the gear $1F come from speed.s (Stage 5 step 1), the trigger = pad A (D17).
; PLACEHOLDERS until Stage 5: the message line choice (SELECT+up cycles the 16 lines; start: the attract line
;   "START" ENGINE), SELECT+down fuel -4, SELECT+B radar on/off, SELECT+START pump (road_live.s).  The ENGINE BLOWN
;   message and the beep are later Stage 5 steps.
;
; Rendering (D26: M1 square pixels in the user's layout, docs/DASHBOARD_SQUARE.md "As built"): the dashboard values
; are drawn by the generated units (gen/dash_gen.s, from tools/dash_relayout.py --runtime) as stripes in the queue
; _ds_q (VRAM address + 8 bytes: one bitplane of one CHR-RAM tile, or 8 nametable cells for the rpm-box blink);
; fuel marker (red in the bottom quarter of the tank) and radar light are sprites.  The low-fuel glyph is not drawn
; (D26); its $A95F flag is still computed.  The NMI drains at most
; DS_CAP stripes per vblank (_ds_drain).  A build only starts on an empty queue and publishes its end offset last,
; so a build that runs late (after the NMI) is simply drained by the following NMI.  Needles: rpm and mph units on
; alternate builds (D21: each needle redrawn at 15 Hz; the positions still step at the Atari's 30 Hz).
;
        .module dash
        .include    "global.s"
        .include    "chr_cfg.inc"

        .globl  _ds_every, _ds_tail, _ds_render, _ds_boot, _ds_drain, _ds_msgcol, _ds_distance
        .globl  _ds_every_end, _ds_dash_begin, _ds_dash_end, _ds_parity
        .globl  _ds_q, _ds_qn, _ds_qh, ds_qw, _ds_ac, _ds_hposp3, _ds_hposm0, _ds_msg_want, _ds_msg_cur
        .globl  _ds_msg_next, _ds_nframes, _ds_nbuilds, _ds_in_speed, _ds_in_bb22, _ds_built, _ds_skipped
        .globl  _ds_build_units, _ds_drawn, _ds_turn, _ds_msg_chr, _ds_msg_nt
        .globl  _ds_v_rpm, _ds_v_mph, _ds_v_blink, _ds_v_lowfuel, _ds_v_rpm0, _ds_v_rpm1
        .globl  _ds_v_mph0, _ds_v_mph1, _ds_v_mph2, _ds_v_timer0, _ds_v_timer1, _ds_v_timer2, _ds_v_timer3
        .globl  _ds_v_odo0, _ds_v_odo1, _ds_v_odo2, _ds_v_odo3
        .globl  _rd_pad, _rd_a2n, __crt0_paletteShadow
        .globl  DSC_DRAWN_N, DSC_SPR_PAL01, DSC_SPR_PAL02, DSC_SPR_PAL03, DSC_SPR_PAL11, DSC_SPR_PAL12, DSC_SPR_PAL13
        .globl  DSC_SPR_MARK_L, DSC_SPR_MARK_R, DSC_SPR_LIGHT, DSC_MARK_OAMY0, DSC_MARK_X, DSC_MARK_RED
        .globl  DSC_LIGHT_OAMY, DSC_LIGHT_X, DSC_MSG_VRAM, DSC_QLIM
        .globl  _T8C26, _T8C58, _T8C62, _T9173, _T9283
        .globl  g_02, g_5C, g_5F, g_2F, g_17, g_19, g_1B, g_1D, g_1F, g_20, g_23, g_37, g_38, g_39, g_3A, g_3E, g_6C
        .globl  g_BB22, g_BB4F, g_BBAB

; ---- the one switch for the dashboard frame (FEASIBILITY "Stage 4: Atari odd/even credits"): $80 = NES odd frames
;      (g_2F bit7 set: markings frame; DASHBOARD_G4 / extras budget), $00 = even frames (geometry: where the Atari's
;      dash_digits runs).  The NMI drain needs no change either way.
DS_PARITY = 0x80
DS_CAP    = 12                          ; stripes per NMI (12 x 102 cycles; see FEASIBILITY "dashboard + L1")
_ds_q     == 0x0600                     ; stripe queue $0600-$06EF (build.ps1: C/asm RAM must end below)

PAD_A     = 0x80
DSC_SPR_MARK_RL = 41                    ; -ChrBank 1: red fuel marker (colour 3) = $1000 pairs 20/21 (bank 0, road.c)
DSC_SPR_MARK_RR = 43
OAM       = 0x0200                      ; shadow OAM
OAM_MARK_L = OAM + 4                    ; entries 1-2: fuel marker (left 8 px, right 4 px), 3: radar light
OAM_MARK_R = OAM + 8
OAM_LIGHT  = OAM + 12
MSG_STRIPES = 48                        ; 24 slots x 2 planes (colour 3 = both planes)
MSG_PER_BUILD = 8                       ; message stripes per build (a new line takes 6 builds = 12 frames)

        .area _ZP
ds_qw::         .ds 1                   ; queue write offset (build)
_ds_qn::        .ds 1                   ; published end offset: the NMI drains [qh, qn)
_ds_qh::        .ds 1                   ; drain offset (NMI)
ds_cnt:         .ds 1                   ; NMI drain count
ds_t0:          .ds 1
ds_t1:          .ds 1
ds_t2:          .ds 1
ds_t3:          .ds 1
ds_mrow:        .ds 2                   ; message: current line in _ds_msg_nt
ds_mptr:        .ds 2                   ; message: tile pointer in _ds_msg_chr

        .area _BSS
_ds_ac::        .ds 1                   ; the Atari rpm byte $AC (low = high rpm), written by speed.s ($A72A)
_ds_hposp3::    .ds 1                   ; SMC $8F10: $40 rpm box shown, 0 hidden (blink)
_ds_hposm0::    .ds 1                   ; SMC $8F15: $C2 radar light shown, 0 off
_ds_msg_want::  .ds 1                   ; message line 0-15 (tools/dash_msg.py order; 14 = "START" ENGINE)
_ds_msg_cur::   .ds 1                   ; line being written / shown ($FF = none)
_ds_msg_next::  .ds 1                   ; next message stripe 0..48 (48 = complete)
_ds_nframes::   .ds 2                   ; dashboard frames (needle steps) run
_ds_nbuilds::   .ds 2                   ; queue builds done
_ds_in_speed::  .ds 1                   ; speed / $BB22 used by the last needle step (tests)
_ds_in_bb22::   .ds 1
_ds_built::     .ds 1                   ; stripes queued by the last build
_ds_skipped::   .ds 1                   ; builds skipped: queue still draining
_ds_v_lowfuel:: .ds 1                   ; $A95F low-fuel glyph flag, kept as carried over (D26: not drawn)

        .area _CODE

; =====================================================================================================
; every frame (from _rd_frame, after the colours)
_ds_every::
        ; (rpm _ds_ac = $AC and gear g_1F: speed.s _rd_speed, earlier in the frame)
        ; ---- A8CA overrev_check: Y = P3 HPOS ($40 box shown, 0 = blink phase off)
        ldy     #0x40
        bit     g_19
        bmi     19$
        ldx     #0
        lda     _ds_ac
        cmp     #0x1B
        bcs     18$
        lda     _rd_pad                 ; TRIG0 = 0 (pressed) <-> pad A (D17)
        and     #PAD_A
        beq     18$
        lda     g_1F
        cmp     #3
        bcs     18$
        lda     g_02
        and     #2
        bne     17$
        ldy     #0
17$:    ldx     g_19
        bmi     18$
        inx                             ; A8F0: reaching $80 = engine blown (beep, Stage 5)
18$:    stx     g_19
19$:    sty     _ds_hposp3
        ldx     #0
        cpy     #0x40
        bne     20$
        inx
20$:    stx     _ds_v_blink
        ; ---- A8FB: $BB22 = $54 - $AC (0 while pushing); rpm digits = BCD of 2 x min(., $31)
        lda     #0x54
        sec
        sbc     _ds_ac
        bit     g_1B
        bpl     21$
        lda     #0
21$:    sta     g_BB22
        cmp     #0x31
        bcc     22$
        lda     #0x31
22$:    tax
        lda     _T8C26,x
        tay
        lsr     a
        and     #0x78
        sta     _ds_v_rpm0
        tya
        asl     a
        asl     a
        asl     a
        and     #0x78
        sta     _ds_v_rpm1
        ; ---- A929 fuel_burn: every 32 frames fuel_sub -= $54 - min($AC,$40); borrow -> fuel -1
        bit     g_5C
        bpl     39$
        bit     g_20
        bvs     39$
        lda     *g_5F                   ; user rule: no fuel burn while stopped (speed 0)
        beq     39$
        lda     g_02
        and     #0x1F
        bne     39$
        lda     _ds_ac
        cmp     #0x41
        bcc     31$
        lda     #0x40
31$:    bit     g_1B
        bmi     39$
        sta     *ds_t0
        lda     #0x54
        sec
        sbc     *ds_t0
        sta     *ds_t0
        lda     g_1D
        sec
        sbc     *ds_t0
        sta     g_1D
        bcs     39$
        lda     g_23
        beq     39$
        bit     g_17
        bvs     39$
        dec     g_23
39$:    ; ---- A95F low-fuel glyphs: below 8 units, frame bit 3 clear
        lda     g_23
        cmp     #8
        ldx     #0
        bit     g_5C
        bpl     41$
        bcs     41$
        lda     g_02
        and     #8
        bne     41$
        inx
41$:    stx     _ds_v_lowfuel
        ; ---- A97D radar light: $C2 while radar (bit7) and frame bit 1
        ldx     #0
        bit     g_17
        bpl     42$
        lda     g_02
        lsr     a
        lsr     a
        bcc     42$
        ldx     #0xC2
42$:    stx     _ds_hposm0
        ; ---- A9C1 timer: -1 minute every 32 frames (player game, not at 0:00, not while a tune plays: $5D, the
        ;      Atari's drive_frame is skipped by tune_play; Stage 6 step 2a, flow.s)
        lda     g_5D
        bne     59$
        bit     g_5C
        bpl     59$
        lda     g_37
        ora     g_38
        beq     59$
        lda     g_02
        and     #0x1F
        bne     59$
        lda     g_37                    ; sub_844D
        bne     51$
        lda     #0x59
        sta     g_37
        lda     g_38
        jsr     bcd_dec
        sta     g_38
        jmp     59$
51$:    jsr     bcd_dec
        sta     g_37
59$:    ; ---- AA04 distance: moved to _ds_distance, called by city.s _rd_city in the Atari's order (D20)
        ; ---- D26 fuel marker (Atari M1 rule: one line per 2 fuel units, the vertical gauge of the user's layout):
        ;      2 x 8x16 sprites (8 + 4 px wide, 3 lines), in front of BG; sprite palette 1 (red) while fuel is in
        ;      the bottom quarter of the $2A tank (fuel < DSC_MARK_RED), else palette 0 (Atari yellow $1C)
        lda     g_23
        lsr     a
        sta     *ds_t0
        lda     #DSC_MARK_OAMY0
        sec
        sbc     *ds_t0
        sta     OAM_MARK_L+0
        sta     OAM_MARK_R+0
.if CHR_BAND_BANK
        ; Stage 5 step 3 (user 2026-12-05: the band owns all 4 sprite palettes): palette 0 only (restored on line 178 by
        ; the kernel tail); red = colour 3 of palette 0 through red copies of the marker tiles (road.c: $1000 pairs
        ; 20/21 of bank 0, pool indices)
        ldx     #0
        stx     OAM_MARK_L+2
        stx     OAM_MARK_R+2
        lda     #DSC_SPR_MARK_L
        ldx     #DSC_SPR_MARK_R
        ldy     g_23
        cpy     #DSC_MARK_RED
        bcs     70$
        lda     #DSC_SPR_MARK_RL
        ldx     #DSC_SPR_MARK_RR
70$:    sta     OAM_MARK_L+1
        stx     OAM_MARK_R+1
.else
        ldx     #0
        lda     g_23
        cmp     #DSC_MARK_RED
        bcs     70$
        inx                             ; palette 1 = red
70$:    stx     OAM_MARK_L+2
        stx     OAM_MARK_R+2
        lda     #DSC_SPR_MARK_L
        sta     OAM_MARK_L+1
        lda     #DSC_SPR_MARK_R
        sta     OAM_MARK_R+1
.endif
        lda     #DSC_MARK_X
        sta     OAM_MARK_L+3
        lda     #DSC_MARK_X + 8
        sta     OAM_MARK_R+3
        ; ---- radar light (Atari M0, $C2 / 0) inside its ring: 8x16 sprite behind BG
        lda     #0x20
        sta     OAM_LIGHT+2
        lda     #DSC_SPR_LIGHT
        sta     OAM_LIGHT+1
        lda     #DSC_LIGHT_X
        sta     OAM_LIGHT+3
        lda     #0xF0                   ; hidden
        ldx     _ds_hposm0
        beq     71$
        lda     #DSC_LIGHT_OAMY
71$:    sta     OAM_LIGHT+0
_ds_every_end::
        rts

; ---- AA20-AA55 distance: dist_frac += tab_9173[...] (BCD), carries -> miles to go x10 -= n (BCD).  Called from
;      city.s _rd_city between the $AA04 snapshot and the $AA7C skyline rise, as on the Atari.
_ds_distance::
        lda     *g_5F
        and     g_5C
        beq     69$
        ldy     #0
        cmp     #0x60
        bcc     61$
        sbc     #0x60
        iny
61$:    lsr     a
        lsr     a
        tax
        lda     _T9173,x
        sty     *ds_t3
        jsr     bcd_add_frac            ; A = dist_frac + A (BCD), C = carry
        sta     g_6C
        ldy     *ds_t3
        bcc     62$
        iny
62$:    sty     *ds_t0
        tya
        beq     69$
        lda     g_39
        jsr     bcd_sub_t0
        sta     g_39
        bcs     69$
        lda     g_3A
        bne     63$
        sta     g_39                    ; AA4B: floor at 0
        beq     69$
63$:    jsr     bcd_dec
        sta     g_3A
69$:    rts

_ds_parity::    .db     DS_PARITY       ; (tests)

; ---- BCD without decimal mode
; bcd_dec: A (BCD, > 0) - 1
bcd_dec:
        sec
        sbc     #1
        tax
        and     #0x0F
        cmp     #0x0A
        txa
        bcc     1$
        sbc     #6                      ; C = 1 from the cmp
1$:     rts
; bcd2bin: A (BCD) -> binary
bcd2bin:
        tax
        and     #0x0F
        sta     *ds_t2
        txa
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tax
        lda     *ds_t2
        clc
        adc     mul10,x
        rts
; bcd_add_frac: A + dist_frac (both BCD) -> A, C = carry (SED/CLC/ADC)
bcd_add_frac:
        jsr     bcd2bin
        sta     *ds_t1
        lda     g_6C
        jsr     bcd2bin
        clc
        adc     *ds_t1
        cmp     #100
        bcc     1$
        sbc     #100                    ; C stays 1
1$:     tax
        lda     bin2bcd,x
        rts
; bcd_sub_t0: A - ds_t0 (BCD) -> A, C = no borrow
bcd_sub_t0:
        jsr     bcd2bin
        sec
        sbc     *ds_t0
        bcs     1$
        adc     #100
        clc
1$:     tax
        lda     bin2bcd,x
        rts
mul10:  .db     0, 10, 20, 30, 40, 50, 60, 70, 80, 90
bin2bcd:
i = 0
.rept 100
        .db     ((i / 10) << 4) | (i % 10)
i = i + 1
.endm

; ---- message colour: BG2 slot 3 ($3F0B, shadow+9) above line 59 = COLPF0 = frame_ctr (Atari colour -> NES);
;      the sky colour while a new message is being written (no half-drawn text)
_ds_msgcol::
        lda     _ds_msg_next
        cmp     #MSG_STRIPES
        bcc     1$
        lda     g_02
        lsr     a
        tax
        lda     _rd_a2n,x
        sta     __crt0_paletteShadow+9
        rts
1$:     lda     __crt0_paletteShadow+0
        sta     __crt0_paletteShadow+9
        rts

; =====================================================================================================
; end of every frame: dashboard frame on the DS_PARITY frames (dash_digits + queue build)
_ds_tail::
        lda     *g_2F
        and     #0x80
        cmp     #DS_PARITY
        beq     ds_dash
        rts
ds_dash:
_ds_dash_begin::
        inc     _ds_nframes
        bne     0$
        inc     _ds_nframes+1
0$:     jsr     ds_values
        jsr     _ds_render
_ds_dash_end::
        rts

; ---- $BA5A dash_digits (the HPOS / shape copies are the generated units' job)
ds_values:
        bit     g_5C                    ; BA5A: timer digits, player game only
        bpl     1$
        lda     g_38
        lsr     a
        and     #0x78
        sta     _ds_v_timer0
        lda     g_38
        asl     a
        asl     a
        asl     a
        and     #0x78
        sta     _ds_v_timer1
        lda     g_37
        lsr     a
        and     #0x78
        sta     _ds_v_timer2
        lda     g_37
        asl     a
        asl     a
        asl     a
        and     #0x78
        sta     _ds_v_timer3
1$:     ; BA90 odometer: strip offsets (digit * 8 + roll) of hundreds, tens, units, tenths
        lda     g_39
        and     #0x0F
        sta     *ds_t0                  ; $AB tenths digit
        asl     a
        asl     a
        asl     a
        sta     *ds_t1                  ; $A7
        lda     g_6C
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tax
        lda     _T8C58,x
        clc
        adc     *ds_t1
        sta     _ds_v_odo3
        lda     g_39
        and     #0xF0
        sta     *ds_t2                  ; $AC units digit << 4
        lsr     a
        ldx     *ds_t0
        clc
        adc     _T8C62,x
        sta     _ds_v_odo2
        lda     g_3A
        and     #0x0F
        sta     *ds_t3                  ; $AA tens digit
        asl     a
        asl     a
        asl     a
        bit     g_3E
        bmi     2$
        ldx     *ds_t2
        cpx     #0x90
        bne     2$
        ldx     *ds_t0
        clc
        adc     _T8C62,x
2$:     sta     _ds_v_odo1
        lda     g_3A
        and     #0xF0
        lsr     a
        bit     g_3E
        bmi     3$
        ldx     *ds_t3
        cpx     #9
        bne     3$
        ldx     *ds_t2
        cpx     #0x90
        bne     3$
        ldx     *ds_t0
        clc
        adc     _T8C62,x
3$:     sta     _ds_v_odo0
        ; BB21 rpm needle: target $BB22 >> 1 (0 while pushing), +-1 per update, drawn clamped to $24
        lda     g_BB22
        sta     _ds_in_bb22
        lsr     a
        bit     g_1B
        bpl     4$
        lda     #0
4$:     cmp     g_BB4F
        beq     6$
        bcc     5$
        inc     g_BB4F
        jmp     6$
5$:     dec     g_BB4F
6$:     lda     g_BB4F
        cmp     #0x24
        bcc     7$
        lda     #0x24
7$:     sta     _ds_v_rpm
        ; BB5C mph needle: target (speed >> 2) + $1A mod $2C, one step the short way (split at $16)
        lda     *g_5F
        sta     _ds_in_speed
        lsr     a
        lsr     a
        clc
        adc     #0x1A
        cmp     #0x2C
        bcc     11$
        sbc     #0x2C
11$:    ldx     g_BBAB
        cmp     g_BBAB
        beq     16$
        bcc     13$
        cmp     #0x16
        bcc     12$
        cpx     #0x16
        bcc     14$
12$:    inc     g_BBAB
        jmp     15$
13$:    cmp     #0x16
        bcs     14$
        cpx     #0x16
        bcs     12$
14$:    dec     g_BBAB
        bpl     15$
        lda     #0x2B
        sta     g_BBAB
15$:    lda     g_BBAB
        cmp     #0x2C
        bcc     151$
        sbc     #0x2C
151$:   sta     g_BBAB
16$:    lda     g_BBAB
        sta     _ds_v_mph
        ; BBC9 mph digits: hundreds = speed div $32, then BCD of 2 x the rest
        ldx     #0
        lda     *g_5F
        cmp     #0x32
        bcc     21$
        sbc     #0x32
        inx
        cmp     #0x32
        bcc     21$
        sbc     #0x32
        inx
21$:    tay
        txa
        asl     a
        asl     a
        asl     a
        sta     _ds_v_mph0
        lda     _T8C26,y
        tay
        lsr     a
        and     #0x78
        sta     _ds_v_mph1
        tya
        asl     a
        asl     a
        asl     a
        and     #0x78
        sta     _ds_v_mph2
        rts

; =====================================================================================================
; queue build: dirty dashboard units (needle of this turn first), then message stripes, up to DS_QLIM.
; Only on an empty queue: otherwise the units stay dirty and are taken next time.
_ds_render::
        lda     *_ds_qh
        cmp     *_ds_qn
        bcs     1$
        inc     _ds_skipped
        rts
1$:     lda     #0
        sta     *_ds_qn                 ; qn first: an NMI in between sees qh >= qn (nothing to drain)
        sta     *_ds_qh
        sta     *ds_qw
        jsr     _ds_build_units         ; gen/dash_gen.s (bank 0)
        jsr     ds_msg_units
        lda     *ds_qw
        sta     *_ds_qn                 ; publish
        ldx     #0
2$:     cmp     #0
        beq     3$
        sec
        sbc     #10
        inx
        bne     2$
3$:     stx     _ds_built
        lda     _ds_turn
        eor     #1
        sta     _ds_turn
        inc     _ds_nbuilds
        bne     4$
        inc     _ds_nbuilds+1
4$:     rts

; ---- message line: on a change, the 24 slots x 2 planes (text = colour 3) are queued over the next builds
ds_msg_units:
        lda     _ds_msg_want
        cmp     _ds_msg_cur
        beq     2$
        sta     _ds_msg_cur
        lda     #0
        sta     _ds_msg_next
        lda     #<_ds_msg_nt            ; row = _ds_msg_nt + 24 * line
        sta     *ds_mrow
        lda     #>_ds_msg_nt
        sta     *ds_mrow+1
        ldx     _ds_msg_cur
        beq     2$
1$:     lda     *ds_mrow
        clc
        adc     #24
        sta     *ds_mrow
        bcc     11$
        inc     *ds_mrow+1
11$:    dex
        bne     1$
2$:     lda     #MSG_PER_BUILD
        sta     *ds_t3
4$:     ldx     _ds_msg_next
        cpx     #MSG_STRIPES
        bcc     5$
        rts
5$:     lda     *ds_qw
        cmp     #DSC_QLIM
        bcc     6$
        rts
6$:
        ; VRAM = DSC_MSG_VRAM + 8 * stripe (slot = stripe >> 1, plane = stripe & 1)
        lda     #0
        sta     *ds_t1
        txa
        asl     a
        asl     a
        asl     a
        rol     *ds_t1
        clc
        adc     #<DSC_MSG_VRAM
        sta     *ds_t0
        lda     *ds_t1
        adc     #>DSC_MSG_VRAM
        ldx     *ds_qw
        sta     _ds_q,x
        lda     *ds_t0
        sta     _ds_q+1,x
        ; tile = row[slot]; data = _ds_msg_chr + 8 * tile
        lda     _ds_msg_next
        lsr     a
        tay
        lda     [*ds_mrow],y
        sta     *ds_mptr
        lda     #0
        asl     *ds_mptr
        rol     a
        asl     *ds_mptr
        rol     a
        asl     *ds_mptr
        rol     a
        sta     *ds_mptr+1
        lda     *ds_mptr
        clc
        adc     #<_ds_msg_chr
        sta     *ds_mptr
        lda     *ds_mptr+1
        adc     #>_ds_msg_chr
        sta     *ds_mptr+1
        ldy     #0
        lda     [*ds_mptr],y
        sta     _ds_q+2,x
        iny
        lda     [*ds_mptr],y
        sta     _ds_q+3,x
        iny
        lda     [*ds_mptr],y
        sta     _ds_q+4,x
        iny
        lda     [*ds_mptr],y
        sta     _ds_q+5,x
        iny
        lda     [*ds_mptr],y
        sta     _ds_q+6,x
        iny
        lda     [*ds_mptr],y
        sta     _ds_q+7,x
        iny
        lda     [*ds_mptr],y
        sta     _ds_q+8,x
        iny
        lda     [*ds_mptr],y
        sta     _ds_q+9,x
        txa
        clc
        adc     #10
        sta     *ds_qw
        inc     _ds_msg_next
        dec     *ds_t3
        beq     9$
        jmp     4$
9$:     rts

; =====================================================================================================
; NMI (vblank, display on): at most A stripes from the queue.  ~102 cycles per stripe.  Also used at boot with
; the display off.  PPUCTRL increment must be +1 (the NMI sets it before the palette).
_ds_drain::
        sta     *ds_cnt
        ldx     *_ds_qh
        cpx     *_ds_qn
        bcs     9$
1$:     lda     _ds_q,x
        sta     PPUADDR
        lda     _ds_q+1,x
        sta     PPUADDR
        lda     _ds_q+2,x
        sta     PPUDATA
        lda     _ds_q+3,x
        sta     PPUDATA
        lda     _ds_q+4,x
        sta     PPUDATA
        lda     _ds_q+5,x
        sta     PPUDATA
        lda     _ds_q+6,x
        sta     PPUDATA
        lda     _ds_q+7,x
        sta     PPUDATA
        lda     _ds_q+8,x
        sta     PPUDATA
        lda     _ds_q+9,x
        sta     PPUDATA
        txa
        clc
        adc     #10
        tax
        cpx     *_ds_qn
        dec     *ds_cnt                 ; (C kept: queue end) every drained stripe counts
        bcs     8$
        bne     1$
8$:     stx     *_ds_qh
9$:     lda     *ds_cnt                 ; A = budget left (cap - stripes drained): the skyline upload uses it
        rts

; =====================================================================================================
; boot (display off, after rd_reset): values of the start state, every unit and the message drawn directly
_ds_boot::
        lda     #0xFF
        ldx     #DSC_DRAWN_N - 1
1$:     sta     _ds_drawn,x
        dex
        bpl     1$
        sta     _ds_msg_cur
        lda     #14                     ; PLACEHOLDER: the attract line "START" ENGINE
        sta     _ds_msg_want
        lda     #MSG_STRIPES
        sta     _ds_msg_next
        lda     #0
        sta     _ds_turn
        sta     *_ds_qn
        sta     *_ds_qh
        sta     _ds_skipped
        sta     _ds_nframes
        sta     _ds_nframes+1
        sta     _ds_nbuilds
        sta     _ds_nbuilds+1
        lda     _rd_pad                 ; the pad is not read yet: no trigger
        pha
        lda     #0
        sta     _rd_pad
        jsr     _ds_every
        pla
        sta     _rd_pad
        jsr     ds_values
        ldy     #16                     ; both needle turns + the message (8 stripes per build): direct builds
2$:     tya
        pha
        jsr     _ds_render
        lda     #255
        jsr     _ds_drain
        pla
        tay
        dey
        bne     2$
        lda     #0
        sta     _ds_nbuilds
        sta     _ds_nbuilds+1
        ; sprite palettes 0 / 1 (shadow $3F11-$3F13 / $3F15-$3F17): fuel marker yellow / red, radar light
        lda     #DSC_SPR_PAL01
        sta     __crt0_paletteShadow+13
        lda     #DSC_SPR_PAL02
        sta     __crt0_paletteShadow+14
.if CHR_BAND_BANK
        lda     #DSC_SPR_PAL11          ; palette 0 colour 3 = the red marker (the kernel tail writes the same on line 178)
.else
        lda     #DSC_SPR_PAL03
.endif
        sta     __crt0_paletteShadow+15
        lda     #DSC_SPR_PAL11
        sta     __crt0_paletteShadow+16
        lda     #DSC_SPR_PAL12
        sta     __crt0_paletteShadow+17
        lda     #DSC_SPR_PAL13
        sta     __crt0_paletteShadow+18
        rts
