"""SM83 asm emitters for the fast builder's event path (included in render_fast.c by gen_fast_c.py).

The generated C picks one of two variants at compile time:
  * full build (host test, dual ROM, DMG-only ROM): gb_rf_ev_asm() / gb_rf_events_gbc_asm() /
    gb_rf_events_dmg_asm() with the runtime g_render_cgb mode branches and DMG suppression.
  * GBC-only target build (-GbcOnly: no PLATFORM_DMG / PLATFORM_DUAL, asm path): gb_rf_ev_asm()
    and gb_rf_events_gbc_asm() without g_render_cgb branches, DMG row 112, tall-window
    suppression, cache-mode reset or DMG record code.  DMG scratch bytes t4..t7 are not declared.

Three no-argument functions are called from the C entry with rf_bk_g = current render bank:
  gb_rf_ev_asm()            EV page: clear the rows listed in the per-bank row list, write the
                            current event rows (planned type-0 row / rf, message off row, band
                            starts, DMG row 112), rebuild the row list.
  gb_rf_events_gbc_asm()    GBC palette/band event records with the per-bank content caches.
  gb_rf_events_dmg_asm()    DMG BGP event records with the per-bank content caches.
GBC-only timing helpers:
  gb_rf_plan_gbc_asm()      scan SCY for the last palette-1 horizon row; set gb_rf_ev_row and
                            gb_rf_vbl_road (VBlank road palette vs per-line type-0 placement).
  gb_rf_rec1_gbc_asm()      VBlank record 1 = record 0 (horizon) or record 2 (road) as planned.
The cache block layout is the one documented in render_fast.c (gb_rf_cache, 32 bytes per bank).
All numbers (cache offsets, source symbols) must stay in sync with the C twin in the same file.
"""
from __future__ import annotations

# cache block offsets (must match the #defines in render_fast.c)
EV_N = 0
EV_ROWS = 1
CFLAGS = 11
CBANDMASK = 12
CMODE = 13
C_A = 14
C_P2 = 18
C_BAND = 22
EV_ROWS_MAX = 10

CFLAG_PAL01 = 1
CFLAG_PAL2 = 2
CFLAG_SLOT0 = 4
CFLAG_SLOT1 = 8
CFLAG_SLOT3 = 16
CFLAG_DASH = 32


class _Builder:
    """Shared instruction helpers for one asm function body."""

    def __init__(self, L):
        self.L = L
        self.out = []

    def e(self, *lines):
        for ln in lines:
            # branches are emitted as jp: the unrolled blocks exceed jr's +-127 range
            if ln.startswith("    jr "):
                ln = "    jp " + ln[len("    jr "):]
            self.out.append(ln)

    def label(self):
        return self.L()

    def base_de(self):
        return [
            "    ld a,(_g_build_bank)",
            "    and a,#1",
            "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    add a,a",
            "    ld l,a",
            "    ld h,#0",
            "    ld de,#_gb_rf_cache",
            "    add hl,de",
        ]

    def load_cbp(self):
        return [
            "    ld a,(_gb_rf_cbp)",
            "    ld l,a",
            "    ld a,(_gb_rf_cbp + 1)",
            "    ld h,a",
        ]

    def store_cbp(self):
        return [
            "    ld a,l",
            "    ld (_gb_rf_cbp),a",
            "    ld a,h",
            "    ld (_gb_rf_cbp + 1),a",
        ]

    def add_hl(self, off):
        lbl = self.label()
        return [
            "    ld a,l",
            f"    add a,#{off}",
            "    ld l,a",
            f"    jr nc,{lbl}",
            "    inc h",
            f"{lbl}:",
        ]

    def shade_base(self):
        # HL = &gb_r_shade[(theme&1)*128]   (DE clobbered)
        return [
            "    ld a,(_g_render_theme)",
            "    and a,#1",
            "    rrca",
            "    ld e,a",
            "    ld d,#0",
            "    ld hl,#_gb_r_shade",
            "    add hl,de",
        ]

    def shade_lookup(self, col_sym):
        # A = shade[col>>1]; HL = shade base in and out; DE clobbered
        return [
            f"    ld a,({col_sym})",
            "    srl a",
            "    ld e,a",
            "    ld d,#0",
            "    push hl",
            "    add hl,de",
            "    ld a,(hl)",
            "    pop hl",
        ]

    def write_pal3(self, off, arg, cols):
        r = [
            f"    ld c,#{off}",
            "    ld a,#0",
            "    ld (bc),a",
            "    inc c",
            f"    ld a,#{arg}",
            "    ld (bc),a",
            "    inc c",
        ]
        for sym in cols:
            r += [
                f"    ld a,({sym})",
                "    and a,#0xFE",
                "    ld e,a",
                "    ld d,#0",
                "    ld hl,#_gb_r_atari555",
                "    add hl,de",
                "    ld a,(hl+)",
                "    ld (bc),a",
                "    inc c",
                "    ld a,(hl)",
                "    ld (bc),a",
                "    inc c",
            ]
        return r


