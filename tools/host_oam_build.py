#!/usr/bin/env python3
"""Stage 5 step 3 M2 host harness: run a BUILT-ROM routine (an OAM builder region, the bank-4 trampoline, a mask ...) in the
host 6502 interpreter (tools/atari_traffic_model.py Cpu) over the live Atari captures (tests/data/re_sprites_*.json.gz,
state = the zero page AFTER the logic = `zo`, loaded into the ROM's g_XX symbols and the Atari work area $78+ at its own
addresses), and enforce what a sprite build may do:

  * EVERY STORE is trapped.  Allowed: OAM entries given by --oam-allow (default 15-63; the dash slots 1-3, the car, the
    clip dummies 7-14 and sprite 0 are protected), the sprite palette shadow bytes (__crt0_paletteShadow + 16..24),
    the stack page, the symbols named by --allow NAME[:len] and the .noi symbols starting with --own PREFIX (the
    routine's own _ZP / _BSS temps: only GLOBAL labels are in the .noi, declare them with `::`), and the mapper
    (.identity: $C000-$C0FF, value == low byte of the address = no bus conflict).  Anything else (a stray zero-page byte
    like $A0:$A1, the Atari work area, other RAM, ROM) fails the run and names the pc and the address.
  * cycles (the routine incl. its rts, not the caller's jsr = +6) must be <= --max-cycles (window B build: ~3,900).
  * PRG banking is emulated: a mapper write maps that PRG bank at $8000; the run must end with bank 0 mapped and
    __current_bank = 0 when --entry is a trampoline (check printed), every bank visited is reported.
  * --ref tools/nes_oam_ref.py (track A reference, optional: skipped with a loud notice when the file is missing):
    the module must provide `build(zo: bytes, rec: dict) -> bytes | dict`, the expected OAM page (256 bytes) or
    {entry: 4 bytes}; the compared entries (all of the returned ones intersected with --oam-allow) must match the
    ROM exactly.  The reference's palette demands (__crt0_paletteShadow values) are NOT compared (2026-12-11:
    palette checks dropped - the NES palette mapping is playtested and inherently different from the Atari).

    python -I tools/host_oam_build.py [--rom roms/road_race.nes] [--entry _oam_traffic_call] [--max-cycles 3900]
           [--oam-allow 15-63] [--allow SYM[:len]]... [--own PREFIX]... [--ref tools/nes_oam_ref.py] [--limit N]
    python -I tools/host_oam_build.py --selftest        (trap / bound / bank checks on hand-assembled stubs)

Roadside (M2b, docs/STAGE5_M2B_FORMAT.md):
    --rs off      [default] the reference runs WITHOUT the roadside (no palette demand, OAM 31-36 not compared): only valid
                  for a ROM without the roadside code
    --rs demand   the reference's odd pass includes the roadside palette demand ($22)
    --rs build    demand + on every even frame --entry-place (default _rs_place_call: the placement port, run by the logic) and
                  --entry-rs (default _oam_roadside_call: the builder, window A); OAM 31-36 are compared after every call, and
                  g_2D, g_2E, _rs_dst after every even frame.  $2D, $2E,
                  rs_dst stay the ROM's own across records (initialised from the first record of each capture); the new-object
                  clear that _tr_roadside does in bank 0 is emulated (rs_dst = 0).  Needs --oam-allow 15-42 and
                  --allow g_2D --allow g_2E --allow _rs_dst
    --rs-dryrun   no ROM: runs two instances of the reference adapter over all captures in --rs build mode and checks they agree
                  (plumbing / reset / state test of this harness, prints the roadside statistics)
    --tables DIR  the generated tables the reference reads (default src/nes/gen)
    python -I tools/host_oam_build.py --rom-checks      (mask, dummies init and trampoline of the built ROM)
Exit 1 on any violation."""
from __future__ import annotations

import argparse
import importlib.util
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sprite_model as sm  # noqa: E402
from atari_traffic_model import Cpu  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SENT = 0x07F0                  # return address sentinel (mailbox page: never executed)
OAM = 0x0200


