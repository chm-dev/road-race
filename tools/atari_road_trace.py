#!/usr/bin/env python3
"""Stage 3: per-frame road trace in real play (NTSC) for tools/road_validate.py.

Boots in its own AltirraBridgeServer, reaches a driving scenario (natural input, or a documented
poke) and then drives with a closed-loop autopilot plus scripted phases (cruise, brake to 0,
re-accelerate, weave off road). Every driving frame it stops at these PCs (layer boundaries of the
road code, spec section 7):

    $AF85  geometry start (scene_colours tail)       -> full zero page          (model input)
    $B1E6  even frames: geometry done                 -> $7C-$E5                 (layer d output)
    $B5F9  even frames: DL build start                -> $7C-$E5                 (layer c output)
    $8D34  DLI entry (this frame's display is final)  -> zero page, DL $0A00-$0AEF, HSCROL table
                                                         $74A6-$750E, SMC $8E26/$8E2D, $9B5A-$9B60,
                                                         road bitmap diff vs the first frame, GTIA/ANTIC
    $8EB3  DLI release (road band drawn)              -> CPU history of the kernel: every register
                                                         write with its beam line / machine cycle

Records are compact (hex blobs, "=" when a block equals the previous frame). Beam lines are
Altirra beam_y (DL line + 8): horizon 70-82, road 83-184.

    python -I tools/atari_road_trace.py --scenario day --port 6610 --out tests/data/road_trace_day.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, FRAME_CYCLES, ROOT, run_frames, start_server  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

PC_GEOM, PC_ACC, PC_DLB, PC_DLI, PC_REL = 0xAF85, 0xB1E6, 0xB5F9, 0x8D34, 0x8EB3
BPS = (PC_GEOM, PC_ACC, PC_DLB, PC_DLI, PC_REL)

# Hardware registers written by the DLI kernel ($8D34-$8EB3).
HW = {0xD000: "HPOSP0", 0xD001: "HPOSP1", 0xD002: "HPOSP2", 0xD003: "HPOSP3", 0xD004: "HPOSM0",
      0xD005: "HPOSM1", 0xD006: "HPOSM2", 0xD007: "HPOSM3", 0xD008: "SIZEP0", 0xD009: "SIZEP1",
      0xD00A: "SIZEP2", 0xD00B: "SIZEP3", 0xD00C: "SIZEM", 0xD012: "COLPM0", 0xD013: "COLPM1",
      0xD014: "COLPM2", 0xD015: "COLPM3", 0xD016: "COLPF0", 0xD017: "COLPF1", 0xD018: "COLPF2",
      0xD019: "COLPF3", 0xD01A: "COLBK", 0xD01B: "PRIOR", 0xD01D: "GRACTL", 0xD404: "HSCROL",
      0xD400: "DMACTL", 0xD409: "CHBASE"}
IMAGE = (ROOT / "assets" / "atari" / "extracted" / "road_race_entry_0000_bfff.bin").read_bytes()
STORE_OPS = {0x8D: "a", 0x8E: "x", 0x8C: "y", 0x9D: "a", 0x99: "a"}   # STA/STX/STY abs (+ indexed STA)

SHIFT_AT = {0: 0x0E, 1: 0x1E, 2: 0x3E}
BOOT = "wait:400"
TO_DRIVE = "start:5,wait:420,fire:5,wait:240"

# Each scenario: setup timeline (tokens of tools/atari_snapshot.py, run before tracing) and driving
# phases [frames, mode, arg]. Modes: auto (autopilot, arg = vmax), brake (fire up + stick down),
# weave (stick arg left/right with throttle, no road following), poke (arg "ADDR:VAL;..." then 0 frames).
SCENARIOS = {
    # Natural: default leg LA -> Albuquerque at the hour the attract demo left (day). Straights, curves,
    # speed changes, a stop and re-start, off-road weaves.
    "day": (f"{BOOT},{TO_DRIVE}", [
        [800, "auto", 0x40], [200, "brake", None], [60, "auto", 0x00], [400, "auto", 0x48],
        [90, "weave", "left"], [150, "auto", 0x40], [90, "weave", "right"], [200, "auto", 0x30]]),
    # Natural night: OPTION x8 (start hour $79 = 7), START, fire. Then dusk/dawn colours by poke of tod.
    "night": (f"{BOOT}," + ",".join(["option:5,wait:60"] * 8) + f",{TO_DRIVE}", [
        [300, "auto", 0x40], [60, "brake", None], [60, "auto", 0x40],
        [0, "poke", "75:29;74:2"], [180, "auto", 0x40]]),          # dusk ramp tod $29 -> $28 (by poke)
    # Snow leg Billings -> Denver by poke on the map (coverage recipe leg_snow), then snow at night by poke.
    "snow": (f"{BOOT},start:5,wait:420,poke:3C:1,poke:B3:8,joy:downright:10,wait:60,fire:5,wait:240", [
        [300, "auto", 0x30], [60, "weave", "right"], [60, "auto", 0x30],
        [0, "poke", "75:14;74:2"], [180, "auto", 0x30]]),
    # Fog leg St. Louis -> Nashville ($3C 9 -> $3D 16) by poke on the map (coverage recipe leg_fog).
    "fog": (f"{BOOT},start:5,wait:420,poke:3C:9,poke:B3:48,joy:downright:10,wait:60,fire:5,wait:240", [
        [300, "auto", 0x30]]),
    # STEERING TEST leg Dallas -> Houston ($3C 15 -> $3D 20) by poke on the map (coverage recipe leg_steering): hazard $32 = 3,
    # object spawns zero $5E ($ADA8), hazard colour tables tab_1046/104B/1056/105B[$32].
    "steering": (f"{BOOT},start:5,wait:420,poke:3C:F,poke:B3:78,joy:down:10,wait:60,fire:5,wait:240", [
        [300, "auto", 0x30]]),
    # Long city approach: distance by poke to 135.0 miles, untraced autopilot ("fast") until the horizon LMS (no
    # wrap near a city) has drifted to $2040 (skyline switch $A9E3 at < $2016) or the arrival tune, then traced.
    "city_skyline": (f"{BOOT},{TO_DRIVE}", [
        [60, "auto", 0x40], [0, "poke", "3A:13;39:50"], [3000, "fast", 0x40], [700, "auto", 0x40]]),
    # City approach by poke (default leg LA -> Albuquerque): distance to 135.0 miles (CITY LIMITS, $34 bit7 below
    # 130), then to 2.0 miles, drive through the arrival tune (markings freeze while tune_step != 0).
    # Per-city skyline art/colours, night/fog colours, pan range and rise completion: tools/atari_skyline_capture.py.
    "city": (f"{BOOT},{TO_DRIVE}", [
        [120, "auto", 0x40], [0, "poke", "3A:13;39:50"], [240, "auto", 0x40],
        [0, "poke", "3A:00;39:20"], [240, "auto", 0x40]]),
}


def hx(b: bytes) -> str:
    return b.hex()


class Tracer:
    def __init__(self, a: AltirraBridge, bps=BPS):
        self.a = a
        self.bp = {pc: a.bp_set(pc) for pc in bps}

    def run_to_bp(self) -> int:
        self.a.cycles(4 * FRAME_CYCLES)
        c = self.a.clock()
        if c.get("step_completed"):
            raise RuntimeError("no breakpoint within 4 frames")
        return int(self.a.regs()["PC"][1:], 16)

    def step_off(self, pc: int) -> None:
        self.a.bp_clear(self.bp[pc])
        self.a.cycles(1); self.a.clock()
        self.bp[pc] = self.a.bp_set(pc)


def kernel_writes(hist: list[dict], anchor_line: int, anchor_x: int) -> list[list]:
    """Register writes of the last DLI run in `hist` (oldest first, ends at $8EB0).

    The write cycle of a store is the cycle before the next instruction starts (WSYNC halts show
    up in the next entry). Origin: the $8EB3 stop is at (anchor_line, anchor_x) and starts
    4 cycles after the last entry (STY abs)."""
    pcs = [int(e["pc"][1:], 16) for e in hist]
    start = max(i for i, p in enumerate(pcs) if p == PC_DLI)
    end_cycle = hist[-1]["cycle"] + 4
    origin = end_cycle - anchor_x - anchor_line * 114
    out = []
    for i in range(start, len(hist)):
        e = hist[i]
        op = int(e["op"][1:], 16)
        if op not in STORE_OPS:
            continue
        # absolute store: target from the code bytes (the DLI kernel has no SMC on store operands)
        ea = IMAGE[pcs[i] + 1] | IMAGE[pcs[i] + 2] << 8
        if op == 0x9D:
            ea += int(e["x"][1:], 16)
        elif op == 0x99:
            ea += int(e["y"][1:], 16)
        if ea not in HW:
            continue
        nxt = hist[i + 1]["cycle"] if i + 1 < len(hist) else end_cycle
        t = nxt - 1 - origin
        val = int(e[STORE_OPS[op]][1:], 16)
        out.append([HW[ea], t // 114, t % 114, val, pcs[i]])
    return out


REG_CODES = ("HSCROL", "COLBK", "COLPF0", "COLPF1", "COLPF2", "COLPF3", "COLPM0", "COLPM1", "COLPM2", "COLPM3",
             "HPOSP0", "HPOSP1", "HPOSP2", "HPOSP3", "HPOSM0", "HPOSM1", "HPOSM2", "HPOSM3", "SIZEP0", "SIZEP1",
             "SIZEP2", "SIZEP3", "SIZEM", "PRIOR")
LINE_REGS = ("HSCROL", "COLBK", "COLPF0", "COLPF1", "COLPF2", "COLPF3", "COLPM2", "COLPM3", "HPOSP2", "HPOSP3",
             "SIZEP2", "SIZEP3", "HPOSP0", "COLPM0", "COLPM1", "PRIOR")
LINE0, LINE1 = 70, 185          # beam lines 70..184 (horizon 70-82, road 83-184)
MID_X = 113                     # sample point: end of the line (band-start writes land mid-line, x 21-91)


def per_line_state(g0: dict, hs0: int, writes: list[list]) -> dict[str, str]:
    """Register value in effect at (line, MID_X) = end of the line for every beam line LINE0..LINE1-1, hex per register."""
    st = {r: (int(str(g0[r]).lstrip("$"), 16) if isinstance(g0.get(r), str) else int(g0.get(r, 0)))
          for r in LINE_REGS if r != "HSCROL"}
    st["HSCROL"] = hs0
    ws = sorted((w[1] * 114 + w[2], w[0], w[3]) for w in writes)
    out = {r: bytearray() for r in LINE_REGS}
    k = 0
    for line in range(LINE0, LINE1):
        t = line * 114 + MID_X
        while k < len(ws) and ws[k][0] <= t:
            if ws[k][1] in st:
                st[ws[k][1]] = ws[k][2]
            k += 1
        for r in LINE_REGS:
            out[r].append(st[r])
    return {r: bytes(v).hex() for r, v in out.items()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", choices=sorted(SCENARIOS), required=True)
    ap.add_argument("--port", type=int, default=6610)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-frames", type=int, default=0, help="stop after N traced frames (0 = all phases)")
    ap.add_argument("--lite", action="store_true", help="skip the $B1E6/$B5F9 stops (layers c/b then only checked end to end)")
    ap.add_argument("--shots", type=int, default=0, help="every N frames: rawscreen + bitmap + PMG for the render check")
    ap.add_argument("--shotdir", type=Path, default=ROOT / "build" / "scratch" / "road_shots")
    args = ap.parse_args()
    setup, phases = SCENARIOS[args.scenario]
    from atari_snapshot import run_timeline  # noqa: E402

    proc, token = start_server(args.port, ROOT / "build" / f"altirra_road_{args.port}")
    frames: list[dict] = []
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.config("history", "true")
        a.boot(str(DEFAULT_XEX))
        run_timeline(a, setup, ROOT / "build" / "scratch")
        static = {"1000": hx(a.peek(0x1000, 0x100)), "0800": hx(a.peek(0x0800, 0x100)),
                  "9370": hx(a.peek(0x9370, 0x20)), "1440": hx(a.peek(0x1440, 0x80))}
        tr = Tracer(a, (PC_GEOM, PC_DLI, PC_REL) if args.lite else BPS)
        prev: dict = {}
        pending: dict = {}
        base_bm = None
        flat = []
        for n, mode, arg in phases:
            if mode == "poke":
                for kv in arg.split(";"):
                    k, v = kv.split(":")
                    flat.append(("poke", int(k, 16), int(v, 16)))
            else:
                flat += [(mode, arg, None)] * n
        shift = 0
        fi = 0
        shot_due = None
        idle = 0
        pokes_now: list = []
        while fi < len(flat):
            while fi < len(flat) and flat[fi][0] == "poke":
                pokes_now.append(flat[fi][1:]); fi += 1
            if fi >= len(flat):
                break
            mode, arg, _ = flat[fi]
            if mode == "fast":
                # untraced autopilot until the horizon LMS hi leaves $22 (city skyline path) or the phase ends
                n = 0
                while fi < len(flat) and flat[fi][0] == "fast":
                    fi += 1; n += 1
                for bp in tr.bp.values():
                    a.bp_clear(bp)
                for addr, val in pokes_now:
                    a.poke(addr, val)
                pokes_now = []
                for k in range(0, n, 4):
                    z = a.peek(0, 0x100)
                    hi, lo = a.peek(0x0A10, 1)[0], a.peek(0x0A0F, 1)[0]
                    if (hi == 0x20 and lo < 0x40) or hi >= 0x23 or z[0x5D]:
                        print(f"fast: stop after {k} frames, horizon LMS ${a.peek(0x0A10, 1)[0]:02X}{a.peek(0x0A0F, 1)[0]:02X}"
                              f" $33={z[0x33]:02X} tune={z[0x5D]:02X}", flush=True)
                        break
                    if z[0x1F] < 3 and z[0x5F] >= SHIFT_AT[z[0x1F]]:
                        a.joy(0, "up", fire=False); run_frames(a, 3); a.joy(0, "centre", fire=True); run_frames(a, 1)
                        continue
                    dx = z[0x3F] - z[0x26]
                    a.joy(0, "centre" if abs(dx) <= 3 else ("left" if dx > 0 else "right"), fire=z[0x5F] < arg)
                    run_frames(a, 4)
                tr.bp = {pc0: a.bp_set(pc0) for pc0 in tr.bp}
                continue
            pc = tr.run_to_bp()
            if pc == PC_GEOM:
                pending["zg"] = a.peek(0, 0x100)
                ptr = pending["zg"][9] | pending["zg"][10] << 8
                pending["p09"] = a.peek(ptr, 8)
            elif pc in (PC_ACC, PC_DLB):
                pending["acc" if pc == PC_ACC else "dlb"] = a.peek(0x7C, 0x6A)
            elif pc == PC_DLI:
                if shot_due:
                    (args.shotdir / f"{shot_due}.png").write_bytes(a.screenshot())
                    shot_due = None
                zd = a.peek(0, 0x100)
                bm = a.peek(0x2000, 0x2000)
                if base_bm is None:
                    base_bm = bm
                g, an = a.gtia(), a.antic()
                pending.update({
                    "zd": zd, "dl": a.peek(0x0A00, 0xF0), "hs": a.peek(0x74A6, 0x69),
                    "smc": a.peek(0x8E26, 1) + a.peek(0x8E2D, 1), "s9b": a.peek(0x9B5A, 7),
                    "s9f": a.peek(0x9F58, 2),
                    "bmd": [[0x2000 + i, bm[i]] for i in range(0x2000) if bm[i] != base_bm[i]],
                    "bmh": hashlib.sha1(bm).hexdigest()[:12],
                    "g0": {k: v for k, v in g.items() if k in HW.values()},
                    "hs0": int(an["HSCROL"][1:], 16), "dli_y": an["beam_y"],
                })
                if args.shots and len(frames) % args.shots == 0 and "zg" in pending:
                    pending["shot"] = True
            elif pc == PC_REL:
                an = a.antic()
                hist = a.history(1500)
                rec_w = kernel_writes(hist, an["beam_y"], an["beam_x"])
                if "zd" in pending and "zg" in pending:
                    rec = {"i": len(frames), "mode": mode}
                    zg, zd = pending["zg"], pending["zd"]
                    pending["zd_diff"] = bytes(b for i in range(256) if zd[i] != zg[i] for b in (i, zd[i]))
                    for k in ("zg", "zd_diff", "dl", "hs", "smc", "s9b", "s9f", "acc", "dlb", "p09"):
                        if k in pending:
                            v = hx(pending[k])
                            rec[k] = "=" if prev.get(k) == v else v
                            prev[k] = v
                    rec["bmd"] = "".join(f"{ad:04x}{v:02x}" for ad, v in pending["bmd"])
                    rec["bmh"] = pending["bmh"]
                    if pending["dli_y"] != 69:
                        rec["dli_y"] = pending["dli_y"]
                    g0 = bytes([pending["hs0"]] + [int(str(pending["g0"].get(r, "$00")).lstrip("$"), 16)
                                                    for r in REG_CODES[1:]]).hex()
                    rec["g0"] = "=" if prev.get("g0") == g0 else g0
                    prev["g0"] = g0
                    rec["wr"] = "".join(f"{REG_CODES.index(r):02x}{ln:02x}{x:02x}{v:02x}{pcw:04x}"
                                        for r, ln, x, v, pcw in rec_w if r in REG_CODES)
                    if pokes_now:
                        rec["pokes_before"] = [[f"{x:02X}", f"{y:02X}"] for x, y in pokes_now]
                    if pending.get("shot"):
                        args.shotdir.mkdir(parents=True, exist_ok=True)
                        tag = f"{args.scenario}_{len(frames):05d}"
                        shot_due = tag      # the completed frame is published later: screenshot at the next $8D34
                        (args.shotdir / f"{tag}_palette.bin").write_bytes(bytes(a.palette()))
                        (args.shotdir / f"{tag}_ram.bin").write_bytes(a.memdump(0, 0xC000))
                        (args.shotdir / f"{tag}_gtia.json").write_text(json.dumps({"g0": pending["g0"], "hs0": pending["hs0"], "w": rec_w}))
                        rec["shot"] = tag
                    frames.append(rec)
                    fi += 1
                    if len(frames) % 100 == 0:
                        z = pending["zg"]
                        print(f"{len(frames):5d} mode={mode:<5} speed={z[0x5F]:02X} gear={z[0x1F]} curve={z[0x5E]:02X} "
                              f"x={z[0x3F]:02X} road={z[0x26]:02X} dist={z[0x3A]:02X}{z[0x39]:02X} $33={z[0x33]:02X}",
                              flush=True)
                    if args.max_frames and len(frames) >= args.max_frames:
                        break
                idle = 0 if pending.get("zg") else idle + 1
                if idle > 900:
                    print("no driving frame for 900 frames (map / tune): stop", flush=True)
                    break
                pending = {}
                # input for the next logic run (it starts right after this release)
                for addr, val in pokes_now:
                    a.poke(addr, val)
                pokes_now = []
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
            tr.step_off(pc)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    doc = {"scenario": args.scenario, "setup": setup, "phases": phases, "static": static,
           "base_bitmap_sha1": hashlib.sha1(base_bm).hexdigest() if base_bm else None,
           "base_bitmap": base_bm.hex() if base_bm else None,
           "reg_codes": list(REG_CODES),
           "note": "beam lines = Altirra beam_y (DL line + 8). zg = zero page at $AF85; zd_diff = (addr,val) pairs "
                   "where the zero page at the DLI ($8D34) differs from zg; acc/dlb = $7C-$E5 at $B1E6/$B5F9 (even "
                   "frames); dl = $0A00-$0AEF, hs = $74A6-$750E at the DLI; bmd = road bitmap bytes differing from "
                   "the first traced frame (aaaavv); g0 = HSCROL + GTIA registers at $8D34 in REG_CODES order (hex); wr = every kernel register "
                   "write from the CPU history as 6-byte groups reg_code, beam_line, write_cycle_in_line, value, "
                   "pc(2 bytes); "
                   "'=' = same block as the previous frame",
           "frames": frames}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, separators=(",", ":")) + "\n"
    if args.out.suffix == ".gz":
        import gzip
        args.out.write_bytes(gzip.compress(text.encode("utf-8"), 9))
    else:
        args.out.write_text(text, encoding="utf-8")
    if base_bm:
        (ROOT / "build" / "scratch" / f"road_base_bitmap_{args.scenario}.bin").write_bytes(base_bm)
    print(f"wrote {len(frames)} frames to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
