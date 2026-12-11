;
; city.s - D20 city approach / skyline (layout L1, docs/NES_SCREEN_LAYOUT.md section 6).  Code in bank 0
; (_ROADINIT: mapped at all times in the main thread), called from _rd_frame (road_live.s, fixed bank).
;
; Carried over from the Atari (PORTING_PLAN D8; docs/atari_disasm_a000_bfff.txt), in the Atari's order:
;   _rd_city      $A9C1 player-game gate, $A9D7-$A9F8 city_near ($34 bit7 below 130 miles; drifting horizon LMS
;                 lo < $16 with hi $20 -> skyline LMS $2536), $A9FB-$AAD9 arrival (tune 1: Stage 5 plays it),
;                 $AA04-$AA1A distance snapshot ($A7 = dist_lo & $F0 before the step), $AA20-$AA55 distance (dash.s
;                 _ds_distance, BCD without decimal mode), $AA7C-$AACE skyline rise: per mile on a straight road
;                 $33 8 -> 6 -> 4 -> 2 (first step LMS lo = $4E - ($7C >> 2)), then LMS += $30 up to $2756.
;                 $AA56-$AA7A gas_due_check (Stage 5 step 5 part 1, after the distance step): $20 bit7 (GAS sign due).
;   _rd_city_col  VBI $BE70-$BECB: while $33 != 8 the horizon colours are the city's (fog terrain $0E: $04 x 3; night
;                 = ground colour $42 of 0 or 6: tab_45DD/45F6/460F, else day tab_4592/45AB/45C4).
; NES-only (replacing the Atari display list):
;   _rd_sky       per frame: w0 = 4 * (LMS - $2000) - fine + 12, k0 / d of the set in VRAM (q = w0 >> 6 ->
;                 q div 3, q mod 3 by table), jh = d (TX/TC/TN index as before), hx = YTAB index for the kernel
;                 (horizon line j shows row _sky_YT[hx + j]), lines 83-88: Atari skyline_rows $7AF8 (top
;                 (8 - $33) / 2 road pairs continue the horizon rows) -> _rd_ly / _rd_lc and jk[pair] = jh.
;                 Starts the skyline upload at the switch (LMS hi >= $24 and the city's set not in VRAM); while a
;                 set is uploading every horizon line shows the blank row (hx = 0).
;   _rd_leg_state / _rd_skip_state: PLACEHOLDER test helpers (road_live.s rd_placeholder, src/main.c).
;
        .module city

        .globl  _rd_city, _rd_sky, _rd_city_col, _rd_leg_state, _rd_skip_state, _road_leg_start, _rd_sky_init
        .globl  _display_off, _display_on, _sky_load_mesa, _rd_speed_leg, _spr_upload
        .globl  _rd_hx, _rd_ly, _rd_lc, _rd_skyp, _rd_jh, _rd_jk
        .globl  _sky_start, _sky_jobs, _sky_cur, _ds_distance
        .globl  _sky_YT, _sky_YC, _sky_dm3, _sky_mesa_c, _sky_col, _sky_leg_terr
        .globl  SKY_SET_SKY0, SKY_DS_M, SKY_DS_S, SKY_C_S, SKY_M_BASE, SKY_M_XMAX, SKY_S_BASE, SKY_S_XMAX
        .globl  g_5C, g_3A, g_39, g_34, g_hzlo, g_hzhi, g_6C, g_5D, g_5F, g_5E, g_33, g_07, g_3D, g_30, g_42, g_A8
        .globl  g_1B, g_20, g_map_pend

NCITY = 25

        .area _ZP
_rd_hx::        .ds 1                   ; YTAB index of the frame (kernel lines 0-12: Y = _sky_YT[hx + j])
_rd_ly::        .ds 6                   ; Y of kernel lines 13-18 (road lines 83-88)

        .area _BSS
_rd_lc::        .ds 6                   ; their coarse-Y bits (second $2006 byte)
_rd_skyp::      .ds 1                   ; upload pending when _rd_sky ran (tests)
ck_w0:          .ds 2
ck_kw:          .ds 1
ck_d:           .ds 1
ck_c:           .ds 1
ck_t:           .ds 1
ck_np:          .ds 1
ck_lastnp:      .ds 1                   ; extension pairs of the last frame ($FF after a reset: rows rewritten)
g_1A::          .ds 1                   ; Atari $1A gas_sign_tbd: units changes counted while pushing (gas_due_check)

        .area _ROADINIT

; =====================================================================================================
; $A9C1 / $A9D7-$AACE (before steer_input, as on the Atari)
_rd_city::
        bit     g_5C                    ; A9C1 BIT player_game / BMI (else JMP steer_input)
        bpl     ck_ret
        lda     g_3A                    ; A9D7 below 130 miles: city near
        cmp     #0x13
        bcs     L_A9FB
        lda     g_34
        ora     #0x80
        sta     g_34
        lda     g_hzlo                  ; A9E3 the drift reached lo < $16 with hi $20: skyline LMS $2536
        cmp     #0x16
        bcs     L_A9FB
        lda     g_hzhi
        cmp     #0x20
        bne     L_A9FB
        ldx     #0x25
        stx     g_hzhi
        ldx     #0x36
        stx     g_hzlo
L_A9FB: lda     g_39
        ora     g_3A
        bne     L_AA04
        lda     #0x90                   ; AAD1 arrival: dist_frac $90, tune 1 (Stage 5 plays WELCOME and goes to
        sta     g_6C                    ; the map; until then the road stops: rd_curve returns while $5D != 0)
        lda     #0x01
        sta     g_5D
