#!/usr/bin/env python3
"""Stage 5 step 3: per-frame PMG (sprite) capture in real play (NTSC) for tools/atari_sprite_model.py.

Boots its own AltirraBridgeServer (one trace at a time), runs a --setup timeline (tokens of
tools/atari_snapshot.py, incl. poke:), then drives with the autopilot of tools/atari_re_drive.py
(--vmax/--weave/--avoid, same rules) and stops every logic frame at:

    $B55B  odd frames: shape copy entry          -> zero page                      ("zi", model input)
    $B5EF  shape copy done (both parities)        -> zero page, PMG $0B00-$0FFF, $9B5A-$9B60, $9F58/59
                                                     ("zo", "po", "s9b", "s9f"; all logic PMG writes are done)
    $8D34  DLI entry (the display of that logic)   -> zero page, PMG $0B00-$0FFF, GTIA state ("zd", "pd", "g0")
    $8EB3  DLI release                             -> every DLI-kernel register write of that display from the
                                                     CPU history (beam line, machine cycle, value, pc) ("wr";
                                                     every --wr-every records + shot records: the slow part)

One record per logic frame (logic N + the DLI that shows it). Hex blobs, "=" when equal to the previous
record's blob (pd: "=" when equal to this record's po). --shots N: every N records the full RAM at $8EB3 +
the palette, and the screenshot of that display (taken at the next $8D34) -> --shotdir, for the render check.
--pokes "REC:ADDR:VAL;..." pokes at record REC (before the next logic frame), e.g. a tod change for night.

    python -I tools/atari_sprite_capture.py --port 6702 --setup "wait:400,start:5,wait:420,fire:5,wait:240" \
        --frames 1500 --vmax 0x58 --shots 100 --out tests/data/re_sprites_police.json.gz
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, FRAME_CYCLES, ROOT, start_server  # noqa: E402
from atari_road_trace import HW, kernel_writes, REG_CODES  # noqa: E402
from atari_snapshot import run_timeline  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

PC_IN, PC_OUT, PC_DLI, PC_REL = 0xB55B, 0xB5EF, 0x8D34, 0x8EB3
SHIFT_AT = {0: 0x0E, 1: 0x1E, 2: 0x3E}


def autopilot(zp: bytes, frame: int, st: dict, args) -> tuple[str, bool]:
    """tools/atari_re_drive.py --policy auto, unchanged rules."""
    speed, gear = zp[0x5F], zp[0x1F]
    if args.brake_at and frame >= args.brake_at:
        return "down", False
    if st["shift"]:
        st["shift"] -= 1
        return "up", False
    if gear < 3 and speed >= SHIFT_AT[gear] and zp[0x1B] == 0:
        st["shift"] = 2
        return "up", False
    target = zp[0x26]
    if args.weave:
        target += args.weave if (frame // args.weave_period) % 2 == 0 else -args.weave
    if args.avoid:
        for k in range(args.avoid_bands):
            ox = zp[0x43 + k]
            if zp[0x62 + k] and ox and abs(ox - target) < args.avoid:
                target = ox + args.avoid if target >= ox else ox - args.avoid
    dx = zp[0x3F] - target
    d = "centre" if abs(dx) <= args.dead else ("left" if dx > 0 else "right")
    return d, speed < args.vmax or zp[0x1B] != 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=6702)
    ap.add_argument("--setup", default="wait:400,start:5,wait:420,fire:5,wait:240")
    ap.add_argument("--frames", type=int, default=1500, help="logic frames (records) to capture")
    ap.add_argument("--vmax", type=lambda s: int(s, 0), default=0x40)
    ap.add_argument("--dead", type=int, default=3)
    ap.add_argument("--weave", type=int, default=0)
    ap.add_argument("--weave-period", type=int, default=120)
    ap.add_argument("--avoid", type=int, default=0)
    ap.add_argument("--avoid-bands", type=int, default=3)
    ap.add_argument("--brake-at", type=int, default=0)
    ap.add_argument("--pokes", default="", help="REC:ADDR:VAL;... (hex ADDR/VAL) poked after record REC")
    ap.add_argument("--shots", type=int, default=0)
    ap.add_argument("--shotdir", type=Path, default=ROOT / "build" / "scratch" / "sprite_shots")
    ap.add_argument("--tag", default="s")
    ap.add_argument("--wr-every", type=int, default=10,
                    help="record the DLI kernel writes (CPU history, the slow part) every N records (+ shot records)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    pokes: dict[int, list] = {}
    for tok in [t for t in args.pokes.split(";") if t]:
        r, ad, v = tok.split(":")
        pokes.setdefault(int(r), []).append((int(ad, 16), int(v, 16)))

    proc, token = start_server(args.port, ROOT / "build" / f"altirra_sprite_{args.port}")
    recs: list[dict] = []
    prev: dict = {}
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.config("history", "true")
        a.boot(str(DEFAULT_XEX))
        run_timeline(a, args.setup, ROOT / "build" / "scratch")
        bps = {pc: a.bp_set(pc) for pc in (PC_IN, PC_OUT, PC_DLI, PC_REL)}
        at = None
        pending: dict = {}
        shot_due = None
        st = {"shift": 0}
        idle = 0
        palette = None
        while len(recs) < args.frames:
            if at is not None:                      # step off the last stop, re-arm
                a.bp_clear(bps[at]); a.cycles(1); a.clock(); bps[at] = a.bp_set(at)
            a.cycles(4 * FRAME_CYCLES)
            if a.clock().get("step_completed"):
                raise RuntimeError("no stop within 4 frames")
            pc = int(a.regs()["PC"][1:], 16)
            at = pc
            if pc == PC_IN:
                pending["zi"] = a.peek(0, 0x100)
            elif pc == PC_OUT:
                zo = a.peek(0, 0x100)
                pending.update({"zo": zo, "po": a.peek(0x0B00, 0x500), "s9b": a.peek(0x9B5A, 7),
                                "s9f": a.peek(0x9F58, 2)})
                d, fire = autopilot(zo, len(recs), st, args)      # input for the next logic frame
                a.joy(0, d, fire=fire)
                pending["in"] = f"{d}{'+F' if fire else ''}"
            elif pc == PC_DLI:
                if shot_due:
                    (args.shotdir / f"{shot_due}.png").write_bytes(a.screenshot())
                    shot_due = None
                if "zo" in pending:
                    g = a.gtia()
                    pending.update({"zd": a.peek(0, 0x100), "pd": a.peek(0x0B00, 0x500),
                                    "g0": {k: v for k, v in g.items() if k in HW.values()},
                                    "dli_y": a.antic()["beam_y"]})
            elif pc == PC_REL:
                if "zd" not in pending:
                    idle += 1
                    if idle > 900:
                        print("no driving frame for 900 displays: stop", flush=True)
                        break
                    pending = {}
                    continue
                idle = 0
                due = args.shots and len(recs) % args.shots == 0
                if due or len(recs) % args.wr_every == 0:
                    an = a.antic()
                    wr = kernel_writes(a.history(1500), an["beam_y"], an["beam_x"])
                else:
                    wr = None
                rec = {"i": len(recs), "in": pending["in"]}
                for k in ("zi", "zo", "zd", "po", "s9b", "s9f"):
                    if k not in pending:
                        continue
                    v = pending[k].hex()
                    rec[k] = "=" if prev.get(k) == v else v
                    prev[k] = v
                rec["pd"] = "=" if pending["pd"] == pending["po"] else pending["pd"].hex()
                g0 = bytes([0] + [int(str(pending["g0"].get(r, "$00")).lstrip("$"), 16) for r in REG_CODES[1:]]).hex()
                rec["g0"] = "=" if prev.get("g0") == g0 else g0
                prev["g0"] = g0
                if wr is not None:
                    rec["wr"] = "".join(f"{REG_CODES.index(r):02x}{ln:02x}{x:02x}{v:02x}{pcw:04x}"
                                        for r, ln, x, v, pcw in wr if r in REG_CODES)
                if pending["dli_y"] != 69:
                    rec["dli_y"] = pending["dli_y"]
                if due:
                    args.shotdir.mkdir(parents=True, exist_ok=True)
                    tag = f"{args.tag}_{len(recs):05d}"
                    shot_due = tag
                    if palette is None:
                        palette = bytes(a.palette())
                    (args.shotdir / f"{tag}_palette.bin").write_bytes(palette)
                    (args.shotdir / f"{tag}_ram.bin").write_bytes(a.memdump(0, 0xC000))
                    (args.shotdir / f"{tag}_gtia.json").write_text(json.dumps({"g0": pending["g0"], "w": wr}))
                    rec["shot"] = tag
                recs.append(rec)
                for ad, v in pokes.get(rec["i"], []):
                    a.poke(ad, v)
                if pokes.get(rec["i"]):
                    rec["pokes_after"] = [[f"{x:04X}", f"{y:02X}"] for x, y in pokes[rec["i"]]]
                if len(recs) % 100 == 0:
                    z = pending["zo"]
                    n = sum(1 for k in range(7) if z[0x62 + k])
                    print(f"{len(recs):5d} speed={z[0x5F]:02X} objs={n} types="
                          + " ".join(f"{z[0x62 + k]:02X}" for k in range(7)) + f" attr="
                          + " ".join(f"{z[0x4C + k]:02X}" for k in range(7)) + f" sky={z[0]:02X} $30={z[0x30]:02X}"
                          f" $32={z[0x32]:02X} rs={z[0x21]}", flush=True)
                pending = {}
        a.joy(0, "centre", fire=False)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()
    doc = {"setup": args.setup, "auto": {"vmax": args.vmax, "weave": args.weave, "weave_period": args.weave_period,
                                         "avoid": args.avoid, "avoid_bands": args.avoid_bands},
           "pokes": args.pokes, "reg_codes": list(REG_CODES), "records": recs}
    text = json.dumps(doc, separators=(",", ":")) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.suffix == ".gz":
        args.out.write_bytes(gzip.compress(text.encode("utf-8")))
    else:
        args.out.write_text(text, encoding="utf-8")
    print(f"{len(recs)} records -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
