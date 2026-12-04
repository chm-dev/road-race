;
; split.s - Stage 3 prototype B: the two mid-frame scroll splits (no per-line kernel).
;
;   line 62  sprite-0 hit (sprite at x 1, BG hit pixel in nametable 1 row 12): main polls $2002,
;            then in the hblank of line 62 writes the HORIZON scroll (nametable 0, X = _hz_x/_hz_nt,
;            Y = _hz_y) with the $2006/$2005/$2005/$2006 sequence -> lines 63-75 = horizon.
;   line 75  13 lines later (cycle-counted delay): the ROAD scroll (nametable 0, X = 0, Y = 74)
;            and PPUCTRL with BG pattern table 1 (road + dashboard tiles) -> lines 76.. = road.
; Code in its own page (-Wl-b_SPLIT): no branch crosses a page.  Busy time = hit polling + the
; 13-line wait; probe hooks _sp_hit, _sp_done.
;
        .module split
        .include    "global.s"

        .globl  _split_frame, _sp_hit, _sp_done
        .globl  _hz_w, _sp_ctrl

D1      = 8             ; hit -> horizon X write delay (calibrated by tests/spike_b/measure.mjs)
D2      = 205           ; horizon -> road delay (13 lines)
ROAD_Y  = 74
ROAD_LO = ((ROAD_Y & 0xF8) << 2) & 0xFF

        .area _BSS
_hz_w::         .ds 4           ; horizon: first $2006 (NT << 2), Y, X, second $2006
_sp_ctrl::      .ds 1           ; PPUCTRL for the road band (NMI on, BG table 1)

        .area _SPLIT
_split_frame::
1$:     bit     0x2002          ; previous frame's hit flag must be clear (cleared at line 261)
        bvs     1$
2$:     bit     0x2002
        bvc     2$
_sp_hit::
        lda     #D1             ; put the horizon X write after dot 256 of line 62
3$:     sec
        sbc     #1
        bne     3$
        nop
        nop
        ; ---- horizon (writes 3 and 4 in hblank of line 62)
        lda     _hz_w
        sta     0x2006
        lda     _hz_w+1
        sta     0x2005
        lda     _hz_w+2
        sta     0x2005          ; X: fine X applies at once
        lda     _hz_w+3
        sta     0x2006          ; v <- t
        ; ---- 13 lines (1477.67 cycles between the two X writes)
        lda     #D2
4$:     sec
        sbc     #1
        bne     4$
        nop
        nop
        nop
        bit     *0x00
        ldx     _sp_ctrl
        ldy     #ROAD_LO
        lda     #0
        sta     0x2006
        lda     #ROAD_Y
        sta     0x2005
        lda     #0
        sta     0x2005          ; X
        sty     0x2006          ; v <- t
        stx     0x2000          ; BG pattern table 1 from line 76 (fetches start at dot 321)
_sp_done::
        rts

