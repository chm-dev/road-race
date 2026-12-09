;
; map.s - Stage 5 step 5: the map destination write, PRG bank 5 (area _CODE_5, with gen/map_tab.s).
; Spec: docs/STAGE5_STEP5_RE.md section 10; port notes: docs/STAGE5_MAP_PORT.md.
;
; The Atari's map_select_dest $B8A7-$B92D, carried over line by line (same 6502, same BCD arithmetic): the stick
; (PORTA | route_mode) & $0F & player_game matched against map_stick_dirs, then the leg row $8600 (city_to, hazard
; $32), the terrain row $8700 ($A8 -> terrain $30 at the leg start), last destination $AD, distance $3A/$39, leg
; miles $F3/$F4 and leg timer $37/$38 (carry $A2/$A3 + allowance).  Not ported here: the beep $070D/$03 (sound
; stage), the status line and sub_83AD after $B92D, race_end_check after a match (game over; later stage).
;
; NES input (no map screen, no drawing; docs/STAGE5_MAP_PORT.md):
;   pending (g_map_pend = 1): boot, and after a SELECT+A arrival stand-in.  map_frame runs on every pending frame
;   (rd_placeholder, road_live.s) and picks a destination on every 8th one (the Atari $C9 countdown $B899-$B8A4).
;   SELECT+A while pending: starts the leg if a destination was picked (g_map_pick); the leg then uses the Atari's
;   map_start_drive values (_rd_leg_state, city.s).  SELECT+A while driving: arrival stand-in = the Atari leg_end
;   carry and city_from = city_to, pending again.
;
; Entered ONLY through _map_call (_FIXHI trampoline below) with A = mode: 0 reset (rd_reset), 1 SELECT+A (edge),
; 2 map frame.  X and Y are preserved by the trampoline.  Reads/writes RAM and bank 5 only.
;
        .module map

        .globl  _map_entry, _map_call, _map_mode
        .globl  __current_bank, .identity
        .globl  _rd_porta, _rd_leg_req
        .globl  g_5C, g_30, g_32, g_37, g_38, g_39, g_3A, g_3D, g_3C, g_35, g_AD, g_A2, g_A3, g_A7, g_A8, g_A9
        .globl  g_F3, g_F4, g_C9, g_map_pend, g_map_pick
        .globl  _map_leg_rows, _map_leg_terr, _map_city_row, _map_stick, _map_dist_hi, _map_dist_lo, _map_tim_hr, _map_tim_min

MAP_BANK = 5

        .area   _BSS
