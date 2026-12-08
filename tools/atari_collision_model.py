#!/usr/bin/env python3
"""Stage 5 step 4: Atari collision model (docs/STAGE5_COLLISION_RE.md), scored on every frame of every capture.

(a) overlap(): the two latches the DLI stores - $0F = P1PL, $10 = M0PL | M3PL - recomputed from the display inputs
    (zero page at DLI entry, PMG $0B00-$0FFF, $9B5A, $9F58) over the beam lines between HITCLR $8DCA (line 79) and the
    reads $8EC4/$8ECF (line 186).  All bits of both bytes are compared.
(b) decision(): $A319-$A39E (collision consequences, speed, auto_gear), the two input_hold decrements ($A288, $A33B)
    and the skid tick $A5AD; also run against the ORIGINAL bytes in the 6502 interpreter on random states.

    python -I tools/atari_collision_model.py check [captures...] [--json out]   # default: re_coll_* and re_sprites_*
    python -I tools/atari_collision_model.py fuzz                              # decision() vs the original code
    python -I tools/atari_collision_model.py window [captures...]              # frame offset and beam window evidence

Exit status 1 on any unexplained mismatch.
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sprite_model as sm  # noqa: E402
from atari_traffic_model import Cpu  # noqa: E402

ROOT = sm.ROOT
DATA = ROOT / "tests" / "data"
IMAGE = sm.IMAGE
FIRST_LINE, LAST_LINE = 79, 186          # HITCLR at line 79 cycle 9; reads at line 186 (measured, "beam" records)


# --------------------------------------------------------------------------- captures
UNKNOWN_OK = {"s9b": [bytes((a, b, 0, 0, 0, 0, 0)) for a in (0, 0x55) for b in (0, 0x55)],     # $9B5A-$9B60
              "s9f": [bytes((v, v)) for v in (0, 0x55)]}                                          # $9F58/59


def variants(r: dict, key: str) -> list[bytes]:
    return [r[key]] if key in r else UNKNOWN_OK[key]


def overlap_rec(r: dict, rows: dict | None = None) -> tuple[int, int] | None:
    """overlap() of one record; None when a missing byte would change the result."""
    res = set()
    for a in variants(r, "s9b"):
        for b in variants(r, "s9f"):
            m, lines = line_regs(r["zd"], r["pd"], a, b)
            res.add(overlap(m, lines, rows=rows))
    return res.pop() if len(res) == 1 else None


def default_captures() -> list[Path]:
    return sorted(DATA.glob("re_coll_*.json.gz")) + sorted(DATA.glob("re_sprites_*.json.gz"))


def load_records(path: Path) -> tuple[str, list[dict]]:
    """-> ("coll" | "sprites", records with bytes fields).  coll records: display zd/pd/s9b/s9f, latch "l", and the
    following logic z0/za/zb/zc.  sprites records (older captures): display only; the latch of record r is read from
    record r+1's zero page (nothing else writes $0F/$10)."""
    doc = json.loads(gzip.decompress(path.read_bytes()))
    if path.name.startswith("re_sprites"):
        recs = list(sm.records(doc))
        out = []
        for r, n in zip(recs, recs[1:]):
            if (r["zd"][0x02] + 1) & 0xFF != n["zd"][0x02]:
                continue                                          # not contiguous: no latch for this display
            r["l"] = bytes(n["zd"][0x0F:0x11])
            out.append(r)
        return "sprites", out
    prev: dict = {}
    out = []
    for r in doc["records"]:
        o = {k: v for k, v in r.items() if k in ("i", "in", "beam", "bdb6", "sweep", "pokes_after")}
        for k in ("zd", "pd", "s9b", "s9f", "z0", "za", "zb", "zc"):     # z0 / zc: only in all-stop captures
            if k in r:
                if r[k] != "=":
                    prev[k] = bytes.fromhex(r[k])
                if k in prev:
                    o[k] = prev[k]
                elif k not in UNKNOWN_OK:
                    raise ValueError(f"{path.name} record {r['i']}: {k} is '=' with no earlier value")
        # "=" against a blob of a DISCARDED display (capture script before 2026-12-08, re_coll_legstart): the value
        # was never written.  Left out here; variants() tries every value the byte can have.
        o["l"] = bytes.fromhex(r["l"])
        out.append(o)
    return "coll", out


