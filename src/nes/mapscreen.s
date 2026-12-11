;
; mapscreen.s - Stage 6 map screen code, PRG BANK 6 (area _CODE_6).  Map 2 x 1 (docs/STAGE6_MAP_2X1_BUILD.md; user
; decision 2026-12-10).  Entered ONLY through the _FIXHI trampoline _b6_call (A = mode, X and Y kept):
;   4 = map_split (every pending frame, replaces rd_kernel)   5 = map_upload (display off, on map entry)
;   6 = map_restore (display off, before road_leg_start)      7 = tx_build (from map_frame, bank 5)
;   12 = tx_write (transfer buffer, from the vblank-side stub)  13 = map_marker_stub (no-op)
; The _FIXHI stubs below are the C entry points.  Data and copy loops: src/nes/gen/map_screen_data.s
; (tools/nes_map_screen_2x1.py).
;
; Map layout on the NES (256 x 89 picture at NES lines 82-170, no resampling):
;   NT0 rows 10-21 = picture (lines 80-175).  Lines 80-135 read $0000, lines 136-175 read $1000.  The PPUCTRL BG bit
;   switches at line 136 (sprite 0, OAM 0, hits on line 135 against the hit tile at NT0 row 16 col 29; that cell's
;   quadrant uses palette 3, and the sprite itself covers the pixel in the sea colour).
;   Text (1:1, centred; docs/STAGE6_MAP_TEXT_CENTRED.md): NT row 2 rank, 3 ET/MPH, 4 FROM, 5 TO, 6 blank, 7 road conditions
;   (yellow: BG palette 3, colour 3 = the dashboard's mph needle colour).
;   Dashboard = the road's own NT1 rows 14-17 at lines 176-207: v = NT1 row 14 ($05C0) from the line-175 hblank, with
;   the universal black from the same hblank.  Lines 208-239 show NT1 rows 18-21 (tiles 0 and 4-9: blank on the map).
;   Sprites: OAM 60-61 destination arrow (Atari player 2), OAM 62-63 start ring (player 3), sprite palette 2.
;   Flashing (map_flash, per docs/STAGE6_MAP_FLASH_RE.md; phase from _sys_time): arrow, ring, visited-city crosses.
;   No zero-page pointer (the zero page is full): the copies are straight-line page loops in the generated file.
;
        .module mapscreen

        .globl  _map_req, _b6_call, b6_entry
        .globl  map_split, map_upload, map_restore, tx_build, tx_write, map_marker_stub
        .globl  _map_or_rd_kernel, _map_or_oam_kernel, _map_or_oam_wait, _map_upload_entry, _map_restore_entry
        .globl  _map_call, g_map_pend, _rd_kernel, _oam_after_kernel, _oam_after_wait, _display_off, _display_on
        .globl  __crt0_paletteShadow, _bkg_scroll_x, _bkg_scroll_y, _shadow_PPUCTRL, _tx_dirty
        .globl  map_pal, cp_nt_0, cp_t0_0, cp_c1a_0, cp_c1b_0, cp_rdnt_0
        .globl  map_dashpal, MAPD_GROUND_N, _sys_time
        .globl  map_mk_oy, map_mk_ox, map_rg_oy, map_rg_ox, map_cross_tab
        .globl  map_tx_tmpl, map_dig, map_nm_off, map_nm_a, map_nm_b
        .globl  map_tst
        .globl  g_3C, g_3D, g_71, g_72, g_73, __vram_transfer_buffer_valid, __vram_transfer_buffer_pos_w
        .globl  _shadow_PPUMASK
        .globl  g_mph0, g_mph1, g_mph2          ; flow.s (bank 5): MPH digits 0-9
        .globl  g_status, g_place               ; map.s / flow.s (bank 5): status index, place rank (0 = none)
        .globl  g_79, map_dial_l, map_dial_r, g_visit, map_city_x, map_city_y
        .globl  g_dfrom, g_dto                  ; race.s (bank 5): cities shown as FROM / TO
        .globl  map_stat_a, map_stat_b, map_place_tmpl, map_suf_a, map_suf_b
        .globl  tx_n
        .globl  g_2F, _ds_qn, _ds_qh, _sky_jobs ; tx_write's vblank gate (road_state.s, dash.s, sky_up.s)
        .globl  map_rd_chr0                     ; gen/road_chr0_save.s (bank 6): boot bank-0 CHR, map_chr_restore
        .globl  map_nt, map_t0, map_t1a, map_t1b
        .globl  g_screen, st_upload, st_colours, st_write       ; race.s; standings.s (bank 6)

MS_DLY_Y = 4                            ; map_split: from the hblank of line 135 to the hblank of line 175:
MS_DLY_X = 224                          ; 1 + 4 x (224 x 5 + 6) + 5 = 4510 cycles: ends inside line 175 (Mesen)

; flash colours (Atari $1C / $10 and $4C / $40).  The dark phases are NOT $0F (user rule: black only for night).
MAP_ARROW_LIT = 0x28
MAP_ARROW_DIM = 0x08
MAP_RING_LIT  = 0x35
MAP_RING_DIM  = 0x07

        .area   _BSS
_map_req::      .ds 1                   ; 1 = upload the map before the next map frame (set at boot and leg end)
mx_t:           .ds 1
_tx_dirty::     .ds 1                   ; text: 1 = build (map_frame), 2 = part A, 3 = part B, 0 = none
_b6_mode::      .ds 1                   ; mode of the bank-6 call
tx_buf::        .ds 80                  ; text rows as tiles (3 x the Atari's 24 cells): ET/MPH 0-23, FROM 24-47, TO 48-71;
                                        ; 72-79 spare (size kept so that the RAM after it does not move)
tx_city::       .ds 1                   ; city for tx_name; PPU low byte in txw_hdr
tx_dst::        .ds 1                   ; tx_buf offset of the first name cell (tx_name)
tx_n::          .ds 1                   ; counter (tx_name, txw_cells, txw_status)
        .ds     2                       ; spare (was txb_src, txb_dst)

; ---- C entry points and the bank-6 trampoline (fixed bank, _FIXHI; X and Y kept) ----
        .area   _FIXHI

_map_or_rd_kernel::                     ; C: void map_or_rd_kernel(void): pending -> the map frame, else the road kernel
        lda     g_map_pend
        bne     mr_map
        jmp     _rd_kernel
mr_map: lda     #4
        jmp     _b6_call

_map_or_oam_kernel::                    ; C: void map_or_oam_kernel(void): oam_after_kernel unless pending (the map)
        lda     g_map_pend
        bne     mok_rts
        jmp     _oam_after_kernel
mok_rts: rts

_map_or_oam_wait::                      ; C: void map_or_oam_wait(void): oam_after_wait unless pending; on the map, the text
        lda     g_map_pend              ; write (through the transfer buffer) when the buffer is built
        bne     mow_pend
        jmp     _oam_after_wait
mow_pend:
        lda     _tx_dirty               ; 2 = part A, 3 = part B (state bits 1-2)
        and     #6
        beq     mow_rts
        lda     #12
        jmp     _b6_call
mow_rts: rts

_map_upload_entry::                     ; C: void map_upload_entry(void): display off, the upload, display on
        jsr     _display_off            ; (display_off waits two frames: the NMI has blanked PPUMASK)
        lda     #5
        jsr     _b6_call
        jmp     _display_on

_map_restore_entry::                    ; C: void map_restore_entry(void): display off, road NT0 + control, display on
        jsr     _display_off
        lda     #6
        jsr     _b6_call
        jmp     _display_on

; _b6_call: A = mode -> bank 6 at $8000, b6_entry, then back to the CALLER's bank (saved in __current_bank on entry).
; Callers are fixed-bank code (bank 0 mapped) and map_frame in bank 5 (text build): restoring a fixed bank 0 after the
; bank-5 caller broke the bank-5 code that continued after the call (review 2026-12-09).  Same switch as _map_call.
_b6_call::
        sta     _b6_mode
        txa
        pha
        tya
        pha
        lda     *__current_bank         ; the caller's bank: pushed, restored on exit
        pha
        lda     #6
        sta     *__current_bank
        tax                             ; bus-conflict-free switch: .identity,X reads $C006 = 6
        sta     .identity,x
        jsr     b6_entry
        pla                             ; the caller's bank
        sta     *__current_bank
        tax
        sta     .identity,x
        pla
        tay
        pla
        tax
        rts

; ---- bank 6 ----
        .area   _CODE_6

; b6_entry: the bank-6 dispatcher (mode in _b6_mode).
b6_entry::
        lda     _b6_mode
        cmp     #4
        bne     be_5
        jmp     map_split
be_5:   cmp     #5
        bne     be_6
        jmp     map_upload
be_6:   cmp     #6
        bne     be_7
        jmp     map_restore
be_7:   cmp     #7
        bne     be_12
        jmp     tx_build
be_12:  cmp     #12
        bne     be_13
        jmp     tx_write
be_13:  jmp     map_marker_stub

; =====================================================================================================
; map_split (mode 4): one map frame's kernel.  Waits for the previous frame's sprite-0 hit to clear, then for the hit
; on line 135, then writes PPUCTRL with BG $1000 (the top table $0000 is set by the NMI from the shadow).  At the
; hblank of line 175 the universal background (the dashboard black) is written and v is set to NT1 row 14.  Then the
; flash colours for the next frame go into the palette shadow (the NMI uploads it).
map_split::
        lda     g_screen                ; S5: the standings screen instead (no sprite 0 to wait for)
        beq     ms_clr
        jmp     st_colours
ms_clr:
        bit     0x2002                  ; previous hit flag (cleared at pre-render)
        bvs     ms_clr
ms_hit:
        bit     0x2002                  ; sprite 0 on line 135
        bvc     ms_hit
        lda     #0xB8                   ; NMI on, 8x16, sprites $1000, BG $1000 (from line 136), NT0
        sta     0x2000
        ldy     #MS_DLY_Y
ms_d1:  ldx     #MS_DLY_X
ms_d2:  dex
        bne     ms_d2
        dey
        bne     ms_d1
        nop                             ; fine tuning (2 + 3 cycles)
        bit     *_sys_time
        ; Line 175 is plain sea (the universal colour), so rendering goes off inside it unseen.  The $2007 write
        ; (universal -> black) then lands at the end of line 175 (dot 255-275) and rendering is on again before dot
        ; 321, where the PPU fetches the first tiles of line 176: the dashboard's first line is complete.
        lda     #0                      ; rendering off
        sta     0x2001
        sta     0x2005                  ; scroll 0 (fine x; the $2006 pair below overwrites t)
        sta     0x2005
        lda     #0x3F
        sta     0x2006
        lda     #0x00
        sta     0x2006
        ldy     #0x05                   ; v = $05C0 (NT1 row 14, fine Y 0): the road's own dashboard (NT1 rows 14-17);
        ldx     #0xC0                   ; NT1 is not written by the map
        lda     #0x0F                   ; $3F00 = black (the road's dashboard background)
        sta     0x2007
        sty     0x2006
        stx     0x2006
        lda     *_shadow_PPUMASK        ; rendering on again (the default mask: BG + sprites, left column on)
        sta     0x2001

; map_flash: the three flashing colours into the palette shadow, phase from _sys_time (+1 per NMI).
;   shadow+19 = sprite palette 2 colour 1 (arrow): 4 frames lit, 4 dim (period 8)
;   shadow+20 = sprite palette 2 colour 2 (ring):  8 frames lit, 8 dim (period 16)
;   shadow+2  = BG palette 0 colour 2 (visited-city crosses): map_cross_tab, 2 frames per step (period 256)
; Nothing else writes these on a pending frame (rd_colours returns early, the OAM builders are skipped).
map_flash:
        ldx     #MAP_ARROW_LIT
        lda     *_sys_time
        and     #0x04
        beq     1$
        ldx     #MAP_ARROW_DIM
1$:     stx     __crt0_paletteShadow+19
        ldx     #MAP_RING_LIT
        lda     *_sys_time
        and     #0x08
        beq     2$
        ldx     #MAP_RING_DIM
2$:     stx     __crt0_paletteShadow+20
        lda     *_sys_time
        lsr     a
        tax
        lda     map_cross_tab,x
        sta     __crt0_paletteShadow+21 ; sprite palette 2 colour 3 = the visited crosses
        lda     #0x20                   ; BG colour 2: the cross baked into the picture (Los Angeles) stays white
        sta     __crt0_paletteShadow+2
; visited cities (g_visit, race.s): OAM 33-57, one per city
        ldx     #24
mx_l:   txa
        lsr     a
        lsr     a
        lsr     a
        sta     mx_t
        txa
        and     #7
        tay
        lda     mx_bits,y
        ldy     mx_t
        and     g_visit,y
        php
        txa
        asl     a
        asl     a
        tay
        plp
        beq     mx_hide
        lda     map_city_x,x
        sta     0x0287,y
        lda     #113                    ; $1000 pair 112/113
        sta     0x0285,y
        lda     #2
        sta     0x0286,y
        lda     map_city_y,x
        bne     mx_set                  ; always
mx_hide:
        lda     #0xF0
mx_set: sta     0x0284,y
        dex
        bpl     mx_l
        ; fall through
; the clock dial (OAM 58-59, sprite palette 3) and the night sea: $79 = 3-8 (ground_colour_tab 0) = black, not blue.
; The hit sprite (OAM 0) uses colour 1 of the same palette, so it follows the sea.
map_dial:
        ldx     #0x01
        lda     g_79
        sec
        sbc     #3
        cmp     #6
        bcs     1$
        ldx     #0x0F
1$:     stx     __crt0_paletteShadow+0
        stx     __crt0_paletteShadow+22
        lda     #0x20                   ; hand
        sta     __crt0_paletteShadow+23
        lda     #0x19                   ; marks (the picture's green)
        sta     __crt0_paletteShadow+24
        lda     g_79
        and     #7
        tax
        lda     map_dial_l,x
        sta     0x02E9
        lda     map_dial_r,x
        sta     0x02ED
        lda     #151                    ; picture line 70
        sta     0x02E8
        sta     0x02EC
        lda     #3
        sta     0x02EA
        sta     0x02EE
        lda     #24
        sta     0x02EB
        lda     #32
        sta     0x02EF
        rts

; =====================================================================================================
mx_bits:        .db     0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80

; map_upload (mode 5): display off.  Writes NT0 (the picture, the hit cell, the hit attribute), $0000 tiles 0-255,
; $1000 slots 0-31 and 44-121 (picture, hit pair 2-3, ring 114-117, arrow 118-121), palettes, OAM 0 = the sprite-0 hit
; (line 135), OAM 1-63 hidden, scroll 0, PPUCTRL shadow $A8 (BG $0000), the text built on the next map frame
; (_tx_dirty = 1).
map_upload::
        lda     g_screen                ; S5: standings / route view instead of the map
        beq     mu_map
        jmp     st_upload
mu_map:
        lda     #0x20                   ; $2000: NT0 image (1024 B: picture, text blank, hit cell, hit attribute)
        sta     0x2006
        lda     #0x00
        sta     0x2006
        jsr     cp_nt_0
        lda     #0x00                   ; $0000: tiles 0-255 (picture, text, status glyphs, hit tile 255)
        sta     0x2006
        sta     0x2006
        jsr     cp_t0_0
        lda     #0x10                   ; $1000 slots 0-31 (blank 0, picture 1 and 10-31, hit pair 2-3, 4-9 blank)
        sta     0x2006
        lda     #0x00
        sta     0x2006
        jsr     cp_c1a_0
        lda     #0x12                   ; $1000 slots 44-121 ($12C0): picture, ring, arrow
        sta     0x2006
        lda     #0xC0
        sta     0x2006
        jsr     cp_c1b_0
        ldy     #3                      ; palette: shadow[0..3] = map_pal (universal, BG0)
mu_pal:
        lda     map_pal,y
        sta     __crt0_paletteShadow,y
        dey
        bpl     mu_pal
        ldy     #8                      ; shadow[4..12] = the dashboard palettes BG1-BG3 (kernel line 177: $3F05-$3F0F)
mu_dp:
        lda     map_dashpal,y
        sta     __crt0_paletteShadow+4,y
        dey
        bpl     mu_dp
        lda     #0x01                   ; shadow[22] = sprite palette 3 colour 1 = universal (the hit sprite, in front)
        sta     __crt0_paletteShadow+22
        jsr     map_flash               ; arrow, ring, cross colours of the current phase
        lda     #127                    ; OAM 0: 8x16 sprite-0 tile 3 (pair 2/3), row 7 = line 135 (y = 135 - 8),
        sta     0x0200                  ; in front, sprite palette 3 (universal): the hit pixel row, invisible
        lda     #3
        sta     0x0201
        lda     #0x03
        sta     0x0202
        lda     #232                    ; X 232 = column 29 (the hit cell)
        sta     0x0203
        ldx     #4                      ; OAM 1-63 hidden
mu_oam:
        lda     #0xF0
        sta     0x0200,x
        inx
        inx
        inx
        inx
        bne     mu_oam
        lda     #0                      ; scroll 0; PPUCTRL shadow BG $0000 (the split writes BG $1000)
        sta     _bkg_scroll_x
        sta     _bkg_scroll_y
        lda     #0xA8
        sta     _shadow_PPUCTRL
        lda     #1                      ; the text rows are built on the next map frame, written after that
        sta     _tx_dirty
        lda     #0
        sta     _map_req
        rts

; =====================================================================================================
; tx_build (mode 7, from map_frame when _tx_dirty = 1): tx_buf = the static labels (map_tx_tmpl) + the ET digits (cells
; 5-7 = clock $71 lo, $72 hi, $72 lo; cells 9-10 = $73 hi, lo) + the MPH digits (cells 19-21, g_mph0-2) + the FROM and
; TO names (cells 8-20 of rows 2 and 3; g_dfrom, g_dto: race.s).  Then _tx_dirty = 2 (tx_write part A).
tx_build::
        ldx     #71
tb_copy:
        lda     map_tx_tmpl,x
        sta     tx_buf,x
        dex
        bpl     tb_copy
        lda     g_71                    ; ET $71: lo nibble -> cell 5
        and     #0x0F
        tax
        lda     map_dig,x
        sta     tx_buf+5
        lda     g_72                    ; ET $72: hi -> cell 6, lo -> cell 7
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tax
        lda     map_dig,x
        sta     tx_buf+6
        lda     g_72
        and     #0x0F
        tax
        lda     map_dig,x
        sta     tx_buf+7
        lda     g_73                    ; ET $73: hi -> cell 9, lo -> cell 10 (cell 8 = colon)
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        tax
        lda     map_dig,x
        sta     tx_buf+9
        lda     g_73
        and     #0x0F
        tax
        lda     map_dig,x
        sta     tx_buf+10
        lda     g_mph0                  ; MPH (step 4g): hundreds, tens, units -> cells 19, 20, 21
        tax
        lda     map_dig,x
        sta     tx_buf+19
        lda     g_mph1
        tax
        lda     map_dig,x
        sta     tx_buf+20
        lda     g_mph2
        tax
        lda     map_dig,x
        sta     tx_buf+21
        lda     g_dfrom                 ; FROM name: row 2, cell 8 (offset 32)
        cmp     #27
        bcs     tb_to
        sta     tx_city
        lda     #32
        sta     tx_dst
        jsr     tx_name
tb_to:
        lda     g_dto                   ; TO name: row 3, cell 8 (offset 56)
        cmp     #27
        bcs     tb_done
        sta     tx_city
        lda     #56
        sta     tx_dst
        jsr     tx_name
tb_done:
        jsr     mk_update               ; the destination arrow (OAM 60-61) and the start ring (OAM 62-63)
        lda     #2
        sta     _tx_dirty
        rts

; mk_update: OAM 60-61 = the destination arrow of city_to ($3D), OAM 62-63 = the start ring of city_from ($3C).  Two
; 8x16 sprites each (left, right = X + 8), sprite palette 2.  Tile bytes (odd = table $1000): arrow 119 / 121, ring
; 115 / 117.  The arrow has the lower OAM numbers, as player 2 lies over player 3.  Cities without a position: Y = $F0.
mk_update:
        lda     #0xF0
        sta     0x02F0
        sta     0x02F4
        sta     0x02F8
        sta     0x02FC
        lda     g_status                ; status 6 = race completed: the Atari hides the destination marker ($C6 = $FF)
        cmp     #6
        beq     mku_ring
        ldx     g_3D
        cpx     #27
        bcs     mku_ring
        lda     map_mk_oy,x
        sta     0x02F0
        sta     0x02F4
        lda     map_mk_ox,x
        sta     0x02F3
        clc
        adc     #8
        sta     0x02F7
        lda     #119
        sta     0x02F1
        lda     #121
        sta     0x02F5
        lda     #0x02
        sta     0x02F2
        sta     0x02F6
mku_ring:
        ldx     g_3C
        cpx     #27
        bcs     mku_done
        lda     map_rg_oy,x
        sta     0x02F8
        sta     0x02FC
        lda     map_rg_ox,x
        sta     0x02FB
        clc
        adc     #8
        sta     0x02FF
        lda     #115
        sta     0x02F9
        lda     #117
        sta     0x02FD
        lda     #0x02
        sta     0x02FA
        sta     0x02FE
mku_done:
        rts

; tx_name: tx_buf[tx_dst .. +12] = the 13 name tiles of city tx_city (map_nm_a for cities 0-13, map_nm_b for 14-26).
tx_name:
        lda     tx_city
        cmp     #14
        bcs     txn_b
        tax
        lda     map_nm_off,x
        tax
        ldy     tx_dst
        lda     #13
        sta     tx_n
txn_a:
        lda     map_nm_a,x
        sta     tx_buf,y
        inx
        iny
        dec     tx_n
        bne     txn_a
        rts
txn_b:
        tax
        lda     map_nm_off,x
        tax
        ldy     tx_dst
        lda     #13
        sta     tx_n
txn_b2:
        lda     map_nm_b,x
        sta     tx_buf,y
        inx
        iny
        dec     tx_n
        bne     txn_b2
        rts

; =====================================================================================================
; tx_write (mode 12): the text through the GBDK transfer buffer at $0100 (drained by the NMI, crt0.s ProcessDrawList).
; Two parts (one per free buffer; 5 rows do not fit in 136 B): A = rank (NT 2), ET/MPH (NT 3), FROM (NT 4), 108 B;
; B = TO (NT 5), road conditions (NT 7; NT 6 stays blank: the user's one-line margin), 72 B.  1:1 tiles.  Entry = [size 1 (copy 32 bytes), PPUCTRL 0, PPU hi, PPU lo,
; 32 data].  The conditions row is yellow by its attribute (BG palette 3, map_screen_data.s).
; A list must be drained inside vblank, and the NMI has no room for it next to dashboard stripes or a skyline upload
; (writes then run into rendering and land in the wrong cells: seen in NT1, docs/STAGE6_MAP_TEXT_CENTRED.md).  So a
; part is written only when the NMI that drains it has nothing else: the logic frame just done was the dashboard frame
; (g_2F bit 7 = dash.s DS_PARITY, so the next one queues no stripes), the stripe queue is empty and no upload runs.
tx_write::
        lda     g_screen                ; S6: the standings' own writes (name, date, cursor, prompt)
        beq     txw_map
        jmp     st_write
txw_map:
        bit     *g_2F
        bpl     txw_rts
        lda     *_ds_qh
        cmp     *_ds_qn
        bcc     txw_rts                 ; stripes still queued
        lda     _sky_jobs
        bne     txw_rts
        lda     *__vram_transfer_buffer_valid
        bmi     txw_rts                 ; the NMI has not drained the last list yet
        lda     *__vram_transfer_buffer_pos_w
        bne     txw_rts
        lda     #0
        sta     *__vram_transfer_buffer_valid   ; locked while writing
        lda     _tx_dirty
        cmp     #3
        bne     txw_a                   ; part A (_tx_dirty 2)
        jmp     txw_b
txw_rts:
        rts

; part A: entries at buffer offsets 0 (rank, $2040), 36 (ET, $2060), 72 (FROM, $2080); terminator 108.
txw_a:
        ldy     #0
        lda     #0x40
        jsr     txw_hdr
        jsr     txw_rank
        ldy     #36
        lda     #0x60
        jsr     txw_hdr
        ldy     #36
        ldx     #0
        jsr     txw_cells
        ldy     #72
        lda     #0x80
        jsr     txw_hdr
        ldy     #72
        ldx     #24
        jsr     txw_cells
        lda     #0                      ; terminator at offset 108
        sta     0x016C
        lda     #109
        sta     *__vram_transfer_buffer_pos_w
        lda     #0x80
        sta     *__vram_transfer_buffer_valid   ; bit 7: the NMI drains the list
        lda     #3                      ; part A written: part B next
        sta     _tx_dirty
        rts

; part B: TO ($20A0, offset 0), road conditions ($20E0, offset 36); terminator 72.
txw_b:
        ldy     #0
        lda     #0xA0
        jsr     txw_hdr
        ldy     #0
        ldx     #48
        jsr     txw_cells
        ldy     #36
        lda     #0xE0
        jsr     txw_hdr
        jsr     txw_status              ; data at offsets 40-71
        lda     #0                      ; terminator at offset 72
        sta     0x0148
        lda     #73
        sta     *__vram_transfer_buffer_pos_w
        lda     #0x80
        sta     *__vram_transfer_buffer_valid
        lda     #0
        sta     _tx_dirty
        rts

; txw_hdr: Y = buffer offset, A = PPU address low (high $20).  Header + 32 blank cells.  Clobbers X and Y.
txw_hdr:
        sta     0x0103,y
        lda     #1
        sta     0x0100,y
        lda     #0
        sta     0x0101,y
        lda     #0x20
        sta     0x0102,y
        lda     #0
        ldx     #32
txh_l:  sta     0x0104,y
        iny
        dex
        bne     txh_l
        rts

; txw_cells: Y = buffer offset of the entry, X = tx_buf offset: 24 tiles into cells 4-27 (columns 4-27).
txw_cells:
        lda     #24
        sta     tx_n
txc_l:  lda     tx_buf,x
        sta     0x0108,y
        inx
        iny
        dec     tx_n
        bne     txc_l
        rts

; txw_status (step 4g): the status string g_status (strings 0-7 from map_stat_a, 8-13 from map_stat_b) as 32 tiles
; (map_tst: code -> tile) at buffer offsets 40-71.
txw_status:
        lda     g_status
        cmp     #8
        bcs     tss_b
        asl     a                       ; index x 32
        asl     a
        asl     a
        asl     a
        asl     a
        sta     tx_n
        ldy     #0
tss_a:  tya
        clc
        adc     tx_n
        tax
        lda     map_stat_a,x
        tax
        lda     map_tst,x
        sta     0x0128,y
        iny
        cpy     #32
        bne     tss_a
        rts
tss_b:  sec
        sbc     #8
        asl     a
        asl     a
        asl     a
        asl     a
        asl     a
        sta     tx_n
        ldy     #0
tss_bl: tya
        clc
        adc     tx_n
        tax
        lda     map_stat_b,x
        tax
        lda     map_tst,x
        sta     0x0128,y
        iny
        cpy     #32
        bne     tss_bl
        rts

; txw_rank (part A, entry at offset 0, cells already blank): 'YOU ARE NOW IN nTH PLACE' of rank g_place (1-11) from the
; Atari template (27 cells at columns 2-28; cells 16-19 = rank and suffix).  g_place 0 = no rank yet: the row stays
; blank.  The Atari's BEHIND <name> text is not shown (user, 2026-12-10), nor the dots after 1ST (scroller filler).
txw_rank:
        lda     g_place
        beq     txk_rts
        ldy     #26
txk_t:  lda     map_place_tmpl,y
        sta     0x0106,y
        dey
        bpl     txk_t
        lda     g_place                 ; cell 16 = tens ('1' from 10), cell 17 = units ($10 + n), A = rank mod 10
        ldx     #0x00
        cmp     #10
        bcc     txk_u
        ldx     #0x11
        sec
        sbc     #10
txk_u:  ora     #0x10
        sta     0x0117                  ; 0x0106 + 17
        stx     0x0116                  ; 0x0106 + 16
        ldx     g_place
        lda     map_suf_a,x             ; cells 18-19: the suffix (ST, ND, RD, TH) of the rank
        sta     0x0118
        lda     map_suf_b,x
        sta     0x0119
        ldy     #31                     ; codes -> tiles
txk_m:  ldx     0x0104,y
        lda     map_tst,x
        sta     0x0104,y
        dey
        bpl     txk_m
txk_rts:
        rts

; =====================================================================================================
; map_restore (mode 6): display off.  Restores the road's NT0 (1024 B, the boot table road_init wrote), the road's
; scroll and control shadows and OAM 0 (the road's line-59 hit).  The road's CHR is restored by map_chr_restore.
map_restore::
        lda     #0x20
        sta     0x2006
        lda     #0x00
        sta     0x2006
        jsr     cp_rdnt_0
        jsr     map_chr_restore         ; the road's boot CHR tiles the map upload overwrote (bank 0 $0000/$1000)
        lda     #16                     ; RD_TOP_SCROLL_X
        sta     _bkg_scroll_x
        lda     #10                     ; RD_TOP_SCROLL_Y
        sta     _bkg_scroll_y
        lda     #0xB9                   ; RD_CTRL_TOP
        sta     _shadow_PPUCTRL
        lda     #53                     ; BAND_HIT_LINE 59 - RD_HIT_ROW 5 - 1
        sta     0x0200
        lda     #33
        sta     0x0201
        lda     #0x20
        sta     0x0202
        lda     #232
        sta     0x0203
        ldx     #4
mr_oam:
        lda     #0xF0
        sta     0x0200,x
        inx
        inx
        inx
        inx
        bne     mr_oam
        rts

; map_chr_restore (from map_restore, display off): the boot CHR of bank 0 that map_upload overwrites.
;   $0000 tiles 0-31 = map_rd_chr0 (rd_chr0, 512 B); tiles 32-121 = 0; tiles 122..254 = map_rd_chr0[0..15] (the solid
;   ground copies, MAPD_GROUND_N = RD_GROUND_LAST - 122 + 1, road_gen.h); tile 255 = 0.  $1000 slots 0-31 = 0 and
;   slots 44-121 = 0 (32-43 and 122+ are never written by the map).  Mirrors road_init (road.c, bank 0 part); checked
;   in Mesen against the boot CHR (tools/nes_map_chr_check.py).
map_chr_restore:
        lda     #0x00
        sta     0x2006
        sta     0x2006
        ldx     #0
mcr_a:  lda     map_rd_chr0,x           ; $0000 tiles 0-31: first page
        sta     0x2007
        inx
        bne     mcr_a
mcr_b:  lda     map_rd_chr0+256,x       ; second page
        sta     0x2007
        inx
        bne     mcr_b
        lda     #0                      ; tiles 32-121 = 0 (1440 B = 5 pages + 160)
        ldy     #5
mcr_z1: ldx     #0
mcr_z2: sta     0x2007
        inx
        bne     mcr_z2
        dey
        bne     mcr_z1
        ldx     #160
mcr_z3: sta     0x2007
        dex
        bne     mcr_z3
        ldy     #MAPD_GROUND_N          ; tiles 122-254 = the 16-byte tile 0 (solid ground)
mcr_g:  ldx     #0
mcr_g2: lda     map_rd_chr0,x
        sta     0x2007
        inx
        cpx     #16
        bne     mcr_g2
        dey
        bne     mcr_g
        lda     #0                      ; tile 255 = 0
        ldx     #16
mcr_z6: sta     0x2007
        dex
        bne     mcr_z6
        lda     #0x10                   ; $1000 slots 0-31 = 0 (512 B = 2 pages)
        sta     0x2006
        lda     #0x00
        sta     0x2006
        lda     #0
        ldy     #2
mcr_t1: ldx     #0
mcr_t2: sta     0x2007
        inx
        bne     mcr_t2
        dey
        bne     mcr_t1
        lda     #0x12                   ; $1000 slots 44-121 = 0 (1248 B): $12C0
        sta     0x2006
        lda     #0xC0
        sta     0x2006
        lda     #0
        ldy     #78
mcr_t3: ldx     #16
mcr_t4: sta     0x2007
        dex
        bne     mcr_t4
        dey
        bne     mcr_t3
        rts

; =====================================================================================================
; map_marker_stub (mode 13): not used.
map_marker_stub:
        rts
