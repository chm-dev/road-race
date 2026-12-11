;
; flow.s - Stage 6 step 2a: leg end (Atari leg_end $A66D, arrival stand-in), timer out (timer_out $A5E4) and the
; leg-timer zero test (the frame_body test $A572-$A576).  PRG bank 5 (area _CODE_5), entered through map.s
; (_map_entry: mode 1 = leg end stand-in on SELECT+A while driving, mode 3 = timer zero test on a driving frame,
; through the _FIXHI trampoline _map_call).  Model: tools/nes_flow_model.py (leg_end, timer_out, timer_tick);
; write-up: docs/STAGE6_FLOW_PORT.md.
;
; The 2A03 has no decimal mode: every BCD add is binary + fix-up (fl_add; map_b2n / map_n2b from map.s).
; The countdown (sub_844D) is in dash.s (_ds_every, bcd_dec), gated there on player game, timer != 0, frame & $1F == 0
; and $5D == 0; it runs only on driving frames because the pending frames are frozen in road_live.s.
;
; Step 4g (docs/STAGE6_MAP_STATUS_MPH.md): flow_mph (avg_mph, MPH digits) and flow_place (field_place_tbd, the rank) run
; in flow_leg_end; flow_timer_out sets the status line 5.  The texts themselves are mapscreen.s (rank and status rows).
; Not ported here (documented in docs/STAGE6_FLOW_PORT.md): the mode bit 7 ($3E) write, tab_7564, the standings insert
; and the records in RAM (the place reads the default records from the image), the WELCOME / SORRY sound.  S6-2b
; (race.s): map_mark_leg, race_end_check, the tune counter.
;
        .module flow

        .globl  flow_leg_end, flow_timer_check, flow_timer_out
        .globl  map_b2n, map_n2b
        .globl  race_tune, race_mark             ; race.s (bank 5)
        .globl  g_37, g_38, g_5C, g_5D, g_3C, g_3D, g_A2, g_A3, g_F3, g_F4, g_map_pend, g_02
        .globl  g_6E, g_6F, g_70, g_flow_status, g_71, g_72, g_73
        .globl  g_mph0, g_mph1, g_mph2, flow_mph, _map_tab40
        .globl  g_status, g_place, _tx_dirty                    ; map.s / mapscreen.s (step 4g)
        .globl  g_route, g_goal, flow_place                     ; step 4g place (route and goal set by map.s map_reset)
        .globl  map_rec, map_chk, map_thr_hi, map_thr_lo, map_tab8c21, map_bcd, map_rbase, map_cbase  ; map_screen_data.s

        .globl  g_75, g_79, g_tod74, _rd_demo

        .area   _BSS
