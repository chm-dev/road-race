#!/usr/bin/env python3
"""Stage 3 prototype B (tile road): per-frame road data from the validated model, state counts, NES renders.

    python -I tools/spike_b_road.py extract tests/data/road_trace_*.json.gz     # -> build/scratch/spike_b/lines_<scn>.npz
    python -I tools/spike_b_road.py count [--json tests/data/spike_b_counts.json]

Geometry (spec 7a, config.h, D15): wide-playfield pixel p (0..191) of beam line L shows linear bitmap pixel
pix0_L + p (pix0 from road_model.nes_lines).  The NES shows Atari p = 12 + (2k+1)//3 at NES column 2 + k
(k = 0..251; same rule as tools/resample15.py: Atari pixel x covers NES [x_nes(x), x_nes(x+1)),
x_nes(x) = (3x)>>1, and an even Atari shift 2m is exactly 3m NES px).

Road band = beam 83-184 (102 lines, 51 pairs).  NES pixel values are the Atari colour indices 0-3
(0 COLBK ground, 1 COLPF0, 2 COLPF1, 3 COLPF2 road); colours are counted separately.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import road_model as rm  # noqa: E402
from road_validate import base_memory, bitmap_at, load  # noqa: E402

ROOT = rm.ROOT
SCR = ROOT / "build" / "scratch" / "spike_b"
LINES = list(range(70, 185))          # 13 horizon + 102 road
ROAD0 = 83
NES_W = 256
MARGIN = 2
# NES column -> Atari wide-playfield pixel p (columns 0,1 and 254,255 extend the rule: margin content)
COL2P = np.array([12 + (2 * (j - MARGIN) + 1) // 3 if j >= MARGIN else 12 - (MARGIN - j) for j in range(NES_W)],
                 dtype=np.int32)
COL2P = np.minimum(COL2P, 191)
VIS = slice(MARGIN, MARGIN + 252)     # the 252 compared NES columns


def frame_records(path: Path):
    doc = load(path)
    base = base_memory(doc)
    for f in doc["frames"]:
        zg = bytes.fromhex(f["zg"])
        zd = bytearray(zg)
        dd = bytes.fromhex(f["zd_diff"])
        for k in range(0, len(dd), 2):
            zd[dd[k]] = dd[k + 1]
        m = bytearray(base)
        m[0:0x100] = zd
        m[0x0A00:0x0AF0] = bytes.fromhex(f["dl"])
        m[0x74A6:0x750F] = bytes.fromhex(f["hs"])
        m[0x9B5A:0x9B61] = bytes.fromhex(f["s9b"])
        bm = bitmap_at(doc, f)
        m[0x2000:0x4000] = bm
        g = rm.vbi_state(m)
        out, _ = rm.decode(m, zd[0x07], g)
        nl = rm.nes_lines(out, m)
        yield doc["scenario"], f, zg, zd, bytes(bm), nl, g


def extract(paths: list[Path]) -> None:
    SCR.mkdir(parents=True, exist_ok=True)
    for p in paths:
        pix0, cols, meta, bmid = [], [], [], []
        bms: dict[bytes, int] = {}
        scn = None
        for scn, f, zg, zd, bm, nl, g in frame_records(p):
            pix0.append([e["pix0"] for e in nl])
            cols.append([[e["colbk"], e["colpf0"], e["colpf1"], e["colpf2"]] for e in nl])
            meta.append([f["i"], 1 if zg[0x2F] & 0x80 else 0, zg[0x2B], zg[0x5E], zg[0x60], zg[0x6A], zg[0x6D],
                         zg[0x5F], zg[0x7C], zd[0x07], zg[0x02], zd[0x33]])
            h = hashlib.sha1(bm).digest()
            if h not in bms:
                bms[h] = len(bms)
                (SCR / f"bm_{scn}_{bms[h]:03d}.bin").write_bytes(bm)
            bmid.append(bms[h])
        np.savez_compressed(SCR / f"lines_{scn}.npz", pix0=np.array(pix0, np.int32), cols=np.array(cols, np.uint8),
                            meta=np.array(meta, np.int32), bmid=np.array(bmid, np.int16))
        print(f"{p.name}: {len(pix0)} frames, {len(bms)} distinct bitmaps -> lines_{scn}.npz")


META = ("i", "odd", "z2B", "z5E", "z60", "z6A", "z6D", "z5F", "z7C", "z07", "z02", "z33")


def load_scn(scn: str):
    d = np.load(SCR / f"lines_{scn}.npz")
    bms = [np.frombuffer((SCR / f"bm_{scn}_{k:03d}.bin").read_bytes(), np.uint8) for k in range(int(d["bmid"].max()) + 1)]
    return d["pix0"], d["cols"], d["meta"], d["bmid"], bms


def unpack(bm: np.ndarray) -> np.ndarray:
    """8 KB mode-E bitmap -> linear pixel array (32768 values 0-3)."""
    return np.stack([(bm >> 6) & 3, (bm >> 4) & 3, (bm >> 2) & 3, bm & 3], axis=1).reshape(-1)


def render(pix0_row: np.ndarray, lin: np.ndarray) -> np.ndarray:
    """per-line pix0 (n,) -> NES pixel values (n, 256)."""
    idx = pix0_row[:, None] + COL2P[None, :]
    idx = np.clip(idx, 0, lin.size - 1)
    return lin[idx]


def tiles_of(img: np.ndarray, y0: int = 0) -> list[bytes]:
    """img (h, 256) values 0-3, tile rows from y0 (pad with the previous line? no: rows outside = 0)."""
    h = img.shape[0]
    rows = (h + y0 + 7) // 8
    pad = np.zeros((rows * 8, NES_W), np.uint8)
    pad[y0:y0 + h] = img
    t = pad.reshape(rows, 8, 32, 8).transpose(0, 2, 1, 3)
    return [t[r, c].tobytes() for r in range(rows) for c in range(32)]


def count(args) -> None:
    scns = [p.name[6:-4] for p in sorted(SCR.glob("lines_*.npz"))]
    res = {}
    all_tiles = Counter()
    all_tiles_nomark = Counter()
    all_states = set()
    all_shapes = set()
    per_frame_tiles = []
    nt_changes = []
    for scn in scns:
        pix0, cols, meta, bmid, bms = load_scn(scn)
        lins = [unpack(b) for b in bms]
        base_lin = unpack(np.frombuffer((ROOT / "assets/atari/extracted/road_bitmap_2000_3fff.bin").read_bytes(), np.uint8))
        rp = pix0[:, 13:]                          # road lines 83..184
        # pair offsets: value relative to line's road row is not needed for counts; use pix0 directly
        states = {tuple(r) for r in rp.tolist()}
        shapes = {tuple((r - r[0]).tolist()) for r in rp}
        all_states |= {(scn,) + s for s in states}
        all_shapes |= shapes
        prev_nt = None
        tile_ids: dict[bytes, int] = {}
        scn_tiles = Counter()
        for k in range(len(rp)):
            img = render(rp[k], lins[bmid[k]])
            img0 = render(rp[k], base_lin)
            ts = tiles_of(img)
            for t in ts:
                all_tiles[t] += 1
                scn_tiles[t] += 1
            for t in tiles_of(img0):
                all_tiles_nomark[t] += 1
            per_frame_tiles.append(len(set(ts)))
            nt = [tile_ids.setdefault(t, len(tile_ids)) for t in ts]
            if prev_nt is not None:
                nt_changes.append(sum(1 for a, b in zip(nt, prev_nt) if a != b))
            prev_nt = nt
        res[scn] = {"frames": len(rp), "exact_road_states": len(states), "shapes_rel_top_pair": len(shapes),
                    "unique_tiles": len(scn_tiles)}
        print(scn, res[scn])
    nt_changes = np.array(nt_changes)
    res["all"] = {"exact_road_states": len(all_states), "shapes_rel_top_pair": len(all_shapes),
                  "unique_tiles_with_markings": len(all_tiles), "unique_tiles_no_markings": len(all_tiles_nomark),
                  "tiles_per_frame_max": max(per_frame_tiles), "tiles_per_frame_p50": int(np.median(per_frame_tiles)),
                  "nt_cells_changed_per_frame_max": int(nt_changes.max()), "p95": int(np.percentile(nt_changes, 95)),
                  "p50": int(np.median(nt_changes))}
    print(res["all"])
    if args.json:
        Path(args.json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")


P0C = 76                     # canonical top-pair position: shape images are drawn at p_0 = P0C + parity


def model_memory() -> bytearray:
    """RAM of a traced even 'day' frame at the DLI (DL, HSCROL table, static tables), $33 = 8."""
    for scn, f, zg, zd, bm, nl, g in frame_records(ROOT / "tests/data/road_trace_day.json.gz"):
        if not zg[0x2F] & 0x80 and zd[0x33] == 8:
            doc = load(ROOT / "tests/data/road_trace_day.json.gz")
            m = base_memory(doc)
            m[0:0x100] = zd
            ptr = zg[9] | zg[10] << 8
            m[ptr:ptr + 8] = bytes.fromhex(f["p09"])
            m[0x0A00:0x0AF0] = bytes.fromhex(f["dl"])
            m[0x74A6:0x750F] = bytes.fromhex(f["hs"])
            m[0x9B5A:0x9B61] = bytes.fromhex(f["s9b"])
            m[0x2000:0x4000] = bm
            return m
    raise SystemExit("no even frame")


def road_pix0(m: bytearray, c5e: int, c60: int, p0: int | None) -> tuple[list[int], int]:
    """Run geometry -> accumulate -> DL build -> decode for curve state ($5E, $60); p0 overrides $7C.
    Returns (pix0 of beam 83..184, $7C)."""
    mm = bytearray(m)
    mm[0x5E] = c5e; mm[0x60] = c60; mm[0x33] = 8
    rm.geometry(mm)
    p7c = mm[0x7C]
    if p0 is not None:
        mm[0x7C] = p0
    rm.accumulate(mm)
    rm.dl_build(mm)
    out, _ = rm.decode(mm, mm[0x07], rm.vbi_state(mm))
    return [rm.source(out[ln])["pix0"] for ln in range(83, 185)], p7c


def road_rel(m: bytearray, c5e: int, c60: int) -> tuple[int, ...]:
    """rel_k = p_k - p_0 (k = 0..50) from geometry + accumulate (independent of p_0 while no p_k wraps)."""
    mm = bytearray(m)
    mm[0x5E] = c5e; mm[0x60] = c60; mm[0x33] = 8
    rm.geometry(mm)
    mm[0x7C] = 128
    rm.accumulate(mm)
    return tuple(mm[0xE5 - 2 * k] - 128 for k in range(51))


def shape_p0c(rel, valid=None) -> int:
    """canonical even p_0 of a shape: middle of its valid range (pix0_L = C_L - p_k on every line)."""
    if valid:
        lo, hi = valid
    else:
        lo, hi = -min(rel), 255 - max(rel)
    return ((lo + hi) // 2) & ~1


def valid_range(m, c5e, c60, C, rel) -> tuple[int, int]:
    """longest run of p_0 values where the model's window is exactly C_L - p_k (no wrap, no LMS-hi step)."""
    ok = []
    for p0 in range(256):
        pe = nat9(np.array(road_pix0(m, c5e, c60, p0)[0])[None, :])[0]
        ok.append(bool((pe == C - (p0 + np.repeat(np.array(rel), 2))).all()))
    best, cur, start, bs = 0, 0, 0, 0
    for i, v in enumerate(ok + [False]):
        if v:
            if cur == 0:
                start = i
            cur += 1
            if cur > best:
                best, bs = cur, start
        else:
            cur = 0
    return bs, bs + best - 1


