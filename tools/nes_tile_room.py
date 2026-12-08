#!/usr/bin/env python3
"""Study (docs/STAGE5_TILE_ROOM.md): how the 118 sprite tile pairs of CHR bank 1 $1000 are spent and what each option
would free.  READ ONLY: imports tools/nes_sprite_chr.py and builds the sets in memory; never calls gen() / emit_*(),
writes no file.  Cross-checks its sets against src/nes/gen/spr_gen.json.

  python -I -B tools/nes_tile_room.py            # everything
  python -I -B tools/nes_tile_room.py captures   # skid / police frames of tests/data/re_sprites_* (slow)
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nes_sprite_chr as c  # noqa: E402

GEN = c.GEN
BLANK_ROW_Y = 88                 # T11: sky tile in all 64 cells, never rewritten (NES_SCREEN_LAYOUT.md, D20)
TOP_X_TILE = 34                  # kernel line-61 scroll X 272 = coarse X 34 of the 64-tile row
DAY_PAGES, NIGHT_PAGES = {0x97, 0x99, 0x9B}, {0x91, 0x93, 0x95}


def canon_set(tiles):
    return {c.canon(t)[0] for t in tiles}


def nt_rows():
    src = (GEN / "road_init.s").read_text()
    out = []
    for sym in ("_rd_nt0", "_rd_nt1"):
        m = re.search(rf"^{sym}::\s*\n((?:\s*\.db[^\n]*\n)+)", src, re.M)
        v = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", m.group(1))]
        out.append([v[32 * r:32 * r + 32] for r in range(30)])
    return out


def visible(nts, row):
    full = nts[0][row] + nts[1][row]
    return [full[(TOP_X_TILE + i) % 64] for i in range(32)]


def groups(cls, ter, snap):
    """Ordered (name, canonical tile set) of one set; a tile belongs to every group that produces it."""
    pages = c.page_of_class(cls)
    car = {c.canon(t, allow_v=False)[0] for f in c.car_frames() for t in f["tiles"]}
    g = [("car", car)]
    cl = {}
    for name, mult in (("cloud 16cc", 2), ("cloud 8cc", 1)):
        pars = (0, 1)          # clouds are exact: the unified fixed block holds both parities
        cl[name] = canon_set(t for p in pars for _, t in c.cut(c.cloud_rows(mult, p)))
        g.append((name, cl[name]))
    if cls == "normal":
        g.append(("traffic day $97/$99/$9B", canon_set(c.traffic_tiles(DAY_PAGES, snap))))
        g.append(("traffic night $91/$93/$95", canon_set(c.traffic_tiles(NIGHT_PAGES, snap))))
    else:
        g.append((f"traffic {cls}", canon_set(c.traffic_tiles(pages, snap))))
    for t in (0, 1, 2, ter - 6):
        g.append((f"roadside type {t}", canon_set(c.roadside_tiles({t}, snap))))
    return g


def breakdown(chosen):
    print("== 1. How each set spends its pairs (new = not already counted in a row above; excl = only this group)")
    for key in (("normal", 0x09), ("normal", 0x0A), ("normal", 0x0E), ("p9D", 0x0C), ("p9F", 0x0C)):
        s = chosen[key]
        g = groups(key[0], key[1], s["snap"])
        union = set().union(*(x for _, x in g))
        assert union == set(s["fixed"]) | set(s["rest"]), key
        seen = set()
        print(f"  {key[0]} ${key[1]:02X}: {len(union)} tiles{' (snap)' if s['snap'] else ''}")
        for i, (name, ts) in enumerate(g):
            others = set().union(*(x for j, (_, x) in enumerate(g) if j != i))
            print(f"    {name:28s} uses {len(ts):3d}  new {len(ts - seen):3d}  excl {len(ts - others):3d}")
            seen |= ts


def reserved_report(chosen, free, reserved, nts):
    print("\n== 2. The 118 limit: 128 pairs of bank 1 $1000 minus", reserved)
    for r in (8, 9):
        print(f"  NT row {r}: all-column indices {sorted(set(nts[0][r] + nts[1][r]))}; on screen (X 272) {sorted(set(visible(nts, r)))}")
    r11 = set(nts[0][11] + nts[1][11])
    print(f"  NT row 11 (Y 88): indices in both nametables {sorted(r11)}")
    assert r11 == {16}


def fit(label, reserved, chosen_now=None):
    """Run the generator's own selection and table builders with another reserved list (all asserts apply)."""
    old = c.reserved_pairs
    c.reserved_pairs = lambda: sorted(reserved)
    try:
        car, car_ref, car_c, chosen, free, res = c.choose()
        c.m2_tables(chosen, free)
        rs = c.rs_tables(chosen, free)
        sizes = {k: len(s["fixed"]) + len(s["rest"]) for k, s in chosen.items()}
        norm = [v for k, v in sizes.items() if k[0] == "normal"]
        haz = [v for k, v in sizes.items() if k[0] != "normal"]
        print(f"  {label}: free pairs {len(free)}; spare in normal sets {len(free) - max(norm)}..{len(free) - min(norm)}, "
              f"hazard {len(free) - max(haz)}..{len(free) - min(haz)}; choose + m2_tables + rs_tables OK, "
              f"rs records {len(rs['recs'])}")
        return chosen, free
    finally:
        c.reserved_pairs = old


