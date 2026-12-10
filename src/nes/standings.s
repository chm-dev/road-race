;
; standings.s - Stage 6 S5-S7: the standings screen renderer.  PRG BANK 6 (area _CODE_6).  Layout B and picker P1 of
; tools/nes_standings_mockups.py (user-approved); data: gen/standings_data.s (tools/nes_standings_gen.py).  The input
; and state machine are stctl.s (bank 5); the two banks talk through RAM only.
;
; Entered from mapscreen.s (bank 6) while g_screen != 0, in the map's three slots:
;   st_upload  (instead of map_upload, display off)   CHR $0000, NT0, attributes, OAM, palettes
;   st_colours (instead of map_split, every frame)    title colour cycle and prompt blink: palette shadow only
;   st_write   (instead of tx_write, window A)        name / date / cursor / prompt rows through the transfer buffer
; Everything written here lies inside what map_upload rewrites (NT0 1,024 B, $0000 tiles 0-255, BG palettes, OAM), so
; the map comes back whole.  $1000 and CHR bank 1 are not written.
;
; Tiles ($0000): five copies of the 46 glyphs, each a colour variant, then the ruling line.
;   0 white (colour 1), 46 light blue (2), 92 yellow (3), 138 prompt (background 2, letter 3), 184 inverse yellow,
;   230 rule.  A space is always tile 0, except in the inverse set (the solid cursor block).
; Colours: title = Atari COLPF3 = frame_ctr ($BD43) through the same table as the map's visited cities; prompt: the
; Atari's VBI ($BD77) flips every non-blank character of the prompt line between normal and inverse every 16 frames;
; here the prompt tiles use colours 2 and 3 of their own palette and the two are swapped.
;
        .module standings

        .globl  st_upload, st_colours, st_write
        .globl  st_font, st_str0, st_str1, st_rec1, st_rec2, st_rec3, st_rec4
        .globl  SS_TITLE, SS_FIELD, SS_FIELDQ, SS_NAME, SS_MPH, SS_MILES, SS_TIME, SS_DATE, SS_CON1, SS_CON2, SS_ANY
        .globl  SS_RACE1, SS_RACE2, SS_HINT1, SS_HINT2, SS_RT1, SS_RT2, SS_RT3, SS_RT4
        .globl  st_name, st_cur, st_ch, st_phase, st_view, st_dirty
        .globl  g_screen, g_AE, g_route, g_status, g_02, g_2F, g_mph0, g_mph1, g_mph2
        .globl  g_6E, g_6F, g_70, g_71, g_72, g_73
        .globl  _map_req, _tx_dirty, map_cross_tab, __crt0_paletteShadow, _bkg_scroll_x, _bkg_scroll_y, _shadow_PPUCTRL
        .globl  _ds_qn, _ds_qh, _sky_jobs, __vram_transfer_buffer_valid, __vram_transfer_buffer_pos_w

C_WHITE  = 0
C_BLUE   = 46
C_YELLOW = 92
C_PROMPT = 138
C_INV    = 184
T_RULE   = 230
G_ZERO   = 27                           ; glyph codes
G_COLON  = 39
G_SLASH  = 40

PAL_BG    = 0x01
PAL_WHITE = 0x30
PAL_BLUE  = 0x21
PAL_YEL   = 0x28

        .area   _BSS
st_buf:         .ds 23                  ; one record: name 17, figure 3 (BCD), ET 3 (BCD)
st_i:           .ds 1                   ; table row 0-9
st_rt:          .ds 1                   ; route shown, 1-4
st_base:        .ds 1                   ; colour (tile base) of the current text
st_figc:        .ds 1                   ; colour of the figure column
st_x:           .ds 1
st_pg:          .ds 1
st_n:           .ds 1
st_blink:       .ds 1                   ; cursor phase on the screen
st_g:           .ds 8                   ; one glyph

        .area   _CODE_6

; ---- strings: row, column, colour, string (low, high = page) ----
.macro STR row, col, colour, ss
        .db     row, col, colour, <ss, >ss
.endm
st_list:
L_TITLE = . - st_list
        STR     1, 1, C_WHITE, SS_TITLE         ; palette 2: colour 1 cycles
L_NAME = . - st_list
        STR     6, 3, C_BLUE, SS_NAME
