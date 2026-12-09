;
; pump.s - Stage 5 step 5, part 2: the gas station pump (faithful), PRG bank 5 (area _CODE_5) + the _FIXHI trampoline.
; Spec: docs/STAGE5_PUMP_PORT.md. Model: tools/atari_pump_model.py (checked against the Altirra traces); host check
; of this asm against the model: tools/host_pump.py (tests/host_pump.ps1).
;
; Atari routines carried over line by line (docs/atari_disasm_a000_bfff.txt, same 6502):
;   pump_fill  $A98E-$A9C1 (mode 0): at the pump ($20 bit6), every 8 frames: blown engine ($19 bit7) -> $19 >>= 1 and
;              the beep $FF; beep ($03 & $7F) == 0 -> beep 1, fuel +1; fuel >= $29 -> $20 = ($20 & $BF) | $20, $19 = 0.
;   beep count $BDCD-$BDD6 (mode 0, VBI part): DEC $03 while $03 & $7F != 0. The beep SOUND is not here (Stage 7).
;   pump_entry $B3CA-$B40E (mode 1, the roadside placement's exits): the station test and the entry.
;
; Calls: road_live.s _rd_frame. Mode 0 after _ds_every (the Atari order: dead check, fuel burn, then the fill);
; called only when $20 bit6 is set or $03 & $7F != 0 (the caller's early-out). Mode 1 after _rs_place_call on the
; placement frames with $5D = 0 (the Atari's B282 skips the placement and the entry on tune frames).
;
; Trampoline (_FIXHI, as _map_call): A = mode -> _pump_mode; bank 5 mapped; _pump_run; bank 0 restored. X and Y kept.
;
        .module pump

        .globl  _pump_call, _pump_run, _pump_beep
        .globl  __current_bank, .identity
        .globl  g_02, g_17, g_19, g_1A, g_1B, g_1F, g_20, g_21, g_23, g_25, g_26, g_2E, g_3F, g_5C, g_5D, g_5F
        .globl  g_69

PUMP_BANK = 5

        .area   _BSS
_pump_mode::    .ds 1                   ; trampoline mode: 0 = beep count + fill, 1 = pump_entry (placement exit)
_pump_beep::    .ds 1                   ; Atari $03 beep_timer: counted down by the VBI; the repair and the fill use it.
                                        ; No sound here (Stage 7): the pump's timing only.

; =====================================================================================================
; trampoline (fixed bank, _FIXHI). Bank switch as _map_call (map.s) and _rs_place_call (roadside.s).
        .area   _FIXHI

_pump_call::
        sta     _pump_mode
        txa
        pha
        tya
        pha
        lda     #PUMP_BANK
        sta     *__current_bank
        tax                             ; bus-conflict-free switch (as map.s / roadside.s)
        sta     .identity,x
        jsr     _pump_run
        lda     #0x00
        sta     *__current_bank
        tax
        sta     .identity,x             ; restore bank 0
        pla
        tay
        pla
        tax
        rts

; =====================================================================================================
        .area   _CODE_5

_pump_run::
        lda     _pump_mode
        bne     pr_1
        jmp     pump_tick
pr_1:   jmp     pump_entry

; ---- mode 0: the VBI beep count (Atari $BDCD: DEC $03 while $03 & $7F != 0), then pump_fill ($A992-$A9C1).
; The count comes first in the frame, as the VBI does on the Atari; the fill is the logic part (after the dead check).
pump_tick:
        lda     _pump_beep              ; BDCD LDA beep_timer / AND #$7F / BEQ
        and     #0x7F
        beq     pt_1
        dec     _pump_beep              ; BDD4 DEC beep_timer
pt_1:     bit     g_20                    ; A98E BIT $20 / A990 BVC: fill only at the pump ($20 bit6)
        bvc     pt_9
        lda     g_02                    ; A992 LDA frame_ctr / AND #$07 / BNE: every 8 frames
        and     #0x07
        bne     pt_9
        bit     g_19                    ; A998 BIT overrev / A99A BPL: engine blown -> repair
        bpl     pt_2
        clc                             ; A99C CLC / A99D ROR overrev (C = 0): $19 >>= 1
        ror     g_19
        lda     #0xFF                   ; A99F/A9A1 beep $FF
        sta     _pump_beep
pt_2:     lda     _pump_beep              ; A9A3 LDA beep / AND #$7F / BNE: beep still running
        and     #0x7F
        bne     pt_9
        lda     #0x01                   ; A9A9/A9AB beep 1
        sta     _pump_beep
        inc     g_23                    ; A9AD INC fuel
        lda     g_23                    ; A9B1 CMP #$29 / BCC: the Atari stops at $29 (not $2A)
        cmp     #0x29
        bcc     pt_9
        lda     g_20                    ; A9B5-A9BB AND #$BF / ORA #$20: bit6 off, bit5 on (the fill end)
        and     #0xBF
        ora     #0x20
        sta     g_20
        lda     #0x00                   ; A9BD-A9BF overrev = 0
        sta     g_19
pt_9:     rts

; ---- mode 1: pump_entry $B3CA-$B40E (the placement exits $B332 / $B346 / $B3A4 and the fall-through all reach it)
pump_entry:
        lda     g_69                    ; B3CA-B3CC skid
        bne     pe_9
        lda     g_20                    ; B3CE-B3D2 $20 bit5 (filled here): no entry
        and     #0x20
        bne     pe_9
        lda     g_21                    ; B3D4-B3D8 roadside_obj = 2 (a station)
        cmp     #0x02
        bne     pe_9
        lda     g_2E                    ; B3DA-B3DC obj_approach = 0
        bne     pe_9
        lda     g_5F                    ; B3DE-B3E2 speed < $15
        cmp     #0x15
        bcs     pe_9
        bit     g_25                    ; B3E4-B3E6 off the road edge: $25 bit7
        bpl     pe_9
        lda     g_3F                    ; B3E8 JSR sub_8463: A = |$3F - $26| (one's complement when borrowed), C = no borrow
        sec
        sbc     g_26
        bcs     pe_1
        eor     #0xFF
pe_1:     bit     *0x7B                    ; B3EB BIT $7B: N = bit7 (the side); C is not touched by BIT or EOR
        bmi     pe_2
        bcs     pe_9                      ; B3EF side clear: needs C clear (car left of the station)
        bcc     pe_3
pe_2:     bcc     pe_9                      ; B3F3 side set: needs C set
pe_3:     cmp     #0x49                   ; B3F5-B3F7 A < $49
        bcs     pe_9
        lda     #0x00                   ; B3F9-B3FD gear = 0, speed = 0
        sta     g_1F
        sta     g_5F
        sta     g_1B                    ; B3FF car_state = 0 (push state off)
        sta     g_1A                    ; B401 gas_sign_tbd = 0 (the $1A reset)
        lda     g_20                    ; B403-B407 $20 |= $40 (at the pump)
        ora     #0x40
        sta     g_20
        lda     g_17                    ; B409-B40D radar: $17 &= 1 (bit7 radar on, bit6 police car off)
        and     #0x01
        sta     g_17
pe_9:     rts

