#!/usr/bin/env python3
"""Stage 4: live per-frame CPU cost of the Atari routines the NES does not need ("credits").

Starts its own AltirraBridgeServer (NTSC), reaches a driving scenario (setup timelines and phases of
tools/atari_road_trace.py, plus `traffic`), drives with the same autopilot and for every driving frame
rebuilds the complete logic run ($A272 -> first $A26E poll) from the CPU history (snapshots at a few
breakpoints, stitched on the machine cycle; 4,096 entries per call). Every instruction is charged its
DMA-free cost (`ucycle` difference, as tools/atari_profile.py) to

  * the category of its PC (CATS below: credits C_*, dashboard parts D_*, already-ported P_*), or else
  * the category of the innermost JSR site on the call stack that has one (so sub_9227 called from the
    shape copy counts as shape copy), or else "other" (Atari logic still to port);
  * interrupt code (VBI, DLI) inside the logic window goes to "int" (not logic).

Frame parity: "even" = road_dl_build $B5F9 ran (NES even frame: geometry + accumulate; on the Atari
dash_digits runs on this frame too), "odd" = the markings phase $B412 or the shape copy ran (NES odd
frame); "tune" = neither (arrival tune). On odd frames the Atari's geometry/accumulate pass (feeding the
object projection) counts as still to port: the NES runs them on even frames only.
`--report` also prints the NES projection against the Stage 4 numbers in docs/FEASIBILITY.md.

    python tools/atari_credits.py --scenario traffic --frames 600 --out tests/data/re_credits_traffic.json
    python tools/atari_credits.py --report tests/data/re_credits_*.json
"""
from __future__ import annotations

import argparse
import glob
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, FRAME_CYCLES, ROOT, run_frames, start_server  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

PC_START, PC_WAIT, PC_REL = 0xA272, 0xA26E, 0x8EB3
MID_BPS = (0xAADC, 0xAF85, 0xB1E6, 0xB412, 0xB508, 0xB5F9, 0xB7CD, 0xBA5A)   # history snapshots
SHIFT_AT = {0: 0x0E, 1: 0x1E, 2: 0x3E}

# (name, first, last) inclusive PC ranges; first match wins.
CATS = [
    # credits: Atari display work the NES replaces with its own (already measured) code
    ("C_mark_loop", 0xB42B, 0xB507),   # 47-step markings bitmap loop + fixed pixels (NES: pointer vp)
    ("C_shape_copy", 0xB55B, 0xB5EE),  # P2/P3 traffic shape copy into PMG (+ sub_9227 via JSR) (NES: OAM build)
    ("C_dl_build", 0xB5F9, 0xB7CC),    # DL LMS + HSCROL table (NES: jk build, 573, already counted)
    ("C_skyline_rows", 0x7AF8, 0x7B18),  # city skyline DL rows (NES: skyline option A, own code)
    ("D_timer", 0xBA5A, 0xBA8F),       # dash_digits: timer digits -> screen
    ("D_odometer", 0xBA90, 0xBB20),    # rolling odometer glyph copies (4 x 8 B)
    ("D_rpm_step", 0xBB21, 0xBB4D),    # rpm needle step + HPOSP0 (NES must still do: not a credit)
    ("D_rpm_ptr", 0xBB4E, 0xBB5B),     # rpm shape pointer
    ("D_mph_step", 0xBB5C, 0xBBA9),    # mph needle step + HPOSP1 (not a credit)
    ("D_needle_copy", 0xBBAA, 0xBBC8),  # both needle shapes -> P0/P1 (21 x 2 B)
    ("D_mph_digits", 0xBBC9, 0xBBFA),  # mph digits -> screen
    ("D_tail", 0xBBFB, 0xBC01),        # tune_step test (+ skyline_rows, own category)
    # already carried over to the NES (cost measured on the NES side, inside its logic numbers)
    ("P_toggle", 0xA566, 0xA56B),
    ("P_stick", 0xA280, 0xA287),
    ("P_rng", 0xA2F8, 0xA305),
    ("P_steer_view", 0xAADC, 0xAC76),
    ("P_curve_dist", 0xACDD, 0xAD20),
    ("P_curve_scene", 0xAED2, 0xAF84),
    ("C_acc_display", 0xB1EA, 0xB1FA),  # road_accumulate HSCROL $750C/D + DL $0A1E (NES: jk build)
    ("T_obj_proj", 0xB07F, 0xB170),    # odd-frame road-object projection inside road_geometry: Stage 5, to port
    ("P_geometry", 0xAF85, 0xB176),    # even path (minus T_obj_proj above)
    ("P_band_ptr", 0xB1D9, 0xB1DE),
    ("P_accumulate", 0xB1E6, 0xB2C0),
    ("P_mark_phase", 0xB412, 0xB42A),
    ("P_band_tables", 0x7B19, 0x7B4E),
]
# Credits = Atari work the NES never runs (its replacement is already in the NES numbers or in the extras).
CREDITS = ("C_mark_loop", "C_shape_copy", "C_dl_build", "C_acc_display", "C_skyline_rows",
           "D_timer", "D_odometer", "D_rpm_ptr", "D_needle_copy", "D_mph_digits")

