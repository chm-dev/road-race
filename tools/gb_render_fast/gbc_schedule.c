#ifdef RF_GBC_ONLY
/* ---- GBC-only worst-case-safe palette/band schedule (SM83 asm, bank 14) ----
 *
 * The old plan's event format is replaced by the renderer's packed page-3 records:
 *   EV[row] = byte offset in page 3 (0 = none, >= 0x20); per-line records are packed at
 *   fixed addresses so the schedule never moves records:
 *     0x20/0x24/0x28/0x2C  single colour records  [00, BCPS 0x88+2*c, lo, hi]
 *     0x30                 full palette1 record   [04, 01, 4 words]
 *     0x40+12*xb +0        old band record        [01, 01, word x2]  (0x01)
 *     0x40+12*xb +6        single-colour 1 record [00, 8A, lo, hi]
 *     0x40+12*xb +10       single-colour 2 record [00, 8C, lo, hi]
 *     0xF0                 window-off record      [83]
 *   VBlank records 0/1 stay bytes 0x00/0x10 (full palettes, type 0x00, palette 0/1) and are
 *   rewritten every build.  Constant record header bytes and the SCX-padding row list count
 *   (bank offset 0x90) are initialised once in rf_init_bank.
 *
 * Timing policy (renderer's worst-case model, see main.c/gbc_timing_check):
 *   per-line 0x00 single-colour and 0x83 window-off: 142u + 22u latency <= 167u worst deadline
 *   per-line 0x01 band (202u) / 0x04 full palette (234u): only on deadline lines with S=0.
 * The schedule therefore uses 0x01/0x04 only when every deadline line can have no sprite:
 * the OBJ layer is disabled (LCDC.1=0; test mode / pixel tests) or no OAM entry in all 40
 * slots has Y in 1..126 (a sprite covers at least one line <= 110; X is deliberately not
 * tested, so this is conservative).  Otherwise bands are split into the two safe single
 * colour records and palette colours switch one at a time with safe 0x00 records.  There is
 * no cloud/traffic slot allowance and no unsafe fallback.
 *
 * Visual consequences while sprites are enabled: band colour 2 switches at the band start
 * row and colour 1 switches at the nearest free EV row after it (scrolling the band colour
 * 1 boundary by a few scanlines; colour 1 pixels are the sparse band pixels).  With no
 * sprites (OBJ off / empty OAM) the old exact 0x01/0x04 timing records are used, so the
 * sprite-less reference screens and all test-mode pixel screens are unchanged.
 *
 * Palette: VBlank record 1 starts with the horizon colour for colours used by a palette1
 * horizon row and the road target for colours never used there.  With no sprites, one 0x04
 * at rf switches all four (row rf is after every palette1 horizon row).  With sprites, each
 * needed colour gets a 0x00 after its last horizon use if a free row up to rf exists (else
 * one or more rows earlier; documented rare horizon-colour shift).  No cloud allowance.
 */
uint8_t gb_rf_s_lc[4];
uint8_t gb_rf_s_tgt[4];
uint8_t gb_rf_s_init[4];
uint8_t gb_rf_s_bw[14];
uint8_t gb_rf_s_need;
uint8_t gb_rf_s_clean;
uint8_t gb_rf_s_bhi;
uint8_t gb_rf_s_evhi;
uint8_t gb_rf_s_n;
uint8_t gb_rf_s_c;
uint8_t gb_rf_s_row;
uint8_t gb_rf_s_base;
uint8_t gb_rf_s_lcval;