class Violation(Exception):
    pass


def noi(path: Path) -> dict[str, int]:
    out = {}
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) == 3 and p[0] == "DEF":
            out[p[1]] = int(p[2], 16)
    return out


def parse_entries(spec: str) -> set[int]:
    s: set[int] = set()
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        s.update(range(int(lo), int(hi or lo) + 1))
    return s


class Machine:
    """64 KiB image + PRG banks + trapped stores; one Cpu instance per call."""

    def __init__(self, prg: bytes, sym: dict[str, int]):
        self.sym = sym
        nb = len(prg) // 0x4000
        self.banks = [prg[i * 0x4000:(i + 1) * 0x4000] for i in range(nb)]
        self.mem = bytearray(0x10000)
        self.mem[0xC000:0x10000] = self.banks[nb - 1]
        self.map_bank(0)
        self.bank = 0
        self.visited: list[int] = [0]
        self.allowed: list[tuple[int, int, str]] = []        # (lo, hi_incl, why)
        self.oam_entries: set[int] = set()
        self.pc = 0
        self.stores = 0
        self.junked = False

    def map_bank(self, b: int) -> None:
        self.bank = b
        self.mem[0x8000:0xC000] = self.banks[b]

    def allow(self, lo: int, hi: int, why: str) -> None:
        self.allowed.append((lo, hi, why))

    def store(self, a: int, v: int) -> None:
        self.stores += 1
        a &= 0xFFFF
        if 0xC000 <= a < 0xC100:                                    # mapper through .identity
            if v & 0xFF != a & 0xFF:
                raise Violation(f"mapper write ${v:02X} to ${a:04X} at pc ${self.pc:04X}: value != address low byte (bus conflict)")
            if (v & 0x1F) >= len(self.banks) - 1:
                raise Violation(f"mapper write maps PRG bank {v & 0x1F} (> {len(self.banks) - 2}) at pc ${self.pc:04X}")
            self.map_bank(v & 0x1F)
            self.visited.append(v & 0x1F)
            return
        if 0x0100 <= a < 0x0200:
            self.mem[a] = v & 0xFF
            return
        if OAM <= a < OAM + 0x100:
            if (a - OAM) >> 2 not in self.oam_entries:
                raise Violation(f"store ${v:02X} to OAM entry {(a - OAM) >> 2} (${a:04X}) at pc ${self.pc:04X}: outside --oam-allow")
            self.mem[a] = v & 0xFF
            return
        for lo, hi, _ in self.allowed:
            if lo <= a <= hi:
                self.mem[a] = v & 0xFF
                return
        raise Violation(f"store ${v:02X} to ${a:04X} at pc ${self.pc:04X}: not an allowed address")

    def call(self, entry: int, max_cycles: int, limit: int = 400000) -> int:
        mach = self

        class C(Cpu):
            def rd(self, a):
                return mach.mem[a]

            def wr(self, a, v):
                mach.pc = self.pc
                mach.store(a, v)

        cpu = C(self.mem)
        cpu.sp = 0xFD
        r = SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        try:
            end = cpu.run(entry, {SENT}, limit=limit)
        except KeyError as e:
            raise Violation(f"unsupported opcode in the routine: {e}")
        except RuntimeError as e:
            raise Violation(f"did not return: {e}")
        if end != SENT:
            raise Violation(f"did not return within {limit} instructions (pc ${cpu.pc:04X}, {cpu.cycles} cycles)")
        if cpu.cycles > max_cycles:
            raise Violation(f"{cpu.cycles} cycles > bound {max_cycles}")
        return cpu.cycles


