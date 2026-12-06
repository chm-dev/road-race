;
; sky_up.s - D20 city skyline / mesa sets: VRAM upload from the PRG data banks (fixed bank).
;
; A "set" (tools/nes_skyline_gen.py, gen/sky_data.s) is one record in PRG bank 1-3: the set's tiles (to the $0000
; pool slots 32.., VRAM $0200) and its nametable rows (NT0/NT1 T12-T13; skyline sets also T28).  The record is
; contiguous, the jobs are fixed: tiles, $2180 (64), $2580 (64) [, $2380 (32), $2780 (32)].
;
; Bank rule: the main thread never switches banks (bank 0 holds dashboard code and data it runs every frame).
; Only _sky_copy (and the _oam_traffic_call trampoline of sprites.s) maps a bank.  _sky_copy copies and maps back
; __current_bank (0 = the main thread; 4 inside the trampoline) before it returns.  It runs in the NMI (after the
; dashboard stripes, nmi.s) or, with the display off, from the main thread (_sky_load_now: boot, leg start).
; Writes go through the .identity table (value = address byte: no bus conflict).  Mapper 30 bits 5-6 = CHR bank: with
; CHR_BAND_BANK (build.ps1 -ChrBank 1) the copy maps CHR bank 1 (the band's pool), else bank 0; the end maps $00.
;
        .module sky_up
        .include    "global.s"
        .include    "chr_cfg.inc"

        .globl  _sky_copy, _sky_start, _sky_load_now, _sky_load_mesa, _sky_jobs, _sky_cur
        .globl  .identity, __current_bank
        .globl  _sky_set_bank, _sky_set_lo, _sky_set_hi, _sky_set_n, _sky_set_jobs
        .globl  g_30

        .area _ZP
sky_src:        .ds 2                   ; record pointer (lda [sky_src],y), in the mapped data bank
sky_n:          .ds 1                   ; bytes of this segment
sky_cnt:        .ds 1                   ; byte budget left in this call

        .area _BSS
_sky_jobs::     .ds 1                   ; jobs left incl. the current one; 0 = idle (written last by _sky_start)
_sky_cur::      .ds 1                   ; set id in VRAM (0-5 mesa terrain $09-$0E, 6-30 skyline city 0-24)
sky_bank:       .ds 1
sky_job:        .ds 1                   ; current job 0-4
sky_left:       .ds 2                   ; bytes left in the current job (multiple of 8)
sky_vram:       .ds 2                   ; VRAM address of the next byte

; ---- bank 0 part (main thread only: these never map another bank themselves; _sky_copy maps bank 0 back before
;      it returns, so calling it from here is safe)
        .area _ROADINIT

; ---- _sky_start: A = set id.  The copy starts with the next _sky_copy call (NMI, or _sky_load_now with the
;      display off).
_sky_start::
        tax
        lda     #0
        sta     _sky_jobs               ; stop a running upload (the NMI sees idle until the last store)
        stx     _sky_cur
        sta     sky_job
        sta     sky_vram
        sta     sky_left+1
        lda     #0x02
        sta     sky_vram+1              ; job 0: tiles -> $0000 slot 32 = VRAM $0200
        lda     _sky_set_bank,x
        sta     sky_bank
        lda     _sky_set_lo,x
        sta     *sky_src
        lda     _sky_set_hi,x
        sta     *sky_src+1
        lda     _sky_set_n,x            ; tiles x 16
        asl     a
        rol     sky_left+1
        asl     a
        rol     sky_left+1
        asl     a
        rol     sky_left+1
        asl     a
        rol     sky_left+1
        sta     sky_left
        lda     _sky_set_jobs,x
        sta     _sky_jobs               ; go
        rts

; ---- display off only (boot, leg start): upload set A at once
_sky_load_now::
        jsr     _sky_start
1$:     lda     #31
        jsr     _sky_copy
        lda     _sky_jobs
        bne     1$
        rts

; ---- display off only: the mesa set of the leg terrain $30 ($09-$0E -> set 0-5)
_sky_load_mesa::
        lda     g_30
        sec
        sbc     #0x09
        jmp     _sky_load_now

; ---- fixed bank part: the copier (NMI or display-off main thread) maps the data bank
        .area _CODE

sky_jvh:        .db 0x02, 0x21, 0x25, 0x23, 0x27
sky_jvl:        .db 0x00, 0x80, 0x80, 0x80, 0x80
sky_jlen:       .db 0, 64, 64, 32, 32

; ---- _sky_copy: A = budget in 8-byte chunks (1-31).  Copies up to that many bytes of the running upload.
;      ~11.6 cycles per byte + ~70 per segment (a segment = the part of one job inside one call).
_sky_copy::
        ldx     _sky_jobs
        bne     10$
        rts
10$:    asl     a
        asl     a
        asl     a
        bne     11$
        rts
11$:    sta     *sky_cnt
.if CHR_BAND_BANK
        lda     sky_bank                ; the pool is in CHR bank 1 (the road band's bank, sprites.s)
        ora     #0x20
        tax
.else
        ldx     sky_bank
        txa
.endif
        sta     .identity,x             ; map the record's bank
1$:     lda     sky_left
        ora     sky_left+1
        bne     2$
        jsr     sky_next                ; empty job (a set without tiles): next
        lda     _sky_jobs
        bne     1$
        jmp     8$
2$:     lda     sky_vram+1
        sta     PPUADDR
        lda     sky_vram
        sta     PPUADDR
        lda     sky_left+1              ; n = min(budget, left)
        bne     3$
        lda     sky_left
        cmp     *sky_cnt
        bcc     4$
3$:     lda     *sky_cnt
4$:     sta     *sky_n
        ldy     #0
5$:
.rept 8
        lda     [*sky_src],y
        sta     PPUDATA
        iny
.endm
        cpy     *sky_n
        bne     5$
        tya                             ; src += n
        clc
        adc     *sky_src
        sta     *sky_src
        bcc     6$
        inc     *sky_src+1
6$:     tya                             ; vram += n
        clc
        adc     sky_vram
        sta     sky_vram
        bcc     61$
        inc     sky_vram+1
61$:    lda     sky_left                ; left -= n
        sec
        sbc     *sky_n
        sta     sky_left
        bcs     62$
        dec     sky_left+1
62$:    lda     *sky_cnt                ; budget -= n
        sec
        sbc     *sky_n
        sta     *sky_cnt
        lda     sky_left
        ora     sky_left+1
        bne     7$
        jsr     sky_next                ; job done
        lda     _sky_jobs
        beq     8$
7$:     lda     *sky_cnt
        beq     8$
        jmp     1$
8$:     ldx     *__current_bank         ; map back the bank the interrupted code runs in (0; 4 inside _oam_traffic_call)
        txa
        sta     .identity,x             ; A = X = .identity[X] (value = PRG bank, CHR bits 0)
        rts

; current job done: next job, or idle
sky_next:
        dec     _sky_jobs
        beq     1$
        inc     sky_job
        ldx     sky_job
        lda     sky_jvh,x
        sta     sky_vram+1
        lda     sky_jvl,x
        sta     sky_vram
        lda     sky_jlen,x
        sta     sky_left
        lda     #0
        sta     sky_left+1
1$:     rts
