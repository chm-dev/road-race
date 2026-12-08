#!/usr/bin/env python3
"""Stage 5 step 4 host differential (docs/STAGE5_COLLISION_FORMAT.md section 7): the BUILT ROM's collision routine
(_coll_call -> _coll, src/nes/coll.s, PRG bank 5) run in the host 6502 interpreter (Machine of tools/host_oam_build.py)
against the byte-exact reference tools/nes_coll_ref.py (coll_step, hit_car, hit_roadside).

Checks, in order:
  1. tables: src/nes/gen/coll_tab.s and tests/data/coll_tab.s hash-equal; the ROM copies of tab_1066 / tab_106B /
     tab_9320 / gear_by_speed (coll.s) equal the Atari image (atari_sprite_model.IMAGE); the cl_bas / cl_len / cl_pos
     constants equal the reference (nes_coll_gen.tr_base / tr_len / RS_COLS).
  2. captured states: every display of tests/data/re_coll_*.json.gz and re_sprites_*.json.gz (the logic state of the
     previous frame, za where the capture has it, as nes_coll_ref.check does).
  3. random states (seeded), biased to the rule edges: band windows, dx -24..24, rs_dst 150-181 and outside, every
     roadside type / approach / SIZEM / wheel variant, g_32 0-4 (the domain of the Atari's road hazards), $17 / $15 / $11 /
     $69 / speed / gear.
  4. sampled case grid of tools/nes_coll_ref.py sweep (the same cases; the reference is pixel-checked there).
Compared on every case: $0F, $10 (the two tests; $10 = 0 while $69 != 0), and the decision outputs $5F $1F $69 $15 $11
$BDB6.  Every store is trapped (Machine.store): a write outside the listed bytes fails the run.  Cycles of every call
(trampoline included) are reported with the worst case; the bound is --max-cycles (default 1,600 = the spec's worst).

    python -I tools/host_collision.py [--rom roms/road_race.nes] [--random 20000] [--grid 2000] [--limit N] [--seed 5]
Exit 1 on any mismatch.  The result is printed as JSON on the last line (also written to build/host_collision.json)."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_collision_model as am  # noqa: E402
import atari_sprite_model as sm  # noqa: E402
import host_oam_build as hob  # noqa: E402
import nes_coll_gen as gen  # noqa: E402
import nes_coll_ref as ref  # noqa: E402

ZP_INPUTS = (0x00, 0x21, 0x2D, 0x2E, 0x32, 0x3F, 0x43, 0x44, 0x4C, 0x4D, 0x53, 0x54, 0x5F, 0x69, 0x6D, 0x7B,
             0x11, 0x15, 0x17, 0x1F)
DEC_OUT = {0x69: "g_69", 0x5F: "g_5F", 0x1F: "g_1F", 0x15: "g_15", 0x11: "g_11"}
SIZES = {"cl_rows": 2, "cl_pb": 2}
ALLOW = ("_coll_0F", "_coll_10", "g_5F", "g_1F", "g_69", "g_15", "g_11", "g_BDB6", "__current_bank")


def tables_check(sym: dict, rom_prg: bytes) -> list[str]:
    errs = []
    a = (ROOT / "src/nes/gen/coll_tab.s").read_bytes()
    b = (ROOT / "tests/data/coll_tab.s").read_bytes()
    ha, hb = hashlib.sha256(a).hexdigest(), hashlib.sha256(b).hexdigest()
    if ha != hb:
        errs.append(f"coll_tab.s differs: src/nes/gen {ha[:16]} vs tests/data {hb[:16]}")
    I = sm.IMAGE

    def rom(name: str, n: int) -> bytes:
        ad = sym[name]                          # .noi: bank << 16 | CPU address (bank 5 -> 0x58000 ...)
        bank, lo = ad >> 16, ad & 0xFFFF
        off = bank * 0x4000 + (lo - 0x8000)
        return rom_prg[off:off + n]

    want = {
        "cl_t1066": bytes(I[0x1066 + i] for i in range(5)),
        "cl_t106b": bytes(I[0x106B + i] for i in range(5)),
        "cl_t9320": bytes(I[0x9320 + i] for i in range(16)),
        "cl_gear": bytes(I[0x9283 + i] for i in range(16)),
    }
    for name, w in want.items():
        got = rom(name, len(w))
        if got != w:
            errs.append(f"{name}: ROM {got.hex()} != Atari image {w.hex()}")
    T = ref.Tables()
    if rom("cl_bas", 2) != bytes([gen.tr_base(0), gen.tr_base(1)]):
        errs.append("cl_bas differs from nes_coll_gen.tr_base")
    if rom("cl_len", 2) != bytes([gen.tr_len(0), gen.tr_len(1)]):
        errs.append("cl_len differs from nes_coll_gen.tr_len")
    if rom("cl_pos", 4) != bytes(gen.RS_COLS):
        errs.append("cl_pos differs from nes_coll_gen.RS_COLS")
    del T
    return errs


class Runner:
    def __init__(self, rom: Path, max_cycles: int):
        raw = rom.read_bytes()
        nb = raw[4]
        self.sym = hob.noi(rom.with_suffix(".noi"))
        self.prg = raw[16:16 + nb * 0x4000]
        self.m = hob.Machine(self.prg, self.sym)
        self.m.oam_entries = set()
        for name in ALLOW:
            self.m.allow(self.sym[name], self.sym[name], name)
        self.m.allow(0xFC, 0xFD, "coll.s zero-page pointer (cl_dyb block)")
        for name, ad in self.sym.items():
            if name.startswith("cl_") and (ad < 0x100 or 0x300 <= ad < 0x600):
                self.m.allow(ad, ad + SIZES.get(name, 1) - 1, name)
        self.entry = self.sym["_coll_call"]
        self.max_cycles = max_cycles
        self.rng = random.Random(1)
        self.cycles_max = 0
        self.cycles_hist: Counter = Counter()

    def run(self, g: dict) -> dict:
        """Load the state g (Atari addresses + 'rs_dst' 'wy' 'r172' 'sizem' 'bdb6'), call _coll_call, read the outputs."""
        zo = bytearray(0x100)
        for k in ZP_INPUTS:
            zo[k] = g.get(k, 0) & 0xFF
        hob.load_state(self.m, bytes(zo), self.rng)
        mem, sym = self.m.mem, self.sym
        mem[sym["g_9F58"]] = g.get("sizem", 0) & 0xFF
        mem[sym["g_BDB6"]] = g.get("bdb6", 0xC2) & 0xFF
        mem[sym["_rs_dst"]] = g.get("rs_dst", 0) & 0xFF
        mem[sym["_pc_wy"]] = g.get("wy", 0) & 0xFF
        mem[sym["_pc_r172"]] = g.get("r172", 0) & 0xFF
        mem[sym["_coll_0F"]] = 0xEE                 # sentinel: the routine must write it
        mem[sym["_coll_10"]] = 0xEE
        c = self.m.call(self.entry, self.max_cycles)
        self.cycles_max = max(self.cycles_max, c)
        self.cycles_hist[c // 100 * 100] += 1
        out = {"cyc": c, "0F": mem[sym["_coll_0F"]], "10": mem[sym["_coll_10"]],
               "bdb6": mem[sym["g_BDB6"]]}
        for k, name in DEC_OUT.items():
            out[k] = mem[sym[name]]
        return out


def expect(g: dict, T: ref.Tables) -> dict:
    o = ref.coll_step(g, T)
    e = {"0F": ref.hit_car(g, T), "10": ref.hit_roadside(g, T) if g[0x69] == 0 else 0, "bdb6": o["bdb6"]}
    for k in DEC_OUT:
        e[k] = o[k]
    return e


def compare(r: Runner, g: dict, T: ref.Tables, where: str, stats: Counter, bad: list) -> None:
    try:
        got = r.run(g)
    except hob.Violation as v:
        stats["violation"] += 1
        if len(bad) < 20:
            bad.append({"where": where, "violation": str(v)})
        return
    want = expect(g, T)
    stats["cases"] += 1
    diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
    stats["0F_hit" if want["0F"] else "0F_miss"] += 1
    stats["10_hit" if want["10"] else "10_miss"] += 1
    if want["10"] and g[0x69] == 0:
        stats["10_hit_no_skid"] += 1
    if want[0x69] != g[0x69]:
        stats["skid_set_or_end"] += 1
    if diff:
        stats["mismatch"] += 1
        if len(bad) < 20:
            bad.append({"where": where, "diff_got_want": diff})


def tick_check(r: Runner, pairs: int) -> tuple[int, int]:
    """The skid tick $A5AD (speed.s L_A5AD) through the built ROM: _rd_speed with the tune flag $5D set jumps straight to
    L_A5AD (car_dead_check skipped), and the state is chosen so that _coll cannot change $69 (no roadside, no car, no
    hazard, $11 = 0).  Expected $69 = atari_collision_model.skid_tick($69, $02).  Every stored byte is allowed here."""
    r.m.oam_entries = set(range(64))
    r.m.allow(0x0000, 0x07FF, "tick test (all RAM)")
    mism = 0
    n = 0
    pts = [(a, b) for a in range(256) for b in range(256)]
    if pairs < len(pts):
        rr = random.Random(7)
        pts = rr.sample(pts, pairs)
    for g2, g69 in pts:
        g = {0x02: g2, 0x69: g69, 0x5D: 1, 0x32: 0, 0x53: 0, 0x54: 0, 0x11: 0, 0x21: 0, 0x3F: 0x80,
             0x43: 0x80, 0x44: 0x80, 0x4C: 0x97, 0x4D: 0x97, 0x00: 8, 0x17: 0, 0x15: 0, 0x6D: 0, 0x7B: 0,
             0x5F: 0x20, 0x1F: 1, 0x2D: 0, 0x2E: 0, "rs_dst": 0, "wy": 0, "r172": 0, "sizem": 0, "bdb6": 0xC2}
        zo = bytearray(0x100)
        for k in ZP_INPUTS + (0x02, 0x5D, 0x43, 0x44, 0x4C, 0x4D, 0x53, 0x54, 0x2D, 0x2E):
            zo[k] = g.get(k, 0) & 0xFF
        zo[0x02], zo[0x69], zo[0x5D] = g2, g69, 1
        hob.load_state(r.m, bytes(zo), r.rng)
        mem = r.m.mem
        mem[r.sym["g_9F58"]] = 0
        mem[r.sym["g_BDB6"]] = 0xC2
        mem[r.sym["_rs_dst"]] = 0
        r.m.call(r.sym["_rd_speed"], 100000, limit=2000000)
        got = mem[r.sym["g_69"]]
        want = am.skid_tick(g69, g2)
        n += 1
        if got != want:
            mism += 1
            if mism <= 5:
                print(f"TICK MISMATCH g_02={g2:02X} g_69={g69:02X}: got {got:02X} want {want:02X}")
    return n, mism


def edge_state(rng: random.Random, T: ref.Tables) -> dict:
    """Random state biased to the rule edges (the domain of the game: $32 0-4, the attributes of the traffic pages)."""
    g: dict = {}
    car = rng.randrange(0x38, 0xB9) if rng.random() < 0.8 else rng.randrange(256)
    g[0x3F] = car
    g[0x00] = rng.choice([0, 1, 2, 3, 4, 5, 6, 7, 8, rng.randrange(256)])
    g[0x32] = rng.choice([0, 0, 0, 1, 2, 3, 4])          # domain: the Atari's road hazard types 0-4
    for k in (0, 1):
        g[0x43 + k] = 0 if rng.random() < 0.15 else (car + rng.randint(-24, 24)) & 0xFF
        base = gen.tr_base(k)
        g[0x53 + k] = (base + rng.randint(-2, gen.tr_len(k) + 1)) & 0xFF if rng.random() < 0.9 else rng.randrange(256)
        g[0x4C + k] = rng.choice([0x97, 0x99, 0x9B, 0x9D, 0x9F, 0x97 + rng.randrange(0, 8)])
    g[0x2D] = (car + rng.randint(-24, 24)) & 0xFF
    g[0x2E] = rng.choice([0, 1, 0, 1, 2, rng.randrange(256)])
    g[0x21] = rng.choice([0, 1, 2, 3, 4, 5, 6, 7, 8, 8, 9, rng.randrange(256)])
    # domain: 0 = nothing; _rs_dst = $B4 - row (row 1-$53) = 97..179: below 155 the routine returns 0 at once
    g["rs_dst"] = rng.choice(list(range(155, 180)) + [0, 0, 97 + rng.randrange(58)])
    g["wy"] = rng.randrange(3)
    g["r172"] = rng.randrange(2)
    g["sizem"] = rng.choice([0, 0x55])
    g[0x69] = rng.choice([0, 0, 0, 0x80, 0x8F, 0x9F, 0x50, 0x40, 0x92, 0x82, 0x9F, 0x0C, 0x05, rng.randrange(256)])
    g[0x11] = rng.choice([0, 0, 0, 1, 2, 5, 8, 10, 16])
    g[0x17] = rng.choice([0x00, 0x80, 0x40, 0xC0, rng.randrange(256)])
    g[0x15] = rng.choice([0x00, 0x00, 0x40, 0x80, 0xC0, rng.randrange(256)])
    g[0x6D] = rng.choice([0x00, 0x80, rng.randrange(256)])
    g[0x7B] = rng.choice([0x00, 0x80, rng.randrange(256)])
    g[0x5F] = rng.choice([rng.randrange(0x80), rng.randrange(256), 0, 0x10, 0xFF])
    g[0x1F] = rng.randrange(5)
    g["bdb6"] = rng.randrange(256)
    return g


def captured(paths: list[Path], T: ref.Tables):
    """Every display of the captures; for the collision captures the decision inputs are the logic-start state (za),
    as nes_coll_ref.check does.  Yields (where, g)."""
    for path in paths:
        kind, recs = am.load_records(path)
        st = ref.State()
        prev = None
        for i, r in enumerate(recs):
            v = st.update(r, kind)
            z = r["zd"]
            g = {k: z[k] for k in set(ref.INPUTS) | {0x69, 0x7B, 0x11, 0x17, 0x15, 0x6D, 0x5F, 0x1F}}
            g.update(v)
            if g["rs_dst"] is None:
                prev = r
                continue                                  # roadside state not known yet (as in the reference check)
            if g["sizem"] is None:
                g["sizem"] = 0
            g["rs_dst"] = g["rs_dst"] or 0
            if kind == "coll" and "za" in r and "sweep" not in r:
                za = r["za"]
                for k in (0x69, 0x7B, 0x11, 0x17, 0x15, 0x6D, 0x5F, 0x1F):
                    g[k] = za[k]
            g["bdb6"] = (prev["bdb6"] if prev is not None and "bdb6" in prev else r.get("bdb6", 0xC2))
            yield f"{path.name}#{i}", g
            prev = r


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rom", type=Path, default=ROOT / "roms" / "road_race.nes")
    ap.add_argument("--random", type=int, default=20000)
    ap.add_argument("--grid", type=int, default=2000)
    ap.add_argument("--limit", type=int, default=0, help="captured displays per capture file (0 = all)")
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--max-cycles", type=int, default=1600)
    ap.add_argument("--no-captures", action="store_true")
    ap.add_argument("--tick", type=int, default=0, help="skid tick pairs ($02 x $69; 65536 = all, 0 = skip)")
    a = ap.parse_args()

    T = ref.Tables()
    r = Runner(a.rom, a.max_cycles)
    r.rng = random.Random(a.seed)
    print(f"ROM {a.rom}  entry _coll_call ${r.entry:04X}  table bytes {T.size}")
    t_errs = tables_check(r.sym, r.prg)
    for e in t_errs:
        print("TABLE FAIL", e)
    print(f"TABLES {'PASS' if not t_errs else 'FAIL'} (coll_tab.s hash, Atari constants, cl_bas/cl_len/cl_pos)")
    tick_n, tick_bad = 0, 0
    if a.tick:
        tick_n, tick_bad = tick_check(r, a.tick)
        print(f"TICK {tick_n} ($02 x $69) pairs through _rd_speed L_A5AD: mismatch {tick_bad}", flush=True)

    stats: Counter = Counter()
    bad: list = []
    t0 = time.time()
    if not a.no_captures:
        files = sorted((ROOT / "tests/data").glob("re_coll_*.json.gz")) + sorted((ROOT / "tests/data").glob("re_sprites_*.json.gz"))
        per: Counter = Counter()
        for where, g in captured(files, T):
            if a.limit:
                key = where.split("#")[0]
                per[key] += 1
                if per[key] > a.limit:
                    continue
            compare(r, g, T, "capture " + where, stats, bad)
        stats["captures_done"] = 1
        print(f"CAPTURES {stats['cases']} displays, mismatch {stats['mismatch']}, violation {stats['violation']} "
              f"({time.time() - t0:.0f} s)", flush=True)
    s_cap = dict(stats)

    rng = random.Random(a.seed)
    for i in range(a.random):
        compare(r, edge_state(rng, T), T, f"random {i}", stats, bad)
    print(f"RANDOM {a.random} states: mismatch so far {stats['mismatch']}, violation {stats['violation']} "
          f"({time.time() - t0:.0f} s)", flush=True)

    # sampled case grid: roadside (type, approach, sizem, wheel, dst, dx) and car (band, group, offset, dx)
    grng = random.Random(a.seed + 1)
    for i in range(a.grid):
        if i % 2 == 0:
            typ = grng.randrange(gen.RS_TYPES)
            app = grng.randrange(gen.RS_APPS)
            g = {0x3F: 0x80, 0x2D: (0x80 + grng.randint(-24, 24)) & 0xFF, 0x2E: app, 0x21: typ,
                 "rs_dst": grng.choice([0, grng.randrange(97, 155), grng.randrange(155, 180)]),
                 "wy": grng.randrange(3), "r172": grng.randrange(2),
                 "sizem": grng.choice([0, 0x55]), 0x00: 8, 0x32: 0, 0x69: 0, 0x11: 0, 0x17: 0, 0x15: 0, 0x6D: 0,
                 0x7B: 0, 0x5F: grng.randrange(0x80), 0x1F: 0, "bdb6": 0xC2, 0x43: 0, 0x44: 0, 0x4C: 0x97, 0x4D: 0x97,
                 0x53: 0, 0x54: 0}
        else:
            k = grng.randrange(2)
            grp = grng.randrange(8)
            g = {0x3F: 0x80, 0x00: 2 if 3 <= grp < 6 else 8, 0x32: {6: 3, 7: 2}.get(grp, 0),
                 0x4C: 0x97 + (2 * (grp % 3) if grp < 6 else 0) + (0 if grp < 6 else 0), 0x4D: 0x97,
                 0x43: 0, 0x44: 0, 0x53: grng.randrange(256), 0x54: 0xF0, 0x69: 0, 0x11: 0, 0x17: 0, 0x15: 0,
                 0x6D: 0, 0x7B: 0, 0x5F: grng.randrange(0x80), 0x1F: 0, "rs_dst": 0, "wy": 0, "r172": 0,
                 "sizem": 0, "bdb6": 0xC2, 0x2D: 0, 0x2E: 0, 0x21: 0}
            g[0x43 + k] = (0x80 + grng.randint(-24, 24)) & 0xFF
            g[0x53 + k] = grng.randrange(256)
        compare(r, g, T, f"grid {i}", stats, bad)
    print(f"GRID {a.grid} cases: mismatch {stats['mismatch']}, violation {stats['violation']} ({time.time() - t0:.0f} s)")

    summary = {
        "tables": "PASS" if not t_errs else "FAIL",
        "cases": stats["cases"], "mismatch": stats["mismatch"], "violations": stats["violation"],
        "captures_displays": s_cap.get("cases", 0), "captures_mismatch": s_cap.get("mismatch", 0),
        "random": a.random, "grid": a.grid,
        "hits_0F": stats["0F_hit"], "hits_10": stats["10_hit"], "hits_10_no_skid": stats["10_hit_no_skid"],
        "max_cycles": r.cycles_max, "cycles_hist_100": dict(sorted(r.cycles_hist.items())),
        "first_bad": bad[:20],
    }
    out = ROOT / "build" / "host_collision.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=1, default=str))
    for b in bad[:8]:
        print("BAD", b)
    print("max cycles of _coll_call (incl. trampoline):", r.cycles_max)
    print(json.dumps({k: summary[k] for k in ("tables", "cases", "mismatch", "violations", "max_cycles")}))
    ok = not t_errs and stats["mismatch"] == 0 and stats["violation"] == 0 and tick_bad == 0
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
