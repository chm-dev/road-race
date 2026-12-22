#!/usr/bin/env python3
"""Game Boy / Game Boy Color mockups for the non-gameplay screens (design previews).

NOT gameplay-accepted mockups (the driving-screen look is the accepted one, docs/GB_GAMEPLAY_MOCKUPS.md);
these are the GB layouts for the map, standings, name-entry and route-view screens, built from the
Atari/NES data at the accepted GB screen size 160x144:

  * text: the Atari OS font (AltirraOS XL $2000 glyphs) squeezed 2:1 horizontally (8x8 -> 4x8, nearest
    columns 1,3,5,7), the same technique as the accepted 2:1-squeezed dashboard; 40 columns x 8-px rows;
  * map screen: 4 text rows (ET/MPH, FROM, TO, status) + the Atari map picture (128x89 from
    shots/map_flash/pic_first_map.bin, shown 128x80 with nearest-row vertical scaling, 16-px margins) +
    the accepted 32-row squeezed dashboard from the day mockup;
  * standings / name entry / route view: the NES layout-B strings and default records
    (tools/nes_standings_gen.py, tools/nes_flow_model.py) reflowed to 40 squeezed columns, 18 rows.

    python -I tools/gb_screens_mockups.py      # writes shots/gb_screens/ (Pillow)

Layouts are documented in docs/GB_SCREENS_DESIGN.md.  Colours: GBC uses the accepted day palette
entries (plus map RGB555 colours quantised from the NES map mockup); DMG maps them through explicit
shade tables chosen for contrast.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nes_flow_model as fm  # noqa: E402
import nes_standings_gen as sg  # noqa: E402

OUT = ROOT / "shots" / "gb_screens"
OUT.mkdir(parents=True, exist_ok=True)
FONT_ROM = Path(r"F:\Emu\Atari800\roms\altirraos-xl.rom")
FONT = FONT_ROM.read_bytes()[0x2000:0x2400]

W, H = 160, 144
CHARS = sg.CHARS

# ---- colours: accepted day palette entries + map colours (RGB555 quantised) ----
BG = (0x00, 0x10, 0x60)        # dash/text palette dark blue
TEXT = (0x90, 0xA0, 0xF8)      # dash/text light blue
DIM = (0xA8, 0xA0, 0xA8)       # grey
YELLOW = (0xC8, 0xD0, 0x50)
RED = (0xF8, 0xA8, 0xB8)
GREEN = (0x00, 0x80, 0x60)
SKY = (0x48, 0x60, 0xD8)
WHITE = (0xC8, 0xC0, 0xD0)
MAP_SEA = (0x00, 0x28, 0x88)
MAP_LAND = (0x38, 0x88, 0x00)
MAP_LINE = (0x00, 0x18, 0x60)
MAP_X = (0xF8, 0xF8, 0xF8)
MAP_X2 = (0xF8, 0xC0, 0xE8)
MAP_ROAD = (0x50, 0x50, 0x50)

# DMG shades: 0 lightest .. 3 darkest (the accepted greens are applied at the end)
SH = [(155, 188, 15), (139, 172, 15), (48, 98, 48), (15, 56, 15)]
DMG = {
    BG: 3, TEXT: 0, DIM: 1, YELLOW: 0, RED: 0, GREEN: 2, SKY: 1, WHITE: 0,
    MAP_SEA: 2, MAP_LAND: 1, MAP_LINE: 3, MAP_X: 0, MAP_X2: 0, MAP_ROAD: 3,
}


def glyph(ch: str):
    i = CHARS.find(ch)
    if i < 0:
        i = CHARS.find("?")
    o = ord(CHARS[i])
    c = o - 0x20 if o < 0x60 else o
    rows = FONT[c * 8:c * 8 + 8]
    out = []
    for r in rows:
        b = 0
        for k, col in enumerate((1, 3, 5, 7)):     # nearest columns, leftmost = bit 7
            if r & (0x80 >> col):
                b |= 0x80 >> k
        out.append(b)
    return out


GLYPHS = {ch: glyph(ch) for ch in CHARS}


class Screen:
    def __init__(self):
        self.im = Image.new("RGB", (W, H), BG)
        self.px = self.im.load()

    def text(self, row: int, col: int, s: str, colour=TEXT, inverse=False, bg=None) -> None:
        """4x8 squeezed glyphs at 4-px cells, row = 0..17, col = 0..39."""
        for i, ch in enumerate(s):
            pat = GLYPHS.get(ch, GLYPHS["?"])
            for y in range(8):
                bits = pat[y]
                for x in range(4):
                    on = bool(bits & (0x80 >> x))
                    if inverse:
                        on = not on
                    c = colour if on else (bg if bg is not None else BG)
                    if c is not None:
                        self.px[col * 4 + i * 4 + x, row * 8 + y] = c

    def text_centred(self, row: int, s: str, colour=TEXT, inverse=False) -> None:
        self.text(row, max(0, (40 - len(s)) // 2), s, colour, inverse)

    def fill(self, x0, y0, x1, y1, colour):
        for y in range(y0, y1):
            for x in range(x0, x1):
                self.px[x, y] = colour

    def to_dmg(self) -> Image.Image:
        out = Image.new("RGB", (W, H))
        p = out.load()
        q = self.im.load()
        for y in range(H):
            for x in range(W):
                p[x, y] = SH[DMG.get(q[x, y], 2)]
        return out


def dmg_image(im: Image.Image) -> Image.Image:
    out = Image.new("RGB", im.size)
    p, q = out.load(), im.load()
    for y in range(im.size[1]):
        for x in range(im.size[0]):
            p[x, y] = SH[DMG.get(q[x, y], 2)]
    return out


# ---- default standings records (NES layout-B data) ----
def bcd2(v: int) -> int:
    return (v >> 4) * 10 + (v & 0x0F)


def records(route: int = 1):
    recs = sg.records(fm.load_image())[route - 1]
    out = []
    for r in recs:
        name = "".join(CHARS[c] for c in r[:17]).rstrip()
        figb, etb = r[17:20], r[20:23]
        if route == 4:
            fig = str(bcd2(figb[1]) * 100 + bcd2(figb[2]))
        else:
            fig = str(figb[1] * 100 + bcd2(figb[2]))
        et = f"{bcd2(etb[0]) * 100 + bcd2(etb[1]):03d}:{bcd2(etb[2]):02d}"
        out.append((name, fig, et))
    return out


ROUTE_NAMES = {
    1: "LOS ANGELES TO NEW YORK", 2: "SEATTLE TO MIAMI", 3: "SAN FRANCISCO TO WASHINGTON", 4: "U.S. TOUR",
}


def entry_line(rank: int, name: str, fig: str, et: str) -> str:
    return f"{rank:2d} {name:<17s} {fig:>4s} {et:>6s}"


def header_line(route: int) -> str:
    hdr = " " * 3 + "NAME" + " " * 13 + ("MPH" if route != 4 else "MILES").rjust(4) + " " + "TIME".rjust(6)
    return hdr


def standings_screen(route=1, player_rank=3, player=("MIKE", "136", "020:30"), mode="list"):
    s = Screen()
    recs = records(route)
    # compose the player's row into the default records (replace that rank)
    rows = []
    for i in range(10):
        name, fig, et = recs[i]
        if i + 1 == player_rank:
            name, fig, et = player
            rows.append((name, fig, et, True))
        else:
            rows.append((name, fig, et, False))
    title = "F I N A L   S T A N D I N G S"
    s.text_centred(0, title, WHITE)
    s.text_centred(1, "FIELD 0    YOUR TIME - 020:30", TEXT)
    s.text_centred(2, ROUTE_NAMES[route], SKY)
    s.text(3, 0, header_line(route), DIM)
    s.fill(0, 31, 160, 32, DIM)
    for i, (name, fig, et, mine) in enumerate(rows):
        r = 4 + i
        if mine:
            s.text(r, 0, entry_line(i + 1, name, fig, et), YELLOW)
        else:
            s.text(r, 0, entry_line(i + 1, name, fig, et), TEXT)
    if mode == "list":
        s.text_centred(14, "DATE  MM/DD", DIM)
        s.text_centred(15, "CONGRATULATIONS!!", SKY)
        s.text_centred(16, "TYPE IN NAME AND DATE.", TEXT)
    elif mode == "entry":
        # name entry: row 14 date field, rows 15/16 picker hints, row 17 exit prompt
        s.text_centred(14, "DATE  MM/DD", DIM)
        s.text_centred(15, "UP/DOWN LETTER   A NEXT", TEXT)
        s.text_centred(16, "B DELETE      START DONE", TEXT)
        s.text_centred(17, "PRESS START TO EXIT", DIM)
        # cursor block on the player's name cell (rank row: col 3 + 4 + cell)
        mine_row = 4 + player_rank - 1
        # inverse the 4th character cell (MIKE, cursor on E)
        s.text(mine_row, 3 + 3, "E", BG, inverse=True, bg=YELLOW)
    elif mode == "route":
        s.text_centred(15, "DO YOU WANT TO RACE THIS ROUTE?", YELLOW)
        s.text_centred(16, "UP = YES     DOWN = NO", TEXT)
    return s


def map_screen(route=1, status="YOU ARE NOW IN 1ST PLACE", from_city="LOS ANGELES", to_city="ST. LOUIS",
               et="000:21", mph="302"):
    s = Screen()
    s.text(0, 0, f"ET {et}  MPH {mph}", TEXT)
    s.text(1, 0, f"FROM: {from_city}", TEXT)
    s.text(2, 0, f"TO:   {to_city}", TEXT)
    s.text_centred(3, status, YELLOW)
    # map picture 128x89 -> 128x80 nearest rows, at (16, 32)
    pic = (ROOT / "shots" / "map_flash" / "pic_first_map.bin").read_bytes()
    nes = Image.open(ROOT / "shots" / "map_scale2" / "B_2x1.png").convert("RGB")
    npx = nes.load()
    colmap = {(0, 42, 136): MAP_SEA, (56, 135, 0): MAP_LAND, (255, 254, 255): MAP_X,
              (254, 196, 234): MAP_X2, (79, 79, 79): MAP_ROAD}
    for py in range(80):
        sy = min(88, (py * 89) // 80)
        for px in range(128):
            idx = (pic[(sy * 128 + px) // 4] >> (6 - 2 * ((sy * 128 + px) & 3))) & 3
            c = npx[2 * px, 82 + sy]
            col = colmap.get(c)
            if col is None:
                # nearest known colour
                col = min(colmap, key=lambda k: sum((k[i] - c[i]) ** 2 for i in range(3)))
                col = colmap[col]
            if idx == 0:
                col = MAP_SEA
            elif idx == 3:
                col = MAP_LAND
            s.px[16 + px, 32 + py] = col
    # accepted day dashboard (GBC mockup) bottom 32 rows
    dash = Image.open(ROOT / "shots" / "gb_mockups" / "gb_gbc_driving_day.png").convert("RGB")
    s.im.paste(dash.crop((0, 112, 160, 144)), (0, 112))
    return s


def save(s: Screen, name: str, dmg: bool):
    im = s.to_dmg() if dmg else s.im
    tag = "dmg" if dmg else "gbc"
    im.save(OUT / f"{name}_{tag}.png")
    im.resize((W * 4, H * 4), Image.NEAREST).save(OUT / f"{name}_{tag}_4x.png")
    im.save(OUT / f"{name}_{tag}_raw.png")


def sheet(items, path, scale=2):
    cols = 2
    rows = (len(items) + cols - 1) // cols
    pad, label_h = 16, 16
    cw, ch = W * scale, H * scale
    out = Image.new("RGB", (cols * cw + (cols + 1) * pad, rows * (ch + label_h) + (rows + 1) * pad), (32, 32, 32))
    d = ImageDraw.Draw(out)
    for i, (label, im) in enumerate(items):
        cx = pad + (i % cols) * (cw + pad)
        cy = pad + (i // cols) * (ch + label_h + pad)
        d.text((cx, cy), label, fill=(230, 230, 230))
        out.paste(im.resize((cw, ch), Image.NEAREST), (cx, cy + label_h))
    out.save(path)


def main() -> int:
    report = {"screen": [W, H], "font": "Atari OS 8x8 squeezed 2:1 (cols 1,3,5,7) -> 4x8; 40 cols x 18 rows",
              "layout": {
                  "map": "rows 0-3 text; map picture 128x80 at (16,32); dashboard rows 112-143",
                  "standings": "rows 0-16 (title, field/time, route, header, 10 entries, date, messages); 18 rows max",
                  "entry": "rows 0-13 list, 14 date, 15-16 picker hints, 17 exit prompt",
                  "route": "rows 0-13 list, 15-16 race prompt"}}
    # map
    for dmg in (False, True):
        save(map_screen(), "gb_map", dmg)
    # standings / entry / route (route 1, player MIKE rank 3)
    for dmg in (False, True):
        save(standings_screen(1, 3, ("MIKE", "136", "020:30"), "list"), "gb_standings", dmg)
    save(standings_screen(1, 3, ("MIKE", "136", "020:30"), "entry"), "gb_standings_entry", False)
    save(standings_screen(1, 1, ("MIKE", "145", "019:18"), "entry"), "gb_standings_entry_rank1", False)
    save(standings_screen(1, 3, ("MIKE", "136", "020:30"), "route"), "gb_route", False)
    save(standings_screen(4, 1, ("MIKE", "2799", "026:39"), "list"), "gb_standings_tour", False)
    # sheet
    items = [("GBC map", Image.open(OUT / "gb_map_gbc.png")),
             ("DMG map", Image.open(OUT / "gb_map_dmg.png")),
             ("GBC standings", Image.open(OUT / "gb_standings_gbc.png")),
             ("DMG standings", Image.open(OUT / "gb_standings_dmg.png")),
             ("GBC name entry", Image.open(OUT / "gb_standings_entry_gbc.png")),
             ("GBC route view", Image.open(OUT / "gb_route_gbc.png"))]
    sheet(items, OUT / "gb_screens_sheet.png")
    (OUT / "gb_screens_report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}/ (map/standings/entry/route mockups, 4x copies, sheet)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
