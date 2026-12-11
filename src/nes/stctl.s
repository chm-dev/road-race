;
; stctl.s - Stage 6 S6 / S7: state and input of the standings screen.  PRG bank 5 (area _CODE_5), called from map.s
; map_frame only (every pending frame without SELECT held).  Drawing is standings.s (bank 6); RAM is the interface.
;
; g_screen: 0 map, 1 final standings (race.s sets it), 2 route view (START release on the map; user decision
; 2026-12-11, replaces the earlier SELECT note).
;
; Final standings, row g_AE < 10: name_entry $BC05 with a letter picker (user decision 3): 17 name cells, then 4 date
; digits.  Up / Down spin the cell, A next, B delete ($BD09: back one cell, that character is erased), START finishes
; the field (name -> date, date -> done).  After the last digit, or at once when you are not in the table:
; "PRESS START TO EXIT", release, then START: soft reset to attract (user, 2026-12-11; replaces $BCD9-$BCEE).
; Route view (decision 4; $A49C-$A4CD): Up = new game on the shown route, Down = next route, B = back to the map.
;
; Buttons act on a new press only, and after every change of screen nothing acts until all buttons are released
; (st_lock).  START opens the view on its RELEASE, and only when it went down on the map (st_arm; user decision
; 2026-12-11: the code checks PAD_START, the comment and the label used to say SELECT - the code is the truth).
;
        .module stctl

        .globl  st_open_final, st_screen_frame, st_map_input
        .globl  st_name, st_cur, st_ch, st_touch, st_phase, st_view, st_dirty, st_lock, st_arm
        .globl  g_screen, g_AE, g_route, g_newgame, g_5C, _map_req, _rd_pad, _rd_pad_prev, _pump_beep

PAD_A     = 0x80
PAD_B     = 0x40
PAD_SEL   = 0x20
PAD_START = 0x10
PAD_UP    = 0x08
PAD_DOWN  = 0x04

NAME_N    = 17                          ; name cells
CELLS     = 21                          ; + 4 date digits
SET_N     = 39                          ; name set: codes 0-38 (space, A-Z, 0-9, '.', '-')
G_ZERO    = 27                          ; date set: 27-36
G_M       = 44                          ; the date placeholder "mm/dd" (tab_97DF)
G_D       = 45

        .area   _BSS
st_name::       .ds CELLS               ; glyph codes
st_cur::        .ds 1                   ; cell 0-20; 21 = done (Atari $AF)
st_ch::         .ds 1                   ; the glyph the picker shows
st_touch::      .ds 1                   ; the picker was moved on this cell
st_phase::      .ds 1                   ; 0 entry; 1, 2 prompt rows to draw (standings.s); 3 wait release; 4 wait press
st_view::       .ds 1                   ; route shown by the view, 1-4
st_dirty::      .ds 1                   ; the name / date cells changed
st_lock::       .ds 1                   ; non-zero: no input until all buttons are up
st_arm::        .ds 1                   ; the map has seen SELECT up

        .area   _CODE_5

; =====================================================================================================
; st_open_final: race_map_frame has just set g_screen = 1.
st_open_final::
        ldx     #CELLS - 1
        lda     #0
so_n:   sta     st_name,x
        dex
        bpl     so_n
        sta     st_cur
        sta     st_ch
        sta     st_touch
        lda     #G_M
        sta     st_name+17
        sta     st_name+18
        lda     #G_D
        sta     st_name+19
        sta     st_name+20
        ldx     #0
        lda     g_AE
        cmp     #10
        bcc     so_ph
        ldx     #3                      ; no row for you: straight to "press any key"
so_ph:  stx     st_phase
        jmp     st_redraw

; =====================================================================================================
; st_map_input (the map, game running or over): C = 1: no map input this frame.
st_map_input::
        lda     st_lock
        beq     sm_start
        lda     _rd_pad
        bne     sm_no
        sta     st_lock
sm_no:  sec
        rts
sm_start: lda     _rd_pad_prev            ; START released this frame?
        and     #PAD_START
        beq     sm_up
        lda     _rd_pad
        and     #PAD_START
        bne     sm_go                   ; still held
        lda     st_arm
        beq     sm_go
        bit     g_5C                    ; game over: the final standings are on their way
        bpl     sm_go
        lda     g_route
        sta     st_view
        lda     #2
        sta     g_screen
        jsr     st_redraw
        sec
        rts
sm_up:  lda     #1
        sta     st_arm
sm_go:  clc
        rts