_CAT_TAB: dict[int, str] = {}


def cat_of(pc: int) -> str | None:
    if pc in _CAT_TAB:
        return _CAT_TAB[pc]
    c = next((n for n, lo, hi in CATS if lo <= pc <= hi), None)
    _CAT_TAB[pc] = c
    return c


def _headers() -> list[tuple[int, str]]:
    """Routine headers ('; ==== name' / '; ---- name') of docs/atari_disasm_*.txt with their first address."""
    import re
    out = []
    for p in sorted((ROOT / "docs").glob("atari_disasm_*_*.txt")):
        lines = p.read_text(errors="replace").splitlines()
        for i, s in enumerate(lines):
            m = re.match(r"^; (?:====|----) (\S+)", s)
            if not m:
                continue
            for t in lines[i + 1:i + 6]:
                a = re.match(r"^\*?\s+([0-9A-F]{4})\s", t)
                if a:
                    out.append((int(a.group(1), 16), m.group(1)))
                    break
    return sorted(out)


_HDR = _headers()


def region_of(pc: int) -> str:
    """Name of the routine header at or before pc (for the breakdown of 'other')."""
    lo, hi, best = 0, len(_HDR) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if _HDR[mid][0] <= pc:
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return f"{_HDR[best][1]}" if best is not None else f"${pc:04X}"


SCEN_EXTRA = {
    # Day leg LA -> Albuquerque at the attract's hour: autopilot at speed, lane changes into traffic.
    "traffic": ("wait:400,start:5,wait:420,fire:5,wait:240", [
        [500, "auto", 0x48], [60, "weave", "left"], [120, "auto", 0x48], [60, "weave", "right"],
        [200, "auto", 0x48], [60, "weave", "left"], [200, "auto", 0x40]]),
}


class Run:
    def __init__(self, a: AltirraBridge):
        self.a = a
        self.bp: dict[int, int] = {}

    def arm(self, pc):
        if pc not in self.bp:
            self.bp[pc] = self.a.bp_set(pc)

    def disarm_all(self):
        for b in self.bp.values():
            self.a.bp_clear(b)
        self.bp = {}

    def to_bp(self) -> int:
        self.a.cycles(4 * FRAME_CYCLES)
        c = self.a.clock()
        if c.get("step_completed"):
            raise RuntimeError("no breakpoint within 4 frames")
        return int(self.a.regs()["PC"][1:], 16)

    def step_off(self, pc):
        b = self.bp.pop(pc, None)
        if b is not None:
            self.a.bp_clear(b)
        self.a.cycles(1); self.a.clock()
        if b is not None:
            self.bp[pc] = self.a.bp_set(pc)


def stitch(merged: list[dict], snap: list[dict]) -> bool:
    """Append the part of `snap` newer than `merged`; False if the two do not overlap (gap)."""
    if not merged:
        merged.extend(snap)
        return True
    last = merged[-1]["cycle"]
    if not snap or snap[0]["cycle"] > last:
        merged.extend(snap)
        return False
    merged.extend(e for e in snap if e["cycle"] > last)
    return True


