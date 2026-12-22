#!/usr/bin/env python3
"""Host differential check of the GB/GBC virtual-POKEY sound state machine
(src/gb/game/sound_state.c + the channel-1 writes of src/gb/game/speed.c).

    python -I tools/gb_host_sound_state.py

Compiles tests/host_gb/host_sound_state.c + sound_state.c + speed.c + state.c + tables_road.c +
sound_tables_state.c with zig cc and compares the 8 POKEY bytes / ZP(0x03) / held channel 2
against the Atari ground-truth model tools/atari_sound_model.py (engine_sound, road_sound, tune,
vbi_ch4, main_map) with the NES snd.s/runtime structure (src/nes/snd.s, tools/host_sound.py):

  * re_snd_*.json captures:
      - every frame with a `main` snapshot, $5D == 0: channel 1 through the C speed engine
        (gb_speed_engine) and channel 2 through gb_snd_road_rule, compared with engine_sound /
        road_sound and with the Atari's live AUDF1/AUDC1/AUDF2/AUDC2 (pk_vbi);
      - every tune frame (`main` with $5D != 0): tune table bytes vs the captured live registers
        (the 4 tune-end frames are the leg_end silence rule and are counted separately);
      - every frame with a `vbi` snapshot: channel 4 + the $03 countdown through gb_snd_vbi vs
        vbi_ch4(), and against the live AUDF4/AUDC4/$03 (skipping the pause/idle blanking frames);
      - every frame with a `map` snapshot: main_map idle channel 1 + full map-frame dispatch;
      - the re_snd_tuneframes.json tune captures (state_after $5D, live POKEY write samples).
  * seeded random states (fixed seeds): engine_sound through gb_speed_engine and the whole
    gb_speed_head+gb_speed_body path (dead check first), road_sound through gb_snd_road_rule,
    vbi_ch4/NES snd_vbi through gb_snd_vbi, all tune steps, gb_snd_frame dispatch (upload mute,
    attract mute, map idle, standings, tune frames, driving frames with held channel 2),
    gb_snd_boot and gb_snd_silence's zeroing rule.
  * the sound_tables_state.* generator is checked for freshness.

Exit 1 on stale tables or any mismatch.
"""
from __future__ import annotations

import json
import random
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import atari_sound_model as am  # noqa: E402
import gb_sound_state_gen as gentab  # noqa: E402

DATA = ROOT / "tests" / "data"
BUILD = ROOT / "build" / "gb_logic"
VECTORS = BUILD / "sound_state_vectors.bin"
EXE = BUILD / "host_sound_state.exe"

PORTA = am.PORTA


