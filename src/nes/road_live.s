;
; road_live.s - Stage 4: the road driven LIVE from game state (prototype A in the main ROM).
;
; One call of _rd_frame = one Atari driving frame of road logic, run in window B (after the band, like
; the Atari: logic after the DLI band).  Its palette shadow is uploaded by the next NMI, before the band
; that shows this state; jk/jh/vp are read by the kernel (gen/road_kernel.s) in the next band.
;
; Carried over from the Atari almost line by line (PORTING_PLAN D8; docs/atari_disasm_a000_bfff.txt),
; low Atari zero page remapped to g_xx (gen/road_state.s), work area $78-$E5 and $F5-$FB at their own
; addresses:
;   $A566 odd_frame toggle, $A280 stick_bits, $A2F8 rng step, $AADC-$AC74 steer_input + view_scroll,
;   $ACDD/$ACF7-$AD1F curve_dist_step, $AED2-$AF49 band pointer + curve_step, $AF4B-$AF83 scene_colours,
;   $B1D9 band pointer -1, $AF85/$B1E6 geometry + accumulate (atari_road.s), $B412-$B429 marking phase,
;   $7B19-$7B46 band_tables (band ends + band colour base); horizon/road colours as the VBI/DLI pick them
;   (tools/road_model.py vbi_state/decode).
; NES-only (replacing Atari display code): jk build (gen/road_kernel.s, replaces $B5F9), marking-variant
; pointer vp (replaces the 47-step bitmap loop), palette, zone colours (ZoneColours: reference line per
; attribute zone + 5-frame hold + contrast rule, tools/spike_a_layout.py).  City approach / skyline (D20):
; city.s ($A9D7-$AACE, VBI colours $BE70-$BECB, horizon jh / YTAB rows, lines 83-88), sky_up.s (set upload).
;
; Stage 5 step 1: speed / throttle / gears / engine in speed.s (_rd_speed, bank 0).
; Stage 5 step 2: road objects / police / roadside / projection in traffic.s (bank 0); D33 geometry once per frame
; pair (odd frame + projection; even frame: $7C only, _rd_even_geo).
; Stage 7: sound is snd.s (one _snd_frame_call at the end of _rd_frame; channels 1 / 2 are set in speed.s).
; NOT carried over yet: hour_update/tod ($79 is the boot hour, S6-2c), tune sound (the tune counter is flow.s),
; dusk sky ramp, horizon objects.
;
        .module road_live

        .globl  _rd_frame, _rd_reset, _rd_wait, _rd_wait_exit
        .globl  _rd_jk, _rd_jh, _rd_vp, _rd_ytmp, _rd_dummy, _rd_road_z, _rd_mask_top, _shadow_PPUMASK
        .globl  _ds_every, _ds_tail, _ds_render, _ds_msgcol, _ds_msg_want
        .globl  _rd_pad, _rd_test_ctl, _rd_test_pad, _rd_overruns, _rd_nbegin, _rd_nend, _rd_leg_req
        .globl  _rd_city, _rd_sky, _rd_city_col, _rd_skip_state, _rd_sky_init, _rd_speed, _rd_speed_leg, _rd_porta, _rd_car_x
        .globl  _rd_zwant, _rd_zcur, _rd_bandbase
        .globl  _rd_frame_begin, _rd_frame_end, _rd_pal_end, _rd_geo_begin, _rd_geo_end, _rd_jk_end
        .globl  _rd_steer_begin, _rd_steer_end, _rd_zone_begin, _rd_zone_end
        .globl  _rd_jk_build, _atari_geometry, _atari_accumulate, _rd_state_init
        .globl  _rd_road_step, _rd_curve, _rd_curve_step, _rd_even_geo, _rd_ogeo_begin, _rd_ogeo_end
        .globl  _tr_police_hold, _tr_objects, _tr_roadside, _tr_seed, _rd_top_x, _tr_hazard_attr, g_62, _rd_geo_ok, _rd_geo_5E, _rd_geo_60
        .globl  _rs_place_call
        .globl  _map_call, g_map_pend, _rd_demo, pz_tick
        .globl  _snd_call, _snd_frame_call      ; snd.s (Stage 7)
        .globl  _pump_call, g_20                             ; pump.s (Stage 5 step 5 part 2)
        .globl  g_11
        .globl  __crt0_paletteShadow, _sys_time, _pc_wheels
        .globl  _rd_var, _rd_a2n, _rd_a2n_sky, _rd_ref_t, _rd_kh, _T1400, _T9273, _T90E1, _T91E1
        .globl  g_5E, g_60, g_6D, g_26, g_28, g_5F, g_2F, g_09, g_0A
        .globl  g_00, g_02, g_07, g_0B, g_27, g_29, g_2B, g_30, g_31, g_32, g_34, g_3F, g_42
        .globl  g_5A, g_5B, g_5C, g_5D, g_61, g_69, g_6A, g_76, g_77, g_79, g_75, g_FC, g_hzlo, g_hzhi, g_17, g_19, g_23

; ground_colour_tab $90FE = _T90E1+0x1D; horizon $91F1 (COLPF0) = _T91E1+0x10, $9201 (COLPF1) = +0x20,
; sky_colour_tab $9211 = +0x30, band colour base $9218 = +0x37

PAD_A     = 0x80
PAD_B     = 0x40
PAD_SEL   = 0x20
PAD_START = 0x10
PAD_UP    = 0x08
PAD_DOWN  = 0x04
PAD_LEFT  = 0x02
PAD_RIGHT = 0x01

