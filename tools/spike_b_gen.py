#!/usr/bin/env python3
"""Stage 3 prototype B: build the tile-road data for tests/spike_b/ and report sizes / VRAM / pixel error.

    python -I tools/spike_b_road.py extract tests/data/road_trace_*.json.gz && python -I tools/spike_b_road.py shapes
    python -I tools/spike_b_gen.py [--n 128] [--stream day,night]      # -> tests/spike_b/gen/*.c, build/scratch/spike_b/gen.json

Design (docs/FEASIBILITY.md "Stage 3: prototype B"):
  * Road at X scroll 0; p_0 is baked into the nametable (no restore split before the dashboard).
  * Road lines 83..184 at nametable rows 9..21, pixel row 2 of row 9 = first road line (band ends on a tile boundary).
  * Pixel classes merged for the NES: Atari 0 ground -> 1, Atari 1/2 (edge, centre marking) -> 2, Atari 3 road -> 3.
  * N road tiles = weighted k-medoids codebook of the exact 8x8 tiles of the training traces (tools/spike_b_road.py).
  * Tile row t keys: p_k of its pairs (t=0: pairs 0-2, else 4t-1..4t+2) + the marking bits of its lines (phase).
    key -> row pattern (32 tile codes, RLE in ROM).  Live path on the NES: key -> lookup -> diff vs the RAM
    shadow -> nametable stripe.
  * Horizon: linear strip, two parity copies in a 512-px nametable pair (vertical mirroring), X scroll = 3*(x>>1).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spike_b_road as sb  # noqa: E402

ROOT = sb.ROOT
OUT = ROOT / "tests" / "spike_b" / "gen"
SCR = sb.SCR
MERGE = np.array([1, 2, 2, 3], np.uint8)
ROW0 = 9                    # nametable row of road tile row 0
GAP = 6                     # stripe split rule: 48 cycles per transfer = 6 bytes at 8 cycles/byte
PAIRS = [[0, 1, 2, 3]] + [[4 * t - 1, 4 * t, 4 * t + 1, 4 * t + 2] for t in range(1, 13)]
HZ_LINES = 13
BANK_SIZE = 16384
BANK0 = 1                   # first switchable bank used for data (GBDK _CODE_1 = bank 1 at $8000)


def merged_tiles(img: np.ndarray) -> np.ndarray:
    """(104,256) Atari values -> (13,32,64) NES values; hidden lines 0-1 copy line 2."""
    m = MERGE[img]
    m[0] = m[2]; m[1] = m[2]
    return sb.tiles13(m)


def marking_rows(mk) -> np.ndarray:
    """(16, 13) marking key per phase and tile row: the bits of the marking pixels the row shows.
    Derived from the bitmap rows the row's lines read (rows 81..174 carry markings)."""
    base = mk[0]
    out = np.zeros((16, 13), np.int32)
    # a line's canonical road row: C_L // 192 (plus the window); markings change only bitmap rows 81..174
    C = sb.c_lines()
    rows_of_line = [int((C[i] - 120 + 100) // 192) for i in range(102)]   # row under the window (p ~ 120)
    for t in range(13):
        lines = [i for i in range(102) if (i + sb.NT_Y0) // 8 == t]
        rws = sorted({r + d for i in lines for r in [rows_of_line[i]] for d in (-1, 0, 1)})
        for ph in range(16):
            sig = b"".join(mk[ph][r * 192:(r + 1) * 192].tobytes() for r in rws)   # the marking pixels it can show
            out[ph, t] = hash(sig) & 0x7FFFFFFF
        # renumber per row 0..k-1
        u = {v: i for i, v in enumerate(dict.fromkeys(out[:, t].tolist()))}
        out[:, t] = [u[v] for v in out[:, t].tolist()]
    return out


def chr_bytes(tile: np.ndarray) -> bytes:
    """64 values 0-3 -> 16 bytes NES 2bpp (plane 0 rows, then plane 1 rows)."""
    t = tile.reshape(8, 8)
    p0 = bytes(int("".join(str(v & 1) for v in row), 2) for row in t)
    p1 = bytes(int("".join(str((v >> 1) & 1) for v in row), 2) for row in t)
    return p0 + p1


def rle_row(codes: list[int], ground: int, road: int) -> bytes:
    """32 codes -> [n, (col, code)*]: only the non-ground entries; road runs as (col, road|0x80, len)."""
    out = bytearray()
    c = 0
    items = []
    while c < 32:
        v = codes[c]
        if v == ground:
            c += 1
            continue
        if v == road:
            e = c
            while e < 32 and codes[e] == road:
                e += 1
            items.append(bytes([c, 0x80 | (e - c)]))
            c = e
            continue
        items.append(bytes([c, v]))
        c += 1
    out.append(len(items))
    for it in items:
        out += it
    return bytes(out)


def clusters(row, ground: int, road: int) -> tuple[list[tuple[int, int]], int, int]:
    """feature clusters (runs of codes other than ground/road), first and last non-ground column."""
    cl = []
    c = 0
    ng = [i for i in range(32) if row[i] != ground]
    L, R = (ng[0], ng[-1]) if ng else (32, -1)
    while c < 32:
        if row[c] not in (ground, road):
            e = c
            while e + 1 < 32 and row[e + 1] not in (ground, road):
                e += 1
            cl.append((c, e))
            c = e + 1
        else:
            c += 1
    return cl, L, R


def merge_iv(iv: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    out = []
    for a, b in sorted(iv):
        if out and a - out[-1][1] - 1 <= gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


KSLOT = 3                   # cluster slots per pattern (left edge, centre, right edge)


def slots(row, ground: int, road: int) -> list[tuple[int, int]]:
    """the pattern's clusters padded/merged to KSLOT slots: more clusters -> merge the closest neighbours
    (span includes the road between them); fewer -> empty slots (a > b) at the end."""
    cl, L, R = clusters(row, ground, road)
    if L <= R and not cl:
        cl = [(L, L)]
    if cl and cl[0][0] != L:            # road starts with a road tile: the left boundary is a cluster too
        cl.insert(0, (L, L))
    if cl and cl[-1][1] != R:           # same for the right boundary (an edge tile quantised to plain road)
        cl.append((R, R))
    while len(cl) > KSLOT:
        g = [cl[i + 1][0] - cl[i][1] for i in range(len(cl) - 1)]
        i = int(np.argmin(g))
        cl[i:i + 2] = [(cl[i][0], cl[i + 1][1])]
    return cl + [(0xFF, 0x00)] * (KSLOT - len(cl))     # empty slot: start > end (unsigned, as on the NES)


def feature_spans(old, new, ground: int, road: int) -> list[tuple[int, int]]:
    """slot-wise spans: [min(start), max(end)] of old/new slot i; an empty slot uses the other one.
    Correct if every changed column lies in some slot span: checked by the caller."""
    so, sn = slots(old, ground, road), slots(new, ground, road)
    iv = []
    ng_o = [c for c in range(32) if old[c] != ground]
    ng_n = [c for c in range(32) if new[c] != ground]
    oL, oR = (ng_o[0], ng_o[-1]) if ng_o else (32, 31)
    nL, nR = (ng_n[0], ng_n[-1]) if ng_n else (32, 31)
    tail = []
    if oL != nL:                        # the left road boundary moved: ground <-> road columns
        iv.append((min(oL, nL), min(31, max(oL, nL))))
    if oR != nR:
        tail.append((min(oR, nR), max(oR, nR)))
    for (oa, ob), (na, nb) in zip(so, sn):
        if oa > ob and na > nb:
            continue
        if (oa, ob) == (na, nb) and bytes(old[oa:ob + 1]) == bytes(new[na:nb + 1]):
            continue                    # same slot content (the NES compares a per-slot check byte)
        a = min(x for x, y in ((oa, ob), (na, nb)) if x <= y)
        b = max(y for x, y in ((oa, ob), (na, nb)) if x <= y)
        iv.append((a, b))
    iv += tail
    out = []                            # sequential merge, exactly as tests/spike_b/road.s push_iv
    for a, b in iv:
        if out and a <= out[-1][1] + GAP_FS + 1:
            out[-1] = (min(out[-1][0], a), max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


GAP_FS = 3                  # custom NMI stripe format: ~34 cycles per stripe ~ 4 bytes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=128)
    ap.add_argument("--stream", default="day,night")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    mk = sb.marking_bitmaps()
    C = sb.c_lines()
    vm = sb.vis_mask()

    # ---------------------------------------------------------------- codebook (all normal traces)
    tid: dict[bytes, int] = {}
    tw: list[float] = []
    per_scn = {}
    for scn in sb.TRAIN:
        fr = []
        for p, ph, exact, meta in sb.trace_frames(scn, mk):
            tb = merged_tiles(exact)
            ids = np.empty((13, 32), np.int32)
            for r in range(13):
                for c in range(32):
                    k = tb[r, c].tobytes()
                    if k not in tid:
                        tid[k] = len(tid); tw.append(0.0)
                    ids[r, c] = tid[k]; tw[ids[r, c]] += 1
            fr.append((p, ph, ids, meta, exact))
        per_scn[scn] = fr
    T = np.frombuffer(b"".join(tid.keys()), np.uint8).reshape(-1, 64)
    w = np.array(tw)
    g_id = tid[bytes([1] * 64)]
    r_id = tid[bytes([3] * 64)]
    codes, a, _ = sb.kmedoids(T, w, args.n, [g_id, r_id])
    GROUND, ROAD = 0, 1                     # forced codes 0 and 1
    print(f"exact merged tiles {len(T)}, codebook {args.n}")

    # ---------------------------------------------------------------- per-frame rows, keys, errors
    mrow = marking_rows(mk)
    streams = args.stream.split(",")
    keys = [dict() for _ in range(13)]      # key -> pattern id (per row)
    pats = [dict() for _ in range(13)]      # pattern bytes(32) -> id
    err = []
    err_by_scn = defaultdict(list)
    states = {}
    frames_out = []
    for scn in sb.TRAIN:
        for p, ph, ids, meta, exact in per_scn[scn]:
            q = a[ids]                                         # (13, 32) codes
            bad = (T[ids] != codes[q]) & vm
            e = int(bad.sum())
            err.append(e); err_by_scn[scn].append(e)
            if scn not in streams:
                continue
            pk = tuple(int(v) for v in p)
            if pk not in states:
                states[pk] = len(states)
            for t in range(13):
                row = bytes(q[t].astype(np.uint8))
                pid = pats[t].setdefault(row, len(pats[t]))
                key = tuple(pk[k] for k in PAIRS[t]) + (int(mrow[ph, t]),)
                old = keys[t].setdefault(key, pid)
                assert old == pid, ("key not unique", scn, t, key)
            frames_out.append((scn, states[pk], ph, meta, q))
    err = np.array(err)
    rep = {"codebook": args.n, "exact_merged_tiles_train": len(T),
           "err_px_per_frame": {"mean": round(float(err.mean()), 1), "p95": int(np.percentile(err, 95)), "max": int(err.max())},
           "err_by_scn_mean": {k: round(float(np.mean(v)), 1) for k, v in err_by_scn.items()},
           "keys_per_row": [len(k) for k in keys], "patterns_per_row": [len(p) for p in pats],
           "states": len(states), "stream_frames": len(frames_out)}

    # ---------------------------------------------------------------- VRAM: stripes per frame (stream order)
    shadow = None
    stripes, nbytes, ncost = [], [], []
    prev_scn = None
    for scn, sid, ph, meta, q in frames_out:
        if scn != prev_scn:
            shadow = None
            prev_scn = scn
        if shadow is None:
            shadow = q.copy()
            continue
        ns = nb = 0
        for t in range(13):
            d = np.nonzero(q[t] != shadow[t])[0].tolist()
            if d:
                # one stripe per run of changes; gaps of > GAP unchanged bytes start a new stripe
                s0 = prev = d[0]
                for c in d[1:] + [None]:
                    if c is None or c - prev - 1 > GAP:
                        ns += 1; nb += prev - s0 + 1
                        if c is not None:
                            s0 = c
                    if c is not None:
                        prev = c
        shadow = q.copy()
        stripes.append(ns); nbytes.append(nb); ncost.append(48 * ns + 8 * nb)
    # feature-span scheme (no RAM shadow, no per-byte compare): per changed row write the union of the old and new
    # feature clusters (codes other than ground/road) and the columns between the old and new outer boundaries
    fs_b, fs_s = [], []
    fs_miss = 0
    prev_scn = None
    prevq = None
    for scn, sid, ph, meta, q in frames_out:
        if scn != prev_scn:
            prevq = None
            prev_scn = scn
        if prevq is None:
            prevq = q.copy()
            continue
        b = s = 0
        for t in range(13):
            if (q[t] == prevq[t]).all():
                continue
            iv = feature_spans(prevq[t], q[t], GROUND, ROAD)
            covered = np.zeros(32, bool)
            for a0, e0 in iv:
                covered[a0:e0 + 1] = True
            fs_miss += int(((q[t] != prevq[t]) & ~covered).sum())
            s += len(iv); b += sum(e - a + 1 for a, e in iv)
        prevq = q.copy()
        fs_b.append(b); fs_s.append(s)
    fs_b = np.array(fs_b); fs_s = np.array(fs_s)
    rep["featurespan_bytes_per_frame"] = {"max": int(fs_b.max()), "p95": int(np.percentile(fs_b, 95)), "p50": int(np.median(fs_b))}
    rep["featurespan_stripes_per_frame"] = {"max": int(fs_s.max()), "p95": int(np.percentile(fs_s, 95))}
    rep["featurespan_changed_cells_not_covered"] = fs_miss
    rep["featurespan_cost_cycles"] = {"max": int((34 * fs_s + 8 * fs_b).max()), "p95": int(np.percentile(34 * fs_s + 8 * fs_b, 95))}
    allp = [p for t in range(13) for p in pats[t]]
    rep["clusters_per_pattern_max"] = max(len(clusters(np.frombuffer(p, np.uint8), GROUND, ROAD)[0]) for p in allp)
    nb = np.array(nbytes); ns = np.array(stripes); nc = np.array(ncost)
    rep["nt_stripes_per_frame"] = {"max": int(ns.max()), "p95": int(np.percentile(ns, 95))}
    rep["nt_bytes_per_frame"] = {"max": int(nb.max()), "p95": int(np.percentile(nb, 95)), "p50": int(np.median(nb))}
    rep["nmi_copy_cycles_est"] = {"max": int(nc.max()), "p95": int(np.percentile(nc, 95))}

    # ---------------------------------------------------------------- ROM sizes
    rle = [[rle_row(list(pt), GROUND, ROAD) for pt in pats[t]] for t in range(13)]
    rep["rom"] = {"chr_road": 16 * args.n, "patterns_rle": sum(len(x) for r in rle for x in r),
                  "pattern_index": 2 * sum(len(p) for p in pats),
                  "keys": sum(len(k) * (len(next(iter(k))) + 2) for k in keys if k)}
    emit(rep, codes, keys, pats, states, frames_out, mrow, streams, GROUND, ROAD)
    print(json.dumps(rep, indent=1))
    (SCR / "gen.json").write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
    return 0


# ==================================================================== emission (tests/spike_b/gen/)

def nes_map() -> tuple[dict[int, int], list[tuple[int, int, int]]]:
    doc = json.loads((ROOT / "tests/data/palette_map.json").read_text(encoding="utf-8"))
    a2n = {k: int(e["nes"][1:], 16) for k, e in enumerate(doc["map"])}
    rgb = [tuple(int(s[i:i + 2], 16) for i in (0, 2, 4)) for s in doc["nes_palette"]["rgb"]]
    return a2n, rgb


def font_from_testpat() -> dict[str, bytes]:
    import re
    src = (ROOT / "src/nes/testpat.c").read_text(encoding="utf-8")
    body = src[src.index("font[FONT_COUNT * 8u] = {"):]
    body = body[:body.index("};")]
    out = {}
    for line in body.splitlines():
        m = re.search(r"/\* (.) \*/", line)
        vals = re.findall(r"0x[0-9A-Fa-f]{2}|\b0\b", line.split("/*")[0])
        if m and len(vals) == 8:
            out[m.group(1)] = bytes(int(v, 0) for v in vals)
    return out


def carr(name: str, data: bytes, per: int = 16, ctype: str = "uint8_t") -> str:
    lines = [f"const {ctype} {name}[{len(data)}] = {{"]
    for i in range(0, len(data), per):
        lines.append("    " + ",".join(f"0x{b:02X}" for b in data[i:i + per]) + ",")
    lines.append("};")
    return "\n".join(lines) + "\n"


def best_groups(line_cols: list[np.ndarray]) -> tuple[list[int], float]:
    """partition the 7 road attribute rows into 3 contiguous palette groups (min line-colour error)."""
    attr_of_line = [(74 + i) // 16 - 4 for i in range(102)]
    best = None
    for c1 in range(1, 6):
        for c2 in range(c1 + 1, 7):
            grp = [0 if r < c1 else (1 if r < c2 else 2) for r in range(7)]
            err = 0
            for lc in line_cols:
                for g in range(3):
                    ls = [lc[i] for i in range(102) if grp[attr_of_line[i]] == g]
                    cnt = Counter(ls)
                    err += len(ls) - cnt.most_common(1)[0][1]
            if best is None or err < best[1]:
                best = (grp, err)
    return best


def emit(rep, codes, keys, pats, states, frames_out, mrow, streams, GROUND, ROAD) -> None:
    a2n, nes_rgb = nes_map()
    mk = sb.marking_bitmaps()
    files: dict[str, str] = {}
    hdr = ["/* generated by tools/spike_b_gen.py - do not edit */", "#ifndef SPIKE_B_GEN_H", "#define SPIKE_B_GEN_H",
           "#include <stdint.h>"]

    # ---------------- road CHR (pattern table 1)
    chr_road = b"".join(chr_bytes(codes[i]) for i in range(len(codes))) + bytes(16)   # + blank tile
    files["road_chr.c"] = "#include <stdint.h>\n" + carr("road_chr", chr_road)
    hdr += [f"#define ROAD_CODES {len(codes)}", f"#define CODE_GROUND {GROUND}", f"#define CODE_ROAD {ROAD}",
            f"#define ROAD_BLANK {len(codes)}", "extern const uint8_t road_chr[];"]

    # ---------------- table 0: blank, BG hit tile (pixel x1 y0), sprite-0 tile (pixel x0 y0), font, horizon
    font = font_from_testpat()
    t0 = [bytes(16)]
    hit = np.zeros(64, np.uint8); hit[1] = 1
    t0.append(chr_bytes(hit))
    hit = np.zeros(64, np.uint8); hit[0] = 1
    t0.append(chr_bytes(hit))
    FONT0 = len(t0)
    chars = "+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for ch in chars:
        bits = font.get(ch, bytes(8))
        t0.append(bits + bits)                          # colour 3
    # horizon images: per parity b, 13 lines x 512 columns
    base_lin = sb.unpack(np.frombuffer((ROOT / "assets/atari/extracted/road_bitmap_2000_3fff.bin").read_bytes(), np.uint8))
    hx = [m[9] for s, i, ph, m, q in frames_out]       # placeholder, replaced below
    hz_x0 = []
    for scn in streams:
        pix0, cols, meta, bmid, bms = sb.load_scn(scn)
        hz_x0 += pix0[:, 0].tolist()
    xmin = min(hz_x0)
    u = np.arange(512)
    pu = 12 + (2 * (u - sb.MARGIN) + 1) // 3
    hz_tiles: dict[bytes, int] = {}
    hz_nt = {}                                           # (b, row, nt) -> 32 tile ids
    xb = {}
    for b in (0, 1):
        xbase = xmin if (xmin & 1) == b else xmin - 1
        xb[b] = xbase
        img = np.zeros((16, 512), np.uint8)
        for i in range(HZ_LINES):
            img[i] = base_lin[xbase + 192 * i + pu]
        tl = img.reshape(2, 8, 64, 8).transpose(0, 2, 1, 3).reshape(2, 64, 64)
        for r in range(2):
            ids = []
            for c in range(64):
                k = chr_bytes(tl[r, c])
                if k not in hz_tiles:
                    hz_tiles[k] = len(t0) + len(hz_tiles)
                ids.append(hz_tiles[k])
            hz_nt[(b, r, 0)] = ids[:32]
            hz_nt[(b, r, 1)] = ids[32:]
    t0 += list(hz_tiles.keys())
    assert len(t0) <= 256, len(t0)
    files["top_chr.c"] = "#include <stdint.h>\n" + carr("top_chr", b"".join(t0))
    nt_hz = b"".join(bytes(hz_nt[(b, r, n)]) for n in (0, 1) for b in (0, 1) for r in (0, 1))   # [nt][b][r][32]
    files["top_chr.c"] += carr("hz_nt", nt_hz)
    label1 = "PROTOTYPE B: TILE ROAD"
    label2 = "TRACE REPLAY DAY+NIGHT"
    lab = bytes((FONT0 + chars.index(ch)) if ch in chars else 0 for ch in label1.ljust(28)) + \
        bytes((FONT0 + chars.index(ch)) if ch in chars else 0 for ch in label2.ljust(28))
    files["top_chr.c"] += carr("label_nt", lab)
    hdr += [f"#define TOP_TILES {len(t0)}", f"#define HZ_TILES {len(hz_tiles)}", "#define HIT_TILE 1", "#define SPR0_TILE 2",
            "extern const uint8_t top_chr[];", "extern const uint8_t hz_nt[];", "extern const uint8_t label_nt[];"]
    rep["chr"] = {"table1_road": len(codes), "table0_top": len(t0), "horizon_tiles": len(hz_tiles), "font": len(chars)}

    # ---------------- per-row lookup data, packed into banks 0..
    banks: list[list[str]] = [[]]
    bank_fill = [0]
    desc = []
    rows_bytes = 0
    for t in range(13):
        # slices by (k1, marking key m): index i = ((k1 - p_lo) << mshift) | m; entries k2 k3 k4 pattern
        ks = sorted(keys[t].items(), key=lambda kv: (kv[0][0], kv[0][4], kv[0][1:4]))
        p1s = [k[0] for k, v in ks]
        plo, phi = min(p1s), max(p1s)
        pn = phi - plo + 1
        mmax = max(k[4] for k, v in ks)
        assert mmax < 16
        msh = 0 if mmax == 0 else 4
        ent = bytearray()
        idx = []
        j = 0
        for i in range((pn << msh) + 1):
            pv, mv = plo + (i >> msh), i & ((1 << msh) - 1)
            idx.append(len(ent))
            n0 = len(ent)
            while j < len(ks) and (ks[j][0][0], ks[j][0][4]) == (pv, mv):
                k, pid = ks[j]
                ent += bytes([k[1], k[2], k[3], pid])
                j += 1
            assert len(ent) - n0 < 256, "entries per slice must fit 8 bits"
        assert j == len(ks)
        assert len(pats[t]) < 255
        prs = bytearray()
        ptab = []
        for prow, pid in sorted(pats[t].items(), key=lambda kv: kv[1]):
            row = np.frombuffer(prow, np.uint8)
            ng = [c for c in range(32) if row[c] != GROUND]
            L, R = (ng[0], ng[-1]) if ng else (32, 31)
            sl = slots(row, GROUND, ROAD)
            rec = bytearray([L, R])
            for a0, b0 in sl:
                chk = (sum(row[a0:b0 + 1].tolist()) + 7 * a0 + 13 * b0) & 0xFF if a0 <= b0 else 0
                rec += bytes([a0 & 0xFF, b0 & 0xFF, chk])
            rec += bytes(row[L:R + 1]) if L <= R else b""
            ptab.append(len(prs))
            prs += rec
        idx_b = b"".join(v.to_bytes(2, "little") for v in idx)
        ptab_b = bytes(v & 0xFF for v in ptab) + bytes(v >> 8 for v in ptab)     # lo table, then hi table
        size = len(idx_b) + len(ent) + len(ptab_b) + len(prs)
        rows_bytes += size
        if bank_fill[-1] + size > BANK_SIZE - 64:
            banks.append([]); bank_fill.append(0)
        bk = len(banks) - 1
        banks[-1].append(carr(f"r{t}_idx", idx_b) + carr(f"r{t}_ent", bytes(ent)) + carr(f"r{t}_ptab", ptab_b[:len(ptab)]) + carr(f"r{t}_ptabh", ptab_b[len(ptab):]) +
                         carr(f"r{t}_pat", bytes(prs)))
        bank_fill[-1] += size
        desc.append((bk, plo, pn, msh))
    nrow_banks = len(banks)
    # stream: states (51 bytes), palette sets, frames (5 bytes)
    st_b = b"".join(bytes(k) for k, v in sorted(states.items(), key=lambda kv: kv[1]))
    line_cols, fr_pal, palsets = [], [], {}
    frame_recs = bytearray()
    scn_cols = {s: sb.load_scn(s)[1] for s in streams}
    scn_pix0 = {s: sb.load_scn(s)[0] for s in streams}
    fidx = defaultdict(int)
    recs = []
    for scn, sid, ph, meta, q in frames_out:
        k = fidx[scn]; fidx[scn] += 1
        col = scn_cols[scn][k]                              # (115, 4) colbk pf0 pf1 pf2
        lc = np.array([a2n[col[13 + i, 2] >> 1] for i in range(102)])
        line_cols.append(lc)
        recs.append((scn, k, sid, ph, col, lc, int(meta[1])))
    grp, gerr = best_groups(line_cols)
    attr_of_line = [(74 + i) // 16 - 4 for i in range(102)]
    for scn, k, sid, ph, col, lc, odd in recs:
        x0 = int(scn_pix0[scn][k][0])
        b = x0 & 1
        s = 3 * ((x0 - xb[b]) // 2)
        gcol = []
        for g in range(3):
            ls = [lc[i] for i in range(102) if grp[attr_of_line[i]] == g]
            gcol.append(Counter(ls).most_common(1)[0][0])
        pal = (a2n[col[0, 0] >> 1], a2n[col[0, 1] >> 1], a2n[col[0, 2] >> 1], a2n[col[0, 3] >> 1],
               a2n[col[13, 0] >> 1], a2n[col[13, 3] >> 1], gcol[0], gcol[1], gcol[2])
        ps = palsets.setdefault(pal, len(palsets))
        frame_recs += bytes([sid, ph, s & 0xFF, (s >> 8) | (b << 1) | (odd << 2), ps])
    # palette shadow order (13 bytes): sky | horizon PF0 PF1 PF2 | 3 x (ground, line colour g, road)
    ps_b = b"".join(bytes([p[0], p[1], p[2], p[3], p[4], p[6], p[5], p[4], p[7], p[5], p[4], p[8], p[5]])
                    for p, i in sorted(palsets.items(), key=lambda kv: kv[1]))
    stream_src = "#pragma bank {bank}\n#include <stdint.h>\n"
    sbank = nrow_banks
    banks.append([carr("st_pk", st_b) + carr("st_pal", ps_b)])
    bank_fill.append(len(st_b) + len(ps_b))
    per_bank_frames = (BANK_SIZE - 64) // 5
    fr_banks = []
    for i in range(0, len(frame_recs) // 5, per_bank_frames):
        chunk = bytes(frame_recs[5 * i:5 * min(len(frame_recs) // 5, i + per_bank_frames)])
        banks.append([carr(f"fr_{len(fr_banks)}", chunk)])
        bank_fill.append(len(chunk))
        fr_banks.append((len(banks) - 1, i))
    for n, parts in enumerate(banks):
        files[f"bank{n + BANK0}.c"] = f"#pragma bank {n + BANK0}\n#include <stdint.h>\n" + "".join(parts)
    # fixed-bank descriptors
    d = ["#include <stdint.h>", '#include "gen.h"']
    for t in range(13):
        d.append(f"extern const uint8_t r{t}_idx[], r{t}_ent[], r{t}_ptab[], r{t}_ptabh[], r{t}_pat[];")
    d.append("const uint8_t rd_bank[13] = {" + ",".join(str(x[0] + BANK0) for x in desc) + "};")
    d.append("const uint8_t rd_plo[13] = {" + ",".join(str(x[1]) for x in desc) + "};")
    d.append("const uint8_t rd_pn[13] = {" + ",".join(str(x[2]) for x in desc) + "};")
    d.append("const uint8_t rd_msh[13] = {" + ",".join(str(x[3]) for x in desc) + "};")
    for nm in ("idx", "ent", "ptab", "ptabh", "pat"):
        d.append(f"const uint8_t * const rd_{nm}[13] = {{" + ",".join(f"r{t}_{nm}" for t in range(13)) + "};")
    pk_idx = [k for t in range(13) for k in PAIRS[t]]
    d.append(carr("row_pairs", bytes(pk_idx)).rstrip())
    d.append(carr("mark_key", bytes(int(mrow[ph, t]) for t in range(13) for ph in range(16))).rstrip())   # [t][phase]
    for j, (bk, first) in enumerate(fr_banks):
        d.append(f"extern const uint8_t fr_{j}[];")
    d.append("const uint8_t * const fr_ptr[] = {" + ",".join(f"fr_{j}" for j in range(len(fr_banks))) + "};")
    d.append("const uint8_t fr_bank[] = {" + ",".join(str(bk + BANK0) for bk, f in fr_banks) + "};")
    d.append("extern const uint8_t st_pk[], st_pal[];")
    d.append("const uint8_t attr_grp[7] = {" + ",".join(str(g + 1) for g in grp) + "};")
    files["desc.c"] = "\n".join(d) + "\n"
    hdr += ["extern const uint8_t rd_bank[13], rd_plo[13], rd_pn[13], rd_msh[13];",
            "extern const uint8_t * const rd_idx[13], * const rd_ent[13], * const rd_ptab[13], * const rd_ptabh[13], * const rd_pat[13];",
            "extern const uint8_t row_pairs[52];",
            "extern const uint8_t mark_key[13 * 16];", "extern const uint8_t * const fr_ptr[];",
            "extern const uint8_t fr_bank[];", "extern const uint8_t st_pk[], st_pal[];", "extern const uint8_t attr_grp[7];",
            f"#define STREAM_FRAMES {len(frame_recs) // 5}", f"#define FRAMES_PER_BANK {per_bank_frames}",
            f"#define STREAM_BANK {sbank + BANK0}", f"#define ROW_BANKS {nrow_banks}", f"#define ROM_BANKS_USED {len(banks)}",
            f"#define ROAD_ROW0 {ROW0}", "#endif"]
    files["gen.h"] = "\n".join(hdr) + "\n"
    for name, src in files.items():
        (OUT / name).write_text(src, encoding="utf-8")
    rep["rom_emitted"] = {"row_lookup_bytes": rows_bytes, "row_banks": nrow_banks, "stream_bytes": len(frame_recs) + len(st_b) + len(ps_b),
                          "banks_used": len(banks), "bank_fill": bank_fill, "palette_sets": len(palsets),
                          "attr_groups": grp, "group_line_colour_err_lines": gerr}
    # for the comparison tool
    import pickle
    (SCR / "gen_state.pkl").write_bytes(pickle.dumps({
        "codes": codes, "frames": [(scn, k, sid, ph, odd) for scn, k, sid, ph, col, lc, odd in recs],
        "states": sorted(states.items(), key=lambda kv: kv[1]), "palsets": sorted(palsets.items(), key=lambda kv: kv[1]),
        "frame_recs": bytes(frame_recs), "grp": grp, "xb": xb, "keys": keys, "pats": pats, "mrow": mrow,
        "GROUND": GROUND, "ROAD": ROAD}))


if __name__ == "__main__":
    raise SystemExit(main())
