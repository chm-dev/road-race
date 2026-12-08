#!/usr/bin/env python3
"""Stage 5 step 3 M1 host check: the NES player car (src/nes/sprites.s _pc_wheels = $B508-$B553 and _oam_car, run
from the BUILT -ChrBank 1 ROM in the host 6502 interpreter of tools/atari_traffic_model.py) against the live Atari
captures of the validated sprite model (tests/data/re_sprites_*.json.gz, tools/atari_sprite_model.py, read only):

  1. wheel state: $7A after the frame = the live $7A, and the P0 rows the NES shows (line 172 byte, wheel rows from the
     Y used at $B541) = the live P0 lines 170-182 (the model's player_rows check, here through the NES state);
  2. OAM entries 4-6 decoded through the generated sprite set (ROM bank 4: slot -> pool tile, H flip) = the live P0 /
     P1 pixels of lines 170-182 at x = $3F, D15 1.5x (NES line = beam - 7), value 1 = P0, 2 = P1;  Y, palette bits,
     sprite palette 2 = (COLPM0 0 day -> $2D / 2 night -> a2n, $86 -> a2n);
  3. random fuzz of $3F (0..255, clipping at both screen edges), wheel Y, line-172 byte, day / night.

    python -I tools/host_oam_car.py [--rom roms/road_race.nes] [--fuzz N]
Exit 1 on any mismatch."""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_sprite_model as sm  # noqa: E402
from atari_traffic_model import Cpu  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SENT = 0x07F0
IMG = sm.IMAGE


class NesCpu(Cpu):
    def rd(self, a: int) -> int:
        return self.m[a]


def noi(path: Path) -> dict[str, int]:
    out = {}
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) == 3 and p[0] == "DEF":
            out[p[1]] = int(p[2], 16)
    return out


class Nes:
    def __init__(self, rom_path: Path):
        rom = rom_path.read_bytes()
        nb = rom[4]
        self.prg = rom[16:16 + nb * 0x4000]
        self.mem = bytearray(0x10000)
        self.mem[0x8000:0xC000] = self.prg[0:0x4000]
        self.mem[0xC000:0x10000] = self.prg[(nb - 1) * 0x4000:nb * 0x4000]
        self.sym = noi(rom_path.with_suffix(".noi"))
        if not self.sym.get("_spr_chr_band"):
            raise SystemExit("needs the -ChrBank 1 build")
        b4 = self.prg[4 * 0x4000:5 * 0x4000]
        rd4 = lambda a: b4[(a & 0xFFFF) - 0x8000]
        pairs = [rd4(self.sym["_spr_pairs"] + k) for k in range(118)]
        lst = rd4(self.sym["_spr_set_lo"]) | rd4(self.sym["_spr_set_hi"]) << 8      # set 0 (the car slots are fixed)
        n = rd4(self.sym["_spr_set_n"])
        self.tile_of_pair = {}
        for k in range(n):
            ptr = rd4(lst + 2 * k) | rd4(lst + 2 * k + 1) << 8
            self.tile_of_pair[pairs[k]] = bytes(b4[ptr - 0x8000:ptr - 0x8000 + 32])
        self.cycles = {"wheels": 0, "car": 0}

    def call(self, entry: str) -> int:
        cpu = NesCpu(self.mem)
        cpu.sp = 0xFD
        r = SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        cpu.run(self.sym[entry], {SENT}, limit=20000)
        return cpu.cycles

    def g(self, name):
        return self.sym[name]

    def pixels(self, oam: bytes) -> dict:
        """OAM entries (4 bytes each) -> {(x, line): value} through bank 1 $1000 tiles of set 0."""
        px = {}
        for e in range(0, len(oam), 4):
            y, t, a, x = oam[e:e + 4]
            if y >= 0xEF:
                continue
            raw = self.tile_of_pair[(t - 1) >> 1]
            for r in range(16):
                half, rr = divmod(r, 8)
                p0, p1 = raw[16 * half + rr], raw[16 * half + 8 + rr]
                for c in range(8):
                    v = ((p0 >> (7 - c)) & 1) | (((p1 >> (7 - c)) & 1) << 1)
                    if not v:
                        continue
                    cc = 7 - c if a & 0x40 else c
                    rr2 = 15 - r if a & 0x80 else r
                    xx = x + cc
                    if xx < 256:
                        px[(xx, y + 1 + rr2)] = v
        return px


def model_px(p0rows: bytes, p1rows: bytes, x3f: int) -> dict:
    """x < 0 cannot be drawn by a sprite: a column whose left edge is off the left side is hidden whole (xmin)."""
    x0 = sm.x_nes(x3f)
    xmin = 0
    while x0 < 0:
        x0 += 8
        xmin = x0
    px = {}
    for r in range(13):
        for b in range(8):
            v = 1 if (p0rows[r] >> (7 - b)) & 1 else 2 if (p1rows[r] >> (7 - b)) & 1 else 0
            if not v:
                continue
            for d in range(2):
                h = x3f + 2 * b + d
                for x in range(sm.x_nes(h), sm.x_nes(h + 1)):     # NES screen 0-255 (D15: clock $2A.5 .. $D4.x)
                    if 0 <= x < 256 and x >= xmin:
                        px[(x, 163 + r)] = v
    return px


