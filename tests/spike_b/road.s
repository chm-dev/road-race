;
; road.s - Stage 3 prototype B: tile-road live path (6502 asm).
;
; From the game state of the next frame (p_k of the 51 line pairs in _pk, the marking phase in
; _phase) build the nametable stripes that turn the road on screen into the next frame's road:
;   for each tile row t (13):
;     key   = p of its 4 pairs (row_pairs) + marking key mark_key[t][phase]
;     if key differs from last frame's: look it up in the row's table (rd_*: per first-pair p value
;       a slice of 5-byte entries k2 k3 k4 m pattern) -> target pattern id
;     if target != pattern on screen: per slot (left edge, centre, right edge) write the union of
;       the old and new slot spans, values from the new pattern (ground outside [L,R]).
;   Cost model of the NMI drain: 30 cycles per stripe + 8 per byte; a row whose stripes would
;   take the queued cost over _lr_cap is deferred to the next frame (its old pattern stays).
; Output: stripe list at $0100 (format in crt0.s), _sb_buf_ready = $80 when not empty.
;
; Probe hooks: _lr_start / _lr_end.  Counters: _lr_cost, _lr_deferred, _lr_miss, _lr_rows.
;
        .module road
        .include    "global.s"

        .globl  _live_road, _lr_start, _lr_end
        .globl  _rd_bank, _rd_plo, _rd_pn, _rd_msh, _rd_idx, _rd_ent, _rd_ptab, _rd_ptabh, _rd_pat
        .globl  _row_pairs, _mark_key
        .globl  _pk, _phase, _cur, _tgt, _lastkey
        .globl  _lr_cap, _lr_cost, _lr_deferred, _lr_miss, _lr_rows, _lr_bytes
        .globl  _sb_buf_ready, .identity, __current_bank

GROUND  = 0                     ; CODE_GROUND (gen.h)
ROW0    = 9                     ; ROAD_ROW0
GAP     = 3                     ; merge spans separated by <= GAP unchanged columns
BUF     = 0x0100

        .area _ZP (PAG)
lr_t:           .ds 1
lr_k:           .ds 5
lr_p:           .ds 2
lr_q:           .ds 2
lr_old:         .ds 2
lr_new:         .ds 2
lr_seg:         .ds 2
lr_n:           .ds 1
lr_iva:         .ds 5
lr_ivb:         .ds 5
lr_ivn:         .ds 1
lr_a:           .ds 1
lr_b:           .ds 1
lr_s:           .ds 1
lr_rc:          .ds 2           ; row cost
lr_pos:         .ds 1
lr_L:           .ds 1
lr_R:           .ds 1
lr_c:           .ds 1

        .area _BSS
_pk::           .ds 51
_phase::        .ds 1
_cur::          .ds 13
_tgt::          .ds 13
_lastkey::      .ds 65
_lr_cap::       .ds 2
_lr_cost::      .ds 2
_lr_deferred::  .ds 1
_lr_miss::      .ds 1
_lr_rows::      .ds 1           ; rows written this frame
_lr_bytes::     .ds 1           ; stripe list bytes
_lr_maxrows::   .ds 1           ; CPU guard: at most this many changed rows per frame (0 = no limit)
_lr_first::     .ds 1           ; row the loop starts at (round robin: the first deferred row)
lr_newfirst:    .ds 1
lr_i:           .ds 1
lr_nsp:         .ds 1

        .area _HOME

; empty pattern record (nothing on screen yet): L=32 R=31, three empty slots
empty_rec:
        .db 32, 31, 0xFF, 0x00, 0, 0xFF, 0x00, 0, 0xFF, 0x00, 0

; append interval [lr_a, lr_b], merged into the previous one when it starts within GAP+1 of its end
push_iv:
        ldx *lr_ivn
        beq 1$
        lda *lr_ivb-1,x         ; previous end (unsigned, <= 31)
        clc
        adc #(GAP+1)
        cmp *lr_a
        bcc 1$                  ; a > prev_end + GAP + 1 -> new interval
        lda *lr_a
        cmp *lr_iva-1,x
        bcs 2$
        sta *lr_iva-1,x
2$:     lda *lr_b
        cmp *lr_ivb-1,x
        bcc 3$
        sta *lr_ivb-1,x
3$:     rts
1$:     lda *lr_a
        sta *lr_iva,x
        lda *lr_b
        sta *lr_ivb,x
        inc *lr_ivn
        rts

bank_a:                         ; switch PRG bank A (mapper 30, bus-conflict safe)
        sta *__current_bank
        tax
        sta .identity,x
        rts

