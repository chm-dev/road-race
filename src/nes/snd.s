;
; snd.s - Stage 7: sound.  docs/STAGE7_SOUND_DESIGN.md (NES side), docs/STAGE7_SOUND_RE.md (the original),
; docs/STAGE7_SOUND_BUILD.md (as built).  Step a: virtual POKEY, converter, APU, engine, message-line writer.
;
; The game writes eight virtual POKEY bytes _snd_pk (AUDF1 AUDC1 .. AUDF4 AUDC4), as the Atari writes $D200-$D207:
; registers keep their value until rewritten.  Once per logic frame, at the end of _rd_frame (main thread), mode 2
; adds the frame's non-driving sound and converts the eight bytes to the 2A03.  The converter is checked against
; tools/nes_sound_render.py convert() by tools/host_sound.py.
;
; PRG bank 3 (_CODE_3), after the skyline records of gen/sky_data.s: build.ps1 links this file after gen/*.s and
; checks that the records did not move (gen/sky_tab.s holds their absolute addresses).
; Entered ONLY through the fixed-bank trampolines: _snd_call (init), _snd_frame_call (end of the logic frame) and
; _snd_msg_call (message stripes); the last two from bank 0 code only.
;
; Channel 1 is set by speed.s; channel 2 by snd_road_rule ($A6D2) at the END of a driving frame for the next one;
; channel 4 by snd_vbi ($BDA7: siren, beeps; counts the beep timer $03 = _pump_beep).
;
        .module snd

        .globl  _snd_call, _snd_frame_call, _snd_msg_call, snd_entry, _snd_pk, _snd_mode, snd_convert, snd_vbi
        .globl  snd_road_rule, snd_f2n, snd_c2n
        .globl  _map_req, _pump_beep, g_02, g_17, g_BDB6, g_5D, g_38, g_32, g_5F, g_1B, g_62, g_63, g_77
        .globl  __current_bank, .identity
        .globl  g_15, g_1A, g_20, g_23, g_3A, g_76
        .globl  g_map_pend, g_screen, g_5C, _rd_frz, _rd_leg_req, _rd_demo
        .globl  ds_qw, ds_mrow, ds_t0, ds_t1, ds_t3, _ds_q
        .globl  _ds_msg_want, _ds_msg_cur, _ds_msg_next, _ds_msg_lines
        .globl  DSC_QLIM, DSC_MSG_VRAM
        .globl  snd_eng_lo, snd_eng_hi, snd_buz_lo, snd_buz_hi, snd_noise_tab, SND_ENG_DUTY, SND_ROAD_IDX
        .globl  snd_kind, snd_pure_lo, snd_pure_hi, snd_tri_lo, snd_tri_hi
        .globl  snd_t_f1, snd_t_f2, snd_t_f3, snd_t_f4, snd_t_sorry

SND_BANK      = 3
ENG_PULSE     = 1                       ; engine: triangle an octave down; 1 = also the old pulse, 0 = triangle only
MSG_STRIPES   = 48                      ; = dash.s
MSG_PAIRS     = 4                       ; slots (2 stripes each) per build

APU_P1CTL   = 0x4000
APU_P1SWEEP = 0x4001
APU_P1LO    = 0x4002
APU_P1HI    = 0x4003
APU_P2CTL   = 0x4004
APU_P2SWEEP = 0x4005
APU_P2LO    = 0x4006
APU_P2HI    = 0x4007
APU_TRILIN  = 0x4008
APU_TRILO   = 0x400A
APU_TRIHI   = 0x400B
APU_NOICTL  = 0x400C
APU_NOIPER  = 0x400E
APU_NOILEN  = 0x400F
APU_DMC     = 0x4010
APU_STATUS  = 0x4015
APU_FRAME   = 0x4017

SIL         = 0x30                      ; $4000 / $4004 / $400C: length halt, constant volume, volume 0
PURE_DUTY   = 0xB0                      ; 50 %, halt, constant volume (siren, beeps, tunes)
BUZ_DUTY    = 0x30                      ; 12.5 % (road, brake / rain skid)

        .area _BSS
_snd_pk::       .ds 8                   ; virtual POKEY: F1 C1 F2 C2 F3 C3 F4 C4
_snd_mode::     .ds 1
snd_f2n::       .ds 1                   ; AUDF2 / AUDC2 of the next driving frame (snd_road_rule)
snd_c2n::       .ds 1
snd_hi1:        .ds 1                   ; period bits 8-10 last written to $4003 / $4007 / $400B
snd_hi2:        .ds 1
snd_hit:        .ds 1

; =====================================================================================================
; trampoline (fixed bank): A = mode.  X and Y are preserved; the CALLER's bank is restored (as _b6_call).
; __current_bank is written BEFORE every map: an NMI skyline upload (_sky_copy) maps it back.
        .area _CODE

_snd_call::
        sta     _snd_mode
        txa
        pha
        tya
        pha
        lda     *__current_bank
        pha
        lda     #SND_BANK
        sta     *__current_bank
        tax                             ; bus-conflict-free switch: .identity,X reads $C003 = 3
        sta     .identity,x
        jsr     snd_entry
        pla
        sta     *__current_bank
        tax
        sta     .identity,x
        pla
        tay
        pla
        tax
        rts

; end of frame (road_live.s rdf_end, every frame): the caller runs in bank 0 and keeps nothing in A / X / Y, so no
; register or bank save (about 50 cycles less than _snd_call)
_snd_frame_call::
        lda     #SND_BANK
        sta     *__current_bank
        tax
        sta     .identity,x
        jsr     snd_frame
        lda     #0
        sta     *__current_bank
        tax
        sta     .identity,x
        rts

; message stripes (dash.s ds_msg_stub, inside _ds_render: bank 0 caller, no register kept)
_snd_msg_call::
        lda     #SND_BANK
        sta     *__current_bank
        tax
        sta     .identity,x
        jsr     snd_msg_units
        lda     #0
        sta     *__current_bank
        tax
        sta     .identity,x
        rts

; ---- bank 3 -----------------------------------------------------------------------------------------
        .area _CODE_3

snd_entry::

; ---- mode 0 (rd_reset): APU on, sweep units negate (a clear negate bit mutes pulse periods above $3FF even with the
;      sweep off; the engine goes to $708), every length counter loaded once (a zero counter silences with halt set)
snd_init:
        lda     #0x0F                   ; pulse 1, pulse 2, triangle, noise; DMC off
        sta     APU_STATUS
        lda     #0x40                   ; 4-step, frame IRQ off (as crt0.s)
        sta     APU_FRAME
        lda     #0x08
        sta     APU_P1SWEEP
        sta     APU_P2SWEEP
        lda     #SIL
        sta     APU_P1CTL
        sta     APU_P2CTL
        sta     APU_NOICTL
        lda     #0x80                   ; linear counter control set, reload value 0: triangle off
        sta     APU_TRILIN
        lda     #0
        sta     APU_DMC
        sta     APU_P1LO
        sta     APU_P2LO
        sta     APU_TRILO
        sta     APU_NOIPER
        sta     snd_hi1
        sta     snd_hi2
        sta     snd_hit
        ldx     #7
1$:     sta     _snd_pk,x
        dex
        bpl     1$
        lda     #0x08                   ; length load (index 1), period bits 8-10 = 0.  The $400B write also sets the
        sta     APU_P1HI                ; linear counter reload flag, which stays set while the control bit is set:
        sta     APU_P2HI                ; $4008 = $FF / $80 then switches the triangle on / off by itself
        sta     APU_TRIHI
        sta     APU_NOILEN
        lda     #0
        sta     snd_c2n
        lda     #0x30
        sta     snd_f2n
        rts                             ; (_pump_beep is not cleared: the new game of rd_reset has already set its beep)

; ---- end of the logic frame (_snd_frame_call) ---------------------------------------------------------
; Frame types, as the original (RE doc section 2):
;   an upload follows (_map_req: boot, leg end, standings / route view) or the leg restarts (_rd_leg_req)
;                                        all silent, held through the display-off frames; the beep timer waits
;   map                                  ch1 idle $B7DA, ch2 / ch3 zero, ch4 from the VBI part
;   standings / name entry (g_screen)    ch1-3 zero, ch4 from the VBI part (key clicks: D10)
;   tune frame (_rd_frz, latched from $5D at the dispatch, D3)   snd_tune writes all four channels
;   driving                              ch1 from speed.s, ch2 as computed at the end of the previous frame
; In the Atari's order: main loop sound first, then the VBI part, then the conversion.
snd_frame::
        lda     _map_req
        ora     _rd_leg_req
        beq     sf_live
sf_mute:
        lda     #0
        sta     _snd_pk+1
        sta     _snd_pk+3
        sta     _snd_pk+5
        sta     _snd_pk+7
        sta     snd_c2n
        jmp     snd_convert
sf_live:
        lda     _rd_demo                ; attract is muted; the message line still runs
        beq     sf_game
        jsr     msg_select
        jmp     sf_mute
sf_game:
        lda     g_map_pend
        beq     sf_drive
        lda     #0
        sta     _snd_pk+3
        sta     _snd_pk+5
        lda     g_screen
        bne     sf_quiet
        lda     #0x52                   ; B7E2-B7F5 engine idle; $5C = 0 (game over): silent
        sta     _snd_pk+0
        lda     #0x28
        and     g_5C
        sta     _snd_pk+1
        jmp     sf_off
sf_drive:
        lda     _rd_frz
        beq     sf_road
        jsr     snd_tune                ; tune frame
        jmp     sf_off
sf_quiet:
        lda     #0
        sta     _snd_pk+1
sf_off: lda     #0                      ; no road sound held over to a following driving frame
        sta     snd_c2n
        jsr     snd_vbi
        jsr     msg_select
        jmp     snd_convert
sf_road:
        lda     snd_f2n
        sta     _snd_pk+2
        lda     snd_c2n
        sta     _snd_pk+3
        lda     #0
        sta     _snd_pk+5
        jsr     snd_vbi
        jsr     msg_select
        jsr     snd_convert
        ; fall through: channel 2 of the next frame

; ---- $A6D2-$A727 road / traffic / snow / last-hour beep.  The Atari computes it before the engine; here it runs at the
; END of a driving frame for the next one, so that nothing is added before rd_colours.  Same inputs: traffic, the timer,
; the scene colours, police hold and the pump change after $A6D2, i.e. they are already final; only the frame counter is
; one short (added here).  Frames differ when a collision or the dead-car check changes speed == 0 / pushing between.
; Out: snd_f2n / snd_c2n.
snd_road_rule::
        lda     g_38                    ; last hour of the leg timer: 4 frames of every 32
        bne     rs_road
        ldx     g_02
        inx
        txa
        and     #0x1C
        bne     rs_road
        ldx     #0xAF
        lda     g_5C
        and     #0x0F                   ; volume $0F
        ora     #0xA0
        bne     rs_set
rs_road:
        ldx     #0x30
        lda     g_32                    ; hazard leg with the car stopped or pushing: no road sound (the Atari leaves X,
        beq     1$                      ;   $00 or the silent volume-only $FF: written as $00, D1)
        lda     *g_5F
        beq     rs_none
        bit     g_1B
        bmi     rs_none
1$:     ldy     #0x06                   ; object in slot 1
        lda     g_62
        bne     2$
        ldy     #0x03                   ; slot 2
        lda     g_63
        bne     2$
        ldy     #0x00
2$:     bit     g_77                    ; snow road, car moving and not pushing
        bvc     rs_vol
        bit     g_1B
        bmi     rs_vol
        lda     *g_5F
        beq     rs_vol
        ldx     #0x05
        lda     g_5C
        and     #0x04                   ; volume 4, distortion 0
        bpl     rs_set
rs_vol: tya
        and     g_5C
        and     #0x0F
        ora     #0xC0
        bne     rs_set
rs_none:
        lda     #0x00
rs_set: sta     snd_c2n
        stx     snd_f2n
        rts

; ---- msg_select $BEEA: the driving message line, first match wins (RE doc section 9) -> _ds_msg_want (dash_msg.py
;      order).  Attract always shows 14 "START" ENGINE (15 "SELECT" FIELD follows "press any key": S8).
msg_select:
        ldx     #14                     ; attract demo (runs as a player game)
        lda     _rd_demo
        bne     ms_set
        bit     g_5C
        bmi     1$
        ldx     #9                      ; SORRY
        lda     g_5D
        bne     ms_set
        ldx     #14
        bne     ms_set
1$:     ldx     #1                      ; WELCOME
        lda     g_5D
        bne     ms_set
        bit     g_17                    ; caught and standing
        bpl     2$
        bvc     2$
        lda     *g_5F
        ora     g_76
        bne     2$
        ldx     #10                     ; OK, WISE GUY!!
        bit     g_15
        bvs     ms_set
        ldx     #7                      ; WHERE'S THE FIRE
        bne     ms_set
2$:     ldx     #11                     ; FILL'ER UP?
        bit     g_20
        bvs     ms_set
        lda     g_3A                    ; gas sign
        beq     ms_gas_no
        ldy     g_1A
        cpy     #2
        bcs     3$
        cmp     #0x10
        bcc     ms_gas_no
        and     #0x0F
        cmp     #2
        bcs     ms_gas_no
3$:     ldx     #8                      ; GAS ON LEFT
        lda     g_20
        lsr     a
        bcs     ms_set
        ldx     #12                     ; GAS ON RIGHT
ms_set: stx     _ds_msg_want            ; (in the middle: in branch range of both halves)
        rts
ms_gas_no:
        bit     g_1B
        bvc     5$
        ldx     #5                      ; OUT OF GAS
        lda     g_23
        beq     ms_set
        ldx     #4                      ; ENGINE BLOWN!
        bne     ms_set
5$:     ldx     #6                      ; PUSH TO PUMP
        bit     g_1B
        bmi     ms_set
        ldx     #3                      ; RADAR WARNING
        bit     g_17
        bmi     ms_set
        ldx     #13                     ; CITY LIMITS
        lda     g_3A
        cmp     #0x13
        beq     ms_set
        cmp     #0x12
        beq     ms_set
        ldx     #2                      ; LOW FUEL
        lda     g_23
        cmp     #9
        bcc     ms_set
        ldx     #0
        beq     ms_set

; ---- tune_play $A60A, the register writes (the step counter $5D is race.s race_tune, earlier in the frame).
;      WELCOME ($5C = $FF): four voices; SORRY ($5C = 0): channel 1 only.  Deviation: the timer_out frame already
;      plays step 1 (the original writes nothing on it).
snd_tune:
        ldy     g_5D
        lda     snd_t_f4,y
        sta     _snd_pk+6
        lda     snd_t_f3,y
        sta     _snd_pk+4
        lda     snd_t_f2,y
        sta     _snd_pk+2
        lda     #0xAB
        and     g_5C
        sta     _snd_pk+3
        lda     #0xAD
        and     g_5C
        sta     _snd_pk+5
        sta     _snd_pk+7
        bit     g_5C
        bpl     1$
        lda     snd_t_f1,y
        sta     _snd_pk+0
        lda     #0xA9
        sta     _snd_pk+1
        rts
1$:     lda     snd_t_sorry,y
        sta     _snd_pk+0
        lda     #0xAF
        sta     _snd_pk+1
        rts

; ---- the VBI's channel 4, $BDA7-$BDF5: siren, else the beep timer $03.  Registers keep their value when not written.
snd_vbi::
        lda     g_5C
        bpl     sv_beep
        lda     g_map_pend              ; sub_8000 clears $17 at every leg end; the NES clears it at the next leg start
        ora     _rd_frz                 ; tune frames: the original masks $17 (no police handling here to do it)
        bne     sv_beep
        bit     g_17
        bpl     sv_beep
        lda     g_BDB6                  ; siren (the beep timer stands still)
        cmp     #0xB8
        bne     sv_chase
        lda     g_02                    ; after being caught: triangle $00..$1F..$00, 256 frames
        lsr     a
        lsr     a
        cmp     #0x20
        bcc     sv_pitch
        eor     #0x3F
        jmp     sv_pitch
sv_chase:
        lda     g_02                    ; chase: saw $07..$00, 8 frames
        and     #0x07
        eor     #0x07
sv_pitch:
        clc
        adc     #0x20
        sta     _snd_pk+6
        lda     #0xA8
        bne     sv_gate
sv_beep:
        lda     _pump_beep
        and     #0x7F
        beq     sv_idle
        dec     _pump_beep              ; BDD4
        bpl     sv_tone
        lda     _pump_beep              ; noise ramp (blown engine, repair): not gated by the tune
        and     #0x8F
        sta     _snd_pk+7
        lda     #0x10
        sta     _snd_pk+6
        rts
sv_tone:
        lda     #0x40
        sta     _snd_pk+6
        lda     #0xAF
        bne     sv_gate
sv_idle:
        lda     _pump_beep              ; 0 or $80: silent
sv_gate:
        ldx     g_5D                    ; BDF1: during a tune AUDC4 is the tune's
        bne     1$
        sta     _snd_pk+7
1$:     rts

; =====================================================================================================
; converter: _snd_pk -> 2A03, decided per APU channel and written at once (no temporaries).  Every AUDC is classed by
; snd_kind (0 silent, $80 pure, 1 engine, 2 4-bit poly, 3 noise); periods come from tables (gen/snd_tab.s).
; "Changed since last frame" is deliberately not tested: it would cost about 80 cycles on exactly the worst frames.
;   pulse 1 = channel 1 (engine, brake, rain skid)
;   pulse 2 = channel 4 pure (siren, beeps) > channel 2 pure (last hour) > channel 2 4-bit poly (road)
;   triangle = a last-hour beep displaced by a pure channel 4
;   noise = channel 4 (blown, repair) > channel 1 (off road, skid fade) > channel 2 (snow) > road under the siren
; $4003 / $4007 / $400B only when period bits 8-10 change (a $4003 / $4007 write restarts the pulse phase); the value
; carries a length load.
snd_convert::
        ldy     _snd_pk+1
        lda     snd_kind,y
        bpl     1$
        jmp     cv_tune                 ; only the tunes use a pure tone on channel 1
1$:     beq     p1_off
        cmp     #2
        bcc     p1_eng
        bne     p1_off                  ; noise class: the noise channel below
        ldx     _snd_pk+0               ; 4-bit poly
        tya
        and     #0x0F
        ora     #BUZ_DUTY
        sta     APU_P1CTL
        lda     snd_buz_lo,x
        sta     APU_P1LO
        lda     snd_buz_hi,x
        jmp     p1_hi
p1_eng:
.if ENG_PULSE
        ldx     _snd_pk+0
        tya
        and     #0x0F
        ora     #SND_ENG_DUTY
        sta     APU_P1CTL
        lda     snd_eng_lo,x
        sta     APU_P1LO
        lda     snd_eng_hi,x
.else
        jmp     p1_off                  ; the engine is on the triangle only
.endif
p1_hi:  cmp     snd_hi1
        beq     p2
        sta     snd_hi1
        ora     #0x08
        sta     APU_P1HI
        bne     p2
p1_off: lda     #SIL
        sta     APU_P1CTL
        ; ---- pulse 2
p2:     ldy     _snd_pk+7
        lda     snd_kind,y
        bpl     p2_ch2
        ldx     _snd_pk+6
        cpx     #2
        bcs     p2_pure                 ; (a resting channel 4 leaves pulse 2 to channel 2)
p2_ch2: ldy     _snd_pk+3
        lda     snd_kind,y
        beq     p2_off
        bpl     p2_poly
        ldx     _snd_pk+2
        cpx     #2
        bcc     p2_off
p2_pure:                                ; X = AUDF, Y = AUDC
        tya
        and     #0x0F
        ora     #PURE_DUTY
        sta     APU_P2CTL
        lda     snd_pure_lo,x
        sta     APU_P2LO
        lda     snd_pure_hi,x
        jmp     p2_hi
p2_poly:
        cmp     #2
        bne     p2_off                  ; only the road
        ldx     _snd_pk+2
        tya
        and     #0x0F
        ora     #BUZ_DUTY
        sta     APU_P2CTL
        lda     snd_buz_lo,x
        sta     APU_P2LO
        lda     snd_buz_hi,x
p2_hi:  cmp     snd_hi2
        beq     tri
        sta     snd_hi2
        ora     #0x08
        sta     APU_P2HI
        bne     tri
p2_off: lda     #SIL
        sta     APU_P2CTL
        ; ---- triangle
tri:    ldy     _snd_pk+7
        lda     snd_kind,y
        bpl     tri_eng
        ldy     _snd_pk+3
        lda     snd_kind,y
        bpl     tri_eng
        ldx     _snd_pk+2
        cpx     #2
        bcc     tri_eng
        jsr     snd_tri_on
        jmp     noi
tri_eng:                                ; engine, one octave down: the pulse timer on the triangle (no volume control)
        ldy     _snd_pk+1
        lda     snd_kind,y
        cmp     #1
        bne     tri_off
        ldx     _snd_pk+0
        lda     #0xFF
        sta     APU_TRILIN
        lda     snd_eng_lo,x
        sta     APU_TRILO
        lda     snd_eng_hi,x
        cmp     snd_hit
        beq     noi
        sta     snd_hit
        ora     #0x08
        sta     APU_TRIHI
        bne     noi
tri_off:
        lda     #0x80
        sta     APU_TRILIN
        ; ---- noise
noi:    ldy     _snd_pk+7
        lda     snd_kind,y
        beq     1$
        bmi     1$
        ldx     _snd_pk+6
        jmp     noi_set
1$:     ldy     _snd_pk+1
        lda     snd_kind,y
        cmp     #3
        bne     2$
        ldx     _snd_pk+0
        jmp     noi_set
2$:     ldy     _snd_pk+3
        lda     snd_kind,y
        beq     noi_off
        bmi     noi_off
        cmp     #2
        beq     3$
        ldx     _snd_pk+2               ; snow
        jmp     noi_set
3$:     lda     _snd_pk+7               ; the road: short-mode noise only while the siren holds pulse 2
        cmp     #0xA8
        bne     noi_off
        tya
        and     #0x0F
        ora     #SIL
        sta     APU_NOICTL
        lda     #SND_ROAD_IDX
        sta     APU_NOIPER
        rts
noi_set:                                ; X = AUDF, Y = AUDC
        tya
        and     #0x0F
        ora     #SIL
        sta     APU_NOICTL
        lda     snd_noise_tab,x
        sta     APU_NOIPER
        rts
noi_off:
        lda     #SIL
        sta     APU_NOICTL
        rts

; ---- tune: WELCOME = voice 1 triangle, voice 4 pulse 1, voice 3 pulse 2 (voice 2 dropped); SORRY = voice 1 pulse 1.
;      WELCOME when AUDC3 is audible, or AUDC4 audible AND pure (a noise-ramp beep during SORRY is not: D2).
;      (Tune frames are frozen, light frames: subroutines are fine here.)
cv_tune:
        ldx     _snd_pk+5
        lda     snd_kind,x
        bne     cvt_welcome
        ldx     _snd_pk+7
        lda     snd_kind,x
        bmi     cvt_welcome
        ldx     _snd_pk+0               ; SORRY (Y = AUDC1)
        jsr     tune_p1
        lda     #SIL
        sta     APU_P2CTL
        lda     #0x80
        sta     APU_TRILIN
        bne     noi_off
cvt_welcome:
        ldx     _snd_pk+0
        cpx     #2
        bcc     1$
        jsr     snd_tri_on
        jmp     2$
1$:     lda     #0x80
        sta     APU_TRILIN
2$:     ldy     _snd_pk+7
        lda     snd_kind,y
        bne     3$
        tay                             ; Y = 0: volume 0
3$:     lda     _snd_pk+6               ; voice 2 exactly one octave UNDER voice 4 (AUDF2 = 2 AUDF4 + 1: the final
        sec                             ; arpeggio and chord)?  Then pulse 1 plays voice 2 at 25 % duty: its 2nd
        rol     a                       ; harmonic is voice 4, so both are heard
        cmp     _snd_pk+2
        beq     30$
        clc                             ; or 2 AUDF4 + 2 ($6C under $35: the D at step $2E)
        adc     #1
        cmp     _snd_pk+2
        bne     31$
30$:    tya
        beq     31$
        ldx     _snd_pk+2
        jsr     tune_p1
        lda     #0x7F                   ; 25 %, halt, constant volume 15
        sta     APU_P1CTL
        bne     32$
31$:    ldx     _snd_pk+6
        jsr     tune_p1
32$:    ldy     _snd_pk+5
        lda     snd_kind,y
        beq     4$
        ldx     _snd_pk+4
        cpx     #2
        bcc     4$
        tya
        and     #0x0F
        ora     #PURE_DUTY
        sta     APU_P2CTL
        lda     snd_pure_lo,x
        sta     APU_P2LO
        lda     snd_pure_hi,x
        cmp     snd_hi2
        beq     5$
        sta     snd_hi2
        ora     #0x08
        sta     APU_P2HI
        bne     5$
4$:     lda     #SIL
        sta     APU_P2CTL
        bne     5$
5$:     jmp     noi_off

; pulse 1 = pure tone X (AUDF) with the volume of Y (AUDC, or 0 = off)
tune_p1:
        cpx     #2
        bcc     2$
        tya
        and     #0x0F
        beq     2$
        ora     #PURE_DUTY
        sta     APU_P1CTL
        lda     snd_pure_lo,x
        sta     APU_P1LO
        lda     snd_pure_hi,x
        cmp     snd_hi1
        beq     1$
        sta     snd_hi1
        ora     #0x08
        sta     APU_P1HI
1$:     rts
2$:     lda     #SIL
        sta     APU_P1CTL
        rts

; triangle = pure tone X (AUDF)
snd_tri_on:
        lda     #0xFF
        sta     APU_TRILIN
        lda     snd_tri_lo,x
        sta     APU_TRILO
        lda     snd_tri_hi,x
        cmp     snd_hit
        beq     1$
        sta     snd_hit
        ora     #0x08
        sta     APU_TRIHI
1$:     rts

; =====================================================================================================
; message line (gen/snd_msg.s: every line pre-expanded to 24 x 8 bytes): on a change the 24 slots x 2 planes
; (text = colour 3, both planes the same) are queued over the next builds, a slot's two stripes from one load
snd_msg_units:
        lda     _ds_msg_want
        cmp     _ds_msg_cur
        beq     2$
        sta     _ds_msg_cur
        sta     *ds_t0                  ; block = _ds_msg_lines + 192 * line = + (3 * line) * 64
        asl     a
        clc
        adc     *ds_t0
        sta     *ds_t0
        lsr     a
        lsr     a
        sta     *ds_t1                  ; high byte
        lda     *ds_t0
        and     #0x03
        lsr     a
        ror     a
        ror     a                       ; (3 line & 3) << 6
        clc
        adc     #<_ds_msg_lines
        sta     *ds_mrow
        lda     *ds_t1
        adc     #>_ds_msg_lines
        sta     *ds_mrow+1
        lda     #0
        sta     _ds_msg_next
        lda     _ds_msg_cur             ; 16 / 17 = the pause menu lines (below, not in _ds_msg_lines)
        cmp     #16
        bcc     2$
        lsr     a                       ; C = 17
        ldx     #<pz_resume
        ldy     #>pz_resume
        bcc     21$
        ldx     #<pz_exit
        ldy     #>pz_exit
21$:    stx     *ds_mrow
        sty     *ds_mrow+1
2$:     lda     #MSG_PAIRS
        sta     *ds_t3
3$:     lda     _ds_msg_next            ; always even
        cmp     #MSG_STRIPES
        bcs     6$
        ldx     *ds_qw
        cpx     #DSC_QLIM - 10          ; room for two queue entries
        bcc     7$
6$:     rts
7$:
        asl     a                       ; VRAM = DSC_MSG_VRAM + 8 * stripe
        asl     a
        asl     a                       ; C = bit 8
        ldy     #>DSC_MSG_VRAM
        bcc     4$
        iny
4$:     clc
        adc     #<DSC_MSG_VRAM
        bcc     5$
        iny
5$:     sta     _ds_q+1,x
        ora     #0x08                   ; plane 1: + 8 (the low byte is a multiple of 16)
        sta     _ds_q+11,x
        tya
        sta     _ds_q,x
        sta     _ds_q+10,x
        lda     _ds_msg_next            ; data offset = slot * 8 = stripe * 4
        asl     a
        asl     a
        tay
i = 0
.rept 8
        lda     [*ds_mrow],y
        sta     _ds_q+2+i,x
        sta     _ds_q+12+i,x
        iny
i = i + 1
.endm
        lda     _ds_msg_cur             ; the pause lines have their own plane 1
        cmp     #16
        bcs     81$
        jmp     8$
81$:    lda     _ds_msg_next
        asl     a
        asl     a
        tay
        lda     _ds_msg_cur
        lsr     a
        bcs     82$
i = 0
.rept 8
        lda     pz_resume1,y
        sta     _ds_q+12+i,x
        iny
i = i + 1
.endm
        jmp     8$
82$:
i = 0
.rept 8
        lda     pz_exit1,y
        sta     _ds_q+12+i,x
        iny
i = i + 1
.endm
8$:     txa
        clc
        adc     #20
        sta     *ds_qw
        inc     _ds_msg_next
        inc     _ds_msg_next
        dec     *ds_t3
        beq     9$
        jmp     3$
9$:     rts

; pause menu lines (NES addition): 24 tiles x 8 bytes per plane = PAUSE (8 tiles) + the boxed options (2 x 8 tiles,
; 5x5 font; horizon palette: colour 2 text, 3 box, 0 sky); map.s pause_frame places the groups on three rows
pz_resume:
        .db     0x00,0x1F,0x1C,0x1C,0x1F,0x1C,0x1C,0x00,0x00,0xE0,0x70,0x71,0xE1,0x01,0x01,0x00
        .db     0x00,0x38,0x7E,0xC7,0xC7,0xFF,0xC7,0x00,0x00,0x1C,0x1C,0x1C,0x1C,0x1C,0x1F,0x00
        .db     0x00,0x70,0x71,0x70,0x70,0x70,0xF0,0x00,0x00,0x7E,0xC0,0x7E,0x07,0x07,0x7E,0x00
        .db     0x00,0x1F,0x1C,0x1F,0x1C,0x1C,0x1F,0x00,0x00,0xF0,0x00,0xE0,0x00,0x00,0xF0,0x00
        .db     0x00,0x00,0x00,0x03,0x03,0x03,0x03,0x03,0x00,0x00,0x00,0xFF,0xEF,0xF7,0xFB,0xF7
        .db     0x00,0x00,0x00,0xFF,0x86,0xBA,0x86,0xB6,0x00,0x00,0x00,0xFF,0x0C,0xFB,0x1C,0xFF
        .db     0x00,0x00,0x00,0xFF,0x2E,0xEE,0x6E,0xAE,0x00,0x00,0x00,0xFF,0xBA,0x92,0xAA,0xBA
        .db     0x00,0x00,0x00,0xFF,0x0F,0xFF,0x1F,0xFF,0x00,0x00,0x00,0xC0,0xC0,0xC0,0xC0,0xC0
        .db     0x03,0x03,0x03,0x03,0x03,0x03,0x03,0x03,0xEF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0xBA,0xFF,0x82,0xBF,0x87,0xBF,0x82,0xFF,0x08,0xFF,0xEC,0x5E,0xBE,0x5E,0xEC,0xFF
        .db     0x71,0xFF,0x60,0xFB,0xFB,0xFB,0x7B,0xFF,0xBA,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x0F,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0
pz_resume1:
        .db     0x00,0x1F,0x1C,0x1C,0x1F,0x1C,0x1C,0x00,0x00,0xE0,0x70,0x71,0xE1,0x01,0x01,0x00
        .db     0x00,0x38,0x7E,0xC7,0xC7,0xFF,0xC7,0x00,0x00,0x1C,0x1C,0x1C,0x1C,0x1C,0x1F,0x00
        .db     0x00,0x70,0x71,0x70,0x70,0x70,0xF0,0x00,0x00,0x7E,0xC0,0x7E,0x07,0x07,0x7E,0x00
        .db     0x00,0x1F,0x1C,0x1F,0x1C,0x1C,0x1F,0x00,0x00,0xF0,0x00,0xE0,0x00,0x00,0xF0,0x00
        .db     0x00,0x00,0x00,0x03,0x03,0x03,0x03,0x03,0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF,0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF,0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF,0x00,0x00,0x00,0xC0,0xC0,0xC0,0xC0,0xC0
        .db     0x03,0x03,0x03,0x03,0x03,0x03,0x03,0x03,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0
pz_exit:
        .db     0x00,0x1F,0x1C,0x1C,0x1F,0x1C,0x1C,0x00,0x00,0xE0,0x70,0x71,0xE1,0x01,0x01,0x00
        .db     0x00,0x38,0x7E,0xC7,0xC7,0xFF,0xC7,0x00,0x00,0x1C,0x1C,0x1C,0x1C,0x1C,0x1F,0x00
        .db     0x00,0x70,0x71,0x70,0x70,0x70,0xF0,0x00,0x00,0x7E,0xC0,0x7E,0x07,0x07,0x7E,0x00
        .db     0x00,0x1F,0x1C,0x1F,0x1C,0x1C,0x1F,0x00,0x00,0xF0,0x00,0xE0,0x00,0x00,0xF0,0x00
        .db     0x00,0x00,0x00,0x03,0x03,0x03,0x03,0x03,0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x00,0x00,0x00,0xFF,0x86,0xBA,0x86,0xB6,0x00,0x00,0x00,0xFF,0x0C,0xFB,0x1C,0xFF
        .db     0x00,0x00,0x00,0xFF,0x2E,0xEE,0x6E,0xAE,0x00,0x00,0x00,0xFF,0xBA,0x92,0xAA,0xBA
        .db     0x00,0x00,0x00,0xFF,0x0F,0xFF,0x1F,0xFF,0x00,0x00,0x00,0xC0,0xC0,0xC0,0xC0,0xC0
        .db     0x03,0x03,0x03,0x03,0x03,0x03,0x03,0x03,0xFF,0xFF,0xEF,0xF7,0xFB,0xF7,0xEF,0xFF
        .db     0xBA,0xFF,0x82,0xBF,0x87,0xBF,0x82,0xFF,0x08,0xFF,0xEC,0x5E,0xBE,0x5E,0xEC,0xFF
        .db     0x71,0xFF,0x60,0xFB,0xFB,0xFB,0x7B,0xFF,0xBA,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x0F,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0
pz_exit1:
        .db     0x00,0x1F,0x1C,0x1C,0x1F,0x1C,0x1C,0x00,0x00,0xE0,0x70,0x71,0xE1,0x01,0x01,0x00
        .db     0x00,0x38,0x7E,0xC7,0xC7,0xFF,0xC7,0x00,0x00,0x1C,0x1C,0x1C,0x1C,0x1C,0x1F,0x00
        .db     0x00,0x70,0x71,0x70,0x70,0x70,0xF0,0x00,0x00,0x7E,0xC0,0x7E,0x07,0x07,0x7E,0x00
        .db     0x00,0x1F,0x1C,0x1F,0x1C,0x1C,0x1F,0x00,0x00,0xF0,0x00,0xE0,0x00,0x00,0xF0,0x00
        .db     0x00,0x00,0x00,0x03,0x03,0x03,0x03,0x03,0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF,0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF,0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0x00,0x00,0x00,0xFF,0xFF,0xFF,0xFF,0xFF,0x00,0x00,0x00,0xC0,0xC0,0xC0,0xC0,0xC0
        .db     0x03,0x03,0x03,0x03,0x03,0x03,0x03,0x03,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF
        .db     0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0,0xC0