# --------------------------------------------------------------------------- (a) overlap
def _mask(byte: int, x: int, mult: int, bits: int = 8) -> int:
    v = 0
    for b in range(bits):
        if byte >> (bits - 1 - b) & 1:
            v |= ((1 << mult) - 1) << (x + b * mult)
    return v


def line_regs(zd: bytes, pd: bytes, s9b: bytes, s9f: bytes) -> tuple[bytearray, dict]:
    m = sm.mem_with(zd, pd, s9b, s9f)
    return m, sm.dli_lines(m)


def overlap(m, lines: dict, first: int = FIRST_LINE, last: int = LAST_LINE, rows: dict | None = None) -> tuple[int, int]:
    """-> (P1PL, M0PL | M3PL).  A collision is a shared colour clock of two objects on one beam line; priority, colour
    and PRIOR play no part.  rows (optional) collects the beam lines of each overlapping pair."""
    p1pl = m0 = m3 = 0
    for ln in range(first, last + 1):
        if not (m[0x0D00 + ln] or m[0x0C00 + ln]):
            continue                                              # every latched pair involves P0 or P1
        r = lines[min(ln, 184)]
        p = [_mask(m[0x0C00 + 0x100 * k + ln], r[f"HPOSP{k}"], sm.SIZE_MULT[r[f"SIZEP{k}"] & 3]) for k in range(4)]
        for k in (0, 2, 3):
            if p[1] & p[k]:
                p1pl |= 1 << k
                if rows is not None:
                    rows.setdefault(f"P1-P{k}", []).append(ln)
        bm = m[0x0B00 + ln]
        for k, sh in ((0, 0), (3, 6)):
            mp = _mask((bm >> sh) & 3, r[f"HPOSM{k}"], sm.SIZE_MULT[(r["SIZEM"] >> sh) & 3], 2)
            for q in range(4):
                if mp & p[q]:
                    if k == 0:
                        m0 |= 1 << q
                    else:
                        m3 |= 1 << q
                    if rows is not None:
                        rows.setdefault(f"M{k}-P{q}", []).append(ln)
    return p1pl, m0 | m3


# --------------------------------------------------------------------------- (b) decision $A319-$A39E
def auto_gear(speed: int) -> int:                                 # $83A0
    return IMAGE[0x9283 + (speed >> 4)]


def skid_tick(skid: int, frame_ctr: int) -> int:                  # $A5AD-$A5BD
    if frame_ctr & 7:
        return skid
    if skid & 0x0F == 0:
        return 0
    return (skid - 1) & 0xFF


def input_hold_pre(hold: int) -> int:                             # $A288-$A28E (drive_input)
    return hold - 1 if hold else 0


def decision(s: dict) -> dict:
    """$A319-$A39E.  s: the zero page values by address ($10 $0F $69 $21 $7B $11 $32 $17 $15 $6D $5F $A9 $AA $1F $3E)
    plus "bdb6".  Returns a new dict with the outputs and "path" (list of branch names)."""
    o = dict(s)
    path = []
    o["path"] = path
    a9 = s[0xA9]

    def finish(speed):                                            # L_A396
        o[0xA9] = a9
        o[0x5F] = speed
        if speed < s[0xAA]:
            o[0x1F] = auto_gear(speed)
            path.append("auto_gear")
        return o

    if s[0x3E] & 0x80:                                            # $A2F1 BIT mode / JMP L_A394
        return finish(a9)
    y = None
    if s[0x10] & 1 and s[0x69] == 0:                              # $A319
        if s[0x21]:
            a9 = 1
            o[0x69] = 0x9F if s[0x7B] & 0x80 else 0x8F
            path.append("roadside")
        else:
            y = 1
            path.append("roadside_type0")
    if y is None:                                                 # L_A337
        if s[0x11]:
            o[0x11] = (o[0x11] - 1) & 0xFF
            path.append("hold")
            return finish(a9)
        if not s[0x0F]:
            return finish(a9)
        y = s[0x32]
        path.append("p1" if y == 0 else "p1_hazard")
    if y == 0:                                                    # L_A346
        if o[0x69]:
            path.append("already_skidding")
            return finish(a9)
        if s[0x17] & 0x80:                                        # radar: police stop
            if s[0x15] & 0x40:
                path.append("police_held")
                return finish(0)
            o[0x15] = s[0x15] | 0xC0
            a9 = 0x10
            o["bdb6"] = 0xB8
            path.append("police_stop")
            return finish(a9)
        a9 = 1
        path.append("crash")
    elif a9 >= 0x10:                                              # L_A36A
        a9 = (a9 - 4) & 0xFF
        path.append("minus4")
    a = IMAGE[0x1066 + y]                                         # L_A375
    if s[0x6D] & 0x80:
        a = IMAGE[0x106B + y]
    if y == 0:
        a = (a & 0xF0) | IMAGE[0x9320 + (s[0x5F] >> 4)]
    o[0x69] = a
    return finish(a9)


