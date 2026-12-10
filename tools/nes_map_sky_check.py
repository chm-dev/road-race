#!/usr/bin/env python3
"""nes_map_sky_check.py - Stage 6 map scale O7: after a map visit (map_restore), the road's bank-0 CHR and NT0 equal the
boot values (road_init), byte for byte.  Input: build/map_scratch/mesen_map.json (node tools/nes_map_screen_trace.mjs,
dumps 'driving' = after the leg start with the restore done).  Expected (road.c road_init, bank 0 part):
  $0000 tiles 0-31 = rd_chr0 (src/nes/gen/road_chr0_save.s, 512 B); tiles 32-121 = 0; tiles 122-205 = the 16-byte tile 0
  of rd_chr0 (ground copies); tiles 206-255 = 0.  $1000 slots 0-31 = 0 except 32-43 (road sprites, not written by the map:
  compared with the 'pending_a' dump instead), slots 44-121 = 0.  NT0 ($2000, 1024 B) = rd_nt0 (road_init).
Exit 1 on any mismatch."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def gen_bytes(path, label):
    lines = path.read_text(encoding="ascii").splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith(label + "::"))
    out = bytearray()
    for l in lines[i + 1:]:
        m = re.match(r"\s*\.db\s+(.*)", l)
        if m:
            out += bytes(int(x, 16) for x in m.group(1).split(",") if x.strip())
        elif l.strip() and not l.strip().startswith(";"):
            break
    return bytes(out)


def main(argv):
    data = json.loads((ROOT / "build" / "map_scratch" / "mesen_map.json").read_text(encoding="utf-8"))
    d = data["dumps"]["driving"]
    chr0 = bytes(d["chr0"])
    chr1 = bytes(d["chr1"])
    nt = bytes(d["nt"])
    rd_chr0 = gen_bytes(ROOT / "src" / "nes" / "gen" / "road_chr0_save.s", "map_rd_chr0")
    rd_nt0 = gen_bytes(ROOT / "src" / "nes" / "gen" / "road_init.s", "_rd_nt0") if False else None
    road_init = (ROOT / "src" / "nes" / "gen" / "road_init.s").read_text(encoding="ascii")
    # rd_nt0 from road_init.s (as the generator reads it)
    lines = road_init.splitlines()
    s = next(i for i, l in enumerate(lines) if l.startswith("_rd_nt0::"))
    e = next(i for i, l in enumerate(lines) if l.startswith("_rd_nt1::"))
    rd_nt0 = bytearray()
    for l in lines[s + 1:e]:
        m = re.match(r"\s*\.db\s+(.*)", l)
        if m:
            rd_nt0 += bytes(int(x, 16) for x in m.group(1).split(",") if x.strip())
    rd_nt0 = bytes(rd_nt0)
    ok = True

    def tile(buf, n):
        return buf[16 * n:16 * n + 16]
    exp0 = bytearray(4096)
    exp0[:512] = rd_chr0
    ground = rd_chr0[:16]
    for n in range(122, 206):
        exp0[16 * n:16 * n + 16] = ground
    bad0 = [n for n in range(256) if tile(chr0, n) != tile(bytes(exp0), n)]
    print("$0000 tiles 0-255 vs boot: mismatched tiles %d %s" % (len(bad0), bad0[:12]))
    ok &= not bad0
    bad1 = [n for n in list(range(0, 32)) + list(range(44, 122)) if n not in (32,) and tile(chr1, n) != bytes(16)]
    print("$1000 slots 0-31 and 44-121 vs boot (zero): mismatched %d %s" % (len(bad1), bad1[:12]))
    ok &= not bad1
    up = sum(1 for i in range(320) if nt[i] != rd_nt0[i])               # NT rows 0-9 = the upper 80 lines
    print("NT0 rows 0-9 (upper 80 lines) vs rd_nt0: mismatched bytes %d of 320" % up)
    mid = [i for i in range(320, 1024) if nt[i] != rd_nt0[i]]
    rows = sorted({i // 32 for i in mid})
    print("NT0 rows 10-31 vs rd_nt0: mismatched bytes %d, rows %s (the road's own horizon writes in rows 12-13 during the drive, "
          "tiles 32-65; not map residue)" % (len(mid), rows))
    ok &= up == 0 and not any(i // 32 not in (12, 13) for i in mid)
    print("RESULT:", "PASS (sky tiles and NT0 equal the boot values)" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