L_MPH = . - st_list
        STR     6, 21, C_BLUE, SS_MPH
L_TIME = . - st_list
        STR     6, 25, C_BLUE, SS_TIME
L_MILES = . - st_list
        STR     6, 20, C_BLUE, SS_MILES
L_TIMET = . - st_list
        STR     6, 26, C_BLUE, SS_TIME
L_FIELD = . - st_list
        STR     2, 1, C_WHITE, SS_FIELD
L_FIELDQ = . - st_list
        STR     2, 0, C_WHITE, SS_FIELDQ
L_DATE = . - st_list
        STR     20, 10, C_BLUE, SS_DATE
L_CON1 = . - st_list
        STR     22, 7, C_PROMPT, SS_CON1
L_CON2 = . - st_list
        STR     23, 5, C_PROMPT, SS_CON2
L_ANY = . - st_list
        STR     22, 2, C_PROMPT, SS_ANY
L_RACE1 = . - st_list
        STR     22, 0, C_PROMPT, SS_RACE1
L_RACE2 = . - st_list
        STR     23, 5, C_PROMPT, SS_RACE2
L_HINT1 = . - st_list
        STR     25, 4, C_BLUE, SS_HINT1
L_HINT2 = . - st_list
        STR     26, 4, C_BLUE, SS_HINT2
L_RT = . - st_list
        STR     3, 4, C_BLUE, SS_RT1
        STR     3, 8, C_BLUE, SS_RT2
        STR     3, 2, C_BLUE, SS_RT3
        STR     3, 11, C_BLUE, SS_RT4

; colour variant tables: plane = (glyph AND mask) EOR flip
st_and0:        .db     0xFF, 0x00, 0xFF, 0xFF, 0xFF
st_eor0:        .db     0x00, 0x00, 0x00, 0x00, 0xFF
st_and1:        .db     0x00, 0xFF, 0xFF, 0x00, 0xFF
st_eor1:        .db     0x00, 0x00, 0x00, 0xFF, 0xFF
st_datecol:     .db     0, 1, 3, 4              ; date digit -> column of "mm/dd"

; =====================================================================================================
st_upload::
        lda     #0x00                   ; ---- CHR $0000
        sta     0x2006
        sta     0x2006
        ldy     #0                      ; variant 0-4
su_var: ldx     #0                      ; X = glyph x 8 (low)
        lda     #0
        sta     st_pg                   ; glyph x 8 (high)
        sta     st_n                    ; glyph
su_gl:  jsr     su_glyph
        lda     #0
        sta     st_x
su_p0:  ldx     st_x
        lda     st_g,x
        and     st_and0,y
        eor     st_eor0,y
        sta     0x2007
        inc     st_x
        lda     st_x
        cmp     #8
        bne     su_p0
        ldx     #0
su_p1:  lda     st_g,x
        and     st_and1,y
        eor     st_eor1,y
        sta     0x2007
        inx
        cpx     #8
        bne     su_p1
        inc     st_n
        lda     st_n
        cmp     #46
        bne     su_gl
        iny
        cpy     #5
        bne     su_var
        ldx     #0                      ; tile 230: rule, colour 2, pixel row 3
su_r:   lda     #0
        cpx     #11
        bne     su_r2
        lda     #0xFF
su_r2:  sta     0x2007
        inx
        cpx     #16
        bne     su_r
        lda     #0x20                   ; ---- NT0 and attributes: cleared
        sta     0x2006
        lda     #0x00
        sta     0x2006
        ldx     #0
        ldy     #4
su_clr: sta     0x2007
        inx
        bne     su_clr
        dey
        bne     su_clr
        lda     #0x23                   ; attribute row 0: lines of rows 0-1 palette 2 (title)
        ldx     #0xC0
        ldy     #0x0A
        jsr     su_attr
        lda     #0x23                   ; attribute row 5: rows 22-23 palette 1 (prompt)
        ldx     #0xE8
        ldy     #0x50
        jsr     su_attr

        lda     g_route                 ; ---- route shown
        ldx     g_screen
        cpx     #2
        bne     su_rt
        lda     st_view
