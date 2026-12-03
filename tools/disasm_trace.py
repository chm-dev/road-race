#!/usr/bin/env python3
"""Stage 1 step 3: recursive-descent 6502 disassembly of Road Race with code/data separation.

Input image: assets/atari/extracted/road_race_entry_0000_bfff.bin (+ .mask), i.e. memory as it
is when the game starts at $A010 ($0400-$1FFF is the relocated $2400-$3FFF). The INIT code at
$2450 only exists in the file-order image: read it with `tools/disasm6502.py 2450 2477`.

Code roots:
  * static: $A010 (entry), $8D34 (DLI, VDSLST), $BD24 (VBI, VVBLKI) and the hand labels of
    type "code" in docs/atari_labels.json;
  * dynamic: every PC the instruction profiler saw execute (tests/data/atari_coverage.json,
    from tools/atari_coverage.py).
Descent follows branches, JSR, JMP abs; it stops at RTS/RTI/BRK, JMP (ind) and undefined opcodes.

Each instruction line carries a mark:  `*` executed in a coverage run, ` ` static only.
Self-modifying sites (live operand differs from the image) get an `SMC` comment with the
values seen. Bytes that no path reaches are emitted as `.byte` rows; the ones read by an
absolute(,X/,Y) operand get a `tab_XXXX` label and an xref comment.

Output: docs/atari_disasm_<region>.txt per memory region and docs/atari_disasm_index.txt
(subroutines with callers, coverage per phase, conflicts, indirect jumps).

Usage:
    python -I tools/disasm_trace.py
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from disasm6502 import LABELS as HW_LABELS, OPS, SIZE  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
IMAGE = ROOT / "assets/atari/extracted/road_race_entry_0000_bfff.bin"
MASK = ROOT / "assets/atari/extracted/road_race_entry_0000_bfff.mask"
COVERAGE = ROOT / "tests/data/atari_coverage.json"
HAND = ROOT / "docs/atari_labels.json"
REGIONS = [(0x0400, 0x1FFF), (0x4000, 0x7FFF), (0x8000, 0x9FFF), (0xA000, 0xBFFF)]
STATIC_ROOTS = [0xA010, 0x8D34, 0xBD24]

BRANCHES = {"BPL", "BMI", "BVC", "BVS", "BCC", "BCS", "BNE", "BEQ"}
ENDS = {"RTS", "RTI", "BRK"}

# The game owns zero page, so OS zero-page names are wrong there; keep page 2/3 + hardware names.
HW = {k: v for k, v in HW_LABELS.items() if k >= 0x100}


def load_hand() -> dict:
    if not HAND.exists():
        return {"code": {}, "data": {}, "zp": {}, "comments": {}}
    d = json.loads(HAND.read_text(encoding="utf-8"))
    out = {}
    for sect in ("code", "data", "zp", "comments"):
        out[sect] = {int(k, 16): v for k, v in d.get(sect, {}).items() if not k.startswith("_")}
    return out


def main() -> int:
    mem = IMAGE.read_bytes() + b"\x00" * 4
    mask = MASK.read_bytes()
    hand = load_hand()
    cov = json.loads(COVERAGE.read_text()) if COVERAGE.exists() else {"runs": {}, "all_pcs": []}
    executed = {int(p, 16) for p in cov.get("all_pcs", [])}
    phase_of: dict[int, list[str]] = defaultdict(list)
    smc: dict[int, set[str]] = defaultdict(set)
    for rname, r in cov["runs"].items():
        for pname, p in r["phases"].items():
            for pc in p["pcs"]:
                phase_of[int(pc, 16)].append(f"{rname}/{pname}")
            for m in p["smc"]:
                smc[int(m["pc"][1:], 16)].add(m["live"])
    # Loader code that ran at boot from RAM later overwritten (title INIT $0600, stack $01FE):
    # not game code, so not a root. ($2450 INIT is outside every region anyway.)
    loader = {pc for pc in executed if pc < 0x2000 and phase_of[pc] == ["drive/boot"]}
    executed -= loader

    def in_game(a: int) -> bool:
        return any(lo <= a <= hi for lo, hi in REGIONS) and mask[a]

    # ---------------------------------------------------------------- descent
    insn: dict[int, int] = {}            # start -> size
    owner: dict[int, int] = {}           # byte -> instruction start
    conflicts: list[tuple[int, int]] = []
    callers: dict[int, set[int]] = defaultdict(set)
    jumps_in: dict[int, set[int]] = defaultdict(set)
    indirect: list[int] = []
    data_refs: dict[int, set[int]] = defaultdict(set)
    bad_roots: list[int] = []

    roots = list(STATIC_ROOTS) + sorted(hand["code"]) + sorted(executed)
    work = [r for r in roots if in_game(r)]
    bad_roots = [r for r in roots if not in_game(r) and r < 0xC000 and not 0x2450 <= r <= 0x2477]
    seen: set[int] = set()
    while work:
        pc = work.pop()
        while pc not in seen and in_game(pc):
            seen.add(pc)
            op = mem[pc]
            if op not in OPS:
                break
            m, mode = OPS[op]
            n = SIZE[mode]
            clash = [b for b in range(pc, pc + n) if b in owner and owner[b] != pc]
            if clash:
                conflicts.append((pc, owner[clash[0]]))
            insn[pc] = n
            for b in range(pc, pc + n):
                owner.setdefault(b, pc)
            lo = mem[pc + 1]
            w = lo | mem[pc + 2] << 8
            if mode == "rel":
                t = (pc + 2 + (lo - 256 if lo & 0x80 else lo)) & 0xFFFF
                jumps_in[t].add(pc)
                work.append(t)
            elif m == "JSR":
                callers[w].add(pc)
                work.append(w)
            elif m == "JMP" and mode == "abs":
                jumps_in[w].add(pc)
                work.append(w)
                break
            elif m == "JMP":
                indirect.append(pc)
                break
            elif mode in ("abs", "abx", "aby") and in_game(w):
                data_refs[w].add(pc)
            if m in ENDS:
                break
            pc += n

    code_bytes = set(owner)

    # Static SMC scan: stores / read-modify-writes whose absolute target is a code byte.
    WRITES = {"STA", "STX", "STY", "INC", "DEC", "ASL", "LSR", "ROL", "ROR"}
    smc_static: dict[int, list[int]] = defaultdict(list)     # target insn -> writers
    smc_indexed: list[tuple[int, int]] = []                  # (writer, base) for abs,X / abs,Y stores into code
    for pc in sorted(insn):
        m, mode = OPS[mem[pc]]
        if m in WRITES and mode in ("abs", "abx", "aby"):
            w = mem[pc + 1] | mem[pc + 2] << 8
            if w in code_bytes:
                if mode == "abs":
                    smc_static[owner[w]].append(pc)
                else:
                    smc_indexed.append((pc, w))

    # ---------------------------------------------------------------- names
    def name_of(a: int) -> str | None:
        if a in hand["code"]:
            return hand["code"][a][0] if isinstance(hand["code"][a], list) else hand["code"][a]
        if a in hand["data"]:
            return hand["data"][a][0] if isinstance(hand["data"][a], list) else hand["data"][a]
        if a in callers:
            return f"sub_{a:04X}"
        if a in jumps_in and a in insn:
            return f"L_{a:04X}"
        if a in data_refs and a not in code_bytes:
            return f"tab_{a:04X}"
        return None

    def zp_name(a: int) -> str:
        if a in hand["zp"]:
            v = hand["zp"][a]
            return v[0] if isinstance(v, list) else v
        return f"${a:02X}"

    def opnd(a: int, zp: bool) -> str:
        if zp:
            return zp_name(a)
        if a in HW:
            return HW[a]
        nm = name_of(a)
        if nm:
            return nm
        # inside a named table: tab+off
        if in_game(a) and a not in code_bytes:
            for back in range(1, 64):
                nb = name_of(a - back)
                if nb and (a - back) not in code_bytes:
                    return f"{nb}+{back}"
        return f"${a:04X}"

    def fmt(pc: int) -> str:
        m, mode = OPS[mem[pc]]
        n = SIZE[mode]
        lo = mem[pc + 1]
        w = lo | mem[pc + 2] << 8
        arg = {
            "imp": "", "acc": "A", "imm": f"#${lo:02X}",
            "zp": opnd(lo, True), "zpx": opnd(lo, True) + ",X", "zpy": opnd(lo, True) + ",Y",
            "izx": f"({opnd(lo, True)},X)", "izy": f"({opnd(lo, True)}),Y",
            "abs": opnd(w, False), "abx": opnd(w, False) + ",X", "aby": opnd(w, False) + ",Y",
            "ind": f"({opnd(w, False)})",
        }.get(mode)
        if mode == "rel":
            t = (pc + 2 + (lo - 256 if lo & 0x80 else lo)) & 0xFFFF
            arg = name_of(t) or f"${t:04X}"
        hexb = " ".join(f"{x:02X}" for x in mem[pc:pc + n])
        mark = "*" if pc in executed else " "
        line = f"{mark} {pc:04X}  {hexb:<9} {m} {arg}".rstrip()
        notes = []
        if pc in smc:
            notes.append("SMC live " + "/".join(sorted(smc[pc])))
        if pc in smc_static:
            notes.append("SMC written by " + ",".join(f"${x:04X}" for x in smc_static[pc]))
        if m in WRITES and mode == "abs" and w in code_bytes:
            notes.append(f"SMC: patches insn ${owner[w]:04X}")
        if pc in hand["comments"]:
            notes.append(hand["comments"][pc])
        if notes:
            line = f"{line:<44} ; " + "; ".join(notes)
        return line

    def label_lines(a: int) -> list[str]:
        out = []
        nm = name_of(a)
        if a in callers:
            cs = ", ".join(f"${c:04X}" for c in sorted(callers[a])[:8])
            more = f" +{len(callers[a]) - 8}" if len(callers[a]) > 8 else ""
            out.append("")
            out.append(f"; ---- {nm}   (called from {cs}{more})")
            hc = hand["code"].get(a)
            if isinstance(hc, list) and len(hc) > 1:
                out.append(f"; {hc[1]}")
        elif a in hand["code"]:
            hc = hand["code"][a]
            out.append("")
            out.append(f"; ==== {nm}")
            if isinstance(hc, list) and len(hc) > 1:
                out.append(f"; {hc[1]}")
        if nm:
            out.append(f"{nm}:")
        return out

    # ---------------------------------------------------------------- emit
    docs = ROOT / "docs"
    stats = []
    for lo, hi in REGIONS:
        lines = [f"; Road Race (Atari 8-bit) disassembly ${lo:04X}-${hi:04X}, generated by tools/disasm_trace.py",
                 "; from road_race_entry_0000_bfff.bin. Do not edit: hand names go in docs/atari_labels.json.",
                 "; Mark: '*' = executed in tests/data/atari_coverage.json, ' ' = reached statically only.",
                 ""]
        a = lo
        ncode = ndata = 0
        while a <= hi:
            if not mask[a]:
                s = a
                while a <= hi and not mask[a]:
                    a += 1
                lines.append(f"; ${s:04X}-${a - 1:04X} not loaded")
                continue
            if a in insn:
                lines += label_lines(a)
                lines.append(fmt(a))
                ncode += insn[a]
                a += insn[a]
                continue
            if a in code_bytes:          # inside an overlapping instruction
                lines.append(f"  {a:04X}  {mem[a]:02X}        ; (byte of overlapping insn at ${owner[a]:04X})")
                a += 1
                continue
            # data run up to the next label / code / 16 bytes
            nm = name_of(a)
            if nm:
                refs = ", ".join(f"${r:04X}" for r in sorted(data_refs.get(a, ()))[:6])
                lines.append("")
                lines.append(f"{nm}:" + (f"   ; read by {refs}" if refs else ""))
            s = a
            a += 1
            while a <= hi and mask[a] and a not in code_bytes and a - s < 16 and not name_of(a):
                a += 1
            ndata += a - s
            lines.append(f"  {s:04X}  .byte " + ",".join(f"${x:02X}" for x in mem[s:a]))
        path = docs / f"atari_disasm_{lo:04x}_{hi:04x}.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        stats.append((lo, hi, ncode, ndata, path.name))

    # ---------------------------------------------------------------- index
    idx = ["; Road Race disassembly index (tools/disasm_trace.py)", ""]
    idx.append("## Regions (code bytes / data bytes)")
    for lo, hi, nc, nd, nm in stats:
        idx.append(f"${lo:04X}-${hi:04X}  code {nc:6d}  data {nd:6d}  {nm}")
    idx.append("")
    idx.append(f"## Executed PCs not inside a loaded game region: " +
               ", ".join(f"${r:04X}" for r in sorted(set(bad_roots))))
    idx.append("")
    idx.append("## Indirect jumps (JMP (ind))")
    idx += [f"${pc:04X}  {fmt(pc)[2:]}" for pc in sorted(set(indirect))]
    idx.append("")
    idx.append("## Overlapping decodes (instruction start inside another instruction)")
    idx += [f"${a:04X} overlaps ${b:04X}" for a, b in sorted(set(conflicts))] or ["none"]
    idx.append("")
    idx.append("## Self-modifying sites, observed live (live bytes seen at phase end)")
    idx += [f"${pc:04X}  {'/'.join(sorted(v))}" for pc, v in sorted(smc.items()) if in_game(pc)]
    idx.append("")
    idx.append("## Self-modifying sites, static (absolute writes into code: target insn <- writers)")
    idx += [f"${t:04X}  {fmt(t)[8:].strip():<34} <- " + ", ".join(f"${x:04X}" for x in ws)
            for t, ws in sorted(smc_static.items())]
    idx.append("")
    idx.append("## Indexed stores whose base lies in code (check by hand)")
    idx += [f"${pc:04X}  base ${b:04X}" for pc, b in smc_indexed] or ["none"]
    allsmc = {pc for pc in smc if in_game(pc)} | set(smc_static)
    idx.append("")
    idx.append(f"## SMC total: {len(allsmc)} instructions (live {len([p for p in smc if in_game(p)])}, "
               f"static {len(smc_static)}, both {len(set(smc_static) & set(smc))})")
    idx.append("")
    idx.append("## Hardware / OS-vector accesses (register: instruction addresses; * = executed)")
    hw_use: dict[int, list[str]] = defaultdict(list)
    for pc in sorted(insn):
        m, mode = OPS[mem[pc]]
        if mode in ("abs", "abx", "aby"):
            w = mem[pc + 1] | mem[pc + 2] << 8
            if w in HW:
                hw_use[w].append(f"{'*' if pc in executed else ''}{m}@{pc:04X}")
    for w in sorted(hw_use):
        idx.append(f"{HW[w]:<16} " + " ".join(hw_use[w]))
    idx.append("")
    idx.append("## Subroutines: name, callers, executed in phases")
    allphases = [f"{r}/{p}" for r, R in cov["runs"].items() for p in R["phases"]]
    for a in sorted(callers):
        if not in_game(a):
            idx.append(f"{opnd(a, False):<24} (outside the image) <- {len(callers[a])} callers")
            continue
        ph = phase_of.get(a, [])
        pht = "all phases" if ph and len(ph) == len(allphases) else (", ".join(ph) if ph else "never executed")
        idx.append(f"{name_of(a):<24} <- {len(callers[a]):3d} callers   [{pht}]")
    (docs / "atari_disasm_index.txt").write_text("\n".join(idx) + "\n", encoding="utf-8")
    for s in stats:
        print(f"${s[0]:04X}-${s[1]:04X}: code {s[2]}, data {s[3]} -> {s[4]}")
    print(f"insns {len(insn)}, executed {len(executed & set(insn))}/{len(executed)}, "
          f"subs {len(callers)}, indirect {len(set(indirect))}, conflicts {len(set(conflicts))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