; ---- zone colour rule (tools/spike_a_layout.py: PERSIST, CONTRAST)
Z_PERSIST = 5
Z_NONE    = 0xFF

        .area _ZP
_rd_vp::        .ds 2                   ; VAR row of the current marking phase (kernel: lda [vp],y)
_rd_ytmp::      .ds 1                   ; kernel temp
_rd_dummy::     .ds 1                   ; kernel `bit` target (3-cycle pad)
_rd_road_z::    .ds 1                   ; road colour (NES): the kernel restores BG2 slot 3 ($3F0B) to it on line 59
_rd_mask_top::  .ds 1                   ; D30: PPUMASK for the NMI and line 60 (night: + emphasis $E0); line 178 = plain

        .area _BSS
_rd_jk::        .ds 51                  ; a0 per road pair (kernel)
_rd_jh::        .ds 1                   ; a0 of the horizon (kernel)
_rd_pad::       .ds 1                   ; NES pad: A B Sel Start Up Down Left Right = bit 7..0
_rd_pad_prev::  .ds 1
_rd_test_ctl::  .ds 1                   ; tests: bit 0 -> the pad reads _rd_test_pad, bit 1 -> freeze, bit 2 -> no car sprite
_rd_test_pad::  .ds 1
_rd_leg_req::   .ds 1                   ; PLACEHOLDER: SELECT+A asked for the next city (src/main.c)
_rd_porta::     .ds 1                   ; emulated Atari PORTA (stick 0 = low nibble, active low; rd_placeholder)
_rd_t0::        .ds 1                   ; sys_time low byte when this frame's logic started
_rd_overruns::  .ds 1                   ; logic still running at the NMI (count)
_rd_nbegin::    .ds 2                   ; logic frames started / finished (tests: consistent state if equal)
_rd_nend::      .ds 2
_rd_bandbase::  .ds 1                   ; band colour of band 6 (band X = base + 6 - X)
_rd_ground_a::  .ds 1                   ; Atari ground / road colour of the frame
_rd_road_a::    .ds 1
_rd_ground_n::  .ds 1                   ; their NES colours
_rd_road_n::    .ds 1
_rd_ztmp::      .ds 1
_rd_zwant::     .ds 3                   ; zone colour wanted this frame (NES)
_rd_zcur::      .ds 3                   ; zone colour shown
_rd_zcand::     .ds 3                   ; candidate (Z_NONE = none)
_rd_zage::      .ds 3                   ; frames the candidate has been wanted
_rd_zvalid::    .ds 1
_rd_geo_ok::    .ds 1                   ; D33: 1 = $7D-$96 / $A0:$A1 are the odd pass's for ($5E, $60) below
_rd_geo_5E::    .ds 1
_rd_geo_60::    .ds 1
rd_paused::     .ds 1
_rd_frz::       .ds 1                   ; S6-2b: non-zero = no drive logic this frame (map pending or tune $5D)

        .area _CODE

; =====================================================================================================
; reset: start state (gen/road_state.s), zone colours unset, marking pointer
_rd_reset::
        lda     #0                      ; map.s mode 0: pending at boot, route_mode 4, no destination picked
        jsr     _map_call
        jsr     _rd_state_init
        lda     #8                      ; map.s mode 8: the boot destination (city 14) is a real pick (plain A starts the boot leg)
        jsr     _map_call
        jsr     _rd_speed_leg           ; leg-start speed / gear / shift lock, idle rpm, objects (speed.s, traffic.s)
        jsr     _tr_seed                ; D34 RANDOM generator
        lda     #>_T1400               ; band_tab_ptr hi: Atari $14 -> the NES copy of page $1400
        sta     *g_0A
        lda     #0
        sta     _rd_zvalid
        sta     _rd_geo_ok               ; D33: the first even frame runs the full pass
        sta     _rd_test_ctl
        sta     _rd_leg_req
        sta     _rd_overruns
        sta     _rd_pad
        jsr     _rd_sky_init            ; city.s: lines 83-88 rows written by the first _rd_sky
        lda     #0                      ; snd.s mode 0: APU on, virtual POKEY clear
        jsr     _snd_call
        jmp     rd_vp_set

; wait for the NMI that follows this frame's logic.  Overrun guard: if it already came while the logic
; ran (sys_time moved since _rd_frame started), count it and return at once instead of losing a frame.
_rd_wait::
        lda     _rd_t0
        cmp     *_sys_time
        beq     1$
        inc     _rd_overruns
        rts
1$:     cmp     *_sys_time
        beq     1$
_rd_wait_exit::                         ; probe hook: window A starts here
        rts

; =====================================================================================================
_rd_frame::
        lda     *_sys_time
        sta     _rd_t0
        lda     _rd_test_ctl            ; tests: bit 1 = freeze (state, palette, jk unchanged)
        and     #2
        beq     _rd_frame_begin
        jmp     _ds_render              ; frozen: the dashboard queue still drains / deferred cells still draw
_rd_frame_begin::
        inc     _rd_nbegin
        bne     0$
        inc     _rd_nbegin+1
0$:     jsr     rd_pad_read
        lda     _rd_demo                ; attract: map.s mode 9 replaces the pad
        beq     1$
        lda     #9
        jsr     _map_call
1$:     lda     #10                     ; pause menu (NES addition): map.s mode 10
        jsr     _map_call
        lda     rd_paused
        beq     3$
        lda     g_02                    ; PAUSE flashes like the messages: the frame counter is frozen, use pz_tick
        pha
        lda     pz_tick
        sta     g_02
        jsr     _ds_msgcol
        pla
        sta     g_02
        jmp     _ds_render              ; nothing else moves