def load_state(m: Machine, zo: bytes, rng: random.Random) -> None:
    """Atari zero page -> ROM symbols g_XX (< $78) / own addresses ($78-$E5); OAM entries 0-63 = junk (the routine must
    overwrite what it owns; protected ones are checked unchanged).  The work area is loaded at its own addresses IN ADDITION
    to any g_XX symbol copy: routines read some bytes by address range (e.g. _rs_place's pair table `adc $007B,y`), while
    the port's own code uses the g_XX symbols - both must see the capture (the old `elif` skipped the own-address load for
    indices that have a g_XX symbol: g_C9/g_AD/g_A2/g_A3/g_A7/g_A8/g_A9 - and the roadside $2D check diverged)."""
    for k in range(0x100):
        name = f"g_{k:02X}"
        if name in m.sym:
            m.mem[m.sym[name]] = zo[k]
        if 0x78 <= k <= 0xE5:
            m.mem[k] = zo[k]
    if not m.junked:
        m.junked = True                                         # OAM junk once: stale bytes persist like in the game
        for i in range(0x100):
            m.mem[OAM + i] = rng.randrange(256)
    m.mem[m.sym.get("__current_bank", 0x01)] = 0
    m.bank = 0
    m.map_bank(0)
    m.visited = [0]


def load_state_keep(m: Machine, zo: bytes, rng: random.Random) -> None:
    load_state(m, zo, rng)


def zp_snapshot(m: Machine) -> bytes:
    return bytes(m.mem[0:0x100])


def make_machine(rom: Path, args) -> Machine:
    raw = rom.read_bytes()
    nb = raw[4]
    sym = noi(rom.with_suffix(".noi"))
    m = Machine(raw[16:16 + nb * 0x4000], sym)
    m.oam_entries = parse_entries(args.oam_allow)
    ps = sym.get("__crt0_paletteShadow")
    if ps is not None:
        for rng in args.pal.split(","):
            lo, _, hi = rng.partition("-")
            m.allow(ps + int(lo), ps + int(hi or lo), "sprite palette shadow")
    for a in args.allow:
        name, _, ln = a.partition(":")
        m.allow(sym[name], sym[name] + int(ln or 1) - 1, name)
    addrs = sorted(set(sym.values()))
    for pre in args.own:
        for n, ad in sym.items():
            if n.startswith(pre) and (ad < 0x100 or 0x300 <= ad < 0x600):
                nxt = next((x for x in addrs if x > ad), ad + 1)
                m.allow(ad, min(nxt, ad + 16) - 1, n)      # own symbol up to the next symbol (.ds n: multi-byte temps)
    return m