su_rt:  sta     st_rt

        ldx     #L_TITLE
        jsr     st_item
        lda     st_rt                   ; route name
        asl     a
        asl     a
        clc
        adc     st_rt                   ; x 5
        clc
        adc     #L_RT - 5
        tax
        jsr     st_item
        ldx     #L_NAME
        jsr     st_item
        lda     st_rt
        cmp     #4
        beq     su_hm
        ldx     #L_MPH
        jsr     st_item
        ldx     #L_TIME
        jsr     st_item
        jmp     su_rules
su_hm:  ldx     #L_MILES
        jsr     st_item
        ldx     #L_TIMET
        jsr     st_item
su_rules:
        lda     #5
        jsr     su_rule
        lda     #7
        jsr     su_rule
        lda     #9
        jsr     su_rule
        lda     #19
        jsr     su_rule

        lda     g_screen                ; ---- header row 2 and the lines under the table
        cmp     #2
        bne     su_final
        ldx     #L_FIELD
        jsr     st_item
        ldx     #L_RACE1
        jsr     st_item
        ldx     #L_RACE2
        jsr     st_item
        jmp     su_table
su_final:
        lda     g_status
        cmp     #5
        bne     su_done
        ldx     #L_FIELDQ               ; "YOUR TIME - DISQUALIFIED"
        jsr     st_item
        jmp     su_pr
su_done:
        ldx     #L_FIELD
        jsr     st_item
        lda     #C_WHITE                ; your ET after the label (column 24)
        sta     st_base
        lda     g_71
        sta     st_buf+20
        lda     g_72
        sta     st_buf+21
        lda     g_73
        sta     st_buf+22
        lda     #2
        ldx     #24
        jsr     st_at
        jsr     st_et
su_pr:
        lda     g_AE
        cmp     #10
        bcs     su_any
        ldx     #L_DATE
        jsr     st_item
        lda     #20
        ldx     #16
        jsr     st_at
        lda     #C_YELLOW
        sta     st_base
        ldx     #0
su_dt:  cpx     #2
        bne     su_dt2
        lda     #G_SLASH
        jsr     st_put
su_dt2: lda     st_name+17,x
        jsr     st_put
        inx
        cpx     #4
        bne     su_dt
        lda     st_phase
        bne     su_any
        ldx     #L_CON1
        jsr     st_item
        ldx     #L_CON2
        jsr     st_item
        ldx     #L_HINT1
        jsr     st_item
        ldx     #L_HINT2
        jsr     st_item
        jmp     su_table
su_any: ldx     #L_ANY
        jsr     st_item

su_table:
        lda     #0
        sta     st_i
su_row: jsr     st_row
        inc     st_i
        lda     st_i
        cmp     #10
        bne     su_row

        lda     #0xF0                   ; ---- all sprites off (no sprite 0: st_colours does not wait for it)
        ldx     #0
su_oam: sta     0x0200,x
        inx
        inx
        inx
        inx
        bne     su_oam
        stx     _bkg_scroll_x
        stx     _bkg_scroll_y
        stx     _map_req
        lda     #0xA8                   ; NMI, 8x16, sprites $1000, BG $0000, NT0
        sta     _shadow_PPUCTRL
        lda     #2                      ; keeps map_or_oam_wait calling tx_write -> st_write
        sta     _tx_dirty
        sta     st_blink                ; not 0 or 8: the first st_write draws the cursor
        ldx     #12
su_pal: lda     st_pal,x
        sta     __crt0_paletteShadow,x
        dex
        bpl     su_pal
        ; fall through: title and prompt colours of the current phase
; =====================================================================================================
st_colours::
        lda     g_02                    ; title: COLPF3 = frame_ctr
        lsr     a
        tax
        lda     map_cross_tab,x
        sta     __crt0_paletteShadow+7
        ldx     #PAL_BG                 ; prompt: swapped every 16 frames
        ldy     #PAL_WHITE
        lda     g_02
        and     #0x10
        beq     sc_set
        ldx     #PAL_WHITE
        ldy     #PAL_BG
sc_set: stx     __crt0_paletteShadow+5
        sty     __crt0_paletteShadow+6
        rts

st_pal: .db     PAL_BG
        .db     PAL_WHITE, PAL_BLUE, PAL_YEL
        .db     PAL_BG, PAL_BG, PAL_WHITE
        .db     PAL_WHITE, PAL_BLUE, PAL_YEL
        .db     PAL_WHITE, PAL_BLUE, PAL_YEL