ck_ret: rts                             ; (AAD9 JSR skyline_rows: _rd_sky does it every frame)
L_AA04: lda     g_3A
        and     #0xF0
        sta     *0xA8
        lda     g_3A
        and     #0x0F
        sta     *0xA9
        lda     g_39
        and     #0xF0
        sta     *0xA7
        lda     *g_5F                   ; AA16 speed & player_game = 0: no distance, no rise
        and     g_5C
        beq     ck_ret
        jsr     _ds_distance            ; AA20-AA55
        jsr     gas_due_check           ; AA56-AA7A
        lda     g_hzhi                  ; AA7C skyline up?
        cmp     #0x24
        bcc     ck_ret
        lda     g_39                    ; a mile ended (units digit changed)
        and     #0xF0
        cmp     *0xA7
        beq     ck_ret
        lda     *g_5E                   ; on a straight road
        and     #0xF8
        bne     ck_ret
        ldx     g_33
        cpx     #0x04
        bcc     L_AAB5
        cpx     #0x08
        bne     L_AAAF
        lda     *0x7C                   ; AA9B first step: LMS lo = $0B - (($7C >> 2) - 7) + $3C
        lsr     a
        lsr     a
        sec
        sbc     #0x07
        sta     *0xA7
        lda     #0x0B
        sec
        sbc     *0xA7
        clc
        adc     #0x3C
        sta     g_hzlo
L_AAAF: dex
        dex
        stx     g_33
        rts                             ; AAB3 BPL L_AACE (X >= 2)
L_AAB5: lda     g_hzlo                  ; AAB5 rows rise: LMS += $30 up to $2756
        ldx     g_hzhi
        cpx     #0x27
        bne     L_AAC3
        cmp     #0x56
        bcs     ck_ret
L_AAC3: clc
        adc     #0x30
        bcc     L_AACB
        inc     g_hzhi
L_AACB: sta     g_hzlo
        rts

; =====================================================================================================
; $AA56-$AA7A gas_due_check (called after _ds_distance, as the Atari falls through from the distance step;
; $A8 / $A9 = the tens / units nibbles of $3A before the step, written by L_AA04 above).
; Listing: tens nibble of $3A changed -> $1A = 0, $20 |= $80.  Else, only while pushing ($1B bit7): units
; nibble changed -> $1A += 1; $1A >= 3 -> as above.  The listing tests $F0 (hi nibble of $3A): with $3A =
; miles to go / 10 (BCD, CITY LIMITS at $13/$12), that is every 100 miles, not every 10 as the spec labels say.
; Uses only $20 bit7 and $1A (g_1A) as writes; reads $3A, $1B, $A8, $A9.
gas_due_check:
        lda     g_3A
        and     #0xF0
        cmp     *0xA8
        bne     gd_set                  ; AA5C BNE L_AA72
        bit     g_1B                    ; AA5E BIT car_state: BPL = not pushing
        bpl     gd_ret
        lda     g_3A
        and     #0x0F
        cmp     *0xA9
        beq     gd_ret                  ; AA68 units unchanged
        inc     g_1A                    ; AA6A INC gas_sign_tbd
        lda     g_1A
        cmp     #0x03
        bcc     gd_ret                  ; AA70 BCC L_AA7C
gd_set: lda     #0x00                   ; AA72 (A = 0)
        sta     g_1A
        lda     g_20                    ; AA76 pump_flags_tbd |= $80
        ora     #0x80
        sta     g_20
