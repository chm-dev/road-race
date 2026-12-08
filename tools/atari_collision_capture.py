#!/usr/bin/env python3
"""Stage 5 step 4: per-frame collision capture in real play (NTSC) for tools/atari_collision_model.py.

Boots its own AltirraBridgeServer (one trace at a time), runs a --setup timeline (tokens of tools/atari_snapshot.py,
incl. poke:), then drives with a --policy autopilot. One record = one DISPLAY and the LOGIC frame that follows it:

    $8D34  DLI entry: zero page, PMG $0B00-$0FFF, $9B5A-$9B60, $9F58/59      ("zd" "pd" "s9b" "s9f")
    $8ED7  after STA $10: the two latches $0F / $10                          ("l")
           (+ beam position of HITCLR $8DCA and of the reads $8EC4 / $8ECF every --beam-every records: "beam")
    $A280  logic start, before $A288 DEC input_hold                          ("z0")
    $A319  collision block entry                                             ("za")
    $A39F  collision block exit + $BDB6                                      ("zb" "bdb6")
    $A5BF  after car_dead_check and the skid tick $A5AD                      ("zc")

The logic of record r consumes the latch of record r (same record): no frame offset is left to assume.

Policies: auto (follow the road, avoid cars), seek (drive into traffic, aim = car x + jitter), police (as seek, but
only once the police car is on the road), roadside (drive into the roadside object, jitter), sweep (GEOMETRY TEST BY
POKE: at $8D34, before the DLI reads them, poke car x $3F to obstacle x + random offset; after the latch is recorded,
poke $0F/$10 = 0 so the logic sees no contact).

    python -I tools/atari_collision_capture.py --policy seek --vmax 0x60 --frames 1500 \
        --setup "wait:400,start:5,wait:420,fire:5,wait:240,poke:17:1" --out tests/data/re_coll_traffic.json.gz
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, FRAME_CYCLES, ROOT, start_server  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

PC_DLI, PC_HIT, PC_RD0, PC_RD1, PC_LAT = 0x8D34, 0x8DCA, 0x8EC4, 0x8ECF, 0x8ED7
PC_LOGIC, PC_COLL, PC_CEND, PC_TOD = 0xA280, 0xA319, 0xA39F, 0xA5BF
FULL_STOPS = (PC_DLI, PC_LAT, PC_LOGIC, PC_COLL, PC_CEND, PC_TOD)
FAST_STOPS = (PC_DLI, PC_COLL, PC_CEND)          # latch = $0F/$10 at $A319; skid tick / input_hold from the next record
SHIFT_AT = {0: 0x0E, 1: 0x1E, 2: 0x3E}


class Pilot:
    def __init__(self, args):
        self.a = args
        self.rng = random.Random(args.seed)
        self.shift = 0
        self.off = 0
        self.off_until = 0

    def jitter(self, frame: int) -> int:
        if frame >= self.off_until:
            self.off = self.rng.randint(-self.a.jitter, self.a.jitter)
            self.off_until = frame + self.rng.randint(20, 90)
        return self.off

    def __call__(self, z: bytes, frame: int) -> tuple[str, bool]:
        a = self.a
        speed, gear = z[0x5F], z[0x1F]
        road = z[0x26]
        target, avoid = road, False
        cars = [(k, z[0x43 + k]) for k in range(a.bands) if z[0x62 + k] and z[0x43 + k]]
        police = [(k, x) for k, x in cars if z[0x62 + k] & 0xFE == 0x1E]
        pol = a.policy
        if pol == "auto":
            avoid = True
        elif pol == "seek" and cars:
            target = cars[0][1] + self.jitter(frame)
        elif pol == "police":
            if police and z[0x17] & 0x80:
                target = police[0][1] + self.jitter(frame)
            else:
                avoid = True
        elif pol == "roadside":
            avoid = True
            if z[0x2D] and z[0x2E] <= a.approach:
                target = z[0x2D] + self.jitter(frame)
                avoid = False
        if avoid:
            for k, ox in cars:
                if abs(ox - target) < 20:
                    target = ox + 20 if target >= ox else ox - 20
        if self.shift:
            self.shift -= 1
            return "up", False
        if gear < 3 and speed >= SHIFT_AT[gear] and z[0x1B] == 0 and z[0x69] == 0 and not z[0x15] & 0x80:
            self.shift = 2
            return "up", False
        dx = z[0x3F] - target
        d = "centre" if abs(dx) <= a.dead else ("left" if dx > 0 else "right")
        return d, speed < a.vmax or z[0x1B] != 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=6742)
    ap.add_argument("--setup", default="wait:400,start:5,wait:420,fire:5,wait:240")
    ap.add_argument("--frames", type=int, default=1500)
    ap.add_argument("--policy", choices=("auto", "seek", "police", "roadside", "sweep"), default="seek")
    ap.add_argument("--vmax", type=lambda s: int(s, 0), default=0x58)
    ap.add_argument("--dead", type=int, default=2)
    ap.add_argument("--jitter", type=int, default=14)
    ap.add_argument("--bands", type=int, default=4, help="traffic bands the pilot looks at")
    ap.add_argument("--approach", type=int, default=3, help="roadside: aim once $2E <= this")
    ap.add_argument("--sweep-range", type=int, default=22)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--keep", default="", help="EVERY:ADDR:VAL;... pokes repeated every EVERY records (fuel, timer)")
    ap.add_argument("--pokes", default="", help="REC:ADDR:VAL;... pokes after record REC")
    ap.add_argument("--beam-every", type=int, default=25)
    ap.add_argument("--stop-poke", type=lambda s: int(s, 0), default=None,
                    help="once the police hold has the car stopped, poke radar_timer $16 (shortens the hold, by poke)")
    ap.add_argument("--full", action="store_true", help="also stop at $8ED7, $A280, $A5BF (twice as slow)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    keep = [(int(n), int(ad, 16), int(v, 16)) for n, ad, v in (t.split(":") for t in args.keep.split(";") if t)]
    pokes: dict[int, list] = {}
    for tok in [t for t in args.pokes.split(";") if t]:
        r, ad, v = tok.split(":")
        pokes.setdefault(int(r), []).append((int(ad, 16), int(v, 16)))

    proc, token = start_server(args.port, ROOT / "build" / f"altirra_coll_{args.port}")
    recs: list[dict] = []
    prev: dict = {}
    pilot = Pilot(args)
    rng = random.Random(args.seed + 1)
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(DEFAULT_XEX))
        run_timeline(a, args.setup, ROOT / "build" / "scratch")
        bps = {pc: a.bp_set(pc) for pc in (FULL_STOPS if args.full else FAST_STOPS)}
        beam_bps: dict = {}
        at = None
        rec = None
        idle = 0
        poked_stop = False

        def blob(r, k, v: bytes):
            r[k] = v.hex()                      # "=" compression happens when the record is KEPT (keep_record)

        def keep_record(r):
            for k in ("zd", "pd", "s9b", "s9f", "z0", "za", "zb", "zc"):
                if k in r:
                    if prev.get(k) == r[k]:
                        r[k] = "="
                    else:
                        prev[k] = r[k]
            recs.append(r)

        while len(recs) < args.frames:
            if at is not None:                                  # step off the last stop, re-arm
                table = bps if at in bps else beam_bps
                a.bp_clear(table[at]); a.cycles(1); a.clock(); table[at] = a.bp_set(at)
            a.cycles(4 * FRAME_CYCLES)
            if a.clock().get("step_completed"):
                raise RuntimeError("no stop within 4 frames")
            pc = int(a.regs()["PC"][1:], 16)
            at = pc
            if pc == PC_DLI:
                if rec is not None:
                    if "l" in rec and "za" in rec:
                        keep_record(rec)
                        idle = 0
                        n = len(recs)
                        for ad, v in pokes.get(rec["i"], []):
                            a.poke(ad, v)
                            rec.setdefault("pokes_after", []).append([f"{ad:04X}", f"{v:02X}"])
                        for every, ad, v in keep:
                            if n % every == 0:
                                a.poke(ad, v)
                                rec.setdefault("pokes_after", []).append([f"{ad:04X}", f"{v:02X}"])
                        if args.stop_poke is not None and not poked_stop:
                            zz = a.peek(0, 0x100)
                            if zz[0x15] & 0x80 and zz[0x5F] == 0 and zz[0x63]:
                                a.poke(0x16, args.stop_poke)
                                rec.setdefault("pokes_after", []).append(["0016", f"{args.stop_poke:02X}"])
                                poked_stop = True
                        if n % 200 == 0:
                            c = sum(1 for r in recs if r["l"] != "0000")
                            print(f"{n:5d} contacts={c}", flush=True)
                    else:
                        idle += 1
                        if idle > 900:
                            print("no driving frame for 900 displays: stop", flush=True)
                            break
                z = bytearray(a.peek(0, 0x100))
                rec = {"i": len(recs)}
                if args.policy == "sweep" and not z[0x3E] & 0x80:
                    targets = [z[0x43 + k] for k in (0, 1) if z[0x43 + k]]
                    if z[0x2D] and (not targets or rng.random() < 0.5) and z[0x2E] <= 1:
                        targets = [z[0x2D]]
                    if targets:
                        x = max(0x30, min(0xC8, rng.choice(targets) + rng.randint(-args.sweep_range, args.sweep_range)))
                        a.poke(0x3F, x)
                        z[0x3F] = x
                        rec["sweep"] = x
                blob(rec, "zd", bytes(z))
                blob(rec, "pd", bytes(a.peek(0x0B00, 0x500)))
                blob(rec, "s9b", bytes(a.peek(0x9B5A, 7)))
                blob(rec, "s9f", bytes(a.peek(0x9F58, 2)))
                for bid in beam_bps.values():                       # a display without driving logic leaves them armed
                    a.bp_clear(bid)
                beam_bps = {}
                if args.beam_every and len(recs) % args.beam_every == 0:
                    beam_bps = {p: a.bp_set(p) for p in (PC_HIT, PC_RD0, PC_RD1)}
                    rec["beam"] = {}
            elif pc in (PC_HIT, PC_RD0, PC_RD1):
                an = a.antic()
                if rec is not None and "beam" in rec:
                    rec["beam"][f"{pc:04X}"] = [an["beam_y"], an["beam_x"]]
            elif rec is None:
                continue
            elif pc == PC_LAT:
                rec["l"] = bytes(a.peek(0x0F, 2)).hex()
                if beam_bps:
                    for p, bid in beam_bps.items():
                        a.bp_clear(bid)
                    beam_bps = {}
                if "sweep" in rec:
                    a.poke(0x0F, 0)
                    a.poke(0x10, 0)
            elif pc == PC_LOGIC:
                blob(rec, "z0", bytes(a.peek(0, 0x100)))
            elif pc == PC_COLL:
                za = bytes(a.peek(0, 0x100))
                blob(rec, "za", za)
                if not args.full:
                    for bid in beam_bps.values():
                        a.bp_clear(bid)
                    beam_bps = {}
                    rec["l"] = za[0x0F:0x11].hex()
                    if "sweep" in rec:                              # (record za keeps the latch; the game sees 0)
                        a.poke(0x0F, 0)
                        a.poke(0x10, 0)
            elif pc == PC_CEND:
                blob(rec, "zb", bytes(a.peek(0, 0x100)))
                rec["bdb6"] = a.peek(0xBDB6, 1)[0]
                if not args.full:
                    d, fire = pilot(a.peek(0, 0x100), len(recs))
                    a.joy(0, d, fire=fire)
                    rec["in"] = f"{d}{'+F' if fire else ''}"
            elif pc == PC_TOD:
                z = bytes(a.peek(0, 0x100))
                blob(rec, "zc", z)
                d, fire = pilot(z, len(recs))
                a.joy(0, d, fire=fire)
                rec["in"] = f"{d}{'+F' if fire else ''}"
        a.joy(0, "centre", fire=False)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    doc = {"setup": args.setup, "policy": {k: getattr(args, k) for k in
                                           ("policy", "vmax", "dead", "jitter", "bands", "approach", "sweep_range", "seed")},
           "keep": args.keep, "pokes": args.pokes, "full": args.full, "stop_poke": args.stop_poke, "records": recs}
    text = json.dumps(doc, separators=(",", ":")) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(gzip.compress(text.encode("utf-8")))
    c = sum(1 for r in recs if r["l"] != "0000")
    print(f"{len(recs)} records, {c} with a latch -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