; ---- st_n = glyph: its 8 bytes into st_g.  Keeps Y.  (46 glyphs = 368 bytes: two pages)
su_glyph:
        lda     st_n
        cmp     #32
        bcs     sg_hi
        asl     a
        asl     a
        asl     a
        tax
        lda     #0
        sta     st_x
sg_l:   lda     st_font,x
        jsr     sg_put
        bne     sg_l
        rts
sg_hi:  asl     a
        asl     a
        asl     a                       ; (glyph - 32) x 8 mod 256
        tax
        lda     #0
        sta     st_x
sg_h:   lda     st_font+256,x
        jsr     sg_put
        bne     sg_h
        rts
sg_put: stx     st_pg
        ldx     st_x
        sta     st_g,x
        inc     st_x
        ldx     st_pg
        inx
        lda     st_x
        cmp     #8
        rts

; ---- A = attribute address high, X = low, Y = value: 8 bytes
su_attr:
        sta     0x2006
        stx     0x2006
        ldx     #8
sa_l:   sty     0x2007
        dex
        bne     sa_l
        rts

; ---- A = row: the ruling line
su_rule:
        ldx     #0
        jsr     st_at
        ldx     #32
        lda     #T_RULE
sl_l:   sta     0x2007
        dex
        bne     sl_l
        rts

; ---- A = row, X = column: PPU address in NT0
st_at:
        stx     st_x
        pha
        lsr     a
        lsr     a
        lsr     a
        ora     #0x20
        sta     0x2006
        pla
        asl     a
        asl     a
        asl     a
        asl     a
        asl     a
        ora     st_x
        sta     0x2006
        rts

; ---- A = glyph code -> A = tile of colour st_base (a space is tile 0)
st_tile:
        cmp     #0
        beq     1$
        clc
        adc     st_base
1$:     rts
st_put: jsr     st_tile
        sta     0x2007
        rts

; ---- X = entry offset in st_list: draw the string
st_item:
        lda     st_list+2,x
        sta     st_base
        lda     st_list+3,x
        sta     st_n
        lda     st_list+4,x
        sta     st_pg
        lda     st_list+1,x
        pha
        lda     st_list,x
        tay
        pla
        tax
        tya
        jsr     st_at
        ldx     st_n
si_l:   jsr     st_char
        cmp     #0xFF
        beq     si_e
        jsr     st_put
        inx
        bne     si_l
si_e:   rts
; X = offset, st_pg = page -> A = glyph code
st_char:
        lda     st_pg
        bne     1$
        lda     st_str0,x
        rts
1$:     lda     st_str1,x
        rts

; ---- digits: A = value 0-9 / A = BCD byte (two digits); colour st_base
st_digit:
        and     #0x0F
        clc
        adc     #G_ZERO
        jmp     st_put
st_2dig:
        pha
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        jsr     st_digit
        pla
        jmp     st_digit

; ---- ET "HHH:MM" of st_buf+20..22
st_et:
        lda     st_buf+20
        jsr     st_digit
        lda     st_buf+21
        jsr     st_2dig
        lda     #G_COLON
        jsr     st_put
        lda     st_buf+22
        jmp     st_2dig

; ---- NT row of table row st_i: 8, then 10-18 (the rule under row 1)
st_rowy:
        lda     st_i
        beq     1$
        clc
        adc     #1
1$:     clc
        adc     #8
        rts

; =====================================================================================================
; st_row: table row st_i, 32 cells.  Final standings with g_AE < 10: row g_AE is the player's, the rows below it are
; the records one row up and the tenth record is dropped (standings_insert_render $81BD).
st_row:
        lda     #C_WHITE
        sta     st_base
        ldx     st_i                    ; X = record index
        lda     g_screen
        cmp     #2
        beq     sr_rec
        lda     st_i
        cmp     g_AE
        bcc     sr_rec
        beq     sr_me
        ldy     g_AE
        cpy     #10
        bcs     sr_rec
        dex
sr_rec: txa                             ; record offset = index x 23
        sta     st_n
        asl     a
        clc
        adc     st_n                    ; x 3
        asl     a
        asl     a
        asl     a                       ; x 24
        sec
        sbc     st_n                    ; x 23
        tax
        jsr     st_load
        lda     #C_WHITE
        sta     st_figc
        lda     st_rt
        cmp     #4
        bne     sr_draw
        lda     #C_BLUE                 ; Tour miles in light blue (no gap to the name)
        sta     st_figc
        jmp     sr_draw