3$:
        inc     g_02                    ; frame_ctr (Atari VBI)
        lda     *g_2F                   ; A566 odd_frame ^= $80
        eor     #0x80
        sta     *g_2F
        jsr     rd_placeholder          ; PORTA from the pad; SELECT+A / START test helpers (map frame: map.s, pending)
        ; Stage 6 step 2a: the Atari's frame_body ($A55F) runs the map frame instead of the drive logic while $3E
        ; bit 7 (here g_map_pend) is set: the car is frozen.  S6-2b: tune frames ($5D != 0, tune_play $A60A) skip
        ; drive_frame as well.  While frozen the STATE CHANGERS below are skipped (speed, city, steer, dashboard inputs
        ; and fuel/timer, roadside step); the render (geometry, colours, sprites, dashboard tail) still runs, so the
        ; screen stays up (a full skip hung the boot frame, 2026-12-09).  _rd_frz is taken after mode 3 and before the
        ; drive logic, so the arrival frame itself (city.s sets $5D = 1) still runs the whole frame, as the Atari.
        lda     g_map_pend
        bne     21$
        lda     #3
        jsr     _map_call               ; map.s mode 3 (driving frames): flow.s flow_timer_check = ET clock (Atari clock_update)
                                        ; then the timer zero test ($A572) -> timer_out ($5C = 0, $5D = 1, $38 = 1),
                                        ; then the tune step ($A60A), which runs the leg end when the tune is over
21$:    lda     g_map_pend
        ora     g_5D
        sta     _rd_frz
        lda     _rd_porta               ; A280 LDA PORTA / JSR asl4 / STA stick_bits
        asl     a
        asl     a
        asl     a
        asl     a
        sta     *0xCA
        lda     g_11                    ; A288 input_hold: counted down here and again in the contact test (coll.s, A33B)
        beq     11$
        dec     g_11
11$:    lda     g_5B                    ; A2F8 rng step
        rol     a
        lda     g_5A
        rol     a
        eor     g_5B
        ldx     g_5A
        sta     g_5A
        stx     g_5B
        lda     _rd_frz                 ; frozen (pending or tune): skip the state changers (see above)
        bne     22$
        jsr     _rd_speed              ; A306 off road, A578 car_dead_check, A72A-A8C8 rpm/speed/gears (speed.s, bank 0)
        lda     _rd_demo                ; A9C1: player game only
        bne     22$
        jsr     _rd_city                ; A9C1/A9D7-AACE city approach + distance (city.s, bank 0)
22$:
_rd_steer_begin::
        lda     _rd_frz
        bne     23$
        jsr     steer_input             ; AADC-AC74, then police_hold AC77 (traffic.s)
23$:
_rd_steer_end::
        jsr     _rd_road_step
_rd_pal_end::
        lda     _rd_frz
        bne     24$
        jsr     _ds_every              ; dashboard inputs, every frame (dash.s)
24$:
        ; pump (pump.s, bank 5, mode 0): fill $A992, after the dead check and fuel burn as on the Atari.  Called at the
        ; pump ($20 bit6) only; the early-out keeps the bank switch off otherwise.  (The beep count is snd.s.)
        bit     g_20
        bvc     97$
        lda     #0
        jsr     _pump_call
97$:
        lda     _rd_frz                 ; tune frame (not the map): no accumulate / jk / roadside / markings
        beq     96$
        lda     g_map_pend
        beq     rdf_end
96$:
        bit     *g_2F
        bmi     rdf_odd
_rd_geo_begin::
        jsr     _rd_even_geo            ; D33: $7C from the odd pass's sum (or a full pass), then B1E6
        jsr     _atari_accumulate
        lsr     _rd_geo_ok               ; the accumulate overwrote the slopes $7D-$96
_rd_geo_end::
        jsr     _rd_jk_build            ; a0_k = D_k - p_k (replaces road_dl_build $B5F9)
_rd_jk_end::
        lda     _rd_frz
        bne     25$
        jsr     _tr_roadside            ; B280-B30E roadside step (traffic.s); frozen while pending / during a tune
25$:    jsr     _rs_place_call          ; B30F-B3C8 roadside placement (roadside.s, PRG bank 5)
        ; pump entry (pump.s mode 1): the Atari's B3CA follows the placement on the same frame; tune frames skip both (B282)
        lda     g_5D
        bne     98$
        lda     #1
        jsr     _pump_call
98$:
        jmp     rdf_end
rdf_odd:
        jsr     rd_markings             ; odd frames
        jsr     _tr_hazard_attr         ; B55B-B562 hazard legs: object attributes (traffic.s)
rdf_end:
        lda     _rd_frz                 ; S6-2b: a tune frame jumps to drive_tail ($ACFA): the wheels stand still
        bne     99$
        jsr     _pc_wheels              ; B508-B553 player wheels (sprites.s), after markings / roadside as the Atari
99$:    jsr     _rd_sky                ; horizon jh / YTAB index / lines 83-88 for the next band (city.s, D20)
        jsr     _ds_tail               ; dashboard frame on its parity (dash.s DS_PARITY)
        jsr     _snd_frame_call         ; snd.s: the sound of this frame (after all logic)
        inc     _rd_nend
        bne     _rd_frame_end
        inc     _rd_nend+1
_rd_frame_end::
        rts

