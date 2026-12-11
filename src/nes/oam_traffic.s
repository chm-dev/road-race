;
; oam_traffic.s - Stage 5 step 3 milestone 2: the OAM builder for traffic (7 bands) and the horizon objects (clouds), PRG bank
; 4 (area _CODE_4, shared with the generated tables gen/spr_data.s and gen/spr_m2.s).  Spec: docs/STAGE5_M2_FORMAT.md; the
; byte-exact reference is tools/nes_oam_ref.py (Builder.odd_pass / even_pass); tools/host_oam_build.py checks this code
; against it on the live captures.  Entered ONLY through the fixed-bank trampolines of sprites.s (_oam_traffic_call,
; _oam_even_call), which map PRG bank 4 (CHR 0) and set __current_bank = 4 first.  Rules for code here: call fixed-bank
; code only (never bank 0), `*sym` only on _ZP symbols (tools/nes_zp_check.py), no store outside the OAM regions, the
; sprite palette shadow bytes and the temps below.  Every temp is global (`::`) so the host trap harness sees it.
;
;   _oam_traffic  window B after the odd logic: palette demands + traffic OAM slots 15-30 (band k: first slot
;                 {0,3,6,8,10,12,14}, cap {3,3,2,2,2,2,2}) + the 9 sprite palette shadow bytes (palettes 1, 3, 0)
;   _oam_even     window A after the logic of EITHER parity: the clouds (OAM 37-42, always palette 1: their tiles use
;                 pixel value 3 and the odd pass puts the cloud colour in entry 3 of palette 1).  Same display frame as the window B build: the odd
;                 logic's state is unchanged between its end and window B.  Moved out of window B to save ~600 cycles.
;
; M2b: the roadside object (OAM 31-36, roadside.s, bank 5) gets its colour ($22) as the FIRST demand of every odd pass,
; i.e. always palette 1: its OAM attributes never need a patch.
;
; Speed notes (budget ~3,900 cycles): the sprites of an object are emitted by two tight loops chosen by the sign of the
; object's 16-bit x (x16 hi = 0: the first clipped sprite ends the object, descriptors are sorted by dx; hi = $FF: the left
; sprites may be clipped); the whole-object visibility test comes first (a palette is demanded only for a visible object).
;
        .module oam_traffic

        .globl  _oam_traffic, _oam_even
        .globl  g_00, g_02, g_22, g_30, g_31, g_32, g_42, g_43, g_4C, g_53, g_62
        .globl  _rd_a2n, __crt0_paletteShadow
        .globl  _spr_shp_lo, _spr_shp_hi, _spr_cloud_dl, _spr_hg, _spr_c3_day, _spr_c3_night, _spr_c2
        .globl  _spr_cloud_col, _spr_xn_lo, _spr_xn_hi, _spr_fb, _spr_a2n_dk

OAM     = 0x0200
HIDEY   = 0xF0

        .area   _ZP
ob_d::          .ds 2                   ; descriptor pointer (bank 4)
ob_y::          .ds 1                   ; OAM Y of the object
ob_pa::         .ds 1                   ; attribute bits of its sprites: priority | palette
ob_n::          .ds 1                   ; sprites of the descriptor left
ob_xl::         .ds 1                   ; x of the object, low byte (hi: see the classification)

        .area   _BSS
