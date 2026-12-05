#!/usr/bin/env python3
"""Live Altirra captures of the per-city skylines (docs/CITY_SKYLINES_PER_CITY.md section 5). Real play, NTSC.

One AltirraBridgeServer per run (own --port, killed at the end). The title->map path is run once per palette
(day / night = OPTION x8) and kept as a save state; every leg is then chosen on the map BY POKE ($3C/$B3 + the
stick from tests/data/atari_legs.json, $3D asserted before fire) and driven with the closed-loop autopilot of
tools/atari_road_trace.py (every candidate stick is tried until $3D matches; a leg FROM New York, the default trip's
destination, does not start: use --from). Event loop on PC breakpoints (cycles + clock, step off by clear/re-set):
    $8D34  DLI entry: the frame on screen is final (zero page, horizon LMS $0A0F/$0A10, HSCROL = $07); input set here
    $BE78  VBI skyline-colour path ($33 != 8): Y = the fog test value (logged on change)
    $BED4  VBI right after STX $13: A = COLPF1, X = $13 (COLPF0 source), Y = COLPF2 (logged on change with $33/$42)
    $AAAC  first rise step ($33 8 -> 6): A = new LMS lo, logged with $7C

  art       per destination: bitmap at the leg start vs the static rebuild (atari_skyline.build) and vs
            skyline_c*.bin rows 41-58; then distance 129.0 + final rise state BY POKE ($0A10=$27 $0A0F=$56 $33=2),
            brake to 0, colours over >= 90 frames, GTIA COLPF0-2 read on beam line 77 (horizon), screenshot, dump.
  approach  natural city approach (distance poke 135.0 only, no LMS poke) to the arrival tune, every frame logged;
            --steer bounce pushes to the road edge and back in the skyline phase (pan range / ratchet).

    python -I tools/atari_skyline_capture.py art --cities 3,11,17 --port 6620 --out tests/data/re_skyline_art_day.json
    python -I tools/atari_skyline_capture.py art --cities 3,11 --night --out tests/data/re_skyline_art_night.json
    python -I tools/atari_skyline_capture.py art --cities 8 --from 1 --tod "75:14;74:2" --out ..._snow_night.json
    python -I tools/atari_skyline_capture.py approach --city 3 --steer bounce --out tests/data/re_skyline_pan_chicago.json.gz
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, FRAME_CYCLES, ROOT, run_frames, start_server  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
import atari_skyline as SK  # noqa: E402
from road_bitmap import clear_markings  # noqa: E402

PC_DLI, PC_FOG, PC_COL, PC_RISE = 0x8D34, 0xBE78, 0xBED4, 0xAAAC
STICK = {"$E": "up", "$D": "down", "$B": "left", "$7": "right", "$5": "downright", "$9": "downleft",
         "$6": "upright", "$A": "upleft"}
SHIFT_AT = {0: 0x0E, 1: 0x1E, 2: 0x3E}
SHOTS = ROOT / "shots" / "city" / "live"
SKYJSON = json.loads((ROOT / "tests" / "data" / "city_skylines_per_city.json").read_text(encoding="utf-8"))
STEM_OF = {c: st for st, s in SKYJSON["skylines"].items() for c in s["city_ids"]}
# per-frame log fields (bytes): zero page addresses, then extras
LOG_ZP = (0x33, 0x34, 0x3A, 0x39, 0x07, 0x6D, 0x28, 0x7C, 0x5E, 0x5F, 0x1F, 0x3F, 0x26, 0x42, 0x5D, 0x30)
LOG_FIELDS = ["lms_hi", "lms_lo"] + [f"${z:02X}" for z in LOG_ZP]


def legs_for(to: int, frm: int | None) -> list[tuple[int, str]]:
    """(from, stick) candidates for a leg to `to`, in atari_legs.json order (the first that sets $3D is used)."""
    out = []
    for leg in SK.LEGS["legs"]:
        if leg["to"] == to and (frm is None or leg["from"] == frm):
            c = (leg["from"], STICK[leg["stick"]])
            if c not in out:
                out.append(c)
    if not out:
        raise SystemExit(f"no leg to {to} (from {frm})")
    return out


def w0_of(lo: int, hi: int, hs: int) -> int:
    """linear start pixel of horizon line 70 (+ VIS0 12) = tools/city_skyline.py w0."""
    return 4 * ((hi << 8 | lo) - 0x2000) - (hs & 0x0F) + 12


class Session:
    def __init__(self, port: int):
        self.proc, token = start_server(port, ROOT / "build" / f"altirra_sky_{port}")
        self.a = AltirraBridge.from_token_file(token)
        self.a.config("video", "ntsc")
        self.bp: dict[int, int] = {}

    def close(self):
        try:
            self.a.quit()
        except Exception:
            pass
        if self.proc.poll() is None:
            self.proc.kill()

    def arm(self, pcs):
        for pc in list(self.bp):
            self.a.bp_clear(self.bp.pop(pc))
        for pc in pcs:
            self.bp[pc] = self.a.bp_set(pc)

    def next_event(self) -> int:
        self.a.cycles(4 * FRAME_CYCLES)
        if self.a.clock().get("step_completed"):
            raise RuntimeError("no breakpoint within 4 frames")
        return int(self.a.regs()["PC"][1:], 16)

    def step_off(self, pc: int) -> None:
        self.a.bp_clear(self.bp[pc])
        self.a.cycles(1); self.a.clock()
        self.bp[pc] = self.a.bp_set(pc)


def to_map_state(s: Session, night: bool) -> str:
    a = s.a
    a.boot(str(DEFAULT_XEX))
    tl = "wait:400," + ("option:5,wait:60," * 8 if night else "") + "start:5,wait:420"
    run_timeline(a, tl, ROOT / "build" / "scratch")
    slot = "map_night" if night else "map_day"
    a.state_save(slot=slot)
    return slot


def start_leg(s: Session, slot: str, to: int, frm: int | None) -> dict:
    a = s.a
    s.arm([])
    tried = []
    for frm, d in legs_for(to, frm):
        a.state_load(slot=slot)
        run_timeline(a, f"poke:3C:{frm:X},poke:B3:{8 * frm:X},joy:{d}:10,wait:60", ROOT / "build" / "scratch")
        got = a.peek(0x3D, 1)[0]
        tried.append(f"{SK.CITIES[frm]} {d} -> {got}")
        if got == to:
            break
    rec = {"to": to, "to_name": SK.CITIES[to], "from": frm, "from_name": SK.CITIES[frm], "stick": d,
           "map_tries": tried}
    if got != to:
        rec["error"] = f"no stick candidate set $3D = {to}: {tried}"
        return rec
    run_timeline(a, "fire:5,wait:240", ROOT / "build" / "scratch")
    return rec


def autopilot(a: AltirraBridge, z: bytes, vmax: int, st: dict) -> None:
    """tools/atari_road_trace.py auto mode (shift up, follow the road, throttle below vmax)."""
    if st.get("shift"):
        a.joy(0, "up", fire=False); st["shift"] -= 1
        return
    if z[0x1F] < 3 and z[0x5F] >= SHIFT_AT[z[0x1F]] and vmax:
        a.joy(0, "up", fire=False); st["shift"] = 2
        return
    dx = z[0x3F] - z[0x26]
    a.joy(0, "centre" if abs(dx) <= 3 else ("left" if dx > 0 else "right"), fire=z[0x5F] < vmax or z[0x1B] != 0)


def compare_art(bm: bytes, terrain: int, city: int) -> dict:
    cleared = bytes(clear_markings(bytearray(bm)))
    rebuilt = SK.build(SK.BASE.read_bytes(), terrain - 8, city)
    diff = [0x2000 + i for i in range(0x2000) if rebuilt[i] != cleared[i]]
    stem = STEM_OF[city]
    ref = (SK.OUT / f"{stem}.bin").read_bytes()
    blk = bytes(b for r in range(SK.SKY_ROWS) for b in
                bm[(SK.SKY_ROW0 + r) * 48 + SK.SKY_COL0:(SK.SKY_ROW0 + r) * 48 + SK.SKY_COL0 + SK.SKY_BYTES])
    rows_diff = sorted({SK.SKY_ROW0 + i // SK.SKY_BYTES for i in range(len(ref)) if ref[i] != blk[i]})
    return {"skyline_bin": stem, "rows41_58_vs_bin_bytes_differ": sum(ref[i] != blk[i] for i in range(len(ref))),
            "rows_differ": rows_diff, "bitmap_vs_static_rebuild_bytes_differ": len(diff),
            "differ_addrs": [f"${x:04X}" for x in diff[:32]]}


# ----------------------------------------------------------------------------- art + colours
def capture_art(s: Session, slot: str, to: int, frm: int | None, tod: str | None, tag: str) -> dict:
    a = s.a
    rec = start_leg(s, slot, to, frm)
    if "error" in rec:
        print(f"{tag}: {rec['error']}", flush=True)
        return rec
    s.arm([PC_DLI, PC_FOG, PC_COL])
    st: dict = {}
    col_log: list = []
    fog_y: list = []
    phase, n, pokes = "drive", 0, []
    if tod:
        pokes += [tuple(int(x, 16) for x in kv.split(":")) for kv in tod.split(";")]
    pokes += [(0x3A, 0x12), (0x39, 0x90)]          # distance 129.0 (by poke) -> $34 bit 7
    rec["pokes"] = [f"{x:02X}:{y:02X}" for x, y in pokes]
    first = True
    hold = 0
    zlog = []
    while True:
        pc = s.next_event()
        if pc == PC_COL:
            r = a.regs()
            z = a.peek(0x33, 0x10)
            t = [int(r["X"][1:], 16), int(r["A"][1:], 16), int(r["Y"][1:], 16), z[0], a.peek(0x42, 1)[0]]
            if not col_log or col_log[-1][1:] != t:
                col_log.append([n] + t)
        elif pc == PC_FOG:
            y = int(a.regs()["Y"][1:], 16)
            if not fog_y or fog_y[-1][1] != y:
                fog_y.append([n, y])
        elif pc == PC_DLI:
            z = a.peek(0, 0x100)
            dl = a.peek(0x0A0F, 2)
            if first:
                bm0 = a.peek(0x2000, 0x2000)
                rec["terrain"] = f"${z[0x30]:02X}"
                rec["leg_start"] = compare_art(bm0, z[0x30], z[0x3D])
                rec["leg_start"]["city_to"] = z[0x3D]
                first = False
                for ad, v in pokes:
                    a.poke(ad, v)
            n += 1
            zlog.append([n, dl[1], dl[0], z[0x33], z[0x34], z[0x3A], z[0x39], z[0x07], z[0x42], z[0x5F]])
            if phase == "drive":
                if z[0x34] & 0x80 and n > 8:
                    for ad, v in ((0x0A10, 0x27), (0x0A0F, 0x56), (0x33, 0x02)):
                        a.poke(ad, v)
                    phase, hold = "rise", 0
                    rec["rise_poked_at_frame"] = n
                elif n > 600:
                    rec["error"] = "$34 bit7 not set within 600 frames"
                    SHOTS.mkdir(parents=True, exist_ok=True)
                    (SHOTS / f"{tag}_error.png").write_bytes(a.screenshot())
                    break
                autopilot(a, z, 0x30, st)
            elif phase == "rise":
                hold += 1
                a.joy(0, "down", fire=False)       # brake to 0: no pan, no distance
                if hold == 120:
                    s.step_off(pc)
                    a.scanlines(8)                 # beam ~77: inside the horizon band (lines 70-82)
                    g = a.gtia()
                    an = a.antic()
                    rec["gtia_line"] = an.get("beam_y")
                    rec["gtia_COLPF0_1_2"] = [g.get("COLPF0"), g.get("COLPF1"), g.get("COLPF2")]
                    rec["state"] = {f"${k:02X}": f"${z[k]:02X}" for k in (0x30, 0x33, 0x34, 0x3C, 0x3D, 0x7C, 0x07, 0x42, 0x5F)}
                    rec["state"]["$0A0F"], rec["state"]["$0A10"] = f"${dl[0]:02X}", f"${dl[1]:02X}"
                    continue
                if hold == 121:
                    SHOTS.mkdir(parents=True, exist_ok=True)
                    (SHOTS / f"{tag}.png").write_bytes(a.screenshot())
                    bm = a.peek(0x2000, 0x2000)
                    (SHOTS / f"{tag}_2000_3fff.bin").write_bytes(bm)
                    rec["full_rise"] = compare_art(bm, z[0x30], z[0x3D])
                    rec["shot"] = f"shots/city/live/{tag}.png"
                    break
        s.step_off(pc)
    rec["colour_writes"] = {"fields": "frame, X=$13 (COLPF0), A=COLPF1, Y=COLPF2, $33, $42 (on change)",
                            "log": col_log}
    rec["fog_test_y"] = fog_y
    sky = [c for c in col_log if c[4] != 8]
    rec["colours_skyline_phase"] = sorted({f"${c[1]:02X} ${c[2]:02X} ${c[3]:02X}" for c in sky})
    tab = SK.IMG
    c = to
    rec["static_day"] = f"${tab[0x4592 + c]:02X} ${tab[0x45AB + c]:02X} ${tab[0x45C4 + c]:02X}"
    rec["static_night"] = f"${tab[0x45DD + c]:02X} ${tab[0x45F6 + c]:02X} ${tab[0x460F + c]:02X}"
    rec["frames_logged"] = n
    rec["ground_colour_42"] = sorted({r[8] for r in zlog})
    print(f"{tag}: terrain {rec.get('terrain')} start-art diff {rec['leg_start']['rows41_58_vs_bin_bytes_differ']}"
          f"/{rec['leg_start']['bitmap_vs_static_rebuild_bytes_differ']}  full-rise diff "
          f"{rec.get('full_rise', {}).get('rows41_58_vs_bin_bytes_differ')}  colours {rec['colours_skyline_phase']} "
          f"static day {rec['static_day']} night {rec['static_night']}  $42 {rec['ground_colour_42']} "
          f"gtia {rec.get('gtia_COLPF0_1_2')} @line {rec.get('gtia_line')}", flush=True)
    return rec


# ----------------------------------------------------------------------------- natural approach (pan + completion)
def capture_approach(s: Session, slot: str, to: int, frm: int | None, steer: str, vmax: int, max_frames: int,
                     dist: str) -> dict:
    a = s.a
    rec = start_leg(s, slot, to, frm)
    if "error" in rec:
        print(rec["error"], flush=True)
        return rec
    s.arm([PC_DLI, PC_RISE, PC_COL])
    st: dict = {}
    log = []
    col_log: list = []
    rise_steps = []
    n = 0
    hi_, lo_ = (int(x, 16) for x in dist.split(":"))
    rec["pokes"] = [f"3A:{hi_:02X}", f"39:{lo_:02X}"]
    bounce = {"k": 0, "t": 0, "state": "auto"}   # k = bounce count, 0..9: 5 left then 5 right
    while n < max_frames:
        pc = s.next_event()
        if pc == PC_RISE:
            r = a.regs()
            z = a.peek(0, 0x100)
            rise_steps.append({"frame": n, "new_lo": f"${int(r['A'][1:], 16):02X}", "$7C": f"${z[0x7C]:02X}",
                               "$0A10": f"${a.peek(0x0A10, 1)[0]:02X}", "$5E": f"${z[0x5E]:02X}",
                               "dist": f"{z[0x3A]:02X}{z[0x39]:02X}"})
        elif pc == PC_COL:
            r = a.regs()
            z = a.peek(0x33, 0x10)
            t = [int(r["X"][1:], 16), int(r["A"][1:], 16), int(r["Y"][1:], 16), z[0], a.peek(0x42, 1)[0]]
            if not col_log or col_log[-1][1:] != t:
                col_log.append([n] + t)
        elif pc == PC_DLI:
            z = a.peek(0, 0x100)
            dl = a.peek(0x0A0F, 2)
            if n == 0:
                rec["terrain"] = f"${z[0x30]:02X}"
                a.poke(0x3A, hi_); a.poke(0x39, lo_)
            n += 1
            log.append(bytes([dl[1], dl[0]] + [z[k] for k in LOG_ZP]).hex())
            if z[0x5D]:
                rec["arrival_frame"] = n
                break
            sky = dl[1] >= 0x24
            if steer == "bounce" and sky and bounce["k"] < 10:
                b = bounce
                side = "left" if b["k"] < 5 else "right"
                b["t"] += 1
                if b["state"] == "auto":
                    if b["t"] > 90:
                        b["state"], b["t"] = "push", 0
                    autopilot(a, z, vmax, st)
                elif b["state"] == "push":
                    a.joy(0, side, fire=z[0x5F] < vmax)
                    if z[0x28] & 0xC0:
                        b["state"], b["t"] = "edge", 0
                    elif b["t"] > 150:
                        b["state"], b["t"] = "edge", 0
                elif b["state"] == "edge":
                    a.joy(0, side, fire=z[0x5F] < vmax)     # keep pushing at the edge (ratchet test)
                    if b["t"] > 30:
                        b["state"], b["t"] = "auto", 0
                        b["k"] += 1
            else:
                autopilot(a, z, vmax, st)
            if n % 500 == 0:
                print(f"{n:6d} lms ${dl[1]:02X}{dl[0]:02X} $33={z[0x33]:02X} $34={z[0x34]:02X} dist={z[0x3A]:02X}{z[0x39]:02X}"
                      f" speed={z[0x5F]:02X} $07={z[0x07]} bounce={bounce['k']}", flush=True)
        s.step_off(pc)
    rec["frames"] = n
    rec["rise_steps"] = rise_steps
    rec["colour_writes"] = {"fields": "frame, X=$13 (COLPF0), A=COLPF1, Y=COLPF2, $33, $42 (on change)",
                            "log": col_log}
    rec["log_fields"] = LOG_FIELDS
    rec["log"] = log
    return rec


def summarise_approach(rec: dict) -> dict:
    rows = [bytes.fromhex(h) for h in rec["log"]]
    f = {k: i for i, k in enumerate(LOG_FIELDS)}
    out = {"frames": len(rows), "arrival_frame": rec.get("arrival_frame")}
    sky = []
    for i, r in enumerate(rows):
        hi, lo = r[f["lms_hi"]], r[f["lms_lo"]]
        if hi >= 0x24:
            w0 = w0_of(lo, hi, r[f["$07"]])
            sky.append((i + 1, hi << 8 | lo, r[f["$33"]], w0, w0 % 192, (w0 - 83) % 192, r[f["$28"]]))
    if not sky:
        out["skyline_phase"] = None
        return out
    xs = [t[4] for t in sky]
    ds = [t[5] for t in sky]
    gap = [t for t in sky if t[5] >= 174]
    runs, cur = [], []
    for t in gap:
        if cur and t[0] == cur[-1][0] + 1:
            cur.append(t)
        else:
            if cur:
                runs.append(cur)
            cur = [t]
    if cur:
        runs.append(cur)
    w0s = [t[3] for t in sky]
    lms = [t[1] for t in sky]
    out["skyline_phase"] = {
        "first_frame": sky[0][0], "frames": len(sky),
        "lms_range": [f"${min(lms):04X}", f"${max(lms):04X}"], "lms_final": f"${lms[-1]:04X}",
        "w0_range": [min(w0s), max(w0s)],
        "x_mod192_range": [min(xs), max(xs)], "x_distinct": len(set(xs)),
        "d_range_S0_83": [min(ds), max(ds)],
        "gap_frames_d174_191": len(gap), "gap_entries": len(runs),
        "gap_longest_frames": max((len(r) for r in runs), default=0),
        "gap_runs": [{"from": r[0][0], "frames": len(r), "max_wrap_nes_px": max((3 * (t[5] - 173) + 1) // 2 for t in r)}
                     for r in runs],
        "rise_final_33": sky[-1][2],
        "reached_2756": max(lms) >= 0x2756,
    }
    return out


def analyse(doc: dict) -> dict:
    """Option A (one circle set, skyline S0 = 83, tools/city_skyline.py) on every logged skyline-phase frame:
    visible layout error px (13 + 8 - $33 horizon lines, as in city_skyline), pan column x = w0 mod 192 per rise
    state, and the rise accounting (mile changes with $0A10 >= $24, taken or blocked by $5E & $F8)."""
    import city_skyline as CS
    f = {k: i for i, k in enumerate(doc["log_fields"])}
    rows = [bytes.fromhex(h) for h in doc["log"]]
    terr = int(doc["terrain"][1:], 16)
    bm = SK.build(SK.BASE.read_bytes(), terr - 8, doc["to"])
    bv = SK.bv_of(bm)
    circ = SK.sky_budget(bv)["_circ"]
    mesa_circ = CS.Circles(CS.W0_NORMAL_MIN - 2, CS.content_extent(bv, 0, 192 * 40))
    drift = {"frames": 0, "gap_frames": 0, "err_frames": [], "max_err_px": 0}
    for i, r in enumerate(rows):          # mesa drift: CITY LIMITS ($34 bit 7), LMS no longer wraps, < $2400
        hi, lo = r[f["lms_hi"]], r[f["lms_lo"]]
        if not r[f["$34"]] & 0x80 or hi >= 0x24:
            continue
        w0 = w0_of(lo, hi, r[f["$07"]])
        drift["frames"] += 1
        if (w0 - mesa_circ.s0) % 192 > CS.EXACT_MAX:
            drift["gap_frames"] += 1
        e = CS.sweep_region(bv, mesa_circ, [w0], 13)["max_err_px"]
        if e:
            drift["err_frames"].append(i + 1)
            drift["max_err_px"] = max(drift["max_err_px"], e)
    per_state: dict = {}
    err_frames, max_err, gap_frames, gap_art = [], 0, 0, 0
    miles = {"mile_changes": 0, "taken": 0, "at_cap": 0, "skipped_curve": 0, "skipped_other": 0, "skipped_at": []}
    prev = None
    for i, r in enumerate(rows):
        hi, lo, s33 = r[f["lms_hi"]], r[f["lms_lo"]], r[f["$33"]]
        dist_lo = r[f["$39"]]
        if prev is not None and prev[f["lms_hi"]] >= 0x24 and (dist_lo & 0xF0) != (prev[f["$39"]] & 0xF0):
            miles["mile_changes"] += 1
            old = prev[f["lms_hi"]] << 8 | prev[f["lms_lo"]]
            dl = (hi << 8 | lo) - old
            if prev[f["$33"]] != s33 or 0x2C <= dl <= 0x34:
                miles["taken"] += 1
            elif prev[f["$33"]] < 4 and old >= 0x2756:
                miles["at_cap"] += 1
            else:
                cur = (prev[f["$5E"]] | r[f["$5E"]]) & 0xF8
                miles["skipped_curve" if cur else "skipped_other"] += 1
                miles["skipped_at"].append([i + 1, f"{r[f['$3A']]:02X}{dist_lo:02X}", f"${prev[f['$5E']]:02X}/${r[f['$5E']]:02X}"])
        prev = r
        if hi < 0x24:
            continue
        w0 = w0_of(lo, hi, r[f["$07"]])
        x, d = w0 % 192, (w0 - circ.s0) % 192
        q = per_state.setdefault(s33, {"frames": 0, "x": set(), "d_gap_frames": 0})
        q["frames"] += 1
        q["x"].add(x)
        n_lines = 13 + 8 - s33
        e = CS.sweep_region(bv, circ, [w0], n_lines)["max_err_px"]
        if d > CS.EXACT_MAX:
            gap_frames += 1
            q["d_gap_frames"] += 1
        if e:
            err_frames.append(i + 1)
            max_err = max(max_err, e)
    def runs_of(frames):
        runs, cur = [], []
        for n in frames:
            if cur and n == cur[-1] + 1:
                cur.append(n)
            else:
                if cur:
                    runs.append(cur)
                cur = [n]
        if cur:
            runs.append(cur)
        return runs
    runs = runs_of(err_frames)
    druns = runs_of(drift.pop("err_frames"))
    drift.update({"mesa_S0": mesa_circ.s0, "err_frames": sum(len(r) for r in druns),
                  "error_runs_from_frames": [[r[0], len(r)] for r in druns]})

    def xspan(xs):     # smallest arc of the 192-column circle holding all x
        xs = sorted(xs)
        if len(xs) == 1:
            return {"from": xs[0], "to": xs[0], "columns": 1}
        gaps = [(xs[(k + 1) % len(xs)] - xs[k]) % 192 for k in range(len(xs))]
        k = gaps.index(max(gaps))
        return {"from": xs[(k + 1) % len(xs)], "to": xs[k], "columns": 192 - max(gaps) + 1}
    return {
        "skyline_S0": circ.s0, "circles_k": [circ.kmin, circ.kmax],
        "per_rise_state": {f"$33={k}": {"frames": v["frames"], "x_span": xspan(v["x"]), "gap_frames": v["d_gap_frames"]}
                           for k, v in sorted(per_state.items(), reverse=True)},
        "x_span_rise_33_lt_8": xspan(set().union(*[v["x"] for k, v in per_state.items() if k < 8]) or {0}),
        "frames_with_visible_layout_error": len(err_frames), "error_runs": [[r[0], len(r)] for r in runs],
        "max_err_px_per_frame": max_err, "gap_frames_any_content": gap_frames,
        "rise": miles,
        "mesa_drift_optionA": drift,
    }


def write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=1) + "\n"
    if path.suffix == ".gz":
        path.write_bytes(gzip.compress(text.encode("utf-8"), 9))
    else:
        path.write_text(text, encoding="utf-8")
    print("wrote", path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["art", "approach", "analyse"])
    ap.add_argument("--cities", default="", help="art: destination ids, comma separated")
    ap.add_argument("--city", type=int, help="approach: destination id")
    ap.add_argument("--from", dest="frm", type=int, help="leg start city (default: first leg in atari_legs.json)")
    ap.add_argument("--night", action="store_true", help="OPTION x8 on the title (start hour 7)")
    ap.add_argument("--tod", help="art: pokes after the leg start, e.g. '75:14;74:2' (snow night, by poke)")
    ap.add_argument("--steer", choices=["auto", "bounce"], default="auto")
    ap.add_argument("--vmax", type=lambda v: int(v, 0), default=0x40)
    ap.add_argument("--dist", default="13:50", help="approach: distance poke hi:lo (BCD, default 135.0 miles)")
    ap.add_argument("--max-frames", type=int, default=20000)
    ap.add_argument("--port", type=int, default=6620)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if args.mode == "analyse":            # re-run the option-A analysis on an existing approach file (no Altirra)
        raw = args.out.read_bytes()
        doc = json.loads(gzip.decompress(raw) if args.out.suffix == ".gz" else raw)
        doc["analysis"] = analyse(doc)
        print(json.dumps({k: v for k, v in doc["analysis"].items()}, indent=1))
        write(args.out, doc)
        return 0
    s = Session(args.port)
    try:
        slot = to_map_state(s, args.night)
        if args.mode == "art":
            res = []
            for c in [int(x) for x in args.cities.split(",") if x]:
                tag = f"{'night' if args.night else 'day'}{'_tod' if args.tod else ''}_c{c:02d}_{SK.slug(SK.CITIES[c])}"
                res.append(capture_art(s, slot, c, args.frm, args.tod, tag))
            doc = {"generated_by": "tools/atari_skyline_capture.py art", "night": args.night, "tod": args.tod,
                   "note": "leg chosen on the map BY POKE ($3C/$B3); distance 129.0 and the final rise state "
                           "($0A10=$27 $0A0F=$56 $33=2) BY POKE; colours from VBI $BED4 (X=$13/COLPF0, A=COLPF1, "
                           "Y=COLPF2); gtia = registers on the horizon line; NTSC", "cities": res}
        else:
            rec = capture_approach(s, slot, args.city, args.frm, args.steer, args.vmax, args.max_frames, args.dist)
            rec["summary"] = summarise_approach(rec) if "log" in rec else None
            doc = {"generated_by": "tools/atari_skyline_capture.py approach", "steer": args.steer,
                   "note": "natural approach: leg BY POKE on the map, distance BY POKE, no LMS poke; log = one hex "
                           "record per frame at the DLI ($8D34) in log_fields order; w0 = 4*(LMS-$2000) - $07 + 12; "
                           "'summary' counts every frame with LMS hi >= $24 incl. $33 = 8 (no art visible yet): "
                           "'analysis' (option A layout error, pan per rise state, rise accounting) is authoritative",
                   **rec}
            if "log" in rec:
                doc["analysis"] = analyse(doc)
            print(json.dumps({"summary": rec["summary"], "analysis": doc.get("analysis")}, indent=1))
        write(args.out, doc)
    finally:
        s.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