sr_me:  lda     #C_YELLOW
        sta     st_base
        sta     st_figc
        ldx     #16
sm_n:   lda     st_name,x
        sta     st_buf,x
        dex
        bpl     sm_n
        lda     g_71
        sta     st_buf+20
        lda     g_72
        sta     st_buf+21
        lda     g_73
        sta     st_buf+22
        lda     st_rt
        cmp     #4
        beq     sm_tour
        lda     g_mph0
        sta     st_buf+18
        lda     g_mph1
        asl     a
        asl     a
        asl     a
        asl     a
        ora     g_mph2
        sta     st_buf+19
        jmp     sr_draw
sm_tour:
        lda     g_6E
        sta     st_buf+17
        lda     g_6F
        sta     st_buf+18
        lda     g_70
        sta     st_buf+19
sr_draw:
        jsr     st_rowy
        ldx     #0
        jsr     st_at
        lda     st_i                    ; rank, 2 cells
        cmp     #9
        bne     sr_r1
        lda     #G_ZERO+1
        jsr     st_put
        lda     #G_ZERO
        jsr     st_put
        jmp     sr_nm
sr_r1:  lda     #0
        jsr     st_put
        lda     st_i
        clc
        adc     #1
        jsr     st_digit
sr_nm:  lda     #0
        jsr     st_put
        lda     #0
        sta     st_n
sr_n:   ldx     st_n
        lda     st_buf,x
        jsr     st_put
        inc     st_n
        lda     st_n
        cmp     #17
        bne     sr_n
        lda     st_base
        pha
        lda     st_figc
        sta     st_base
        lda     st_rt
        cmp     #4
        beq     sr_mi
        lda     #0                      ; MPH: cells 20 blank, 21-23, 24 blank
        jsr     st_put
        lda     st_buf+18
        jsr     st_digit
        lda     st_buf+19
        jsr     st_2dig
        jmp     sr_et
sr_mi:  lda     st_buf+17               ; MILES: 5 digits, cells 20-24
        jsr     st_digit
        lda     st_buf+18
        jsr     st_2dig
        lda     st_buf+19
        jsr     st_2dig
sr_et:  pla
        sta     st_base
        lda     #0
        jsr     st_put
        jmp     st_et

; ---- X = record offset (0..207): st_buf = the 23 bytes of route st_rt
st_load:
        ldy     #0
        lda     st_rt
        cmp     #2
        beq     sl_2
        cmp     #3
        beq     sl_3
        cmp     #4
        beq     sl_4
sl_1:   lda     st_rec1,x
        sta     st_buf,y
        inx
        iny
        cpy     #23
        bne     sl_1
        rts
sl_2:   lda     st_rec2,x
        sta     st_buf,y
        inx
        iny
        cpy     #23
        bne     sl_2
        rts
sl_3:   lda     st_rec3,x
        sta     st_buf,y
        inx
        iny
        cpy     #23
        bne     sl_3
        rts
sl_4:   lda     st_rec4,x
        sta     st_buf,y
        inx
        iny
        cpy     #23
        bne     sl_4
        rts

; =====================================================================================================
; st_write (window A, from tx_write): only while the final standings take a name (g_AE < 10).  The vblank rule of
; tx_write: a list is queued only when the NMI that drains it has no dashboard stripes and no skyline upload.
; Priority: the name / date cells (st_dirty, or the cursor phase changed), then the two prompt row pairs after the
; entry (st_phase 1 -> 2 -> 3).  The cursor blinks as the Atari's ($BC2C): marked while frame_ctr & 8 = 0.
st_write::
        lda     _map_req
        bne     sw_rts
        lda     g_screen
        cmp     #1
        bne     sw_rts
        lda     g_AE
        cmp     #10
        bcs     sw_rts
        bit     *g_2F
        bpl     sw_rts
        lda     *_ds_qh
        cmp     *_ds_qn
        bcc     sw_rts
        lda     _sky_jobs
        bne     sw_rts
        lda     *__vram_transfer_buffer_valid
        bmi     sw_rts
        lda     *__vram_transfer_buffer_pos_w
        bne     sw_rts
        lda     st_dirty
        bne     sw_go
        lda     st_phase
        beq     sw_phase
        cmp     #1
        bne     1$
        jmp     sw_any