g_tod74::       .ds 1                   ; Atari $74 tod_sub
g_tod18:        .ds 1                   ; Atari $18 tod_div4
g_6E::          .ds 1                   ; Atari $6E miles total, hi (BCD, 3 bytes $6E-$70)
g_6F::          .ds 1                   ; Atari $6F miles total, mid
g_70::          .ds 1                   ; Atari $70 miles total, lo
g_flow_status:: .ds 1                   ; Atari status line index (timer_out: 5 = DISQUALIFIED); text not in the NES image
g_71::          .ds 1                   ; Atari $71 ET clock, hours hundreds (BCD; race total, zeroed by OPTION only)
g_72::          .ds 1                   ; Atari $72 ET hours (BCD)
g_73::          .ds 1                   ; Atari $73 ET minutes (BCD)
fl_a::          .ds 1                   ; fl_add operands and scratch
fl_b::          .ds 1
fl_c::          .ds 1                   ; carry in (and out) of fl_add
fl_t::          .ds 1
; Stage 6 step 4g: avg_mph (Atari $848F) as a restoring divide.  fdm_m = dividend / quotient (4 B), fdm_r = remainder
; (4 B) and BCD staging (4 B), fdm_d = divisor (3 B).  g_mph = the MPH digits (hundreds, tens, units; 0-9) in the first
; 3 bytes of a 4-byte block; the fourth byte (g_mph+3) and the block are the bb_mul10 scratch, written last.
; 15 new RAM bytes in all (docs/STAGE6_MAP_STATUS_MPH.md).
fdm_m::         .ds 4
fdm_r::         .ds 4
fdm_d::         .ds 3
g_mph::
g_mph0::        .ds 1
g_mph1::        .ds 1
g_mph2::        .ds 1
g_mph3::        .ds 1
; Stage 6 step 4g: field_place_tbd (flow_place).  g_route = route 1-4 (4 = U.S. Tour), g_goal = route_goal $36 (route 1:
; New York = $0B, from the dumps; set by map_reset).  fp_* = the place working set (18 RAM bytes in all with g_route/g_goal).
g_route::       .ds 1
g_goal::        .ds 1
fp_ac::         .ds 1                   ; AC of avg_mph (tab_40A6-mapped on every row that reaches it)
fp_k::          .ds 1                   ; row counter (0-9)
fp_base::       .ds 1                   ; record base of the route (0, 60, 120, 180)
fp_cbase::      .ds 1                   ; checkpoint base of the route (0, 52, 104)
fp_idx::        .ds 1                   ; record index (fp_base + 6 k)
fp_c0::         .ds 1                   ; checkpoint C0 (BCD) of city_from
fp_c1::         .ds 1                   ; checkpoint C1 (BCD)
fp_rb::         .ds 4                   ; binary miles of the row / the diff / R (Q mod 10000)
fp_cb::         .ds 4                   ; binary checkpoint C4 / threshold T / Tour R1

        .area   _CODE_5

; =====================================================================================================
; flow_timer_check: mode 3 (road_live.s, driving frames only, timer $37|$38 = 0).  Atari $A572-$A576: the timer test
; before the tune and the car checks.  A non-zero timer returns at once.
; Stage 6 step 4b: the ET clock (Atari clock_update $A51B) runs first, on every driving frame (road_live.s calls mode 3 on
; every driving frame now): player game only (BIT player_game / BPL), not while the tune runs ($5D != 0).  Cap 9:99:59
; -> timer_out (Atari $A527-$A53B).  Otherwise +1 minute when $02 & $1F == 0.  Then the leg timer zero test, then the
; tune step (race.s race_tune, $A60A).  A timer_out frame has no tune step (Atari $A5F7 JMP hour_update).
flow_timer_check::
        lda     _rd_demo                ; attract demo: no clock, no timeout; the time of day runs
        bne     ftc_go
        lda     g_5C
        bpl     ftc_timer               ; not the player's game: no clock
        lda     g_5D
        bne     ftc_timer               ; the tune is running: the clock stops
        lda     g_73
        cmp     #0x59
        bne     ftc_tick
        lda     g_72
        cmp     #0x99
        bne     ftc_tick
        lda     g_71
        cmp     #0x09
        bne     ftc_tick
        jmp     flow_timer_out          ; Atari JMP timer_out (the cap)
ftc_tick:
        lda     g_02
        and     #0x1F
        bne     ftc_timer
        jsr     et_tick
ftc_timer:
        lda     g_37
        ora     g_38
        bne     ftc_go
        jmp     flow_timer_out
ftc_go: jsr     tod_tick
        jmp     race_tune

; tod_tick $A5BF-$A601 and hour_update $ACED: every driving frame except the timer-zero frame (STAGE5_TOD_RE R1-R6).
tod_tick:
        dec     g_tod18                 ; 3,2,1,0, wraps to 3
        bpl     tt_hour
        lda     #3
        sta     g_tod18
        lda     g_tod74
        dec     g_tod74                 ; 0 -> $FF: the tod step (one per 1,024 frames)
        cmp     #0
        bne     tt_hour
        lda     g_75
        and     #0x3F
        bne     tt_1
        lda     #0x3F
        sta     g_75
        bne     tt_hour
tt_1:   cmp     #0x24
        bne     tt_2
        lda     g_75
        sec
        sbc     #0x0C
        sta     g_75
tt_2:   dec     g_75
tt_hour:
        lda     g_75
        lsr     a
        lsr     a
        and     #0x0F
        sta     g_79
        rts