DEC_IN = (0x10, 0x0F, 0x69, 0x21, 0x7B, 0x11, 0x32, 0x17, 0x15, 0x6D, 0x5F, 0xA9, 0xAA, 0x1F, 0x3E)
DEC_OUT = (0x69, 0x5F, 0x1F, 0x15, 0x11, 0xA9, "bdb6")


def fuzz(n: int = 100000, seed: int = 4) -> int:
    """decision() and skid_tick() against the original bytes."""
    rng = random.Random(seed)
    base = bytearray(IMAGE)
    base += bytes(0x10000 - len(base))
    bad = 0
    paths = Counter()
    edges = (0, 1, 2, 3, 4, 7, 8, 0x0F, 0x10, 0x11, 0x13, 0x14, 0x40, 0x78, 0x7F, 0x80, 0xC0, 0xC1, 0xFF)
    for _ in range(n):
        s = {k: (rng.choice(edges) if rng.random() < 0.6 else rng.randrange(256)) for k in DEC_IN}
        for k, p0 in ((0x11, 0.6), (0x69, 0.5), (0x32, 0.5), (0x21, 0.3), (0x3E, 0.95)):   # reach the rare paths
            if rng.random() < p0:
                s[k] = 0
        s[0x32] = s[0x32] % 5                                    # hazard types 0-4 (the tables have 5 entries)
        s[0x5F] = rng.randrange(0x80)
        s[0xA9] = s[0xAA] = s[0x5F]                               # $A2EB-$A2EF
        s["bdb6"] = 0xC2
        m = bytearray(base)
        for k in DEC_IN:
            m[k] = s[k]
        m[0xBDB6] = 0xC2
        start = 0xA394 if s[0x3E] & 0x80 else 0xA319
        Cpu(m).run(start, {0xA39F})
        o = decision(s)
        paths["+".join(o["path"]) or "none"] += 1
        emu = {k: (m[0xBDB6] if k == "bdb6" else m[k]) for k in DEC_OUT}
        if any(o[k] != emu[k] for k in DEC_OUT):
            bad += 1
            if bad <= 5:
                print("MISMATCH", s, {k: (o[k], emu[k]) for k in DEC_OUT if o[k] != emu[k]})
    for fc in range(256):
        for sk in range(256):
            m = bytearray(base)
            m[0x02], m[0x69] = fc, sk
            Cpu(m).run(0xA5AD, {0xA5BF})
            bad += m[0x69] != skid_tick(sk, fc)
    print(f"decision: {n} random states, skid tick: 65536 states, mismatches {bad}")
    for k, v in paths.most_common():
        print(f"  {v:7d} {k}")
    return 1 if bad else 0


# --------------------------------------------------------------------------- check
def half_done(zd: bytes) -> bool:
    """A display that started before the logic had finished (STAGE5_SPRITES_RE.md section 5: $BA-$C0 != $62-$68)."""
    return zd[0x32] == 0 and zd[0xBA:0xC1] != zd[0x62:0x69]


