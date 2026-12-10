#!/usr/bin/env python3
"""Stage 6: flash of the map start ring (P3) and destination arrow (P2). NTSC, own AltirraBridgeServer.

Per displayed frame it reads the PIXELS of the player shapes from the raw screen and converts them back to
Atari colour bytes with the emulator palette, so the sequence is what is shown, not what RAM holds.

Output (git-ignored): shots/map_flash/*.png and map_flash.json.
Scenarios: first map after START (no pick), after a stick pick, after a leg (arrival BY POKE), OPTION map.

Usage: python tools/atari_map_flash.py [--port 6661]
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, start_server, run_frames  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

OUT = ROOT / "shots" / "map_flash"
RING = [0x1C, 0x22, 0x41, 0x41, 0x41, 0x22, 0x1C]   # tab_91B0
ARROW = [0x0F, 0x07, 0x07, 0x0D, 0x18]              # tab_9328
SHIFTS = "joyfire:centre:30,joy:up:3,joyfire:centre:57,joy:up:3,joyfire:centre:57,joy:up:3"


def png(path: Path, w: int, h: int, rgb: bytes) -> None:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    rows = b"".join(b"\0" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class Frame:
    def __init__(self, a):
        f = a.rawscreen()
        self.w, self.h, self.stride, self.px = f.width, f.height, f.stride, f.pixels

    def rgb(self, x, y):
        o = y * self.stride + x * 4
        return (self.px[o + 2], self.px[o + 1], self.px[o])

    def crop(self, path, x0, y0, w, h, z=8):
        out = bytearray()
        for y in range(h * z):
            for x in range(w * z):
                out += bytes(self.rgb(x0 + x // z, y0 + y // z))
        png(path, w * z, h * z, bytes(out))


def pixels(shape, hpos, top_line):
    """raw-screen pixels of a 1x player: x = 2*(HPOS-44), y = PM byte offset - 16."""
    return [(2 * (hpos - 44) + 2 * bit + dx, top_line - 16 + row)
            for row, b in enumerate(shape) for bit in range(8) if b & (0x80 >> bit) for dx in (0, 1)]


def decode(fr, pts, pal):
    seen = {}
    for x, y in pts:
        c = fr.rgb(x, y)
        seen[c] = seen.get(c, 0) + 1
    c, n = max(seen.items(), key=lambda kv: kv[1])
    # even colour bytes only (GTIA ignores bit 0)
    best = min(range(0, 256, 2), key=lambda i: sum((pal[i * 3 + k] - c[k]) ** 2 for k in range(3)))
    err = sum((pal[best * 3 + k] - c[k]) ** 2 for k in range(3))
    return {"col": f"{best:02X}", "uniform": n == len(pts), "n": n, "of": len(pts), "rgb": c, "err": err}


def geometry(a):
    m = lambda addr: a.peek(addr, 1)[0]
    frm, to, route = m(0x3C), m(0x3D), m(0x7519)
    start, end = m(0x1075 + route), m(0x107A + route)
    return {
        "city_from": frm, "city_to": to, "route": route, "route_start": start, "route_end": end,
        "ring_hpos": m(0x8F81), "ring_top": m(0x9516 + frm) - 4,
        "arrow_hpos": m(0xC6), "arrow_top": m(0x9516 + to),
        "flag0_hpos": m(0x9008), "flag0_top": m(0x9516 + start) - 6,
        "flag1_hpos": m(0x900D), "flag1_top": m(0x9516 + end) - 6,
        "p3_ram": a.peek(0x0F00 + m(0x9516 + frm) - 4, 7).hex(),
        "p2_ram": a.peek(0x0E00 + m(0x9516 + to), 5).hex(),
    }


def sample(a, name, n, pal, res):
    run_frames(a, 1)
    g = geometry(a)
    ring = pixels(RING, g["ring_hpos"], g["ring_top"])
    arrow = pixels(ARROW, g["arrow_hpos"], g["arrow_top"])
    rows, shots = [], set()
    for i in range(n):
        run_frames(a, 1)
        fr = Frame(a)
        r, ar = decode(fr, ring, pal), decode(fr, arrow, pal)
        flags = []
        for k in ("flag0", "flag1"):
            x0, y0 = 2 * (g[k + "_hpos"] - 44), g[k + "_top"] - 16
            flags.append(zlib.crc32(b"".join(bytes(fr.rgb(x, y)) for y in range(y0, y0 + 10)
                                             for x in range(x0, x0 + 16))) & 0xFFFF)
        z = a.peek(0x00, 0x100)
        rows.append({"i": i, "ctr": z[0x02], "B0": z[0xB0], "C5": z[0xC5], "anim": z[0x9A], "3E": z[0x3E],
                     "5C": z[0x5C], "ring": r["col"], "arrow": ar["col"], "ring_ok": r["uniform"],
                     "arrow_ok": ar["uniform"], "err": max(r["err"], ar["err"]), "flags": flags})
        key = (r["col"], ar["col"])
        if key not in shots:
            shots.add(key)
            stem = f"{name}_ring{key[0]}_arrow{key[1]}"
            a.screenshot(path=str(OUT / f"{stem}.png"))
            rx, ry = 2 * (g["ring_hpos"] - 44), g["ring_top"] - 16
            ax, ay = 2 * (g["arrow_hpos"] - 44), g["arrow_top"] - 16
            fr.crop(OUT / f"{stem}_ring_zoom.png", rx - 10, ry - 8, 36, 24)
            fr.crop(OUT / f"{stem}_arrow_zoom.png", ax - 10, ay - 10, 36, 24)
    res[name] = {"geometry": g, "frames": rows}
    print(name, json.dumps(g))
    for key in ("ring", "arrow"):
        runs = []
        for row in rows:
            if runs and runs[-1][0] == row[key]:
                runs[-1][1] += 1
            else:
                runs.append([row[key], 1])
        print(f"  {key:5} runs:", " ".join(f"{c}x{k}" for c, k in runs))
    deltas = {(b["ctr"] - c["ctr"]) & 255 for c, b in zip(rows, rows[1:])}
    print("  frame_ctr deltas:", deltas, " uniform:", all(r["ring_ok"] and r["arrow_ok"] for r in rows),
          " max rgb err:", max(r["err"] for r in rows))
    print("  3E/5C:", {(r["3E"], r["5C"]) for r in rows})
    print("  (ctr&0C, ring, arrow):", sorted({(r["ctr"] & 0x0C, r["ring"], r["arrow"]) for r in rows}))
    for k in (0, 1):
        ch = [i for i in range(1, len(rows)) if rows[i]["flags"][k] != rows[i - 1]["flags"][k]]
        print(f"  flag{k} pixel changes at frames", ch[:10], "distinct", len({r['flags'][k] for r in rows}))


def line_scan(a):
    """One frame stepped line by line: player colour/position/graphics registers per beam line."""
    rows = []
    for _ in range(262):
        a.scanlines(1)
        p = a.pmg()
        rows.append({"y": a.antic()["beam_y"], "colpm": p["colpm"], "hposp": p["hposp"], "prior": p["prior"]})
    return rows


def writers(a, frames=3):
    """PCs that write COLPM2/COLPM3 on map frames, with beam line and value in A."""
    ids = a.watch_set(0xD014, "w") + a.watch_set(0xD015, "w")
    hits, end = [], a.clock()
    start = None
    while True:
        a.cycles(frames * 29868)
        c = a.clock()
        if c.get("step_completed"):
            break
        r = a.regs()
        hits.append({"pc": r["PC"], "a": r["A"], "y": a.antic()["beam_y"]})
        if len(hits) > 60:
            break
        # step off with the watches removed
        for i in ids:
            a.bp_clear(i)
        a.cycles(8)
        a.clock()
        ids = a.watch_set(0xD014, "w") + a.watch_set(0xD015, "w")
    for i in ids:
        a.bp_clear(i)
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=6661)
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
        res["palette"] = {f"{c:02X}": list(pal[c * 3:c * 3 + 3]) for c in (0x10, 0x1C, 0x40, 0x4C, 0x80, 0xC4, 0x0C)}

        # attract after boot: is the map ever shown without a key?
        att = []
        for f in range(60, 3001, 60):
            run_frames(a, 60)
            att.append((f, a.peek(0x3E, 1)[0], a.peek(0x077E, 1)[0]))
        res["attract"] = att
        print("attract $3E bit7 samples:", [f for f, v, _ in att if v & 0x80])

        a.boot(str(DEFAULT_XEX))
        run_timeline(a, "wait:400,start:5,wait:420", scratch)
        sample(a, "A_first_map", 128, pal, res)
        res["line_scan"] = line_scan(a)
        res["writers"] = writers(a)
        for h in res["writers"][:16]:
            print("  write", h)

        run_timeline(a, "joy:up:10,wait:60", scratch)
        sample(a, "B_after_pick", 64, pal, res)

        # leg from city 12 to the picked city; arrival BY POKE of the distance
        run_timeline(a, "fire:5,wait:240," + SHIFTS + ",joyfire:centre:200,poke:3A:0,poke:39:3,"
                        "joyfire:centre:200,wait:400", scratch)
        sample(a, "C_after_leg_poke", 64, pal, res)

        a.boot(str(DEFAULT_XEX))
        run_timeline(a, "wait:400,option:5,wait:120", scratch)
        sample(a, "D_option_map", 64, pal, res)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    (OUT / "map_flash.json").write_text(json.dumps(res, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
