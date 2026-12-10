#!/usr/bin/env python3
"""Stage 6: the colour-cycling playfield pixels of the map picture (COLPF1 = frame_ctr, dli_map $8FFF).

Reads the mode E picture ($14E0, 32-byte stride, 89 lines), lists the pixels of value 2 (COLPF1) and samples their
raw-screen colour over 256 frames; also records which picture pixels change at all. First map after START, then the
map after a leg (arrival BY POKE).  Output: shots/map_flash/pf1.json and pf1_*.png.

Usage: python tools/atari_map_flash_pf1.py [--port 6662]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, start_server, run_frames  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from atari_map_flash import Frame, SHIFTS, OUT  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

PIC, STRIDE, LINES, X0 = 0x14E0, 32, 89, (336 - 256) // 2


def values(a):
    ram = bytes(a.memdump(PIC, STRIDE * LINES))
    return [[(ram[y * STRIDE + x // 4] >> (6 - 2 * (x & 3))) & 3 for x in range(128)] for y in range(LINES)]


def find_y0(fr, v):
    """raw row of picture line 0: the offset at which equal pixel values give equal colours most often."""
    def score(y0):
        seen = {}
        for y in range(LINES):
            for x in range(128):
                key = (v[y][x], fr.rgb(X0 + 2 * x, y0 + y))
                seen[key] = seen.get(key, 0) + 1
        best = {}
        for (val, _), n in seen.items():
            best[val] = max(best.get(val, 0), n)
        return sum(best.values())
    scores = {y0: score(y0) for y0 in range(56, 100)}
    y0 = max(scores, key=scores.get)
    return y0, scores[y0] / (LINES * 128)


def sample(a, name, pal, res, n=256):
    v = values(a)
    run_frames(a, 1)
    first = Frame(a)
    y0, q = find_y0(first, v)
    two = [(x, y) for y in range(LINES) for x in range(128) if v[y][x] == 2]
    ref = [first.rgb(X0 + 2 * x, y0 + y) for y in range(LINES) for x in range(128)]
    changed, rows = set(), []
    for i in range(n):
        run_frames(a, 1)
        fr = Frame(a)
        for k, old in enumerate(ref):
            y, x = divmod(k, 128)
            if fr.rgb(X0 + 2 * x, y0 + y) != old:
                changed.add((x, y))
        cols = {}
        for x, y in two:
            c = fr.rgb(X0 + 2 * x, y0 + y)
            cols[c] = cols.get(c, 0) + 1
        c = max(cols, key=cols.get)
        code = min(range(0, 256, 2), key=lambda j: sum((pal[j * 3 + k] - c[k]) ** 2 for k in range(3)))
        rows.append({"i": i, "ctr": a.peek(0x02, 1)[0], "col": f"{code:02X}", "distinct_rgb": len(cols)})
        if i % 32 == 0:
            a.screenshot(path=str(OUT / f"pf1_{name}_f{i:03d}.png"))
    frm = a.peek(0x3C, 1)[0]
    res[name] = {"y0": y0, "fit": q, "city_from": frm, "value2": two, "changed": sorted(changed), "rows": rows}
    print(name, "city_from", frm, "y0", y0, "fit", round(q, 4), "value-2 pixels", len(two))
    print("  changed picture pixels", len(changed), " value-2 changed", len(changed & set(two)),
          " other changed", len(changed - set(two)))
    print("  value-2 positions:", two)
    runs = []
    for r in rows:
        if runs and runs[-1][0] == r["col"]:
            runs[-1][1] += 1
        else:
            runs.append([r["col"], 1])
    print("  colour runs (first 36):", " ".join(f"{c}x{k}" for c, k in runs[:36]), "... total runs", len(runs))
    print("  col - ctr(&FE) diffs:", sorted({(r["ctr"] - int(r["col"], 16)) & 255 for r in rows})[:12])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=6662)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    scratch = ROOT / "build" / "state_trace_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    proc, token = start_server(args.port, ROOT / "build" / f"altirra_mapflash_{args.port}")
    res = {}
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(DEFAULT_XEX))
        pal = a.palette()
        run_timeline(a, "wait:400,start:5,wait:420", scratch)
        (OUT / "pic_first_map.bin").write_bytes(bytes(a.memdump(PIC, STRIDE * LINES)))
        sample(a, "first_map", pal, res)
        run_timeline(a, "joy:up:10,wait:60,fire:5,wait:240," + SHIFTS + ",joyfire:centre:200,poke:3A:0,poke:39:3,"
                        "joyfire:centre:200,wait:400", scratch)
        (OUT / "pic_after_leg.bin").write_bytes(bytes(a.memdump(PIC, STRIDE * LINES)))
        sample(a, "after_leg", pal, res)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()

    # picture diffs against the first map: (line, px, first value, other value)
    def diff(p, q):
        return [(i // STRIDE, 4 * (i % STRIDE) + k, (p[i] >> (6 - 2 * k)) & 3, (q[i] >> (6 - 2 * k)) & 3)
                for i in range(STRIDE * LINES) for k in range(4) if ((p[i] ^ q[i]) >> (6 - 2 * k)) & 3]
    first = (OUT / "pic_first_map.bin").read_bytes()
    for label, path, off in (("after_leg", OUT / "pic_after_leg.bin", 0),
                             ("cl_map", scratch / "cl_map_ram.bin", PIC),
                             ("cond_snow", scratch / "cond_snow_map_ram.bin", PIC)):
        if path.exists():
            d = diff(first, path.read_bytes()[off:off + STRIDE * LINES])
            print(f"diff first_map -> {label}: {len(d)} px", d)
    (OUT / "pf1.json").write_text(json.dumps(res, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