def shapes(args) -> None:
    """Full shape space: every valid $5E x $60 -> rel vectors, canonical p_0 and pix0 at p0c + parity
    -> build/scratch/spike_b/shapes.npz."""
    m = model_memory()
    # C_L from a straight road at p_0 = 120 (inside every range seen live)
    rel0 = road_rel(m, 0, 0)
    C = nat9(np.array(road_pix0(m, 0, 0, 120)[0])[None, :])[0] + 120 + np.repeat(np.array(rel0), 2)
    seen: dict[tuple, int] = {}
    keys, rels, imgs, p0c, vr = [], [], [], [], []
    for c5e in range(256):
        if c5e >> 6 == 2 or (c5e >> 4) & 3 == 2:
            continue
        for c60 in range(256):
            rel = road_rel(m, c5e, c60)
            if rel not in seen:
                seen[rel] = len(rels)
                rels.append(rel)
                v = valid_range(m, c5e, c60, C, rel)
                vr.append(v)
                c = shape_p0c(rel, v)
                p0c.append(c)
                imgs.append([road_pix0(m, c5e, c60, c + b)[0] for b in (0, 1)])
            keys.append([c5e, c60, seen[rel]])
    np.savez_compressed(SCR / "shapes.npz", pix0=np.array(imgs, np.int32), keys=np.array(keys, np.int32),
                        rel=np.array(rels, np.int32), p0c=np.array(p0c, np.int32), valid=np.array(vr, np.int32),
                        C=C)
    w = [b - a + 1 for a, b in vr]
    print(f"{len(rels)} distinct shapes (rel_k) over {len(keys)} ($5E,$60) codes; "
          f"valid p_0 range width min {min(w)} median {int(np.median(w))}; lo max {max(a for a, b in vr)} hi min {min(b for a, b in vr)}")