def run_car(nes: Nes, x3f: int, wy: int, r172: int, g42: int, a2n: bytes, g30: int = 0x0B):
    m = nes.mem
    m[nes.g("_pc_wy")], m[nes.g("_pc_r172")], m[nes.g("g_3F")], m[nes.g("g_42")] = wy, r172, x3f, g42
    m[nes.g("_rd_test_ctl")] = 0
    m[nes.g("g_30")] = g30
    for k in range(12):
        m[0x210 + k] = 0
    c = nes.call("_oam_car")
    nes.cycles["car"] = max(nes.cycles["car"], c)
    oam = bytes(m[0x210:0x21C])
    ps = nes.g("__crt0_paletteShadow")
    pal = (m[ps + 19], m[ps + 20])
    snow = g42 == 6 and g30 == 0x0D
    want_pal = (0x2D if snow else a2n[1], a2n[0x86 >> 1] - (0x10 if g42 and not snow else 0))     # D42
    return oam, pal, want_pal


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default=str(ROOT / "roms" / "road_race.nes"))
    ap.add_argument("--fuzz", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=5)
    a = ap.parse_args()
    nes = Nes(Path(a.rom))
    a2n = bytes(nes.mem[nes.g("_rd_a2n"):nes.g("_rd_a2n") + 128])
    bad = {"wheel_7A": 0, "p0_rows": 0, "oam_pixels": 0, "oam_y_attr": 0, "palette": 0}
    n = {"frames": 0, "fuzz": 0}
    ex = []
    p1 = bytes(IMG[0x8CCC:0x8CCC + 13])
    for path in sm.captures([]):
        prev = None
        for r in sm.records(sm.load(path)):
            if prev is None:
                prev = r
                continue
            zo, pz = r["zo"], prev["zo"]
            if zo[0x5D] or pz[0x5D]:
                prev = r
                continue
            fire_dn = prev["in"]
            fire, down = "+F" in fire_dn, fire_dn.startswith("down")
            m = nes.mem
            for k in (0x5C, 0x5F, 0x69, 0x1F, 0x02):
                m[nes.g(f"g_{k:02X}")] = zo[k]
            m[0x7A] = pz[0x7A]
            # line-172 byte of the previous display -> the NES flag (persists unless stepped)
            m[nes.g("_pc_r172")] = 1 if prev["po"][0x1AC] == 0xBD else 0
            m[nes.g("_rd_pad")] = 0x80 if fire else 0x00
            m[nes.g("_rd_porta")] = 0xFD if down else 0xFF
            c = nes.call("_pc_wheels")
            nes.cycles["wheels"] = max(nes.cycles["wheels"], c)
            n["frames"] += 1
            if m[0x7A] != zo[0x7A]:
                bad["wheel_7A"] += 1
            wy, r172 = m[nes.g("_pc_wy")], m[nes.g("_pc_r172")]
            p0 = bytearray(IMG[0x8CD9:0x8CD9 + 13])
            p0[2] = 0xBD if r172 else 0x3C
            src = 0x9400 | IMG[0x9626 + wy]
            p0[10:13] = IMG[src:src + 3]
            live0, live1 = r["po"][0x1AA:0x1B7], r["po"][0x2AA:0x2B7]
            if bytes(p0) != live0 or p1 != live1:
                bad["p0_rows"] += 1
                if len(ex) < 5:
                    ex.append(("rows", path.name, r["i"], bytes(p0).hex(), live0.hex()))
            x3f = r["zd"][0x3F]
            oam, pal, want_pal = run_car(nes, x3f, wy, r172, zo[0x42], a2n)
            if nes.pixels(oam) != model_px(live0, live1, x3f):
                bad["oam_pixels"] += 1
                if len(ex) < 5:
                    ex.append(("px", path.name, r["i"], x3f, oam.hex()))
            if any(oam[e] != 162 or (oam[e + 2] & 0x3F) != 2 for e in range(0, 12, 4) if oam[e] < 0xEF):
                bad["oam_y_attr"] += 1
            if pal != want_pal:
                bad["palette"] += 1
            prev = r
    rnd = random.Random(a.seed)
    for _ in range(a.fuzz):
        x3f, wy, r172, g42 = rnd.randrange(256), rnd.randrange(3), rnd.randrange(2), rnd.choice((0, 0x14, 0xC0))
        oam, pal, want_pal = run_car(nes, x3f, wy, r172, g42, a2n)
        p0 = bytearray(IMG[0x8CD9:0x8CD9 + 13])
        p0[2] = 0xBD if r172 else 0x3C
        src = 0x9400 | IMG[0x9626 + wy]
        p0[10:13] = IMG[src:src + 3]
        n["fuzz"] += 1
        if nes.pixels(oam) != model_px(bytes(p0), p1, x3f):
            bad["oam_pixels"] += 1
            if len(ex) < 8:
                ex.append(("fuzz", x3f, wy, r172, oam.hex()))
        if pal != want_pal:
            bad["palette"] += 1
    print(json.dumps({"checked": n, "mismatches": bad, "max_cycles": nes.cycles, "examples": ex}, indent=1))
    return 1 if any(bad.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
