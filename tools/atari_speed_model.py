#!/usr/bin/env python3
"""Stage 5 step 1: per-frame model of the Atari speed / throttle / coast / brake / gears / off-road / over-rev logic.

Carried over from the listing (docs/atari_disasm_a000_bfff.txt, _8000_9fff, _4000_7fff), write-up in
docs/STAGE5_SPEED_RE.md. One call of `frame()` = the speed part of one Atari driving logic frame:

    $A2E7-$A317  speed_update head: $25 off-road flag (|$3F-$26| >= value $29), stick_bits $CA (bit5 cleared off road)
    ($A319-$A39C collisions / auto gear on a collision: NOT modelled, frames with a contact are excluded)
    $A580-$A5AB  car_dead_check (fuel 0 or $19 bit7)
    $A72A-$A795  rpm byte $AC (+ lug override)
    $A797-$A8C8  attract creep / police / pump / dead / push / shift lock / manual upshift / throttle / coast / brake /
                 off road ($8435 offroad_gate, $83A0 auto_gear), clamp
    $A8CA-$A906  overrev_check ($19, rpm box HPOS SMC $8F10), rpm needle target SMC $BB22

Validation traces come from tools/atari_re_drive.py with --sample-pc A929 (one sample per logic frame, read right
after the speed code; the input recorded with a sample is the one that frame's speed code read):

    python -I tools/atari_speed_model.py check tests/data/re_speed_*.json[.gz]
    python -I tools/atari_speed_model.py dials tests/data/re_dials_drive.json      (free data, rpm/$19 only)
    python -I tools/atari_speed_model.py tables                                       (tables vs the ROM image)

Notation: $xx = an address (RAM byte), #$xx = an immediate value. Collisions: value $29 (#$29 at $A30B) vs address
$29 (car_lateral); address $2A (offroad_frac) vs value #$2A (42-frame lock at $A7F5); address $12 (shift_lock) vs
values #$12/#$13 (off-road floor at $A80F/$A813); address $78 (parity byte) vs value #$78 (absolute cap at $A820).
"""

from __future__ import annotations

import gzip
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin"

# ---- tables (ROM addresses; checked against the image by `tables`)
TAB_108C = [0xE0, 0xC0, 0x80, 0x60]   # $108C[gear]: accel add (speed + this) into $1E
TAB_1098 = [0xF3, 0x10, 0x20, 0x40]   # $1098[gear]: below this the rpm is the lug value (gear 1-3; [0] unused)
TAB_109B = [0x40, 0x0F, 0x1F, 0x3F]   # $109B[gear]: lugging band top (gear 1-3; [0] unused: gear 0 never lugs)
TAB_109C = [0x0F, 0x1F, 0x3F, 0x7F]   # $109C[gear]: per-gear cap (no accel at or above)
TAB_10A6 = [0x4C, 0x4A, 0x38, 0x23]   # $10A6[gear]: rpm table low byte (SMC $A73F) -> $1400 + this
TAB_10B5 = [0x46, 0x2A, 0x3C, 0x52]   # $10B5[gear]: lug rpm value (gear 1-3; [0] unused)
TAB_9373 = [0x0F, 0x0F, 0x1F, 0x3F]   # $9373[gear]: speed mask for the rpm index
GEAR_BY_SPEED = [0, 1, 2, 2, 3, 3, 3, 3, 0, 0, 0, 0, 0, 0, 0, 0]  # $9283[speed>>4] (auto_gear)
RPM_BASE = 0x1423                      # $1423-$1462 (64 bytes) = every rpm entry reachable
RPM_TAB = bytes.fromhex(
    "504f4e4d4c4b4a494847464544"      # $1423-$142F
    "434241403f3e3c3b3a393837363534" "33"  # $1430-$143F
    "3231302f2e2d2c2b2a29282726252423"    # $1440-$144F
    "2221201f1d1c1b1a19181716001a2f3f"    # $1450-$145F
    "4b565c")                              # $1460-$1462