; ---- the Atari's order from $ACDD to $B1DD (docs/STAGE5_TRAFFIC_RE.md section 2): object count, curve_dist_step,
;      objects, band pointer, curve_step, scene_colours; odd frames road_geometry + projection (D33: once per frame
;      pair, reading ($09) before the DEC as the Atari); car x; odd DEC $09; then the NES colours (band ends read
;      from ($09) after the DEC, as the Atari's band_tables).  tests/host_traffic.ps1 runs this routine against the
;      original bytes $ACDD-$B1DF.
_rd_road_step::
        lda     g_map_pend              ; frozen (pending): the curve step is skipped (step 2a)
        bne     26$
        jsr     _rd_curve               ; ACDD-AF83
26$:
        lda     g_map_pend
        bne     27$
        lda     _rd_frz                 ; tune frame ($ACFA JMP drive_tail): no geometry / projection / car x / band
        beq     27$                     ;   pointer, so the other cars stand still
        jmp     rrs_col
27$:
        bit     *g_2F
        bpl     rrs_even
_rd_ogeo_begin::
        jsr     _atari_geometry         ; odd: AF85-B175 with the projection B07F-B170 (traffic.s)
        lda     *g_5E                   ; D33: the slopes / $A0:$A1 now belong to ($5E, $60)
        sta     _rd_geo_5E
        lda     *g_60
        sta     _rd_geo_60
        lda     #0x01
        sta     _rd_geo_ok
_rd_ogeo_end::
rrs_even:
        jsr     _rd_car_x               ; B177-B1D8 car x $3F, steering mask $27 (speed.s, bank 0)
        bit     *g_2F                   ; B1D9 BIT odd_frame / BPL / DEC band_tab_ptr
        bpl     2$
        dec     *g_09
2$:
rrs_col:
        jsr     rd_colours              ; band ends, colours, palette shadow (before the slow part)
        jmp     rd_night_mask           ; D30: night emphasis for the NMI / line-60 PPUMASK writes

; ---- D33 even frame: the slopes $7D-$96 and $A0:$A1 of the odd pass are exact while $5E/$60 are unchanged (they
;      depend only on $5E, $60 and static tables; STAGE5_TRAFFIC_RE.md section 1: 2,469/2,469 pairs): only $7C is
;      recomputed with this frame's $6D.  Otherwise ($5E/$60 set outside the odd path: boot, leg start, a poke, or
;      no odd pass since the last accumulate) the full pass, which skips the projection on even frames.
_rd_even_geo::
        lda     _rd_geo_ok
        beq     1$
        lda     *g_5E
        cmp     _rd_geo_5E
        bne     1$
        lda     *g_60
        cmp     _rd_geo_60
        bne     1$
        jmp     _rd_top_x               ; B05D-B0FE, B173: $7C (traffic.s)
1$:     jmp     _atari_geometry

; ---- NES pad (standard read, A first); tests may force it
rd_pad_read:
        lda     _rd_pad
        sta     _rd_pad_prev
        lda     _rd_test_ctl
        beq     1$
        lda     _rd_test_pad
        sta     _rd_pad
        rts
1$:     lda     #1
        sta     0x4016
        lsr     a
        sta     0x4016
        ldx     #8
2$:     lda     0x4016
        lsr     a
        rol     _rd_pad
        dex
        bne     2$
        rts

; ---- pad -> Atari stick 0 (D17): PORTA (_rd_porta, active low) up = bit 0 from pad Up, down = bit 1 from pad B,
;   left = bit 2, right = bit 3; TRIG0 = pad A (read from _rd_pad bit 7 by speed.s / dash.s).  Up and B together
;   (impossible on an Atari stick): B wins (up bit left high).  The speed logic is speed.s (Stage 5 step 1).
;   PLACEHOLDER test helpers (user decision 5, 2026-12-10; the others are removed): SELECT + START = jump near the city
;   (driving only: inert on the map and during a tune); SELECT + A = end the leg now (driving or tune).  The stick
;   is centred while SELECT is held.
rd_placeholder:
        lda     #0xFF
        sta     _rd_porta               ; stick released
        lda     _rd_pad
        and     #PAD_SEL
        beq     5$
        lda     g_map_pend              ; on the map SELECT is the starting time: a normal map frame
        bne     5$
        lda     _rd_pad_prev            ; SELECT held: SELECT+A (edge) = map.s mode 1 (leg end shortcut).  On the map it
        eor     #0xFF                   ;   does nothing: the leg starts on a plain A press (map.s map_frame).
        and     _rd_pad
        tax
        and     #PAD_START              ; SELECT+START: test jump near the city (driving only, not during a tune)
        beq     6$
        lda     g_map_pend
        ora     g_5D
        bne     9$
        jmp     _rd_skip_state
6$:     txa
        and     #PAD_A
        beq     9$
        lda     #1
        jsr     _map_call               ; X and Y are preserved
9$:     rts
5$:     lda     _rd_pad                 ; Atari stick bits, active low (pad Down is not mapped, D17)
        and     #(PAD_UP | PAD_LEFT | PAD_RIGHT)
        tax
        lda     rd_stick,x
        bit     _rd_pad                 ; V = pad B
        bvc     53$
        ora     #0x01                   ; B wins over Up: up released
        and     #0xFD                   ; B = stick down
53$:    sta     _rd_porta
        lda     g_map_pend              ; Stage 5 step 5 (map.s, bank 5): pending -> map frame (stick every 8th frame).
        beq     54$                     ;   Not run while SELECT is held (the stick is neutral then, no pick).
        lda     #2
        jsr     _map_call