; et_tick: $73 (minutes) +1 BCD; at 60 -> 00 and the hours carry ($72, then $71).  Uses fl_add (binary + fix-up).
et_tick:
        lda     g_73
        sta     fl_a
        lda     #1
        sta     fl_b
        lda     #0
        sta     fl_c
        jsr     fl_add                  ; A = minutes + 1 (BCD), fl_c = 0 (never 100)
        cmp     #0x60
        bcc     etk_min
        lda     #0
        sta     g_73                    ; 59 -> 00
        lda     #1                      ; hours carry
        jmp     etk_hrs
etk_min:
        sta     g_73
        lda     #0
etk_hrs:
        sta     fl_c                    ; carry in
        lda     g_72
        sta     fl_a
        lda     #0
        sta     fl_b
        jsr     fl_add
        sta     g_72
        lda     g_71
        sta     fl_a
        lda     #0
        sta     fl_b
        jsr     fl_add                  ; carry from $72 (fl_c)
        sta     g_71
        rts

; =====================================================================================================
; flow_timer_out: Atari timer_out $A5E4 (model: tools/nes_flow_model.py timer_out).  $5C = 0 (game over), $5D = 1 (the
; SORRY tune starts, no sound), $38 = 1, status 5.  The Atari's tab_7564 = $36 and the hour_update jump are not ported
; (see the header).
flow_timer_out::
        lda     #0
        sta     g_5C
        lda     #1
        sta     g_5D
        sta     g_38
        lda     #5
        sta     g_flow_status
        sta     g_status                ; status line 5 = DISQUALIFIED: TIME HAS RUN OUT (the conditions row, mapscreen.s)
        lda     #1
        sta     _tx_dirty
        rts