def analyse(h: list[dict]) -> dict | None:
    """Per-category DMA-free cycles of the logic run in h (ends just before the $A26E poll)."""
    start = next((i for i in range(len(h) - 1, -1, -1) if int(h[i]["pc"][1:], 16) == PC_START), None)
    if start is None:
        return None
    cats: dict[str, int] = {}
    other: dict[str, int] = {}
    stack: list[str | None] = []
    in_int = False
    logic = intr = 0
    for i in range(start, len(h)):
        e = h[i]
        pc = int(e["pc"][1:], 16)
        op = int(e["op"][1:], 16)
        if e["nmi"] or e["irq"]:
            in_int = True
        nxt = h[i + 1]["ucycle"] if i + 1 < len(h) else e["ucycle"] + 3
        d = nxt - e["ucycle"]
        if in_int:
            intr += d
            if op == 0x40:
                in_int = False
            continue
        logic += d
        c = cat_of(pc)
        if c is None:
            c = next((s for s in reversed(stack) if s), None) or "other"
        cats[c] = cats.get(c, 0) + d
        if c == "other":
            r = region_of(pc)
            other[r] = other.get(r, 0) + d
        if op == 0x20:
            stack.append(cat_of(pc) or next((s for s in reversed(stack) if s), None))
        elif op == 0x60 and stack:
            stack.pop()
    tail = None
    rel = next((i for i in range(start - 1, -1, -1) if int(h[i]["pc"][1:], 16) == PC_REL), None)
    if rel is not None:
        rti = next((i for i in range(rel, start) if h[i]["op"].lower() == "$40"), None)
        if rti is not None:
            tail = h[rti + 1]["ucycle"] - h[rel]["ucycle"]
    return {"logic_u": logic, "int_u": intr, "dli_tail_u": tail, "cats": cats, "other_by": other, "insns": len(h) - start}


def parity(cats: dict) -> str:
    if cats.get("C_dl_build"):
        return "even"
    if cats.get("P_mark_phase") or cats.get("C_shape_copy"):
        return "odd"
    return "tune"


