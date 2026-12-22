"""Emit the GBC-only packed-record event scheduler (SM83 asm in bank 14).

Policy (lead/renderer, 17:03): 0x01 band records and 0x04 full-palette records are used
only when every deadline line is sprite-free; otherwise bands are split into two 0x00
single-colour records and palette colours switch one at a time with 0x00 records.
To stay cheap the scheduler uses the conservative global sprite-free test: OBJ disabled
in LCDC, or no OAM entry in all 40 slots with Y in 1..126 (X is deliberately not tested,
so this can only over-approximate sprite coverage).

Packed page-3 record layout (fixed, no record moves between builds):
  0x20/0x24/0x28/0x2C  single-colour palette records [00, BCPS 0x88+2c, lo, hi]
  0x30                 full-palette record             [04, 01, 4 words]
  0x40+14*xb +0        band colours 1&2 record         [01, 01, words x2]
  0x40+14*xb +6        single-colour 1 record          [00, 8A, lo, hi]
  0x40+14*xb +10       single-colour 2 record          [00, 8C, lo, hi]
  0xF0                 window-off record               [83]
VBlank records 0/1 stay at 0x00/0x10 (palettes 0/1, full palette type 0x00).  Constant
header bytes, the window-off byte and the per-bank EV row-list count (SCX padding byte
0x90) are initialised once in rf_init_bank.  Each build rewrites only word bytes, EV
bytes and the row list.
"""
from __future__ import annotations
import os


