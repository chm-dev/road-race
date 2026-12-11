;
; race.s - Stage 6 S6-2b steps S1-S4: arrival / timeout tune counter, new game, route tables, map_mark_leg (visited
; mask), race end, map scroll byte, final standings hand-over and rank.  PRG bank 5 (area _CODE_5): called from map.s and
; flow.s only (bank 5 is mapped).  Model: tools/nes_flow_model.py; write-up: docs/STAGE6_RACE_END_BUILD.md.
;
        .module race

        .globl  race_tune, race_new_game, race_mark, race_end, race_map_frame
        .globl  map_leg_end                     ; map.s
        .globl  map_rec, map_rbase              ; gen/map_screen_data.s (bank 5)
        .globl  g_14, g_msg, g_visit, g_screen, g_AE, g_dfrom, g_dto, g_newgame
        .globl  g_15, g_16, g_17, g_19, g_1A, g_1B, g_1C, g_1F, g_20, g_23, g_24, g_29, g_2C, g_34
        .globl  g_5A, g_5C, g_5D, g_5F, g_60, g_61, g_62, g_63, g_64, g_65, g_66, g_67, g_68, g_69, g_6A, g_6B, g_6C, g_6D
        .globl  clk_input, clk_start, g_tod74, g_prerace, _rd_pad
        .globl  g_6E, g_6F, g_70, g_71, g_72, g_73, g_75, g_76, g_79, g_02
        .globl  g_35, g_3C, g_3D, g_A2, g_A3, g_C9, g_route, g_goal, g_status, g_place, g_flow_status
        .globl  g_mph0, g_mph1, g_mph2, g_map_pend, g_map_pick, _map_req, _tx_dirty, _pump_beep

MSG_START = 0x5D                        ; $070D start value (sub_8000 $8066, changed pick $B8C6)
MSG_END   = 0xD4                        ; map DLI $8FE7: wraps back to $5D
MSG_WAIT  = 0x7A                        ; $B800: final standings once $070D >= $7A
TOUR_GOAL = 0x33                        ; $B956: Tour over when $36 >= $33
CITY_TOUR = 0x1A                        ; $B95A: TO shows city $1A ("TOUR")

        .area   _BSS
g_14::          .ds 1                   ; Atari $14: tune step delay (kept across tunes, as the Atari)
g_prerace::     .ds 1                   ; 1 = no leg driven yet in this game
clk_rep:        .ds 1                   ; SELECT repeat countdown (Atari $4A)
g_msg::         .ds 1                   ; Atari $070D: map status line scroll byte
g_visit::       .ds 4                   ; map_mark_leg as a 25-bit mask (bit city & 7 of byte city / 8)
g_screen::      .ds 1                   ; S5 hand-over (Atari $077E bit 7): 0 = map, 1 = final standings due
g_AE::          .ds 1                   ; Atari $AE: standings row 0-9; 10 = not in the table / disqualified
g_dfrom::       .ds 1                   ; city shown as FROM (Atari $0938 text)
g_dto::         .ds 1                   ; city shown as TO (Atari $0950 text)
g_newgame::     .ds 1                   ; non-zero: new game on route g_route at the next map frame (S6 / tests)
rc_bit:         .ds 1

        .area   _CODE_5

; routes 1-4 (4 = U.S. Tour).  route_start_city $1075 / route_end_city $107A at index route; the Tour starts in city 0
; with $35 = 0 ($A3FA-$A402); its $36 starts at $1A and counts the marked cities.
rt_start:       .db     0x0C, 0x00, 0x06, 0x00
rt_goal:        .db     0x0B, 0x18, 0x11, 0x1A
rt_mode:        .db     0x04, 0x04, 0x04, 0x00
rc_bits:        .db     0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80

; =====================================================================================================
; race_tune: tune_play $A60A-$A668, one driving frame with $5D != 0 (flow.s, after the timer test).  No sound.
; DEC $14; on underflow reload 2 (player) / 7, $5D += 1, at $60 (player) / $22 -> $5D = 0 = the tune is over and
; leg_end runs on the same frame.
race_tune::
        lda     g_5D
        beq     rt_rts
        dec     g_14
        bpl     rt_rts
        lda     #2
        ldx     #0x60
        bit     g_5C
        bmi     rt_len
        lda     #7
        ldx     #0x22
