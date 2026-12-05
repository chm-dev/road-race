#!/usr/bin/env python3
"""Stage 5 step 2: live check of the traffic model on the section 8 captures of docs/STAGE5_TRAFFIC_RE.md.

Loads `tests/data/re_traffic_*.json(.gz)` (tools/atari_re_drive.py --sample-pc AF85: zero page + a few non-ZP
bytes, sampled once per logic frame at $AF85 = `zg`) and checks tools/atari_traffic_model.py against them. Consecutive
samples N-1 -> N are input / output (section 8): what runs between them is the rest of frame N-1 ($AF85 ->
end of frame) and frame N's logic up to $AF85.

Checks (per byte, no tolerance; band tables / static pages from the load image, which matched every road trace):
  proj      odd N-1: hand odd_pass(zg[N-1]) -> $43-$49 $53-$59 $62-$68 vs zg[N] (even N: no shift/spawn there)
  slopes    odd N-1: hand slopes $7D-$96 vs zg[N] (the even pass of N runs after $AF85)
  ptr09     odd N-1: $09 after the tail's DEC vs zg[N]
  hand_emu  every N-1: hand odd_pass vs the original code (interpreter $AF85-$B1DF), whole zero page but $27
  step      every N: object_step($AC77-$AEDF) on zg[N] with the step's state bytes taken from zg[N-1] advanced
            through the interpreter ($AF85-$B1DF, + the $B55B hazard-leg $4C-$52 overwrite on odd frames;
            $5E/$6A from zg[N-1], ADD3/ADD4/BDB6 from N-1's watch) vs zg[N]
            (STEP_OUT + $09 $15 + ADD3/ADD4/BDB6). RANDOM is unknown: a frame passes if some (R, R2) reproduces
            it; hand and interpreter are searched independently (attribution: hand-only failure = hand model bug)
  roadside  even N-1: roadside_step(zg[N-1]) -> $21 $22 $2C $6B $7B $20 (+ $9F58/59 on a new object) vs N
Pairs are used only when $02 is contiguous and neither frame is a tune frame ($5D).

    python -I tools/atari_traffic_capture.py                       # all tests/data/re_traffic_*.json(.gz)
    python -I tools/atari_traffic_capture.py FILE [FILE ...] [-v]
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atari_traffic_model as tm   # noqa: E402
import road_model as rm            # noqa: E402

ROOT = rm.ROOT
EXTRA = (0xADD3, 0xADD4, 0xBDB6, 0x9F58, 0x9F59)
STEP_CMP = tm.STEP_OUT + [0x09, 0x15]
STEP_CMP_X = [0xADD3, 0xADD4, 0xBDB6]
STEP_IN = tm.STEP_RESTORE + [0x15]


def load(path: Path) -> list[dict]:
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    doc = json.loads(raw)
    watch = [int(w[1:], 16) for w in doc["watch"]]
    assert doc.get("sample_pc") == "$AF85", f"{path}: not sampled at $AF85"
    idx = {a: k for k, a in enumerate(watch)}
    assert all(a in idx for a in range(0x100)), f"{path}: watch must hold the whole zero page"
    out = []
    for f in doc["frames"]:
        v = f["v"]
        out.append({"f": f["f"], "in": f["in"], "zg": bytes(v[idx[a]] for a in range(0x100)),
                    "x": {a: v[idx[a]] for a in EXTRA if a in idx}})
    return out


def mem_of(base: bytearray, fr: dict) -> bytearray:
    m = bytearray(base)
    m[0:0x100] = fr["zg"]
    for a, v in fr["x"].items():
        m[a] = v
    return m


def after_pass(base: bytearray, fr: dict, b55b: bool = True) -> bytearray:
    """zg[N-1] advanced through the original code $AF85-$B1DF (geometry, odd projection, car x, odd DEC $09)."""
    m = mem_of(base, fr)
    cpu = tm.Cpu(m)
    cpu.run(0xAF85, {0xB1DF})
    if b55b and (fr["zg"][0x2F] & 0x80) and m[0x32]:
        # $B55B-$B562 (odd frames, shape code after the projection): on hazard legs ($32 != 0) sub_9227 sets all
        # of $4C-$52 to tab_91C5[$32] ($9F/$9F/$9D/$9D for $32 = 1-4). Found by capture B (construction): without
        # it the even-frame step input keeps the step's own sub_83EF value in $52.
        for k in range(7):
            m[0x4C + k] = m[0x91C5 + m[0x32]]
    return m


def step_input(base: bytearray, prev: dict, cur: dict, pz: bytearray) -> bytearray:
    m = mem_of(base, cur)
    for a in STEP_IN:
        m[a] = pz[a]
    m[0x5E], m[0x6A] = prev["zg"][0x5E], prev["zg"][0x6A]
    for a in STEP_CMP_X:
        if a in prev["x"]:
            m[a] = prev["x"][a]
    return m


def step_diff(m: bytearray, cur: dict) -> list[int]:
    d = [a for a in STEP_CMP if m[a] != cur["zg"][a]]
    d += [a for a in STEP_CMP_X if a in cur["x"] and m[a] != cur["x"][a]]
    return d


def search(run, nrand_probe) -> tuple | None:
    """run(r, r2) -> (diff list, number of RANDOM reads). First (r, r2) with no diff, else None."""
    for r in range(256):
        for r2 in range(4):
            d, n = run(r, r2)
            if not d:
                return (r, r2)
            if n < 2:
                break
        if n == 0:
            return None if d else (0, 0)
    return None


def check(path: Path, verbose: bool = False) -> dict:
    frs = load(path)
    base = rm.load_image()
    st: Counter = Counter()
    cov: Counter = Counter()
    bad_detail: list = []
    nmax = 0
    for i in range(1, len(frs)):
        p, c = frs[i - 1], frs[i]
        zp, zc = p["zg"], c["zg"]
        if zc[0x02] != (zp[0x02] + 1) & 0xFF:
            st["skip_noncontiguous"] += 1
            continue
        if zp[0x5D] or zc[0x5D]:
            st["skip_tune"] += 1
            continue
        podd = bool(zp[0x2F] & 0x80)
        codd = bool(zc[0x2F] & 0x80)
        if podd == codd:
            st["skip_parity"] += 1
            continue
        # ---- interpreter vs hand, whole pass of N-1
        pz = after_pass(base, p)
        mh = mem_of(base, p)
        tm.odd_pass(mh)
        st["hand_emu_n"] += 1
        pr = after_pass(base, p, b55b=False)
        dh = [a for a in range(0x100) if a != 0x27 and mh[a] != pr[a]]
        st["hand_emu_bad"] += bool(dh)
        if dh and verbose:
            print(path.name, c["f"], "hand vs emu", [(hex(a), mh[a], pr[a]) for a in dh[:8]])
        if podd:
            n = sum(1 for k in range(7) if zp[0x62 + k])
            nmax = max(nmax, n)
            cov[f"odd_frames_{n}obj"] += 1
            for name, addrs in (("proj", tm.PROJ_OUT), ("slopes", tm.SLOPES), ("ptr09", [0x09])):
                d = [a for a in addrs if mh[a] != zc[a]]
                st[f"{name}_n"] += 1
                st[f"{name}_bad"] += bool(d)
                if d:
                    bad_detail.append((name, c["f"], [(hex(a), mh[a], zc[a]) for a in d[:8]]))
                    if name == "proj":
                        for a in d:
                            st[f"proj_byte_bad_{a:02X}"] += 1
            # path coverage inside the projection, from live type bytes
            for k in range(7):
                t = zp[0x62 + k]
                if t and not t & 0x10:
                    cov["proj_bit4_clear_object_frames"] += 1
                    break
            if any((zp[0x62 + k] & 0xFE) == 0x1E for k in range(7)):
                cov["proj_police_object_frames"] += 1
        else:
            # ---- roadside (even N-1)
            st["roadside_n"] += 1
            hit = None
            for r in range(256):
                for r2 in range(0, 256, 16):
                    mr = mem_of(base, p)
                    q = [r, r2]
                    inf = tm.roadside_step(mr, lambda: q.pop(0) if q else 0)
                    d = [a for a in tm.RS_OUT if mr[a] != zc[a]]
                    if inf["new"] is not None:
                        d += [a for a in (0x9F58, 0x9F59) if a in c["x"] and mr[a] != c["x"][a]]
                    if d == [0x20] and zc[0x20] == mr[0x20] | 0x80 and (zp[0x3A] ^ zc[0x3A]) & 0xF0:
                        # $AA56-$AA7A: dist_hi $3A tens digit changed (every 10 miles, BNE L_AA72): $20 |= $80
                        # (GAS sign due). Runs in frame N before $AF85, i.e. inside this sampling window but
                        # outside the roadside step (the road traces compared at the DLI, before it)
                        st["roadside_20_set_by_AA7A"] += 1
                        d = []
                    if not d:
                        hit = inf; break
                    if len(inf["rnd"]) < 2:
                        break
                if hit or not inf["rnd"]:
                    break
            if hit is None:
                st["roadside_bad"] += 1
                bad_detail.append(("roadside", c["f"], [(hex(a), mr[a], zc[a]) for a in d[:8]]))
            elif hit["new"] is not None:
                cov[f"roadside_new_type_{hit['new']}"] += 1
        # ---- object step of frame N
        def run_hand(r, r2):
            m = step_input(base, p, c, pz)
            q = [r, r2]
            info = tm.object_step(m, lambda: q.pop(0) if q else 0)
            run_hand.info = info
            return step_diff(m, c), len(info["rnd"])

        def run_emu(r, r2):
            m = step_input(base, p, c, pz)
            q = [r, r2]
            cpu = tm.Cpu(m, rnd=lambda: q.pop(0) if q else 0)
            cpu.run(0xAC77, {0xAEE0})
            return step_diff(m, c), len(cpu.rnd_reads)

        st["step_n"] += 1
        hh = search(run_hand, 0)
        info = run_hand.info if hh is None else None
        if hh is not None:
            run_hand(*hh); info = run_hand.info
            de, _ = run_emu(*hh)                  # interpreter with the hand's RANDOM values
            st["step_emu_same_r_bad"] += bool(de)
            ev = str(info["event"])
        else:
            ee = search(run_emu, 0)
            st["step_bad"] += 1
            st["step_bad_hand_only" if ee is not None else "step_bad_both"] += 1
            d, _ = run_hand(0, 0)
            bad_detail.append(("step", c["f"], str(info["event"]), [(hex(a), zc[a] if a < 0x100 else c["x"].get(a))
                                                                     for a in d[:8]]))
            ev = str(info["event"]) + "(unmatched)"
        st[f"step_event_{ev}"] += 1
        # ---- live path coverage of the step (from live bytes, not from the matched R)
        m0 = step_input(base, p, c, pz)
        if (m0[0x15] & 0x80) and m0[0x63]:
            cov["police_hold_frames"] += 1
        if codd:
            fc = zc[0xFC]
            a8 = (fc << 1) & 0xFF
            if not fc & 0x80 and m0[0x61] < a8:              # $61 borrow with the player faster: shift down
                cov["shift_down"] += 1
                if zc[0x68] and zc[0x32] >= 3:
                    cov["hazard_table_spawn_band6"] += 1
                elif zc[0x68]:
                    cov["far_spawn"] += 1
                    if (zc[0x68] & 0xFE) == 0x1E:
                        cov["far_spawn_police_car"] += 1
                    elif not zc[0x68] & 0x10:
                        cov["far_spawn_bit4_clear"] += 1
                pa = m0[0x62] & 0xFE
                if pa == 0x1E or (m0[0x00] < 4 and pa == 0x56):
                    cov["alongside"] += 1
                    if zc[0x15] & 0x80 and not m0[0x15] & 0x80:
                        cov["alongside_stop"] += 1
            elif fc & 0x80 and m0[0x61] >= a8:                # $61 carry with the traffic faster: shift up
                cov["shift_up"] += 1
                if zc[0x62]:
                    cov["near_spawn"] += 1
                    if (zc[0x62] & 0xFE) == 0x1E:
                        cov["near_spawn_police_car"] += 1
            if (zc[0x17] & 0x80) and not (m0[0x17] & 0x80) and zc[0x16] == 0xFF:
                cov["radar_trigger"] += 1
            if zc[0x32] >= 4 and (m0[0xADD3], m0[0xADD4]) != (c["x"].get(0xADD3), c["x"].get(0xADD4)):
                cov["hazard_table_switch"] += 1
            if zc[0x32] >= 3 and zc[0x24] != m0[0x24]:
                cov[f"hazard_spawn_32={zc[0x32]}"] += 1
        if info and info["event"] == "police_release":
            cov["police_release"] += 1
    cov["max_objects_odd"] = nmax
    return {"file": path.name, "frames": len(frs), "stats": dict(st), "coverage": dict(cov), "bad": bad_detail}


def report(res: dict, verbose: bool) -> None:
    s = res["stats"]
    print(f"== {res['file']}: {res['frames']} samples; skipped: noncontiguous {s.get('skip_noncontiguous', 0)}, "
          f"tune {s.get('skip_tune', 0)}, parity {s.get('skip_parity', 0)}")
    for k in ("hand_emu", "proj", "slopes", "ptr09", "roadside", "step"):
        n = s.get(f"{k}_n", 0)
        print(f"   {k:9s} {n - s.get(f'{k}_bad', 0)}/{n} ok, {s.get(f'{k}_bad', 0)} mismatches")
    print(f"   step: hand-only failures {s.get('step_bad_hand_only', 0)}, both {s.get('step_bad_both', 0)}, "
          f"interpreter differs with the hand's RANDOM {s.get('step_emu_same_r_bad', 0)}")
    print(f"   roadside: $20 bit7 set by the mileage code $AA72 inside the window (accepted): "
          f"{s.get('roadside_20_set_by_AA7A', 0)}")
    print("   step events:", {k[11:]: v for k, v in sorted(s.items()) if k.startswith("step_event_")})
    pb = {k[-2:]: v for k, v in s.items() if k.startswith("proj_byte_bad_")}
    if pb:
        print("   projection byte mismatches:", pb)
    print("   coverage:", dict(sorted(res["coverage"].items())))
    for b in res["bad"][: (50 if verbose else 8)]:
        print("   BAD", b)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--json", type=Path, help="write the results here")
    args = ap.parse_args()
    files = args.files or sorted((ROOT / "tests" / "data").glob("re_traffic_*.json*"))
    allres = []
    for f in files:
        r = check(f, args.verbose)
        report(r, args.verbose)
        allres.append(r)
    if args.json:
        args.json.write_text(json.dumps(allres, indent=1, default=str))
    tot = sum(r["stats"].get(f"{k}_bad", 0) + (r["stats"].get("step_emu_same_r_bad", 0) if k == "step" else 0)
              for r in allres for k in ("hand_emu", "proj", "slopes", "ptr09", "roadside", "step"))
    print("TOTAL mismatches:", tot)
    return 0 if tot == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
