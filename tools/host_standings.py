#!/usr/bin/env python3
"""Stage 6 S5-S7 host check (no emulator): the BUILT ROM's standings code in a host 6502 with a small PPU.

  data      gen/standings_data.s equals what the Atari image gives (tools/nes_standings_gen.py check)
  screen    st_upload (bank 6): the VRAM it writes, rendered through the palette shadow, equals pixel for pixel the
            user-approved mockup code (tools/nes_standings_mockups.py layout_b) fed with the case's data: routes 1-4,
            route view, every player row, not in the table, disqualified
  colours   st_colours: title = map_cross_tab[frame_ctr >> 1], prompt colours swapped on frame_ctr bit 4
  entry     stctl.s (bank 5) against a model of the picker rules over random button sequences, with st_write's
            transfer lists applied to the VRAM: name / date / cursor cells and the prompt change
  screens   SELECT release / arm, route view (Up, Down, B), release-then-press, held buttons never act

Usage: python -I -B tools/host_standings.py [--seq 300] [--rom roms/road_race.nes]
"""
import argparse
import json
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from host_speed import NesCpu, noi                   # noqa: E402
import nes_standings_mockups as M                    # noqa: E402
import nes_standings_gen as G                        # noqa: E402

SENT = 0x07F0
A, B, SEL, START, UP, DOWN, LEFT, RIGHT = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01
STD = json.loads((ROOT / "tests" / "data" / "atari_standings.json").read_text())["routes"]
NAMES = ("LOS ANGELES TO NEW YORK", "SEATTLE TO MIAMI", "SAN FRANCISCO TO WASHINGTON", "U.S. TOUR")
CHARS = G.CHARS
fails = []
counts = {}


def check(group, ok, note=""):
    c = counts.setdefault(group, [0, 0])
    c[0] += 1
    if not ok:
        c[1] += 1
        if c[1] <= 6:
            fails.append("%s: %s" % (group, note))


class Cpu(NesCpu):
    def __init__(self, mem, ppu):
        super().__init__(mem)
        self.ppu = ppu

    def wr(self, a, v):
        if a == 0x2006:
            self.ppu.addr_write(v)
        elif a == 0x2007:
            self.ppu.data_write(v)
        elif 0x2000 <= a < 0x4000:
            raise RuntimeError("unexpected PPU register write $%04X" % a)
        else:
            self.m[a] = v & 0xFF


class Ppu:
    def __init__(self):
        self.v = bytearray([0xEE]) * 0x4000
        self.a, self.hi, self.writes = 0, None, []

    def addr_write(self, v):
        if self.hi is None:
            self.hi = v
        else:
            self.a, self.hi = (self.hi << 8 | v) & 0x3FFF, None

    def data_write(self, v):
        self.v[self.a] = v & 0xFF
        self.writes.append(self.a)
        self.a = (self.a + 1) & 0x3FFF


class Nes:
    def __init__(self, rom_path):
        rom = rom_path.read_bytes()
        nb = rom[4]
        prg = rom[16:16 + nb * 0x4000]
        self.bank = {b: prg[b * 0x4000:(b + 1) * 0x4000] for b in (5, 6)}
        self.sym = {k: v & 0xFFFF for k, v in noi(rom_path.with_suffix(".noi")).items()}
        self.mem = bytearray(0x10000)
        self.mem[0xC000:] = prg[(nb - 1) * 0x4000:]
        # START on the final standings prompt soft-resets: the code jumps to the reset vector.  The harness
        # treats that vector as a stop address (the crt0 reset sequence itself is not emulated here).
        self.reset_pc = self.mem[0xFFFC] | self.mem[0xFFFD] << 8
        self.ppu = Ppu()

    def a(self, name):
        return self.sym[name]

    def s(self, name, i=0):
        return self.mem[self.sym[name] + i]

    def w(self, name, v, i=0):
        self.mem[self.sym[name] + i] = v & 0xFF

    def call(self, bank, entry, a=0):
        self.mem[0x8000:0xC000] = self.bank[bank]
        cpu = Cpu(self.mem, self.ppu)
        cpu.sp, cpu.a = 0xFD, a
        r = SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        cpu.run(self.sym[entry], {SENT, self.reset_pc}, limit=2000000)
        return cpu


