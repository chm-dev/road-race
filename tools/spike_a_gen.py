#!/usr/bin/env python3
"""Stage 3 prototype A: generate tests/spike_a/gen/* from the validated road model (via tools/spike_a_layout.py).

Outputs (all generated, do not edit):
  gen/spk_data.s     CHR (road tiles for $0000, label font + hit tile for $1000), both nametables with
                     attributes, Atari tables carried over for $AF85/$B1E6, colour LUT, marking variant table
                     VAR, scroll tables TX/TC/TN (page-aligned area _SPKTAB)
  gen/spk_kernel.s   unrolled 115-line X+Y kernel (+ restore), jk build ($B5F9 replacement), delay sled
  gen/spk_stream.s   per-frame trace stream (area _SPKSTREAM, bank 0 at $8000)
  gen/spk_gen.h      constants for main_a.c
  gen/spk_index.json stream frame number -> (trace, i), expected jk per frame (for the Mesen checks)
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import spike_a_layout as L
import road_model as rm
from road_validate import base_memory, load

GEN = L.GEN
CTRL_TOP = 0x98       # NMI on, sprites $1000, BG $1000 (top/bottom regions: road tiles render blank)
CTRL_BAND = 0x88      # NMI on, sprites $1000, BG $0000 (road band)
CTRL_RESTORE = 0x99   # as CTRL_TOP + NT 1: a $2000 write sets t's NT bits, copied to v at dot 257 of every later line

# --------------------------------------------------------------------------- label font (from src/nes/testpat.c placeholder font)
FONT_CHARS = " 0123456789:-.+ABCDEFGHIJKLMNOPQRSTUVWXYZ/"
_TP = (L.ROOT / "src" / "nes" / "testpat.c").read_text()


def font_rows() -> dict[str, list[int]]:
    body = _TP[_TP.index("font[FONT_COUNT * 8u]"):]
    body = body[body.index("{") + 1:body.index("};")]
    out = {}
    for line in body.splitlines():
        if "/*" not in line:
            continue
        ch = line.split("/*")[1].split("*/")[0].strip()
        vals = [int(v, 0) for v in line.split("/*")[0].split(",") if v.strip()]
        if len(vals) == 8 and len(ch) == 1:
            out[ch] = vals
    out[" "] = [0] * 8
    for c in FONT_CHARS:
        if c not in out:
            raise SystemExit(f"font char {c!r} missing in src/nes/testpat.c")
    return out


def tile_bytes(pix: np.ndarray) -> bytes:
    """8x8 2-bit values -> 16 bytes NES planar."""
    p0 = bytes(int(sum(((int(pix[y, x]) >> 0) & 1) << (7 - x) for x in range(8))) for y in range(8))
    p1 = bytes(int(sum(((int(pix[y, x]) >> 1) & 1) << (7 - x) for x in range(8))) for y in range(8))
    return p0 + p1


def db(data, per=16) -> str:
    data = list(data)
    return "\n".join("        .db " + ",".join(f"0x{b:02X}" for b in data[i:i + per]) for i in range(0, len(data), per))


# --------------------------------------------------------------------------- nametables
def build_nametables(lay, rows, zones):
    tiles: dict[bytes, int] = {}
    order: list[bytes] = []
    nt = np.zeros((30, 64), dtype=np.int32)
    for ty in range(30):
        for tx in range(64):
            blk = rows[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8]
            if ty * 8 >= L.LABEL_Y0:
                nt[ty, tx] = 0                       # label rows: filled below (font indices)
                continue
            key = tile_bytes(blk)
            if key not in tiles:
                tiles[key] = len(order)
                order.append(key)
            nt[ty, tx] = tiles[key]
    if len(order) > L.FONT_BASE:
        raise SystemExit(f"{len(order)} road tiles > {L.FONT_BASE}: top/bottom blank trick needs them below $C0")
    # tile 0 must be blank in the $1000 table and is what label rows use as space: road tile 0 is whatever
    # came first; label rows use FONT ' ' (index FONT_BASE) instead.
    font = font_rows()
    fidx = {c: L.FONT_BASE + k for k, c in enumerate(FONT_CHARS)}
    hit_tile = 0xFF
    for ty in (28, 29):
        nt[ty, :] = fidx[" "]

    def text(ty, tx, s):
        for k, ch in enumerate(s):
            nt[ty, tx + k] = fidx[ch]
    text(28, 1, "ROAD RACE NES - PROTOTYPE A")
    text(29, 4, "PER-LINE X+Y KERNEL ROAD")
    nt[29, L.HIT_COL] = hit_tile
    text(28, 32 + 3, "PLACEHOLDER DASHBOARD")
    text(29, 32 + 3, "TRACE PLAYBACK - NOT THE GAME")
    # attributes: palette per 16-row area
    def area_pal(a):
        if a in (6, 14):
            return 0
        a8 = a % 8 if a < 14 else a
        for i, z in enumerate(zones):
            if a8 in z:
                return i + 1
        return 0
    nts = []
    for half in range(2):
        b = bytearray(1024)
        for ty in range(30):
            for tx in range(32):
                b[ty * 32 + tx] = int(nt[ty, half * 32 + tx])
        for by in range(8):
            for bx in range(8):
                v = 0
                for q, dy in enumerate((0, 0, 1, 1)):
                    a = 2 * by + dy
                    v |= (area_pal(a) if a < 15 else 0) << (2 * q)
                b[0x3C0 + by * 8 + bx] = v
        nts.append(bytes(b))
    # $1000 table: font at FONT_BASE.., sprite-0 tile $FE (top row pixel 0), BG hit tile $FF (row 7 pixel 0)
    t1000 = bytearray(256 * 16)
    for c, k in fidx.items():
        rows8 = font[c]
        pix = np.array([[(rows8[y] >> (7 - x)) & 1 for x in range(8)] for y in range(8)]) * 3
        t1000[k * 16:k * 16 + 16] = tile_bytes(pix)
    pix = np.zeros((8, 8), dtype=np.uint8); pix[0, 0] = 1
    t1000[0xFE * 16:0xFF * 16] = tile_bytes(pix)
    pix = np.zeros((8, 8), dtype=np.uint8); pix[7, 0] = 1
    t1000[0xFF * 16:0x100 * 16] = tile_bytes(pix)
    used1000 = sorted(set(range(L.FONT_BASE, L.FONT_BASE + len(FONT_CHARS))) | {0xFE, 0xFF})
    return order, nt, nts, bytes(t1000[L.FONT_BASE * 16:]), used1000


# --------------------------------------------------------------------------- kernel
LINE_CYC = (114, 114, 113)
X_END = 47                     # cycle (end of sta) of the $2005 X write within a line block
STAGE2_X_END_FROM_HIT = 80     # src/nes/kernel.s: _kxy_hit -> end of the first X write


def delay(n: int) -> list[str]:
    """exactly n cycles, no branches: jsr into the nop sled (12 + 2m) and one `bit *zp` (3) if odd."""
    out = []
    if n == 0:
        return out
    if n < 12:
        if n % 2:
            out.append("        bit     *_spk_dummy     ; 3"); n -= 3
        out += ["        nop"] * (n // 2)
        return out
    if n % 2:
        out.append("        bit     *_spk_dummy     ; 3"); n -= 3
    if n < 12:
        out += ["        nop"] * (n // 2)
        return out
    m = (n - 12) // 2
    if m > 60:
        raise ValueError(n)
    out.append(f"        jsr     spk_sled_end-{m}  ; {n}")
    return out


def kernel_asm(lay) -> str:
    out = [";", "; spk_kernel.s - GENERATED by tools/spike_a_gen.py (do not edit).",
           "; Prototype A: 115-line X+Y hblank kernel (beam 70-184 -> NES lines 63-177), unrolled.",
           "; Per line: Y row (marking variant from VAR via vp), a0 from jk (road pair) / jh (horizon),",
           "; TC/TN/TX page-aligned (lda abs,y never crosses), no branches: constant 114/114/113 cycles.",
           ";", "        .module spk_kernel",
           "        .globl  _spk_kernel, _kxa_hit, _kxa_done, _spk_jk_build, _spk_jk, _spk_jh",
           "        .globl  _spk_vp, _spk_ytmp, _spk_dummy, _spk_TX, _spk_TC, _spk_TN",
           "        .area   _CODE", "_spk_kernel::",
           "        ldx     #0", "1$:     bit     0x2002          ; previous frame's hit flag clears",
           "        bvs     1$", "2$:     bit     0x2002          ; sprite-0 hit on line 62", "        bvc     2$",
           "_kxa_hit::"]
    out += delay(STAGE2_X_END_FROM_HIT - X_END)
    for i, beam in enumerate(L.BAND):
        cyc = LINE_CYC[i % 3]
        y = L.y_of_line(beam)
        ylo = ((y & 0x38) << 2) & 0xFF
        out.append(f"        ; ---- line {i} beam {beam} NES {beam - L.NES_DY} row Y {y} ({cyc} cycles)")
        if beam in L.MARKED and beam != 97:
            s = L.step_of_line(beam)
            out += [f"        ldy     #{s}", "        lda     [*_spk_vp],y    ; 5  $80 = marking on",
                    f"        ora     #{y}", "        sta     *_spk_ytmp"]
        else:
            yy = y + (L.VAR_OFF if beam == 97 else 0)
            out += [f"        lda     #{yy}", "        sta     *_spk_ytmp", "        nop", "        nop",
                    "        bit     *_spk_dummy"]
        src = "_spk_jh" if beam < 83 else f"_spk_jk+{(beam - 83) // 2}"
        out += [f"        ldy     {src}          ; 4 abs", "        lda     _spk_TC,y", f"        ora     #0x{ylo:02X}",
                "        tax", "        lda     _spk_TN,y", "        sta     0x2006          ; NT bit (t only)",
                "        lda     *_spk_ytmp", "        sta     0x2005          ; Y (t only)",
                "        lda     _spk_TX,y", "        sta     0x2005          ; X: fine X now (hblank)",
                "        stx     0x2006          ; v <- t"]
        used = 51
        if i == 0:
            out += [f"        lda     #0x{CTRL_BAND:02X}", "        sta     0x2000          ; BG table $0000 for the band"]
            used += 6
        if i < len(L.BAND) - 1:
            out += delay(cyc - used)
        else:
            out += delay(cyc - used)
    # restore: line 178 shows row BOTTOM_Y of NT1, X 0; BG table back to $1000
    by = L.BOTTOM_Y
    lo = ((by & 0x38) << 2) & 0xFF
    out += ["        ; ---- restore (line 178): NT1, row BOTTOM_Y, X 0, BG $1000"]
    out += delay(25)
    out += ["        lda     #0x04", "        sta     0x2006", f"        lda     #{by}", "        sta     0x2005",
            f"        ldx     #0x{lo:02X}", f"        ldy     #0x{CTRL_RESTORE:02X}", "        lda     #0",
            "        sta     0x2005          ; X", "        stx     0x2006          ; v <- t", "        sty     0x2000",
            "_kxa_done::", "        rts", ""]
    # delay sled
    out += ["; nop sled: jsr spk_sled_end-m = 12 + 2m cycles", "        .area   _CODE"]
    out += ["        nop"] * 60
    out += ["spk_sled_end:", "        rts", ""]
    # jk build ($B5F9 replacement): a0_k = D_k - p_k into a stable array (the Atari pair bytes are scratch
    # on odd frames, spec 7a)
    out += ["; ---- jk build (even frames, after road_accumulate): a0_k = D_k - p_k, p_k = zp $E5-2k",
            "_spk_jk_build::"]
    assert len(set(lay.D[:51])) == 1, "jk build assumes one D"
    # a0 192..255 = negative (see scroll_tables); p_k > D + 64 clamps to 192
    out += ["        ldx     #32", "        ldy     #0", "1$:"]
    for s in range(3):
        out += [f"        lda     #{lay.D[0]}", "        sec", f"        sbc     *0x{0xE5 - 34 * s - 32:02X},x",
                f"        bcs     {s + 2}$", "        cmp     #192", f"        bcs     {s + 2}$", "        lda     #192", f"{s + 2}$:", f"        sta     _spk_jk+{17 * s},y"]
    out += ["        iny", "        dex", "        dex", "        bpl     1$"]
    out += ["        rts", ""]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- tables
def scroll_tables():
    tx, tc, tn = [], [], []
    for a in range(256):
        s = L.scroll_x(a - 256 if a >= 192 else a)   # jh < 192; 192.. = road past D
        tx.append(s & 0xFF)
        tc.append((s >> 3) & 0x1F)
        tn.append(0x04 if s & 0x100 else 0x00)
    return tx, tc, tn


def atari_tables(mem) -> str:
    def blk(name, a, n):
        return f"{name}::\n" + db(mem[a:a + n])
    return "\n".join([
        "; Atari tables read by road_geometry $AF85 / road_accumulate $B1E6 (copied from the memory image)",
        blk("_T0800", 0x0800, 256),            # pos_delta_tab (page-aligned: first in _SPKTAB after the 3 tables)
        blk("_T9377", 0x9377, 256),            # tab_9377 / seg_end_tab $9378 / curve_inc_tab $9380
        blk("_T10B9", 0x10B9, 64),
        blk("_T1463", 0x1463, 128),            # curve_entry_tab (+8k)
        blk("_T9072", 0x9072, 32),             # seg_line_tab
    ])


# --------------------------------------------------------------------------- stream
def geometry_expect(rec, mem0) -> tuple[int, list[int]]:
    m = bytearray(mem0)
    m[0:0x100] = rec["zg"]
    ptr = rec["zg"][9] | rec["zg"][10] << 8
    m[ptr:ptr + 8] = rec["p09"]
    rm.geometry(m)
    rm.accumulate(m)
    return m[0x7C], [m[0xE5 - 2 * k] for k in range(51)]


def generate(names: list[str], rule: str = "ref", contrast: bool = True) -> None:
    lay = L.Layout(names)
    nes_rgb, a2n = L.palette_maps()
    rows = L.build_rows(lay, L.BITMAP_BIN.read_bytes())
    recs_c = [L.band_colour_counts(r, a2n) for k, r in enumerate(L.frames(names)) if k % 8 == 0]
    _, zones = L.zone_split(a2n, recs_c)
    zcol = L.ZoneColours(a2n, zones, rule, contrast=contrast)
    order, nt, nts, t1000, used1000 = build_nametables(lay, rows, zones)
    tx, tc, tn = scroll_tables()
    doc0 = load(L.ROOT / "tests" / "data" / f"road_trace_{names[0]}.json.gz")
    mem0 = base_memory(doc0)
    var = L.var_table()
    GEN.mkdir(parents=True, exist_ok=True)

    # ---- stream
    st = bytearray()
    index = []
    prev_pal = None
    prev_hz = None
    started = set()
    nfr = 0
    geo_bad = 0
    for rec in L.frames(names):
        tr = rec["trace"]
        if tr not in started:
            if rec["odd"]:
                continue                       # start every trace on an even frame (p_k computed)
            started.add(tr)
            prev_pal = prev_hz = None
            zcol.reset()
        pal = L.frame_palette(rec, a2n, zones, zcol(rec))
        base = [pal["bd"]] + pal["p0"] + [pal["zones"][0][0], pal["zones"][0][2]]     # bd, P0, ground, road
        zc = [z[1] for z in pal["zones"]]                                            # zone band colours
        palb = (base, zc)
        hz = (rec["hz_lo"], rec["hz_fine"])
        flags = (0x80 if rec["odd"] else 0) | (0x20 if hz != prev_hz else 0)
        if prev_pal is None or base != prev_pal[0]:
            flags |= 0x40
        if prev_pal is None or zc != prev_pal[1]:
            flags |= 0x10
        st.append(flags)
        exp = None
        if not rec["odd"]:
            zg = rec["zg"]
            p7c, ps = geometry_expect(rec, mem0)
            if ps != rec["p"]:
                geo_bad += 1
            ck = (p7c + sum(ps)) & 0xFF
            st += bytes([zg[0x5E], zg[0x60], zg[0x6D], rec["p09"][0], ck])
            exp = ps
        else:
            st.append(rec["zd"][0x2B])
        if flags & 0x20:
            st += bytes(hz)
        if flags & 0x40:
            st += bytes(base)
        if flags & 0x10:
            st += bytes(zc)
        prev_pal, prev_hz = palb, hz
        jk = [(lay.D[k] - rec["p"][k]) & 0xFF for k in range(51)]
        jh = lay.a0_live(rec, 70)
        index.append({"n": nfr, "trace": tr, "i": rec["i"], "odd": rec["odd"], "jk": jk, "jh": jh,
                      "phase": (rec["zd"][0x2B] >> 4) & 15})
        nfr += 1
    st.append(0x01)                            # end: loop
    if geo_bad:
        raise SystemExit(f"model geometry+accumulate differs from the traced p_k on {geo_bad} frames")

    # ---- data
    a2n_lut = [int(a2n[k]) for k in range(128)]
    d = [";", "; spk_data.s - GENERATED by tools/spike_a_gen.py (do not edit)", ";",
         "        .module spk_data",
         "        .globl  _spk_chr0, _spk_chr0_len, _spk_chr1, _spk_nt0, _spk_nt1, _spk_var, _spk_a2n",
         "        .globl  _spk_TX, _spk_TC, _spk_TN, _T0800, _T9377, _T10B9, _T1463, _T9072",
         "; ---- page-aligned tables (build places _SPKTAB on a page): TX, TC, TN, T0800, VAR",
         "        .area   _SPKTAB",
         "_spk_TX::", db(tx), "_spk_TC::", db(tc), "_spk_TN::", db(tn),
         "_spk_var::            ; VAR[phase][s]: $80 = centre-line step s on (64-byte stride)",
         db(sum((v + [0] * (64 - len(v)) for v in var), [])),
         atari_tables(mem0),
         "        .area   _SPKDATA",
         "_spk_a2n::            ; Atari colour >> 1 -> NES colour (tests/data/palette_map.json)", db(a2n_lut),
         f"_spk_chr0_len::  .dw {len(order) * 16}",
         "_spk_chr0::           ; road + horizon tiles, $0000 table", db(b"".join(order)),
         "_spk_chr1::           ; $1000 table from tile $C0: label font, sprite-0 tile $FE, BG hit tile $FF", db(t1000),
         "_spk_nt0::", db(nts[0]), "_spk_nt1::", db(nts[1]), ""]
    (GEN / "spk_data.s").write_text("\n".join(d), encoding="utf-8")
    (GEN / "spk_kernel.s").write_text(kernel_asm(lay), encoding="utf-8")
    (GEN / "spk_stream.s").write_text(
        "; spk_stream.s - GENERATED by tools/spike_a_gen.py: per trace frame: flags (bit7 odd, bit5 horizon,\n"
        "; bit6 base palette, bit4 zone colours, $01 = end), even: $5E $60 $6D $BB ck(p_k+$7C), odd: $2B;\n"
        "; horizon: $0A0F $07; base: backdrop, P0 x3, ground, road; zones: 3 band colours (NES colours)\n"
        "        .module spk_stream\n        .globl  _spk_stream\n        .area   _SPKSTREAM\n_spk_stream::\n"
        + db(st) + "\n", encoding="utf-8")
    hdr = ["/* spk_gen.h - GENERATED by tools/spike_a_gen.py (do not edit) */", "#ifndef SPK_GEN_H", "#define SPK_GEN_H",
           f"#define SPK_CHR0_TILES {len(order)}u", f"#define SPK_FONT_BASE 0x{L.FONT_BASE:02X}u",
           f"#define SPK_CHR1_BYTES {len(t1000)}u", f"#define SPK_TOP_SCROLL_Y {L.TOP_SCROLL_Y}u",
           f"#define SPK_CTRL_TOP 0x{CTRL_TOP:02X}u", f"#define SPK_KH {lay.KH}u", f"#define SPK_FRAMES {nfr}u",
           f"#define SPK_STREAM_BYTES {len(st)}u", "#endif", ""]
    (GEN / "spk_gen.h").write_text("\n".join(hdr), encoding="utf-8")
    (GEN / "spk_index.json").write_text(json.dumps({"traces": names, "zones": zones, "frames": index,
                                                    "chr0_tiles": len(order), "used1000": used1000}) + "\n",
                                        encoding="utf-8")
    print(f"gen: {len(order)} road/horizon tiles, stream {len(st)} bytes for {nfr} frames, zones {zones}, "
          f"geometry model == traced p_k on all even frames")
