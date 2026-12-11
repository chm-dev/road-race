;
; map.s - Stage 5 step 5: the map destination write, PRG bank 5 (area _CODE_5, with gen/map_tab.s).
; Spec: docs/STAGE5_STEP5_RE.md section 10; port notes: docs/STAGE5_MAP_PORT.md.
;
; The Atari's map_select_dest $B8A7-$B92D, carried over line by line (same 6502, same BCD arithmetic): the stick
; (PORTA | route_mode) & $0F & player_game matched against map_stick_dirs, then the leg row $8600 (city_to, hazard
; $32), the terrain row $8700 ($A8 -> terrain $30 at the leg start), last destination $AD, distance $3A/$39, leg
; miles $F3/$F4 and leg timer $37/$38 (carry $A2/$A3 + allowance).  The pick beep $03 = 2
; is set at $B8CB (sound: snd.s).  Not ported here: sub_83AD after $B92D.  race_end_check is race.s race_end (after every map_select).  Step 4g: the status index
; (B92C rule, label ms_stat) and the row 9 text are ported (mapscreen.s txw_status); the place (field_place_tbd)
; is flow.s flow_place, called at the leg end.  The rank and the status are two separate rows on the NES map
; (docs/STAGE6_MAP_TEXT_CENTRED.md).
;
; NES input (no map screen, no drawing; docs/STAGE5_MAP_PORT.md):
;   pending (g_map_pend = 1): boot, and after a leg end.  map_frame runs on every pending frame
;   (rd_placeholder, road_live.s) and picks a destination on every 8th one (the Atari $C9 countdown $B899-$B8A4).
;   A press while pending (edge, 2026-12-09): starts the leg if a destination was picked (g_map_pick), in map_frame; the
;   leg then uses the Atari's map_start_drive values (_rd_leg_state, city.s).  SELECT+A on the map: nothing.
;   map_leg_end (the arrival / timeout tune is over, race.s; or SELECT+A while driving, a test shortcut) = the Atari
;   leg_end ($A66D, flow.s: carry, leg miles into the total, city_from = city_to), pending again, then
;   leg_end's own tail $A6CD (LDA #$07 / JMP map_select_dest): the default destination, so a fresh A press starts it.
;   A starts nothing when $5C bit 7 is clear (game over).
;   After a timeout ($5C = 0) the AND with player_game leaves no direction: no pick, status 5 stays, A does nothing.
;   Mode 3 (driving frame, timer $37|$38 = 0): flow.s flow_timer_check = the Atari's timer_out ($A5E4).
;   Pending frames are frozen by road_live.s (the Atari's map frame returns before the drive logic).
;
; Entered ONLY through _map_call (_FIXHI trampoline below) with A = mode: 0 reset (rd_reset), 1 SELECT+A (edge),
; 2 map frame.  X and Y are preserved by the trampoline.  Reads/writes RAM and bank 5 only.
;
        .module map

        .globl  _map_entry, _map_call, _map_mode
        .globl  map_b2n, map_n2b                ; BCD helpers (binary + fix-up), also used by flow.s
        .globl  flow_leg_end, flow_timer_check  ; flow.s (bank 5)
        .globl  map_leg_end                     ; also race.s (tune over)
        .globl  clk_input, clk_start
        .globl  race_new_game, race_end, race_map_frame, g_msg, g_screen, g_newgame  ; race.s (bank 5)
        .globl  _map_req, _tx_dirty, _b6_call                 ; mapscreen.s (bank 6 entries go through _b6_call)
        .globl  _pump_beep                      ; Atari $03 (pump.s RAM)
        .globl  __current_bank, .identity
        .globl  _rd_porta, _rd_leg_req, _rd_pad, _rd_pad_prev
        .globl  g_5C, g_30, g_32, g_37, g_38, g_39, g_3A, g_3D, g_3C, g_35, g_AD, g_A2, g_A3, g_A7, g_A8, g_A9
        .globl  g_F3, g_F4, g_C9, g_map_pend, g_map_pick
        .globl  _map_leg_rows, _map_leg_terr, _map_city_row, _map_stick, _map_dist_hi, _map_dist_lo, _map_tim_hr, _map_tim_min
        .globl  g_status, g_place                               ; status index, place rank (mapscreen.s, flow.s)
        .globl  g_route, g_goal                                 ; flow.s (step 4g place)
        .globl  st_open_final, st_screen_frame, st_map_input, st_lock, st_arm        ; stctl.s (bank 5)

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
g_A9::          .ds 1                   ; Atari $A9 status line index (hazard + 9; the row is drawn in mapscreen.s, step 4g)
g_F3::          .ds 1                   ; Atari $F3 leg miles hi
g_F4::          .ds 1                   ; Atari $F4 leg miles lo
ms_t2::         .ds 1                   ; map_b2n / map_n2b scratch (binary BCD helpers, timer)
ms_t3::         .ds 1                   ; timer: the second BCD operand (binary)
ms_c::          .ds 1                   ; timer: hour carry from the minutes (0/1)
g_status::      .ds 1                   ; Stage 6 step 4g: status line index (B92C rule), text in mapscreen.s txw_status
        .ds     1                       ; spare (was g_row; keeps the RAM after it in place)
g_place::       .ds 1                   ; the rank row: 0 = blank (before the first leg), 1-11 (field_place_tbd, flow.s)
_rd_demo::      .ds 1                   ; attract demo: 0 off, 2 boot, 1 driving
dm_prev:        .ds 1                   ; the real pad of the previous demo frame
dm_hour:        .ds 1                   ; $79 at boot
pz_sel:         .ds 1                   ; pause menu: 0 RESUME, 1 EXIT
pz_new:         .ds 1                   ; pause menu: buttons newly down
pz_nt:          .ds 1                   ; 1 = the pause layout is in the nametable
pz_tick::       .ds 1                   ; pause flash counter
        .globl  rd_paused, _ds_msg_want, _ds_msg_next, _ds_msg_cur, _ds_q, _ds_qn, _ds_qh, __crt0_paletteShadow
        .globl  g_12, g_15, g_17, g_19, g_1B, g_1F, g_23, g_29, g_5F, g_79, g_27, g_76, g_6C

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
        bne     me_m1
        jmp     map_reset
me_m1:  cmp     #1
        bne     me_m1b
        jmp     map_btn
me_m1b: cmp     #3
        bne     me_m2
        jmp     flow_timer_check        ; mode 3: ET clock + timer zero on a driving frame (flow.s, Atari $A51B / $A572)
me_m2:  cmp     #8
        bne     me_m2b
        jsr     map_new_game            ; mode 8 (rd_reset, after rd_state_init): new game on route 1, default pick,
        jmp     demo_boot               ;   then the attract demo instead of the map
me_m2b: cmp     #9
        bne     me_m2c
        jmp     demo_frame              ; mode 9 (road_live.s, every frame while _rd_demo)
me_m2c: cmp     #10
        bne     me_m2d
        jmp     pause_frame             ; mode 10 (road_live.s, every frame)
me_m2d: cmp     #2
        bne     me_rts                  ; modes 4-13 are bank 6 (_b6_call, mapscreen.s), never routed here
        jmp     map_frame

; map_boot: the default pick of a new game ($A266) and of every leg end ($A6CD), then race_end_check.  The boot map
; shows the arrow on city 14 (Albuquerque) from city 12 (LA): the stick RIGHT (nibble $07 = map_stick_dirs entry 6), so
; g_map_pick = 1 and the leg data (g_A8, g_F3/F4, timer, status) are the ones map_select computes.
map_new_game:
        jsr     race_new_game           ; race.s: reads g_route
map_boot:
        lda     #0x07
        jsr     map_select
        jmp     race_end
me_rts: rts

; =====================================================================================================
; Attract demo: a normal player game ($5C = $FF, so all road and collision physics run) driven by a synthetic pad.
; Throttle to speed 71 (142 mph) with gear shifts; the car holds its line ($29 = $27 = 0) and the view follows the road.  Timer, fuel,
; distance, engine and police are held so the demo never ends by itself.  Muted and "START" ENGINE: snd.s.
; Any of A / B / SELECT / START ends it: new game, map.
DEMO_SPEED = 71
DEMO_TRAFFIC = 50                       ; other cars: 100 mph (user, seen on the Atari)

demo_boot:
        lda     #2                      ; 2 = the leg is not started yet
        sta     _rd_demo
        lda     #0xFF                   ; a button held at power on must be released first
        sta     dm_prev
        lda     g_79
        sta     dm_hour
        lda     #0
        sta     g_map_pend
        sta     _map_req
        rts

demo_frame:
        lda     _rd_demo
        cmp     #2
        bne     dm_keys
        lda     #1                      ; first frame (rd_reset clears _rd_leg_req after demo_boot)
        sta     _rd_demo
        sta     _rd_leg_req
dm_keys:
        lda     dm_prev
        eor     #0xFF
        and     _rd_pad
        and     #0xF0                   ; A B SELECT START
        beq     dm_run
        lda     #0
        sta     _rd_demo
        sta     _rd_leg_req
        lda     dm_hour
        sta     g_79
        lda     #1
        sta     g_newgame               ; map_frame (this frame) runs map_new_game
        sta     g_map_pend
        sta     _map_req
        sta     st_lock                 ; the map waits for the release
        lda     _rd_pad
        sta     _rd_pad_prev
        rts
dm_run:
        lda     _rd_pad
        sta     dm_prev
        lda     #0                      ; held: no police, engine never dies, full tank, time and distance left
        sta     g_15
        sta     g_17
        sta     g_19
        sta     g_1B
        sta     g_37                    ; time and mileage stand at 0 (flow.s / road_live.s skip their users)
        sta     g_38
        sta     g_39
        sta     g_3A
        sta     g_6C
        sta     _rd_pad_prev
        sta     g_27                    ; as attract: no lateral movement
        sta     g_29
        lda     #DEMO_TRAFFIC
        sta     g_76
        lda     #0x2A
        sta     g_23
        ldx     g_1F
        beq     dm_up
        lda     *g_5F
        cmp     dm_cap-1,x
        bcs     dm_up
        dec     g_1F                    ; lugging (after a crash): one gear down
        jmp     dm_gas
dm_up:  cpx     #3
        bcs     dm_gas
        lda     *g_5F
        cmp     dm_cap,x
        bcc     dm_gas
        lda     g_12
        bne     dm_gas
        lda     #0x08                   ; stick exactly up, fire released: upshift
        sta     _rd_pad
        rts
dm_gas: ldx     #0
        lda     *g_5F
        cmp     #DEMO_SPEED
        bcs     dm_side
        ldx     #0x80
dm_side:
        stx     _rd_pad                 ; no left / right: road_live.s steer_input follows the road (attract path)
        rts
dm_cap: .db     0x0F, 0x1F, 0x3F        ; per-gear top speed (speed.s sp_109C)

; =====================================================================================================
; Pause menu (NES addition): a new START while driving (SELECT up) pauses.  The message line shows RESUME / EXIT
; (snd.s lines 16, 17).  D-pad or SELECT moves, START or A takes it, B resumes.  EXIT = soft reset (attract demo).
pause_frame:
        inc     pz_tick                 ; flash counter (road_live.s)
        jsr     pz_keys
        jmp     pz_screen
pz_keys:
        lda     _rd_pad_prev
        eor     #0xFF
        and     _rd_pad
        sta     pz_new
        lda     rd_paused
        bne     pz_on
        lda     _rd_pad
        and     #0x20
        bne     pz_rts
        lda     pz_new
        and     #0x10
        beq     pz_rts
        lda     g_map_pend
        ora     g_5D
        bne     pz_rts
        sta     pz_sel                  ; A = 0: RESUME
        lda     #1
        sta     rd_paused
        bne     pz_draw
pz_on:  lda     pz_new
        and     #0x0A                   ; up / left
        beq     1$
        lda     #0
        sta     pz_sel
1$:     lda     pz_new
        and     #0x05                   ; down / right
        beq     2$
        lda     #1
        sta     pz_sel
2$:     lda     pz_new
        and     #0x20
        beq     3$
        lda     pz_sel
        eor     #1
        sta     pz_sel
3$:     lda     pz_new
        and     #0x40
        bne     pz_resume
        lda     pz_new
        and     #0x90
        beq     pz_draw
        lda     pz_sel
        beq     pz_resume
        jmp     [0xFFFC]
pz_resume:
        lda     #0
        sta     rd_paused
        sta     _ds_msg_want            ; rewrite the message tiles, hidden until done
        sta     _ds_msg_next
        lda     #0xFF
        sta     _ds_msg_cur
pz_rts: rts
pz_draw:
        lda     #0x30                   ; silent; the next snd_convert restores the volumes
        sta     0x4000
        sta     0x4004
        sta     0x400C
        lda     #0x80
        sta     0x4008
        lda     pz_sel
        clc
        adc     #16
        sta     _ds_msg_want
        lda     __crt0_paletteShadow+2  ; options = the horizon's own colours 2 (text) and 3 (box).  Only when they are
        cmp     __crt0_paletteShadow+3  ;   equal (fog) is colour 2 changed
        bne     4$
        eor     #0x30
        sta     __crt0_paletteShadow+2
4$:
        rts

; pz_screen: the pause layout in nametable 1 once the menu tiles are complete, the message row back after the pause.
; Six 8-byte stripes through the dashboard queue, only when it is empty.  Message row T5 columns 6-29 (tiles $E6-$FD);
; pause: PAUSE on T5, the boxed options on T6 / T7 (columns 14-21), their attributes palette 0 (the horizon colours).
pz_screen:
        lda     rd_paused
        cmp     pz_nt
        beq     9$
        tax
        beq     1$
        lda     _ds_msg_next
        cmp     #48
        bcc     9$
        lda     _ds_msg_cur
        cmp     _ds_msg_want
        bne     9$
1$:     lda     *_ds_qh
        cmp     *_ds_qn
        bcc     9$
        lda     #0
        sta     *_ds_qn
        sta     *_ds_qh
        stx     pz_nt
        txa
        beq     2$
        lda     #60
2$:     tay                             ; source: 0 = road layout, 60 = pause layout
        ldx     #0
3$:     lda     pz_tab,y
        sta     _ds_q,x
        iny
        inx
        cpx     #60
        bne     3$
        stx     *_ds_qn                 ; publish
9$:     rts
pz_tab: .db     0x24,0xA6, 0xE6,0xE7,0xE8,0xE9,0xEA,0xEB,0xEC,0xED
        .db     0x24,0xAE, 0xEE,0xEF,0xF0,0xF1,0xF2,0xF3,0xF4,0xF5
        .db     0x24,0xB6, 0xF6,0xF7,0xF8,0xF9,0xFA,0xFB,0xFC,0xFD
        .db     0x24,0xCE, 0,0,0,0,0,0,0,0
        .db     0x24,0xEE, 0,0,0,0,0,0,0,0
        .db     0x27,0xC8, 0xAA,0xAA,0xAA,0xAA,0xAA,0xAA,0xAA,0xAA
        .db     0x24,0xA6, 0,0,0,0,0,0,0,0
        .db     0x24,0xAE, 0xE6,0xE7,0xE8,0xE9,0xEA,0xEB,0xEC,0xED
        .db     0x24,0xB6, 0,0,0,0,0,0,0,0
        .db     0x24,0xCE, 0xEE,0xEF,0xF0,0xF1,0xF2,0xF3,0xF4,0xF5
        .db     0x24,0xEE, 0xF6,0xF7,0xF8,0xF9,0xFA,0xFB,0xFC,0xFD
        .db     0x27,0xC8, 0xAA,0xAA,0xAA,0x0A,0x0A,0x0A,0xAA,0xAA
; reset (rd_reset, boot, before rd_state_init): route 1 (route select is a later step).  The rest of the new game is
; mode 8 (race.s race_new_game), which must run after rd_state_init.
map_reset:
        lda     #1
        sta     g_route
        sta     g_map_pend
        lda     #0
        sta     g_AD
        rts

; SELECT+A (edge): test shortcut that ends the leg while driving or during a tune.  On the map nothing.
map_btn:
        lda     #0                      ; SELECT used with A: its release opens nothing (stctl.s)
        sta     st_arm
        lda     g_map_pend
        bne     mb_none                 ; on the map SELECT+A does nothing (2026-12-09): the start is a plain A press (map_frame)
map_leg_end::
        lda     #0                      ; a SELECT held across the leg end does not open the route view
        sta     st_arm
        jsr     flow_leg_end            ; Atari leg_end $A66D (flow.s): carry, miles, city copy and mark, $5D = 0
        lda     #1
        sta     g_map_pend
        sta     _map_req                ; leg end: upload the map again (the leg start restored the road NT0)
        lda     #0
        sta     g_map_pick
        sta     g_C9                    ; Atari sub_8000 $8025: $C9 = 0, the stick is read on the first map frame
        lda     #0x5D                   ; sub_8000 $8066: the status line scroll byte $070D
        sta     g_msg
        jmp     map_boot                ; Atari $A6CD: LDA #$07 / JMP map_select_dest (after avg_mph and the place)
mb_none:
        rts

; map frame (every pending frame, from rd_placeholder when SELECT is up): a NEW A press (edge: A down now, up on the
; previous frame) with a destination picked starts the leg (the Atari's FIRE on the map).  A held through the pick does
; not start: the edge must come after the pick.  Without a pick, A does nothing.  Then the Atari $B899 DEC $C9 / BMI
; countdown; reload 7 and read the stick (PORTA = _rd_porta).
map_frame:
        lda     g_newgame               ; hand-over for a new game after the standings (S6); tests poke it
        beq     mf_run
        jmp     map_new_game
mf_run:
        lda     g_screen                ; standings / route view: stctl.s, the race state is not touched
        beq     mf_map
        jmp     st_screen_frame
mf_map:
        jsr     race_map_frame          ; $070D scroll; game over: final standings due (g_screen)
        lda     g_screen
        beq     mf_in
        jmp     st_open_final
mf_in:
        jsr     st_map_input            ; C = 1: buttons not released yet, or SELECT opened the route view
        bcs     mf_tx
        jsr     clk_input               ; race.s: START on the pre-race map
        bit     g_5C                    ; $B9B1: no leg start when the game is over
        bpl     mf_tx
        lda     _rd_pad
        and     #0x80
        beq     mf_tx
        lda     _rd_pad_prev
        and     #0x80
        bne     mf_tx                   ; A was already down: no edge
        lda     g_map_pick
        beq     mf_tx                   ; no destination: nothing
        lda     #0
        sta     g_map_pend              ; (clk_start, race.s: first leg of a game sets the clock)
        jsr     clk_start               ; the leg starts (road_leg_start, main.c, display off)
        lda     #11                     ; Atari $BA32-$BA3B: the leg start writes the 11TH PLACE template back; it stays
        sta     g_place                 ;   if the leg end computes no rank (timeout)
        lda     #1
        sta     _rd_leg_req
        rts
mf_tx:
        lda     _tx_dirty               ; Stage 6 step 4b: a change (pick, upload) -> the text buffer (bank 6, mode 7)
        cmp     #1
        bne     mf_go
        lda     #7
        jsr     _b6_call
mf_go:
        lda     g_screen                ; the route view has just opened, or buttons still held: no stick
        ora     st_lock
        bne     mf_rts
        dec     g_C9
        bpl     mf_rts
        lda     #7
        sta     g_C9
        lda     _rd_pad                 ; on the map pad Down is stick down too (user, 2026-12-10).  rd_placeholder maps only
        and     #0x04                   ;   pad B (D17, the driving brake), so Down is added here and driving is unchanged.
        beq     mf_stick
        lda     _rd_porta
        ora     #0x01                   ; as B: Down wins over Up
        and     #0xFD                   ; stick down (active low); diagonals keep the left/right bit
        jmp     mf_sel
mf_stick:
        lda     _rd_porta
mf_sel: jsr     map_select
        jmp     race_end                ; $B8B7 / $B92D fall into race_end_check
mf_rts:
        rts

; =====================================================================================================
; map_select_dest $B8A7-$B92D.  A = PORTA (active low; low nibble = stick).  Line by line from
; docs/atari_disasm_a000_bfff.txt; the callers run race_end_check (race.s race_end) after the miss and the match.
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
        ldy     #0x5D                   ; B8C6-B8C8: tab_070D = $5D (Y is free here; X is the row index)
        sty     g_msg
        ldy     #2                      ; B8CB beep_timer = 2: the pick beep (snd.s)
        sty     _pump_beep
ms_same:
        cmp     g_3D                    ; Stage 6 step 4b: a new destination = the TO text changes
        beq     ms_nd
        pha
        lda     #1
        sta     _tx_dirty
        pla
ms_nd:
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
        ; Stage 6 step 4g: the status line of the picked leg (Atari B92C): index = A9 if A9 != 0, else t = A8 >> 4 and
        ; index = t + 3 when t >= 5, else 0.  Reachable indices: 0, 8-13 (7 unreachable).  A change re-draws the text
        ; (_tx_dirty = 1, mapscreen.s tx_write); the rank row is not touched.
        lda     g_A9
        bne     ms_stat
        lda     g_A8
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        cmp     #5
        bcc     ms_stat0
        clc
        adc     #3
        bne     ms_stat                 ; always non-zero here (t + 3 >= 8)
ms_stat0:
        lda     #0
ms_stat:                                ; A = status index
        cmp     g_status
        beq     ms_stat_rts             ; same index: nothing to do
        sta     g_status
        lda     #1
        sta     _tx_dirty
ms_stat_rts:
        rts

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
