#!/usr/bin/env python3
"""Host mockups of the NES standings screen and letter picker (stage S6-2b, docs/STAGE6_RACE_END_DESIGN.md).

32 x 30 tile grid, Atari OS font at 1:1, whole-number upscale only.  One BG palette (3 text colours) for the table and
one for the colour-cycling title.  Default records from tests/data/atari_standings.json.  The shaded top and bottom
8 lines are what an NTSC TV usually crops.  Writes only to shots/standings_mock/.

Usage: python -I -B tools/nes_standings_mockups.py
"""
import json
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "shots" / "standings_mock"
FONT = Path(r"F:\Emu\Atari800\roms\altirraos-xl.rom").read_bytes()[0x2000:0x2400]
ROUTES = json.loads((ROOT / "tests" / "data" / "atari_standings.json").read_text())["routes"]

BG, WHITE, YELLOW, LBLUE = (0, 42, 136), (255, 254, 255), (188, 190, 0), (100, 176, 255)
TITLE = (228, 148, 255)
COLS, ROWS, SCALE = 32, 30, 3
PLAYER_ROW = 2                      # mock player placed 3rd
PLAYER_ET = "020:30"


def glyph(ch):
    o = ord(ch)
    if 0x20 <= o < 0x60:
        code = o - 0x20
    elif 0x61 <= o <= 0x7A:
        code = o
    else:
        raise SystemExit("FAIL: no glyph for %r" % ch)
    return FONT[code * 8:code * 8 + 8]