; upload before the next frame, and wait for the buttons to be released
st_redraw:
        lda     #1
        sta     _map_req
        sta     st_lock
        sta     st_dirty
        rts

; =====================================================================================================
; st_screen_frame: one frame with g_screen != 0.
st_screen_frame::
        lda     st_lock
        beq     sf_run
        lda     _rd_pad
        bne     sf_rts
        sta     st_lock
sf_rts: rts
sf_run: lda     _rd_pad_prev            ; X = new presses
        eor     #0xFF
        and     _rd_pad
        tax
        lda     g_screen
        cmp     #2
        beq     sf_view
        lda     st_phase
        beq     sf_entry
        cmp     #3
        bcc     sf_rts                  ; the renderer is writing the prompt
        bne     sf_press
        lda     _rd_pad                 ; $BCE9: released first
        bne     sf_rts
        inc     st_phase
        rts
sf_press:
        txa                             ; START: soft reset (attract demo), as the pause menu's EXIT
        and     #PAD_START
        beq     sf_rts
        jmp     [0xFFFC]
sf_again:
        lda     #1                      ; route_accept -> warm_start without the attract demo (decision 7)
        sta     g_newgame
        sta     st_lock
        rts

; ---- route view
sf_view:
        txa
        and     #PAD_UP                 ; yes: a new game on the shown route
        beq     sv_dn
        lda     st_view
        sta     g_route
        jmp     sf_again
sv_dn:  txa
        and     #(PAD_DOWN | PAD_START)  ; no: the next route
        beq     sv_b
        ldx     st_view
        inx
        cpx     #5
        bcc     sv_set
        ldx     #1
sv_set: stx     st_view
        jmp     st_redraw
sv_b:   txa
        and     #PAD_B                  ; back to the map, the race untouched
        beq     sf_rts
        lda     #0
        sta     g_screen
        jmp     st_redraw

; ---- name entry
sf_entry:
        txa
        and     #(PAD_A | PAD_B | PAD_START)   ; $BC4B: the key click, once per accepted character, delete or field end
        beq     1$
        lda     #2
        sta     _pump_beep
1$:     txa
        and     #PAD_A
        bne     se_a
        txa
        and     #PAD_B
        bne     se_b
        txa
        and     #PAD_START
        bne     se_start
        txa
        and     #PAD_UP
        bne     se_up
        txa
        and     #PAD_DOWN
        bne     se_down
        rts

se_up:  ldx     st_ch
        inx
        ldy     st_cur
        cpy     #NAME_N
        bcs     se_ud
        cpx     #SET_N
        bcc     se_set
        ldx     #0
        beq     se_set
se_ud:  cpx     #G_ZERO + 10
        bcc     se_set
        ldx     #G_ZERO
        bne     se_set
se_down:
        ldx     st_ch
        dex
        ldy     st_cur
        cpy     #NAME_N
        bcs     se_dd
        cpx     #SET_N
        bcc     se_set                  ; 0 - 1 = $FF fails the test
        ldx     #SET_N - 1
        bne     se_set
se_dd:  cpx     #G_ZERO
        bcs     se_set
        ldx     #G_ZERO + 9
se_set: stx     st_ch
        lda     #1
        sta     st_touch
        sta     st_dirty
        rts

se_a:   ldx     st_cur
        lda     st_ch
        sta     st_name,x
        inx
        jmp     se_goto

se_start:                               ; finish the field: keep a spun character, name -> date -> done
        ldx     st_cur
        lda     st_touch
        beq     se_s1
        lda     st_ch
        sta     st_name,x
se_s1:  cpx     #NAME_N
        ldx     #NAME_N
        bcc     se_goto
        ldx     #CELLS
        bne     se_goto

se_b:   ldx     st_cur                  ; $BD09: nothing at the first cell
        beq     se_rts
        lda     #0                      ; the cell left behind shows blank (the Atari writes $80 over the cursor), the
        sta     st_name,x               ;   new cell is erased by the cursor
        dex
        sta     st_name,x
        ; X = the new cell
se_goto:
        stx     st_cur
        lda     #0                      ; a new cell: blank in the name, '0' in the date
        cpx     #NAME_N
        bcc     se_g1
        lda     #G_ZERO
se_g1:  sta     st_ch
        lda     #0
        sta     st_touch
        lda     #1
        sta     st_dirty
        cpx     #CELLS
        bcc     se_rts
        sta     st_phase                ; done: the prompt changes (standings.s), then release / press
se_rts: rts