def check(paths: list[Path], json_out: Path | None) -> int:
    res: dict = {"per_capture": {}}
    total = Counter()
    pathsum = Counter()
    bad_total = 0
    for path in paths:
        kind, recs = load_records(path)
        t = Counter()
        ex = []
        prev = None
        skid_run = 0
        for r in recs:
            got = overlap_rec(r)
            l0, l1 = r["l"]
            t["size_bytes_unknown"] += "s9b" not in r or "s9f" not in r
            t["unscored"] += got is None
            p1, mm = got if got is not None else (l0, l1)
            if r["zd"][0x3E] & 0x80:
                p1 = 0                                            # $8EC7: mode bit7 forces $0F = 0
            t["frames"] += 1
            t["sweep_frames"] += "sweep" in r
            t["live_0F_set"] += l0 != 0
            t["live_10b0_set"] += l1 & 1
            t["contact_frames"] += bool(l0 or l1 & 1)
            t["fp_0F"] += bool(p1) and not l0
            t["fn_0F"] += bool(l0) and not p1
            t["fp_10"] += bool(mm & 1) and not l1 & 1
            t["fn_10"] += bool(l1 & 1) and not mm & 1
            t["bad_0F_byte"] += p1 != l0
            t["bad_10_byte"] += mm != l1
            t[f"value_0F_{l0:02X}"] += 1
            t[f"value_10_{l1:02X}"] += 1
            if p1 != l0 or mm != l1:
                ex.append({"i": r["i"], "model": [p1, mm], "live": [l0, l1], "half_done": half_done(r["zd"])})
                t["mismatch_half_done"] += half_done(r["zd"])
            if kind == "coll":
                za, zb, z0, zc = r["za"], r["zb"], r.get("z0"), r.get("zc")
                swept = "sweep" in r
                # contiguous with the previous record = one VBI between the two logic frames
                cont = prev is not None and (prev["zb"][0x02] + 1) & 0xFF == zb[0x02]
                t["a9_aa_not_speed_at_A319"] += not (za[0xA9] == za[0xAA] == za[0x5F])
                if z0 is not None:                                # --full captures: latch read at $8ED7, $A280, $A5BF
                    want = b"\0\0" if swept else r["l"]           # sweep runs zero the latch after recording it
                    t["latch_at_A319_differs"] += za[0x0F:0x11] != want
                    t["full_frames"] += 1
                    t["hold_pre_bad"] += za[0x11] != input_hold_pre(z0[0x11])
                elif cont:                                        # fast captures: $11 from the previous block exit
                    held = prev["zb"][0x11]
                    if prev["zb"][0x15] & 0x80 and not za[0x15]:  # police release $ACAB in between: $11 = 5
                        held = 5
                        t["police_releases"] += 1
                    t["hold_pre_bad"] += za[0x11] != input_hold_pre(held)
                    # the skid tick of the previous frame (nothing else writes $69 between $A5AD and $A319)
                    t["tick_frames"] += 1
                    t["skid_tick_bad"] += za[0x69] != skid_tick(prev["zb"][0x69], prev["zb"][0x02])
                s = {k: za[k] for k in DEC_IN}
                if swept:                                         # sweep: the game was given an empty latch (by poke)
                    s[0x0F] = s[0x10] = 0
                s["bdb6"] = prev["bdb6"] if prev is not None else r["bdb6"]
                o = decision(s)
                live = {k: (r["bdb6"] if k == "bdb6" else zb[k]) for k in DEC_OUT}
                if prev is None:
                    o["bdb6"] = live["bdb6"]
                diff = {str(k): (o[k], live[k]) for k in DEC_OUT if o[k] != live[k]}
                t["decision_frames"] += 1
                t["decision_bad"] += bool(diff)
                if diff:
                    ex.append({"i": r["i"], "decision": diff, "path": o["path"]})
                for p_ in o["path"]:
                    t["path_" + p_] += 1
                pathsum["+".join(o["path"]) or "none"] += 1
                t["skid_frames"] += zb[0x69] != 0
                if zc is not None:
                    t["tick_frames"] += 1
                    t["skid_tick_bad"] += skid_tick(zb[0x69], zc[0x02]) != zc[0x69]
                if zb[0x69]:
                    skid_run += 1
                    t["skid_longest"] = max(t["skid_longest"], skid_run)
                else:
                    skid_run = 0
                t["hold_nonzero_frames"] += za[0x11] != 0
                t["police_stop_frames"] += (za[0x15] & 0x80) != 0
            prev = r
        bad = sum(t[k] for k in ("bad_0F_byte", "bad_10_byte", "latch_at_A319_differs", "a9_aa_not_speed_at_A319",
                                 "hold_pre_bad", "decision_bad", "skid_tick_bad")) - t["mismatch_half_done"]
        bad_total += bad
        res["per_capture"][path.name] = {"counts": dict(t), "examples": ex[:8]}
        for k, v in t.items():
            if k != "skid_longest":
                total[k] += v
        print(f"{path.name:36s} frames {t['frames']:5d} contact {t['contact_frames']:4d} (0F {t['live_0F_set']}, 10 "
              f"{t['live_10b0_set']}) FP {t['fp_0F'] + t['fp_10']} FN {t['fn_0F'] + t['fn_10']} byte-bad "
              f"{t['bad_0F_byte']}/{t['bad_10_byte']}"
              + (f" | decision bad {t['decision_bad']}/{t['decision_frames']} tick bad {t['skid_tick_bad']} hold bad "
                 f"{t['hold_pre_bad']} latch@A319 bad {t['latch_at_A319_differs']}" if kind == "coll" else ""), flush=True)
        for e in ex[:4]:
            print("     ", e)
    res["total"] = dict(total)
    res["decision_paths"] = dict(pathsum)
    res["bad"] = bad_total
    print("TOTAL", json.dumps({k: v for k, v in sorted(total.items()) if not k.startswith("value_")}))
    print("values $0F", {k[9:]: v for k, v in sorted(total.items()) if k.startswith("value_0F")},
          "$10", {k[9:]: v for k, v in sorted(total.items()) if k.startswith("value_10")})
    print("decision paths", dict(pathsum))
    print("unexplained mismatches:", bad_total)
    if json_out:
        json_out.write_text(json.dumps(res, indent=1))
    return 1 if bad_total else 0


