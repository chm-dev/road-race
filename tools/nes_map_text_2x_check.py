#!/usr/bin/env python3
"""nes_map_text_2x_check.py - the map text (1:1, centred; docs/STAGE6_MAP_TEXT_CENTRED.md).  The file name is historic
(the 2x text of O7 / 2 x 1 is gone).

Reference: the expected pixels are drawn with the MOCKUP's own routine (tools/nes_map_mockups.py draw_text, OS font)
from the Atari strings, independently of the NES tile tables.  The NES side is the VRAM nametable of a Mesen trace,
rendered with the generator's $0000 table (which tools/nes_map_screen_2x1_check.py compares with CHR-RAM).

  host     (no emulator)  the generator's name / template tiles against every Atari RAM dump with a map text, and the
           expected band against shots/map_scale2/C_2x2_smalltext_legend.png (its rows at y 8, 24, 32, 40, 48; here
           the conditions row is one blank row lower, y 56)
  text     build/map_scratch/mesen_text.json    forced states: NT rows 0-9 and attributes
  place    build/map_scratch/mesen_place.json   11 real leg ends: rank against tools/nes_flow_host.field_place_model
  mph      build/map_scratch/mesen_mph.json     5 real leg ends: digits against tools/nes_flow_model.leg_end
  shot     shots/map_screen/text_mockup_state.png   lines 0-79 pixel for pixel, with the colours

Usage: python -I -B tools/nes_map_text_2x_check.py [host]      (default: host + every Mesen file; each needs cases)
Exit 1 on any mismatch, on a missing Mesen file, or on a check with 0 cases.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_map_tiles as M1          # noqa: E402
import nes_map_screen as S          # noqa: E402
import nes_map_screen_2x1 as G      # noqa: E402
import nes_flow_host as H           # noqa: E402
import nes_flow_model as FM         # noqa: E402

ROM = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()
SCRATCH = ROOT / "build" / "map_scratch"
DUMPS = ROOT / "build" / "state_trace_scratch"
MOCKUP = ROOT / "shots" / "map_scale2" / "C_2x2_smalltext_legend.png"
SHOT = ROOT / "shots" / "map_screen" / "text_mockup_state.png"
SEA, WHITE, GREEN, YELLOW = (0, 42, 136), (255, 254, 255), (56, 135, 0), (188, 190, 0)
FONT = S.FONT_ROM.read_bytes()[S.FONT_OFF:S.FONT_OFF + 512]


def mockup_draw_text():
    """draw_text of tools/nes_map_mockups.py, taken from its source (importing the module needs the whole O7 state)."""
    src = (ROOT / "tools" / "nes_map_mockups.py").read_text(encoding="utf-8")
    a = src.index("def draw_text(")
    b = src.index("# ------------------------------------------------------------------ tiles and budgets")
    env = {"np": np, "FONT": FONT, "must": lambda c, m: None if c else sys.exit("FAIL: " + m)}
    exec(src[a:b], env)
    return env["draw_text"]


DRAW = mockup_draw_text()


def code(ch):
    return ord(ch) - 32


def atari_status(k):
    """The Atari's 32 characters of status k (index 7 = blank), as text."""
    if k == 7:
        return " " * 32
    p = ROM[0x92AD + k] | (ROM[0x92BB + k] << 8)
    return "".join(chr(c + 32) for c in ROM[p:p + 32])


