#!/usr/bin/env python3
"""nes_map_screen_check.py - Stage 6 step 4 / 4b: check the Mesen map trace (tools/nes_map_screen_trace.mjs).

  python -I -B tools/nes_map_screen_check.py build/map_scratch/mesen_map.json

1. VRAM (byte exact, from the PPU memory dumps):
   pending NT0 == the map image (picture cells, static labels, hit cell, attributes) with the dynamic text cells of
   that state: ET digits from $71-$73, FROM city $3C, TO city $3D (cells 4-27 of tile rows 4, 6, 7); CHR $0000
   tiles 0-140 == map_0000_text.chr; CHR $1000 tile 0 zero, tiles 44-121 == map_1000.chr tiles 1-78; driving NT0 ==
   rd_nt0 (rows 12-13 excluded: the leg's mesa set).
2. Screenshots (pending_a, pending_pick, pending_b): the expected render of the dumped NT, attributes and CHR (split at
   line 128), labels = (palette, colour); the screenshot RGB per label by majority; purity and match reported.
Exit 0 if every VRAM check passes and each screenshot matches >= 0.99 of the whole screen; else 1.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nes_map_screen as ms  # noqa: E402  (the generator's readers: same sources, same rules)

ROOT = ms.ROOT
SPLIT = 128
TXT_ROWS = {4: "ET", 6: "FROM", 7: "TO"}


def expected_nt(state, text_tab, rom, base_nt, nt1):
    """base_nt: the static NT image (1024 B). Returns the NT with the dynamic text cells of `state`."""
    nt = bytearray(base_nt)
    rowcells = {}
    # ET row (tile row 4): labels from the static image; digits at cells 5, 6, 7, 9, 10
    dig = [text_tab[0x10 + n] for n in range(10)]
    et = [nt[4 * 32 + 4 + c] for c in range(24)]
    et[5] = dig[state["g71"] & 0x0F]
    et[6] = dig[state["g72"] >> 4]
    et[7] = dig[state["g72"] & 0x0F]
    et[9] = dig[state["g73"] >> 4]
    et[10] = dig[state["g73"] & 0x0F]
    if "mph0" in state:                 # MPH digits (step 4g): cells 19-21 of the ET row (g_mph0-2, 0-9)
        et[19] = dig[state["mph0"]]
        et[20] = dig[state["mph1"]]
        et[21] = dig[state["mph2"]]
    rowcells[4] = et
    for row, city in ((6, state["c3C"]), (7, state["c3D"])):
        line = [nt[row * 32 + 4 + c] for c in range(24)]
        for c in range(8, 24):
            line[c] = 0
        if city < 27:
            names = ms.read_city(rom, city)
            for j, ch in enumerate(names):
                if ch and 8 + j < 24:
                    line[8 + j] = text_tab[ch]
        rowcells[row] = line
    for row, line in rowcells.items():
        for c in range(24):
            nt[row * 32 + 4 + c] = line[c]
    if "row" in state:                  # step 4g: row 9 = the status line; rows 1-2 = the place lines (blank unless g_row 1)
        nt[9 * 32:9 * 32 + 32] = bytes(text_expected(rom, "status", state["stat"]))
        nt[1 * 32:1 * 32 + 32] = bytes(place_rows(rom, state["place"], state["row"])[:32])
        nt[2 * 32:2 * 32 + 32] = bytes(place_rows(rom, state["place"], state["row"])[32:])
    if nt1 is not None:                 # the dashboard (step 4c): NT1 rows 14-17 -> NT0 rows 22-25, attributes composed
        for r in range(4):
            for c in range(32):
                nt[(22 + r) * 32 + c] = nt1[(14 + r) * 32 + c]
        for c in range(8):
            nt[960 + 5 * 8 + c] = nt1[960 + 3 * 8 + c] & 0xF0
            nt[960 + 6 * 8 + c] = nt1[960 + 4 * 8 + c] & 0x0F
    return bytes(nt)


def screen_check(name, path, nt, chr0, chr1, attr_pal, oam=None):
    """Expected render (label = (palette, colour)), screenshot per label by majority, purity and match.
    oam: the marker sprite (OAM 60: Y, tile, attr, X) drawn over the BG (8x16, top tile from the dumped $1000)."""
    img = np.asarray(Image.open(path).convert("RGB"))
    if img.shape[:2] != (240, 256):
        return "%s: screenshot size %s" % (name, img.shape), 0.0
    nt_a = np.frombuffer(nt[:960], dtype=np.uint8).reshape(30, 32)
    lab = np.zeros((240, 256), dtype=np.int32)
    chr0a = np.frombuffer(chr0, dtype=np.uint8)
    chr1a = np.frombuffer(chr1, dtype=np.uint8)
    for y in range(240):
        table = chr0a if y < SPLIT else chr1a
        for x in range(256):
            t = int(nt_a[y // 8, x // 8])
            p = attr_pal[y // 8][x // 8]
            base = t * 16
            row = y % 8
            p0 = int(table[base + row]) if base + row < table.size else 0
            p1 = int(table[base + 8 + row]) if base + 8 + row < table.size else 0
            bit = 7 - (x % 8)
            c = ((p1 >> bit) & 1) << 1 | ((p0 >> bit) & 1)
            # universal: blue (BAK, $01) above line 176, black ($0F) from 176 (the dashboard background: the road's
            # line-177 write, done on the map at line 175 hblank; step 4d)
            lab[y, x] = (99 if y < 176 else 98) if c == 0 else p * 4 + c
    if oam and oam[0] < 0xEF:                   # the marker: sprite palette 2 colour 1 = $20 (label 42), in front
        top, left = oam[0] + 1, oam[3]
        tile = oam[1] & 0xFE
        for r in range(8):
            for c in range(8):
                p0 = int(chr1a[tile * 16 + r]) if tile * 16 + r < chr1a.size else 0
                if (p0 >> (7 - c)) & 1 and top + r < 240 and left + c < 256:
                    lab[top + r, left + c] = 42
    rgb_of = {}
    for L in np.unique(lab):
        m = lab == L
        cols, counts = np.unique(img[m].reshape(-1, 3), axis=0, return_counts=True)
        k = int(np.argmax(counts))
        rgb_of[int(L)] = (tuple(int(v) for v in cols[k]), counts[k] / m.sum())
    ok = np.zeros((240, 256), dtype=bool)
    for L, (rgb, _) in rgb_of.items():
        m = lab == L
        ok |= m & np.all(img == np.array(rgb, dtype=np.uint8), axis=2)
    match = float(ok.mean())
    rows = [y for y in range(240) if (~ok[y]).sum()]
    labels = {L: ("#%02X%02X%02X" % rgb, round(p, 3)) for L, (rgb, p) in rgb_of.items()}
    msg = "%s: whole screen match %.4f; labels %s; mismatching lines %s" % (
        name, match, labels, (rows[:8] if rows else "none"))
    return msg, match


def mph_main(path):
    """Stage 6 step 4g: the MPH digits (ET row cells 19-21) after each leg end of the Mesen MPH scenario, against the
    model: tools/nes_flow_model.leg_end on the zero page read before the press (the leg miles are added there).  The VRAM
    cell is the map_dig tile of the digit; the RAM g_mph0-2 are the digits.  Zero divisor (ET 0:00): the model returns
    no digits and the NES shows 000 (docs/STAGE6_MAP_STATUS_MPH.md)."""
    import nes_flow_model as FM
    j = json.loads(path.read_text(encoding="utf-8"))
    rom = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()
    lines = (ROOT / "src" / "nes" / "gen" / "map_screen_data.s").read_text(encoding="ascii").splitlines()
    i = next(k for k, l in enumerate(lines) if l.startswith("map_dig::"))
    dig = bytes(int(x, 16) for x in lines[i + 1].split(".db")[1].split(","))
    fails = []
    for c in j["cases"]:
        # the model's RAM image from the NES globals read before the press: miles $6E-$70, ET $71-$73 (as the Atari
        # addresses; the NES keeps them in g_6E.. / g_71.. globals), leg miles $F3-$F4
        ram = bytearray(0x10000)
        ram[0x6E:0x71] = bytes(c["pre_miles"])
        ram[0x71:0x74] = bytes(c["et_before"])
        ram[0xF3:0xF5] = bytes(c["pre_leg"])
        res = FM.leg_end(FM.Machine(ram, rom))
        # the model's digits are screen codes ($10 + n): plain digits 0-9 for the RAM and map_dig
        want = tuple(x & 0x0F for x in res["digits"]) if res["digits"] is not None else (0, 0, 0)
        want_tiles = tuple(dig[d] for d in want)
        got_tiles = tuple(c["vram_cells_19_21"])
        got_ram = tuple(c["g_mph"])
        ok = (got_tiles == want_tiles) and (got_ram == tuple(want))
        et = c["et_set"]
        tick = "" if c["et_before"] == c["et_after"] else "  (ET changed across the press: tick, see note)"
        print(f"  leg end {c['c']}: ET {et[0]:02X}{et[1]:02X}:{et[2]:02X}  model digits {want}  RAM {got_ram}  "
              f"VRAM tiles {list(got_tiles)} (model {list(want_tiles)})  pend {c['pend_after']}  "
              f"{'PASS' if ok else 'FAIL'}{tick}")
        if not ok:
            fails.append(c["c"])
    print(f"mph: {len(j['cases']) - len(fails)}/{len(j['cases'])} leg ends PASS")
    return 0 if not fails else 1


def text_expected(rom, mode, n):
    """Expected row 9 cells (tile = code + 142) of the status line (mode 'status', index n), from the Atari image: the
    status strings (pointer tab_92AD/92BB; index 7 blank)."""
    assert mode == "status"
    if n == 7:
        codes = [0] * 32
    else:
        p = rom[0x92AD + n] | (rom[0x92BB + n] << 8)
        codes = list(rom[p:p + 32])
    return [c + 142 for c in codes]


def place_rows(rom, n, on):
    """Expected place rows 1 and 2 (64 tiles, tile = code + 142; blank = code 0 = tile 142) for rank n (g_place), `on`
    = g_row 1.  Row 1: tab_8AC5 (27 cells) with tens $11 (from 10), units $10 + n%10, suffix tab_9E23/9F23 in cells
    16-19; rank 1: cells 27-31 dots $0E, row 2 blank.  Rank 2-11: row 2 = 'BEHIND ' (tab_8AE0, 7 cells) + the 17-code
    name of the record ahead (route 1 record n-2 at $7C00 + 25 (n-2), byte & $7F) + blanks.  Read-only rule from
    docs/atari_disasm_8000_9fff.txt (85AF-85F8) and the standings name copy (85E8)."""
    if not on:
        return [142] * 64
    row1 = list(rom[0x8AC5:0x8AC5 + 27])
    row1[16] = 0x11 if n >= 10 else 0x00
    row1[17] = 0x10 | (n % 10)
    row1[18] = rom[0x9E23 + n]
    row1[19] = rom[0x9F23 + n]
    if n == 1:
        row1 += [0x0E] * 5
        row2 = [0] * 32
    else:
        row1 += [0] * 5
        a = 0x7C00 + 25 * (n - 2)
        row2 = list(rom[0x8AE0:0x8AE0 + 7]) + [b & 0x7F for b in rom[a:a + 17]] + [0] * 8
    return [c + 142 for c in row1 + row2]


def text_main(path):
    """Stage 6 step 4g: the status / place line in NT row 9 ($2120) after forced g_status / g_place (tools/
    nes_map_screen_trace.mjs text).  Byte-exact cells."""
    j = json.loads(path.read_text(encoding="utf-8"))
    rom = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()
    fails = 0
    for r in j["results"]:
        if r["mode"] == "status":
            want = text_expected(rom, "status", r["k"])
            got = r["row"]
            label = f"status {r['k']}"
        else:
            want = place_rows(rom, r["r"], True)
            got = r["r1"] + r["r2"]
            label = f"place {r['r']}"
        ok = got == want
        fails += 0 if ok else 1
        if r["mode"] == "status" or not ok or r["r"] in (1, 2, 10, 11):
            print(f"  {label:<10} {'PASS' if ok else 'FAIL'}  tiles {got[:8]}...{got[-4:]}" +
                  ("" if ok else f"  want {want}"))
    total = len(j["results"])
    print(f"text: {total - fails}/{total} rows byte-exact (status 0-13 on row 9, place 1-11 on rows 1-2)")
    return 0 if fails == 0 else 1


def place_main(path):
    """Stage 6 step 4g: the place rank (g_place) and the place line (row 9) after each forced leg end of the Mesen place
    scenario (tools/nes_map_screen_trace.mjs place), against tools/nes_flow_host.field_place_model on the RAM image the
    NES had: route 1, city_from = the forced city, ET = the ET written before the press (no tick), records = the default
    standings (ROM $7C00 pages, bytes 19-24)."""
    import nes_flow_host as H
    import nes_flow_model as FM
    j = json.loads(path.read_text(encoding="utf-8"))
    rom = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()
    fails = 0
    pick_fails = 0
    for c in j["cases"]:
        # the pick's status line (B92C rule on the picked leg's $A9 hazard and $A8 terrain): index, row 9 text
        pk = c["pick"]
        if pk["a9"] != 0:
            want_idx = pk["a9"]
        else:
            t = pk["a8"] >> 4
            want_idx = t + 3 if t >= 5 else 0
        pick_ok = (pk["status"] == want_idx) and (pk["row"] == 0) and (pk["row9"] == text_expected(rom, "status", want_idx))
        pick_fails += 0 if pick_ok else 1
        print(f"  pick {c['c']:2d}: A8 {pk['a8']:02X} A9 {pk['a9']:2d} -> status {want_idx:2d} (NES {pk['status']:2d})  "
              f"row 9 {'PASS' if pk['row9'] == text_expected(rom, 'status', want_idx) else 'FAIL'}  {'PASS' if pick_ok else 'FAIL'}")
        ram = bytearray(0x10000)
        ram[0x7519] = 1
        ram[0x3C] = c["city"]
        ram[0x36] = 0x0B
        ram[0x71:0x74] = bytes(c["et_before"])
        for r in range(1, 5):
            page = (0x7B + r) << 8
            for k in range(10):
                a = page + 25 * k
                ram[a + 19:a + 25] = rom[a + 19:a + 25]
        want = H.field_place_model(FM.Machine(ram, rom))
        want_rows = place_rows(rom, want, True)
        rows_ok = (c["r1"] + c["r2"] == want_rows) and (c["row9"] == text_expected(rom, "status", c["stat"]))
        ok = (c["g_place"] == want) and (c["g_row"] == 1) and rows_ok and (c["g_3D"] == c["city"])
        tick = "" if c["et_before"] == c["et_after"] else "  (ET changed across the press)"
        fails += 0 if ok else 1
        print(f"  leg end {c['c']:2d}: city {c['city']:2d} ET {c['et_set'][1]:02X}:{c['et_set'][2]:02X}  model rank {want:2d}  "
              f"NES g_place {c['g_place']:2d}  rows 1-2 {'PASS' if c['r1'] + c['r2'] == want_rows else 'FAIL'}  "
              f"row 9 {'PASS' if c['row9'] == text_expected(rom, 'status', c['stat']) else 'FAIL'}  "
              f"{'PASS' if ok else 'FAIL'}{tick}")
    print(f"pick status: {len(j['cases']) - pick_fails}/{len(j['cases'])} picks PASS (index rule + row 9)")
    print(f"place: {len(j['cases']) - fails}/{len(j['cases'])} leg ends PASS (rank + place rows 1-2 + row 9 status)")
    return 0 if fails == 0 and pick_fails == 0 else 1


def main(argv):
    if len(argv) > 1 and argv[1] == "place":
        return place_main(ROOT / "build" / "map_scratch" / "mesen_place.json")
    if len(argv) > 1 and argv[1] == "text":
        return text_main(ROOT / "build" / "map_scratch" / "mesen_text.json")
    if len(argv) > 1 and argv[1] == "mph":
        return mph_main(ROOT / "build" / "map_scratch" / "mesen_mph.json")
    path = Path(argv[1]) if len(argv) > 1 else ROOT / "build" / "map_scratch" / "mesen_map.json"
    j = json.loads(path.read_text(encoding="utf-8"))
    d = j["dumps"]
    chr0_src, chr1_src, cells, pal, tmpl, rom = ms.read_sources()
    text_tab = ms.read_text_tab()
    base_nt = ms.nt_image(cells, tmpl)
    rd_nt0 = ms.read_rd_nt0()
    fails = []

    def expect(name, got, want):
        bad = sum(1 for a, b in zip(got, want) if a != b) + abs(len(got) - len(want))
        print("%-46s %s (%d bytes, %d mismatches)" % (name, "PASS" if bad == 0 else "FAIL", len(want), bad))
        if bad:
            fails.append(name)

    st = {"pending_a": d["pending_a_state"], "pick": d["pick_state"], "pending_b": d["pending_b_state"]}
    for key in ("pending_a", "pick", "pending_b"):
        want = expected_nt(st[key], text_tab, rom, base_nt, bytes(d[key]["nt1"]))
        got = d[key]["nt"]
        # compare the picture/label/text cells as one: the NT image with dynamic text cells of the dumped state
        expect("%s NT0 == map image + text (ET $%02X$%02X$%02X, FROM %d, TO %d)" % (
            key, st[key]["g71"], st[key]["g72"], st[key]["g73"], st[key]["c3C"], st[key]["c3D"]), got, list(want))
    expect("pending CHR $0000 tiles 0-140 (picture + text)", d["pending_a"]["chr0"][:141 * 16], list(chr0_src))
    expect("pending CHR $1000 tile 0 (blank)", d["pending_a"]["chr1"][:16], [0] * 16)
    expect("pending CHR $1000 tiles 44-121", d["pending_a"]["chr1"][44 * 16:122 * 16], list(chr1_src[16:79 * 16]))
    drv = d["driving"]["nt"]
    keep = [i for i in range(1024) if not (384 <= i < 448)]
    expect("driving NT0 == rd_nt0 (restore), rows 12-13 excluded", [drv[i] for i in keep], [rd_nt0[i] for i in keep])
    expect("pending_b CHR $0000 tiles 0-140", d["pending_b"]["chr0"][:141 * 16], list(chr0_src))

    # destination marker (step 4e): OAM 60 = tab_94AD / tab_9516 geometry of city_to, hidden while driving
    mk = ms.build_all()
    for key in ("pending_a", "pick", "pending_b"):
        city = d[key + "_state"]["c3D"] if key + "_state" in d else None
        oam = d.get(key + "_oam")
        if city is None or oam is None:
            continue
        want = [mk["mk_oy"][city], 5, 2, mk["mk_ox"][city]]
        expect("marker OAM60 %s (city_to %d: Y %d X %d)" % (key, city, want[0], want[3]), oam, want)
    expect("marker OAM60 driving hidden (Y $F0)", [d["driving_oam"][0]], [0xF0])
    # palette RAM on the map (pending_b, PPU $3F00-$3F1F): the dashboard palettes BG1-BG3 must equal the kernel's line-177
    # writes (road_kernel.s: $3F05-$3F07 = 01 10 22, $3F09-$3F0B = 35 10 26, $3F0D-$3F0F = 10 28 28), and BG0 = the picture
    pal = d.get("pending_b_ppupal")
    if pal:
        want_dash = [0x01, 0x10, 0x22, 0x35, 0x10, 0x26, 0x10, 0x28, 0x28]
        got_dash = [pal[5], pal[6], pal[7], pal[9], pal[10], pal[11], pal[13], pal[14], pal[15]]
        expect("palette RAM BG1-BG3 == kernel dashboard palettes", got_dash, want_dash)
        expect("palette RAM BG0 == picture palette (universal, 1-3)", pal[0:4], [0x01, 0x20, 0x2D, 0x19])
    # attribute palettes of the dumped NT (quadrant bits), so the expected render uses the real attributes
    shots = []
    for key in ("pending_a", "pick", "pending_b"):
        nt = bytes(d[key]["nt"])
        attr_pal = [[0] * 32 for _ in range(30)]
        for r in range(30):
            for c in range(32):
                q = ((r % 4) // 2) * 2 + ((c % 4) // 2)
                attr_pal[r][c] = (nt[960 + (r // 4) * 8 + (c // 4)] >> (2 * q)) & 3
        msg, match = screen_check(key, j["shots"][key], nt,
                                  bytes(d[key]["chr0"]), bytes(d[key]["chr1"]), attr_pal, d.get(key + "_oam"))
        print(msg)
        shots.append(match)
        if match < 0.99:
            fails.append(key + " screenshot")
    if fails:
        print("FAIL:", ", ".join(fails))
        return 1
    print("PASS: VRAM byte-exact (text included) and the screenshots match the expected map render")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