gd_ret: rts

; =====================================================================================================
; VBI $BE70-$BECB: in A = PF0, X = PF1, Y = PF2 (the normal horizon colours of rd_colours); out: the same, or the
; city's colours while $33 != 8
_rd_city_col::
        pha
        lda     g_33                    ; BE72
        cmp     #0x08
        bne     1$
        pla
        rts
1$:     pla
        lda     g_30                    ; BE78 fog
        cmp     #0x0E
        bne     2$
        lda     #0x04
        tax
        tay
        rts
2$:     ldx     g_3D                    ; BE83
        lda     g_42
        beq     3$
        cmp     #0x06
        beq     3$
        ldy     _sky_col+2*NCITY,x      ; day: PF2 tab_45C4, PF1 tab_45AB, PF0 tab_4592
        lda     _sky_col+1*NCITY,x
        sta     ck_t
        lda     _sky_col+0*NCITY,x
        ldx     ck_t
        rts
3$:     ldy     _sky_col+5*NCITY,x      ; night: PF2 tab_460F, PF1 tab_45F6, PF0 tab_45DD
        lda     _sky_col+4*NCITY,x
        sta     ck_t
        lda     _sky_col+3*NCITY,x
        ldx     ck_t
        rts

; =====================================================================================================
; per frame, after the jk build / markings: jh, hx, lines 83-88 (kernel of the next band)
_rd_sky::
        lda     g_map_pend              ; map up (a real arrival: the city is still near and $3D is already the next one):
        beq     0$                      ;   no upload over the map's tiles; the leg start reloads the mesa
        lda     #0
        sta     _sky_jobs
        beq     1$
0$:     lda     g_hzhi                  ; the switch: the city's skyline set goes into VRAM (NMI, sky_up.s)
        cmp     #0x24
        bcc     1$
        lda     g_3D
        clc
        adc     #SKY_SET_SKY0
        cmp     _sky_cur
        beq     1$
        jsr     _sky_start
1$:     lda     _sky_jobs
        sta     _rd_skyp
        ; ---- w0 = 4 * L + 12 - fine, L = LMS - $2000 (11 bits)
        lda     g_hzhi
        and     #0x07
        sta     ck_w0+1
        lda     g_hzlo
        asl     a
        rol     ck_w0+1
        asl     a
        rol     ck_w0+1
        clc
        adc     #12
        bcc     2$
        inc     ck_w0+1
2$:     sta     ck_w0
        lda     g_07
        and     #0x07
        sta     ck_t
        lda     ck_w0
        sec
        sbc     ck_t
        sta     ck_w0
        bcs     3$
        dec     ck_w0+1
3$:     ; ---- q = w0 >> 6; w0 = 192 * kw + dw
        lda     ck_w0+1
        asl     a
        asl     a
        sta     ck_t
        lda     ck_w0
        rol     a
        rol     a
        rol     a
        and     #0x03
        ora     ck_t
        tax
        lda     _sky_dm3,x
        lsr     a
        lsr     a
        sta     ck_kw
        lda     _sky_dm3,x
        and     #0x03                   ; q mod 3 -> (q mod 3) << 6
        lsr     a
        ror     a
        ror     a
        sta     ck_t
        lda     ck_w0
        and     #0x3F
        ora     ck_t
        sta     ck_d
        ; ---- set in VRAM: mesa (S0 2447, C per terrain) or skyline (S0 83)
        ldx     _sky_cur
        cpx     #SKY_SET_SKY0
        bcs     5$
        lda     _sky_mesa_c,x
        sta     ck_c
        lda     #SKY_DS_M
        ldx     #SKY_M_XMAX
        ldy     #SKY_M_BASE
        jmp     6$
5$:     lda     #SKY_C_S
        sta     ck_c
        lda     #SKY_DS_S
        ldx     #SKY_S_XMAX
        ldy     #SKY_S_BASE
6$:     stx     ck_np                   ; (xmax)
        sta     ck_t
        lda     ck_d                    ; d = dw - dS (mod 192), borrow -> kw - 1
        sec
        sbc     ck_t
        bcs     7$
        adc     #192
        dec     ck_kw
7$:     sta     _rd_jh
        lda     ck_kw                   ; x_rel = kw - C, clamped to 0..xmax (all lines blank at both ends)
        sec
        sbc     ck_c
        bpl     8$
        lda     #0
8$:     cmp     ck_np
        bcc     9$
        lda     ck_np
