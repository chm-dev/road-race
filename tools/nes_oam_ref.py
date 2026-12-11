#!/usr/bin/env python3
"""Stage 5 step 3 milestone 2 + 2b: bit-exact Python REFERENCE of the NES OAM build for TRAFFIC (7 bands), CLOUDS (horizon
objects) and the ROADSIDE object, using ONLY the generated tables (spr_m2.s, spr_rs.s; tools/nes_sprite_chr.py gen --out DIR)
and integer arithmetic.  The 6502 builders (bank 4: traffic / clouds, bank 5: roadside) mimic `Builder` byte for byte.
Formats and algorithm: docs/STAGE5_M2_FORMAT.md, docs/STAGE5_M2B_FORMAT.md.

  python -I tools/nes_oam_ref.py check [--tables DIR] [--json f] [--rs-at 0|3] [--no-rs]  # 11,300 captured displays vs the Atari model
  python -I tools/nes_oam_ref.py place                    # roadside placement ($B30F-$B3C8) rule vs the live $2D / $2E
  python -I tools/nes_oam_ref.py pf                       # front priority test on the shot displays

API (also used by the check):
    T = Tables(dir)                          # parses spr_m2.s (a mini assembler: .db with <label / >label)
    b = Builder(T)                           # holds the OAM shadow (256 B) and the palette shadow (25 B, +0..+24)
    b.rsT = RsTables(dir / "spr_rs.s")       # enables the roadside (placement port + builder)
    b.odd_pass(zp) -> Result                 # roadside colour demand + traffic + clouds + palettes 1, 3, 0 (zp = ZP after the odd logic)
    b.even_pass(zp) -> Result                # clouds only (palette CLOUD_PAL)
    b.rs_port(zp, prev_even_zp); b.roadside(zp)   # even logic frames: RAM rs_dst, OAM 31-36
    b.rs_place(zp, prev_even_zp, sizem)      # as rs_port plus the $2D / $2E the NES placement port computes
    Result.oam: bytes of slots [TRAFFIC0, TRAFFIC0 + 16) and [CLOUD0, CLOUD0 + 6); Result.pal: {shadow index: value}
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TABLES = ROOT / "src" / "nes" / "gen"

TR0, TR_N = 15, 16                 # traffic region: OAM slots 15-30, band k at TR_SLOT[k] (+ its sprite count)
TR_SLOT = (0, 3, 6, 8, 10, 12, 14)
TR_CAP = (3, 3, 2, 2, 2, 2, 2)
RS0, RS_N = 31, 6                  # roadside region (slots 34-36 stay hidden: n <= 3)
CL0, CL_N = 37, 6                  # clouds: 2 objects x 3 sprites
HIDE_Y = 0xF0
PAL_ORDER = (1, 3, 0)              # sprite palettes the band hands out (2 = player car); shadow base = 13 + 3 * p
PAL_BASE = {p: 13 + 3 * p for p in range(4)}
FB_MODE = "hue"                    # palette fallback rule (see Builder.alloc)
CLOUD_PAL = 1                      # clouds: pixel value 3 -> entry 3 of this palette (shadow +18), no entry-1 demand
RS_AT = 0                          # the roadside colour is demanded (every odd pass) before band RS_AT.  0 = first demand =
                                   # always palette 1, so the odd pass never has to patch OAM 31-36 (--rs-at 3: the
                                   # alternative with a patch, docs/STAGE5_M2B_FORMAT.md)
Y_SKIP = 177                       # OAM Y >= 177: the object starts below NES line 177 (dashboard / dummies): not built


# ----------------------------------------------------------------------------- tables from the .s
class Tables:
    BASE = 0x8000

    def __init__(self, d: Path = DEFAULT_TABLES):
        text = (Path(d) / "spr_m2.s").read_text()
        items = []                              # (label or None, [tokens])
        lab = None
        for ln in text.splitlines():
            ln = ln.split(";")[0].strip()
            if not ln:
                continue
            m = re.match(r"^([A-Za-z_]\w*)::?\s*(.*)$", ln)
            if m:
                items.append((m.group(1), None))
                ln = m.group(2).strip()
                if not ln:
                    continue
            if ln.startswith(".db"):
                items.append((None, [t.strip() for t in ln[3:].split(",")]))
        sym, off = {}, 0
        for lab, toks in items:
            if lab:
                sym[lab] = off
            else:
                off += len(toks)
        mem = bytearray()
        for lab, toks in items:
            if lab:
                continue
            for t in toks:
                if t.startswith("<"):
                    mem.append((self.BASE + sym[t[1:]]) & 255)
                elif t.startswith(">"):
                    mem.append((self.BASE + sym[t[1:]]) >> 8)
                else:
                    mem.append(int(t, 16))
        self.mem, self.sym = bytes(mem), sym
        g = lambda name, n: self.mem[sym[name]:sym[name] + n]
        self.shp_lo, self.shp_hi = g("_spr_shp_lo", 128), g("_spr_shp_hi", 128)
        self.cloud_dl = g("_spr_cloud_dl", 6)
        self.hg, self.c3_day, self.c3_night = g("_spr_hg", 8), g("_spr_c3_day", 8), g("_spr_c3_night", 8)
        self.c2, self.cloud_col = g("_spr_c2", 64), g("_spr_cloud_col", 3)
        self.xn_lo, self.xn_hi = g("_spr_xn_lo", 256), g("_spr_xn_hi", 256)
        self.fb = g("_spr_fb", 256)
        self.a2n_dk = g("_spr_a2n_dk", 128)
        self.size = len(self.mem)

    def desc(self, ptr: int) -> bytes:
        o = ptr - self.BASE
        return self.mem[o:o + 12]

    def xn(self, h: int) -> int:
        v = self.xn_lo[h] | self.xn_hi[h] << 8
        return v - 0x10000 if v & 0x8000 else v


def _row_tab() -> bytes:
    """tab_145C (128 B, the Atari band table the placement port reads): row = tab[(($2C >> 1) & $78) | ($6B & 7)]."""
    import atari_sprite_model as sm
    return bytes(sm.IMAGE[0x145C:0x145C + 128])


ROW_TAB = _row_tab()
RS_NTYPE = 9
RS_NAPP = 7                       # approach 0-6 are drawn (6 = the far dot); the placement can produce more, never seen
RS_Y_SKIP = Y_SKIP


def asm_db(path: Path, base: int = 0x8000):
    """Mini assembler: `label::` + `.db` lines -> (bytes, {label: offset}); `<label` / `>label` as in Tables."""
    items = []
    for ln in Path(path).read_text().splitlines():
        ln = ln.split(";")[0].strip()
        if not ln:
            continue
        m = re.match(r"^([A-Za-z_]\w*)::?\s*(.*)$", ln)
        if m:
            items.append((m.group(1), None))
            ln = m.group(2).strip()
            if not ln:
                continue
        if ln.startswith(".db"):
            items.append((None, [t.strip() for t in ln[3:].split(",")]))
    sym, off = {}, 0
    for lab, toks in items:
        if lab:
            sym[lab] = off
        else:
            off += len(toks)
    mem = bytearray()
    for lab, toks in items:
        if lab:
            continue
        for t in toks:
            mem.append(((base + sym[t[1:]]) & 255) if t.startswith("<") else ((base + sym[t[1:]]) >> 8) if t.startswith(">") else int(t, 16))
    return bytes(mem), sym


class RsTables:
    """The bank-5 roadside tables (spr_rs.s, docs/STAGE5_M2B_FORMAT.md): per class a 126-byte index
    ((type * 7 + approach) * 2 + parity) -> record; records in 5 parallel arrays; copies of _spr_hg / _spr_xn_*."""

    def __init__(self, path: Path = DEFAULT_TABLES / "spr_rs.s"):
        mem, sym = asm_db(path)
        g = lambda name, n: mem[sym[name]:sym[name] + n]
        self.idx = [g(f"_rs_idx{c}", 126) for c in range(3)]
        n = sym["_rs_t0"] - sym["_rs_f"]
        self.a, self.f, self.t = g("_rs_a", n), g("_rs_f", n), [g("_rs_t0", n), g("_rs_t1", n), g("_rs_t2", n)]
        self.nrec, self.size = n, len(mem)
        self.hg, self.xn_lo, self.xn_hi = g("_rs_hg", 8), g("_rs_xn_lo", 256), g("_rs_xn_hi", 256)
        self.path = Path(path)

    def xn(self, h: int) -> int:
        v = self.xn_lo[h] | self.xn_hi[h] << 8
        return v - 0x10000 if v & 0x8000 else v

    def record(self, c: int, typ: int, app: int, par: int):
        """(n, t0, x0, snapped, [(OAM tile, attr flip bits $40/$80)]) of a shape, or None when the index says empty."""
        r = self.idx[c][(typ * RS_NAPP + app) * 2 + par]
        n = self.f[r] >> 6
        if n == 0:
            return None
        ents = [(self.t[i][r], ((self.f[r] >> (2 * i)) & 3) << 6) for i in range(n)]
        return n, self.a[r] & 15, (self.a[r] >> 4) & 7, bool(self.a[r] & 0x80), ents


def load_a2n():
    """Atari colour >> 1 -> NES colour: the ROM's _rd_a2n (tests/data/palette_map.json through spike_a_layout)."""
    import spike_a_layout as L
    _, a2n = L.palette_maps()
    a2n = [int(v) for v in a2n]
    noi = ROOT / "roms" / "road_race.noi"
    rom = ROOT / "roms" / "road_race.nes"
    note = "rom not checked"
    if noi.exists() and rom.exists():
        sym = {}
        for line in noi.read_text().splitlines():
            p = line.split()
            if len(p) == 3 and p[0] == "DEF":
                sym[p[1]] = int(p[2], 16)
        if "_rd_a2n" in sym:
            data = rom.read_bytes()
            nb = data[4]
            a = sym["_rd_a2n"]
            if a >= 0xC000:
                off = 16 + (nb - 1) * 0x4000 + (a - 0xC000)
                note = "matches ROM _rd_a2n" if list(data[off:off + 128]) == a2n else "DIFFERS from ROM _rd_a2n"
    return a2n, note


