#!/usr/bin/env python3
"""Stage 7: reference model of every POKEY write and of the driving message line (docs/STAGE7_SOUND_RE.md).

The functions take the game state as a dict {address: byte} and write the eight audio registers into `r`
(keys "F1".."F4", "C1".."C4"), in the order and from the state the original uses. All tables are read from the
extracted load image. `check` replays the per-frame captures of tools/atari_sound_capture.py: every frame the
model starts from the registers observed at the end of the previous frame, so mismatches do not cascade.

    python -I tools/atari_sound_model.py check [tests/data/re_snd_*.json] [--show N] [--json OUT]
    python -I tools/atari_sound_model.py tables          # tables and message texts, from the image
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMG = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()

REGS = ("F1", "C1", "F2", "C2", "F3", "C3", "F4", "C4")
PORTA = {"centre": 0x0F, "up": 0x0E, "down": 0x0D, "left": 0x0B, "right": 0x07,
         "upleft": 0x0A, "upright": 0x06, "downleft": 0x09, "downright": 0x05}


def tab(addr: int, n: int) -> bytes:
    return IMG[addr:addr + n]


GEAR_MASK = tab(0x9373, 4)          # speed & mask -> index into the gear's pitch table
GEAR_PITCH_LO = tab(0x10A6, 4)      # low byte of the pitch table (page $14) per gear
LUG_BELOW = tab(0x1098, 4)          # gear > 0 and speed below this -> lug pitch
LUG_PITCH = tab(0x10B5, 4)
ACC_FRAC = tab(0x108C, 4)
BAND = tab(0x109B, 4)
CAP = tab(0x109C, 4)
GEAR_BY_SPEED = tab(0x9283, 8)
T_CH4 = tab(0x88DC, 0x60)
T_CH3 = tab(0x899C, 0x60)
T_CH2 = tab(0x13C3, 0x60)
T_CH1 = tab(0x893C, 0x60)
T_SORRY = tab(0x990E, 0x22)


def silence(r: dict) -> None:
    """sub_7A5B."""
    r["C1"] = r["C2"] = r["C3"] = r["C4"] = 0


def auto_gear(s: dict) -> None:
    s[0x1F] = GEAR_BY_SPEED[(s[0x5F] >> 4) & 7]


def offroad_gate(s: dict) -> bool:
    """$8435. Returns the carry: True = no borrow (nothing happens this frame)."""
    auto_gear(s)
    a = (s[0x5F] + 0x10) & 0xFF if s[0x5F] else 0
    carry = s[0x2A] >= a
    s[0x2A] = (s[0x2A] - a) & 0xFF
    return carry


def push_step(s: dict, fire: bool) -> None:
    """sub_7B50."""
    if s[0x02] & 0x1F == 0:
        s[0x5F] = (s[0x5F] - 1) & 0xFF
    if fire:
        if not s[0x1C] & 0x80:
            if s[0x5F] < 0x10:
                s[0x5F] += 1
            s[0x1C] = 0x80
    else:
        s[0x1C] = 0
        s[0x1F] = 0


# ---------------------------------------------------------------- channel 2: road / traffic / last hour ($A6D2)
def road_sound(s: dict, x_in: int, r: dict) -> None:
    pitch = 0x30
    if s[0x38] == 0 and s[0x02] & 0x1C == 0:            # last hour of the leg timer
        pitch, vol, dist = 0xAF, 0x0F, 0xA0
    else:
        vol, dist = 0, x_in                              # dist = whatever speed_update left in X
        stopped_on_hazard = s[0x32] != 0 and (s[0x5F] == 0 or s[0x1B] & 0x80)
        if not stopped_on_hazard:
            dist, vol = 0xC0, 6                          # object in slot 1 ($62)
            if s[0x62] == 0:
                vol = 3                                  # object in slot 2 ($63)
                if s[0x63] == 0:
                    vol = 0
            if s[0x77] & 0x40 and not s[0x1B] & 0x80 and s[0x5F]:     # snow road
                pitch, dist, vol = 0x05, 0x00, 4
    r["C2"] = (vol & s[0x5C] & 0x0F) | dist
    r["F2"] = pitch


# ---------------------------------------------------------------- channel 1: engine / skid / brake ($A72A)
def engine_sound(s: dict, porta: int, fire: bool, r: dict) -> None:
    par = s[0x78]
    gear = s[0x1F]
    if s[0x5F] == 0:
        pitch = 0x52
    else:
        pitch = IMG[(0x1400 | GEAR_PITCH_LO[gear]) + (s[0x5F] & GEAR_MASK[gear])]

    def volume(y: int, dist: int) -> None:                # $A8B3
        if s[0x77] & 0x40:
            y >>= 1
        r["C1"] = (y & s[0x5C] & 0x0F) | dist

    def noise() -> None:                                  # $A891: off road / push scrape
        r["F1"] = (((s[0x5F] >> 3) ^ 0x0F) + 0x1F) & 0xFF
        volume(0x0F, 0x80)

    def brake_or_offroad() -> None:                       # $A86D
        if s[0x25] & 0x80:
            carry = offroad_gate(s)
            y = 0x07 if s[0x1B] == 0 else 0
            if carry:
                return volume(y, 0x20)
            if s[0x5F] >= 0x14 or not fire:
                s[0x5F] = (s[0x5F] - 2) & 0xFF
            return noise()
        if s[0x5F] == 0:
            return volume(7, 0x20)
        auto_gear(s)
        s[0x5F] -= 1
        r["F1"] = 0x0A | par
        return volume(8, 0xC0)

    def coast_or_brake() -> None:                         # $A860
        if not s[0xCA] & 0x20:                            # stick down (forced when off road)
            return brake_or_offroad()
        return volume(0 if s[0x1B] & 0x40 else 7, 0x20)

    skid = s[0x69]
    if skid:                                              # $A745: nothing else runs while skidding
        if skid < 0x80:
            y, f, dist = 0x0F, 0x1A, 0x20
        elif skid & 0x0F >= 9:
            n = skid & 0x0F
            y, f, dist = n, n ^ 0x0F, 0x00
        else:
            y, f, dist = 0x05, 0x0A, 0xC0
        r["F1"] = f | par
        r["C1"] = (y & s[0x5C] & 0x0F) | dist             # not halved on snow
        return
    r["F1"] = pitch
    if gear and s[0x5F] < LUG_BELOW[gear]:
        r["F1"] = LUG_PITCH[gear]
    if not s[0x5C] & 0x80:                                # attract: creep, AUDC1 volume 0
        if s[0x5F] <= 0x46 and s[0x02] & 7 == 0:
            s[0x5F] += 1
            auto_gear(s)
        r["C1"] = 0x20                                    # note: jumps past the snow halving
        return
    if s[0x15] & 0x80:                                    # pulled over by the police
        return brake_or_offroad()
    if s[0x20] & 0x40:                                    # at the pump
        return volume(0, 0x20)
    if s[0x1B] & 0x40:                                    # dead, still rolling
        return coast_or_brake()
    if s[0x1B] & 0x80:                                    # pushing
        push_step(s, fire)
        if offroad_gate(s):
            return volume(0, 0x20)
        return noise()
    if s[0x12]:
        s[0x12] -= 1
    elif porta == 0x0E:                                   # stick exactly up
        if fire:
            r["F1"] = 0x13
        else:
            s[0x12] = 0x2A
            if s[0x1F] < 3:
                s[0x1F] += 1
    if not fire:
        return coast_or_brake()
    if s[0x25] & 0x80:
        if s[0x5F] in (0x12, 0x13):
            if offroad_gate(s):
                return volume(7, 0x20)
            return noise()
        if s[0x5F] > 0x13:
            return coast_or_brake()
    if s[0x5F] >= 0x78:                                   # absolute cap: volume stays 7
        return volume(7, 0x20)
    return volume(0x0F, 0x20)


# ---------------------------------------------------------------- tunes ($A60A)
def tune(s: dict, r: dict) -> bool:
    """One tune frame (tune_step $5D != 0). Returns True when the tune ended on this frame (leg_end follows)."""
    player = bool(s[0x5C] & 0x80)
    y = s[0x5D]
    s[0x14] = (s[0x14] - 1) & 0xFF
    if s[0x14] & 0x80:
        s[0x14] = 2 if player else 7
        y += 1
        if y == (0x60 if player else 0x22):
            y = 0
        s[0x5D] = y
    r["F4"], r["F3"], r["F2"] = T_CH4[y], T_CH3[y], T_CH2[y]
    r["F1"] = T_CH1[y] if player else T_SORRY[y]
    r["C1"] = 0xA9 if player else 0xAF
    r["C2"] = 0xAB & s[0x5C]
    r["C3"] = r["C4"] = 0xAD & s[0x5C]
    return y == 0


def main_drive(s: dict, x_in: int, porta: int, fire: bool, r: dict) -> None:
    """Main-loop sound of one driving frame, from the state at $A603."""
    if s[0x5D]:
        tune(s, r)
        return
    road_sound(s, x_in, r)
    engine_sound(s, porta, fire, r)


def main_map(s: dict, r: dict) -> None:
    """map_frame $B7DA: idle engine on channel 1."""
    r["F1"] = 0x52
    v = 0x28
    if s[0x4B] & 0x80 or s[0x04]:
        v = 0x20
    r["C1"] = v & s[0x5C]


# ---------------------------------------------------------------- VBI: channel 4 ($BDA7-$BDF5)
def siren_pitch(frame: int, caught: bool) -> int:
    if caught:                                            # $BDB5 patched to $B8
        a = frame >> 2
        if a >= 0x20:
            a ^= 0x3F
    else:
        a = (frame & 7) ^ 7
    return 0x20 + a


def vbi_ch4(s: dict, r: dict) -> None:
    """s[0x03] is decremented here (not while the siren sounds)."""
    if s[0x5C] & 0x80 and s[0x17] & 0x80:
        r["F4"] = siren_pitch(s[0x02], s[0xBDB6] == 0xB8)
        x = 0xA8
    else:
        x = s[0x03]
        if x & 0x7F:
            s[0x03] -= 1
            if s[0x03] & 0x80:                            # noise ramp: ignores the tune
                r["C4"] = s[0x03] & 0x8F
                r["F4"] = 0x10
                return
            x = 0xAF
            r["F4"] = 0x40
    if s[0x5D] == 0 or s[0x5D] & 0x80:
        r["C4"] = x


def vbi_after(s: dict, r: dict) -> None:
    """$BE0A (not on the standings screen) and $BFA0: pause and idle blanking silence everything."""
    if s[0x077E] & 0x80:
        return
    if s[0x04] >= 2:
        silence(r)
    if s[0x4B] & 0x80:
        silence(r)


# ---------------------------------------------------------------- message line (VBI $BED4-$BF72)
def msg_index(s: dict) -> int | str:
    """-> 0..13 (tab_8CFC/8D0A) or "attract"."""
    if not s[0x5C] & 0x80:
        return 9 if s[0x5D] else "attract"
    if s[0x5D]:
        return 1
    if s[0x17] & 0xC0 == 0xC0 and s[0x5F] == 0 and s[0x76] == 0:
        return 10 if s[0x15] & 0x40 else 7
    if s[0x20] & 0x40:
        return 11
    if s[0x3A]:
        if s[0x1A] >= 2 or (s[0x3A] & 0xF0 and s[0x3A] & 0x0F < 2):
            return 8 if s[0x20] & 1 else 12
    if s[0x1B] & 0x40:
        return 4 if s[0x23] else 5
    if s[0x1B] & 0x80:
        return 6
    if s[0x17] & 0x80:
        return 3
    if s[0x3A] in (0x12, 0x13):
        return 13
    if s[0x23] < 9:
        return 2
    return 0


def msg_address(s: dict) -> int:
    i = msg_index(s)
    if i == "attract":
        return 0x8A00 | s[0xBEE4]
    return IMG[0x8CFC + i] | IMG[0x8D0A + i] << 8


# ============================================================================ capture check
def load(path: Path) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    d["addrs"] = [int(x, 16) for x in d["zp"] + d["ext"]]
    return d


def state(d: dict, hexs: str) -> dict:
    return dict(zip(d["addrs"], bytes.fromhex(hexs)))


def regs(hexs: str) -> dict:
    return dict(zip(REGS, bytes.fromhex(hexs)[:8]))


def category(d_frame: dict, d: dict) -> str:
    """Which sound this main-loop frame exercises (for the per-sound counts)."""
    s = state(d, d_frame["main"])
    fire = bool(d_frame["in"][1])
    if s[0x5D]:
        return "tune WELCOME" if s[0x5C] else "tune SORRY"
    if not s[0x5C]:
        return "attract/demo"
    if s[0x69]:
        return "skid"
    if s[0x15] & 0x80:
        return "police stop"
    if s[0x20] & 0x40:
        return "pump"
    if s[0x1B] & 0x80:
        return "pushing"
    if s[0x1B] & 0x40:
        return "dead rolling"
    if s[0x25] & 0x80:
        return "off road"
    if not fire and not s[0xCA] & 0x20 and s[0x5F]:
        return "brake"
    return "engine"


def check(paths: list[Path], show: int, out_json: Path | None) -> int:
    seen, bad = Counter(), Counter()
    shown = 0
    per_file = {}
    total_frames = 0
    for p in paths:
        d = load(p)
        prev = None
        fbad = 0
        for i, f in enumerate(d["frames"]):
            total_frames += 1
            pk_end = regs(f["pk"])
            if prev is None:
                prev = pk_end
                continue
            errs = []

            def cmp(cat: str, got: dict, exp: dict) -> None:
                nonlocal fbad
                seen[cat] += 1
                diff = {k: (got[k], exp[k]) for k in REGS if got[k] != exp[k]}
                if diff:
                    bad[cat] += 1
                    fbad += 1
                    errs.append((cat, diff))

            r = dict(prev)
            events = f.get("ev", [])
            if any(k == "reset" for k, _, _ in events):
                r = dict.fromkeys(REGS, 0)
            before = [c for k, c, after_vbi in events if k == "sil" and not after_vbi]
            if "vbi" in f:
                vs = state(d, f["vbi"])
                for name in ("main", "map"):
                    if name not in f:
                        continue
                    s = state(d, f[name])
                    if name == "main":
                        main_drive(s, f["x"], PORTA[f["in"][0]], bool(f["in"][1]), r)
                        cat = category(f, d)
                    else:
                        main_map(s, r)
                        cat = "map idle"
                    if before:                    # sub_7A5B ran in the main loop this frame
                        if "8000" <= before[-1] <= "80FB" and "main" in f and state(d, f["main"])[0x5D]:
                            silence(r)            # leg_end: silence after the last tune step
                    cmp(cat, regs(f["pk_vbi"]), r)
                    if name == "main":            # state the sound code itself updates ($14 tune counter, $5D step,
                        for a in ((0x14, 0x5D) if state(d, f[name])[0x5D] else (0x12, 0x2A)):   # lock, gate)
                            key = f"state ${a:02X} after main"
                            seen[key] += 1
                            if s[a] != vs[a] and not (a == 0x5D and vs[a] == 0):
                                bad[key] += 1
                                fbad += 1
                                errs.append((key, {"got": vs[a], "model": s[a]}))
                if "main" not in f and "map" not in f:
                    if before:
                        silence(r)
                    cmp("no main sound code", regs(f["pk_vbi"]), r)
                # VBI
                base = regs(f["pk_vbi"])
                vbi_ch4(vs, base)
                vbi_after(state(d, f["end"]), base)
                s = state(d, f["vbi"])
                if s[0x5C] and s[0x17] & 0x80:
                    cat = "siren caught" if s[0xBDB6] == 0xB8 else "siren chase"
                elif s[0x03] & 0x80 and s[0x03] & 0x7F:
                    cat = "beep noise ramp"
                elif s[0x03] & 0x7F:
                    cat = "beep tone"
                else:
                    cat = "ch4 idle"
                if s[0x04] >= 2:
                    cat = "pause silence"
                cmp("VBI " + cat, pk_end, base)
                seen["state $03 after VBI"] += 1
                if vs[0x03] != state(d, f["end"])[0x03]:
                    bad["state $03 after VBI"] += 1
                    fbad += 1
                    errs.append(("state $03 after VBI", {"got": state(d, f["end"])[0x03], "model": vs[0x03]}))
                if "lms" in f:
                    lms = bytes.fromhex(f["lms"])
                    seen["message"] += 1
                    if (lms[0] | lms[1] << 8) != msg_address(vs):
                        bad["message"] += 1
                        errs.append(("message", {"got": f"{lms[1]:02X}{lms[0]:02X}",
                                                 "exp": f"{msg_address(vs):04X}", "idx": msg_index(vs)}))
            if errs and shown < show:
                shown += 1
                print(f"{p.name} #{i} {f.get('mark', '')} in={f['in']} ev={events}")
                for cat, diff in errs:
                    print("    " + cat + ": " + ", ".join(
                        f"{k} got {v[0]:02X} model {v[1]:02X}" if isinstance(v, tuple) else f"{k}={v}"
                        for k, v in diff.items()))
            prev = pk_end
        per_file[p.name] = {"frames": len(d["frames"]), "mismatches": fbad,
                            "tables_match_image": all(
                                bytes.fromhex(v) == IMG[int(k.split("@")[0], 16):][:len(v) // 2]
                                for k, v in d.get("tables", {}).items())}
    print(f"\n{total_frames} frames")
    for k, v in per_file.items():
        print(f"  {k:32s} {v['frames']:6d} frames  {v['mismatches']:4d} mismatches"
              f"  tables {'ok' if v['tables_match_image'] else 'DIFFER'}")
    print("\ncategory                  compared  mismatched")
    for k in sorted(seen):
        print(f"  {k:24s} {seen[k]:8d} {bad[k]:8d}")
    if out_json:
        out_json.write_text(json.dumps({"files": per_file, "seen": seen, "bad": bad}, indent=1) + "\n",
                            encoding="utf-8")
    return 1 if sum(bad.values()) else 0


def scr_text(b: bytes) -> str:
    return "".join(chr((c & 0x3F) + 32) for c in b)


def tables() -> None:
    def hexrows(addr: int, n: int) -> None:
        for i in range(0, n, 16):
            print(f"  ${addr + i:04X}: " + " ".join(f"{x:02X}" for x in IMG[addr + i:addr + min(i + 16, n)]))

    for name, addr, n in (("engine pitch $1423-$145B", 0x1423, 0x39), ("gear mask", 0x9373, 4),
                          ("pitch table low byte", 0x10A6, 4), ("lug below", 0x1098, 4), ("lug pitch", 0x10B5, 4),
                          ("gear by speed>>4", 0x9283, 8), ("traffic skid nibble by speed>>4", 0x9320, 8),
                          ("skid value by hazard, view_x >= 0", 0x1066, 5), ("skid value, view_x < 0", 0x106B, 5),
                          ("tune AUDF1", 0x893C, 0x60), ("tune AUDF2", 0x13C3, 0x60), ("tune AUDF3", 0x899C, 0x60),
                          ("tune AUDF4", 0x88DC, 0x60), ("SORRY AUDF1", 0x990E, 0x22)):
        print(f"{name}  (${addr:04X}, {n} bytes)")
        hexrows(addr, n)
    print("messages (16 bytes of screen code, colour bits 7-6 = 0)")
    for i, addr in enumerate([IMG[0x8CFC + i] | IMG[0x8D0A + i] << 8 for i in range(14)] + [0x8A0C, 0x8A1B]):
        b = IMG[addr:addr + 16]
        print(f"  {i if i < 14 else 'att':>3} ${addr:04X} " + " ".join(f"{x:02X}" for x in b) + f"  |{scr_text(b)}|")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("check", "tables"))
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--show", type=int, default=20)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    if args.cmd == "tables":
        tables()
        return 0
    files = args.files or [p for p in sorted((ROOT / "tests" / "data").glob("re_snd_*.json"))
                          if p.name != "re_snd_tuneframes.json"]
    return check(files, args.show, args.json)


if __name__ == "__main__":
    raise SystemExit(main())