def _ev_body(a, gbc_only):
    e, label = a.e, a.label
    e("; ======================================================================================")
    if not gbc_only:
        e("; EV page rows: clear the rows listed from the last build of this bank, write the current")
        e("; event rows (rf->2, message off row->3, band starts->4+xb descending, DMG row 112->11;")
        e("; DMG rows above a tall window off row are suppressed), rebuild the row list.")
    else:
        e("; EV page rows (GBC-only build): clear the rows listed from the last build of this bank,")
        e("; write the planned type-0 row (gb_rf_ev_row, 0 = none)->2, message off row->3 and")
        e("; band starts->4+xb descending; rebuild the row list.")
        e("; No DMG row 112, no tall-window suppression and no g_render_cgb branches.")
    e("; B = list count, C/E = temps, D = EV page high, HL = list pointer.")
    e("; ======================================================================================")
    # cache base first (base_de clobbers DE), then D = EV page high
    e(*a.base_de())
    e("    ld a,(_rf_bk_g + 1)", "    add a,#2", "    ld d,a")
    # clear old list
    e("    ld b,(hl)", "    inc hl", "    ld a,b", "    or a,a")
    lbl_clr_done = label()
    lbl_clr = label()
    e(f"    jr z,{lbl_clr_done}")
    e(f"{lbl_clr}:")
    e("    ld e,(hl)", "    inc hl", "    xor a", "    ld (de),a", "    dec b", f"    jr nz,{lbl_clr}")
    e(f"{lbl_clr_done}:")
    # reset HL = base + 1 (base via BC; B will be zeroed)
    e("    ld a,(_g_build_bank)", "    and a,#1", "    add a,a", "    add a,a", "    add a,a", "    add a,a",
      "    add a,a", "    ld l,a", "    ld h,#0", "    ld bc,#_gb_rf_cache", "    add hl,bc", "    inc hl")
    e("    ld b,#0")
    # rf event
    if not gbc_only:
        lbl_wrf = label()
        lbl_rfdone = label()
        e("    ld a,(_g_render_cgb)", "    or a,a", f"    jr nz,{lbl_wrf}")
        e("    ld a,(_gb_rf_wrow)", "    cp #9", f"    jr c,{lbl_wrf}")
        e("    ld c,a", "    ld a,(_gb_rf_rf)", "    cp c", f"    jr nc,{lbl_wrf}", f"    jr {lbl_rfdone}")
        e(f"{lbl_wrf}:")
        e("    ld a,(_gb_rf_rf)", "    ld e,a", "    ld a,#2", "    ld (de),a", "    ld a,e", "    ld (hl+),a", "    inc b")
        e(f"{lbl_rfdone}:")
    else:
        lbl_rfdone = label()
        e("    ld a,(_gb_rf_ev_row)", "    or a,a", f"    jr z,{lbl_rfdone}")
        e("    ld e,a", "    ld a,#2", "    ld (de),a", "    ld a,e", "    ld (hl+),a", "    inc b")
        e(f"{lbl_rfdone}:")
    # message row
    lbl_msgdone = label()
    e("    ld a,(_g_render_msg)", "    or a,a", f"    jr z,{lbl_msgdone}")
    e("    ld a,(_gb_rf_wrow)", "    ld e,a", "    ld a,#3", "    ld (de),a", "    ld a,e", "    ld (hl+),a", "    inc b")
    e(f"{lbl_msgdone}:")
    # band events descending xb = 6..0
    for x in range(6, -1, -1):
        l_skip = label()
        l_wr = label()
        e(f"    ; band xb={x}: st = starts[{x}]")
        e(f"    ld a,(_gb_rf_starts + {x})", "    ld e,a")
        e("    ld a,(_gb_rf_rf)", "    cp e", f"    jr nc,{l_skip}")
        e("    ld a,e", "    cp #112", f"    jr nc,{l_skip}")
        if not gbc_only:
            e("    ld a,(_g_render_cgb)", "    or a,a", f"    jr nz,{l_wr}")
            e("    ld a,(_gb_rf_wrow)", "    cp #9", f"    jr c,{l_wr}")
            e("    cp e", f"    jr c,{l_wr}", f"    jr z,{l_wr}", f"    jr {l_skip}")
        e(f"{l_wr}:")
        e(f"    ld a,#{4 + x}", "    ld (de),a", "    ld a,e", "    ld (hl+),a", "    inc b")
        e(f"{l_skip}:")
    # DMG dashboard row 112 (full build only)
    if not gbc_only:
        lbl_dashwr = label()
        lbl_dashdone = label()
        e("    ld a,(_g_render_cgb)", "    or a,a", f"    jr nz,{lbl_dashdone}")
        e("    ld a,(_gb_rf_wrow)", "    cp #9", f"    jr c,{lbl_dashwr}")
        e("    cp #112", f"    jr c,{lbl_dashwr}", f"    jr z,{lbl_dashwr}", f"    jr {lbl_dashdone}")
        e(f"{lbl_dashwr}:")
        e("    ld e,#112", "    ld a,#11", "    ld (de),a", "    ld a,e", "    ld (hl+),a", "    inc b")
        e(f"{lbl_dashdone}:")
    # store count: recompute base via DE (B = count preserved)
    e(*a.base_de())
    e("    ld (hl),b", "    ret")


