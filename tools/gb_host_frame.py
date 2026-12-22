#!/usr/bin/env python3
"""Host differential check of the GB/GBC driving-frame composition.

    python -I tools/gb_host_frame.py [--fuzz N] [--seq N] [--seqlen K] [--traces N] [--coll N] [--rebuild-nes]

Compiles src/gb/game/drive_frame.c + the modules of the driving frame (speed, collision, collide,
city, steer, traffic, road, dials, pump, roadside_place, sprites, race/flow/map) with zig cc into
build/gb_logic/host_frame.exe and runs the composite gb_drive_frame_logic() against the NES
_rd_frame drive portion (src/nes/road_live.s, the _rd_frame body around lines 190-276) in the
built NES reference ROM (build/gb_logic/nes_ref.nes, the same ROM tools/gb_host_drive.py builds)
in the host 6502 interpreter (tools/atari_traffic_model.Cpu).

Reference frame (the NES routines driven in the _rd_frame order; the platform parts of _rd_frame
- pad/map/pause, the flow timer check (mode 3), the $02 increment and the $2F toggle - are the
platform's job and are already reflected in the vector state):

    _rd_frz = g_map_pend | $5D; $CA = porta<<4; $11 countdown; $5A:$5B RNG step
    if (!_rd_frz):
        $A9 = $AA = $5F   (Atari A2EB-A2EF; the NES coll.s keeps these in statics, the GB
                           collision.c reads ZP $A9/$AA like the Atari)
        _rd_speed         (bank 0; _coll_call -> bank 5, its latch stores _coll_0F/_coll_10 are
                           fed the GB's gb_coll_latches() booleans: the NES has no ZP $0F/$10)
        _rd_city          (unless _rd_demo)
        steer_input       (falls into _tr_police_hold)
    if (!g_map_pend): _rd_curve    (count/objects/curve_step/scene_colours; own $5D gate)
    if (g_map_pend or !_rd_frz):
        if odd: _atari_geometry
        _rd_car_x; if odd: dec $09
    if (!_rd_frz): _ds_every       (includes the $A9C1-$A9D4 timer tick)
    if ($20 & $40): _pump_call(0)  (not gated by _rd_frz, as the NES)
    if (!_rd_frz or g_map_pend):
        if odd: rd_markings, _tr_hazard_attr
        else:   _atari_geometry (the GB even path is the full pass; the NES D33 _rd_even_geo /
                _rd_top_x reuse is not ported), _atari_accumulate,
                (!_rd_frz) _tr_roadside, _rs_place_call, ($5D == 0) _pump_call(1)
    if (!_rd_frz): _pc_wheels
    _ds_tail           (_ds_render stubbed to RTS, the renderer queue is platform)

_NOT_ in the reference/composite (platform or renderer): _rd_jk_build (the GB renderer derives its
pairs itself and gb_road_pair_a0 is unused), _rd_sky (the GB renderer derives the horizon from
g_hzlo/g_hzhi/$07/$33, which are compared), _snd_frame_call, msg_select, gb_oam_build.

Mapping notes (the GB keeps whole Atari work-area bytes $78-$E5/$F5-$FB at the same addresses):
$79 is the NES g_79 hour (not raw), $FC is g_FC; $0A is the Atari band page $14, which the NES
keeps as the pointer high byte g_0A = _T1400>>8 and is excluded; $AC is the rpm byte, which the
NES keeps in _ds_ac (the raw $AC stays the Atari/NES projection/accumulator scratch); $74 is
g_tod74 and $03 is _pump_beep.  The SIZEM pair $9F58/$9F59 is one NES variable g_9F58 (the GB
mirrors it in g_9F58 and g_9F59).

Collision latches: the C harness first calls gb_coll_latches() on the frame-start state (emit
mode, latches[0..1]); the Python passes the booleans into the NES _coll BSS stores, so the NES
decision runs with exactly the GB latches (the latch logic itself is checked by
tests/host_gb_sprites.ps1 against the live Atari $0F/$10 captures).  The NES's own hit_car/hit_rs
result is captured as a cross-check count only.  The latches' frame-start placement is what this
check verifies: the vector's latches come from the frame-start state, not from the composite.

Compared after the frame: the mapped Atari zero page (220 bytes; see UNMAPPED), g_hzlo/g_hzhi,
g_BB22/g_BB4F/g_BBAB, g_8F10/_ds_hposp3, g_8F15/_ds_hposm0, g_BDB6, g_ADD3/g_ADD4, g_9F58 and the
g_9F59 mirror, the sprite state (g_spr_rs_dst/_rs_dst, g_spr_r172/_pc_r172,
g_spr_wheel_y/_pc_wy), the 8 POKEY bytes (g_snd_pk/_snd_pk), the 17 dashboard values
(gb_dv_* / _ds_v_*), plus the latches ($0F/$10 unchanged after the frame, or unchanged from the
input on frozen frames where gb_coll_latches is not called).

Known deviations (all reported; the expected-record C check masks exactly these and the Python
compare counts them, other mismatches fail):
  * tune frames (g_map_pend == 0, $5D != 0): the NES still calls _rd_curve, whose header zeroes
    $FC/$A8 and recomputes the object count $C2 before it returns at $ACFC; the GB
    gb_traffic_object_step() bundles that header with police_hold, which the NES skips on frozen
    frames, so the composite does not call it on tune frames -> $C2/$FC/$A8 stale (gap_*).
  * $27: speed.c gb_car_x() inverts the steering-mask byte vs Atari $B197-$B1D5 / NES
    _rd_car_x (player game should give $FF, attract 0; the clamp conditions are inverted too).
    BUG in speed.c (not owned by this work); the disk steering mask matters next frame.  The
    compare counts it (gap_27_gb_car_x) and still compares $3F/$29.
  * $7A/r172/wheel_y: sprites.c gb_sprites_wheels() tests `fire &&` where Atari $B50A-$B518 / NES
    _pc_wheels test A NOT pressed (attract, stick down, no fire -> wheel frozen at 0).  BUG in
    sprites.c; tools/gb_host_sprites.py ref_wheel() has the same inversion, so its wheel check did
    not catch it.  The compare verifies the C ran the (inverted) rule with gb_wheel_model() and
    counts the divergence (gap_wheel_fire_*), requiring the model match so a wiring error fails.
  * $A7 is excluded from the compared bytes: it is shared Atari work-area scratch (scene hour
    flag, markings mask, city/steer temp, speed sound distortion); the GB keeps the functional
    effects ($42/$77/$2B, _snd_pk) but not every raw scratch write.  The module checks cover
    the functional uses.

Composite workarounds for module-split collisions (in drive_frame.c, documented there):
  * ZP($AC) is both the rpm (speed.c -> gb_dials_every/renderer) and the Atari/NES road
    projection/accumulator scratch; the NES separates them (_ds_ac vs raw $AC).  The composite
    saves the rpm after speed/city/steer/curve/geometry and restores it before gb_dials_every and
    at frame end, so the compared $AC is the rpm and the raw scratch is discarded.
  * gb_speed_body() ends with the $A8CA overrev block that gb_dials_every() also starts with (the
    NES _rd_speed has no A8CA; _ds_every does).  The composite saves/restores $19/$03/g_8F10
    around gb_speed_body(), so the block runs once at the dashboard (and its $03 blown-beep write
    happens, which the speed.c copy lacks).

Vectors: Atari trace snapshots (road_trace_* zero page at $AF85; re_traffic_* zero page +
high-RAM bytes at $AF85; re_speed_* watched bytes over a base state), collision-display states
from the re_sprites_/re_coll_ captures (ZP snapshot + derived sprite state, preferring live latch
hits), seeded random and crafted states biased to the branch rules (terrain $30 8..14, BCD
$37-$3A/$6C, $79 = hour_update($75), $3E bit7 = g_map_pend, $9F58 == $9F59, spr wheel Y = $7A),
and N-frame chains whose next state is the NES reference's previous output with the platform
pre-steps applied ($02++, $2F ^= $80, $79 = hour_update($75), new inputs, forced
tune/arrival frames).  The traffic LFSR is reseeded on both sides for every vector
(gb_random_seed() / _tr_seed); the $5A/$5B software RNG in the zero page carries over.

    --fuzz N      random single-frame vectors (default 600)
    --seq N       N-frame chains (default 60 chains x --seqlen 5 frames)
    --traces N    max Atari trace snapshot vectors (default 360)
    --coll N      collision-display vectors from the captures (default 80)
    --rebuild-nes force the NES reference build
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
import gb_host_drive as gd  # noqa: E402  (NES reference build + host CPU)

BUILD = ROOT / "build" / "gb_logic"
GAME = ROOT / "src" / "gb" / "game"
GEN = ROOT / "src" / "gb" / "gen"
DATA = ROOT / "tests" / "data"
EXE = BUILD / "host_frame.exe"
FRAME_IN = BUILD / "frame_in.bin"
FRAME_OUT = BUILD / "frame_out.bin"
FRAME_VEC = BUILD / "frame_vectors.bin"
EMIT_IN = BUILD / "frame_emit_in.bin"

NHR = 12
NSPR = 4
NSND = 8
NDV = 17
IN_LEN = 4 + NHR + NSPR + 256 + NSND + NDV          # 301
OUT_LEN = 2 + 256 + NHR + NSPR + NSND + NDV         # 299

HR_NAMES = ["hzlo", "hzhi", "BB22", "BB4F", "BBAB", "8F10", "8F15", "BDB6", "ADD3", "ADD4",
            "9F58", "9F59"]
SPR_NAMES = ["rs_dst", "r172", "wheel_y", "blink"]
DV_NAMES = ["rpm", "mph", "blink", "lowfuel", "rpm0", "rpm1", "mph0", "mph1", "mph2",
            "odo0", "odo1", "odo2", "odo3", "timer0", "timer1", "timer2", "timer3"]
NES_DV = ["_ds_v_rpm", "_ds_v_mph", "_ds_v_blink", "_ds_v_lowfuel", "_ds_v_rpm0", "_ds_v_rpm1",
          "_ds_v_mph0", "_ds_v_mph1", "_ds_v_mph2", "_ds_v_odo0", "_ds_v_odo1", "_ds_v_odo2",
          "_ds_v_odo3", "_ds_v_timer0", "_ds_v_timer1", "_ds_v_timer2", "_ds_v_timer3"]
NES_HR = ["g_hzlo", "g_hzhi", "g_BB22", "g_BB4F", "g_BBAB", "_ds_hposp3", "_ds_hposm0", "g_BDB6",
          "g_ADD3", "g_ADD4", "g_9F58"]
NES_SPR = ["_rs_dst", "_pc_r172", "_pc_wy"]

# Low zero page addresses with no NES variable (GB-only state, not driven by the composite), the
# raw addresses the NES port does not keep at their Atari address, and $A7 (shared work-area
# scratch, excluded from the comparison).  0x03 is the beep timer mapped to _pump_beep; 0x74 is
# g_tod74 and 0x79 is g_79 (the hour); 0x0A and 0xAC are special-cased in FrameRef (see above).
UNMAPPED = ({0x01, 0x04, 0x05, 0x06, 0x08, 0x0A, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x13, 0x18,
             0x36, 0x3B, 0x40, 0x41, 0x4A, 0x4B, 0xA7} | set(range(0xE6, 0xF3)) |
            {0xFD, 0xFE, 0xFF})

STICKS = [0x0F, 0x0E, 0x0D, 0x0B, 0x07, 0x0A, 0x06, 0x09, 0x05]
STICK_NAMES = {"centre": 0x0F, "up": 0x0E, "down": 0x0D, "left": 0x0B, "right": 0x07,
               "upleft": 0x0A, "upright": 0x06, "downleft": 0x09, "downright": 0x05}


# --------------------------------------------------------------------------------------------------- builds
def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    obj_dir = BUILD / "frame_obj"
    obj_dir.mkdir(exist_ok=True)
    common = [
        "drive_frame.c", "speed.c", "collision.c", "collide.c", "city.c", "steer.c", "traffic.c",
        "road.c", "dials.c", "pump.c", "roadside_place.c", "sprites.c", "race.c", "map.c",
        "standings.c", "input.c", "state.c", "tables_road.c", "tables_drive.c", "flow.c",
        "tables_flow.c",
    ]
    objs = []
    # flow.c / tables_flow.c both define gb_T8C26 (flow: 26 bytes for the race-end offset, road:
    # 50 bytes for the rpm dial; the first 26 bytes are identical).  The full game link currently
    # collides on it (reported); the host harness renames the flow copy so race.c/flow.c can be
    # linked against tables_road.c for gb_flow_frozen / gb_drive_timer_tick.
    for name in common:
        src = GAME / name
        obj = obj_dir / (Path(name).stem + ".o")
        cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(GAME), "-I" + str(ROOT / "src" / "gb"),
               "-I" + str(ROOT / "src")]
        if name in ("flow.c", "tables_flow.c"):
            cmd.append("-Dgb_T8C26=gb_flow_T8C26")
        cmd += ["-c", str(src), "-o", str(obj)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stdout, r.stderr)
            raise SystemExit(f"C compile failed: {name}")
        objs.append(str(obj))
    for src in (GEN / "spr_pool.c", GEN / "spr_gfx.c", GEN / "spr_coll.c", ROOT / "tests" / "host_gb" / "host_frame.c"):
        obj = obj_dir / (src.stem + ".o")
        cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(GAME), "-I" + str(ROOT / "src" / "gb"),
               "-I" + str(ROOT / "src"), "-c", str(src), "-o", str(obj)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stdout, r.stderr)
            raise SystemExit(f"C compile failed: {src.name}")
        objs.append(str(obj))
    r = subprocess.run(["zig", "cc", "-o", str(EXE), *objs], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C link failed")


# --------------------------------------------------------------------------------------------------- NES reference
class FrameCpu(gd.NesCpu):
    """Host CPU with the NES bank register (writes to .identity $C000-$C0FF) and collision latch
    injection (writes to _coll_0F / _coll_10)."""

    def __init__(self, mem, ref):
        super().__init__(mem)
        self.ref = ref

    def wr(self, a, v):
        r = self.ref
        if 0xC000 <= a <= 0xC0FF:
            r.select_bank(v & 7)
            return
        if r.inject is not None:
            if a == r.sym["_coll_0F"]:
                r.nes_hit[0] = v & 1           # the NES's own latch result (cross-check only)
                self.m[a] = r.inject[0]
                return
            if a == r.sym["_coll_10"]:
                r.nes_hit[1] = v & 1
                self.m[a] = r.inject[1]
                return
        self.m[a] = v & 0xFF


class FrameRef:
    def __init__(self):
        rom = gd.NES_ROM.read_bytes()
        nb = rom[4]
        self.nb = nb
        self.prg = rom[16:16 + nb * 0x4000]
        self.sym = gd.load_noi(gd.NES_ROM.with_suffix(".noi"))
        self.mem = bytearray(0x10000)
        self.mem[0x8000:0xC000] = self.prg[0:0x4000]
        self.mem[0xC000:0x10000] = self.prg[(nb - 1) * 0x4000:nb * 0x4000]
        self.curbank = 0
        self.inject = None
        self.nes_hit = [0, 0]
        self.amap = {}
        self.raw = {0x78} | set(range(0x7A, 0xE6)) | set(range(0xF5, 0xFC))
        for name, addr in self.sym.items():
            if name.startswith("g_") and len(name) == 4:
                try:
                    v = int(name[2:], 16)
                except ValueError:
                    continue
                # The Atari work area $78-$E5 and the band ends $F5-$FB stay at their own
                # addresses on the NES, except the ones the NES kept as named globals (the hour
                # $79 = g_79; g_FC is outside the work area); Atari $0A is the band pointer high
                # byte, which the NES keeps as the page of _T1400 (g_0A), not the Atari value.
                if v in self.raw or v == 0x0A:
                    continue
                self.amap[v] = addr
        for a, name in {0x03: "_pump_beep", 0x74: "g_tod74", 0x79: "g_79"}.items():
            if name not in self.sym:
                raise SystemExit(f"NES symbol {name} missing from the .noi")
            self.amap[a] = self.sym[name]
        # Atari $AC: the rpm byte (speed) in the drive frame; the NES keeps it in _ds_ac, separate
        # from the raw work-area $AC used by the road projection's scratch.
        if "_ds_ac" not in self.sym:
            raise SystemExit("NES symbol _ds_ac missing from the .noi")
        self.amap[0xAC] = self.sym["_ds_ac"]
        if "_T1400" not in self.sym:
            raise SystemExit("NES symbol _T1400 missing from the .noi")
        self.mapped_zp = set(self.amap) | self.raw
        for names in (NES_HR, NES_SPR, NES_DV, ["_snd_pk", "g_map_pend", "_coll_0F", "_coll_10",
                                                "_rd_steer_begin", "_tr_seed", "_rd_speed",
                                                "_rd_city", "_rd_curve", "_atari_geometry",
                                                "_atari_accumulate", "_rd_car_x",
                                                "_tr_hazard_attr", "_tr_roadside", "_rs_place_call",
                                                "_pump_call", "_ds_every", "_ds_tail", "_ds_render",
                                                "_pc_wheels", "_rd_porta", "_rd_pad", "_rd_demo",
                                                "_tr_police_hold"]):
            for n in names:
                if n not in self.sym:
                    raise SystemExit(f"NES symbol {n} missing from the .noi (rebuild the reference)")
        # steer_input is a local label: _rd_steer_begin is lda _rd_frz / bne +3 / jsr steer_input
        b = self.sym["_rd_steer_begin"]
        mem = self.mem
        if not (0xC000 <= b < 0x10000) or mem[b + 5] != 0x20:
            raise SystemExit(f"no JSR at _rd_steer_begin+5 (${b + 5:04X})")
        self.steer = mem[b + 6] | mem[b + 7] << 8
        # rd_markings is a local label called right before _tr_hazard_attr in _rd_road_step
        lo = self.sym["_tr_hazard_attr"] & 0xFF
        hi = self.sym["_tr_hazard_attr"] >> 8
        hits = []
        for i in range(0xC000, 0x10000 - 6):
            if mem[i] == 0x20 and mem[i + 3] == 0x20 and mem[i + 4] == lo and mem[i + 5] == hi:
                tgt = mem[i + 1] | mem[i + 2] << 8
                if 0xC000 <= tgt < 0x10000:
                    hits.append(tgt)
        if len(hits) != 1:
            raise SystemExit(f"rd_markings pattern: {len(hits)} hits {[hex(x) for x in hits]}")
        self.rd_markings = hits[0]
        self.cpu = FrameCpu(self.mem, self)
        # renderer queue build: stubbed (the GB dashboard render queue is platform); the real
        # _tr_police_hold is wanted (traffic is part of the frame).
        self.mem[self.sym["_ds_render"]] = 0x60

    def select_bank(self, b):
        """The NES trampolines write .identity ($C000-$C0FF), the bus-conflict-free bank register."""
        b &= 7
        if b == self.curbank:
            return
        self.mem[0x8000:0xC000] = self.prg[b * 0x4000:(b + 1) * 0x4000]
        self.curbank = b

    def call(self, addr, a=0, x=0, y=0):
        cpu = self.cpu
        cpu.sp = 0xFD
        cpu.a, cpu.x, cpu.y = a, x, y
        r = gd.SENT - 1
        cpu.push(r >> 8)
        cpu.push(r & 0xFF)
        cpu.run(addr, {gd.SENT}, limit=400000)
        if cpu.pc != gd.SENT:
            raise RuntimeError(f"NES routine did not return (pc={cpu.pc:04X}, entered {addr:04X})")

    def set_state(self, zp, hr, spr, sndpk, dv, mapa):
        m = self.mem
        for a in self.raw:
            m[a] = zp[a]
        for a, addr in self.amap.items():
            m[addr] = zp[a]
        for name, v in zip(NES_HR, hr):
            m[self.sym[name]] = v
        # The Atari SIZEM pair $9F59/$9F58 is one NES variable (g_9F58; the GB mirrors it in
        # g_9F58 and g_9F59).  Do NOT write g_9F58+1: that is the NES g_43 (traffic car x).
        for name, v in zip(NES_SPR, spr[:3]):
            m[self.sym[name]] = v
        for i, v in enumerate(sndpk):
            m[self.sym["_snd_pk"] + i] = v
        for name, v in zip(NES_DV, dv):
            m[self.sym[name]] = v
        m[self.sym["g_map_pend"]] = mapa
        # Band table pointer high byte: the NES keeps the page of _T1400, not the Atari $14.
        m[self.sym["g_0A"]] = (self.sym["_T1400"] >> 8) & 0xFF

    def read_zp(self):
        m = self.mem
        zp = bytearray(256)
        for a in self.raw:
            zp[a] = m[a]
        for a, addr in self.amap.items():
            zp[a] = m[addr]
        return zp

    def run_frame(self, zp, hr, spr, sndpk, dv, mapa, porta, fire, demo, latch0f, latch10):
        """Run one NES drive frame; returns the post state dict."""
        self.set_state(zp, hr, spr, sndpk, dv, mapa)
        m = self.mem
        m[self.sym["_rd_porta"]] = 0xF0 | (porta & 0x0F)
        m[self.sym["_rd_pad"]] = 0x80 if fire else 0
        m[self.sym["_rd_demo"]] = 1 if demo else 0
        self.inject = [1 if latch0f else 0,
                       1 if ((latch10 & 1) and zp[0x69] == 0) else 0]
        self.nes_hit = [0, 0]
        self.select_bank(0)
        self.call(self.sym["_tr_seed"])             # traffic LFSR seed, as gb_random_seed()
        frz = 1 if (mapa or zp[0x5D]) else 0
        # ---- $CA / $11 / RNG (NES _rd_frame 194-210)
        m[0xCA] = (porta << 4) & 0xFF
        if m[self.sym["g_11"]]:
            m[self.sym["g_11"]] = (m[self.sym["g_11"]] - 1) & 0xFF
        lo = m[self.sym["g_5A"]]
        hi = m[self.sym["g_5B"]]
        m[self.sym["g_5A"]] = (((lo << 1) | (hi >> 7)) & 0xFF) ^ hi
        m[self.sym["g_5B"]] = lo
        if not frz:
            # Atari A2EB-A2EF: $A9 = $AA = speed.  These are Atari work-area bytes ($A9/$AA are
            # raw on the NES: g_A9 in the NES .noi is the map status-line byte, a different thing).
            m[0xA9] = m[self.sym["g_5F"]]
            m[0xAA] = m[self.sym["g_5F"]]
            self.call(self.sym["_rd_speed"])
            if not demo:
                self.call(self.sym["_rd_city"])
            self.call(self.steer)
        if not mapa:
            self.call(self.sym["_rd_curve"])
        odd = bool(m[self.sym["g_2F"]] & 0x80)
        if mapa or not frz:
            if odd:
                self.call(self.sym["_atari_geometry"])
            self.call(self.sym["_rd_car_x"])
            if odd:
                m[self.sym["g_09"]] = (m[self.sym["g_09"]] - 1) & 0xFF
        if not frz:
            self.call(self.sym["_ds_every"])
        if m[self.sym["g_20"]] & 0x40:
            self.call(self.sym["_pump_call"], a=0)
        if (not frz) or mapa:
            if odd:
                self.call(self.rd_markings)
                self.call(self.sym["_tr_hazard_attr"])
            else:
                self.call(self.sym["_atari_geometry"])
                self.call(self.sym["_atari_accumulate"])
                # _rd_jk_build is the NES D33 pair-builder for the NES renderer; the GB renderer
                # derives its pairs itself (gb_road_pair_a0 is unused) and the composite does not
                # call it (the NES even branch's $7C comes from _atari_geometry here).
                if not frz:
                    self.call(self.sym["_tr_roadside"])
                self.call(self.sym["_rs_place_call"])
                if m[self.sym["g_5D"]] == 0:
                    self.call(self.sym["_pump_call"], a=1)
        if not frz:
            self.call(self.sym["_pc_wheels"])
        self.call(self.sym["_ds_tail"])
        inj = tuple(self.inject)
        self.inject = None
        return {
            "zp": bytes(self.read_zp()),
            "hr": [m[self.sym[n]] for n in NES_HR] + [m[self.sym["g_9F58"]]],
            "spr": [m[self.sym[n]] for n in NES_SPR] + [spr[3]],
            "snd": bytes(m[self.sym["_snd_pk"] + i] for i in range(8)),
            "dv": [m[self.sym[n]] for n in NES_DV],
            "nes_hit": tuple(self.nes_hit),
            "inj": inj,
        }


# --------------------------------------------------------------------------------------------------- vectors
class Vec:
    __slots__ = ("zp", "hr", "spr", "snd", "dv", "mapa", "porta", "fire", "demo", "tag", "frz")

    def __init__(self, zp, hr, spr, snd, dv, mapa, porta, fire, demo, tag):
        self.zp = bytearray(zp)
        self.hr = list(hr)
        self.spr = list(spr)
        self.snd = list(snd)
        self.dv = list(dv)
        # g_9F58/g_9F59 are written together (SIZEM table pair): keep the input state valid.
        self.hr[11] = self.hr[10]
        # Atari $7A is the wheel-frame state and g_spr_wheel_y mirrors it: keep them equal
        # (the NES _pc_wheels reads raw $7A, the GB gb_sprites_wheels reads g_spr_wheel_y).
        self.spr[2] = self.zp[0x7A]
        self.mapa = mapa
        self.porta = porta
        self.fire = fire
        self.demo = demo
        self.tag = tag
        self.frz = 1 if (mapa or self.zp[0x5D]) else 0

    def pack_in(self):
        return (bytes([self.porta, self.fire, self.demo, self.mapa]) + bytes(self.hr) +
                bytes(self.spr) + bytes(self.zp) + bytes(self.snd) + bytes(self.dv))


def pack_vecs(vecs):
    out = bytearray(struct.pack("<I", len(vecs)))
    for v in vecs:
        b = v.pack_in()
        assert len(b) == IN_LEN, len(b)
        out += b
    return bytes(out)


def unpack_out(o):
    assert len(o) == OUT_LEN
    p = 2
    return {"latch": (o[0], o[1]), "zp": bytes(o[p:p + 256]),
            "hr": list(o[p + 256:p + 256 + NHR]), "spr": list(o[p + 256 + NHR:p + 256 + NHR + NSPR]),
            "snd": bytes(o[p + 256 + NHR + NSPR:p + 256 + NHR + NSPR + NSND]),
            "dv": list(o[p + 256 + NHR + NSPR + NSND:p + 256 + NHR + NSPR + NSND + NDV])}


def emit(vs):
    """Run host_frame emit on a batch; returns the list of output dicts."""
    EMIT_IN.write_bytes(pack_vecs(vs))
    r = subprocess.run([str(EXE), "emit", str(EMIT_IN), str(FRAME_OUT)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("host_frame emit failed")
    out = FRAME_OUT.read_bytes()
    if len(out) != len(vs) * OUT_LEN:
        raise SystemExit("emit output length mismatch")
    return [unpack_out(out[i * OUT_LEN:(i + 1) * OUT_LEN]) for i in range(len(vs))]


def base_state():
    zp = bytearray(256)
    zp[0x02] = 0x10
    zp[0x2F] = 0x80
    zp[0x5C] = 0xFF
    zp[0x30] = 0x0A
    zp[0x75] = 0x3C
    zp[0x79] = 0x0F
    zp[0x3D] = 5
    zp[0x33] = 0x08
    zp[0x29] = 0x80
    zp[0x5F] = 0x30
    zp[0x1F] = 2
    zp[0x09] = 0x80
    zp[0x0A] = 0x14
    zp[0x23] = 0x2A
    zp[0x37] = 0x30
    zp[0x38] = 0x02
    zp[0x39] = 0x50
    zp[0x3A] = 0x20
    zp[0x6C] = 0x00
    zp[0x5E] = 0x47
    zp[0x60] = 0x40
    zp[0xAC] = 0x30
    hr = [0x67, 0x22, 0x24, 0x14, 0x00, 0x40, 0x00, 0xC2, 0x7C, 0x95, 0x00, 0x00]
    spr = [0, 1, 0, 0]
    snd = [0] * 8
    dv = [0] * 17
    return zp, hr, spr, snd, dv


def light_state(rng):
    """A plausible driving state (base for fuzz, trace overlays and chain starts)."""
    zp, hr, spr, snd, dv = base_state()
    zp[0x5F] = rng.choice([0, 0x10, 0x30, 0x50, 0x77, rng.randrange(0x79)])
    zp[0x1F] = rng.randrange(4)
    zp[0x29] = rng.randrange(256)
    zp[0x3F] = rng.randrange(0x38, 0xB9)
    zp[0x26] = rng.randrange(0x38, 0xB9)
    zp[0x5E] = rng.choice([0, 0, 0x07, 0x17, 0x47, 0x87, 0xA3, 0xC7]) | rng.choice([0, 0x10, 0x30, 0x08])
    zp[0x60] = rng.randrange(256)
    zp[0x61] = rng.randrange(256)
    zp[0x5A] = rng.randrange(256)
    zp[0x5B] = rng.randrange(256)
    zp[0x75] = rng.choice([0x00, 0x14, 0x24, 0x3C, 0x50, 0x7E, 0x80, 0x83])
    zp[0x79] = (zp[0x75] >> 2) & 0x0F
    zp[0x30] = rng.choice([0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E])
    zp[0x3D] = rng.randrange(25)
    zp[0x32] = rng.choice([0, 0, 0, 0, 1, 2, 3, 4])
    hr[2] = (0x54 - zp[0xAC]) & 0xFF
    hr[8], hr[9] = rng.choice([(0x7C, 0x95), (0x48, 0x97), (0x73, 0x95), (0x7C, 0x95)])
    hr[10] = hr[11] = rng.choice([0x00, 0x00, 0x55])
    return zp, hr, spr, snd, dv


def adapt_ranges(zp, mapa):
    """Keep the state inside the domains the tables are defined on (as the trace captures are):
    valid band pointer, terrain/hour, hazard class, city, gear, speed, BCD distances; the Atari
    mode byte $3E bit 7 mirrors g_map_pend (the leg-start CLC/ROR is the platform's job)."""
    zp[0x79] = (zp[0x75] >> 2) & 0x0F
    # $30 = leg terrain + 8 (Atari map_start_drive $B9E2), so a driving state has $30 in 8..14
    # (8 normal .. 13 snow, 14 fog).  Below 8 the Atari's roadside pick ($30-6) underflows its
    # table and reads garbage, which the GB cannot reproduce: keep the state in the game domain.
    if zp[0x30] < 8 or zp[0x30] > 0x0E:
        zp[0x30] = 8 + (zp[0x30] % 7)
    zp[0x3D] %= 25
    zp[0x32] %= 5
    zp[0x24] %= 0x14
    if not (0x5B <= zp[0x09] <= 0xD4):
        zp[0x09] = 0x5C + 8 * (zp[0x09] & 0x0F)
    zp[0x0A] = 0x14
    zp[0x1F] &= 3
    if zp[0x5F] & 0x80:
        zp[0x5F] = 0
    if zp[0x5F] > 0x78:
        zp[0x5F] &= 0x3F
    for a in (0x37, 0x38, 0x39, 0x3A, 0x6C):
        lo = zp[a] & 0x0F
        hi = (zp[a] >> 4) & 0x0F
        if lo > 9:
            lo %= 10
        if hi > 9:
            hi %= 10
        zp[a] = (hi << 4) | lo
    if zp[0x23] > 0x2A:
        zp[0x23] %= 0x2B
    zp[0x2F] &= 0x80
    zp[0x3E] = (zp[0x3E] & 0x7F) | (0x80 if mapa else 0)
    zp[0x0F] = 0
    zp[0x10] = 0
    return zp


def fuzz_state(rng, mapa=0, tune=0, parity=None):
    zp, hr, spr, snd, dv = light_state(rng)
    for a in range(256):
        if rng.random() < 0.35 and a not in (0x5D,):
            zp[a] = rng.randrange(256)
    zp[0x02] = rng.randrange(256)
    if parity is None:
        parity = rng.randrange(2)
    zp[0x2F] = 0x80 if parity else 0x00
    zp[0x11] = rng.choice([0, 0, 0, 1, 2, 5, 0x10, rng.randrange(256)])
    zp[0x5C] = rng.choice([0xFF, 0xFF, 0xFF, 0x7F, 0x80, 0x00])
    zp[0x5D] = tune
    zp[0x30] = rng.choice([8, 9, 10, 11, 12, 13, 14, 14, rng.randrange(8, 15)])
    zp[0x75] = rng.choice([0x00, 0x0C, 0x14, 0x24, 0x2C, 0x3C, 0x50, 0x7E, 0x80, 0x83, 0xB0, 0xFE,
                           rng.randrange(256)])
    zp[0x3D] = rng.choice([0, 1, 5, 11, 24, rng.randrange(25)])
    zp[0x32] = rng.choice([0, 0, 0, 0, 1, 2, 3, 4, 4])
    zp[0x24] = rng.randrange(0x14)
    zp[0x09] = 0x5C + 8 * rng.randrange(16)
    zp[0x1F] = rng.randrange(4)
    zp[0x5F] = rng.choice([0, 0, 1, 2, 0x0F, 0x10, 0x12, 0x13, 0x14, 0x22, 0x23, 0x45, 0x58, 0x77,
                           0x78, rng.randrange(0x79)])
    zp[0x23] = rng.choice([0, 0, 1, 4, 5, 7, 8, 10, 11, 0x28, 0x29, 0x2A, rng.randrange(0x2B)])
    zp[0x1D] = rng.randrange(256)
    zp[0xAC] = rng.choice([0, 0x18, 0x1A, 0x1B, 0x40, 0x41, 0x54, rng.randrange(256)])
    zp[0x5E] = ((rng.choice([0x00, 0x40, 0x80, 0xC0]) | rng.choice([0x00, 0x10, 0x30]) |
                 rng.randrange(8)) if rng.random() < 0.8 else rng.randrange(256))
    zp[0x60] = rng.choice([0, 1, 2, 0x40, 0x7F, 0x80, 0xFF, rng.randrange(256)])
    zp[0x61] = rng.choice([0, 1, 2, 0x40, 0x7F, 0x80, 0xFF, rng.randrange(256)])
    zp[0x5A] = rng.choice([0, 0x10, 0x20, 0x30, 0x7F, 0xFF, rng.randrange(256)])
    zp[0x5B] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
    zp[0x6A] = rng.choice([0, 1, 2, 0x40, rng.randrange(256)])
    zp[0x34] = rng.choice([0, 0, 0x80, 0xC0, rng.randrange(256)])
    zp[0x33] = rng.choice([0, 2, 2, 4, 6, 8, 8, rng.randrange(256)])
    zp[0x37] = rng.choice([0, 0, rng.randrange(256)])
    zp[0x38] = rng.choice([0, 0, rng.randrange(256)])
    zp[0x39] = rng.choice([zp[0x39], 0, 0x01, 0x10, 0x50, 0x99])
    zp[0x3A] = rng.choice([zp[0x3A], 0, 0x01, 0x12, 0x13, 0x20, 0x50])
    zp[0x6C] = rng.choice([0, 0x50, 0x90, 0x99])
    zp[0x3F] = rng.randrange(256)
    zp[0x26] = (zp[0x3F] + rng.choice([-5, -4, -1, 0, 1, 3, 4, 5, rng.randrange(-128, 128)])) & 0xFF
    zp[0x29] = rng.choice([rng.randrange(256), 0x00, 0x1F, 0x20, 0x7F, 0x80, 0xC0, 0xFF])
    zp[0x28] = rng.choice([0, 0, 0x40, 0x80, 0xC0, rng.randrange(256)])
    zp[0x27] = rng.choice([0, 0, 0xFF, 0xFE, rng.randrange(256)])
    zp[0x69] = rng.choice([0, 0, 0, 0x10, 0x10, rng.randrange(256)])
    zp[0x77] = rng.choice([0, 0, 0x40, 0x40, zp[0x77]])
    zp[0x15] = rng.choice([0, 0, 0, 0x80, 0xC0, 0x40])
    zp[0x17] = rng.choice([0, 0, 1, 0x80, 0x81, 0xC1, 0x40, 0xC0])
    zp[0x16] = rng.choice([0, 0, 1, 0xFE, 0xFF, rng.randrange(256)])
    zp[0x63] = rng.choice([0, 0, 0, rng.randrange(256)])
    zp[0x76] = rng.choice([0, 0x1B, 0x3A, 0x45, rng.randrange(0x4B)])
    zp[0x1B] = rng.choice([0, 0, 0, 0x40, 0x80, 0xC0, rng.randrange(256)])
    zp[0x19] = rng.choice([0, 0, 0, 0x7F, 0x80, 0x81, rng.randrange(256)])
    zp[0x1A] = rng.choice([0, 0, 1, 2, 0xFF])
    zp[0x20] = rng.choice([0, 0, 0, 0x40, 0x80, 0xC0, 0x60, 0xFF, rng.randrange(256)])
    # high-RAM / sprite / display state
    hr[0] = rng.choice([0x67, 0x62, 0x6D, 0x14, 0x16, 0x36, 0x0B, 0x56, rng.randrange(256)])
    hr[1] = rng.choice([0x22, 0x1F, 0x20, 0x23, 0x24, 0x25, 0x27, 0x20, rng.randrange(256)])
    hr[3] = rng.choice([0, 0, 0x54, 0x24, 0x23, 0x12, 0x11, rng.randrange(0x25)])
    hr[4] = rng.choice([0, 0, 0x2B, 0x2A, 0x16, 0x15, rng.randrange(0x2C)])
    hr[5] = rng.choice([0, 0x40, 0xC2])
    hr[6] = rng.choice([0, 0xC2])
    hr[7] = rng.choice([0xC2, 0xB8])
    hr[8], hr[9] = rng.choice([(0x7C, 0x95), (0x48, 0x97), (0x73, 0x95), (0x7C, 0x95)])
    hr[10] = hr[11] = rng.choice([0x00, 0x00, 0x55])
    spr[0] = rng.choice([0, 0, 0, rng.randrange(0xB4 - 0x60, 0xB5)])
    spr[1] = rng.choice([0, 1])
    spr[2] = rng.randrange(3)
    spr[3] = rng.randrange(2)
    for i in range(8):
        snd[i] = rng.randrange(256) if rng.random() < 0.5 else 0
    for i in range(17):
        dv[i] = rng.choice([0, rng.randrange(256) & 0x78])
    zp = adapt_ranges(zp, mapa)
    demo = 1 if rng.random() < 0.10 else 0
    if demo:
        zp[0x5C] = 0x00
    return Vec(zp, hr, spr, snd, dv, mapa, rng.choice(STICKS), rng.randrange(2), demo, "fuzz")


# --------------------------------------------------------------------------------------------------- trace loading
def load_road_trace_states(rng, limit):
    import road_validate as rv
    vecs = []
    files = sorted(DATA.glob("road_trace_*.json.gz"))
    per = max(1, limit // max(1, len(files)))
    for path in files:
        doc = rv.load(path)
        frames = doc["frames"]
        step = max(1, len(frames) // per)
        for k in range(0, len(frames), step):
            if len(vecs) >= limit:
                break
            fr = frames[k]
            zp = bytearray(bytes.fromhex(fr["zg"]))
            _, hr, spr, snd, dv = light_state(rng)
            s9f = fr.get("s9f")
            if isinstance(s9f, str) and len(s9f) >= 4:
                try:
                    zf = bytes.fromhex(s9f)
                    hr[10] = hr[11] = zf[0]
                except ValueError:
                    pass
            zp = adapt_ranges(zp, 0)
            vecs.append(Vec(zp, hr, spr, snd, dv, 0, rng.choice(STICKS), rng.randrange(2), 0,
                            f"road:{path.name}"))
    return vecs


def load_traffic_trace_states(rng, limit):
    import atari_traffic_capture as tc
    vecs = []
    files = sorted(DATA.glob("re_traffic_*.json.gz"))
    per = max(1, limit // max(1, len(files)))
    for path in files:
        frs = tc.load(path)
        step = max(1, len(frs) // per)
        for rec in frs[::step]:
            if len(vecs) >= limit:
                break
            zp = bytearray(rec["zg"])
            x = rec["x"]
            _, hr, spr, snd, dv = light_state(rng)
            hr[7] = x.get(0xBDB6, hr[7])
            hr[8] = x.get(0xADD3, hr[8])
            hr[9] = x.get(0xADD4, hr[9])
            hr[10] = hr[11] = x.get(0x9F58, hr[10])
            zp = adapt_ranges(zp, 0)
            vecs.append(Vec(zp, hr, spr, snd, dv, 0, rng.choice(STICKS), rng.randrange(2), 0,
                            f"traffic:{path.name}"))
    return vecs


def parse_speed_in(tok):
    t = tok or "centre"
    fire = 1 if "F" in t.split("+") else 0
    return STICK_NAMES.get(t.split("+")[0], 0x0F), fire


def load_speed_trace_states(rng, limit):
    vecs = []
    files = sorted(DATA.glob("re_speed_*.json.gz"))
    per = max(1, limit // max(1, len(files)))
    for path in files:
        d = json.load(gzip.open(path))
        watch = [int(w[1:], 16) for w in d["watch"]]
        frames = d["frames"]
        step = max(1, len(frames) // per)
        for rec in frames[::step]:
            if len(vecs) >= limit:
                break
            zp, hr, spr, snd, dv = light_state(rng)
            for a, v in zip(watch, rec["v"]):
                if a < 0x100:
                    zp[a] = v
                elif a == 0xBB22:
                    hr[2] = v
                elif a == 0xBB4F:
                    hr[3] = v
                elif a == 0xBBAB:
                    hr[4] = v
                elif a == 0x8F10:
                    hr[5] = v
                elif a == 0x8F15:
                    hr[6] = v
            porta, fire = parse_speed_in(rec.get("in"))
            zp = adapt_ranges(zp, 0)
            vecs.append(Vec(zp, hr, spr, snd, dv, 0, porta, fire, 0, f"speed:{path.name}"))
    return vecs


# --------------------------------------------------------------------------------------------------- chains
def load_collision_trace_states(rng, limit):
    """Frame-start states from the re_sprites_/re_coll_ live captures: the ZP snapshot of each
    display plus the sprite state (rs_dst/r172/wheel Y, SIZEM pair, blink parity) derived by the
    validated sprites state machine (gb_host_sprites.SprState).  These make gb_coll_latches()
    hit and exercise the collision decision/skid paths of the composite."""
    import glob as _glob
    import gb_host_sprites as gs
    import atari_collision_model as am

    files = sorted(_glob.glob(str(gs.sm.DATA / "re_sprites_*.json.gz"))) + \
        sorted(_glob.glob(str(gs.sm.DATA / "re_coll_*.json.gz")))
    vecs = []
    per = max(1, limit // max(1, len(files)))
    for path in files:
        kind, recs = am.load_records(Path(path))
        st = gs.SprState()
        cand_hit, cand_plain = [], []
        for i, r in enumerate(recs):
            v = st.step(r, kind)
            zd = r.get("zd")
            if not zd or len(zd) != 256:
                continue
            l = r.get("l", b"\x00\x00")
            (cand_hit if (l[0] or l[1]) else cand_plain).append((r, v, zd))
        # prefer the displays that had a live collision latch (exercise the decision/skid paths),
        # then fill the per-file quota with ordinary displays.
        pick = cand_hit[:per]
        if len(pick) < per and cand_plain:
            need = per - len(pick)
            step = max(1, len(cand_plain) // need)
            pick += cand_plain[::step][:need]
        for r, v, zd in pick:
            zp = adapt_ranges(bytearray(zd), 0)
            rs_dst = v["rs_dst"] if v["rs_dst"] is not None else 0
            wy = v["wy"] if v["wy"] is not None else zp[0x7A]
            blink = 1 if ((((zp[0x02] - 1) & 0xFF) & 2) != 0) else 0
            s9f = r.get("s9f", b"\x55\x55")
            base = base_state()
            hr, snd, dv = list(base[1]), list(base[3]), list(base[4])
            if s9f:
                hr[10] = s9f[0]
                hr[11] = s9f[0]
            spr = [rs_dst, v["r172"] if v["r172"] is not None else 0, wy, blink]
            porta = rng.choice(STICKS)
            fire = rng.randrange(2)
            vecs.append(Vec(zp, hr, spr, snd, dv, 0, porta, fire, 0,
                            f"coll:{Path(path).name}"))
            if len(vecs) >= limit:
                break
        if len(vecs) >= limit:
            break
    return vecs


def platform_prestep(zp, kind):
    """Platform steps before a drive frame (not the composite): $02++, $2F ^= $80, tod clock
    (gb_tod_tick: $79 = hour_update($75))."""
    zp = bytearray(zp)
    zp[0x02] = (zp[0x02] + 1) & 0xFF
    zp[0x2F] ^= 0x80
    zp[0x79] = (zp[0x75] >> 2) & 0x0F
    return zp


# --------------------------------------------------------------------------------------------------- compare
def known_gaps(vec, cout):
    """ZP bytes where the GB modules intentionally differ from the NES reference (all reported):
      $C2/$FC/$A8 on tune frames (the NES _rd_curve header runs on tune frames, the GB
        gb_traffic_object_step is skipped because it bundles police_hold with that header);
      $27 always (known speed.c gb_car_x inversion of the steering-mask byte vs Atari $B197);
      $7A when the sprites.c wheel brake condition applies (see wheel_bug_applies).
    $A7 is excluded from the compared set (see REF_MAPPED in main): it is pure Atari work-area
    scratch (scene hour flag, markings mask, city/steer temp, speed sound distortion); the GB
    keeps the functional effects in $42/$77/$2B and _snd_pk but not every raw scratch write.
    Returns (set_of_bytes, tune_gap).  NOTE: the former $27 (speed.c gb_car_x) and $7A
    (sprites.c wheels fire test) module bugs were fixed 2026-12-20 (orchestrator): $27 and
    $7A are now compared exactly like every other byte; only the tune-header gap remains."""
    gaps = set()
    tune_gap = (vec.mapa == 0 and vec.zp[0x5D] != 0)
    if tune_gap:
        gaps |= {0xC2, 0xFC, 0xA8}
    return gaps, tune_gap


def wheel_bug_applies(vec, cout):
    """sprites.c gb_sprites_wheels() tests `fire &&` where the Atari $B508/$B50A-$B518 and the NES
    _pc_wheels test A not pressed (attract $5C==0, stick down, no fire -> wheel frozen at 0).
    Known module bug; it matters when the wheel code runs in attract with down held."""
    return (not vec.frz) and cout["zp"][0x5C] == 0 and (vec.porta & 0x02) == 0


def gb_wheel_model(vec, cout):
    """gb_sprites_wheels as it currently behaves (the fire test inverted), from the frame-start
    $7A/g_spr_r172/g_spr_wheel_y and the post-frame $5C/$5F/$69/$1F/$02.  Checks that the C
    really ran this logic (so the divergence is the documented fire bug, not a wiring error)."""
    if vec.frz:
        return vec.zp[0x7A], vec.spr[1], vec.spr[2]
    if (not vec.fire) and (vec.porta & 0x02) == 0 and cout["zp"][0x5C] == 0:
        return vec.zp[0x7A], vec.spr[1], 0
    if cout["zp"][0x5F] == 0 or cout["zp"][0x69] != 0:
        return vec.zp[0x7A], vec.spr[1], 0
    y = vec.zp[0x7A]
    r172 = vec.spr[1]
    mask = (0x07, 0x03, 0x01, 0x00)[cout["zp"][0x1F] & 3]
    if (mask & cout["zp"][0x02]) == 0:
        y += 1
        if y >= 3:
            y = 0
        r172 = 1 if y == 1 else 0
    return y, r172, y


def compare_vector(idx, vec, cout, nout, stats, cov):
    bad = False
    zp_c = cout["zp"]
    zp_n = nout["zp"]
    gaps, tune_gap = known_gaps(vec, cout)
    for a in sorted(REF_MAPPED):
        if zp_c[a] != zp_n[a]:
            if a in gaps:
                if a == 0x27:
                    stats["gap_27_gb_car_x"] += 1
                    stats["gap_27_vectors"] += 1
                elif a == 0x7A:
                    stats["gap_7a_wheel_fire"] += 1
                else:
                    stats["gap_" + hex(a)] += 1
                    stats["gap_bytes"] += 1
                continue
            stats["zp_mismatch_" + hex(a)] += 1
            if stats["shown"] < 16:
                stats["shown"] += 1
                print(f"MISMATCH vector {idx} [{vec.tag}] ZP ${a:02X}: C {zp_c[a]:02X} NES {zp_n[a]:02X}"
                      f" (map_pend={vec.mapa} $5D={vec.zp[0x5D]:02X} parity={'odd' if vec.zp[0x2F] & 0x80 else 'even'})")
            bad = True
    for k, name in enumerate(HR_NAMES):
        if cout["hr"][k] != nout["hr"][k]:
            stats["hr_mismatch_" + name] += 1
            if stats["shown"] < 16:
                stats["shown"] += 1
                print(f"MISMATCH vector {idx} [{vec.tag}] {name}: C {cout['hr'][k]:02X} NES {nout['hr'][k]:02X}")
            bad = True
    wbug = wheel_bug_applies(vec, cout)
    wy_e, wr_e, ww_e = gb_wheel_model(vec, cout) if wbug else (0, 0, 0)
    for k, name in enumerate(SPR_NAMES[:3]):
        if cout["spr"][k] != nout["spr"][k]:
            if wbug and ((k == 1 and cout["spr"][1] == wr_e and nout["spr"][1] != wr_e) or
                         (k == 2 and cout["spr"][2] == ww_e and nout["spr"][2] != ww_e)):
                stats["gap_wheel_fire_" + name] += 1
                cov["wheel_fire_bug_fields"] += 1
                continue
            stats["spr_mismatch_" + name] += 1
            if stats["shown"] < 16:
                stats["shown"] += 1
                print(f"MISMATCH vector {idx} [{vec.tag}] {name}: C {cout['spr'][k]:02X} NES {nout['spr'][k]:02X}")
            bad = True
    if cout["snd"] != nout["snd"]:
        stats["snd_mismatch"] += 1
        if stats["shown"] < 16:
            stats["shown"] += 1
            print(f"MISMATCH vector {idx} [{vec.tag}] POKEY C {cout['snd'].hex()} NES {nout['snd'].hex()}")
        bad = True
    for k in range(17):
        if cout["dv"][k] != nout["dv"][k]:
            stats["dv_mismatch_" + DV_NAMES[k]] += 1
            if stats["shown"] < 16:
                stats["shown"] += 1
                print(f"MISMATCH vector {idx} [{vec.tag}] dv {DV_NAMES[k]}: C {cout['dv'][k]:02X} NES {nout['dv'][k]:02X}")
            bad = True
    latch0f, latch10 = cout["latch"]
    if vec.frz == 0:
        if zp_c[0x0F] != latch0f or zp_c[0x10] != latch10:
            stats["latch_changed"] += 1
            bad = True
    else:
        if zp_c[0x0F] != vec.zp[0x0F] or zp_c[0x10] != vec.zp[0x10]:
            stats["latch_changed_frozen"] += 1
            bad = True
    # coverage
    cov["vectors"] += 1
    if 0x27 in gaps and zp_c[0x27] != zp_n[0x27]:
        cov["carx_27_known_bug"] += 1
    if wbug:
        cov["wheel_fire_bug_case"] += 1
        if (zp_c[0x7A] != zp_n[0x7A] or cout["spr"][1] != nout["spr"][1] or
                cout["spr"][2] != nout["spr"][2]):
            cov["wheel_fire_bug_diverged"] += 1
    cov["even" if not (vec.zp[0x2F] & 0x80) else "odd"] += 1
    if vec.mapa:
        cov["frozen_map"] += 1
        if vec.zp[0x5D]:
            cov["frozen_map_tune"] += 1
    elif vec.zp[0x5D]:
        cov["frozen_tune"] += 1
    else:
        cov["driving"] += 1
    if vec.demo:
        cov["demo"] += 1
    if latch0f:
        cov["latch0f_hit"] += 1
    if latch10 & 1:
        cov["latch10_hit"] += 1
    if nout["inj"] != (1 if cout["latch"][0] else 0,
                       1 if ((cout["latch"][1] & 1) and vec.zp[0x69] == 0) else 0):
        cov["inject_wiring_error"] += 1
    if nout["nes_hit"] != nout["inj"]:
        cov["nes_latch_disagree"] += 1
    if vec.zp[0x20] & 0x40:
        cov["pump_fill"] += 1
    if (vec.zp[0x15] & 0x80) and vec.zp[0x63]:
        cov["police_hold"] += 1
    if (vec.zp[0x15] & 0x80) and vec.zp[0x63] and vec.zp[0x16] == 0xFF:
        cov["police_hold_release"] += 1
    if (vec.zp[0x5C] & 0x80) and not vec.demo and not vec.frz:
        cov["player_city_step"] += 1
    if vec.zp[0x32]:
        cov["hazard"] += 1
    if vec.zp[0x77] & 0x40:
        cov["snow"] += 1
    if vec.zp[0x3A] < 0x13:
        cov["city_near"] += 1
    if (vec.frz == 0 and vec.zp[0x5D] == 0 and vec.zp[0x39] == 0 and vec.zp[0x3A] == 0 and
            (vec.zp[0x5C] & 0x80) and not vec.demo and zp_c[0x5D] != 0):
        cov["arrival_in_frame"] += 1
    if zp_c[0x69] != vec.zp[0x69]:
        cov["skid_change"] += 1
    if zp_c[0x5F] == 0:
        cov["speed0"] += 1
    if zp_c[0x1B] & 0x80:
        cov["pushing"] += 1
    if zp_c[0x1B] & 0x40:
        cov["dead"] += 1
    if zp_c[0x19] & 0x80:
        cov["blown"] += 1
    if zp_c[0x5D] and not vec.zp[0x5D]:
        cov["tune_started"] += 1
    if zp_c[0x20] & 0x40 and not (vec.zp[0x20] & 0x40):
        cov["pump_entered"] += 1
    cov["terrain_" + hex(vec.zp[0x30])] += 1
    cov["hour_" + hex(vec.zp[0x79])] += 1
    cov["gear_" + str(zp_c[0x1F])] += 1
    return bad


REF_MAPPED = set()


def main():
    global REF_MAPPED
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuzz", type=int, default=600)
    ap.add_argument("--seq", type=int, default=60)
    ap.add_argument("--seqlen", type=int, default=5)
    ap.add_argument("--traces", type=int, default=360)
    ap.add_argument("--coll", type=int, default=80,
                    help="collision-state vectors from the re_sprites_/re_coll_ captures (default 80)")
    ap.add_argument("--rebuild-nes", action="store_true")
    args = ap.parse_args()

    print(f"compiling {EXE.name} ...")
    compile_c()
    gd.ensure_nes_ref(args.rebuild_nes)
    ref = FrameRef()
    # $A7 is Atari work-area scratch with several writers (see known_gaps): the GB's functional
    # outputs are compared, the raw scratch value is not (the module checks cover the functional
    # uses: $42/$77/$2B, the sound bytes).
    REF_MAPPED = {a for a in ref.mapped_zp if a < 0x100} - {0xA7}
    unmapped = set(range(256)) - REF_MAPPED
    print(f"ZP compared: {len(REF_MAPPED)} bytes; GB-only/unmapped: {len(unmapped)} "
          f"({', '.join('$%02X' % a for a in sorted(unmapped))})")
    rng = random.Random(0x5A5A)

    # ---- trace snapshot vectors
    vecs = []
    if args.traces > 0:
        third = args.traces // 3
        t0 = time.time()
        rv = load_road_trace_states(rng, third)
        tv = load_traffic_trace_states(rng, third)
        sv = load_speed_trace_states(rng, args.traces - len(rv) - len(tv))
        vecs += rv + tv + sv
        print(f"trace states: road {len(rv)}, traffic {len(tv)}, speed {len(sv)} ({time.time() - t0:.1f} s)")
    if args.coll > 0:
        t0 = time.time()
        cv = load_collision_trace_states(rng, args.coll)
        vecs += cv
        print(f"collision states: {len(cv)} ({time.time() - t0:.1f} s)")
    n_trace = len(vecs)

    # ---- fuzz vectors
    for i in range(args.fuzz):
        r = rng.random()
        if r < 0.12:
            mapa, tune = 1, rng.choice([0, 0, 0, 1, 2, 0x3F])
        elif r < 0.22:
            mapa, tune = 0, rng.choice([1, 2, 3, 0x3F, 0x5F])
        else:
            mapa, tune = 0, 0
        v = fuzz_state(rng, mapa=mapa, tune=tune, parity=rng.randrange(2))
        if rng.random() < 0.12 and mapa == 0 and tune == 0:
            # arrival frame: gb_city_step sets $5D = 1 during the frame
            v.zp[0x39] = 0
            v.zp[0x3A] = 0
            v.zp[0x5C] = 0xFF
            v.zp[0x5D] = 0
            v.zp[0x3E] &= 0x7F
            v.zp[0x20] &= ~0x40
            v.frz = 0
            v.tag += ":arrival"
        v.tag = f"fuzz{i}:{v.tag}"
        vecs.append(v)

    # ---- fixed extra branch vectors
    for i, (mp, tn, par, dem) in enumerate([
            (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 1, 0), (0, 0, 1, 0),
            (1, 0, 0, 0), (1, 0, 1, 0), (1, 1, 0, 0), (1, 1, 1, 0),
            (0, 1, 0, 0), (0, 1, 1, 0), (0, 0, 0, 1), (0, 0, 1, 1)]):
        v = fuzz_state(rng, mapa=mp, tune=tn, parity=par, )
        if dem:
            v.demo = 1
            v.zp[0x5C] = 0
        v.tag = f"fixed{i}:mp{mp}_tn{tn}_par{par}_demo{dem}"
        vecs.append(v)

    # ---- crafted pump-entry / police-hold / demo vectors (module paths that random states
    # rarely line up): even frame, gas-station object ($21=2) with approach 0, at the pump
    for i in range(8):
        v = fuzz_state(rng, mapa=0, tune=0, parity=0)
        zp = v.zp
        zp[0x69] = 0
        zp[0x20] = (zp[0x20] & ~0x60) | 0x01   # pump flag clear, no fill
        zp[0x5F] = 0                     # stationary at the pump (speed 0 also freezes steering)
        zp[0x29] = 0x80                  # -> car_x $3F = $5C
        zp[0x21] = 2                     # gas station
        zp[0x2E] = 0                     # row level
        zp[0x25] = 0x80                  # pump side marker
        zp[0x2C] = 0x20                  # roadside step: no borrow -> return; place row = $06
        zp[0x6B] = 0
        zp[0x1B] = 0                     # not pushing/dead
        zp[0x15] = 0                     # no police hold
        zp[0x63] = 0
        zp[0x39] = 0x50                   # not arrived
        zp[0x3A] = 0x40
        zp[0x6C] = 0
        zp[0x30] = 9 + (i % 5)            # non-fog terrain
        if i & 1:
            zp[0x7B] = 0x80               # side right: requires carry ($3F >= $26)
            zp[0x26] = 0x40
        else:
            zp[0x7B] = 0x00               # side left: requires no carry ($3F < $26)
            zp[0x26] = 0x70
        zp[0x5C] = 0xFF
        zp[0x5D] = 0
        zp[0x3E] &= 0x7F
        v.porta = 0x0F
        v.fire = 0
        v.demo = 0
        v.frz = 0
        v.tag = f"pump{i}:mp0_tn0_par0"
        vecs.append(v)
    # police hold (traffic.s $AC77): a held chase stop, with and without the release timer
    for i in range(4):
        v = fuzz_state(rng, mapa=0, tune=0, parity=i & 1)
        zp = v.zp
        zp[0x15] = 0x80 | (0x40 if (i & 2) else 0)
        zp[0x63] = 1
        zp[0x16] = 0xFF if (i & 1) else 0
        zp[0x5D] = 0
        zp[0x3E] &= 0x7F
        v.tag = f"policehold{i}:mp0_tn0"
        vecs.append(v)

    # ---- emit + NES reference for the single-frame vectors
    t0 = time.time()
    outs = emit(vecs)
    print(f"emit {len(vecs)} vectors ({time.time() - t0:.1f} s)")
    all_vecs = list(vecs)
    all_c = list(outs)
    all_n = []
    t0 = time.time()
    for v, co in zip(vecs, outs):
        all_n.append(ref.run_frame(v.zp, v.hr, v.spr, v.snd, v.dv, v.mapa, v.porta, v.fire,
                                   v.demo, co["latch"][0], co["latch"][1]))
    print(f"NES reference {len(vecs)} frames ({time.time() - t0:.1f} s)")

    # ---- chains (frame by frame: the next state is the NES output + platform pre-steps)
    chain_vecs = []
    if args.seq > 0:
        rng2 = random.Random(0x5EED)
        for si in range(args.seq):
            zp, hr, spr, snd, dv = light_state(rng2)
            zp[0x5D] = 0
            zp[0x3E] = 0
            mapa = 0
            r = rng2.random()
            if r < 0.15:
                plan = ["tune"] * args.seqlen
            elif r < 0.25:
                plan = ["arrival"] + ["tune"] * (args.seqlen - 1)
            elif r < 0.55:
                plan = ["drive"] * args.seqlen
            else:
                plan = [rng2.choice(["drive", "drive", "drive", "tune", "arrival", "tuneend"])
                        for _ in range(args.seqlen)]
            for fi in range(args.seqlen):
                if fi > 0:
                    kind = plan[fi]
                    zp = platform_prestep(zp, kind)
                    if kind == "arrival":
                        zp[0x39] = 0
                        zp[0x3A] = 0
                        zp[0x5D] = 0
                    elif kind == "tune":
                        zp[0x5D] = rng2.choice([1, 2, 3, 0x3F, 0x5F])
                    elif kind == "tuneend":
                        zp[0x5D] = 0
                    else:
                        zp[0x5D] = 0
                    zp[0x3E] &= 0x7F
                zp = adapt_ranges(zp, mapa)
                porta = rng2.choice(STICKS)
                fire = rng2.randrange(2)
                demo = 1 if (rng2.random() < 0.06 and not mapa) else 0
                v = Vec(zp, hr, spr, snd, dv, mapa, porta, fire, demo,
                        f"chain{si}.{fi}:{plan[fi]}")
                co = emit([v])[0]
                nout = ref.run_frame(v.zp, v.hr, v.spr, v.snd, v.dv, v.mapa, v.porta, v.fire,
                                     v.demo, co["latch"][0], co["latch"][1])
                chain_vecs.append((v, co, nout))
                zp = bytearray(nout["zp"])
                hr = list(nout["hr"])
                spr = list(nout["spr"])
                snd = list(nout["snd"])
                dv = list(nout["dv"])
                mapa = 0
    for v, co, nout in chain_vecs:
        all_vecs.append(v)
        all_c.append(co)
        all_n.append(nout)

    # ---- compare
    stats = Counter()
    cov = Counter()
    bad_vectors = 0
    for idx, (v, co, nout) in enumerate(zip(all_vecs, all_c, all_n)):
        if compare_vector(idx, v, co, nout, stats, cov):
            bad_vectors += 1

    # ---- write the full vector file and re-run the C check
    FRAME_IN.write_bytes(pack_vecs(all_vecs))
    with open(FRAME_VEC, "wb") as fp:
        fp.write(struct.pack("<I", len(all_vecs)))
        for idx, (v, co, nout) in enumerate(zip(all_vecs, all_c, all_n)):
            vin = v.pack_in()
            exp = bytearray(OUT_LEN)
            exp[0:2] = bytes(co["latch"])
            p = 2
            # expected: NES values where mapped, the C's own values for GB-only bytes and for
            # the documented known-gap bytes (checked/reported by the Python compare instead)
            ezp = bytearray(nout["zp"])
            gaps, _ = known_gaps(v, co)
            for a in range(256):
                if a not in REF_MAPPED or a in gaps:
                    ezp[a] = co["zp"][a]
            exp[p:p + 256] = ezp; p += 256
            ehr = list(nout["hr"])
            exp[p:p + NHR] = bytes(ehr); p += NHR
            espr = list(nout["spr"][:3]) + [co["spr"][3]]
            if wheel_bug_applies(v, co):
                wy_e, wr_e, ww_e = gb_wheel_model(v, co)
                if co["spr"][1] == wr_e:
                    espr[1] = co["spr"][1]
                if co["spr"][2] == ww_e:
                    espr[2] = co["spr"][2]
            exp[p:p + NSPR] = bytes(espr); p += NSPR
            exp[p:p + NSND] = nout["snd"]; p += NSND
            exp[p:p + NDV] = bytes(nout["dv"]); p += NDV
            assert p == OUT_LEN, p
            fp.write(vin + bytes(exp))
    r = subprocess.run([str(EXE), "check", str(FRAME_VEC)], capture_output=True, text=True)
    print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr)
    # ---- skip sanity on every single-frame input (not just the last emit batch)
    r = subprocess.run([str(EXE), "skip", str(FRAME_IN)], capture_output=True, text=True)
    print(r.stdout.strip())

    # ---- report
    print("coverage:")
    for k in sorted(cov):
        print(f"  {k}: {cov[k]}")
    print("known tune-header gap (gb_traffic_object_step bundles police_hold with the _rd_curve"
          " header; the composite skips it on tune frames):")
    for k in ("gap_0xc2", "gap_0xfc", "gap_0xa8", "gap_bytes"):
        if stats[k]:
            print(f"  {k}: {stats[k]}")
    print("known module-bug gaps (counted, not failures; see the module notes above):")
    for k in ("gap_27_gb_car_x", "gap_27_vectors", "gap_7a_wheel_fire",
              "gap_wheel_fire_r172", "gap_wheel_fire_wheel_y"):
        if stats[k]:
            print(f"  {k}: {stats[k]}")
    mism = Counter({k: v for k, v in stats.items() if ("mismatch" in k or k in
                                                       ("latch_changed", "latch_changed_frozen", "shown"))})
    if mism:
        print("mismatch counters:", dict(mism))
    print(f"vectors: {len(all_vecs)} (trace {n_trace}, fuzz+crafted {args.fuzz + 24}, chains {len(chain_vecs)}), "
          f"mismatching vectors: {bad_vectors}")
    if bad_vectors or any("mismatch" in k or k.startswith("latch_changed") for k in stats):
        print("FRAME HOST CHECK FAILED")
        return 1
    print("FRAME HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