_live_road::
_lr_start::
        lda #0
        sta *_sb_buf_ready      ; lock: the NMI must not drain a half-built list
        sta *lr_pos
        sta _lr_cost
        sta _lr_cost+1
        sta _lr_deferred
        sta _lr_miss
        sta _lr_rows
        sta lr_nsp
        lda #13
        sta lr_i
        lda #0xFF
        sta lr_newfirst
        lda _lr_first
        sta *lr_t
row_loop:
        ; ---------------- key: p of the row's 4 consecutive pairs + marking key; compare with last frame's
        lda *lr_t
        asl a
        asl a
        tax
        ldy _row_pairs,x        ; first pair of the row (pairs are consecutive)
        lda *lr_t
        asl a
        asl a
        asl a
        asl a
        ora _phase
        tax
        lda _mark_key,x
        sta *lr_k+4
        lda *lr_t
        asl a
        asl a
        adc *lr_t               ; 5t (C = 0)
        tax
        lda _pk,y
        sta *lr_k
        lda _pk+1,y
        sta *lr_k+1
        lda _pk+2,y
        sta *lr_k+2
        lda _pk+3,y
        sta *lr_k+3
        cmp _lastkey+3,x
        bne lookup
        lda *lr_k
        cmp _lastkey,x
        bne lookup
        lda *lr_k+1
        cmp _lastkey+1,x
        bne lookup
        lda *lr_k+2
        cmp _lastkey+2,x
        bne lookup
        lda *lr_k+4
        cmp _lastkey+4,x
        bne lookup
        jmp have_tgt
lookup:
_lr_lk::
        lda *lr_k               ; remember the key (x = 5t)
        sta _lastkey,x
        lda *lr_k+1
        sta _lastkey+1,x
        lda *lr_k+2
        sta _lastkey+2,x
        lda *lr_k+3
        sta _lastkey+3,x
        lda *lr_k+4
        sta _lastkey+4,x
        ; bank of this row (only when it changes)
        ldx *lr_t
        lda _rd_bank,x
        cmp *__current_bank
        beq 2$
        jsr bank_a
2$:
        ; d = k1 - p_lo, must be < p_n; slice i = (d << msh) | m
        ldx *lr_t
        lda *lr_k
        sec
        sbc _rd_plo,x
        cmp _rd_pn,x
        bcc 3$
        jmp miss
3$:     ldy #0
        sty *lr_q+1
        ldy _rd_msh,x
        beq 31$
        asl a                   ; msh = 4: d << 4 (16 bit)
        rol *lr_q+1
        asl a
        rol *lr_q+1
        asl a
        rol *lr_q+1
        asl a
        rol *lr_q+1
        ora *lr_k+4
31$:    ; lr_p = idx + 2i
        asl a
        rol *lr_q+1
        sta *lr_q
        txa
        asl a
        tax
        lda _rd_idx,x
        clc
        adc *lr_q
        sta *lr_p
        lda _rd_idx+1,x
        adc *lr_q+1
        sta *lr_p+1
        ; n = idx[d+1] - idx[d] (bytes); lr_q = ent + idx[d]
        ldy #2
        lda [lr_p],y
        ldy #0
        sec
        sbc [lr_p],y
        sta *lr_n
        beq miss
        lda _rd_ent,x
        clc
        adc [lr_p],y
        sta *lr_q
        iny
        lda _rd_ent+1,x
        adc [lr_p],y
        sta *lr_q+1
scan:   ldy #0
        lda [lr_q],y
        cmp *lr_k+1
        bne 5$
        iny
        lda [lr_q],y
        cmp *lr_k+2
        bne 5$
        iny
        lda [lr_q],y
        cmp *lr_k+3
        bne 5$
        iny
        lda [lr_q],y            ; pattern id
        ldx *lr_t
        sta _tgt,x
        jmp have_tgt
5$:     lda *lr_q               ; next entry (4 bytes: k2 k3 k4 pattern)
        clc
        adc #4
        sta *lr_q
        bcc 6$
        inc *lr_q+1
6$:     lda *lr_n
        sec
        sbc #4
        sta *lr_n
        bne scan
miss:   inc _lr_miss
        ldx *lr_t
        lda _cur,x
        sta _tgt,x
have_tgt:
_lr_ht::
        ldx *lr_t
        lda _tgt,x
        cmp _cur,x
        bne spans
        jmp next_row
        ; ---------------- spans