def _gbc_body(a, gbc_only):
    e, label = a.e, a.label
    e("; ======================================================================================")
    if not gbc_only:
        e("; GBC event records with per-bank content caches: palette 0/1 (horizon colours), palette 2")
        e("; (ground, band-at-rf or horizon pf0/pf1, road), message window-off slot 3, band records")
        e("; 4+xb.  Only changed records are written; trailing bytes keep their prior values.")
        e("; B = events page high, HL/DE/BC = temps, scratch gb_rf_t0..t3")
    else:
        e("; GBC event records (GBC-only build) with per-bank content caches: palette 0/1 (horizon")
        e("; colours), palette 2 (ground, band-at-rf or horizon pf0/pf1, road), message window-off")
        e("; slot 3, band records 4+xb.  No cache-mode check/reset and no g_render_cgb branches.")
        e("; B = events page high, HL/DE/BC = temps, scratch gb_rf_t0..t3")
    e("; ======================================================================================")
    e("    ld a,(_rf_bk_g + 1)", "    add a,#3", "    ld b,a")
    e(*a.base_de())
    e(*a.store_cbp())
    if not gbc_only:
        # mode check (expect 1)
        lbl_mode_ok = label()
        e(*a.load_cbp())
        e(*a.add_hl(CMODE))
        e("    ld a,(hl)", "    cp #1", f"    jr z,{lbl_mode_ok}")
        e("    xor a", "    dec hl", "    ld (hl),a", "    dec hl", "    ld (hl),a", "    inc hl", "    inc hl", "    ld (hl),#1")
        e(f"{lbl_mode_ok}:")
        e("    dec hl", "    ld a,(hl)", "    ld (_gb_rf_t3),a", "    dec hl", "    ld a,(hl)", "    ld (_gb_rf_t2),a")
    else:
        # no mode switch in a GBC-only build: flags/bmask are valid after init and never reset here
        e(*a.load_cbp())
        e(*a.add_hl(CFLAGS))
        e("    ld a,(hl+)", "    ld (_gb_rf_t2),a", "    ld a,(hl)", "    ld (_gb_rf_t3),a", "    ld a,(_gb_rf_t2)")
    # ---- palette 0/1 (hz) ----
    lbl_hz_wr = label()
    lbl_hz_done = label()
    e("    and a,#1", f"    jr z,{lbl_hz_wr}")
    e(*a.load_cbp())
    e(*a.add_hl(C_A))
    for i in range(4):
        e(f"    ld a,(_gb_rf_hz + {i})", "    cp (hl)")
        if i < 3:
            e(f"    jr nz,{lbl_hz_wr}", "    inc hl")
        else:
            e(f"    jr nz,{lbl_hz_wr}")
    e(f"    jr {lbl_hz_done}")
    e(f"{lbl_hz_wr}:")
    e(*a.load_cbp())
    e(*a.add_hl(C_A))
    for i in range(4):
        e(f"    ld a,(_gb_rf_hz + {i})", "    ld (hl+),a" if i < 3 else "    ld (hl),a")
    e(*a.write_pal3(0, 0, [f"_gb_rf_hz + {i}" for i in range(4)]))
    e(*a.write_pal3(16, 1, [f"_gb_rf_hz + {i}" for i in range(4)]))
    e("    ld a,(_gb_rf_t2)", "    or a,#1", "    ld (_gb_rf_t2),a")
    e(f"{lbl_hz_done}:")
    # ---- active band -> pf0/pf1 (t0/t1) ----
    e("    ld a,(_gb_rf_hz + 1)", "    ld (_gb_rf_t0),a")
    e("    ld a,(_gb_rf_hz + 2)", "    ld (_gb_rf_t1),a")
    lbl_act_done = label()
    for x in range(7):
        l_next = label()
        e(f"    ld a,(_gb_rf_starts + {x})", "    ld c,a", "    ld a,(_gb_rf_rf)", "    cp c", f"    jr c,{l_next}")
        e(f"    ld a,(_gb_rf_bands + {x})", "    ld (_gb_rf_t0),a", "    ld (_gb_rf_t1),a", f"    jr {lbl_act_done}")
        e(f"{l_next}:")
    e(f"{lbl_act_done}:")
    # ---- palette 2 ----
    lbl_p2_wr = label()
    lbl_p2_done = label()
    e("    ld a,(_gb_rf_t2)", "    and a,#2", f"    jr z,{lbl_p2_wr}")
    e(*a.load_cbp())
    e(*a.add_hl(C_P2))
    for i, sym in enumerate(["_gb_rf_ground", "_gb_rf_t0", "_gb_rf_t1", "_gb_rf_road"]):
        e(f"    ld a,({sym})", "    cp (hl)")
        if i < 3:
            e(f"    jr nz,{lbl_p2_wr}", "    inc hl")
        else:
            e(f"    jr nz,{lbl_p2_wr}")
    e(f"    jr {lbl_p2_done}")
    e(f"{lbl_p2_wr}:")
    e(*a.load_cbp())
    e(*a.add_hl(C_P2))
    for i, sym in enumerate(["_gb_rf_ground", "_gb_rf_t0", "_gb_rf_t1", "_gb_rf_road"]):
        e(f"    ld a,({sym})", "    ld (hl+),a" if i < 3 else "    ld (hl),a")
    e(*a.write_pal3(32, 1, ["_gb_rf_ground", "_gb_rf_t0", "_gb_rf_t1", "_gb_rf_road"]))
    e("    ld a,(_gb_rf_t2)", "    or a,#2", "    ld (_gb_rf_t2),a")
    e(f"{lbl_p2_done}:")
    # ---- message window-off record slot 3 (constant content) ----
    lbl_msg_done = label()
    e("    ld a,(_g_render_msg)", "    or a,a", f"    jr z,{lbl_msg_done}")
    e("    ld a,(_gb_rf_t2)", "    and a,#8", f"    jr nz,{lbl_msg_done}")
    e("    ld c,#48", "    ld a,#0x83", "    ld (bc),a", "    inc c", "    xor a", "    ld (bc),a")
    e("    ld a,(_gb_rf_t2)", "    or a,#8", "    ld (_gb_rf_t2),a")
    e(f"{lbl_msg_done}:")
    # ---- band records xb = 6..0 ----
    for x in range(6, -1, -1):
        l_skip = label()
        l_wr = label()
        e(f"    ; band record slot {4 + x} (xb={x})")
        e(f"    ld a,(_gb_rf_starts + {x})", "    ld c,a", "    ld a,(_gb_rf_rf)", "    cp c", f"    jr nc,{l_skip}")
        e("    ld a,c", "    cp #112", f"    jr nc,{l_skip}")
        e(f"    ld a,(_gb_rf_bands + {x})", "    ld (_gb_rf_t0),a")
        e("    ld a,(_gb_rf_t3)", f"    and a,#{1 << x}", f"    jr z,{l_wr}")
        e(*a.load_cbp())
        e(*a.add_hl(C_BAND + x))
        e("    ld a,(_gb_rf_t0)", "    cp (hl)", f"    jr z,{l_skip}")
        e(f"{l_wr}:")
        e(f"    ld c,#{(4 + x) * 16}", "    ld a,#1", "    ld (bc),a", "    inc c", "    ld (bc),a", "    inc c")
        e("    ld a,(_gb_rf_t0)", "    and a,#0xFE", "    ld e,a", "    ld d,#0", "    ld hl,#_gb_r_atari555", "    add hl,de")
        e("    ld a,(hl+)", "    ld e,a", "    ld a,(hl)", "    ld d,a")
        e("    ld a,e", "    ld (bc),a", "    inc c", "    ld a,d", "    ld (bc),a", "    inc c")
        e("    ld a,e", "    ld (bc),a", "    inc c", "    ld a,d", "    ld (bc),a")
        e(*a.load_cbp())
        e(*a.add_hl(C_BAND + x))
        e("    ld a,(_gb_rf_t0)", "    ld (hl),a")
        e("    ld a,(_gb_rf_t3)", f"    or a,#{1 << x}", "    ld (_gb_rf_t3),a")
        e(f"{l_skip}:")
    # write back flags/bmask
    e(*a.load_cbp())
    e(*a.add_hl(CFLAGS))
    e("    ld a,(_gb_rf_t2)", "    ld (hl+),a", "    ld a,(_gb_rf_t3)", "    ld (hl),a")
    e("    ret")


