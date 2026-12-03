;
; kernel.s - per-scanline X+Y scroll kernel for the road band (NES, NTSC).
;
; From the Stage 0 test (tests/feasibility/kernel.s, _kernel_xy, docs/FEASIBILITY.md
; section 2).  Differences: the per-line tables are in RAM (kt_x/kt_y/kt_lo, written
; by the main loop), the code sits in its own page of the fixed bank, and two phase
; fixes from the Stage 2 measurements (FEASIBILITY.md section 5): the start is 3
; cycles later and the restore writes are padded, so every $2005 X write (fine X
; applies at once) lands after dot 256 at any hit-poll phase.
;
; Called from the main loop in window A.  Waits for the sprite-0 hit on line
; ROAD_HIT_LINE (75), then for 102 lines writes $2006/$2005 Y/$2005 X/$2006 so
; the last two writes fall in hblank (dots 257-320): 114 + 114 + 113 = 341 cycles
; per 3 lines.  Nothing may interrupt it (the NMI comes at line 241, after it).
;
; Timing rules: no branch and no indexed table load may cross a page.  build.ps1
; checks: _kernel_xy .. _kxy_done in one page; each table's base_lo + 101 <= 255.
; Constants copied from config.h (102 lines, restore line 178) are checked at
; compile time in nes/frame.c.
;
        .module kernel
        .globl  _kernel_xy, _kxy_hit, _kxy_done
        .globl  _kt_x, _kt_y, _kt_lo

        LINES = 102
        RESTORE_LINE = 178

; ---- kernel tables in RAM, one block placed by build.ps1 (-Wl-b_KTRAM=0x069A)
;      $069A-$06FF kt_x | $0700-$0765 kt_y | $0766-$07CB kt_lo  (no page crossing)
        .area _KTRAM
_kt_x::         .ds LINES       ; fine+coarse X scroll per line
_kt_y::         .ds LINES       ; source scanline (row select) per line
_kt_lo::        .ds LINES       ; second $2006 byte: ((y & $F8) << 2) | (x >> 3)

        .area _KERNEL
_kernel_xy::
        ldx     #0
        ldy     #(LINES/3)      ; 34 groups of 3 lines
1$:     bit     0x2002          ; wait until the previous frame's hit flag clears
        bvs     1$
2$:     bit     0x2002          ; wait for this frame's sprite-0 hit
        bvc     2$
_kxy_hit::                      ; probe hook (outside the loops)
        lda     #7              ; phase: put writes 3/4 into hblank of the hit line
3$:     sec
        sbc     #1
        bne     3$              ; D(7) = 50
        nop                     ; Stage 2: 58, was 55 in Stage 0.  At 55 the X write
        nop                     ; (fine X applies at once) fell at dots 254-276 on the
        nop                     ; earliest hit-poll phase: pixels 254-255 wrong on
        nop                     ; lines where fine X changes.  Now X 263-285, v<-t 287-309.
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
        ; ---- restore below the band: row RESTORE_LINE, X = 0, padded to the band
        ;      lines' write phase (Stage 2: immediate loads and the untaken bne made
        ;      it 5 cycles early at the X write, 7 at the last write: X fell at dots
        ;      239-259, visible on line 177).  Each lda #imm + nop = an lda abs,x, so
        ;      every write is 1 cycle (3 dots) before a band line's (untaken bne).
        lda     #0              ; 2
        sta     0x2006          ; 4
        lda     #RESTORE_LINE   ; 2
        nop                     ; 2
        sta     0x2005          ; 4
        lda     #0              ; 2
        nop                     ; 2
        sta     0x2005          ; 4   X
        lda     #((RESTORE_LINE & 0xF8) << 2) & 0xFF
        nop                     ; 2
        sta     0x2006          ; 4   v <- t
_kxy_done::                     ; probe hook: band finished, window B starts
        rts