spans:
_lr_sp::
        lda _lr_maxrows         ; CPU guard: limit the changed rows per frame
        beq 36$
        lda lr_nsp
        cmp _lr_maxrows
        bcc 36$
        jmp defer_row
36$:    inc lr_nsp
        ldx *lr_t
        lda _rd_bank,x          ; (a deferred row reaches here without a lookup)
        cmp *__current_bank
        beq 9$
        jsr bank_a
9$:     lda *lr_t
        asl a
        tax                     ; x = 2t
        ; record = pat + offset; offsets split in lo (rd_ptab) / hi (rd_ptabh) tables indexed by pattern id
        lda _rd_ptab,x
        sta *lr_p
        lda _rd_ptab+1,x
        sta *lr_p+1
        lda _rd_ptabh,x
        sta *lr_q
        lda _rd_ptabh+1,x
        sta *lr_q+1
        lda _rd_pat,x
        sta *lr_c
        lda _rd_pat+1,x
        sta *lr_n
        ldx *lr_t
        ldy _tgt,x
        lda [lr_p],y
        clc
        adc *lr_c
        sta *lr_new
        lda [lr_q],y
        adc *lr_n
        sta *lr_new+1
        ldy _cur,x              ; old record ($FF = nothing on screen yet)
        cpy #0xFF
        bne 7$
        lda #<empty_rec
        sta *lr_old
        lda #>empty_rec
        sta *lr_old+1
        jmp 8$
7$:     lda [lr_p],y
        clc
        adc *lr_c
        sta *lr_old
        lda [lr_q],y
        adc *lr_n
        sta *lr_old+1
8$:     ; L, R of the new pattern; seg pointer = new + 11 - L
        ldy #0
        lda [lr_new],y
        sta *lr_L
        iny
        lda [lr_new],y
        sta *lr_R
        lda *lr_new
        clc
        adc #11
        sta *lr_seg
        lda *lr_new+1
        adc #0
        sta *lr_seg+1
        lda *lr_seg
        sec
        sbc *lr_L
        sta *lr_seg
        lda *lr_seg+1
        sbc #0
        sta *lr_seg+1
        ; intervals: left boundary move, slots 0..2 (record offsets 2, 5, 8), right boundary move
        lda #0
        sta *lr_ivn
        ldy #0
        lda [lr_old],y          ; old L
        cmp *lr_L
        beq 40$
        bcc 41$                 ; old L < new L
        sta *lr_b               ; old L > new L: [new L, old L]
        lda *lr_L
        sta *lr_a
        jmp 42$
41$:    sta *lr_a               ; [old L, new L]
        lda *lr_L
        sta *lr_b
42$:    lda *lr_b               ; clip to column 31 (an empty pattern has L = 32)
        cmp #32
        bcc 43$
        lda #31
        sta *lr_b
43$:    jsr push_iv
40$:    lda #2
        sta *lr_s
slot:   ldy *lr_s
        ; same span and check byte -> unchanged slot
        lda [lr_old],y
        cmp [lr_new],y
        bne 10$
        iny
        lda [lr_old],y
        cmp [lr_new],y
        bne 10$
        iny
        lda [lr_old],y
        cmp [lr_new],y
        bne 10$
        jmp slot_next
10$:    ; a = min of the valid starts, b = max of the valid ends (valid: start <= end)
        lda #0xFF
        sta *lr_a
        lda #0
        sta *lr_b
        ldx #0                  ; x = number of valid slots seen
        ldy *lr_s
        iny
        lda [lr_old],y          ; old end
        dey
        cmp [lr_old],y          ; end >= start ?
        bcc 11$
        lda [lr_old],y
        sta *lr_a
        iny
        lda [lr_old],y
        sta *lr_b
        inx
11$:    ldy *lr_s
        iny
        lda [lr_new],y
        dey
        cmp [lr_new],y
        bcc 13$
        lda [lr_new],y
        cmp *lr_a
        bcs 12$
        sta *lr_a
12$:    iny
        lda [lr_new],y
        cmp *lr_b
        bcc 14$
        sta *lr_b
14$:    inx
13$:    cpx #0
        beq slot_next
        jsr push_iv
slot_next:
        lda *lr_s
        clc
        adc #3
        sta *lr_s
        cmp #11
        beq 18$
        jmp slot
18$:    ; right boundary move: [min(old R, new R), max(...)]
        ldy #1
        lda [lr_old],y
        cmp *lr_R
        beq 44$
        bcc 45$
        sta *lr_b
        lda *lr_R
        sta *lr_a
        jmp 46$
45$:    sta *lr_a
        lda *lr_R
        sta *lr_b