def load_ref(path: Path | None):
    if not path:
        return None
    if not path.exists():
        print(f"NOTE  --ref {path} does not exist yet: differential comparison SKIPPED")
        return None
    spec = importlib.util.spec_from_file_location("oam_ref", path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(mod)
    return mod


def ref_adapter(ref, a=None):
    """tools/nes_oam_ref.py (Builder / Tables / RsTables) -> build(zo, rec, parity) = (OAM shadow bytes, {shadow offset: value},
    {"rs_dst": the reference's RAM rs_dst}).  --rs off (default): roadside palette demand OFF, OAM 31-36 not built; demand:
    roadside demand in the odd pass; build: demand + placement port + roadside builder on even frames + palette patch on odd.
    build.reset() starts a new capture (fresh reference state)."""
    mode = getattr(a, "rs", "off") if a is not None else "off"
    if hasattr(ref, "build"):
        return ref.build
    tables = Path(getattr(a, "tables", None) or ROOT / "src" / "nes" / "gen")
    T = ref.Tables(tables)
    st = {}

    def reset(zo=None):
        b = ref.Builder(T)
        if mode == "build":
            b.rsT = ref.RsTables(Path(a.rs_tables) if a.rs_tables else tables / "spr_rs.s")
            if zo is not None:                                     # unknown history: the first record's $2D / $2E
                b.rs_x, b.rs_app = zo[0x2D], zo[0x2E]
        st.update(b=b, prev_even=None)

    def build(zo, r, parity):
        b = st["b"]
        zp = bytes(zo)
        ev = None
        if parity == "odd":
            res = b.odd_pass(zp, rs=("state" if mode != "off" else None))
        else:
            res = b.even_pass(zp)
            if mode == "build":
                ev = b.rs_place(zp, st["prev_even"], r["s9f"][0])
                b.roadside(zp)
                st["prev_even"] = zp
        return bytes(b.oam), (dict(res.pal) if parity == "odd" else {}), {"rs_dst": b.rs_dst, "rs_x": b.rs_x, "rs_app": b.rs_app,
                                                                          "event": ev}

    reset()
    build.reset = reset
    return build


def run_captures(m: Machine, a) -> int:
    entry = {"odd": m.sym[a.entry], "even": m.sym.get(a.entry_even, 0)}
    ref = load_ref(Path(a.ref) if a.ref else None)
    refb = ref_adapter(ref, a) if ref is not None and a.pass_ != "none" else None
    rs_build = getattr(a, "rs", "off") == "build"
    if rs_build:
        if refb is None:
            print("FAIL  --rs build needs --ref and --pass both")
            return 1
        for need in (a.rs_dst_sym, a.entry_rs, a.entry_place, "g_2D", "g_2E", "g_9F58"):
            if need not in m.sym:
                print(f"FAIL  --rs build needs the ROM symbol {need} (not in the .noi: declare it with `::` / .globl)")
                return 1
        entry["rs"] = m.sym[a.entry_rs]
        entry["place"] = m.sym[a.entry_place]
    rng = random.Random(a.seed)
    if "_spr_cloud_pal" in m.sym:
        m.mem[m.sym["_spr_cloud_pal"]] = 1                     # the reference's start value (before any odd pass)
    n = 0
    maxc = {"odd": 0, "even": 0}
    cnt = {"odd": 0, "even": 0}
    allc = {"odd": [], "even": []}
    bad: list[str] = []
    compared = 0
    per_record: list = []                                          # --cycles-out: [capture, record index, call label, cycles]
    rs_state = [m.sym[x] for x in ("g_2D", "g_2E", a.rs_dst_sym)] if rs_build else []
    st_6b: dict = {}                                               # $6B of the previous even frame, per capture
    for path in sm.captures([]):
        if refb is not None and hasattr(refb, "reset"):
            refb.reset()
        first = True                                               # a capture starts at an unknown time: roadside state = empty
        for r in sm.records(sm.load(path)):
            zo = r["zo"]
            if zo[0x5D]:
                continue
            parity = "odd" if zo[0x2F] & 0x80 else "even"
            if a.pass_ in ("odd", "even") and parity != a.pass_:
                continue
            if a.pass_ == "none":
                parity = "odd"
            keep = [m.mem[x] for x in rs_state]
            load_state_keep(m, zo, rng)
            if rs_build:
                m.mem[m.sym["g_9F58"]] = r["s9f"][0]
                if first:
                    refb.reset(zo)
                    for e in range(31, 37):
                        m.mem[OAM + 4 * e] = 0xF0
                    keep = [zo[0x2D], zo[0x2E], 0]
                for x, v in zip(rs_state, keep):                   # $2D $2E rs_dst belong to the ROM, not to the capture
                    m.mem[x] = v
            first = False
            before = bytes(m.mem[OAM:OAM + 0x100])
            calls = []                                             # (label, entry, bound): clouds first (window A), then the odd build
            if a.pass_ == "none":
                calls = [("odd", entry["odd"], a.max_cycles)]
            else:
                if entry["even"]:
                    calls.append(("even", entry["even"], a.max_cycles_even))
                if parity == "odd":
                    calls.append(("odd", entry["odd"], a.max_cycles))
            if rs_build and parity == "even":                     # game order: placement (logic), then window A
                calls.insert(0, ("place", entry["place"], a.max_cycles_place))
                calls.append(("rs", entry["rs"], a.max_cycles_rs))
            want = None
            if refb is not None:                                   # the reference first: its rs_dst is the ROM port's output
                want, _, wx = (list(refb(bytes(zo), r, parity)) + [{}])[:3]   # the reference's palette demands are not compared (2026-12-11: palette checks dropped, playtested)
                if rs_build and wx.get("event") in ("new", "place", "hide", "keep") and parity == "even":
                    prev6b = st_6b.get(path.name)
                    if prev6b is not None and ((prev6b - zo[0x6B]) & 255) == 2:
                        m.mem[m.sym[a.rs_dst_sym]] = 0             # $B29E ran in _tr_roadside (bank 0, not called here)
                    st_6b[path.name] = zo[0x6B]
            c = 0
            try:
                for lab, e, bound in calls:
                    c = m.call(e, bound)
                    maxc[lab] = max(maxc.setdefault(lab, 0), c)
                    allc.setdefault(lab, []).append(c)
                    per_record.append([path.name, r["i"], lab, c])
            except Violation as ex:
                bad.append(f"{path.name}#{r['i']} ({parity}): {ex}")
                if len(bad) >= 5:
                    break
                continue
            cnt[parity] += 1
            after = bytes(m.mem[OAM:OAM + 0x100])
            for en in range(64):                                   # protected entries must be byte-identical
                if en not in m.oam_entries and after[4 * en:4 * en + 4] != before[4 * en:4 * en + 4]:
                    bad.append(f"{path.name}#{r['i']}: protected OAM entry {en} changed")
            if refb is not None:
                even_cmp = set(range(37, 43)) | (set(range(31, 37)) if rs_build else set())
                for en in sorted(m.oam_entries if parity == "odd" else m.oam_entries & even_cmp):
                    got, w = after[4 * en:4 * en + 4], want[4 * en:4 * en + 4]
                    compared += 1
                    if (got[0] != w[0]) or (w[0] != 0xF0 and got != w):    # hidden entries: only Y is defined
                        bad.append(f"{path.name}#{r['i']} ({parity}): OAM entry {en} {got.hex()} != ref {w.hex()}")
                if rs_build and parity == "even":
                    for name, x, key in (("$2D", rs_state[0], "rs_x"), ("$2E", rs_state[1], "rs_app"), ("rs_dst", rs_state[2], "rs_dst")):
                        compared += 1
                        if m.mem[x] != wx[key]:
                            bad.append(f"{path.name}#{r['i']} (even): {name} {m.mem[x]:02X} != ref {wx[key]:02X}")

            n += 1
            if a.limit and n >= a.limit:
                break
            if len(bad) >= 8:
                break
        if len(bad) >= 5 or (a.limit and n >= a.limit):
            break
    if a.cycles_out:
        Path(a.cycles_out).write_text(json.dumps(per_record))
    visited = sorted(set(m.visited))
    print(json.dumps({"entry": a.entry, "pass": a.pass_, "records": cnt, "max_cycles": maxc, "cycles_stats": {k: ({"mean": round(sum(v) / len(v)), "p50": sorted(v)[len(v) // 2], "p99": sorted(v)[len(v) * 99 // 100], "over_3900": sum(1 for c in v if c > 3900), "over_3600": sum(1 for c in v if c > 3600)} if v else {}) for k, v in allc.items()}, "bound": a.max_cycles,
                      "banks_visited_last": visited, "end_bank": m.bank, "ref_values_compared": compared,
                      "violations": bad[:8]}, indent=1))
    if "__current_bank" in m.sym and m.sym["__current_bank"] < 0x100 and m.mem[m.sym["__current_bank"]] != 0:
        bad.append("__current_bank != 0 after the call")
    if m.bank != 0:
        bad.append(f"PRG bank {m.bank} still mapped after the call")
    return 1 if bad else 0

# ------------------------------------------------------------------------------------------------ self test
def stub_machine(code: bytes) -> Machine:
    """A 2-bank 'ROM' (bank 0 + fixed) with the stub at $E000 of the fixed bank."""
    fixed = bytearray(0x4000)
    for i in range(256):
        fixed[i] = i                                              # .identity at $C000
    fixed[0x2000:0x2000 + len(code)] = code
    prg = bytes(0x4000) + bytes(0x4000) + bytes(fixed)            # bank 0, bank 1, fixed (3 banks)
    m = Machine(prg, {})
    m.oam_entries = parse_entries("15-63")
    m.allow(0x0300, 0x0300, "own")
    return m


def selftest() -> int:
    ok = True

    def expect(name: str, code: bytes, want: str | None, maxc: int = 100, setup=None) -> None:
        nonlocal ok
        m = stub_machine(code)
        if setup:
            setup(m)
        try:
            c = m.call(0xE000, maxc, limit=2000)
            got = None
            print(f"      {name}: ran, {c} cycles")
        except Violation as e:
            got = str(e)
            print(f"      {name}: {got}")
        good = (want is None and got is None) or (want is not None and got is not None and want in got)
        print(f"{'PASS' if good else 'FAIL'}  selftest {name}" + ("" if good else f"   (wanted {want!r})"))
        ok &= good

    # LDA #$F0 / STA $023C (entry 15) / STA $0300 (own) / RTS
    expect("good stub", bytes([0xA9, 0xF0, 0x8D, 0x3C, 0x02, 0x8D, 0x00, 0x03, 0x60]), None)
    expect("store outside (RAM $0301)", bytes([0xA9, 0, 0x8D, 0x01, 0x03, 0x60]), "not an allowed address")
    expect("zero-page clobber $A0 (the 2026-12-06 bug)", bytes([0xA9, 0, 0x85, 0xA0, 0x60]), "$00A0")
    expect("Atari work area $7C", bytes([0xA9, 0, 0x85, 0x7C, 0x60]), "$007C")
    expect("indexed store hits $A1 (STA $00A0,X)", bytes([0xA2, 1, 0xA9, 0, 0x9D, 0xA0, 0x00, 0x60]), "$00A1")
    expect("dash slot OAM 1", bytes([0xA9, 0, 0x8D, 0x04, 0x02, 0x60]), "OAM entry 1")
    expect("clip dummy OAM 7", bytes([0xA9, 0, 0x8D, 0x1C, 0x02, 0x60]), "OAM entry 7")
    expect("RMW inc on ROM-side $E100", bytes([0xEE, 0x00, 0xE1, 0x60]), "$E100")
    expect("cycle bound", bytes([0xA2, 50, 0xCA, 0xD0, 0xFD, 0x60]), "cycles > bound", maxc=100)
    expect("infinite loop", bytes([0x4C, 0x00, 0xE0]), "did not return")
    expect("mapper value != address", bytes([0xA9, 4, 0x8D, 0x05, 0xC0, 0x60]), "bus conflict")
    expect("mapper to bank 4 and back (identity)", bytes([0xA9, 1, 0xAA, 0x9D, 0x00, 0xC0, 0xA9, 0, 0x8D, 0x00, 0xC0, 0x60]), None)
    # a stub that maps bank 1 and returns without mapping back: the run itself is fine, the caller (run_captures) flags it
    m = stub_machine(bytes([0xA9, 1, 0xAA, 0x9D, 0x00, 0xC0, 0x60]))
    m.call(0xE000, 100)
    good = m.bank == 1
    print(f"{'PASS' if good else 'FAIL'}  selftest bank left mapped is visible (bank {m.bank})")
    ok &= good
    print("SELFTEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def rom_checks(a) -> int:
    """Hand checks on the built ROM: _oam_nocar_mask, _oam_dummies_init, the trampoline + __current_bank."""
    rom = Path(a.rom)
    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")
        ok &= cond

    # --- mask: hides 4-6 and 15-63, leaves 0-3 and the dummies 7-14 alone
    a.oam_allow = "4-6,15-63"
    a.allow, a.own, a.pal = [], [], "13-24"
    m = make_machine(rom, a)
    for i in range(0x100):
        m.mem[OAM + i] = (i * 7 + 3) & 0xFF
    before = bytes(m.mem[OAM:OAM + 0x100])
    c = m.call(m.sym["_oam_nocar_mask"], 2000)
    after = bytes(m.mem[OAM:OAM + 0x100])
    hid = [e for e in range(64) if after[4 * e] == 0xF0]
    check("mask: entries 4-6 and 15-63 get Y $F0", set(range(4, 7)) | set(range(15, 64)) <= set(hid), f"{c} cycles")
    check("mask: entries 0-3 and 7-14 untouched", all(after[4 * e:4 * e + 4] == before[4 * e:4 * e + 4] for e in list(range(4)) + list(range(7, 15))))
    check("mask: only Y bytes changed", all(after[i] == before[i] for i in range(0x100) if i % 4))
    # --- dummies init
    a.oam_allow = "7-14,31-36,43-63"
    syms = noi(rom.with_suffix(".noi"))
    rs_rom = "_oam_roadside_call" in syms
    a.allow, a.own = ["_spr_cloud_pal", "sob_k2"] + (["_rs_dst"] if rs_rom else []), []
    m = make_machine(rom, a)
    for i in range(0x100):
        m.mem[OAM + i] = 0x55
    if rs_rom:
        m.mem[m.sym["_rs_dst"]] = 0x55
    if "_oam_dummies_init" in m.sym:
        c = m.call(m.sym["_oam_dummies_init"], 1000)
        ents = [bytes(m.mem[OAM + 4 * e:OAM + 4 * e + 4]) for e in range(7, 15)]
        check("dummies: 8 entries Y 179 tile 1 attr $20 x 0", all(e == bytes([179, 1, 0x20, 0]) for e in ents), f"{c} cycles")
        check("dummies init: 31-36 and 43-63 hidden (Y $F0); 0-6, 15-30, 37-42 untouched; cloud palette 1, setup cache invalid", all(m.mem[OAM + 4 * e] == 0xF0 for e in list(range(31, 37)) + list(range(43, 64))) and all(m.mem[OAM + i] == 0x55 for i in list(range(4 * 7)) + list(range(4 * 15, 4 * 31)) + list(range(4 * 37, 4 * 43))) and m.mem[m.sym["_spr_cloud_pal"]] == 1 and m.mem[m.sym["sob_k2"]] == 0xFF)
        if rs_rom:
            check("dummies init: rs_dst = 0 (the Atari's missile clear; $2D / $2E are not touched)", m.mem[m.sym["_rs_dst"]] == 0)
    else:
        check("dummies init symbol present", False, "_oam_dummies_init not global")
    # --- trampolines: bank 4 mapped inside, bank 0 + __current_bank 0 after; every map preceded by the __current_bank write
    a.oam_allow = "15-30,37-42"
    a.allow, a.own, a.pal = ["__current_bank"], ["ob_", "sob_", "_spr_cloud_pal"], "13-18,22-24"
    for name, bound in (("_oam_traffic_call", 6000), ("_oam_even_call", 2000)):
        m = make_machine(rom, a)
        inside = []
        orig = m.store

        def spy(addr, v, m=m, orig=orig, inside=inside):
            orig(addr, v)
            if 0xC000 <= addr < 0xC100:
                inside.append((v, m.mem[m.sym["__current_bank"]]))

        m.store = spy
        c = m.call(m.sym[name], bound)
        check(f"{name}: maps bank 4, then 0; __current_bank written before each map", inside == [(4, 4), (0, 0)], f"{inside}, {c} cycles (empty state), +6 for the caller's jsr")
        check(f"{name}: bank 0 mapped and __current_bank 0 at the end", m.bank == 0 and m.mem[m.sym["__current_bank"]] == 0)
        check(f"{name}: the builder ran from bank 4", 4 in m.visited and m.sym["_oam_traffic"] >= 0x48000)
    for name, target, oam, allow, bound in (("_oam_roadside_call", "_oam_roadside", "31-36", [], 600),
                                            ("_rs_place_call", "_rs_place", "31-36", ["_rs_dst", "g_2D", "g_2E"], 300)):
        if not rs_rom:
            break
        a.oam_allow = oam
        a.allow, a.own = ["__current_bank"] + allow, ["orb_"]
        m = make_machine(rom, a)
        inside = []
        orig = m.store

        def spy5(addr, v, m=m, orig=orig, inside=inside):
            orig(addr, v)
            if 0xC000 <= addr < 0xC100:
                inside.append((v, m.mem[m.sym["__current_bank"]]))

        m.store = spy5
        c = m.call(m.sym[name], bound)
        check(f"{name}: maps bank 5, then 0; __current_bank written before each map", inside == [(5, 5), (0, 0)], f"{inside}, {c} cycles")
        check(f"{name}: bank 0 and __current_bank 0 at the end; {target} is in bank 5",
              m.bank == 0 and m.mem[m.sym["__current_bank"]] == 0 and m.sym[target] >= 0x58000)
    print("ROM-CHECKS " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def rs_dryrun(a) -> int:
    """No ROM: two reference adapters in --rs build mode over every capture (the odd / even call order of run_captures, the
    per-capture reset): they must agree byte for byte, and the roadside must actually be built (statistics)."""
    a.rs = "build"
    ref = load_ref(Path(a.ref) if a.ref else ROOT / "tools" / "nes_oam_ref.py")
    A, B = ref_adapter(ref, a), ref_adapter(ref, a)
    n = bad = built = 0
    pal_diff = 0
    for path in sm.captures([]):
        first = True
        for r in sm.records(sm.load(path)):
            zo = r["zo"]
            if first:
                A.reset(zo); B.reset(zo)
                first = False
            if zo[0x5D]:
                continue
            parity = "odd" if zo[0x2F] & 0x80 else "even"
            ra, rb = A(bytes(zo), r, parity), B(bytes(zo), r, parity)
            n += 1
            if ra != rb:
                bad += 1
            built += int(any(ra[0][4 * e] != 0xF0 for e in range(31, 37)))
    print(json.dumps({"dryrun": True, "records": n, "adapters_disagree": bad, "records_with_roadside_sprites": built}))
    return 1 if bad or not built else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default=str(ROOT / "roms" / "road_race.nes"))
    ap.add_argument("--entry", default="_oam_traffic_call")
    ap.add_argument("--max-cycles", type=int, default=3900)
    ap.add_argument("--max-cycles-even", type=int, default=1500)
    ap.add_argument("--entry-even", default="_oam_even_call")
    ap.add_argument("--oam-allow", default="15-63", help="OAM entries the routine may write, e.g. 4-6 or 15-63")
    ap.add_argument("--allow", action="append", default=[], help="SYM[:len] the routine may write")
    ap.add_argument("--own", action="append", default=[], help="allow every .noi RAM symbol with this prefix")
    ap.add_argument("--pal", default="13-18,22-24", help="sprite palette shadow offsets the routine may write")
    ap.add_argument("--pass", dest="pass_", choices=("odd", "even", "both", "none"), default="none", help="reference pass (--ref) and captured logic parity to feed")
    ap.add_argument("--ref", default=None)
    ap.add_argument("--limit", type=int, default=0, help="stop after N records")
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--cycles-out", help="write [capture, record, call, cycles] of every call to this JSON file")
    ap.add_argument("--rs",choices=("off", "demand", "build"), default="off", help="roadside in the reference / differential (see above)")
    ap.add_argument("--entry-rs", default="_oam_roadside_call", help="--rs build: the ROM's even-frame roadside builder (bank-4 trampoline)")
    ap.add_argument("--max-cycles-rs", type=int, default=600)
    ap.add_argument("--entry-place", default="_rs_place_call", help="--rs build: the ROM's placement port (bank-5 trampoline)")
    ap.add_argument("--max-cycles-place", type=int, default=300)
    ap.add_argument("--rs-dst-sym", default="_rs_dst", help="--rs build: ROM RAM byte the placement port leaves (Atari missile line of row 0)")
    ap.add_argument("--rs-tables", help="roadside tables (default <tables>/spr_rs.s)")
    ap.add_argument("--tables", help="generated tables of the reference (default src/nes/gen)")
    ap.add_argument("--rs-dryrun", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--rom-checks", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.rs_dryrun:
        return rs_dryrun(a)
    if a.rom_checks:
        return rom_checks(a)
    return run_captures(make_machine(Path(a.rom), a), a)


if __name__ == "__main__":
    raise SystemExit(main())
