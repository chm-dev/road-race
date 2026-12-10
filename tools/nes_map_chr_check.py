#!/usr/bin/env python3
"""nes_map_chr_check.py - Stage 6 map 2 x 1: the CHR-RAM and nametables after map visits against the boot state.

Input: build/map_scratch/mesen_chr.json (node tools/nes_map_screen_trace.mjs chr):
  boot       all 32 KiB CHR-RAM after road_init, before the first map upload (a real reference, not a model)
  map1       on the first map
  restored1/2  at _road_leg_start, right after map_restore (visit 1 = boot leg, visit 2 = after a leg)
  driving1/2   200 frames later

All 256 slots of BOTH pattern tables of bank 0 are compared (and bank 1, which the map must not touch).  The only
allowed differences in bank 0 are the tiles the running dashboard writes itself: the unit tiles of _ds_unit_vaddr
(gen/dash_gen.s) and the 24 message tiles from DSC_MSG_VRAM.  In bank 1 the per-leg sets (sky_up.s pool $0200..,
spr_upload $1000) may change with the leg; they are compared between the restore and the boot only when the map is
the suspect: bank 1 on the map (map1) must equal boot exactly.
Also checks that the reference equals road_init's own data for the ranges the map writes.  Exit 1 on a failure.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "src" / "nes" / "gen"


def asm_bytes(path, label, stop=None):
    lines = path.read_text(encoding="ascii").splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith(label + "::"))
    out = bytearray()
    for l in lines[i + 1:]:
        m = re.match(r"\s*\.db\s+(.*)", l)
        if m:
            out += bytes(int(x.strip(), 16) for x in m.group(1).split(",") if x.strip())
        elif l.strip() and not l.strip().startswith(";"):
            break
    return bytes(out)


def dashboard_tiles():
    v = asm_bytes(GEN / "dash_gen.s", "_ds_unit_vaddr")
    addrs = [(v[i] << 8) | v[i + 1] for i in range(0, len(v), 2)]
    chr_tiles = {a >> 4 for a in addrs if a < 0x2000}
    msg = int(re.search(r"DSC_MSG_VRAM == (0x[0-9A-Fa-f]+)", (GEN / "dash_gen.s").read_text(encoding="ascii")).group(1), 16)
    chr_tiles |= set(range(msg >> 4, (msg >> 4) + 24))
    return chr_tiles


def tile(buf, bank, n):
    a = bank * 0x2000 + 16 * n
    return bytes(buf[a:a + 16])


def main():
    d = json.loads((ROOT / "build" / "map_scratch" / "mesen_chr.json").read_text(encoding="utf-8"))["dumps"]
    boot = d["boot"]["chr"]
    dyn = dashboard_tiles()                          # tile numbers 0-511 of bank 0 ($0000 table = 0-255)
    ok = True

    chr0 = asm_bytes(GEN / "road_chr0_save.s", "map_rd_chr0")
    exp = bytearray(4096)
    exp[:512] = chr0
    for n in range(122, 255):
        exp[16 * n:16 * n + 16] = chr0[:16]
    bad = [n for n in range(256) if tile(boot, 0, n) != bytes(exp[16 * n:16 * n + 16])]
    bad += [256 + n for n in list(range(0, 32)) + list(range(44, 122)) if tile(boot, 0, 256 + n) != bytes(16)]
    print("boot reference vs road_init data ($0000 all, $1000 slots the map writes): %d tiles differ %s" % (len(bad), bad[:8]))
    ok &= not bad

    on_map = [n for n in range(512) if tile(d["map1"]["chr"], 0, n) != tile(boot, 0, n)]
    print("on the map: bank 0 tiles changed %d ($0000 %d, $1000 %d)" % (
        len(on_map), sum(n < 256 for n in on_map), sum(n >= 256 for n in on_map)))
    b1 = [n for n in range(512) if tile(d["map1"]["chr"], 1, n) != tile(boot, 1, n)]
    print("on the map: bank 1 tiles changed %d" % len(b1))
    ok &= not b1
    hi = [n - 256 for n in on_map if n >= 256 + 122 and n not in dyn]
    print("on the map: $1000 slots >= 122 changed outside the dashboard's own tiles: %s" % (hi or "none"))
    ok &= not hi

    for name in ("restored1", "driving1", "restored2", "driving2"):
        diff = [n for n in range(512) if tile(d[name]["chr"], 0, n) != tile(boot, 0, n)]
        unexpected = [n for n in diff if n not in dyn]
        print("%-9s bank 0: %3d of 512 tiles differ from boot; dashboard's own %d; others %d %s" % (
            name, len(diff), len(diff) - len(unexpected), len(unexpected),
            [("$%04X" % (n * 16)) for n in unexpected[:12]]))
        ok &= not unexpected

    nt0 = asm_bytes(GEN / "road_init.s", "_rd_nt0")
    for name in ("restored1", "driving1", "restored2", "driving2"):
        nt = d[name]["nt"][:1024]
        rows = sorted({i // 32 for i in range(1024) if nt[i] != nt0[i]})
        print("%-9s NT0 vs rd_nt0: rows that differ %s (12-13 = the leg's mesa set)" % (name, rows or "none"))
        ok &= not [r for r in rows if r not in (12, 13)]
    # NT1 is never written by the map: unchanged from boot on the map and after both restores (a text list drained past
    # vblank used to leave stray cells there; docs/STAGE6_MAP_TEXT_CENTRED.md)
    dumps = json.loads((ROOT / "build" / "map_scratch" / "mesen_chr.json").read_text(encoding="utf-8"))["dumps"]
    for name in ("map1", "restored1", "restored2"):
        bad_nt1 = sum(a != b for a, b in zip(dumps[name]["nt"][0x400:0x800], dumps["boot"]["nt"][0x400:0x800]))
        print("%-9s NT1 vs boot: %d bytes differ" % (name, bad_nt1))
        ok &= bad_nt1 == 0
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