54$:    rts
; PORTA for pad & $0B (bit 0 right, bit 1 left, bit 3 up; 4-7 unused): $F0 | stick, 0 = pressed
rd_stick:
        .db     0xFF, 0xF7, 0xFB, 0xF3, 0xFF, 0xF7, 0xFB, 0xF3, 0xFE, 0xF6, 0xFA, 0xF2

; =====================================================================================================
; steer_input $AADC .. $AC74 (falls into police_hold at $AC77 = return here).  PORTA -> _rd_porta.
steer_input:
        lda     _rd_porta               ; AADC LDA PORTA
        and     #0x0F
        eor     #0x0F
        ora     *g_28
        sta     *0xA4
        lda     g_02
        and     #0x0F
        tax
        lda     *g_5F
        cmp     #0x58
        bcc     L_AAF4
        lda     #0x58
L_AAF4: jsr     sub_93AD
        sty     *0xA9
        bit     g_77
        bvc     L_AAFE
        lsr     a
L_AAFE: ldy     g_69
        beq     L_AB04
        lda     #0x0C
L_AB04: cmp     #0x08
        bcs     L_AB0A
        lda     #0x08
L_AB0A: jsr     sub_93AD
        sty     *0xA8
        lsr     a
        jsr     sub_93AD
        sty     *0xAB
        lda     *g_5F
        bne     L_AB1C
        jmp     _tr_police_hold         ; AB19 JMP police_hold (traffic.s)
L_AB1C: ldy     #0x01
        lda     g_69
        beq     L_AB28
        and     #0x10
        beq     L_AB44
        bne     L_AB78
L_AB28: lda     _rd_demo                ; attract demo: follow the road on curves too
        bne     90$
        lda     g_5C
        bne     L_AB40
        lda     *g_5E
        bne     L_AB3D
90$:    lda     g_3F
        sec
        sbc     *g_26
        and     #0xFC
        beq     L_AB3D
        bcc     L_AB44
        bcs     L_AB78
L_AB3D: jmp     L_AC25
L_AB40: bit     *0xCA
        bmi     L_AB71
L_AB44: lda     #0x00
        sec
        sbc     *0xA8
        tax
        clc
        and     g_27
        adc     g_29
        sta     g_29
        lda     *0xA4
        cmp     #0x48
        bne     L_AB5C
        txa
        ldx     #0x00
        beq     L_AB5D
L_AB5C: txa
L_AB5D: bit     *g_28
        bvs     L_AB63
        bvc     L_AB6D
L_AB63: lda     g_hzhi
        cmp     #0x24
        lda     #0x00
        bcc     L_AB6D
        tax
L_AB6D: clc
        jmp     view_scroll
L_AB71: inc     g_5A
        bvc     L_AB78
        jmp     L_AC25
L_AB78: lda     *0xA8
        tax
        clc
        and     g_27
        adc     g_29
        sta     g_29
        lda     *0xA4
        cmp     #0x84
        bne     L_AB8D
        txa
        ldx     #0x00
        beq     L_AB8E
L_AB8D: txa
L_AB8E: bit     *g_28
        bpl     view_scroll
        lda     g_hzhi
        cmp     #0x24
        lda     #0x00
        bcc     view_scroll
        tax
; ---- view_scroll $AB9C: A = view delta -> $6D, X = horizon delta -> $07 / $0A0F / $31
view_scroll:
        clc
        adc     *g_6D
        sta     *g_6D
        txa
        clc
        bpl     L_ABE7
        sta     *0xA7
        lda     g_07
        sta     *0xAA
        and     #0x07
        adc     *0xA7
        and     #0x07
        sta     g_07
        bcs     L_ABCD
        lda     g_hzlo
        clc
        adc     #0x02
        bcc     L_ABC0
        inc     g_hzhi
L_ABC0: cmp     #0x6D
        bcc     L_ABCA
        bit     g_34
        bmi     L_ABCA
        lda     #0x67
L_ABCA: sta     g_hzlo
L_ABCD: lda     g_07
        sec
        sbc     *0xAA
        and     #0x07
        sta     *0xAA
        lda     #0x08
        sec
        sbc     *0xAA
        sta     *0xAA
        lda     g_31
        sec
        sbc     *0xAA
        sta     g_31
        jmp     L_AC25
L_ABE7: sta     *0xA7
        lda     g_07
        sta     *0xAA
        and     #0x07
        adc     *0xA7
        sta     *0xA8
        and     #0x07
        sta     g_07
        lda     *0xA8
        and     #0xF8
        beq     L_AC15
        lda     g_hzlo
        sec
        sbc     #0x02
        bcs     L_AC08
        dec     g_hzhi
L_AC08: cmp     #0x62
        bcs     L_AC12
        bit     g_34
        bmi     L_AC12
        lda     #0x67
L_AC12: sta     g_hzlo
L_AC15: lda     g_07
        sec
        sbc     *0xAA
        and     #0x07
        sta     *0xAA
        lda     g_31
        clc
        adc     *0xAA
        sta     g_31
L_AC25: dey
        bmi     L_AC77
        lda     g_5D
        bne     L_AC77
        bit     *g_5E
        bvc     L_AC77
        bmi     L_AC53
        ldx     *0xA9
        lda     #0x00
        sec
        sbc     *0xAB
        sta     *0xAB
        clc
        and     g_27
        adc     g_29
        sta     g_29
        lda     #0x00
        bit     *g_28
        bvs     L_AC50
        lda     *0xA4
        cmp     #0x84
        bne     L_AC72
        beq     L_AC6E