ABS_CAP = 0x78          # #$78 at $A820 (240 mph)
OFFROAD_DIST = 0x29     # #$29 at $A30B
OFFROAD_FLOOR = (0x12, 0x13)  # #$12/#$13 at $A80F/$A813
OFFROAD_SLOW = 0x14     # #$14 at $A884: below it, fire held = no off-road loss
SHIFT_LOCK = 0x2A       # #$2A at $A7F5 (42 frames)
OVERREV_RPM = 0x1B      # #$1B at $A8D4: $AC below = over-rev
UPFIRE_RPM = 0x13       # #$13 at $A7EC: stick up with fire held (no lock) forces $AC
IDLE_RPM = 0x52         # #$52 at $A730: speed 0

# PORTA stick 0 nibble (active low: bit0 up, bit1 down, bit2 left, bit3 right)
PORTA = {"centre": 0xF, "up": 0xE, "down": 0xD, "left": 0xB, "right": 0x7,
         "upleft": 0xA, "upright": 0x6, "downleft": 0x9, "downright": 0x5}

STATE = ("5F", "1E", "1F", "12", "19", "2A", "1B", "1C")      # carried from frame to frame
OUT = ("5F", "1E", "1F", "12", "19", "25", "2A", "AC", "1B", "1C", "CA", "BB22", "8F10")
DEC_OUT = ("69", "15", "11")                             # collision decision outputs (compared when modelled)
DEC_WATCH = ("0F", "10", "11", "15", "17", "69", "21", "7B", "32", "6D", "3E")   # decision inputs in the trace


def rpm_lookup(addr: int) -> int:
    return RPM_TAB[addr - RPM_BASE]


def parse_input(s: str) -> tuple[int, bool]:
    fire = s.endswith("+F")
    return PORTA[s[:-2] if fire else s], fire


def auto_gear(st: dict) -> None:                     # $83A0
    st["1F"] = GEAR_BY_SPEED[st["5F"] >> 4]


def offroad_gate(st: dict) -> bool:                  # $8435: auto_gear, $2A -= (speed ? speed+$10 : 0); -> carry
    auto_gear(st)
    sub = (st["5F"] + 0x10) & 0xFF if st["5F"] else 0
    c = st["2A"] >= sub
    st["2A"] = (st["2A"] - sub) & 0xFF
    return c


