#!/usr/bin/env python3
"""Stage 3: check tools/road_model.py against the Altirra road traces (tools/atari_road_trace.py).

Per frame and per layer (spec section 7), every byte compared, mismatches listed:

    d geometry    ZP at $AF85 (+ the ($09) table)         -> $7C-$96 at $B1E6          (even frames)
    c accumulate  $7C-$E5 at $B1E6                       -> $7E-$E5 at $B5F9          (even frames)
    b DL build    $7C-$E5 at $B5F9                       -> DL $0A00-$0AEF + HSCROL table at the DLI
    m markings    bitmap of the previous frame + ZP      -> bitmap at the DLI          (odd frames)
    a decode      ZP/DL/tables at the DLI                -> per-line HSCROL/colour/P2-P3 state from the CPU
                                                            history (end of each beam line 70..184)
    e end to end  ZP at $AF85 only (+ previous DL/table) -> DL + HSCROL table + per-line state
    o odd frames  DL and HSCROL table unchanged

    python -I tools/road_validate.py tests/data/road_trace_day.json.gz [more traces] [--render build/scratch/road_shots]
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import road_model as rm  # noqa: E402

ROOT = rm.ROOT
REGS = ("HSCROL", "COLBK", "COLPF0", "COLPF1", "COLPF2", "COLPF3", "COLPM2", "COLPM3", "HPOSP2", "HPOSP3",
        "SIZEP2", "SIZEP3", "HPOSP0", "COLPM0", "COLPM1", "PRIOR")
PAIR_OFFS = [z - 0x7C for z in range(0x81, 0xE6, 2)]   # the 51 pair values ($81..$E5, odd)
MODEL_REGS = {"HSCROL", "COLBK", "COLPF0", "COLPF1", "COLPF2", "COLPF3", "COLPM0", "COLPM1", "COLPM2", "COLPM3",
              "HPOSP0", "HPOSP1", "HPOSP2", "HPOSP3", "HPOSM0", "HPOSM1", "HPOSM2", "HPOSM3", "SIZEP0", "SIZEP1",
              "SIZEP2", "SIZEP3", "SIZEM", "PRIOR"}


def live_writes(wr: str, codes: list[str]) -> list[tuple]:
    """(reg, effective beam line, value, pc): a store at machine cycle >= 104 takes effect on the next line."""
    out = []
    for k in range(0, len(wr), 12):
        r = codes[int(wr[k:k + 2], 16)]; ln = int(wr[k + 2:k + 4], 16); x = int(wr[k + 4:k + 6], 16)
        out.append((r, ln + (1 if x >= 104 else 0), int(wr[k + 6:k + 8], 16), int(wr[k + 8:k + 12], 16)))
    return out


SEEDED = ("COLPF3", "COLPM2", "COLPM3", "HPOSP2", "HPOSP3", "SIZEP2", "SIZEP3")  # dashboard leftovers at DLI entry


def load(path: Path) -> dict:
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    doc = json.loads(raw)
    prev: dict = {}
    for f in doc["frames"]:                       # resolve "=" blocks
        for k, v in list(f.items()):
            if v == "=":
                f[k] = prev[k]
            if isinstance(f[k], str) and k not in ("mode", "bmh", "shot", "bmd"):
                prev[k] = f[k]
    return doc


def base_memory(doc: dict) -> bytearray:
    mem = rm.load_image()
    for a, h in doc["static"].items():
        b = bytes.fromhex(h)
        mem[int(a, 16):int(a, 16) + len(b)] = b
    return mem


class Stats:
    def __init__(self):
        self.n = Counter()
        self.ok = Counter()
        self.bad: dict[str, list] = {}

    def check(self, layer: str, frame: int, diffs: list) -> None:
        self.n[layer] += 1
        if not diffs:
            self.ok[layer] += 1
        else:
            self.bad.setdefault(layer, []).append((frame, diffs[:6], len(diffs)))


def bitmap_at(doc: dict, f: dict) -> bytearray:
    bm = bytearray(bytes.fromhex(doc["base_bitmap"]))
    s = f["bmd"]
    for i in range(0, len(s), 6):
        bm[int(s[i:i + 4], 16) - 0x2000] = int(s[i + 4:i + 6], 16)
    return bm


def validate(doc: dict, st: Stats, verbose: bool) -> None:
    base = base_memory(doc)
    codes = doc["reg_codes"]
    frames = doc["frames"]
    prev_f = None
    model_mem = None                       # end-to-end model state (DL, tables, bitmap carried over)
    for f in frames:
        i = f["i"]
        zg = bytes.fromhex(f["zg"])
        zd = bytearray(zg)
        dd = bytes.fromhex(f["zd_diff"])
        for k in range(0, len(dd), 2):
            zd[dd[k]] = dd[k + 1]
        dl = bytes.fromhex(f["dl"]); hs = bytes.fromhex(f["hs"])
        odd = bool(zg[0x2F] & 0x80)
        p09 = bytes.fromhex(f["p09"])
        if prev_f is not None and zg[0x02] != (bytes.fromhex(prev_f["zg"])[0x02] + 1) & 0xFF:
            st.n["note_gap_in_trace_(cross-frame_layers_skipped)"] += 1
            prev_f = None                          # untraced frames in between (fast phase / tune / map)
            model_mem = None
        ptr = zg[9] | zg[10] << 8
        # ---- r road generator: previous frame's $5E/$6A/$60 + this frame's speed/rng/$34/$2F
        if prev_f is not None:
            pz = bytes.fromhex(prev_f["zg"])
            m = bytearray(base); m[0:0x100] = zg
            m[0x5E], m[0x6A], m[0x60] = pz[0x5E], pz[0x6A], pz[0x60]
            m[0x0A10] = dl[0x10]
            rm.curve_step(m)
            st.check("r_curve_step", i, [(z, m[z], zg[z]) for z in (0x5E, 0x6A, 0x60) if m[z] != zg[z]])
        # ---- d geometry
        if not odd and f.get("acc"):
            m = bytearray(base); m[0:0x100] = zg; m[ptr:ptr + 8] = p09
            rm.geometry(m)
            acc = bytes.fromhex(f["acc"])
            st.check("d_geometry", i, [(0x7C + k, m[0x7C + k], acc[k]) for k in range(0, 0x1B) if m[0x7C + k] != acc[k]])
        # ---- c accumulate
        if not odd and f.get("acc") and f.get("dlb"):
            m = bytearray(base); m[0:0x100] = zg; m[ptr:ptr + 8] = p09
            m[0x7C:0x7C + 0x6A] = bytes.fromhex(f["acc"])
            rm.accumulate(m)
            dlb = bytes.fromhex(f["dlb"])
            st.check("c_accumulate", i, [(0x7C + k, m[0x7C + k], dlb[k]) for k in PAIR_OFFS if m[0x7C + k] != dlb[k]])
        # ---- b DL build
        if not odd and f.get("dlb") and prev_f is not None:
            m = bytearray(base); m[0:0x100] = zg
            m[0x0A00:0x0AF0] = bytes.fromhex(prev_f["dl"]); m[0x74A6:0x750F] = bytes.fromhex(prev_f["hs"])
            m[0x7C:0x7C + 0x6A] = bytes.fromhex(f["dlb"])
            m[0x0A1E] = dl[0x1E]; m[0x750C] = hs[0x66]; m[0x750D] = hs[0x67]   # written by accumulate
            rm.dl_build(m)
            m[0x0A0F:0x0A11] = dl[0x0F:0x11]             # horizon LMS: steer_input, not this layer
            m[0x0A05:0x0A07] = dl[0x05:0x07]             # message line LMS: VBI msg_select, not the road
            d = [(0x0A00 + k, m[0x0A00 + k], dl[k]) for k in range(0xF0) if m[0x0A00 + k] != dl[k]]
            d += [(0x74A6 + k, m[0x74A6 + k], hs[k]) for k in range(0x68) if m[0x74A6 + k] != hs[k]]
            st.check("b_dl_build", i, d)
        # ---- o odd frames keep the DL
        if odd and prev_f is not None:
            m = bytearray(base); m[0:0x100] = zg
            m[0x0A00:0x0AF0] = bytes.fromhex(prev_f["dl"]); m[0x0A0F:0x0A11] = dl[0x0F:0x11]
            rm.sub_7af8(m)                         # skyline rows ($33 < 8) are refreshed on odd frames too
            d = [k for k in range(0xF0) if dl[k] != m[0x0A00 + k] and k not in (0x05, 0x06, 0x0F, 0x10)]
            d += [0x100 + k for k in range(0x69) if hs[k] != bytes.fromhex(prev_f["hs"])[k]]
            st.check("o_odd_dl_kept", i, d)
        # ---- m markings
        bm = bitmap_at(doc, f)
        if prev_f is not None:
            pbm = bitmap_at(doc, prev_f)
            m = bytearray(base); m[0:0x100] = zg; m[0x2000:0x4000] = pbm
            if odd:
                rm.markings(m)
            d = [(0x2000 + k, m[0x2000 + k], bm[k]) for k in range(0x2000) if m[0x2000 + k] != bm[k]]
            st.check("m_markings" if odd else "m_even_bitmap_kept", i, d)
        # ---- a decode: kernel writes (reg, effective line, value) and per-line end-of-line state
        m = bytearray(base); m[0:0x100] = zd
        m[0x0A00:0x0AF0] = dl; m[0x74A6:0x750F] = hs
        m[0x9B5A:0x9B61] = bytes.fromhex(f["s9b"])
        m[0x2000:0x4000] = bm
        g0b = bytes.fromhex(f["g0"])
        g0 = {r: g0b[k] for k, r in enumerate(codes)}
        live = live_writes(f["wr"], codes)
        if f.get("s9f"):
            m[0x9F58:0x9F5A] = bytes.fromhex(f["s9f"])
        else:                                      # older traces: tab_9F58/59 (written at $B309/$B30C) not captured
            sz = [v for r, ln, v, pc in live if pc == 0x8D67]
            if sz and zd[0x2E] < 2:
                m[0x9F58 + zd[0x2E]] = sz[0]
                st.n["note_s9f_from_live_SIZEM"] += 1
        gm = rm.vbi_state(m)
        seed = dict(g0)
        seed.update({k: v for k, v in gm.items()})
        out, mw = rm.decode(m, zd[0x07], seed)
        lw = Counter((r, ln, (v & 0xFE) if r.startswith("COL") else v) for r, ln, v, pc in live
                     if 70 <= ln <= 184 and r in MODEL_REGS)
        mwc = Counter((r, ln, (v & 0xFE) if r.startswith("COL") else v) for r, ln, v, pc in mw if 70 <= ln <= 184)
        d = sorted((lw - mwc).items())[:4] + sorted((mwc - lw).items())[:4]
        st.check("a_kernel_writes", i, [("live_only", x) for x in (lw - mwc).items()] + [("model_only", x) for x in (mwc - lw).items()])
        # VBI-set start state (sky COLBK, horizon COLPF1/2, HSCROL $07, COLPM0/1, HPOSP0/1)
        d = []
        for r in ("COLBK", "COLPF1", "COLPF2", "COLPM0", "COLPM1", "HPOSP0", "HPOSP1", "PRIOR"):
            mv = gm[r] & 0xFE if r.startswith("COL") else gm[r]
            if mv != g0[r]:
                d.append((r, mv, g0[r]))
        if zd[0x07] != g0["HSCROL"]:
            d.append(("HSCROL=$07", zd[0x07], g0["HSCROL"]))
        st.check("a_vbi_start_state", i, d)
        # per-line state from the live writes vs the model
        state = dict(g0)
        k = 0
        lv = sorted(live, key=lambda t: t[1])
        d = []
        for ln in range(70, 185):
            while k < len(lv) and lv[k][1] <= ln:
                r0, v0 = lv[k][0], lv[k][2]
                state[r0] = (v0 & 0xFE) if r0.startswith("COL") else v0
                k += 1
            for r in REGS:
                mv = out[ln][r]
                if mv is None:
                    continue
                if r.startswith("COL"):
                    mv &= 0xFE
                if mv != state.get(r):
                    d.append((ln, r, mv, state.get(r)))
        st.check("a_per_line_state", i, d)        # ---- e end to end (from ZP at $AF85 only; DL/tables/bitmap carried in the model's own memory)
        if model_mem is None:
            model_mem = bytearray(base)
            model_mem[0x0A00:0x0AF0] = dl; model_mem[0x74A6:0x750F] = hs; model_mem[0x2000:0x4000] = bm
        else:
            mm = model_mem
            mm[0:0x100] = zg; mm[ptr:ptr + 8] = p09
            mm[0x0A0F:0x0A11] = dl[0x0F:0x11]          # horizon LMS: input (steer_input $AB9C-$AC23)
            mm[0x0A05:0x0A07] = dl[0x05:0x07]          # message line LMS (VBI msg_select)
            rm.frame(mm)
            d = [(0x0A00 + k, mm[0x0A00 + k], dl[k]) for k in range(0xF0) if mm[0x0A00 + k] != dl[k]]
            d += [(0x74A6 + k, mm[0x74A6 + k], hs[k]) for k in range(0x68) if mm[0x74A6 + k] != hs[k]]
            d += [(0x2000 + k, mm[0x2000 + k], bm[k]) for k in range(0x2000) if mm[0x2000 + k] != bm[k]]
            st.check("e_end_to_end", i, d)
            if d:                              # resync so one miss is not counted forever
                mm[0x0A00:0x0AF0] = dl; mm[0x74A6:0x750F] = hs; mm[0x2000:0x4000] = bm
        prev_f = f


SCREEN_DY = 16          # screenshot row = beam line - 16 (calibrated: ground COLBK starts at row 67 = beam 83)
SCREEN_X0 = 24          # screenshot x = 2 * p - 24 for wide-playfield pixel p (p = 0 at hpos $20)


def pm_mask(ram: bytes, per_line: dict, ln: int, g: dict) -> set[int]:
    """Wide-playfield pixels covered by a player/missile on beam line ln (single-line PMG at $0800)."""
    cov = set()
    mult = {0: 1, 1: 2, 2: 1, 3: 4}
    pl = per_line[ln]
    if ln < 79:                                   # horizon objects: VBI positions/sizes
        hp1, s0, s1 = g["v_HPOSP1"], g["v_SIZEP0"], g["v_SIZEP1"]
    else:                                         # player car: P1 = P0 position, size $11
        hp1, s0, s1 = pl["HPOSP0"], 0x11, 0x11
    players = ((ram[0x0C00 + ln], pl["HPOSP0"], s0), (ram[0x0D00 + ln], hp1, s1),
               (ram[0x0E00 + ln], pl["HPOSP2"], pl["SIZEP2"]), (ram[0x0F00 + ln], pl["HPOSP3"], pl["SIZEP3"]))
    for gr, hp, sz in players:
        if gr and hp is not None:
            w = mult[(sz or 0) & 3]
            for b in range(8):
                if gr >> (7 - b) & 1:
                    for k in range(w):
                        cov.add(hp + b * w + k - 0x20)
    mg = ram[0x0B00 + ln]
    if mg:
        for mi in range(4):
            bits = (mg >> (2 * mi)) & 3
            hp = g.get(f"HPOSM{mi}")
            if bits and hp is not None:
                for k in range(-2, 10):
                    cov.add(hp + k - 0x20)
    return {p + d for p in cov for d in (-1, 0, 1)}


def render_check(shotdir: Path, zp_by_tag: dict | None = None) -> dict:
    """Render the horizon + road from the model's per-line output and the RAM, compare with the
    Altirra screenshot of the same frame (playfield pixels not covered by PMG)."""
    from PIL import Image
    res = {}
    for gpath in sorted(shotdir.glob("*_gtia.json")):
        tag = gpath.name[:-len("_gtia.json")]
        png = shotdir / f"{tag}.png"
        if not png.exists():
            continue
        ram = (shotdir / f"{tag}_ram.bin").read_bytes()
        pal = (shotdir / f"{tag}_palette.bin").read_bytes()
        gj = json.loads(gpath.read_text())
        g0 = {k: int(str(v).lstrip("$"), 16) for k, v in gj["g0"].items()}
        m = bytearray(ram) + bytearray(0x4000)
        if zp_by_tag and tag in zp_by_tag:      # the DLI changes $01/$0C/$41 while it runs: use ZP at DLI entry
            m[0:0x100] = zp_by_tag[tag]
        gm = rm.vbi_state(m)
        seed = dict(g0); seed.update(gm)
        per_line, writes = rm.decode(m, m[0x07], seed)
        state = dict(g0)            # missile/P1 positions for the PMG mask
        for r, ln, v, pc in writes:
            state[r] = v
        for r in ("HPOSP1", "SIZEP0", "SIZEP1"):
            state["v_" + r] = seed[r]
        img = Image.open(png).convert("RGB")
        px = img.load()
        W, H = img.size
        palc = [tuple(pal[3 * i:3 * i + 3]) for i in range(256)]
        n = bad = masked = 0
        bad_lines = Counter()
        for ln in range(70, 185):
            rec = per_line[ln]
            src = rm.source(rec)
            regs = [rec["COLBK"], rec["COLPF0"], rec["COLPF1"], rec["COLPF2"]]
            cov = pm_mask(ram, per_line, ln, state)
            y = ln - SCREEN_DY
            for p in range(192):
                x = 2 * p - SCREEN_X0
                if not (0 <= x < W - 1):
                    continue
                d = src["pix0"] + p
                byte = ram[0x2000 + d // 4]
                v = (byte >> (6 - 2 * (d % 4))) & 3
                want = palc[regs[v] & 0xFE]
                if p in cov:
                    masked += 1
                    continue
                n += 1
                if px[x, y] != want or px[x + 1, y] != want:
                    bad += 1
                    bad_lines[ln] += 1
        res[tag] = {"pixels": n, "mismatch": bad, "pmg_masked": masked, "bad_lines": dict(bad_lines.most_common(8))}
        print(f"  render {tag}: {n - bad}/{n} playfield pixels match ({masked} PMG-covered skipped)"
              + (f", worst lines {dict(bad_lines.most_common(5))}" if bad else ""))
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("traces", nargs="+", type=Path)
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--json", type=Path, help="write the summary here")
    ap.add_argument("--render", type=Path, help="shot directory of atari_road_trace.py --shots: render check")
    args = ap.parse_args()
    summary = {}
    zp_by_tag = {}
    for p in args.traces:
        d0 = load(p)
        for f in d0["frames"]:
            if f.get("shot"):
                zd = bytearray(bytes.fromhex(f["zg"]))
                dd = bytes.fromhex(f["zd_diff"])
                for k in range(0, len(dd), 2):
                    zd[dd[k]] = dd[k + 1]
                zp_by_tag[f["shot"]] = bytes(zd)
    if args.render:
        summary["render"] = render_check(args.render, zp_by_tag)
    for p in args.traces:
        doc = load(p)
        if not doc.get("base_bitmap"):
            scn = doc["scenario"]
            doc["base_bitmap"] = (ROOT / "build" / "scratch" / f"road_base_bitmap_{scn}.bin").read_bytes().hex()
        st = Stats()
        validate(doc, st, args.verbose)
        print(f"== {p.name}: {len(doc['frames'])} frames ({doc['scenario']})")
        res = {}
        for layer in sorted(st.n):
            if layer.startswith("note_"):
                print(f"  ({layer[5:]}: {st.n[layer]} frames)")
                res[layer] = st.n[layer]
                continue
            print(f"  {layer:<22} {st.ok[layer]:5d} / {st.n[layer]:5d} frames byte-exact")
            res[layer] = [st.ok[layer], st.n[layer]]
            for fr, diffs, nd in st.bad.get(layer, [])[: (20 if args.verbose else 3)]:
                print(f"      frame {fr}: {nd} diffs, e.g. {diffs}")
        summary[p.name] = res
    if args.json:
        args.json.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