_map_mode::     .ds 1                   ; mode of the trampoline call (0 reset, 1 SELECT+A, 2 map frame)
ms_y::          .ds 1                   ; Atari Y of the matched direction (0-7)
g_map_pend::    .ds 1                   ; 1 = destination pending (the Atari's map, $3E bit 7 set)
g_map_pick::    .ds 1                   ; 1 = a stick direction has picked a destination since pending was entered
g_C9::          .ds 1                   ; Atari $C9: map countdown (7..0; the stick is read when it goes negative)
g_3C::          .ds 1                   ; Atari $3C city_from
g_35::          .ds 1                   ; Atari $35 route_mode (4 for routes 1-3; $80 U.S. Tour)
g_AD::          .ds 1                   ; Atari $AD last destination (the beep check; beep deferred)
g_A2::          .ds 1                   ; Atari $A2 carry_min (leg timer carry-over)
g_A3::          .ds 1                   ; Atari $A3 carry_hours
g_A7::          .ds 1                   ; Atari $A7 scratch
g_A8::          .ds 1                   ; Atari $A8 terrain row of the picked leg ($8700 byte)
g_A9::          .ds 1                   ; Atari $A9 status line index (hazard + 9; display not ported)
g_F3::          .ds 1                   ; Atari $F3 leg miles hi
g_F4::          .ds 1                   ; Atari $F4 leg miles lo
ms_t2::         .ds 1                   ; map_b2n / map_n2b scratch (binary BCD helpers, timer)
ms_t3::         .ds 1                   ; timer: the second BCD operand (binary)
ms_c::          .ds 1                   ; timer: hour carry from the minutes (0/1)

; =====================================================================================================
; trampoline (fixed bank): A = mode.  X and Y are preserved.  Bank switch as coll.s / roadside.s.
        .area   _FIXHI

_map_call::
        sta     _map_mode
        txa
        pha
        tya
        pha
        lda     #MAP_BANK
        sta     *__current_bank
        tax                             ; bus-conflict-free switch (as coll.s:165-166): .identity,X reads $C005 = 5
        sta     .identity,x
        jsr     _map_entry
        lda     #0x00
        sta     *__current_bank
        tax
        sta     .identity,x             ; restore bank 0 (.identity,0 reads $C000 = 0)
        pla
        tay
        pla
        tax
        rts

        .area   _CODE_5

; =====================================================================================================
_map_entry::
        lda     _map_mode
        beq     map_reset
        cmp     #1
        beq     map_btn
        jmp     map_frame

; reset (rd_reset, boot): pending, no destination picked, carry 0.  city_from = 12 (LA, the first leg of route 1 as
; the NES boots it; the Atari's route_start_city table is not in the dump, see the port doc), route_mode 4.
map_reset:
        lda     #12
        sta     g_3C
        lda     #4
        sta     g_35
        lda     #1
        sta     g_map_pend
        lda     #0
        sta     g_map_pick
        sta     g_C9
        sta     g_A2
        sta     g_A3
        sta     g_AD
        rts

; SELECT+A (edge).  Pending: start the leg with the picked destination.  Driving: arrival stand-in = the Atari's
; leg_end: carry $37/$38 -> $A2/$A3, city_from = city_to ($3C = $3D), pending again.  (The leg miles added to the
; total and the map marks are not ported.)
map_btn:
        lda     g_map_pend
        bne     mb_start
        lda     g_3D
        sta     g_3C
        lda     g_37
        sta     g_A2
        lda     g_38
        sta     g_A3
        lda     #1
        sta     g_map_pend
        lda     #0
        sta     g_map_pick
        rts
mb_start:
        lda     g_map_pick
        beq     mb_none
        lda     #0
        sta     g_map_pend
        lda     #1
        sta     _rd_leg_req             ; road_leg_start (main.c, display off): city.s _rd_leg_state
mb_none:
        rts

; map frame (every pending frame): Atari $B899 DEC $C9 / BMI; reload 7 and read the stick (PORTA = _rd_porta).
map_frame:
        dec     g_C9
        bpl     mf_rts
        lda     #7
        sta     g_C9
        lda     _rd_porta
        jsr     map_select
mf_rts:
        rts

; =====================================================================================================
; map_select_dest $B8A7-$B92D.  A = PORTA (active low; low nibble = stick).  Line by line from
; docs/atari_disasm_a000_bfff.txt; the Atari's JMP race_end_check after a miss is a plain RTS here.
map_select:
        ldy     #7                      ; B8A7 LDY #7
        ora     g_35                    ; B8A9 ORA route_mode
        and     #0x0F                   ; B8AB AND #$0F
        and     g_5C                    ; B8AD AND player_game
ms_find:
        cmp     _map_stick,y            ; B8AF CMP map_stick_dirs,Y
        beq     ms_hit                  ; B8B2
        dey                             ; B8B4
        bpl     ms_find                 ; B8B5
        rts                             ; B8B7 (no direction matched: nothing)
ms_hit:
        sty     ms_y
        lda     #1
        sta     g_map_pick
        ldx     g_3C                    ; B8BA-B8BE: row = city_leg_row[city_from] + Y, $B4 = $86
        lda     _map_city_row,x
        clc
        adc     ms_y
        tax
        lda     _map_leg_rows,x         ; B8BE LDA ($B3),Y
        and     #0x1F                   ; B8C0 AND #$1F : city_to
        cmp     g_AD                    ; B8C2 CMP $AD
        beq     ms_same                 ; B8C4
        ; B8C6-B8CD: tab_070D = $5D, beep_timer = 2.  DEFERRED (sound / map stage): not written.
ms_same:
        sta     g_AD                    ; B8CF STA $AD
        sta     g_3D                    ; B8D1 STA city_to
        lda     _map_leg_rows,x         ; B8D3 LDA ($B3),Y (X = the row index, unchanged above)
        lsr     a                       ; B8D5 JSR lsr5
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        sta     g_32                    ; B8D8 STA road_hazard (the flags of the LSR are still valid)
        beq     ms_a9                   ; B8DA BEQ
        clc                             ; B8DC-B8DD
        adc     #9
ms_a9:
        sta     g_A9                    ; B8DF STA $A9
        ldx     g_3C                    ; B8E1-B8E5: $B4 = $87, row = terrain row of the same city/direction
        lda     _map_city_row,x
        clc
        adc     ms_y
        tax
        lda     _map_leg_terr,x         ; B8E5 LDA ($B3),Y
        sta     g_A8                    ; B8E7 STA $A8
        and     #0x0F                   ; B8E9 AND #$0F
        tax                             ; B8EA TAX : table index
        lda     _map_dist_hi,x          ; B8EC LDA tab_86E1,X
        sta     g_3A                    ; B8EF STA dist_hi
        lsr     a                       ; B8F1 JSR lsr4
        lsr     a
        lsr     a
        lsr     a
        sta     g_F3                    ; B8F4 STA leg_miles_hi
        lda     _map_dist_hi,x          ; B8F6 LDA tab_86E1,X
        asl     a                       ; B8F9 JSR asl4
        asl     a
        asl     a
        asl     a
        sta     g_A7                    ; B8FC STA $A7
        lda     _map_dist_lo,x          ; B8FE LDA tab_87C8,X
        sta     g_39                    ; B901 STA dist_lo
        lsr     a                       ; B903 JSR lsr4
        lsr     a
        lsr     a
        lsr     a
        ora     g_A7                    ; B906 ORA $A7
        sta     g_F4                    ; B908 STA $F4
        ; B90A-B929 leg timer, BCD.  2026-12-09 FIX: the 2A03 has NO decimal mode (SED/ADC/SBC are binary), so the
        ; Atari's BCD ADC/SBC lines gave non-BCD timer digits ($38 = $5F seen in the smoke run).  Now the same results
        ; in binary: minutes s = BCD(tab_min) + BCD(carry_min) (0-198); s >= 60 -> minutes = (s - 60) mod 100 and the
        ; hour carry = 1 (the Atari's SBC #$60 path); else minutes = s.  Hours = (BCD(tab_hr) + BCD(carry_hours) + carry)
        ; mod 100.  Checked against the Atari decimal semantics on all cases (1,536,000, tools/ check, 0 mismatches).
        ; X (the table index) is preserved; the helpers use A, Y and ms_t2.
        lda     g_A2
        jsr     map_b2n
        sta     ms_t3                   ; carry_min, binary
        lda     _map_tim_min,x
        jsr     map_b2n
        clc
        adc     ms_t3                   ; s, binary 0-198
        cmp     #100
        bcs     ms_noA7                 ; the Atari writes $A7 only on its no-carry path (s < 100)
        sta     g_A7
ms_noA7:
        ldy     #0
        sty     ms_c                    ; hour carry
        cmp     #60
        bcc     ms_mset                 ; s < 60: minutes = s, no carry
        inc     ms_c                    ; (INC leaves C alone)
        sbc     #60                     ; C = 1 here (s >= 60)
        cmp     #100
        bcc     ms_mset
        sbc     #100                    ; C = 1 here (s >= 100 after the -60)
ms_mset:
        jsr     map_n2b
        sta     g_37                    ; timer_lo, BCD
        lda     _map_tim_hr,x
        jsr     map_b2n
        sta     ms_t3
        lda     g_A3
        jsr     map_b2n
        clc
        adc     ms_t3                   ; hours sum (0-198); C stays 0
        adc     ms_c                    ; + hour carry
        cmp     #100
        bcc     ms_hset
        sbc     #100                    ; C = 1 here
ms_hset:
        jsr     map_n2b
        sta     g_38                    ; timer_hi, BCD
        rts                             ; (B92C-B942: status line, sub_83AD: display, not ported)

; ---- binary BCD helpers for the leg timer (the 2A03 has no decimal mode).  map_b2n: A = BCD (0-99) -> A = binary.
; map_n2b: A = binary (0-99) -> A = BCD (uses Y, not X).
map_b2n:
        pha
        and     #0xF0                   ; 16 x tens
        lsr     a                       ; 8 x tens
        sta     ms_t2
        pla
        pha
        and     #0xF0
        lsr     a
        lsr     a
        lsr     a                       ; 2 x tens
        clc
        adc     ms_t2                   ; 10 x tens
        sta     ms_t2
        pla
        and     #0x0F
        clc
        adc     ms_t2
        rts
map_n2b:
        ldy     #0
mn_div:
        cmp     #10
        bcc     mn_units
        sbc     #10                     ; C = 1 (A >= 10)
        iny
        bne     mn_div                  ; Y <= 9: never 0 here
mn_units:
        sta     ms_t2
        tya
        asl     a
        asl     a
        asl     a
        asl     a
        ora     ms_t2
        rts