def _dmg_body(a):
    e, label = a.e, a.label
    e("; ======================================================================================")
    e("; DMG event records with per-bank content caches: slot 0 (msg BGP / horizon BGP), slot 1")
    e("; type NONE, slot 2 palette BGP (ground | pf0<<2 | pf1<<4 | road<<6), slot 3 window-off +")
    e("; horizon BGP, band slots 4+xb, slot 11 dashboard $E4.  Only changed records are written.")
    e("; B = events page high, HL = shade base during lookups, gb_rf_t0..t7 scratch")
    e("; ======================================================================================")
    e("    ld a,(_rf_bk_g + 1)", "    add a,#3", "    ld b,a")
    e(*a.base_de())
    e(*a.store_cbp())
    # mode check (expect 0)
    lbl_dmode_ok = label()
    e(*a.load_cbp())
    e(*a.add_hl(CMODE))
    e("    ld a,(hl)", "    or a,a", f"    jr z,{lbl_dmode_ok}")
    e("    xor a", "    ld (hl),a", "    dec hl", "    ld (hl),a", "    dec hl", "    ld (hl),a")
    e(f"{lbl_dmode_ok}:")
    e(*a.load_cbp())
    e(*a.add_hl(CFLAGS))
    e("    ld a,(hl+)", "    ld (_gb_rf_t2),a", "    ld a,(hl)", "    ld (_gb_rf_t3),a")
    # hz_bgp = bgp_of4(hz[0..3])
    e(*a.shade_base())
    e(*a.shade_lookup("_gb_rf_hz + 0"), "    and a,#3", "    ld c,a")
    e(*a.shade_lookup("_gb_rf_hz + 1"), "    and a,#3", "    add a,a", "    add a,a", "    or c", "    ld c,a")
    e(*a.shade_lookup("_gb_rf_hz + 2"), "    and a,#3", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    or c", "    ld c,a")
    e(*a.shade_lookup("_gb_rf_hz + 3"), "    and a,#3")
    e("    add a,a", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    or c", "    ld c,a")
    e("    ld a,c", "    ld (_gb_rf_t0),a")          # t0 = hz_bgp
    # gnd -> t1, rd -> t4
    e(*a.shade_lookup("_gb_rf_ground"), "    ld (_gb_rf_t1),a")
    e(*a.shade_lookup("_gb_rf_road"), "    ld (_gb_rf_t4),a")
    # active band -> pf0/pf1 in t5/t6
    e("    ld a,(_gb_rf_hz + 1)", "    ld (_gb_rf_t5),a")
    e("    ld a,(_gb_rf_hz + 2)", "    ld (_gb_rf_t6),a")
    lbl_dact_done = label()
    for x in range(7):
        l_next = label()
        e(f"    ld a,(_gb_rf_starts + {x})", "    ld c,a", "    ld a,(_gb_rf_rf)", "    cp c", f"    jr c,{l_next}")
        e(f"    ld a,(_gb_rf_bands + {x})", "    ld (_gb_rf_t5),a", "    ld (_gb_rf_t6),a", f"    jr {lbl_dact_done}")
        e(f"{l_next}:")
    e(f"{lbl_dact_done}:")
    # slot 0: BGP = msg ? msg_bgp : hz_bgp
    lbl_ds0_wr = label()
    lbl_ds0_done = label()
    lbl_ds0_have = label()
    e("    ld a,(_gb_rf_t0)", "    ld (_gb_rf_t7),a")
    e("    ld a,(_g_render_msg)", "    or a,a", f"    jr z,{lbl_ds0_have}")
    e("    ld a,(_gb_r_msg_bgp + 0)", "    ld (_gb_rf_t7),a")
    e(f"{lbl_ds0_have}:")
    e("    ld a,(_gb_rf_t2)", "    and a,#4", f"    jr z,{lbl_ds0_wr}")
    e(*a.load_cbp())
    e(*a.add_hl(C_A))
    e("    ld a,(_gb_rf_t7)", "    cp (hl)", f"    jr z,{lbl_ds0_done}")
    e(f"{lbl_ds0_wr}:")
    e("    ld c,#0", "    ld a,#2", "    ld (bc),a", "    inc c", "    ld a,(_gb_rf_t7)", "    ld (bc),a")
    e(*a.load_cbp())
    e(*a.add_hl(C_A))
    e("    ld a,(_gb_rf_t7)", "    ld (hl),a")
    e("    ld a,(_gb_rf_t2)", "    or a,#4", "    ld (_gb_rf_t2),a")
    e(f"{lbl_ds0_done}:")
    # slot 1 type NONE
    lbl_ds1_done = label()
    e("    ld a,(_gb_rf_t2)", "    and a,#8", f"    jr nz,{lbl_ds1_done}")
    e("    ld c,#16", "    ld a,#0xFF", "    ld (bc),a")
    e("    ld a,(_gb_rf_t2)", "    or a,#8", "    ld (_gb_rf_t2),a")
    e(f"{lbl_ds1_done}:")
    # slot 2: palette BGP = gnd | shade(t5)<<2 | shade(t6)<<4 | rd<<6
    lbl_dp2_wr = label()
    lbl_dp2_done = label()
    e(*a.shade_base())
    e(*a.shade_lookup("_gb_rf_t5"), "    ld (_gb_rf_t7),a")
    e(*a.shade_lookup("_gb_rf_t6"), "    ld c,a")
    e("    ld a,(_gb_rf_t7)", "    add a,a", "    add a,a", "    ld e,a")
    e("    ld a,(_gb_rf_t1)", "    or e", "    ld e,a")
    e("    ld a,c", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    or e", "    ld e,a")
    e("    ld a,(_gb_rf_t4)")
    e("    add a,a", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    or e", "    ld (_gb_rf_t7),a")
    e("    ld a,(_gb_rf_t2)", "    and a,#2", f"    jr z,{lbl_dp2_wr}")
    e(*a.load_cbp())
    e(*a.add_hl(C_P2))
    e("    ld a,(_gb_rf_t7)", "    cp (hl)", f"    jr z,{lbl_dp2_done}")
    e(f"{lbl_dp2_wr}:")
    e("    ld c,#32", "    ld a,#2", "    ld (bc),a", "    inc c", "    ld a,(_gb_rf_t7)", "    ld (bc),a")
    e(*a.load_cbp())
    e(*a.add_hl(C_P2))
    e("    ld a,(_gb_rf_t7)", "    ld (hl),a")
    e("    ld a,(_gb_rf_t2)", "    or a,#2", "    ld (_gb_rf_t2),a")
    e(f"{lbl_dp2_done}:")
    # slot 3: window off + horizon BGP (only while msg)
    lbl_ds3_done = label()
    lbl_ds3_wr = label()
    e("    ld a,(_g_render_msg)", "    or a,a", f"    jr z,{lbl_ds3_done}")
    e("    ld a,(_gb_rf_t2)", "    and a,#16", f"    jr z,{lbl_ds3_wr}")
    e(*a.load_cbp())
    e(*a.add_hl(C_A + 1))
    e("    ld a,(_gb_rf_t0)", "    cp (hl)", f"    jr z,{lbl_ds3_done}")
    e(f"{lbl_ds3_wr}:")
    e("    ld c,#48", "    ld a,#0x82", "    ld (bc),a", "    inc c", "    ld a,(_gb_rf_t0)", "    ld (bc),a")
    e(*a.load_cbp())
    e(*a.add_hl(C_A + 1))
    e("    ld a,(_gb_rf_t0)", "    ld (hl),a")
    e("    ld a,(_gb_rf_t2)", "    or a,#16", "    ld (_gb_rf_t2),a")
    e(f"{lbl_ds3_done}:")
    # band records xb = 6..0
    for x in range(6, -1, -1):
        l_skip = label()
        l_wr = label()
        e(f"    ; band record slot {4 + x} (xb={x})")
        e(f"    ld a,(_gb_rf_starts + {x})", "    ld c,a", "    ld a,(_gb_rf_rf)", "    cp c", f"    jr nc,{l_skip}")
        e("    ld a,c", "    cp #112", f"    jr nc,{l_skip}")
        e(*a.shade_base())
        e(*a.shade_lookup(f"_gb_rf_bands + {x}"), "    ld c,a")
        e("    add a,a", "    add a,a", "    ld e,a")
        e("    ld a,(_gb_rf_t1)", "    or e", "    ld e,a")
        e("    ld a,c", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    or e", "    ld e,a")
        e("    ld a,(_gb_rf_t4)")
        e("    add a,a", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    add a,a", "    or e", "    ld (_gb_rf_t7),a")
        e("    ld a,(_gb_rf_t3)", f"    and a,#{1 << x}", f"    jr z,{l_wr}")
        e(*a.load_cbp())
        e(*a.add_hl(C_BAND + x))
        e("    ld a,(_gb_rf_t7)", "    cp (hl)", f"    jr z,{l_skip}")
        e(f"{l_wr}:")
        e(f"    ld c,#{(4 + x) * 16}", "    ld a,#2", "    ld (bc),a", "    inc c", "    ld a,(_gb_rf_t7)", "    ld (bc),a")
        e(*a.load_cbp())
        e(*a.add_hl(C_BAND + x))
        e("    ld a,(_gb_rf_t7)", "    ld (hl),a")
        e("    ld a,(_gb_rf_t3)", f"    or a,#{1 << x}", "    ld (_gb_rf_t3),a")
        e(f"{l_skip}:")
    # slot 11: dashboard BGP $E4
    lbl_ddash_done = label()
    e("    ld a,(_gb_rf_t2)", "    and a,#32", f"    jr nz,{lbl_ddash_done}")
    e("    ld c,#176", "    ld a,#2", "    ld (bc),a", "    inc c", "    ld a,#0xE4", "    ld (bc),a")
    e("    ld a,(_gb_rf_t2)", "    or a,#32", "    ld (_gb_rf_t2),a")
    e(f"{lbl_ddash_done}:")
    # write back flags/bmask
    e(*a.load_cbp())
    e(*a.add_hl(CFLAGS))
    e("    ld a,(_gb_rf_t2)", "    ld (hl+),a", "    ld a,(_gb_rf_t3)", "    ld (hl),a")
    e("    ret")



def _plan_body(a):
    e, label = a.e, a.label
    e("; ======================================================================================")
    e("; GBC-only palette-1 schedule plan (runs before the EV writer):")
    e(";  - scan SCY rows 0..rf-1 for the last source row 236..239 (palette-1 horizon tiles);")
    e(";  - if none: gb_rf_ev_row=0, gb_rf_vbl_road=1 (palette-1 road base moved to VBlank);")
    e(";  - else pick the latest row e in [last+1, rf] whose deadline line e-1 has no sprite;")
    e(";    rows below e printed no palette-1 pixels, so moving the type-0 event earlier is")
    e(";    pixel-exact.  e>=3 (coverage mask covers lines 2..17); if no safe row, rf is kept.")
    e(";  - OAM scan: only slots 12..20 (traffic) and 26..27 (roadside) make a line unsafe.")
    e(";    Slots 28..31 are clouds (Y=16, at most 4 entries), so a cloud-covered deadline")
    e(";    line has S<=4: type-0 (246u incl. latency) still fits the 284u budget with the 6u")
    e(";    window penalty, and clouds are intentionally ignored by the coverage mask.")
    e("; ======================================================================================")
    # last palette-1 horizon row: D = last source row 236..239, HL = SCY[0]
    e("    ld a,(_gb_rf_rf)", "    ld b,a")
    e("    ld c,#0", "    ld d,#0xFF")
    e("    ld a,(_rf_bk_g + 1)", "    add a,#1", "    ld h,a", "    ld l,#0")
    l_loop = label(); l_skip = label(); l_have = label()
    e(f"{l_loop}:")
    e("    ld a,(hl+)", "    add a,c", "    sub #236", "    cp #4", f"    jr nc,{l_skip}", "    ld d,c")
    e(f"{l_skip}:", "    inc c", "    dec b", f"    jr nz,{l_loop}")
    e("    ld a,d", "    cp #0xFF", f"    jr nz,{l_have}")
    e("    xor a", "    ld (_gb_rf_ev_row),a", "    inc a", "    ld (_gb_rf_vbl_road),a", "    ret")
    e(f"{l_have}:")
    e("    ld a,(_gb_rf_rf)", "    ld (_gb_rf_plan_rf),a")
    l_lo_ok = label()
    e("    ld a,d", "    inc a", "    cp #3", f"    jr nc,{l_lo_ok}", "    ld a,#3")
    e(f"{l_lo_ok}:", "    ld (_gb_rf_plan_lo),a")
    l_no_scan = label()
    e("    ld b,a", "    ld a,(_gb_rf_plan_rf)", "    cp b", f"    jr z,{l_no_scan}", f"    jr c,{l_no_scan}")
    # OAM coverage scan -> BC = bits for lines 2..17
    e("    ld de,#_gb_rf_covtab", "    xor a", "    ld b,a", "    ld c,a")
    offs = list(range(12 * 4, 21 * 4, 4)) + list(range(26 * 4, 28 * 4, 4))
    for off in offs:
        l_miss = label()
        e(f"    ld a,(_g_spr_oam + {off})", "    dec a", "    cp #33", f"    jr nc,{l_miss}",
          "    add a,a", "    ld l,a", "    ld h,#0", "    add hl,de",
          "    ld a,(hl+)", "    or c", "    ld c,a", "    ld a,(hl)", "    or b", "    ld b,a")
        e(f"{l_miss}:")
    # align bit (rf-3) to bit 15: shift left by 18-rf
    l_shift = label(); l_shift_done = label()
    e("    ld a,(_gb_rf_plan_rf)", "    cpl", "    inc a", "    add a,#18", "    ld d,a")
    e(f"{l_shift}:", "    ld a,d", "    or a,a", f"    jr z,{l_shift_done}", "    sla c", "    rl b", "    dec d", f"    jr {l_shift}")
    e(f"{l_shift_done}:")
    # candidates rf down to lo
    l_cand = label(); l_next = label(); l_choose = label(); l_fallback = label()
    e("    ld a,(_gb_rf_plan_rf)", "    ld e,a", "    ld a,(_gb_rf_plan_lo)", "    ld d,a")
    e(f"{l_cand}:", "    bit 7,b", f"    jr nz,{l_next}")
    e("    ld a,(_gb_rf_plan_rf)", "    cp e", f"    jr z,{l_choose}")
    e("    ld a,(_g_render_msg)", "    or a,a", f"    jr z,{l_choose}")
    e("    ld a,(_gb_rf_wrow)", "    cp e", f"    jr z,{l_next}")
    e(f"{l_choose}:", "    ld a,e", "    ld (_gb_rf_ev_row),a", "    xor a", "    ld (_gb_rf_vbl_road),a", "    ret")
    e(f"{l_next}:", "    ld a,d", "    cp e", f"    jr z,{l_fallback}", "    dec e", "    sla c", "    rl b", f"    jr {l_cand}")
    e(f"{l_fallback}:", "    ld a,(_gb_rf_plan_rf)", "    ld (_gb_rf_ev_row),a", "    xor a", "    ld (_gb_rf_vbl_road),a", "    ret")
    e(f"{l_no_scan}:", "    ld a,(_gb_rf_plan_rf)", "    ld (_gb_rf_ev_row),a", "    xor a", "    ld (_gb_rf_vbl_road),a", "    ret")


def _rec1_body(a):
    e, label = a.e, a.label
    e("; ======================================================================================")
    e("; GBC-only VBlank palette-1 fixup: record 1 = record 0 (horizon colours with palette id 1)")
    e("; for a per-line type-0 switch, or record 2 (road full palette) when the switch moved to")
    e("; VBlank.  The hz palette cache still owns record 0; record 1 is rewritten every build.")
    e("; ======================================================================================")
    e("    ld a,(_rf_bk_g + 1)", "    add a,#3", "    ld h,a", "    ld l,#0")
    l_src = label()
    e("    ld a,(_gb_rf_vbl_road)", "    or a,a", f"    jr z,{l_src}", "    ld l,#32")
    e(f"{l_src}:", "    ld a,(_rf_bk_g + 1)", "    add a,#3", "    ld d,a", "    ld e,#16")
    for _ in range(10):
        e("    ld a,(hl+)", "    ld (de),a", "    inc de")
    e("    ld a,(_rf_bk_g + 1)", "    add a,#3", "    ld h,a", "    ld l,#0x11", "    ld (hl),#1", "    ret")


def _wrap(name, lines):
    return f"void {name}(void)\n{{\n    __asm\n{chr(10).join(lines)}\n    __endasm;\n}}\n"


def emit(L):
    """Return the guarded C definitions of the full and GBC-only asm event paths."""
    # Build the full variant first (unchanged code/label sequence for dual/DMG/host builds).
    a = _Builder(L)
    _ev_body(a, False)
    full_ev = _wrap("gb_rf_ev_asm", a.out)
    a = _Builder(L)
    _gbc_body(a, False)
    full_gbc = _wrap("gb_rf_events_gbc_asm", a.out)
    a = _Builder(L)
    _dmg_body(a)
    full_dmg = _wrap("gb_rf_events_dmg_asm", a.out)
    # GBC-only target variant: no mode branches, no DMG row 112/suppression, no mode reset.
    a = _Builder(L)
    _ev_body(a, True)
    gbc_ev = _wrap("gb_rf_ev_asm", a.out)
    a = _Builder(L)
    _gbc_body(a, True)
    gbc_gbc = _wrap("gb_rf_events_gbc_asm", a.out)
    a = _Builder(L)
    _plan_body(a)
    gbc_plan = _wrap("gb_rf_plan_gbc_asm", a.out)
    a = _Builder(L)
    _rec1_body(a)
    gbc_rec1 = _wrap("gb_rf_rec1_gbc_asm", a.out)
    return ("#ifndef RF_GBC_ONLY\n"
            + full_ev + "\n" + full_gbc + "\n" + full_dmg
            + "#else\n"
            + gbc_ev + "\n" + gbc_gbc + "\n" + gbc_plan + "\n" + gbc_rec1
            + "#endif\n")