def frame(st: dict, inp: dict, tags: list | None = None) -> dict:
    """One logic frame. st: carried bytes (STATE, updated in place). inp: per-frame inputs:
    porta (stick nibble), fire (bool), f02 ($02), x3F, x26, s69 (skid as the frame's speed code sees it), p5C, s15,
    s20, s23 (fuel), s5D (tune), s11 (input_hold, only for the record). Returns the OUT bytes."""
    t = tags if tags is not None else []
    porta, fire, f = inp["porta"], inp["fire"], inp["f02"]
    # $A306 sub_8463: |$3F-$26| (one's complement when negative), CMP #$29
    d = (inp["x3F"] - inp["x26"]) & 0xFF
    if inp["x3F"] < inp["x26"]:
        d ^= 0xFF
    ca = (porta << 4) & 0xFF                          # $A280 asl4 -> stick_bits
    off = d >= OFFROAD_DIST
    if off:
        ca &= 0xDF                                    # $A311: off road = "stick down" for coast_or_brake
    s25 = 0xFF if off else 0x00
    if off:
        t.append("offroad")
    tags_dec: list = []
    dec = inp.get("dec")
    if dec is not None:
        # $A288 input_hold (pre-decrement) and $A319-$A39E the collision decision (tools/atari_collision_model.decision):
        # inputs = $0F/$10 of THIS frame (_coll), the rest as the previous frame left them.  Sets $5F $1F $69 $15 $11.
        cm = _collision_model()
        d = cm.decision({0x10: dec["hit10"], 0x0F: dec["hit0F"], 0x69: dec["p69"], 0x21: dec["p21"], 0x7B: dec["p7B"],
                         0x11: cm.input_hold_pre(dec["p11"]), 0x32: dec["p32"], 0x17: dec["p17"], 0x15: dec["p15"],
                         0x6D: dec["p6D"], 0x5F: st["5F"], 0xA9: st["5F"], 0xAA: st["5F"], 0x1F: st["1F"],
                         0x3E: dec["p3E"]})
        st["5F"], st["1F"] = d[0x5F], d[0x1F]
        # $A5AD skid tick (speed.s L_A5AD, end of car_dead_check, after the decision and before the speed code)
        dec_out = {"69": cm.skid_tick(d[0x69], inp["f02"]), "15": d[0x15], "11": d[0x11]}
        tags_dec = [f"dec_{p}" for p in d["path"]]
        t.extend(tags_dec)
    gear0 = st["1F"]
    # ($A319-$A39C collisions: modelled above when the caller gives the decision inputs)
    # $A578 car_dead_check: tune off, player game
    if inp["s5D"] == 0 and inp["p5C"] & 0x80:
        if st["19"] & 0x80 or inp["s23"] == 0:
            if st["5F"] != 0 and not st["1B"] & 0x80:
                st["1B"] |= 0x40
                t.append("dead_moving")
                if f & 0x0F == 0:
                    st["5F"] = (st["5F"] - 1) & 0xFF
                    t.append("dead_dec")
            else:
                st["1F"] = 0
                st["1B"] = (st["1B"] & 0xBF) | 0x80
                t.append("dead_stopped")
    # $A72A rpm
    g = st["1F"]
    sp = st["5F"]
    ac = IDLE_RPM if sp == 0 else rpm_lookup(0x1400 + TAB_10A6[g] + (sp & TAB_9373[g]))
    skid = dec_out["69"] if dec is not None else inp["s69"]     # the skid as the speed code sees it (after the tick)
    if skid:
        t.append("skid_skip")                         # $A745 -> $A761 JMP $A8C2: no throttle/brake/shift
    else:
        if g and sp < TAB_1098[g]:
            ac = TAB_10B5[g]                          # $A78F lug rpm
            t.append(f"lugrpm{g}")
        if not inp["p5C"] & 0x80:                     # $A797 attract creep
            t.append("attract")
            if not 0x46 < st["5F"] and f & 7 == 0:
                st["5F"] += 1
                auto_gear(st)
        elif inp["s15"] & 0x80:                       # $A7B2 police stop -> $A86D
            t.append("police")
            ac = _brake_path(st, inp, ca, s25, ac, t)
        elif inp["s20"] & 0x40:                       # $A7B9 at the pump
            t.append("pump")
        elif st["1B"] & 0x40:                         # $A7BD dead and coasting -> coast_or_brake
            t.append("dead_coast")
            ac = _coast_or_brake(st, inp, ca, s25, ac, t)
        elif st["1B"] & 0x80:                         # $A7C6 pushing: sub_7B50 + offroad_gate
            t.append("push")
            if f & 0x1F == 0:
                st["5F"] = (st["5F"] - 1) & 0xFF
                t.append("push_decay")
            if fire:
                if not st["1C"] & 0x80:
                    if st["5F"] < 0x10:
                        st["5F"] += 1
                        t.append("push_tap")
                    st["1C"] = 0x80
            else:
                st["1C"] = 0
                st["1F"] = 0
            offroad_gate(st)
        else:
            if st["12"]:                              # $A7D5 shift lock
                st["12"] -= 1
                t.append("lock")
                if porta == 0xE:
                    t.append("lock_up_fire" if fire else "lock_up")
            elif porta in (0xA, 0x6):                 # up-left / up-right: PORTA & $0F != #$0E, no shift
                t.append("up_diag_noshift")
            elif porta == 0xE:                        # $A7DE exactly up
                if fire:
                    ac = UPFIRE_RPM                   # $A7EC
                    t.append("up_fire_rev")
                else:
                    st["12"] = SHIFT_LOCK             # $A7F5
                    if st["1F"] < 3:
                        st["1F"] += 1
                        t.append(f"shift_to{st['1F']}")
                    else:
                        t.append("shift_in3")
            ac = _throttle(st, inp, ca, s25, ac, t)
    # $A8C2 clamp
    if st["5F"] & 0x80:
        st["5F"] = 0
        t.append("clamp0")
    # $A8CA overrev_check
    y = 0x40
    if not st["19"] & 0x80:
        x = 0
        if ac < OVERREV_RPM and fire and st["1F"] < 3:
            if f & 0x02 == 0:
                y = 0
            x = st["19"] + 1
            t.append("overrev_inc")
            if x >= 0x80:
                t.append("engine_blown")
        elif ac < OVERREV_RPM and fire:
            t.append("overrev_gear3_immune")
        elif ac < OVERREV_RPM and st["19"]:
            t.append("overrev_reset")
        st["19"] = x
    if st["1F"] < gear0:
        t.append("gear_down")
    bb22 = 0 if st["1B"] & 0x80 else (0x54 - ac) & 0xFF
    out = dict(st)
    out.update({"25": s25, "AC": ac, "CA": ca, "BB22": bb22, "8F10": y})
    if dec is not None:
        out.update(dec_out)
    return out