class Screen:
    def __init__(self):
        self.im = Image.new("RGB", (COLS * 8, ROWS * 8), BG)
        self.px = self.im.load()
        self.tiles = set()

    def text(self, col, row, s, rgb=WHITE, inverse=False):
        if col < 0 or col + len(s) > COLS or not 0 <= row < ROWS:
            raise SystemExit("FAIL: %r does not fit at col %d row %d" % (s, col, row))
        for i, ch in enumerate(s):
            g = glyph(ch)
            self.tiles.add((ch, rgb, inverse))
            for y in range(8):
                for x in range(8):
                    lit = bool(g[y] >> (7 - x) & 1) != inverse
                    self.px[(col + i) * 8 + x, row * 8 + y] = rgb if lit else BG

    def centre(self, row, s, rgb=WHITE):
        self.text((COLS - len(s)) // 2, row, s, rgb)

    def rule(self, row, rgb=LBLUE):
        self.tiles.add(("-rule", rgb, False))
        for x in range(COLS * 8):
            self.px[x, row * 8 + 3] = rgb

    def finish(self):
        if len(self.tiles) > 256:
            raise SystemExit("FAIL: %d tiles" % len(self.tiles))
        big = self.im.resize((COLS * 8 * SCALE, ROWS * 8 * SCALE), Image.NEAREST).convert("RGBA")
        shade = Image.new("RGBA", big.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(shade)
        d.rectangle([0, 0, big.width, 8 * SCALE - 1], fill=(255, 0, 0, 70))
        d.rectangle([0, 232 * SCALE, big.width, big.height], fill=(255, 0, 0, 70))
        return Image.alpha_composite(big, shade).convert("RGB")


def table(route, with_player, name="", date="mm/dd"):
    """10 rows of (rank, name, date, figure, time, is_player); figure = MPH (routes 1-3) or MILES (Tour)."""
    recs = [dict(r) for r in ROUTES[route]["rows"]]
    if with_player:
        miles = recs[0]["miles"] if route != "4" else 10874
        recs.insert(PLAYER_ROW, {"name": name, "date": date, "miles": miles,
                                 "et": PLAYER_ET if route != "4" else "078:05", "player": True})
    out = []
    for i, r in enumerate(recs[:10]):
        h, m = (int(v) for v in r["et"].split(":"))
        fig = "%3d" % (r["miles"] * 100 // (h * 100 + m * 100 // 60)) if route != "4" else "%05d" % r["miles"]
        out.append((i + 1, r["name"], r["date"], fig, r["et"], r.get("player", False)))
    return out


def head(s, route, with_player):
    s.centre(1, "F I N A L   S T A N D I N G S", TITLE)
    your = (PLAYER_ET if route != "4" else "078:05") if with_player else ""
    s.text(1, 2, "FIELD 0    YOUR TIME - " + your)
    s.centre(3, "U.S. TOUR" if route == "4" else "LOS ANGELES TO NEW YORK", LBLUE)


PROMPT_ENTRY = ("CONGRATULATIONS!!", "TYPE IN NAME AND DATE.")
PROMPT_ROUTE = ("DO YOU WANT TO RACE THIS ROUTE?", "UP = YES     DOWN = NO")


def layout_a(route, with_player, name="", date="mm/dd", cursor=None):
    """Two lines per entry: keeps every column."""
    s = Screen()
    head(s, route, with_player)
    s.text(4, 4, "NAME", LBLUE)
    s.text(25, 4, "DATE", LBLUE)
    s.text(11, 5, "MILES" if route == "4" else "  MPH", LBLUE)
    s.text(25, 5, "TIME", LBLUE)
    for i, (rank, nm, dt, fig, et, me) in enumerate(table(route, with_player, name, date)):
        y, c = 6 + 2 * i, YELLOW if me else WHITE
        s.text(1, y, "%2d" % rank, c)
        s.text(4, y, nm, c)
        s.text(24, y, dt, c)
        s.text(11 if route == "4" else 13, y + 1, fig, c)
        s.text(23, y + 1, et, c)
        if me and cursor is not None:
            cursor_at(s, y, 4, 24, name, date, cursor)
    for k, line in enumerate(PROMPT_ENTRY if with_player else PROMPT_ROUTE):
        s.centre(26 + k, line)
    return s


def layout_b(route, with_player, name="", date="mm/dd", cursor=None, prompt=True):
    """One line per entry, no date column once the entry is typed (boxed like the Atari)."""
    s = Screen()
    head(s, route, with_player)
    tour = route == "4"
    s.rule(5)
    s.text(3, 6, "NAME", LBLUE)
    s.text(20 if tour else 21, 6, "MILES" if tour else "MPH", LBLUE)
    s.text(26 if tour else 25, 6, "TIME", LBLUE)
    s.rule(7)
    for i, (rank, nm, dt, fig, et, me) in enumerate(table(route, with_player, name, date)):
        y, c = 8 + i + (1 if i else 0), YELLOW if me else WHITE
        s.text(0, y, "%2d" % rank, c)
        s.text(3, y, nm, c)
        s.text(20 if tour else 21, y, fig, LBLUE if tour and not me else c)
        s.text(26 if tour else 25, y, et, c)
    s.rule(9)
    s.rule(19)
    if with_player:
        # the date is typed on its own line, since the table has no date column
        s.text(10, 20, "DATE", LBLUE)
        s.text(16, 20, date, YELLOW)
        if cursor is not None:
            cursor_at(s, None, 3, 16, name, date, cursor, name_row=8 + PLAYER_ROW + 1, date_row=20)
    if prompt:
        for k, line in enumerate(PROMPT_ENTRY if with_player else PROMPT_ROUTE):
            s.centre(22 + k, line)
    return s


def cursor_at(s, y, name_col, date_col, name, date, cursor, name_row=None, date_row=None):
    """cursor 0-16 = name cell, 17-20 = date digit; drawn as an inverse cell (blinks in the game)."""
    name_row = y if name_row is None else name_row
    date_row = y if date_row is None else date_row
    if cursor < 17:
        s.text(name_col + cursor, name_row, name[cursor] if cursor < len(name) else " ", YELLOW, inverse=True)
    else:
        k = (0, 1, 3, 4)[cursor - 17]
        s.text(date_col + k, date_row, date[k], YELLOW, inverse=True)


def pair(left, right, la, lb, path):
    a, b = left.finish(), right.finish()
    gap, top = 24, 28
    im = Image.new("RGB", (a.width + gap + b.width, a.height + top), (40, 40, 40))
    im.paste(a, (0, top))
    im.paste(b, (a.width + gap, top))
    d = ImageDraw.Draw(im)
    d.text((8, 6), la, fill=(255, 255, 255), font_size=16)
    d.text((a.width + gap + 8, 6), lb, fill=(255, 255, 255), font_size=16)
    im.save(path)
    print(path)


def hint_inplace(s):
    s.centre(25, "UP/DOWN LETTER   A NEXT", LBLUE)
    s.centre(26, "B DELETE      START DONE", LBLUE)


GRID = ("ABCDEFGHIJKLM", "NOPQRSTUVWXYZ", "0123456789.,-", "/;+*=<> ")


def picker_grid(name, sel):
    s = layout_b("1", True, name, cursor=len(name), prompt=False)
    for r, line in enumerate(GRID):
        for c, ch in enumerate(line):
            s.text(4 + 2 * c, 22 + r, ch, YELLOW if ch == sel else WHITE, inverse=ch == sel)
    s.text(20, 25, "DEL END", WHITE)
    s.centre(27, "D-PAD MOVE  A PICK  B DELETE", LBLUE)
    return s


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pair(layout_a("1", True, "MIKE", cursor=4), layout_b("1", True, "MIKE", cursor=4),
         "A: two lines per entry (all columns)", "B: one line (date typed below, not listed)",
         OUT / "1_layout_route.png")
    pair(layout_a("4", False), layout_b("4", False),
         "A: U.S. Tour, route-choice prompt", "B: U.S. Tour (32 columns, no side margin)",
         OUT / "2_layout_tour.png")

    inplace = layout_b("1", True, "MIKE", cursor=4, prompt=False)
    inplace.text(7, 11, "E", YELLOW, inverse=True)      # the cell now showing the letter being chosen
    hint_inplace(inplace)
    pair(inplace, picker_grid("MIKE", "S"),
         "P1: spin the letter in place", "P2: letter grid (needs layout B)",
         OUT / "3_picker.png")


if __name__ == "__main__":
    main()