46$:    jsr push_iv
44$:    ; ---------------- emit the stripes; the NMI cost (30 per stripe + 8 per byte) is added per stripe,
        ; and a row that takes the total over _lr_cap is rolled back (deferred to the next frame)
_lr_em::
        lda *lr_pos
        sta *lr_rc              ; buffer position at the row start (rollback)
        lda _lr_cost
        sta *lr_rc+1            ; cost lo at the row start
        lda _lr_cost+1
        sta *lr_s               ; cost hi at the row start (slot index no longer needed)
        ldx #0
emit_iv:
        cpx *lr_ivn
        bne 22$
        jmp emit_done
22$:    stx *lr_c                ; interval index (reuse lr_c as a temp below: saved here)
        lda *lr_iva,x
        sta *lr_a
        lda *lr_ivb,x
        sta *lr_b
        ldy *lr_pos
        ; jump byte = 1 + 4 * (32 - len) = 1 + 4*(31 - (b - a))
        lda *lr_b
        sec
        sbc *lr_a
        eor #0xFF
        clc
        adc #32                 ; 31 - (b - a)
        asl a
        asl a
        ora #1
        sta BUF,y
        iny
        ; address = $2000 + 32*(ROW0 + t) + a
        lda *lr_t
        clc
        adc #ROW0
        sta *lr_q               ; nametable row
        lsr a
        lsr a
        lsr a
        ora #0x20
        sta BUF,y               ; hi = $20 | (row >> 3)
        iny
        lda *lr_q
        asl a
        asl a
        asl a
        asl a
        asl a
        ora *lr_a
        sta BUF,y               ; lo = (row << 5) | a
        iny
        ; cost += 30 + 8 * len = 38 + 8 * (b - a)
        lda *lr_b
        sec
        sbc *lr_a
        asl a
        asl a
        asl a                   ; <= 248, C = 0
        adc _lr_cost
        sta _lr_cost
        bcc 33$
        inc _lr_cost+1
33$:    lda _lr_cost
        clc
        adc #38
        sta _lr_cost
        bcc 34$
        inc _lr_cost+1
34$:
        ; bytes: column a..b = ground [a, L-1], pattern [max(a,L), min(b,R)], ground [R+1, b]
        tya
        tax                     ; x = buffer position
        ldy *lr_a               ; y = column
        lda #GROUND
23$:    cpy *lr_L               ; ground left of the road
        bcs 24$
        sta BUF,x
        inx
        cpy *lr_b
        beq 26$
        iny
        jmp 23$
24$:    lda *lr_R               ; pattern bytes up to min(b, R)
        cmp *lr_b
        bcc 27$
        lda *lr_b
27$:    sta *lr_n               ; last pattern column
        cpy *lr_n
        beq 28$
        bcs 29$                 ; a > R: only ground right of the road
28$:    lda [lr_seg],y
        sta BUF,x
        inx
        cpy *lr_n
        beq 30$
        iny
        jmp 28$
30$:    cpy *lr_b
        beq 26$
        iny
29$:    lda #GROUND             ; ground right of the road
32$:    sta BUF,x
        inx
        cpy *lr_b
        beq 26$
        iny
        jmp 32$
26$:    stx *lr_pos
        ldx *lr_c
        inx
        jmp emit_iv
emit_done:
        lda _lr_cap             ; cost <= cap ?
        cmp _lr_cost
        lda _lr_cap+1
        sbc _lr_cost+1
        bcs ok_row
        lda *lr_rc              ; no: roll the row back, it stays for the next frame
        sta *lr_pos
        lda *lr_rc+1
        sta _lr_cost
        lda *lr_s
        sta _lr_cost+1
defer_row:
        inc _lr_deferred
        lda lr_newfirst
        bpl 37$
        lda *lr_t
        sta lr_newfirst
37$:    jmp next_row
ok_row: inc _lr_rows
        ldx *lr_t
        lda _tgt,x
        sta _cur,x
next_row:
_lr_nx::
        inc *lr_t
        lda *lr_t
        cmp #13
        bne 38$
        lda #0
        sta *lr_t
38$:    dec lr_i
        beq 27$
        jmp row_loop
27$:    lda lr_newfirst         ; next frame starts at the first deferred row
        bpl 39$
        lda #0
39$:    sta _lr_first
        ; terminate the list
        ldy *lr_pos
        lda #0
        sta BUF,y
        sty _lr_bytes
        cpy #0
        beq _lr_end
        lda #0x80
        sta *_sb_buf_ready
_lr_end::
        rts
