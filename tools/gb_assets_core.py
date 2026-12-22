#!/usr/bin/env python3
"""Core of tools/gb_assets.py: dashboard / message / palette data, frame encoding, mockup check.

Kept separate so tools/gb_assets.py stays a readable description of the row layout.  Nothing here
writes outside assets/gb/ (and only the check reads shots/gb_mockups/).
"""
from __future__ import annotations

import json
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

# filled by the callers (modules passed in so this file can be imported by the main tool)
GB = None
ASSETS = None
PAL = None


# --------------------------------------------------------------------------- import helpers
def _mockup(mod):
    import gb_mockups as GM
    return GM


def load_palettes(mod):
    rep = json.loads(mod.MOCKUP_REPORT.read_text(encoding="utf-8"))
    out = {"source": str(mod.MOCKUP_REPORT.relative_to(mod.ROOT)).replace("\\", "/"), "gbc": {}, "dmg": {}}
    for mode, label in (("day", "gbc_driving_day"), ("night", "gbc_driving_night")):
        im = rep["images"][label]
        out["gbc"][mode] = [(name, [tuple(int(v) for v in c) for c in cols]) for name, cols in im["palettes"].items()]
        out.setdefault("gbc_meta", {})[mode] = {"tiles_remapped": im["tiles_remapped"],
                                                "pixels_remapped": im["pixels_remapped"], "tiles": im["tiles"]}
    out["dmg"]["shades"] = [list(c) for c in mod.DMG_SHADES]
    out["dmg"]["day_shade"] = {"#%02x%02x%02x" % k: v for k, v in mod.DAY_SHADE.items()}
    out["dmg"]["night_shade"] = {"#%02x%02x%02x" % k: v for k, v in mod.NIGHT_SHADE.items()}
    out["dmg"]["unmapped"] = {"day": 0, "night": 0}
    return out


# --------------------------------------------------------------------------- state helpers
def mark_on(L: int, phase: int) -> bool:
    if L == 97:
        return True
    if L < 97:
        return False
    s = (L - 97) // 2
    img = _IMG
    table = 0x94EA if phase < 8 else 0x92F4
    return bool(img[table + s] & img[0x93EA + phase])


_IMG = None


def _init_img(mod):
    global _IMG
    _IMG = mod.rm.load_image()


def day_state(mod):
    ram = mod.DAY_RAM.read_bytes()
    m = bytearray(ram) + bytearray(0x4000)
    per, _ = mod.rm.decode(m, m[0x07], mod.rm.vbi_state(m))
    nl = {e["line"]: e for e in mod.rm.nes_lines(per, m)}
    return {"name": "day", "m": m, "nl": nl, "zd": bytes(m[0:0x100]), "terrain": m[0x30], "city": m[0x3D],
            "phase": (m[0x2B] >> 4) & 15, "ram": ram, "png": mod.DAY_PNG, "lms": m[0x0A0F] | m[0x0A10] << 8}


def night_state(mod):
    doc = mod.rv.load(mod.NIGHT_TRACE)
    base = mod.rv.base_memory(doc)
    frame = next(f for f in doc["frames"] if f.get("shot") == "night_00000")
    zg, zd, bm, nl, m = mod.decode_frame(doc, base, frame)
    return {"name": "night", "m": m, "nl": nl, "zd": zd, "terrain": zg[0x30], "city": zg[0x3D],
            "phase": (zd[0x2B] >> 4) & 15, "ram": mod.NIGHT_RAM.read_bytes(), "png": mod.NIGHT_PNG,
            "lms": m[0x0A0F] | m[0x0A10] << 8, "trace_frame": frame}


# --------------------------------------------------------------------------- row assets
def load_assets(mod, out):
    road_doc = json.loads((out / "road.json").read_text(encoding="utf-8"))
    hz_doc = json.loads((out / "horizon.json").read_text(encoding="utf-8"))
    road_b = (out / "road_rows.bin").read_bytes()
    road_rows = {}
    for i in range(mod.ROAD_BASE_Y0, mod.ROAD_SPLIT_Y0 + mod.ROAD_SPLIT_N):
        off = (i - mod.ROAD_BASE_Y0) * 64
        road_rows[i] = mod.unpack_row(road_b[off:off + 64])
    mesa_b = (out / "horizon_mesa.bin").read_bytes()
    sky_b = (out / "horizon_skyline.bin").read_bytes()
    mesa = {}
    for ti, t in enumerate(mod.TERRAINS):
        mesa[t] = {}
        for slot in range(20):
            off = (ti * 20 + slot) * 64
            mesa[t][slot] = mod.unpack_row(mesa_b[off:off + 64])
    sky = {}
    for c in range(mod.NCITY):
        sky[c] = {}
        for slot in range(20):
            off = (c * 20 + slot) * 64
            sky[c][slot] = mod.unpack_row(sky_b[off:off + 64])
    return {"road_doc": road_doc, "road": road_rows, "hz_doc": hz_doc, "mesa": mesa, "sky": sky}


def hz_select(mod, assets, set_kind, key, w0, L):
    """(slot, d, k, info) using the generated horizon.json metadata and set rows."""
    doc = assets["hz_doc"]
    info = doc["mesa" if set_kind == "mesa" else "skyline"][str(key)]
    s0 = info["s0"]
    k0 = (w0 - s0) // 192
    d = (w0 - s0) - 192 * k0
    k = k0 + (L - 70)
    if info["kmin"] <= k <= info["kmax"]:
        slot = info["slots"][k - info["kmin"]]
        if slot is not None:
            rows = assets["mesa" if set_kind == "mesa" else "sky"][key]
            return slot, d, k, rows[slot], True
    return info["blank_slot"], d, k, None, False


def refresh_plan_rgb(mod, plan, rgb, dash_cols, mask=None):
    """Rewrite the playfield source-map target RGB from plan registers (after infer_plan_regs)."""
    pal = mod.atari_palette()
    for e in plan:
        if e["kind"] == "dash":
            if dash_cols is not None:
                r = e["map_row"]; y = e["dash_row"]
                for x in range(160):
                    rgb[r, x] = pal[int(dash_cols[y, x]) >> 1]
                    if mask is not None:
                        mask[r, x] = True
            continue
        vals = e["row_vals"]
        if vals is None:
            vals = np.zeros(256, dtype=np.uint8)
        cols = (np.arange(160) + e["scx"]) & 255
        v = vals[cols]
        regs = e["regs"]
        rgb[e["map_row"], cols] = np.array([pal[regs[int(q)] >> 1] for q in v], dtype=np.uint8)
        if mask is not None:
            mask[e["map_row"], cols] = True
    return rgb, mask