L_AC50: jmp     view_scroll
L_AC53: lda     #0x00
        sec
        sbc     *0xA9
        tax
        lda     *0xAB
        clc
        and     g_27
        adc     g_29
        sta     g_29
        lda     #0x00
        bit     *g_28
        bmi     L_AC50
        lda     *0xA4
        cmp     #0x48
        bne     L_AC72
L_AC6E: lda     #0x00
        beq     L_AC50
L_AC72: lda     *0xAB
        jmp     L_AC50
L_AC77: jmp     _tr_police_hold         ; AC77 police_hold (traffic.s; then $ACDD = _rd_curve)

; ---- sub_93AD: Y = ((A >> 1) + tab_9273[X]) >> 4, A = A >> 1
sub_93AD:
        lsr     a
        pha
        clc
        adc     _T9273,x
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tay
        pla
        rts

; =====================================================================================================
; $ACDD/$ACF7-$AD1F curve_dist_step, $AED2 band pointer, $AEE0 curve_step, $AF4B scene_colours
_rd_curve::
        ldy     #0x00                   ; ACDD
        sty     g_FC
        sty     *0xA8
        ldx     #0x07                   ; ACE3 $C2 = number of objects in $62-$68
1$:     lda     g_62-1,x
        beq     2$
        iny
2$:     dex
        bne     1$
        ; ACED-ACF3 hour_update ($79 = (tod >> 2) & $0F): not carried over, $79 stays the PLACEHOLDER hour
        ; (fixed 15 until the clock / tod stage)
        sty     *0xC2                   ; ACF5
        sec                             ; ACF7
        lda     g_5D
        beq     curve_dist_step
        rts                             ; ACFC JMP drive_tail: a tune is playing
curve_dist_step:
        bit     *g_2F                   ; ACFF
        bpl     L_AD19
        lda     *g_5F
        asl     a
        sta     *0xA7
        lda     *g_5F
        sec
        sbc     g_76
        sta     g_FC
        asl     a
        sta     *0xA8
        lda     *g_60
        sec
        sbc     *0xA7
        sta     *g_60
L_AD19: php
        lda     g_61
        sec
        sbc     *0xA8
        sta     g_61
        jsr     _tr_objects             ; AD21-AED0 band shift / spawn / $76 / radar (traffic.s; C = $61 borrow)
L_AED2: bit     *g_2F
        bpl     curve_step
        lda     g_61
        lsr     a
        and     #0x78
        clc
        adc     #0x5C
        sta     *g_09
_rd_curve_step::
curve_step:
        plp                             ; AEE0
        bcs     L_AF18
        lda     *g_5E
        and     #0x07
        beq     L_AEFF
        lsr     a
        bne     L_AEFB
        lda     *g_5E
        and     #0x30
        sta     *g_5E
        asl     a
        asl     a
        ora     *g_5E
        sta     *g_5E
        jmp     L_AF41
L_AEFB: dec     *g_5E
        bne     L_AF41
L_AEFF: bit     g_34
        bpl     L_AF12
        lda     *g_5E
        and     #0xC0
        ldx     g_hzhi
        cpx     #0x24
        bcs     L_AF44
        ora     #0x17
        bne     L_AF49
L_AF12: lda     g_6A
        beq     L_AF1B
        dec     g_6A
L_AF18: jmp     L_AF41
L_AF1B: lda     g_5A
        and     #0x30
        cmp     #0x20
        bne     L_AF25
        lda     #0x00
L_AF25: sta     *0xA8
        lda     g_5B
        sta     g_6A
        lda     *0xA8
        eor     *g_5E
        and     #0x30
        beq     L_AF39
        lda     *0xA8
        ora     #0x07
        sta     *0xA8
L_AF39: lda     *g_5E
        asl     a
        asl     a
        ora     *0xA8
        sta     *g_5E
L_AF41: jmp     scene_colours
L_AF44: sec
        ror     g_34
        ora     #0x07
L_AF49: sta     *g_5E
scene_colours:
        ldy     g_30                    ; AF4B
        cpy     #0x0E
        beq     L_AF5A
        ldx     g_79
        lda     _T90E1+0x1D,x
        sta     *0xA7
        beq     L_AF5D
L_AF5A: lda     _T90E1+0x1D,y
L_AF5D: cpy     #0x0D
        bne     L_AF6D
        ldx     *0xA7
        bne     L_AF6D
        lda     #0x06
        sta     g_42
        lda     #0x0E
        bne     L_AF6F
L_AF6D: sta     g_42
L_AF6F: asl     a
        asl     a
        asl     a
        sta     g_77
        ldx     g_79
        lda     #0x02
        cpy     #0x0E
        beq     L_AF7F
        lda     _T91E1+0x30,x
L_AF7F: sta     g_00
        eor     #0x03
        sta     g_0B
        rts

; =====================================================================================================
; D30 (user, 2026-12-05): at night the picture above the dashboard is darkened with all three PPUMASK colour
; emphasis bits (NTSC 2C02). Night = the Atari's own test in scene_colours: not fog ($30 != $0E, fog skips the
; hour) and ground_colour_tab[$79] = 0 (hours 3-8, incl. snow nights). The NMI and the line-60 write use
; _rd_mask_top; the line-178 write (dashboard) keeps the plain _shadow_PPUMASK.
rd_night_mask:
        lda     *_shadow_PPUMASK
        ldx     g_30
        cpx     #0x0E
        beq     1$
        ldx     g_79
        ldy     _T90E1+0x1D,x           ; ground_colour_tab[$79]
        bne     1$
        ora     #0xE0                   ; emphasis R+G+B