def pair16(chosen, free):
    """Pair 16 = sprite 0's pair: rows 7-15 are fetched from bank 1 on lines 61-69, so a tile there must be blank on
    them.  Candidates must sit in the fixed block (same slot in all 18 sets)."""
    fixed = next(iter(chosen.values()))["fixed"]
    ok = [i for i, t in enumerate(fixed) if not any(any(r) for r in t[7:])]
    print(f"  pair 16: fixed-block tiles blank on rows 7-15: {len(ok)} (slots {ok}) -> +1 pair possible if > 0")


def reclaim_without_scroll_change(chosen, nts):
    """Alternative to moving the line-61 scroll: keep Y 71 and use the rows actually visible."""
    need = {}
    for p in range(128):
        rows = set()
        for k in (0, 1):
            idx = 2 * p + k
            if idx in visible(nts, 8):
                rows.add(8 * k + 7)
            if idx in visible(nts, 9):
                rows.add(8 * k + 0)
        if p == c.SPR0_PAIR:
            rows |= set(range(7, 16))
        if rows:
            need[p] = rows
    fixed = next(iter(chosen.values()))["fixed"]
    cand = {p: [i for i, t in enumerate(fixed) if not any(any(t[r]) for r in rows)] for p, rows in need.items()}
    match = {}

    def aug(p, seen):
        for t in cand[p]:
            if t in seen:
                continue
            seen.add(t)
            if t not in match or aug(match[t], seen):
                match[t] = p
                return True
        return False

    for p in need:
        aug(p, set())
    print(f"  keep Y 71: pairs never shown on lines 61-62 {[p for p in (0, 1, 2, 3, 4, 5, 6, 7, 127) if p not in need]}; "
          f"constrained pairs {sorted(need)}, of which a fixed-block tile fits (bipartite matching): {sorted(match.values())}")


def day_night(chosen):
    print("\n== 3c. Day / night split (normal legs; pages are chosen globally by $00 < 4)")
    for ter in c.TERRAINS:
        snap = chosen[("normal", ter)]["snap"]
        g = dict(groups("normal", ter, snap))
        base = set().union(*(v for k, v in g.items() if not k.startswith("traffic")))
        d = base | g["traffic day $97/$99/$9B"]
        n = base | g["traffic night $91/$93/$95"]
        print(f"  ${ter:02X}: both {len(chosen[('normal', ter)]['fixed']) + len(chosen[('normal', ter)]['rest'])}; "
              f"day only {len(d)} (spare {118 - len(d)}), night only {len(n)} (spare {118 - len(n)}); "
              f"night list {len(n)} entries = {2 * len(n)} B bank 4")


def clouds(chosen):
    print("\n== 3d. Clouds per leg kind (fog = terrain $0E uses only 8 cc, others only 16 cc; same slots, overlaid)")
    n16 = canon_set(t for p in (0, 1) for _, t in c.cut(c.cloud_rows(2, p)))
    n8 = canon_set(t for p in (0, 1) for _, t in c.cut(c.cloud_rows(1, p)))
    print(f"  16 cc {len(n16)} tiles, 8 cc {len(n8)} tiles, shared {len(n16 & n8)}; fixed block now holds {len(n16 | n8)}; "
          f"overlaid it holds {max(len(n16), len(n8))}: +{len(n16 | n8) - max(len(n16), len(n8))} pairs in every set")


def norm_shift(t):
    """Content moved to the top-left corner, then the flip-canonical form (upper bound of lossless shift dedupe)."""
    best = None
    for u in (t, c.hflip(t), c.vflip(t), c.vflip(c.hflip(t))):
        ys = [y for y in range(16) if any(u[y])]
        xs = [x for x in range(8) if any(u[y][x] for y in range(16))]
        k = tuple(sorted((y - ys[0], x - xs[0], u[y][x]) for y in ys for x in xs if u[y][x]))
        best = k if best is None or k < best else best
    return best