def trace(args) -> int:
    from atari_road_trace import SCENARIOS
    from atari_snapshot import run_timeline
    scen = {**SCENARIOS, **SCEN_EXTRA}
    setup, phases = scen[args.scenario]
    flat = []
    for n, mode, arg in phases:
        if mode == "poke":
            flat += [("poke", int(k, 16), int(v, 16)) for k, v in (kv.split(":") for kv in arg.split(";"))]
        else:
            flat += [(mode, arg, None)] * n
    proc, token = start_server(args.port, ROOT / "build" / f"altirra_credits_{args.port}")
    frames: list[dict] = []
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.config("history", "true")
        a.boot(str(DEFAULT_XEX))
        run_timeline(a, setup, ROOT / "build" / "scratch")
        r = Run(a)
        fi = 0
        shift = 0
        pokes: list = []
        while fi < len(flat) and (not args.frames or len(frames) < args.frames):
            while fi < len(flat) and flat[fi][0] == "poke":
                pokes.append(flat[fi][1:]); fi += 1
            if fi >= len(flat):
                break
            mode, arg, _ = flat[fi]
            if mode == "fast":   # untraced autopilot (city_skyline), as atari_road_trace.py
                n = 0
                while fi < len(flat) and flat[fi][0] == "fast":
                    fi += 1; n += 1
                r.disarm_all()
                for ad, v in pokes:
                    a.poke(ad, v)
                pokes = []
                for k in range(0, n, 4):
                    z = a.peek(0, 0x100)
                    hi, lo = a.peek(0x0A10, 1)[0], a.peek(0x0A0F, 1)[0]
                    if (hi == 0x20 and lo < 0x40) or hi >= 0x23 or z[0x5D]:
                        print(f"fast: stop after {k} frames", flush=True)
                        break
                    if z[0x1F] < 3 and z[0x5F] >= SHIFT_AT[z[0x1F]]:
                        a.joy(0, "up", fire=False); run_frames(a, 3); a.joy(0, "centre", fire=True); run_frames(a, 1)
                        continue
                    dx = z[0x3F] - z[0x26]
                    a.joy(0, "centre" if abs(dx) <= 3 else ("left" if dx > 0 else "right"), fire=z[0x5F] < arg)
                    run_frames(a, 4)
                continue
            # ---- one traced frame: align on $A272, snapshots at the mid breakpoints, end at $A26E
            r.disarm_all()
            r.arm(PC_START)
            pc = r.to_bp()
            r.step_off(pc)   # now 1 cycle into the logic (A272 is in the history)
            r.disarm_all()
            for ad, v in pokes:
                a.poke(ad, v)
            pokes_done, pokes = pokes, []
            z0 = a.peek(0, 0x100)
            for p in MID_BPS + (PC_WAIT,):
                r.arm(p)
            merged: list[dict] = []
            gaps = 0
            while True:
                pc = r.to_bp()
                if not stitch(merged, a.history(4096)):
                    gaps += 1
                if pc == PC_WAIT:
                    break
                r.step_off(pc)
            r.disarm_all()
            # trim to before the wait poll
            while merged and int(merged[-1]["pc"][1:], 16) == PC_WAIT:
                merged.pop()
            res = analyse(merged)
            z1 = a.peek(0, 0x100)
            rec = {"t": len(frames), "mode": mode, "gaps": gaps}
            if res:
                rec.update(res)
                rec["parity"] = parity(res["cats"])
            rec.update({"speed": z0[0x5F], "gear": z0[0x1F], "hour": z0[0x79], "tune": z0[0x5D],
                        "odd_flag": z1[0x2F], "road_hazard": z0[0x32], "terrain": z0[0x30],
                        "dist": z0[0x3A] << 8 | z0[0x39], "x": z0[0x3F], "obj_4c": list(z0[0x4C:0x53])})
            if pokes_done:
                rec["pokes_before"] = [[f"{x:02X}", f"{y:02X}"] for x, y in pokes_done]
            frames.append(rec)
            fi += 1
            if len(frames) % 50 == 0:
                print(f"{len(frames):5d} {mode:<5} par={rec.get('parity')} logic={rec.get('logic_u')} "
                      f"spd={z0[0x5F]:02X} gaps={gaps}", flush=True)
            # input for the next logic run, as atari_road_trace.py
            z = a.peek(0, 0x100)
            if mode == "brake":
                a.joy(0, "down", fire=False)
            elif mode == "weave":
                a.joy(0, arg, fire=True)
            elif shift:
                a.joy(0, "up", fire=False); shift -= 1
            elif z[0x1F] < 3 and z[0x5F] >= SHIFT_AT[z[0x1F]] and arg:
                a.joy(0, "up", fire=False); shift = 2
            else:
                dx = z[0x3F] - z[0x26]
                d = "centre" if abs(dx) <= 3 else ("left" if dx > 0 else "right")
                a.joy(0, d, fire=z[0x5F] < (arg or 0) or z[0x1B] != 0)
        try:
            a.quit()
        except Exception:
            pass
    finally:
        if proc.poll() is None:
            proc.kill()
    doc = {"scenario": args.scenario, "setup": setup, "phases": phases, "video": "ntsc",
           "cats": [[n, f"${lo:04X}", f"${hi:04X}"] for n, lo, hi in CATS],
           "note": "cycles = DMA-free CPU cycles (Altirra history ucycle). logic_u = $A272 -> $A26E poll, "
                   "interrupts excluded (int_u); cats = per category (PC range, else innermost JSR site's "
                   "category, else 'other'); parity even = $B5F9 ran, odd = $B412/$B55B ran.",
           "summary": summarise(frames), "frames": frames}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(doc, separators=(",", ":")))
    print(json.dumps(doc["summary"], indent=1))
    return 0