1$:     sta     *_rd_mask_top
        rts

; =====================================================================================================
; colours: band_tables $7B25-$7B46
rd_dusk:        .db     0x34,0x44,0x54,0x64,0x74,0x84,0x84    ; tab_90F2, tod $24-$2A
; (band ends $F5-$FB from ($09), band colour base), the VBI horizon
; colours and the DLI road colour (tools/road_model.py vbi_state / decode), palette shadow, zone colours.
rd_colours:
        lda     g_map_pend              ; Stage 6 step 4: pending = the map screen; its palette (mapscreen.s upload) stays
        beq     rdc_go
        rts
rdc_go:
        ldy     #0x06                   ; 7B25
1$:     lda     [*g_09],y
        sta     0x00F5,y
        dey
        bpl     1$
        ldy     #0x02                   ; 7B34
        lda     g_42
        beq     3$
        ldx     g_30
        cpx     #0x0D
        bne     2$
        cmp     #0x06
        beq     3$
2$:     ldy     _T91E1+0x37,x
3$:     sty     _rd_bandbase
        ; ---- sky = COLBK $00 (VBI; the dusk ramp of beam 73-78 is not ported: one backdrop)
        lda     g_00
        ldx     g_30                    ; dusk (VBI $BE13): tod $2A-$24 overrides the sky, not in fog
        cpx     #0x0E
        beq     31$
        ldx     g_75
        cpx     #0x24
        bcc     31$
        cpx     #0x2B
        bcs     31$
        lda     rd_dusk-0x24,x
31$:
        jsr     rd_sky_n                ; sky + horizon use the grey ladder (_rd_a2n_sky)
        sta     __crt0_paletteShadow+0
        ; ---- horizon PF0 ($13) / PF1 / PF2: snow at night 4/6/8, else tables by ($42 ? terrain : hour)
        lda     g_42
        cmp     #0x06
        bne     4$
        lda     g_30
        cmp     #0x0D
        bne     4$
        lda     #0x04
        ldx     #0x06
        ldy     #0x08
        bne     6$
4$:     ldx     g_79
        lda     g_42
        beq     5$
        ldx     g_30
5$:     ldy     _T91E1,x                ; PF2
        lda     _T91E1+0x20,x                ; PF1
        sta     *0xA7
        lda     _T91E1+0x10,x                ; PF0 ($13)
        ldx     *0xA7
6$:     jsr     _rd_city_col            ; VBI $BE72-$BECB: the city's colours while $33 != 8 (city.s)
        ; A = PF0, X = PF1, Y = PF2 (Atari)
        sty     *0xA7
        jsr     rd_sky_n                ; (keeps X)
        sta     __crt0_paletteShadow+1
        txa
        jsr     rd_sky_n
        sta     __crt0_paletteShadow+2
        lda     *0xA7
        jsr     rd_sky_n
        sta     __crt0_paletteShadow+3
        ; ---- ground COLBK = $42; road COLPF2 = tab_90E1[$42 ? terrain : hour], snow at night 2
        lda     g_42
        sta     _rd_ground_a
        jsr     rd_ground_n             ; day terrain ladder (D31), fog: grey ladder (D29)
        sta     _rd_ground_n
        sta     __crt0_paletteShadow+4
        sta     __crt0_paletteShadow+7
        sta     __crt0_paletteShadow+10
        ldx     g_79
        lda     g_42
        beq     7$
        ldx     g_30
        cmp     #0x06
        bne     7$
        cpx     #0x0D
        bne     7$
        lda     #0x02
        bne     8$
7$:     lda     _T90E1,x
8$:     sta     _rd_road_a
        jsr     rd_road_n
        cmp     #0x0F                   ; D42: the day road is dark grey, not black; night and snow night keep $0F
        bne     82$
        ldx     g_42
        beq     82$
        cpx     #0x06
        bne     81$
        ldx     g_30
        cpx     #0x0D
        beq     82$
81$:    lda     #0x2D
82$:    sta     _rd_road_n
        sta     __crt0_paletteShadow+6
        sta     __crt0_paletteShadow+12
        sta     *_rd_road_z             ; BG2 slot 3 ($3F0B, shadow+9) holds the message colour above line 59
        jsr     _ds_msgcol
_rd_zone_begin::
        ; ---- zone band colours (ZoneColours): per zone y = 0..2, reference line threshold T_y:
        ;      band X = walk X = 6 down while $F5,X >= T_y; colour = base + 6 - X
        ldy     #0
10$:    ldx     #6
11$:    lda     *0xF5,x
        cmp     _rd_ref_t,y
        bcc     12$
        dex
        bne     11$
12$:    stx     _rd_ztmp
        lda     #6
        sec
        sbc     _rd_ztmp
        clc
        adc     _rd_bandbase            ; Atari band colour c
        sta     _rd_ztmp
        jsr     rd_road_n               ; v (keeps Y)
        jsr     rd_band_n               ; D42 / D43 (keeps Y)
        ; contrast: v == NES ground (road) while the Atari colours differ -> $0F becomes $2D; grey road: $2D -> $00 (D29, D42)
        cmp     _rd_ground_n
        bne     13$
        jsr     rd_contrast_g