def load_shapes():
    d = np.load(SCR / "shapes.npz")
    return d["pix0"], d["keys"], d["rel"], d["p0c"]


def c_lines() -> np.ndarray:
    """C_L (102 road lines) with pix0_L = C_L - p_k(L) (natural rows for the jump-back pair 9)."""
    return np.load(SCR / "shapes.npz")["C"]


def nat9(v: np.ndarray) -> np.ndarray:
    """pair 9 (lines 101-102) -> natural rows (+20 rows): it shows the same pixels (spec 7a/7e)."""
    v = v.copy()
    for i in (18, 19):
        v[..., i] = np.where(v[..., i] < 14000, v[..., i] + 3840, v[..., i])
    return v


def trace_states(scn: str):
    """per frame: (p_k[51] from pix0, shape id or -1, p_0)."""
    pix, keys, rel, p0c = load_shapes()
    C = c_lines()
    smap = {tuple(r.tolist()): i for i, r in enumerate(rel)}
    pix0, cols, meta, bmid, bms = load_scn(scn)
    rp = nat9(pix0[:, 13:])
    p = (C[None, :] - rp)[:, ::2]
    out = []
    for k in range(len(p)):
        r = tuple((p[k] - p[k, 0]).tolist())
        out.append((p[k], smap.get(r, -1), int(p[k, 0])))
    return out