# ----------------------------------------------------------------------------- the builder
def nes_dist(a: int, b: int) -> int:
    """Fallback distance between two NES colours: hue steps (circular, 12 chromatic hues, grey / black = no hue) * 4 +
    luma steps.  The nearest loaded colour wins, ties to the earlier palette."""
    def hue(c):
        h = c & 15
        return h if 1 <= h <= 12 else None
    ha, hb = hue(a), hue(b)
    if ha is None and hb is None:
        dh = 0
    elif ha is None or hb is None:
        dh = 6
    else:
        d = abs(ha - hb)
        dh = min(d, 12 - d)
    return dh * 4 + abs((a >> 4) - (b >> 4))


def hue_dist(a: int, b: int) -> int:
    """nes_dist without the luma term = the 16 x 16 table `spr_fb[hue_a * 16 + hue_b]` of the 6502 form (hue classes: 1-12
    chromatic on a circle, 0 and 13-15 = no hue)."""
    return nes_dist(a & 15, b & 15)


class Result:
    def __init__(self):
        self.oam = bytearray()
        self.pal = {}
        self.stats = Counter()
        self.sprites = []          # emitted sprites: (slot, y, tile, attr, x, kind, band)
        self.culled = []           # (kind, band, y, x16)
        self.fb_dist = []
        self.ytrue = []
        self.objs = []             # per object dict (band, G, Y, n, pal, fallback, colour wanted / got)