rt_len: sta     g_14
        inc     g_5D
        cpx     g_5D
        bne     rt_rts
        lda     #0
        sta     g_5D
        jmp     map_leg_end
rt_rts: rts

; =====================================================================================================
; race_new_game: start_pressed $A3BE-$A419 + screen_enter $A250, the state the NES has.  Reads g_route.  The caller then
; runs the default pick (map.s map_boot = $A266 LDA #$07 / JMP map_select_dest).  sub_8000's road state is also reset by
; the leg start (city.s _rd_leg_state / speed.s / traffic.s).
race_new_game::
        lda     #0
        ldx     #6
rn_obj: sta     g_62,x                  ; $62-$68 road objects
        dex
        bpl     rn_obj
        sta     *g_5F                   ; $A3CC: clear $5F-$73
        sta     *g_60
        sta     g_61
        sta     g_69
        sta     g_6A
        sta     g_6B
        sta     *g_6D
        sta     g_6E
        sta     g_6F
        sta     g_70
        sta     g_71
        sta     g_72
        sta     g_73
        sta     g_1B                    ; $A3D3-$A3DF
        sta     g_1A
        sta     g_19
        sta     g_20
        sta     g_34
        sta     g_A2
        sta     g_A3
        sta     g_15                    ; sub_8000 $800E-$8028
        sta     g_16
        sta     g_17
        sta     g_1F
        sta     g_2C
        sta     g_24
        sta     g_29
        sta     g_5D
        sta     g_C9
        sta     g_1C
        sta     g_mph0                  ; sub_8000 $8000-$8008: MPH 000
        sta     g_mph1
        sta     g_mph2
        sta     g_place                 ; sub_7BC1 / warm_start: no rank row
        sta     g_14                    ; warm_start $A061 clears the zero page (live: 0 at game 2's first tune)
        sta     g_flow_status
        sta     g_map_pick
        sta     g_screen
        sta     g_AE
        sta     g_newgame
        sta     g_visit                 ; $A409-$A40E: all cities unmarked
        sta     g_visit+1
        sta     g_visit+2
        sta     g_visit+3
        lda     #0x90                   ; $8051
        sta     g_6C
        lda     #0xFF                   ; $A3D1: player game
        sta     g_5C
        lda     #0x2A                   ; $A25E: full tank
        sta     g_23
        lda     #0x24                   ; $A258
        sta     g_76
        lda     #0x78                   ; $A254
        sta     g_5A
        lda     g_79                    ; $A3E3-$A3E7: tod = start hour x 4
        asl     a
        asl     a
        sta     g_75
        lda     #1                      ; pre-race map: SELECT picks the hour
        sta     g_prerace
        lda     #MSG_START
        sta     g_msg
        lda     #2                      ; $A3C4 START: beep_timer = 2 (snd.s)
        sta     _pump_beep
        lda     #1                      ; $A3E9: status line 1 (the default pick then writes the leg's line)
        sta     g_status
        sta     _tx_dirty
        sta     g_map_pend              ; $A3EE SEC / ROR mode
        sta     _map_req
        ldx     g_route
        dex
        lda     rt_mode,x
        sta     g_35
        lda     rt_goal,x
        sta     g_goal
        lda     rt_start,x
        sta     g_3C
        sta     g_dfrom
        ; fall through: $A411-$A416 mark the start city (the Tour counts it: $36 = $1B)

; map_mark_leg $8155 in mark mode, g_3C = the city: a newly marked city adds 1 to $36 on the Tour ($35 = 0, $8194-$81A0).
; Cities $19 / $1A have city 0's map address (tab_93FA / tab_9415), so they share its bit.
race_mark::
        lda     g_3C
        cmp     #25
        bcc     rm_city
        lda     #0
rm_city:
        tax
        and     #7
        tay
        lda     rc_bits,y
        sta     rc_bit
        txa
        lsr     a
        lsr     a
        lsr     a
        tax
        lda     g_visit,x
        and     rc_bit
        bne     rm_rts                  ; already visited
        lda     g_visit,x
        ora     rc_bit
        sta     g_visit,x
        lda     g_35
        bne     rm_rts
        inc     g_goal
rm_rts: rts

; =====================================================================================================
; Starting time (NES SELECT = Atari OPTION $A4D0): on the pre-race map each press, and every 49th held frame, moves the
; hour $79 down one step (the map dial, mapscreen.s map_dial).
clk_input::
        lda     g_prerace
        beq     ck_rts
        lda     _rd_pad
        and     #0x20                   ; SELECT
        bne     ck_held
        sta     clk_rep                 ; released: the next press acts at once
        rts
ck_held:
        dec     clk_rep
        bpl     ck_rts
        lda     #48
        sta     clk_rep
        lda     g_79
        sec
        sbc     #1
        and     #0x0F
        sta     g_79
        lda     #3                      ; status line 3 = SELECT STARTING TIME
        sta     g_status
        lda     #1
        sta     _tx_dirty
ck_rts: rts

; the first leg of a game starts: START $A3E1-$A3E7 (tod = hour x 4, tod_sub = $FF), ET = 0
clk_start::
        lda     g_prerace
        beq     ck_rts
        lda     #0
        sta     g_prerace
        sta     g_71
        sta     g_72
        sta     g_73
        lda     #0xFF
        sta     g_tod74
        lda     g_79
        asl     a
        asl     a
        sta     g_75
        rts

; =====================================================================================================
; race_end: race_end_check $B945 plus the FROM rule of sub_8000 $8099-$80B2.  Routes ($35 << 1 != 0): over when
; city_from == $36, then TO = city_from and FROM = the route's start city.  Tour: over when $36 >= $33, TO = city $1A;
; FROM stays city_from (sub_8000 tests >= $34, which 25 cities never reach).  Over: game_over_status $8145 ($5C = 0,
; status 6); the destination marker is hidden by mapscreen.s on status 6 ($C6 = $FF).  The destination test
; tab_94AD[city_to] == 0 is not ported (only index 27 is 0; no leg ends there).
race_end::
        ldx     g_3C                    ; X = FROM
        ldy     g_3D                    ; Y = TO
        lda     g_35
        asl     a
        beq     re_tour
        cpx     g_goal
        bne     re_show
        txa
        tay                             ; TO = city_from
        ldx     g_route
        lda     rt_start-1,x
        tax                             ; FROM = the route's start city
        jmp     re_over
re_tour:
        lda     g_goal
        cmp     #TOUR_GOAL
        bcc     re_show
        ldy     #CITY_TOUR
re_over:
        lda     #0
        sta     g_5C
        lda     #6
        cmp     g_status
        beq     re_show
        sta     g_status
        lda     #1
        sta     _tx_dirty
re_show:
        cpx     g_dfrom
        bne     re_new
        cpy     g_dto
        beq     re_rts
re_new: stx     g_dfrom
        sty     g_dto
        lda     #1
        sta     _tx_dirty
re_rts: rts

; =====================================================================================================
; race_map_frame: every map frame, before the input.  Map DLI $8FD1-$8FED: $070D += 2 when frame & 7 == 0, wraps $D4 ->
; $5D.  Then final_standings_check $B7FD: game over ($5C = 0) and $070D >= $7A: status 6 -> rank by ET, status 5 ->
; row 10; g_screen = 1 (S5 shows the standings).
race_map_frame::
        lda     g_02
        and     #7
        bne     rf_check
        ldx     g_msg
        inx
        inx
        cpx     #MSG_END
        bcc     rf_msg
        ldx     #MSG_START
rf_msg: stx     g_msg
rf_check:
        lda     g_screen
        bne     rf_rts
        bit     g_5C
        bmi     rf_rts
        lda     g_msg
        cmp     #MSG_WAIT
        bcc     rf_rts
        ldy     #10                     ; disqualified: row 10 ($B820)
        lda     g_status
        cmp     #5
        beq     rf_set
        cmp     #6
        bne     rf_rts
        ; rank $B834-$B84C: the first row whose record ET is strictly greater than yours (equal rows are passed), else
        ; 10.  The records are the default tables (user decision 1); map_rec = miles(3), ET(3) per row.
        ldx     g_route
        dex
        lda     map_rbase,x
        clc
        adc     #3
        tax
        ldy     #0
rk_row: lda     g_71
        cmp     map_rec,x
        bcc     rf_set
        bne     rk_next
        lda     g_72
        cmp     map_rec+1,x
        bcc     rf_set
        bne     rk_next
        lda     g_73
        cmp     map_rec+2,x
        bcc     rf_set
rk_next:
        txa
        clc
        adc     #6
        tax
        iny
        cpy     #10
        bne     rk_row
rf_set: sty     g_AE
        lda     #1
        sta     g_screen
rf_rts: rts