1$:     cmp     #2
        bne     sw_rts
        jmp     sw_hint
sw_go:  jmp     sw_name
sw_rts: rts
sw_phase:
        lda     g_02
        and     #8
        cmp     st_blink
        beq     sw_rts

sw_name:
        lda     #0
        sta     *__vram_transfer_buffer_valid   ; locked while writing
        sta     st_dirty
        lda     g_02
        and     #8
        sta     st_blink
        lda     g_AE                    ; entry 1: the name, row (AE ? AE + 9 : 8), column 3, 17 cells
        sta     st_i
        jsr     st_rowy
        pha
        lsr     a
        lsr     a
        lsr     a
        ora     #0x20
        sta     0x0102
        pla
        asl     a
        asl     a
        asl     a
        asl     a
        asl     a
        ora     #3
        sta     0x0103
        lda     #1 + 4 * (32 - 17)
        sta     0x0100
        lda     #0
        sta     0x0101
        sta     0x0116                  ; entry 2 PPUCTRL
        lda     #1 + 4 * (32 - 5)       ; entry 2: the date, row 20 column 16, 5 cells
        sta     0x0115
        lda     #0x22
        sta     0x0117
        lda     #0x90
        sta     0x0118
        lda     #C_YELLOW
        sta     st_base
        ldx     #16
sw_n:   lda     st_name,x
        jsr     st_tile
        sta     0x0104,x
        dex
        bpl     sw_n
        ldx     #3
sw_d:   lda     st_name+17,x
        jsr     st_tile
        ldy     st_datecol,x
        sta     0x0119,y
        dex
        bpl     sw_d
        lda     #G_SLASH
        jsr     st_tile
        sta     0x011B
        lda     #0                      ; terminator
        sta     0x011E
        lda     st_phase                ; the cursor cell (entry running only)
        bne     sw_q31
        ldx     st_cur
        cpx     #21
        bcs     sw_q31
        ldy     #C_YELLOW
        lda     st_blink
        bne     sw_c1
        ldy     #C_INV                  ; marked phase: inverse letter (a blank = the Atari's solid block)
sw_c1:  sty     st_base
        lda     st_ch
        clc                             ; not st_tile: the inverse blank is a solid tile
        adc     st_base
        cpx     #17
        bcs     sw_cd
        sta     0x0104,x
        bcc     sw_q31
sw_cd:  ldy     st_datecol-17,x
        sta     0x0119,y
sw_q31: lda     #31
        bne     sw_send

sw_any: jsr     sw_lock                 ; rows 22-23: "PRESS ANY KEY TO RACE AGAIN!"
        lda     #0xC0
        ldx     #0xE0
        jsr     sw_2rows
        lda     #>SS_ANY
        sta     st_pg
        ldx     #<SS_ANY
        ldy     #0
        lda     #C_PROMPT
        sta     st_base
sw_a1:  jsr     st_char
        cmp     #0xFF
        beq     sw_a2
        jsr     st_tile
        sta     0x0106,y                ; column 2
        inx
        iny
        bne     sw_a1
sw_a2:  inc     st_phase
        lda     #73
        bne     sw_send
sw_hint:
        jsr     sw_lock                 ; rows 25-26: the picker hint is removed
        lda     #0x20
        ldx     #0x40
        jsr     sw_2rows
        inc     st_phase
        lda     #0x23
        sta     0x0102
        sta     0x0126
        lda     #73
sw_send:
        sta     *__vram_transfer_buffer_pos_w
        lda     #0x80
        sta     *__vram_transfer_buffer_valid
        rts
sw_lock:
        lda     #0
        sta     *__vram_transfer_buffer_valid
        rts
; two blank 32-cell entries at $22xx: A = low address of the first, X = of the second
sw_2rows:
        sta     0x0103
        stx     0x0127
        lda     #1
        sta     0x0100
        sta     0x0124
        lda     #0x22
        sta     0x0102
        sta     0x0126
        lda     #0
        sta     0x0101
        sta     0x0125
        sta     0x0148                  ; terminator
        ldx     #31
s2_l:   sta     0x0104,x
        sta     0x0128,x
        dex
        bpl     s2_l
        rts