class Builder:
    def __init__(self, T: Tables, a2n=None):
        self.T = T
        self.a2n = a2n if a2n is not None else load_a2n()[0]
        self.oam = bytearray([HIDE_Y, 0, 0, 0] * 64)   # the 64-entry OAM shadow (all hidden); hidden slots only get their Y byte written
        self.shadow = bytearray(25)               # palette shadow +0..+24 (only owned bytes touched)
        self.prev_pal = PAL_ORDER[0]              # palette of the previous traffic object (fallback 'prev')
        self.rs_pal = PAL_ORDER[0]                # palette of the roadside demand (constant 1 while RS_AT = 0)
        self.cloud_pal = CLOUD_PAL                # palette of the horizon objects (fixed)
        self.rsT = None                           # RsTables: roadside build enabled when set (docs/STAGE5_M2B_FORMAT.md)
        self.rs_dst = 0                           # RAM `rs_dst`: Atari missile line of the shape's row 0 (0 = nothing placed / hidden)
        self.rs_known = False                     # reference only: False until the first placement / hide event (state unknown)
        self.rs_patch_on = RS_AT != 0             # only with RS_AT != 0: the odd pass rewrites the palette bits of OAM 31-36
        self.rs_x = 0                             # $2D / $2E as the NES placement port leaves them (rs_place; the builder
        self.rs_app = 0                           # itself reads them from zp)

    # --- colour helpers
    def nes(self, atari: int, day: bool, dk: bool = False, hazard: bool = False) -> int:
        if dk:
            v = self.T.a2n_dk[atari >> 1]          # D42: darker day car colours (not the snow night)
            # ob_resolve: $00 is the road's grey - a hazard object in it would be invisible -> light grey $10
            return 0x10 if hazard and v == 0x00 else v
        if atari & 0xFE == 0 and day:
            return 0x2D                           # D38: day Atari $00 -> grey $2D, black only at night
        return self.a2n[atari >> 1]

    # --- one 4-byte OAM entry
    def put(self, slot, y, tile, attr, x):
        o = slot * 4
        self.oam[o:o + 4] = bytes((y & 255, tile & 255, attr & 255, x & 255))

    def hide(self, slot):
        self.oam[slot * 4] = HIDE_Y

    def sprites_of(self, res, kind, band, desc, y, x16, pal, prio, slot0, cap):
        """The `cap` sprite slots of one object (slot0 ..): sprite i of the descriptor or hidden."""
        n = desc[0]
        assert n <= cap
        got = 0
        for i in range(cap):
            slot = slot0 + i
            if i < n:
                dx, tile, fl = desc[3 + 3 * i:6 + 3 * i]
                xs = x16 + dx
                if 0 <= xs <= 255:
                    self.put(slot, y, tile, fl | prio | pal, xs)
                    res.sprites.append((slot, y, tile, fl | prio | pal, xs, kind, band))
                    got += 1
                    continue
                res.culled.append((kind, band, y, xs))
                res.stats["clipped"] += 1
            self.hide(slot)
            res.stats["hidden"] += 1
        return got

    def alloc(self, slots, want, res, car_col=None, one_colour=False):
        """slots: the 3 NES colours (None = free) of PAL_ORDER.  Returns (palette index p, fallback?).
        Loaded colour -> its palette; free slot -> take it; otherwise the FALLBACK (FB_MODE):
          'hue'     [default] the loaded colour of the nearest hue (spr_fb table, ties to the earlier palette) of the 3 loaded
                    colours (+ the car palette 2 for one-colour objects)
          'nearest' as 'hue' with the luma step added (nes_dist; reference only: costs ~2x the cycles)
          'prev'    the palette of the previous traffic object in band order (slot 0 for the first)  [~15 cycles, worse]
        `one_colour` objects (clouds, roadside: pixel value 1 only) may also fall back to palette 2 (entry 1 = the car's P0
        colour, car_col); a traffic car must not (its body pixel value 2 would be the car's $86)."""
        for i, c in enumerate(slots):
            if c == want:
                return PAL_ORDER[i], False
        for i, c in enumerate(slots):
            if c is None:
                slots[i] = want
                return PAL_ORDER[i], False
        res.stats["fallback"] += 1
        if FB_MODE == "prev":
            p = self.prev_pal
            col = car_col if p == 2 else slots[PAL_ORDER.index(p)]
        else:
            cand = [(slots[i], PAL_ORDER[i]) for i in range(3)]
            if one_colour and car_col is not None:
                cand.append((car_col, 2))
            dist = nes_dist if FB_MODE == "nearest" else (lambda a, b: self.T.fb[((a & 15) << 4) | (b & 15)])   # "hue": spr_fb
            best = min(range(len(cand)), key=lambda i: (dist(cand[i][0], want), i))
            col, p = cand[best]
        res.fb_dist.append(nes_dist(col, want))
        return p, True

    # --- clouds (both passes)
    def clouds(self, zp, res):
        T = self.T
        fog = zp[0x30] == 0x0E
        for k in range(2):
            h = (zp[0x31] + (0x70 if k else 0)) & 255
            kind = 1 + (h & 1) if fog else 0
            d = T.desc(T.cloud_dl[kind] | T.cloud_dl[3 + kind] << 8)
            y = (d[1] + k) & 255
            x16 = T.xn(h)
            self.sprites_of(res, "cloud", k, d, y, x16, self.cloud_pal, 0x20, CL0 + 3 * k, 3)
            res.stats["objects"] += 1

    def collect(self, res, regions):
        res.oam = bytearray()
        for s0, n in regions:
            res.oam += self.oam[4 * s0:4 * (s0 + n)]
        return res

    def even_pass(self, zp):
        res = Result()
        self.clouds(zp, res)
        res.stats["odd"] = 0
        return self.collect(res, [(CL0, CL_N)])

    @staticmethod
    def day_dk(zp) -> bool:
        """D42 condition of the traffic body (sob_dk): day, not the snow night."""
        return zp[0x42] != 0 and not (zp[0x42] == 6 and zp[0x30] == 0x0D)

    def rs_colour(self, atari: int, day: bool, dk: bool) -> int:
        """NES colour of the roadside object: the traffic body rule, except that by day it is never black: where
        _spr_a2n_dk gives $0F, Atari $00 (the oil slick: $00 grey is the road itself) takes $2D, the other greys
        ($22 < $10) take $00 and $10 / $C0 take $09."""
        v = self.nes(atari, day, dk)
        if dk and v == 0x0F:
            v = 0x2D if atari == 0 else (0x00 if atari < 0x10 else 0x09)
        return v

    def rs_state(self, zp):
        """Palette demand of the roadside object: the NES colour of $22 (its Atari colour byte, night 4 is already in $22).
        Demanded on EVERY odd pass, whether or not an object is on screen ($2D): palette 1 entry 1 then never holds $0F or a
        car colour when an object appears on the following even frame (user rule: no black roadside by day)."""
        return self.rs_colour(zp[0x22], zp[0x42] != 0, self.day_dk(zp))

    # --- roadside (M2b): docs/STAGE5_M2B_FORMAT.md
    def rs_port(self, zp, prev_zp):
        """What the NES placement port must leave behind for the builder (RAM `rs_dst`), derived from the Atari code
        $B280-$B3C8 on an EVEN logic frame (zp = state after it; prev_zp = state after the previous even logic frame or None):
          tune frame ($5D != 0)           nothing ran: unchanged
          new object ($6B fell by 2)      $B29E clears missile lines 156-184: the old object is gone (rs_dst = 0)
          fog and row >= $54              $2D = 0: hidden (rs_dst = 0)
          row == 0                        no placement: the old object stays where it was (rs_dst unchanged)
          else                            rs_dst = $B4 - row (the missile line of the shape's row 0)
        Returns 'tune' / 'new' / 'hide' / 'keep' / 'place'."""
        if zp[0x5D]:
            return "tune"
        new = prev_zp is not None and ((prev_zp[0x6B] - zp[0x6B]) & 255) == 2
        ev = "keep"
        if new:
            self.rs_dst = 0
            ev = "new"
        row = ROW_TAB[(((zp[0x2C] >> 1) & 0x78) | (zp[0x6B] & 7))]
        if zp[0x30] == 0x0E and row >= 0x54:
            self.rs_dst, ev = 0, "hide"
        elif row:
            self.rs_dst, ev = (0xB4 - row) & 255, "place"
        if ev != "keep" or new:
            self.rs_known = True
        return ev

    def rs_place(self, zp, prev_zp, sizem: int):
        """The NES placement port _rs_place ($B30F-$B3C8 without the missile copy): rs_dst (as rs_port) plus rs_x ($2D) and
        rs_app ($2E).  Inputs: $2C $6B $30 $21 $5D $7B and $7B + (row & $FE) (road pair positions), sizem = $9F58."""
        ev = self.rs_port(zp, prev_zp)
        if ev == "tune":
            return ev
        row = ROW_TAB[(((zp[0x2C] >> 1) & 0x78) | (zp[0x6B] & 7))]
        if zp[0x30] == 0x0E and row >= 0x54:
            self.rs_x, self.rs_app = 0, 6
            return ev
        if row == 0:
            return ev
        self.rs_app = row >> 4
        push, ty = row >> 2, row & 0xFE
        pair = zp[0x7B + ty]
        if zp[0x21] == 0:                                   # $B379
            v = (((ty >> 1) ^ 0x3F) + 0x19 & 0xFF) + pair
        elif zp[0x7B] & 0x80:                               # $B366
            s = ((0x60 - row) & 0xFF) + 0x30
            s = (s & 0xFF) + (push ^ 0x1F)
            v = (s & 0xFF) + pair + (s >> 8)
        else:                                               # $B35D
            v = push + 4 + pair
            assert v & 0xFF, "$B364 fall-through (never reached)"
        x = v & 0xFF
        if self.rs_app < 2 and sizem:                       # $B3C0: sizem_tab[$2E]; entries 2-5 are 0, approach 6 skips
            x = (x - 4) & 0xFF
        self.rs_x = x
        return ev

    def rs_class(self, zp) -> int:
        return {0xFF: 0, 6: 1, 7: 2}[self.rsT.hg[zp[0x32] & 7]]

    def rs_hide_all(self):
        for i in range(RS_N):
            self.hide(RS0 + i)

    def roadside(self, zp, res=None, pal=None):
        """Build OAM 31-36 from the persistent state (zp $21 $2D $2E $30 $32, RAM rs_dst, palette rs_pal).  Sprites are in
        FRONT of the background (attr bit 5 clear, D38).  Returns a dict with what happened (the reference of the check)."""
        info = {"built": 0, "why": None, "clipped": 0}
        self.rs_hide_all()
        typ, x, app = zp[0x21], zp[0x2D], zp[0x2E]
        if not self.rs_dst:
            info["why"] = "empty"
        elif not x:
            info["why"] = "x0"
        elif app >= RS_NAPP or typ >= RS_NTYPE:
            info["why"] = "app_or_type_out_of_range"
        elif typ >= 3 and zp[0x30] - 6 != typ:
            info["why"] = "type_not_in_set"
        else:
            rec = self.rsT.record(self.rs_class(zp), typ, app, x & 1)
            if rec is None:
                info["why"] = "empty_shape"
            else:
                n, t0, x0, snapped, ents = rec
                y = (self.rs_dst - 8 + t0) & 255
                info.update(n=n, t0=t0, x0=x0, snapped=snapped, y=y, ents=ents)
                if y >= RS_Y_SKIP:
                    info["why"] = "below_band"
                else:
                    x16 = self.rsT.xn(x & (0xFE if snapped else 0xFF))
                    p = self.rs_pal if pal is None else pal
                    for i, (tile, fl) in enumerate(ents):
                        xs = x16 + x0 + 8 * i
                        if 0 <= xs <= 255:
                            self.put(RS0 + i, y, tile, fl | p, xs)
                            info["built"] += 1
                            if res is not None:
                                res.sprites.append((RS0 + i, y, tile, fl | p, xs, "roadside", 0))
                        else:
                            info["clipped"] += 1
                            if res is not None:
                                res.culled.append(("roadside", 0, y, xs))
        return info

    def rs_patch(self):
        """Only with RS_AT != 0 (not the specified design).  Odd pass tail: the palette index of the roadside demand may have changed: rewrite bits 0-1 of the attributes of
        the roadside sprites that are on screen (Y != $F0)."""
        for i in range(RS_N):
            o = (RS0 + i) * 4
            if self.oam[o] != HIDE_Y:
                self.oam[o + 2] = (self.oam[o + 2] & 0xFC) | self.rs_pal

    def rs_bytes(self) -> bytes:
        return bytes(self.oam[4 * RS0:4 * (RS0 + RS_N)])

    def odd_pass(self, zp, cloud_zp=None, rs="state", build_clouds=True):
        """Roadside colour demand + traffic (all 7 bands) + clouds + the palettes.  zp: zero page after the odd logic ($00
        $02 $22 $30 $32 $42 $43-$49 $4C-$52 $53-$59 $62-$68).  rs: "state" (demand from $22), None (no roadside;
        statistics only) or an NES colour.  cloud_zp: the zero page whose $31 the clouds use (default zp)."""
        T = self.T
        res = Result()
        rs_col = self.rs_state(zp) if rs == "state" else rs
        z32 = zp[0x32]
        day = zp[0x42] != 0
        night = z32 == 0 and zp[0x00] < 4
        hg = T.hg[z32 & 7]
        t30 = zp[0x30]
        if t30 == 0x0E or (t30 == 0x0D and zp[0x42] == 6):
            c3 = 4
        else:
            c3 = (T.c3_day if day else T.c3_night)[z32 & 7]
        dk = day and not (zp[0x42] == 6 and t30 == 0x0D)
        c3n = self.nes(c3, day, dk)
        car_col = 0x2D if day and not dk else self.a2n[1]                      # M1 _oam_car: palette 2 entry 1 (P0 colour)
        blink = ((zp[0x02] - 1) & 2) != 0
        slots = [None, None, None]
        self.prev_pal = PAL_ORDER[0]
        res.stats["day"] = int(day)
        ccol = T.cloud_col[0 if day else 1] if t30 != 0x0E else T.cloud_col[2]
        def demands(k):
            if k == RS_AT and rs_col is not None:                   # roadside demand (built elsewhere)
                p, fb = self.alloc(slots, rs_col, res, car_col, True)
                self.rs_pal = p
                res.objs.append({"kind": "roadside", "pal": p, "want": rs_col, "fallback": fb, "dist": res.fb_dist[-1] if fb else 0})
        for k in range(7):
            demands(k)
            s0 = TR0 + TR_SLOT[k]
            x = zp[0x43 + k]
            d = None
            if x:
                if hg != 0xFF:
                    G = hg
                else:
                    G = ((zp[0x4C + k] - 0x97) >> 1) + (3 if night else 0)
                    G &= 7
                bidx = 7 if (k == 0 and G == 1 and blink) else k
                idx = G * 16 + (x & 1) * 8 + bidx
                d = T.desc(T.shp_lo[idx] | T.shp_hi[idx] << 8)
                ytrue = zp[0x53 + k] + (d[1] - 256 if d[1] >= 128 else d[1])      # the integer the 8-bit add must reproduce
                y = (zp[0x53 + k] + d[1]) & 255
                if d[0]:
                    res.stats["ywrap"] += int(not 0 <= ytrue <= 255)
                    res.ytrue.append((k, zp[0x53 + k], ytrue))
                if d[0] == 0 or y >= Y_SKIP:
                    d = None
            if d is None:
                for i in range(TR_CAP[k]):
                    self.hide(s0 + i)
                    res.stats["hidden"] += 1
                continue
            x16 = T.xn(x & d[2])
            vis = any(0 <= x16 + d[3 + 3 * i] <= 255 for i in range(d[0]))
            cap = TR_CAP[k]
            res.stats["objects"] += 1
            if not vis:                                             # every column off screen: no palette demand
                self.sprites_of(res, "traffic", k, d, y, x16, 0, 0, s0, cap)
                continue
            c1 = zp[0x62 + k] if z32 == 0 else T.c2[(z32 & 7) * 8 + k]
            want = self.nes(c1, day, dk, z32 != 0)          # hazard leg: ob_resolve lifts an invisible $00 to $10
            p, fb = self.alloc(slots, want, res, car_col)
            self.prev_pal = p
            self.sprites_of(res, "traffic", k, d, y, x16, p, 0, s0, cap)
            res.objs.append({"kind": "traffic", "band": k, "G": G, "idx": idx, "y": y, "n": d[0], "pal": p, "want": want,
                             "fallback": fb, "dist": res.fb_dist[-1] if fb else 0, "c1": c1, "day": day})
        demands(7)
        # palettes: entry 1 = the allocated colours (unused: $0F), entry 2 = COLPM3, entry 3 = COLPM3 except in CLOUD_PAL,
        # where it is the cloud colour
        for i, p in enumerate(PAL_ORDER):
            b = PAL_BASE[p]
            res.pal[b] = slots[i] if slots[i] is not None else 0x0F
            res.pal[b + 1] = c3n
            res.pal[b + 2] = ccol if p == CLOUD_PAL else c3n
        for a, v in res.pal.items():
            self.shadow[a] = v
        self.shadow[19:22] = bytes((car_col, self.a2n[0x86 >> 1] - (16 if dk else 0), self.a2n[0x86 >> 1] - (16 if dk else 0)))   # M1 _oam_car (decode only)
        res.c3n = c3n
        if build_clouds:
            self.clouds(cloud_zp if cloud_zp is not None else zp, res)
        if self.rsT is not None and self.rs_patch_on:
            self.rs_patch()
        return self.collect(res, [(TR0, TR_N), (CL0, CL_N)])


