; Stage 0 feasibility: per-scanline scroll kernels for the NES (2A03, NTSC).
;
; Both run from the main loop (not from GBDK's add_LCD, which spins in the NMI):
; wait for the sprite-0 hit on the line above the band, then rewrite the scroll
; once per line for 102 lines (the Atari road band).  NTSC: 341 PPU dots per line,
; 3 dots per CPU cycle -> 113.667 CPU cycles per line.
;
;   _kernel_x  : X only.  One $2005 write per line.  Coarse X goes to t (copied to v
;                at dot 257) but FINE X changes immediately, so the rest of the line
;                the write lands in is shifted: measured glitch, kept as evidence
;                (docs/FEASIBILITY.md).  Fixed 114-cycle loop (drifts 1 dot/line).
;   _kernel_xy : X and Y (row select), $2006/$2005/$2005/$2006 per line.  The last
;                two writes must fall in hblank (dots 257-320), so the loop is
;                exact: 114 + 114 + 113 = 341 cycles per 3 lines.
;
; Code and tables sit in one absolute page each ($F000-$F4FF), so no indexed load
; and no branch crosses a page (that would add a cycle on some lines only).

        .module kernel
        .globl  _kernel_x, _kernel_xy, _k_phase
        .globl  _kt_x, _kt_y, _kt_lo
        .globl  _kx_hit, _kx_done, _kxy_hit, _kxy_done

        LINES = 102

        .area KTAB (ABS)
        .org 0xF400

; ---------------------------------------------------------------- X only
_kernel_x:
        ldx     #0
1$:     bit     0x2002          ; wait until the previous frame's hit flag clears
        bvs     1$
2$:     bit     0x2002          ; wait for this frame's sprite-0 hit
        bvc     2$
_kx_hit:                        ; hook label for the probe, outside the loop
        nop
3$:     bit     0x2002          ; 4  reset the $2005/$2006 write toggle
        lda     _kt_x,x         ; 4
        clc                     ; 2
        adc     _k_phase        ; 4  animate the bend
        sta     0x2005          ; 4  X for the next line
        ldy     #17             ; 2
4$:     dey                     ; 2
        bne     4$              ; 3 (2 on exit): 17*5-1 = 84
        jmp     5$              ; 3
5$:     inx                     ; 2
        cpx     #LINES          ; 2
        bne     3$              ; 3   -> 114 per line
        bit     0x2002          ; restore X = 0 below the band
        lda     #0
        sta     0x2005
_kx_done:
        rts

; ---------------------------------------------------------------- X + Y
; one line = 32 cycles of writes + padding; delay loop D(n) = 7n+1 cycles
_kernel_xy:
        ldx     #0
        ldy     #(LINES/3)      ; 34 groups of 3 lines
1$:     bit     0x2002
        bvs     1$
2$:     bit     0x2002
        bvc     2$
_kxy_hit:
        lda     #7              ; phase: put write 3/4 into hblank of the hit line
3$:     sec
        sbc     #1
        bne     3$              ; D(7) = 50
        nop                     ; 2
        jmp     10$             ; 3   -> 55
10$:
        ; ---- line A (114)
        lda     #0              ; 2
        sta     0x2006          ; 4   nametable 0
        lda     _kt_y,x         ; 4
        sta     0x2005          ; 4   Y
        lda     _kt_x,x         ; 4
        sta     0x2005          ; 4   X (fine X takes effect now)
        lda     _kt_lo,x        ; 4
        sta     0x2006          ; 4   v <- t
        inx                     ; 2   = 32
        lda     #11
11$:    sec
        sbc     #1
        bne     11$             ; D(11) = 78
        nop
        nop                     ; 4   -> 114
        ; ---- line B (114)
        lda     #0
        sta     0x2006
        lda     _kt_y,x
        sta     0x2005
        lda     _kt_x,x
        sta     0x2005
        lda     _kt_lo,x
        sta     0x2006
        inx                     ; 32
        lda     #11
12$:    sec
        sbc     #1
        bne     12$             ; 78
        nop
        nop                     ; -> 114
        ; ---- line C (113)
        lda     #0
        sta     0x2006
        lda     _kt_y,x
        sta     0x2005
        lda     _kt_x,x
        sta     0x2005
        lda     _kt_lo,x
        sta     0x2006
        inx                     ; 32
        lda     #10
13$:    sec
        sbc     #1
        bne     13$             ; D(10) = 71
        nop                     ; 2
        jmp     14$             ; 3
14$:    dey                     ; 2
        bne     10$             ; 3   -> 32+71+5+5 = 113
        ; ---- restore below the band: row 178, X = 0 (same hblank phase)
        lda     #0
        sta     0x2006
        lda     #178
        sta     0x2005
        lda     #0
        sta     0x2005
        lda     #((178 & 0xF8) << 2) & 0xFF
        sta     0x2006
_kxy_done:
        rts