void rf_gbc_new_schedule(void)
{
    __asm
        ; ---- bank page bases, clear the previous EV rows from the per-bank list ----
        ld      a,(_rf_bk_g + 1)
        ld      (_gb_rf_s_bhi),a
        add     a,#2
        ld      (_gb_rf_s_evhi),a

        ld      a,(_gb_rf_s_bhi)
        ld      h,a
        ld      l,#0x90
        ld      b,(hl)                  ; previous row-list count
        xor     a
        ld      (hl),a                  ; count = 0 for this build
        ld      c,#0x91                 ; row-list pointer (bank+0x91..)
        ld      a,b
        or      a,a
        jp      z,rfsch_clr_done
rfsch_clr_loop:
        ld      a,(_gb_rf_s_bhi)
        ld      h,a
        ld      l,c
        ld      a,(hl)
        inc     c
        ld      l,a
        ld      a,(_gb_rf_s_evhi)
        ld      h,a
        xor     a
        ld      (hl),a                  ; EV[row] = 0
        dec     b
        jp      nz,rfsch_clr_loop
rfsch_clr_done:
        xor     a
        ld      (_gb_rf_s_n),a

        ; ---- global sprite-free test: OBJ disabled, or no OAM Y in 1..126 ----
        ldh     a,(0xFF40)
        and     #0x02
        jp      z,rfsch_clean_yes
        ld      hl,#_g_spr_oam
        ld      b,#40
rfsch_oam_loop:
        ld      a,(hl)
        or      a,a
        jp      z,rfsch_oam_next
        cp      #127
        jp      c,rfsch_clean_no
rfsch_oam_next:
        inc     hl
        inc     hl
        inc     hl
        inc     hl
        dec     b
        jp      nz,rfsch_oam_loop
rfsch_clean_yes:
        ld      a,#1
        jp      rfsch_clean_store
rfsch_clean_no:
        xor     a
rfsch_clean_store:
        ld      (_gb_rf_s_clean),a

        ; ---- last palette-1 horizon row per colour (source rows 236..239) ----
        ld      a,#0xFF
        ld      (_gb_rf_s_lc + 0),a
        ld      (_gb_rf_s_lc + 1),a
        ld      (_gb_rf_s_lc + 2),a
        ld      (_gb_rf_s_lc + 3),a

        ld      a,(_rf_bk_g + 1)
        add     a,#1
        ld      d,a
        ld      e,#0                    ; DE = SCY page
        ld      b,#0                    ; row
        ld      a,(_gb_rf_rf)
        ld      c,a                     ; rf limit
rfsch_lc_loop:
        ld      a,(de)
        inc     de
        add     a,b
        sub     #236
        cp      #4
        jp      nc,rfsch_lc_next
        push    de
        ld      e,a
        ld      a,(_gb_rf_set)
        add     a,a
        add     a,a
        add     a,e
        ld      e,a
        ld      d,#0
        ld      hl,#_rf_hz_mask
        add     hl,de
        ld      a,(hl)
        pop     de
        ld      hl,#_gb_rf_s_lc
        rrca
        jp      nc,rfsch_lc0
        ld      (hl),b
rfsch_lc0:
        inc     hl
        rrca
        jp      nc,rfsch_lc1
        ld      (hl),b
rfsch_lc1:
        inc     hl
        rrca
        jp      nc,rfsch_lc2
        ld      (hl),b
rfsch_lc2:
        inc     hl
        rrca
        jp      nc,rfsch_lc3
        ld      (hl),b
rfsch_lc3:
rfsch_lc_next:
        inc     b
        ld      a,b
        cp      c
        jp      c,rfsch_lc_loop

        ; ---- palette-1 road target at rf (active band folded in) ----
        ld      a,(_gb_rf_ground)
        ld      (_gb_rf_s_tgt + 0),a
        ld      a,(_gb_rf_hz + 1)
        ld      (_gb_rf_s_tgt + 1),a
        ld      a,(_gb_rf_hz + 2)
        ld      (_gb_rf_s_tgt + 2),a
        ld      a,(_gb_rf_road)
        ld      (_gb_rf_s_tgt + 3),a
        ld      a,(_gb_rf_rf)
        ld      b,a
        ld      hl,#_gb_rf_starts
        ld      c,#0
rfsch_act_loop:
        ld      a,b
        cp      (hl)
        jp      c,rfsch_act_next
        ld      a,c
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_rf_bands
        add     hl,de
        ld      a,(hl)
        ld      (_gb_rf_s_tgt + 1),a
        ld      (_gb_rf_s_tgt + 2),a
        jp      rfsch_act_done
rfsch_act_next:
        inc     hl
        inc     c
        ld      a,c
        cp      #7
        jp      nz,rfsch_act_loop
rfsch_act_done:

        ; ---- VBlank record-1 initial colours and needed-colour mask ----
        xor     a
        ld      (_gb_rf_s_need),a

        ld      a,(_gb_rf_s_lc + 0)
        cp      #0xFF
        jp      z,rfsch_nh0
        ld      a,(_gb_rf_hz + 0)
        ld      (_gb_rf_s_init + 0),a
        srl     a
        ld      b,a
        ld      a,(_gb_rf_s_tgt + 0)
        srl     a
        cp      b
        jp      z,rfsch_nd0
        ld      a,(_gb_rf_s_need)
        or      #0x01
        ld      (_gb_rf_s_need),a
        jp      rfsch_nd0
rfsch_nh0:
        ld      a,(_gb_rf_s_tgt + 0)
        ld      (_gb_rf_s_init + 0),a
rfsch_nd0:

        ld      a,(_gb_rf_s_lc + 1)
        cp      #0xFF
        jp      z,rfsch_nh1
        ld      a,(_gb_rf_hz + 1)
        ld      (_gb_rf_s_init + 1),a
        srl     a
        ld      b,a
        ld      a,(_gb_rf_s_tgt + 1)
        srl     a
        cp      b
        jp      z,rfsch_nd1
        ld      a,(_gb_rf_s_need)
        or      #0x02
        ld      (_gb_rf_s_need),a
        jp      rfsch_nd1
rfsch_nh1:
        ld      a,(_gb_rf_s_tgt + 1)
        ld      (_gb_rf_s_init + 1),a
rfsch_nd1:

        ld      a,(_gb_rf_s_lc + 2)
        cp      #0xFF
        jp      z,rfsch_nh2
        ld      a,(_gb_rf_hz + 2)
        ld      (_gb_rf_s_init + 2),a
        srl     a
        ld      b,a
        ld      a,(_gb_rf_s_tgt + 2)
        srl     a
        cp      b
        jp      z,rfsch_nd2
        ld      a,(_gb_rf_s_need)
        or      #0x04
        ld      (_gb_rf_s_need),a
        jp      rfsch_nd2
rfsch_nh2:
        ld      a,(_gb_rf_s_tgt + 2)
        ld      (_gb_rf_s_init + 2),a
rfsch_nd2:

        ld      a,(_gb_rf_s_lc + 3)
        cp      #0xFF
        jp      z,rfsch_nh3
        ld      a,(_gb_rf_hz + 3)
        ld      (_gb_rf_s_init + 3),a
        srl     a
        ld      b,a
        ld      a,(_gb_rf_s_tgt + 3)
        srl     a
        cp      b
        jp      z,rfsch_nd3
        ld      a,(_gb_rf_s_need)
        or      #0x08
        ld      (_gb_rf_s_need),a
        jp      rfsch_nd3
rfsch_nh3:
        ld      a,(_gb_rf_s_tgt + 3)
        ld      (_gb_rf_s_init + 3),a
rfsch_nd3:

        ; ---- VBlank records 0/1 word fields (headers are constant, set at bank init) ----
        ld      a,(_rf_bk_g + 1)
        add     a,#3
        ld      b,a
        ld      c,#2
        ld      a,(_gb_rf_hz + 0)
        call    rfsch_putword
        ld      a,(_gb_rf_hz + 1)
        call    rfsch_putword
        ld      a,(_gb_rf_hz + 2)
        call    rfsch_putword
        ld      a,(_gb_rf_hz + 3)
        call    rfsch_putword

        ld      a,(_rf_bk_g + 1)
        add     a,#3
        ld      b,a
        ld      c,#18
        ld      a,(_gb_rf_s_init + 0)
        call    rfsch_putword
        ld      a,(_gb_rf_s_init + 1)
        call    rfsch_putword
        ld      a,(_gb_rf_s_init + 2)
        call    rfsch_putword
        ld      a,(_gb_rf_s_init + 3)
        call    rfsch_putword

        ; ---- message window off (0x83 is safe on any line) ----
        ld      a,(_g_render_msg)
        or      a,a
        jp      z,rfsch_msg_done
        ld      a,(_gb_rf_wrow)
        ld      b,a
        ld      c,#0xF0
        call    rfsch_ev_add
rfsch_msg_done:

        ; ---- palette-1 events ----
        ld      a,(_gb_rf_s_need)
        or      a,a
        jp      z,rfsch_pal_done
        ld      a,(_gb_rf_s_clean)
        or      a,a
        jp      z,rfsch_pal_split

        ; no sprites: one full-palette switch at rf (row rf is after all palette1 horizon rows)
        ld      a,(_rf_bk_g + 1)
        add     a,#3
        ld      b,a
        ld      c,#0x32
        ld      a,(_gb_rf_s_tgt + 0)
        call    rfsch_putword
        ld      a,(_gb_rf_s_tgt + 1)
        call    rfsch_putword
        ld      a,(_gb_rf_s_tgt + 2)
        call    rfsch_putword
        ld      a,(_gb_rf_s_tgt + 3)
        call    rfsch_putword
        ld      a,(_gb_rf_rf)
        ld      b,a
        ld      c,#0x30
        call    rfsch_ev_add
        jp      rfsch_pal_done

rfsch_pal_split:
        ld      a,(_gb_rf_s_need)
        and     #0x01
        jp      z,rfsch_ps0
        xor     a
        call    rfsch_pal_color
rfsch_ps0:
        ld      a,(_gb_rf_s_need)
        and     #0x08
        jp      z,rfsch_ps3
        ld      a,#3
        call    rfsch_pal_color
rfsch_ps3:
        ld      a,(_gb_rf_s_need)
        and     #0x02
        jp      z,rfsch_ps1
        ld      a,#1
        call    rfsch_pal_color
rfsch_ps1:
        ld      a,(_gb_rf_s_need)
        and     #0x04
        jp      z,rfsch_pal_done
        ld      a,#2
        call    rfsch_pal_color
rfsch_pal_done:

        ; ---- band primary pass: old 0x01 on clean builds, safe colour-2 0x00 otherwise ----
        xor     a
        ld      (_gb_rf_s_c),a
rfsch_bp_loop:
        ld      a,(_gb_rf_s_c)
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_rf_starts
        add     hl,de
        ld      a,(hl)
        ld      (_gb_rf_s_row),a
        ld      a,(_gb_rf_s_c)
        or      a,a
        jp      z,rfsch_bp_nodup
        dec     hl
        ld      a,(_gb_rf_s_row)
        cp      (hl)
        jp      z,rfsch_bp_next
rfsch_bp_nodup:
        ld      a,(_gb_rf_s_row)
        ld      b,a
        ld      a,(_gb_rf_rf)
        cp      b
        jp      nc,rfsch_bp_next
        ld      a,b
        cp      #112
        jp      nc,rfsch_bp_next

        ; base = 0x40 + 14*xb
        ld      a,(_gb_rf_s_c)
        add     a,a
        add     a,a
        add     a,a
        ld      e,a
        ld      a,(_gb_rf_s_c)
        add     a,a
        add     a,a
        add     a,e
        ld      e,a
        ld      a,(_gb_rf_s_c)
        add     a,a
        add     a,e
        add     a,#0x40
        ld      (_gb_rf_s_base),a

        ; band word lookup -> _bw[xb]
        ld      a,(_gb_rf_s_c)
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_rf_bands
        add     hl,de
        ld      a,(hl)
        call    rfsch_word
        ld      a,(_gb_rf_s_c)
        add     a,a
        ld      l,a
        ld      h,#0
        ld      bc,#_gb_rf_s_bw
        add     hl,bc
        ld      (hl),e
        inc     hl
        ld      (hl),d

        ld      a,(_gb_rf_s_clean)
        or      a,a
        jp      z,rfsch_bp_split

        ; clean: exact two-colour record at the band start
        ld      a,(_gb_rf_s_c)
        call    rfsch_load_bw
        ld      a,(_gb_rf_s_base)
        add     a,#2
        ld      c,a
        ld      a,(_rf_bk_g + 1)
        add     a,#3
        ld      b,a
        call    rfsch_storeword
        call    rfsch_storeword
        ld      a,(_gb_rf_s_base)
        ld      c,a
        ld      a,(_gb_rf_s_row)
        ld      b,a
        call    rfsch_ev_add
        jp      rfsch_bp_next

rfsch_bp_split:
        ; safe colour-2 single record at the band start
        ld      a,(_gb_rf_s_c)
        call    rfsch_load_bw
        ld      a,(_gb_rf_s_base)
        add     a,#12
        ld      c,a
        ld      a,(_rf_bk_g + 1)
        add     a,#3
        ld      b,a
        call    rfsch_storeword
        ld      a,(_gb_rf_s_base)
        add     a,#10
        ld      c,a
        ld      a,(_gb_rf_s_row)
        ld      b,a
        call    rfsch_ev_add

rfsch_bp_next:
        ld      a,(_gb_rf_s_c)
        inc     a
        ld      (_gb_rf_s_c),a
        cp      #7
        jp      nz,rfsch_bp_loop

        ; ---- secondary pass only for sprite-enabled builds: safe colour-1 event ----
        ld      a,(_gb_rf_s_clean)
        or      a,a
        jp      nz,rfsch_bands_done
        xor     a
        ld      (_gb_rf_s_c),a
rfsch_bs_loop:
        ld      a,(_gb_rf_s_c)
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_rf_starts
        add     hl,de
        ld      a,(hl)
        ld      (_gb_rf_s_row),a
        ld      a,(_gb_rf_s_c)
        or      a,a
        jp      z,rfsch_bs_nodup
        dec     hl
        ld      a,(_gb_rf_s_row)
        cp      (hl)
        jp      z,rfsch_bs_next
rfsch_bs_nodup:
        ld      a,(_gb_rf_s_row)
        ld      b,a
        ld      a,(_gb_rf_rf)
        cp      b
        jp      nc,rfsch_bs_next
        ld      a,b
        cp      #112
        jp      nc,rfsch_bs_next

        ; nearest free EV row after the band start, else before it
        ld      a,(_gb_rf_s_row)
        inc     a
        ld      b,a
rfsch_bs_up:
        ld      a,b
        cp      #112
        jp      nc,rfsch_bs_down_start
        ld      a,(_gb_rf_s_evhi)
        ld      h,a
        ld      l,b
        ld      a,(hl)
        or      a,a
        jp      z,rfsch_bs_found
        inc     b
        jp      rfsch_bs_up
rfsch_bs_down_start:
        ld      a,(_gb_rf_s_row)
        dec     a
        ld      b,a
rfsch_bs_down:
        ld      a,(_gb_rf_s_evhi)
        ld      h,a
        ld      l,b
        ld      a,(hl)
        or      a,a
        jp      z,rfsch_bs_found
        ld      a,b
        or      a,a
        jp      z,rfsch_bs_none
        dec     b
        jp      rfsch_bs_down

rfsch_bs_found:
        ld      a,b
        ld      (_gb_rf_s_row),a
        ld      a,(_gb_rf_s_c)
        add     a,a
        add     a,a
        add     a,a
        ld      e,a
        ld      a,(_gb_rf_s_c)
        add     a,a
        add     a,a
        add     a,e
        ld      e,a
        ld      a,(_gb_rf_s_c)
        add     a,a
        add     a,e
        add     a,#0x40
        ld      (_gb_rf_s_base),a
        ld      a,(_gb_rf_s_c)
        call    rfsch_load_bw
        ld      a,(_gb_rf_s_base)
        add     a,#8
        ld      c,a
        ld      a,(_rf_bk_g + 1)
        add     a,#3
        ld      b,a
        call    rfsch_storeword
        ld      a,(_gb_rf_s_base)
        add     a,#6
        ld      c,a
        ld      a,(_gb_rf_s_row)
        ld      b,a
        call    rfsch_ev_add
        jp      rfsch_bs_next
rfsch_bs_none:
rfsch_bs_next:
        ld      a,(_gb_rf_s_c)
        inc     a
        ld      (_gb_rf_s_c),a
        cp      #7
        jp      nz,rfsch_bs_loop
rfsch_bands_done:

        ; ---- publish the new row-list count ----
        ld      a,(_gb_rf_s_bhi)
        ld      h,a
        ld      l,#0x90
        ld      a,(_gb_rf_s_n)
        ld      (hl),a
        ret

        ; ================= local helpers =================
rfsch_word:
        and     #0xFE
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_r_atari555
        add     hl,de
        ld      e,(hl)
        inc     hl
        ld      d,(hl)
        ret

rfsch_putword:
        and     #0xFE
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_r_atari555
        add     hl,de
        ld      a,(hl+)
        ld      (bc),a
        inc     bc
        ld      a,(hl)
        ld      (bc),a
        inc     bc
        ret

rfsch_storeword:
        ld      a,e
        ld      (bc),a
        inc     bc
        ld      a,d
        ld      (bc),a
        inc     bc
        ret

rfsch_ev_add:
        ld      a,(_gb_rf_s_evhi)
        ld      h,a
        ld      l,b
        ld      a,c
        ld      (hl),a
        ld      a,(_gb_rf_s_n)
        ld      e,a
        ld      a,(_gb_rf_s_bhi)
        ld      h,a
        ld      a,#0x91
        add     a,e
        ld      l,a
        ld      (hl),b
        ld      a,(_gb_rf_s_n)
        inc     a
        ld      (_gb_rf_s_n),a
        ret

rfsch_load_bw:
        add     a,a
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_rf_s_bw
        add     hl,de
        ld      e,(hl)
        inc     hl
        ld      d,(hl)
        ret

rfsch_pal_color:
        ld      (_gb_rf_s_c),a
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_rf_s_lc
        add     hl,de
        ld      a,(hl)
        ld      (_gb_rf_s_lcval),a

        ld      a,(_gb_rf_rf)
        ld      b,a
        ld      a,(_gb_rf_s_lcval)
        inc     a
        ld      c,a
rfsch_pc_late:
        ld      a,b
        cp      c
        jp      c,rfsch_pc_early_start
        ld      a,(_gb_rf_s_evhi)
        ld      h,a
        ld      l,b
        ld      a,(hl)
        or      a,a
        jp      z,rfsch_pc_found
        dec     b
        jp      rfsch_pc_late
rfsch_pc_early_start:
        ld      a,(_gb_rf_s_lcval)
        ld      b,a
rfsch_pc_early:
        ld      a,b
        cp      #3
        jp      c,rfsch_pc_fallback
        ld      a,(_gb_rf_s_evhi)
        ld      h,a
        ld      l,b
        ld      a,(hl)
        or      a,a
        jp      z,rfsch_pc_found
        dec     b
        jp      rfsch_pc_early
rfsch_pc_fallback:
        ld      b,#3
        ld      a,(_gb_rf_rf)
        ld      c,a
rfsch_pc_fb_loop:
        ld      a,(_gb_rf_s_evhi)
        ld      h,a
        ld      l,b
        ld      a,(hl)
        or      a,a
        jp      z,rfsch_pc_found
        inc     b
        ld      a,c
        cp      b
        jp      nc,rfsch_pc_fb_loop
        ld      b,c
rfsch_pc_found:
        ld      a,b
        ld      (_gb_rf_s_row),a
        ld      a,(_gb_rf_s_c)
        add     a,a
        add     a,a
        add     a,#0x22
        ld      c,a
        ld      a,(_rf_bk_g + 1)
        add     a,#3
        ld      b,a
        ld      a,(_gb_rf_s_c)
        ld      e,a
        ld      d,#0
        ld      hl,#_gb_rf_s_tgt
        add     hl,de
        ld      a,(hl)
        call    rfsch_putword
        ld      a,(_gb_rf_s_c)
        add     a,a
        add     a,a
        add     a,#0x20
        ld      c,a
        ld      a,(_gb_rf_s_row)
        ld      b,a
        call    rfsch_ev_add
        ret
    __endasm;
}
#endif
