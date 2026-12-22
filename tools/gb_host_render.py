#!/usr/bin/env python3
"""Host differential check of the GB driving-screen renderer core (src/gb/render.c).

    python -I -B tools/gb_host_render.py

Compiles tests/host_gb/host_render.c + src/gb/render.c + state.c + gen/gb_render_data.c with zig cc,
writes vectors (all traced frames of the road model + seeded random states) and compares the C
renderer's 144-entry {SCX, SCY} table and colour schedule against the Python reference
(tools/gb_render_ref.py).  Also validates the reference rules against the road model decode
(tools/road_model.py: nes_lines) + the asset row allocation on every traced frame and prints the
coverage.  Exit 1 on mismatch.

Trace frames: the recorded zero page is the DLI-entry state; the road pair positions ZP($E5-2k)
are clobbered scratch for k >= 15 there, so the vector carries the positions implied by the
decoded windows (p = 192*CANON[L] + 40 - s) - the live ROM builds the table right after
gb_road_accumulate, when those bytes are fresh.  ZP($09) is matched to the recorded $F5..$FB copy
(the band table the displayed frame used).
"""
from __future__ import annotations

import json
import random
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import gb_assets as G  # noqa: E402
import gb_assets_core as core  # noqa: E402
import gb_render_ref as R  # noqa: E402

BUILD = ROOT / "build" / "gb_render"
VECTORS = BUILD / "render_vectors.bin"
EXE = BUILD / "host_render.exe"
META = ROOT / "src" / "gb" / "gen" / "gb_render_meta.json"
TRACES = ["day", "night", "snow", "fog", "city", "city_skyline", "steering"]


def compile_c():
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_render.c", ROOT / "src" / "gb" / "render.c",
            ROOT / "src" / "gb" / "render_build.c",
            ROOT / "src" / "gb" / "game" / "state.c", ROOT / "src" / "gb" / "gen" / "gb_render_data.c"]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb"), *[str(p) for p in srcs],
           "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def repair_state(assets, meta, zd, nl, canonical):
    """Vector state from a DLI-entry frame: repair the mid-logic scratches the renderer reads."""
    zp = bytearray(zd)
    # band table pointer matched to the displayed frame's $F5..$FB copy
    f = bytes(zp[0xF5:0xFC])
    t1400 = bytes(meta["vbi"]["t1400"])
    for q in range(256):
        if bytes(t1400[(q + i) & 255] for i in range(7)) == f:
            zp[0x09] = q
            break
    # road pair positions implied by the decoded windows
    for L in range(83, 185):
        if nl[L]["pix0"] == nl[70]["pix0"] + 192 * (L - 70):
            continue
        s = nl[L]["pix0"] + 16 + (192 * 20 if L in (101, 102) else 0)
        p = 192 * canonical[L] + 40 - s
        if not (0 <= p <= 255):
            raise SystemExit(f"line {L}: implied pair position {p} out of range")
        k = (L - 83) // 2
        zp[0xE5 - 2 * k] = p
    return zp


def expected_bytes(meta, zp, lms, theme, msg):
    table = R.table_from_state(zp, lms, meta)
    tab = bytearray()
    for row, (r, s) in enumerate(table):
        # hardware table: {SCX, SCY} with SCY = row_id - display_row (the BG scroll adds the
        # screen row), so the row id is recovered as (SCY + display row) & 0xFF
        tab += bytes([s, (r - row) & 0xFF])
    gbc = bytearray()
    rows = R.expected_gbc_rows(zp, lms, meta)
    hz_w = rows[0][0]
    for row in range(112):
        pal0, pal1 = rows[row]
        if pal0 is None:
            pal0 = hz_w
        for w in pal0:
            gbc += struct.pack("<H", w)
        for w in pal1:
            gbc += struct.pack("<H", w)
    dmg = bytes(R.expected_bgp_rows(zp, lms, meta, theme, msg)) + bytes([0xE4] * 32)
    return bytes(tab), bytes(gbc), dmg


def decode_reference_table(nl, zp, lms, meta, canonical, road_doc, hz_doc):
    """Table from the decoded per-line window starts + the asset row allocation (the model truth)."""
    w0 = nl[70]["pix0"] + 16
    sky = R.hz_phase(zp, lms)
    terrain = zp[0x30]
    city = zp[0x3D]
    phase = (zp[0x2B] >> 4) & 15
    info = hz_doc["mesa" if not sky else "skyline"][str(terrain if not sky else city)]
    k0 = (w0 - info["s0"]) // 192
    d = (w0 - info["s0"]) - 192 * k0
    out = []
    for row in range(144):
        if row >= 112:
            out.append((row - 112, 0))
            continue
        L = 73 + row
        is_ext = L >= 83 and nl[L]["pix0"] == nl[70]["pix0"] + 192 * (L - 70)
        if row < 10 or is_ext:
            k = k0 + (L - 70)
            if info["kmin"] <= k <= info["kmax"] and info["slots"][k - info["kmin"]] is not None:
                slot = info["slots"][k - info["kmin"]]
            else:
                slot = info["blank_slot"]
            out.append((236 + slot, d & 0xFF))
        else:
            s = nl[L]["pix0"] + 16 + (192 * 20 if L in (101, 102) else 0)
            linfo = road_doc["lines"][str(L)]
            ents = linfo["rows"]
            ent = ents[0] if len(ents) == 1 or s <= ents[0]["base"] + 96 else ents[1]
            mrow = ent["map_row"]
            scx = s - ent["base"]
            if L >= 97 and R.mark_on(L, phase, meta):
                mrow = linfo["variant"]["map_row"]
            out.append((mrow, scx))
    return out