# ============================================================================= check against the Atari model
CLOUDS_EVEN_ONLY = False   # experiment: the odd pass leaves the cloud OAM entries to the even pass (budget option)
RS_ENABLE = True                  # roadside build + check (needs spr_rs.s from `nes_sprite_chr.py gen`)
RS_TABLES = None                  # None = <tables>/spr_rs.s
STATE = "zi"            # which zero page feeds the builders: zi = $B55B (input of the shape copy), zo = $B5EF (end of the PMG writes)


def check(tables: Path, json_out: Path | None, files=()) -> int:
    import atari_sprite_model as sm
    import nes_sprite_chr as C
    import spike_a_layout as L
    T = Tables(tables)
    RT = RsTables(RS_TABLES or Path(tables) / "spr_rs.s") if RS_ENABLE else None
    if RT is not None:
        assert RT.hg == T.hg and RT.xn_lo == T.xn_lo and RT.xn_hi == T.xn_hi, "bank-5 copies differ from bank 4"
    a2n, a2n_note = load_a2n()
    sky = [int(v) for v in L.sky_a2n(a2n)]
    car, car_ref, car_c, chosen, free, reserved = C.choose()
    slot_of_pair = {p: k for k, p in enumerate(free)}
    cost_obj, cost_spr, cost_clip, cost_hide, cost_fix = 225, 37, 33, 4, 80

    def tile_px(ck, tile, attr):
        lst = chosen[ck]["fixed"] + chosen[ck]["rest"]
        return C.apply_flip(lst[slot_of_pair[(tile - 1) >> 1]], attr & 0xC0)

    def cls_key(z):
        cl = {0xFF: "normal", 6: "p9D", 7: "p9F"}[T.hg[z[0x32] & 7]]
        return (cl, z[0x30] if 9 <= z[0x30] <= 0x0E else 9)

    def band_of_slot(s):
        return next(k for k in range(7) if TR0 + TR_SLOT[k] <= s < TR0 + TR_SLOT[k] + TR_CAP[k])

    def sprite_list(b, zd, objs, with_rs, rs_oam=False):
        """All OAM entries in slot order (car, 8 dummies, traffic, [roadside from the model], clouds)."""
        sp = []
        x16 = T.xn(zd[0x3F])
        for i in range(3):
            if 0 <= x16 + 8 * i <= 255:
                sp.append((4 + i, 162, "car", None, 0, x16 + 8 * i))
        for i in range(8):
            sp.append((7 + i, 179, "dummy", None, 0, 0))
        for s in range(TR0, TR0 + TR_N):
            y, tile, attr, x = b.oam[4 * s:4 * s + 4]
            if y < 0xEF:
                sp.append((s, y, "traffic2x" if s < TR0 + 6 and b.oam[4 * s + 3] is not None and band_of_slot(s) < 2 else "traffic",
                           tile, attr, x))
        if rs_oam:
            for s in range(RS0, RS0 + RS_N):
                y, tile, attr, x = b.oam[4 * s:4 * s + 4]
                if y < 0xEF:
                    sp.append((s, y, "roadside", tile, attr, x))
        if with_rs:
            k = RS0
            for o in objs:
                if o["kind"] != "roadside":
                    continue
                rows = sorted(l for l in o["rows"] if sm.visible_pixels(o, l))
                for s0 in range(rows[0], rows[-1] + 1, 16) if rows else ():
                    strip = [l for l in rows if s0 <= l < s0 + 16]
                    cols = {c for l in strip for h, _ in sm.visible_pixels(o, l) for c in sm.nes_cols(h)}
                    for e in sm.cover8(cols):
                        sp.append((k, s0 - 8, "roadside", None, 0, e))
                        k += 1
        for s in range(CL0, CL0 + CL_N):
            y, tile, attr, x = b.oam[4 * s:4 * s + 4]
            if y < 0xEF:
                sp.append((s, y, "cloud", tile, attr, x))
        sp.sort(key=lambda e: e[0])
        cnt, who, drawn = Counter(), defaultdict(list), []
        for e in sp:
            for rr in range(16):
                ln = e[1] + 1 + rr
                if ln > 239:
                    break
                cnt[ln] += 1
                who[ln].append(e[2])
                if cnt[ln] <= 8:
                    drawn.append((e, rr, ln))
        return cnt, who, drawn

    def ref_pic(b, ck, drawn):
        ref = {}
        for (slot, y, kind, tile, attr, x), rr, ln in drawn:
            if kind not in ("traffic", "traffic2x", "cloud") or ln > 177:
                continue
            t = tile_px(ck, tile, attr)
            for c in range(8):
                v = t[rr][c]
                if v and x + c < 256:
                    ref[(ln, x + c)] = (v, b.shadow[PAL_BASE[attr & 3] + v - 1], "cloud" if kind == "cloud" else "traffic", slot,
                                        attr & 3)
        return ref

    def rs_pic(b, ck, drawn, tot):
        """NES roadside pixels {(line, x): colour} of the OAM 31-36 entries that the hardware draws (8 per line)."""
        ref = {}
        for (slot, y, kind, tile, attr, x), rr, ln in drawn:
            if kind != "roadside" or ln > 179:
                continue
            t = tile_px(ck, tile, attr)
            for c in range(8):
                v = t[rr][c]
                if v and x + c < 256:
                    tot["rs_tile_pixel_value_not_1"] += int(v != 1)
                    ref[(ln, x + c)] = b.shadow[PAL_BASE[attr & 3] + v - 1]
        return ref

    def rs_truth(o, snap):
        """Model roadside pixels {(line, x)} (NES coordinates, every clock mapping into 0..255); snap: the shape is drawn from
        the even clock (the object starts at x & ~1)."""
        pic = {}
        sh = (o["x"] & 1) if snap else 0
        for ln in o["rows"]:
            for h, _ in sm.pixels(o, ln):
                for c in sm.nes_cols(h - sh):
                    pic[(ln - 7, c)] = 1
        return pic

    def model_pic(objs, zd, snap):
        """Model pixels on the NES screen: every colour clock that maps into NES x 0..255 (as host_oam_car.py), no
        visible-window filter.  snap: single-width traffic of a normal leg at the even clock (D35)."""
        pic = {}
        for o in objs:
            if o["kind"] == "roadside":
                continue
            o2 = dict(o)
            if snap and o["kind"] == "traffic" and sm.SIZE_MULT[o["size"]] == 1 and zd[0x32] == 0:
                o2["x"] = o["x"] & ~1
            for ln in o["rows"]:
                best = {}
                for h, layer in sm.pixels(o2, ln):
                    if h not in best or layer < best[h]:
                        best[h] = layer
                for h, layer in best.items():
                    col = o["colours"][layer if len(o["colours"]) > 1 else 0]
                    v = 1 + layer if o["kind"] == "traffic" else C.CLOUD_VALUE
                    for c in sm.nes_cols(h):
                        pic[(ln - 7, c)] = (v, col, o["kind"])
        return pic

    tot = Counter()
    bug_ex = defaultdict(list)
    h_line, h_line_rs, over8 = Counter(), Counter(), Counter()
    h_line_rom = Counter()
    ncol_hist = Counter()
    cost_odd, cost_even = Counter(), Counter()
    worst_odd = worst_even = worst_fb = (0, None)
    maxes = Counter()
    snapx = Counter()
    cover = Counter()
    yrange = {k: [999, -999, 999, -999] for k in range(7)}      # per band: min/max $53, min/max true Y (x != 0 objects built)
    fogstat = Counter()
    rs_stat = Counter()
    rs_cost, rs_nhist = Counter(), Counter()
    for path in sm.captures(list(files)):
        bA, bB = Builder(T, a2n), Builder(T, a2n)
        bN = Builder(T, a2n)                               # N: the odd pass never patches the roadside palette bits
        bB.rsT = bN.rsT = RT
        bN.rs_patch_on = False
        prev_even = None
        last_odd = None
        nrec = 0
        last = {}
        for r in sm.records(sm.load(path)):
            nrec += 1
            zd, zo = r["zd"], r["zo"]
            odd = bool(zo[0x2F] & 0x80) and "zi" in r
            tz = (r["zi"] if STATE == "zi" else zo) if odd else None
            cz = zd if STATE == "zi" else zo
            m = sm.mem_with(zd, r["pd"], r["s9b"], r["s9f"])
            lines_m = sm.dli_lines(m)
            allo = sm.pmg_objects(m, lines_m)
            objs = [o for o in allo if o["kind"] in ("traffic", "cloud0", "cloud1", "roadside")]
            day = zd[0x42] != 0
            model_rs = None
            rs_px = 0
            for o in objs:
                if o["kind"] == "roadside" and any(sm.visible_pixels(o, l) for l in o["rows"]):
                    model_rs = bA.rs_colour(o["colours"][0] & 0xFE, day, Builder.day_dk(zd))
                    rs_px += sum(len(sm.visible_pixels(o, l)) for l in o["rows"])
            if RT is not None and not (zo[0x2F] & 0x80):      # even logic frame: placement port + roadside builder (window A)
                for b_ in (bB, bN):
                    b_.rs_ev = b_.rs_port(zd, prev_even)
                    b_.rs_info = b_.roadside(zd)
                if zd[0x5D] == 0:
                    prev_even = zd
            if odd:
                last_odd = tz
            if last_odd is None:
                tot["skipped_no_odd_yet"] += 1
                continue
            if odd:
                resA = bA.odd_pass(last_odd, cz, rs=None, build_clouds=not CLOUDS_EVEN_ONLY)
                resB = bB.odd_pass(last_odd, cz, build_clouds=not CLOUDS_EVEN_ONLY)               # roadside demand from game state ($2D, $22)
                bN.odd_pass(last_odd, cz, build_clouds=not CLOUDS_EVEN_ONLY)
                last = {"A": resA, "B": resB}
                if zd[0x30] == 0x0E:
                    fogstat["fog_odd_passes"] += 1
                    fogstat["fog_band5or6_x_nonzero"] += int(any(last_odd[0x43 + k] for k in (5, 6)))
                    fogstat["fog_band5_6_type_nonzero_x_zero"] += int(any(last_odd[0x62 + k] and not last_odd[0x43 + k] for k in (5, 6)))
                tot["rs_demand_not_palette_1"] += int(any(o["kind"] == "roadside" and o["pal"] != 1 for o in resB.objs))
                tot["cloud_colour_black_by_day"] += int(Builder.day_dk(last_odd) and resB.pal[PAL_BASE[CLOUD_PAL] + 2] == 0x0F)
                for (k, ofs, yt) in resA.ytrue:
                    y_ = yrange[k]
                    y_[0], y_[1], y_[2], y_[3] = min(y_[0], ofs), max(y_[1], ofs), min(y_[2], yt), max(y_[3], yt)
                tot["ywrap_objects"] += resA.stats["ywrap"]
            else:
                resA, resB = bA.even_pass(cz), bB.even_pass(cz)
                bN.even_pass(cz)
            tot["displays"] += 1
            tot["odd" if odd else "even"] += 1
            # roadside palette demand (game state) vs the model's roadside on this display
            used = bB.rs_state(last_odd)
            rs_stat["displays"] += 1
            rs_stat["model_visible"] += int(model_rs is not None)
            rs_stat["demand_without_model_roadside"] += int(used is not None and model_rs is None)
            rs_stat["model_roadside_without_demand"] += int(used is None and model_rs is not None)
            rs_stat["colour_differs_both_present"] += int(used is not None and model_rs is not None and used != model_rs)
            rs_stat["state_now_differs_from_demand_used"] += int(bB.rs_state(zd) != used)
            anomaly = zd[0x32] == 0 and zd[0xBA:0xC1] != zd[0x62:0x69]   # half-done frame (RE doc section 5)
            tot["anomalous_displays_pixels_not_compared"] += int(anomaly)
            P, res_p, key_p = (bB, resB, "B") if RT is not None else (bA, resA, "A")     # the builder that matches the ROM
            cntA, whoA, drawnA = sprite_list(P, zd, objs, False)
            cntR, whoR, drawnR = sprite_list(P, zd, objs, True)
            mx = max((v for ln, v in cntA.items() if 62 <= ln <= 177), default=0)
            mxr = max((v for ln, v in cntR.items() if 62 <= ln <= 177), default=0)
            h_line[mx] += 1
            h_line_rs[mxr] += 1
            for ln, v in cntR.items():
                if v > 8 and 62 <= ln <= 177:
                    over8["+".join(sorted(set(whoR[ln]) - {"dummy"}))] += 1
            ck = cls_key(zd)
            ref_main = ref_pic(P, ck, drawnA)
            _, _, drawnN = sprite_list(bA, zd, objs, False)
            refA = ref_pic(bA, ck, drawnN)                          # without the roadside demand (statistics)
            _, _, drawnB = sprite_list(bB, zd, objs, False)
            refB = ref_pic(bB, ck, drawnB)
            exact, snapped = model_pic(objs, zd, False), model_pic(objs, zd, True)
            spans = [(y + 1, y + 16, xs, xs + 7, kind) for (kind, band, y, xs) in res_p.culled]
            fbP = {("t", o["band"]) if o["kind"] == "traffic" else o["kind"]: o for o in last[key_p].objs}

            def expect(b, key_val, builder):
                col = key_val[1] & 0xFE
                return sky[col >> 1] if key_val[2].startswith("cloud") else builder.nes(col, day, key_val[2] == "traffic" and day and not (zd[0x42] == 6 and zd[0x30] == 0x0D))     # D42
            for key in (set() if anomaly else set(ref_main) | set(snapped)):
                a, b = ref_main.get(key), snapped.get(key)
                ln, x = key
                if a and b:
                    tot["px_both"] += 1
                    if a[0] != b[0]:
                        tot["BUG_value"] += 1
                        bug_ex["value"].append((path.name, r["i"], key, a[:2], b[:3]))
                    elif a[1] != expect(a, b, P):
                        o = fbP.get("cloud" if a[2] == "cloud" else ("t", band_of_slot(a[3])))
                        if o and o["fallback"]:
                            tot["px_colour_fallback_" + a[2]] += 1
                            tot["px_colour_fallback_to_palette2"] += int(a[4] == 2)
                        else:
                            tot["BUG_colour"] += 1
                            bug_ex["colour"].append((path.name, r["i"], key, a, b))
                elif b:
                    sp = [s for s in spans if s[0] <= ln <= s[1] and s[2] <= x <= s[3]]
                    if sp:
                        tot["px_cull_whole_column_" + sp[0][4]] += 1
                    else:
                        tot["BUG_missing"] += 1
                        bug_ex["missing"].append((path.name, r["i"], key, b))
                else:
                    tot["BUG_extra"] += 1
                    bug_ex["extra"].append((path.name, r["i"], key, a))
            tot["px_model_total"] += len(snapped)
            wrongA = sum(1 for key, b in snapped.items() if key in refA and refA[key][1] != expect(refA[key], b, bA))
            wrongB = sum(1 for key, b in snapped.items() if key in refB and refB[key][1] != expect(refB[key], b, bB))
            rs_wrong = rs_px if any(o["kind"] == "roadside" and o["fallback"] for o in last["B"].objs) else 0
            tot["wrongcol_px_no_rs"] += wrongA
            tot["wrongcol_px_with_rs"] += wrongB + rs_wrong
            tot["wrongcol_rs_px"] += rs_wrong
            tot["roadside_px_model"] += rs_px
            diff = [k for k in set(snapped) | set(exact) if (snapped.get(k) or (0,))[0] != (exact.get(k) or (0,))[0]]
            snapx["px_differing_from_exact_placement"] += len(diff)
            snapx["displays_with_snap_diff"] += int(bool(diff))
            snapx["px_exact_model_total"] += len(exact)
            tot["disp_fallback_no_rs"] += last["A"].stats["fallback"] > 0
            tot["disp_fallback_with_rs"] += last["B"].stats["fallback"] > 0
            if odd:
                ncol_hist[len({o["want"] for o in last["B"].objs})] += 1
                for o in last["B"].objs:
                    tot["demands_" + o["kind"]] += 1
                    tot["demands_fallback_" + o["kind"]] += int(o["fallback"])
                    tot["fallback_chose_palette2_" + o["kind"]] += int(o["fallback"] and o["pal"] == 2)
                for o in resA.objs:
                    if o["kind"] == "traffic":
                        cover[o["idx"]] += 1
            # ----- cost model (docs/STAGE5_OAM_DESIGN.md 6.6)
            res = resA
            ob = res.stats["objects"]
            cost = (cost_fix if odd else 40) + cost_obj * ob + cost_spr * len(res.sprites) + cost_clip * res.stats["clipped"] \
                + cost_hide * res.stats["hidden"]
            (cost_odd if odd else cost_even)[cost // 100 * 100] += 1
            if odd and cost > worst_odd[0]:
                worst_odd = (cost, (path.name, r["i"], ob, len(res.sprites), res.stats["clipped"], res.stats["hidden"]))
            if not odd and cost > worst_even[0]:
                worst_even = (cost, (path.name, r["i"], ob, len(res.sprites), res.stats["clipped"], res.stats["hidden"]))
            if odd:
                fbc = cost + FB_CYCLES * resB.stats["fallback"]
                if fbc > worst_fb[0]:
                    worst_fb = (fbc, (path.name, r["i"], ob, len(res.sprites), resB.stats["fallback"]))
                maxes["objects_odd"] = max(maxes["objects_odd"], ob)
                maxes["sprites_odd"] = max(maxes["sprites_odd"], len(res.sprites))
                maxes["clipped_odd"] = max(maxes["clipped_odd"], res.stats["clipped"])
                maxes["fallbacks_odd_with_rs"] = max(maxes["fallbacks_odd_with_rs"], resB.stats["fallback"])
            if odd:
                tot["oddpass_fallback_with_rs"] += last["B"].stats["fallback"] > 0
                tot["oddpass_fallback_no_rs"] += last["A"].stats["fallback"] > 0
                tot["oddpass_total"] += 1
            # ----- M2b: roadside pixels (built OAM 31-36 + 8-per-line rule) against the model's missile object
            if RT is not None:
                o_rs = next((o for o in objs if o["kind"] == "roadside"), None)
                truth_any = o_rs is not None and any(70 <= ln <= 184 for ln in o_rs["rows"])
                for bb, pref, hard in ((bB, "rs_", True), (bN, "NP_rs_", False)):
                    if not bb.rs_known:
                        tot[pref + "state_unknown_displays"] += 1
                        continue
                    info = bb.rs_info
                    tot[pref + "displays"] += 1
                    tot[pref + "built_sprites"] += info["built"]
                    tot[pref + "disp_" + (info["why"] or "built")] += 1
                    cntS, whoS, drawnS = sprite_list(bb, zd, objs, False, True)
                    if hard:                                        # the ROM's whole band OAM: car, dummies, traffic, roadside, clouds
                        mxs = max((v for ln, v in cntS.items() if 1 <= ln <= 177), default=0)
                        h_line_rom[mxs] += 1
                    rsn = rs_pic(bb, ck, drawnS, tot)
                    truth = rs_truth(o_rs, bool(info.get("snapped"))) if truth_any else {}
                    car_px = {(ln - 7, c) for o in allo if o["kind"] == "car" for ln in o["rows"] for h, _ in sm.pixels(o, ln)
                              for c in sm.nes_cols(h)} if truth or rsn else set()
                    occl_t, occl_n = set(snapped) | car_px, set(refB) | car_px
                    col_t = bb.rs_colour(o_rs["colours"][0] & 0xFE, day, Builder.day_dk(zd)) if truth_any else None
                    if hard and Builder.day_dk(zd):
                        nb = sum(1 for v in rsn.values() if v == 0x0F)
                        if nb:      # black by day: only possible for one display, without a demand in the last odd pass
                            tot["BUG_rs_black_by_day" if bB.rs_state(zd) == bB.rs_state(last_odd) else "rs_px_black_by_day_stale_demand"] += nb
                            tot["rs_displays_black_by_day"] += 1
                    # culled sprites: recompute the x positions (the builder keeps only the emitted ones)
                    culled = []
                    if info.get("ents"):
                        x16 = RT.xn(zd[0x2D] & (0xFE if info["snapped"] else 0xFF))
                        for i in range(info["n"]):
                            xs = x16 + info["x0"] + 8 * i
                            if not 0 <= xs <= 255:
                                culled.append((info["y"] + 1, info["y"] + 16, xs, xs + 7))
                    used_rs = bB.rs_state(last_odd)
                    fb_rs = any(o["kind"] == "roadside" and o["fallback"] for o in last["B"].objs)
                    stale = bB.rs_state(zd) != used_rs or used_rs is None
                    spill_here = 0
                    for key in set(truth) | set(rsn):
                        t_in, n_in = key in truth and key not in occl_t, key in rsn and key not in occl_n
                        if t_in and n_in:
                            tot[pref + "px_both"] += 1
                            if rsn[key] != col_t:
                                if fb_rs:
                                    tot[pref + "px_colour_fallback"] += 1
                                elif stale:
                                    tot[pref + "px_colour_stale_demand"] += 1
                                    tot[pref + ("stale_no_demand" if used_rs is None else "stale_colour_changed")] += 1
                                else:
                                    tot[("BUG_" if hard else "NP_BUG_") + "rs_colour"] += 1
                                    if hard:
                                        bug_ex["rs_colour"].append((path.name, r["i"], key, rsn[key], col_t))
                        elif t_in:
                            ln, x = key
                            if info["why"] and info["why"] not in ("below_band",):
                                tot[pref + "px_missing_" + info["why"]] += 1
                            elif any(a_ <= ln <= b_ and c_ <= x <= d_ for a_, b_, c_, d_ in culled):
                                tot[pref + "px_cull_left_column"] += 1
                            elif cntS.get(ln, 0) > 8:
                                tot[pref + "px_drop_9th_sprite"] += 1
                            else:
                                tot[("BUG_" if hard else "NP_BUG_") + "rs_missing"] += 1
                                if hard:
                                    bug_ex["rs_missing"].append((path.name, r["i"], key, info))
                        elif n_in:
                            if key[0] in (178, 179):
                                tot[pref + "px_spill_lines_178_179"] += 1
                                spill_here += 1
                            else:
                                tot[("BUG_" if hard else "NP_BUG_") + "rs_extra"] += 1
                                if hard:
                                    bug_ex["rs_extra"].append((path.name, r["i"], key, info))
                        else:
                            tot[pref + "px_occlusion_diff"] += 1
                    tot[pref + "displays_with_spill_178_179"] += int(spill_here > 0)
                    if hard and truth_any and info.get("snapped"):
                        dsn = len(set(truth) ^ set(rs_truth(o_rs, False)))
                        tot["rs_snap_px_differing_from_exact"] += dsn
                        tot["rs_snap_displays_differing"] += int(dsn > 0)
                        tot["rs_snap_displays_snapped"] += 1
                    tot[pref + "px_truth"] += len(truth)
                    tot[pref + "px_nes"] += len(rsn)
                    if hard:
                        # cost model (STAGE5_M2B_FORMAT.md section 6)
                        if not (zo[0x2F] & 0x80):
                            nb = info["built"]
                            c_ = 40 + (225 + 37 * nb + 33 * info["clipped"] if nb or info["clipped"] else 0) + 4 * (RS_N - nb)
                            rs_cost[c_ // 50 * 50] += 1
                            rs_nhist[nb] += 1
                            maxes["rs_cost"] = max(maxes["rs_cost"], c_)
                        drawn_set = {(e[0], ln_) for e, rr_, ln_ in drawnS}
                        for s_ in range(RS0, RS0 + RS_N):
                            y_ = bb.oam[4 * s_]
                            if y_ < 0xEF:
                                for rr_ in range(16):
                                    if y_ + 1 + rr_ <= 177 and (s_, y_ + 1 + rr_) not in drawn_set:
                                        tot["rs_sprite_lines_dropped_by_9th_rule"] += 1
        print(f"{path.name}: {nrec} records", flush=True)
    bad = sum(v for k, v in tot.items() if k.startswith("BUG_"))
    nonempty = [i for i in range(128) if T.desc(T.shp_lo[i] | T.shp_hi[i] << 8)[0] > 0]
    out = {"tables": str(tables), "table_bytes": T.size, "a2n": a2n_note, "state": STATE,
           "policy": {"FB_MODE": FB_MODE, "CLOUD_PAL": CLOUD_PAL, "RS_AT": RS_AT}, "counts": dict(tot),
           "roadside_demand_from_game_state": dict(rs_stat), "fog": dict(fogstat),
           "demanded_colours_per_odd_pass_with_rs": dict(sorted(ncol_hist.items())),
           "ofs_53_and_true_Y_per_band_[min_ofs,max_ofs,min_Y,max_Y]": yrange,
           "max_sprites_per_line_traffic_cloud_car": dict(sorted(h_line.items())),
           "max_sprites_per_line_built_oam_incl_roadside": dict(sorted(h_line_rom.items())),
           "max_sprites_per_line_plus_model_roadside": dict(sorted(h_line_rs.items())), "lines_over_8": dict(over8),
           "snap": dict(snapx), "cost_odd_hist": dict(sorted(cost_odd.items())), "cost_even_hist": dict(sorted(cost_even.items())),
           "cost_odd_max": worst_odd, "cost_even_max": worst_even, "cost_odd_max_with_fallbacks": worst_fb,
           "fallback_cycles_assumed": FB_CYCLES, "descriptor_entries_nonempty": len(nonempty),
           "descriptor_entries_exercised": sum(1 for i in nonempty if cover[i]),
           "descriptor_entries_not_exercised": [f"G{i >> 4} par{(i >> 3) & 1} band{i & 7}" for i in nonempty if not cover[i]],
           "roadside_tables": (str(RT.path) if RT is not None else None), "roadside_table_bytes": (RT.size if RT else 0),
           "roadside_cost_hist_even_builds": dict(sorted(rs_cost.items())), "roadside_sprites_built_hist": dict(sorted(rs_nhist.items())),
           "maxes": dict(maxes), "bug_examples": {k: v[:5] for k, v in bug_ex.items()}, "bugs": bad}
    print(json.dumps(out, indent=1, default=str))
    if json_out:
        Path(json_out).write_text(json.dumps(out, indent=1, default=str))
    return 1 if bad else 0


def pf_overlap(shotdir: Path, files=()) -> int:
    """Front priority (D38): roadside colour clocks the Atari hides behind the playfield (PRIOR $11: PF0-PF2 over the missiles) on
    the displays that have a screenshot + RAM dump (build/scratch/sprite_shots, ~113 displays; the captures themselves do not
    hold the playfield RAM).  Prints the counts; exit 1 when any roadside pixel is hidden on the Atari."""
    import atari_sprite_model as sm
    import road_model as rm
    tot = Counter()
    for path in sm.captures(list(files)):
        for r in sm.records(sm.load(path)):
            tag = r.get("shot")
            if not tag or not (shotdir / f"{tag}_ram.bin").exists():
                continue
            m = bytearray((shotdir / f"{tag}_ram.bin").read_bytes()) + bytearray(0x4000)
            m[0:0x100] = r["zd"]
            lines = sm.dli_lines(m)
            tot["displays"] += 1
            for o in sm.pmg_objects(m, lines):
                if o["kind"] != "roadside":
                    continue
                tot["displays_with_roadside"] += 1
                hid = tot_here = 0
                for ln in o["rows"]:
                    rec = lines[ln]
                    src = rm.source(rec)
                    for h, _ in sm.pixels(o, ln):
                        pp = h - 0x20
                        if 0 <= pp < 192:
                            d = src["pix0"] + pp
                            v = (m[0x2000 + d // 4] >> (6 - 2 * (d % 4))) & 3
                            tot_here += 1
                            hid += int(v != 0 and (rec["PRIOR"] & 1) != 0)
                tot["roadside_clock_pixels"] += tot_here
                tot["roadside_clock_pixels_hidden_behind_playfield"] += hid
                tot["displays_with_hidden_pixels"] += int(hid > 0)
    print(json.dumps(dict(tot), indent=1))
    return 1 if tot["roadside_clock_pixels_hidden_behind_playfield"] else 0


def place_check(files=()) -> int:
    """rs_place (the NES placement port) against the live Atari: on every even non-tune frame $2D, $2E (persistent) of the
    port = the captured values after the logic (zo)."""
    import atari_sprite_model as sm
    a2n = [0] * 128
    T = Tables(DEFAULT_TABLES)
    tot = Counter()
    ex = []
    for path in sm.captures(list(files)):
        b = Builder(T, a2n)
        prev = None
        started = False
        for r in sm.records(sm.load(path)):
            zo = r["zo"]
            if zo[0x2F] & 0x80:
                continue
            if zo[0x5D]:
                tot["tune_frames"] += 1
                continue
            if not started:                                  # unknown history: take the first captured state
                b.rs_x, b.rs_app, started, prev = zo[0x2D], zo[0x2E], True, zo
                continue
            ev = b.rs_place(zo, prev, r["s9f"][0])
            prev = zo
            tot["even_frames"] += 1
            tot["event_" + ev] += 1
            if (b.rs_x, b.rs_app) != (zo[0x2D], zo[0x2E]):
                tot["mismatch"] += 1
                ex.append((path.name, r["i"], ev, b.rs_x, b.rs_app, zo[0x2D], zo[0x2E]))
                b.rs_x, b.rs_app = zo[0x2D], zo[0x2E]
    print(json.dumps({"counts": dict(tot), "examples": ex[:10]}, indent=1))
    return 1 if tot["mismatch"] else 0


FB_CYCLES = 130          # per palette fallback of the 'hue' table form (see docs/STAGE5_M2_FORMAT.md, cycle section)


def main() -> int:
    global RS_AT, STATE, FB_MODE, CLOUDS_EVEN_ONLY, RS_ENABLE, RS_TABLES
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("check", "pf", "place"))
    ap.add_argument("files", nargs="*", help="capture files (default: all tests/data/re_sprites_*.json.gz)")
    ap.add_argument("--tables", type=Path, default=DEFAULT_TABLES)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--rs-at", type=int, default=RS_AT)
    ap.add_argument("--state", choices=("zi", "zo"), default=STATE, help="zero page that feeds the builders")
    ap.add_argument("--fb", choices=("hue", "nearest", "prev"), default=FB_MODE)
    ap.add_argument("--clouds-even-only", action="store_true")
    ap.add_argument("--rs-tables", type=Path, help="roadside tables (default: <tables>/spr_rs.s)")
    ap.add_argument("--no-rs", action="store_true", help="skip the roadside build and its check")
    a = ap.parse_args()
    RS_ENABLE, RS_TABLES = not a.no_rs, a.rs_tables
    CLOUDS_EVEN_ONLY = a.clouds_even_only
    RS_AT, STATE, FB_MODE = a.rs_at, a.state, a.fb
    if a.cmd == "pf":
        return pf_overlap(ROOT / "build" / "scratch" / "sprite_shots", a.files)
    if a.cmd == "place":
        return place_check(a.files)
    return check(a.tables, a.json, a.files)


if __name__ == "__main__":
    raise SystemExit(main())