9$:     sty     ck_t
        clc
        adc     ck_t
        tay                             ; Y = hx
        ; ---- blank while uploading, and when LMS hi and the set in VRAM disagree
        lda     _rd_skyp
        bne     11$
        lda     g_hzhi
        cmp     #0x24
        lda     #0
        rol     a                       ; 1 = skyline phase
        ldx     _sky_cur
        cpx     #SKY_SET_SKY0
        eor     #0
        bcs     10$                     ; skyline set: needs the skyline phase
        eor     #1                      ; mesa set: needs the mesa phase
10$:    cmp     #1
        beq     12$
11$:    ldy     #0
12$:    sty     *_rd_hx
        ; ---- lines 83-88 (skyline_rows $7AF8): pairs n < (8 - $33) / 2 continue the horizon rows, a0 = jh
        lda     #0x08
        sec
        sbc     g_33
        lsr     a
        sta     ck_np
        ora     ck_lastnp               ; normal play: rows already the road rows (skip the loop)
        bne     18$
        rts
18$:    lda     ck_np
        sta     ck_lastnp
        ldx     *_rd_hx
        ldy     #0
13$:    tya
        lsr     a
        cmp     ck_np
        bcs     14$
        lda     _sky_YT+13,x
        sta     _rd_ly,y
        lda     _sky_YC+13,x
        sta     _rd_lc,y
        jmp     15$
14$:    tya                             ; road row of line 83 + e: Y 112 + e (T14), coarse bits $C0
        clc
        adc     #112
        sta     _rd_ly,y
        lda     #0xC0
        sta     _rd_lc,y
15$:    inx
        iny
        cpy     #6
        bne     13$
        ldx     ck_np
        beq     17$
        lda     _rd_jh
16$:    dex
        sta     _rd_jk,x
        bne     16$
17$:    rts

; boot (rd_reset): the first _rd_sky writes the rows of lines 83-88
_rd_sky_init::
        lda     #0xFF
        sta     ck_lastnp
        rts

; =====================================================================================================
; leg start state (main thread, display off; then the mesa set): the Atari leg start map_start_drive $B9BF-$B9E2
; (LMS $2267, $33 = 8, city_near cleared, terrain $30 from the picked leg); the destination, distance and timer
; come from the map (map.s).  No tune.
; Stage 5 step 5: city_to, distance $3A/$39, leg miles $F3/$F4 and the timer $37/$38 were written by the map
; destination (map.s map_select, Atari $B8A7-$B929); the terrain $30 is the Atari's map_start_drive $B9D9-$B9E2:
; (terrain row $A8 >> 4) + 8.  $A8 = the picked leg's $8700 byte (matches atari_legs.json: json terrain = byte >> 4).
_rd_leg_state::
        lda     g_A8
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        clc
        adc     #8
        sta     g_30
        lda     #0x22
        sta     g_hzhi
        lda     #0x67
        sta     g_hzlo
        lda     #0x08
        sta     g_33
        lda     #0
        sta     g_34
        sta     g_5D
        sta     g_6C
        lda     g_20                    ; sub_8000 $8060-$8064 (the leg start, also the arrival): $20 &= $9F (at the pump
        and     #0x9F                   ; bit6 and filled-here bit5 off). Bit7 and $1A are NOT written there (listing).
        sta     g_20
        jmp     _rd_speed_leg           ; sub_8000 / $BA3D: speed, gear 0, shift lock #$10 (speed.s, Stage 5 step 1)

; SELECT+A from the main loop (src/main.c): the Stage 5 map will start legs this way, display off
_road_leg_start::
        jsr     _display_off
        jsr     _rd_leg_state
        jsr     _sky_load_mesa
        jsr     _spr_upload             ; per-leg sprite set -> CHR bank 1 (sprites.s; -ChrBank 0: wheel state only)
        jmp     _display_on

; jump to near the end of the drift (by poke): city near, LMS $2030 (~26 bytes = ~50 frames of drift before the
; switch at lo < $16, so the forced curve / straightening before the rise runs as in a natural approach), 44.0 miles
; to go (the natural approach in tests/nes_smoke.mjs switched at ~44 miles; the rise needs ~15 more)
_rd_skip_state::
        lda     g_34
        ora     #0x80
        sta     g_34
        lda     #0x20
        sta     g_hzhi
        lda     #0x30
        sta     g_hzlo
        lda     #0x08
        sta     g_33
        lda     #0
        sta     g_5D
        lda     #0x04
        sta     g_3A
        lda     #0x40
        sta     g_39
        rts
