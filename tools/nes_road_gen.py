#!/usr/bin/env python3
"""Stage 4: generated data for the MAIN ROM road (src/nes/gen/*), prototype A brought into the game.

Reuses the validated prototype A layout and kernel generator (tools/spike_a_layout.py, tools/spike_a_gen.py;
the spike's own outputs in tests/spike_a/gen are NOT touched).  Differences from the spike:
  * no trace stream: the road runs LIVE from game state (src/nes/road_live.s); the traces only fix the
    layout constants (D_k, KH, row spans), as in the spike, and the start state (day trace frame 0);
  * the zone band colours are computed at run time: per zone a reference beam line, the band X that covers
    it from the band ends $F5-$FB (walk X = 6 down while $F5,X >= T_ref), its colour $C1,X, the contrast
    rule and a 5-frame hold (spike_a_layout.ZoneColours).  T_ref is fitted here and checked on every frame
    of the checked traces against the DLI kernel model (road_model.decode);
  * D15 geometry is read from src/config.h and must agree with the layout constants.

Outputs (all generated, do not edit):
  src/nes/gen/road_data.s    page-aligned tables (_ROADTAB: TX TC TN VAR T0800 T1400 T9377) + small Atari tables,
                             colour LUT, reference thresholds, KH (_RODATA)
  src/nes/gen/road_init.s    CHR + nametables + attributes (_ROADINIT, bank 0, used once at boot)
  src/nes/gen/road_kernel.s  115-line kernel + jk build (spike_a_gen.kernel_asm, symbols renamed _spk_ -> _rd_)
  src/nes/gen/road_state.s   Atari game-state variables (ZP + BSS, remapped low Atari addresses) + start values
  src/nes/gen/road_gen.h     constants for C (checked against src/config.h at compile time)

    python -I tools/nes_road_gen.py gen   [--check-traces day,night,snow,fog,city,steering]
    python -I tools/nes_road_gen.py check STATES.json     # NES RAM states (tests/nes_smoke.mjs) vs the models
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spike_a_layout as L  # noqa: E402
import spike_a_gen as S  # noqa: E402
import road_model as rm  # noqa: E402
from road_validate import base_memory, load  # noqa: E402

ROOT = L.ROOT
OUT = ROOT / "src" / "nes" / "gen"
CONFIG_H = ROOT / "src" / "config.h"
LAYOUT_TRACES = ["day", "night"]                  # as the spike (layout constants, zone split)
CHECK_TRACES = ["day", "night", "snow", "fog", "city", "steering"]   # city_skyline: horizon drift, not supported
REF_LINES = L.REF_LINES                           # (102, 137, 172)

# Atari game state the NES keeps (low Atari zero page is owned by the NES runtime, so these are remapped).
# (name, Atari address, zero page?)  Work area $78-$E5 and the band ends $F5-$FB stay at their own addresses.
STATE = [
    ("g_5E", 0x5E, True),   # road_curve
    ("g_60", 0x60, True),   # curve_dist
    ("g_6D", 0x6D, True),   # view_x
    ("g_26", 0x26, True),   # road_x_ref (accumulate out)
    ("g_28", 0x28, True),   # road_edge_flags (accumulate out)
    ("g_5F", 0x5F, True),   # speed
    ("g_2F", 0x2F, True),   # odd_frame
    ("g_09", 0x09, True),   # band_tab_ptr lo
    ("g_0A", 0x0A, True),   # band_tab_ptr hi ($14)
    ("g_00", 0x00, False),  # sky_colour
    ("g_02", 0x02, False),  # frame_ctr
    ("g_07", 0x07, False),  # horizon_fine
    ("g_0B", 0x0B, False),
    ("g_27", 0x27, False),
    ("g_29", 0x29, False),  # car_lateral
    ("g_2B", 0x2B, False),  # mark_phase
    ("g_30", 0x30, False),  # terrain
    ("g_31", 0x31, False),  # horizon_obj_x
    ("g_32", 0x32, False),  # road_hazard
    ("g_34", 0x34, False),  # city_near
    ("g_3F", 0x3F, False),  # car_x
    ("g_42", 0x42, False),  # ground_colour
    ("g_5A", 0x5A, False),  # rng_lo
    ("g_5B", 0x5B, False),  # rng_hi
    ("g_5C", 0x5C, False),  # player_game
    ("g_5D", 0x5D, False),  # tune_step
    ("g_61", 0x61, False),  # object distance (band pointer source)
    ("g_69", 0x69, False),  # crash
    ("g_6A", 0x6A, False),  # curve_len
    ("g_76", 0x76, False),  # traffic_speed
    ("g_77", 0x77, False),  # ground_x8
    ("g_79", 0x79, False),  # start_time (hour index)
    ("g_FC", 0xFC, False),  # speed - traffic_speed
    ("g_hzlo", 0x0A0F, False),  # horizon LMS lo (DL $0A0F)
    ("g_hzhi", 0x0A10, False),  # horizon LMS hi (DL $0A10)
]

# Atari tables copied from the memory image (address, length, NES label)
ATARI_SMALL = [
    (0x10B9, 64, "_T10B9"),        # road_geometry
    (0x9072, 32, "_T9072"),        # seg_line_tab (accumulate)
    (0x9273, 16, "_T9273"),        # sub_93AD steering step (frame_ctr & 15)
    (0x90E1, 45, "_T90E1"),        # road colour [$30/$79]; ground_colour_tab $90FE = _T90E1 + $1D
    (0x91E1, 72, "_T91E1"),        # horizon COLPF2; $91F1 COLPF0, $9201 COLPF1, $9211 sky, $9218 band base
]


# --------------------------------------------------------------------------- config.h (D15)
def config_values() -> dict[str, int]:
    txt = CONFIG_H.read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"#define\s+(\w+)\s+\(?\s*(0x[0-9A-Fa-f]+|\d+)u?\s*\)?", txt):
        out[m.group(1)] = int(m.group(2), 0)
    return out


def check_config() -> dict[str, int]:
    c = config_values()
    want = {"ATARI_WIN_CLOCK0": 0x20 + L.VIS0, "ATARI_WIDTH": L.VIS1 - L.VIS0, "NES_X_MARGIN": L.MARGIN,
            "ROAD_TOP_NES": 83 - L.NES_DY, "ROAD_LINES": 102, "HORIZON_LINES": len(L.HZ),
            "BAND_TOP_NES": 70 - L.NES_DY, "BAND_HIT_LINE": 70 - L.NES_DY - 1, "ROAD_RESTORE_LINE": 185 - L.NES_DY}
    for k, v in want.items():
        if c.get(k) != v:
            raise SystemExit(f"src/config.h {k} = {c.get(k)} but the prototype A layout needs {v}")
    return c


# --------------------------------------------------------------------------- band at a reference line
def band_walk(F, T: int) -> int:
    x = 6
    while x > 0 and F[x] >= T:
        x -= 1
    return x


def fit_ref_thresholds(names: list[str]) -> tuple[list[int], dict]:
    """T per reference line such that band_walk($F5-$FB, T) is the band whose colour the DLI kernel model
    shows on that line, on every frame of the traces."""
    ok = {Lr: set(range(1, 100)) for Lr in REF_LINES}
    n = 0
    for rec in L.frames(names):
        zd = rec["zd"]
        F = [zd[0xF5 + i] for i in range(7)]
        C = [zd[0xC1 + i] for i in range(7)]
        for Lr in REF_LINES:
            c = rec["nl"][Lr]["colpf0"]
            ok[Lr] = {T for T in ok[Lr] if C[band_walk(F, T)] == c}
        n += 1
    res = []
    for Lr in REF_LINES:
        if not ok[Lr]:
            raise SystemExit(f"no band threshold reproduces line {Lr} on all {n} frames")
        s = sorted(ok[Lr])
        res.append(s[len(s) // 2])
    return res, {"frames": n, "valid_T": {Lr: [min(ok[Lr]), max(ok[Lr])] for Lr in REF_LINES}}


# --------------------------------------------------------------------------- nametables with Stage 4 labels
def nametables(lay, rows, zones):
    order, nt, nts, t1000, used1000 = S.build_nametables(lay, rows, zones)
    fidx = {c: L.FONT_BASE + k for k, c in enumerate(S.FONT_CHARS)}
    nts = [bytearray(b) for b in nts]
    for half in (0, 1):
        for ty in (28, 29):
            for tx in range(32):
                nts[half][ty * 32 + tx] = fidx[" "]

    def text(half, ty, tx, s):
        assert tx + len(s) <= 32, s
        for k, ch in enumerate(s):
            nts[half][ty * 32 + tx + k] = fidx[ch]
    text(0, 28, 3, "ROAD RACE NES - STAGE 4")
    text(0, 29, 3, "LIVE ROAD / PLACEHOLDER DRIVE")
    nts[0][29 * 32 + L.HIT_COL] = 0xFF                 # BG sprite-0 hit tile (line 62)
    text(1, 28, 2, "A GAS  B BRAKE  LEFT/RIGHT")
    text(1, 29, 2, "SELECT+LEFT/RIGHT: HOUR")
    return order, [bytes(b) for b in nts], t1000


# --------------------------------------------------------------------------- outputs
def rename(asm: str) -> str:
    asm = asm.replace("tools/spike_a_gen.py", "tools/spike_a_gen.py kernel_asm via tools/nes_road_gen.py")
    asm = asm.replace("spk_kernel.s", "road_kernel.s").replace(".module spk_kernel", ".module road_kernel")
    asm = asm.replace("_spk_", "_rd_").replace("spk_sled_end", "rd_sled_end").replace("_kxa_", "_rdk_")
    if "spk" in asm:
        raise SystemExit("kernel rename left a spk symbol")
    return asm


def state_asm(init: dict[str, int]) -> str:
    zp = [s for s in STATE if s[2]]
    bss = [s for s in STATE if not s[2]]
    o = [";", "; road_state.s - GENERATED by tools/nes_road_gen.py (do not edit).",
         "; Atari game state kept by the NES (low Atari addresses remapped; the Atari work area $78-$E5 and the",
         "; band ends $F5-$FB are used at their own addresses).  Start values: day trace frame 0 (leg start).", ";",
         "        .module road_state",
         "        .globl  " + ", ".join(n for n, _, _ in STATE),
         "        .globl  _rd_state_zp, _rd_state_bss, _rd_init_zp, _rd_init_bss, _rd_state_init",
         "        .area   _ZP", "_rd_state_zp::"]
    for n, a, _ in zp:
        o.append(f"{n}::   .ds 1           ; Atari ${a:02X}")
    o += ["        .area   _BSS", "_rd_state_bss::"]
    for n, a, _ in bss:
        o.append(f"{n}::   .ds 1           ; Atari ${a:02X}" if a < 0x100 else f"{n}::   .ds 1           ; Atari ${a:04X}")
    o += ["        .area   _RODATA",
          f"_rd_init_zp::          ; {len(zp)} bytes", S.db([init[n] for n, _, _ in zp]),
          f"_rd_init_bss::         ; {len(bss)} bytes", S.db([init[n] for n, _, _ in bss]),
          "        .area   _CODE",
          "_rd_state_init::       ; copy the start values",
          f"        ldx     #{len(zp) - 1}",
          "1$:     lda     _rd_init_zp,x", "        sta     *_rd_state_zp,x", "        dex", "        bpl     1$",
          f"        ldx     #{len(bss) - 1}",
          "2$:     lda     _rd_init_bss,x", "        sta     _rd_state_bss,x", "        dex", "        bpl     2$",
          "        rts", ""]
    return "\n".join(o)


def generate(check_names: list[str]) -> None:
    cfg = check_config()
    lay = L.Layout(LAYOUT_TRACES)
    _, a2n = L.palette_maps()
    rows = L.build_rows(lay, L.BITMAP_BIN.read_bytes())
    recs_c = [L.band_colour_counts(r, a2n) for k, r in enumerate(L.frames(LAYOUT_TRACES)) if k % 8 == 0]
    _, zones = L.zone_split(a2n, recs_c)
    if zones != [[7, 0], [1, 2, 3], [4, 5]]:
        raise SystemExit(f"zone split {zones} differs from the spike's: check the attribute code")
    T, tinfo = fit_ref_thresholds(check_names)
    order, nts, t1000 = nametables(lay, rows, zones)
    tx, tc, tn = S.scroll_tables()
    doc0 = load(ROOT / "tests" / "data" / "road_trace_day.json.gz")
    mem0 = base_memory(doc0)
    var = L.var_table()

    # start state: day trace frame 0
    rec0 = next(iter(L.frames(["day"])))
    zg = rec0["zg"]
    init = {}
    for n, a, _ in STATE:
        init[n] = rec0["hz_lo"] if a == 0x0A0F else rec0["hz_hi"] if a == 0x0A10 else zg[a]
    init["g_2F"] = 0x80                     # the first frame toggles it: even, geometry runs
    init["g_0A"] = 0x14                     # rd_reset points it at the NES copy (_T1400)
    init["g_FC"] = 0
    if init["g_5C"] != 0xFF:
        raise SystemExit("day frame 0 is not a player game ($5C)")

    OUT.mkdir(parents=True, exist_ok=True)
    a2n_lut = [int(a2n[k]) for k in range(128)]
    d = [";", "; road_data.s - GENERATED by tools/nes_road_gen.py (do not edit)", ";",
         "        .module road_data",
         "        .globl  _rd_TX, _rd_TC, _rd_TN, _rd_var, _T0800, _T1400, _T9377",
         "        .globl  " + ", ".join(n for _, _, n in ATARI_SMALL),
         "        .globl  _rd_a2n, _rd_ref_t, _rd_kh",
         "; ---- page-aligned (build places _ROADTAB on a page): kernel tables TX/TC/TN, VAR rows (64-byte stride,",
         ";      lda [vp],y never crosses), Atari pages $0800 (pos_delta_tab), $1400 (band ends, curve_entry_tab",
         ";      $1463 = _T1400+$63), $9377 (seg_end_tab $9378, curve_inc_tab $9380)",
         "        .area   _ROADTAB",
         "_rd_TX::", S.db(tx), "_rd_TC::", S.db(tc), "_rd_TN::", S.db(tn),
         "_rd_var::            ; VAR[phase][s]: $80 = centre-line step s on (64-byte stride)",
         S.db(sum((v + [0] * (64 - len(v)) for v in var), [])),
         "_T0800::", S.db(mem0[0x0800:0x0900]),
         "_T1400::", S.db(mem0[0x1400:0x1500]),
         "_T9377::", S.db(mem0[0x9377:0x9477]),
         "        .area   _RODATA"]
    for a, n_, name in ATARI_SMALL:
        d += [f"{name}::            ; Atari ${a:04X}, {n_} bytes", S.db(mem0[a:a + n_])]
    d += ["_rd_a2n::            ; Atari colour >> 1 -> NES colour (tests/data/palette_map.json)", S.db(a2n_lut),
          f"_rd_ref_t::          ; band-walk thresholds of the zone reference lines {list(REF_LINES)} (fitted on "
          f"{tinfo['frames']} frames: {','.join(check_names)})",
          S.db(T),
          "_rd_kh::              ; horizon a0 = 4*($0A0F-$63) - $07 + KH", S.db([lay.KH]), ""]
    (OUT / "road_data.s").write_text("\n".join(d), encoding="utf-8")

    i = [";", "; road_init.s - GENERATED by tools/nes_road_gen.py (do not edit).  Boot-time VRAM data, bank 0.", ";",
         "        .module road_init",
         "        .globl  _rd_chr0, _rd_chr1, _rd_nt0, _rd_nt1",
         "        .area   _ROADINIT",
         "_rd_chr0::           ; road + horizon tiles, $0000 table", S.db(b"".join(order)),
         "_rd_chr1::           ; $1000 table from tile $C0: label font, sprite-0 tile $FE, BG hit tile $FF", S.db(t1000),
         "_rd_nt0::", S.db(nts[0]), "_rd_nt1::", S.db(nts[1]), ""]
    (OUT / "road_init.s").write_text("\n".join(i), encoding="utf-8")
    (OUT / "road_kernel.s").write_text(rename(S.kernel_asm(lay)), encoding="utf-8")
    (OUT / "road_state.s").write_text(state_asm(init), encoding="utf-8")
    hdr = ["/* road_gen.h - GENERATED by tools/nes_road_gen.py (do not edit) */", "#ifndef ROAD_GEN_H", "#define ROAD_GEN_H",
           f"#define RD_CHR0_BYTES {len(order) * 16}u", f"#define RD_CHR0_TILES {len(order)}u",
           f"#define RD_FONT_BASE 0x{L.FONT_BASE:02X}u", f"#define RD_CHR1_BYTES {len(t1000)}u",
           f"#define RD_TOP_SCROLL_Y {L.TOP_SCROLL_Y}u", f"#define RD_CTRL_TOP 0x{S.CTRL_TOP:02X}u",
           f"#define RD_HIT_X {L.HIT_COL * 8}u",
           f"#define RD_HIT_LINE {70 - L.NES_DY - 1}u", f"#define RD_BAND_TOP_NES {70 - L.NES_DY}u",
           f"#define RD_ROAD_TOP_NES {83 - L.NES_DY}u", f"#define RD_RESTORE_LINE {185 - L.NES_DY}u",
           f"#define RD_BAND_LINES {len(L.BAND)}u", f"#define RD_KH {lay.KH}u",
           f"#define RD_STATE_ZP {sum(1 for s in STATE if s[2])}u", f"#define RD_STATE_BSS {sum(1 for s in STATE if not s[2])}u",
           "#endif", ""]
    (OUT / "road_gen.h").write_text("\n".join(hdr), encoding="utf-8")
    meta = {"zones": zones, "ref_lines": list(REF_LINES), "ref_T": T, "ref_fit": tinfo, "D": lay.D, "KH": lay.KH,
            "chr0_tiles": len(order), "init": init, "persist": L.PERSIST, "contrast": {f"{k:02X}": v for k, v in L.CONTRAST.items()}}
    (OUT / "road_gen.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    print(f"gen: {len(order)} road/horizon tiles, ref thresholds {T} (valid ranges {tinfo['valid_T']} on "
          f"{tinfo['frames']} frames of {','.join(check_names)}), KH {lay.KH}, zones {zones}, config.h D15 values match")


# --------------------------------------------------------------------------- check NES states against the models
def band_base(m) -> int:
    """band_tables $7B34-$7B46: COLPF0/1 of band 6 ($C7 = base, $C1 = base + 6)."""
    y = 2
    if m[0x42]:
        if not (m[0x30] == 0x0D and m[0x42] == 6):
            y = m[0x9218 + m[0x30]]
    return y


def check(states_path: Path) -> int:
    meta = json.loads((OUT / "road_gen.json").read_text())
    nes_rgb, a2n = L.palette_maps()
    lay = rows = None
    doc0 = load(ROOT / "tests" / "data" / "road_trace_day.json.gz")
    mem0 = base_memory(doc0)
    rec0 = next(iter(L.frames(["day"])))
    states = json.loads(states_path.read_text())
    bad = 0
    out = []
    for st in states:
        g = {k: int(v) for k, v in st["g"].items()}
        m = bytearray(rec0["mem"])                  # DL, bitmap etc. of a real driving frame
        m[0:0x100] = rec0["zd"]
        for n, a, _ in STATE:
            m[a] = g[n]
        m[0x33] = 8
        m[0x0A] = 0x14                              # Atari page of the band table
        errs = []
        # (1) road geometry + accumulate on the NES inputs (even frames only: jk is built on even frames)
        if not (g["g_2F"] & 0x80):
            mm = bytearray(m)
            rm.geometry(mm)
            rm.accumulate(mm)
            jk = [(meta["D"][k] - mm[0xE5 - 2 * k]) & 0xFF for k in range(51)]
            if jk != st["jk"]:
                errs.append(f"jk differs at {[k for k in range(51) if jk[k] != st['jk'][k]][:6]}")
            if mm[0x28] != g["g_28"] or mm[0x26] != g["g_26"]:
                errs.append(f"$26/$28 model {mm[0x26]:02X}/{mm[0x28]:02X} NES {g['g_26']:02X}/{g['g_28']:02X}")
        # (2) horizon a0
        jh = (4 * (g["g_hzlo"] - 0x63) - (g["g_07"] & 7) + meta["KH"]) & 0xFF
        if jh != st["jh"]:
            errs.append(f"jh model {jh} NES {st['jh']}")
        # (3) colours through the DLI kernel model: band ends from ($09), band colours, VBI horizon state
        ptr = g["g_09"] | 0x14 << 8             # the NES points g_0A at its copy of page $1400
        for i in range(7):
            m[0xF5 + i] = m[ptr + i]
        if [m[0xF5 + i] for i in range(7)] != st["F5"]:
            errs.append(f"$F5-$FB model {[m[0xF5 + i] for i in range(7)]} NES {st['F5']}")
        b = band_base(m)
        for x in range(7):
            m[0xC1 + x] = (b + 6 - x) & 0xFF
        nl, _ = rm.decode(m, g["g_07"], rm.vbi_state(m))
        pal = st["pal"]
        exp_base = [a2n[nl[70]["COLBK"] >> 1], a2n[nl[82]["COLPF0"] >> 1], a2n[nl[82]["COLPF1"] >> 1],
                    a2n[nl[82]["COLPF2"] >> 1], a2n[nl[184]["COLBK"] >> 1], a2n[nl[184]["COLPF2"] >> 1]]
        got_base = [pal[0], pal[1], pal[2], pal[3], pal[4], pal[6]]
        if [int(v) for v in exp_base] != got_base:
            errs.append(f"base palette model {[int(v) for v in exp_base]} NES {got_base}")
        zc = L.ZoneColours(a2n, meta["zones"])
        nlz = {Lr: {"colpf0": nl[Lr]["COLPF0"]} for Lr in REF_LINES}
        nlz[184] = {"colbk": nl[184]["COLBK"], "colpf2": nl[184]["COLPF2"]}
        want = [zc.band(nlz, Lr) for Lr in REF_LINES]
        if want != st["zone_want"]:
            errs.append(f"zone wanted colours model {want} NES {st['zone_want']}")
        # (4) screenshot (frozen state) vs a host emulation of the kernel on that state (whole 256 px)
        px = None
        if st.get("shot"):
            if lay is None:
                lay = L.Layout(LAYOUT_TRACES)
                rows = L.build_rows(lay, L.BITMAP_BIN.read_bytes())
            px = render_diff(lay, rows, meta, st, g, nes_rgb)
            if px["bad"]:
                errs.append(f"screenshot differs from the kernel emulation: {px}")
        out.append({"frame": st.get("frame"), "even": not (g["g_2F"] & 0x80), "errors": errs, "px": px})
        bad += bool(errs)
    print(json.dumps({"states": len(states), "bad": bad, "even_states": sum(o["even"] for o in out),
                      "screenshots": sum(1 for o in out if o["px"] is not None),
                      "results": [o for o in out if o["errors"]][:10]}, indent=1))
    return 1 if bad else 0


def render_diff(lay, rows, meta, st, g, nes_rgb) -> dict:
    """What the kernel shows for jk/jh/vp(phase)/palette of the state, vs the Mesen screenshot, lines 63-177."""
    from PIL import Image
    shot = np.asarray(Image.open(st["shot"]).convert("RGB")).astype(np.int16)
    pal = st["pal"]
    zones = meta["zones"]
    phase = (g["g_2B"] >> 4) & 15
    nes = np.zeros((len(L.BAND), 256), dtype=np.int16)
    for i, Lb in enumerate(L.BAND):
        a0 = st["jh"] if Lb < 83 else st["jk"][(Lb - 83) // 2]
        s = L.scroll_x(a0)
        y = L.y_of_line(Lb)
        pi = L.area_palette_index(y, zones)
        slots = [pal[0]] + pal[1 + 3 * pi:4 + 3 * pi]
        yy = y + (L.VAR_OFF if Lb in L.MARKED and L.mark_on(Lb, phase) else 0)
        xs = (s + np.arange(256)) & 511
        nes[i] = np.array(slots)[rows[yy, xs]]
    band = shot[70 - L.NES_DY:185 - L.NES_DY]
    d = np.any(band != nes_rgb[nes].astype(np.int16), axis=2)
    return {"bad": int(d.sum()), "lines": sorted({L.BAND[i] - L.NES_DY for i in np.nonzero(d.any(axis=1))[0]})[:10]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("gen", "check"))
    ap.add_argument("states", nargs="?", type=Path)
    ap.add_argument("--check-traces", default=",".join(CHECK_TRACES))
    a = ap.parse_args()
    if a.cmd == "gen":
        generate(a.check_traces.split(","))
        return 0
    if not a.states:
        raise SystemExit("check needs a states JSON")
    return check(a.states)


if __name__ == "__main__":
    raise SystemExit(main())
