#!/usr/bin/env python3
"""Host differential check of the GB/GBC driving HUD / horizon logic.

    python -I tools/gb_host_drive.py [--fuzz N] [--rebuild-nes]

Compiles src/gb/game/{steer,city,dials,message}.c (plus state/tables) with zig cc and compares each
function byte-exact with its reference on real trace states and seeded random states:

  gb_steer_input   vs the NES steer_input ($AADC-$AC74 + view_scroll) of src/nes/road_live.s, run
                   from the BUILT NES ROM in the host 6502 interpreter (tools/atari_traffic_model.Cpu)
  gb_city_step     vs the NES _rd_city (src/nes/city.s, bank 0) in the same interpreter
  gb_distance_step vs the NES _ds_distance (src/nes/dash.s)
  gb_city_colours  vs the NES _rd_city_col (VBI $BE70-$BECB); the _sky_col table is checked against
                   the generated tables_drive.c source bytes of the Atari image
  gb_dials_every   vs the NES _ds_every (timer tick skipped: $5D = 1, the flow module owns it)
  gb_dials_tail    vs the NES _ds_tail (ds_values; _ds_render stubbed with RTS)
  gb_msg_select    vs the validated model tools/atari_sound_model.py msg_index on the re_snd_*
                   capture VBI states and random states
  gb_horizon_w0    vs the w0 formula of the NES _rd_sky ($B??: 4*(LMS & $7FF) + 12 - fine)

The NES reference ROM is built from the current src/nes sources into build/gb_logic/nes_ref.nes
(never roms/): the shared roms/road_race.noi is overwritten by the GB build, so the check builds its
own copy with the same source order and flags as build.ps1.  Every record compares the whole output
state (all compared zero-page bytes, the high-RAM logic bytes, the display values); exit 1 on any
mismatch.

    --fuzz N    random states per function (default 12000)
    --rebuild-nes  force the NES reference build
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import struct
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import atari_sound_model as sndm  # noqa: E402
from atari_traffic_model import Cpu  # noqa: E402
from road_validate import load as road_load  # noqa: E402

BUILD = ROOT / "build" / "gb_logic"
GAME = ROOT / "src" / "gb" / "game"
NES_ROM = BUILD / "nes_ref.nes"
VECTORS = BUILD / "drive_vectors.bin"
EXE = BUILD / "host_drive.exe"
SENT = 0x07F0

PORTA = {"centre": 0xF, "up": 0xE, "down": 0xD, "left": 0xB, "right": 0x7,
         "upleft": 0xA, "upright": 0x6, "downleft": 0x9, "downright": 0x5}
STICKS = list(PORTA.values())


# --------------------------------------------------------------------------------------------------- builds
def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_drive.c"] + [GAME / n for n in (
        "steer.c", "city.c", "dials.c", "message.c", "state.c", "tables_road.c", "tables_drive.c")]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(GAME), *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def nes_sources() -> list[Path]:
    src_root = ROOT / "src"
    nes = src_root / "nes"
    gen = nes / "gen"
    files = [nes / "crt0.s", gen / "road_kernel.s"]
    files += sorted(p for p in nes.glob("*.s") if p.name not in ("crt0.s", "snd.s"))
    files += sorted(p for p in gen.glob("*.s") if p.name != "road_kernel.s")
    files += [nes / "snd.s"]
    files += sorted(src_root.glob("*.c"))
    files += sorted(p for p in nes.glob("*.c") if p.name != "testpat.c")
    return files


def build_nes_ref() -> None:
    lcc = ROOT / "gbdk" / "bin" / "lcc.exe"
    if not lcc.exists():
        raise SystemExit(f"lcc not found at {lcc}")
    obj_dir = BUILD / "nes_obj"
    obj_dir.mkdir(parents=True, exist_ok=True)
    cfg = BUILD / "cfg"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "chr_cfg.inc").write_text("CHR_BAND_BANK = 1\n", encoding="ascii")
    src_root = ROOT / "src"
    objs = []
    for p in nes_sources():
        rel = str(p.relative_to(src_root)).replace("\\", "_").replace("/", "_")
        obj = obj_dir / (rel.rsplit(".", 1)[0] + ".o")
        cmd = [str(lcc), "-mmos6502:nes", f"-I{src_root}", "-Wf--opt-code-size", f"-Wa-I{cfg}",
               "-DCHR_BAND_BANK=1", "-c", "-o", str(obj), str(p)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not obj.exists():
            print(r.stdout, r.stderr)
            raise SystemExit(f"NES ref compile failed: {p}")
        objs.append(str(obj))
    cmd = [str(lcc), "-mmos6502:nes", "-no-crt", "-Wl-j", "-Wl-m", "-Wl-b_ROADTAB=0xF000",
           "-Wl-b_SKYTAB=0xFA00", "-Wl-b_FIXHI=0xFB00", "-Wl-b_ROADINIT=0x8000", "-Wm-yo8",
           "-o", str(NES_ROM), *objs]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("NES ref link failed")
    bad = [ln for ln in (r.stdout + r.stderr).splitlines()
           if any(k in ln for k in ("Undefined", "ASlink-Warning", "ASlink-Error", "multiple definition"))]
    if bad:
        print("\n".join(bad[:10]))
        raise SystemExit("NES ref link warnings")


def ensure_nes_ref(force: bool) -> bool:
    """Build the NES reference ROM when missing or older than its sources.  Returns True if built."""
    noi = NES_ROM.with_suffix(".noi")
    if not force and NES_ROM.exists() and noi.exists():
        newest = max(p.stat().st_mtime for p in nes_sources())
        if NES_ROM.stat().st_mtime >= newest:
            return False
    t0 = time.time()
    print("building NES reference ROM (build/gb_logic/nes_ref.nes) ...")
    build_nes_ref()
    print(f"NES reference built in {time.time() - t0:.1f} s")
    return True


# --------------------------------------------------------------------------------------------------- NES host CPU
class NesCpu(Cpu):
    """No Atari hardware hooks: every address is plain memory (code/data at $D20A / $D300)."""

    def rd(self, a: int) -> int:
        return self.m[a]


def load_noi(path: Path) -> dict[str, int]:
    out = {}
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) == 3 and p[0] == "DEF":
            out[p[1]] = int(p[2], 16)
    return out


class NesRef:
    def __init__(self, rom_path: Path):
        rom = rom_path.read_bytes()
        nb = rom[4]
        prg = rom[16:16 + nb * 0x4000]
        self.mem0 = bytearray(0x10000)
        self.mem0[0x8000:0xC000] = prg[0:0x4000]                       # bank 0
        self.mem0[0xC000:0x10000] = prg[(nb - 1) * 0x4000:nb * 0x4000]  # fixed bank
        self.sym = load_noi(rom_path.with_suffix(".noi"))
        self.mem = bytearray(self.mem0)
        # Atari address -> NES symbol/raw address.  Low Atari zero page is remapped to NES symbols
        # g_XX; the Atari work area $78-$E5 stays at its own address; high-RAM logic bytes are named.
        self.amap: dict[int, int] = {}
        for name, addr in self.sym.items():
            if not name.startswith("g_"):
                continue
            h = name[2:]
            if len(h) == 2 and all(c in "0123456789abcdefABCDEF" for c in h):
                if int(h, 16) < 0x78:                 # Atari work area $78-$E5 stays raw on the NES
                    self.amap[int(h, 16)] = addr
            elif len(h) == 4 and all(c in "0123456789abcdefABCDEF" for c in h):
                if int(h, 16) >= 0x100:
                    self.amap[int(h, 16)] = addr
        for a, name in {0x0A0F: "g_hzlo", 0x0A10: "g_hzhi", 0xAC: "_ds_ac", 0x03: "_pump_beep",
                        0x8F10: "_ds_hposp3", 0x8F15: "_ds_hposm0"}.items():
            if name not in self.sym:
                raise SystemExit(f"NES symbol {name} missing from the .noi")
            self.amap[a] = self.sym[name]
        self.hr_names = ["g_BB22", "g_BB4F", "g_BBAB", "_ds_hposp3", "_ds_hposm0"]
        self.disp_every = ["_ds_v_blink", "_ds_v_lowfuel", "_ds_v_rpm0", "_ds_v_rpm1"]
        self.disp_tail = ["_ds_v_rpm", "_ds_v_mph"] + [f"_ds_v_timer{k}" for k in range(4)] + \
                         [f"_ds_v_odo{k}" for k in range(4)] + [f"_ds_v_mph{k}" for k in range(3)]
        for name in self.hr_names + self.disp_every + self.disp_tail + ["_rd_porta", "_rd_pad", "_rd_demo",
                                                                       "_tr_police_hold", "_ds_render",
                                                                       "_rd_city", "_rd_city_col", "_ds_distance",
                                                                       "_ds_every", "_ds_tail", "_rd_steer_begin"]:
            if name not in self.sym:
                raise SystemExit(f"NES symbol {name} missing from the .noi (rebuild the reference)")
        # steer_input is a local label: _rd_steer_begin is `lda _rd_frz / bne +3 / jsr steer_input`.
        b = self.sym["_rd_steer_begin"]
        if self.mem0[b + 5] != 0x20:
            raise SystemExit(f"no JSR at _rd_steer_begin+5 (${b + 5:04X})")
        self.steer_addr = self.mem0[b + 6] | self.mem0[b + 7] << 8
        # Fixed-bank stubs for the calls outside these modules: police_hold (traffic.c) and the
        # dashboard queue build (renderer).
        self.mem[self.sym["_tr_police_hold"]] = 0x60
        self.mem[self.sym["_ds_render"]] = 0x60

    def load(self, zp, hzlo: int, hzhi: int) -> None:
        m = self.mem
        for a in range(256):
            if a in self.amap and a < 0x100:
                m[self.amap[a]] = zp[a]
            elif 0x78 <= a <= 0xE5:
                m[a] = zp[a]
        m[self.sym["g_hzlo"]] = hzlo
        m[self.sym["g_hzhi"]] = hzhi

    def hr_load(self, hr) -> None:
        for name, v in zip(self.hr_names, hr):
            self.mem[self.sym[name]] = v

    def hr_read(self) -> list[int]:
        return [self.mem[self.sym[n]] for n in self.hr_names]

    def zero_disp(self) -> None:
        for n in self.disp_every + self.disp_tail:
            self.mem[self.sym[n]] = 0

    def read(self, in_zp) -> bytes:
        zp = bytearray(in_zp)
        m = self.mem
        for a in range(256):
            if a in self.amap and a < 0x100:
                zp[a] = m[self.amap[a]]
            elif 0x78 <= a <= 0xE5:
                zp[a] = m[a]
        return bytes(zp)

    def call(self, addr: int, a: int = 0, x: int = 0, y: int = 0) -> NesCpu:
        cpu = NesCpu(self.mem)
        cpu.sp = 0xFD
        cpu.a, cpu.x, cpu.y = a, x, y
        r = SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        cpu.run(addr, {SENT}, limit=100000)
        if cpu.pc != SENT:
            raise RuntimeError(f"NES routine did not return (pc={cpu.pc:04X})")
        return cpu


# --------------------------------------------------------------------------------------------------- vector builder
def bcd(n: int) -> int:
    return ((n // 10) << 4) | (n % 10)


class Check:
    def __init__(self, nes: NesRef):
        self.nes = nes
        self.recs: list[bytes] = []
        self.count = Counter()
        self.cov = {k: Counter() for k in ("steer", "city", "every", "tail", "dist", "msg", "colour")}

    def add(self, kind: int, zp: bytes, hr, hz, inputs, exp) -> None:
        self.recs.append(bytes([kind]) + bytes(zp) + bytes(hr) + bytes(hz) + bytes(inputs) + bytes(exp))
        self.count[kind] += 1

    # ---- NES-backed cases ------------------------------------------------------------
    def steer(self, zp, hz, hr, porta: int, demo: int, cov=None) -> None:
        n = self.nes
        zp = bytearray(zp)
        n.load(zp, hz[0], hz[1])
        n.hr_load(hr)
        n.mem[n.sym["_rd_porta"]] = 0xF0 | (porta & 0x0F)
        n.mem[n.sym["_rd_demo"]] = 1 if demo else 0
        n.call(n.steer_addr)
        exp = n.read(zp) + bytes(n.hr_read()) + bytes((n.mem[n.sym["g_hzlo"]], n.mem[n.sym["g_hzhi"]]))
        self.add(0, zp, hr, hz, (porta, demo), exp)
        if cov is not None:
            c = self.cov["steer"]
            c["vectors"] += 1
            c["speed0"] += zp[0x5F] == 0
            c["skid"] += zp[0x69] != 0
            c["snow"] += bool(zp[0x77] & 0x40)
            c["near_curve"] += bool(zp[0x5E] & 0x40)
            c["far_curve"] += bool(zp[0x5E] & 0x30)
            c["edge_flags"] += bool(zp[0x28] & 0xC0)
            c["city_near"] += bool(zp[0x34] & 0x80)
            c["tune"] += zp[0x5D] != 0
            c["demo_or_auto"] += bool(demo or not (zp[0x5C] & 0x80))

    def city(self, zp, hz, hr, demo: int, cov=None) -> None:
        n = self.nes
        zp = bytearray(zp)
        if demo:
            exp = bytes(zp) + bytes(hr) + bytes(hz)      # C contract: no change on attract frames
        else:
            n.load(zp, hz[0], hz[1])
            n.hr_load(hr)
            n.call(n.sym["_rd_city"])
            exp = n.read(zp) + bytes(n.hr_read()) + bytes((n.mem[n.sym["g_hzlo"]], n.mem[n.sym["g_hzhi"]]))
        self.add(1, zp, hr, hz, (1 if demo else 0,), exp)
        if cov is not None:
            c = self.cov["city"]
            c["vectors"] += 1
            c["player"] += bool(zp[0x5C] & 0x80)
            c["below_130"] += zp[0x3A] < 0x13
            c["hz_switch"] += zp[0x3A] < 0x13 and hz[0] < 0x16 and hz[1] == 0x20
            c["dist_zero_arrival"] += (zp[0x39] | zp[0x3A]) == 0 and bool(zp[0x5C] & 0x80)
            c["speed_player"] += bool((zp[0x5F] & zp[0x5C]) != 0)
            c["skyline_up"] += hz[1] >= 0x24
            c["straight"] += (zp[0x5E] & 0xF8) == 0

    def colour(self, zp, hz, hr, p0: int, p1: int, p2: int, cov=None) -> None:
        n = self.nes
        n.load(zp, hz[0], hz[1])
        n.hr_load(hr)
        cpu = n.call(n.sym["_rd_city_col"], a=p0, x=p1, y=p2)
        self.add(2, zp, hr, hz, (p0, p1, p2), (cpu.a, cpu.x, cpu.y))
        if cov is not None:
            c = self.cov["colour"]
            c["vectors"] += 1
            c["skyline_rows_set"] += zp[0x33] != 8
            c["fog"] += zp[0x30] == 0x0E and zp[0x33] != 8
            c["day"] += zp[0x33] != 8 and zp[0x30] != 0x0E and zp[0x42] not in (0, 6)
            c["night"] += zp[0x33] != 8 and zp[0x30] != 0x0E and zp[0x42] in (0, 6)

    def every(self, zp, hz, hr, fire: int, cov=None) -> None:
        n = self.nes
        zp = bytearray(zp)
        zp[0x5D] = 1                                    # skip the flow-owned timer tick in the NES asm
        n.load(zp, hz[0], hz[1])
        n.hr_load(hr)
        n.zero_disp()
        n.mem[n.sym["_rd_pad"]] = 0x80 if fire else 0
        n.call(n.sym["_ds_every"])
        disp = [n.mem[n.sym[name]] for name in n.disp_every]
        exp = n.read(zp) + bytes(n.hr_read()) + bytes((n.mem[n.sym["g_hzlo"]], n.mem[n.sym["g_hzhi"]])) + bytes(disp)
        self.add(3, zp, hr, hz, (1 if fire else 0,), exp)
        if cov is not None:
            c = self.cov["every"]
            c["vectors"] += 1
            c["burn_tick"] += bool(zp[0x5C] & 0x80) and not (zp[0x20] & 0x40) and zp[0x5F] != 0 \
                and not (zp[0x02] & 0x1F)
            c["overrev_inputs"] += zp[0xAC] < 0x1B and bool(fire) and zp[0x1F] < 3 and not (zp[0x19] & 0x80)
            c["blown"] += (zp[0x19] & 0x7F) == 0x7F and zp[0xAC] < 0x1B and bool(fire) and zp[0x1F] < 3
            c["pushing"] += bool(zp[0x1B] & 0x80)
            c["low_fuel"] += bool(zp[0x5C] & 0x80) and zp[0x23] < 8 and not (zp[0x02] & 8)
            c["radar_light"] += bool(zp[0x17] & 0x80) and bool(zp[0x02] & 2)
            c["pump"] += bool(zp[0x20] & 0x40)

    def tail(self, zp, hz, hr, cov=None) -> None:
        n = self.nes
        zp = bytearray(zp)
        n.load(zp, hz[0], hz[1])
        n.hr_load(hr)
        n.zero_disp()
        n.call(n.sym["_ds_tail"])
        disp = [n.mem[n.sym[name]] for name in n.disp_tail]
        exp = n.read(zp) + bytes(n.hr_read()) + bytes((n.mem[n.sym["g_hzlo"]], n.mem[n.sym["g_hzhi"]])) + bytes(disp)
        self.add(4, zp, hr, hz, (), exp)
        if cov is not None:
            c = self.cov["tail"]
            c["vectors"] += 1
            c["parity_run"] += bool(zp[0x2F] & 0x80)
            c["timer_digits"] += bool(zp[0x2F] & 0x80) and bool(zp[0x5C] & 0x80)

    def distance(self, zp, hz, hr, cov=None) -> None:
        n = self.nes
        zp = bytearray(zp)
        n.load(zp, hz[0], hz[1])
        n.hr_load(hr)
        n.call(n.sym["_ds_distance"])
        exp = n.read(zp) + bytes(n.hr_read()) + bytes((n.mem[n.sym["g_hzlo"]], n.mem[n.sym["g_hzhi"]]))
        self.add(6, zp, hr, hz, (), exp)
        if cov is not None:
            c = self.cov["dist"]
            c["vectors"] += 1
            c["step_runs"] += bool(zp[0x5F] & zp[0x5C])
            c["extra_mile_speed"] += bool(zp[0x5F] & zp[0x5C] & 0x60)

    def msg(self, zp, hz, hr, cov=None) -> None:
        vals = {i: zp[i] for i in range(256)}
        exp = sndm.msg_index(vals)
        if exp == "attract":
            exp = 14
        exp = int(exp)
        self.add(5, zp, hr, hz, (0,), (exp,))
        if cov is not None:
            c = self.cov["msg"]
            c["vectors"] += 1
            c[f"idx{exp}"] += 1
        self.add(5, zp, hr, hz, (1,), (14,))            # demo = 1: attract line

    def w0(self, zp, hz, hr) -> None:
        lms = ((hz[1] & 7) << 8) | hz[0]
        w = ((lms << 2) + 12 - (zp[7] & 7)) & 0xFFFF
        self.add(7, zp, hr, hz, (), (w & 0xFF, w >> 8))


# --------------------------------------------------------------------------------------------------- state helpers
def parse_in(s: str) -> tuple[int, bool]:
    fire = s.endswith("+F")
    return PORTA.get(s[:-2] if fire else s, 0xF), fire


def fill_watch(zp, watch, rec) -> None:
    for i, w in enumerate(watch):
        a = int(w[1:], 16)
        if a < 0x100:
            zp[a] = rec["v"][i]


def pub(x: int) -> bytes:
    return bytes.fromhex(f"{x:02x}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fuzz", type=int, default=12000)
    ap.add_argument("--rebuild-nes", action="store_true")
    ap.add_argument("--no-nes", action="store_true", help="skip the NES-asm reference (debug only)")
    args = ap.parse_args()
    compile_c()
    ensure_nes_ref(args.rebuild_nes)
    nes = NesRef(NES_ROM)
    # the NES skyline colour table must be the generated tables_drive source bytes
    sky = bytes(nes.mem0[nes.sym["_sky_col"]:nes.sym["_sky_col"] + 150])
    img = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()
    assert sky == img[0x4592:0x4592 + 25] + img[0x45AB:0x45AB + 25] + img[0x45C4:0x45C4 + 25] + \
        img[0x45DD:0x45DD + 25] + img[0x45F6:0x45F6 + 25] + img[0x460F:0x460F + 25], "NES _sky_col vs Atari tables"
    ck = Check(nes)
    rng = random.Random(0xD21EC7)
    T = time.time()
    print(f"NES steer_input at ${nes.steer_addr:04X}; city ${nes.sym['_rd_city']:04X}; "
          f"city_col ${nes.sym['_rd_city_col']:04X}; ds_distance ${nes.sym['_ds_distance']:04X}; "
          f"ds_every ${nes.sym['_ds_every']:04X}; ds_tail ${nes.sym['_ds_tail']:04X}")

    # ---- real road traces (zg at $AF85 + horizon LMS from the DL) ----------------------------
    n_road = 0
    for path in sorted((ROOT / "tests" / "data").glob("road_trace_*.json.gz")):
        doc = road_load(path)
        for f in doc["frames"]:
            zg = bytes.fromhex(f["zg"])
            dl = bytes.fromhex(f["dl"])
            hz = (dl[0x0F], dl[0x10])
            hr = [0, 0, 0, 0, 0]
            ck.steer(zg, hz, hr, rng.choice(STICKS), 0)
            ck.city(zg, hz, hr, 0)
            ck.w0(zg, hz, hr)
            if n_road % 2 == 0:
                ck.every(zg, hz, hr, rng.random() < 0.5)
                ck.tail(zg, hz, hr)
                ck.distance(zg, hz, hr)
            if n_road % 4 == 0:
                ck.colour(zg, hz, hr, rng.randrange(256), rng.randrange(256), rng.randrange(256))
            n_road += 1
    print(f"road traces: {n_road} frames")

    # ---- live skyline approach logs (LMS, $33/$34, distance, road, speed ...) ----------------
    n_app = 0
    for path in sorted((ROOT / "tests" / "data").glob("re_skyline_approach_*.json.gz")):
        doc = json.loads(gzip.decompress(path.read_bytes()))
        fields = doc["log_fields"]
        logs = doc["log"]
        stride = max(1, len(logs) // 800)
        for k in range(0, len(logs), stride):
            vals = bytes.fromhex(logs[k])
            zp = bytearray(256)
            for name, v in zip(fields, vals):
                if name.startswith("$"):
                    zp[int(name[1:], 16)] = v
            hz = (vals[1], vals[0])                     # lms_lo, lms_hi
            hr = [0, 0, 0, 0, 0]
            ck.steer(zp, hz, hr, rng.choice(STICKS), 0)
            ck.city(zp, hz, hr, 0)
            ck.tail(zp, hz, hr)
            ck.every(zp, hz, hr, False)
            n_app += 1
    print(f"skyline approach states: {n_app}")

    # ---- live Atari skyline-approach captures: city horizon colours + first-rise LMS -----------
    atari_img = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()
    n_col = n_rise = 0
    for path in sorted((ROOT / "tests" / "data").glob("re_skyline_approach_*.json.gz")):
        doc = json.loads(gzip.decompress(path.read_bytes()))
        city = doc["to"]
        terr = int(doc["terrain"].lstrip("$"), 16)
        for frame, x13, a, y, g33, g42 in doc["colour_writes"]["log"]:
            if g33 == 8:
                continue                          # normal horizon colours (not the city path)
            if terr == 0x0E:
                exp = (4, 4, 4)
            elif g42 not in (0, 6):
                exp = (atari_img[0x4592 + city], atari_img[0x45AB + city], atari_img[0x45C4 + city])
            else:
                exp = (atari_img[0x45DD + city], atari_img[0x45F6 + city], atari_img[0x460F + city])
            n_col += 1
            if (x13, a, y) != exp:
                raise SystemExit(f"city colour capture mismatch {path.name} frame {frame}: {(x13, a, y)} != {exp}")
        for r in doc["rise_steps"]:
            n_rise += 1
            exp = (0x4E - (int(r["$7C"].lstrip("$"), 16) >> 2)) & 0xFF
            if int(r["new_lo"].lstrip("$"), 16) != exp:
                raise SystemExit(f"rise LMS capture mismatch {path.name}: {r}")
    print(f"Atari skyline-approach captures: {n_col} city horizon colour writes, {n_rise} first-rise LMS steps match")

    # ---- per-frame RE drive traces: watched state of frame k-1 + input of frame k -------------
    n_re = 0
    for path in sorted((ROOT / "tests" / "data").glob("re_steer*.json")):
        d = json.loads(path.read_text())
        fr = d["frames"]
        for p, r in zip(fr, fr[1:]):
            zp = bytearray(256)
            fill_watch(zp, d["watch"], p)
            zp[0x5C] = 0xFF
            zp[0x5D] = 0
            porta, fire = parse_in(r["in"])
            hz = (0x67, 0x22)
            ck.steer(zp, hz, [0, 0, 0, 0, 0], porta, 0)
            n_re += 1
    for path in sorted((ROOT / "tests" / "data").glob("re_dials*.json")):
        d = json.loads(path.read_text())
        fr = d["frames"]
        for p, r in zip(fr, fr[1:]):
            zp = bytearray(256)
            fill_watch(zp, d["watch"], p)
            hr = [0, 0, 0, 0, 0]
            for i, w in enumerate(d["watch"]):
                a = int(w[1:], 16)
                if a in (0xBB22, 0xBB4F, 0xBBAB):
                    hr[("0xBB22", "0xBB4F", "0xBBAB").index(f"0x{a:04X}")] = p["v"][i]
            zp[0x5C] = 0xFF
            zp[0x5D] = 0
            zp[0x2F] = rng.choice([0x00, 0x80])
            zp[0x37] = bcd(rng.randrange(100))
            zp[0x38] = bcd(rng.randrange(4))
            zp[0x39] = bcd(rng.randrange(100))
            zp[0x3A] = bcd(rng.randrange(100))
            zp[0x6C] = bcd(rng.randrange(100))
            porta, fire = parse_in(r["in"])
            ck.tail(zp, (0, 0), hr)
            ck.every(zp, (0, 0), hr, fire)
            n_re += 1
    for path in sorted((ROOT / "tests" / "data").glob("re_speed_*.json.gz")):
        d = json.loads(gzip.decompress(path.read_bytes()))
        fr = d["frames"]
        for p, r in zip(fr, fr[1:]):
            zp = bytearray(256)
            fill_watch(zp, d["watch"], p)
            zp[0x5C] = 0xFF
            zp[0x5D] = 0
            porta, fire = parse_in(r["in"])
            ck.steer(zp, (0x67, 0x22), [0, 0, 0, 0, 0], porta, 0)
            ck.city(zp, (0x67, 0x22), [0, 0, 0, 0, 0], 0)
            ck.every(zp, (0, 0), [0, 0, 0, 0, 0], fire)
            n_re += 1
    print(f"RE drive trace frames: {n_re}")

    # ---- sound captures: message selection on the VBI states (model) --------------------------
    n_snd = 0
    for path in sorted((ROOT / "tests" / "data").glob("re_snd_*.json")):
        d = json.loads(path.read_text())
        if "zp" not in d or "frames" not in d:
            continue
        zp_addrs = [int(x, 16) for x in d["zp"]]
        for f in d["frames"]:
            if "vbi" not in f:
                continue
            vals = bytes.fromhex(f["vbi"])
            zp = bytearray(256)
            for a, v in zip(zp_addrs, vals):
                zp[a] = v
            ck.msg(zp, (0, 0), [0, 0, 0, 0, 0])
            n_snd += 1
    print(f"sound capture VBI states (message model): {n_snd}")

    # ---- seeded random states ----------------------------------------------------------------
    N = args.fuzz
    for i in range(N):                                       # steer
        zp = bytearray(rng.randrange(256) for _ in range(256))
        zp[0x5F] = rng.choice([0, 1, 2, 8, 0x10, 0x40, 0x57, 0x58, 0x59, 0x77, 0x78, rng.randrange(0x79)])
        zp[0x5E] = rng.choice([0, 0x40 | rng.randrange(0x40), 0x80 | rng.randrange(0x40),
                               0xC0 | rng.randrange(0x40), rng.randrange(256)])
        zp[0x69] = rng.choice([0, 0, 0, 0x10, 0x10, rng.randrange(256)])
        zp[0x77] = rng.choice([0, 0, 0x40, 0x40, rng.randrange(256)])
        zp[0x28] = rng.choice([0, 0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        zp[0x34] = rng.choice([0, 0x80, rng.randrange(256)])
        zp[0x5C] = rng.choice([0, 0xFF, 0x7F, 0x80, rng.randrange(256)])
        zp[0x5D] = rng.choice([0, 0, 0, 1])
        zp[0x27] = rng.choice([0, 0, 0xFF, 0xFE, rng.randrange(256)])
        zp[0x3F] = rng.randrange(256)
        zp[0x26] = (zp[0x3F] + rng.choice([-5, -4, -1, 0, 1, 3, 4, 5, rng.randrange(-128, 128)])) & 0xFF
        porta = rng.randrange(16)
        zp[0xCA] = rng.choice([(porta << 4) & 0xFF, rng.randrange(256)])
        zp[0x5A] = rng.choice([0x7F, 0xFF, rng.randrange(256)])
        zp[0x07] = rng.choice([0, 7, rng.randrange(256)])
        zp[0x6D] = rng.choice([0, 0xFF, rng.randrange(256)])
        zp[0x31] = rng.choice([0, 0xFF, rng.randrange(256)])
        hz = (rng.choice([rng.randrange(256), rng.randrange(0x60, 0x6E), 0x62, 0x67, 0x6D, 0x14, 0x16, 0x36]),
              rng.choice([rng.randrange(256), 0x1F, 0x20, 0x23, 0x24, 0x25, 0x27, 0x3F]))
        ck.steer(zp, hz, [rng.randrange(256) for _ in range(5)], porta, 1 if rng.random() < 0.15 else 0,
                 cov=ck.cov["steer"])
    for i in range(N):                                       # city
        zp = bytearray(rng.randrange(256) for _ in range(256))
        zp[0x3A] = bcd(rng.choice([0, rng.randrange(100), rng.randrange(17, 22), 10, 11, 12, 13, 14, 16,
                                   18, 19, 20, 21, rng.randrange(19, 32)]))
        zp[0x39] = bcd(rng.choice([0, 1, rng.randrange(100), rng.randrange(64, 96)]))
        zp[0x6C] = bcd(rng.choice([0, 99, rng.randrange(100)]))
        zp[0x5C] = rng.choice([0xFF, 0xFF, 0x7F, 0x80, 0])
        zp[0x5D] = rng.choice([0, 0, 0, 1])
        zp[0x5F] = rng.choice([0, 1, 2, 0x10, 0x40, 0x5F, 0x60, 0x77, 0x78, rng.randrange(0x79)])
        zp[0x34] = rng.choice([0, 0x80, rng.randrange(256)])
        zp[0x33] = rng.choice([0, 2, 2, 3, 4, 5, 6, 8, 8, rng.randrange(256)])
        zp[0x5E] = rng.choice([0, 0, 0x07, 0x17, 0x47, 0x87, rng.randrange(256)])
        zp[0x1A] = rng.choice([0, 1, 2, 3, 0xFF])
        zp[0x1B] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        zp[0x20] = rng.choice([0, 0x80, 0x40, rng.randrange(256)])
        zp[0x7C] = rng.choice([0, rng.randrange(0x40), rng.randrange(256)])
        hz = (rng.choice([rng.randrange(256), 0x14, 0x15, 0x16, 0x36, 0x56, 0x67, 0x62, 0x6D]),
              rng.choice([rng.randrange(256), 0x1F, 0x20, 0x24, 0x25, 0x27]))
        ck.city(zp, hz, [rng.randrange(256) for _ in range(5)], 1 if rng.random() < 0.08 else 0,
                cov=ck.cov["city"])
    for i in range(N):                                       # dials every
        zp = bytearray(rng.randrange(256) for _ in range(256))
        zp[0x5D] = rng.choice([0, 0, 0, 1, 2])
        zp[0x02] = rng.choice([0, rng.randrange(256), 0x1F, 0x20, 0x02, 0x08])
        zp[0xAC] = rng.choice([0, 0x1A, 0x1B, 0x40, 0x41, 0x54, 0x55, rng.randrange(256)])
        zp[0x19] = rng.choice([0, 0, 0x7E, 0x7F, 0x80, 0x81, 0xFF, rng.randrange(256)])
        zp[0x1F] = rng.choice([0, 1, 2, 3, rng.randrange(4)])
        zp[0x1D] = rng.choice([0, 1, rng.randrange(256)])
        zp[0x23] = rng.choice([0, 1, 7, 8, 9, 10, 11, 0x28, 0x29, 0x2A, rng.randrange(0x2B)])
        zp[0x17] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        zp[0x5C] = rng.choice([0, 0xFF, 0x7F, 0x80])
        zp[0x5F] = rng.choice([0, 1, 2, 0x10, 0x5F, 0x60, 0x78, rng.randrange(0x79)])
        zp[0x1B] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        zp[0x20] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        zp[0x37] = rng.choice([0, rng.randrange(256)])
        zp[0x38] = rng.choice([0, rng.randrange(256)])
        hr = [rng.choice([0x54 - zp[0xAC] & 0xFF, rng.randrange(256)]), rng.randrange(256), rng.randrange(256),
              rng.choice([0, 0x40, 0xC2]), rng.choice([0, 0xC2])]
        ck.every(zp, (rng.randrange(256), rng.randrange(256)), hr, 1 if rng.random() < 0.4 else 0,
                 cov=ck.cov["every"])
    for i in range(N):                                       # dials tail
        zp = bytearray(rng.randrange(256) for _ in range(256))
        zp[0x2F] = rng.choice([0x80, 0x80, 0x80, 0x00])
        zp[0x5C] = rng.choice([0xFF, 0xFF, 0x7F, 0])
        zp[0x37] = bcd(rng.randrange(100))
        zp[0x38] = bcd(rng.randrange(100))
        zp[0x39] = bcd(rng.randrange(100))
        zp[0x3A] = bcd(rng.randrange(100))
        zp[0x6C] = bcd(rng.randrange(100))
        zp[0x3E] = rng.choice([0, 0x80, rng.randrange(256)])
        zp[0x5F] = rng.choice([0, 1, 0x31, 0x32, 0x33, 0x63, 0x64, 0x65, 0x77, 0x78, rng.randrange(0x79)])
        zp[0x1B] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        hr = [rng.choice([0, 0x54, rng.randrange(0x55), rng.randrange(256)]),
              rng.choice([0, 0x24, 0x23, 0x12, 0x11, rng.randrange(0x25), rng.randrange(256)]),
              rng.choice([0, 0x2B, 0x2A, 0x16, 0x15, rng.randrange(0x2C), rng.randrange(256)]),
              0, 0]
        ck.tail(zp, (0, 0), hr, cov=ck.cov["tail"])
        ck.distance(zp, (0, 0), [0, 0, 0, 0, 0], cov=ck.cov["dist"])
    for i in range(N // 2):                                  # distance step only
        zp = bytearray(rng.randrange(256) for _ in range(256))
        zp[0x5F] = rng.choice([0, 1, 2, 0x10, 0x40, 0x5F, 0x60, 0x77, 0x78, rng.randrange(0x79)])
        zp[0x5C] = rng.choice([0xFF, 0x7F, 0x80, 0])
        zp[0x39] = bcd(rng.choice([0, 1, 99, rng.randrange(100)]))
        zp[0x3A] = bcd(rng.choice([0, 1, 99, rng.randrange(100)]))
        zp[0x6C] = bcd(rng.choice([0, 99, rng.randrange(100)]))
        ck.distance(zp, (0, 0), [0, 0, 0, 0, 0], cov=ck.cov["dist"])
    for i in range(N):                                       # message selection (model)
        zp = bytearray(256)
        zp[0x5C] = rng.choice([0, 0xFF, 0x7F, 0x80])
        zp[0x5D] = rng.choice([0, 0, 1, 2])
        zp[0x17] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        zp[0x5F] = rng.choice([0, 0, 1, 2, rng.randrange(256)])
        zp[0x76] = rng.choice([0, 0, 1, rng.randrange(256)])
        zp[0x15] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        zp[0x20] = rng.choice([0, 0x40, 0x41, 1, 0x80, 0x81, 0xC0, rng.randrange(256)])
        zp[0x3A] = rng.choice([0, 0, 1, 2, 0x10, 0x11, 0x12, 0x13, 0x14, 0x20, 0x21, 0x22, 0x30, 0x31,
                               rng.randrange(256)])
        zp[0x1A] = rng.choice([0, 1, 2, 3, rng.randrange(256)])
        zp[0x1B] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        zp[0x23] = rng.choice([0, 0, 1, 8, 9, 10, 11, 0x2A, rng.randrange(256)])
        ck.msg(zp, (0, 0), [0, 0, 0, 0, 0], cov=ck.cov["msg"])
    for i in range(N):                                       # city colours
        zp = bytearray(rng.randrange(256) for _ in range(256))
        zp[0x33] = rng.choice([8, 8, 2, 4, 6, 0, 3, rng.randrange(256)])
        zp[0x30] = rng.choice([0x0E, 0x0D, 0x0C, 8, 9, 0x0A, 0x0B, rng.randrange(256)])
        zp[0x3D] = rng.randrange(25)                     # city_to 0..24 (table index in the game)
        zp[0x42] = rng.choice([0, 6, 1, 2, 0x0D, rng.randrange(256)])
        ck.colour(zp, (0, 0), [0, 0, 0, 0, 0], rng.randrange(256), rng.randrange(256), rng.randrange(256),
                  cov=ck.cov["colour"])
    for i in range(N // 2):                                  # horizon w0
        zp = bytearray(rng.randrange(256) for _ in range(256))
        hz = (rng.randrange(256), rng.choice([0x20, 0x22, 0x24, 0x25, 0x26, 0x27, rng.randrange(256)]))
        ck.w0(zp, hz, [0, 0, 0, 0, 0])

    kinds = {0: "steer", 1: "city", 2: "city_col", 3: "every", 4: "tail", 5: "msg", 6: "distance", 7: "w0"}
    print(f"vectors: {len(ck.recs)} records ({time.time() - T:.1f} s): " +
          ", ".join(f"{kinds[k]} {ck.count[k]}" for k in sorted(ck.count)))
    with open(VECTORS, "wb") as fh:
        fh.write(b"GBD1" + struct.pack("<I", len(ck.recs)))
        fh.write(b"".join(ck.recs))
    for name, c in ck.cov.items():
        if c:
            print(f"  coverage {name}: " + ", ".join(f"{k} {v}" for k, v in sorted(c.items())))
    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("DRIVE HOST CHECK FAILED")
        return 1
    print("DRIVE HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