; =====================================================================================================
; flow_leg_end: Atari leg_end $A66D, run when the tune is over (race.s race_tune) or by the SELECT+A shortcut
; (map.s map_leg_end).  $5D = 0.  Carry: $A3:$A2 = $38:$37 (the timer is not reset).  Miles: $70 += $F4,
; $6F += $F3 + carry, $6E += carry (BCD).  Player game: city_from = city_to, map_mark_leg (race.s).  The caller sets
; pending (g_map_pend = 1) and clears the pick, as the Atari's SEC/ROR $3E and map_select.
flow_leg_end::
        lda     #0
        sta     g_5D                    ; (SELECT+A may end a leg mid tune)
        lda     g_38
        sta     g_A3                    ; LDA timer_hi / STA carry_hours
        lda     g_37
        sta     g_A2                    ; LDA timer_lo / STA carry_min
        lda     #0
        sta     fl_c                    ; CLC
        lda     g_70
        sta     fl_a
        lda     g_F4
        sta     fl_b
        jsr     fl_add                  ; $70 += $F4 (carry out -> fl_c)
        sta     g_70
        lda     g_6F
        sta     fl_a
        lda     g_F3
        sta     fl_b
        jsr     fl_add                  ; $6F += $F3 + carry
        sta     g_6F
        lda     g_6E
        sta     fl_a
        lda     #0
        sta     fl_b
        jsr     fl_add                  ; $6E += carry
        sta     g_6E
        lda     g_5C
        bpl     fle_mph                 ; the city copy is the player game's only (Atari BIT player_game / BPL)
        lda     g_3D
        sta     g_3C                    ; LDY city_to / STY city_from
        jsr     race_mark               ; $A692-$A695 map_mark_leg (before the place: the Tour's $36)
        jsr     flow_place              ; Atari $A6CA field_place_tbd (player game only): the rank g_place
        lda     #1                      ; the rank row changed (mapscreen.s txw_rank)
        sta     _tx_dirty
fle_mph:
        jsr     flow_mph                ; Atari $A6A7 avg_mph: the MPH digits, LAST (flow_place's bcd_bin scratch is g_mph)
        rts

; =====================================================================================================
; fl_add: A = BCD fl_a, fl_b = BCD fl_b, fl_c = carry in (0/1).  Returns A = BCD (fl_a + fl_b + fl_c) mod 100, and
; fl_c = the carry out (1 when the sum is 100 or more).  Binary sum of the two binary values, then a decimal fix-up:
; s < 200 always, so one subtraction of 100 is enough.  Checked against the Atari ADC (model dec_adc) in
; tools/nes_flow_host.py (all valid pairs, carry 0/1).
fl_add::
        lda     fl_a
        jsr     map_b2n
        sta     fl_t                    ; binary a (0-99)
        lda     fl_b
        jsr     map_b2n                 ; binary b (0-99)
        clc
        adc     fl_t                    ; a + b (0-198)
        adc     fl_c                    ; + carry in (0-199; C stays 0)
        ldy     #0
        sty     fl_c
        cmp     #100
        bcc     fla_out
        sbc     #100                    ; C = 1 here (A >= 100)
        inc     fl_c                    ; INC leaves C alone
fla_out:
        jmp     map_n2b                 ; A = binary 0-99 -> BCD


; =====================================================================================================
; flow_mph (Stage 6 step 4g): the MPH digits of the Atari avg_mph ($848F / $8496) at the leg end.
;   The Atari subtracts D from a 4-byte dividend N = $6E:$6F:$70:$AD (AD = 0, so N = miles x 100) with the divisor
;   D = $AA:$AB:$AC = $71:$72:tab_40A6[$73] aligned to the low three bytes; BD:BE = floor(N / D) in BCD.  The map shows
;   the low 3 digits.  NES: binary restoring divide (fdiv), the same quotient (checked in tools/nes_flow_host.py).
;   D = 0 (ET 0:00, tab_40A6[0] = 0): the Atari loop never ends; the NES shows 000 (docs/STAGE6_MAP_STATUS_MPH.md).
;   Digits: g_mph0 = hundreds (BD lo), g_mph1 = tens (BE hi), g_mph2 = units (BE lo), each 0-9.
flow_mph::
        lda     #0                      ; D staging (BCD, 4 bytes): 00, hours hi, hours lo, tab_40A6[minutes]
        sta     fdm_r
        lda     g_71
        sta     fdm_r+1
        lda     g_72
        sta     fdm_r+2
        ldy     g_73
        lda     _map_tab40,y
        sta     fdm_r+3
        jsr     bcd_bin                 ; fdm_m = binary D (< 2^20)
        lda     fdm_m+1
        sta     fdm_d
        lda     fdm_m+2
        sta     fdm_d+1
        lda     fdm_m+3
        sta     fdm_d+2
        lda     g_6E                    ; N staging (BCD, 4 bytes): miles $6E $6F $70 and $AD = 0
        sta     fdm_r
        lda     g_6F
        sta     fdm_r+1
        lda     g_70
        sta     fdm_r+2
        lda     #0
        sta     fdm_r+3
        jsr     bcd_bin                 ; fdm_m = binary N (< 10^8)
        jsr     fdiv                    ; fdm_m = Q = floor(N / D), fdm_r = remainder
        lda     #0                      ; D = 1000: fdm_r = Q mod 1000
        sta     fdm_d
        lda     #0x03
        sta     fdm_d+1
        lda     #0xE8
        sta     fdm_d+2
        jsr     fdiv_fast
        jsr     mph_r_to_m              ; M = Q mod 1000
        lda     #0                      ; D = 100: hundreds = quotient low byte
        sta     fdm_d
        sta     fdm_d+1
        lda     #100
        sta     fdm_d+2
        jsr     fdiv_fast
        lda     fdm_m+3
        sta     g_mph0
        jsr     mph_r_to_m              ; M = remainder (0-99)
        lda     #0                      ; D = 10: tens, units
        sta     fdm_d
        sta     fdm_d+1
        lda     #10
        sta     fdm_d+2
        jsr     fdiv_fast
        lda     fdm_m+3
        sta     g_mph1
        lda     fdm_r+3
        sta     g_mph2
        rts

; mph_r_to_m: fdm_m = fdm_r (4 bytes).
mph_r_to_m:
        lda     fdm_r
        sta     fdm_m
        lda     fdm_r+1
        sta     fdm_m+1
        lda     fdm_r+2
        sta     fdm_m+2
        lda     fdm_r+3
        sta     fdm_m+3
        rts

; bcd_bin: fdm_r (4 BCD bytes, high first) -> fdm_m (binary).  Horner on the 8 nibbles: M = 10 M + nibble.
bcd_bin:
        lda     #0
        sta     fdm_m
        sta     fdm_m+1
        sta     fdm_m+2
        sta     fdm_m+3
        ldx     #0
bb_byte:
        lda     fdm_r,x
        pha
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        jsr     bb_mul10                ; M = 10 M + high nibble (X kept)
        pla
        and     #0x0F
        jsr     bb_mul10                ; M = 10 M + low nibble
        inx
        cpx     #4
        bne     bb_byte
        rts

; bb_mul10: A = nibble (0-9), X kept.  T (g_mph, 4 bytes) = M; M = 2M; T = 8M (three shifts); M = M + T + nibble.
bb_mul10:
        pha
        lda     fdm_m
        sta     g_mph
        lda     fdm_m+1
        sta     g_mph+1
        lda     fdm_m+2
        sta     g_mph+2
        lda     fdm_m+3
        sta     g_mph+3
        asl     fdm_m+3
        rol     fdm_m+2
        rol     fdm_m+1
        rol     fdm_m
        ldy     #3
bb_sh:  asl     g_mph+3
        rol     g_mph+2
        rol     g_mph+1
        rol     g_mph
        dey
        bne     bb_sh
        clc
        lda     fdm_m+3
        adc     g_mph+3
        sta     fdm_m+3
        lda     fdm_m+2
        adc     g_mph+2
        sta     fdm_m+2
        lda     fdm_m+1
        adc     g_mph+1
        sta     fdm_m+1
        lda     fdm_m
        adc     g_mph
        sta     fdm_m
        pla
        clc
        adc     fdm_m+3
        sta     fdm_m+3
        lda     #0
        adc     fdm_m+2
        sta     fdm_m+2
        lda     #0
        adc     fdm_m+1
        sta     fdm_m+1
        lda     #0
        adc     fdm_m
        sta     fdm_m
        rts

; fdiv: fdm_m = floor(fdm_m / fdm_d) (4-byte dividend, 32 steps), fdm_r = the remainder (4 bytes).  D = 0: both 0.
fdiv:
        lda     fdm_d
        ora     fdm_d+1
        ora     fdm_d+2
        bne     fdv_go
        lda     #0
        sta     fdm_m
        sta     fdm_m+1
        sta     fdm_m+2
        sta     fdm_m+3
        sta     fdm_r
        sta     fdm_r+1
        sta     fdm_r+2
        sta     fdm_r+3
        rts
fdv_go:
        lda     #0
        sta     fdm_r
        sta     fdm_r+1
        sta     fdm_r+2
        sta     fdm_r+3
        ldx     #32
fdv_lp:
        asl     fdm_m+3                 ; (M:R) << 1: the top bit of M enters R
        rol     fdm_m+2
        rol     fdm_m+1
        rol     fdm_m
        rol     fdm_r+3
        rol     fdm_r+2
        rol     fdm_r+1
        rol     fdm_r
        sec                             ; R = R - D (D is 3 bytes: its top byte is 0)
        lda     fdm_r+3
        sbc     fdm_d+2
        sta     fdm_r+3
        lda     fdm_r+2
        sbc     fdm_d+1
        sta     fdm_r+2
        lda     fdm_r+1
        sbc     fdm_d
        sta     fdm_r+1
        lda     fdm_r
        sbc     #0
        sta     fdm_r
        bcs     fdv_one                 ; no borrow: R >= D, quotient bit 1
        clc                             ; borrow: R = R + D again, quotient bit 0
        lda     fdm_r+3
        adc     fdm_d+2
        sta     fdm_r+3
        lda     fdm_r+2
        adc     fdm_d+1
        sta     fdm_r+2
        lda     fdm_r+1
        adc     fdm_d
        sta     fdm_r+1
        lda     fdm_r
        adc     #0
        sta     fdm_r
        jmp     fdv_next
fdv_one:
        lda     fdm_m+3
        ora     #1
        sta     fdm_m+3
fdv_next:
        dex
        bne     fdv_lp
        rts

; =====================================================================================================
; flow_place (Stage 6 step 4g): Atari field_place_tbd $84CE, the rank g_place (1-11) of the leg end (player game only,
; called from flow_leg_end after the city copy).  Literal listing order; BCD work in binary (exact for valid BCD: the
; tables and the divisor chain are valid BCD, see docs/STAGE6_MAP_STATUS_MPH.md; route 3 city 26 reads $0A, see there).
;   Routes 1-3: for each of the 10 standings rows (record bytes 19-21 = miles): diff = miles - checkpoint (C0:C1 of the
;   route table at city_from); a borrow = the row is passed (rank + 1).  Else avg_mph (N = diff x 100, D = ET hours and
;   the mapped minutes $AC, tab_40A6 applied on EVERY record that reaches avg_mph: the Atari quirk) and the speed test
;   sub_7B9E: (avg mod 10000) <= tab_7458:7480[tab_8C21[route] + rank - 1] passes the row (rank + 1); else stop.  No stop
;   in 10 rows: rank 11.
;   Tour (route 4): ET hours hi <> 0 and lo >= $41 -> rank 11.  Else R1 = (ET x 100 / (bcd_double[goal - 26] x 100))
;   mod 10000; rows: R2 = (record ET x 100 / 5000) mod 10000 (record bytes 22-24); R2 <= R1 passes (rank + 1).
flow_place::
        lda     #1
        sta     g_place
        lda     g_73
        sta     fp_ac                   ; AC = ET minutes (84D8 copies the ET into AA:AB:AC)
        lda     g_route
        cmp     #4
        bcc     fpr_r13
        jmp     fpt_tour
fpr_r13:
        tax
        dex                             ; route - 1
        lda     map_rbase,x
        sta     fp_base                 ; the record base of the route (6 B per row)
        sta     fp_idx
        lda     map_cbase,x
        sta     fp_cbase                ; the checkpoint base of the route (52 B)
        lda     #0
        sta     fp_k
fpr_rec:
        lda     g_3C                    ; C0 = map_chk[cbase + city], C1 = map_chk[cbase + city + 25]
        clc
        adc     fp_cbase
        tax
        lda     map_chk,x
        sta     fp_c0
        lda     map_chk+25,x
        sta     fp_c1
        ldx     fp_idx                  ; miles of the row: BCD staging [0, miles 19-21] -> binary fp_rb
        lda     #0
        sta     fdm_r
        lda     map_rec,x
        sta     fdm_r+1
        lda     map_rec+1,x
        sta     fdm_r+2
        lda     map_rec+2,x
        sta     fdm_r+3
        jsr     bcd_bin
        jsr     fp_m_to_rb
        lda     #0                      ; C = C0:C1 (BCD) -> binary fp_cb
        sta     fdm_r
        sta     fdm_r+1
        lda     fp_c0
        sta     fdm_r+2
        lda     fp_c1
        sta     fdm_r+3
        jsr     bcd_bin
        jsr     fp_m_to_cb
        sec                             ; diff = miles - C (4 bytes); borrow = the row is passed
        lda     fp_rb+3
        sbc     fp_cb+3
        sta     fp_rb+3
        lda     fp_rb+2
        sbc     fp_cb+2
        sta     fp_rb+2
        lda     fp_rb+1
        sbc     fp_cb+1
        sta     fp_rb+1
        lda     fp_rb
        sbc     fp_cb
        sta     fp_rb
        bcs     fpr_avg
        jmp     fpr_pass                ; borrow: negative diff, Atari BCS-free path: rank + 1, next row
fpr_avg:
        ldx     fp_ac                   ; avg_mph: AC = tab_40A6[AC] (every row that reaches it)
        lda     _map_tab40,x
        sta     fp_ac
        lda     #0                      ; D = [00, ET hours, mapped minutes] -> fdm_d (3 bytes)
        sta     fdm_r
        lda     g_71
        sta     fdm_r+1
        lda     g_72
        sta     fdm_r+2
        lda     fp_ac
        sta     fdm_r+3
        jsr     bcd_bin
        lda     fdm_m+1
        sta     fdm_d
        lda     fdm_m+2
        sta     fdm_d+1
        lda     fdm_m+3
        sta     fdm_d+2
        lda     fp_rb                   ; N = diff x 100 -> fdm_m
        sta     fdm_m
        lda     fp_rb+1
        sta     fdm_m+1
        lda     fp_rb+2
        sta     fdm_m+2
        lda     fp_rb+3
        sta     fdm_m+3
        lda     #0
        jsr     bb_mul10
        lda     #0
        jsr     bb_mul10
        jsr     fdiv                    ; fdm_m = Q
        jsr     fp_mod10000             ; fdm_r = Q mod 10000 (BD:BE)
        jsr     fp_r_to_rb              ; R = Q mod 10000 (BD:BE) in fp_rb
        jmp     fpr_test

; fpr_test: threshold of row (tab_8C21[route] + rank - 1) = (map_thr_hi, map_thr_lo) as BCD -> binary fp_cb; pass if
; R (fp_rb) <= T (fp_cb): rank + 1 and the next row; else the Atari carry set: stop with the rank.
fpr_test:
        ldx     g_route
        lda     map_tab8c21,x
        clc
        adc     g_place
        sec
        sbc     #1
        tax
        lda     #0
        sta     fdm_r
        sta     fdm_r+1
        lda     map_thr_hi,x
        sta     fdm_r+2
        lda     map_thr_lo,x
        sta     fdm_r+3
        jsr     bcd_bin
        jsr     fp_m_to_cb
        sec                             ; T - R: borrow = T < R = stop
        lda     fp_cb+3
        sbc     fp_rb+3
        lda     fp_cb+2
        sbc     fp_rb+2
        lda     fp_cb+1
        sbc     fp_rb+1
        lda     fp_cb
        sbc     fp_rb
        bcc     fpr_stop
fpr_pass:
        inc     g_place                 ; the row is passed: rank + 1
        lda     fp_idx
        clc
        adc     #6
        sta     fp_idx
        inc     fp_k
        lda     fp_k
        cmp     #10
        beq     fpr_all
        jmp     fpr_rec
fpr_all:
        lda     #11                     ; all 10 rows passed (or the Tour test): rank 11
        sta     g_place
fpr_stop:
        rts

; ---- Tour (route 4)
fpt_tour:
        lda     g_71                    ; ET hours hi <> 0 and lo >= $41: rank 11 (Atari $851F test)
        beq     fpt_go
        lda     g_72
        cmp     #0x41
        bcc     fpt_go
        lda     #11
        sta     g_place
        rts
fpt_go:
        lda     g_goal                  ; D1 = bcd_double_tab[goal - 26] x 100 (AA = 0, AB = bd, AC = 0)
        sec
        sbc     #26
        tax
        lda     #0
        sta     fdm_r
        sta     fdm_r+1
        lda     map_bcd,x
        sta     fdm_r+2
        lda     #0
        sta     fdm_r+3
        jsr     bcd_bin
        lda     fdm_m+1
        sta     fdm_d
        lda     fdm_m+2
        sta     fdm_d+1
        lda     fdm_m+3
        sta     fdm_d+2
        lda     g_71                    ; N1 = ET (hours hi, hours lo, minutes) x 100
        sta     fdm_r
        lda     g_72
        sta     fdm_r+1
        lda     g_73
        sta     fdm_r+2
        lda     #0
        sta     fdm_r+3
        jsr     bcd_bin
        jsr     fdiv                    ; Q1
        jsr     fp_mod10000             ; R1 (fdm_r) -> fp_cb (the Atari CD:CE)
        jsr     fp_r_to_cb
        lda     #0                      ; D2 = tab_8C3F ($50) x 100 = 5000
        sta     fdm_d
        lda     #0x13
        sta     fdm_d+1
        lda     #0x88
        sta     fdm_d+2
        lda     #183                    ; record 0, ET bytes 22-24 (offset 3 of its 6 B in route 4's rows)
        sta     fp_idx
        lda     #0
        sta     fp_k
fpt_rec:
        lda     #0                      ; N2 = [ET 22, 23, 24, 00] (x 100) -> binary
        ldx     fp_idx
        sta     fdm_r+3
        lda     map_rec,x
        sta     fdm_r
        lda     map_rec+1,x
        sta     fdm_r+1
        lda     map_rec+2,x
        sta     fdm_r+2
        jsr     bcd_bin
        jsr     fdiv                    ; Q2 = N2 / 5000
        jsr     fp_mod10000             ; R2 (fdm_r)
        sec                             ; R1 - R2 (fp_cb - fdm_r): borrow = R1 < R2 = stop
        lda     fp_cb+3
        sbc     fdm_r+3
        lda     fp_cb+2
        sbc     fdm_r+2
        lda     fp_cb+1
        sbc     fdm_r+1
        lda     fp_cb
        sbc     fdm_r
        bcs     fpt_pass
        jmp     fpr_stop
fpt_pass:
        inc     g_place                 ; R2 <= R1: the row is passed
        lda     fp_idx
        clc
        adc     #6
        sta     fp_idx
        inc     fp_k
        lda     fp_k
        cmp     #10
        beq     fpt_all
        jmp     fpt_rec
fpt_all:
        lda     #11
        sta     g_place
        rts

; ---- helpers: copies of the 4-byte work values, and fdm_d = 10000 with fdiv (fdm_r = fdm_m mod 10000)
fp_m_to_rb:
        lda     fdm_m
        sta     fp_rb
        lda     fdm_m+1
        sta     fp_rb+1
        lda     fdm_m+2
        sta     fp_rb+2
        lda     fdm_m+3
        sta     fp_rb+3
        rts
fp_m_to_cb:
        lda     fdm_m
        sta     fp_cb
        lda     fdm_m+1
        sta     fp_cb+1
        lda     fdm_m+2
        sta     fp_cb+2
        lda     fdm_m+3
        sta     fp_cb+3
        rts
fp_r_to_rb:
        lda     fdm_r
        sta     fp_rb
        lda     fdm_r+1
        sta     fp_rb+1
        lda     fdm_r+2
        sta     fp_rb+2
        lda     fdm_r+3
        sta     fp_rb+3
        rts
fp_r_to_cb:
        lda     fdm_r
        sta     fp_cb
        lda     fdm_r+1
        sta     fp_cb+1
        lda     fdm_r+2
        sta     fp_cb+2
        lda     fdm_r+3
        sta     fp_cb+3
        rts
fp_mod10000:                            ; fdm_r = fdm_m mod 10000 (fdm_m is clobbered)
        lda     #0x00
        sta     fdm_d
        lda     #0x27
        sta     fdm_d+1
        lda     #0x10
        sta     fdm_d+2
        jmp     fdiv_fast

; fdiv_fast: fdiv, except that M < D (the quotient is 0) takes no loop: R = M, Q = 0 (the same result; saves the
; 32 steps for the usual small quotient).  Used for the MPH digits and the place's mod 10000.
fdiv_fast:
        lda     fdm_m
        bne     fdf_go                  ; M >= 2^24 > D
        lda     fdm_m+1
        cmp     fdm_d
        bcc     fdf_small
        bne     fdf_go
        lda     fdm_m+2
        cmp     fdm_d+1
        bcc     fdf_small
        bne     fdf_go
        lda     fdm_m+3
        cmp     fdm_d+2
        bcc     fdf_small
fdf_go:
        jmp     fdiv
fdf_small:
        lda     fdm_m
        sta     fdm_r
        lda     fdm_m+1
        sta     fdm_r+1
        lda     fdm_m+2
        sta     fdm_r+2
        lda     fdm_m+3
        sta     fdm_r+3
        lda     #0
        sta     fdm_m
        sta     fdm_m+1
        sta     fdm_m+2
        sta     fdm_m+3
        rts