ob_k::          .ds 1                   ; band / cloud object
ob_o::          .ds 1                   ; OAM byte offset of the first slot of the object
ob_end::        .ds 1                   ; OAM byte offset after its last slot
ob_xc::         .ds 1                   ; Atari colour clock
ob_t::          .ds 1                   ; scratch
ob_S::          .ds 3                   ; NES colour loaded in palettes 1, 3, 0 ($FF = free)
ob_Sh::         .ds 3                   ; their hue nibble << 4 (fallback table index)
sob_carh::      .ds 1                   ; the car colour's hue << 4
sob_day::       .ds 1                   ; $42 (0 = night colours)
sob_dk::        .ds 1                   ; D42: non-zero = darker day car colours (day, not the snow night $42 = 6 + $30 = $0D)
sob_a0::        .ds 1                   ; $97 (day pages) or $91 (night pages): G * 2 = attr - sob_a0
sob_gm::        .ds 1                   ; $70 normal leg (G from the attribute), 0 hazard leg
sob_gh::        .ds 1                   ; hazard leg: hg * 16, else 0
sob_bl::        .ds 1                   ; non-zero = $993A blink
sob_c3n::       .ds 1                   ; COLPM3 as NES colour (entries 2 and 3 of the three palettes)
sob_car::       .ds 1                   ; palette 2 entry 1 (the car's P0 colour)
sob_k0::        .ds 1                   ; setup cache key: $42, $32, $30, $00 >= 4
sob_k1::        .ds 1
sob_k2::        .ds 1
sob_k3::        .ds 1
sob_ccol::      .ds 1                   ; horizon (cloud) colour -> palette 1 entry 3
sob_one::       .ds 1                   ; alloc: non-zero = one-colour object (may fall back to the car palette)
sob_cl::        .ds 1                   ; non-zero = placing a cloud (palette preset in ob_pa)
sob_w::         .ds 1                   ; alloc: wanted colour
sob_wh::        .ds 1                   ; its hue
sob_best::      .ds 1                   ; alloc fallback: best distance
sob_bi::        .ds 1                   ; its slot
_spr_cloud_pal:: .ds 1                  ; palette of the horizon objects (1, set by _oam_dummies_init)

        .area   _CODE_4

ob_slot:        .db 60, 72, 84, 92, 100, 108, 116       ; 4 * (15 + {0,3,6,8,10,12,14})
ob_send:        .db 72, 84, 92, 100, 108, 116, 124      ; ... + 4 * cap
ob_x3:          .db 0, 3, 6, 9          ; n -> descriptor offset of the last sprite's dx
ob_pbase:       .db 16, 22, 13          ; shadow offset of palettes 1, 3, 0 (entry 1; +1, +2 follow)
ob_pord:        .db 1, 3, 0
cl_slot:        .db 148, 160            ; 4 * (37, 40)

; ---- one band of traffic (unrolled: constants instead of table loads).  bn = band, bso / beo = OAM byte offset of its first slot /
;      after its last slot, bbl = 1 for band 0 ($993A blink variant 7 of G 1).  Labels: ?.lN generated per expansion.
        .macro BANDM bn, bso, beo, bbl, ?.l8, ?.l6, ?.l7, ?.lh, ?.ln, ?.lb, ?.lc
        lda     #bso
        sta     ob_o
        lda     #beo
        sta     ob_end
        lda     g_43+bn
        bne     .l8
        jmp     .lh
.l8:   sta     ob_xc
        lda     g_4C+bn                 ; G * 16 = ((attr - a0) << 3) & $70 (hazard leg: hg * 16)
        sec
        sbc     sob_a0
        asl     a
        asl     a
        asl     a
        and     sob_gm
        ora     sob_gh
        sta     ob_t
        lda     ob_xc                   ; + (clock & 1) * 8 + band
        and     #0x01
        asl     a
        asl     a
        asl     a
        ora     ob_t
        .if     bbl
        pha                             ; band 0, G 1, $993A blink -> variant 7
        and     #0x70
        cmp     #0x10
        bne     .lb
        lda     sob_bl
        beq     .lb
        pla
        ora     #7
        jmp     .lc
.lb:   pla
.lc:
        .else
        ora     #bn
        .endif
        tay
        lda     _spr_shp_lo,y
        sta     *ob_d
        lda     _spr_shp_hi,y
        sta     *ob_d+1
        ldy     #0
        lda     [*ob_d],y
        bne     .l6
        jmp     .lh                    ; empty shape
.l6:   sta     *ob_n
        ldy     #1
        lda     g_53+bn                 ; Y = shape offset + ycal; >= 177: starts below the band
        clc
        adc     [*ob_d],y
        sta     *ob_y
        cmp     #177
        bcc     .l7
        jmp     .lh
.l7:   ldy     #2
        lda     ob_xc
        and     [*ob_d],y               ; snap (single width shapes: clock & $FE)
        tay
        lda     _spr_xn_lo,y
        sta     *ob_xl
        ldx     #bn
        stx     ob_k                    ; (the palette demand needs the band)
        lda     _spr_xn_hi,y
        jsr     ob_place
        jmp     .ln
.lh:   ldx     #bso
        jsr     ob_hidex
.ln:
        .endm
; ---- odd pass
_oam_traffic::
        jsr     ob_setup
        lda     #0
        sta     sob_cl
        lda     g_22                    ; demand 0: the roadside colour, on EVERY odd pass (no test of $2D)
        jsr     ob_nes                  ; the traffic body rule (D42 / D38)
        cmp     #0x0F
        bne     8$
        ldx     sob_dk
        beq     8$                      ; night / snow night: black allowed
        lda     #0x00                   ; by day never black: greys $00-$08 -> $00
        ldx     g_22
        bne     7$
        lda     #0x2D                   ; $00 = the oil slick (roadside type 0, on the road): $00 grey is the road itself
7$:     cpx     #0x10
        bcc     8$
        lda     #0x09                   ; day $10, $C0
8$:     sta     ob_S                    ; first demand = slot 0 = palette 1 (nothing loaded yet: no fallback)
        jsr     ob_hue
        sta     ob_Sh
        BANDM   0, 60, 72, 1
        BANDM   1, 72, 84, 0
        BANDM   2, 84, 92, 0
        BANDM   3, 92, 100, 0
        BANDM   4, 100, 108, 0
        BANDM   5, 108, 116, 0
        BANDM   6, 116, 124, 0
bend:   lda     sob_c3n                 ; palettes: entry 1 = the allocated colour ($0F unused), 2 and 3 = COLPM3 (+18: below)
        sta     __crt0_paletteShadow+17
        sta     __crt0_paletteShadow+23
        sta     __crt0_paletteShadow+24
        sta     __crt0_paletteShadow+14
        sta     __crt0_paletteShadow+15
        lda     sob_ccol                ; palette 1 entry 3 = the cloud colour
        sta     __crt0_paletteShadow+18
        ldx     #0x0F
        lda     ob_S
        cmp     #0xFF
        bne     1$
        txa
1$:     sta     __crt0_paletteShadow+16
        lda     ob_S+1
        cmp     #0xFF
        bne     2$
        txa
2$:     sta     __crt0_paletteShadow+22
        lda     ob_S+2
        cmp     #0xFF
        bne     3$
        txa
3$:     sta     __crt0_paletteShadow+13
        rts
; ---- clouds (window A after the logic, BOTH parities: they use only $30, $31 and the palette handed over by the odd pass)
_oam_even::
        jmp     ob_clouds

; ---- place an object: A = hi byte of x16, ob_xl = lo, descriptor ob_d (n = ob_n > 0), ob_y, slots ob_o .. ob_end.
;      Visible object: palette (traffic: demanded now; clouds: ob_pa preset) and the sprites; else all slots hidden.
ob_place:
        beq     pos
        cmp     #0xFF
        beq     neg
        ldx     ob_o                    ; x >= 256: nothing on screen
        jmp     ob_hidex
pos:    ldy     #3                      ; first sprite (smallest dx) must be at x <= 255
        lda     [*ob_d],y
        clc
        adc     *ob_xl
        bcc     1$
        ldx     ob_o
        jmp     ob_hidex
1$:     lda     sob_cl
        bne     2$
        jsr     ob_resolve
2$:     ldx     ob_o
        ldy     #3
pl1:    lda     [*ob_d],y               ; sprite x = x16 + dx
        clc
        adc     *ob_xl
        bcs     phid                    ; clipped (and all after it): hide the rest
        sta     OAM+3,x
        lda     *ob_y
        sta     OAM,x
        iny
        lda     [*ob_d],y
        sta     OAM+1,x
        iny
        lda     [*ob_d],y
        ora     *ob_pa
        sta     OAM+2,x
        iny
        inx
        inx
        inx
        inx
        dec     *ob_n
        bne     pl1
phid:   jmp     ob_hidex                ; slots left (fewer sprites than the cap, or clipped): hidden
neg:    ldy     *ob_n                   ; x < 0: the last sprite (largest dx) must reach x >= 0
        lda     ob_x3,y
        tay
        lda     [*ob_d],y
        clc
        adc     *ob_xl
        bcs     3$
        ldx     ob_o
        jmp     ob_hidex
3$:     lda     sob_cl
        bne     4$
        jsr     ob_resolve
4$:     ldx     ob_o
        ldy     #3
nl1:    lda     [*ob_d],y
        clc
        adc     *ob_xl
        bcc     nclip                   ; x16 + dx < 0: this sprite is hidden
        sta     OAM+3,x
        lda     *ob_y
        sta     OAM,x
        iny
        lda     [*ob_d],y
        sta     OAM+1,x
        iny
        lda     [*ob_d],y
        ora     *ob_pa
        sta     OAM+2,x
        iny
        jmp     nnext
nclip:  lda     #HIDEY
        sta     OAM,x
        iny
        iny
        iny
nnext:  inx
        inx
        inx
        inx
        dec     *ob_n
        bne     nl1
; ---- hide the slots from OAM offset X to ob_end (Y only)
ob_hidex:
        cpx     ob_end
        beq     1$
        lda     #HIDEY
2$:     sta     OAM,x
        inx
        inx
        inx
        inx
        cpx     ob_end
        bne     2$
1$:     rts

; ---- frame setup.  Always: blink ($02) and the three palettes free.  The rest (day, night pages, hazard group, COLPM3, car
;      colour) depends only on $42, $32, $30 and ($00 < 4): recomputed only when one of them changed (sob_k0-3; `_oam_dummies_init
;      invalidates the key at boot / leg start).
ob_setup:
        lda     g_02                    ; blink = (($02 - 1) & 2) != 0
        sec
        sbc     #1
        and     #0x02
        sta     sob_bl
        lda     #0xFF
        sta     ob_S
        sta     ob_S+1
        sta     ob_S+2
        lda     g_00
        cmp     #4
        lda     #0
        rol     a                       ; 1 if $00 < 4 is false
        sta     ob_t
        lda     g_42
        cmp     sob_k0
        bne     1$
        lda     g_32
        cmp     sob_k1
        bne     1$
        lda     g_30
        cmp     sob_k2
        bne     1$
        lda     ob_t
        cmp     sob_k3
        bne     1$
        rts
1$:     lda     g_42
        sta     sob_k0
        lda     g_32
        sta     sob_k1
        lda     g_30
        sta     sob_k2
        lda     ob_t
        sta     sob_k3
        jmp     ob_setfull
ob_setfull:
        ldx     #2                      ; cloud colour: fog 2, else day 0 / night 1
        lda     g_30
        cmp     #0x0E
        beq     90$
        ldx     #0
        lda     g_42
        bne     90$
        inx
90$:    lda     _spr_cloud_col,x
        sta     sob_ccol
        lda     g_42
        sta     sob_day
        cmp     #6                      ; D42: snow night keeps the night rules
        bne     6$
        ldx     g_30
        cpx     #0x0D
        bne     6$
        lda     #0
6$:     sta     sob_dk
        ldx     #0x97                   ; night pages $91-$95 on a night leg ($32 = 0 and $00 < 4)
        lda     g_32
        bne     1$
        lda     g_00
        cmp     #4
        bcs     1$
        ldx     #0x91
1$:     stx     sob_a0
        lda     g_32
        and     #0x07
        tax
        lda     _spr_hg,x
        cmp     #0xFF
        bne     3$
        ldy     #0x70                   ; normal leg
        sty     sob_gm
        ldy     #0
        sty     sob_gh
        jmp     4$
3$:     asl     a                       ; hazard leg: G = hg
        asl     a
        asl     a
        asl     a
        sta     sob_gh
        lda     #0
        sta     sob_gm
4$:     lda     g_30                    ; COLPM3: 4 on fog / snow night, else tab_105B / tab_1056 by $32
        cmp     #0x0E
        beq     c3four
        cmp     #0x0D
        bne     c3tab
        lda     g_42
        cmp     #6
        beq     c3four
c3tab:  lda     sob_day
        beq     2$
        lda     _spr_c3_day,x
        jmp     c3got
2$:     lda     _spr_c3_night,x
        jmp     c3got
c3four: lda     #4
c3got:  jsr     ob_nes
        sta     sob_c3n
        lda     sob_dk                  ; the car's P0 colour (sprites.s: day / night a2n[1], snow night $2D)
        bne     4$
        lda     sob_day
        beq     4$
        lda     #0x2D
        jmp     5$
4$:     lda     _rd_a2n+1
5$:     sta     sob_car
        jsr     ob_hue
        sta     sob_carh
        rts

; ---- Atari colour byte A -> NES colour A (D42: day _spr_a2n_dk; D38 snow night $00/$01 -> $2D; else _rd_a2n[a >> 1])
ob_nes:
        ldx     sob_dk
        beq     5$
        lsr     a
        tax
        lda     _spr_a2n_dk,x
        rts
5$:     cmp     #2
        bcs     1$
        ldx     sob_day
        beq     1$
        lda     #0x2D
        rts
1$:     lsr     a
        tax
        lda     _rd_a2n,x
        rts

; ---- palette of NES colour A: loaded -> its palette; a free palette; else the fallback (nearest hue, ties to the earlier
;      palette of the order 1, 3, 0; one-colour objects (sob_one) may also take the car palette 2).  Returns A = palette.
ob_alloc:
        cmp     ob_S
        beq     p1
        cmp     ob_S+1
        beq     p3
        cmp     ob_S+2
        beq     p0
        ldx     #0xFF
        cpx     ob_S
        bne     1$
        sta     ob_S
        jsr     ob_hue
        sta     ob_Sh
        lda     #1
        sta     *ob_pa
        rts
1$:     cpx     ob_S+1
        bne     2$
        sta     ob_S+1
        jsr     ob_hue
        sta     ob_Sh+1
        lda     #3
        sta     *ob_pa
        rts
2$:     cpx     ob_S+2
        bne     fb
        sta     ob_S+2
        jsr     ob_hue
        sta     ob_Sh+2
p0:     lda     #0
        sta     *ob_pa
        rts
p1:     lda     #1
        sta     *ob_pa
        rts
p3:     lda     #3
        sta     *ob_pa
        rts
; fallback: the loaded colour of the nearest hue; strict '<' keeps ties with the earlier palette (order 1, 3, 0), the car
; palette (one-colour objects only) comes last.  X = best palette index.
fb:     and     #0x0F
        sta     sob_wh
        ora     ob_Sh
        tay
        lda     _spr_fb,y
        sta     sob_best
        ldx     #0
        lda     ob_Sh+1
        ora     sob_wh
        tay
        lda     _spr_fb,y
        cmp     sob_best
        bcs     1$
        sta     sob_best
        ldx     #1
1$:     lda     ob_Sh+2
        ora     sob_wh
        tay
        lda     _spr_fb,y
        cmp     sob_best
        bcs     2$
        sta     sob_best
        ldx     #2
2$:     lda     sob_one
        beq     3$
        lda     sob_carh
        ora     sob_wh
        tay
        lda     _spr_fb,y
        cmp     sob_best
        bcs     3$
        lda     #2
        sta     *ob_pa
        rts
3$:     lda     ob_pord,x
        sta     *ob_pa
        rts

; hue nibble << 4 of the colour in A (A returned; X, Y kept)
ob_hue: and     #0x0F
        asl     a
        asl     a
        asl     a
        asl     a
        rts
; ---- traffic palette of band ob_k: colour byte = type $62+k, or tab_10C6 by $32 on a hazard leg; -> ob_pa
ob_resolve:
        ldx     ob_k
        lda     g_32
        bne     1$
        lda     g_62,x
        jmp     2$
1$:     and     #0x07
        asl     a
        asl     a
        asl     a
        clc
        adc     ob_k
        tax
        lda     _spr_c2,x
2$:     ldx     sob_dk                  ; NES colour (ob_nes inline); the day path falls through (cycle budget)
        beq     5$
        lsr     a
        tax
        lda     _spr_a2n_dk,x
        bne     4$                      ; $00 is the road's grey: a hazard object in it would be invisible
        ldx     g_32                    ;   (steering test / construction: Atari $0A) -> light grey
        beq     4$
        lda     #0x10
4$:     ldx     #0
        stx     sob_one
        jmp     ob_alloc                ; -> ob_pa
5$:     cmp     #2
        bcs     3$
        ldx     sob_day
        beq     3$
        lda     #0x2D
        bne     4$
3$:     lsr     a
        tax
        lda     _rd_a2n,x
        jmp     4$
; ---- horizon objects: P0 at $31, P1 at $31 + $70; kind 0 = 16 cc, fog 8 cc by the clock parity; OAM 37-39 / 40-42
ob_clouds:
        lda     #1
        sta     sob_cl
        lda     #0
        sta     ob_k
cl:     lda     g_31
        ldx     ob_k
        beq     1$
        clc
        adc     #0x70
1$:     sta     ob_xc
        ldx     #0
        lda     g_30
        cmp     #0x0E
        bne     2$
        lda     ob_xc
        and     #1
        tax
        inx
2$:     lda     _spr_cloud_dl,x
        sta     *ob_d
        lda     _spr_cloud_dl+3,x
        sta     *ob_d+1
        ldy     #0
        lda     [*ob_d],y
        sta     *ob_n
        ldy     #1
        lda     [*ob_d],y
        clc
        adc     ob_k
        sta     *ob_y
        ldx     ob_k
        lda     cl_slot,x
        sta     ob_o
        clc
        adc     #12
        sta     ob_end
        lda     _spr_cloud_pal
        ora     #0x20
        sta     *ob_pa
        ldx     ob_xc
        lda     _spr_xn_lo,x
        sta     *ob_xl
        lda     _spr_xn_hi,x
        jsr     ob_place
        inc     ob_k
        lda     ob_k
        cmp     #2
        bne     cl
        rts