def other_savings(chosen):
    print("\n== 3e. Other savings (normal sets)")
    for ter in (0x09, 0x0A, 0x0E):
        s = chosen[("normal", ter)]
        tiles = s["fixed"] + s["rest"]
        snap = s["snap"]
        raw = {t for t in c.traffic_tiles(c.page_of_class("normal"), snap) + c.roadside_tiles({0, 1, 2, ter - 6}, snap)
               + c.cloud_tiles(False)} | {t for f in c.car_frames() for t in f["tiles"]}
        shift = len({norm_shift(t) for t in tiles})
        old = c.RS_APPS
        c.RS_APPS = 6
        no6 = set().union(*(x for _, x in groups("normal", ter, snap)))
        c.RS_APPS = old
        print(f"  ${ter:02X}: {len(tiles)} now; without any flip dedupe {len(raw)}; lossless shift dedupe upper bound "
              f"{shift} (-{len(tiles) - shift}); LOSSY drop roadside approach 6: {len(no6)} (-{len(tiles) - len(no6)})")
        for limit in (1, 2, 4):
            reps = []
            for t in tiles:
                px = [v for r in t for v in r]
                if not any(sum(a != b for a, b in zip(px, q)) <= limit and (3 in px) == (3 in q) for q in reps):
                    reps.append(px)
            print(f"      LOSSY merge tiles differing in <= {limit} px: {len(reps)} (-{len(tiles) - len(reps)})")


def chr_map(chosen):
    print("\n== 4. CHR-RAM 32 KiB")
    sky = json.loads((GEN / "sky_gen.json").read_text())
    mesa = [s["tiles"] for s in sky["sets"] if s["kind"] == "mesa"]
    city = [s["tiles"] for s in sky["sets"] if s["kind"] != "mesa"]
    print(f"  bank 1 $0000 pool slots 32-121 (90): mesa sets {min(mesa)}-{max(mesa)} tiles, skylines {min(city)}-{max(city)}")
    print("  bank 0 $1000 free tiles 44-121 (78) + 31, 255; banks 2 and 3: 16,384 B never written")


def capture_report():
    import atari_sprite_model as sm
    tot = Counter()
    for path in sm.captures([]):
        k = Counter()
        for r in sm.records(sm.load(path)):
            z = r["zo"]
            k["frames"] += 1
            if z[0x69]:
                p0, p1 = r["pd"][0x1AA:0x1B7], r["pd"][0x2AA:0x2B7]
                same = (all(p0[i] == sm.IMAGE[sm.CAR_P0 + i] for i in range(13) if i not in (2, 10, 11, 12))
                        and p1 == sm.IMAGE[sm.CAR_P1:sm.CAR_P1 + 13] and p0[2] in (0x3C, 0xBD)
                        and p0[10:13] == sm.IMAGE[0x947B:0x947E])
                k[f"skid ${z[0x69] & 0xF0:02X}"] += 1
                k["skid"] += 1
                k["skid, car rows normal"] += same
            k["police hold"] += bool(z[0x15] & 0x80)
            k["police car shown"] += any((v & 0xFE) == 0x1E for v in z[0x62:0x69])
        print(f"{path.name}: {dict(k)}")
        tot.update(k)
    print("TOTAL", dict(tot))


def main():
    if sys.argv[1:] == ["captures"]:
        capture_report()
        return
    car, car_ref, car_c, chosen, free, reserved = c.choose()
    built = json.loads((GEN / "spr_gen.json").read_text())
    for (cls, ter), s in chosen.items():
        assert built["sets"][f"{cls}_{ter:02X}"]["tiles"] == len(s["fixed"]) + len(s["rest"]), "src/nes/gen is stale"
    assert built["reserved_pairs"] == reserved and built["free_pairs"] == free
    nts = nt_rows()
    print(f"sets match src/nes/gen/spr_gen.json; pool {built['pool_tiles']} tiles, spr_data {built['spr_data_bytes']} B")
    for k, s in sorted(chosen.items()):
        print(f"  {k[0]:6s} ${k[1]:02X}: {len(s['fixed']) + len(s['rest'])} / {len(free)}")
    breakdown(chosen)
    reserved_report(chosen, free, reserved, nts)
    print("\n== 3a/b. Reclaiming reserved pairs")
    fit("as built", reserved)
    fit("line-61 scroll moved to Y 88 (reserved 8, 16)", [8, c.SPR0_PAIR])
    reclaim_without_scroll_change(chosen, nts)
    pair16(chosen, free)
    day_night(chosen)
    clouds(chosen)
    other_savings(chosen)
    chr_map(chosen)


if __name__ == "__main__":
    main()