def compile_c() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    srcs = [ROOT / "tests" / "host_gb" / "host_sound_state.c",
            ROOT / "src" / "gb" / "game" / "sound_state.c",
            ROOT / "src" / "gb" / "game" / "sound.c",
            ROOT / "src" / "gb" / "game" / "speed.c",
            ROOT / "src" / "gb" / "game" / "state.c",
            ROOT / "src" / "gb" / "game" / "tables_road.c",
            ROOT / "src" / "gb" / "game" / "sound_tables_state.c"]
    cmd = ["zig", "cc", "-std=c99", "-O2", "-I" + str(ROOT / "src" / "gb" / "game"),
           *[str(p) for p in srcs], "-o", str(EXE)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit("C compile failed")


def tables_current() -> bool:
    c, h = gentab.build()
    for path, text in ((ROOT / "src/gb/game/sound_tables_state.c", c),
                       (ROOT / "src/gb/game/sound_tables_state.h", h)):
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            print(f"STALE {path.relative_to(ROOT)}: run python -I tools/gb_sound_state_gen.py")
            return False
    return True


# --------------------------------------------------------------------------- vector records
def rec(op: int, pk_in, z, aux=(0,) * 8, held=(0, 0), exp_pk=(0,) * 8, exp_z03=0, exp_f2n=0, exp_c2n=0) -> bytes:
    assert 0 <= op <= 6 and len(pk_in) == 8 and len(z) == 256 and len(aux) == 8
    assert len(held) == 2 and len(exp_pk) == 8
    e = bytes(list(exp_pk) + [exp_z03 & 0xFF, exp_f2n & 0xFF, exp_c2n & 0xFF])
    return bytes([op]) + bytes(pk_in) + bytes(z) + bytes(aux) + bytes(held) + e


def zp_of(d: dict, hexs: str) -> bytearray:
    z = bytearray(256)
    for a, v in am.state(d, hexs).items():
        if a < 0x100:
            z[a] = v
    return z


def zp_from_dict(d: dict) -> bytearray:
    z = bytearray(256)
    for a, v in d.items():
        if a < 0x100:
            z[a] = v & 0xFF
    return z


def z_to_state(z) -> dict:
    return {i: z[i] for i in range(256)}


# --------------------------------------------------------------------------- Python references
def ref_engine(z, porta: int, fire: bool) -> dict:
    s = z_to_state(z)
    s[0x78] = z[0x02] & 1                  # NES speed.s uses g_02 & 1 for the parity bit
    r = dict.fromkeys(am.REGS, 0)
    am.engine_sound(s, porta, fire, r)
    return r


def ref_road(z) -> tuple[int, int]:
    s = z_to_state(z)
    s[0x02] = (z[0x02] + 1) & 0xFF         # gb_snd_road_rule adds one (end-of-frame rule)
    r = dict.fromkeys(am.REGS, 0)
    am.road_sound(s, 0, r)
    return r["F2"], r["C2"]


def tune_bytes(z) -> list[int]:
    y = z[0x5D]
    c = z[0x5C]
    pk = [0] * 8
    pk[6] = am.T_CH4[y]
    pk[4] = am.T_CH3[y]
    pk[2] = am.T_CH2[y]
    pk[3] = 0xAB & c
    pk[5] = pk[7] = 0xAD & c
    if c & 0x80:
        pk[0] = am.T_CH1[y]
        pk[1] = 0xA9
    else:
        pk[0] = am.T_SORRY[y]
        pk[1] = 0xAF
    return pk


def vbi_ref(z, bdb6: int, pk, map_pend: int) -> None:
    """NES snd.s snd_vbi: channel 4 + $03 countdown (mask: map_pend or tune hides the siren)."""
    if (z[0x5C] & 0x80) and not (map_pend or z[0x5D]) and (z[0x17] & 0x80):
        if bdb6 == 0xB8:
            a = z[0x02] >> 2
            if a >= 0x20:
                a ^= 0x3F
        else:
            a = (z[0x02] & 7) ^ 7
        pk[6] = (a + 0x20) & 0xFF
        x = 0xA8
    else:
        x = z[0x03]
        if x & 0x7F:
            z[0x03] = (z[0x03] - 1) & 0xFF
            if z[0x03] & 0x80:
                pk[7] = z[0x03] & 0x8F
                pk[6] = 0x10
                return
            pk[6] = 0x40
            x = 0xAF
    if z[0x5D] == 0:
        pk[7] = x


def vbi_expect(z, bdb6, pk_in, map_pend):
    pk = list(pk_in)
    zz = bytearray(z)
    vbi_ref(zz, bdb6, pk, map_pend)
    return pk, zz[0x03]


def frame_ref(pk_in, z, bdb6, map_pend, screen, demo, map_req, leg_req, held):
    """NES snd_frame dispatch (without msg_select and conversion), with the GB flag sources."""
    pk = list(pk_in)
    zz = bytearray(z)
    f2n, c2n = held
    if map_req or leg_req or demo:
        pk[1] = pk[3] = pk[5] = pk[7] = 0
        c2n = 0
        return pk, zz[0x03], f2n, c2n
    if map_pend:
        pk[3] = 0
        pk[5] = 0
        if screen:
            pk[1] = 0
        else:
            pk[0] = 0x52
            pk[1] = 0x28 & zz[0x5C]
        c2n = 0
        vbi_ref(zz, bdb6, pk, 1)
        return pk, zz[0x03], f2n, c2n
    if zz[0x5D]:
        tb = tune_bytes(zz)
        for i in range(8):
            pk[i] = tb[i]
        c2n = 0
        vbi_ref(zz, bdb6, pk, 0)          # z[0x5D] != 0 else; siren hidden (tune)
        return pk, zz[0x03], f2n, c2n
    pk[2] = f2n
    pk[3] = c2n
    pk[5] = 0
    vbi_ref(zz, bdb6, pk, 0)
    r = ref_road(zz)                       # end of frame: next driving frame's channel 2
    return pk, zz[0x03], r[0], r[1]


def engine_tag(z, porta, fire) -> str:
    if z[0x69]:
        if not z[0x69] & 0x80:
            return "skid hit"
        if (z[0x69] & 0x0F) >= 9:
            return "skid fade"
        return "skid buzz"
    if not z[0x5C] & 0x80:
        return "attract"
    if z[0x15] & 0x80:
        return "police stop"
    if z[0x20] & 0x40:
        return "pump"
    if z[0x1B] & 0x40:
        return "dead coast"
    if z[0x1B] & 0x80:
        return "push"
    if z[0x25] & 0x80:
        if fire and z[0x5F] in (0x12, 0x13):
            return "offroad hold"
        if fire and z[0x5F] > 0x13:
            return "offroad brake"
        if z[0x5F] >= 0x14:
            return "offroad moving"
        return "offroad low"
    if fire:
        if z[0x5F] >= 0x78:
            return "cap"
        if z[0x1F] and z[0x5F] < (0xF3, 0x10, 0x20, 0x40)[z[0x1F]]:
            return "lug"
        return "engine"
    if z[0xCA] & 0x20:
        return "coast"
    if z[0x5F] == 0:
        return "idle"
    return "brake"


def road_tag(z) -> str:
    f = (z[0x02] + 1) & 0xFF
    if z[0x38] == 0 and (f & 0x1C) == 0:
        return "last-hour beep"
    if z[0x32] and (z[0x5F] == 0 or z[0x1B] & 0x80):
        return "hazard stopped"
    if (z[0x77] & 0x40) and not (z[0x1B] & 0x80) and z[0x5F]:
        return "snow road"
    return "road 6" if z[0x62] else ("road 3" if z[0x63] else "road 0")


def vbi_tag(z, bdb6, map_pend) -> str:
    if (z[0x5C] & 0x80) and (z[0x17] & 0x80):
        if map_pend or z[0x5D]:
            return "siren masked (map/tune)"
        return "siren caught" if bdb6 == 0xB8 else "siren chase"
    if z[0x03] & 0x7F:
        if ((z[0x03] - 1) & 0x80):
            return "beep noise ramp"
        return "beep tone" + (" (tune-gated)" if z[0x5D] else "")
    return "ch4 idle" + (" (tune-gated)" if z[0x5D] else "")


def dispatch_kind(z, map_pend, screen, demo, map_req, leg_req) -> str:
    if map_req or leg_req:
        return "mute (upload/leg request)"
    if demo:
        return "mute (attract)"
    if map_pend:
        return "map standings/route-view" if screen else "map idle"
    if z[0x5D]:
        return "tune WELCOME" if z[0x5C] & 0x80 else "tune SORRY"
    return "driving"


# --------------------------------------------------------------------------- main
def main() -> int:
    if not tables_current():
        return 1
    compile_c()
    recs: list[bytes] = []
    stats = Counter()
    live = Counter()
    cov = Counter()                       # coverage categories

    # =================================================================================== captures
    for p in sorted(DATA.glob("re_snd_*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        if "zp" not in doc:
            continue
        d = am.load(p)
        prev = None
        for i, f in enumerate(d["frames"]):
            pk_end = bytes.fromhex(f["pk"])[:8] if "pk" in f else None
            # ---- main snapshot: driving channels 1+2 or a tune frame
            if "main" in f:
                z = zp_of(d, f["main"])
                s = z_to_state(z)
                name_in = f["in"][0]
                porta = PORTA[name_in]
                fire = bool(f["in"][1])
                if s[0x5D] == 0:
                    r = ref_engine(z, porta, fire)
                    aux = bytes([0, 0, 0, 0, 0, 0, porta, 1 if fire else 0])
                    recs.append(rec(1, (0,) * 8, z, aux, (0, 0),
                                    exp_pk=[r["F1"], r["C1"]] + [0] * 6, exp_z03=s[0x03]))
                    stats["capture main engine (driving)"] += 1
                    cov["engine: " + engine_tag(s, porta, fire)] += 1
                    zr = bytearray(z)
                    zr[0x02] = (z[0x02] - 1) & 0xFF
                    rr = dict.fromkeys(am.REGS, 0)
                    am.road_sound(dict(s), 0, rr)
                    recs.append(rec(2, (0,) * 8, zr, (0,) * 8, (0, 0), exp_f2n=rr["F2"], exp_c2n=rr["C2"]))
                    stats["capture main road (driving)"] += 1
                    cov["road: " + road_tag(s)] += 1
                    if "pk_vbi" in f:
                        live_b = bytes.fromhex(f["pk_vbi"])[:8]
                        if bytes([r["F1"], r["C1"]]) == live_b[0:2]:
                            live["driving ch1 live match"] += 1
                        else:
                            live["driving ch1 live MISMATCH"] += 1
                        if bytes([rr["F2"], rr["C2"]]) == live_b[2:4]:
                            live["driving ch2 live match"] += 1
                        else:
                            live["driving ch2 live MISMATCH"] += 1
                else:
                    s2 = dict(s)
                    r = dict.fromkeys(am.REGS, 0)
                    ended = am.tune(s2, r)
                    if ended:
                        stats["capture main tune-end frames (leg_end silence, skipped)"] += 1
                        if "pk_vbi" in f and bytes.fromhex(f["pk_vbi"])[:8] == bytes(8):
                            live["tune-end live all-zero"] += 1
                        else:
                            live["tune-end live NOT all-zero"] += 1
                    else:
                        zt = bytearray(z)
                        zt[0x5D] = s2[0x5D]
                        tb = tune_bytes(zt)
                        exp_b = [r[k] for k in am.REGS]
                        assert tb == exp_b
                        recs.append(rec(4, (0,) * 8, zt, (0,) * 8, (0, 0), exp_pk=exp_b))
                        stats["capture main tune frames"] += 1
                        cov["tune: " + ("WELCOME" if s[0x5C] & 0x80 else "SORRY")] += 1
                        if "pk_vbi" in f:
                            if bytes.fromhex(f["pk_vbi"])[:8] == bytes(exp_b):
                                live["tune live match"] += 1
                            else:
                                live["tune live MISMATCH"] += 1
            # ---- map snapshot: main_map + map-frame dispatch
            if "map" in f and prev is not None:
                z = zp_of(d, f["map"])
                sm = z_to_state(z)
                sm_ext = am.state(d, f["map"])
                bdb6 = sm_ext.get(0xBDB6, 0)
                r = dict.fromkeys(am.REGS, 0)
                am.main_map({0x4B: sm.get(0x4B, 0), 0x04: sm.get(0x04, 0), 0x5C: sm[0x5C]}, r)
                # full map dispatch expected (model main_map + vbi on the map state + zeroed AUDC2/3)
                exp = frame_ref(prev, z, bdb6, 1, 0, 0, 0, 0, (0x30, 0))
                recs.append(rec(5, prev, z, (bdb6, 1, 0, 0, 0, 0, 0, 0), (0x30, 0),
                                exp_pk=exp[0], exp_z03=exp[1], exp_f2n=exp[2], exp_c2n=exp[3]))
                stats["capture map frames (dispatch)"] += 1
                cov["frame: map idle"] += 1
                if "pk_vbi" in f:
                    live_b = bytes.fromhex(f["pk_vbi"])[:8]
                    if bytes([r["F1"], r["C1"]]) == live_b[0:2]:
                        live["map idle live match"] += 1
                    elif (p.stem, i) == ("re_snd_finish", 664):
                        # docs/STAGE7_SOUND_RE.md: the VBI interrupted between $B7DA and the AUDF1 store
                        # on the first map frame after leg_end; the write lands one frame later.
                        live["map idle live known VBI-timing exception (finish 664)"] += 1
                    else:
                        live["map idle live MISMATCH"] += 1
            # ---- vbi snapshot: channel 4 + $03
            if "vbi" in f and "pk_vbi" in f:
                z = zp_of(d, f["vbi"])
                sv = z_to_state(z)
                sv_ext = am.state(d, f["vbi"])
                bdb6 = sv_ext.get(0xBDB6, 0)
                sv[0xBDB6] = bdb6
                pk_in = bytes.fromhex(f["pk_vbi"])[:8]
                pk_exp, z03_exp = vbi_expect(z, bdb6, pk_in, 0)
                recs.append(rec(3, pk_in, z, (bdb6, 0, 0, 0, 0, 0, 0, 0), (0, 0),
                                exp_pk=pk_exp, exp_z03=z03_exp))
                stats["capture vbi frames"] += 1
                cov["vbi: " + vbi_tag(z, bdb6, 0)] += 1
                # model equivalence: am.vbi_ch4 on the same state when the siren is not tune-masked
                if "end" in f:
                    send = z_to_state(zp_of(d, f["end"]))
                    if z03_exp == send[0x03]:
                        live["vbi $03 model==end"] += 1
                    else:
                        live["vbi $03 model!=end MISMATCH"] += 1
                    if not (send.get(0x04, 0) >= 2 or send.get(0x4B, 0) & 0x80):
                        live_n = bytes.fromhex(f["pk"])[:8]
                        if pk_exp[6] == live_n[6] and pk_exp[7] == live_n[7]:
                            live["vbi AUDF4/AUDC4 live match"] += 1
                        else:
                            live["vbi AUDF4/AUDC4 live MISMATCH"] += 1
                    else:
                        live["vbi frames skipped for pause/idle blanking"] += 1
                # compare with the non-NES-masked model vbi_ch4 where valid (no tune/siren overlap)
                if not (z[0x5D] != 0 and z[0x5C] & 0x80 and z[0x17] & 0x80):
                    rr = dict.fromkeys(am.REGS, 0)
                    rr["F4"], rr["C4"] = pk_in[6], pk_in[7]
                    zz = dict(sv)
                    am.vbi_ch4(zz, rr)
                    ok = (rr["F4"] == pk_exp[6] and rr["C4"] == pk_exp[7] and zz[0x03] == z03_exp)
                    if z[0x5D] & 0x80:
                        ok = False                     # model allows C4 in that invalid step range
                    live["vbi ref==am.vbi_ch4" if ok else "vbi ref!=am.vbi_ch4"] += 1
            if pk_end is not None:
                prev = pk_end

    # ---- tune frame captures (re_snd_tuneframes.json)
    tf = json.loads((DATA / "re_snd_tuneframes.json").read_text(encoding="utf-8"))
    for name, scen in tf.items():
        st_after = scen["state_after"]
        st = scen["state"]
        c5c = st_after["$5C"]
        step = st_after["$5D"]
        if name == "driving":
            stats["tuneframes driving scenario (no tune; covered by captures/fuzz)"] += 1
            continue
        z = bytearray(256)
        z[0x5C] = c5c
        z[0x5D] = step
        exp_b = tune_bytes(z)
        recs.append(rec(4, (0,) * 8, z, (0,) * 8, (0, 0), exp_pk=exp_b))
        stats["tuneframes tune captures"] += 1
        cov["tune: capture " + name] += 1
        smp = scen["pokey_writes"]["sample"][:8]
        got_live = [0] * 8
        for w in smp:
            got_live[w["reg"]] = w["value"]
        # The write sample covers the 10 frames after `state`; `state_after` is 10 frames later, so
        # the first sample is an earlier tune step of the same tune (player steps every 2 frames,
        # SORRY every 8).  Check the sample is a valid tune frame of this tune's table.
        mode_welcome = bool(c5c & 0x80)
        n_steps = 0x60 if mode_welcome else 0x22
        hits = []
        for y in range(n_steps):
            zz = bytearray(256)
            zz[0x5C] = c5c
            zz[0x5D] = y
            if tune_bytes(zz) == got_live:
                hits.append(y)
        if hits:
            live["tuneframes sample matches tune step(s)"] += 1
            cov[f"tuneframes {name} sample steps: {hits[0]}..{hits[-1]} (state_after step {step})"] += 1
        else:
            live["tuneframes sample MISMATCH"] += 1

    # =================================================================================== fuzz
    rng = random.Random(0x50D5)
    edges_audc = [0x00, 0x20, 0x27, 0x2F, 0x80, 0x87, 0x8F, 0xA0, 0xA8, 0xA9, 0xAB, 0xAD, 0xAF,
                  0xC0, 0xC3, 0xC6, 0xC8, 0xFF, 0x04, 0x05]

    def rand_speed_state():
        z = bytearray(256)
        sp = rng.choice([rng.randrange(0x80), rng.choice([0, 1, 2, 3]), rng.randrange(0x09, 0x16),
                         rng.randrange(0x1B, 0x22), rng.randrange(0x3C, 0x43), rng.randrange(0x74, 0x80)])
        z[0x5F] = sp
        z[0x1F] = rng.randrange(4)
        z[0x02] = rng.randrange(256)
        z[0x78] = z[0x02] & 1
        z[0x12] = rng.choice([0, 0, 1, rng.randrange(0x2B)])
        z[0x2A] = rng.choice([rng.randrange(256), rng.randrange(0x30)])
        z[0x1B] = rng.choice([0, 0, 0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        z[0x1C] = rng.choice([0, 0x80])
        z[0x15] = 0 if rng.random() < 0.9 else rng.randrange(0x80, 0x100)
        z[0x20] = 0 if rng.random() < 0.9 else rng.choice([0x40, 0xFF])
        z[0x25] = rng.choice([0, 0, 0xFF])
        z[0x5C] = 0xFF if rng.random() < 0.85 else rng.choice([0, 0x80, 0x7F])
        z[0x69] = 0 if rng.random() < 0.85 else rng.randrange(1, 256)
        z[0x77] = rng.choice([0, 0x20, 0x40, 0x48, 0xBF])
        z[0x19] = rng.choice([0, 1, 0x7F, 0x80, rng.randrange(256)])
        z[0x23] = rng.choice([0, 1, 0x2A, rng.randrange(43)])
        z[0x5D] = rng.choice([0, 0, 0, 1])
        z[0x3F] = rng.randrange(256)
        z[0x26] = z[0x3F] if z[0x25] == 0 else (z[0x3F] + rng.choice([0, 0x10, 0x29, 0x50, -0x40])) & 0xFF
        if z[0x25]:
            z[0x26] = (z[0x3F] + rng.choice([0x29, 0x40, 0x80, -0x40])) & 0xFF
        z[0x1E] = rng.randrange(256)
        porta = rng.choice(list(PORTA.values())) if rng.random() < 0.5 else rng.randrange(16)
        fire = rng.random() < 0.55
        z[0xCA] = (porta << 4) & 0xFF
        if z[0x25]:
            z[0xCA] &= 0xDF
        return z, porta, fire

    # ---- engine + full body fuzz
    for i in range(6000):
        z, porta, fire = rand_speed_state()
        r = ref_engine(z, porta, fire)
        aux = bytes([0, 0, 0, 0, 0, 0, porta, 1 if fire else 0])
        recs.append(rec(1, (0,) * 8, z, aux, (0, 0), exp_pk=[r["F1"], r["C1"]] + [0] * 6))
        stats["fuzz engine (gb_speed_engine)"] += 1
        cov["engine fuzz: " + engine_tag(z, porta, fire)] += 1
        # full gb_speed_head + gb_speed_body: Python head + dead check, then engine_sound
        z2, porta2, fire2 = rand_speed_state()
        s = z_to_state(z2)
        d = (z2[0x3F] - z2[0x26]) & 0xFF
        if z2[0x3F] < z2[0x26]:
            d ^= 0xFF
        off = d >= 0x29
        ca = (porta2 << 4) & 0xFF
        if off:
            ca &= 0xDF
        s[0x25] = 0xFF if off else 0
        s[0xCA] = ca
        if s[0x5D] == 0 and s[0x5C] & 0x80 and ((s[0x19] & 0x80) or s[0x23] == 0):
            if s[0x5F] != 0 and not s[0x1B] & 0x80:
                s[0x1B] |= 0x40
                if s[0x02] & 0x0F == 0:
                    s[0x5F] = (s[0x5F] - 1) & 0xFF
            else:
                s[0x1F] = 0
                s[0x1B] = (s[0x1B] & 0xBF) | 0x80
        s[0x78] = z2[0x02] & 1
        r = dict.fromkeys(am.REGS, 0)
        am.engine_sound(s, porta2, fire2, r)
        aux2 = bytes([0, 0, 0, 0, 0, 0, porta2, 1 if fire2 else 0])
        recs.append(rec(6, (0,) * 8, z2, aux2, (0, 0), exp_pk=[r["F1"], r["C1"]] + [0] * 6))
        stats["fuzz full speed body"] += 1
        cov["speed body fuzz: " + engine_tag(z2, porta2, fire2)] += 1

    # ---- road rule fuzz
    for i in range(6000):
        z = bytearray(256)
        z[0x02] = rng.choice([0, 1, 2, 3, 0x1C, 0x1D, 0xE3, 0xE4, rng.randrange(256)])
        z[0x38] = rng.choice([0, 0, 0, 1, 8])
        z[0x32] = rng.choice([0, 0, 0, 1, 4])
        z[0x5C] = rng.choice([0, 0xFF, 0x80, 0x0F, rng.randrange(256)])
        z[0x5F] = rng.choice([0, 1, 2, 0x12, 0x14, rng.randrange(256)])
        z[0x1B] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        z[0x62] = rng.choice([0, 1, 0x80])
        z[0x63] = rng.choice([0, 1, 0x80])
        z[0x77] = rng.choice([0, 0x40, 0x20, 0xFF])
        f2, c2 = ref_road(z)
        recs.append(rec(2, (0,) * 8, z, (0,) * 8, (0, 0), exp_f2n=f2, exp_c2n=c2))
        stats["fuzz road rule"] += 1
        cov["road fuzz: " + road_tag(z)] += 1
    # deterministic road sweep: all 256 frame counters x last-hour/snow/road combos
    for f02 in range(256):
        z = bytearray(256)
        z[0x02] = (f02 - 1) & 0xFF
        z[0x5C] = 0xFF
        z[0x5F] = 10
        f2, c2 = ref_road(z)
        recs.append(rec(2, (0,) * 8, z, (0,) * 8, (0, 0), exp_f2n=f2, exp_c2n=c2))
        stats["sweep road (all frame counters)"] += 1

    # ---- VBI fuzz + sweeps
    for i in range(6000):
        z = bytearray(256)
        z[0x02] = rng.randrange(256)
        z[0x5C] = rng.choice([0xFF, 0xFF, 0, 0x80])
        z[0x5D] = rng.choice([0, 0, 0, 1, 0x21, 0x5F])
        z[0x17] = rng.choice([0, 0, 0x80, 0xC0, 0x40])
        z[0x03] = rng.choice([0, 1, 2, 0x7F, 0x80, 0x81, 0x8F, 0xFF, rng.randrange(256)])
        bdb6 = rng.choice([0xB8, 0xC2])
        pend = 1 if rng.random() < 0.15 else 0
        pk_in = bytes(rng.randrange(256) for _ in range(8))
        pk_exp, z03 = vbi_expect(z, bdb6, pk_in, pend)
        recs.append(rec(3, pk_in, z, (bdb6, pend, 0, 0, 0, 0, 0, 0), (0, 0), exp_pk=pk_exp, exp_z03=z03))
        stats["fuzz vbi"] += 1
        cov["vbi fuzz: " + vbi_tag(z, bdb6, pend)] += 1
    for v03 in range(256):
        for siren in (0, 1):
            z = bytearray(256)
            z[0x02] = (v03 * 7) & 0xFF
            z[0x5C] = 0xFF
            z[0x17] = 0x80 if siren else 0
            z[0x03] = v03
            z[0x5D] = 0
            bdb6 = 0xB8 if siren else 0xC2
            pk_in = bytes([0] * 6 + [0x11, 0x22])
            pk_exp, z03 = vbi_expect(z, bdb6, pk_in, 0)
            recs.append(rec(3, pk_in, z, (bdb6, 0, 0, 0, 0, 0, 0, 0), (0, 0), exp_pk=pk_exp, exp_z03=z03))
            stats["sweep vbi ($03 all 256 x siren/no)"] += 1

    # ---- tune sweeps
    for c, n_steps in ((0xFF, 0x60), (0x80, 0x60), (0x00, 0x22), (0x7F, 0x22)):
        for step in range(n_steps):
            z = bytearray(256)
            z[0x5C] = c
            z[0x5D] = step
            exp_b = tune_bytes(z)
            recs.append(rec(4, (0,) * 8, z, (0,) * 8, (0, 0), exp_pk=exp_b))
            stats["sweep tune steps"] += 1
            cov["tune sweep: " + ("WELCOME" if c & 0x80 else "SORRY")] += 1

    # ---- dispatch fuzz (gb_snd_frame)
    for i in range(15000):
        z = bytearray(256)
        z[0x02] = rng.randrange(256)
        z[0x03] = rng.choice([0, 0, 2, 0x7F, 0x80, 0x81, 0x8F, 0xFF, rng.randrange(256)])
        z[0x17] = rng.choice([0, 0, 1, 0x40, 0x80, 0xC0, 0xC1])
        z[0x5C] = rng.choice([0xFF, 0xFF, 0, 0x80, 0x7F])
        z[0x5D] = 0
        demo = 1 if rng.random() < 0.05 else 0
        map_req = 1 if rng.random() < 0.03 else 0
        leg_req = 1 if rng.random() < 0.03 else 0
        map_pend = 1 if rng.random() < 0.25 else 0
        screen = rng.choice([0, 0, 1, 2]) if map_pend else 0
        frz_not_map = (not map_pend) and rng.random() < 0.12
        if frz_not_map:
            z[0x5D] = rng.randrange(1, 0x60 if z[0x5C] & 0x80 else 0x22)
        elif map_pend and rng.random() < 0.2:
            z[0x5D] = rng.randrange(0, 0x60 if z[0x5C] & 0x80 else 0x22)
        z[0x38] = rng.choice([0, 0, 1, 8])
        z[0x32] = rng.choice([0, 0, 1, 4])
        z[0x5F] = rng.choice([0, 1, 20, 0x78, rng.randrange(256)])
        z[0x1B] = rng.choice([0, 0x40, 0x80, 0xC0, rng.randrange(256)])
        z[0x62] = rng.choice([0, 0, 1, 0x80])
        z[0x63] = rng.choice([0, 0, 1, 0x80])
        z[0x77] = rng.choice([0, 0x40, 0x20])
        bdb6 = rng.choice([0xB8, 0xC2])
        pk_in = bytes(rng.randrange(256) for _ in range(8))
        held = (rng.randrange(256), rng.randrange(256))
        exp = frame_ref(pk_in, z, bdb6, map_pend, screen, demo, map_req, leg_req, held)
        aux = bytes([bdb6, map_pend, screen, demo, map_req, leg_req, 0, 0])
        recs.append(rec(5, pk_in, z, aux, held, exp_pk=exp[0], exp_z03=exp[1], exp_f2n=exp[2], exp_c2n=exp[3]))
        stats["fuzz frame dispatch"] += 1
        cov["frame: " + dispatch_kind(z, map_pend, screen, demo, map_req, leg_req)] += 1

    # ---- boot
    for i in range(16):
        z = bytearray(256)
        z[0x03] = rng.randrange(256)
        z[0x5D] = rng.randrange(256)
        pk_in = bytes(rng.randrange(256) for _ in range(8))
        held = (rng.randrange(256), rng.randrange(256))
        recs.append(rec(0, pk_in, z, (0,) * 8, held, exp_pk=(0,) * 8, exp_z03=z[0x03], exp_f2n=0x30, exp_c2n=0))
        stats["boot"] += 1

    with open(VECTORS, "wb") as fh:
        fh.write(b"GBSS" + struct.pack("<I", len(recs)) + b"".join(recs))
    print(f"sound-state vectors: {len(recs)} records, {VECTORS.stat().st_size} bytes")
    print("--- records by source ---")
    for k in sorted(stats):
        print(f"  {k:52s} {stats[k]:7d}")
    print("--- live Atari register comparisons ---")
    for k in sorted(live):
        print(f"  {k:52s} {live[k]:7d}")
    print("--- coverage categories ---")
    for k in sorted(cov):
        print(f"  {k:52s} {cov[k]:7d}")
    bad_live = {k: v for k, v in live.items() if "MISMATCH" in k or "NOT all-zero" in k or "!=" in k}
    if bad_live:
        print("WARNING live/model discrepancies:", bad_live)
    r = subprocess.run([str(EXE), str(VECTORS)], capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        print("SOUND STATE HOST CHECK FAILED")
        return 1
    if bad_live:
        print("SOUND STATE HOST CHECK FAILED (live register comparisons)")
        return 1
    print("SOUND STATE HOST CHECK PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