13$:    cmp     _rd_road_n
        bne     14$
        jsr     rd_contrast_r
14$:    sta     _rd_zwant,y
        ; hold: a new colour is shown once it has been wanted Z_PERSIST frames in a row
        ldx     _rd_zvalid
        beq     17$
        cmp     _rd_zcur,y
        beq     16$
        cmp     _rd_zcand,y
        beq     15$
        sta     _rd_zcand,y
        lda     #1
        sta     _rd_zage,y
        bne     18$
15$:    lda     _rd_zage,y
        clc
        adc     #1
        sta     _rd_zage,y
        cmp     #Z_PERSIST
        bcc     18$
        lda     _rd_zcand,y
17$:    sta     _rd_zcur,y
16$:    lda     #Z_NONE
        sta     _rd_zcand,y
        lda     #0
        sta     _rd_zage,y
18$:    iny
        cpy     #3
        bne     10$
        lda     #1
        sta     _rd_zvalid
        lda     _rd_zcur+0
        sta     __crt0_paletteShadow+5
        lda     _rd_zcur+1
        sta     __crt0_paletteShadow+8
        lda     _rd_zcur+2
        sta     __crt0_paletteShadow+11
_rd_zone_end::
        rts

; D42 / D43 zone band colour: in A = NES colour of the band, _rd_ztmp = its Atari colour; out A. A band in the road's own
; Atari colour shows the NES road colour; else by day (not the snow night) borders and stripes are white. Uses X, keeps Y.
rd_band_n:
        tax
        lda     _rd_ztmp
        eor     _rd_road_a
        and     #0xFE
        bne     1$
        lda     _rd_road_n
        rts
1$:     lda     g_42
        beq     3$
        cmp     #0x06
        bne     2$
        lda     g_30
        cmp     #0x0D
        beq     3$
2$:     lda     #0x20
        rts
3$:     txa
        rts

; contrast helpers: in A = v (NES), _rd_ztmp = Atari colour; out A = v, or $0F -> $2D, or in fog (g_30 = $0E,
; D29: ground/road $2D) $2D -> $00 (spike_a_layout.CONTRAST / CONTRAST_FOG). Keep Y.
rd_contrast_g:
        pha
        lda     _rd_ztmp
        eor     _rd_ground_a
        jmp     rd_contrast
rd_contrast_r:
        pha
        lda     _rd_ztmp
        eor     _rd_road_a
rd_contrast:
        and     #0xFE                   ; same Atari colour (>> 1) -> keep
        beq     2$
        pla
        cmp     #0x0F
        bne     1$
        lda     #0x2D
        rts
1$:     cmp     #0x2D
        bne     3$
        ldx     _rd_road_n              ; grey road (fog, D42 day)
        cpx     #0x2D
        bne     3$
        lda     #0x00
3$:     rts
2$:     pla
        rts

; ground colour (COLBK = $42): D31 (user, 2026-12-05: day roadsides never black, hues vary as on the Atari,
; lightened so the darkest is not black): day ground_colour_tab values $14 olive (terrain $0A) -> $18, $E2 green
; ($0B) -> $19, $C0 dark green ($0C) -> $0A, $E0 near-black brown (9, $0F) -> $07; everything else via rd_road_n.
; in A = Atari colour; out A = NES. Uses X, keeps Y.
rd_ground_n:
        ldx     #3
1$:     cmp     rd_gnd_a,x
        beq     2$
        dex
        bpl     1$
        jmp     rd_road_n
2$:     lda     rd_gnd_n,x
        rts
rd_gnd_a:       .db 0x14, 0xE2, 0xC0, 0xE0
rd_gnd_n:       .db 0x18, 0x19, 0x0A, 0x07

; road-area colour (ground COLBK, road COLPF2, zone band colours): in A = Atari colour; out A = NES. Fog only
; (g_30 = $0E, D29, user 2026-12-05): greys $00-$0E through the sky ladder _rd_a2n_sky, else _rd_a2n
; (spike_a_layout.road_a2n). Uses X, keeps Y.
rd_road_n:
        lsr     a
        tax
        lda     g_30
        cmp     #0x0E
        bne     1$
        cpx     #8
        bcs     1$
        lda     _rd_a2n_sky,x
        rts
1$:     lda     _rd_a2n,x
        rts

; sky + horizon colour: in A = Atari colour; out A = NES. Greys ($00-$0E: index < 8) through the ladder
; _rd_a2n_sky (night art stays visible on the dark-grey night sky; user 2026-12-05), else _rd_a2n. Uses Y, keeps X.
rd_sky_n:
        lsr     a
        tay
        cpy     #8
        bcs     1$
        lda     _rd_a2n_sky,y
        rts
1$:     lda     _rd_a2n,y
        rts

; ---- road_markings $B412-$B429 (odd frames; the 47-step bitmap loop is replaced by the pointer vp)
rd_markings:
        lda     g_5D
        bne     rd_vp_set
        lda     *g_5F
        asl     a
        cmp     #0x76
        bcc     1$
        lda     #0x74
1$:     sta     *0xA7
        lda     g_2B
        sec
        sbc     *0xA7
        sta     g_2B
; vp = VAR + 64 * ($2B >> 4)
rd_vp_set:
        lda     g_2B
        asl     a
        asl     a
        and     #0xC0
        sta     *_rd_vp
        lda     g_2B
        rol     a
        rol     a
        rol     a
        and     #0x03
        clc
        adc     #>_rd_var
        sta     *_rd_vp+1
        rts
