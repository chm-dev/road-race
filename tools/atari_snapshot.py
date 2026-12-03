#!/usr/bin/env python3
"""Deterministic Road Race snapshots: boot, scripted input timeline, named snapshots (Stage 1).

Each snapshot writes, under --outdir (git-ignored shots/ by default):
    <name>.png         screenshot
    <name>_ram.bin     $0000-$BFFF RAM (debug-safe reads)
and adds a record (frame, PC, vectors, decoded display list, chip state) to
<outdir>/snapshots.json and, with --summary, a copy to tests/data/.

Timeline tokens (comma separated, executed in order; N = frames):
    wait:N              run N frames
    start:N select:N option:N   hold a console key N frames, then release
    fire:N              hold fire (stick centred) N frames, then release
    joy:DIR:N           hold stick DIR (up/down/left/right/upleft/...) N frames, then centre
    joyfire:DIR:N       same with fire held
    hold:DIR[:fire]     set the stick and leave it (until the next joy token)
    key:NAME            press a key (cooked, a.key; ignored by the game: IRQEN=0)
    rawkey:NAME:N       hold a matrix key N frames (a.key_raw), e.g. rawkey:N:5
    poke:ADDR:VAL       write one RAM byte (hex), e.g. poke:23:1 (RE shortcut: say "reached by poke")
    shot:NAME           take a snapshot

Usage:
    python tools/atari_snapshot.py --scenario survey
    python tools/atari_snapshot.py --timeline "wait:400,shot:attract,start:5,wait:420,shot:map"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atari_profile import DEFAULT_XEX, ROOT, run_frames, start_server  # noqa: E402
from altirra_bridge import AltirraBridge  # noqa: E402

# Boot timings follow tools/atari_profile.py (boot+400 = attract, START 5+420 = map,
# fire 5+240 = driving at the leg start).
SCENARIOS = {
    "survey": ",".join([
        "wait:120,shot:boot_120",
        "wait:280,shot:attract_400",
        "wait:600,shot:attract_1000",
        "wait:1000,shot:attract_2000",
        "start:5,wait:420,shot:map",
        "fire:5,wait:240,shot:drive_start",
        # shift up at t=30/90/150 like atari_profile.drive_input (gear 0 held too long blows the engine)
        "joyfire:centre:30,joy:up:3,joyfire:centre:57,joy:up:3,joyfire:centre:57,joy:up:3",
        "joyfire:centre:120,shot:drive_gear3",
        "joyfire:centre:600,shot:drive_cruise_600",
        "joyfire:left:90,shot:drive_steer_left",
        "joyfire:right:180,shot:drive_steer_right",
        "joyfire:centre:1200,shot:drive_cruise_1800",
        "joy:down:60,shot:drive_stick_down",
        "wait:600,shot:drive_coast_600",
    ]),
    "blown": ",".join([
        "wait:400,start:5,wait:420,fire:5,wait:240",
        "joyfire:centre:150,shot:rev_150",
        "joyfire:centre:150,shot:engine_blown",
        "wait:300,shot:blown_300",
        "fire:5,wait:120,shot:blown_fire",
        "wait:1200,shot:blown_1500",
    ]),
    "consol": ",".join([
        "wait:400,shot:attract",
        "select:5,wait:120,shot:select_1",
        "select:5,wait:120,shot:select_2",
        "select:5,wait:120,shot:select_3",
        "option:5,wait:120,shot:option_1",
        "option:5,wait:120,shot:option_2",
        "start:5,wait:420,shot:map_after_consol",
    ]),
}

ANTIC_MODES = {2: "text40", 3: "text40d", 4: "text40mc", 5: "text40mc_tall", 6: "text20", 7: "text20_tall",
               8: "map4c40", 9: "map2c80", 10: "map4c80", 11: "map2c160", 12: "map2c160s",
               13: "map4c160", 14: "map4c160s(E)", 15: "map2c320"}


def decode_dl(a: AltirraBridge, addr: int, limit: int = 512) -> dict:
    """Decode a display list into runs of identical instructions with scanline counts."""
    dl = bytes(a.peek(addr, limit))
    items, line, i = [], 0, 0
    while i < len(dl):
        b = dl[i]
        mode = b & 0x0F
        dli = bool(b & 0x80)
        if mode == 0:
            n = ((b >> 4) & 7) + 1
            items.append({"at": f"${addr + i:04X}", "line": line, "kind": "blank", "lines": n, "dli": dli})
            line += n
            i += 1
            continue
        if mode == 1:
            tgt = dl[i + 1] | dl[i + 2] << 8 if i + 2 < len(dl) else 0
            items.append({"at": f"${addr + i:04X}", "line": line, "kind": "JVB" if b & 0x40 else "JMP",
                          "target": f"${tgt:04X}", "dli": dli})
            if b & 0x40:
                break
            i += 3
            continue
        lines = {2: 8, 3: 10, 4: 8, 5: 16, 6: 8, 7: 16, 8: 8, 9: 4, 10: 4, 11: 2, 12: 1, 13: 2, 14: 1, 15: 1}[mode]
        rec = {"at": f"${addr + i:04X}", "line": line, "kind": ANTIC_MODES[mode], "mode": mode, "lines": lines,
               "dli": dli, "hscrol": bool(b & 0x10), "vscrol": bool(b & 0x20)}
        if b & 0x40:
            rec["lms"] = f"${dl[i + 1] | dl[i + 2] << 8:04X}"
            i += 3
        else:
            i += 1
        items.append(rec)
        line += lines
    # Compress runs of identical non-LMS lines.
    runs: list[dict] = []
    for it in items:
        key = {k: v for k, v in it.items() if k not in ("at", "line")}
        if runs and "lms" not in it and runs[-1]["key"] == key:
            runs[-1]["count"] += 1
            continue
        runs.append({"key": key, "first": it["at"], "line": it["line"], "count": 1})
    out = []
    for r in runs:
        d = dict(r["key"])
        d.update({"first": r["first"], "line": r["line"], "count": r["count"]})
        out.append(d)
    return {"addr": f"${addr:04X}", "scanlines": line, "lms_count": sum("lms" in it for it in items), "runs": out}


def snapshot(a: AltirraBridge, name: str, frame: int, outdir: Path) -> dict:
    a.screenshot(path=str(outdir / f"{name}.png"))
    ram = bytes(a.memdump(0, 0xC000))
    (outdir / f"{name}_ram.bin").write_bytes(ram)
    antic = a.antic()
    dl_addr = None
    for k in ("dlist", "DLIST", "dl", "dlistAddr"):
        if k in antic:
            v = antic[k]
            dl_addr = int(str(v).lstrip("$"), 16) if isinstance(v, str) else int(v)
            break
    if dl_addr is None:
        dl_addr = ram[0x230] | ram[0x231] << 8
    w = lambda p: f"${ram[p] | ram[p + 1] << 8:04X}"  # noqa: E731
    rec = {
        "name": name, "frame": frame, "regs": a.regs(),
        "vectors": {"VDSLST": w(0x200), "VVBLKI": w(0x222), "VVBLKD": w(0x224), "SDLSTL": w(0x230)},
        "zp_00_ff": ram[0:0x100].hex(),
        "antic": antic, "gtia": a.gtia(), "pokey": a.pokey(),
        "display_list": decode_dl(a, dl_addr),
    }
    print(f"shot {name:<22} frame {frame:5d}  DL {rec['display_list']['addr']} "
          f"({rec['display_list']['scanlines']} lines, {rec['display_list']['lms_count']} LMS)  "
          f"VDSLST {rec['vectors']['VDSLST']}")
    return rec


def run_timeline(a: AltirraBridge, timeline: str, outdir: Path) -> list[dict]:
    frame, shots = 0, []
    for tok in [t.strip() for t in timeline.split(",") if t.strip()]:
        p = tok.split(":")
        op = p[0]
        if op == "wait":
            n = int(p[1]); run_frames(a, n); frame += n
        elif op in ("start", "select", "option"):
            n = int(p[1])
            a.consol(**{op: True}); run_frames(a, n)
            a.consol(**{op: False}); frame += n
        elif op == "fire":
            n = int(p[1])
            a.joy(0, "centre", fire=True); run_frames(a, n)
            a.joy(0, "centre", fire=False); frame += n
        elif op in ("joy", "joyfire"):
            d, n = p[1], int(p[2])
            a.joy(0, d, fire=(op == "joyfire")); run_frames(a, n)
            a.joy(0, "centre", fire=False); frame += n
        elif op == "hold":
            a.joy(0, p[1], fire=len(p) > 2 and p[2] == "fire")
        elif op == "key":
            a.key(p[1])
        elif op == "rawkey":            # rawkey:NAME:N - matrix key held N frames (game polls KBCODE)
            n = int(p[2])
            a.key_raw(p[1], down=True); run_frames(a, n)
            a.key_raw(p[1], down=False); frame += n
        elif op == "poke":              # poke:ADDR:VAL (hex) - RE shortcut; mark results "reached by poke"
            a.poke(int(p[1], 16), int(p[2], 16))
        elif op == "shot":
            shots.append(snapshot(a, p[1], frame, outdir))
        else:
            raise SystemExit(f"unknown timeline token {tok!r}")
    return shots


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--scenario", choices=sorted(SCENARIOS))
    g.add_argument("--timeline")
    ap.add_argument("--xex", type=Path, default=DEFAULT_XEX)
    ap.add_argument("--outdir", type=Path)
    ap.add_argument("--port", type=int, default=6602)
    ap.add_argument("--summary", type=Path, help="also write the JSON (without zp dumps) here, e.g. tests/data/x.json")
    args = ap.parse_args()

    name = args.scenario or "custom"
    outdir = args.outdir or ROOT / "shots" / "atari" / name
    outdir.mkdir(parents=True, exist_ok=True)
    timeline = SCENARIOS[args.scenario] if args.scenario else args.timeline

    proc, token = start_server(args.port, ROOT / "build" / f"altirra_snapshot_{args.port}")
    try:
        a = AltirraBridge.from_token_file(token)
        a.config("video", "ntsc")
        a.boot(str(args.xex))
        shots = run_timeline(a, timeline, outdir)
        a.quit()
    finally:
        if proc.poll() is None:
            proc.kill()

    doc = {"xex": args.xex.name, "timeline": timeline, "shots": shots}
    (outdir / "snapshots.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    if args.summary:
        slim = {**doc, "shots": [{k: v for k, v in s.items() if k not in ("zp_00_ff", "antic", "gtia", "pokey")}
                                 for s in shots]}
        args.summary.write_text(json.dumps(slim, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(shots)} snapshots to {outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
