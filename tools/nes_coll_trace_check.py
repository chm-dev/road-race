#!/usr/bin/env python3
"""Stage 5 step 4: checks the records of tests/nes_coll_contact.mjs (Mesen, the built ROM) against the reference.

    python -I tools/nes_coll_trace_check.py build/coll_contact.json

Per logic frame: the entry inputs (the state _coll read) go through tools/nes_coll_ref.py (hit_car, hit_roadside,
coll_step); the exit outputs $0F, $10, $5F, $1F, $69, $15, $11, $BDB6 must equal them.  Between frames: the skid of
frame k+1 at entry must equal atari_collision_model.skid_tick($69 at the exit of frame k, $02 of frame k) (the $A5AD tick
runs after the collision code and reads the same $02), and $11 at the entry of frame k+1 must equal the exit value less
one (the piece A count) unless a police release wrote it (reported, not an error).
Exit code 1 on any mismatch of the decision or of the tick.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_collision_model as am  # noqa: E402
import nes_coll_ref as ref  # noqa: E402

SPECIAL = {"g_9F58": "sizem", "g_BDB6": "bdb6", "_rs_dst": "rs_dst", "_pc_wy": "wy", "_pc_r172": "r172"}


def key(name: str):
    if name in SPECIAL:
        return SPECIAL[name]
    if name == "ZP_7B":
        return 0x7B
    return int(name[2:], 16)                      # g_XX = Atari address XX


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "build/coll_contact.json")
    d = json.loads(path.read_text())
    E, X = d["names"]["entry"], d["names"]["exit"]
    T = ref.Tables()
    frames = d["frames"]
    c: Counter = Counter()
    bad = []
    prev = None
    for f in frames:
        e = {key(n): v for n, v in zip(E, f["ent"])}
        x = dict(zip(X, f["ext"]))
        g = dict(e)
        g.setdefault("sizem", 0)
        g.setdefault("bdb6", 0xC2)
        c["frames"] += 1
        c["hit_0F"] += x["_coll_0F"] != 0
        c["hit_10"] += x["_coll_10"] != 0
        c["skid_entry"] += e[0x69] != 0
        exp0F = ref.hit_car(g, T)
        exp10 = ref.hit_roadside(g, T) if e[0x69] == 0 else 0
        o = ref.coll_step(g, T)
        want = {"_coll_0F": exp0F, "_coll_10": exp10, "g_5F": o[0x5F], "g_1F": o[0x1F], "g_69": o[0x69],
                "g_15": o[0x15], "g_11": o[0x11], "g_BDB6": o["bdb6"]}
        diff = {k: (x[k], v) for k, v in want.items() if x[k] != v}
        if diff:
            c["decision_mismatch"] += 1
            if len(bad) < 12:
                bad.append({"n": f["n"], "diff_nes_vs_ref": diff, "entry": {n: v for n, v in zip(E, f["ent"])}})
        if prev is not None:
            pe, px = prev
            c["pairs"] += 1
            tick = am.skid_tick(px["g_69"], px["g_02"])
            if e[0x69] != tick:
                c["tick_mismatch"] += 1
                if len(bad) < 12:
                    bad.append({"n": f["n"], "tick": {"entry_69": e[0x69], "model": tick,
                                                     "exit_69": px["g_69"], "g_02": px["g_02"]}})
            if px["g_69"] and e[0x69] == 0:
                c["skid_ended"] += 1
            if px["g_69"] != e[0x69]:
                c["skid_changes"] += 1
            if e[0x11] != max(px["g_11"] - (1 if px["g_11"] else 0), 0) and e[0x11] != px["g_11"]:
                c["hold_other_write"] += 1
        prev = (e, x)
    ok = c["decision_mismatch"] == 0 and c["tick_mismatch"] == 0
    summary = dict(c)
    summary["result"] = "PASS" if ok else "FAIL"
    print(json.dumps(summary))
    for b in bad:
        print("BAD", json.dumps(b))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