def emit(L):
    o = []

    def new():
        return L()

    def label(v):
        o.append(v + ":")

    def e(*ls):
        for ln in ls:
            o.append("    " + ln)

    _stop = int(os.environ.get("GB_SCHED_STOP", "0"))

    def maybe_stop(n):
        if _stop == n:
            e("ret")

    def lookup(sym):
        e(f"ld a,({sym})", "and a,#0xFE", "ld l,a", "ld h,#0",
          "ld de,#_gb_r_atari555", "add hl,de", "ld e,(hl)", "inc hl", "ld d,(hl)")

    def write_word(off, off2=None):
        e("ld h,b", "inc h", "inc h", "inc h", f"ld l,#0x{off:02X}",
          "ld (hl),e", "inc hl", "ld (hl),d")
        if off2 is not None:
            e(f"ld l,#0x{off2:02X}", "ld (hl),e", "inc hl", "ld (hl),d")

    def ev_append(off):
        # A = row on entry; B = bank high, C = row-list pointer
        e("ld l,a", "ld h,b", "inc h", "inc h", f"ld (hl),#{off}",
          "ld a,l", "ld (bc),a", "inc bc")

    def cached_vblank(valid_off, col_off, rec_off, srcs):
        """Rewrite one 4-word VBlank palette record only when its four source
        color bytes changed; cache lives in the bank's SCX padding."""
        l_changed = new()
        l_done = new()
        e("ld h,b", f"ld l,#0x{valid_off:02X}", "ld a,(hl)", "or a,a", f"jr z,{l_changed}")
        e(f"ld l,#0x{col_off:02X}")
        for i, src in enumerate(srcs):
            e("ld a,(hl)", "ld e,a", f"ld a,({src})", "cp e", f"jr nz,{l_changed}")
            if i != 3:
                e("inc l")
        e(f"jp {l_done}")
        label(l_changed)
        for i, src in enumerate(srcs):
            lookup(src)
            write_word(rec_off + 2 * i)
        e("ld h,b", f"ld l,#0x{col_off:02X}")
        for i, src in enumerate(srcs):
            e(f"ld a,({src})", "ld (hl),a")
            if i != 3:
                e("inc l")
        e("ld h,b", f"ld l,#0x{valid_off:02X}", "ld a,#0x01", "ld (hl),a")
        label(l_done)

    def band_records(x, base):
        """Keep all three record forms of band x current; skip lookup+writes when
        the band colour and cache validity bit are unchanged (records are fixed)."""
        l_miss = new()
        l_done = new()
        bit = 1 << x
        e("ld h,b", "ld l,#0xC2", "ld a,(hl)", f"and a,#0x{bit:02X}",
          f"jr z,{l_miss}")
        e(f"ld l,#0x{0xBA + x:02X}", "ld a,(hl)", "ld e,a",
          f"ld a,(_gb_rf_bands + {x})", "cp e", f"jp z,{l_done}")
        label(l_miss)
        lookup(f"_gb_rf_bands + {x}")
        e("ld h,b", "inc h", "inc h", "inc h")
        for off in (base + 2, base + 4, base + 8, base + 12):
            e(f"ld l,#0x{off:02X}", "ld (hl),e", "inc hl", "ld (hl),d")
        e("ld h,b", f"ld l,#0x{0xBA + x:02X}",
          f"ld a,(_gb_rf_bands + {x})", "ld (hl),a")
        e("ld h,b", "ld l,#0xC2", "ld a,(hl)", f"or a,#0x{bit:02X}", "ld (hl),a")
        label(l_done)

    o.append("    ; GBC-only worst-case-safe schedule; page-3 fixed packed records")

    # ---- clear previous EV rows from the per-bank list at bank+0x90/0x91.. ----
    l_clr_done = new()
    l_clr_loop = new()
    e("ld a,(_rf_bk_g + 1)", "ld d,a", "ld h,a", "ld l,#0x90", "ld b,(hl)",
      "xor a", "ld (hl),a", "ld a,b", "or a,a", f"jr z,{l_clr_done}")
    e("ld e,#0x91", "inc h", "inc h")
    label(l_clr_loop)
    e("ld a,(de)", "inc de", "ld l,a", "xor a", "ld (hl),a", "dec b",
      f"jr nz,{l_clr_loop}")
    label(l_clr_done)
    maybe_stop(1)

    # ---- sprite-free test: OBJ disabled, or no OAM Y in 1..126 (all 40 slots) ----
    l_clean_yes = new()
    l_clean_no = new()
    l_oam_loop = new()
    l_clean_store = new()
    e("ldh a,(0xFF40)", "and a,#0x02", f"jr z,{l_clean_yes}")
    # conservative: any OAM slot 10..39 with Y < 127 (including Y=0 hidden entries) -> dirty
    e("ld hl,#_g_spr_oam + 40", "ld b,#30")
    label(l_oam_loop)
    e("ld a,(hl)", "cp #127", f"jr c,{l_clean_no}")
    e("inc hl", "inc hl", "inc hl", "inc hl", "dec b", f"jr nz,{l_oam_loop}")
    label(l_clean_yes)
    e("ld a,#0x01", f"jr {l_clean_store}")
    label(l_clean_no)
    e("xor a")
    label(l_clean_store)
    e("ld (_gb_rf_s_flags),a")          # bit0 = sprite-free; bits1..7 clear
    maybe_stop(2)

    # ---- palette-1 horizon row present?  source rows 236..239, scan backwards ----
    l_hor_done = new()
    l_hor_loop = new()
    l_hor_found = new()
    e("ld a,(_gb_rf_rf)", "or a,a", f"jr z,{l_hor_done}", "dec a", "ld l,a")
    e("ld a,(_rf_bk_g + 1)", "add a,#1", "ld h,a")
    label(l_hor_loop)
    e("ld a,(hl)", "add a,l", "sub #236", "cp #4", f"jr c,{l_hor_found}")
    e("ld a,l", "or a,a", f"jr z,{l_hor_done}", "dec l", f"jr {l_hor_loop}")
    label(l_hor_found)
    e("ld a,(_gb_rf_s_flags)", "or a,#0x02", "ld (_gb_rf_s_flags),a")
    label(l_hor_done)
    maybe_stop(3)

    # ---- palette-1 road target at rf (active band folded in) ----
    e("ld a,(_gb_rf_ground)", "ld (_gb_rf_s_tgt + 0),a",
      "ld a,(_gb_rf_hz + 1)", "ld (_gb_rf_s_tgt + 1),a",
      "ld a,(_gb_rf_hz + 2)", "ld (_gb_rf_s_tgt + 2),a",
      "ld a,(_gb_rf_road)", "ld (_gb_rf_s_tgt + 3),a")
    l_act_loop = new()
    l_act_next = new()
    l_act_done = new()
    e("ld a,(_gb_rf_rf)", "ld c,a", "cp #17", f"jr c,{l_act_done}",
      "ld hl,#_gb_rf_starts", "ld de,#_gb_rf_bands", "ld b,#7")
    label(l_act_loop)
    e("ld a,c", "cp (hl)", f"jr c,{l_act_next}")
    e("ld a,(de)", "ld (_gb_rf_s_tgt + 1),a", "ld (_gb_rf_s_tgt + 2),a", f"jr {l_act_done}")
    label(l_act_next)
    e("inc hl", "inc de", "dec b", f"jr nz,{l_act_loop}")
    label(l_act_done)
    maybe_stop(4)

    # ---- needed palette colours (only when a palette-1 horizon row exists) ----
    l_need_done = new()
    e("ld a,(_gb_rf_s_flags)", "and a,#0x02", f"jr z,{l_need_done}")
    for c, bit in ((0, 0x10), (1, 0x20), (2, 0x40), (3, 0x80)):
        l_n = new()
        e(f"ld a,(_gb_rf_hz + {c})", "srl a", "ld b,a",
          f"ld a,(_gb_rf_s_tgt + {c})", "srl a", "cp b", f"jr z,{l_n}")
        e("ld a,(_gb_rf_s_flags)", f"or a,#0x{bit:02X}", "ld (_gb_rf_s_flags),a")
        label(l_n)
    label(l_need_done)
    maybe_stop(5)

    # B = bank base high for all record/EV writes from here on
    e("ld a,(_rf_bk_g + 1)", "ld b,a")

    # ---- VBlank records: rec0 = hz; rec1 = hz (horizon) or target (no horizon) ----
    l_vbl_no_hor = new()
    l_vbl_done = new()
    cached_vblank(0xB0, 0xB1, 0x02, [f"_gb_rf_hz + {c}" for c in range(4)])
    e("ld a,(_gb_rf_s_flags)", "and a,#0x02", f"jp z,{l_vbl_no_hor}")
    cached_vblank(0xB5, 0xB6, 0x12, [f"_gb_rf_hz + {c}" for c in range(4)])
    e(f"jp {l_vbl_done}")
    label(l_vbl_no_hor)
    cached_vblank(0xB5, 0xB6, 0x12, [f"_gb_rf_s_tgt + {c}" for c in range(4)])
    label(l_vbl_done)
    maybe_stop(6)

    # C = row-list pointer (B = bank high); never used for anything else from here
    e("ld c,#0x91")

    # ---- message window off (0x83, safe on any line) ----
    l_msg_done = new()
    e("ld a,(_g_render_msg)", "or a,a", f"jr z,{l_msg_done}")
    e("ld a,(_gb_rf_wrow)")
    ev_append(0xF0)
    label(l_msg_done)
    maybe_stop(7)

    # ---- palette-1 events (only if a palette-1 horizon row and a needed colour exist) ----
    l_pal_done = new()
    l_pal_clean = new()
    e("ld a,(_gb_rf_s_flags)", "and a,#0xF0", f"jp z,{l_pal_done}")
    e("ld a,(_gb_rf_s_flags)", "and a,#0x01", f"jp nz,{l_pal_clean}")

    # split: single-colour 0x00 records at the highest free rows under rf
    e("ld a,(_gb_rf_rf)", "ld d,a")
    for c, bit in ((0, 0x10), (1, 0x20), (2, 0x40), (3, 0x80)):
        l_cdone = new()
        l_up = new()
        l_row = new()
        e("ld a,(_gb_rf_s_flags)", f"and a,#0x{bit:02X}", f"jr z,{l_cdone}")
        e("ld h,b", "inc h", "inc h")
        label(l_up)
        e("ld l,d", "ld a,(hl)", "or a,a", f"jr z,{l_row}", "dec d", f"jr {l_up}")
        label(l_row)
        e("ld a,d", f"ld (hl),#0x{0x20 + 4 * c:02X}", "ld (bc),a", "inc bc", "push de")
        lookup(f"_gb_rf_s_tgt + {c}")
        e("ld h,b", "inc h", "inc h", "inc h", f"ld l,#0x{0x22 + 4 * c:02X}",
          "ld (hl),e", "inc hl", "ld (hl),d", "pop de", "dec d")
        label(l_cdone)
    e(f"jp {l_pal_done}")

    # clean: one full-palette 0x04 at rf
    label(l_pal_clean)
    for c in range(4):
        lookup(f"_gb_rf_s_tgt + {c}")
        write_word(0x32 + 2 * c)
    e("ld a,(_gb_rf_rf)")
    ev_append(0x30)
    label(l_pal_done)
    maybe_stop(8)

    # ---- bands: primary pass (band records cached; EV mapping rebuilt) ----
    e("xor a", "ld (_gb_rf_s_effmask),a")
    bases = [0x40 + 14 * x for x in range(7)]
    for x, base in enumerate(bases):
        l_next = new()
        l_clean_ev = new()
        e(f"ld a,(_gb_rf_starts + {x})", "ld e,a",
          "ld a,(_gb_rf_rf)", "cp e", f"jp nc,{l_next}",
          "ld a,e", "cp #112", f"jp nc,{l_next}")
        if x > 0:
            e(f"ld a,(_gb_rf_starts + {x - 1})", "cp e", f"jp z,{l_next}")
        band_records(x, base)
        # EV mapping: split colour-2 at the start, or exact type-1 when sprite-free
        e("ld a,(_gb_rf_s_flags)", "and a,#0x01", f"jr nz,{l_clean_ev}")
        e("ld a,(_gb_rf_s_effmask)", f"or a,#0x{1 << x:02X}",
          "ld (_gb_rf_s_effmask),a")
        e(f"ld a,(_gb_rf_starts + {x})")
        ev_append(base + 10)
        e(f"jp {l_next}")
        label(l_clean_ev)
        e(f"ld a,(_gb_rf_starts + {x})")
        ev_append(base)
        label(l_next)

    maybe_stop(9)
    # ---- secondary pass (only split builds): safe colour-1 0x00 ----
    l_bands_done = new()
    e("ld a,(_gb_rf_s_flags)", "and a,#0x01", f"jp nz,{l_bands_done}")
    # H = EV page high for the whole pass (no word lookups here)
    e("ld h,b", "inc h", "inc h")
    for x, base in enumerate(bases):
        l_skip = new()
        l_found = new()
        l_fallback = new()
        l_up = new()
        l_downstart = new()
        l_down = new()
        l_none = new()
        e("ld a,(_gb_rf_s_effmask)", f"and a,#0x{1 << x:02X}", f"jp z,{l_skip}")
        # fast path: st+1 then st+2 (all p09 starts are covered by at most st+2
        # when no message/palette event occupies those rows)
        e(f"ld a,(_gb_rf_starts + {x})", "inc a", "cp #112", f"jp nc,{l_fallback}",
          "ld l,a", "ld a,(hl)", "or a,a", f"jr z,{l_found}",
          "inc l", "ld a,l", "cp #112", f"jp nc,{l_fallback}",
          "ld a,(hl)", "or a,a", f"jr z,{l_found}", f"jr {l_fallback}")
        label(l_found)
        e("ld a,l", f"ld (hl),#0x{base + 6:02X}", "ld (bc),a", "inc bc")
        e(f"jr {l_skip}")
        label(l_fallback)
        e(f"ld a,(_gb_rf_starts + {x})", "add a,#3", "ld d,a")
        label(l_up)
        e("ld a,d", "cp #112", f"jr nc,{l_downstart}",
          "ld l,d", "ld a,(hl)", "or a,a", f"jp z,{l_found}",
          "inc d", f"jr {l_up}")
        label(l_downstart)
        e(f"ld a,(_gb_rf_starts + {x})", "dec a", "ld d,a")
        label(l_down)
        e("ld a,d", "cp #3", f"jr c,{l_none}",
          "ld l,d", "ld a,(hl)", "or a,a", f"jp z,{l_found}",
          "dec d", f"jr {l_down}")
        label(l_none)
        label(l_skip)
    label(l_bands_done)

    # ---- publish row-list count; C advanced from 0x91 by one per event ----
    e("ld a,c", "sub #0x91", "ld l,#0x90", "ld h,b", "ld (hl),a", "ret")

    return ("#ifdef RF_GBC_ONLY\n"
            "uint8_t gb_rf_s_tgt[4];\n"
            "uint8_t gb_rf_s_flags;\n"
            "uint8_t gb_rf_s_effmask;\n"
            "void rf_gbc_new_schedule(void)\n{\n"
            "    __asm\n" + "\n".join(o) + "\n    __endasm;\n}\n#endif\n")