def nl_lms(nl):
    return 0x2267  # only used for hz_phase in decode_reference_table when sky is computed below


def main() -> int:
    if not META.exists():
        subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "gb_render_gen.py"), "--no-refs"], check=True)
    compile_c()
    meta = R.load_meta()
    core.GB = G
    core._init_img(G)
    canonical = G.road_canonical()
    road_doc = json.loads((ROOT / "assets" / "gb" / "road.json").read_text())
    hz_doc = json.loads((ROOT / "assets" / "gb" / "horizon.json").read_text())
    t1400 = bytes(meta["vbi"]["t1400"])

    recs = []
    stats = Counter()
    # ---- traced frames + reference validation vs decode ----
    for ti, name in enumerate(TRACES):
        doc = G.rv.load(G.DATA / f"road_trace_{name}.json.gz")
        base = G.rv.base_memory(doc)
        for f in doc["frames"]:
            zg, zd, bm, nl, m = G.decode_frame(doc, base, f)
            lms = (m[0x0A0F] | (m[0x0A10] << 8)) & 0xFFFF
            zp = repair_state(None, meta, zd, nl, canonical)
            # --- validate the reference rules against decode
            table_ref = R.table_from_state(zp, lms, meta)
            table_dec = decode_reference_table(nl, zp, lms, meta, canonical, road_doc, hz_doc)
            sky = R.hz_phase(zp, lms)
            stats["frames"] += 1
            # horizon/extension selection + road windows
            for row in range(144):
                a = table_ref[row]
                b = table_dec[row]
                stats["lines"] += 1
                if a != b:
                    # sky flag mismatch only affects hz set choice; classify
                    stats["table_bad"] += 1
                    if stats["table_bad"] <= 3:
                        print(f"  ref-vs-decode table diff {name} f{f['i']} row {row}: ref {a} decode {b} sky {sky}")
            # colour reference vs decode
            regs = R.row_regs(zp, lms, meta)
            for row in range(10, 112):
                L = 73 + row
                dcol = tuple(nl[L][r] for r in ("colbk", "colpf0", "colpf1", "colpf2"))
                stats["colour_road_lines"] += 1
                if dcol != regs[row]:
                    stats["colour_road_bad"] += 1
            for row in range(10):
                L = 73 + row
                dcol = tuple(nl[L][r] for r in ("colbk", "colpf0", "colpf1", "colpf2"))
                e = regs[row]
                stats["colour_hz_lines"] += 1
                if dcol != e:
                    if dcol[1:] == e[1:] and dcol[0] != e[0]:
                        stats["colour_hz_colbk_only_dusk"] += 1
                    else:
                        stats["colour_hz_bad"] += 1
            msg = 1 if (f["i"] % 97 == 96) else 0
            theme = ti & 1
            tab, gbc, dmg = expected_bytes(meta, zp, lms, theme, msg)
            recs.append((bytes(zp), lms, msg, theme, tab, gbc, dmg))
    # ---- seeded random states ----
    rng = random.Random(0x0D5EED)
    nr = 3000
    for i in range(nr):
        zp = bytearray(rng.randrange(256) for _ in range(0x100))
        zp[0x2B] = rng.randrange(256)
        zp[0x30] = (9 + rng.randrange(6)) if (i % 8) else rng.randrange(256)
        zp[0x33] = (rng.randrange(5) * 2) if (i % 4) else rng.randrange(256)
        zp[0x34] = rng.randrange(256) | (0x80 if (i % 3) else 0)
        zp[0x3D] = rng.randrange(25) if (i % 8) else rng.randrange(256)
        zp[0x09] = rng.randrange(256)
        zp[0x07] = rng.randrange(256)
        zp[0x42] = rng.choice([0, 6, 0x14, 0x0E, 0x02, 0xE2, rng.randrange(256)]) if (i % 5) else rng.randrange(256)
        zp[0x79] = rng.choice([rng.randrange(0x2D), rng.randrange(256)])
        zp[0x00] = rng.randrange(256)
        lms11 = rng.randrange(0x800)
        lms = (rng.choice([0x22, 0x24, 0x27, rng.randrange(0x100)]) << 8) | (lms11 & 0xFF)
        if i % 4 == 0:
            lms = rng.randrange(0x10000)
        msg = 1 if (i % 11 == 0) else 0
        theme = rng.randrange(2)
        tab, gbc, dmg = expected_bytes(meta, zp, lms, theme, msg)
        recs.append((bytes(zp), lms, msg, theme, tab, gbc, dmg))

    with open(VECTORS, "wb") as fh:
        fh.write(b"GBH1" + struct.pack("<I", len(recs)))
        for zp, lms, msg, theme, tab, gbc, dmg in recs:
            fh.write(zp)
            fh.write(bytes([lms & 0xFF, (lms >> 8) & 0xFF, msg, theme, 0, 0, 0, 0]))
            fh.write(tab)
            fh.write(gbc)
            fh.write(dmg)
    print("reference vs decoded model on traces:", dict(stats))
    if stats.get("table_bad") or stats.get("colour_road_bad") or stats.get("colour_hz_bad"):
        print("REFERENCE CHECK FAILED")
        return 1
    print(f"vectors: {len(recs)} records ({stats['frames']} traced frames + {nr} random states)")
    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("RENDER HOST CHECK FAILED")
        return 1
    print("RENDER HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
