#!/usr/bin/env python3
"""GB/GBC flow/race/standings tables: raw Atari tables + the text data the renderer needs.

    python -I tools/gb_flow_tables_gen.py            # regenerate src/gb/game/tables_flow.c/.h
    python -I tools/gb_flow_tables_gen.py --check    # exit 1 if the files are stale

Source: assets/atari/extracted/road_race_entry_0000_bfff.bin (the Atari load image, $0000-$BFFF).
The raw arrays keep the Atari names gb_T<address> and are the same bytes the validated Python
model tools/nes_flow_model.py reads.  Derived arrays (cities, status/message texts, default
standings, the name-entry character set) are included so the renderer never has to decode the
Atari screen-code tables itself.  Do not edit the generated files.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin"
OUT_C = ROOT / "src" / "gb" / "game" / "tables_flow.c"
OUT_H = ROOT / "src" / "gb" / "game" / "tables_flow.h"

# (Atari address, length, C name, what)
TABLES = [
    (0x40A6, 0x100, "gb_T40A6", "minutes (BCD) -> hundredths of an hour (BCD); avg_mph divisor low byte"),
    (0x7458, 32, "gb_T7458", "place threshold hi (tab_8C21[route] + rank - 1)"),
    (0x7480, 32, "gb_T7480", "place threshold lo"),
    (0x8600, 200, "gb_T8600", "leg rows [city_from * 8 + dir]: bits 0-4 city_to, bits 5-7 hazard ($32)"),
    (0x86C8, 25, "gb_T86C8", "city_leg_row: city * 8 (the Atari $B3 row pointer low byte)"),
    (0x86E1, 16, "gb_T86E1", "leg distance hi ($3A); miles hi = >> 4, miles lo high nibble = << 4"),
    (0x87C8, 16, "gb_T87C8", "leg distance lo ($39); miles lo low nibble = >> 4"),
    (0x87D8, 16, "gb_T87D8", "leg allowance hours (BCD)"),
    (0x87E8, 16, "gb_T87E8", "leg allowance minutes (BCD)"),
    (0x8700, 200, "gb_T8700", "terrain rows [city_from * 8 + dir] ($A8; terrain = >> 4)"),
    (0x8AC5, 27, "gb_T8AC5", "place template 27 cells (' YOU ARE NOW IN 11TH PLACE ')"),
    (0x8AE0, 7, "gb_T8AE0", "place 'BEHIND ' 7 cells"),
    (0x8C21, 4, "gb_T8C21", "place threshold base per route"),
    (0x8C26, 26, "gb_flow_T8C26", "bcd_double_tab (Tour divisor)"),
    (0x8C3F, 1, "gb_T8C3F", "Tour record divisor ($50)"),
    (0x8CF0, 12, "gb_T8CF0", "disqualified record block copied to $786B"),
    (0x8CFC, 14, "gb_T8CFC", "driving message pointer lo (14 lines)"),
    (0x8D0A, 14, "gb_T8D0A", "driving message pointer hi"),
    (0x8D17, 4, "gb_T8D17", "route checkpoint pointer hi per route (1-3)"),
    (0x8D1A, 4, "gb_T8D1A", "route checkpoint pointer lo per route (1-3)"),
    (0x910E, 8, "gb_T910E", "map stick directions (Y = 7 down to 0)"),
    (0x91AD, 3, "gb_T91AD", "ET digit cell offsets"),
    (0x92AD, 14, "gb_T92AD", "status text pointer lo (14 entries; 7 points into RAM)"),
    (0x92BB, 14, "gb_T92BB", "status text pointer hi"),
    (0x9328, 5, "gb_T9328", "destination marker bytes"),
    (0x93FA, 28, "gb_T93FA", "city map-mark address hi (city 25/26 alias city 0)"),
    (0x9415, 28, "gb_T9415", "city map-mark address lo"),
    (0x94AD, 28, "gb_T94AD", "destination test (zero = no destination)"),
    (0x9516, 28, "gb_T9516", "destination marker pointer lo (hi $0E)"),
    (0x95AD, 28, "gb_T95AD", "city name pointer lo (hi $88)"),
    (0x96AD, 9, "gb_T96AD", "standings insert copy count per row"),
    (0x96B6, 10, "gb_T96B6", "standings record offset per row (25 * row)"),
    (0x96C0, 10, "gb_T96C0", "standings record ET offset per row (17 + 25 * row)"),
    (0x9904, 16, "gb_T9904", "digit screen codes (0-9)"),
    (0x9E23, 13, "gb_T9E23", "place rank suffix letters a (1-11)"),
    (0x9F23, 13, "gb_T9F23", "place rank suffix letters b (1-11)"),
    (0x1075, 5, "gb_T1075", "route start city [route]"),
    (0x107A, 5, "gb_T107A", "route end city [route]"),
    (0x90FE, 16, "gb_T90FE", "ground colour by hour $79 (sub_8000 $42)"),
    (0x1086, 3, "gb_T1086", "visited map mark pattern rows (third row bits 3-2 = 10)"),
    (0x1089, 3, "gb_T1089", "not-visited map mark pattern rows"),
    (0x1096, 3, "gb_T1096", "map mark keep mask rows"),
]

# Text constants of the standings screen (the NES tools/nes_standings_gen.py TEXTS + pause menu).
STAND_TEXTS = [
    ("title", "F I N A L   S T A N D I N G S"),
    ("field", "FIELD 0    YOUR TIME - "),
    ("fieldq", "FIELD 0 YOUR TIME - DISQUALIFIED"),
    ("name", "NAME"),
    ("mph", "MPH"),
    ("miles", "MILES"),
    ("time", "TIME"),
    ("date", "DATE"),
    ("con1", "CONGRATULATIONS!!"),
    ("con2", "TYPE IN NAME AND DATE."),
    ("any", "PRESS START TO EXIT"),
    ("race1", "DO YOU WANT TO RACE THIS ROUTE?"),
    ("race2", "UP = YES     DOWN = NO"),
    ("hint1", "UP/DOWN LETTER   A NEXT"),
    ("hint2", "B DELETE      START DONE"),
    ("pause", "PAUSE"),
    ("resume", "RESUME"),
    ("exit", "EXIT"),
    ("from", "FROM:"),
    ("to", "TO :"),
    ("et", "ET"),
    ("mphlabel", "MPH"),
]
ROUTE_NAMES = ("LOS ANGELES TO NEW YORK", "SEATTLE TO MIAMI", "SAN FRANCISCO TO WASHINGTON", "U.S. TOUR")
# NES glyph-code set (tools/nes_standings_gen.py CHARS): 0 space, 1-26 A-Z, 27-36 0-9, 37 '.', 38 '-',
# 39 ':', 40 '/', 41 '!', 42 '?', 43 '=', 44 'm', 45 'd'.  The picker's name set is 0-38, date digits 27-36.
NAME_CHARS = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:/!?=md"


def atari_ascii(code: int) -> str:
    c = code & 0x3F
    return chr(c + 0x20) if c else " "


def raw_text(b: bytes) -> str:
    return "".join(atari_ascii(c) for c in b)


def c_string(s: str) -> str:
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif 0x20 <= ord(ch) < 0x7F:
            out.append(ch)
        else:
            out.append("?")
    return '"' + "".join(out) + '"'


def c_array(name: str, data: bytes, per: int = 16, ctype: str = "uint8_t") -> list[str]:
    out = [f"const {ctype} {name}[{len(data)}] = {{"]
    for i in range(0, len(data), per):
        row = ", ".join(f"0x{b:02X}" for b in data[i:i + per])
        out.append(f"    {row},")
    out.append("};")
    return out


def c_string_array(name: str, texts: list[str], width: int) -> list[str]:
    out = [f"const char {name}[{len(texts)}][{width}] = {{"]
    for t in texts:
        assert len(t) < width
        out.append(f"    {c_string(t)},")
    out.append("};")
    return out


def build() -> tuple[str, str]:
    img = IMAGE.read_bytes()
    if len(img) != 0xC000:
        raise SystemExit(f"image is {len(img)} bytes, expected 49152")

    # ---- derived data ----------------------------------------------------------------
    status_raw = []
    for i in range(14):
        if i == 7:                       # the table entry points into RAM ($1000): never selected
            status_raw.append(bytes(32))
        else:
            ptr = img[0x92AD + i] | (img[0x92BB + i] << 8)
            status_raw.append(img[ptr:ptr + 32])
    status_ascii_raw = [raw_text(b) for b in status_raw]
    status_trim = []
    for b in status_raw:
        lo, hi = 0, len(b)
        while lo < hi and b[lo] in (0x00, 0x0E):
            lo += 1
        while hi > lo and b[hi - 1] in (0x00, 0x0E):
            hi -= 1
        status_trim.append(raw_text(b[lo:hi]))

    city_codes, city_texts, city_fields = [], [], []
    for c in range(27):
        ptr = img[0x95AD + c] | 0x8800
        pos = (img[ptr] >> 6) & 3
        field = bytearray(13)
        field[pos] = img[ptr] & 0x3F
        k = 1
        while True:
            b = img[ptr + k]
            field[pos + k] = b & 0x7F
            if b & 0x80:
                break
            k += 1
        city_codes.append(bytes(field))
        city_fields.append("".join(chr((x & 0x3F) + 0x20) if (x & 0x3F) else " " for x in field))
        city_texts.append(city_fields[-1].strip())

    messages = []
    for i in range(14):
        ptr = img[0x8CFC + i] | (img[0x8D0A + i] << 8)
        messages.append(raw_text(img[ptr:ptr + 16]))
    messages += [raw_text(img[0x8A0C:0x8A0C + 16]), raw_text(img[0x8A1B:0x8A1B + 16])]
    messages_trim = [m.strip() for m in messages]

    stand_default = b"".join(img[(0x7B + r) * 0x100:(0x7B + r) * 0x100 + 250] for r in range(1, 5))
    checkpoints = b""
    for r in range(1, 4):
        ptr = (img[0x8D17 + r] << 8) | img[0x8D1A + r]
        checkpoints += img[ptr:ptr + 52]
    rank_suffix = [""]
    for r in range(1, 12):
        rank_suffix.append(raw_text(bytes([img[0x9E23 + r]])) + raw_text(bytes([img[0x9F23 + r]])))
    place_tmpl = raw_text(img[0x8AC5:0x8AC5 + 27])

    # ---- C source -------------------------------------------------------------------
    c = [
        "/*",
        " * tables_flow.c - GENERATED by tools/gb_flow_tables_gen.py from",
        " * assets/atari/extracted/road_race_entry_0000_bfff.bin.  Do not edit.",
        " *",
        " * Raw Atari tables (names gb_T<address>) and the derived text data of the flow, map,",
        " * standings and name-entry screens (title/status/rank/city/message strings, name-entry",
        " * character set, default standings records).",
        " */",
        "#pragma bank 10",
        '#include "tables_flow.h"',
        "",
        "/* ---- raw Atari tables ---- */",
        "",
    ]
    h = [
        "/*",
        " * tables_flow.h - GENERATED by tools/gb_flow_tables_gen.py.  Do not edit.",
        " */",
        "#ifndef GB_TABLES_FLOW_H",
        "#define GB_TABLES_FLOW_H",
        "#include <stdint.h>",
        "",
        "/* ---- raw Atari tables (same bytes as the load image; tools/nes_flow_model.py reads",
        " * the same addresses) ---- */",
    ]
    for addr, length, name, what in TABLES:
        if addr + length > len(img):
            raise SystemExit(f"{name}: ${addr:04X}+{length} outside the image")
        h.append(f"/* {what} (Atari ${addr:04X}-${addr + length - 1:04X}, {length} B) */")
        h.append(f"extern const uint8_t {name}[{length}];")
        c.append(f"/* {what}: Atari ${addr:04X}-${addr + length - 1:04X}, {length} B */")
        c += c_array(name, img[addr:addr + length])
        c.append("")
    h += ["", "/* route checkpoint tables (52 bytes each: C0[25] + C1[25]), generated from $8D17/$8D1A */",
          "extern const uint8_t gb_Tcheckpoints[3][52];", ""]
    c += ["/* route checkpoint tables: routes 1-3, 52 B each (C0[25], C1[25]) */",
          "const uint8_t gb_Tcheckpoints[3][52] = {"]
    for r in range(3):
        row = ", ".join(f"0x{b:02X}" for b in checkpoints[r * 52:(r + 1) * 52])
        c.append(f"    {{ {row} }},")
    c += ["};", ""]

    # default standings
    h += ["/* ---- default standings records: 4 routes x 10 rows x 25 bytes (Atari pages $7C00-$7FFF)",
          " * index [route - 1][row * 25 + byte]; copied to g_stand_records at gb_flow_init() ---- */",
          "extern const uint8_t gb_flow_stand_default[4][250];", ""]
    c += ["/* default standings records: route 1-4 pages, 250 B each */",
          "const uint8_t gb_flow_stand_default[4][250] = {"]
    for r in range(4):
        row = ", ".join(f"0x{b:02X}" for b in stand_default[r * 250:(r + 1) * 250])
        c.append(f"    {{ {row} }},")
    c += ["};", ""]

    # city data
    h += ["/* ---- cities ----",
          " * gb_flow_city_codes: 27 x 13 Atari internal codes (25 cities + U.S. + TOUR; the same",
          " *   13-cell field city_text() builds).",
          " * gb_text_city: ASCII names with the padding trimmed (27 strings).",
          " * gb_flow_city_field: the 13-cell ASCII field for each city.",
          " * City order: 0 Seattle, 1 Billings, 2 Minneapolis, 3 Chicago, 4 Detroit, 5 Portland,",
          " * 6 San Francisco, 7 Salt Lake, 8 Denver, 9 St. Louis, 10 Cincinnati, 11 New York,",
          " * 12 Los Angeles, 13 Las Vegas, 14 Albuquerque, 15 Dallas, 16 Nashville, 17 Washington,",
          " * 18 Phoenix, 19 El Paso, 20 Houston, 21 New Orleans, 22 Atlanta, 23 Charlotte,",
          " * 24 Miami, 25 U.S., 26 TOUR. */",
          "extern const uint8_t gb_flow_city_codes[27][13];",
          "extern const char gb_text_city[27][14];",
          "extern const uint8_t gb_flow_city_field[27][13];", ""]
    c += ["/* 27 cities x 13 Atari internal codes */", "const uint8_t gb_flow_city_codes[27][13] = {"]
    for codes in city_codes:
        c.append("    { " + ", ".join(f"0x{b:02X}" for b in codes) + " },")
    c += ["};", ""]
    c += ["/* 27 city names, ASCII, padding trimmed */"]
    c += c_string_array("gb_text_city", city_texts, 14)
    c += ["", "/* 27 city name fields, exactly 13 ASCII cells each */", "const uint8_t gb_flow_city_field[27][13] = {"]
    for field in city_fields:
        c.append("    { " + ", ".join(f"0x{ord(ch):02X}" for ch in field) + " },")
    c += ["};", ""]

    # status strings
    h += ["/* ---- status line ($0980) texts ----",
          " * 0 NORMAL ROAD CONDITIONS AHEAD, 1 SELECT NEXT CITY, 2 SELECT CROSS COUNTRY ROUTE,",
          " * 3 SELECT STARTING TIME, 4 YOU ARE NOW IN 11TH PLACE (place template start), 5 DISQUALIFIED,",
          " * 6 RACE COMPLETED, 8 SNOW WARNING: ICY ROAD, 9 FOG WARNING, 10 ROAD CONDEMNED,",
          " * 11 RAIN ALERT: WET,SLIPPERY ROAD, 12 STEERING TEST AHEAD, 13 ROAD CONSTRUCTION.",
          " * Index 7 is never selected (its Atari table pointer is into RAM) and is blank here.",
          " * gb_flow_status_raw: the 32 Atari screen codes copied to $0980 (byte-exact state);",
          " * gb_text_status_raw: the same 32 cells as ASCII (padded), gb_text_status: trimmed. */",
          "extern const uint8_t gb_flow_status_raw[14][32];",
          "extern const char gb_text_status_raw[14][33];",
          "extern const char gb_text_status[14][33];", ""]
    c += ["/* 14 status lines, 32 Atari screen codes each (index 7 blank) */",
          "const uint8_t gb_flow_status_raw[14][32] = {"]
    for b in status_raw:
        c.append("    { " + ", ".join(f"0x{x:02X}" for x in b) + " },")
    c += ["};", ""]
    c += ["/* the same 14 status lines as 32 ASCII cells (padding kept) */"]
    c += c_string_array("gb_text_status_raw", status_ascii_raw, 33)
    c += ["", "/* the same 14 status lines, ASCII, padding spaces and dots trimmed */"]
    c += c_string_array("gb_text_status", status_trim, 33)
    c.append("")

    # messages
    h += ["/* ---- driving message line (16 chars each): the 14 Atari messages 0-13",
          " * (msg_select order), then the two attract lines 14 = \"START\" ENGINE, 15 = \"SELECT\" FIELD. */",
          "extern const char gb_text_msg[16][17];",
          "extern const char gb_text_msg_trim[16][17];", ""]
    c += ["/* 16 message lines, 16 chars (Atari screen codes as ASCII) */"]
    c += c_string_array("gb_text_msg", messages, 17)
    c += ["", "/* the same 16 lines, leading/trailing spaces trimmed */"]
    c += c_string_array("gb_text_msg_trim", messages_trim, 17)
    c.append("")

    # place / rank
    h += ["/* ---- place / rank text (status 4 an the NES two-row place line) ----",
          " * gb_text_place_tmpl: 27 cells ' YOU ARE NOW IN 11TH PLACE ' (rank digits at cells 16-17)",
          " * gb_text_rank_suffix: suffix for ranks 1-11 (index 0 empty): ST ND RD TH ...",
          " * gb_text_behind: 'BEHIND ' (7 cells) */",
          "extern const char gb_text_place_tmpl[28];",
          "extern const char gb_text_rank_suffix[12][3];",
          "extern const char gb_text_behind[8];", ""]
    c += [f"const char gb_text_place_tmpl[28] = {c_string(place_tmpl)};"]
    c += ["const char gb_text_rank_suffix[12][3] = {"]
    for s in rank_suffix:
        c.append(f"    {c_string(s)},")
    c += ["};", f"const char gb_text_behind[8] = {c_string('BEHIND ')};", ""]
    h += ["/* route names, index 0-3 = route 1-4 */", "extern const char gb_text_route[4][33];", ""]
    c += ["const char gb_text_route[4][33] = {"]
    for t in ROUTE_NAMES:
        c.append(f"    {c_string(t)},")
    c += ["};", ""]

    # standings text constants
    names = [k for k, _ in STAND_TEXTS]
    h += ["/* ---- standings / name-entry / prompt strings (ASCII, NUL terminated) ---- */"]
    for key, text in STAND_TEXTS:
        h.append(f"extern const char gb_text_{key}[{len(text) + 1}];")
    h.append("")
    for key, text in STAND_TEXTS:
        c.append(f"const char gb_text_{key}[{len(text) + 1}] = {c_string(text)};")
    c.append("")

    # name-entry character set
    h += ["/* ---- name-entry glyph set (NES stctl.s CHARS) ----",
          " * 0 space, 1-26 A-Z, 27-36 0-9, 37 '.', 38 '-', 39 ':', 40 '/', 41 '!', 42 '?', 43 '=',",
          " * 44 'm', 45 'd'.  Name cells accept 0-38 (GB_NAME_SET_N = 39), date cells 27-36; the",
          " * date placeholder cells hold 44,45 (mm/dd). */",
          f"extern const char gb_text_name_chars[{len(NAME_CHARS) + 1}];",
          "#define GB_NAME_SET_N 39",
          "#define GB_DATE_ZERO 27",
          "#define GB_NAME_CELLS 17",
          "#define GB_DATE_CELLS 4",
          "#define GB_NAME_GLYPH_M 44",
          "#define GB_NAME_GLYPH_D 45",
          "#define GB_NAME_GLYPH_SLASH 40",
          ""]
    c += [f"const char gb_text_name_chars[{len(NAME_CHARS) + 1}] = {c_string(NAME_CHARS)};", ""]

    h += ["#endif /* GB_TABLES_FLOW_H */", ""]
    return "\n".join(c), "\n".join(h)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    c, h = build()
    if args.check:
        ok = True
        for path, text in ((OUT_C, c), (OUT_H, h)):
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                print(f"STALE {path.relative_to(ROOT)}")
                ok = False
        print("tables_flow: up to date" if ok else "tables_flow: regenerate with tools/gb_flow_tables_gen.py")
        return 0 if ok else 1
    OUT_C.write_text(c, encoding="utf-8", newline="\n")
    OUT_H.write_text(h, encoding="utf-8", newline="\n")
    print(f"wrote {OUT_C.relative_to(ROOT)} ({len(c.splitlines())} lines), {OUT_H.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