def _st(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return {"min": min(vals), "mean": round(statistics.fmean(vals), 1), "max": max(vals), "n": len(vals)}


def summarise(frames: list[dict]) -> dict:
    out = {}
    names = [n for n, _, _ in CATS] + ["other"]
    for par in ("even", "odd", "tune"):
        fs = [f for f in frames if f.get("parity") == par]
        if not fs:
            continue
        s = {"frames": len(fs)}
        for k in ("logic_u", "int_u", "dli_tail_u"):
            s[k] = _st([f.get(k) for f in fs])
        for n in names:
            s[n] = _st([f["cats"].get(n, 0) for f in fs])
        # credits wherever they ran (dash_digits runs on the dl_build frame, measured)
        s["credit"] = _st([sum(f["cats"].get(n, 0) for n in CREDITS) for f in fs])
        s["dash_credit"] = _st([sum(f["cats"].get(n, 0) for n in CREDITS if n.startswith("D_")) for f in fs])
        s["dash_all"] = _st([sum(v for n, v in f["cats"].items() if n.startswith("D_")) for f in fs])
        # The NES runs geometry/accumulate on even frames only: on odd (and tune) frames the Atari's pass
        # through $AF85-$B2C0 (feeding the object projection) is still to port.
        def ported(n: str) -> bool:
            return n.startswith("P_") and (par == "even" or n not in ("P_geometry", "P_accumulate"))
        s["ported"] = _st([sum(v for n, v in f["cats"].items() if ported(n)) for f in fs])
        # Atari work still to port = logic - ported - credits (needle steps, object projection, 'other' stay)
        s["to_port"] = _st([f["logic_u"] - sum(v for n, v in f["cats"].items()
                                               if ported(n) or n in CREDITS) for f in fs])
        s["to_port_plus_int"] = _st([f["logic_u"] + f["int_u"] + (f.get("dli_tail_u") or 0)
                                     - sum(v for n, v in f["cats"].items()
                                           if ported(n) or n in CREDITS) for f in fs])
        regs = sorted({r for f in fs for r in f.get("other_by", {})})
        s["other_by"] = {r: _st([f.get("other_by", {}).get(r, 0) for f in fs]) for r in regs}
        out[par] = s
    out["frames"] = len(frames)
    out["incomplete"] = sum(1 for f in frames if "logic_u" not in f or f.get("gaps"))
    return out


def report(paths: list[str]) -> int:
    allf = []
    for p in paths:
        for q in sorted(glob.glob(p)):
            d = json.loads(Path(q).read_text())
            fs = [f for f in d["frames"] if "logic_u" in f and not f.get("gaps")]
            allf += fs
            s = summarise(fs)
            print(f"== {q}: {len(fs)} frames")
            for par in ("even", "odd", "tune"):
                if par in s:
                    ss = s[par]
                    print(f"  {par:4} n={ss['frames']:4} logic {ss['logic_u']['mean']:8.0f}/{ss['logic_u']['max']:5} "
                          f"credit {ss['credit']['mean']:7.0f}/{ss['credit']['max']:5} "
                          f"to_port {ss['to_port']['mean']:7.0f}/{ss['to_port']['max']:5}")
    s = summarise(allf)
    print(f"== all: {len(allf)} frames")
    for par in ("even", "odd", "tune"):
        if par not in s:
            continue
        print(f"-- {par} ({s[par]['frames']} frames)   min / mean / max")
        for k, v in s[par].items():
            if k != "other_by" and isinstance(v, dict) and v["max"]:
                print(f"  {k:18} {v['min']:6} {v['mean']:8.1f} {v['max']:6}")
        ob = sorted(s[par]["other_by"].items(), key=lambda kv: -kv[1]["max"])
        print("  other by routine (mean/max): " + ", ".join(f"{k} {v['mean']:.0f}/{v['max']}" for k, v in ob if v["max"] >= 40))
    # NES projection (docs/FEASIBILITY.md Stage 4 main ROM integration + extras budget, asm numbers)
    free = {"even": 8281, "odd": 8281 + (7393 - 1913)}
    extras = {"even": [("collisions contact worst", 1968), ("player x patch", 50)],
              "odd": [("OAM design max", 3464), ("dashboard stripes (timer+mph+odo+1 needle)", 2004),
                      ("NMI drain", 1242)]}
    obs = {"even": [("collisions typical", 145), ("player x patch", 50)],
           "odd": [("OAM observed", 2565), ("dashboard", 2004), ("NMI drain", 1242)]}
    for par in ("even", "odd"):
        if par not in s:
            continue
        tp = s[par]["to_port_plus_int"]
        for name, ex in (("worst", extras[par]), ("observed", obs[par])):
            e = sum(c for _, c in ex)
            print(f"NES {par} {name}: free {free[par]} - Atari to port (incl. VBI+DLI tail) peak {tp['max']} "
                  f"(mean {tp['mean']:.0f}) - extras {e} = {free[par] - tp['max'] - e} (mean {free[par] - tp['mean'] - e:.0f})")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", help="traffic or a tools/atari_road_trace.py scenario (day, night, city, ...)")
    ap.add_argument("--frames", type=int, default=0, help="stop after N traced frames (0 = all phases)")
    ap.add_argument("--port", type=int, default=6640)
    ap.add_argument("--out")
    ap.add_argument("--report", nargs="+", help="summarise existing JSON files instead of tracing")
    args = ap.parse_args()
    if args.report:
        return report(args.report)
    if not (args.scenario and args.out):
        ap.error("--scenario and --out are required for a trace")
    return trace(args)


if __name__ == "__main__":
    sys.exit(main())