def status_codes(k):
    """The row the NES must show: the scroll padding (spaces, dots) trimmed from both ends, the rest centred."""
    s = atari_status(k).strip(" .")
    return [code(c) for c in (" " * ((32 - len(s)) // 2) + s).ljust(32)]


def rank_codes(rank):
    if not rank:
        return [0] * 27
    row = list(ROM[0x8AC5:0x8AC5 + 27])
    row[16] = 0x11 if rank >= 10 else 0
    row[17] = 0x10 | (rank % 10)
    row[18] = ROM[0x9E23 + rank]
    row[19] = ROM[0x9F23 + rank]
    return row


def atari_rows(st):
    """(ET, FROM, TO): 24 cells of (code, colour) - colour 1 = label (white), 3 = digits and names (green)."""
    def row(text, labels):
        return [(code(ch), 1 if i in labels else 3) for i, ch in enumerate(text)]
    et = row("  ET    :      MPH      ", {2, 3, 8, 15, 16, 17})
    fr = row("   FROM:                ", {3, 4, 5, 6, 7})
    to = row("    TO :                ", {4, 5, 7})
    d = [st["g71"] & 15, st["g72"] >> 4, st["g72"] & 15]
    for i, v in zip((5, 6, 7, 9, 10, 19, 20, 21), d + [st["g73"] >> 4, st["g73"] & 15] + list(st["mph"])):
        et[i] = (0x10 + v, 3)
    for r, city in ((fr, st["from"]), (to, st["to"])):
        if city < 27:
            for i, c in enumerate(S.read_city(ROM, city)):
                r[8 + i] = (c, 3)
    return et, fr, to


def expected(st):
    """Expected colour-index canvas of screen lines 0-79 (0 sea, 1 white, 3 green / yellow in the conditions row)."""
    canvas = np.zeros((80, 256), np.uint8)
    DRAW(canvas, [(c, 3) for c in rank_codes(st["rank"])], 16, 16)
    for y, r in zip((24, 32, 40), atari_rows(st)):
        DRAW(canvas, r, 32, y)
    DRAW(canvas, [(c, 3) for c in status_codes(st["k"])], 0, 56)      # y 48-55 blank (margin)
    return canvas


def rendered(nt, t0):
    """NT rows 0-9 through the $0000 table."""
    out = np.zeros((80, 256), np.uint8)
    for i, n in enumerate(nt[:320]):
        r, c = divmod(i, 32)
        out[8 * r:8 * r + 8, 8 * c:8 * c + 8] = np.frombuffer(M1.decode_tile(t0[n]), np.uint8).reshape(8, 8)
    return out


ATTR = [0] * 8 + [0xF0] * 8          # attribute row 0 = palette 0; row 1: rows 4-5 palette 0, rows 6-7 palette 3


class Count:
    def __init__(self, name):
        self.name, self.cases, self.bad = name, 0, 0

    def add(self, ok, note=""):
        self.cases += 1
        if not ok:
            self.bad += 1
            if self.bad <= 8:
                print("  FAIL %s: %s" % (self.name, note))

    def report(self):
        print("%s: %d cases, %d mismatches%s" % (self.name, self.cases, self.bad, "" if self.cases else "  (NO CASES)"))
        return self.cases > 0 and self.bad == 0


def host(info):
    # the Atari's own FROM / TO / ET rows in RAM (mode 6: bits 6-7 set = label)
    dumps = Count("host: rows of the Atari RAM dumps")
    fields = [S.read_city(ROM, c) for c in range(27)]
    stale = 0
    for p in sorted(DUMPS.glob("*_ram.bin")):
        ram = p.read_bytes()
        digits = [ram[0x900 + i] & 15 for i in (5, 6, 7, 9, 10, 19, 20, 21)]
        if ram[0x902] & 0x3F != code("E") or not ram[0x905] & 0x3F:
            continue
        st = {"g71": digits[0], "g72": digits[1] * 16 + digits[2], "g73": digits[3] * 16 + digits[4],
              "mph": digits[5:8], "from": ram[0x3C], "to": ram[0x3D]}
        # the name fields must be ROM names; some dumps poked $3C / $3D after the text was drawn: use the drawn city
        for key, base in (("from", 0x938), ("to", 0x950)):
            drawn = [ram[base + i] & 0x3F for i in range(13)]
            if st[key] >= 27 or fields[st[key]] != drawn:
                if drawn in fields:
                    st[key] = fields.index(drawn)
                    stale += 1
        want = atari_rows(st)
        ok, note = True, ""
        for name, base, row in zip(("ET", "FROM", "TO"), (0x900, 0x930, 0x948), want):
            got = [(ram[base + i] & 0x3F, 1 if ram[base + i] >> 6 else 3) for i in range(24)]
            # colour only matters where a glyph is drawn
            diff = [i for i in range(24) if got[i][0] != row[i][0] or (got[i][0] and got[i][1] != row[i][1])]
            if diff:
                ok, note = False, "%s %s cells %s" % (p.name, name, diff)
        dumps.add(ok, note)
    print("  (dump name fields drawn for a city other than $3C / $3D: %d)" % stale)
    # the same rows as NES tiles from the generator's tables
    tiles = Count("host: generator template / digit / name tiles")
    for c in range(27):
        st = {"g71": c % 10, "g72": 0x45, "g73": 0x59, "mph": [c % 10, 8, 7], "from": c, "to": (c + 13) % 27}
        et, fr, to = (bytearray(info["tx_tmpl"][i:i + 24]) for i in (0, 24, 48))
        for i, v in zip((5, 6, 7, 9, 10, 19, 20, 21), (c % 10, 4, 5, 5, 9, c % 10, 8, 7)):
            et[i] = info["dig"][v]
        for r, city in ((fr, st["from"]), (to, st["to"])):
            r[8:21] = bytes(info["tst"][x] for x in S.read_city(ROM, city))
        nt = np.zeros(320, int)
        for row, data in zip((3, 4, 5), (et, fr, to)):
            nt[32 * row + 4:32 * row + 28] = list(data)
        st.update(rank=0, k=7)
        tiles.add(bool((rendered(list(nt), info["t0"]) == expected(st)).all()), "city %d" % c)
    # the expected band against the mockup image (BEHIND row at y 16 there; rank at y 8, here at y 16)
    mock = Count("host: expected rows against the mockup image")
    im = np.asarray(Image.open(MOCKUP).convert("RGB")).astype(int)
    st = {"rank": 11, "k": 0, "from": 14, "to": 9, "g71": 0, "g72": 0, "g73": 0x21, "mph": [3, 8, 2]}
    exp = expected(st)
    for name, y_mock, y_nes in (("rank", 8, 16), ("ET", 24, 24), ("FROM", 32, 32), ("TO", 40, 40), ("conditions", 48, 56)):
        lut = np.array([SEA, WHITE, SEA, GREEN])
        diff = (lut[exp[y_nes:y_nes + 8]] != im[y_mock:y_mock + 8]).any(2)
        mock.add(not diff.any(), "%s: %d px" % (name, int(diff.sum())))
    # the generator's status table: every string trimmed and centred as above
    stat = Count("host: status strings (generator table, trimmed and centred)")
    for k in range(14):
        got = list(info["stat"][32 * k:32 * k + 32])
        s = atari_status(k).strip(" .")
        stat.add(got == status_codes(k) and len(s) <= 32, "status %d" % k)
        print('  status %2d: "%s" -> %2d chars at column %2d "%s"' % (k, atari_status(k), len(s), (32 - len(s)) // 2 if s else 0, s))
    return dumps.report() & tiles.report() & mock.report() & stat.report()


def check_text(info):
    data = json.loads((SCRATCH / "mesen_text.json").read_text(encoding="utf-8"))
    kinds = {}
    boot = data["boot"]
    for item in [boot] + data["results"]:
        c = kinds.setdefault(item["mode"], Count("text %s" % item["mode"]))
        got = rendered(item["nt"], info["t0"])
        want = expected(item)
        c.add(bool((got == want).all()) and item["attr"] == ATTR,
              "state %s: %d px differ, attr %s" % ({k: item[k] for k in ("k", "rank", "from", "to")},
                                                   int((got != want).sum()), item["attr"]))
    ok = True
    for c in kinds.values():
        ok &= c.report()
    n = sum(c.cases for c in kinds.values())
    print("text total: %d cases; boot rank %d (row blank), boot status %d" % (n, boot["rank"], boot["k"]))
    return ok and boot["rank"] == 0 and n >= 60


def rows_tiles(info, codes, col):
    out = [0] * 32
    out[col:col + len(codes)] = [info["tst"][c] for c in codes]
    return out


def check_place(info):
    cases = json.loads((SCRATCH / "mesen_place.json").read_text(encoding="utf-8"))["cases"]
    picks, ends = Count("place: picks (conditions row; rank row unchanged)"), Count("place: leg ends (rank + rows)")
    prev_rank = 0
    ranks = []
    for c in cases:
        pk = c["pick"]
        want_idx = pk["a9"] if pk["a9"] else ((pk["a8"] >> 4) + 3 if (pk["a8"] >> 4) >= 5 else 0)
        picks.add(pk["status"] == want_idx and pk["condRow"] == rows_tiles(info, status_codes(want_idx), 0)
                  and pk["rank"] == prev_rank and pk["rankRow"] == rows_tiles(info, rank_codes(prev_rank), 2),
                  "pick %d: status %d/%d rank %d/%d" % (c["c"], pk["status"], want_idx, pk["rank"], prev_rank))
        ram = bytearray(0x10000)
        ram[0x7519] = 1
        ram[0x3C] = c["city"]
        ram[0x36] = 0x0B
        ram[0x71:0x74] = bytes(c["et_before"])
        for r in range(1, 5):
            for k in range(10):
                a = ((0x7B + r) << 8) + 25 * k
                ram[a + 19:a + 25] = ROM[a + 19:a + 25]
        want = H.field_place_model(FM.Machine(ram, ROM))
        ends.add(c["g_place"] == want and c["g_3D"] == c["city"]
                 and c["rankRow"] == rows_tiles(info, rank_codes(want), 2)
                 and c["condRow"] == rows_tiles(info, status_codes(c["g_status"]), 0),
                 "leg end %d: rank %d model %d" % (c["c"], c["g_place"], want))
        ranks.append(want)
        prev_rank = want
    print("place ranks reached: %s" % sorted(set(ranks)))
    ok = picks.report() & ends.report()
    return ok and len(cases) == 11 and sorted(set(ranks)) == list(range(1, 12))


def check_mph(info):
    cases = json.loads((SCRATCH / "mesen_mph.json").read_text(encoding="utf-8"))["cases"]
    m = Count("mph: leg ends (model digits, RAM, VRAM)")
    for c in cases:
        ram = bytearray(0x10000)
        ram[0x6E:0x71] = bytes(c["pre_miles"])
        ram[0x71:0x74] = bytes(c["et_before"])
        ram[0xF3:0xF5] = bytes(c["pre_leg"])
        res = FM.leg_end(FM.Machine(ram, ROM))
        want = [x & 0x0F for x in res["digits"]] if res["digits"] is not None else [0, 0, 0]
        m.add(c["g_mph"] == want and c["vram_cells_19_21"] == [info["dig"][d] for d in want],
              "case %d: want %s got %s %s" % (c["c"], want, c["g_mph"], c["vram_cells_19_21"]))
    return m.report() and len(cases) == 5


def check_shot():
    st = {"rank": 11, "k": 0, "from": 14, "to": 9, "g71": 0, "g72": 0, "g73": 0x21, "mph": [3, 8, 2]}
    exp = expected(st)
    lut = np.array([SEA, WHITE, SEA, GREEN])
    want = lut[exp]
    want[56:64][exp[56:64] == 3] = YELLOW
    im = np.asarray(Image.open(SHOT).convert("RGB")).astype(int)
    c = Count("shot: screen lines 0-79 against the expected pixels and colours")
    for y in range(80):
        diff = (im[y] != want[y]).any(1)
        c.add(not diff.any(), "line %d: %d px" % (y, int(diff.sum())))
    needle = int((im[176:208] == YELLOW).all(2).sum())
    print("shot: conditions-row yellow px %d (RGB %s); the same RGB in the dashboard band (needle, fuel bar): %d px"
          % (int((im[56:64] == YELLOW).all(2).sum()), YELLOW, needle))
    return c.report() and needle > 0


def main(argv):
    _, info = G.build_all()
    ok = host(info)
    if len(argv) < 2 or argv[1] != "host":
        for name, fn in (("mesen_text.json", check_text), ("mesen_place.json", check_place), ("mesen_mph.json", check_mph)):
            if not (SCRATCH / name).exists():
                print("FAIL: %s missing" % name)
                ok = False
                continue
            ok &= fn(info)
        ok &= check_shot()
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