def pal_rgb(n, row):
    c = {0x01: M.BG, 0x30: M.WHITE, 0x28: M.YELLOW, 0x21: M.LBLUE}.get(n)
    if row == 1 and n == n_title[0]:
        return M.TITLE
    return c if c else (n, n, n)


n_title = [None]


def render(nes):
    """256 x 240 pixels of NT0 + $0000 + the palette shadow, in the mockup's RGB names."""
    v = nes.ppu.v
    pal = [nes.s("__crt0_paletteShadow", i) for i in range(13)]
    n_title[0] = pal[7]
    out = []
    for y in range(240):
        row, line = y >> 3, []
        for col in range(32):
            t = v[0x2000 + row * 32 + col]
            at = v[0x23C0 + (row >> 2) * 8 + (col >> 2)]
            p = at >> (((row & 2) << 1) | (col & 2)) & 3
            lo, hi = v[t * 16 + (y & 7)], v[t * 16 + 8 + (y & 7)]
            for x in range(8):
                ci = (lo >> (7 - x) & 1) | (hi >> (7 - x) & 1) << 1
                n = pal[0] if ci == 0 else pal[p * 3 + ci]
                line.append(pal_rgb(n, row))
        out.append(line)
    return out


def bcd(v):
    return ((v // 10) << 4) | (v % 10)


def expected(case):
    """The mockup code with this case's data."""
    route, final, ae, status, name, date = (case[k] for k in ("route", "final", "ae", "status", "name", "date"))
    tour = route == 4
    player = final and ae < 10

    def table(*_a):
        recs = [dict(r) for r in STD[str(route)]["rows"]]
        if player:
            recs.insert(ae, {"name": name.rstrip(), "player": True, "miles": case["miles"], "et": case["et"],
                             "mph": case["mph"]})
        out = []
        for i, r in enumerate(recs[:10]):
            if tour:
                fig = "%05d" % r["miles"]
            elif r.get("player"):
                fig = "%03d" % r["mph"]
            else:
                fig = "%03d" % case["recmph"][i - (1 if player and i > ae else 0)]
            out.append((i + 1, r["name"], "", fig, r["et"], r.get("player", False)))
        return out

    def head(s, *_a):
        s.centre(1, "F I N A L   S T A N D I N G S", M.TITLE)
        if final and status == 5:
            s.text(0, 2, "FIELD 0 YOUR TIME - DISQUALIFIED")
        else:
            s.text(1, 2, "FIELD 0    YOUR TIME - " + (case["et"] if final else ""))
        s.centre(3, NAMES[route - 1], M.LBLUE)

    saved = M.table, M.head
    M.table, M.head = table, head
    try:
        s = M.layout_b(str(route), player, date=date, cursor=None, prompt=False)
    finally:
        M.table, M.head = saved
    if player and case["phase"] == 0:
        M.hint_inplace(s)
        s.centre(22, M.PROMPT_ENTRY[0])
        s.centre(23, M.PROMPT_ENTRY[1])
    elif final:
        s.centre(22, "PRESS START TO EXIT")
    else:
        s.centre(22, M.PROMPT_ROUTE[0])
        s.centre(23, M.PROMPT_ROUTE[1])
    if player and case.get("cursor") is not None:
        cell, ch, marked = case["cursor"]
        if cell < 17:
            col, row = 3 + cell, 8 + ae + (1 if ae else 0)
        else:
            col, row = 16 + (0, 1, 3, 4)[cell - 17], 20
        s.text(col, row, ch, M.YELLOW, inverse=marked)
    px = s.im.load()
    return [[px[x, y] for x in range(256)] for y in range(240)]


def diff(a, b):
    bad = [(x, y) for y in range(240) for x in range(256) if a[y][x] != b[y][x]]
    if not bad:
        return ""
    return "%d pixels differ, first at col %d row %d: got %s want %s" % (
        len(bad), bad[0][0] // 8, bad[0][1] // 8, a[bad[0][1]][bad[0][0]], b[bad[0][1]][bad[0][0]])


def set_case(nes, case):
    nes.w("g_screen", 1 if case["final"] else 2)
    nes.w("g_route", case["route"] if case["final"] else case["route"] % 4 + 1)
    nes.w("st_view", case["route"])
    nes.w("g_AE", case["ae"])
    nes.w("g_status", case["status"])
    nes.w("g_02", 0)
    h, m = (int(x) for x in case["et"].split(":"))
    nes.w("g_71", bcd(h // 100))
    nes.w("g_72", bcd(h % 100))
    nes.w("g_73", bcd(m))
    for i in range(3):
        nes.w("g_mph%d" % i, int(("%03d" % case["mph"])[i]))
    for name, v in zip(("g_6E", "g_6F", "g_70"), (case["miles"] // 10000, case["miles"] // 100 % 100,
                                                  case["miles"] % 100)):
        nes.w(name, bcd(v))


def make_case(route, final, ae=0, status=6, et="020:30", mph=97, miles=10874, name="", date="mm/dd", phase=0):
    return {"route": route, "final": final, "ae": ae, "status": status, "et": et, "mph": mph, "miles": miles,
            "name": name, "date": date, "phase": phase, "recmph": RECMPH[route - 1] if route != 4 else []}


RECMPH = []


def load_recmph():
    recs = G.records(G.fm.load_image())
    for rows in recs[:3]:
        RECMPH.append([(r[18] & 0x0F) * 100 + (r[19] >> 4) * 10 + (r[19] & 0x0F) for r in rows])


def check_screens(nes):
    cases = []
    for route in range(1, 5):
        cases.append(make_case(route, False, ae=11, status=1))
        for ae in range(10):
            cases.append(make_case(route, True, ae=ae))
        cases.append(make_case(route, True, ae=10, status=6, et="099:59"))
        cases.append(make_case(route, True, ae=10, status=5))
    for case in cases:
        nes.ppu = Ppu()
        set_case(nes, case)
        for i in range(21):
            nes.w("st_name", 0, i)
        for i, ch in enumerate("mmdd"):
            nes.w("st_name", CHARS.index(ch), 17 + i)
        nes.w("st_phase", 0 if case["ae"] < 10 else 3)
        case["phase"] = nes.s("st_phase")
        for i in range(0x200, 0x300):
            nes.mem[i] = 0
        nes.call(6, "st_upload")
        d = diff(render(nes), expected(case))
        check("screen", not d, "route %d final %d row %d status %d: %s" % (
            case["route"], case["final"], case["ae"], case["status"], d))
        w = nes.ppu.writes
        check("vram range", all(a < 0x1000 or 0x2000 <= a < 0x2400 for a in w) and len(w) >= 231 * 16 + 1024,
              "writes outside $0000-$0FFF / NT0")
        check("oam hidden", all(nes.mem[0x200 + 4 * i] == 0xF0 for i in range(64)), "a sprite is visible")
        check("flags", nes.s("_map_req") == 0 and nes.s("_tx_dirty") == 2 and nes.s("_shadow_PPUCTRL") == 0xA8,
              "map_req / tx_dirty / ctrl")


def check_colours(nes):
    nes.mem[0x8000:0xC000] = nes.bank[6]
    base = nes.a("map_cross_tab")
    for f in range(256):
        nes.w("g_02", f)
        nes.call(6, "st_colours")
        pal = [nes.s("__crt0_paletteShadow", i) for i in range(13)]
        hi = f & 0x10
        check("colours", pal[7] == nes.mem[base + (f >> 1)] and pal[5] == (0x30 if hi else 0x01) and
              pal[6] == (0x01 if hi else 0x30), "frame %d: %s" % (f, pal))


# ---- picker model (the rules of docs/STAGE6_RACE_END_BUILD.md, written independently of the asm)
NAME_SET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-"
DIGITS = "0123456789"


class Picker:
    def __init__(self):
        self.cells = [" "] * 17 + list("mmdd")
        self.cur, self.ch, self.spun, self.done = 0, " ", False, False

    def goto(self, i):
        self.cur, self.spun = i, False
        self.ch = " " if i < 17 else "0"
        self.done = i >= 21

    def press(self, k):
        if self.done:
            return
        cs = NAME_SET if self.cur < 17 else DIGITS
        if k in (UP, DOWN):
            self.ch = cs[(cs.index(self.ch) + (1 if k == UP else -1)) % len(cs)]
            self.spun = True
        elif k == A:
            self.cells[self.cur] = self.ch
            self.goto(self.cur + 1)
        elif k == B and self.cur:
            self.cells[self.cur] = " "
            self.cells[self.cur - 1] = " "
            self.goto(self.cur - 1)
        elif k == START:
            if self.spun:
                self.cells[self.cur] = self.ch
            self.goto(17 if self.cur < 17 else 21)


class Ctl:
    """Drives stctl.s frame by frame as map_frame does."""

    def __init__(self, nes):
        self.nes, self.prev = nes, 0

    def frame(self, pad, entry="st_screen_frame"):
        self.nes.w("_rd_pad_prev", self.prev)
        self.nes.w("_rd_pad", pad)
        self.prev = pad
        if pad & SEL:
            return None                              # map_frame does not run while SELECT is held
        return self.nes.call(5, entry)


def apply_list(nes):
    """The queued transfer list -> VRAM (as crt0.s ProcessDrawList).  Returns the byte count or 0."""
    if not nes.s("__vram_transfer_buffer_valid") & 0x80:
        return 0
    i, total = 0x100, 0
    while nes.mem[i]:
        n = 32 - (nes.mem[i] - 1) // 4
        assert (nes.mem[i] - 1) % 4 == 0 and nes.mem[i + 1] == 0
        addr = nes.mem[i + 2] << 8 | nes.mem[i + 3]
        nes.ppu.v[addr:addr + n] = nes.mem[i + 4:i + 4 + n]
        i += 4 + n
        total += n
    assert nes.s("__vram_transfer_buffer_pos_w") == i - 0x100 + 1, "pos_w"
    nes.w("__vram_transfer_buffer_valid", 0)
    nes.w("__vram_transfer_buffer_pos_w", 0)
    return total


def write_frame(nes):
    nes.w("g_2F", 0x80)
    nes.w("_ds_qh", 0)
    nes.w("_ds_qn", 0)
    nes.w("_sky_jobs", 0)
    nes.call(6, "st_write")
    return apply_list(nes)


def open_final(nes, ae, route, status=6):
    case = make_case(route, True, ae=ae, status=status)
    set_case(nes, case)
    nes.w("g_newgame", 0)
    nes.call(5, "st_open_final")
    nes.ppu = Ppu()
    nes.call(6, "st_upload")
    return case


def check_entry(nes, nseq, rng):
    for seq in range(nseq):
        route, ae = rng.randrange(1, 5), rng.randrange(10)
        case = open_final(nes, ae, route)
        ctl, m = Ctl(nes), Picker()
        ctl.frame(0)                                 # releases the lock
        weights = [A] * 8 + [UP] * 6 + [DOWN] * 4 + [B] * 3 + [START] * (1 if seq % 3 else 0) + [LEFT, RIGHT]
        frame = rng.randrange(256)
        for step in range(120):
            if m.done:
                break
            k = rng.choice(weights)
            ctl.frame(k)
            m.press(k)
            if rng.random() < 0.2:
                ctl.frame(k)                         # held: no second action
            ctl.frame(0)
            got = "".join(CHARS[nes.s("st_name", i)] for i in range(21))
            ok = nes.s("st_cur") == m.cur and got == "".join(m.cells) and (nes.s("st_phase") != 0) == m.done
            check("entry state", ok, "seq %d step %d key %02X: cur %d/%d '%s'/'%s'" % (
                seq, step, k, nes.s("st_cur"), m.cur, got, "".join(m.cells)))
            if not m.done:
                check("entry char", CHARS[nes.s("st_ch")] == m.ch, "seq %d step %d: %r/%r" % (
                    seq, step, CHARS[nes.s("st_ch")], m.ch))
            if not ok:
                break
            frame = (frame + rng.randrange(1, 12)) & 0xFF
            nes.w("g_02", frame)
            write_frame(nes)
            if seq < 40:
                case.update(name="".join(m.cells[:17]), date="".join(m.cells[17:19]) + "/" + "".join(m.cells[19:]))
                case["phase"] = 0
                case["cursor"] = None if m.done else (m.cur, m.ch, not frame & 8)
                nes.w("g_02", 0)
                nes.call(6, "st_colours")
                nes.w("g_02", frame)
                d = diff(render(nes), expected(case))
                check("entry picture", not d, "seq %d step %d: %s" % (seq, step, d))
        if not m.done:
            ctl.frame(START)
            m.press(START)
            ctl.frame(0)
            if not m.done:
                ctl.frame(START)
                m.press(START)
                ctl.frame(0)
        check("entry done", m.done and nes.s("st_phase") == 1, "seq %d phase %d" % (seq, nes.s("st_phase")))
        # the prompt change: nothing acts while the renderer draws it
        ctl.frame(A)
        ctl.frame(0)
        check("done wait", nes.s("g_newgame") == 0, "new game before the prompt was drawn")
        sizes = [write_frame(nes) for _ in range(4)]
        check("prompt writes", sizes == [22, 64, 64, 0] or sizes == [64, 64, 0, 0], "list sizes %s" % sizes)
        case.update(name="".join(m.cells[:17]), date="".join(m.cells[17:19]) + "/" + "".join(m.cells[19:]),
                    phase=3, cursor=None)
        if seq < 40:
            nes.w("g_02", 0)
            nes.call(6, "st_colours")
            d = diff(render(nes), expected(case))
            check("done picture", not d, "seq %d: %s" % (seq, d))
        # release, then press
        ctl.frame(A)
        ctl.frame(A)
        check("any key", nes.s("g_newgame") == 0 and nes.s("st_phase") == 3, "a held button started the new game")
        ctl.frame(0)
        check("any key", nes.s("g_newgame") == 0 and nes.s("st_phase") == 4, "release")
        # "PRESS START TO EXIT" (2026-12-11): after the release only START acts, and it soft-resets
        # (jmp [$FFFC], the attract demo) instead of setting g_newgame / st_lock like the old "any key"
        for pad in (A, B, UP, DOWN, LEFT, RIGHT):
            cpu = ctl.frame(pad)
            check("exit", cpu is not None and cpu.pc == SENT and nes.s("g_newgame") == 0 and nes.s("st_phase") == 4,
                  "button $%02X acted after the release" % pad)
        cpu = ctl.frame(START)
        check("exit", cpu is not None and cpu.pc == nes.reset_pc, "START did not jump to the reset vector")


def check_flow(nes):
    def reset(held=0, game_on=True):
        for n in ("st_lock", "st_arm", "g_screen", "g_newgame", "_map_req"):
            nes.w(n, 0)
        nes.w("g_route", 1)
        nes.w("g_5C", 0xFF if game_on else 0)
        c = Ctl(nes)
        c.prev = held
        return c

    def m(c, pad):                                   # a map frame: carry = no map input
        cpu = c.frame(pad, "st_map_input")
        return None if cpu is None else cpu.c

    # START down on the map and released: opens (the map input is START now, not SELECT; g_5C bit 7 = player game)
    c = reset()
    m(c, START)
    m(c, START)
    check("select", m(c, 0) == 1 and nes.s("g_screen") == 2 and nes.s("st_view") == 1 and nes.s("_map_req") == 1,
          "release does not open the view")
    # START already held when the map appears (leg-skip preamble, st_arm = 0): the first release does not open
    c = reset(held=START)
    check("select", m(c, 0) == 0 and nes.s("g_screen") == 0, "a START held from driving opened the view")
    m(c, 0)
    check("select", m(c, START) == 0 and nes.s("g_screen") == 0, "the press alone opened the view")
    check("select", m(c, 0) == 1 and nes.s("g_screen") == 2, "release after the press does not open")
    c = reset(game_on=False)
    m(c, START)
    m(c, START)
    check("select", m(c, 0) == 0 and nes.s("g_screen") == 0, "view opened after the game was over")
    # view: held buttons do nothing, Down cycles all four, B returns, Up starts the shown route
    c = reset()
    nes.w("g_screen", 2)
    nes.w("st_view", 1)
    nes.w("st_lock", 1)
    for pad in (B, B, DOWN, UP):
        c.frame(pad)
    check("view lock", nes.s("g_screen") == 2 and nes.s("g_newgame") == 0 and nes.s("st_view") == 1,
          "acted before all buttons were up")
    c.frame(0)
    seen = []
    for i in range(5):
        nes.w("_map_req", 0)
        btn = DOWN if i % 2 == 0 else START     # the view cycles on Down and, since the button changes, on START
        c.frame(btn)
        c.frame(btn)
        seen.append((nes.s("st_view"), nes.s("_map_req")))
        c.frame(0)
        c.frame(0)
    check("view down", seen == [(2, 1), (3, 1), (4, 1), (1, 1), (2, 1)] and nes.s("g_route") == 1, str(seen))
    c.frame(B)
    check("view B", nes.s("g_screen") == 0 and nes.s("g_route") == 1 and nes.s("g_newgame") == 0 and
          nes.s("st_lock") == 1 and nes.s("_map_req") == 1, "B")
    check("view B held", m(c, B) == 1 and nes.s("st_lock") == 1, "B held reaches the map")
    check("view B released", m(c, 0) == 1 and nes.s("st_lock") == 0 and m(c, 0) == 0, "lock not released")
    for route in range(1, 5):
        c = reset()
        nes.w("g_screen", 2)
        nes.w("st_view", route)
        c.frame(UP)
        check("view up", nes.s("g_newgame") == 1 and nes.s("g_route") == route and nes.s("st_lock") == 1,
              "route %d" % route)
    # not in the table / disqualified: straight to the wait; a held button first has to be released
    for status, ae in ((5, 10), (6, 10)):
        c = reset(held=A)
        case = open_final(nes, ae, 2, status)
        c.frame(A)
        c.frame(A)
        check("rank 10", nes.s("st_phase") == 3 and nes.s("g_newgame") == 0, "held A acted")
        check("rank 10", write_frame(nes) == 0, "wrote name cells without a row")
        c.frame(0)
        c.frame(0)
        check("rank 10", nes.s("st_phase") == 4 and nes.s("g_newgame") == 0, "not waiting for the press yet")
        for pad in (A, B, UP, DOWN, LEFT, RIGHT):
            cpu = c.frame(pad)
            check("rank 10", cpu is not None and cpu.pc == SENT and nes.s("g_newgame") == 0,
                  "button $%02X acted on the final screen" % pad)
        cpu = c.frame(START)
        check("rank 10", cpu is not None and cpu.pc == nes.reset_pc, "START did not jump to the reset vector")
    # the NMI gate: nothing queued while stripes or a skyline upload are pending
    open_final(nes, 3, 1)
    for sym, v in (("g_2F", 0), ("_sky_jobs", 1)):
        nes.w("g_2F", 0x80)
        nes.w("_ds_qh", 0)
        nes.w("_ds_qn", 0)
        nes.w("_sky_jobs", 0)
        nes.w(sym, v)
        nes.w("st_dirty", 1)
        nes.call(6, "st_write")
        check("gate", not nes.s("__vram_transfer_buffer_valid") & 0x80, sym)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default=str(ROOT / "roms" / "road_race.nes"))
    ap.add_argument("--seq", type=int, default=300)
    args = ap.parse_args()
    r = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools" / "nes_standings_gen.py"), "check"])
    check("data", r.returncode == 0, "standings_data.s is stale")
    load_recmph()
    nes = Nes(Path(args.rom))
    check_screens(nes)
    check_colours(nes)
    check_entry(nes, args.seq, random.Random(62))
    check_flow(nes)
    for group, (n, bad) in counts.items():
        print("%-16s %6d cases, %d bad" % (group, n, bad))
    for f in fails:
        print("  FAIL " + f)
    total = sum(b for _, b in counts.values())
    print("host_standings:", "PASS" if not total else "FAIL (%d)" % total)
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
