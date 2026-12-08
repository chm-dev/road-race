#!/usr/bin/env python3
"""Stage 5 step 4: byte-exact Python REFERENCE of what the NES collision code must compute (docs/
STAGE5_COLLISION_FORMAT.md), using only the generated tables (coll_tab.s, tools/nes_coll_gen.py) and 8-bit integer
arithmetic on the NES logic state (g_XX = Atari address XX).

    python -I tools/nes_coll_ref.py check [captures...] [--json out]   # vs the live latches of every captured display
    python -I tools/nes_coll_ref.py sweep                             # vs the Atari pixel model on every dx / dy / shape

API (for a host differential):
    T = Tables()                         # tests/data/coll_tab.s (or --tables DIR)
    hit_car(g, T) -> 0 | 1               # the $0F test        g: dict {address: byte} for $00 $32 $3F $43 $44 $4C $4D $53 $54
    hit_roadside(g, T) -> 0 | 1          # the $10 bit0 test   $3F $2D $2E $21 $9F58 + g["rs_dst"] g["wy"] g["r172"]
    coll_step(g, T) -> g'                # both tests + $A319-$A39E (what _coll does at speed.s L_A317)
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_collision_model as am  # noqa: E402
import atari_sprite_model as sm  # noqa: E402
import nes_coll_gen as gen  # noqa: E402
from nes_oam_ref import ROW_TAB, asm_db  # noqa: E402

ROOT = gen.ROOT
BASE0, BASE1 = gen.tr_base(0), gen.tr_base(1)
LEN = (gen.tr_len(0), gen.tr_len(1))
RS_DST_MIN = 155                      # row 16 of a shape placed above this line is above P0's first pixel (171)
INPUTS = (0x00, 0x32, 0x3F, 0x43, 0x44, 0x4C, 0x4D, 0x53, 0x54, 0x2D, 0x2E, 0x21)


class Tables:
    def __init__(self, d: Path = gen.DEFAULT_OUT):
        mem, sym = asm_db(Path(d) / "coll_tab.s")
        g = lambda name, n: mem[sym[name]:sym[name] + n]
        self.tr_lo = [g("_coll_tr0_lo", 8 * LEN[0]), g("_coll_tr1_lo", 8 * LEN[1])]
        self.tr_w = [g("_coll_tr0_w", 8 * LEN[0]), g("_coll_tr1_w", 8 * LEN[1])]
        self.tr_g = [g("_coll_tr0_g", 8), g("_coll_tr1_g", 8)]
        self.hg = g("_coll_hg", 8)
        self.rs_shape = g("_coll_rs_shape", gen.RS_TYPES * gen.RS_APPS * 4 * 3)
        self.car_col = g("_coll_car_col", 6 * 8 * 2)
        self.size = len(mem)


def hit_car(g: dict, T: Tables, detail: list | None = None) -> int:
    """Player car body (P1) against the cars of bands 0 and 1.  Replaces P1PL."""
    for k in (0, 1):
        x = g[0x43 + k]
        i = (g[0x53 + k] - (BASE0, BASE1)[k]) & 0xFF
        if i >= LEN[k]:
            continue
        hz = T.hg[g[0x32] & 7]
        if hz != 0xFF:
            grp = hz
        else:
            grp = (((g[0x4C + k] - 0x97) & 0xFF) >> 1) & 3
            if g[0x00] < 4:
                grp += 3
        grp &= 7
        j = (T.tr_g[k][grp] + i) & 0xFF
        w = T.tr_w[k][j]
        if w == 0xFF:
            continue
        dx = (x - g[0x3F]) & 0xFF
        if ((dx - T.tr_lo[k][j]) & 0xFF) > (w & 0x7F):
            continue
        if w & 0x80 and dx == 0:
            continue
        if detail is not None:
            detail.append(k)
        return 1
    return 0


def hit_roadside(g: dict, T: Tables) -> int:
    """Roadside object's outer missiles (M3, M0) against the car's P0.  Replaces (M0PL | M3PL) & 1."""
    dst = g["rs_dst"]
    if dst < RS_DST_MIN or g[0x2E] >= gen.RS_APPS or g[0x21] >= gen.RS_TYPES:
        return 0
    dy = dst - 170                                    # -15 .. +9
    mult = 2 if g["sizem"] else 1
    car = (g["wy"] * 2 + g["r172"]) * 16
    rec = (g[0x21] * gen.RS_APPS + g[0x2E]) * 12
    for c, pos in enumerate(gen.RS_COLS):
        h = (g[0x2D] + pos * mult - g[0x3F]) & 0xFF   # car-relative colour clock of this missile pixel
        rows = 0
        for d in range(mult):
            cc = (h + d) & 0xFF
            if cc < 16:
                a = car + (cc >> 1) * 2
                rows |= T.car_col[a] | T.car_col[a + 1] << 8
        if not rows:
            continue
        o = rec + c * 3
        shape = T.rs_shape[o] | T.rs_shape[o + 1] << 8 | T.rs_shape[o + 2] << 16
        if dy >= 0:
            v = (shape << dy) & 0xFFFFFF
        else:
            v = shape >> -dy
        if v & rows:                                   # rows has 13 bits: only the low 2 bytes of v matter
            return 1
    return 0


def coll_step(g: dict, T: Tables) -> dict:
    """What the NES routine does once per logic frame, BEFORE any other state change of that frame: the two overlap
    tests on the state the previous logic left, then $A319-$A39E.  (The $A288 input_hold decrement runs earlier in the
    frame and is not part of this routine.)"""
    s = {k: g.get(k, 0) for k in am.DEC_IN}
    s["bdb6"] = g.get("bdb6", 0xC2)
    s[0xA9] = s[0xAA] = s[0x5F]
    s[0x3E] = 0
    s[0x10] = hit_roadside(g, T) if s[0x69] == 0 else 0     # $A319-$A321: not even computed while skidding
    s[0x0F] = hit_car(g, T)
    o = am.decision(s)
    out = dict(g)
    for k in (0x69, 0x5F, 0x1F, 0x15, 0x11, "bdb6"):
        out[k] = o[k]
    out["path"] = o["path"]
    return out


# --------------------------------------------------------------------------- reduced inputs from the captures
class State:
    """The NES-only variables _rs_dst, _pc_wy, _pc_r172, rebuilt from the logic state by the already validated port
    rules (tools/nes_oam_ref.py rs_port, atari_sprite_model.wheel_y)."""

    def __init__(self):
        self.rs_dst = None
        self.r172 = None
        self.prev_even = None
        self.prev = None

    def update(self, r: dict, kind: str) -> dict:
        z = r["zd"]
        if self.prev is not None and (self.prev["zd"][0x02] + 1) & 0xFF != z[0x02]:
            self.rs_dst = self.r172 = self.prev_even = self.prev = None
        # roadside placement runs on even logic frames ($2F bit7 clear after the toggle)
        if not z[0x2F] & 0x80 and not z[0x5D]:
            new = self.prev_even is not None and (self.prev_even[0x6B] - z[0x6B]) & 0xFF == 2
            if new:
                self.rs_dst = 0
            row = ROW_TAB[((z[0x2C] >> 1) & 0x78) | (z[0x6B] & 7)]
            if z[0x30] == 0x0E and row >= 0x54:
                self.rs_dst = 0
            elif row:
                self.rs_dst = (0xB4 - row) & 0xFF
            self.prev_even = z
        # player wheels
        if self.r172 is None:
            self.r172 = int(r["pd"][0x100 + 172] == 0xBD)
        stepped = self.prev is not None and self.prev["zd"][0x7A] != z[0x7A]
        if stepped:
            self.r172 = int(z[0x7A] == 1)
        pin = self.prev["in"] if self.prev is not None else ""
        wy = sm.wheel_y(z, "+F" in pin, pin.startswith("down"), stepped)
        self.prev = r
        return {"rs_dst": self.rs_dst, "wy": wy, "r172": self.r172, "sizem": r["s9f"][0] if "s9f" in r else None}


def check(paths: list[Path], T: Tables, json_out: Path | None) -> int:
    tot = Counter()
    res = {"table_bytes": T.size, "per_capture": {}}
    for path in paths:
        kind, recs = am.load_records(path)
        st = State()
        t = Counter()
        ex = []
        prev = None
        for r in recs:
            v = st.update(r, kind)
            z, pd = r["zd"], r["pd"]
            g = {k: z[k] for k in INPUTS}
            g.update(v)
            if g["rs_dst"] is None:
                t["rs_state_unknown"] += 1
                g["rs_dst"] = 0
                unknown = True
            else:
                unknown = False
            l0, l1 = r["l"]
            a = hit_car(g, T)
            if g["sizem"] is None:                            # never written (am.UNKNOWN_OK): both values must agree
                both = {hit_roadside(dict(g, sizem=s), T) for s in (0, 0x55)}
                t["sizem_unknown"] += 1
                t["sizem_matters"] += len(both) > 1
                g["sizem"] = 0
            b = hit_roadside(g, T)
            t["frames"] += 1
            t["car_live"] += l0 != 0
            t["rs_live"] += l1 & 1
            t["car_fp"] += a and not l0
            t["car_fn"] += not a and l0 != 0
            t["rs_fp"] += b and not l1 & 1
            t["rs_fn"] += not b and l1 & 1 and not unknown
            t["rs_unknown_live_hit"] += unknown and l1 & 1
            bad = a != (l0 != 0) or (b != (l1 & 1) and not unknown)
            if bad:
                why = "half_done_display" if am.half_done(z) else "UNEXPLAINED"
                t["mismatch_" + why] += 1
                if len(ex) < 8:
                    ex.append({"i": r["i"], "nes": [a, b], "live": [l0, l1 & 1], "why": why,
                               "g": {str(k): g[k] for k in g}})
            # the whole routine on the live logic frame (collision captures only)
            if kind == "coll" and "sweep" not in r:
                za, zb = r["za"], r["zb"]
                gl = dict(g)
                gl.update({k: za[k] for k in (0x69, 0x7B, 0x11, 0x17, 0x15, 0x6D, 0x5F, 0x1F)})
                gl["bdb6"] = prev["bdb6"] if prev is not None else r["bdb6"]
                if not unknown:
                    o = coll_step(gl, T)
                    t["step_frames"] += 1
                    d = {hex(k): (o[k], zb[k]) for k in (0x69, 0x5F, 0x1F, 0x15, 0x11) if o[k] != zb[k]}
                    if prev is not None and o["bdb6"] != r["bdb6"]:
                        d["bdb6"] = (o["bdb6"], r["bdb6"])
                    if d:
                        t["step_bad_half_done" if am.half_done(z) else "step_bad"] += 1
                        if len(ex) < 12:
                            ex.append({"i": r["i"], "step": d})
            prev = r
        tot.update(t)
        res["per_capture"][path.name] = {"counts": dict(t), "examples": ex}
        print(f"{path.name:36s} frames {t['frames']:5d} car {t['car_live']:4d} FP {t['car_fp']} FN {t['car_fn']} | "
              f"roadside {t['rs_live']:3d} FP {t['rs_fp']} FN {t['rs_fn']} (state unknown {t['rs_state_unknown']}) | "
              f"step bad {t['step_bad']}/{t['step_frames']}", flush=True)
        for e in ex[:4]:
            print("     ", e)
    res["total"] = dict(tot)
    print("TOTAL", dict(tot), "table bytes", T.size)
    if json_out:
        json_out.write_text(json.dumps(res, indent=1, default=str))
    return 1 if tot["mismatch_UNEXPLAINED"] or tot["step_bad"] else 0


# --------------------------------------------------------------------------- exhaustive geometry sweep
def sweep(T: Tables) -> int:
    """hit_car / hit_roadside against a straight pixel overlap of the Atari PMG bytes on every shape, vertical position
    and horizontal offset (the pixel rule itself is the one validated on live GTIA by atari_collision_model)."""
    I = sm.IMAGE
    bad = Counter()
    n = Counter()
    p1 = [gen.mask(I[0x8CCC + r], 2) for r in range(11)]
    # traffic: for every G, band, $53 value, dx
    for k in range(2):
        for grp in range(8):
            page = gen.G_PAGE[grp]
            mult = 1 if grp in gen.G_SINGLE else 2
            hz = {6: 3, 7: 2}.get(grp, 0)
            attr = page if grp < 3 else (page + 6 if grp < 6 else page)
            for ofs in range(0, 0x70):
                rows = {}
                for line in range(170, 181):                       # the shape copy's source: $53+k + ($B9 - line)
                    src = ofs + 0xB9 - line
                    if gen.BAND_BOT[k] <= src <= gen.BAND_TOP[k]:
                        p2 = I[page << 8 | src]
                        rows[line - 170] = gen.mask(p2 | I[(page - 1) << 8 | src], mult)
                for dx in range(-24, 25):
                    car = 0x80
                    g = {0x00: 2 if 3 <= grp < 6 else 8, 0x32: hz, 0x3F: car, 0x43: 0, 0x44: 0, 0x4C: attr, 0x4D: attr,
                         0x53: 0xF0, 0x54: 0xF0}
                    g[0x43 + k] = (car + dx) & 0xFF
                    g[0x53 + k] = ofs
                    want = int(any((o << (dx + 32)) & (p1[r] << 32) for r, o in rows.items()))
                    n["car"] += 1
                    bad["car"] += hit_car(g, T) != want
    # roadside
    for typ in range(gen.RS_TYPES):
        for app in range(gen.RS_APPS):
            src = I[0x86F1 + typ] << 8 | I[0x87F8 + app]
            for mult in (1, 2):
                for wy in range(3):
                    for r172 in range(2):
                        p0 = [gen.mask(v, 2) for v in gen.car_p0(wy, r172)]
                        for dst in range(150, 182):
                            for dx in range(-24, 25):
                                car = 0x80
                                x = car + dx
                                g = {0x3F: car, 0x2D: x & 0xFF, 0x2E: app, 0x21: typ, "rs_dst": dst, "wy": wy, "r172": r172,
                                     "sizem": 0x55 if mult == 2 else 0}
                                want = 0
                                for i in range(17):
                                    r = dst + i - 170
                                    if 0 <= r < 13:
                                        o = gen.mask(I[src + i] & 0xC3, mult)
                                        if (o << (dx + 32)) & (p0[r] << 32):
                                            want = 1
                                            break
                                n["roadside"] += 1
                                bad["roadside"] += hit_roadside(g, T) != want
    print(f"car: {n['car']} cases, {bad['car']} mismatches; roadside: {n['roadside']} cases, {bad['roadside']} mismatches")
    return 1 if sum(bad.values()) else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("check", "sweep"))
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--tables", type=Path, default=gen.DEFAULT_OUT)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    T = Tables(a.tables)
    if a.cmd == "sweep":
        return sweep(T)
    return check(a.files or am.default_captures(), T, a.json)


if __name__ == "__main__":
    raise SystemExit(main())