def window(paths: list[Path]) -> int:
    """Evidence for the frame offset and the beam window."""
    off = Counter()
    rows = defaultdict(lambda: [999, 0])
    beams = defaultdict(Counter)
    nz = defaultdict(set)
    for path in paths:
        kind, recs = load_records(path)
        preds = []
        for r in recs:
            rr: dict = {}
            preds.append(overlap_rec(r, rows=rr))
            for k, v in rr.items():
                rows[k] = [min(rows[k][0], min(v)), max(rows[k][1], max(v))]
            for name, base in (("P0", 0x100), ("P1", 0x200)):
                for ln in range(78, 190):
                    if r["pd"][base + ln]:
                        nz[name].add(ln)
            for pc, (y, x) in r.get("beam", {}).items():
                beams[pc][(y, x)] += 1
        for i in range(2, len(recs) - 2):
            if (recs[i - 2]["zd"][2] + 4) & 255 != recs[i + 2]["zd"][2]:
                continue
            off["compared"] += 1
            for d in (-2, -1, 0, 1, 2):
                off[d] += preds[i + d] != tuple(recs[i]["l"])
    print("mismatches when the latch of display i is predicted from display i + d:", {d: off[d] for d in (-2, -1, 0, 1, 2)},
          f"of {off['compared']}")
    print("beam lines with an overlap, per pair:", dict(rows))
    for name, v in nz.items():
        print(f"{name} non-blank PMG rows 78-189: {sorted(v)}")
    for pc, c in sorted(beams.items()):
        print(f"${pc} beam (line, cycle):", dict(c))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("check", "fuzz", "window"))
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    if a.cmd == "fuzz":
        return fuzz()
    files = a.files or default_captures()
    return check(files, a.json) if a.cmd == "check" else window(files)


if __name__ == "__main__":
    raise SystemExit(main())
