#!/usr/bin/env python3
"""Stage 5 step 3 prep (docs/STAGE5_OAM_DESIGN.md section 6): NES-side numbers from the validated Atari sprite model
(tools/atari_sprite_model.py, read only) and its captures tests/data/re_sprites_*.json.gz.

  python -I tools/nes_oam_scene.py chr              # static per-leg 8x16 tile sets: as is / flip dedupe / snap / both
  python -I tools/nes_oam_scene.py scene [--json f] # per display: tiles needed, new tiles per frame, LRU uploads,
                                                    # OAM build cost estimate (all 9 captures, 11,300 displays)
  python -I tools/nes_oam_scene.py overlap          # roadside pixels the Atari hides behind PF0-2 (113 shot displays)

The tile-set code of `chr` is copied from tools/atari_sprite_chr.py (RE worker's; `as is` reproduces its numbers) with
two switches added: flip dedupe (H, V, HV; 8x16 V-flip flips the whole pair) and snap (single-width shapes at even
colour clocks only, i.e. one pixel pattern)."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sprite_model as sm  # noqa: E402
import road_model as rm  # noqa: E402

IMG = bytearray(sm.IMAGE)
IDX = json.loads((sm.ROOT / "assets/atari/extracted/sprites/index.json").read_text())


# ----------------------------------------------------------------------------- copied from atari_sprite_chr.py
def nes_rows(rows_cc, par):
    out = []
    for cc in rows_cc:
        d = {}
        for k, v in enumerate(cc):
            c = k + par
            for x in range((c * 3) >> 1, ((c + 1) * 3) >> 1):
                d[x - ((par * 3) >> 1)] = v
        out.append([d.get(x, 0) for x in range(max(d) + 1)])
    return out


def tiles(rows_px):
    rows = [r for r in rows_px]
    while rows and not any(rows[0]): rows.pop(0)
    while rows and not any(rows[-1]): rows.pop()
    if not rows:
        return set()
    w = max(len(r) for r in rows)
    rows = [r + [0] * (w - len(r)) for r in rows]
    cols = [x for x in range(w) if any(r[x] for r in rows)]
    x0 = cols[0]
    out = set()
    for s in range(0, len(rows), 16):
        strip = rows[s:s + 16] + [[0] * w] * max(0, 16 - len(rows[s:s + 16]))
        for tx in range(x0, cols[-1] + 1, 8):
            t = tuple(tuple(r[tx + i] if tx + i < w else 0 for i in range(8)) for r in strip)
            if any(any(r) for r in t):
                out.add(t)
    return out


def bits(b, mult):
    return [v for i in range(8) for v in [b >> (7 - i) & 1] * mult]


def player(p0, p1):
    rows = []
    for a, b in zip(p0, p1):
        A, B = bits(a, 2), bits(b, 2)
        rows.append([1 if x else (2 if y else 0) for x, y in zip(A, B)])
    return rows


def traffic_mult(pg, band):
    return 2 if band < 2 and pg not in (0x97, 0x91) and pg < 0x9C or (band < 2 and pg >= 0x9C) else 1


def traffic(pg, band, hi, lo, mem):
    mult = traffic_mult(pg, band)
    rows = []
    for o in range(hi, lo - 1, -1):
        A, B = bits(mem[pg * 256 + o], mult), bits(mem[(pg - 1) * 256 + o], mult)
        rows.append([1 if x else (2 if y else 0) for x, y in zip(A, B)])
    return rows


def roadside(t, a):
    src = IMG[0x86F1 + t] << 8 | IMG[0x87F8 + a]
    sz = IMG[0x10F6 + t] if a < 2 else 0
    mult = 2 if sz else 1
    rows = []
    for b in IMG[src:src + 17]:
        row = []
        for k in (3, 2, 1, 0):
            for bit in (1, 0):
                row += [1 if b >> (2 * k + bit) & 1 else 0] * mult
        rows.append(row)
    return rows, mult


# ----------------------------------------------------------------------------- variants
def canon(t):
    h = tuple(tuple(reversed(r)) for r in t)
    v = tuple(reversed(t))
    hv = tuple(reversed(h))
    return min(t, h, v, hv)


def tset_of(rows, mult, snap):
    pars = (0,) if (snap and mult == 1) else (0, 1)
    s = set()
    for p in pars:
        s |= tiles(nes_rows(rows, p))
    return s


SLICES = IDX["traffic_slices_measured"]


def leg_sets(snap):
    blink = [bytearray(IMG), bytearray(IMG)]
    blink[0][0x993A] = 0xC3; blink[1][0x993A] = 0x00

    def tr(pages, mems):
        s = set()
        for name, v in SLICES.items():
            pg = int(name[9:11], 16); band = int(name[-1])
            if pg not in pages:
                continue
            hi, lo = int(v["p2"][3:5], 16), int(v["p2"][-2:], 16)
            for mem in mems:
                s |= tset_of(traffic(pg, band, hi, lo, mem), traffic_mult(pg, band), snap)
        return s
    car = set()
    p0, p1 = list(IMG[0x8CD9:0x8CD9 + 13]), list(IMG[0x8CCC:0x8CCC + 13])
    for y in range(3):
        for r172 in (0x3C, 0xBD):
            q0 = list(p0); q0[2] = r172
            q0[10:13] = IMG[0x9400 | IMG[0x9626 + y]:(0x9400 | IMG[0x9626 + y]) + 3]
            car |= tset_of(player(q0, p1), 2, snap)
    cloud = set()
    for mult in (2, 1):
        cloud |= tset_of([bits(b, mult) for b in IMG[0x10E6:0x10E6 + 7]], mult, snap)

    def rs(types):
        s = set()
        for t in types:
            for a in range(6):
                rows, mult = roadside(t, a)
                s |= tset_of(rows, mult, snap)
        return s
    res = OrderedDict()
    res["day (terrain 09/0B/0C)"] = (tr({0x97, 0x99, 0x9B}, blink), car, rs({0, 1, 2, 3}), cloud)
    res["day (terrain 0A)"] = (tr({0x97, 0x99, 0x9B}, blink), car, rs({0, 1, 2, 4}), cloud)
    res["night/fog (terrain 0E)"] = (tr({0x91, 0x93, 0x95}, [IMG]), car, rs({1, 2, 8}), cloud)
    res["night/fog (terrain 0D/0A)"] = (tr({0x91, 0x93, 0x95}, [IMG]), car, rs({1, 2, 7}), cloud)
    res["construction/steering ($9D)"] = (tr({0x9D}, [IMG]), car, rs({0, 1, 2, 4}), cloud)
    res["rain/condemned ($9F)"] = (tr({0x9F}, [IMG]), car, rs({0, 1, 2, 5}), cloud)
    return res


def cmd_chr():
    out = {}
    for snap in (False, True):
        sets = leg_sets(snap)
        for flip in (False, True):
            tag = {(False, False): "a_as_is", (False, True): "b_flip", (True, False): "c_snap", (True, True): "d_both"}[(snap, flip)]
            out[tag] = {}
            for k, parts in sets.items():
                f = (lambda s: {canon(t) for t in s}) if flip else (lambda s: s)
                t, c, r, cl = (f(p) for p in parts)
                out[tag][k] = {"traffic": len(t), "car": len(c), "roadside": len(r), "cloud": len(cl),
                               "total": len(t | c | r | cl), "no_cloud": len(t | c | r), "traffic+car": len(t | c)}
    for tag, v in out.items():
        print(tag)
        for k, n in v.items():
            print(f"   {k:32s} {n}")
    return out


# ----------------------------------------------------------------------------- per display (captures)
def strip_tiles(o, rows):
    """8x16 tiles (content relative to the sprite's left edge) of one object strip, the left edges, clipped flag."""
    val = {}
    for ln in rows:
        best = {}
        for h, layer in sm.visible_pixels(o, ln):
            if h not in best or layer < best[h]:
                best[h] = layer
        for h, layer in best.items():
            v = 1 if o["kind"] in ("roadside", "cloud0", "cloud1") else 1 + layer
            for c in sm.nes_cols(h):
                val[(ln, c)] = v
    cols = {c for (_, c) in val}
    edges = sm.cover8(cols)
    out = []
    for e in edges:
        t = tuple(tuple(val.get((ln, e + i), 0) for i in range(8)) for ln in range(rows[0], rows[0] + 16))
        out.append((e, t))
    return out


def display(m):
    lines = sm.dli_lines(m)
    objs = [o for o in sm.pmg_objects(m, lines) if any(sm.visible_pixels(o, ln) for ln in o["rows"])]
    res = {"tiles": set(), "sprites": 0, "objects": 0, "clipped": 0, "by_kind": Counter()}
    for o in objs:
        rows = sorted(ln for ln in o["rows"] if sm.visible_pixels(o, ln))
        res["objects"] += 1
        part = o["x"] < sm.VIS0 or o["x"] + o["w"] > sm.VIS1
        for s in range(rows[0], rows[-1] + 1, 16):
            strip = [ln for ln in rows if s <= ln < s + 16]
            if not strip:
                continue
            for e, t in strip_tiles(o, list(range(s, s + 16))):
                res["tiles"].add((o["kind"], t))
                res["sprites"] += 1
                res["by_kind"][o["kind"]] += 1
                if part or e > 248:
                    res["clipped"] += 1
    return res


def pct(c: Counter, q):
    n = sum(c.values()); acc = 0
    for k in sorted(c):
        acc += c[k]
        if acc >= q * n:
            return k
    return None


def summ(c: Counter):
    n = sum(c.values())
    return {"max": max(c) if c else 0, "p99": pct(c, 0.99), "p999": pct(c, 0.999),
            "mean": round(sum(k * v for k, v in c.items()) / max(1, n), 2), "n": n}


# OAM build cost model (cycles): FEASIBILITY "extras budget" (spike xa.s) + this design's per-object bookkeeping
C_FIX, C_OBJ, C_SPR, C_CLIP, C_HIDE = 80, 135 + 30 + 60, 37, 33, 4


def cmd_scene(jsonout):
    caps = sm.captures([])
    per = {"tiles": Counter(), "tiles_flip": Counter(), "new": Counter(), "new_flip": Counter(),
           "sprites": Counter(), "objects": Counter(), "cost": Counter()}
    lru = {k: Counter() for k in (41, 64, 127)}
    worst_cost = (0, None)
    by_cap = {}
    for path in caps:
        prev = None                                       # first display of a capture = cold cache (a leg start
        cache = {k: OrderedDict() for k in lru}           # preloads with the display off): primes, not counted
        cmax = Counter()
        for r in sm.records(sm.load(path)):
            m = sm.mem_with(r["zd"], r["pd"], r["s9b"], r["s9f"])
            d = display(m)
            T = {t for _, t in d["tiles"]}
            TF = {canon(t) for t in T}
            per["tiles"][len(T)] += 1; per["tiles_flip"][len(TF)] += 1
            if prev is not None:
                per["new"][len(T - prev)] += 1
                per["new_flip"][len({canon(t) for t in T} - {canon(t) for t in prev})] += 1
            per["sprites"][d["sprites"]] += 1; per["objects"][d["objects"]] += 1
            cost = C_FIX + C_OBJ * d["objects"] + C_SPR * d["sprites"] + C_CLIP * d["clipped"] + C_HIDE * (60 - min(60, d["sprites"]))
            per["cost"][cost // 100 * 100] += 1
            if cost > worst_cost[0]:
                worst_cost = (cost, (path.name, r["i"], d["objects"], d["sprites"], d["clipped"], dict(d["by_kind"])))
            for k, c in cache.items():
                up = 0
                for t in T:
                    if t in c:
                        c.move_to_end(t)
                    else:
                        up += 1
                        c[t] = True
                        while len(c) > k:
                            for old in c:                      # evict the least recent not shown now
                                if old not in T:
                                    del c[old]; break
                            else:
                                break
                if prev is not None:
                    lru[k][up] += 1
                    cmax[k] = max(cmax[k], up)
            prev = T
        by_cap[path.name] = dict(cmax)
        print(f"{path.name}: done", flush=True)
    res = {k: summ(v) for k, v in per.items()}
    res["lru_uploads"] = {k: summ(v) for k, v in lru.items()}
    res["lru_hist"] = {k: dict(sorted(v.items())) for k, v in lru.items()}
    res["lru_max_by_capture"] = by_cap
    res["worst_cost"] = worst_cost
    res["cost_model"] = {"fixed": C_FIX, "per_object": C_OBJ, "per_sprite": C_SPR, "per_clipped": C_CLIP, "per_hidden": C_HIDE}
    print(json.dumps(res, indent=1, default=str))
    if jsonout:
        Path(jsonout).write_text(json.dumps(res, indent=1, default=str))


# ----------------------------------------------------------------------------- roadside vs playfield (113 shots)
def cmd_overlap():
    shotdir = sm.ROOT / "build" / "scratch" / "sprite_shots"
    tot = Counter(); per_disp = Counter(); n = 0
    for path in sm.captures([]):
        for r in sm.records(sm.load(path)):
            tag = r.get("shot")
            if not tag or not (shotdir / f"{tag}_ram.bin").exists():
                continue
            m = bytearray((shotdir / f"{tag}_ram.bin").read_bytes()) + bytearray(0x4000)
            m[0:0x100] = r["zd"]
            lines = sm.dli_lines(m)
            objs = sm.pmg_objects(m, lines)
            n += 1
            hid = vis = 0
            players = defaultdict(set)
            for o in objs:
                if o["kind"] != "roadside":
                    for ln in o["rows"]:
                        for h, _ in sm.pixels(o, ln):
                            players[ln].add(h)
            for o in objs:
                if o["kind"] != "roadside":
                    continue
                for ln in o["rows"]:
                    src = rm.source(lines[ln])
                    for h, _ in sm.visible_pixels(o, ln):
                        if h in players[ln]:
                            continue
                        d = src["pix0"] + h - 0x20
                        v = (m[0x2000 + d // 4] >> (6 - 2 * (d % 4))) & 3
                        if v:
                            hid += 1
                        else:
                            vis += 1
            tot["hidden_by_pf"] += hid; tot["shown_on_ground"] += vis
            per_disp["with_roadside"] += (hid + vis) > 0
            per_disp["with_hidden_px"] += hid > 0
            per_disp["max_hidden_px"] = max(per_disp["max_hidden_px"], hid)
    res = {"displays": n, **tot, **per_disp}
    print(json.dumps(res, indent=1))
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("chr", "scene", "overlap"))
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.cmd == "chr":
        cmd_chr()
    elif a.cmd == "scene":
        cmd_scene(a.json)
    else:
        cmd_overlap()


if __name__ == "__main__":
    main()