U0, UW = -128, 512                      # nametable-space columns u = U0 .. U0+UW-1 (X = u mod 512)
U2P = np.array([12 + (2 * (u - MARGIN) + 1) // 3 for u in range(U0, U0 + UW)], dtype=np.int64)
NT_Y0 = 2                               # road line 0 at nametable pixel row 2 (band ends on a tile boundary)


def marking_bitmaps() -> list[np.ndarray]:
    """16 bitmaps (linear pixels) = base bitmap + the markings of phase 0..15 (road_model.markings)."""
    base = (ROOT / "assets/atari/extracted/road_bitmap_2000_3fff.bin").read_bytes()
    out = []
    img = rm.load_image()
    for ph in range(16):
        m = bytearray(img)
        m[0x2000:0x4000] = base
        m[0x5D] = 0; m[0x5F] = 0; m[0x2B] = (ph << 4) | 8
        rm.markings(m)
        out.append(unpack(np.frombuffer(bytes(m[0x2000:0x4000]), np.uint8)))
    return out


def shape_image(pix0_102: np.ndarray, lin: np.ndarray) -> np.ndarray:
    """road image in nametable space: (104, 512) values 0-3, rows 0-1 unused (0)."""
    idx = nat9(pix0_102[None, :])[0][:, None] + U2P[None, :]
    img = np.zeros((104, UW), np.uint8)
    img[NT_Y0:] = lin[np.clip(idx, 0, lin.size - 1)]
    return img


def img_tiles(img: np.ndarray) -> np.ndarray:
    """(104, 512) -> (13, 64, 16) bytes? -> keep as (13, 64, 64) pixel blocks flattened to bytes keys."""
    return img.reshape(13, 8, UW // 8, 8).transpose(0, 2, 1, 3).reshape(13, UW // 8, 64)


def tiles(args) -> None:
    pix, keys, rel, p0c = load_shapes()
    mk = marking_bitmaps()
    base = unpack(np.frombuffer((ROOT / "assets/atari/extracted/road_bitmap_2000_3fff.bin").read_bytes(), np.uint8))
    used = set()
    for scn in ("day", "night", "snow", "fog", "city", "steering"):
        used |= {s for p, s, p0 in trace_states(scn) if s >= 0}
    res = {}
    for name, sel in (("all_shapes", range(len(rel))), ("trace_shapes", sorted(used))):
        t_nom, t_mk = set(), set()
        per_img_max = 0
        row_pat = [set() for _ in range(13)]
        for s in sel:
            for b in (0, 1):
                tb = img_tiles(shape_image(pix[s, b], base))
                for r in range(13):
                    row_pat[r].add(tb[r].tobytes())
                ks = {tb[r, c].tobytes() for r in range(13) for c in range(64)}
                t_nom |= ks
                if args.markings:
                    for ph in range(16):
                        tm = img_tiles(shape_image(pix[s, b], mk[ph]))
                        km = {tm[r, c].tobytes() for r in range(13) for c in range(64)}
                        t_mk |= km
                        per_img_max = max(per_img_max, len(km))
        res[name] = {"shape_images": len(sel) * 2, "unique_tiles_no_markings": len(t_nom),
                     "unique_tiles_with_16_markings": len(t_mk) if args.markings else None,
                     "tiles_per_image_max": per_img_max, "row_patterns_no_markings": [len(x) for x in row_pat]}
        print(name, res[name])
    if args.json:
        Path(args.json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- layout 2: road at X = 0 (p_0 baked into the nametable)
TRAIN = ("day", "night", "snow", "fog", "city", "steering")


def phase_of_bitmaps(bms, mk) -> list[int]:
    out = []
    for b in bms:
        lin = unpack(b)
        out.append(next(ph for ph in range(16) if (lin[60 * 192:] == mk[ph][60 * 192:]).all()))   # road rows only
    return out


def screen_road(pix0_102: np.ndarray, lin: np.ndarray) -> np.ndarray:
    """(104, 256): road lines at nametable rows 2..103 (tile rows 0..12), screen-space NES columns."""
    img = np.zeros((104, NES_W), np.uint8)
    img[NT_Y0:] = render(pix0_102, lin)
    return img


def tiles13(img: np.ndarray) -> np.ndarray:
    """(104, 256) -> (13, 32, 64)"""
    return img.reshape(13, 8, 32, 8).transpose(0, 2, 1, 3).reshape(13, 32, 64)


def vis_mask() -> np.ndarray:
    """(13, 32, 64) bool: pixels that are compared (road rows, NES columns 2..253)."""
    m = np.zeros((104, NES_W), bool)
    m[NT_Y0:, VIS] = True
    return tiles13(m)


def trace_frames(scn: str, mk):
    """yield (p_k[51], phase, exact (104,256) image from the model's own pix0) for each frame."""
    pix0, cols, meta, bmid, bms = load_scn(scn)
    ph = phase_of_bitmaps(bms, mk)
    st = trace_states(scn)
    for k in range(len(pix0)):
        yield st[k][0], ph[bmid[k]], screen_road(pix0[k, 13:], mk[ph[bmid[k]]]), meta[k]


def nes_road(p: np.ndarray, phase: int, mk, C) -> np.ndarray:
    """the road the NES draws from p_k: pix0_L = C_L - p_k (natural pair 9)."""
    return screen_road(C - np.repeat(p, 2), mk[phase])


# tile distance: cost of showing code pixel c where the exact pixel is t (values 0 ground, 1/2 line colours,
# 3 road).  A lost or misplaced line pixel (edge / centre marking) costs LINE_COST, a ground/road swap 1.
LINE_COST = 3


def cost_matrix(line_cost: int) -> np.ndarray:
    m = np.ones((4, 4), np.int32) - np.eye(4, dtype=np.int32)
    for t in range(4):
        for c in range(4):
            if t != c and (t in (1, 2) or c in (1, 2)):
                m[t, c] = line_cost
    return m


def tdist(T: np.ndarray, c: np.ndarray, cm: np.ndarray) -> np.ndarray:
    return cm[T, c[None, :]].sum(1)


def kmedoids(T: np.ndarray, w: np.ndarray, n: int, keep: list[int], iters: int = 15, cm=None):
    """weighted k-medoids.  T (M, 64) uint8, w (M,) weights, cm 4x4 pixel cost."""
    if cm is None:
        cm = cost_matrix(1)
    order = np.argsort(-w)
    init = list(dict.fromkeys(keep + order.tolist()))[:n]
    codes = T[init].copy()
    for it in range(iters):
        d = np.stack([tdist(T, c, cm) for c in codes], 1)                 # (M, n)
        a = d.argmin(1)
        new = codes.copy()
        for j in range(n):
            mem = np.nonzero(a == j)[0]
            if len(mem) == 0:
                continue
            if len(mem) > 1500:
                mem = mem[np.argsort(-w[mem])[:1500]]
            sub = T[mem]
            dd = np.stack([tdist(sub, s, cm) for s in sub], 0)            # dd[i, k] = cost(exact k, code i)
            best = mem[(dd * w[mem][None, :]).sum(1).argmin()]
            new[j] = T[best]
        for j, kidx in enumerate(keep):                                    # forced codes stay
            new[j] = T[kidx]
        if (new == codes).all():
            break
        codes = new
    d = np.stack([tdist(T, c, cm) for c in codes], 1)
    a = d.argmin(1)
    return codes, a, float((d[np.arange(len(T)), a] * w).sum())


def vq(args) -> None:
    mk = marking_bitmaps()
    C = c_lines()
    vm = vis_mask()
    tid: dict[bytes, int] = {}
    tw: list[float] = []
    frames = []
    for scn in TRAIN:
        for p, ph, exact, meta in trace_frames(scn, mk):
            nes = nes_road(p, ph, mk, C)
            assert ((nes != exact)[NT_Y0:, VIS]).sum() == 0, (scn, "NES-side render differs from the model")
            tb = tiles13(nes)
            ids = np.empty((13, 32), np.int32)
            for r in range(13):
                for c in range(32):
                    k = tb[r, c].tobytes()
                    if k not in tid:
                        tid[k] = len(tid); tw.append(0.0)
                    ids[r, c] = tid[k]
                    tw[ids[r, c]] += 1
            frames.append((scn, ids))
    T = np.frombuffer(b"".join(tid.keys()), np.uint8).reshape(-1, 64)
    w = np.array(tw)
    keep = [tid[bytes(64)], tid[bytes([3] * 64)]]
    print(f"exact unique tiles (train traces, layout X=0): {len(T)}")
    res = {"exact_unique_tiles": len(T)}
    cm = cost_matrix(args.line_cost)
    for n in args.n:
        codes, a, cost = kmedoids(T, w ** args.wpow, n, keep, cm=cm)
        dist = (T != codes[a]).sum(1)
        # per-frame mismatches on visible pixels, and how many of them are line pixels (edge/centre) of the exact picture
        vis_err, line_err = [], []
        for scn, ids in frames:
            e = le = 0
            for r in range(13):
                for c in range(32):
                    t = ids[r, c]
                    if dist[t]:
                        bad = (T[t] != codes[a[t]]) & vm[r, c]
                        e += int(bad.sum())
                        le += int((bad & ((T[t] == 1) | (T[t] == 2))).sum())
            vis_err.append(e)
            line_err.append(le)
        ve = np.array(vis_err); le = np.array(line_err)
        res[f"N{n}"] = {"err_px_per_frame_mean": round(float(ve.mean()), 1), "p95": int(np.percentile(ve, 95)),
                        "max": int(ve.max()), "frames_exact": int((ve == 0).sum()), "frames": len(ve),
                        "exact_line_px_lost_mean": round(float(le.mean()), 1), "exact_line_px_lost_max": int(le.max())}
        print(n, res[f"N{n}"])
        np.savez_compressed(SCR / f"vq_N{n}.npz", T=T, codes=codes, a=a, w=w)
    if args.json:
        Path(args.json).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("extract"); a.add_argument("traces", nargs="+", type=Path)
    c = sub.add_parser("count"); c.add_argument("--json")
    sub.add_parser("shapes")
    t = sub.add_parser("tiles"); t.add_argument("--json"); t.add_argument("--markings", action="store_true")
    v = sub.add_parser("vq"); v.add_argument("--json"); v.add_argument("-n", type=int, nargs="+", default=[128, 256])
    v.add_argument("--line-cost", type=int, default=LINE_COST); v.add_argument("--wpow", type=float, default=1.0)
    args = ap.parse_args()
    if args.cmd == "vq":
        vq(args)
    elif args.cmd == "extract":
        extract(args.traces)
    elif args.cmd == "shapes":
        shapes(args)
    elif args.cmd == "tiles":
        tiles(args)
    else:
        count(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