def _collision_model():
    """tools/atari_collision_model.py (imports its neighbours by bare name: put tools/ on the path; lazy because that
    module imports sprite / traffic models, not this one)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import atari_collision_model
    return atari_collision_model


def _throttle(st, inp, ca, s25, ac, t):              # $A801
    if not inp["fire"]:
        return _coast_or_brake(st, inp, ca, s25, ac, t)
    sp = st["5F"]
    if s25 & 0x80:
        if sp in OFFROAD_FLOOR:                       # $A817: hold at #$12/#$13
            offroad_gate(st)
            t.append("off_fire_floor")
            return ac
        if sp > OFFROAD_FLOOR[1]:                     # $A81E BCS (CMP #$13 carry)
            t.append("off_fire_above")
            return _coast_or_brake(st, inp, ca, s25, ac, t)
        t.append("off_fire_below")                    # below #$12: normal acceleration
    if ca & 0x20 == 0 and not s25 & 0x80:
        t.append("down_fire_ignored")
    if sp >= ABS_CAP:                                 # $A820
        t.append("abs_cap")
        return ac
    g = st["1F"]
    if g and sp < TAB_109B[g]:                        # $A856 lugging: +1 per 16 frames
        t.append(f"lug{g}")
        if inp["f02"] & 0x0F == 0:
            st["5F"] += 1
        return ac
    if inp["f02"] & 0x03:                             # $A834 every 4 frames
        t.append(f"accel{g}_wait")
        return ac
    if sp >= TAB_109C[g]:                             # $A83C per-gear cap
        t.append(f"cap{g}")
        return ac
    ab = (sp + TAB_108C[g]) & 0xFF                    # $A841 (carry clear after CMP)
    s = st["1E"] + ab
    st["1E"] = s & 0xFF
    st["5F"] = sp + (s >> 8)
    t.append(f"accel{g}")
    return ac


def _coast_or_brake(st, inp, ca, s25, ac, t):        # $A860
    if ca & 0x20:
        t.append("coast_dead" if st["1B"] & 0x40 else "coast")
        return ac
    return _brake_path(st, inp, ca, s25, ac, t)


def _brake_path(st, inp, ca, s25, ac, t):            # $A86D
    if s25 & 0x80:                                    # $A877 off road
        c = offroad_gate(st)
        if c:
            t.append("off_gate_skip")
            return ac
        if st["5F"] >= OFFROAD_SLOW or not inp["fire"]:
            st["5F"] = (st["5F"] - 2) & 0xFF
            t.append("off_dec2_fire" if inp["fire"] else "off_dec2")
        else:
            t.append("off_slow_fire")
        return ac
    if st["5F"] == 0:
        t.append("brake_at0")
        return ac
    auto_gear(st)                                     # $A8A1: gear from the speed BEFORE the decrement
    st["5F"] = (st["5F"] - 1) & 0xFF
    t.append("brake")
    return ac


# --------------------------------------------------------------------------- trace check

def load(path: str) -> dict:
    p = Path(path)
    raw = p.read_bytes()
    if p.suffix == ".gz":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def script_pokes(script: str) -> dict[int, list[tuple[int, int]]]:
    """tools/atari_re_drive.py --script: poke:A:V tokens -> {record f: [(addr, val)]} (applied before that frame)."""
    out: dict[int, list] = {}
    n = 0
    for tok in [x.strip() for x in script.split(",") if x.strip()]:
        p = tok.split(":")
        if p[0] == "poke":
            out.setdefault(n + 1, []).append((int(p[1], 16), int(p[2], 16)))
        else:
            n += int(p[-1])
    return out


def check(paths: list[str], verbose: int = 10) -> int:
    total_bad = 0
    report = {}
    for path in paths:
        d = load(path)
        ix = {w[1:].upper().lstrip("0") or "0": i for i, w in enumerate(d["watch"])}

        def g(r, a):
            return r["v"][ix[a.lstrip("0") or "0"]]

        fr = d["frames"]
        pokes = script_pokes(d.get("script", ""))
        # the collision decision is modelled when the trace has its inputs ($0F/$10 of the frame, $11 $15 $17 $69 and
        # $21 $7B $32 $6D $3E of the previous frame); otherwise a contact frame is excluded as before
        has_dec = all((k.lstrip("0") or "0") in ix for k in DEC_WATCH)  # ix keys: watch names without "$" and leading 0s
        bad = Counter()
        cov = Counter()
        excl = Counter()
        n = 0
        shown = 0
        for p, r in zip(fr, fr[1:]):
            why = None
            if g(r, "3E") & 0x80:
                why = "map"
            elif g(r, "5D"):
                why = "tune"
            elif (g(r, "0F") or g(r, "10") & 1) and not has_dec:
                why = "contact"                       # $A319-$A39C collisions: no decision inputs in this capture
            elif g(r, "15") & 0x80 or g(p, "15") & 0x80:
                why = "police"
            elif g(r, "20") & 0x40 or g(p, "20") & 0x40:
                why = "pump"
            if why:
                excl[why] += 1
                continue
            st = {k: g(p, k) for k in STATE}
            for addr, val in pokes.get(r["f"], []):    # script poke between the two samples ("by poke")
                if f"{addr:02X}" in st:
                    st[f"{addr:02X}"] = val
                    cov[f"poke_{addr:02X}"] += 1
            porta, fire = parse_input(r["in"])
            inp = {"porta": porta, "fire": fire, "f02": g(r, "02"), "x3F": g(r, "3F"), "x26": g(r, "26"),
                   "s69": g(r, "69"), "p5C": g(r, "5C"), "s15": g(r, "15"), "s20": g(r, "20"), "s23": g(r, "23"),
                   "s5D": g(r, "5D")}
            if has_dec:
                inp["dec"] = {"hit0F": g(r, "0F"), "hit10": g(r, "10") & 1, "p11": g(p, "11"), "p17": g(p, "17"),
                              "p15": g(p, "15"), "p69": g(p, "69"), "p21": g(p, "21"), "p7B": g(p, "7B"),
                              "p32": g(p, "32"), "p6D": g(p, "6D"), "p3E": g(p, "3E")}
            tags: list = []
            out = frame(st, inp, tags)
            n += 1
            for tg in tags:
                cov[tg] += 1
            mism = [k for k in OUT if k in ix and out[k] != g(r, k)]
            if has_dec:
                mism += [k for k in DEC_OUT if out[k] != g(r, k)]
            for k in mism:
                bad[k] += 1
            if mism and shown < verbose:
                shown += 1
                print(f"  f{r['f']} in={r['in']} $02={g(r, '02'):02X} tags={tags}: "
                      + ", ".join(f"${k} model {out[k]:02X} live {g(r, k):02X}" for k in mism)
                      + f"  (prev $5F={g(p, '5F'):02X} $1F={g(p, '1F'):02X} $1E={g(p, '1E'):02X})")
        keys = [k for k in OUT + DEC_OUT if k in ix and (has_dec or k in OUT)]
        print(f"{path}: {n} frames checked, excluded {dict(excl)}; mismatches per byte "
              + (", ".join(f"${k}={bad[k]}" for k in keys)))
        total_bad += sum(bad.values())
        report[Path(path).name] = {"checked": n, "excluded": dict(excl), "mismatch": {k: bad[k] for k in keys},
                                   "coverage": dict(sorted(cov.items()))}
    print(json.dumps({k: v["coverage"] for k, v in report.items()}, indent=1))
    Path(ROOT / "build" / "speed_scratch").mkdir(parents=True, exist_ok=True)
    (ROOT / "build" / "speed_scratch" / "check_report.json").write_text(json.dumps(report, indent=1))
    return 1 if total_bad else 0


def rpm_of(speed: int, gear: int, skid: int = 0) -> int:
    if speed == 0:
        return IDLE_RPM
    ac = rpm_lookup(0x1400 + TAB_10A6[gear] + (speed & TAB_9373[gear]))
    if not skid and gear and speed < TAB_1098[gear]:
        ac = TAB_10B5[gear]
    return ac


def dials(path: str) -> int:
    """Free data (frame-gate samples, $AC contaminated): $BB22 = $54 - rpm($5F,$1F) (0 while pushing), lag 0 / 1."""
    d = load(path)
    ix = {w[1:].upper().lstrip("0") or "0": i for i, w in enumerate(d["watch"])}
    fr = d["frames"]
    g = lambda r, a: r["v"][ix[a]]  # noqa: E731
    for lag in (0, 1):
        bad = n = 0
        for p, r in zip(fr, fr[1:]):
            src = r if lag == 0 else p
            if g(r, "1B") & 0x80:
                exp = 0
            else:
                exp = (0x54 - rpm_of(g(src, "5F"), g(src, "1F"))) & 0xFF
            n += 1
            bad += exp != g(r, "BB22")
        print(f"{path}: $BB22 vs rpm($5F,$1F) lag {lag}: {n} frames, {bad} mismatches")
    return 0


def tables() -> int:
    img = IMAGE.read_bytes()
    ok = True
    for name, addr, vals in (("108C", 0x108C, TAB_108C), ("1098", 0x1098, TAB_1098), ("109B", 0x109B, TAB_109B),
                             ("109C", 0x109C, TAB_109C), ("10A6", 0x10A6, TAB_10A6), ("10B5", 0x10B5, TAB_10B5),
                             ("9373", 0x9373, TAB_9373), ("9283", 0x9283, GEAR_BY_SPEED),
                             ("1423", RPM_BASE, list(RPM_TAB))):
        live = list(img[addr:addr + len(vals)])
        same = live == list(vals)
        ok &= same
        print(f"tab_{name}: {'OK' if same else 'DIFF ' + bytes(live).hex()}")
    return 0 if ok else 1


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cmd, rest = sys.argv[1], sys.argv[2:]
    if cmd == "check":
        return check(rest)
    if cmd == "dials":
        return dials(rest[0])
    if cmd == "tables":
        return tables()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
