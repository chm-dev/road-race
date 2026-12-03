#!/usr/bin/env python3
"""Parse the Road Race Atari XEX and dump its load segments, load events and memory image.

Adapted from River Raid's tools/dump_xex.py (which assumed one $9FF0-$BFFF cart).
Road Race (1985) has five segments:

    $0600-$0695   loader code, then INITAD -> $0600 (runs BEFORE the main block loads)
    $02E2-$02E3   INITAD
    $4000-$BFFF   main block
    $2450-$4000   second block; its last byte overlaps the main block's first byte
    $02E2-$02E3   INITAD -> $2450

The DOS loader applies segments in file order and calls INITAD after each segment that
wrote it, so the later segment wins on overlap *unless* the first INIT changes how the
load works. The file-order image is the hypothesis; tools/check_load.py checks it live.

Usage:
    python -I tools/dump_xex.py [--xex PATH] [--out-dir assets/atari/extracted]

Outputs (stem road_race):
    road_race_seg<N>_<start>_<end>.bin  each segment's payload
    road_race_mem_0000_bfff.bin         48 KB image, segments applied in file order
    road_race_mem_0000_bfff.mask        1 = byte written by some segment, 0 = not loaded
    road_race_entry_0000_bfff.bin/.mask image at the game entry JMP $A010 (after INIT $2450's
                                        $2400-$3FFF -> $0400-$1FFF copy)
    road_race_segments.json             segments, load events, overlaps, coverage, digests
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

XEX_MAGIC = 0xFFFF
EXPECTED_SHA256 = "be5dccdb4b55d6943f2c8ff90f73f0897892c924c82743b97601b3c017c3b6ed"
RUNAD = 0x02E0
INITAD = 0x02E2
MEM_SIZE = 0xC000           # $0000-$BFFF: RAM below the OS ROM (BASIC off)
STEM = "road_race"
RELOC_SRC, RELOC_DST, RELOC_LEN = 0x2400, 0x0400, 0x1C00   # INIT $2450 copy loop (pages $24-$3F)
GAME_ENTRY = 0xA010


def read_segments(data: bytes) -> list[dict]:
    """Split an XEX image into its load segments (0xFFFF, start, end, payload...)."""
    segments: list[dict] = []
    size = len(data)
    if size < 2 or int.from_bytes(data[0:2], "little") != XEX_MAGIC:
        raise ValueError("not an Atari XEX: missing 0xFFFF magic")
    pos = 2
    while pos < size:
        while pos + 1 < size and int.from_bytes(data[pos : pos + 2], "little") == XEX_MAGIC:
            pos += 2
        if pos >= size:
            break
        if pos + 4 > size:
            raise ValueError(f"truncated segment header at file offset 0x{pos:04X}")
        start = int.from_bytes(data[pos : pos + 2], "little")
        end = int.from_bytes(data[pos + 2 : pos + 4], "little")
        pos += 4
        length = end - start + 1
        if length <= 0:
            raise ValueError(f"invalid segment 0x{start:04X}-0x{end:04X} at file offset 0x{pos - 4:04X}")
        if pos + length > size:
            raise ValueError(f"segment 0x{start:04X}-0x{end:04X} needs {length} bytes, only {size - pos} remain")
        payload = data[pos : pos + length]
        segments.append({"start": start, "end": end, "length": length, "file_offset": pos,
                         "sha256": hashlib.sha256(payload).hexdigest(), "payload": payload})
        pos += length
    if pos != size:
        raise ValueError(f"{size - pos} trailing bytes after the last segment")
    return segments


def vector_written(seg: dict, addr: int) -> int | None:
    """Value a segment writes to the 16-bit vector at addr, if it covers both bytes."""
    if seg["start"] <= addr and seg["end"] >= addr + 1:
        off = addr - seg["start"]
        return seg["payload"][off] | seg["payload"][off + 1] << 8
    return None


def ranges(mask: bytearray) -> list[tuple[int, int]]:
    out, i = [], 0
    while i < len(mask):
        if mask[i]:
            j = i
            while j + 1 < len(mask) and mask[j + 1]:
                j += 1
            out.append((i, j))
            i = j + 1
        else:
            i += 1
    return out


def h4(v: int) -> str:
    return f"${v:04X}"


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xex", type=Path,
                    default=root / "xex" / "Great American Cross Country Road Race, The (1985).xex")
    ap.add_argument("--out-dir", type=Path, default=root / "assets" / "atari" / "extracted")
    args = ap.parse_args()

    data = args.xex.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != EXPECTED_SHA256:
        raise SystemExit(f"unexpected XEX sha256 {digest} (PORTING_PLAN.md section 2 has {EXPECTED_SHA256})")
    segments = read_segments(data)

    # Apply in file order; record which segment last wrote each byte, overlaps and load events.
    mem = bytearray(MEM_SIZE)
    mask = bytearray(MEM_SIZE)
    owner = [-1] * MEM_SIZE
    overlaps: list[dict] = []
    events: list[dict] = []
    for n, seg in enumerate(segments):
        if seg["end"] >= MEM_SIZE:
            raise SystemExit(f"segment {n} reaches {h4(seg['end'])}, past the RAM image")
        for k, b in enumerate(seg["payload"]):
            a = seg["start"] + k
            if mask[a]:
                overlaps.append({"addr": h4(a), "earlier_segment": owner[a], "earlier_value": f"${mem[a]:02X}",
                                 "later_segment": n, "later_value": f"${b:02X}", "equal": mem[a] == b,
                                 "file_order_keeps": f"${b:02X}"})
            mem[a], mask[a], owner[a] = b, 1, n
        events.append({"event": "load", "segment": n, "range": f"{h4(seg['start'])}-{h4(seg['end'])}"})
        init = vector_written(seg, INITAD)
        run = vector_written(seg, RUNAD)
        if init is not None:
            events.append({"event": "init", "after_segment": n, "jsr": h4(init),
                           "note": "DOS JSRs (INITAD) here before reading the next segment"})
        if run is not None:
            events.append({"event": "runad_set", "segment": n, "addr": h4(run)})
    if not any(e["event"] == "runad_set" for e in events):
        events.append({"event": "end_of_file", "note": "no RUNAD segment: control must stay in an INIT routine "
                                                       "(it never returns to DOS) or go via a vector it sets"})

    # Runtime image at the game entry: INIT $2450 copies pages $24-$3F to $04-$1F, then JMP $A010
    # (disassembled from the file bytes; checked live by tools/check_load.py).
    rt, rt_mask = bytearray(mem), bytearray(mask)
    rt[RELOC_DST:RELOC_DST + RELOC_LEN] = mem[RELOC_SRC:RELOC_SRC + RELOC_LEN]
    rt_mask[RELOC_DST:RELOC_DST + RELOC_LEN] = mask[RELOC_SRC:RELOC_SRC + RELOC_LEN]
    events.append({"event": "relocate", "by": "INIT $2450",
                   "copy": f"{h4(RELOC_SRC)}-{h4(RELOC_SRC + RELOC_LEN - 1)} -> "
                           f"{h4(RELOC_DST)}-{h4(RELOC_DST + RELOC_LEN - 1)}"})
    events.append({"event": "entry", "jmp": h4(GAME_ENTRY), "note": "INIT $2450 never returns to DOS"})

    args.out_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[str, bytes] = {}
    for n, seg in enumerate(segments):
        outputs[f"{STEM}_seg{n}_{seg['start']:04x}_{seg['end']:04x}.bin"] = seg["payload"]
    outputs[f"{STEM}_mem_0000_bfff.bin"] = bytes(mem)
    outputs[f"{STEM}_mem_0000_bfff.mask"] = bytes(mask)
    outputs[f"{STEM}_entry_0000_bfff.bin"] = bytes(rt)
    outputs[f"{STEM}_entry_0000_bfff.mask"] = bytes(rt_mask)
    for name, blob in outputs.items():
        (args.out_dir / name).write_bytes(blob)

    manifest = {
        "source": args.xex.name,
        "source_bytes": len(data),
        "source_sha256": digest,
        "segments": [{"index": n, "start": h4(s["start"]), "end": h4(s["end"]), "length": s["length"],
                      "file_offset": f"0x{s['file_offset']:04X}", "sha256": s["sha256"]}
                     for n, s in enumerate(segments)],
        "load_events": events,
        "overlaps": overlaps,
        "image_covered_ranges": [f"{h4(a)}-{h4(b)}" for a, b in ranges(mask)],
        "image_note": "mem_*: file-order image when INIT $2450 is called; bytes outside image_covered_ranges "
                      "are not loaded (zero in the .bin)",
        "entry_covered_ranges": [f"{h4(a)}-{h4(b)}" for a, b in ranges(rt_mask)],
        "entry_note": "entry_*: image at JMP $A010, after the $2400-$3FFF -> $0400-$1FFF copy; "
                      "$0400-$044F comes from the unloaded $2400-$244F (whatever RAM held)",
        "outputs": {name: {"bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
                    for name, blob in outputs.items()},
    }
    (args.out_dir / f"{STEM}_segments.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"source : {args.xex.name} ({len(data)} bytes) sha256 ok")
    for n, s in enumerate(segments):
        print(f"seg {n}  : {h4(s['start'])}-{h4(s['end'])} ({s['length']} bytes) @ file+0x{s['file_offset']:04X}")
    for e in events:
        print("event  : " + ", ".join(f"{k}={v}" for k, v in e.items() if k != "event") + f"  [{e['event']}]")
    for o in overlaps:
        print(f"overlap: {o['addr']} seg{o['earlier_segment']}={o['earlier_value']} "
              f"seg{o['later_segment']}={o['later_value']} equal={o['equal']}")
    print("covered: " + ", ".join(manifest["image_covered_ranges"]))
    print(f"wrote  : {len(outputs) + 1} files to {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