def infer_plan_regs(mod, assets, plan, shot, pmg=None):
    """Recover the displayed frame's per-line Atari colour registers from the Atari screenshot.
    The day snapshot RAM was captured mid-logic (not at DLI entry), so its band colour registers are
    one frame off; source rows/windows are unaffected.  Majority match of the generated source-row
    values against the Atari palette recovers the four register bytes per line."""
    pal = mod.atari_palette()
    rgb2byte = {}
    for b in range(0, 256, 2):
        rgb2byte[tuple(mod.color_rgb(pal, b))] = b
    changed = 0
    for e in plan:
        if e["kind"] == "dash":
            continue
        vals = e["row_vals"]
        if vals is None:
            vals = np.zeros(256, dtype=np.uint8)
        cols = (np.arange(160) + e["scx"]) & 255
        v = vals[cols]
        new = list(e["regs"])
        for q in range(4):
            mask = (v == q)
            if pmg is not None:
                mask = mask & ~pmg[e["display_row"]]
            xs = np.nonzero(mask)[0]
            if len(xs) == 0:
                continue
            cnt = Counter()
            for x in xs:
                b = rgb2byte.get(tuple(int(z) for z in shot[e["display_row"], x]))
                if b is not None:
                    cnt[b] += 1
            if cnt:
                b, c = cnt.most_common(1)[0]
                if c >= max(1, len(xs) // 2) and b != new[q]:
                    new[q] = b
        if new != list(e["regs"]):
            changed += 1
            e["regs"] = new
    return plan, changed


# --------------------------------------------------------------------------- frame plan
def plan_frame(mod, assets, state):
    """Per display line: which source row, SCX, and the Atari registers / bitmap values."""
    nl = state["nl"]
    w0 = nl[70]["pix0"] + mod.VIS0
    lms = state["lms"]
    terrain, city = state["terrain"], state["city"]
    zg34 = state["m"][0x34]
    zg33 = state["m"][0x33]
    hphase = "mesa" if (not zg34 & 0x80 or lms < 0x2400) else "sky"
    plan = []
    for row in range(144):
        if row < 10:
            A = 73 + row
            slot, d, k, vals, ok = hz_select(mod, assets, "mesa" if hphase == "mesa" else "sky",
                                             terrain if hphase == "mesa" else city, w0, A)
            plan.append({"display_row": row, "kind": "horizon", "atari_line": A, "map_row": mod.HZ_Y0 + slot,
                         "scx": d, "regs": [nl[A]["colbk"], nl[A]["colpf0"], nl[A]["colpf1"], nl[A]["colpf2"]],
                         "k": k, "set": "mesa" if hphase == "mesa" else "sky", "row_vals": vals})
        elif row < 112:
            A = row + 73
            if A <= 88 and nl[A]["pix0"] == nl[70]["pix0"] + 192 * (A - 70):
                slot, d, k, vals, ok = hz_select(mod, assets, "sky", city, w0, A)
                plan.append({"display_row": row, "kind": "horizon_ext", "atari_line": A, "map_row": mod.HZ_Y0 + slot,
                             "scx": d, "regs": [nl[A]["colbk"], nl[A]["colpf0"], nl[A]["colpf1"], nl[A]["colpf2"]],
                             "k": k, "set": "sky", "row_vals": vals})
                continue
            s = nl[A]["pix0"] + mod.VIS0 + (192 * 20 if A in (101, 102) else 0)
            info = assets["road_doc"]["lines"][str(A)]
            ents = info["rows"]
            if len(ents) == 1:
                ent = ents[0]
            else:
                ent = ents[0] if s <= ents[0]["base"] + mod.EXACT_MAX else ents[1]
            mrow = ent["map_row"]
            scx = s - ent["base"]
            if not (0 <= scx <= mod.EXACT_MAX):
                raise SystemExit(f"line {A}: scx {scx} outside 0..{mod.EXACT_MAX}")
            if A >= 97 and mark_on(A, state["phase"]):
                mrow = info["variant"]["map_row"]
            plan.append({"display_row": row, "kind": "road", "atari_line": A, "map_row": mrow, "scx": scx,
                         "regs": [nl[A]["colbk"], nl[A]["colpf0"], nl[A]["colpf1"], nl[A]["colpf2"]],
                         "row_vals": assets["road"][mrow], "base": ent["base"]})
        else:
            y = row - 112
            plan.append({"display_row": row, "kind": "dash", "map_row": mod.DASH_Y0 + y, "scx": 0, "dash_row": y})
    return plan


# --------------------------------------------------------------------------- dashboard model
class DashModel:
    def __init__(self, mod):
        self.mod = mod
        self.at = mod.G.Atari(mod.DAY_RAM.read_bytes())
        self.static = self.at.static_ram()
        self.strip = self.at.strip

    def ram(self, v, sprites=True):
        at = self.at
        r = bytearray(self.static)
        if v.get("rpm") is not None:
            at.set_needle(r, "rpm", min(0x24, int(v["rpm"])))
        if v.get("mph") is not None:
            at.set_needle(r, "mph", int(v["mph"]))
        for field, n in self.mod.G.DIGIT_FIELDS:
            for i in range(n):
                k = f"{field}{i}"
                if k in v:
                    row, col = self.mod.G.FIELDS[field][i]
                    r[self.mod.DA.LMS + 48 * row + col] = self.mod.G.DIGIT_CODES[int(v[k])]
        for k in range(4):
            off = v.get(f"odo{k}")
            if off is None and f"odo_rows{k}" in v:
                rows = v[f"odo_rows{k}"]
            elif off is not None:
                rows = self.strip[int(off):int(off) + 8]
            else:
                continue
            for y in range(8):
                r[self.mod.DA.CHSET + self.mod.G.ODO_CODES[k] * 8 + y] = rows[y]
        if "blink" in v:
            r[0x8F0F + 1] = 0x40 if v["blink"] else 0x00
        if v.get("lowfuel"):
            r[self.mod.DA.LMS + 48 * 2 + 4] = 0x3A
            r[self.mod.DA.LMS + 48 * 2 + 5] = 0x3B
        if sprites:
            r[0x23] = int(v.get("fuel", r[0x23]))
            r[0x8F14 + 1] = 0xC2 if v.get("radar") else 0x00
        return r

    def render_cols(self, ram):
        cols, _, _ = self.mod.DA.render_parts(bytes(ram))
        return cols[:, 8:328:2].astype(np.uint8).copy()   # (32, 160) hi-res pixel h=0 per clock

    def sample_cols(self, v):
        return self.render_cols(self.ram(v))


def dash_states(dm):
    """Yield (variable name or None, value, vdict) for every single-element state."""
    yield None, 0, {}
    for p in range(0x25):
        yield "rpm", p, {"rpm": p}
    for p in range(0x2C):
        yield "mph", p, {"mph": p}
    for f in range(0x2B):
        yield "fuel", f, {"fuel": f}
    for r in (0, 1):
        yield "radar", r, {"radar": r}
    for b in (0, 1):
        yield "blink", b, {"blink": b}
    for lf in (0, 1):
        yield "lowfuel", lf, {"lowfuel": lf}
    for field, n in GB.G.DIGIT_FIELDS:
        for i in range(n):
            for d in range(10):
                yield f"{field}{i}", d, {f"{field}{i}": d}
    for k in range(4):
        for off in range(80):
            yield f"odo{k}", off, {f"odo{k}": off}


def dash_var_values():
    vals = {"rpm": list(range(0x25)), "mph": list(range(0x2C)), "fuel": list(range(0x2B)),
            "radar": [0, 1], "blink": [0, 1], "lowfuel": [0, 1]}
    for field, n in GB.G.DIGIT_FIELDS:
        for i in range(n):
            vals[f"{field}{i}"] = list(range(10))
    for k in range(4):
        vals[f"odo{k}"] = list(range(80))
    return vals


def cell_pattern(cols, ty, tx):
    return cols[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes()


def build_dashboard(mod, out, palettes):
    """Enumerate dashboard states, build raw pattern bank + per-cell variants + GBC/DMG tile banks."""
    dm = DashModel(mod)
    ncell = 4 * 20
    pattern_id: dict[bytes, int] = {}
    patterns: list[bytes] = []

    def pid(p):
        v = pattern_id.get(p)
        if v is None:
            v = len(patterns)
            pattern_id[p] = v
            patterns.append(p)
        return v

    base_cols = dm.sample_cols({})
    base = [pid(cell_pattern(base_cols, ty, tx)) for ty in range(4) for tx in range(20)]
    # per-cell: (var,value) -> pattern id, only for cells that change
    changed: list[dict] = [dict() for _ in range(ncell)]   # cell -> {(var,value): pid}
    var_values = dash_var_values()
    for var, val, vd in dash_states(dm):
        if var is None:
            continue
        cols = dm.sample_cols(vd)
        for ci in range(ncell):
            ty, tx = divmod(ci, 20)
            p = pid(cell_pattern(cols, ty, tx))
            if p != base[ci]:
                changed[ci].setdefault(var, {})[val] = p
    # Multi-element cells (an 8-px GB cell holds two 4-px squeezed chars, so e.g. two odometer digits
    # share one tile): variants are stored per variable; combinations are composed at runtime by
    # rewriting the 8x8 tile (or held as sprites).  We do NOT enumerate the products (10x10x8x8 ...).
    cells = []
    combo_cells = []
    for ci in range(ncell):
        vars_here = sorted(changed[ci])
        rec = {"base": base[ci], "vars": {}}
        for var in vars_here:
            rec["vars"][var] = [changed[ci][var].get(v, base[ci]) for v in var_values[var]]
        if len(vars_here) > 1:
            rec["multi_vars"] = vars_here
            combo_cells.append({"cell": ci, "vars": vars_here,
                                "product": int(np.prod([len(var_values[v]) for v in vars_here]))})
        cells.append(rec)
    print(f"dashboard: {len(patterns)} raw patterns (single-element sweeps), {len(combo_cells)} multi-var cells", flush=True)
    pal = mod.atari_palette()
    # ---- encodings per mode
    modes = {}
    for time in ("day", "night"):
        for kind in ("gbc", "dmg"):
            if kind == "gbc":
                plist = palettes["gbc"][time]
                pcols = [[mod.gb_rgb(c) for c in cols] for _, cols in plist]
                tiles = []
                tidx: dict[bytes, int] = {}
                pat_tile = []
                pat_pal = []
                for pb in patterns:
                    raw = [tuple(pal[b >> 1]) for b in pb]
                    best = None
                    for pi, pc in enumerate(pcols):
                        mapping = [min(range(4), key=lambda k: mod.dist2(c, pc[k])) for c in raw]
                        cost = sum(mod.dist2(c, pc[mapping[i]]) for i, c in enumerate(raw))
                        key = (cost, pi)
                        if best is None or key < best[0]:
                            best = (key, pi, mapping)
                    _, pi, mapping = best
                    idx = np.array(mapping, dtype=np.uint8).reshape(8, 8)
                    tb = mod.tile2bpp(idx)
                    if tb not in tidx:
                        tidx[tb] = len(tiles)
                        tiles.append(tb)
                    pat_tile.append(tidx[tb])
                    pat_pal.append(pi)
                modes[f"{kind}_{time}"] = {"tiles": tiles, "pat_tile": pat_tile, "pat_pal": pat_pal}
            else:
                shade = mod.DAY_SHADE if time == "day" else mod.NIGHT_SHADE
                tiles = []
                tidx = {}
                pat_tile = []
                missing = Counter()
                for pb in patterns:
                    vals = []
                    for b in pb:
                        rgb = tuple(pal[b >> 1])
                        s = shade.get(rgb)
                        if s is None:
                            missing[rgb] += 1
                            lum = 0.3 * rgb[0] + 0.59 * rgb[1] + 0.11 * rgb[2]
                            s = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
                        vals.append(s)
                    idx = np.array(vals, dtype=np.uint8).reshape(8, 8)
                    tb = mod.tile2bpp(idx)
                    if tb not in tidx:
                        tidx[tb] = len(tiles)
                        tiles.append(tb)
                    pat_tile.append(tidx[tb])
                modes[f"{kind}_{time}"] = {"tiles": tiles, "pat_tile": pat_tile, "missing": dict(missing)}
    (out / "dashboard_patterns.bin").write_bytes(b"".join(patterns))
    info = {"generated_by": "tools/gb_assets.py (dashboard: dash_atari render, clocks $30-$CF h=0, 32 rows x 160 px)",
            "cell_grid": [4, 20], "patterns": len(patterns), "pattern_bytes": 64, "modes": {},
            "source": "dash_g4.Atari states rendered by dash_atari.render_parts; single-element sweeps "
                      "(needles, fuel, radar, blink, low fuel, digits, odometer strip); multi-element cells "
                      "keep per-variable variants and are composed at runtime",
            "cell_base": base, "cells": cells, "multi_variable_cells": combo_cells}
    for mode, m in modes.items():
        tb = b"".join(m["tiles"])
        (out / f"dash_{mode}_tiles.bin").write_bytes(tb)
        if mode.startswith("gbc"):
            (out / f"dash_{mode}_palid.bin").write_bytes(bytes(m["pat_pal"]))
            # cells need palette per pattern: derived in check/runtime from pattern -> (tile, pal)
        info["modes"][mode] = {"tiles": len(m["tiles"]), "pat_tile": m["pat_tile"],
                               "pat_pal": m.get("pat_pal"), "missing": m.get("missing", {}),
                               "tiles_file": f"dash_{mode}_tiles.bin"}
    # compact JSON (cells listed, variant ids are pattern ids)
    info["cells"] = cells
    (out / "dashboard.json").write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return {"patterns": len(patterns), "tile_counts": {k: len(v["tiles"]) for k, v in modes.items()},
            "cells": ncell, "base_pattern_ids": len(set(base)),
            "multi_variable_cells": combo_cells,
            "pat_tile": {k: v["pat_tile"] for k, v in modes.items()},
            "pat_pal": {k: v.get("pat_pal") for k, v in modes.items() if k.startswith("gbc")}}


# --------------------------------------------------------------------------- messages
def build_messages(mod, out, palettes):
    ram = mod.DAY_RAM.read_bytes()
    msgs = mod.DM.messages(ram)
    font_paths = [Path(r"F:\Emu\Atari800\roms\altirraos-xl.rom"), Path(r"F:\Emu\Atari800\roms\ATARIXL.ROM")]
    font = None
    for fp in font_paths:
        if fp.exists():
            font = fp.read_bytes()[0x2000:0x2000 + 1024]
            break
    if font is None:
        raise SystemExit("AltirraOS/Atari XL font ROM not found (F:\\Emu\\Atari800\\roms)")
    lines = {}
    used = set()

    def text(b):
        return "".join(chr((c & 0x3F) + 32) for c in b)

    for name, (addr, b) in msgs.items():
        lines[name] = {"addr": f"${addr:04X}", "text": text(b), "codes": list(b)}
        used.update(c & 0x3F for c in b)
    # 2bpp glyph tiles: bit set = index 1
    chars = sorted(used)
    glyphs = {}
    for c in chars:
        idx = np.zeros((8, 8), dtype=np.uint8)
        for r in range(8):
            g = font[c * 8 + r]
            for b in range(8):
                if g & (0x80 >> b):
                    idx[r, b] = 1
        glyphs[c] = mod.tile2bpp(idx)
    (out / "message_glyphs.bin").write_bytes(b"".join(glyphs[c] for c in chars))
    # day message strip colours (the accepted message example): read the two colours from the Atari screenshot row
    from PIL import Image
    im = np.asarray(Image.open(mod.DAY_PNG).convert("RGB"))
    strip = im[21:29, 8:328:2]                       # 8 x 160
    cnt = Counter(map(tuple, strip.reshape(-1, 3)))
    two = [c for c, _ in cnt.most_common(2)]
    bg = tuple(int(v) for v in two[0]); fg = tuple(int(v) for v in two[1])
    # identify the Atari palette bytes (exact screen colours)
    pal = mod.atari_palette()
    bg_byte = next((i * 2 for i, c in enumerate(pal) if tuple(int(x) for x in c) == bg), None)
    fg_byte = next((i * 2 for i, c in enumerate(pal) if tuple(int(x) for x in c) == fg), None)
    # glyph mask check against the screenshot strip
    line = msgs["msg12"][1] if "msg12" in msgs else next(b for _, b in msgs.values())
    mask = np.zeros((8, 160), dtype=bool)
    for i, c in enumerate(line):
        for r in range(8):
            g = font[(c & 0x3F) * 8 + r]
            for b in range(8):
                if g & (0x80 >> b):
                    x = 16 + 8 * i + b
                    if 0 <= x < 160:
                        mask[r, x] = True
    on = np.any(strip != np.array(bg, dtype=np.uint8), axis=2)
    info = {
        "generated_by": "tools/gb_assets.py (fonts: AltirraOS XL at $E0 font, messages from day RAM msg_lo/msg_hi)",
        "lines": lines, "chars_used": len(chars), "char_to_tile": {str(c): i for i, c in enumerate(chars)},
        "glyph_tiles": len(chars), "glyph_bytes": "message_glyphs.bin: 8x8 2bpp per char, bit set = palette index 1",
        "gb_x": [16, 143], "gb_rows": [0, 7], "chars_per_line": 16, "char_width_px": 8,
        "message_colours_day": {"bg_rgb": list(bg), "fg_rgb": list(fg), "bg_atari_byte": bg_byte,
                                "fg_atari_byte": fg_byte, "text_example": text(msgs["msg12"][1]) if "msg12" in msgs else None},
        "mask_vs_day_screenshot_diff_px": int((on != mask).sum()),
        "tile_counts": {"mask_glyphs": len(chars), "dmg_day_GAS_ON_RIGHT_unique": None},
    }
    (out / "messages.json").write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return {"glyph_tiles": len(chars), "chars_used": len(chars), "mask_vs_screenshot_diff": info["mask_vs_day_screenshot_diff_px"],
            "day_colours": info["message_colours_day"], "lines": len(lines)}


# --------------------------------------------------------------------------- source-map encoding
def frame_target(mod, assets, state, dash_cols):
    """Target RGB + displayed mask for every source-map pixel, from generated rows + dashboard colours.
    dash_cols: (32,160) Atari colour bytes for the frame's dashboard (from dash_atari render)."""
    pal = mod.atari_palette()
    rgb = np.zeros((256, 256, 3), dtype=np.uint8)
    mask = np.zeros((256, 256), dtype=bool)
    plan = plan_frame(mod, assets, state)
    for e in plan:
        if e["kind"] == "dash":
            r = e["map_row"]
            y = e["dash_row"]
            for x in range(160):
                rgb[r, x] = pal[int(dash_cols[y, x]) >> 1]
                mask[r, x] = True
        else:
            vals = e["row_vals"]
            if vals is None:
                vals = np.zeros(256, dtype=np.uint8)
            regs = e["regs"]
            s = np.arange(160) + e["scx"]
            v = vals[s]
            cols = np.array([pal[regs[int(q)] >> 1] for q in v], dtype=np.uint8)
            rgb[e["map_row"], s] = cols
            mask[e["map_row"], s] = True
    return rgb, mask, plan


def encode_map(mod, rgb, mask, palettes_rgb, kind, time, blank_shade=0):
    """Encode the displayed pixels of the 256x256 source map as 32x32 2bpp tiles."""
    if kind == "gbc":
        plist = [[mod.gb_rgb(c) for c in cols] for _, cols in palettes_rgb]
    else:
        shade = mod.DAY_SHADE if time == "day" else mod.NIGHT_SHADE
    tiles: list[bytes] = []
    tidx: dict[bytes, int] = {}
    tmap = bytearray(1024)
    attr = bytearray(1024)
    for ty in range(32):
        for tx in range(32):
            ci = ty * 32 + tx
            ys = slice(ty * 8, ty * 8 + 8)
            xs = slice(tx * 8, tx * 8 + 8)
            m = mask[ys, xs]
            if not m.any():
                idx = np.full((8, 8), 0, dtype=np.uint8)
                tb = mod.tile2bpp(idx)
                if tb not in tidx:
                    tidx[tb] = len(tiles); tiles.append(tb)
                tmap[ci] = tidx[tb]; attr[ci] = 0
                continue
            pix = rgb[ys, xs]
            if kind == "gbc":
                ysx, xsx = np.nonzero(m)
                cols = pix[ysx, xsx]
                best = None
                for pi, pc in enumerate(plist):
                    mp = []
                    for c in cols:
                        k = min(range(4), key=lambda q: mod.dist2(tuple(int(z) for z in c), pc[q]))
                        mp.append(k)
                    cost = sum(mod.dist2(tuple(int(z) for z in c), pc[mp[i]]) for i, c in enumerate(cols))
                    if best is None or cost < best[0]:
                        best = (cost, pi, mp)
                _, pi, mp = best
                idx = np.zeros((8, 8), dtype=np.uint8)
                for (y, x), v in zip(zip(ysx, xsx), mp):
                    idx[y, x] = v
                pal_i = pi
            else:
                idx = np.full((8, 8), blank_shade, dtype=np.uint8)
                ysx, xsx = np.nonzero(m)
                for y, x in zip(ysx, xsx):
                    c = tuple(int(v) for v in pix[y, x])
                    s = shade.get(c)
                    if s is None:
                        lum = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
                        s = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
                    idx[y, x] = s
                pal_i = 0
            tb = mod.tile2bpp(idx)
            if tb not in tidx:
                tidx[tb] = len(tiles); tiles.append(tb)
            tmap[ci] = tidx[tb]; attr[ci] = pal_i
    return {"tiles": b"".join(tiles), "unique": len(tiles), "map": bytes(tmap), "attr": bytes(attr),
            "tile_set": tiles}


def region_of_tile_row(ty):
    if 0 <= ty <= 3:
        return "dashboard"
    if 4 <= ty <= 14:
        return "road_base"
    if 15 <= ty <= 25:
        return "road_variant"
    if 26 <= ty <= 28:
        return "road_split"
    if ty == 29:
        return "mixed_row29"
    return "horizon"


def tile_region_counts(mod, enc):
    """Unique tile patterns and map cells by region (tile-row grouping)."""
    tset = enc["tile_set"]
    uniq = set(tset)
    # attribute each unique tile to the first region it appears in
    first = {}
    for ty in range(32):
        for tx in range(32):
            tid = enc["map"][ty * 32 + tx]
            r = region_of_tile_row(ty)
            if tid not in first:
                first[tid] = r
    by = Counter(first.values())
    cells = Counter(region_of_tile_row(ty) for ty in range(32) for tx in range(32))
    return {"unique_by_region": dict(by), "map_cells_by_region": dict(cells), "unique": len(uniq)}


def screenshot_native(mod, png):
    from PIL import Image
    im = np.asarray(Image.open(png).convert("RGB"))
    rows = list(range(57, 67)) + list(range(67, 169)) + list(range(169, 201))
    out = np.zeros((144, 160, 3), dtype=np.uint8)
    for y, sy in enumerate(rows):
        out[y] = im[sy, 8:328:2]
    return out


def pmg_mask(mod, state):
    """Pixels (display row 0..111, GB x 0..159) covered by PMG objects in the model's state."""
    mask = np.zeros((144, 160), dtype=bool)
    m = bytearray(state["ram"]) + bytearray(0x4000)
    m[0:0x100] = state["zd"]
    if state["name"] == "night":
        fr = state["trace_frame"]
        for k in ("dl", "hs"):
            m[0x0A00:0x0AF0] = bytes.fromhex(fr["dl"]); m[0x74A6:0x750F] = bytes.fromhex(fr["hs"])
        if fr.get("s9b"):
            m[0x9B5A:0x9B61] = bytes.fromhex(fr["s9b"])
        if fr.get("s9f"):
            m[0x9F58:0x9F5A] = bytes.fromhex(fr["s9f"])
    lines = mod.SM.dli_lines(m)
    objs = mod.SM.pmg_objects(m, lines)
    for o in objs:
        for ln, data in o["rows"].items():
            if not (73 <= ln <= 184):
                continue
            row = ln - 73
            for h, _layer in mod.SM.pixels(o, ln):
                x = h - 0x30
                if 0 <= x < 160 and 0 <= row < 144:
                    mask[row, x] = True
    return mask, objs


def quantise_mockup(mod, rgb_frame, mode, palettes):
    """Apply the accepted mockup quantiser (gb_mockups.to_gbc / to_dmg) to an RGB 160x144 frame."""
    GM = _mockup(mod)
    if mode.startswith("gbc"):
        time = "day" if mode.endswith("day") else "night"
        rows = [[tuple(int(v) for v in rgb_frame[y, x]) for x in range(160)] for y in range(144)]
        img, stats = GM.to_gbc(rows, GM.DAY_PALETTES if time == "day" else GM.NIGHT_PALETTES)
        return np.asarray(img, dtype=np.uint8), stats
    else:
        time = "day" if mode.endswith("day") else "night"
        shade = GM.DAY_SHADE if time == "day" else GM.NIGHT_SHADE
        out = np.zeros((144, 160, 3), dtype=np.uint8)
        pal = mod.atari_palette()
        for y in range(144):
            for x in range(160):
                c = tuple(int(v) for v in rgb_frame[y, x])
                sh = shade.get(c)
                if sh is None:
                    lum = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
                    sh = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
                out[y, x] = GM.DMG_SHADES[sh]
        return out, {}


def hardware_render(mod, assets, plan, enc, mode, palettes):
    """Render the 160x144 frame from the encoded source map with per-line SCX/SCY (no sprites)."""
    from pathlib import Path
    tiles = enc["tile_set"]
    tmap = enc["map"]
    attr = enc["attr"]
    dec = [mod.decode_tile2bpp(t) for t in tiles]
    out = np.zeros((144, 160, 3), dtype=np.uint8)
    if mode.startswith("gbc"):
        time = "day" if mode.endswith("day") else "night"
        plist = palettes["gbc"][time]
        prgb = [[mod.gb_rgb(c) for c in cols] for _, cols in plist]
    else:
        GM = _mockup(mod)
        time = "day" if mode.endswith("day") else "night"
        shades = np.array(GM.DMG_SHADES, dtype=np.uint8)
    for e in plan:
        r = e["map_row"]
        scx = e["scx"]
        ty = r // 8
        ry = r % 8
        row = np.zeros((160, 3), dtype=np.uint8)
        for x in range(160):
            col = (scx + x) & 255
            tx = col // 8
            ci = ty * 32 + tx
            tid = tmap[ci]
            idx = int(dec[tid][ry, col & 7])
            if mode.startswith("gbc"):
                pi = attr[ci]
                row[x] = prgb[pi][idx]
            else:
                row[x] = shades[idx]
        out[e["display_row"]] = row
    return out


def dash_cols_from_tiles(mod, out, palettes, mode, cols):
    """Reconstruct a (32,160) RGB dashboard from the generated pattern bank + mode tile encoding."""
    data = (out / "dashboard_patterns.bin").read_bytes()
    n = len(data) // 64
    pint = {data[i * 64:(i + 1) * 64]: i for i in range(n)}
    dinfo = json.loads((out / "dashboard.json").read_text(encoding="utf-8"))
    minfo = dinfo["modes"][mode]
    tb = (out / f"dash_{mode}_tiles.bin").read_bytes()
    pt = minfo["pat_tile"]
    out_rgb = np.zeros((32, 160, 3), dtype=np.uint8)
    missing = 0
    if mode.startswith("gbc"):
        ppath = out / f"dash_{mode}_palid.bin"
        ppal = ppath.read_bytes()
        time = "day" if mode.endswith("day") else "night"
        plist = [[mod.gb_rgb(c) for c in cols] for _, cols in palettes["gbc"][time]]
        tilecache = {}
        for ty in range(4):
            for tx in range(20):
                pat = cols[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes()
                pid = pint.get(pat)
                if pid is None:
                    missing += 1; continue
                tid = pt[pid]; pi = ppal[pid]
                if tid not in tilecache:
                    tilecache[tid] = mod.decode_tile2bpp(tb[tid * 16:tid * 16 + 16])
                idx = tilecache[tid]
                for y in range(8):
                    for x in range(8):
                        out_rgb[ty * 8 + y, tx * 8 + x] = plist[pi][int(idx[y, x])]
    else:
        GM = _mockup(mod)
        shades = np.array(GM.DMG_SHADES, dtype=np.uint8)
        tilecache = {}
        for ty in range(4):
            for tx in range(20):
                pat = cols[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes()
                pid = pint.get(pat)
                if pid is None:
                    missing += 1; continue
                tid = pt[pid]
                if tid not in tilecache:
                    tilecache[tid] = mod.decode_tile2bpp(tb[tid * 16:tid * 16 + 16])
                idx = tilecache[tid]
                for y in range(8):
                    for x in range(8):
                        out_rgb[ty * 8 + y, tx * 8 + x] = shades[int(idx[y, x])]
    return out_rgb, missing


# --------------------------------------------------------------------------- dashboard frame tiles
def encode_dash_frame(mod, out, palettes, time, kind, dcols):
    """Encode the 4x20 cells of one dashboard frame (Atari colour bytes sampled 2:1) for GBC/DMG."""
    pal = mod.atari_palette()
    if kind == "gbc":
        plist = [[mod.gb_rgb(c) for c in cols] for _, cols in palettes["gbc"][time]]
    else:
        shade = mod.DAY_SHADE if time == "day" else mod.NIGHT_SHADE
    tiles = []
    tidx = {}
    palids = bytearray()
    missing = Counter()
    for ty in range(4):
        for tx in range(20):
            cell = dcols[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8]
            if kind == "gbc":
                cols = [tuple(int(v) for v in pal[int(b) >> 1]) for b in cell.reshape(-1)]
                best = None
                for pi, pc in enumerate(plist):
                    mp = [min(range(4), key=lambda q: mod.dist2(c, pc[q])) for c in cols]
                    cost = sum(mod.dist2(c, pc[mp[i]]) for i, c in enumerate(cols))
                    if best is None or cost < best[0]:
                        best = (cost, pi, mp)
                _, pi, mp = best
                idx = np.array(mp, dtype=np.uint8).reshape(8, 8)
                palids.append(pi)
            else:
                vals = []
                for b in cell.reshape(-1):
                    rgb = tuple(int(v) for v in pal[int(b) >> 1])
                    s = shade.get(rgb)
                    if s is None:
                        missing[rgb] += 1
                        lum = 0.3 * rgb[0] + 0.59 * rgb[1] + 0.11 * rgb[2]
                        s = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
                    vals.append(s)
                idx = np.array(vals, dtype=np.uint8).reshape(8, 8)
            tb = mod.tile2bpp(idx)
            if tb not in tidx:
                tidx[tb] = len(tiles)
                tiles.append(tb)
            # per-cell tile id is not stored; frames are rendered from the 80 cell tiles in order
        # end tx
    # write the 80-cell frame tiles in cell order (not deduped: 1280 B is cheap and directly addressable)
    ordered = []
    for ty in range(4):
        for tx in range(20):
            cell = dcols[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8]
            if kind == "gbc":
                cols = [tuple(int(v) for v in pal[int(b) >> 1]) for b in cell.reshape(-1)]
                best = None
                for pi, pc in enumerate(plist):
                    mp = [min(range(4), key=lambda q: mod.dist2(c, pc[q])) for c in cols]
                    cost = sum(mod.dist2(c, pc[mp[i]]) for i, c in enumerate(cols))
                    if best is None or cost < best[0]:
                        best = (cost, pi, mp)
                _, pi, mp = best
                idx = np.array(mp, dtype=np.uint8).reshape(8, 8)
            else:
                vals = []
                for b in cell.reshape(-1):
                    rgb = tuple(int(v) for v in pal[int(b) >> 1])
                    s = shade.get(rgb)
                    if s is None:
                        lum = 0.3 * rgb[0] + 0.59 * rgb[1] + 0.11 * rgb[2]
                        s = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
                    vals.append(s)
                idx = np.array(vals, dtype=np.uint8).reshape(8, 8)
            ordered.append(mod.tile2bpp(idx))
    (out / f"dash_frame_{time}_{kind}_tiles.bin").write_bytes(b"".join(ordered))
    if kind == "gbc":
        (out / f"dash_frame_{time}_{kind}_palid.bin").write_bytes(bytes(palids))
    return {"cells": 80, "unique_in_frame": len(tiles), "missing": {str(k): v for k, v in missing.items()}}


def load_dash_frame(mod, out, palettes, time, kind):
    """(32,160,3) RGB dashboard of the accepted frame decoded from the generated per-cell tiles."""
    tb = (out / f"dash_frame_{time}_{kind}_tiles.bin").read_bytes()
    rgb = np.zeros((32, 160, 3), dtype=np.uint8)
    if kind == "gbc":
        plist = [[mod.gb_rgb(c) for c in cols] for _, cols in palettes["gbc"][time]]
        palids = (out / f"dash_frame_{time}_{kind}_palid.bin").read_bytes()
    else:
        GM = _mockup(mod)
        shades = np.array(GM.DMG_SHADES, dtype=np.uint8)
    for ci in range(80):
        ty, tx = divmod(ci, 20)
        idx = mod.decode_tile2bpp(tb[ci * 16:(ci + 1) * 16])
        for y in range(8):
            for x in range(8):
                if kind == "gbc":
                    rgb[ty * 8 + y, tx * 8 + x] = plist[palids[ci]][int(idx[y, x])]
                else:
                    rgb[ty * 8 + y, tx * 8 + x] = shades[int(idx[y, x])]
    return rgb


# --------------------------------------------------------------------------- sprites inventory
def _gb_tiles_from_rows(rows, height=16):
    """rows: list of rows of values 0..2 -> set of 8x16 GB sprite tile patterns (16 rows x 8 cols)."""
    if not rows:
        return set()
    while rows and not any(rows[-1]):
        rows = rows[:-1]
    if not rows:
        return set()
    w = max(len(r) for r in rows)
    rows = [list(r) + [0] * (w - len(r)) for r in rows]
    out = set()
    for x0 in range(0, w, 8):
        blk = []
        for y in range(height):
            row = rows[y] if y < len(rows) else [0] * w
            blk.append(tuple(int(row[x0 + i]) if x0 + i < w else 0 for i in range(8)))
        blk = tuple(blk)
        if any(any(r) for r in blk):
            out.add(blk)
    return out


def _bits8(b):
    return [(b >> (7 - i)) & 1 for i in range(8)]


def _expand_bits(row, mult):
    return [v for v in row for _ in range(mult)]


def build_sprites(mod, out):
    """Inventory + GB 8x16 tile counts from the extracted Atari PMG shapes (no binary tiles yet)."""
    idx = json.loads((mod.ATARI / "sprites" / "index.json").read_text(encoding="utf-8"))
    img = mod.rm.load_image()
    slices = idx["traffic_slices_measured"]
    # traffic: P2 (index 1) over P3 (index 2), 8 clocks normal or 16 double
    def traffic_shape(name, v):
        pg = int(name[9:11], 16)
        band = int(name[-1])
        hi, lo = int(v["p2"][3:5], 16), int(v["p2"][-2:], 16)
        mult = 2 if (band < 2 and pg not in (0x97, 0x91) and pg < 0x9C) or (band < 2 and pg >= 0x9C) else 1
        rows = []
        for o in range(hi, lo - 1, -1):
            a = _bits8(img[pg * 256 + o]); b = _bits8(img[(pg - 1) * 256 + o])
            aa = _expand_bits(a, mult); bb = _expand_bits(b, mult)
            rows.append([1 if x else (2 if y else 0) for x, y in zip(aa, bb)])
        return rows

    tsets = {"day P2 pages $97/$99/$9B": {0x97, 0x99, 0x9B}, "night/fog P2 pages $91/$93/$95": {0x91, 0x93, 0x95},
             "construction/steering $9D": {0x9D}, "rain/condemned $9F": {0x9F}}
    traffic = {}
    for label, pages in tsets.items():
        tiles = set()
        shapes = set()
        for name, v in slices.items():
            pg = int(name[9:11], 16)
            if pg not in pages:
                continue
            sh = traffic_shape(name, v)
            shapes.add((name, tuple(tuple(r) for r in sh)))
            tiles |= _gb_tiles_from_rows(sh, 16)
        traffic[label] = {"slices": sum(1 for n in slices if int(n[9:11], 16) in pages),
                          "distinct_shapes": len(shapes), "gb_8x16_tiles": len(tiles),
                          "sprites_per_object": "1 (1x) or 2 (2x wide)"}
    # player car: P0 over P1, double width (16 cc), 13 rows; wheels on lines 180-182
    p0 = list(img[0x8CD9:0x8CD9 + 13]); p1 = list(img[0x8CCC:0x8CCC + 13])
    def player_tiles(wheel_y=0, line172=None):
        rows = []
        for i, (a, b) in enumerate(zip(p0, p1)):
            A = _expand_bits(_bits8(a), 2); B = _expand_bits(_bits8(b), 2)
            rows.append([1 if x else (2 if y else 0) for x, y in zip(A, B)])
        if line172 is not None:
            a = line172
            A = _expand_bits(_bits8(a), 2); B = _expand_bits(_bits8(p1[2]), 2)
            rows[2] = [1 if x else (2 if y else 0) for x, y in zip(A, B)]
        for k in range(3):
            src = 0x947B + 4 * img[0x9626 + wheel_y] if False else 0x947B + 4 * img[0x9626 + wheel_y]
            # wheel rows 180-182 are P0 bytes from page $94 at $947B + 4*tab_9626[y], low 3 bytes
            pass
        return rows
    car_tiles = set()
    base_car = player_tiles()
    # base rows 0..12 plus 3 rows of wheels from the extracted wheels.bin (3 x 4 bytes, 3 used)
    wheels = (mod.ATARI / "sprites" / "wheels.bin").read_bytes()
    for wy in range(3):
        wrow = wheels[4 * wy:4 * wy + 3] if len(wheels) >= 4 * wy + 3 else b"\x00\x00\x00"
        rows = [list(r) for r in base_car]
        for k in range(3):
            A = _expand_bits(_bits8(wrow[k]), 2); B = _expand_bits(_bits8(p1[10 + k]), 2)
            rows[10 + k] = [1 if x else (2 if y else 0) for x, y in zip(A, B)]
        car_tiles |= _gb_tiles_from_rows(rows, 16)
    car_tiles |= _gb_tiles_from_rows(base_car, 16)
    # cloud: $10E6 9 rows, visible 7; double width (day/night) or normal (fog)
    cl = img[0x10E6:0x10E6 + 9]
    cloud_tiles = set()
    for mult in (1, 2):
        rows = [_expand_bits(_bits8(b), mult) for b in cl[:7]]
        rows = [[1 if v else 0 for v in r] for r in rows]
        cloud_tiles |= _gb_tiles_from_rows(rows, 16)
    # roadside types x approaches
    roadside_tiles = set()
    rs_shapes = {}
    for t in range(9):
        sz = img[0x10F6 + t]
        for a in range(6):
            src = img[0x86F1 + t] << 8 | img[0x87F8 + a]
            data = img[src:src + 17]
            mult = 2 if (sz if a < 2 else 0) else 1
            rows = []
            for b in data:
                row = []
                for k in (3, 2, 1, 0):
                    for bit in (1, 0):
                        v = 1 if (b >> (2 * k + bit)) & 1 else 0
                        row += [v] * mult
                rows.append(row)
            roadside_tiles |= _gb_tiles_from_rows(rows, 16)
            rs_shapes[(t, a)] = len(rows)
    # shape pages: 16 x 256 bytes, distinct rows/pixels
    pages = [int(k.split("_")[-1], 16) for k in idx["files"] if k.startswith("shape_page_")]
    info = {
        "generated_by": "tools/gb_assets.py (inventory: extracted shape pages / measured slices)",
        "shape_pages": len(pages), "shape_page_bytes": 256 * len(pages),
        "measured_traffic_slices": len(slices), "traffic": traffic,
        "player_car": {"rows": 13, "width_cc": 16, "gb_sprites_per_object": 2, "gb_8x16_tiles": len(car_tiles),
                       "wheels_source": "wheels.bin + tab_9626 (3 phases)"},
        "cloud": {"rows_visible": 7, "width_cc": "16 double / 8 normal (fog)", "gb_sprites_per_cloud": "2 / 1",
                  "gb_8x16_tiles": len(cloud_tiles)},
        "roadside": {"types": 9, "approaches": 6, "shapes": 9 * 6, "gb_8x16_tiles_all": len(roadside_tiles),
                     "sprites_per_object": "1 normal, 2 for double-size types 0..1 approaches 0..1",
                     "heights_rows": sorted(set(rs_shapes.values()))},
        "gb_sprite_format": "8x16 GB OAM sprites (8 px wide, 16 rows, 2bpp: 0 transparent, 1 first Atari colour, "
                            "2 second); double-width Atari shapes need 2 OAM sprites; palette is per OAM object "
                            "(GBC 8 sprite palettes, DMG 2 sprite palettes x 4 shades).",
        "note": "Binary GB sprite tile data and per-state OAM build are deferred (sprites second priority); "
                "the accepted mockup frames' sprite pixels are the remaining mismatch in check_report.json.",
        "traffic_slice_names": sorted(slices),
    }
    (out / "sprites.json").write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return info


def horizon_set_raw_tiles(mod, assets, out):
    """Unique 8x8 raw bitmap-value tiles of the horizon pool as mapped (rows 232..255), per set."""
    rows_a = assets["road"]
    # rows 232..235 are the split road rows of lines 95/96 (A,B,A,B)
    base_rows = [rows_a[232 + i] for i in range(4)]
    hz_mesa = (out / "horizon_mesa.bin").read_bytes()
    hz_sky = (out / "horizon_skyline.bin").read_bytes()
    def count_set(rows20):
        img = np.zeros((24, 256), dtype=np.uint8)
        for i in range(4):
            img[i] = base_rows[i]
        for i in range(20):
            img[4 + i] = rows20[i]
        ts = set()
        for ty in range(3):
            for tx in range(32):
                ts.add(img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8].tobytes())
        return len(ts)
    mesa = {}
    for ti, t in enumerate(mod.TERRAINS):
        rows20 = [mod.unpack_row(hz_mesa[(ti * 20 + s) * 64:(ti * 20 + s + 1) * 64]) for s in range(20)]
        mesa[str(t)] = count_set(rows20)
    sky = {}
    for c in range(mod.NCITY):
        rows20 = [mod.unpack_row(hz_sky[(c * 20 + s) * 64:(c * 20 + s + 1) * 64]) for s in range(20)]
        sky[str(c)] = count_set(rows20)
    res = {"mesa_raw_8x8_tiles_rows232_255": mesa, "skyline_raw_8x8_tiles_rows232_255": sky,
           "mesa_worst": max(mesa.values()), "skyline_worst": max(sky.values()),
           "note": "raw 2-bit bitmap-value patterns (pre palette/shade conversion) of the 3 horizon tile rows "
                   "(tile rows 29-31) including the 4 fixed split-road rows in tile row 29; palette-encoded "
                   "tile counts per set are not measured for every palette/terrain yet."}
    (out / "horizon_tiles.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return res


# --------------------------------------------------------------------------- gen_core
def gen_core(mod, out):
    global GB, ASSETS, PAL
    GB = mod
    _init_img(mod)
    palettes = load_palettes(mod)
    # palettes.json
    pdoc = {"generated_by": "tools/gb_assets.py gen (palette sets read from shots/gb_mockups/mockup_report.json; "
                            "DMG shade maps identical to tools/gb_mockups.py)",
            "gbc": {mode: [{"name": name, "rgb555": [list(c) for c in cols]} for name, cols in plist]
                    for mode, plist in palettes["gbc"].items()},
            "gbc_meta": palettes["gbc_meta"], "dmg": palettes["dmg"],
            "atari_palette_rgb": [list(c) for c in mod.atari_palette()],
            "note": "GBC: 8 BG palettes x 4 RGB555 colours; palette attribute per 8x8 source-map cell. "
                    "DMG: 4 shades; tile bytes carry shade index 0..3 directly (BG palette maps 0..3 to shades)."}
    (out / "palettes.json").write_text(json.dumps(pdoc, indent=1) + "\n", encoding="utf-8")

    dash = build_dashboard(mod, out, palettes)
    msgs = build_messages(mod, out, palettes)
    assets = load_assets(mod, out)

    # ---- day/night target frames + tile-maps
    frames = {}
    enc_info = {}
    dm = mod.__dict__  # (not used; DashModel instantiated inside)
    dmodel = DashModel(mod)
    tile_summary = {}
    for time in ("day", "night"):
        st = day_state(mod) if time == "day" else night_state(mod)
        # dashboard Atari colour bytes for the state's real RAM (day/night accepted frame)
        ram = st["ram"]
        dcols = dmodel.render_cols(ram)
        rgb, mask, plan = frame_target(mod, assets, st, dcols)
        # raw dashboard RGB vs screenshot check
        pal = mod.atari_palette()
        dash_rgb_raw = np.array([[pal[int(dcols[y, x]) >> 1] for x in range(160)] for y in range(32)], dtype=np.uint8)
        shot = screenshot_native(mod, st["png"])
        dash_diff = int(np.any(dash_rgb_raw != shot[112:144], axis=2).sum())
        inferred = 0
        if time == "day":
            pmg, _objs = pmg_mask(mod, st)
            plan, inferred = infer_plan_regs(mod, assets, plan, shot, pmg)
            refresh_plan_rgb(mod, plan, rgb, dcols, mask)
        frames[time] = {"state": st, "rgb": rgb, "mask": mask, "plan": plan, "dash_cols": dcols,
                        "shot": shot, "dash_rgb_raw": dash_rgb_raw, "dash_diff": dash_diff,
                        "regs_inferred_lines": inferred}
        for kind in ("gbc", "dmg"):
            for mode_time in (time,):
                mode = f"{kind}_{time}"
                if kind == "gbc":
                    enc = encode_map(mod, rgb, mask, palettes["gbc"][time], "gbc", time)
                else:
                    enc = encode_map(mod, rgb, mask, None, "dmg", time)
                f = f"{mode}_tiles.bin"; m = f"{mode}_map.bin"; a = f"{mode}_attr.bin"
                (out / f).write_bytes(enc["tiles"]); (out / m).write_bytes(enc["map"])
                if kind == "gbc":
                    (out / a).write_bytes(enc["attr"])
                rc = tile_region_counts(mod, enc)
                tile_summary[mode] = {"unique_tiles": enc["unique"], "regions": rc,
                                      "tiles_file": f, "map_file": m, "attr_file": a if kind == "gbc" else None,
                                      "limit": 512 if kind == "gbc" else 256,
                                      "fits": enc["unique"] <= (512 if kind == "gbc" else 256)}
                frames[time][mode] = enc
            df = encode_dash_frame(mod, out, palettes, time, kind, dcols)
            tile_summary[mode]["dashboard_frame"] = df
    # ---- report.json / tiles report
    sprites = build_sprites(mod, out)
    hz_tiles = horizon_set_raw_tiles(mod, assets, out)
    layout = json.loads((out / "layout.json").read_text(encoding="utf-8"))
    report = {
        "generated_by": "tools/gb_assets.py",
        "row_allocation": layout["row_allocation"],
        "source_map_rows": 256,
        "horizon_row_counts": json.loads((out / "horizon.json").read_text(encoding="utf-8"))["row_counts"],
        "horizon_tile_counts_raw": hz_tiles,
        "road_two_row_lines": list(range(83, 97)),
        "road_lines_summary": {"base_rows": 102, "variant_rows": 88, "extra_split_rows": 14,
                               "total_road_source_rows": 204},
        "dashboard": {"raw_patterns": dash["patterns"], "tile_counts": dash["tile_counts"],
                      "cells": 80, "multi_variable_cells": dash.get("multi_variable_cells")},
        "messages": msgs,
        "frames": tile_summary,
        "sprites": {k: v for k, v in sprites.items() if k not in ("traffic_slice_names",)},
        "dmg_shade_missing": {k: v.get("missing", {}) for k, v in json.loads((out / "dashboard.json").read_text(encoding="utf-8"))["modes"].items() if k.startswith("dmg")},
        "source_and_dash": {t: {"dashboard_rgb_vs_atari_screenshot_diff_px": frames[t]["dash_diff"]} for t in ("day", "night")},
    }
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    core = {"palettes": {"gbc_sets": {k: len(v) for k, v in palettes["gbc"].items()}, "dmg_shades": 4},
            "dashboard": {"patterns": dash["patterns"], "tile_counts": dash["tile_counts"],
                          "multi_variable_cells": dash.get("multi_variable_cells")},
            "messages": msgs, "frames": tile_summary,
            "dashboard_rgb_vs_screenshot": {t: frames[t]["dash_diff"] for t in ("day", "night")},
            "sprites": {k: v for k, v in sprites.items() if k not in ("traffic_slice_names",)},
            "horizon_raw_tiles": {"mesa_worst": hz_tiles["mesa_worst"], "skyline_worst": hz_tiles["skyline_worst"]}}
    return core


# --------------------------------------------------------------------------- check
def _load_tiles(path: Path):
    b = path.read_bytes()
    return [b[i * 16:(i + 1) * 16] for i in range(len(b) // 16)]


def check(mod, out):
    global GB, ASSETS, PAL
    GB = mod
    _init_img(mod)
    palettes = load_palettes(mod)
    assets = load_assets(mod, out)
    from PIL import Image
    res = {"generated_by": "tools/gb_assets.py check", "frames": {}, "messages": {}}
    dmodel = DashModel(mod)
    for time in ("day", "night"):
        st = day_state(mod) if time == "day" else night_state(mod)
        shot = screenshot_native(mod, st["png"])
        mock_png = mod.SHOTS / f"gb_{'gbc' if True else ''}"
        # native target frames (playfield from generated rows, dashboard raw from Atari render)
        dcols = dmodel.render_cols(st["ram"])
        rgb, mask, plan = frame_target(mod, assets, st, dcols)
        # PMG coverage from the model state (sprites are not part of this core asset check)
        pmg, objs = pmg_mask(mod, st)
        inferred = 0
        if time == "day":
            plan, inferred = infer_plan_regs(mod, assets, plan, shot, pmg)
            refresh_plan_rgb(mod, plan, rgb, dcols, mask)
        # playfield RGB: sample the generated source map per display line (row + SCX); dashboard raw from Atari render
        pal = mod.atari_palette()
        raw_dash_rgb = np.array([[pal[int(dcols[y, x]) >> 1] for x in range(160)] for y in range(32)], dtype=np.uint8)
        play_rgb = np.zeros((144, 160, 3), dtype=np.uint8)
        for e in plan:
            if e["kind"] == "dash":
                play_rgb[e["display_row"]] = raw_dash_rgb[e["dash_row"]]
            else:
                r = e["map_row"]
                cols = (np.arange(160) + e["scx"]) & 255
                play_rgb[e["display_row"]] = rgb[r, cols]
        # dashboard RGB from generated tiles
        fr = {"state": {"regs_inferred_from_screenshot_lines": inferred},
              "objects": dict(Counter(o["kind"] for o in objs)), "pmg_pixels": int(pmg[:112].sum())}
        # ---- 1. source art check: generated playfield RGB vs Atari screenshot, non-PMG pixels (rows 0..111)
        diff_source = np.any(play_rgb[:112] != shot[:112], axis=2)
        diff_source_valid = diff_source & ~pmg[:112]
        fr["playfield_vs_atari_screenshot"] = {
            "pixels": 112 * 160, "pmg_covered_pixels": int(pmg[:112].sum()),
            "mismatch_all": int(diff_source.sum()), "mismatch_non_pmg": int(diff_source_valid.sum()),
            "mismatch_at_pmg": int((diff_source & pmg[:112]).sum()),
        }
        # dashboard colours (Atari palette)
        fr["dashboard_raw_vs_screenshot"] = {"mismatch": int(np.any(raw_dash_rgb != shot[112:144], axis=2).sum())}
        # dashboard from generated frame tiles (dash_frame_<time>_<kind>_tiles.bin + palids)
        dash_modes = {}
        for kind in ("gbc", "dmg"):
            mode = f"{kind}_{time}"
            drgb = load_dash_frame(mod, out, palettes, time, kind)
            mock = np.asarray(Image.open(mod.SHOTS / f"gb_{kind}_driving_{time}.png").convert("RGB"), dtype=np.uint8)
            dash_modes[mode] = {
                "vs_raw_atari_rgb_px": int(np.any(drgb != raw_dash_rgb, axis=2).sum()),
                "vs_mockup_dashboard_px": int(np.any(drgb != mock[112:144], axis=2).sum()),
            }
            # count unique tile bytes in the frame tiles
            tb = (out / f"dash_frame_{time}_{kind}_tiles.bin").read_bytes()
            dash_modes[mode]["unique_tiles_in_frame"] = len({tb[i * 16:(i + 1) * 16] for i in range(80)})
        fr["dashboard_modes"] = dash_modes
        # ---- 2. compose full RGB frame (playfield + dashboard raw Atari colours; no sprites) and run mockup quantiser
        full = play_rgb.copy()
        full[112:144] = np.array([[pal[int(dcols[y, x]) >> 1] for x in range(160)] for y in range(32)], dtype=np.uint8)
        for kind in ("gbc", "dmg"):
            mode = f"{kind}_{time}"
            mock = np.asarray(Image.open(mod.SHOTS / f"gb_{kind}_driving_{time}.png").convert("RGB"), dtype=np.uint8)
            q, stats = quantise_mockup(mod, full, mode, palettes)
            d = np.any(q != mock, axis=2)
            fr[f"mockup_quantised_{mode}"] = {
                "mismatch": int(d.sum()), "mismatch_non_pmg": int((d & ~pmg).sum()), "mismatch_at_pmg": int((d & pmg).sum()),
            }
            # ---- 3. hardware tile model render (from the written tiles/maps/attrs)
            enc = {"tile_set": _load_tiles(out / f"{mode}_tiles.bin"),
                   "map": (out / f"{mode}_map.bin").read_bytes(),
                   "attr": (out / f"{mode}_attr.bin").read_bytes() if kind == "gbc" else bytes(1024)}
            hw = hardware_render(mod, assets, plan, enc, mode, palettes)
            dh = np.any(hw != mock, axis=2)
            fr[f"hardware_{mode}"] = {
                "mismatch": int(dh.sum()), "mismatch_non_pmg": int((dh & ~pmg).sum()),
                "mismatch_at_pmg": int((dh & pmg).sum()),
                "mismatch_playfield_non_pmg": int((dh[:112] & ~pmg[:112]).sum()),
                "mismatch_dashboard": int(dh[112:].sum()),
                "unique_tiles": len(enc["tile_set"]),
            }
        # store per-line scroll table sample for the day/night frame
        fr["scroll_table_first_lines"] = [{"display_row": e["display_row"], "kind": e["kind"], "map_row": e["map_row"],
                                           "scx": e["scx"]} for e in plan[:14]]
        fr["scroll_table_summary"] = {
            "horizon_rows": [(e["map_row"], e["scx"]) for e in plan[:10]],
            "road_first_last": [(plan[10]["map_row"], plan[10]["scx"]), (plan[111]["map_row"], plan[111]["scx"])],
            "two_row_lines_used": sorted({e["atari_line"] for e in plan if e["kind"] == "road" and e["map_row"] >= mod.ROAD_SPLIT_Y0}),
            "variant_lines_on": sum(1 for e in plan if e["kind"] == "road" and e["atari_line"] >= 97 and e["map_row"] >= mod.ROAD_VAR_Y0),
        }
        res["frames"][time] = fr
        # save the plan scroll tables for evidence (small JSON)
        (out / f"proof_{time}_lines.json").write_text(json.dumps({
            "state": time, "source": "day snapshot RAM (drive_cruise_600) / night road_trace frame shot night_00000",
            "lines": [{"display_row": e["display_row"], "kind": e["kind"], "atari_line": e.get("atari_line"),
                       "map_row": e["map_row"], "scx": e["scx"]} for e in plan]}, indent=1) + "\n", encoding="utf-8")
    # ---- message overlay check (day GAS ON RIGHT)
    mi = json.loads((out / "messages.json").read_text(encoding="utf-8"))
    glyphs = _load_tiles(out / "message_glyphs.bin") if False else None
    mgb = (out / "message_glyphs.bin").read_bytes()
    chars = [int(k) for k in mi["char_to_tile"].keys()]
    c2i = {int(k): v for k, v in mi["char_to_tile"].items()}
    line = mi["lines"]["msg12"]["codes"]
    mask = np.zeros((8, 160), dtype=bool)
    for i, c in enumerate(line):
        idx = c2i[c & 0x3F]
        t = mod.decode_tile2bpp(mgb[idx * 16:idx * 16 + 16])
        for y in range(8):
            for x in range(8):
                if t[y, x]:
                    xx = 16 + 8 * i + x
                    if 0 <= xx < 160:
                        mask[y, xx] = True
    bg = tuple(mi["message_colours_day"]["bg_rgb"]); fg = tuple(mi["message_colours_day"]["fg_rgb"])
    strip = np.zeros((8, 160, 3), dtype=np.uint8)
    strip[:, :] = bg
    strip[mask] = fg
    gbc_msg = np.asarray(Image.open(mod.SHOTS / "gb_gbc_driving_day_message.png").convert("RGB"), dtype=np.uint8)
    dmg_msg = np.asarray(Image.open(mod.SHOTS / "gb_dmg_driving_day_message.png").convert("RGB"), dtype=np.uint8)
    gbc_day = np.asarray(Image.open(mod.SHOTS / "gb_gbc_driving_day.png").convert("RGB"), dtype=np.uint8)
    dmg_day = np.asarray(Image.open(mod.SHOTS / "gb_dmg_driving_day.png").convert("RGB"), dtype=np.uint8)
    # GBC mockup pastes the raw message strip onto the quantised day frame; DMG pastes its shade map.
    GM = _mockup(mod)
    shade_day = GM.DAY_SHADE
    dmg_strip = np.zeros((8, 160, 3), dtype=np.uint8)
    for y in range(8):
        for x in range(160):
            c = tuple(int(v) for v in strip[y, x])
            sh = shade_day.get(c)
            if sh is None:
                lum = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
                sh = 0 if lum >= 150 else 1 if lum >= 75 else 2 if lum >= 35 else 3
            dmg_strip[y, x] = GM.DMG_SHADES[sh]
    res["messages"] = {
        "text": mi["message_colours_day"]["text_example"], "glyph_tiles": mi["glyph_tiles"],
        "glyph_mask_vs_screenshot_diff_px": mi["mask_vs_day_screenshot_diff_px"],
        "gbc_message_top8_mismatch": int(np.any(strip != gbc_msg[:8], axis=2).sum()),
        "gbc_message_vs_day_mockup_elsewhere_top8_mismatch": int(np.any(gbc_msg[:8] != gbc_day[:8], axis=2).sum()),
        "dmg_message_top8_mismatch": int(np.any(dmg_strip != dmg_msg[:8], axis=2).sum()),
        "dmg_message_vs_day_mockup_elsewhere_top8_mismatch": int(np.any(dmg_msg[:8] != dmg_day[:8], axis=2).sum()),
        "day_message_colours": mi["message_colours_day"],
    }
    # horizon trace validation numbers copied from horizon.json
    hz = json.loads((out / "horizon.json").read_text(encoding="utf-8"))
    res["horizon_trace_validation"] = hz["trace_validation"]
    (out / "check_report.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res["frames"], indent=1))
    print(json.dumps(res["messages"], indent=1))
    return 0


# --------------------------------------------------------------------------- tiles / emit-c
def tiles(mod, out):
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    print("source rows 256 = dashboard 32 [0..31] + road 204 [32..235] + horizon 20 [236..255]")
    print(f"road: base 102 lines (88 rows lines 97-184 + 28 rows lines 83-96 A/B) + 88 marking variants = 204")
    print("horizon non-blank rows: mesa", rep["horizon_row_counts"]["mesa_per_terrain"],
          "skyline worst", rep["horizon_row_counts"]["skyline_worst"])
    print("horizon raw 8x8 tile patterns (rows 232-255): mesa worst",
          rep["horizon_tile_counts_raw"]["mesa_worst"], "skyline worst",
          rep["horizon_tile_counts_raw"]["skyline_worst"])
    for mode, f in rep["frames"].items():
        print(f"{mode:10s} unique tiles {f['unique_tiles']:4d} / {f['limit']}  fits={f['fits']}  "
              f"regions={f['regions']['unique_by_region']}")
    d = rep["dashboard"]
    print("dashboard: cells 80, static-frame tiles 68 (day), raw variant patterns", d["raw_patterns"],
          "tile bank/mode", d["tile_counts"], "multi-var cells", len(d["multi_variable_cells"]))
    print("messages:", rep["messages"])
    print("sprites:", {k: v for k, v in rep["sprites"].items() if k in ("measured_traffic_slices", "shape_pages")})
    return 0


def emit_c(mod, out, dest):
    """Emit header/C arrays from the generated data files -> dest (default assets/gb/c)."""
    dest.mkdir(parents=True, exist_ok=True)
    h = ["/* generated by tools/gb_assets.py emit-c -- do not edit */", "#ifndef GB_ASSETS_H", "#define GB_ASSETS_H",
         "#include <stdint.h>", '#define GB_SOURCE_ROWS 256u', '#define GB_SOURCE_COLS 256u',
         "#define GB_DASH_Y0 %du" % mod.DASH_Y0, "#define GB_ROAD_BASE_Y0 %du" % mod.ROAD_BASE_Y0,
         "#define GB_ROAD_VAR_Y0 %du" % mod.ROAD_VAR_Y0, "#define GB_ROAD_SPLIT_Y0 %du" % mod.ROAD_SPLIT_Y0,
         "#define GB_HZ_Y0 %du" % mod.HZ_Y0, "#define GB_S0_MESA %du" % mod.S0_MESA, "#define GB_S0_SKY %du" % mod.S0_SKY]
    c = ["/* generated by tools/gb_assets.py emit-c -- do not edit */", '#include "gb_assets.h"']
    def arr(name, ctype, data, note=""):
        h.append(f"extern const {ctype} {name}[{len(data)}];")
        c.append(f"/* {note} */")
        c.append(f"const {ctype} {name}[{len(data)}] = {{")
        for i in range(0, len(data), 16):
            c.append("    " + ",".join(str(x) for x in data[i:i + 16]) + ",")
        c.append("};")
    for fn, name, note in (("road_rows.bin", "gb_road_rows", "204 rows x 64 bytes (rows 32..235, 2-bit bitmap values)"),
                           ("horizon_mesa.bin", "gb_horizon_mesa", "6 terrains x 20 slots x 64 bytes"),
                           ("horizon_skyline.bin", "gb_horizon_skyline", "25 cities x 20 slots x 64 bytes"),
                           ("dash_dmg_day_tiles.bin", "gb_dash_dmg_day_tiles", "DMG dashboard tiles (16 bytes each)"),
                           ("dash_gbc_day_tiles.bin", "gb_dash_gbc_day_tiles", "GBC dashboard tiles (16 bytes each)"),
                           ("message_glyphs.bin", "gb_message_glyphs", "8x8 2bpp mask glyphs")):
        p = out / fn
        if p.exists():
            arr(name, "uint8_t", p.read_bytes(), note)
    h.append("#endif")
    (dest / "gb_assets.h").write_text("\n".join(h) + "\n", encoding="utf-8")
    (dest / "gb_assets.c").write_text("\n".join(c) + "\n", encoding="utf-8")
    print("wrote", dest)
    return 0
